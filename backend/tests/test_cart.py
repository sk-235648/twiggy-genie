"""Unit tests for the cart rules. No database needed."""

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app import cart, models
from app.cart import CartChange, CommerceError, Line, LoadedCart, OrderRestrictions
from app.catalogue import CITY_CENTRES, travel_minutes
from app.main import app
from app.models import Dish, Restaurant, User

PLACES = {
    id_: Restaurant(
        id=id_, name=f"Kitchen {id_}", city=city, is_open=is_open,
        lat=CITY_CENTRES[city][0], lng=CITY_CENTRES[city][1] + 0.05,
    )
    for id_, city, is_open in (
        ("K1", "Pune", True), ("K2", "Pune", True), ("K3", "Pune", False), ("K4", "Delhi", True),
    )
}


def line(quantity=1, place="K1", **dish):
    values = {
        "id": "D1", "name": "Dish", "veg_type": "veg", "jain_friendly": True, "allergens": [],
        "price": 100, "prep_minutes": 10, "spice_level": 1,
    }
    return Line(Dish(**values | dish), PLACES[place], quantity)


def loaded(*lines, **restrictions):
    row = models.Cart(version=1, max_total=None, vegetarian_only=False, jain_only=False)
    row.exclude_allergens = []
    for name, value in restrictions.items():
        setattr(row, name, value)
    return LoadedCart(row, list(lines))


def user(**profile):
    return User(**{"city": "Pune", "diet": "nonveg", "allergens": [], "budget": None} | profile)


def codes(problems):
    return [problem.code for problem in problems]


# Dishes


PEANUT = {"allergens": ["peanut"]}
EGG = {"veg_type": "egg", "jain_friendly": False}
CHICKEN = {"veg_type": "nonveg", "jain_friendly": False}
ONION = {"jain_friendly": False}


@pytest.mark.parametrize(
    ("dish", "profile", "restrictions", "reason"),
    [
        # The profile alone
        (PEANUT, {"allergens": ["peanut"]}, {}, "contains peanut"),
        (CHICKEN, {"diet": "veg"}, {}, "not vegetarian"),
        (EGG, {"diet": "veg"}, {}, "not vegetarian"),
        (ONION, {"diet": "jain"}, {}, "not Jain-friendly"),
        (CHICKEN, {"diet": "eggetarian"}, {}, "not eggetarian"),
        (EGG, {"allergens": ["egg"]}, {}, "contains egg"),  # its allergen list omits egg
        ({}, {"allergens": ["sesame"]}, {}, "no information about sesame"),
        # Stricter for this order
        (CHICKEN, {}, {"vegetarian_only": True}, "not vegetarian"),
        (EGG, {"diet": "eggetarian"}, {"vegetarian_only": True}, "not vegetarian"),
        (ONION, {"diet": "veg"}, {"jain_only": True}, "not Jain-friendly"),
        (PEANUT, {}, {"exclude_allergens": ["peanut"]}, "contains peanut"),
        ({}, {}, {"exclude_allergens": ["sesame"]}, "no information about sesame"),
        # Restrictions for the order never replace the profile
        (CHICKEN, {"diet": "veg"}, {"exclude_allergens": ["soy"]}, "not vegetarian"),
        (ONION, {"diet": "jain"}, {"vegetarian_only": True}, "not Jain-friendly"),
        (PEANUT, {"allergens": ["peanut"]}, {"exclude_allergens": ["soy"]}, "contains peanut"),
        # The same reason from both is named once
        (CHICKEN, {"diet": "veg"}, {"vegetarian_only": True}, "not vegetarian"),
        # Allowed
        (EGG, {"diet": "eggetarian"}, {}, None),
        (CHICKEN, {"allergens": ["peanut"]}, {"exclude_allergens": ["soy"]}, None),
        ({}, {"diet": "jain", "allergens": ["peanut"]}, {"jain_only": True}, None),
    ],
)
def test_dishes_are_checked_against_profile_and_order(dish, profile, restrictions, reason):
    problems = cart.find_problems(user(**profile), loaded(line(**dish), **restrictions))
    if reason is None:
        assert problems == []
    else:
        [problem] = problems
        assert (problem.code, problem.dish_id) == ("dish_not_allowed", "D1")
        assert problem.message == f"Dish (D1): {reason}."


# Restaurants, limits and delivery


def test_restaurants_must_be_open_and_in_the_same_city():
    assert codes(cart.find_problems(user(), loaded(line(place="K3")))) == ["restaurant_closed"]
    assert codes(cart.find_problems(user(), loaded(line(place="K4")))) == ["other_city"]
    two = loaded(line(), line(id="D2", place="K2"))
    assert codes(cart.find_problems(user(), two)) == ["different_restaurant"]
    # The reason that a dish can never be ordered comes first.
    two = loaded(line(), line(id="D2", place="K2", **PEANUT))
    assert codes(cart.find_problems(user(allergens=["peanut"]), two)) == [
        "dish_not_allowed", "different_restaurant",
    ]


