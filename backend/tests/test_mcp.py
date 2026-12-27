"""Unit tests for the MCP server: tools, arguments, access and failures. No database needed."""

import json
import logging
import threading
import uuid
from contextlib import contextmanager

import httpx2
import pytest
from mcp import Client
from psycopg import OperationalError as DriverError
from sqlalchemy import create_engine

from app import cart, catalogue, config, db, mcp_server, orders
from app.models import Dish, Restaurant, User
from live_server import MODES, connect, live_server

TOKEN = "a-token-that-the-tests-accept"
SECRET_HOST = "ep-secret-host-123.neon.tech"
INITIALIZE = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-11-25",
        "capabilities": {},
        "clientInfo": {"name": "test", "version": "0"},
    },
}
HEADERS = {"Accept": "application/json, text/event-stream"}
AUTHORIZED = HEADERS | {"Authorization": f"Bearer {TOKEN}"}

both_modes = pytest.mark.parametrize("mode", MODES)


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def kitchen(monkeypatch):
    """One restaurant and a signed-in vegetarian who is allergic to peanuts."""
    lat, lng = catalogue.CITY_CENTRES["Pune"]
    place = Restaurant(
        id="R001", name="Test Kitchen", city="Pune", cuisine="Chinese", lat=lat, lng=lng,
        rating=4.0, open_hours="10:00-22:00", is_open=True, price_band=2,
    )
    dishes = [
        Dish(
            id=id_, restaurant_id="R001", name=name, veg_type=veg_type, jain_friendly=False,
            spice_level=3, allergens=allergens, price=200, prep_minutes=10, rating=4.0,
        )
        for id_, name, veg_type, allergens in (
            ("D0001", "Veg Momos", "veg", ["soy"]),
            ("D0002", "Peanut Noodles", "veg", ["peanut"]),
            ("D0003", "Chicken Momos", "nonveg", []),
        )
    ]
    threads = set()

    def load(session, where):
        threads.add(threading.current_thread())
        return {place: dishes} if where.right.value in ("Pune", "R001") else {}

    @contextmanager
    def current_user():
        yield None, User(city="Pune", diet="veg", allergens=["peanut"], budget=150)

    monkeypatch.setattr(catalogue, "_load", load)
    monkeypatch.setattr(mcp_server, "_current_user", current_user)
    return threads


async def call(client, tool, **arguments):
    result = await client.call_tool(tool, arguments)
    [content] = result.content
    return result, content.text


# Tools and their schemas


@both_modes
@pytest.mark.anyio
async def test_exactly_the_eight_official_tools_with_full_schemas(mode):
    async with Client(mcp_server.mcp, mode=mode) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
    expected_tools = {
        "search_restaurants": (catalogue.SearchFilters, catalogue.SearchResult, True),
        "get_menu": (catalogue.MenuRequest, catalogue.MenuResult, True),
        "add_to_cart": (cart.CartChange, cart.CartInfo, False),
        "view_cart": (mcp_server.NoArguments, cart.CartInfo, True),
        "preview_order": (cart.OrderRestrictions, orders.OrderPreview, False),
        "place_order": (orders.PlaceOrderRequest, orders.PlaceOrderResult, False),
        "track_order": (orders.TrackOrderRequest, orders.OrderInfo, True),
        "cancel_order": (orders.CancelOrderRequest, orders.OrderInfo, False),
    }
    assert set(tools) == set(expected_tools)
    for name, (inputs, outputs, read_only) in expected_tools.items():
        tool = tools[name]
        expected = inputs.model_json_schema()
        for field in expected["properties"].values():
            del field["title"]
        # The same model defines the REST filters, so the two cannot drift apart.
        assert tool.input_schema["properties"] == expected["properties"]
        assert tool.input_schema.get("required", []) == expected.get("required", [])
        assert tool.input_schema["additionalProperties"] is False
        assert set(tool.output_schema["properties"]) == set(outputs.model_fields)
        assert all(field["description"] for field in tool.input_schema["properties"].values())
        assert tool.annotations.read_only_hint is read_only
        assert tool.description
    # Clients should ask their user before these run.
    for name in ("place_order", "cancel_order"):
        assert tools[name].annotations.destructive_hint is True
    # The simple call from the assessment stays possible.
    assert tools["add_to_cart"].input_schema["required"] == ["dish_id"]
    assert tools["place_order"].input_schema["required"] == ["confirmation_id"]
    assert tools["get_menu"].input_schema["required"] == ["restaurant_id"]
    assert "required" not in tools["search_restaurants"].input_schema
    limits = tools["search_restaurants"].input_schema["properties"]["limit"]
    assert (limits["minimum"], limits["maximum"], limits["default"]) == (1, 20, 5)


