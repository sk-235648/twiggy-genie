# Twiggy Genie

Twiggy Genie is an AI-powered food ordering assistant for Twiggy. It will connect a conversational web experience to the Twiggy food delivery platform, helping users discover restaurants and dishes, get recommendations and manage their orders through natural conversation.

## Planned components

- **Twiggy Commerce API** – Backend service for restaurants, dishes, carts and orders.
- **Twiggy MCP Server** – Model Context Protocol server that exposes commerce capabilities as tools for the AI assistant.
- **Genie Web Application** – Chat-based web interface for interacting with Genie.

## Status

Under development. The backend currently provides its FastAPI foundation, a health endpoint and the restaurant and dish catalogue in PostgreSQL, loaded from the official dataset; the components above are not implemented yet.

## Backend

Commands are for PowerShell.

### Prerequisites

- Python 3.12 (uv downloads it if it is missing)
- [uv](https://docs.astral.sh/uv/)

### Setup

From the repository root:

```powershell
cd backend
uv venv --python 3.12
uv pip install -r requirements.txt
```

The application starts and the tests pass without any configuration. To change settings or use the database, copy the example file and edit it:

```powershell
Copy-Item .env.example .env
```

Git ignores `.env`. Never commit it or share its contents.

### Run

From `backend/`:

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

- Health endpoint: http://127.0.0.1:8000/health
- Swagger documentation: http://127.0.0.1:8000/docs
- OpenAPI schema: http://127.0.0.1:8000/openapi.json

### Database

Twiggy Genie uses PostgreSQL, hosted on [Neon](https://neon.com). Create a Neon project, open its connection details and copy two connection strings into `backend/.env`:

| Variable | Which string | Used by |
| --- | --- | --- |
| `DATABASE_URL` | Pooled: the hostname contains `-pooler` | The application |
| `DIRECT_DATABASE_URL` | Direct: the same hostname without `-pooler` | Migrations only |

A third one, `TEST_DATABASE_URL`, is needed only for the [integration tests](#test).

Paste them exactly as Neon shows them, including `sslmode` and `channel_binding`. A deployed application needs only `DATABASE_URL`.

Check both connections from `backend/`. This runs `SELECT 1` and changes nothing:

```powershell
.\.venv\Scripts\python.exe -m app.check_db
```

Both lines should say `OK` and `TLS on`. If one fails, it gives the reason without showing hostnames, usernames or passwords.

Each running copy of the application opens at most five database connections.

### Migrations

Tables are created and changed only by [Alembic](https://alembic.sqlalchemy.org/) migrations in `backend/migrations/versions/`. Nothing runs them automatically, neither at startup nor on deployment. The first one creates the `restaurants` and `dishes` tables and refuses to run if the database already contains other tables. From `backend/`:

```powershell
# Show which migration the database is on (prints no revision if none was applied)
.\.venv\Scripts\python.exe -m alembic current

# Create a migration from changed models, then review the new file. On an empty
# database this also creates Alembic's version table, so run "upgrade head" first
.\.venv\Scripts\python.exe -m alembic revision --autogenerate -m "describe the change"

# Preview the SQL of all migrations without connecting to the database
.\.venv\Scripts\python.exe -m alembic upgrade head --sql

# Apply all new migrations
.\.venv\Scripts\python.exe -m alembic upgrade head

# Undo the latest migration (this can delete data)
.\.venv\Scripts\python.exe -m alembic downgrade -1
```

### Load the catalogue

First place the dataset as described in [data/README.md](data/README.md) and apply the migrations. Then, from `backend/`:

```powershell
# Add missing records and correct changed ones
.\.venv\Scripts\python.exe -m app.seed

# Only compare the database with the files and show a summary
.\.venv\Scripts\python.exe -m app.seed --check
```

- All values are stored exactly as they are in the files, including spice level 0, repeated dish names and restaurant descriptions.
- Both files are checked completely before the database is used. Everything is then written in one transaction, read back and compared with the files. If anything is wrong, nothing is saved.
- Running it again is safe: records that already match are not written. Rows that are not in the files are reported, never deleted.

Two decisions about restaurants:

- **`is_open` alone decides whether a restaurant can take orders.** `open_hours` is kept as information to display. The dataset provides both, but enforcing the hours would make every restaurant unavailable from 02:00 to 10:00 India time.
- **Descriptions are untrusted.** Some contain instructions aimed at AI models. They are stored as they are and must only ever be treated as data.

### Test

From `backend/`:

```powershell
.\.venv\Scripts\python.exe -m pytest
```

The unit tests need no database or configuration. The integration tests use a real PostgreSQL database and are skipped unless `TEST_DATABASE_URL` is set. To run them, create a separate branch of the Neon project, for example `test`, and add its **direct** connection string to `backend/.env`. The dataset must be in place too.

The tests never use the real database. The application's connection strings are blanked while they run, and before connecting they check that `TEST_DATABASE_URL` belongs to a different Neon endpoint than both `DATABASE_URL` and `DIRECT_DATABASE_URL`. If that cannot be confirmed, for example because one of them is missing, the integration tests fail without connecting. All their work happens in temporary schemas that are removed at the end.

## AI usage log

| Date | Tool | Used for |
| --- | --- | --- |
| 2026-12-23 | Claude Opus 5.5 | Dataset validation script, data instructions and dataset ignore rules (commit `5ad1047`). |
| 2026-12-24 | Claude Code (Claude Opus 5.6) | FastAPI backend foundation, configuration, health endpoint, tests, ignore rules and this README. |
| 2026-12-26 | Claude Code (Claude Opus 5.6) | Python 3.12 alignment: version pin, setup instructions, and test runs on Python 3.12. |
| 2026-12-26 | Claude Code (Claude Opus 5.6) | PostgreSQL foundation: design, connection and transaction handling, Alembic setup, connectivity check, tests and documentation. |
| 2026-12-26 | Claude Code (Claude Opus 5.6) | Restaurant and dish catalogue: data model, migration, dataset seeding and verification, isolated integration tests and documentation. |
