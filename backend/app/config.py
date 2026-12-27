from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Application settings, read from environment variables or backend/.env."""

    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env", extra="ignore", hide_input_in_errors=True
    )

    app_name: str = "Twiggy Genie"
    app_env: str = "development"

    # Public hostname that serves /mcp. Empty means that only localhost is accepted.
    mcp_public_host: str = ""

    # PostgreSQL connection strings. Empty means not configured; app/db.py checks them on use.
    database_url: SecretStr = SecretStr("")  # pooled, for the application
    direct_database_url: SecretStr = SecretStr("")  # direct, for migrations only
    test_database_url: SecretStr = SecretStr("")  # a separate Neon branch, for tests only

    # Gemini, for the chat only. Without a key the chat is unavailable, and the rest still works.
    gemini_api_key: SecretStr = SecretStr("")
    gemini_model: str = "gemini-3.5-flash-lite"
    # Gets one try when the primary model fails. Empty means none. It may share the same quota.
    gemini_backup_model: str = "gemini-3.1-flash-lite"
    # Per user, because all users share Gemini's free quota. Approvals do not count.
    chat_messages_per_minute: int = 8
    chat_messages_per_day: int = 60


settings = Settings()
