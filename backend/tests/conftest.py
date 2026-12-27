"""Keeps the tests away from the real database."""

import contextlib
import io
import os

import pytest

from app import config

# What backend/.env really contains. Used only to prove that the test database is another one.
real_settings = config.settings

# The application gets no connection strings in tests. An empty variable takes priority
# over backend/.env. This must happen before app.db is imported, here or in a test.
# Without a public host, /mcp accepts localhost. Without a key, no test can use up Gemini's quota.
for name in (
    "DATABASE_URL", "DIRECT_DATABASE_URL", "TEST_DATABASE_URL", "MCP_PUBLIC_HOST",
    "GEMINI_API_KEY",
):
    os.environ[name] = ""
config.settings = config.Settings()

from alembic import command  # noqa: E402

from app import db, seed  # noqa: E402
from commerce import fill_catalogue  # noqa: E402
from database import migrate, temporary_schema  # noqa: E402
from isolation import isolated_url  # noqa: E402


@pytest.fixture(scope="session")
def test_url():
    """The isolated test database. Skips if there is none, fails if it might be the real one."""
    if not real_settings.test_database_url.get_secret_value().strip():
        pytest.skip("TEST_DATABASE_URL is not set")
    return isolated_url(real_settings)


@pytest.fixture(autouse=True)
def own_catalogue(request, monkeypatch):
    """A file can use both catalogues below. Without this, every test would get the one created last."""
    for name in ("official_catalogue", "kitchens"):
        if name in request.fixturenames:
            engine = request.getfixturevalue(name)
            monkeypatch.setattr(db, "get_engine", lambda: engine)


@pytest.fixture(scope="module")
def official_catalogue(test_url):
    """The application on a temporary schema that contains the official dataset."""
    if not seed.DATASET_DIR.is_dir():
        pytest.skip("the official dataset is not in data/raw/")
    with temporary_schema(test_url, connections=8) as engine, pytest.MonkeyPatch.context() as patch:
        migrate(engine, command.upgrade, "head")
        patch.setattr(db, "get_engine", lambda: engine)
        with contextlib.redirect_stdout(io.StringIO()):
            assert seed.main([]) == 0
        yield engine


@pytest.fixture(scope="module")
def kitchens(test_url):
    """The application on a temporary schema with the small catalogue from commerce.py."""
    with temporary_schema(test_url, connections=5) as engine, pytest.MonkeyPatch.context() as patch:
        migrate(engine, command.upgrade, "head")
        patch.setattr(db, "get_engine", lambda: engine)
        fill_catalogue()
        yield engine
