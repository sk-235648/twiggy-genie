"""Integration tests for checkout and orders, on the isolated PostgreSQL test database."""

import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from functools import partial

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app import cart, orders
from app.cart import CommerceError, OrderRestrictions
from app.main import app
from commerce import add, at_the_same_time, new_user, put, quantities, run, sql, view

pytestmark = pytest.mark.usefixtures("kitchens")


def refused(code, function, *arguments, **options):
    with pytest.raises(CommerceError) as caught:
        function(*arguments, **options)
    assert caught.value.code == code


def preview(user, **restrictions):
    return run(orders.preview, user, OrderRestrictions(**restrictions))


def place(user, confirmation_id):
    return run(orders.place, user, confirmation_id)


def order_count(user):
    return sql("SELECT count(*) FROM orders WHERE user_id = :id", id=user)[0][0]


def track(user, order_id=None):
    return run(orders.track, user, order_id)


def cancel(user, order_id):
    return run(orders.cancel, user, order_id)


def order_now(user, dish="DOSA", quantity=1):
    add(user, dish, quantity)
    return place(user, preview(user).confirmation_id).order


def let_time_pass(order_id, seconds):
    sql(
        "UPDATE orders SET placed_at = placed_at - make_interval(secs => :seconds) "
        "WHERE id = :id",
        id=order_id, seconds=seconds,
    )


# From the cart to the order


def test_an_order_is_a_permanent_copy_and_empties_the_cart():
    user = new_user(budget=600)
    add(user, "PANEER", 2, max_total=700, exclude_allergens=["soy"])
    add(user, "DOSA")
    shown = preview(user)
    assert (shown.total, shown.step, shown.steps, shown.eta_minutes) == (600, 1, 1, 20)
    assert shown.warnings == []  # exactly the usual budget
    assert shown.delivery.model_dump() == {"city": "Pune", "address": None}
    assert quantities(shown) == {"PANEER": 2, "DOSA": 1}

    result = place(user, shown.confirmation_id)
    assert result.status == "placed"
    order = result.order
    assert (order.status, order.total, order.can_cancel) == ("PLACED", 600, True)
    assert [(item.dish_id, item.quantity, item.line_total) for item in order.items] == [
        ("DOSA", 1, 100), ("PANEER", 2, 500),
    ]
    assert (order.estimated_delivery_at - order.placed_at).total_seconds() == 20 * 60
    info = view(user)
    assert (info.items, info.version, info.restrictions.max_total) == ([], 3, None)
    assert info.restrictions.exclude_allergens == []

    # The catalogue and the profile change, but the order does not.
    try:
        sql("UPDATE dishes SET price = 999, name = 'Renamed' WHERE id = 'PANEER'")
        sql("UPDATE restaurants SET name = 'Renamed', is_open = false WHERE id = 'K1'")
        sql("UPDATE users SET city = 'Delhi', address = 'Elsewhere' WHERE id = :id", id=user)
        later = track(user)
    finally:
        sql("UPDATE dishes SET price = 250, name = 'Paneer' WHERE id = 'PANEER'")
        sql("UPDATE restaurants SET name = 'Test Kitchen', is_open = true WHERE id = 'K1'")
    changing = {"status", "history", "next_update_at", "can_cancel"}
    assert later.model_dump(exclude=changing) == order.model_dump(exclude=changing)


def test_a_preview_checks_the_cart_and_can_only_make_it_stricter():
    user = new_user()
    before = add(user, "NOODLES", 2, max_total=400)
    refused("limit_locked", preview, user, max_total=1000)
    refused("over_limit", preview, user, max_total=299, exclude_allergens=["soy"])
    refused("dish_not_allowed", preview, user, exclude_allergens=["peanut"])
    assert view(user) == before
    assert preview(user, max_total=300).restrictions.max_total == 300
    refused("over_limit", add, user, "MINT")
    sql("UPDATE users SET allergens = '{peanut}' WHERE id = :id", id=user)
    refused("dish_not_allowed", preview, user)


