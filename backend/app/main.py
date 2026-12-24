from typing import Literal

from fastapi import FastAPI
from pydantic import BaseModel

from app.config import settings

app = FastAPI(
    title=settings.app_name,
    description="Backend for Twiggy Genie, a conversational food ordering assistant.",
    version="0.1.0",
)


class HealthResponse(BaseModel):
    status: Literal["ok"]
    service: Literal["twiggy-genie"]


@app.get("/health")
async def health() -> HealthResponse:
    """Report that the process is running. Checks no external dependency."""
    return HealthResponse(status="ok", service="twiggy-genie")
