// @ts-check
/**
 * A small imitation of the backend for browser tests and for work on the design.
 *
 * It needs no database and no AI model: a few key words choose what "Genie" does. Its answers
 * are checked against the types of the real API. It knows only as many rules as the tests need.
 *
 *   npm run mock-api     (then "npm run dev" with BACKEND_URL=http://localhost:8001)
 */
import { randomBytes, randomUUID } from "node:crypto";
import { createServer } from "node:http";

/** @typedef {import("../lib/api-types").components["schemas"]} S */
/** @typedef {S["StoredTurn"]["events"][number]} Event */
/** @typedef {{ dish: S["Option"], quantity: number }} Line */
/** @typedef {{ id: string, action: S["ApprovalEvent"]["action"], order?: string, expires: number, version: number }} Pending */
/**
 * @typedef {object} User
 * @property {S["Profile"]} profile
 * @property {string} password
 * @property {{ version: number, lines: Line[], restrictions: S["RestrictionsInfo"] }} cart
 * @property {{ id: string, version: number, step: 1 | 2, expires: number, approved: boolean } | null} confirmation
 * @property {{ id: string, confirmation: string, placed: number, cancelled: number | null, lines: Line[], total: number }[]} orders
 * @property {Map<string, Chat>} chats
 */
/** @typedef {{ turn: number, busyUntil: number, messages: S["StoredTurn"][], options: S["Option"][], pending: Pending | null }} Chat */

const PORT = Number(process.env.MOCK_PORT ?? 8001);
/** 1 is as fast as production, 0.1 ten times faster. */
const PACE = Number(process.env.MOCK_PACE ?? 1);
/** Seconds until ACCEPTED, PREPARING, OUT_FOR_DELIVERY and DELIVERED. */
const STATUS_AFTER = (process.env.MOCK_STATUS_AFTER ?? "30,90,150,240").split(",").map(Number);
/** @type {S["OrderInfo"]["status"][]} */
const STATUSES = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"];

/** Dishes and values from the official dataset. @type {S["Option"][]} */
const DISHES = [
  ["D2114", "Mysore Masala Dosa (Regular)", "R085", "Sweet Corner 85", 272, "veg", 4, [], 4.7, 4.6, 18],
  ["D1815", "Kadai Paneer (Regular)", "R073", "Tadka Cafe 73", 272, "veg", 4, ["dairy"], 4.5, 4.6, 25],
  ["D2707", "Pani Puri (Regular)", "R109", "Urban Junction 109", 92, "veg", 3, ["gluten"], 4.0, 4.4, 20],
  ["D0457", "Veg Manchurian (Large)", "R019", "Royal Co 19", 286, "veg", 4, ["gluten", "soy"], 4.4, 4.4, 29],
  ["D2421", "Chole Bhature (Special)", "R097", "Dosa Junction 97", 286, "veg", 4, ["gluten"], 4.1, 3.8, 23],
  ["D2724", "Pav Bhaji (Regular)", "R109", "Urban Junction 109", 92, "veg", 3, ["dairy", "gluten"], 4.0, 4.4, 26],
].map((row, index) => /** @type {S["Option"]} */ ({
  number: index + 1, dish_id: row[0], name: row[1], restaurant_id: row[2], restaurant: row[3],
  price: row[4], veg_type: row[5], jain_friendly: false, spice_level: row[6], allergens: row[7],
  dish_rating: row[8], restaurant_rating: row[9], eta_minutes: row[10],
}));

/** @type {Map<string, User>} */
const users = new Map();
/** @type {Map<string, User>} */
const sessions = new Map();

class Refused extends Error {
  /** @param {number} status @param {string} detail @param {string} [code] @param {number} [retryAfter] */
  constructor(status, detail, code, retryAfter) {
    super(detail);
    this.status = status;
    this.body = code ? { detail, code, retry_after: retryAfter ?? null } : { detail };
  }
}

/** @param {number} seconds */
const pause = (seconds) => new Promise((resolve) => setTimeout(resolve, seconds * 1000 * PACE));
/** @param {number} amount */
const rupees = (amount) => `₹${amount.toLocaleString("en-IN")}`;
/** @returns {S["RestrictionsInfo"]} */
const noRestrictions = () => ({
  max_total: null, vegetarian_only: false, jain_only: false, exclude_allergens: [],
});

