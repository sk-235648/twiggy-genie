/** Requests to the backend. Nothing here ever sends a request a second time by itself. */

import type { components } from "./api-types";

type Schemas = components["schemas"];

export type Profile = Schemas["Profile"];
export type SignupRequest = Schemas["SignupRequest"];
export type ProfileUpdate = Schemas["ProfileUpdate"];
export type Diet = Profile["diet"];
export type McpToken = Schemas["McpToken"];
export type Cart = Schemas["CartInfo"];
export type CartItem = Schemas["CartItemInfo"];
export type Allergen = CartItem["allergens"][number];
export type Restrictions = Schemas["RestrictionsInfo"];
export type RestrictionsUpdate = Schemas["RestrictionsUpdate"];
export type OrderPreview = Schemas["OrderPreview"];
export type ShownPreview = Schemas["ShownPreview"];
export type PlaceOrderResult = Schemas["PlaceOrderResult"];
export type Order = Schemas["OrderInfo"];
export type Conversation = Schemas["ConversationInfo"];
export type ChatEvent = Schemas["StoredTurn"]["events"][number];
export type EventOf<Type extends ChatEvent["type"]> = Extract<ChatEvent, { type: Type }>;
export type Option = Schemas["Option"];
export type Metrics = Schemas["Metrics"];

export class ApiError extends Error {
  constructor(
    /** 0 if there was no answer at all. */
    readonly status: number,
    message: string,
    readonly code: string | null = null,
    readonly retryAfter: number | null = null,
    /** What is wrong with which form field, after a 422. */
    readonly fields: Record<string, string> = {},
  ) {
    super(message);
  }

  /** Whether the backend may have done something although it did not say so. */
  get isUncertain(): boolean {
    return this.status === 0 || (this.status >= 500 && this.code === null);
  }
}

const NO_CONNECTION = "I can't reach Twiggy Genie. Please check your internet connection.";
const FALLBACK: Record<number, string> = {
  401: "Please log in again.",
  403: "Your browser did not confirm that this request came from this page. Please reload it. "
    + "Very old browsers are not supported.",
  404: "This could not be found.",
  422: "Something in this form is not valid.",
  429: "That was a lot at once. Please wait a moment.",
};

/** Turn any refusal into one error, also a proxy's answer that is not JSON. */
export async function problemOf(response: Response): Promise<ApiError> {
  const { status } = response;
  const body: unknown = await response.json().catch(() => null);
  const { detail, code, retry_after } = (body ?? {}) as Record<string, unknown>;
  const fields: Record<string, string> = {};
  if (Array.isArray(detail)) {
    for (const problem of detail as { loc?: unknown[]; msg?: string }[]) {
      const field = problem.loc?.find((part, index) => index > 0 && typeof part === "string");
      if (typeof field === "string") fields[field] ??= problem.msg ?? "This is not valid.";
    }
  }
  const message =
    status !== 403 && typeof detail === "string"
      ? detail
      : (FALLBACK[status] ?? "Twiggy Genie is not available at the moment. Please try again shortly.");
  const seconds = Number(retry_after ?? response.headers.get("retry-after"));
  return new ApiError(
    status, message, typeof code === "string" ? code : null,
    Number.isFinite(seconds) && seconds > 0 ? Math.ceil(seconds) : null, fields,
  );
}

let sessionEnded: () => void = () => {};

/** Decide what happens when the backend no longer knows this session. */
export function whenSessionEnds(action: () => void): void {
  sessionEnded = action;
}

export async function send(
  method: string, path: string, body?: unknown, signal?: AbortSignal,
): Promise<Response> {
  let response: Response;
  try {
    response = await fetch(`/api${path}`, {
      method,
      signal,
      cache: "no-store",
      headers: body === undefined ? undefined : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, NO_CONNECTION);
  }
  if (response.ok) return response;
  const problem = await problemOf(response);
  if (problem.status === 401 && path !== "/auth/login") sessionEnded();
  throw problem;
}

async function json<Result>(method: string, path: string, body?: unknown): Promise<Result> {
  const response = await send(method, path, body);
  try {
    return (await response.json()) as Result;
  } catch {
    throw new ApiError(0, NO_CONNECTION);
  }
}

export const api = {
  signup: (body: SignupRequest) => json<Profile>("POST", "/auth/signup", body),
  login: (body: { email: string; password: string }) => json<Profile>("POST", "/auth/login", body),
  logout: () => send("POST", "/auth/logout"),
  profile: () => json<Profile>("GET", "/profile"),
  updateProfile: (body: ProfileUpdate) => json<Profile>("PATCH", "/profile", body),
  createMcpToken: () => json<McpToken>("POST", "/auth/mcp-token"),

  cart: () => json<Cart>("GET", "/cart"),
  setQuantity: (dish: string, quantity: number) =>
    json<Cart>("PUT", `/cart/items/${encodeURIComponent(dish)}`, { quantity }),
  setRestrictions: (body: RestrictionsUpdate) => json<Cart>("PATCH", "/cart", body),
  clearCart: () => json<Cart>("DELETE", "/cart"),

  preview: () => json<OrderPreview>("POST", "/orders/preview"),
  placeOrder: (confirmation_id: string) =>
    json<PlaceOrderResult>("POST", "/orders", { confirmation_id }),
  orders: () => json<{ orders: Order[] }>("GET", "/orders"),
  order: (id: string) => json<Order>("GET", `/orders/${encodeURIComponent(id)}`),
  cancelOrder: (id: string) => json<Order>("POST", `/orders/${encodeURIComponent(id)}/cancel`),

  startConversation: () => json<Conversation>("POST", "/conversations"),
  conversation: (id: string) =>
    json<Conversation>("GET", `/conversations/${encodeURIComponent(id)}`),
};

export function messageOf(error: unknown): string {
  return error instanceof ApiError ? error.message : "Something went wrong. Please try again.";
}
