import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import APIRouter, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.exc import SQLAlchemyError
from starlette.routing import Route

from app.cart import CommerceError
from app.config import settings
from app.conversations import ChatError
from app.db import DatabaseConfigError, safe_reason
from app.mcp_server import create_mcp_app
from app.routes import chat_router, commerce_router, evaluation_router, web_router

logger = logging.getLogger(__name__)
# Without this, Python drops the one line per chat message with its model requests and times.
logging.basicConfig()
logging.getLogger("app").setLevel(logging.INFO)

health_router = APIRouter()


class HealthResponse(BaseModel):
    status: Literal["ok"]
    service: Literal["twiggy-genie"]


@health_router.get("/health")
async def health() -> HealthResponse:
    """Report that the process is running. Checks no external dependency."""
    return HealthResponse(status="ok", service="twiggy-genie")


async def invalid_request(request: Request, error: RequestValidationError) -> JSONResponse:
    """Say what is wrong. FastAPI's own version repeats the submitted values, even passwords."""
    problems = [{key: problem[key] for key in ("type", "loc", "msg")} for problem in error.errors()]
    return JSONResponse({"detail": problems}, status_code=422)


async def refused_by_rules(request: Request, error: CommerceError) -> JSONResponse:
    """Say why a cart or order was refused. The code is for programs, the text for people."""
    return JSONResponse(
        {"detail": str(error), "code": error.code},
        status_code=404 if error.code.endswith(("_not_found", "_not_in_cart")) else 409,
        headers={"Cache-Control": "no-store"},
    )


async def refused_chat(request: Request, error: ChatError) -> JSONResponse:
    """Say why a chat message was not accepted. Nothing has happened."""
    body = {"detail": str(error), "code": error.code, "retry_after": error.retry_after}
    headers = {"Cache-Control": "no-store"}
    if error.retry_after is not None:
        headers["Retry-After"] = str(error.retry_after)
    return JSONResponse(body, status_code=error.status, headers=headers)


async def database_failure(request: Request, error: Exception) -> JSONResponse:
    """Database errors can contain hostnames and user data, so neither clients nor logs get them."""
    logger.error("Database failure: %s", safe_reason(error))
    return JSONResponse({"detail": "The service is temporarily unavailable"}, status_code=503)


def create_app() -> FastAPI:
    """Build the application. Its lifespan can run once, so each test server builds its own."""
    mcp_app = create_mcp_app()

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        # Only the outer application's lifespan runs by itself, so start the MCP server here.
        async with mcp_app.router.lifespan_context(mcp_app):
            yield

    app = FastAPI(
        title=settings.app_name,
        description="Backend for Twiggy Genie, a conversational food ordering assistant.",
        version="0.1.0",
        lifespan=lifespan,
        redirect_slashes=False,  # /mcp/ must not redirect to /mcp
    )
    app.add_exception_handler(RequestValidationError, invalid_request)
    app.add_exception_handler(CommerceError, refused_by_rules)
    app.add_exception_handler(ChatError, refused_chat)
    app.add_exception_handler(SQLAlchemyError, database_failure)
    app.add_exception_handler(DatabaseConfigError, database_failure)
    app.include_router(health_router)
    app.include_router(web_router)
    app.include_router(commerce_router)
    app.include_router(chat_router)
    app.include_router(evaluation_router)
    # One exact route. Mounting the MCP application at "/" would hide the REST API's own errors.
    app.router.routes.append(Route("/mcp", endpoint=mcp_app))
    return app


app = create_app()
