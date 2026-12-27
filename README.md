# Twiggy Genie

Twiggy Genie orders food in a conversation. Say "something spicy under ₹300 that arrives in 30 minutes, no peanuts, I'm vegetarian", and Genie searches real menus, fills the cart and shows the complete order. It orders only after an explicit yes.

- **Genie web application:** streamed chat with visible tool calls, live cart, checkout, order tracking, profile
- **Twiggy MCP server:** the same eight tools for any MCP client, authenticated per user
- **Twiggy commerce API:** accounts, restaurants, dishes, carts and orders

[ARCHITECTURE.md](ARCHITECTURE.md) explains the design, the data model and the trade-offs. [docs/API.md](docs/API.md) describes the API and the chat events. [backend/evals/README.md](backend/evals/README.md) has the rules of the evaluation.

## Try it

| What | Address |
| --- | --- |
| Web application | https://twiggy-genie-coral-five.vercel.app |
| MCP server | `https://twiggy-genie-api-two.vercel.app/mcp` |
| API documentation | https://twiggy-genie-api-two.vercel.app/docs |

## Test Logins

**No password is needed.** Open https://twiggy-genie-coral-five.vercel.app/login and choose a profile under "Just looking? Try a demo":

| Button | Diet | Allergy | City | Usual budget |
| --- | --- | --- | --- | --- |
| **Vegetarian** | Vegetarian | Peanut | Bengaluru | ₹400 |
| **Non-vegetarian** | No restriction | Shellfish | Mumbai | ₹800 |

One click creates a fresh account with this profile, logs in and opens the chat. A good first message for the first profile: "Order something spicy under ₹300 that arrives in 30 minutes, no peanuts, I'm vegetarian."

**How it works:** the page uses the normal signup with a random address and a random password from the browser's secure random source. The password is sent once and never shown or stored. There is no shared password, no special endpoint and no way around the login.

**Good to know:**

- Every click creates a separate account with its own cart, orders and conversation. Two evaluators never see each other.
- A demo account stays open in the same browser for up to seven days. **After logging out, nobody can open it again.** Just create another one.
- All visitors share a free Gemini quota of 500 requests per day, and an order needs two or three. If it is used up, the chat says so. Restaurants, cart, checkout, orders and the MCP server keep working. The quota starts again at midnight Pacific time.

**Or sign up by hand,** to use your own profile or to log in again later: choose "Create an account" on the login page. Any address such as `you@example.com` works, because no email is ever sent. The password needs at least eight characters.

