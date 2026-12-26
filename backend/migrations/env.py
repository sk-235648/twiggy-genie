"""Runs migrations over the direct connection. Used only by the alembic command."""

from logging.config import fileConfig

from alembic import context
from alembic.util import CommandError
from sqlalchemy import Connection
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.pool import NullPool

import app.models  # noqa: F401  Autogenerate only sees tables whose module is imported here.
from app.db import Base, DatabaseConfigError, create_database_engine, database_url, safe_reason

if context.config.config_file_name:
    fileConfig(context.config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def run_offline() -> None:
    """Print the SQL (alembic ... --sql). Needs no connection string."""
    context.configure(
        dialect_name="postgresql", target_metadata=target_metadata, literal_binds=True
    )
    with context.begin_transaction():
        context.run_migrations()


def run_on(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata)
    with context.begin_transaction():
        context.run_migrations()


def run_online() -> None:
    try:
        engine = create_database_engine(database_url("DIRECT_DATABASE_URL"), poolclass=NullPool)
        connection = engine.connect()
    except (DatabaseConfigError, SQLAlchemyError) as error:
        # The original error can contain the hostname and username.
        raise CommandError(f"Cannot use the direct connection: {safe_reason(error)}") from None

    with connection:
        run_on(connection)


# The tests pass their own connection to an isolated database.
supplied: Connection | None = context.config.attributes.get("connection")

if context.is_offline_mode():
    run_offline()
elif supplied is not None:
    run_on(supplied)
else:
    run_online()
