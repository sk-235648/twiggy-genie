"""Integration tests for stored carts, on the isolated PostgreSQL test database."""

import uuid
from functools import partial

import pytest
from fastapi.testclient import TestClient

from app import cart
from app.cart import CommerceError
from app.main import app
from commerce import add, at_the_same_time, new_user, put, quantities, run, sql, view

pytestmark = pytest.mark.usefixtures("kitchens")


def refused(code, function, *arguments, **options):
    with pytest.raises(CommerceError) as caught:
        function(*arguments, **options)
    assert caught.value.code == code
    return str(caught.value)


# Operations


def test_a_conversation_about_quantities():
    user = new_user(budget=400)
    assert view(user).model_dump(include={"version", "restaurant", "items", "total"}) == {
        "version": 0, "restaurant": None, "items": [], "total": 0,
    }
    info = add(user, "DOSA")
    assert (quantities(info), info.total, info.version) == ({"DOSA": 1}, 100, 1)
    info = add(user, "PANEER", 2)
    assert (quantities(info), info.total, info.version) == ({"DOSA": 1, "PANEER": 2}, 600, 2)
    assert (info.over_usual_budget, info.can_checkout) == (True, True)
    assert info.eta_minutes == 20  # the slowest dish, and no travel
    assert quantities(put(user, "DOSA", 3)) == {"DOSA": 3, "PANEER": 2}  # "actually three"
    info = put(user, "DOSA", 3)
    assert info.version == 3  # nothing changed, so a preview would stay valid
    # "Swap the paneer for something else" keeps the quantity.
    info = add(user, "NOODLES", replace_dish_id="PANEER")
    assert quantities(info) == {"DOSA": 3, "NOODLES": 2}
    info = put(user, "DOSA", 0)  # "remove the dosa"
    assert (quantities(info), info.total, info.version) == ({"NOODLES": 2}, 300, 5)
    # Another connection sees the same stored cart.
    assert view(user) == info


def test_swapping_for_a_dish_that_is_already_there_and_clearing():
    user = new_user()
    add(user, "DOSA", 2, max_total=5000, exclude_allergens=["soy"])
    add(user, "PANEER")
    info = add(user, "PANEER", replace_dish_id="DOSA")
    assert quantities(info) == {"PANEER": 3}
    info = run(cart.clear, user)
    assert (info.items, info.version) == ([], 4)
    assert info.restrictions.model_dump() == {
        "max_total": None, "vegetarian_only": False, "jain_only": False, "exclude_allergens": [],
    }
    assert run(cart.clear, user).version == 4


def test_unknown_dishes_and_too_many_portions():
    user = new_user()
    assert "D9999" in refused("dish_not_found", add, user, "D9999")
    refused("item_not_in_cart", put, user, "DOSA", 0)
    refused("item_not_in_cart", add, user, "DOSA", replace_dish_id="PANEER")
    assert quantities(add(user, "MINT", 50)) == {"MINT": 50}
    refused("quantity_limit", add, user, "MINT")
    assert quantities(view(user)) == {"MINT": 50}


# Refusals leave everything as it was


def test_a_failed_restaurant_switch_or_swap_keeps_the_cart():
    user = new_user(diet="eggetarian", allergens=["peanut"])
    before = add(user, "DOSA", 2, max_total=500, exclude_allergens=["soy"])
    # Another restaurant, without and with permission to start again
    assert "start_new_cart" in refused("different_restaurant", add, user, "IDLI")
    for dish, code in (
        ("VADA", "restaurant_closed"), ("THALI", "other_city"), ("D9999", "dish_not_found"),
    ):
        refused(code, add, user, dish, start_new_cart=True)
    refused("dish_not_allowed", add, user, "NOODLES", start_new_cart=True)
    refused("dish_not_allowed", add, user, "CHICKEN", replace_dish_id="DOSA")
    refused("over_limit", add, user, "PANEER", 3, replace_dish_id="DOSA")
    assert view(user) == before


def test_a_refused_change_does_not_store_its_restrictions():
    user = new_user()
    before = add(user, "DOSA", 2, max_total=500)
    refused("over_limit", add, user, "PANEER", max_total=400, vegetarian_only=True)
    refused("dish_not_allowed", add, user, "CHICKEN", jain_only=True, exclude_allergens=["egg"])
    refused("dish_not_allowed", add, user, "CHICKEN", vegetarian_only=True,
            lift_restrictions=["max_total"])
    assert view(user) == before


def test_a_successful_restaurant_switch_keeps_the_restrictions():
    user = new_user()
    add(user, "DOSA", 2, max_total=250, vegetarian_only=True, exclude_allergens=["nuts"])
    info = add(user, "IDLI", start_new_cart=True)
    assert (quantities(info), info.restaurant.restaurant_id) == ({"IDLI": 1}, "K2")
    assert info.restrictions.model_dump() == {
        "max_total": 250, "vegetarian_only": True, "jain_only": False,
        "exclude_allergens": ["peanut", "tree_nut"],
    }
    refused("over_limit", put, user, "IDLI", 3)
    # A swap of the only dish can change the restaurant too. Nothing else is lost.
    assert quantities(add(user, "DOSA", replace_dish_id="IDLI")) == {"DOSA": 1}


# Restrictions of one order


def test_order_restrictions_outlast_every_change():
    """'Vegetarian today and no peanuts, under 300', from someone who normally eats meat."""
    user = new_user()
    add(user, "DOSA", max_total=299, vegetarian_only=True, exclude_allergens=["peanut"])
    refused("dish_not_allowed", add, user, "CHICKEN")
    refused("dish_not_allowed", add, user, "NOODLES")
    refused("over_limit", add, user, "PANEER")
    info = put(user, "DOSA", 0)
    assert (info.items, info.restrictions.max_total) == ([], 299)
    refused("dish_not_allowed", add, user, "CHICKEN")
    refused("over_limit", add, user, "PANEER", 2)
    assert add(user, "PANEER").total == 250


