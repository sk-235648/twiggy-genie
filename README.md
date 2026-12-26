# Twiggy Genie

Twiggy Genie is an AI-powered food ordering assistant for Twiggy. It will connect a conversational web experience to the Twiggy food delivery platform, helping users discover restaurants and dishes, get recommendations and manage their orders through natural conversation.

## Planned components

- **Twiggy Commerce API** – Backend service for restaurants, dishes, carts and orders.
- **Twiggy MCP Server** – Model Context Protocol server that exposes commerce capabilities as tools for the AI assistant.
- **Genie Web Application** – Chat-based web interface for interacting with Genie.

## Status

Under development. The backend currently provides:

- the restaurant and dish catalogue in PostgreSQL, loaded from the official dataset
- accounts, user profiles and access tokens, including the evaluation token endpoint

Not implemented yet: restaurant search, carts, orders, the MCP server and the web application. MCP tokens can already be created and checked, but there is no `/mcp` endpoint that accepts them.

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

### Accounts and tokens

| Endpoint | Purpose | Needs |
| --- | --- | --- |
| `POST /api/auth/signup` | Create an account and log in | |
| `POST /api/auth/login` | Log in | |
| `POST /api/auth/logout` | End this browser's session | |
| `GET /api/profile` | Read the profile | Session cookie |
| `PATCH /api/profile` | Change the profile fields that are sent | Session cookie |
| `POST /api/auth/mcp-token` | Create a personal token for MCP clients | Session cookie |
| `POST /api/eval/token` | Create an evaluation user and its MCP token | |

#### Profile fields

| Field | Required | Rules |
| --- | --- | --- |
| `email` | At signup | Stored in lowercase, unique, cannot be changed |
| `password` | At signup | 8 to 128 characters, stored only as an Argon2id hash |
| `diet` | Yes | `veg`, `jain`, `eggetarian` or `nonveg`. Clear spellings such as `Vegetarian` and `non-veg` are accepted. Diets that cannot be enforced, such as `vegan`, are refused |
| `city` | Yes | Old names such as Bangalore are converted. Unknown cities are kept |
| `allergens` | No | The catalogue knows `dairy`, `egg`, `gluten`, `peanut`, `shellfish`, `soy` and `tree_nut`. Common names are converted, and `nuts` means both `peanut` and `tree_nut` |
| `address` | No | Up to 500 characters |
| `budget` | No | Whole rupees. `0` is a real budget, different from none |

In a `PATCH` request, a field that is not sent stays as it is. `null` clears `address` or `budget` and is refused for the others. Fields such as `user_id` are refused.

```http
POST /api/auth/signup
{"email": "you@example.com", "password": "<your password>", "diet": "veg", "city": "Pune", "allergens": ["Peanuts"]}

201 Created
{"email": "you@example.com", "city": "Pune", "address": null, "diet": "veg", "allergens": ["peanut"], "budget": null}
```

#### Evaluation tokens

`POST /api/eval/token` is public. Every call creates a new user, also for the same profile, and returns a token for the MCP server. `budget` and `allergens` can be left out, and unknown fields are ignored. Evaluation users have no email or password, so nobody can log in as them.

```http
POST /api/eval/token
{"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}

200 OK
{"token": "<token>"}
```

#### Sessions and tokens

| Token | Lifetime | Ends early |
| --- | --- | --- |
| Web session | 7 days | On logout, or when the same browser logs in again |
| Personal MCP token | 90 days | When the user creates a new one |
| Evaluation token | 90 days | Never |

- Tokens are random and shown only once. The database stores their SHA-256 hashes. Revoking a token deletes its row.
- Each token has one purpose. A session cookie is not accepted as an MCP token, or the other way round.
- The session cookie is `HttpOnly`, `Secure` and `SameSite=Lax`.
- Requests that change something with the cookie must carry `Sec-Fetch-Site: same-origin`, which browsers add by themselves on our own pages. All others get a 403, including requests without the header. This protects against cross-site request forgery. The evaluation endpoint uses no cookie and needs no such header.
- The web application will forward `/api/*` to the backend with a Next.js rewrite, so that browsers see a single website. There is deliberately no CORS configuration.

#### Try it locally

Open http://localhost:8000/docs in Chrome or Edge, which accept the `Secure` cookie on `localhost` without HTTPS. Safari does not. Browsers from before March 2023 do not send `Sec-Fetch-Site` and cannot log in. The evaluation endpoint also works from PowerShell:

```powershell
$body = '{"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}'
Invoke-RestMethod http://localhost:8000/api/eval/token -Method Post -ContentType "application/json" -Body $body
```

Each call creates a user in the database that `DATABASE_URL` points to.

#### Decisions for ordering

These rules are not implemented yet. They record how carts and orders must use the profile.

- **Unknown allergens are kept, never dropped.** The catalogue has no information about, for example, `sesame`. No dish can be called safe for such a user, so ordering must refuse and explain why.
- **Allergen checks use only the `allergens` column**, never dish names or descriptions.
- **Four budget rules stay separate:**
  - The profile `budget` is a default.
  - A limit stated in a request, such as "under 300", must be enforced, whatever the default is.
  - Going above the default needs the user's explicit permission.
  - An order above ₹2,000 needs an additional confirmation in every case.

#### Known limitations

- There is no password reset or email verification, because the application sends no email. Signup therefore reveals whether an email is already registered. Login does not.
- Login, signup and evaluation requests are not rate limited yet. A limit belongs in Vercel's firewall, because each serverless instance would only count its own requests. It must not block the evaluation endpoint.
- Expired tokens are refused but stay in the database.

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
| 2026-12-26 | Claude Code (Claude Opus 5.6) | Accounts, profiles and tokens: design, endpoints, migration, security checks, tests and documentation. |
