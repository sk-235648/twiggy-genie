"""Keeps the tests away from the real database."""

import os

import pytest

from app import config

# What backend/.env really contains. Used only to prove that the test database is another one.
real_settings = config.settings

# The application gets no connection strings in tests. An empty variable takes priority
# over backend/.env. This must happen before app.db is imported, here or in a test.
for name in ("DATABASE_URL", "DIRECT_DATABASE_URL", "TEST_DATABASE_URL"):
    os.environ[name] = ""
config.settings = config.Settings()

from isolation import isolated_url  # noqa: E402


@pytest.fixture(scope="session")
def test_url():
    """The isolated test database. Skips if there is none, fails if it might be the real one."""
    if not real_settings.test_database_url.get_secret_value().strip():
        pytest.skip("TEST_DATABASE_URL is not set")
    return isolated_url(real_settings)
