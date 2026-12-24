from typing import Literal

from mcp.server import MCPServer
from mcp.server.auth.settings import AuthSettings
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import BaseModel

from app.config import settings
from app.probe import ProbeTokenVerifier

mcp = MCPServer(
    "twiggy-genie",
    token_verifier=ProbeTokenVerifier(),
    # The SDK requires issuer_url, but only publishes it when resource_server_url
    # is set. There is no OAuth server here, so nothing is advertised.
    auth=AuthSettings(issuer_url="https://unused.invalid", resource_server_url=None),
)


class PingResult(BaseModel):
    status: Literal["ok"]
    message: Literal["pong"]


@mcp.tool()
async def ping() -> PingResult:
    """Check that the MCP server is reachable."""
    return PingResult(status="ok", message="pong")


mcp_app = mcp.streamable_http_app(
    stateless_http=True,
    # None keeps the SDK default, which accepts only localhost Host headers.
    transport_security=(
        TransportSecuritySettings(allowed_hosts=[settings.mcp_public_host])
        if settings.mcp_public_host
        else None
    ),
)
# Serve /mcp only; do not redirect /mcp/ to it.
mcp_app.router.redirect_slashes = False