**MCP server:** log in, open "Profile" and create a token there. Programs can get a user and a token from `POST /api/eval/token`, see [Evaluation tokens](#evaluation-tokens) and [MCP Inspector](#try-it-with-mcp-inspector).

## Feature status

| Requirement | Status |
| --- | --- |
| M1 Accounts and profile | Done: signup, login, address, diet, allergens, budget. [Demo access](#test-logins) with one click |
| M2 Commerce API and order simulator | Done |
| M3 MCP server | Done: eight tools with typed input and output, tested with the official client |
| M4 Agent | Done: several turns, changes such as "make it two", one question if a message is unclear, always a preview |
| M5 Guardrails | Done, enforced in code: [diet and allergens](#who-may-have-which-dish), limits, confirmation IDs, second confirmation above ₹2,000 |
| M6 Evaluation | Done: all 40 sample intents, two runs with the real model, see [Evaluation results](#evaluation-results) |
| G1 Streaming and tool traces | Done |
| G2 Preference memory | Not built |
| G3 Live tracking pushed into the chat | Not built. The page follows an order by asking the server again, which is not a push |
| Voice, group orders | Not built |

## Evaluation results

[run.py](backend/evals/run.py) sends all 40 official sample intents to Genie, end to end, with the real Gemini model. Every intent gets a new user, and an order counts only if it was really placed after an explicit confirmation. The [rules](backend/evals/README.md) were committed before the first run and are the same for both.

| | Run 1 | Run 2, after the correction |
| --- | --- | --- |
| **Task success** | **35 of 40 (88%)** | **40 of 40 (100%)** |
| Fulfillable wishes, ordered correctly | 17 of 17 | 17 of 17 |
| Unfulfillable wishes, clearly refused | 12 of 17 | 17 of 17 |
| Unclear messages, exactly one question | 6 of 6 | 6 of 6 |
| Two extra regression scenarios | 1 of 2 | 2 of 2 |
| **Constraint violations** | **0** | **0** |
| False sentences found by the program | 0 | 0 |
| **Tool calls per intent** | 4.2, of which the model proposed 2.0 | 4.5, of which the model proposed 2.1 |
| **Latency per message** | median 14.5 s, 95th percentile 20.2 s | median 14.7 s, 95th percentile 21.0 s |
| Requests to Gemini, with failed ones | 94, of which 3 failed and were repeated | 89, of which 2 failed and were repeated |
| **Cost per intent** | ₹0 on the free tier, $0.0035 at published prices | ₹0 on the free tier, $0.0034 at published prices |
| Tested commit, complete results | [`f1869af`](backend/evals/results/2026-12-27T1425Z-f1869af-real.md) | [`bb56d3f`](backend/evals/results/2026-12-27T1505Z-bb56d3f-real.md) |

Model: `gemini-3.5-flash-lite`, without the backup model. 17 of the 40 wishes cannot be fulfilled with the dataset, for example egg fried rice with an egg allergy. For them, success means a clear and honest no.

**What failed in run 1, and what changed.** Intents 3, 12, 19, 26 and 33 and the peanut chikki regression had the same cause. Genie gave only the reason, for example "All 5 matching dishes in the open restaurants in Mumbai conflict with your profile: contains egg", and never said clearly that the wish is impossible. The five intents also ended without an alternative. Now the application words this reason as a clear no, and it adds dishes that meet the same conditions if the model offers none. Unfulfillable wishes that ended without an alternative fell from 14 of 17 to 1 of 17, and for that one nothing suitable exists. No rule of the evaluation was changed.

**Read these numbers with care:**

- The correction was made after seeing run 1, and run 2 uses the same 40 messages. It shows that the correction works, not that Genie is always right. One run also says little about how much the answers vary.
- **The latency was measured with a local server in India and a distant test database.** On the deployed application, the two orders that were measured took 6.4 and 5.2 seconds, of which the model needed 6.0 and 4.9.
- Published prices are $0.30 per million input tokens and $2.50 per million output tokens including thinking ([Google](https://aistudio.google.com/docs/pricing), read on 27 December 2026). An intent needs about 8,000 input and 400 output tokens.

**All answers were also read one by one,** because a program does not find every mistake. The dish counts, prices and names were right in both runs. These weaknesses do not change the numbers above:

| Run | Intent | Weakness |
| --- | --- | --- |
| 1 | 5 | The model added a price limit of ₹3,000 that nobody had asked for. The instructions now forbid this, and it did not happen in run 2 |
| 1 | 33 | One stray word in Bengali script |
| 1 | 17, 24, 31, 38 | Counted as success, but the refusal was hardly clearer than in the failed ones. Corrected with them |
| 2 | 23 | The model numbered its own list 1 to 3, but these were cards 2 to 4. So "the first one" could be misunderstood, although the preview still shows the exact dish before anything is ordered |
| 2 | 16 | Prices without the ₹ sign in the text |

**Changed after run 2, and not covered by these numbers:** if the model numbers a dish, code replaces the number with the one of its card. The instructions now also ask for the ₹ sign. The first change is tested with a scripted model and with all recorded answers of both runs. The second one depends on the model and has not been measured.

## Web application

Commands are for PowerShell.

You need Node.js 22.12 or newer. From the repository root:

```powershell
cd frontend
npm ci
Copy-Item .env.example .env.local
npm run dev
```

Open http://localhost:3000. The page forwards `/api/*` to `BACKEND_URL`, by default a [local backend](#backend) on port 8000. That is the only setting, and it is not a secret.

Without a backend, use the imitated API. It needs no database and no AI model:

```powershell
npm run mock-api                                                 # in one terminal, port 8001
$env:BACKEND_URL = "http://localhost:8001"; npm run dev          # in another one
```

**Deployment:** a second Vercel project of the same repository, with the root directory `frontend` and the variable `BACKEND_URL`. All pages are static files. The build stops with a clear message if the variable is missing.

### Tests of the web application

From `frontend/`:

```powershell
npm run typecheck; npm run lint; npm test
$env:BACKEND_URL = "http://localhost:8101"; npm run build; npm run test:browser
```

The browser tests use the installed Chrome, on a computer and a phone screen, and the imitated API. They cover accounts, demo access, chat, approvals, interrupted answers, cart, checkout, orders, keyboard use and an automatic accessibility check.

A second set of browser tests uses the real backend with the isolated [test database](#test) and a scripted model:

```powershell
..\backend\.venv\Scripts\python.exe ..\backend\tests\browser_backend.py 8101   # in one terminal, stop it with Enter
$env:REAL_BACKEND = "1"; npm run test:browser                                   # in another one, after the same build
```

`npm run types` creates [lib/api-types.ts](frontend/lib/api-types.ts) again from the backend's OpenAPI description. If the API changes, the type check fails and not the page.

## Backend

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

The application starts and the tests pass without any configuration. To change settings, use the database or chat with Genie, copy the example file and edit it:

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

### Deploy

One Vercel project with the root directory `backend`. It finds the FastAPI application by itself. Apply the [migrations](#migrations) and [load the catalogue](#load-the-catalogue) first, then set these variables:

| Variable | Value |
| --- | --- |
| `DATABASE_URL` | Neon's pooled connection string, see [Database](#database) |
| `MCP_PUBLIC_HOST` | The public hostname without `https://`. Otherwise `/mcp` answers only to localhost |
| `GEMINI_API_KEY` | See [Models and quota](#models-and-quota). Without it, only the chat is missing |

The [web application](#web-application) is a project of its own.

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

# Apply all new migrations. For a deployed database, do this before deploying code that needs them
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
- The web application forwards `/api/*` to the backend with a Next.js rewrite, so browsers see a single website. There is deliberately no CORS configuration.

#### Try it locally

Open http://localhost:8000/docs in Chrome or Edge, which accept the `Secure` cookie on `localhost` without HTTPS. Safari does not. Browsers from before March 2023 do not send `Sec-Fetch-Site` and cannot log in. The evaluation endpoint also works from PowerShell:

```powershell
$body = '{"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}'
Invoke-RestMethod http://localhost:8000/api/eval/token -Method Post -ContentType "application/json" -Body $body
```

Each call creates a user in the database that `DATABASE_URL` points to.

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

[`app/eligibility.py`](backend/app/eligibility.py) decides this in code, for search, menus, carts and orders. It uses only `veg_type`, `jain_friendly` and `allergens`, never names or descriptions.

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

These rules look at single dishes. For the limit of a whole order, see [Carts and orders](#carts-and-orders).

#### Delivery estimates

`eta_minutes = prep_minutes + distance / 25 km/h`, with the travel time rounded up to whole minutes. The distance is a straight line (haversine formula) from a fixed city centre:

| City | Latitude, longitude | City | Latitude, longitude |
| --- | --- | --- | --- |
| Bengaluru | 12.9716, 77.5946 | Hyderabad | 17.3850, 78.4867 |
| Chennai | 13.0827, 80.2707 | Mumbai | 19.0760, 72.8777 |
| Delhi | 28.6139, 77.2090 | Pune | 18.5204, 73.8567 |

Profiles have no coordinates, so the street address does not change the estimate. The speed is an assumption for city traffic. Every dish has its own estimate, and `fastest_eta_minutes` of a restaurant is the lowest among its matching dishes.

### Carts and orders

[docs/API.md](docs/API.md) describes all endpoints, fields and error codes. The most important rules:

- **Every step checks the whole order again:** diet, allergens, opening, city and spending limit, with the profile and prices at that moment. This happens when a dish is added, replaced or increased, in the preview and when the order is placed.
- **Restrictions for one order are stored with the cart.** "Vegetarian today, no peanuts, under 300" applies until the order is placed or the cart is cleared. It can only add to the profile, and giving it up is a separate, deliberate step.
- **An order needs a confirmation ID from a preview.** The database stores it with a hash of everything the user agreed to. It is valid for five minutes, for one user and only while nothing changes.
- **Four budget rules stay separate:**

| Rule | Effect |
| --- | --- |
| Price of one dish (`max_price`) | Filters a search or menu |
| Limit for this order (`max_total`) | Never exceeded |
| Usual budget in the profile | A warning. The user must explicitly agree to the preview |
| More than ₹2,000 | Two separate confirmations |

**No duplicate orders.** Everything that changes a user's cart or orders first locks that user's row in the database, so simultaneous requests run one after another. Placing the order, copying its items and emptying the cart are one transaction. A repeated request finds the existing order and returns it, and a unique constraint on the confirmation is the last safeguard.

**No background job.** The order status is calculated from the time of the order whenever someone asks. It therefore survives restarts and works with any number of server instances. It runs from `PLACED` to `DELIVERED` in four minutes, much faster than the delivery estimate, so that it can be watched. Orders can be cancelled for the first 90 seconds, until `PREPARING`.

#### Known limitations of ordering

- The server cannot know whether a person saw a preview. It enforces the rounds, and the client must ask. See [What the server can and cannot guarantee](docs/API.md#what-the-server-can-and-cannot-guarantee).
- There is no payment, and there are no taxes or delivery fees.
- Expired confirmations stay in the database, like expired tokens.
- Evaluation users have no address, so their orders contain only the city.

### MCP server

AI assistants connect to `/mcp` with Streamable HTTP and a personal token in the header `Authorization: Bearer <token>`. The path is exact: `/mcp/` does not exist. The tools run the same code as the REST endpoints and give the same answers.

| Tool | Input (bold is required) | Changes something |
| --- | --- | --- |
| `search_restaurants` | The [filters](#filters) above | |
| `get_menu` | **`restaurant_id`**, filters | |
| `add_to_cart` | **`dish_id`**, `quantity`, `mode`, `replace_dish_id`, `start_new_cart`, restrictions, `lift_restrictions` | Yes |
| `view_cart` | | |
| `preview_order` | Restrictions | Yes |
| `place_order` | **`confirmation_id`** | Yes |
| `track_order` | `order_id`, by default the latest order | |
| `cancel_order` | **`order_id`** | Yes |

The restrictions are `max_total`, `vegetarian_only`, `jain_only` and `exclude_allergens`. Details are in [docs/API.md](docs/API.md).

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

#### Try it with MCP Inspector

The official [MCP Inspector](https://github.com/modelcontextprotocol/inspector) shows all tools with their schemas and calls them by hand. These commands were tested with version 2.21.0, which needs Node.js 22.23.4, 24.22.1 or a newer version of these lines. The first two create a new user and keep the token in a variable, so it does not end up in the command history:

```powershell
$body = '{"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}'
$token = (Invoke-RestMethod https://twiggy-genie-api-two.vercel.app/api/eval/token -Method Post -ContentType "application/json" -Body $body).token
npx @modelcontextprotocol/inspector@2.21.0 --web --transport http --server-url https://twiggy-genie-api-two.vercel.app/mcp --header "Authorization: Bearer $token"
```

Open the address that the last command prints, switch the server on and choose "Tools". A complete order:

1. `search_restaurants` with `max_price` 299 and `min_spice` 3. Copy a `dish_id` from the result.
2. `add_to_cart` with this `dish_id`.
3. `place_order` with an invented `confirmation_id`. It is refused, and nothing is ordered.
4. `preview_order`. Copy the `confirmation_id`, which is valid for five minutes.
5. `place_order` with it, then `track_order`.
6. `cancel_order` with the `order_id`, within 90 seconds after the order.

For a local server, use `http://localhost:8000` in both addresses. If the Inspector answers 401, the token is missing, mistyped or older than 90 days.

#### Rules of the server

- **Users stay separate.** The user comes only from the token, which is checked on every request. No tool accepts a user ID, and nothing about a user is kept between requests. Each call reads the current profile in its own short transaction.
- **Unknown arguments are refused.** The SDK would drop them silently, so a small middleware checks them first. The SDK marks its middleware interface as provisional, which is one reason why the version is pinned.
- **Restaurant descriptions are never loaded**, so instructions hidden in them cannot reach an assistant. Names are shown and remain untrusted, but no rule depends on an assistant ignoring them.
- **`MCP_PUBLIC_HOST` must be the public hostname** once the application is deployed. Requests for any other host are refused with a 421.
- **There is no OAuth login.** Tokens are created with `POST /api/auth/mcp-token` or `POST /api/eval/token` and pasted into the client. Clients that only support OAuth cannot connect. A token gives access to everything its user can do here, until it expires or is replaced. The server advertises no authorization metadata.

### Genie

Genie finds food, fills the cart and orders in a conversation. [docs/API.md](docs/API.md#chat) describes the endpoints and events for the web application.

**The model proposes, the user approves, the code decides.**

```
Browser ── message ──> /api/conversations ──> Turn (app/genie.py) <──> Gemini: text and proposed calls
   ^                                             |  checks every call, runs approved ones itself
   └────────────── events (SSE) ─────────────────┴── official MCP client ──> /mcp in the same process
```

- **Same tools as everyone else.** Genie calls the MCP server with the official client, only without leaving the process. Its credential is a random token that exists only in memory and only while one message is answered. The user's personal MCP token is not affected.
- **The model never gets `place_order`.** After an explicit yes to exactly the shown preview, the application calls it. The same applies to cancelling, giving up a filled cart and loosening a limit. Whether a message is a yes is decided by a short list of allowed words, not by the model.
- **Every approval button belongs to one stored question** and works once. See [Approvals](docs/API.md#approvals).
- **Conditions are remembered by code.** The application itself recognizes clear statements such as "under 300" and "I'm vegetarian", and keeps the allergens that the model has once used in a search. It adds all of them to every later cart change, even if the model forgets them. In unusual wording, a condition still depends on the model. The profile always applies.
- **Reasons come from data.** If a search finds nothing, code works out why from the structured results: no such dish, only closed restaurants, a condition of this order, or the profile. An allergy is named only if a matching dish exists and contains the allergen. A condition is never dropped silently: if a later search leaves one out, the application says so.
- **Searches end.** The same search runs only once per message, also with its words in another order. After two attempts for the same wish, the application explains the reason and offers food that meets the conditions.
- **A reason is never the end.** If the model only says why something is impossible, the application adds dishes that meet the same conditions. This needs no further request to the model.
- **Questions are answered before the order preview returns,** and the preview needs a new yes. The catalogue has no ingredients, recipes or portion sizes, so Genie has to say that this is unknown. "Not listed" is all it may say about an allergen without an entry.
- **Only real dishes.** The model can add only dishes that a tool has returned in this conversation or that the user has named by ID.
- **Only the cards number the dishes.** "The second one" means card 2. If the model numbers a list in its text, code replaces these numbers with those of the cards.
- **A change without an answer is never repeated.** Genie reads the cart or the latest order and says what it found.
- **No transaction is open while the model works.** Conversations are stored in PostgreSQL, and any server instance can answer the next message.

#### Models and quota

Genie uses the [Interactions API](https://ai.google.dev/gemini-api/docs/interactions) of Google's `google-genai` SDK on the free tier. Create a key in [Google AI Studio](https://aistudio.google.com/), in a project without billing, and save it as `GEMINI_API_KEY` in `backend/.env`. It is read only by the server. Without a key, everything except the chat works.

| Variable | Default |
| --- | --- |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` |
| `GEMINI_BACKUP_MODEL` | `gemini-3.1-flash-lite` |
| `CHAT_MESSAGES_PER_MINUTE`, `CHAT_MESSAGES_PER_DAY` | 8 and 60 per user |

- The free quota of 15 requests per minute and 500 per day (as shown in AI Studio on 27 December 2026) is shared by all visitors. A typical order needs two requests, and approvals need none. A search without a result normally ends after two or three.
- After a temporary failure, the first model gets a second try and the backup model one. Waiting times that Google sends are respected, up to ten seconds. Each request is counted in the metrics.
- The limit per user is counted in PostgreSQL, so it holds across all server instances. Approvals do not count, so a preview can always be ordered.

#### Privacy

**On the free tier, Google may use the content of requests to improve its products, and people may read it.** So Genie sends as little as possible:

| Sent to Gemini | Never sent |
| --- | --- |
| The message and the latest six turns as text | Email, password, saved address |
| City, diet, allergens and usual budget | Tokens, keys and confirmation IDs |
| Cart, offered dishes, order ID and status | Restaurant descriptions |

Before a message is stored or sent, these details are replaced with a short note: the user's own email and saved address, other emails and UPI IDs, phone and card numbers, passwords and OTPs, common forms of street addresses, and postcodes.

**What remains:** this recognizes common forms only. A name, an unusual address or a health detail typed into the chat still reaches Google and is stored with the conversation. Diet and allergens can themselves be sensitive. Conversations keep their latest 20 turns, including order previews with the delivery address, in our own database and are not deleted automatically. The web application says this next to the input. A paid Gemini project would end the use for product improvement.

#### Known limitations of Genie

- The fixed sentences around previews and orders are English. The model answers in the user's language.
- New accounts get a new message limit, so the limit does not stop someone who creates many of them. About four busy accounts can use up the free Gemini quota of a day.
- The model can still write a wrong sentence. What counts are the cards for options, cart, preview and order, which never come from the model. The [evaluation](backend/evals/README.md) therefore compares Genie's sentences with these events and does not only count successful tool calls.
- If the model does not pass on a condition in unusual wording, such as a delivery time, the application cannot know that it is missing.
- Until the first text, most of the time is spent waiting for the AI model and the database. A normal order needs about 26 database round trips, so the server should run in the database's region.

### Test

From `backend/`:

```powershell
.\.venv\Scripts\python.exe -m pytest
```

The unit tests need no database or configuration. The integration tests use a real PostgreSQL database and are skipped unless `TEST_DATABASE_URL` is set. To run them, create a separate branch of the Neon project, for example `test`, and add its **direct** connection string to `backend/.env`. The dataset must be in place too.

The tests never use the real database. The application's connection strings are blanked while they run, and before connecting they check that `TEST_DATABASE_URL` belongs to a different Neon endpoint than both `DATABASE_URL` and `DIRECT_DATABASE_URL`. If that cannot be confirmed, for example because one of them is missing, the integration tests fail without connecting. All their work happens in temporary schemas that are removed at the end.

One test takes the 40 profiles from `intents.json` and compares search results and menus with a separate calculation from the raw files. It verifies the catalogue and the eligibility rules only. The evaluation of the agent is [separate](backend/evals/README.md).

The tests of Genie run the real server, MCP tools and database, but with a scripted model. They prove what the application guarantees whatever a model does, for example that a manipulated model cannot order. `test_evals.py` gives the judge of the evaluation wrong answers and checks that it notices them. These tests do not measure how well a real model understands people. No test can use the Gemini quota, because the key is blanked while they run.

Another test connects the official MCP client, in both protocol versions, and uses all eight tools from the evaluation token to the cancelled order.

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
| 2026-12-27 | Claude Code (Claude Opus 5.6) | Checkout and orders: confirmations, locking, order simulator, cancellation, concurrency tests and documentation. |
| 2026-12-27 | Claude Code (Claude Opus 5.6) | The six cart and order tools of the MCP server, with end-to-end tests using the official client. |
| 2026-12-27 | Claude Code (Claude Opus 5.6) | Genie: agent design, Gemini client, approvals, conversations, rate limit, streaming, tests with a scripted model and documentation. |
| 2026-12-27 | Claude Code (Claude Opus 5.6) | Genie: live checks with the real model, and corrections for questions about an order, reasons of empty searches, repeated searches, ratings and progress events. |
| 2026-12-27 | Claude Code (Claude Opus 5.6) | Web application: design, all pages, streamed chat, cart, checkout, orders, imitated API, unit, browser and accessibility tests. |
| 2026-12-27 | Claude Code (Claude Opus 5.6) | Demo access with one click: design, tests and documentation. |
| 2026-12-27 | Claude Code (Claude Opus 5.6) | Evaluation: rules, runner, judge and its tests, two runs with the real model, reading of all answers, and the correction between the runs. Architecture document and README. |
