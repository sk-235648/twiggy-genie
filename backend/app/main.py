from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI
from pydantic import BaseModel

from app.config import settings
from app.mcp_server import mcp, mcp_app
from app.probe import router as probe_router


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    # A mounted app's own lifespan never runs, so start the MCP server here.
    async with mcp.session_manager.run():
        yield


app = FastAPI(
    title=settings.app_name,
    description="Backend for Twiggy Genie, a conversational food ordering assistant.",
    version="0.1.0",
    lifespan=lifespan,
)


class HealthResponse(BaseModel):
    status: Literal["ok"]
    service: Literal["twiggy-genie"]


@app.get("/health")
async def health() -> HealthResponse:
    """Report that the process is running. Checks no external dependency."""
    return HealthResponse(status="ok", service="twiggy-genie")


app.include_router(probe_router)

# Keep this last: a mount at "/" matches every path not already handled above.
app.mount("/", mcp_app)
