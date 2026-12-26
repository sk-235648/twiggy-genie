# Twiggy Genie

Twiggy Genie is an AI-powered food ordering assistant for Twiggy. It will connect a conversational web experience to the Twiggy food delivery platform, helping users discover restaurants and dishes, get recommendations and manage their orders through natural conversation.

## Planned components

- **Twiggy Commerce API** – Backend service for restaurants, dishes, carts and orders.
- **Twiggy MCP Server** – Model Context Protocol server that exposes commerce capabilities as tools for the AI assistant.
- **Genie Web Application** – Chat-based web interface for interacting with Genie.

## Status

Under development. The backend currently provides its FastAPI foundation, a health endpoint and the database foundation, without any tables yet; the components above are not implemented yet.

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

Paste them exactly as Neon shows them, including `sslmode` and `channel_binding`. A deployed application needs only `DATABASE_URL`.

Check both connections from `backend/`. This runs `SELECT 1` and changes nothing:

```powershell
.\.venv\Scripts\python.exe -m app.check_db
```

Both lines should say `OK` and `TLS on`. If one fails, it gives the reason without showing hostnames, usernames or passwords.

Each running copy of the application opens at most five database connections.

### Migrations

Tables are created and changed only by [Alembic](https://alembic.sqlalchemy.org/) migrations in `backend/migrations/versions/`. There are none yet. Nothing runs them automatically, neither at startup nor on deployment. From `backend/`:

```powershell
# Show which migration the database is on (prints no revision if none was applied)
.\.venv\Scripts\python.exe -m alembic current

# Create a migration from changed models, then review the new file
.\.venv\Scripts\python.exe -m alembic revision --autogenerate -m "describe the change"

# Preview the SQL of all migrations without connecting to the database
.\.venv\Scripts\python.exe -m alembic upgrade head --sql

# Apply all new migrations
.\.venv\Scripts\python.exe -m alembic upgrade head

# Undo the latest migration (this can delete data)
.\.venv\Scripts\python.exe -m alembic downgrade -1
```

### Test

The tests never connect to a database, even if `.env` contains connection strings. From `backend/`:

```powershell
.\.venv\Scripts\python.exe -m pytest
```

## AI usage log

| Date | Tool | Used for |
| --- | --- | --- |
| 2026-12-23 | Claude Opus 5.5 | Dataset validation script, data instructions and dataset ignore rules (commit `5ad1047`). |
| 2026-12-24 | Claude Code (Claude Opus 5.6) | FastAPI backend foundation, configuration, health endpoint, tests, ignore rules and this README. |
| 2026-12-26 | Claude Code (Claude Opus 5.6) | Python 3.12 alignment: version pin, setup instructions, and test runs on Python 3.12. |
| 2026-12-26 | Claude Code (Claude Opus 5.6) | PostgreSQL foundation: design, connection and transaction handling, Alembic setup, connectivity check, tests and documentation. |
