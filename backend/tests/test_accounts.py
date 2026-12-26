"""Unit tests for accounts. They need no database."""

import logging

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr, TypeAdapter, ValidationError
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError

from app import auth, db, routes
from app.main import app
from app.models import ALLERGENS
from app.profiles import (
    AllergensField,
    CityField,
    EvaluationRequest,
    ProfileUpdate,
    SignupRequest,
)

PASSWORD = "correct horse battery"
SIGNUP = {"email": "asha@example.com", "password": PASSWORD, "diet": "veg", "city": "Pune"}
SAME_ORIGIN = {"Sec-Fetch-Site": "same-origin"}
CHANGES = [
    ("POST", "/api/auth/signup"),
    ("POST", "/api/auth/login"),
    ("POST", "/api/auth/logout"),
    ("POST", "/api/auth/mcp-token"),
    ("PATCH", "/api/profile"),
]


def browser(headers=SAME_ORIGIN):
    return TestClient(app, base_url="https://testserver", headers=headers)


@pytest.fixture
def client(monkeypatch):
    """A browser on our own website. Connecting to the database fails the test."""

    def connect():
        pytest.fail("the database was used")

    engine = create_engine("postgresql+psycopg://", creator=connect)
    monkeypatch.setattr(db, "get_engine", lambda: engine)
    return browser()


# Profile values


@pytest.mark.parametrize(
    ("given", "stored"),
    [
        ("veg", "veg"),
        ("jain", "jain"),
        ("eggetarian", "eggetarian"),
        ("nonveg", "nonveg"),
        (" Vegetarian ", "veg"),
        ("NON-VEG", "nonveg"),
        ("Non Vegetarian", "nonveg"),
        ("Eggitarian", "eggetarian"),
    ],
)
def test_diets_are_normalized(given, stored):
    assert EvaluationRequest(diet=given, city="Pune").diet == stored


@pytest.mark.parametrize("diet", ["vegan", "egg", "", "veg or nonveg", None, 1, ["veg"], {}])
def test_a_diet_that_cannot_be_enforced_is_refused(diet):
    with pytest.raises(ValidationError):
        EvaluationRequest(diet=diet, city="Pune")


@pytest.mark.parametrize(
    ("given", "stored"),
    [
        ([], []),
        (list(ALLERGENS), sorted(ALLERGENS)),
        (["Peanuts", "PEANUT", " groundnut "], ["peanut"]),
        (["Tree Nuts", "tree-nut"], ["tree_nut"]),
        (["nuts"], ["peanut", "tree_nut"]),
        (["nuts", "peanut"], ["peanut", "tree_nut"]),
        (["Milk", "eggs", "Soya"], ["dairy", "egg", "soy"]),
        # Unknown ones stay, and stay different from every known one.
        (["Sesame", "peanut"], ["peanut", "sesame"]),
        (["mustard seeds"], ["mustard_seeds"]),
        (["peanut, soy"], ["peanut,_soy"]),
        (["मूंगफली"], ["मूंगफली"]),
    ],
)
def test_allergens_are_normalized_but_never_dropped(given, stored):
    result = TypeAdapter(AllergensField).validate_python(given)
    assert result == stored
    assert all(result) and len(result) >= bool(given)


@pytest.mark.parametrize(
    "allergens",
    [[""], ["peanut", "  "], ["-_-"], ["123"], [None], [1], "peanut", None, ["a\x00"], ["a" * 101],
     ["peanut"] * 51],
)
def test_malformed_allergens_are_refused(allergens):
    with pytest.raises(ValidationError):
        TypeAdapter(AllergensField).validate_python(allergens)


@pytest.mark.parametrize(
    ("given", "stored"),
    [
        ("Bengaluru", "Bengaluru"),
        ("  bangalore ", "Bengaluru"),
        ("MUMBAI", "Mumbai"),
        ("New Delhi", "Delhi"),
        ("Navi Mumbai", "Navi Mumbai"),  # another city, so not changed
        ("Kochi", "Kochi"),
    ],
)
def test_cities_are_normalized(given, stored):
    assert TypeAdapter(CityField).validate_python(given) == stored


