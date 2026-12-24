import json
import os
import secrets
import socket
import subprocess
import sys
import time
from contextlib import contextmanager

import anyio
import httpx2
import pytest
from fastapi.testclient import TestClient
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from pydantic import SecretStr

from app.config import BACKEND_DIR, settings
from app.main import app

TOKEN = secrets.token_urlsafe(32)
AUTH = {"Authorization": f"Bearer {TOKEN}"}
PUBLIC_HOST = "mcp.example.com"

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
MCP_HEADERS = {"Accept": "application/json, text/event-stream"}


@contextmanager
def run_server(public_host=""):
    """Run the application in a real uvicorn process on a free port."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"

    process = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port)],
        cwd=BACKEND_DIR,
        env={**os.environ, "PROBE_MCP_TOKEN": TOKEN, "MCP_PUBLIC_HOST": public_host},
    )
    try:
        deadline = time.monotonic() + 30
        while True:
            assert process.poll() is None, "server exited during startup"
            assert time.monotonic() < deadline, "server did not start in time"
            try:
                httpx2.get(f"{url}/health", timeout=2).raise_for_status()
                break
            except httpx2.TransportError:
                time.sleep(0.1)
        yield url
    finally:
        process.terminate()
        process.wait(timeout=10)


@pytest.fixture(scope="module")
def server():
    with run_server() as url:
        yield url


@pytest.fixture
def anyio_backend():
    return "asyncio"


# Authentication


@pytest.mark.parametrize(
    "headers",
    [
        pytest.param({}, id="missing"),
        pytest.param({"Authorization": "Bearer wrong-token"}, id="wrong token"),
        pytest.param({"Authorization": TOKEN}, id="no scheme"),
        pytest.param({"Authorization": f"Basic {TOKEN}"}, id="wrong scheme"),
        pytest.param({"Authorization": "Bearer"}, id="scheme only"),
        pytest.param({"Authorization": "Bearer "}, id="empty token"),
        pytest.param({"Authorization": f"Bearer {TOKEN} extra"}, id="extra text"),
    ],
)
def test_invalid_credentials_return_401(monkeypatch, headers):
    monkeypatch.setattr(settings, "probe_mcp_token", SecretStr(TOKEN))

    response = TestClient(app).post("/mcp", json=INITIALIZE, headers=headers)

    assert response.status_code == 401
    assert response.headers["www-authenticate"].startswith("Bearer")


@pytest.mark.parametrize(
    "authorization",
    [
        pytest.param("Bearer ", id="empty token"),
        pytest.param("Bearer anything", id="any token"),
    ],
)
def test_mcp_is_closed_when_no_token_is_configured(monkeypatch, authorization):
    monkeypatch.setattr(settings, "probe_mcp_token", SecretStr(""))
    client = TestClient(app)

    response = client.post("/mcp", json=INITIALIZE, headers={"Authorization": authorization})

    assert response.status_code == 401
    assert client.get("/health").status_code == 200


# MCP


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("mode", "protocol_version"),
    [("legacy", "2025-11-25"), ("auto", "2026-07-28")],
)
async def test_real_client_discovers_and_calls_ping(server, mode, protocol_version):
    with anyio.fail_after(20):
        async with httpx2.AsyncClient(headers=AUTH, timeout=10) as http_client:
            transport = streamable_http_client(f"{server}/mcp", http_client=http_client)
            async with Client(transport, mode=mode) as client:
                assert client.protocol_version == protocol_version

                tools = (await client.list_tools()).tools
                assert [tool.name for tool in tools] == ["ping"]
                assert tools[0].input_schema["properties"] == {}
                assert set(tools[0].output_schema["required"]) == {"status", "message"}

                result = await client.call_tool("ping")
                assert not result.is_error
                assert result.structured_content == {"status": "ok", "message": "pong"}


def test_mcp_answers_directly_and_without_a_session(server):
    response = httpx2.post(f"{server}/mcp", json=INITIALIZE, headers=AUTH | MCP_HEADERS)

    assert response.status_code == 200
    assert "mcp-session-id" not in response.headers


@pytest.mark.parametrize("path", ["/mcp/", "/mcp/mcp", "/api/mcp"])
def test_other_mcp_paths_do_not_exist(server, path):
    response = httpx2.post(f"{server}{path}", json=INITIALIZE, headers=AUTH | MCP_HEADERS)

    assert response.status_code == 404


def test_only_the_configured_public_host_is_accepted():
    with run_server(public_host=PUBLIC_HOST) as url:
        statuses = {
            host: httpx2.post(
                f"{url}/mcp", json=INITIALIZE, headers=AUTH | MCP_HEADERS | {"Host": host}
            ).status_code
            for host in (PUBLIC_HOST, "evil.example.com", "localhost")
        }

    assert statuses == {PUBLIC_HOST: 200, "evil.example.com": 421, "localhost": 421}


# Existing routes and streaming


@pytest.mark.parametrize("path", ["/health", "/docs", "/openapi.json"])
def test_existing_routes_need_no_token(server, path):
    assert httpx2.get(f"{server}{path}").status_code == 200


def test_stream_delivers_three_events_progressively(server):
    events, arrivals = [], []

    with httpx2.stream("GET", f"{server}/probe/stream", timeout=10) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        for chunk in response.iter_text():
            events.append(chunk)
            arrivals.append(time.monotonic())

    assert "".join(events) == "".join(f"data: {json.dumps({'tick': n})}\n\n" for n in (1, 2, 3))
    # Sent over about two seconds. A buffered response would arrive all at once.
    assert arrivals[-1] - arrivals[0] > 1
