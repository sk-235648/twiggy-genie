# Architecture

Twiggy Genie has three parts: a commerce API, an MCP server with eight tools, and a web application with the ordering agent Genie. This document explains how they fit together, which decisions matter most, and what they cost.

**The idea behind everything: the model proposes, the user approves, the code decides.** A language model is good at understanding "something spicy under ₹300". It is not good at being trusted with money and allergies. So every rule that must hold is enforced in code, below the model, and holds for any client.

## Overview

```mermaid
flowchart LR
    B["Browser"]
    X["Other MCP clients,<br/>such as Cursor"]
    G["Gemini API<br/>gemini-3.5-flash-lite"]
    D[("PostgreSQL<br/>Neon")]

    subgraph V1["Vercel project 1: web application"]
        N["Next.js<br/>static pages"]
    end

    subgraph V2["Vercel project 2: one FastAPI process"]
        R["REST API<br/>accounts, cart, orders"]
        C["Chat endpoint<br/>stream of typed events"]
        A["Genie<br/>checks every proposed call"]
        M["MCP server /mcp<br/>eight tools"]
        S["Commerce rules<br/>eligibility, cart, checkout"]
    end

    B -->|"pages, and /api with a cookie"| N
    N -->|"forwards /api/*"| R
    N -->|"forwards /api/*"| C
    C --> A
    A <-->|"text and proposed calls"| G
    A -->|"official MCP client,<br/>inside the process"| M
    X -->|"Bearer token"| M
    R --> S
    M --> S
    S --> D
```

| Part | Technology | Where |
|---|---|---|
| Web application | Next.js 16, React 19, TypeScript, Tailwind CSS 4 | [frontend/](frontend) |
| REST API, chat, agent | Python 3.12, FastAPI | [backend/app/](backend/app) |
| MCP server | Official Python SDK, Streamable HTTP, exactly `/mcp` | [backend/app/mcp_server.py](backend/app/mcp_server.py) |
| Data | PostgreSQL 18, SQLAlchemy 2, Alembic | [backend/app/models.py](backend/app/models.py), [backend/migrations/](backend/migrations) |
| Model | Gemini through the `google-genai` SDK, free tier | [backend/app/gemini.py](backend/app/gemini.py) |

## Where each rule lives

Each layer can rely on the one below, and none has to trust the one above.

| Layer | Decides | Can be wrong without harm |
|---|---|---|
| Model | What the user means, which dish fits best, how to say it | Yes. It has no access to `place_order` and can add only dishes that a tool has returned or the user has named |
| Agent, [genie.py](backend/app/genie.py) | Whether a proposed call may run, whether a message is a yes, when to stop | Partly. If it failed, the rules below would still hold |
| MCP tools and REST | Who the user is. Both run the same functions | No |
| Commerce rules, [eligibility.py](backend/app/eligibility.py), [cart.py](backend/app/cart.py), [orders.py](backend/app/orders.py) | Diet, allergens, limits, confirmations | No |
| Database constraints | One order per confirmation, valid values | The last safeguard |

The web application decides nothing. It shows what the server sends and does not offer buttons that the server would refuse.

## One order, step by step

```mermaid
sequenceDiagram
    actor U as User
    participant W as Web application
    participant A as Genie
    participant L as Gemini
    participant M as MCP server
    participant D as Database

    U->>W: "Something spicy under ₹300, no peanuts"
    W->>A: message with turn number
    A->>M: view_cart
    A->>L: message, profile, cart, tool descriptions
    L-->>A: proposes search_restaurants
    A->>M: search, with all stated conditions added by code
    M->>D: dishes that suit the profile and the conditions
    A-->>W: numbered suggestions
    A->>L: results
    L-->>A: proposes add_to_cart and preview_order
    A->>M: add_to_cart, then preview_order
    M->>D: stores a confirmation with a hash of the order
    A-->>W: order slip and a button, without the confirmation ID
    U->>W: clicks the button
    W->>A: approval ID
    Note over A,L: No model is involved in this step
    A->>M: place_order with the confirmation ID
    M->>D: compares the hash, creates the order, empties the cart
    A-->>W: placed order
```