@both_modes
@pytest.mark.anyio
async def test_results_are_typed_and_equal_to_their_text(kitchen, mode):
    async with Client(mcp_server.mcp, mode=mode) as client:
        for tool, arguments, model in (
            ("search_restaurants", {}, catalogue.SearchResult),
            ("get_menu", {"restaurant_id": " r001 "}, catalogue.MenuResult),
        ):
            result, text = await call(client, tool, **arguments)
            assert not result.is_error
            assert json.loads(text) == result.structured_content
            answer = model.model_validate(result.structured_content)
            assert "D0001" in text
            assert answer.applied_profile.allergens == ["peanut"]
    assert [dish.dish_id for dish in answer.dishes] == ["D0001"]
    assert [(dish.dish_id, dish.reasons) for dish in answer.unsuitable_dishes] == [
        ("D0002", ["contains peanut"]), ("D0003", ["not vegetarian"]),
    ]
    # Database work never runs on the thread that serves all the other requests.
    assert kitchen and threading.current_thread() not in kitchen


# Arguments


@both_modes
@pytest.mark.parametrize(
    ("tool", "arguments", "unknown"),
    [
        ("search_restaurants", {"exclude_allergen": ["soy"]}, "exclude_allergen"),
        ("search_restaurants", {"max_prcie": 100, "dish": "momos"}, "max_prcie"),
        ("search_restaurants", {"user_id": "someone-else"}, "user_id"),
        ("search_restaurants", {"allergens": []}, "allergens"),
        ("get_menu", {"restaurant_id": "R001", "max_prcie": 100}, "max_prcie"),
        ("get_menu", {"restaurant_id": "R001", "limit": 5, "user_id": 1}, "limit, user_id"),
    ],
)
@pytest.mark.anyio
async def test_unknown_arguments_are_refused(kitchen, mode, tool, arguments, unknown):
    async with Client(mcp_server.mcp, mode=mode) as client:
        result, text = await call(client, tool, **arguments)
    assert result.is_error
    assert text.startswith(f"Unknown arguments: {unknown}. The tool did not run. Allowed")
    assert "exclude_allergens" in text and "max_price" in text
    assert not kitchen  # nothing was looked up


@pytest.mark.parametrize(
    ("tool", "arguments", "problem"),
    [
        ("add_to_cart", {"dish_id": "D0001", "max_totl": 299}, "Unknown arguments: max_totl."),
        ("add_to_cart", {"dish_id": "D0001", "price": 1}, "Unknown arguments: price."),
        ("add_to_cart", {"dish_id": "D0001", "user_id": "x"}, "Unknown arguments: user_id."),
        ("view_cart", {"user_id": "x"}, "Unknown arguments: user_id."),
        ("preview_order", {"total": 1}, "Unknown arguments: total."),
        ("place_order", {"confirmation_id": "x", "confirmed": True}, "Unknown arguments: confir"),
        ("add_to_cart", {"dish_id": "D0001", "quantity": 0}, "quantity 0 removes dish_id"),
        ("add_to_cart", {"dish_id": "D0001", "quantity": 51}, "less than or equal to 50"),
        ("place_order", {}, "Field required"),
        ("place_order", {"confirmation_id": None}, "valid string"),
        ("cancel_order", {}, "Field required"),
    ],
)
@pytest.mark.anyio
async def test_wrong_arguments_never_reach_carts_or_orders(monkeypatch, tool, arguments, problem):
    def fail():
        raise AssertionError("the tool ran")

    monkeypatch.setattr(mcp_server, "_current_user", fail)
    async with Client(mcp_server.mcp) as client:
        result, text = await call(client, tool, **arguments)
    assert result.is_error
    assert problem in text


@pytest.mark.anyio
async def test_a_refusal_has_a_code_and_a_reason(monkeypatch):
    def refuse(session, user, change):
        raise cart.CommerceError("restaurant_closed", "Test Kitchen is closed.")

    @contextmanager
    def transaction():
        yield type("Session", (), {"get": lambda *_: User()})()

    monkeypatch.setattr(cart, "change_item", refuse)
    monkeypatch.setattr(mcp_server, "transaction", transaction)
    monkeypatch.setattr(
        mcp_server, "get_access_token", lambda: type("Access", (), {"subject": str(uuid.uuid4())})
    )
    async with Client(mcp_server.mcp) as client:
        result, text = await call(client, "add_to_cart", dish_id="D0001")
    assert result.is_error
    assert text.endswith("add_to_cart: restaurant_closed: Test Kitchen is closed.")


