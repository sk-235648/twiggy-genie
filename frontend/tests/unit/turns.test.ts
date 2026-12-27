import { describe, expect, it } from "vitest";

import type { Cart, ChatEvent, Order, ShownPreview } from "@/lib/api";
import {
  append, blocksOf, describes, isCutOff, isNewerCart, isNewerOrder, latest, type Turn,
} from "@/lib/turns";

const progress: ChatEvent = { type: "progress", stage: "understanding" };
const text = (delta: string): ChatEvent => ({ type: "text", delta });
const started = (id: number, tool = "view_cart"): ChatEvent => ({
  type: "tool_started", id, tool, arguments: {}, by: "model",
});
const finished = (id: number, ok = true): ChatEvent => ({
  type: "tool_finished", id, ok, summary: "fine", duration_ms: 5,
});
const cart = (changes: Partial<Cart> = {}): Cart => ({
  version: 3, restaurant: { restaurant_id: "R085", name: "Sweet Corner 85" },
  items: [{
    dish_id: "D2114", name: "Mysore Masala Dosa (Regular)", quantity: 1, unit_price: 272,
    line_total: 272, veg_type: "veg", jain_friendly: false, spice_level: 4, allergens: [],
  }],
  total: 272,
  restrictions: { max_total: 299, vegetarian_only: true, jain_only: false, exclude_allergens: ["peanut", "soy"] },
  usual_budget: null, over_usual_budget: false, eta_minutes: 18, can_checkout: true, problems: [],
  ...changes,
});
const options = (dish: string): ChatEvent => ({
  type: "options", source: "search",
  options: [{
    number: 1, dish_id: dish, name: dish, restaurant_id: "R085", restaurant: "Sweet Corner 85",
    price: 1, veg_type: "veg", jain_friendly: true, spice_level: 0, allergens: [], dish_rating: 4,
    restaurant_rating: 4, eta_minutes: 9,
  }],
});

describe("append", () => {
  it("joins text and lets progress disappear with the next event", () => {
    const events = [progress, text("Two "), text("dosas"), progress, started(1)].reduce(append, []);
    expect(events).toEqual([text("Two dosas"), started(1)]);
  });

  it("keeps text before and after a card apart", () => {
    const events = [text("a"), options("D1"), text("b")].reduce(append, []);
    expect(events.map((event) => event.type)).toEqual(["text", "options", "text"]);
  });
});

describe("blocksOf", () => {
  it("shows calls that follow each other as one trace, also around a cart", () => {
    const blocks = blocksOf([
      started(1), finished(1), { type: "cart", cart: cart() }, started(2, "search_restaurants"),
      finished(2), options("D1"), started(3, "preview_order"), finished(3, false), text(" \n"),
    ]);
    expect(blocks.map((block) => block.kind)).toEqual(["tools", "event", "tools"]);
    const [first, , last] = blocks;
    expect(first?.kind === "tools" && first.calls.map((call) => call.result?.ok)).toEqual([true, true]);
    expect(last?.kind === "tools" && last.calls[0]?.result?.ok).toBe(false);
  });

  it("shows a running call without a result", () => {
    const [block] = blocksOf([started(1)]);
    expect(block?.kind === "tools" && block.calls[0]?.result).toBeNull();
  });
});

describe("latest", () => {
  it("finds the only options that numbers can refer to", () => {
    const turns: Turn[] = [
      { turn: 1, text: "a", events: [options("old")] },
      { turn: 2, text: "b", events: [options("older"), text("x"), options("new")] },
      { turn: 3, text: "c", events: [text("y")] },
    ];
    expect(latest(turns, "options")?.options[0]?.dish_id).toBe("new");
    expect(latest([], "options")).toBeNull();
  });
});

describe("answers that overtake each other", () => {
  const known = (version: number, asked: number) => ({ cart: cart({ version }), asked });

  it("never lets an older cart replace a newer one", () => {
    expect(isNewerCart(known(3, 1), null)).toBe(true);
    expect(isNewerCart(known(4, 1), known(3, 9))).toBe(true);
    expect(isNewerCart(known(2, 9), known(3, 1))).toBe(false);
    expect(isNewerCart(known(3, 5), known(3, 4))).toBe(true);
    expect(isNewerCart(known(3, 4), known(3, 5))).toBe(false);
  });

  it("never lets an order go back", () => {
    const order = (...statuses: Order["status"][]) => ({
      history: statuses.map((status) => ({ status, at: "2026-12-27T12:00:00Z" })),
    }) as Order;
    expect(isNewerOrder(order("PLACED"), undefined)).toBe(true);
    expect(isNewerOrder(order("PLACED", "ACCEPTED"), order("PLACED"))).toBe(true);
    expect(isNewerOrder(order("PLACED", "ACCEPTED"), order("PLACED", "ACCEPTED", "CANCELLED"))).toBe(false);
  });
});

describe("describes", () => {
  const preview = (changes: Partial<ShownPreview> = {}): ShownPreview => ({
    ...cart(), restaurant: { restaurant_id: "R085", name: "Sweet Corner 85" }, eta_minutes: 18,
    expires_at: "2026-12-27T12:05:00Z", step: 1, steps: 1, warnings: [],
    delivery: { city: "Pune", address: "1 MG Road" }, ...changes,
  });

  it("accepts the same order, in whatever order allergens are listed", () => {
    const restrictions = { ...cart().restrictions, exclude_allergens: ["soy", "peanut"] };
    expect(describes(preview({ restrictions }), cart())).toBe(true);
  });

  it("notices another quantity, price, limit and an empty cart", () => {
    const [item] = cart().items;
    expect(describes(preview(), cart({ items: [{ ...item!, quantity: 2 }] }))).toBe(false);
    expect(describes(preview(), cart({ items: [{ ...item!, unit_price: 280 }] }))).toBe(false);
    expect(describes(preview(), cart({ restrictions: { ...cart().restrictions, max_total: null } }))).toBe(false);
    expect(describes(preview(), cart({ items: [], total: 0 }))).toBe(false);
  });
});

describe("an answer that was cut off", () => {
  const done = { type: "done", turn: 1, metrics: {} } as ChatEvent;
  const turn = (...events: ChatEvent[]): Turn => ({ turn: 1, text: "hello", events });

  it("is recognized if Genie never said anything", () => {
    expect(isCutOff(turn(started(1), finished(1), done))).toBe(true);
    expect(isCutOff(turn(done))).toBe(true);
  });

  it("is neither a complete answer nor one that is still arriving", () => {
    expect(isCutOff(turn(started(1), finished(1), text("Here you are."), done))).toBe(false);
    expect(isCutOff(turn(progress))).toBe(false);
    expect(isCutOff(turn(started(1)))).toBe(false);
  });
});