@pytest.mark.parametrize(
    ("body", "budget"),
    [({}, None), ({"budget": None}, None), ({"budget": 0}, 0), ({"budget": 500}, 500),
     ({"budget": 500.0}, 500), ({"budget": 2_147_483_647}, 2_147_483_647)],
)
def test_a_missing_budget_and_a_zero_budget_are_different(body, budget):
    evaluation = EvaluationRequest(diet="veg", city="Pune", **body)
    for request in (evaluation, SignupRequest(**SIGNUP, **body)):
        assert request.budget == budget and type(request.budget) is type(budget)


def test_only_optional_details_can_be_left_out():
    signup = SignupRequest(**SIGNUP)
    assert (signup.allergens, signup.address, signup.budget) == ([], None, None)
    assert EvaluationRequest(diet="veg", city="Pune").allergens == []
    for name in SIGNUP:
        with pytest.raises(ValidationError):
            SignupRequest(**{key: value for key, value in SIGNUP.items() if key != name})


@pytest.mark.parametrize("budget", [-1, 499.5, True, "lots", 2_147_483_648, float("inf")])
def test_invalid_budgets_are_refused(budget):
    with pytest.raises(ValidationError):
        EvaluationRequest(diet="veg", city="Pune", budget=budget)


def test_profile_updates_tell_null_from_not_sent():
    assert ProfileUpdate().model_dump(exclude_unset=True) == {}
    cleared = ProfileUpdate(address=None, budget=None).model_dump(exclude_unset=True)
    assert cleared == {"address": None, "budget": None}


# Refused requests


@pytest.mark.parametrize(
    "body",
    [
        {"diet": None},
        {"city": None},
        {"allergens": None},
        {"budget": -5},
        {"address": ""},
        {"user_id": "3f0c0c5e-0000-4000-8000-000000000000"},
        {"id": "3f0c0c5e-0000-4000-8000-000000000000"},
        {"email": "other@example.com"},
        {"password_hash": "x"},
        {"purpose": "mcp"},
        {"created_at": "2026-01-01T00:00:00Z"},
    ],
)
def test_profile_updates_refuse_protected_and_invalid_fields(client, body):
    client.cookies.set(routes.SESSION_COOKIE, "some-token")
    assert client.patch("/api/profile", json=body).status_code == 422


@pytest.mark.parametrize(
    "changes",
    [
        {"password": "hunter2"},
        {"password": PASSWORD * 10},
        {"password": [PASSWORD]},
        {"password": PASSWORD, "email": "not-an-email"},
        {"password": PASSWORD, "email": None},
        {"password": PASSWORD, "email": f"{'a' * 250}@example.com"},
        {"password": PASSWORD, "email": "a\x00@example.com"},
        {"password": PASSWORD, "diet": "vegan"},
        {"password": PASSWORD, "is_admin": True},
    ],
)
@pytest.mark.parametrize("path", ["/api/auth/signup", "/api/auth/login"])
def test_validation_errors_never_repeat_submitted_values(client, caplog, path, changes):
    body = {**SIGNUP, **changes}
    if path.endswith("login") and "diet" in changes:
        body.pop("email")
    with caplog.at_level(logging.DEBUG):
        response = client.post(path, json=body)
    assert response.status_code == 422
    for problem in response.json()["detail"]:
        assert set(problem) == {"type", "loc", "msg"}
    for secret in ("hunter2", PASSWORD, "asha@example.com", "not-an-email", "vegan"):
        assert secret not in response.text + caplog.text


@pytest.mark.parametrize(
    ("content", "status"),
    [
        (f'{{"password": "{PASSWORD}"', 422),
        (f'["{PASSWORD}"]', 422),
        (f'"{PASSWORD}"', 422),
        (b"", 422),
        (b'{"password": "\xff' + PASSWORD.encode() + b'"}', 400),
        ("[" * 100_000, 400),
        ('{"budget": ' + "9" * 5000 + "}", 400),
    ],
)
@pytest.mark.parametrize("path", ["/api/auth/signup", "/api/eval/token"])
def test_malformed_bodies_are_refused_safely(client, path, content, status):
    response = client.post(path, content=content, headers={"Content-Type": "application/json"})
    assert response.status_code == status
    assert PASSWORD not in response.text


