"""Temporary code for the MCP deployment probe. Delete it when the probe is done."""

import asyncio
import json
import secrets
from collections.abc import AsyncIterator

from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from mcp.server.auth.provider import AccessToken, TokenVerifier

from app.config import settings

router = APIRouter()


class ProbeTokenVerifier(TokenVerifier):
    """Accepts the single token configured in PROBE_MCP_TOKEN."""

    async def verify_token(self, token: str) -> AccessToken | None:
        expected = settings.probe_mcp_token.get_secret_value()
        if not expected:
            return None
        if not secrets.compare_digest(token.encode(), expected.encode()):
            return None
        return AccessToken(token=token, client_id="probe", scopes=[])


async def tick_events() -> AsyncIterator[str]:
    for tick in (1, 2, 3):
        if tick > 1:
            await asyncio.sleep(1)
        yield f"data: {json.dumps({'tick': tick})}\n\n"


@router.get("/probe/stream")
async def probe_stream() -> StreamingResponse:
    """Send three server-sent events, one second apart, then close."""
    return StreamingResponse(
        tick_events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