// Cart and orders

/** @param {User} user @returns {S["CartInfo"]} */
function cartOf({ cart, profile }) {
  const items = cart.lines.map(({ dish, quantity }) => ({
    dish_id: dish.dish_id, name: dish.name, quantity, unit_price: dish.price,
    line_total: dish.price * quantity, veg_type: dish.veg_type, jain_friendly: dish.jain_friendly,
    spice_level: dish.spice_level, allergens: dish.allergens,
  }));
  const total = items.reduce((sum, item) => sum + item.line_total, 0);
  const first = cart.lines[0]?.dish;
  /** @type {S["Problem"][]} */
  const problems = [];
  if (!first) problems.push({ code: "cart_empty", message: "The cart is empty.", dish_id: null });
  const limit = cart.restrictions.max_total;
  if (limit !== null && total > limit) {
    problems.push({ code: "over_limit", message: `The total of ${rupees(total)} is above the limit of ${rupees(limit)} for this order.`, dish_id: null });
  }
  for (const { dish } of cart.lines) {
    const found = dish.allergens.filter((allergen) => profile.allergens.includes(allergen));
    if (found.length) problems.push({ code: "dish_not_allowed", message: `${dish.name} (${dish.dish_id}): contains ${found.join(", ")}.`, dish_id: dish.dish_id });
  }
  if (first && !profile.address) {
    problems.push({ code: "address_missing", message: "Save a delivery address in the Twiggy Genie profile before ordering.", dish_id: null });
  }
  return {
    version: cart.version,
    restaurant: first ? { restaurant_id: first.restaurant_id, name: first.restaurant } : null,
    items, total, restrictions: structuredClone(cart.restrictions), usual_budget: profile.budget,
    over_usual_budget: profile.budget !== null && total > profile.budget,
    eta_minutes: first ? Math.max(...cart.lines.map(({ dish }) => dish.eta_minutes ?? 0)) : null,
    can_checkout: problems.length === 0, problems,
  };
}

/** @param {User} user @param {S["Option"]} dish @param {number} quantity */
function setLine(user, dish, quantity) {
  const { cart } = user;
  const before = structuredClone(cart.lines);
  const rose = quantity > (cart.lines.find((line) => line.dish.dish_id === dish.dish_id)?.quantity ?? 0);
  const other = cart.lines.find((line) => line.dish.restaurant_id !== dish.restaurant_id);
  if (other) throw new Refused(409, `The cart holds dishes from ${other.dish.restaurant}.`, "different_restaurant");
  if (cart.lines.some((line) => line.dish.dish_id === dish.dish_id)) {
    cart.lines = cart.lines
      .map((line) => (line.dish.dish_id === dish.dish_id ? { ...line, quantity } : line))
      .filter((line) => line.quantity > 0);
  } else if (quantity > 0) cart.lines = [...cart.lines, { dish, quantity }];
  const problem = cartOf(user).problems.find(({ code }) => code === "over_limit" || code === "dish_not_allowed");
  if (rose && problem) {
    cart.lines = before;
    throw new Refused(409, problem.message, problem.code);
  }
  cart.version += 1;
}

/** @param {User} user @returns {S["OrderPreview"]} */
function preview(user) {
  const cart = cartOf(user);
  const problem = cart.problems[0];
  if (problem || !cart.restaurant) throw new Refused(409, cart.problems.map((p) => p.message).join(" "), problem?.code);
  const old = user.confirmation;
  const second = cart.total > 2000 && old?.approved && old.version === user.cart.version;
  const step = second ? 2 : 1;
  user.confirmation = {
    id: randomBytes(12).toString("hex"), version: user.cart.version, step, approved: false,
    expires: Date.now() + 300_000,
  };
  return {
    confirmation_id: user.confirmation.id, expires_at: new Date(user.confirmation.expires).toISOString(),
    step, steps: cart.total > 2000 ? 2 : 1, restaurant: cart.restaurant, items: cart.items,
    total: cart.total, restrictions: cart.restrictions, eta_minutes: cart.eta_minutes ?? 0,
    delivery: { city: user.profile.city, address: user.profile.address },
    warnings: cart.over_usual_budget ? [`The total of ${rupees(cart.total)} is above the user's usual budget. The user must explicitly agree to that.`] : [],
  };
}

