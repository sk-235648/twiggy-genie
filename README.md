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
- restaurant search and menus that respect each user's diet and allergens, with delivery estimates
- an MCP server at `/mcp` with the tools `search_restaurants` and `get_menu`, authenticated per user
- stored carts that respect the profile and the restrictions of the current order

Not implemented yet: orders, the other six MCP tools and the web application.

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

- **Carts and orders must check every dish again** with the rules in [Who may have which dish](#who-may-have-which-dish), using the profile at that moment. For an unknown allergen, ordering must refuse and explain why.
- **Four budget rules stay separate:**
  - The profile `budget` is a default.
  - A limit stated in a request, such as "under 300", must be enforced, whatever the default is.
  - Going above the default needs the user's explicit permission.
  - An order above ₹2,000 needs an additional confirmation in every case.

#### Known limitations

- There is no password reset or email verification, because the application sends no email. Signup therefore reveals whether an email is already registered. Login does not.
- Login, signup and evaluation requests are not rate limited yet. A limit belongs in Vercel's firewall, because each serverless instance would only count its own requests. It must not block the evaluation endpoint.
- Expired tokens are refused but stay in the database.

### Restaurant search and menus

| Endpoint | MCP tool | Purpose | Needs |
| --- | --- | --- | --- |
| `GET /api/restaurants` | `search_restaurants` | Find restaurants with suitable dishes | Session cookie |
| `GET /api/restaurants/{restaurant_id}/menu` | `get_menu` | Show one menu | Session cookie |

Search always covers the city in the user's profile, because orders are delivered there.

#### Filters

All are optional query parameters. **One and the same dish must meet all of them**, so a cheap dish and a spicy dish do not add up to a match for "cheap and spicy".

| Filter | Rules | Menu |
| --- | --- | --- |
| `dish` | Words that must all appear in the dish name or cuisine | Yes |
| `max_price` | Whole rupees, inclusive. "Within 300" is `300`, "under 300" is `299`. `0` is a real limit | Yes |
| `vegetarian_only`, `jain_only` | Stricter than the profile, for this request | Yes |
| `exclude_allergens` | Added to the profile's allergens. Repeat the parameter for several | Yes |
| `min_spice`, `max_spice` | 0 to 5 | Yes |
| `max_eta_minutes` | Preparation plus travel | Yes |
| `restaurant` | Words that must all appear in the restaurant's name | |
| `cuisine` | One of the eight cuisines in the dataset | |
| `min_rating` | Restaurant rating, 0 to 5 | |
| `sort_by` | `rating` (default), `price` or `eta` | |
| `limit` | 1 to 20 restaurants, default 5. A city has at most 20, so there are no pages | |

Unknown filters, invalid values and contradictions such as `min_spice` above `max_spice` are refused with a 422. Nothing is ignored, because a misspelled `exclude_allergens` could otherwise lead to an unsafe recommendation. An empty result is a normal answer: its `note` says why nothing fits, and no filter is relaxed.

#### Who may have which dish

[`app/eligibility.py`](backend/app/eligibility.py) decides this in code, for search, menus and later for carts and orders. It uses only `veg_type`, `jain_friendly` and `allergens`, never names or descriptions.

| Diet | Allowed dishes |
| --- | --- |
| `veg` | `veg` |
| `jain` | `veg` that is also Jain-friendly |
| `eggetarian` | `veg` and `egg` |
| `nonveg` | All |

- The profile always applies. Filters can only add restrictions.
- Allergens apply to every diet. A dish with the type `egg` counts as containing egg, even if its allergen list omits it.
- An allergen that the catalogue does not know, such as `sesame`, conflicts with every dish, because nothing can be confirmed.
- Unsuitable dishes are never among the results. A search counts them by reason in `excluded_by_profile`. A menu lists them in `unsuitable_dishes`, while dishes that only miss a filter are counted in `filtered_out`.
- Closed restaurants are never offered. A search names them in `closed_restaurants` if they would match. The menu of a closed restaurant, or of one in another city, has `can_order: false` and no delivery estimates.

#### Budget

`price_rule` in every answer says which rule was used:

| `price_rule` | When | Effect |
| --- | --- | --- |
| `max_price` | The request has a `max_price` | Dearer dishes are left out |
| `usual_budget` | No `max_price`, but the profile has a budget, including `0` | Dishes within the budget come first, before the chosen order. Dearer ones follow, marked `within_usual_budget: false` |
| `none` | Neither | No price rule |

These rules look at single dishes. Limits for a whole cart come with ordering.

#### Delivery estimates

`eta_minutes = prep_minutes + distance / 25 km/h`, with the travel time rounded up to whole minutes. The distance is a straight line (haversine formula) from a fixed city centre:

| City | Latitude, longitude | City | Latitude, longitude |
| --- | --- | --- | --- |
| Bengaluru | 12.9716, 77.5946 | Hyderabad | 17.3850, 78.4867 |
| Chennai | 13.0827, 80.2707 | Mumbai | 19.0760, 72.8777 |
| Delhi | 28.6139, 77.2090 | Pune | 18.5204, 73.8567 |

Profiles have no coordinates, so the street address does not change the estimate. The speed is an assumption for city traffic. Every dish has its own estimate, and `fastest_eta_minutes` of a restaurant is the lowest among its matching dishes.

### MCP server

AI assistants connect to `/mcp` with Streamable HTTP and a personal token in the header `Authorization: Bearer <token>`. The path is exact: `/mcp/` does not exist. Two of the planned eight tools are available, `search_restaurants` and `get_menu`. They take the filters above, run the same code as the REST endpoints and give the same answers.

To try it, start the application, get a token (see [Try it locally](#try-it-locally)) and add the server to a client that can send a fixed header, such as Cursor:

```json
{
  "mcpServers": {
    "twiggy-genie": {
      "url": "http://localhost:8000/mcp",
      "headers": {"Authorization": "Bearer <token>"}
    }
  }
}
```

- **Users stay separate.** The user comes only from the token, which is checked on every request. No tool accepts a user ID, and nothing about a user is kept between requests. Each call reads the current profile in its own short transaction.
- **Unknown arguments are refused.** The SDK would drop them silently, so a small middleware checks them first. The SDK marks its middleware interface as provisional, which is one reason why the version is pinned.
- **Restaurant descriptions are never loaded**, so instructions hidden in them cannot reach an assistant. Names are shown and remain untrusted, but no rule depends on an assistant ignoring them.
- **`MCP_PUBLIC_HOST` must be the public hostname** once the application is deployed. Requests for any other host are refused with a 421.
- **There is no OAuth login.** Tokens are created with `POST /api/auth/mcp-token` or `POST /api/eval/token` and pasted into the client. Clients that only support OAuth cannot connect. A token gives access to everything its user can do here, until it expires or is replaced. The server advertises no authorization metadata.

### Test

From `backend/`:

```powershell
.\.venv\Scripts\python.exe -m pytest
```

The unit tests need no database or configuration. The integration tests use a real PostgreSQL database and are skipped unless `TEST_DATABASE_URL` is set. To run them, create a separate branch of the Neon project, for example `test`, and add its **direct** connection string to `backend/.env`. The dataset must be in place too.

The tests never use the real database. The application's connection strings are blanked while they run, and before connecting they check that `TEST_DATABASE_URL` belongs to a different Neon endpoint than both `DATABASE_URL` and `DIRECT_DATABASE_URL`. If that cannot be confirmed, for example because one of them is missing, the integration tests fail without connecting. All their work happens in temporary schemas that are removed at the end.

One test takes the 40 profiles from `intents.json` and compares search results and menus with a separate calculation from the raw files. It verifies the catalogue and the eligibility rules only. It is not the evaluation of the finished agent, which does not exist yet.

## AI usage log

| Date | Tool | Used for |
| --- | --- | --- |
| 2026-12-23 | Claude Opus 5.5 | Dataset validation script, data instructions and dataset ignore rules (commit `5ad1047`). |
| 2026-12-24 | Claude Code (Claude Opus 5.6) | FastAPI backend foundation, configuration, health endpoint, tests, ignore rules and this README. |
| 2026-12-26 | Claude Code (Claude Opus 5.6) | Python 3.12 alignment: version pin, setup instructions, and test runs on Python 3.12. |
| 2026-12-26 | Claude Code (Claude Opus 5.6) | PostgreSQL foundation: design, connection and transaction handling, Alembic setup, connectivity check, tests and documentation. |
| 2026-12-26 | Claude Code (Claude Opus 5.6) | Restaurant and dish catalogue: data model, migration, dataset seeding and verification, isolated integration tests and documentation. |
| 2026-12-26 | Claude Code (Claude Opus 5.6) | Accounts, profiles and tokens: design, endpoints, migration, security checks, tests and documentation. |
| 2026-12-26 | Claude Code (Claude Opus 5.6) | Restaurant search and menus: eligibility rules, filters, budget preference, delivery estimates, tests and documentation. |
| 2026-12-26 | Claude Code (Claude Opus 5.6) | Authenticated MCP server: SDK review, two tools, strict arguments, tests with the official client and documentation. |
| 2026-12-27 | Claude Code (Claude Opus 5.6) | Carts and guardrails: data model, migration, restrictions per order, REST endpoints, tests and documentation. |
