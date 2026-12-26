"""Proves that the test database is not the real one, before anything connects to it."""

import re

from sqlalchemy import URL

from app.config import Settings
from app.db import parse_url

# The first part of a Neon hostname is the endpoint ID, with "-pooler" added for pooling.
NEON_HOST = re.compile(r"(ep-[a-z0-9-]+?)(-pooler)?\.[a-z0-9.-]+\.neon\.tech")

# Other options, such as host or options, could send the connection somewhere else.
HARMLESS_OPTIONS = {"sslmode", "channel_binding", "connect_timeout", "application_name"}


class NotIsolatedError(Exception):
    """The test database might be the real one. The message never contains a hostname."""


def _endpoint(name: str, url: URL) -> tuple[str, bool]:
    """Return the endpoint ID and whether the connection is pooled."""
    match = NEON_HOST.fullmatch((url.host or "").lower().rstrip("."))
    if match is None:
        raise NotIsolatedError(f"{name} does not point to a Neon endpoint")
    if not HARMLESS_OPTIONS.issuperset(url.query):
        raise NotIsolatedError(f"{name} has options that could change where it connects")
    return match[1], match[2] is not None


def isolated_url(settings: Settings) -> URL:
    """Return the test URL, or raise unless it uses another endpoint than both real URLs.

    A Neon branch has only one endpoint that can write, so another endpoint is another branch.
    """
    url = parse_url("TEST_DATABASE_URL", settings.test_database_url)
    endpoint, pooled = _endpoint("TEST_DATABASE_URL", url)
    for name in ("DATABASE_URL", "DIRECT_DATABASE_URL"):
        real_url = parse_url(name, getattr(settings, name.lower()))
        if _endpoint(name, real_url)[0] == endpoint:
            raise NotIsolatedError(f"TEST_DATABASE_URL uses the same Neon endpoint as {name}")
    if pooled:
        # The tests select a schema for a whole session, which the pooler does not support.
        raise NotIsolatedError("TEST_DATABASE_URL must be the direct connection string")
    return url