def test_only_a_current_confirmation_of_the_same_user_works():
    user, other = new_user(), new_user()
    refused("cart_empty", preview, user)
    add(user, "DOSA")
    add(other, "DOSA")
    for invented in ("", "yes", "0" * 32):
        refused("confirmation_invalid", place, user, invented)
    theirs = preview(other).confirmation_id
    refused("confirmation_invalid", place, user, theirs)
    mine = preview(user).confirmation_id
    sql("UPDATE order_confirmations SET expires_at = now() WHERE id = :id", id=mine)
    refused("confirmation_expired", place, user, mine)
    assert order_count(user) == order_count(other) == 0
    # The other user is not affected by the attempts, and their ID stays theirs after use.
    assert place(other, theirs).status == "placed"
    refused("confirmation_invalid", place, user, theirs)


@pytest.mark.parametrize(
    "change", ["address", "diet", "allergens", "budget", "limit", "price", "cart"]
)
def test_any_change_makes_the_preview_useless(change):
    user = new_user()
    add(user, "MINT", 2)
    old = preview(user).confirmation_id
    profile = {"address": "'1 MG Road'", "diet": "'veg'", "allergens": "'{soy}'", "budget": "50"}
    if change in profile:
        sql(f"UPDATE users SET {change} = {profile[change]} WHERE id = :id", id=user)
    elif change == "limit":
        run(cart.set_restrictions, user, {"max_total": 5000})
    elif change == "price":
        sql("UPDATE dishes SET price = 2 WHERE id = 'MINT'")
    else:  # there and back again
        put(user, "MINT", 3)
        put(user, "MINT", 2)
    try:
        refused("confirmation_outdated", place, user, old)
        assert quantities(view(user)) == {"MINT": 2}
        assert order_count(user) == 0
        assert place(user, preview(user).confirmation_id).status == "placed"
    finally:
        sql("UPDATE dishes SET price = 1 WHERE id = 'MINT'")


def test_placing_checks_every_rule_again():
    """These changes are not visible in the fingerprint, so only the second check finds them."""
    user = new_user(allergens=["soy"])
    add(user, "IDLI", exclude_allergens=["dairy"])
    ready = preview(user).confirmation_id
    try:
        sql("UPDATE dishes SET allergens = '{soy}' WHERE id = 'IDLI'")
        refused("dish_not_allowed", place, user, ready)
        sql("UPDATE dishes SET allergens = '{dairy}' WHERE id = 'IDLI'")
        refused("dish_not_allowed", place, user, ready)
        sql("UPDATE dishes SET allergens = '{}' WHERE id = 'IDLI'")
        sql("UPDATE restaurants SET is_open = false WHERE id = 'K2'")
        refused("restaurant_closed", place, user, ready)
        assert order_count(user) == 0
    finally:
        sql("UPDATE dishes SET allergens = '{}' WHERE id = 'IDLI'")
        sql("UPDATE restaurants SET is_open = true WHERE id = 'K2'")
    # Nothing was used up by the failures.
    assert place(user, ready).status == "placed"


# Above ₹2,000


def test_2000_needs_one_confirmation_and_2001_needs_two():
    user = new_user()
    add(user, "FEAST", 2)
    shown = preview(user)
    assert (shown.total, shown.steps) == (2000, 1)
    assert place(user, shown.confirmation_id).status == "placed"

    add(user, "FEAST", 2)
    add(user, "MINT")
    first = preview(user)
    assert (first.total, first.step, first.steps) == (2001, 1, 2)
    assert "two separate confirmations" in first.warnings[0]
    again = preview(user)
    assert again.step == 1  # looking twice is not an approval
    for _ in range(2):  # repeating the first approval is not a second one
        result = place(user, first.confirmation_id)
        assert (result.status, result.order) == ("second_confirmation_required", None)
    assert place(user, again.confirmation_id).status == "second_confirmation_required"
    assert order_count(user) == 1

    second = preview(user)
    assert second.step == 2
    assert second.confirmation_id not in (first.confirmation_id, again.confirmation_id)
    order = place(user, second.confirmation_id).order
    assert (order.total, order_count(user)) == (2001, 2)
    refused("confirmation_outdated", place, user, first.confirmation_id)