Every arrow to the browser is one typed event in a stream (Server-Sent Events). Cards, cart and order come from tool results and never from the model's text. If the model writes a wrong sentence, the card next to it still shows the truth. Only the application numbers the dishes, so "the second one" always means card 2.

## Main decisions

### Confirmations are enforced in code

`preview_order` creates a random confirmation ID. The database stores it with a SHA-256 hash of everything the user agrees to: dishes, quantities, prices, limits, address and the relevant profile. `place_order` works only if the ID belongs to this user, is younger than five minutes, and the hash still matches.

**Why not simply instruct the model to ask first?** An instruction is a request. A confused or manipulated model can ignore it, and any other MCP client never sees it. With the ID, "order without preview" is not forbidden but impossible.

| Situation | Result |
|---|---|
| The cart, a price or the profile changed after the preview | The hash differs. Nothing is ordered, and a new preview is needed |
| The same confirmation arrives twice | The existing order is returned. A unique constraint is the last safeguard |
| The total is above ₹2,000 | The first ID only approves. A second preview with a second ID is needed |
| Two requests at the same time | Both lock the user's row, so they run one after another |

**Limit:** a server cannot know that a person really looked at a preview. For its own chat, Genie adds this: only a click on the button of exactly this preview, or a message that consists of allowed words such as "yes", counts. "No", "wait" and questions never do.

### When Genie asks and when it acts

It acts if there is any hint about the food, because searching and filling a cart are free and can be undone. It asks one question if there is no hint ("something nice") or nothing to refer to ("make it two" with an empty cart). The model makes this choice, following its instructions.

The code decides about everything with consequences. It always asks before ordering, cancelling, giving up a filled cart or loosening a limit.

### The agent uses the MCP server, not a shortcut

Genie could call the commerce functions directly and save some milliseconds. It uses the official MCP client instead, so it has exactly the same tools and limits as any other client, and every guardrail is tested in one place. The connection stays inside the process. Its credential is random, exists only in memory and only while one message is answered.

### Hidden instructions in the data

Some restaurant descriptions in the dataset contain commands for AI assistants. Instead of recognizing them, the application never loads the description column for tools, so new variants cannot get through either. Names must be shown and remain untrusted, but no rule depends on a model ignoring them.

### Conditions survive a forgetful model

"No peanuts, under 300" is stored with the cart and checked again at every step up to the order. Code recognizes clear statements itself and adds them to later calls, even if the model leaves them out. A condition can be loosened only after the user's explicit yes.

### Reasons come from data

If a search finds nothing, the model may guess a reason. So code works it out from the structured result: no such dish, closed restaurants, a condition or an allergy. The same search runs only once per message, and after two attempts for the same wish the agent explains and stops. If the model only gives the reason, the application adds dishes that meet the same conditions, so nobody is left with a plain no.

### Order status without a background job

The status is calculated from the time of the order whenever someone asks. This works on serverless functions, survives restarts and needs no scheduler. The web application asks again when the server says that the next status is due.

### One website for the browser

The web application forwards `/api/*` to the backend, so the browser sees a single website. The session cookie can stay `HttpOnly`, `Secure` and `SameSite=Lax`, and there is no CORS. The backend additionally refuses every change that does not come from its own pages (`Sec-Fetch-Site`). `/mcp` is not forwarded: assistants connect directly to the backend.

### Demo access without a shared password

Evaluators need logins, but a published password would be a secret in the repository, and everybody would share one cart. So the login page creates a new account with a fictional profile, through the normal signup and with a random password that nobody ever sees. The backend does not know that it is a demo, so there is no second way in that could go wrong. The price: such an account is lost after logging out, and unused ones stay in the database.

### Interrupted answers are never repeated

A message carries a turn number and is accepted once. If the connection breaks, the web application only reads: it asks for the conversation until the answer is complete, and then shows what really happened. It never sends the message again by itself, because "add one more" would then add two.

## Data model

