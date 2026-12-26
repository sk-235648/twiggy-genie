"""Unit tests for the order simulator and confirmations. No database needed."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.orders import fingerprint, timeline
from test_cart import line, loaded, user

START = datetime(2026, 12, 27, 12, 0, tzinfo=UTC)


def after(seconds):
    return START + timedelta(seconds=seconds)


def test_changes_must_come_from_our_own_website():
    client = TestClient(app)
    for path in ("/api/orders/preview", "/api/orders", "/api/orders/ORD-1/cancel"):
        for headers in ({}, {"Sec-Fetch-Site": "cross-site"}):
            assert client.post(path, headers=headers).status_code == 403


# Simulator


@pytest.mark.parametrize(
    ("seconds", "status", "next_update"),
    [
        (-1, "PLACED", 30),  # clocks can differ slightly
        (0, "PLACED", 30),
        (29.9, "PLACED", 30),
        (30, "ACCEPTED", 90),
        (89.9, "ACCEPTED", 90),
        (90, "PREPARING", 150),
        (150, "OUT_FOR_DELIVERY", 240),
        (239.9, "OUT_FOR_DELIVERY", 240),
        (240, "DELIVERED", None),
        (86_400, "DELIVERED", None),
    ],
)
def test_the_status_follows_from_the_time(seconds, status, next_update):
    history, next_update_at = timeline(START, None, after(seconds))
    assert history[-1].status == status
    assert next_update_at == (None if next_update is None else after(next_update))
    order = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
    assert [change.status for change in history] == order[: order.index(status) + 1]
    assert [change.at for change in history] == sorted(change.at for change in history)


@pytest.mark.parametrize(("seconds", "before"), [(0, ["PLACED"]), (45, ["PLACED", "ACCEPTED"])])
def test_a_cancelled_order_stays_cancelled(seconds, before):
    for now in (seconds, 100, 86_400):
        history, next_update_at = timeline(START, after(seconds), after(now))
        assert [change.status for change in history] == [*before, "CANCELLED"]
        assert history[-1].at == after(seconds)
        assert next_update_at is None


# Fingerprint


def example(profile=None, restrictions=None, version=1, lines=None):
    person = {
        "id": uuid.UUID(int=1), "address": "1 MG Road", "diet": "veg", "allergens": ["soy"],
        "budget": 500,
    }
    cart = loaded(*(lines or [line(2), line(1, id="D2")]), **restrictions or {})
    cart.row.version = version
    return fingerprint(user(**person | (profile or {})), cart)


def test_the_fingerprint_covers_everything_the_user_agrees_to():
    changed = [
        example(profile=change)
        for change in (
            {"id": uuid.UUID(int=2)}, {"city": "Delhi"}, {"address": None},
            {"address": "2 MG Road"}, {"diet": "jain"}, {"allergens": []},
            {"allergens": ["soy", "egg"]}, {"budget": None}, {"budget": 0},
        )
    ]
    changed += [
        example(restrictions=change)
        for change in (
            {"max_total": 300}, {"max_total": 301}, {"vegetarian_only": True},
            {"jain_only": True}, {"exclude_allergens": ["peanut"]},
        )
    ]
    changed += [
        example(version=2),
        example(lines=[line(2)]),
        example(lines=[line(1), line(2, id="D2")]),
        example(lines=[line(2, id="D3"), line(1, id="D2")]),
        example(lines=[line(2, price=50), line(1, id="D2", price=200)]),  # the same total
        example(lines=[line(2, place="K2"), line(1, id="D2", place="K2")]),
    ]
    assert len({example(), *changed}) == 1 + len(changed)


def test_the_fingerprint_does_not_depend_on_order():
    turned = example(lines=[line(1, id="D2"), line(2)], profile={"allergens": ["soy"]})
    assert turned == example()
    assert example(profile={"allergens": ["egg", "soy"]}) == example(
        profile={"allergens": ["soy", "egg"]}
    )
