"use client";

import { Check } from "lucide-react";

import { PreviewSlip } from "@/components/order/slip";
import { Button } from "@/components/ui/button";
import type { Cart, EventOf, Order } from "@/lib/api";
import { useCart } from "@/lib/cart";
import { useCheckout } from "@/lib/checkout";
import { type ConversationState, useConversation } from "@/lib/conversation";
import { useExpired } from "@/lib/countdown";
import { rupees } from "@/lib/format";
import { useOrders } from "@/lib/orders";
import { useSession } from "@/lib/session";
import { cartVersionIn, describes, type Turn } from "@/lib/turns";

/**
 * A question that needs an explicit yes.
 *
 * The server decides whether an approval counts. But a button that would only be refused, or that
 * no longer means what it says, is not offered in the first place.
 */
export function Approval({ event, newest }: { event: EventOf<"approval">; newest: boolean }) {
  const { approval, approve, status, turns } = useConversation();
  const { cart } = useCart();
  const { orders } = useOrders();
  const { profileChanges } = useSession();
  const expired = useExpired(event.preview?.expires_at);
  const waiting = newest && status === "answering";
  const valid = approval?.id === event.approval_id;
  const outdated = !waiting && valid
    ? outdatedBecause(event, { cart, orders, turns, approval, profileChanges, expired }) : null;

  let buttons;
  if (waiting || (valid && !outdated)) {
    buttons = (
      <div className="flex flex-wrap items-center gap-2">
        <Button busy={waiting} disabled={status !== "ready"} onClick={() => approve(event.approval_id)} className="grow sm:grow-0">
          {labelOf(event)}
        </Button>
        <p className="text-sm text-muted">or tell Genie what to change</p>
      </div>
    );
  } else if (valid && outdated) {
    buttons = <Outdated reason={outdated} preview={event.preview !== null} cart={cart} />;
  } else if (newest && status !== "ready") {
    buttons = <p className="text-sm text-muted">One moment …</p>;
  } else {
    buttons = (
      <p className="flex items-center gap-1.5 text-sm font-medium text-muted">
        <Check className="size-4" aria-hidden /> This question is closed.
      </p>
    );
  }

  if (event.preview) {
    return (
      <div className="max-w-md pt-2">
        <PreviewSlip preview={event.preview}>
          {(waiting || valid) && !outdated && <p className="mb-3 font-semibold">{event.question}</p>}
          {buttons}
        </PreviewSlip>
      </div>
    );
  }
  return (
    <div className="max-w-md space-y-3 rounded-xl border-2 border-dashed border-orange bg-card p-4">
      <p className="font-semibold">{event.question}</p>
      {buttons}
    </div>
  );
}

function labelOf({ action, preview }: EventOf<"approval">): string {
  if (action === "cancel_order") return "Yes, cancel the order";
  if (!preview) return "Yes, do it";
  if (preview.step === 2) return `Yes, really order for ${rupees(preview.total)}`;
  return preview.steps === 2 ? "Confirm, 1 of 2" : `Place order for ${rupees(preview.total)}`;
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

function Outdated({ reason, preview, cart }: { reason: string; preview: boolean; cart: Cart | null }) {
  const checkout = useCheckout();
  return (
    <div className="space-y-3">
      <p role="status" className="rounded-md bg-sand px-3 py-2 text-sm font-medium">
        {reason} Nothing was ordered or changed by it.
      </p>
      {preview && (cart?.items.length ?? 0) > 0 && (
        <Button variant="quiet" size="small" onClick={checkout}>Show the current order</Button>
      )}
    </div>
  );
}
