from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Application settings, read from environment variables or backend/.env."""

    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", extra="ignore")

    app_name: str = "Twiggy Genie"
    app_env: str = "development"

    # Public hostname that /mcp is served from. Empty means localhost only.
    mcp_public_host: str = ""

    # Temporary, for the deployment probe. Empty means every /mcp request is refused.
    probe_mcp_token: SecretStr = SecretStr("")


settings = Settings()