def test_a_first_approval_ends_with_time_or_any_change():
    user = new_user()
    add(user, "FEAST", 3)
    first = preview(user).confirmation_id
    place(user, first)
    sql("UPDATE order_confirmations SET expires_at = now() WHERE id = :id", id=first)
    refused("confirmation_expired", place, user, first)
    fresh = preview(user)
    assert fresh.step == 1

    place(user, fresh.confirmation_id)
    second = preview(user)
    assert second.step == 2
    put(user, "FEAST", 4)
    refused("confirmation_outdated", place, user, second.confirmation_id)
    refused("confirmation_outdated", place, user, fresh.confirmation_id)
    assert preview(user).step == 1
    assert order_count(user) == 0


# Never two orders, never half an order


def test_simultaneous_and_repeated_requests_create_one_order(kitchens):
    user = new_user()
    add(user, "DOSA", 2)
    first, second = preview(user).confirmation_id, preview(user).confirmation_id
    assert first != second
    # Two valid previews of the same cart, used at the same time and several times each
    results = at_the_same_time(
        kitchens, *(partial(place, user, id_) for id_ in (first, second, first, second, first))
    )
    placed = [result for result in results if not isinstance(result, CommerceError)]
    assert len({result.order.order_id for result in placed}) == 1
    assert {e.code for e in results if isinstance(e, CommerceError)} == {"confirmation_outdated"}
    assert len(placed) in (2, 3)
    assert order_count(user) == 1

    # A retry gets the same order, even after the confirmation has expired. The new cart
    # is not touched.
    sql("UPDATE order_confirmations SET expires_at = now() WHERE user_id = :id", id=user)
    add(user, "MINT")
    for id_ in (first, second):
        if id_ == sql("SELECT confirmation_id FROM orders WHERE user_id = :id", id=user)[0][0]:
            assert place(user, id_).order.order_id == placed[0].order.order_id
        else:
            refused("confirmation_expired", place, user, id_)
    assert (order_count(user), quantities(view(user))) == (1, {"MINT": 1})


def test_an_order_waits_for_a_profile_change_and_then_uses_it(kitchens):
    user = new_user()
    add(user, "NOODLES")
    ready = preview(user).confirmation_id
    with ThreadPoolExecutor(1) as pool, kitchens.connect() as watcher:
        # Inside one transaction, PostgreSQL would keep showing the same activity.
        watcher.execution_options(isolation_level="AUTOCOMMIT")
        with kitchens.begin() as changing:
            changing.execute(
                text("UPDATE users SET allergens = '{peanut}' WHERE id = :id"), {"id": user}
            )
            pid = changing.scalar(text("SELECT pg_backend_pid()"))
            attempt = pool.submit(place, user, ready)
            # The order has read the old profile and now waits for the lock.
            waiting = text(
                "SELECT count(*) FROM pg_stat_activity WHERE :pid = ANY(pg_blocking_pids(pid))"
            )
            deadline = time.monotonic() + 30
            while not watcher.scalar(waiting, {"pid": pid}):
                assert time.monotonic() < deadline and not attempt.done()
        with pytest.raises(CommerceError) as caught:
            attempt.result(timeout=60)
    assert caught.value.code == "confirmation_outdated"
    assert order_count(user) == 0


def test_a_failure_in_the_middle_saves_nothing(monkeypatch):
    user = new_user()
    before = add(user, "DOSA", 2, max_total=500)
    ready = preview(user).confirmation_id
    save = cart.save

    def fail_after_writing(session, *arguments):
        save(session, *arguments)  # the order and the empty cart are already written
        assert session.connection().exec_driver_sql("SELECT count(*) FROM orders").scalar() > 0
        raise RuntimeError("the server stopped")

    with monkeypatch.context() as patch:
        patch.setattr(cart, "save", fail_after_writing)
        with pytest.raises(RuntimeError):
            place(user, ready)
    assert order_count(user) == 0
    assert view(user) == before
    assert place(user, ready).status == "placed"  # so trying again is safe