/** @param {User} user @param {string} id @returns {S["PlaceOrderResult"]} */
function place(user, id) {
  const existing = user.orders.find((order) => order.confirmation === id);
  if (existing) return { status: "placed", order: orderOf(user, existing), message: "This order was already placed." };
  const confirmation = user.confirmation;
  if (!confirmation || confirmation.id !== id) throw new Refused(409, "This confirmation ID is not valid. Nothing was ordered.", "confirmation_invalid");
  if (confirmation.expires < Date.now()) throw new Refused(409, "This confirmation has expired. Nothing was ordered.", "confirmation_expired");
  if (confirmation.version !== user.cart.version) throw new Refused(409, "The cart, a price or the user's profile has changed since this preview. Nothing was ordered.", "confirmation_outdated");
  const { total } = cartOf(user);
  if (total > 2000 && confirmation.step === 1) {
    confirmation.approved = true;
    return { status: "second_confirmation_required", order: null, message: "Nothing has been ordered yet." };
  }
  const order = {
    id: `ORD-${randomBytes(5).toString("hex").toUpperCase()}`, confirmation: id, placed: Date.now(),
    cancelled: null, lines: user.cart.lines, total,
  };
  user.orders.unshift(order);
  user.cart = { version: user.cart.version + 1, lines: [], restrictions: noRestrictions() };
  return { status: "placed", order: orderOf(user, order), message: "The order was placed." };
}

/** @param {User} user @param {User["orders"][number]} order @returns {S["OrderInfo"]} */
function orderOf(user, order) {
  const all = STATUSES.map((status, index) => ({
    status, at: order.placed + (index ? (STATUS_AFTER[index - 1] ?? 0) : 0) * 1000,
  }));
  const until = order.cancelled ?? Date.now();
  /** @type {{ status: S["OrderInfo"]["status"], at: number }[]} */
  const history = all.filter(({ at }, index) => index === 0 || at <= until);
  const next = order.cancelled ? undefined : all[history.length];
  if (order.cancelled) history.push({ status: "CANCELLED", at: order.cancelled });
  const status = history.at(-1)?.status ?? "PLACED";
  const eta = Math.max(...order.lines.map(({ dish }) => dish.eta_minutes ?? 0));
  const first = /** @type {Line} */ (order.lines[0]).dish;
  return {
    order_id: order.id, status, can_cancel: status === "PLACED" || status === "ACCEPTED",
    history: history.map((change) => ({ status: change.status, at: new Date(change.at).toISOString() })),
    next_update_at: next ? new Date(next.at).toISOString() : null,
    restaurant: { restaurant_id: first.restaurant_id, name: first.restaurant },
    items: order.lines.map(({ dish, quantity }) => ({ dish_id: dish.dish_id, name: dish.name, quantity, unit_price: dish.price, line_total: dish.price * quantity })),
    total: order.total, delivery: { city: user.profile.city, address: user.profile.address },
    placed_at: new Date(order.placed).toISOString(), eta_minutes: eta,
    estimated_delivery_at: order.cancelled ? null : new Date(order.placed + eta * 60_000).toISOString(),
    note: "The status is a simulation that finishes within minutes.",
  };
}

/** @param {User} user @param {string} [id] */
function findOrder(user, id) {
  const order = id ? user.orders.find((candidate) => candidate.id === id) : user.orders[0];
  if (!order) throw new Refused(404, "There is no such order.", "order_not_found");
  return order;
}

/** @param {User} user @param {string} id */
function cancel(user, id) {
  const order = findOrder(user, id);
  if (!order.cancelled) {
    if (!orderOf(user, order).can_cancel) throw new Refused(409, "Preparation has started, so this order can no longer be cancelled.", "cancellation_closed");
    order.cancelled = Date.now();
  }
  return orderOf(user, order);
}

// Genie

