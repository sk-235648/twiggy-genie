"""Integration tests for accounts and tokens, on the isolated PostgreSQL test database."""

import hashlib
import logging
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

import pytest
from alembic import command
from fastapi.testclient import TestClient
from psycopg.errors import LockNotAvailable
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, OperationalError

from app import auth, db
from app.main import app
from app.routes import SESSION_COOKIE
from database import migrate, temporary_schema

PASSWORD = "correct horse battery"
EVALUATION = {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}


@pytest.fixture(scope="module", autouse=True)
def database(test_url):
    """All tests share one schema. Each creates its own users."""
    with temporary_schema(test_url, connections=2) as engine, pytest.MonkeyPatch.context() as patch:
        migrate(engine, command.upgrade, "head")
        patch.setattr(db, "get_engine", lambda: engine)
        yield


def browser():
    """A new browser on our own website, with its own cookies."""
    return TestClient(
        app, base_url="https://testserver", headers={"Sec-Fetch-Site": "same-origin"}
    )


def new_email():
    return f"{uuid.uuid4().hex}@example.com"


def sign_up(client, **changes):
    body = {"email": new_email(), "password": PASSWORD, "diet": "veg", "city": "Pune", **changes}
    response = client.post("/api/auth/signup", json=body)
    assert response.status_code == 201
    return response


def evaluation_token(body=EVALUATION):
    """Call the endpoint as the evaluator does: no cookie, no browser headers."""
    response = TestClient(app).post("/api/eval/token", json=body)
    assert response.status_code == 200
    return response.json()["token"]


def user_for(token, purpose):
    with db.transaction() as session:
        return auth.find_user(session, token, purpose)


def sql(statement, **values):
    with db.transaction() as session:
        result = session.execute(text(statement), values)
        return result.all() if result.returns_rows else result.rowcount


def digest(token):
    return hashlib.sha256(token.encode()).digest()


# Signup, login and sessions


def test_signup_logs_in_with_a_protected_cookie():
    client = browser()
    email = new_email()
    response = sign_up(
        client, email=f" {email.upper()} ", diet="Jain", allergens=["Milk"], address="1 MG Road",
        budget=0,
    )
    profile = {
        "email": email, "city": "Pune", "address": "1 MG Road", "diet": "jain",
        "allergens": ["dairy"], "budget": 0,
    }
    assert response.json() == profile
    assert response.headers["cache-control"] == "no-store"
    attributes = response.headers["set-cookie"].split("; ")[1:]
    assert sorted(attributes) == [
        "HttpOnly", "Max-Age=604800", "Path=/", "SameSite=lax", "Secure",
    ]
    response = client.get("/api/profile")
    assert response.json() == profile
    assert response.headers["cache-control"] == "no-store"


def test_a_taken_email_is_refused_in_any_case():
    email = new_email()
    first = browser()
    sign_up(first, email=email)
    second = browser()
    body = {"email": email.upper(), "password": "another password", "diet": "veg", "city": "Pune"}
    response = second.post("/api/auth/signup", json=body)
    assert (response.status_code, response.json()) == (
        409, {"detail": "This email is already registered"},
    )
    assert not second.cookies
    assert first.get("/api/profile").status_code == 200


def open_both_connections():
    """Opening one takes seconds. Without this, "simultaneous" requests would take turns."""
    with db.get_engine().connect(), db.get_engine().connect():
        pass


def test_simultaneous_signups_create_one_account():
    open_both_connections()
    body = {"email": new_email(), "password": PASSWORD, "diet": "veg", "city": "Pune"}
    with ThreadPoolExecutor(2) as pool:
        results = pool.map(lambda c: c.post("/api/auth/signup", json=body), [browser(), browser()])
        assert sorted(response.status_code for response in results) == [201, 409]
    assert sql("SELECT count(*) FROM users WHERE email = :email", email=body["email"]) == [(1,)]


def test_login_gives_one_answer_for_every_wrong_credential():
    email = new_email()
    sign_up(browser(), email=email)
    evaluation_token()  # such users have no email or password
    answers = set()
    for wrong in (
        {"email": email, "password": "wrong password"},
        {"email": email, "password": ""},
        {"email": new_email(), "password": PASSWORD},
    ):
        client = browser()
        response = client.post("/api/auth/login", json=wrong)
        answers.add((response.status_code, response.text))
        assert not client.cookies
    assert answers == {(401, '{"detail":"Incorrect email or password"}')}


