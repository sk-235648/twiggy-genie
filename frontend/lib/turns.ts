/** What a conversation shows. Pure functions, the same for live answers and for the history. */

import type { Cart, ChatEvent, Conversation, EventOf, Order, Restrictions, ShownPreview } from "./api";

export type Turn = Conversation["messages"][number];

export interface ToolCall {
  id: number;
  tool: string;
  arguments: Record<string, unknown>;
  by: "model" | "application";
  result: EventOf<"tool_finished"> | null;
}

export type Block =
  | { kind: "tools"; key: string; calls: ToolCall[] }
  | { kind: "text"; key: string; text: string }
  | { kind: "event"; key: string; event: ShownAlone };

type ShownAlone = EventOf<"options" | "approval" | "order" | "question" | "error" | "progress">;

/** Add a new event. Pieces of text are joined, as the backend does it for the history. */
export function append(events: ChatEvent[], event: ChatEvent): ChatEvent[] {
  // Progress only fills the time until something else can be shown.
  const kept = events.filter((earlier) => earlier.type !== "progress");
  const last = kept.at(-1);
  if (event.type === "text" && last?.type === "text") {
    return [...kept.slice(0, -1), { type: "text", delta: last.delta + event.delta }];
  }
  return [...kept, event];
}

/** Arrange the events for reading: tool calls that follow each other become one trace. */
export function blocksOf(events: ChatEvent[]): Block[] {
  const blocks: Block[] = [];
  const calls = new Map<number, ToolCall>();
  events.forEach((event, index) => {
    const key = `${event.type}-${index}`;
    const last = blocks.at(-1);
    switch (event.type) {
      case "text":
        // The paragraph before a card often ends with an empty line.
        if (event.delta.trim()) blocks.push({ kind: "text", key, text: event.delta.trim() });
        break;
      case "tool_started": {
        const call: ToolCall = { ...event, result: null };
        calls.set(event.id, call);
        if (last?.kind === "tools") last.calls.push(call);
        else blocks.push({ kind: "tools", key, calls: [call] });
        break;
      }
      case "tool_finished": {
        const call = calls.get(event.id);
        if (call) call.result = event;
        break;
      }
      case "cart": // shown in the cart panel
      case "done": // shown in the trace
        break;
      default:
        blocks.push({ kind: "event", key, event });
    }
  });
  return blocks;
}

export function metricsOf(turn: Turn): EventOf<"done">["metrics"] | null {
  const last = turn.events.at(-1);
  return last?.type === "done" ? last.metrics : null;
}

/** Whether the answer ended before Genie said anything, for example because of a reload. */
export function isCutOff(turn: Turn): boolean {
  const said: ChatEvent["type"][] = ["text", "question", "approval", "order", "error"];
  return turn.events.at(-1)?.type === "done" && !turn.events.some(({ type }) => said.includes(type));
}

/** The only event of this type that still counts. The backend, too, keeps only the latest. */
export function latest<Type extends ChatEvent["type"]>(
  turns: Turn[], type: Type,
): EventOf<Type> | null {
  for (const turn of turns.toReversed()) {
    const event = turn.events.findLast((candidate) => candidate.type === type);
    if (event) return event as EventOf<Type>;
  }
  return null;
}

/** The version of the cart that Genie last talked about. */
export function cartVersionIn(turns: Turn[]): number | null {
  return latest(turns, "cart")?.cart.version ?? null;
}

/**
 * Whether two answers about the cart belong in this order.
 *
 * Answers can overtake each other. A lower version is older. With the same version, the one that
 * was asked for later is newer, because problems can appear without a change of the cart.
 */
export function isNewerCart(
  next: { cart: Cart; asked: number }, now: { cart: Cart; asked: number } | null,
): boolean {
  if (!now || next.cart.version > now.cart.version) return true;
  return next.cart.version === now.cart.version && next.asked >= now.asked;
}

/** An order only ever gets more statuses, so a shorter history is an older answer. */
export function isNewerOrder(next: Order, now: Order | undefined): boolean {
  return !now || next.history.length >= now.history.length;
}

/** Whether a preview still describes this cart. If not, its button must not be offered. */
export function describes(preview: ShownPreview, cart: Cart): boolean {
  const lines = (items: ShownPreview["items"]) =>
    items.map((item) => `${item.dish_id} ${item.quantity} ${item.unit_price}`).sort().join();
  return (
    preview.total === cart.total &&
    lines(preview.items) === lines(cart.items) &&
    sameRestrictions(preview.restrictions, cart.restrictions)
  );
}

function sameRestrictions(first: Restrictions, second: Restrictions): boolean {
  return (
    first.max_total === second.max_total &&
    first.vegetarian_only === second.vegetarian_only &&
    first.jain_only === second.jain_only &&
    [...first.exclude_allergens].sort().join() === [...second.exclude_allergens].sort().join()
  );
}
