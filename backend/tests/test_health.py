import os
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import app

client = TestClient(app)


def test_health_returns_200():
    response = client.get("/health")

    assert response.status_code == 200


def test_health_returns_json():
    response = client.get("/health")

    assert response.headers["content-type"] == "application/json"


def test_health_returns_exact_body():
    response = client.get("/health")

    assert response.json() == {"status": "ok", "service": "twiggy-genie"}


def test_settings_need_no_environment():
    # An empty environment and no .env file: any setting without a default,
    # such as a required API key, would raise a ValidationError here.
    with patch.dict(os.environ, {}, clear=True):
        settings = Settings(_env_file=None)

    assert settings.app_name == "Twiggy Genie"
    assert settings.app_env == "development"


def test_application_starts():
    # Entering the context manager runs the application's startup and shutdown.
    with TestClient(app) as started_client:
        assert started_client.get("/health").status_code == 200