def test_login_replaces_the_session_of_this_browser_only():
    email = new_email()
    laptop, phone = browser(), browser()
    sign_up(laptop, email=email)
    phone.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    old = laptop.cookies[SESSION_COOKIE]
    response = laptop.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200 and response.json()["email"] == email
    assert laptop.cookies[SESSION_COOKIE] != old
    assert user_for(old, "web_session") is None
    assert laptop.get("/api/profile").status_code == 200
    assert phone.get("/api/profile").status_code == 200


def test_logout_ends_the_session_on_the_server():
    client = browser()
    sign_up(client)
    token = client.cookies[SESSION_COOKIE]
    response = client.post("/api/auth/logout")
    assert response.status_code == 204
    assert 'twiggy_session=""' in response.headers["set-cookie"]
    assert SESSION_COOKIE not in client.cookies
    # Someone who copied the cookie gets nothing either, and logging out twice is fine.
    client.cookies.set(SESSION_COOKIE, token)
    assert client.get("/api/profile").status_code == 401
    assert client.post("/api/auth/logout").status_code == 204


@pytest.mark.parametrize("purpose", ["web_session", "mcp"])
def test_expired_tokens_are_refused(purpose):
    client = browser()
    sign_up(client)
    token = (
        client.cookies[SESSION_COOKIE]
        if purpose == "web_session"
        else client.post("/api/auth/mcp-token").json()["token"]
    )
    age = "UPDATE access_tokens SET created_at = created_at - :age, expires_at = expires_at - :age"
    lifetime = auth.LIFETIMES[purpose]
    almost = lifetime - timedelta(minutes=5)
    sql(f"{age} WHERE token_hash = :hash", age=almost, hash=digest(token))
    assert user_for(token, purpose) is not None
    sql(f"{age} WHERE token_hash = :hash", age=timedelta(minutes=5), hash=digest(token))
    assert user_for(token, purpose) is None
    if purpose == "web_session":
        assert client.get("/api/profile").status_code == 401


# Profiles


def test_updates_change_only_what_was_sent_and_only_for_this_user():
    first, second = browser(), browser()
    details = {"allergens": ["peanut"], "address": "1 MG Road", "budget": 300}
    sign_up(first, **details)
    other = sign_up(second, **details).json()

    before = first.get("/api/profile").json()
    assert first.patch("/api/profile", json={}).json() == before
    changed = first.patch("/api/profile", json={"diet": "non-veg", "allergens": ["Sesame", "nuts"]})
    assert changed.json() == {
        **before, "diet": "nonveg", "allergens": ["peanut", "sesame", "tree_nut"],
    }
    assert changed.headers["cache-control"] == "no-store"
    cleared = first.patch("/api/profile", json={"address": None, "budget": None, "city": "Kochi"})
    assert cleared.json() == {**changed.json(), "address": None, "budget": None, "city": "Kochi"}
    assert first.get("/api/profile").json() == cleared.json()

    assert second.get("/api/profile").json() == other
    refused = first.patch("/api/profile", json={"budget": 5, "email": other["email"]})
    assert refused.status_code == 422
    assert first.get("/api/profile").json() == cleared.json()


# Personal MCP tokens


def test_a_new_mcp_token_replaces_only_the_users_own_previous_one():
    client, other = browser(), browser()
    email = sign_up(client).json()["email"]
    sign_up(other)
    first = client.post("/api/auth/mcp-token")
    untouched = other.post("/api/auth/mcp-token").json()["token"]
    second = client.post("/api/auth/mcp-token")

    assert set(second.json()) == {"token", "expires_at"}
    assert second.headers["cache-control"] == "no-store"
    lifetime = datetime.fromisoformat(second.json()["expires_at"]) - datetime.now().astimezone()
    assert timedelta(days=89) < lifetime < timedelta(days=91)
    assert user_for(first.json()["token"], "mcp") is None
    assert user_for(second.json()["token"], "mcp").email == email
    assert user_for(untouched, "mcp").email != email
    assert client.get("/api/profile").status_code == 200


def test_issuing_a_token_directly_never_removes_another():
    """Genie's own short-lived tokens will be issued this way."""
    client = browser()
    sign_up(client)
    personal = client.post("/api/auth/mcp-token").json()["token"]
    with db.transaction() as session:
        user = auth.find_user(session, personal, "mcp")
        internal, _ = auth.issue_token(session, user.id, "mcp")
    assert user_for(personal, "mcp").id == user_for(internal, "mcp").id
    with db.transaction() as session:
        auth.revoke_token(session, internal, "mcp")
    assert user_for(internal, "mcp") is None
    assert user_for(personal, "mcp") is not None