@both_modes
@pytest.mark.parametrize(
    ("arguments", "problem"),
    [
        ({"min_spice": 4, "max_spice": 2}, "min_spice cannot be higher than max_spice"),
        ({"min_spice": -1}, "greater than or equal to 0"),
        ({"max_spice": 6}, "less than or equal to 5"),
        ({"max_price": -1}, "greater than or equal to 0"),
        ({"max_price": True}, "must be a number"),
        ({"max_eta_minutes": 0}, "greater than or equal to 1"),
        ({"dish": "?"}, "must contain a letter or a digit"),
    ],
)
@pytest.mark.anyio
async def test_invalid_values_are_refused_by_both_tools(kitchen, mode, arguments, problem):
    async with Client(mcp_server.mcp, mode=mode) as client:
        for tool, required in (("search_restaurants", {}), ("get_menu", {"restaurant_id": "R001"})):
            result, text = await call(client, tool, **required, **arguments)
            assert result.is_error
            assert problem in text
    assert not kitchen


@pytest.mark.anyio
async def test_invalid_search_values_and_ids_are_refused(kitchen):
    async with Client(mcp_server.mcp) as client:
        for arguments, problem in (
            ({"limit": 21}, "less than or equal to 20"),
            ({"cuisine": "Klingon"}, "'South Indian'"),
            ({"sort_by": "distance"}, "'eta'"),
            ({"min_rating": 6}, "less than or equal to 5"),
        ):
            result, text = await call(client, "search_restaurants", **arguments)
            assert result.is_error and problem in text
        for arguments, problem in (
            ({}, "Field required"),
            ({"restaurant_id": "R001'; --"}, "should match pattern"),
            ({"restaurant_id": "R999"}, "Use one from search_restaurants"),
        ):
            result, text = await call(client, "get_menu", **arguments)
            assert result.is_error and problem in text


@pytest.mark.anyio
async def test_arguments_cannot_loosen_the_profile(kitchen):
    async with Client(mcp_server.mcp) as client:
        result, _ = await call(
            client, "search_restaurants", vegetarian_only=False, jain_only=False,
            exclude_allergens=[], max_price=1000, dish="momos",
        )
    [match] = result.structured_content["restaurants"]
    assert [dish["dish_id"] for dish in match["dishes"]] == ["D0001"]
    assert result.structured_content["excluded_by_profile"]["reasons"] == {"not vegetarian": 1}


@pytest.mark.anyio
async def test_tools_refuse_to_run_without_an_identity():
    async with Client(mcp_server.mcp) as client:
        for tool, arguments in (
            ("search_restaurants", {}),
            ("get_menu", {"restaurant_id": "R1"}),
            ("add_to_cart", {"dish_id": "D0001"}),
            ("view_cart", {}),
            ("preview_order", {}),
            ("place_order", {"confirmation_id": "x"}),
            ("track_order", {}),
            ("cancel_order", {"order_id": "x"}),
        ):
            result, text = await call(client, tool, **arguments)
            assert result.is_error
            assert "Connect with a valid access token first." in text


# Access over HTTP


@pytest.fixture
def accept_token(monkeypatch):
    """Accept one token without a database, and note which threads looked it up."""
    threads = set()

    def find(token):
        threads.add(threading.current_thread().name)
        return uuid.uuid4() if token == TOKEN else None

    monkeypatch.setattr(mcp_server.UserTokenVerifier, "_find_user_id", staticmethod(find))
    return threads


@pytest.fixture
def server(accept_token):
    with live_server() as url:
        yield url


def post(url, path="/mcp", headers=AUTHORIZED):
    return httpx2.post(f"{url}{path}", json=INITIALIZE, headers=headers, timeout=20)


def test_only_a_valid_bearer_token_opens_mcp(server, accept_token):
    for authorization in (
        None, "", TOKEN, "Bearer", "Bearer wrong", f"Basic {TOKEN}", f"Bearer {TOKEN} extra",
    ):
        headers = HEADERS if authorization is None else HEADERS | {"Authorization": authorization}
        response = post(server, headers=headers)
        assert response.status_code == 401
        # Clients that see metadata or a login URL here would try an OAuth login that
        # does not exist.
        assert response.headers["www-authenticate"].startswith("Bearer")
        answer = f"{response.headers} {response.text}"
        for absent in ("resource_metadata", "unused.invalid", "http", TOKEN):
            assert absent not in answer
    # A token in the URL or in a cookie does not count.
    assert post(server, f"/mcp?token={TOKEN}", HEADERS).status_code == 401
    cookies = {"Cookie": f"twiggy_session={TOKEN}"}
    assert post(server, headers=HEADERS | cookies).status_code == 401

    response = post(server)
    assert response.status_code == 200
    assert "mcp-session-id" not in response.headers
    # Tokens were looked up in worker threads, so waiting for the database blocks nobody else.
    assert accept_token and all("worker" in name for name in accept_token)


