"use client";

import type { Cart, EventOf, Order } from "./api";
import { useCart } from "./cart";
import { type ConversationState, useConversation } from "./conversation";
import { useExpired } from "./countdown";
import { useOrders } from "./orders";
import { useSession } from "./session";
import { cartVersionIn, describes, latest, type Turn } from "./turns";

/** Whether a question of Genie still counts, and if not, what has changed since. */
export function useApprovalState(event: EventOf<"approval"> | null) {
  const { approval, turns } = useConversation();
  const { cart } = useCart();
  const { orders } = useOrders();
  const { profileChanges } = useSession();
  const expired = useExpired(event?.preview?.expires_at);
  const valid = event !== null && approval?.id === event.approval_id;
  const outdated = valid
    ? outdatedBecause(event, { cart, orders, turns, approval, profileChanges, expired }) : null;
  return { valid, outdated };
}

/**
 * Genie's preview in the chat, as far as the cart has to know. "busy" while it is being written or
 * confirmed. Otherwise null, and the cart offers its own checkout.
 */
export function usePreviewInChat(): "open" | "busy" | null {
  const { turns, status } = useConversation();
  const event = latest(turns, "approval");
  const { valid, outdated } = useApprovalState(event);
  if (!event?.preview) return null;
  if (status === "answering") {
    const now = turns.at(-1);
    return now?.text === null || now?.events.includes(event) ? "busy" : null;
  }
  return valid && !outdated ? "open" : null;
}

/** Something was changed on the website after Genie had asked. */
function outdatedBecause(event: EventOf<"approval">, now: {
  cart: Cart | null; orders: Order[] | null; turns: Turn[]; approval: ConversationState["approval"];
  profileChanges: number; expired: boolean;
}): string | null {
  if (event.action === "cancel_order") {
    // The question names the order, so it can be recognized without its own field.
    const order = now.orders?.find(({ order_id }) => event.question.includes(order_id));
    return order && !order.can_cancel ? "This order can no longer be cancelled." : null;
  }
  if (now.approval?.profileChanges !== now.profileChanges) return "Your profile has changed since this question.";
  if (now.cart && event.preview && !describes(event.preview, now.cart)) return "Your cart has changed since this preview.";
  if (now.cart && !event.preview && now.cart.version !== cartVersionIn(now.turns)) return "Your cart has changed since this question.";
  return now.expired ? "This preview is older than five minutes." : null;
}