def test_the_database_itself_refuses_a_second_order_for_a_confirmation():
    user = new_user()
    order = order_now(user)
    with pytest.raises(IntegrityError) as caught:
        sql(
            "INSERT INTO orders SELECT 'ORD-2', user_id, confirmation_id, restaurant_id, "
            "restaurant_name, city, address, total, eta_minutes, placed_at, cancelled_at "
            "FROM orders WHERE id = :id",
            id=order.order_id,
        )
    assert caught.value.orig.diag.constraint_name == "uq_orders_confirmation_id"


# After the order


def test_status_and_cancellation_follow_the_clock(kitchens):
    user = new_user()
    order_id = order_now(user).order_id
    let_time_pass(order_id, 31)
    info = track(user, order_id)
    assert (info.status, info.can_cancel) == ("ACCEPTED", True)
    # Two clicks at the same time are one cancellation.
    first, second = at_the_same_time(
        kitchens, partial(cancel, user, order_id), partial(cancel, user, order_id)
    )
    assert first == second
    assert (first.status, first.can_cancel, first.estimated_delivery_at) == (
        "CANCELLED", False, None,
    )
    assert cancel(user, order_id) == first
    let_time_pass(order_id, 300)
    assert track(user).status == "CANCELLED"

    late = order_now(user).order_id
    let_time_pass(late, 91)
    assert track(user).status == "PREPARING"  # by default the latest order
    refused("cancellation_closed", cancel, user, late)
    let_time_pass(late, 150)
    info = track(user, late)
    assert (info.status, info.next_update_at) == ("DELIVERED", None)
    refused("cancellation_closed", cancel, user, late)
    assert [order.order_id for order in run(orders.list_orders, user).orders] == [late, order_id]


def test_other_users_orders_look_unknown():
    owner, other = new_user(), new_user()
    order_id = order_now(owner).order_id
    refused("order_not_found", track, other)
    for function in (track, cancel):
        refused("order_not_found", function, other, order_id)
        refused("order_not_found", function, other, "ORD-0000000000")
    assert run(orders.list_orders, other).orders == []
    assert track(owner, order_id).status != "CANCELLED"


# REST


def test_the_order_endpoints_from_signup_to_cancellation():
    client = TestClient(
        app, base_url="https://testserver", headers={"Sec-Fetch-Site": "same-origin"}
    )
    for method, path in (("GET", "/api/cart"), ("GET", "/api/orders"), ("DELETE", "/api/cart")):
        assert client.request(method, path).status_code == 401
    account = {
        "email": f"{uuid.uuid4().hex}@example.com", "password": "correct horse battery",
        "diet": "veg", "city": "Pune", "budget": 50,
    }
    assert client.post("/api/auth/signup", json=account).status_code == 201
    client.post("/api/cart/items", json={"dish_id": "DOSA"})
    response = client.post("/api/orders/preview")
    assert (response.status_code, response.json()["code"]) == (409, "address_missing")
    client.patch("/api/profile", json={"address": "1 MG Road"})

    shown = client.post("/api/orders/preview").json()
    assert shown["delivery"] == {"city": "Pune", "address": "1 MG Road"}
    assert "usual budget of ₹50" in shown["warnings"][0]
    for body, status in (({}, 422), ({"confirmation_id": "x"}, 409),
                         ({"confirmation_id": shown["confirmation_id"], "total": 1}, 422)):
        assert client.post("/api/orders", json=body).status_code == status
    answer = client.post("/api/orders", json={"confirmation_id": shown["confirmation_id"]})
    assert (answer.status_code, answer.json()["status"]) == (200, "placed")
    order = answer.json()["order"]
    path = f"/api/orders/{order['order_id'].lower()}"
    assert client.get(path).json()["items"] == order["items"]
    assert client.get("/api/orders").json()["orders"][0]["order_id"] == order["order_id"]
    response = client.post(f"{path}/cancel")
    assert (response.status_code, response.json()["status"]) == (200, "CANCELLED")
    response = client.get("/api/orders/ORD-1")
    assert (response.status_code, response.json()) == (
        404, {"detail": "There is no such order.", "code": "order_not_found"},
    )
