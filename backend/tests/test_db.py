"""Unit tests for the database foundation. They use a fake driver and invented credentials.

They check that this project uses SQLAlchemy correctly, not how PostgreSQL behaves.
That needs a real database: see test_catalogue_db.py.
"""

import re
import subprocess
import sys
import traceback
from unittest.mock import MagicMock

import alembic.config
import psycopg
import pytest
from psycopg.errors import UndefinedTable, UniqueViolation
from pydantic import ValidationError
from sqlalchemy import make_url
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import OperationalError, ProgrammingError
from sqlalchemy.pool import QueuePool
from sqlalchemy.schema import CreateIndex, CreateTable

from app import check_db, db, models
from app.config import BACKEND_DIR, Settings

USER, PASSWORD = "fake_user", "fake-pa/ss@word%"
ENCODED_PASSWORD = "fake-pa%2Fss%40word%25"
POOLED_HOST = "ep-fake-1-pooler.us-east-1.aws.neon.tech"
DIRECT_HOST = "ep-fake-1.us-east-1.aws.neon.tech"
OPTIONS = "sslmode=require&channel_binding=require"
POOLED_URL = f"postgresql://{USER}:{ENCODED_PASSWORD}@{POOLED_HOST}/fake_db?{OPTIONS}"
DIRECT_URL = f"postgresql://{USER}:{ENCODED_PASSWORD}@{DIRECT_HOST}/fake_db?{OPTIONS}"

# Worse than a real driver message, which leaves out the password.
DRIVER_MESSAGE = (
    f'connection to server at "{POOLED_HOST}" or "{DIRECT_HOST}" failed: FATAL: '
    f'password authentication failed for user "{USER}" {PASSWORD} {ENCODED_PASSWORD}'
)


def assert_no_secrets(text):
    for secret in (USER, PASSWORD, ENCODED_PASSWORD, "ep-fake-1", "neon.tech", "fake_db"):
        assert secret not in text


@pytest.fixture
def configure(monkeypatch):
    """Replace the connection strings for one test."""

    def apply(pooled=POOLED_URL, direct=DIRECT_URL):
        fake = Settings(_env_file=None, database_url=pooled, direct_database_url=direct)
        monkeypatch.setattr(db, "settings", fake)

    db.get_engine.cache_clear()
    yield apply
    db.get_engine.cache_clear()


@pytest.fixture
def driver_calls(monkeypatch):
    """Record what psycopg is asked to connect to, then fail with a revealing message."""
    calls = []

    def connect(*args, **kwargs):
        calls.append(kwargs)
        raise psycopg.OperationalError(DRIVER_MESSAGE)

    monkeypatch.setattr(psycopg, "connect", connect)
    return calls


# Settings


def test_importing_the_app_creates_no_engine():
    code = (
        "import psycopg; psycopg.connect = None\n"
        "import app.main, app.check_db, app.db\n"
        "print(app.db.get_engine.cache_info().currsize)"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], cwd=BACKEND_DIR, capture_output=True, text=True, timeout=60
    )

    assert (result.returncode, result.stdout.strip()) == (0, "0"), result.stderr


def test_settings_hide_the_connection_strings():
    settings = Settings(_env_file=None, database_url=POOLED_URL, direct_database_url=DIRECT_URL)

    for text in (repr(settings), str(settings), repr(settings.model_dump()), settings.model_dump_json()):
        assert_no_secrets(text)


def test_settings_errors_hide_the_rejected_value():
    with pytest.raises(ValidationError) as caught:
        Settings(_env_file=None, database_url=[PASSWORD])

    assert_no_secrets(str(caught.value))


# Connection strings


@pytest.mark.parametrize("scheme", ["postgres", "postgresql", "postgresql+psycopg"])
def test_url_uses_psycopg_and_keeps_everything_else(configure, scheme):
    configure(pooled=POOLED_URL.replace("postgresql", scheme, 1))

    url = db.database_url("DATABASE_URL")

    assert url.drivername == "postgresql+psycopg"
    assert (url.username, url.password, url.host, url.database) == (
        USER,
        PASSWORD,
        POOLED_HOST,
        "fake_db",
    )
    assert dict(url.query) == {"sslmode": "require", "channel_binding": "require"}


@pytest.mark.parametrize("name", ["DATABASE_URL", "DIRECT_DATABASE_URL"])
@pytest.mark.parametrize("value", ["", "  \n"])
def test_missing_url_is_reported_by_name(configure, name, value):
    configure(pooled=value, direct=value)

    with pytest.raises(db.DatabaseConfigError, match=f"^{name} is not set$"):
        db.database_url(name)