/** @param {User} user @param {Chat} chat @param {string | null} text @param {Pending | null} approved @returns {AsyncGenerator<Event>} */
async function* answer(user, chat, text, approved) {
  let calls = 0;
  /** @param {string} tool @param {Record<string, unknown>} args @param {"model" | "application"} by @param {() => string} run @returns {AsyncGenerator<Event>} */
  async function* call(tool, args, by, run) {
    const id = ++calls;
    yield { type: "tool_started", id, tool, arguments: args, by };
    await pause(0.12);
    try {
      yield { type: "tool_finished", id, ok: true, summary: run(), duration_ms: 78 };
    } catch (error) {
      if (!(error instanceof Refused)) throw error;
      yield { type: "tool_finished", id, ok: false, summary: error.message, duration_ms: 64 };
      yield* say(error.message);
      throw error;
    }
  }
  /** @param {string} words @returns {AsyncGenerator<Event>} */
  async function* say(words) {
    for (const piece of words.match(/.{1,18}(\s|$)|.+/gs) ?? []) {
      yield { type: "text", delta: piece };
      await pause(0.05);
    }
  }
  const portions = () => `Portions in the cart: ${cartOf(user).items.reduce((sum, item) => sum + item.quantity, 0)}, total ${rupees(cartOf(user).total)}`;
  /** @returns {Event} */
  const cart = () => ({ type: "cart", cart: cartOf(user) });
  /** @returns {AsyncGenerator<Event>} */
  async function* showPreview() {
    /** @type {S["OrderPreview"] | undefined} */
    let made;
    yield* call("preview_order", {}, "model", () => {
      made = preview(user);
      return `${rupees(made.total)}, about ${made.eta_minutes} minutes`;
    });
    if (!made) return;
    // The confirmation ID never reaches the browser in a chat.
    const shown = /** @type {S["ShownPreview"]} */ (Object.fromEntries(
      Object.entries(made).filter(([name]) => name !== "confirmation_id"),
    ));
    yield* say(`Your order: ${shown.items.map((item) => `${item.quantity} × ${item.name}`).join(", ")} from ${shown.restaurant.name}. The total is ${rupees(shown.total)}, and it should arrive in about ${shown.eta_minutes} minutes.`);
    chat.pending = { id: randomBytes(9).toString("base64url"), action: "place_order", expires: Date.parse(shown.expires_at), version: user.cart.version };
    yield {
      type: "approval", approval_id: chat.pending.id, action: "place_order", preview: shown,
      question: shown.step === 2 ? `Second confirmation: shall I really place this order for ${rupees(shown.total)}?`
        : shown.steps === 2 ? `First of two confirmations: do you agree to this order for ${rupees(shown.total)}?`
          : `Shall I place this order for ${rupees(shown.total)}?`,
    };
  }

  if (approved?.action === "place_order") {
    let result = /** @type {S["PlaceOrderResult"] | null} */ (null);
    const changed = approved.version !== user.cart.version;
    if (changed) {
      yield* say("Your cart, a price or your profile has changed since the preview, so nothing was ordered. ");
      yield* showPreview();
      return;
    }
    yield* call("place_order", {}, "application", () => (result = place(user, user.confirmation?.id ?? "")).message);
    if (result?.order) {
      yield { type: "order", order: result.order };
      yield* say(`Your order ${result.order.order_id} is placed. You can cancel it until the kitchen starts.`);
      yield cart();
    } else {
      yield* say("Thank you, that was the first of two confirmations. Nothing is ordered yet. ");
      yield* showPreview();
    }
    return;
  }
  if (approved?.action === "cancel_order") {
    let order = /** @type {S["OrderInfo"] | null} */ (null);
    yield* call("cancel_order", { order_id: approved.order }, "application", () => {
      order = cancel(user, approved.order ?? "");
      return `Order ${order.order_id} is cancelled`;
    });
    if (order) yield { type: "order", order };
    yield* say("Your order is cancelled.");
    return;
  }

  const words = (text ?? "").toLowerCase();
  yield { type: "progress", stage: "understanding" };
  yield* call("view_cart", {}, "application", portions);
  yield cart();
  await pause(1.2);
  const wanted = /add option (\d)/.exec(words)?.[1];
  if (wanted || words.includes("make it two") || words.includes("feast for ten")) {
    const last = user.cart.lines[0];
    const dish = wanted ? chat.options[Number(wanted) - 1] : last?.dish;
    if (!dish) return yield* say("Which dish do you mean?");
    const quantity = wanted ? 1 : words.includes("two") ? 2 : 10;
    yield* call("add_to_cart", { dish_id: dish.dish_id, quantity, mode: "set" }, "model", () => {
      setLine(user, dish, quantity);
      return portions();
    });
    yield cart();
    await pause(0.8);
    yield* showPreview();
  } else if (words.includes("spicy")) {
    await pause(1.5);
    const limits = { max_price: 299, vegetarian_only: true, exclude_allergens: ["peanut"], max_eta_minutes: 30, min_spice: 3 };
    yield* call("search_restaurants", limits, "model", () => {
      chat.options = DISHES;
      return "Matching restaurants: 7";
    });
    yield { type: "options", source: "search", options: DISHES };
    yield { type: "progress", stage: "deciding" };
    await pause(words.includes("slowly") ? 12 : 1.3);
    const [first] = DISHES;
    if (!first || user.cart.lines.length) return yield* say("Here are dishes that fit. Which one would you like?");
    yield* call("add_to_cart", { dish_id: first.dish_id, max_total: 299, vegetarian_only: true, exclude_allergens: ["peanut"] }, "model", () => {
      user.cart.restrictions = { max_total: 299, vegetarian_only: true, jain_only: false, exclude_allergens: ["peanut"] };
      setLine(user, first, 1);
      return portions();
    });
    yield cart();
    yield { type: "progress", stage: "deciding" };
    await pause(0.8);
    yield* showPreview();
  } else if (words.includes("sweeter")) {
    const options = DISHES.toReversed().slice(0, 2).map((dish, index) => ({ ...dish, number: index + 1 }));
    yield* call("get_menu", { restaurant_id: "R109" }, "model", () => {
      chat.options = options;
      return "Urban Junction 109: 2 suitable dishes";
    });
    yield { type: "options", source: "menu", options };
    yield* say("These two are milder.");
  } else if (words.includes("something nice")) {
    yield { type: "question", text: "What are you in the mood for?", choices: ["Something spicy", "South Indian", "A dessert"] };
  } else if (words.includes("where is my order") || words.includes("cancel")) {
    const order = findOrder(user);
    yield* call("track_order", { order_id: order.id }, "model", () => `Order ${order.id} is ${orderOf(user, order).status.toLowerCase()}`);
    yield { type: "order", order: orderOf(user, order) };
    if (words.includes("cancel") && orderOf(user, order).can_cancel) {
      chat.pending = { id: randomBytes(9).toString("base64url"), action: "cancel_order", order: order.id, expires: 0, version: user.cart.version };
      yield { type: "approval", approval_id: chat.pending.id, action: "cancel_order", preview: null, question: `Shall I cancel order ${order.id} for ${rupees(order.total)}? This works only until the kitchen starts.` };
    } else yield* say(`Your order is ${orderOf(user, order).status.replaceAll("_", " ").toLowerCase()}.`);
  } else if (words.includes("too busy")) {
    yield { type: "error", code: "busy", message: "Genie is very busy right now. Please try again in a few seconds.", can_retry: true, retry_after: 2 };
  } else if (words.includes("unknown outcome")) {
    yield { type: "error", code: "outcome_unknown", message: "I did not get an answer, and I see no new order so far. Please check your orders before you try again.", can_retry: false, retry_after: null };
  } else {
    yield* say("The catalogue does not say anything about that. I can tell you prices, spice levels, listed allergens, ratings and delivery times. <b>What would you like to eat?</b>");
  }
}