@pytest.mark.parametrize(
    ("max_total", "problems"),
    [(None, []), (300, []), (299, ["over_limit"]), (0, ["over_limit"])],
)
def test_the_limit_is_for_the_whole_order_and_inclusive(max_total, problems):
    full = loaded(line(2), line(1, id="D2"), max_total=max_total)
    assert full.total == 300
    # The usual budget never blocks an order. Only an explicit limit does.
    assert codes(cart.find_problems(user(budget=1), full)) == problems


def test_only_registered_users_need_an_address():
    ready = loaded(line())
    registered = {"email": "someone@example.com", "password_hash": "x"}
    assert cart.find_checkout_problems(user(), ready) == []
    assert codes(cart.find_checkout_problems(user(**registered), ready)) == ["address_missing"]
    assert cart.find_checkout_problems(user(**registered, address="1 MG Road"), ready) == []
    assert codes(cart.find_checkout_problems(user(), loaded())) == ["cart_empty"]


def test_the_estimate_uses_the_slowest_dish():
    travel = travel_minutes(PLACES["K1"], CITY_CENTRES["Pune"])
    assert travel > 0
    both = loaded(line(prep_minutes=10), line(5, id="D2", prep_minutes=35))
    assert cart.eta_minutes(user(), both) == travel + 35
    for impossible in (loaded(), loaded(line(place="K3")), loaded(line(place="K4"))):
        assert cart.eta_minutes(user(), impossible) is None


# Restrictions of an order


def test_restrictions_can_only_be_added():
    row = loaded().row
    cart.add_restrictions(
        row, OrderRestrictions(max_total=300, vegetarian_only=True, exclude_allergens=["Peanuts"])
    )
    cart.add_restrictions(row, OrderRestrictions(exclude_allergens=["soy"]))
    # Leaving something out, or sending a default, changes nothing.
    cart.add_restrictions(
        row,
        OrderRestrictions(
            max_total=None, vegetarian_only=False, jain_only=False, exclude_allergens=[]
        ),
    )
    assert (row.max_total, row.vegetarian_only, row.jain_only) == (300, True, False)
    assert row.exclude_allergens == ["peanut", "soy"]
    with pytest.raises(CommerceError) as caught:
        cart.add_restrictions(row, OrderRestrictions(max_total=301))
    assert (caught.value.code, row.max_total) == ("limit_locked", 300)
    cart.add_restrictions(row, OrderRestrictions(max_total=0))
    assert row.max_total == 0


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        ({"mode": "set"}, "needs a quantity"),
        ({"quantity": 0}, "quantity 0 removes dish_id"),
        ({"quantity": 0, "mode": "set", "replace_dish_id": "D2"}, "quantity 0 removes dish_id"),
        ({"quantity": 0, "mode": "set", "start_new_cart": True}, "quantity 0 removes dish_id"),
        ({"replace_dish_id": "D2", "start_new_cart": True}, "not both"),
        ({"replace_dish_id": " d1 "}, "are the same dish"),
        ({"jain_only": True, "lift_restrictions": ["jain_only"]}, "at the same time"),
        ({"lift_restrictions": ["allergens"]}, "Input should be 'max_total'"),
        ({"quantity": 51}, "less than or equal to 50"),
        ({"quantity": -1}, "greater than or equal to 0"),
        ({"quantity": 1.5}, "valid integer"),
        ({"quantity": True}, "must be a number"),
        ({"max_total": -1}, "greater than or equal to 0"),
        # Nothing that only the server may decide is accepted.
        ({"price": 1}, "Extra inputs"),
        ({"total": 1}, "Extra inputs"),
        ({"user_id": "someone-else"}, "Extra inputs"),
        ({"confirmed": True}, "Extra inputs"),
    ],
)
def test_contradictory_and_invalid_changes_are_refused(change, problem):
    with pytest.raises(ValidationError, match=problem):
        CartChange(dish_id="D1", **change)


# Endpoints


def test_changes_must_come_from_our_own_website():
    client = TestClient(app)
    for method, path in (
        ("POST", "/api/cart/items"), ("PUT", "/api/cart/items/D1"), ("PATCH", "/api/cart"),
        ("DELETE", "/api/cart"),
    ):
        for headers in ({}, {"Sec-Fetch-Site": "cross-site"}):
            assert client.request(method, path, headers=headers).status_code == 403


def test_the_published_api_describes_errors_with_codes():
    schema = app.openapi()
    for path, methods in schema["paths"].items():
        if path.startswith(("/api/cart", "/api/orders")):
            for operation in methods.values():
                for status in ("404", "409"):
                    content = operation["responses"][status]["content"]["application/json"]
                    assert content["schema"]["$ref"].endswith("/CommerceProblem")
    problem = schema["components"]["schemas"]["CommerceProblem"]
    assert "confirmation_expired" in problem["properties"]["code"]["enum"]
