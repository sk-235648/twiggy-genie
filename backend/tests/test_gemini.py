"""Requests to Gemini with the real SDK, but with invented answers. Nothing reaches Google."""

import json

import httpx2
import pytest
from google import genai
from google.genai import types

from app import gemini, prompt
from app.config import settings
from app.gemini import Call, ModelError, Usage
from app.mcp_server import mcp

pytestmark = pytest.mark.anyio

KEY = "not-a-real-key"
PER_MINUTE = {"error": {
    "code": "rate_limit_exceeded",
    "message": "Quota exceeded: GenerateRequestsPerMinutePerProjectPerModel. Please retry in 3.2s.",
}}
PER_DAY = {"error": {
    "code": "rate_limit_exceeded",
    "message": "Quota exceeded: GenerateRequestsPerDayPerProjectPerModel. Please retry in 3s.",
}}


@pytest.fixture
def anyio_backend():
    return "asyncio"


class Google:
    """Gives one prepared answer after the other and keeps the requests."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.answers = []
        self.requests = []
        self.waits = []

    def models(self):
        return [json.loads(request.content)["model"] for request in self.requests]

    def __call__(self, request):
        self.requests.append(request)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, tuple):
            status, body = answer
            return httpx2.Response(status, json=body)
        lines = "".join(f"event: {e['event_type']}\ndata: {json.dumps(e)}\n\n" for e in answer)
        return httpx2.Response(
            200, headers={"Content-Type": "text/event-stream"}, content=lines.encode()
        )


@pytest.fixture(scope="module")
def connected():
    """One SDK client for all tests, because creating one takes about a second."""
    server = Google()
    return server, genai.Client(
        api_key=KEY,
        http_options=types.HttpOptions(
            httpx_async_client=httpx2.AsyncClient(transport=httpx2.MockTransport(server)),
            retry_options=types.HttpRetryOptions(attempts=1),
        ),
    ).aio


@pytest.fixture
def google(connected, monkeypatch):
    server, client = connected
    server.reset()

    async def sleep(seconds):
        server.waits.append(seconds)

    monkeypatch.setattr(gemini, "_client", lambda: client)
    monkeypatch.setattr(gemini, "_exhausted", {})
    monkeypatch.setattr(gemini.anyio, "sleep", sleep)
    monkeypatch.setattr(settings, "gemini_model", "primary")
    monkeypatch.setattr(settings, "gemini_backup_model", "backup")
    yield server
    assert not server.answers


def step(index, begin, *deltas):
    return [
        {"event_type": "step.start", "index": index, "step": begin},
        *({"event_type": "step.delta", "index": index, "delta": delta} for delta in deltas),
        {"event_type": "step.stop", "index": index},
    ]


def answer(*steps, status="completed"):
    interaction = {
        "id": "", "object": "interaction", "status": status, "model": "primary",
        "created": "2026-12-27T08:00:00Z", "updated": "2026-12-27T08:00:00Z",
    }
    usage = {"total_input_tokens": 100, "total_output_tokens": 20, "total_thought_tokens": 5}
    return [
        {"event_type": "interaction.created", "interaction": interaction | {"status": "in_progress"}},
        *(event for events in steps for event in events),
        {"event_type": "interaction.completed", "interaction": interaction | {"usage": usage}},
    ]


def text(*pieces, index=0):
    return step(index, {"type": "model_output"}, *({"type": "text", "text": p} for p in pieces))


def function(name, *pieces, index=0):
    begin = {"type": "function_call", "id": f"call_{index}", "name": name, "arguments": {}}
    return step(index, begin, *({"type": "arguments_delta", "arguments": p} for p in pieces))


async def ask(usage=None, shown=None):
    question = [prompt.user_input("Hello")]
    shown = [] if shown is None else shown
    return await gemini.ask("Be brief.", question, [prompt.ASK_USER], usage or Usage(), shown.append)


async def test_text_arrives_in_pieces_and_everything_is_counted(google):
    google.answers = [answer(text("Hel", "lo."))]
    usage, shown = Usage(), []

    result = await ask(usage, shown)

    assert (result.text, result.calls, shown) == ("Hello.", [], ["Hel", "lo."])
    assert (usage.model, usage.requests, usage.failed_requests) == ("primary", 1, 0)
    assert (usage.input_tokens, usage.output_tokens, usage.thinking_tokens) == (100, 20, 5)
    [request] = google.requests
    sent = json.loads(request.content)
    assert (sent["store"], sent["stream"], sent["system_instruction"]) == (False, True, "Be brief.")
    # The key is only in its header.
    assert KEY not in f"{request.url} {request.content}"
    assert request.headers["x-goog-api-key"] == KEY


async def test_calls_are_read_and_the_whole_answer_can_be_sent_back(google):
    google.answers = [answer(
        step(0, {"type": "thought"}, {"type": "thought_signature", "signature": "c2VjcmV0"}),
        function("add_to_cart", '{"dish_id": "D1", ', '"max_total": null}', index=1),
        function("preview_order", index=2),
        status="requires_action",
    )]

    result = await ask()

    assert result.calls == [
        Call("call_1", "add_to_cart", {"dish_id": "D1"}), Call("call_2", "preview_order", {}),
    ]
    assert result.steps == [
        {"type": "thought", "signature": "c2VjcmV0"},
        {"type": "function_call", "id": "call_1", "name": "add_to_cart",
         "arguments": {"dish_id": "D1"}},
        {"type": "function_call", "id": "call_2", "name": "preview_order", "arguments": {}},
    ]


@pytest.mark.parametrize(
    "broken",
    [
        answer(function("add_to_cart", '{"dish_id": "D1"}'))[:-1],  # no final event
        answer(function("add_to_cart", '{"dish_id": "D1"')),
        answer(function("add_to_cart", '["D1"]')),
        answer(function("add_to_cart", '{"dish_id": "D1"}'), status="incomplete"),
        [*answer()[:1], {"event_type": "error", "error": {"code": "internal", "message": "?"}}],
        (503, {"error": {"code": "service_unavailable", "message": "overloaded"}}),
        (500, "not JSON of the usual form"),
        httpx2.ReadTimeout("slow"),
        httpx2.ConnectError("no connection"),
    ],
)
async def test_an_incomplete_answer_gives_no_calls_and_is_requested_again(google, broken):
    google.answers = [broken, broken, answer(text("Hello."))]
    usage = Usage()

    result = await ask(usage)

    assert (result.text, result.calls) == ("Hello.", [])
    assert google.models() == ["primary", "primary", "backup"]
    assert (usage.model, usage.requests, usage.failed_requests) == ("backup", 3, 2)
    assert google.waits == [1]


async def test_the_minute_limit_waits_as_long_as_google_says(google):
    google.answers = [(429, PER_MINUTE), answer(text("Hello."))]

    assert (await ask()).text == "Hello."
    assert google.models() == ["primary", "primary"]
    assert google.waits == [3.2]


async def test_if_both_models_are_busy_the_user_learns_when_to_return(google):
    google.answers = [(429, PER_MINUTE)] * 3

    with pytest.raises(ModelError) as failed:
        await ask()

    assert (failed.value.code, failed.value.retry_after) == ("busy", 3)
    assert google.models() == ["primary", "primary", "backup"]


async def test_a_long_waiting_time_is_not_waited(google):
    slow = {"error": {"code": "rate_limit_exceeded", "message": "Please retry in 41s."}}
    google.answers = [(429, slow)] * 2

    with pytest.raises(ModelError) as failed:
        await ask()

    assert failed.value.retry_after == 41
    assert (google.models(), google.waits) == (["primary", "backup"], [])


async def test_the_daily_limit_is_remembered(google):
    google.answers = [(429, PER_DAY), answer(text("One.")), answer(text("Two."))]

    assert (await ask()).text == "One."
    assert (await ask()).text == "Two."
    # No waiting, and the second question goes to the backup at once.
    assert (google.models(), google.waits) == (["primary", "backup", "backup"], [])

    google.answers = [(429, PER_DAY)]
    for _ in range(2):
        with pytest.raises(ModelError) as failed:
            await ask()
        assert failed.value.code == "quota_exhausted"
    assert len(google.requests) == 4


async def test_no_second_answer_starts_after_text_was_shown(google):
    google.answers = [answer(text("The first ha"))[:-1]]
    shown = []

    with pytest.raises(ModelError) as failed:
        await ask(shown=shown)

    assert (failed.value.code, shown) == ("model_unavailable", ["The first ha"])


@pytest.mark.parametrize(
    ("status", "code", "requests", "reported"),
    [
        (400, "invalid_request", 1, "model_unavailable"),
        (403, "permission_denied", 1, "model_unavailable"),
        (400, "prohibited_content", 1, "refused"),
        (404, "model_not_found", 2, "model_unavailable"),
    ],
)
async def test_hopeless_requests_are_not_repeated(google, status, code, requests, reported, caplog):
    google.answers = [(status, {"error": {"code": code, "message": f"{KEY} is wrong"}})] * requests

    with pytest.raises(ModelError) as failed:
        await ask()

    assert failed.value.code == reported
    assert len(google.requests) == requests
    assert KEY not in caplog.text and KEY not in str(failed.value)


async def test_one_chat_message_has_a_maximum_of_requests(google):
    usage = Usage(requests=gemini.MAX_REQUESTS - 1)
    google.answers = [(503, {})]

    with pytest.raises(ModelError):
        await ask(usage)

    assert len(google.requests) == 1


async def test_all_tools_are_described_in_the_supported_part_of_json_schema():
    allowed = {
        "type", "description", "enum", "minimum", "maximum", "required", "items", "properties",
    }

    def check(schema):
        assert set(schema) <= allowed and isinstance(schema["type"], str)
        for child in schema.get("properties", {}).values():
            check(child)
        if "items" in schema:
            check(schema["items"])

    for tool in await mcp.list_tools():
        described = gemini.declaration(tool)
        check(described["parameters"])
        assert described["name"] == tool.name and described["description"]
        original = tool.input_schema
        assert set(described["parameters"]["properties"]) == set(original.get("properties", {}))
        assert described["parameters"].get("required") == original.get("required")
        if tool.name == "search_restaurants":
            price = described["parameters"]["properties"]["max_price"]
            assert (price["type"], price["minimum"]) == ("integer", 0)
            assert "inclusive" in price["description"]
            assert "Biryani" in described["parameters"]["properties"]["cuisine"]["enum"]


async def test_tests_have_no_key():
    assert not gemini.is_configured()