def test_replacing_a_token_waits_for_another_replacement():
    """Proves the lock without depending on timing: the second one must not get past the first."""
    client = browser()
    sign_up(client)
    # This user has no MCP token yet. Deleting an old one would also make the second one wait.
    user = user_for(client.cookies[SESSION_COOKIE], "web_session")
    with db.transaction() as first:
        auth.replace_mcp_token(first, user.id)
        with pytest.raises(OperationalError) as caught, db.transaction() as second:
            second.execute(text("SET LOCAL lock_timeout = '200ms'"))
            auth.replace_mcp_token(second, user.id)
        assert isinstance(caught.value.orig, LockNotAvailable)
    query = "SELECT count(*) FROM access_tokens WHERE user_id = :id AND purpose = 'mcp'"
    assert sql(query, id=user.id) == [(1,)]


def test_simultaneous_requests_leave_one_mcp_token():
    open_both_connections()
    client = browser()
    sign_up(client)
    cookie = client.cookies[SESSION_COOKIE]
    clients = [browser(), browser()]
    for each in clients:
        each.cookies.set(SESSION_COOKIE, cookie)
    with ThreadPoolExecutor(2) as pool:
        responses = list(pool.map(lambda c: c.post("/api/auth/mcp-token"), clients))
    assert [response.status_code for response in responses] == [200, 200]
    tokens = [response.json()["token"] for response in responses]
    assert len(set(tokens)) == 2
    assert sum(user_for(token, "mcp") is not None for token in tokens) == 1


def test_tokens_work_only_for_their_own_purpose():
    client = browser()
    sign_up(client)
    session_token = client.cookies[SESSION_COOKIE]
    mcp_token = client.post("/api/auth/mcp-token").json()["token"]
    assert user_for(session_token, "mcp") is None
    assert user_for(mcp_token, "web_session") is None

    intruder = browser()
    intruder.cookies.set(SESSION_COOKIE, mcp_token)
    assert intruder.get("/api/profile").status_code == 401
    assert intruder.post("/api/auth/mcp-token").status_code == 401
    intruder.post("/api/auth/logout")  # must not revoke a token of another purpose
    assert user_for(mcp_token, "mcp") is not None
    # The website accepts no bearer tokens.
    bearer = {"Authorization": f"Bearer {session_token}"}
    assert browser().get("/api/profile", headers=bearer).status_code == 401


@pytest.mark.parametrize("token", ["", "unknown", "é", "x" * 5000, "' OR 1=1 --"])
def test_invalid_tokens_find_nobody(token):
    assert user_for(token, "mcp") is None
    assert user_for(token, "web_session") is None


# Evaluation tokens


def test_the_evaluation_contract():
    response = TestClient(app).post("/api/eval/token", json=EVALUATION)
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    assert response.headers["cache-control"] == "no-store"
    assert "set-cookie" not in response.headers
    assert list(response.json()) == ["token"]
    user = user_for(response.json()["token"], "mcp")
    assert (user.diet, user.allergens, user.city, user.budget) == (
        "veg", ["peanut"], "Bengaluru", 500,
    )
    assert (user.email, user.password_hash, user.address) == (None, None, None)


def test_equal_evaluation_requests_create_independent_users():
    first, second = evaluation_token(), evaluation_token()
    assert first != second
    one, two = user_for(first, "mcp"), user_for(second, "mcp")
    assert one.id != two.id
    sql("UPDATE users SET diet = 'jain' WHERE id = :id", id=one.id)
    assert (user_for(first, "mcp").diet, user_for(second, "mcp").diet) == ("jain", "veg")


@pytest.mark.parametrize(
    ("body", "stored"),
    [
        ({"diet": "jain", "allergens": [], "city": "Mumbai"}, ("jain", [], "Mumbai", None)),
        (
            {"diet": "eggetarian", "allergens": ["egg"], "city": "Delhi", "budget": 0},
            ("eggetarian", ["egg"], "Delhi", 0),
        ),
        (
            {"diet": "nonveg", "allergens": ["shellfish", "sesame"], "city": "bangalore",
             "budget": None},
            ("nonveg", ["sesame", "shellfish"], "Bengaluru", None),
        ),
    ],
)
def test_evaluation_profiles_are_stored_as_given(body, stored):
    user = user_for(evaluation_token(body), "mcp")
    assert (user.diet, user.allergens, user.city, user.budget) == stored