def test_a_limit_is_raised_only_by_lifting_it():
    user = new_user()
    add(user, "DOSA", 2, max_total=299)
    message = refused("limit_locked", add, user, "DOSA", max_total=300)
    assert "₹299" in message and "lift_restrictions" in message
    refused("limit_locked", put, user, "DOSA", 1, max_total=1000)
    refused("over_limit", add, user, "DOSA")
    assert view(user).restrictions.max_total == 299

    info = add(user, "DOSA", max_total=300, lift_restrictions=["max_total"])
    assert (info.total, info.restrictions.max_total) == (300, 300)
    info = add(user, "MINT", lift_restrictions=["max_total"])
    assert (info.total, info.restrictions.max_total) == (301, None)


def test_an_invalid_cart_shows_why_and_can_be_repaired():
    user = new_user()
    add(user, "NOODLES", 2)
    add(user, "DOSA", 2)
    sql("UPDATE users SET allergens = '{peanut}' WHERE id = :id", id=user)
    info = view(user)
    assert quantities(info) == {"NOODLES": 2, "DOSA": 2}  # nothing disappears silently
    assert (info.can_checkout, info.problems[0].dish_id) == (False, "NOODLES")
    refused("dish_not_allowed", put, user, "NOODLES", 3)
    refused("dish_not_allowed", add, user, "DOSA")
    assert quantities(put(user, "NOODLES", 1)) == {"NOODLES": 1, "DOSA": 2}
    info = put(user, "NOODLES", 0)
    assert (info.can_checkout, info.problems) == (True, [])


# Users and simultaneous requests


def test_simultaneous_first_additions_are_all_counted(kitchens):
    user, other = new_user(), new_user()
    at_the_same_time(
        kitchens, partial(add, user, "DOSA"), partial(add, user, "DOSA"),
        partial(add, user, "PANEER"), partial(add, other, "MINT"),
    )
    info = view(user)
    assert (quantities(info), info.version) == ({"DOSA": 2, "PANEER": 1}, 3)
    assert quantities(view(other)) == {"MINT": 1}


# REST


def browser(**profile):
    client = TestClient(
        app, base_url="https://testserver", headers={"Sec-Fetch-Site": "same-origin"}
    )
    account = {
        "email": f"{uuid.uuid4().hex}@example.com", "password": "correct horse battery",
        "diet": "veg", "city": "Pune",
    }
    assert client.post("/api/auth/signup", json=account | profile).status_code == 201
    return client


def test_the_cart_endpoints():
    client = browser(budget=250)
    response = client.post("/api/cart/items", json={"dish_id": "dosa", "max_total": 400})
    assert (response.status_code, response.headers["cache-control"]) == (200, "no-store")
    assert response.json() == {
        "version": 1,
        "restaurant": {"restaurant_id": "K1", "name": "Test Kitchen"},
        "items": [
            {
                "dish_id": "DOSA", "name": "Dosa", "quantity": 1, "unit_price": 100,
                "line_total": 100, "veg_type": "veg", "jain_friendly": True, "spice_level": 2,
                "allergens": [],
            }
        ],
        "total": 100,
        "restrictions": {
            "max_total": 400, "vegetarian_only": False, "jain_only": False,
            "exclude_allergens": [],
        },
        "usual_budget": 250,
        "over_usual_budget": False,
        "eta_minutes": 10,
        "can_checkout": False,
        "problems": [
            {
                "code": "address_missing",
                "message": "Save a delivery address in the Twiggy Genie profile before ordering.",
                "dish_id": None,
            }
        ],
    }
    response = client.post("/api/cart/items", json={"dish_id": "CHICKEN"})
    assert (response.status_code, response.headers["cache-control"]) == (409, "no-store")
    assert response.json() == {
        "detail": "Chicken (CHICKEN): not vegetarian.", "code": "dish_not_allowed",
    }
    assert client.put("/api/cart/items/DOSA", json={"quantity": 4}).json()["total"] == 400
    response = client.put("/api/cart/items/DOSA", json={"quantity": 5})
    assert (response.status_code, response.json()["code"]) == (409, "over_limit")
    response = client.put("/api/cart/items/PANEER", json={"quantity": 0})
    assert (response.status_code, response.json()["code"]) == (404, "item_not_in_cart")


def test_users_can_revise_their_limits_on_the_website():
    client = browser(address="1 MG Road")
    client.post("/api/cart/items", json={"dish_id": "DOSA", "quantity": 3, "max_total": 300})
    # A stricter limit is stored although the cart no longer fits. It says so.
    result = client.patch("/api/cart", json={"max_total": 200, "exclude_allergens": ["Soya"]})
    assert result.status_code == 200
    assert result.json()["restrictions"]["exclude_allergens"] == ["soy"]
    assert [problem["code"] for problem in result.json()["problems"]] == ["over_limit"]
    # null removes the limit. What was not sent stays.
    result = client.patch("/api/cart", json={"max_total": None}).json()
    assert result["restrictions"]["max_total"] is None
    assert (result["restrictions"]["exclude_allergens"], result["can_checkout"]) == (["soy"], True)
    for wrong in ({"vegetarian_only": None}, {"max_total": -1}, {"total": 1}):
        assert client.patch("/api/cart", json=wrong).status_code == 422
    result = client.delete("/api/cart").json()
    assert (result["items"], result["restrictions"]["exclude_allergens"]) == ([], [])
