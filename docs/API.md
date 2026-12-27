# Cart, order and chat API

The contract for carts, checkout, orders and the [chat](#chat), for the web application and for MCP clients. For carts and orders, both use the same code in [`app/cart.py`](../backend/app/cart.py) and [`app/orders.py`](../backend/app/orders.py). Exact types are in the running application's `/openapi.json`. Accounts, search and menus are described in the [README](../README.md).

## Basics

- REST needs the session cookie. Requests that change something also need `Sec-Fetch-Site: same-origin`, which browsers send by themselves on our own pages.
- Money is in whole rupees. There are no taxes or fees. Times are ISO 8601 in UTC.
- Prices, totals, the user and the profile are never accepted as input. Unknown fields are refused with a 422.

| REST | MCP tool | Purpose |
| --- | --- | --- |
| `GET /api/cart` | `view_cart` | Show the cart |
| `POST /api/cart/items` | `add_to_cart` | Add, set, remove or replace one dish |
| `PUT /api/cart/items/{dish_id}` | `add_to_cart` with `mode: "set"` | Set a quantity from 0 to 50. 0 removes the dish |
| `PATCH /api/cart` | | Set the restrictions of this order |
| `DELETE /api/cart` | | Remove all items and restrictions |
| `POST /api/orders/preview` | `preview_order` | Show the order and get a confirmation ID |
| `POST /api/orders` | `place_order` | Place the confirmed order |
| `GET /api/orders` | | The latest 20 orders, newest first, as `{"orders": [...]}` |
| `GET /api/orders/{order_id}` | `track_order` | Show one order. The tool shows the latest one without an ID |
| `POST /api/orders/{order_id}/cancel` | `cancel_order` | Cancel an order |

## Cart

Every user has one cart. It holds dishes of one restaurant and stays until it is ordered or cleared. All cart requests answer with the complete cart:

```json
{
  "version": 3,
  "restaurant": {"restaurant_id": "R001", "name": "Chaat Hub 1"},
  "items": [
    {
      "dish_id": "D0001", "name": "Mysore Masala Dosa", "quantity": 2, "unit_price": 343,
      "line_total": 686, "veg_type": "veg", "jain_friendly": false, "spice_level": 4, "allergens": []
    }
  ],
  "total": 686,
  "restrictions": {"max_total": 700, "vegetarian_only": false, "jain_only": false, "exclude_allergens": ["peanut"]},
  "usual_budget": 500,
  "over_usual_budget": true,
  "eta_minutes": 30,
  "can_checkout": true,
  "problems": []
}
```

- `restaurant` and `eta_minutes` are `null` for an empty cart. An unused cart has version 0.
- `version` goes up with every real change. An answer with a lower version is older and can be ignored.
- `problems` lists what prevents ordering, each with `code`, `message` and, if one dish is the cause, its `dish_id`. Problems appear when the profile or the catalogue changes later. **Nothing is ever removed silently.**

### Changing dishes

`POST /api/cart/items` and `add_to_cart` take the same fields. Only `dish_id` is required.

| Field | Meaning |
| --- | --- |
| `dish_id` | The dish, such as `D0001` |
| `quantity` | 0 to 50. Default 1, or the old quantity with `replace_dish_id` |
| `mode` | `add` (default) puts more portions in the cart. `set` makes `quantity` the new total |
| `replace_dish_id` | A dish in the cart to swap for `dish_id` |
| `start_new_cart` | Remove all other dishes first. Needed to change the restaurant |
| `max_total`, `vegetarian_only`, `jain_only`, `exclude_allergens` | Restrictions for this order, see below |
| `lift_restrictions` | Names of restrictions that the user has withdrawn, see below |

| The user says | Fields |
| --- | --- |
| "Add a dosa" | `dish_id` |
| "Make it two" | `dish_id`, `quantity: 2`, `mode: "set"` |
| "Remove the dosa" | `dish_id`, `quantity: 0`, `mode: "set"` |
| "Swap the paneer for the dal" | `dish_id` of the dal, `replace_dish_id` of the paneer |

- **A change happens completely or not at all.** After a refusal, the cart and all restrictions are as before, so restrictions from the refused request must be sent again.
- Adding, replacing and increasing need a cart that can be ordered afterwards. Reducing and removing always work.
- Contradictions are refused, such as quantity 0 with `mode: "add"`, or `replace_dish_id` together with `start_new_cart`.

### Restrictions of one order

They hold what a user says for this order only, such as "vegetarian today, no peanuts, under 300". They are stored with the cart and apply to every later step.

- **They only add to the profile.** Both are always checked, so an order can be stricter than the profile but never looser.
- **They stay** when quantities change, dishes are swapped, the last dish is removed or the restaurant changes. They end when the order is placed or the cart is cleared.
- **`max_total` limits the whole order and is never exceeded.** "Within 300" is `300`, "under 300" is `299`.
- **Nothing loosens them by accident.** Leaving a restriction out keeps it. A higher `max_total` is refused with `limit_locked`.
- **Loosening is a separate step.** `add_to_cart` needs the restriction's name in `lift_restrictions`, for example `lift_restrictions: ["max_total"], max_total: 400`. On the website, `PATCH /api/cart` sets the fields that are sent, and `max_total: null` removes the limit.

The profile's `budget` is different: it is only a default. An order above it is possible, and the preview says that the user must explicitly agree.

## Checkout

`preview_order` accepts the four restrictions, too, and can only make the order stricter. `POST /api/orders/preview` has no body. Both answer with everything the user must see:

```json
{
  "confirmation_id": "5f0c...", "expires_at": "2026-12-27T12:05:00Z", "step": 1, "steps": 1,
  "restaurant": {}, "items": [], "total": 686, "restrictions": {},
  "delivery": {"city": "Bengaluru", "address": "1 MG Road"},
  "eta_minutes": 30,
  "warnings": ["The total of ₹686 is above the user's usual budget of ₹500. The user must explicitly agree to that."]
}
```

`restaurant`, `items` and `restrictions` look as in the cart. Send `{"confirmation_id": "..."}` to place the order:

```json
{"status": "placed", "order": {}, "message": "The order was placed."}
{"status": "second_confirmation_required", "order": null, "message": "Nothing has been ordered yet. ..."}
```

- **A confirmation ID** belongs to one user and one exact order, and is valid for five minutes. Any change to the cart, a price, the restrictions or the profile makes it useless, including the address.
- **Repeating a successful request is safe.** The same ID returns the same order again, also after the five minutes.
- **Registered users need a saved address.** Evaluation users have only a city, so for them the city is enough.

### Orders above ₹2,000

They need two rounds. Exactly ₹2,000 needs one.

```mermaid
stateDiagram-v2
    state "Preview, step 1" as first
    state "Approved once, nothing ordered" as approved
    state "Preview, step 2" as second
    state "Order placed" as placed
    state "ID is useless, start again" as useless
    [*] --> first: preview_order
    first --> placed: place_order, up to ₹2,000
    first --> approved: place_order, above ₹2,000
    approved --> second: preview_order again
    second --> placed: place_order with the new ID
    first --> useless: 5 minutes or any change
    approved --> useless: 5 minutes or any change
    second --> useless: 5 minutes or any change
```

Using the first ID again never counts as the second approval. The first approval expires together with the first ID. A step 2 ID issued in time has its own five minutes.

### What the server can and cannot guarantee

| Guaranteed in code | Up to the client |
| --- | --- |
| No order without a valid ID for exactly this user and order | That a person really saw the preview |
| Two complete rounds above ₹2,000 | That a person was asked in each round |
| No unsuitable dish and nothing above `max_total` | That "under 300" was understood and passed on |

**Rules for Genie** and for every other client that talks to people:

- It passes what the user states for an order to `add_to_cart`, together with the first dish.
- It uses `lift_restrictions` only after the user has explicitly withdrawn a restriction.
- It calls `place_order` only after an explicit yes to the preview that is currently shown. A new message alone is no approval: "no", "wait", questions and change requests never place an order.
- Above ₹2,000 it needs such a yes for each of the two previews.

## Orders

```json
{
  "order_id": "ORD-7F3A91C2D4",
  "status": "ACCEPTED",
  "history": [{"status": "PLACED", "at": "2026-12-27T12:01:00Z"}, {"status": "ACCEPTED", "at": "2026-12-27T12:01:30Z"}],
  "next_update_at": "2026-12-27T12:02:30Z",
  "can_cancel": true,
  "restaurant": {"restaurant_id": "R001", "name": "Chaat Hub 1"},
  "items": [{"dish_id": "D0001", "name": "Mysore Masala Dosa", "quantity": 2, "unit_price": 343, "line_total": 686}],
  "total": 686,
  "delivery": {"city": "Bengaluru", "address": "1 MG Road"},
  "placed_at": "2026-12-27T12:01:00Z",
  "eta_minutes": 30,
  "estimated_delivery_at": "2026-12-27T12:31:00Z",
  "note": "The status is a simulation that finishes within minutes. ..."
}
```

| Status | Seconds after placing | Can be cancelled |
| --- | --- | --- |
| `PLACED` | 0 | Yes |
| `ACCEPTED` | 30 | Yes |
| `PREPARING` | 90 | No |
| `OUT_FOR_DELIVERY` | 150 | No |
| `DELIVERED` | 240 | No |
| `CANCELLED` | When the user cancels | Already cancelled |

- **The status is a fast simulation.** `eta_minutes` and `estimated_delivery_at` are the realistic estimate, so both can disagree.
- To follow an order, read it again when `next_update_at` has passed. `null` means that it is finished.
- Cancelling again returns the same cancelled order.
- Orders are copies. Later changes to prices, names or the profile do not affect them.

## Errors

```json
{"detail": "Chettinad Chicken (D0002): not vegetarian.", "code": "dish_not_allowed"}
```

Programs should use `code`, and people read `detail`. MCP tools return the same as text: `dish_not_allowed: Chettinad Chicken (D0002): not vegetarian.` If there are several problems, `code` is the first and `detail` names all of them.

| Status | `code` | What to do |
| --- | --- | --- |
| 404 | `dish_not_found`, `order_not_found` | Check the ID. Other users' orders look unknown |
| 404 | `item_not_in_cart` | Read the cart again |
| 409 | `dish_not_allowed` | Choose another dish. For a dish already in the cart, remove or replace it |
| 409 | `restaurant_closed`, `other_city` | Choose another restaurant |
| 409 | `different_restaurant` | Ask the user, then send `start_new_cart` |
| 409 | `quantity_limit` | At most 50 portions of one dish |
| 409 | `over_limit` | Choose something cheaper, or let the user change `max_total` |
| 409 | `limit_locked` | Ask the user whether to give up the limit |
| 409 | `cart_empty` | Add a dish |
| 409 | `address_missing` | Save an address with `PATCH /api/profile` |
| 409 | `confirmation_invalid`, `confirmation_expired`, `confirmation_outdated` | Show a new preview |
| 409 | `cancellation_closed` | Preparation has started |

Errors without a `code` are the same as everywhere: 401 (not logged in), 403 (wrong origin), 422 (invalid input, where `detail` is a list) and 503 (temporarily unavailable).

## Chat

Only for the web application. MCP clients bring their own assistant.

| Endpoint | Purpose |
| --- | --- |
| `POST /api/conversations` | Start a conversation. The cart belongs to the user and stays |
| `GET /api/conversations/{id}` | History, turn number and the approval that is still valid |
| `POST /api/conversations/{id}/messages` | Send a message or approve something. Answers with a stream of events |

### Sending

```json
{"turn": 8, "text": "make it two"}
{"turn": 8, "approve": "<approval_id>"}
```

- `turn` is the conversation's `turn` plus one. **Each number is accepted once**, so a double click, a repeated request or an outdated tab does nothing and gets a 409.
- `text` has 1 to 1,000 characters. Send either `text` or `approve`, never both.
- Read the answer with `fetch`, because `EventSource` cannot send a POST. Every event is one `data:` line with JSON. Lines that start with `:` only keep the connection open.

### Events

| `type` | Data | Show it as |
| --- | --- | --- |
| `progress` | `stage`: `understanding` (the AI model reads the message) or `deciding` (it reads results) | "Genie is thinking" until the next event. Not in the history |
| `text` | `delta` | Genie's answer, piece by piece. Plain text, never HTML |
| `tool_started` | `id`, `tool`, `arguments`, `by` (`model` or `application`) | Tool trace |
| `tool_finished` | `id`, `ok`, `summary`, `duration_ms` | Tool trace |
| `options` | `source`, `options`: numbered dishes with price, spice, allergens, `dish_rating`, `restaurant_rating` and delivery estimate | Food cards. They replace earlier ones |
| `cart` | `cart`, as in `GET /api/cart` | Cart panel |
| `approval` | `approval_id`, `action`, `question`, `preview` | A button. `preview` is the complete order, only with `place_order` |
| `order` | `order`, as in `GET /api/orders/{order_id}` | Order card |
| `question` | `text`, `choices` | A question with suggested answers |
| `error` | `code`, `message`, `can_retry`, `retry_after` | Error message |
| `done` | `turn`, `metrics` | Always last |

All types are in `/openapi.json`. The history contains the same events except `progress`, with neighbouring `text` events joined, so one set of components can show both.

**The first event comes as soon as the message is accepted,** before the AI model or a tool has answered. An empty `allergens` list means that none of the seven known allergens is listed. Do not show it as "free of allergens".

**Metrics** in `done`: the model, its requests (also failed ones), input, output and thinking tokens, calls per tool, how many of them the model proposed, and the time to the first text, for the model, for the tools and in total.

### Approvals

Four actions need the user's yes: placing an order, cancelling one, giving up a filled cart and loosening a limit. Genie stores the exact call, shows an `approval` event and runs the call only after a clear yes. The AI model takes no part in this.

- **A button belongs to one question.** Send its `approval_id` unchanged. If the question is no longer the current one, the answer is a 409 `approval_outdated`, and nothing happens. This also holds across tabs, conversations and reloads.
- **After a reload, compare each `approval` event with `approval_id` of the conversation.** Only an equal one is still valid. Show the others without a button.
- **Enable the button after `done`,** because an approval counts only once the answer is saved.
- **Typed answers work too.** "Yes", "yes please" or "place my order" approve. Every other message drops the question: "no", "yes, but make it two" and also "how long will it take?". An "ok" alone shows the question again.
- **After a question about the order,** Genie answers it first and then shows the preview again with a new `approval_id`.
- **Above ₹2,000** the first yes orders nothing and leads to a second `approval` with `preview.step` 2. The second yes must come in another message.
- The confirmation ID never reaches the browser.

### Errors before the stream

These are normal JSON answers. Nothing has happened, and the message was not counted.

| Status | `code` | Meaning |
| --- | --- | --- |
| 401, 403, 422 | | Not logged in, not from our own pages, or invalid |
| 404 | `conversation_not_found` | Unknown, or another user's |
| 409 | `turn_conflict` | Wrong turn, or a message is still being answered. Load the conversation again |
| 409 | `approval_outdated` | The button belongs to an older question |
| 429 | `rate_limited` | Too many messages. `retry_after` and the `Retry-After` header give the seconds |
| 503 | `chat_unavailable` | No API key is configured. Approvals still work |

### Errors in the stream

| `code` | Meaning |
| --- | --- |
| `busy` | The model's limit per minute is reached. `retry_after` gives the seconds |
| `quota_exhausted` | The daily quota is used up |
| `model_unavailable`, `refused` | The model does not answer, or not to this message |
| `too_long` | The message needed too many steps or too much time |
| `outcome_unknown` | A change got no answer. Genie has looked up what happened and says so. It never repeats the change |
| `service_unavailable` | The tools or the database do not answer |

Offer to send the message again only if `can_retry` is true. It is false if something was already changed, because "add one more" would then add two.

### Interrupted answers

- **If the browser disconnects or the user presses stop** (abort the `fetch`), nothing new starts. A tool call that is already running finishes, and its result is saved.
- **If the stream ends without `done`,** load the conversation until `busy` is false. Do not send the message again without looking.
- If the server crashes, the conversation accepts messages again after 90 seconds.
