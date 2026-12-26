"""Runs the real application on a free port and connects official MCP clients to it."""

import contextlib
import socket
import threading
import time

import httpx2
import uvicorn
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from app.main import create_app

# Both protocol generations that MCP clients use today. An "auto" client falls back to the
# older one if the server needs more than ten seconds for its first answer.
MODES = {"legacy": "2025-11-25", "auto": "2026-07-28"}


@contextlib.contextmanager
def live_server():
    """Yield the URL of a new server. It runs in a thread, so the tests' patches apply to it."""
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{listener.getsockname()[1]}"
        server = uvicorn.Server(uvicorn.Config(create_app(), log_config=None))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        deadline = time.monotonic() + 20
        while not server.started:
            assert thread.is_alive() and time.monotonic() < deadline, "the server did not start"
            time.sleep(0.02)
        try:
            yield url
        finally:
            server.should_exit = True
            thread.join(timeout=20)


@contextlib.asynccontextmanager
async def connect(url, token, mode="auto"):
    """Connect the way MCP applications do: over HTTP, with a bearer token."""
    headers = {"Authorization": f"Bearer {token}"}
    async with httpx2.AsyncClient(headers=headers, timeout=60) as http_client:
        transport = streamable_http_client(f"{url}/mcp", http_client=http_client)
        async with Client(transport, mode=mode) as client:
            yield client
