"""Helpers for integration tests. They only ever receive a URL that isolation.py accepted."""

import contextlib
import uuid

import pytest
from alembic.config import Config
from sqlalchemy import event, inspect
from sqlalchemy.exc import DBAPIError

from app import db
from app.config import BACKEND_DIR


@contextlib.contextmanager
def temporary_schema(url, connections=1):
    """Yield an engine that sees only a new, empty schema, and drop the schema at the end."""
    schema = f"test_{uuid.uuid4().hex}"
    engine = db.create_database_engine(
        url, pool_size=connections, max_overflow=0, pool_timeout=20
    )

    # First in line, so that SQLAlchemy also takes this schema as the default one.
    @event.listens_for(engine, "connect", insert=True)
    def use_schema(connection, _record):
        connection.autocommit = True
        connection.execute(f"CREATE SCHEMA IF NOT EXISTS {schema}")
        connection.execute(f"SET search_path TO {schema}")
        connection.autocommit = False

    try:
        with engine.connect():
            pass
    except DBAPIError as error:
        reason = db.safe_reason(error)  # the original message contains the hostname
        pytest.fail(f"Cannot use the test database: {reason}", pytrace=False)
    try:
        yield engine
    finally:
        with engine.begin() as connection:
            connection.exec_driver_sql(f"DROP SCHEMA {schema} CASCADE")
        engine.dispose()


def migrate(engine, action, *arguments):
    """Run an Alembic command on the test database, the same way as on the real one."""
    config = Config(BACKEND_DIR / "alembic.ini")
    with engine.connect() as connection:
        config.attributes["connection"] = connection
        action(config, *arguments)


def table_names(engine):
    with engine.connect() as connection:
        return set(inspect(connection).get_table_names())