def test_extra_evaluation_fields_have_no_effect():
    victim = browser()
    email = sign_up(victim).json()["email"]
    [(victim_id,)] = sql("SELECT id FROM users WHERE email = :email", email=email)
    token = evaluation_token(
        {
            **EVALUATION, "id": str(victim_id), "user_id": str(victim_id), "email": email,
            "password": PASSWORD, "password_hash": "x", "purpose": "web_session",
            "expires_at": "2099-01-01T00:00:00Z", "token": "chosen", "note": {"any": ["thing"]},
        }
    )
    user = user_for(token, "mcp")
    assert token != "chosen" and user.id != victim_id
    assert (user.email, user.password_hash) == (None, None)
    assert user_for(token, "web_session") is None
    assert victim.get("/api/profile").json()["email"] == email


def test_an_evaluation_user_cannot_log_in_or_get_half_a_login():
    user = user_for(evaluation_token(), "mcp")
    for email in (None, "", "None", "null", str(user.id)):
        response = browser().post("/api/auth/login", json={"email": email, "password": PASSWORD})
        assert response.status_code == 422
    for column in ("email", "password_hash"):
        with pytest.raises(IntegrityError) as caught:
            sql(f"UPDATE users SET {column} = 'a@example.com' WHERE id = :id", id=user.id)
        assert caught.value.orig.diag.constraint_name == "ck_users_credentials"


def test_no_user_remains_if_the_token_cannot_be_stored(monkeypatch):
    before = sql("SELECT count(*) FROM users")
    # The database refuses a token that expires before it is created.
    lifetimes = {"mcp": timedelta(days=-1), "web_session": timedelta(days=-1)}
    monkeypatch.setattr(auth, "LIFETIMES", lifetimes)
    assert TestClient(app).post("/api/eval/token", json=EVALUATION).status_code == 503
    client = browser()
    body = {"email": new_email(), "password": PASSWORD, "diet": "veg", "city": "Pune"}
    assert client.post("/api/auth/signup", json=body).status_code == 503
    assert not client.cookies
    assert sql("SELECT count(*) FROM users") == before


# Storage and logs


def test_secrets_are_neither_stored_nor_logged(caplog):
    logging.getLogger("sqlalchemy.engine").setLevel(logging.INFO)  # logs every statement
    try:
        with caplog.at_level(logging.DEBUG):
            client = browser()
            email = sign_up(client).json()["email"]
            client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
            secrets = [
                PASSWORD,
                client.cookies[SESSION_COOKIE],
                client.post("/api/auth/mcp-token").json()["token"],
                evaluation_token(),
            ]
    finally:
        logging.getLogger("sqlalchemy.engine").setLevel(logging.NOTSET)
    assert "INSERT INTO access_tokens" in caplog.text
    stored = str(sql("SELECT u::text FROM users u UNION ALL SELECT t::text FROM access_tokens t"))
    hashes = {bytes(row[0]) for row in sql("SELECT token_hash FROM access_tokens")}
    for secret in secrets:
        assert secret not in caplog.text
        assert secret not in stored
        assert secret.encode().hex() not in stored  # bytea is shown as hex
    assert {digest(token) for token in secrets[1:]} <= hashes
    [(password_hash,)] = sql("SELECT password_hash FROM users WHERE email = :email", email=email)
    assert password_hash.startswith("$argon2id$")
    assert password_hash not in caplog.text


@pytest.mark.parametrize(
    ("constraint", "change"),
    [
        ("ck_users_email", "UPDATE users SET email = 'A@example.com' WHERE id = :id"),
        ("ck_users_diet", "UPDATE users SET diet = 'vegan' WHERE id = :id"),
        ("ck_users_budget", "UPDATE users SET budget = -1 WHERE id = :id"),
        ("ck_access_tokens_purpose", "UPDATE access_tokens SET purpose = 'x' WHERE user_id = :id"),
        (
            "ck_access_tokens_token_hash",
            "UPDATE access_tokens SET token_hash = 'raw-token' WHERE user_id = :id",
        ),
    ],
)
def test_the_database_refuses_invalid_accounts(constraint, change):
    email = sign_up(browser()).json()["email"]
    [(id_,)] = sql("SELECT id FROM users WHERE email = :email", email=email)
    with pytest.raises(IntegrityError) as caught:
        sql(change, id=id_)
    assert caught.value.orig.diag.constraint_name == constraint