@pytest.mark.parametrize(
    "value",
    [
        pytest.param(PASSWORD, id="not a URL"),
        pytest.param(f"postgresql://{USER}:x@{POOLED_HOST}:54{PASSWORD}", id="password in the port"),
        pytest.param(POOLED_URL.replace("postgresql", "mysql", 1), id="another database"),
        pytest.param(POOLED_URL.replace("postgresql", "postgresql+asyncpg", 1), id="another driver"),
        pytest.param(f"postgresql://{USER}:{ENCODED_PASSWORD}@{POOLED_HOST}", id="no database"),
        pytest.param(f"postgresql://{USER}:{ENCODED_PASSWORD}@/fake_db", id="no host"),
    ],
)
def test_invalid_url_is_refused_without_revealing_it(configure, value):
    configure(pooled=value)

    with pytest.raises(db.DatabaseConfigError) as caught:
        db.database_url("DATABASE_URL")

    assert str(caught.value) == "DATABASE_URL is not a valid PostgreSQL URL"
    assert caught.value.__context__ is None
    assert_no_secrets("".join(traceback.format_exception(caught.value)))


# Engine


def test_application_engine_uses_the_pooled_url_and_bounded_pool(configure, driver_calls):
    configure()
    engine = db.get_engine()

    assert db.get_engine() is engine
    assert driver_calls == []  # Creating the engine does not connect.
    assert isinstance(engine.pool, QueuePool)
    assert engine.pool.size() == 5
    assert not engine.echo
    assert engine.hide_parameters

    with pytest.raises(OperationalError):
        engine.connect()

    [received] = driver_calls
    assert received["host"] == POOLED_HOST
    assert received["password"] == PASSWORD
    assert (received["sslmode"], received["channel_binding"]) == ("require", "require")
    assert received["connect_timeout"] == 10
    assert received["prepare_threshold"] is None


def test_connect_timeout_in_the_url_is_respected(configure, driver_calls):
    configure(pooled=f"{POOLED_URL}&connect_timeout=3")

    with pytest.raises(OperationalError):
        db.get_engine().connect()

    assert int(driver_calls[0]["connect_timeout"]) == 3


def test_engine_is_disposed_when_the_process_exits(configure, monkeypatch):
    registered = []
    monkeypatch.setattr(db.atexit, "register", registered.append)
    configure()

    engine = db.get_engine()

    assert registered == [engine.dispose]


# Transactions


@pytest.fixture
def driver(monkeypatch):
    """A fake psycopg connection behind a real SQLAlchemy engine, pool and session."""
    connection = MagicMock()
    engine = db.create_database_engine(
        make_url(POOLED_URL).set(drivername="postgresql+psycopg"),
        creator=lambda: connection,
        pool_size=1,
        max_overflow=0,
        pool_timeout=1,
        _initialize=False,  # Skips the version queries that a fake cannot answer.
    )
    monkeypatch.setattr(db, "get_engine", lambda: engine)
    connection.engine = engine
    return connection


def test_transaction_commits_and_releases_the_connection(driver):
    with db.transaction() as session:
        session.connection()
        assert driver.engine.pool.checkedout() == 1
        driver.commit.assert_not_called()

    driver.commit.assert_called_once()
    assert driver.engine.pool.checkedout() == 0


def test_transaction_rolls_back_and_reraises(driver):
    error = LookupError("from the caller")

    with pytest.raises(LookupError) as caught, db.transaction() as session:
        session.connection()
        raise error

    assert caught.value is error
    driver.commit.assert_not_called()
    driver.rollback.assert_called()
    assert driver.engine.pool.checkedout() == 0


def test_failed_commit_reaches_the_caller(driver):
    driver.commit.side_effect = psycopg.OperationalError("server closed the connection")
    finished = False

    with pytest.raises(OperationalError):
        with db.transaction() as session:
            session.connection()
        finished = True

    assert not finished
    assert driver.engine.pool.checkedout() == 0


def test_a_new_transaction_works_after_a_failed_one(driver):
    # The pool holds one connection, so this would time out if it had leaked.
    with pytest.raises(LookupError), db.transaction() as session:
        session.connection()
        raise LookupError

    with db.transaction() as session:
        session.connection()

    driver.commit.assert_called_once()


def test_transaction_without_configuration_fails_clearly(configure):
    configure(pooled="")

    with pytest.raises(db.DatabaseConfigError, match="DATABASE_URL is not set"):
        with db.transaction():
            pytest.fail("the block must not run")


# Connectivity check


def test_check_reports_driver_errors_without_details(configure, driver_calls, capsys):
    configure()

    assert check_db.main() == 1

    output = capsys.readouterr()
    assert [call["host"] for call in driver_calls] == [POOLED_HOST, DIRECT_HOST]
    assert output.out.count("the username or password was rejected") == 2
    assert_no_secrets(output.out + output.err)


