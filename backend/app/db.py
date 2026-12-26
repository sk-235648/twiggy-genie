"""Database access: connection settings, transactions and the base class for models.

Importing this module opens no connection and needs no credentials.
"""

import atexit
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from functools import lru_cache
from typing import Any, Literal

from psycopg.errors import UndefinedTable
from pydantic import SecretStr
from sqlalchemy import URL, Engine, MetaData, create_engine, make_url
from sqlalchemy.exc import ArgumentError, DBAPIError, OperationalError
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import settings

UrlName = Literal["DATABASE_URL", "DIRECT_DATABASE_URL"]


class Base(DeclarativeBase):
    """Base class for all models."""

    # Predictable constraint names, so later migrations can refer to them.
    metadata = MetaData(
        naming_convention={
            "pk": "pk_%(table_name)s",
            "fk": "fk_%(table_name)s_%(column_0_N_name)s",
            "uq": "uq_%(table_name)s_%(column_0_N_name)s",
            "ix": "ix_%(table_name)s_%(column_0_N_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
        }
    )


class DatabaseConfigError(RuntimeError):
    """A connection string is missing or unusable. The message never contains its value."""


def database_url(name: UrlName) -> URL:
    """Return one of the application's connection strings, ready for SQLAlchemy."""
    return parse_url(name, getattr(settings, name.lower()))


def parse_url(name: str, secret: SecretStr) -> URL:
    """Check a connection string and select the psycopg 3 driver.

    Everything else, including sslmode and channel_binding, is kept as given.
    """
    value = secret.get_secret_value().strip()
    if not value:
        raise DatabaseConfigError(f"{name} is not set")

    # Parsing errors can quote part of the password, so they are dropped, not chained.
    url = None
    with suppress(ArgumentError, ValueError):
        url = make_url(value)
    if (
        url is None
        or url.drivername not in ("postgres", "postgresql", "postgresql+psycopg")
        or not url.host
        or not url.database
    ):
        raise DatabaseConfigError(f"{name} is not a valid PostgreSQL URL")
    return url.set(drivername="postgresql+psycopg")


def create_database_engine(url: URL, **options: Any) -> Engine:
    """Create an engine with the settings that every connection in this project needs."""
    # Neon's pooler can run each transaction on a different server connection,
    # so do not depend on statements prepared earlier.
    connect_args: dict[str, Any] = {"prepare_threshold": None}
    if "connect_timeout" not in url.query:
        connect_args["connect_timeout"] = 10  # seconds; Neon may need to wake up
    # hide_parameters keeps bound values, such as tokens, out of errors and logs.
    return create_engine(url, hide_parameters=True, connect_args=connect_args, **options)


@lru_cache
def get_engine() -> Engine:
    """Return the application's engine, created on first use. It connects on the first query."""
    engine = create_database_engine(
        database_url("DATABASE_URL"),
        # The limit is per application instance: ten instances may open 50 connections.
        pool_size=5,
        max_overflow=0,
        pool_timeout=10,
        # Neon sleeps after five idle minutes. Replace older connections and test the rest.
        pool_recycle=240,
        pool_pre_ping=True,
    )
    atexit.register(engine.dispose)
    return engine


# Objects stay readable after the transaction has ended.
SessionFactory = sessionmaker(expire_on_commit=False)


@contextmanager
def transaction() -> Iterator[Session]:
    """Run one unit of work: commit on success, roll back on any error, always close.

    Errors, including a failed commit, reach the caller. Report success only after
    the block has ended. Do not open a second transaction inside the first, share the
    session between threads, or wait for slow work such as an LLM call inside it.
    """
    with SessionFactory(bind=get_engine()) as session, session.begin():
        yield session


def safe_reason(error: Exception) -> str:
    """Describe a database failure in fixed words.

    Driver messages can contain hostnames and usernames, so they are never repeated.
    """
    if isinstance(error, DatabaseConfigError):
        return str(error)
    if not isinstance(error, DBAPIError):
        return f"unexpected error ({type(error).__name__})"
    if isinstance(error.orig, UndefinedTable):
        return "the tables do not exist yet, so run the migrations first"
    if not isinstance(error, OperationalError):
        return f"the database refused the request ({type(error.orig).__name__})"
    message = str(error.orig).lower()
    for clue, reason in (
        ("timeout", "the connection timed out"),
        ("authentication failed", "the username or password was rejected"),
        ("resolve host", "the hostname could not be found"),
        ("ssl", "a secure TLS connection could not be made"),
        ("certificate", "a secure TLS connection could not be made"),
        ("channel binding", "a secure TLS connection could not be made"),
        ("connection refused", "the server refused the connection"),
        ("does not exist", "the database or role does not exist"),
    ):
        if clue in message:
            return reason
    return "the connection failed"