@pytest.mark.anyio
async def test_an_internal_token_identifies_one_user_and_then_ends(monkeypatch):
    asked = []
    verifier = mcp_server.UserTokenVerifier()
    monkeypatch.setattr(verifier, "_find_user_id", asked.append)  # the database knows nobody
    first, second = uuid.uuid4(), uuid.uuid4()

    with mcp_server.internal_access(first, 60) as one, mcp_server.internal_access(second, 60) as two:
        assert (await verifier.verify_token(one)).subject == str(first)
        assert (await verifier.verify_token(two)).subject == str(second)
        assert asked == []
        with mcp_server.internal_access(first, 0) as outdated:
            assert await verifier.verify_token(outdated) is None
    with pytest.raises(ValueError), mcp_server.internal_access(first, 60) as failed:
        raise ValueError
    for ended in (one, two, failed):
        assert await verifier.verify_token(ended) is None
    assert mcp_server._internal_tokens == {}


def test_mcp_is_one_exact_path_and_rest_errors_stay_the_same(server):
    for path in (
        "/mcp/", "/mcp/mcp", "/api/mcp", "/MCP",
        "/.well-known/oauth-protected-resource",
        "/.well-known/oauth-protected-resource/mcp",
        "/.well-known/oauth-authorization-server",
        "/authorize", "/token", "/register", "/probe/stream",
    ):
        response = post(server, path)
        assert (response.status_code, response.json()) == (404, {"detail": "Not Found"})
        assert httpx2.get(f"{server}{path}").status_code == 404
    response = httpx2.post(f"{server}/health")
    assert (response.status_code, response.json()) == (405, {"detail": "Method Not Allowed"})
    for path in ("/health", "/docs", "/openapi.json"):
        assert httpx2.get(f"{server}{path}").status_code == 200


def test_other_hosts_and_websites_are_refused(server):
    assert post(server, headers=AUTHORIZED | {"Host": "evil.example.com"}).status_code == 421
    origin = {"Origin": "https://evil.example.com"}
    assert post(server, headers=AUTHORIZED | origin).status_code == 403


def test_a_public_host_replaces_localhost(accept_token, monkeypatch):
    monkeypatch.setattr(config.settings, "mcp_public_host", "mcp.example.com")
    with live_server() as url:
        statuses = {
            host: post(url, headers=AUTHORIZED | {"Host": host}).status_code
            for host in ("mcp.example.com", "evil.example.com", "localhost")
        }
    assert statuses == {"mcp.example.com": 200, "evil.example.com": 421, "localhost": 421}


# Failures


@pytest.fixture
def broken_database(monkeypatch, caplog):
    def fail():
        raise DriverError(f"connection to {SECRET_HOST} failed for user secret_user")

    engine = create_engine("postgresql+psycopg://", creator=fail)
    monkeypatch.setattr(db, "get_engine", lambda: engine)
    caplog.set_level(logging.DEBUG)


def test_a_database_failure_is_not_reported_as_a_wrong_token(broken_database, caplog):
    with live_server() as url:
        response = post(url)
        assert httpx2.get(f"{url}/health").status_code == 200
    assert response.status_code == 500
    assert "Database failure: the connection failed" in caplog.text
    for secret in (SECRET_HOST, "secret_user", TOKEN):
        assert secret not in f"{response.headers} {response.text} {caplog.text}"


@both_modes
@pytest.mark.anyio
async def test_a_database_failure_in_a_tool_reveals_nothing(
    accept_token, broken_database, caplog, mode
):
    with live_server() as url:
        async with connect(url, TOKEN, mode) as client:
            assert client.protocol_version == MODES[mode]
            result, text = await call(client, "search_restaurants")
    assert result.is_error
    assert text.endswith("The service is temporarily unavailable. Try again shortly.")
    assert "Database failure: the connection failed" in caplog.text
    for secret in (SECRET_HOST, "secret_user", TOKEN):
        assert secret not in f"{text} {caplog.text}"