@pytest.mark.parametrize(
    ("message", "reason"),
    [
        ("connection timeout expired", "the connection timed out"),
        (f"failed to resolve host '{POOLED_HOST}'", "the hostname could not be found"),
        ("SSL error: certificate verify failed", "a secure TLS connection could not be made"),
        (f"something new about {USER} at {POOLED_HOST}", "the connection failed"),
    ],
)
def test_connection_failures_are_described_in_fixed_words(message, reason):
    error = OperationalError(None, None, psycopg.OperationalError(message))

    assert db.safe_reason(error) == reason


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (UndefinedTable(DRIVER_MESSAGE), "the tables do not exist yet, so run the migrations first"),
        (UniqueViolation(DRIVER_MESSAGE), "the database refused the request (UniqueViolation)"),
    ],
)
def test_refused_statements_are_described_without_details(error, reason):
    assert db.safe_reason(ProgrammingError("SELECT 1", None, error)) == reason


def test_unexpected_errors_are_named_but_not_quoted():
    assert db.safe_reason(KeyError(PASSWORD)) == "unexpected error (KeyError)"


def test_check_notices_swapped_urls(configure, driver_calls, capsys):
    configure(pooled=DIRECT_URL, direct=POOLED_URL)

    assert check_db.main() == 1

    output = capsys.readouterr().out
    assert "this is Neon's direct URL, but the pooled one belongs here" in output
    assert "this is Neon's pooled URL, but the direct one belongs here" in output
    assert driver_calls == []
    assert_no_secrets(output)


@pytest.mark.parametrize(("ssl_in_use", "expected"), [(True, "TLS on"), (False, "TLS OFF")])
def test_check_reads_tls_from_the_open_connection(configure, monkeypatch, ssl_in_use, expected):
    # Both URLs say sslmode=require, so reading the URL would always give "on".
    configure()
    engine = MagicMock()
    connection = engine.connect.return_value.__enter__.return_value
    connection.connection.driver_connection.pgconn.ssl_in_use = ssl_in_use
    monkeypatch.setattr(check_db, "create_database_engine", lambda url, **options: engine)

    ok, detail = check_db.check("DATABASE_URL")

    assert ok
    assert expected in detail


# Migrations


def run_alembic(*arguments):
    alembic.config.main(argv=["-c", str(BACKEND_DIR / "alembic.ini"), *arguments])


def test_migrations_use_the_direct_url_and_hide_driver_errors(configure, driver_calls, capsys):
    configure()

    with pytest.raises(SystemExit) as stopped:
        run_alembic("current")

    output = capsys.readouterr()
    assert stopped.value.code != 0
    assert [call["host"] for call in driver_calls] == [DIRECT_HOST]
    assert "Cannot use the direct connection: the username or password was rejected" in (
        output.out + output.err
    )
    assert_no_secrets(output.out + output.err)


def test_migrations_never_fall_back_to_the_pooled_url(configure, driver_calls, capsys):
    configure(direct="")

    with pytest.raises(SystemExit):
        run_alembic("current")

    output = capsys.readouterr()
    assert "DIRECT_DATABASE_URL is not set" in output.out + output.err
    assert driver_calls == []


def test_migration_setup_loads_offline_without_credentials(configure, driver_calls):
    configure(pooled="", direct="")

    run_alembic("upgrade", "head", "--sql")  # Only prints SQL.

    assert driver_calls == []


def test_migrations_create_exactly_what_the_models_describe(capsys):
    """Compares the SQL, including CHECK constraints, which "alembic check" ignores."""

    def parts(sql):
        lines = (line.strip().rstrip(",;") for line in sql.splitlines())
        return sorted(line for line in lines if line)

    capsys.readouterr()
    run_alembic("upgrade", "head", "--sql")
    # Each migration follows a comment and ends by saving its version number.
    migrations = re.split(r"-- Running upgrade .*", capsys.readouterr().out)[1:]
    assert len(migrations) == 4
    migrated = "\n".join(re.split(r"(INSERT INTO|UPDATE) alembic_version", m)[0] for m in migrations)

    tables = models.Base.metadata.sorted_tables
    assert {table.name for table in tables} == {
        "restaurants", "dishes", "users", "access_tokens",
        "carts", "cart_items", "order_confirmations", "orders", "order_items",
        "conversations", "chat_usage",
    }
    statements = [CreateTable(table) for table in tables]
    statements += [CreateIndex(index) for table in tables for index in table.indexes]
    dialect = postgresql.dialect()
    described = "\n".join(str(statement.compile(dialect=dialect)) for statement in statements)
    assert parts(migrated) == parts(described)


def test_alembic_ini_contains_no_connection_string():
    text = (BACKEND_DIR / "alembic.ini").read_text()

    assert "sqlalchemy.url" not in text
    assert "://" not in text
