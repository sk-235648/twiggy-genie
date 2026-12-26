"""Unit tests for the guard that keeps integration tests off the real database."""

import pytest

from app import config, db
from app.config import Settings
from app.db import DatabaseConfigError
from isolation import NotIsolatedError, isolated_url


def url(host, options="sslmode=require&channel_binding=require"):
    return f"postgresql://fake_user:fake_password@{host}/fake_db?{options}"


REAL = "ep-real-a1.us-east-1.aws.neon.tech"
REAL_POOLED = "ep-real-a1-pooler.us-east-1.aws.neon.tech"
TEST = "ep-test-b2.us-east-1.aws.neon.tech"


def settings(test=url(TEST), pooled=url(REAL_POOLED), direct=url(REAL)):
    return Settings(
        _env_file=None, test_database_url=test, database_url=pooled, direct_database_url=direct
    )


def test_the_application_has_no_connection_strings_in_tests():
    for current in (config.settings, db.settings):
        for name in ("database_url", "direct_database_url", "test_database_url"):
            assert not getattr(current, name).get_secret_value()


def test_another_endpoint_is_accepted():
    assert isolated_url(settings()).host == TEST


@pytest.mark.parametrize(
    "host",
    [
        REAL,
        REAL_POOLED,
        REAL.upper(),
        f"{REAL}.",
        "ep-real-a1.c-2.us-east-1.aws.neon.tech",  # the same endpoint under a longer name
    ],
)
@pytest.mark.parametrize("other", ["pooled", "direct"])
def test_the_real_endpoint_is_refused_however_it_is_written(host, other):
    # Only one of the two real URLs uses the endpoint, so each comparison is needed.
    elsewhere = {other: url("ep-other-c3.us-east-1.aws.neon.tech")}
    with pytest.raises(NotIsolatedError, match="same Neon endpoint"):
        isolated_url(settings(test=url(host), **elsewhere))


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"test": ""}, "TEST_DATABASE_URL is not set"),
        ({"pooled": ""}, "DATABASE_URL is not set"),
        ({"direct": ""}, "DIRECT_DATABASE_URL is not set"),
        ({"direct": "not a url"}, "DIRECT_DATABASE_URL is not a valid"),
        ({"test": url("localhost")}, "TEST_DATABASE_URL does not point to a Neon"),
        ({"test": url("ep-test-b2.neon.tech.example.com")}, "does not point to a Neon"),
        ({"pooled": url("10.0.0.1")}, "DATABASE_URL does not point to a Neon"),
        ({"test": url(TEST, f"host={REAL}")}, "could change where it connects"),
        ({"test": url(TEST, "options=endpoint%3Dep-real-a1")}, "could change where it connects"),
        ({"direct": url(REAL, "hostaddr=10.0.0.1")}, "could change where it connects"),
        ({"test": url("ep-test-b2-pooler.us-east-1.aws.neon.tech")}, "must be the direct"),
    ],
)
def test_anything_uncertain_is_refused_without_details(changes, reason):
    with pytest.raises((NotIsolatedError, DatabaseConfigError), match=reason) as caught:
        isolated_url(settings(**changes))
    for secret in ("fake_", "ep-", "neon.tech", "10.0.0.1", "localhost"):
        assert secret not in str(caught.value)