```mermaid
erDiagram
    RESTAURANTS ||--o{ DISHES : offers
    USERS ||--o{ ACCESS_TOKENS : has
    USERS ||--o| CARTS : has
    CARTS ||--o{ CART_ITEMS : contains
    DISHES ||--o{ CART_ITEMS : "is in"
    USERS ||--o{ ORDER_CONFIRMATIONS : receives
    ORDER_CONFIRMATIONS ||--o| ORDERS : "allows one"
    USERS ||--o{ ORDERS : places
    ORDERS ||--|{ ORDER_ITEMS : "copies"
    USERS ||--o{ CONVERSATIONS : has
    USERS ||--o| CHAT_USAGE : "is limited by"

    USERS {
        uuid id
        text email "null for evaluation users"
        text password_hash "Argon2"
        text city
        text address
        text diet
        text[] allergens
        int budget
    }
    ACCESS_TOKENS {
        bytes token_hash "never the token"
        text purpose "web session or MCP"
        timestamp expires_at
    }
    CARTS {
        int version "rises with every change"
        int max_total
        bool vegetarian_only
        bool jain_only
        text[] exclude_allergens
    }
    ORDER_CONFIRMATIONS {
        text id
        bytes fingerprint "hash of the whole order"
        timestamp expires_at
        timestamp approved_at
        text first_id "above 2,000 rupees"
    }
    ORDERS {
        text id
        text confirmation_id "unique"
        int total
        timestamp placed_at
        timestamp cancelled_at
    }
    CONVERSATIONS {
        int turn
        timestamp busy_until
        json messages "latest 20 turns"
        json state "options, conditions, open question"
    }
```

- **Orders copy** names, prices and the address. Later changes of the catalogue or the profile do not alter them.
- **Money is whole rupees** in integers, like in the dataset.
- **Tokens are stored as hashes.** A copy of the database opens no account.
- **Diet, allergens and limits are columns,** not JSON, so the database can check their values.

## Trade-offs

| Decision | Gained | Paid |
|---|---|---|
| One process for REST, MCP and agent | One deployment, one set of rules, no network between them | They cannot be scaled separately |
| No agent framework, but about 2,500 lines of our own, including conversations, privacy and the Gemini client | Every step can be read and tested. Approvals fit exactly | Own code to maintain |
| Free Gemini tier | No cost | 500 requests per day for everybody, and Google may use the messages. The page says so next to the input. Cart and checkout work without the model |
| A small, fast model | Short answers, high limits | It makes more mistakes, so more of the work is done by code |
| PostgreSQL also for conversations and rate limits | No second system. Any instance can continue a conversation | More round trips: about 26 for one order |
| Row lock per user | No duplicate orders, simple reasoning | Requests of one user wait for each other |
| Static web pages, all data through the API | No secrets and no server code in the frontend | The first content needs one more request |
| Order status by polling | Simple and robust | Updates arrive a few seconds late and are not pushed |

## Tests

| What | How |
|---|---|
| Rules, API, MCP tools | Python tests against a real PostgreSQL branch, compared with a separate calculation from the raw files |
| Agent guarantees | A scripted model that also tries forbidden things |
| Web application | Unit tests, browser tests on desktop and phone against an imitated API, accessibility checks |
| Everything together | Browser tests against the real backend with a scripted model |
| Quality of the real model | The [M6 evaluation](backend/evals/README.md) with the official sample intents |

### What the evaluation changed

The first M6 run solved 35 of 40 intents without a single violation. All five failures had one cause: for a dish that the profile excludes, Genie gave the reason, "all 5 matching dishes conflict with your profile", but never said that the wish is impossible. The guardrails had worked. The user was still left without a clear answer.

The correction is in code, not only in the instructions. The application now words the reason as a clear no, and if the model offers nothing else, the application adds dishes that meet the same conditions. The second run solved 40 of 40. It used the same messages, so it confirms this correction and is no proof for unseen ones. [Results](README.md#evaluation-results)

## Known limitations

- A client other than our web application can confirm a preview without showing it to anybody.
- A condition in unusual wording can be lost if the model does not pass it on. The profile always applies.
- The dataset lists seven allergens and no ingredients. Genie can say "not listed", never "safe".
- Expired tokens, confirmations and old conversations are not deleted automatically.
- There is no payment, no password reset and no email verification.
- The delivery time is an estimate from preparation time and distance to the city centre, not to the address.