/** @param {User} user @param {Chat} chat @returns {S["ConversationInfo"]} */
function chatOf(user, chat) {
  const id = [...user.chats].find(([, candidate]) => candidate === chat)?.[0] ?? "";
  const busy = chat.busyUntil > Date.now();
  return { id, turn: chat.turn, busy, approval_id: busy ? null : (chat.pending?.id ?? null), messages: chat.messages };
}

/** @param {import("node:http").ServerResponse} response @param {User} user @param {Chat} chat @param {S["ChatMessage"]} message */
async function converse(response, user, chat, message) {
  const text = message.text ?? null;
  if (message.turn !== chat.turn + 1 || chat.busyUntil > Date.now()) throw new Refused(409, "This conversation has changed, or a message is still being answered. Load it again.", "turn_conflict");
  if (message.approve && message.approve !== chat.pending?.id) throw new Refused(409, "This is no longer the current question. Nothing was done.", "approval_outdated");
  if (text?.includes("too many")) throw new Refused(429, "You have sent too many messages in the last minute. The cart and checkout still work.", "rate_limited", 3);
  if (text?.includes("switched off")) throw new Refused(503, "Genie is not available. The cart and checkout still work.", "chat_unavailable");
  const yes = /^(yes|yes please|haan)$/i.test(text ?? "");
  const approved = message.approve || yes ? chat.pending : null;
  chat.pending = null;
  chat.turn = message.turn;
  chat.busyUntil = Date.now() + 90_000;
  response.writeHead(200, { "Content-Type": "text/event-stream; charset=utf-8", "Cache-Control": "no-cache", "X-Accel-Buffering": "no" });
  /** @type {Event[]} */
  const events = [];
  const started = Date.now();
  /** @param {Event} event */
  const emit = (event) => {
    const last = events.at(-1);
    if (event.type === "text" && last?.type === "text") events[events.length - 1] = { type: "text", delta: last.delta + event.delta };
    else if (event.type !== "progress") events.push(event);
    if (!response.writableEnded && !response.destroyed) response.write(`data: ${JSON.stringify(event)}\n\n`);
  };
  response.write(": keep-alive\n\n");
  let broken = false; // somewhere between the browser and this server, so it does not notice
  let left = false; // this server notices that the browser has gone
  response.on("close", () => { left = !response.writableEnded && !broken; });
  try {
    for await (const event of answer(user, chat, text, approved)) {
      emit(event);
      if (left && event.type !== "tool_started") {
        // Like the backend: a running tool finishes, nothing new starts, no question stays open.
        chat.pending = null;
        break;
      }
      if (text?.includes("connection breaks") && event.type === "tool_finished") {
        broken = true;
        response.destroy();
      }
    }
  } catch (error) {
    if (!(error instanceof Refused)) throw error;
  }
  emit({
    type: "done", turn: message.turn,
    metrics: { model: approved ? null : "scripted", model_requests: approved ? 0 : 2, failed_model_requests: 0, input_tokens: approved ? 0 : 8240, output_tokens: approved ? 0 : 96, thinking_tokens: 0, tool_calls: {}, model_tool_calls: 1, first_text_ms: null, model_ms: 1500, tools_ms: 200, total_ms: Date.now() - started },
  });
  chat.messages = [...chat.messages, { turn: message.turn, text, events }].slice(-20);
  chat.busyUntil = 0;
  response.end();
}

