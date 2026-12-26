import logging
from typing import Literal

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.exc import SQLAlchemyError

from app.config import settings
from app.db import DatabaseConfigError, safe_reason
from app.routes import evaluation_router, web_router

logger = logging.getLogger(__name__)

app = FastAPI(
    title=settings.app_name,
    description="Backend for Twiggy Genie, a conversational food ordering assistant.",
    version="0.1.0",
)
app.include_router(web_router)
app.include_router(evaluation_router)


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, error: RequestValidationError) -> JSONResponse:
    """Say what is wrong. FastAPI's own version repeats the submitted values, even passwords."""
    problems = [{key: problem[key] for key in ("type", "loc", "msg")} for problem in error.errors()]
    return JSONResponse({"detail": problems}, status_code=422)


@app.exception_handler(SQLAlchemyError)
@app.exception_handler(DatabaseConfigError)
async def database_failure(request: Request, error: Exception) -> JSONResponse:
    """Database errors can contain hostnames and user data, so neither clients nor logs get them."""
    logger.error("Database failure: %s", safe_reason(error))
    return JSONResponse({"detail": "The service is temporarily unavailable"}, status_code=503)


class HealthResponse(BaseModel):
    status: Literal["ok"]
    service: Literal["twiggy-genie"]


@app.get("/health")
async def health() -> HealthResponse:
    """Report that the process is running. Checks no external dependency."""
    return HealthResponse(status="ok", service="twiggy-genie")
