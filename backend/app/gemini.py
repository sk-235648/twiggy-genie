"""Access to Gemini. No other module knows the provider, its SDK or the API key.

The free quota is small, so every request is counted here, also failed and repeated ones. A
request to the model changes nothing, so repeating it is safe. Tools are never run here.
"""

import json
import logging
import random
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, Literal

import anyio
from mcp_types import Tool

from app.config import settings

logger = logging.getLogger(__name__)

REQUEST_SECONDS = 25
MAX_REQUESTS = 8  # for one chat message, including repeated requests
MAX_WAIT = 10  # seconds before one repeated request
MAX_TOTAL_WAIT = 15  # seconds for one chat message
SKIP_EXHAUSTED_SECONDS = 600

ErrorCode = Literal["busy", "quota_exhausted", "model_unavailable", "refused"]


class ModelError(Exception):
    """Gemini could not answer. The code is for programs, and nothing of the request is kept."""

    def __init__(self, code: ErrorCode, retry_after: int | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.retry_after = retry_after


@dataclass
class Usage:
    """What one chat message used, for the metrics and the evaluation."""

    model: str | None = None  # the model that answered last
    requests: int = 0
    failed_requests: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    thinking_tokens: int = 0
    seconds: float = 0
    waited: float = 0


@dataclass
class Call:
    """A function call that the model proposes. The application decides whether it runs."""

    id: str
    name: str
    arguments: dict[str, Any]


@dataclass
class Answer:
    text: str
    calls: list[Call]
    # The complete answer. The API needs it back unchanged together with the results.
    steps: list[dict[str, Any]] = field(repr=False)


@dataclass
class _Failure(Exception):
    """One failed request, and what can be done about it."""

    code: ErrorCode
    wait: float | None = 1  # seconds before trying the same model again, None for never
    try_backup: bool = True
    retry_after: int | None = None


def is_configured() -> bool:
    return bool(settings.gemini_api_key.get_secret_value().strip() and settings.gemini_model)


def declaration(tool: Tool) -> dict[str, Any]:
    """Describe an MCP tool to Gemini, which supports only a part of JSON Schema.

    This only leaves out what Gemini cannot use. The MCP server still checks every argument
    against the complete schema.
    """
    return {
        "type": "function",
        "name": tool.name,
        "description": tool.description,
        "parameters": _simplified(tool.input_schema),
    }


def _simplified(schema: dict[str, Any]) -> dict[str, Any]:
    if "anyOf" in schema:
        # An optional value or null. Leaving the argument out means the same as null.
        [value] = [option for option in schema["anyOf"] if option != {"type": "null"}]
        schema = {**value, **{key: schema[key] for key in schema if key != "anyOf"}}
    kept = ("type", "description", "enum", "minimum", "maximum", "required")
    result = {key: schema[key] for key in kept if key in schema}
    if "items" in schema:
        result["items"] = _simplified(schema["items"])
    if schema["type"] == "object":
        properties = schema.get("properties", {})
        result["properties"] = {name: _simplified(value) for name, value in properties.items()}
    return result


@lru_cache
def _client() -> Any:
    # Imported on first use. It takes a noticeable part of a cold start, and /mcp never needs it.
    from google import genai
    from google.genai import types

    return genai.Client(
        api_key=settings.gemini_api_key.get_secret_value().strip(),
        http_options=types.HttpOptions(
            timeout=REQUEST_SECONDS * 1000,
            # The SDK would repeat a request up to four times without telling us.
            retry_options=types.HttpRetryOptions(attempts=1),
        ),
    ).aio


# Models without daily quota, and when to try them again. Per server instance, only to save time.
_exhausted: dict[str, float] = {}


async def ask(
    instructions: str,
    steps: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    usage: Usage,
    on_text: Callable[[str], None],
) -> Answer:
    """Send one question and return the complete answer. Text is also passed on as it arrives.

    The primary model gets a second try after a temporary failure, then the backup model gets
    one. Both may share one quota, so the backup is not expected to help against a 429.
    """
    failure = _Failure("model_unavailable")
    models = [name for name in (settings.gemini_model, settings.gemini_backup_model) if name]
    for model in dict.fromkeys(models):
        if _exhausted.get(model, 0) > time.monotonic():
            failure = _Failure("quota_exhausted")
            continue
        for may_repeat in (True, False) if model == models[0] else (False,):
            if usage.requests >= MAX_REQUESTS:
                raise ModelError(failure.code, failure.retry_after)
            shown = False

            def show(text: str) -> None:
                nonlocal shown
                shown = True
                on_text(text)

            started = time.monotonic()
            usage.requests += 1
            try:
                with anyio.fail_after(REQUEST_SECONDS):
                    answer = await _request(model, instructions, steps, tools, usage, show)
                usage.model = model
                return answer
            except Exception as error:
                # The SDK's own error classes are not public. All errors end up in the same few
                # groups anyway, and only the group and the class name are kept.
                failure = _classify(error)
                reason = type(error).__name__
            finally:
                usage.seconds += time.monotonic() - started
            usage.failed_requests += 1
            logger.warning("Gemini request failed: %s, %s (%s)", model, failure.code, reason)
            if failure.code == "quota_exhausted":
                _exhausted[model] = time.monotonic() + SKIP_EXHAUSTED_SECONDS
            # Part of an answer is already on the user's screen, so do not start another one.
            if shown or not failure.try_backup:
                raise ModelError(failure.code, failure.retry_after)
            if not may_repeat or failure.wait is None or failure.wait > MAX_WAIT:
                break
            if usage.waited + failure.wait > MAX_TOTAL_WAIT:
                break
            usage.waited += failure.wait
            await anyio.sleep(failure.wait)
    raise ModelError(failure.code, failure.retry_after)


async def _request(
    model: str,
    instructions: str,
    steps: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    usage: Usage,
    on_text: Callable[[str], None],
) -> Answer:
    stream = await _client().interactions.create(
        model=model,
        system_instruction=instructions,
        input=steps,
        tools=tools,
        stream=True,
        store=False,  # Google keeps no copy of the conversation for later requests
        generation_config={"thinking_level": "low", "max_output_tokens": 2048},
    )
    parts: dict[int, dict[str, Any]] = {}
    status = None
    async with stream:
        async for event in stream:
            if event.event_type == "step.start":
                parts[event.index] = _begin(event.step)
            elif event.event_type == "step.delta":
                _extend(parts[event.index], event.delta, on_text)
            elif event.event_type == "error":
                message = getattr(event.error, "message", None) or ""
                raise _failure(getattr(event.error, "code", None), message)
            elif event.event_type == "interaction.completed":
                status = event.interaction.status
                _count(usage, event.interaction.usage)
    # Without the final event the answer is incomplete, and a proposed call could be cut off.
    if status not in ("completed", "requires_action", "incomplete"):
        raise _Failure("model_unavailable")

    calls = []
    for part in parts.values():
        if part["type"] == "function_call":
            part["arguments"] = _arguments(part.pop("json"), part["arguments"])
            calls.append(Call(part["id"], part["name"], part["arguments"]))
    if calls and status == "incomplete":
        raise _Failure("model_unavailable")
    text = "".join(
        content["text"]
        for part in parts.values()
        if part["type"] == "model_output"
        for content in part["content"]
    )
    return Answer(text=text, calls=calls, steps=list(parts.values()))


def _begin(step: Any) -> dict[str, Any]:
    if step.type == "function_call":
        return {
            "type": "function_call", "id": step.id, "name": step.name,
            "arguments": step.arguments or {}, "json": "",
        }
    if step.type == "thought":
        # Encrypted. It is sent back within one chat message, but never stored or shown.
        return {"type": "thought", "signature": step.signature or ""}
    if step.type == "model_output":
        return {"type": "model_output", "content": [{"type": "text", "text": ""}]}
    raise _Failure("model_unavailable")


def _extend(part: dict[str, Any], delta: Any, on_text: Callable[[str], None]) -> None:
    if delta.type == "text" and part["type"] == "model_output":
        part["content"][0]["text"] += delta.text
        if delta.text:
            on_text(delta.text)
    elif delta.type == "arguments_delta":
        part["json"] += delta.arguments or ""
    elif delta.type == "thought_signature":
        part["signature"] += delta.signature or ""


def _arguments(text: str, given: dict[str, Any]) -> dict[str, Any]:
    try:
        arguments = json.loads(text) if text else given
    except ValueError:
        raise _Failure("model_unavailable") from None
    if not isinstance(arguments, dict):
        raise _Failure("model_unavailable")
    # null means the same as leaving an argument out.
    return {name: value for name, value in arguments.items() if value is not None}


def _count(usage: Usage, reported: Any) -> None:
    if reported is not None:
        usage.input_tokens += reported.total_input_tokens or 0
        usage.output_tokens += reported.total_output_tokens or 0
        usage.thinking_tokens += reported.total_thought_tokens or 0


def _classify(error: Exception) -> _Failure:
    if isinstance(error, _Failure):
        return error
    # Timeouts and broken connections have no status and no body.
    body = getattr(error, "body", None)
    details = body.get("error") if isinstance(body, dict) else None
    code = details.get("code") if isinstance(details, dict) else None
    headers = getattr(getattr(error, "response", None), "headers", {})
    status = getattr(error, "status_code", None)
    return _failure(code, json.dumps(body), status, headers.get("retry-after"))


def _failure(
    code: Any, body: str, status: int | None = None, retry_after: str | None = None
) -> _Failure:
    """Decide what to do about an error. The codes are in Gemini's "API errors" documentation."""
    if status == 429 or code in ("rate_limit_exceeded", "too_many_requests", "quota_exceeded"):
        per_day = re.search(r"per_?\s?day", body, re.IGNORECASE)
        if per_day or (code == "quota_exceeded" and not re.search("minute", body, re.IGNORECASE)):
            return _Failure("quota_exhausted", wait=None)
        said = re.search(r"retry(?:Delay\W+|\s+in\s+)([\d.]+)\s*s", body, re.IGNORECASE)
        if retry_after and retry_after.isdigit():
            wait = float(retry_after)
        else:
            # Some randomness, so that waiting requests do not all return at the same moment.
            wait = float(said[1]) if said else 2 + random.random()
        return _Failure("busy", wait=wait, retry_after=max(1, round(wait)))
    if code in ("safety", "recitation", "language", "prohibited_content", "spii", "blocklist",
                "content_blocked"):
        return _Failure("refused", try_backup=False)
    if status in (400, 401, 402, 403) or code in ("invalid_request", "authentication",
                                                  "permission_denied", "failed_precondition"):
        # Our own mistake or an unusable key. Trying again cannot help.
        return _Failure("model_unavailable", try_backup=False)
    if status == 404 or code in ("not_found", "model_not_found"):
        return _Failure("model_unavailable", wait=None)
    return _Failure("model_unavailable")