// HTTP

/** @param {import("node:http").IncomingMessage} request */
async function bodyOf(request) {
  let text = "";
  for await (const chunk of request) text += chunk;
  return text ? JSON.parse(text) : {};
}

/** @param {import("node:http").ServerResponse} response @param {number} status @param {unknown} [body] @param {Record<string, string>} [headers] */
function reply(response, status, body, headers) {
  response.writeHead(status, { "Content-Type": "application/json", "Cache-Control": "no-store", ...headers });
  response.end(body === undefined ? undefined : JSON.stringify(body));
}

const COOKIE = "HttpOnly; Path=/; SameSite=lax; Secure";

/** @param {import("node:http").IncomingMessage} request @param {import("node:http").ServerResponse} response */
async function handle(request, response) {
  const { pathname } = new URL(request.url ?? "/", "http://mock");
  const route = `${request.method} ${pathname.replace(/^\/api/, "")}`;
  if (route === "GET /health") return reply(response, 200, { status: "ok", service: "twiggy-genie" });
  if (request.method !== "GET" && request.headers["sec-fetch-site"] !== "same-origin") throw new Refused(403, "This request must come from the Twiggy Genie website");
  const token = /twiggy_session=([^;]+)/.exec(request.headers.cookie ?? "")?.[1] ?? "";
  const body = await bodyOf(request);
  /** @param {User} user @param {number} status */
  const signIn = (user, status) => {
    sessions.delete(token);
    const fresh = randomBytes(16).toString("hex");
    sessions.set(fresh, user);
    reply(response, status, user.profile, { "Set-Cookie": `twiggy_session=${fresh}; Max-Age=604800; ${COOKIE}` });
  };

  if (route === "POST /auth/signup") {
    const email = String(body.email).trim().toLowerCase();
    if (users.has(email)) throw new Refused(409, "This email is already registered");
    if (body.address?.includes("invalid")) return reply(response, 422, { detail: [{ type: "value_error", loc: ["body", "address"], msg: "This address is not valid" }] });
    /** @type {User} */
    const user = {
      profile: { email, city: body.city, address: body.address ?? null, diet: body.diet, allergens: body.allergens ?? [], budget: body.budget ?? null },
      password: body.password, cart: { version: 0, lines: [], restrictions: noRestrictions() },
      confirmation: null, orders: [], chats: new Map(),
    };
    users.set(email, user);
    return signIn(user, 201);
  }
  if (route === "POST /auth/login") {
    const user = users.get(String(body.email).trim().toLowerCase());
    if (!user || user.password !== body.password) throw new Refused(401, "Incorrect email or password");
    return signIn(user, 200);
  }
  if (route === "POST /auth/logout") {
    sessions.delete(token);
    return reply(response, 204, undefined, { "Set-Cookie": `twiggy_session=""; Max-Age=0; ${COOKIE}` });
  }
  const user = sessions.get(token);
  if (!user) throw new Refused(401, "Please log in");

  const [, chatId = "", , messages] = /^\/api\/conversations\/([^/]+)((\/messages)?)$/.exec(pathname) ?? [];
  if (chatId) {
    const chat = user.chats.get(chatId);
    if (!chat) throw new Refused(404, "There is no such conversation.", "conversation_not_found");
    return messages ? converse(response, user, chat, body) : reply(response, 200, chatOf(user, chat));
  }
  const dishId = /^\/api\/cart\/items\/(\w+)$/.exec(pathname)?.[1];
  if (dishId && request.method === "PUT") {
    const line = user.cart.lines.find(({ dish }) => dish.dish_id === dishId);
    if (!line) throw new Refused(404, "This dish is not in the cart.", "item_not_in_cart");
    setLine(user, line.dish, body.quantity);
    return reply(response, 200, cartOf(user));
  }
  const [, orderId, cancelling] = /^\/api\/orders\/(ORD-\w+)(\/cancel)?$/.exec(pathname) ?? [];
  if (orderId) return reply(response, 200, cancelling ? cancel(user, orderId) : orderOf(user, findOrder(user, orderId)));

  switch (route) {
    case "GET /profile":
      return reply(response, 200, user.profile);
    case "PATCH /profile":
      Object.assign(user.profile, body);
      if (user.confirmation) user.confirmation.version = -1;
      for (const chat of user.chats.values()) if (chat.pending) chat.pending.version = -1;
      return reply(response, 200, user.profile);
    case "POST /auth/mcp-token":
      return reply(response, 200, { token: `test-token-${randomBytes(12).toString("hex")}`, expires_at: new Date(Date.now() + 90 * 86_400_000).toISOString() });
    case "GET /cart":
      return reply(response, 200, cartOf(user));
    case "PATCH /cart":
      Object.assign(user.cart.restrictions, body);
      user.cart.version += 1;
      return reply(response, 200, cartOf(user));
    case "DELETE /cart":
      user.cart = { version: user.cart.version + 1, lines: [], restrictions: noRestrictions() };
      return reply(response, 200, cartOf(user));
    case "POST /orders/preview":
      return reply(response, 200, preview(user));
    case "POST /orders":
      return reply(response, 200, place(user, body.confirmation_id));
    case "GET /orders":
      return reply(response, 200, { orders: user.orders.slice(0, 20).map((order) => orderOf(user, order)) });
    case "POST /conversations": {
      const id = randomUUID();
      user.chats.set(id, { turn: 0, busyUntil: 0, messages: [], options: [], pending: null });
      return reply(response, 201, chatOf(user, /** @type {Chat} */ (user.chats.get(id))));
    }
  }
  throw new Refused(404, "Not Found");
}

createServer((request, response) => {
  handle(request, response).catch((error) => {
    if (response.headersSent) return response.destroy();
    if (error instanceof Refused) return reply(response, error.status, error.body);
    console.error(error);
    reply(response, 500, { detail: "Internal Server Error" });
  });
}).listen(PORT, () => console.log(`Imitated API on http://localhost:${PORT}`));
