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


settings = Settings()