# CSRF protection and cookies


@pytest.mark.parametrize(("method", "path"), CHANGES)
@pytest.mark.parametrize(
    "headers",
    [
        {"Sec-Fetch-Site": "cross-site", "Origin": "https://evil.example"},
        {"Sec-Fetch-Site": "same-site", "Origin": "https://other.testserver"},
        {"Sec-Fetch-Site": "none"},
        {"Origin": "https://evil.example"},
        {"Origin": "https://testserver"},  # an old browser: refused, but safe
        {},
    ],
    ids=["cross-site", "same-site", "none", "foreign origin only", "own origin only", "neither"],
)
def test_changes_from_elsewhere_are_refused(client, method, path, headers):
    outsider = browser(headers)
    outsider.cookies.set(routes.SESSION_COOKIE, "some-token")
    assert outsider.request(method, path, json=SIGNUP).status_code == 403


@pytest.mark.parametrize("headers", [{}, {"Origin": "https://testserver"}])
def test_changes_from_our_own_pages_are_accepted(client, headers):
    # Without a cookie, logging out does not need the database.
    response = client.post("/api/auth/logout", headers=headers)
    assert response.status_code == 204


def test_reading_needs_no_csrf_header(client):
    del client.headers["Sec-Fetch-Site"]
    assert client.get("/api/profile").status_code == 401


def test_other_websites_get_no_cors_permission(client):
    headers = {"Origin": "https://evil.example", "Access-Control-Request-Method": "PATCH"}
    response = client.options("/api/profile", headers=headers)
    assert response.status_code == 405
    assert not [name for name in response.headers if name.startswith("access-control-")]


# Passwords


def test_passwords_are_hashed_with_argon2id_and_a_random_salt():
    first, second = (auth.hash_password(SecretStr(PASSWORD)) for _ in range(2))
    assert first.startswith("$argon2id$v=19$m=19456,t=2,p=1$")
    assert first != second and PASSWORD not in first
    assert auth.password_matches(SecretStr(PASSWORD), first)
    assert not auth.password_matches(SecretStr(PASSWORD + " "), first)


def test_a_user_without_a_password_never_matches_but_costs_the_same_work(monkeypatch):
    calls = []
    real = auth._hasher

    class Recorder:
        def verify(self, password_hash, password):
            calls.append(password_hash)
            return real.verify(password_hash, password)

    # Even the password behind the replacement hash must not be accepted.
    monkeypatch.setattr(auth, "_UNUSED_HASH", real.hash(PASSWORD))
    monkeypatch.setattr(auth, "_hasher", Recorder())
    assert not auth.password_matches(SecretStr(PASSWORD), None)
    assert calls == [auth._UNUSED_HASH]


# Database failures


def test_database_failures_are_reported_without_details(client, monkeypatch, caplog):
    secret = 'connection to "ep-secret.neon.tech" failed for user "secret_user"'

    def broken():
        raise OperationalError(f"SELECT '{PASSWORD}'", None, Exception(secret))

    monkeypatch.setattr(routes, "transaction", broken)
    with caplog.at_level(logging.DEBUG):
        response = client.post("/api/eval/token", json={"diet": "veg", "city": "Pune"})
    assert response.status_code == 503
    assert response.json() == {"detail": "The service is temporarily unavailable"}
    assert "Database failure: the connection failed" in caplog.text
    for text in ("secret", PASSWORD):
        assert text not in response.text + caplog.text


def test_a_missing_connection_string_is_a_503():
    db.get_engine.cache_clear()
    response = browser().post("/api/eval/token", json={"diet": "veg", "city": "Pune"})
    assert response.status_code == 503
