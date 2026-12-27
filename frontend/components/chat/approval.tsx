"use client";

import { Check } from "lucide-react";
import { useEffect, useRef } from "react";

import { PreviewSlip } from "@/components/order/slip";
import { Button } from "@/components/ui/button";
import type { Cart, EventOf } from "@/lib/api";
import { useApprovalState } from "@/lib/approval";
import { useCart } from "@/lib/cart";
import { useCheckout } from "@/lib/checkout";
import { useConversation } from "@/lib/conversation";
import { rupees } from "@/lib/format";

/**
 * A question that needs an explicit yes.
 *
 * The server decides whether an approval counts. But a button that would only be refused, or that
 * no longer means what it says, is not offered in the first place.
 */
export function Approval({ event, newest }: { event: EventOf<"approval">; newest: boolean }) {
  const { approve, status } = useConversation();
  const { cart } = useCart();
  const { reviewing } = useCheckout();
  const { valid, outdated } = useApprovalState(event);
  const waiting = newest && status === "answering";
  const slip = useRef<HTMLDivElement>(null);

  // "Review order" in the cart leads here. The outline shows where, also after a click.
  const wanted = reviewing && valid && !outdated;
  useEffect(() => {
    if (!wanted || !slip.current) return;
    slip.current.focus({ preventScroll: true });
    slip.current.scrollIntoView({ block: "nearest" });
    const outline = { outline: "3px solid var(--color-deep)", outlineOffset: "6px" };
    slip.current.animate(
      [outline, { ...outline, offset: 0.75 }, { ...outline, outlineColor: "transparent" }], 2000,
    );
  }, [wanted]);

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
      <div ref={slip} tabIndex={-1} role="group" aria-label="Order preview" className="max-w-md scroll-my-6 rounded pt-2">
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

function Outdated({ reason, preview, cart }: { reason: string; preview: boolean; cart: Cart | null }) {
  const { open } = useCheckout();
  return (
    <div className="space-y-3">
      <p role="status" className="rounded-md bg-sand px-3 py-2 text-sm font-medium">
        {reason} Nothing was ordered or changed by it.
      </p>
      {preview && (cart?.items.length ?? 0) > 0 && (
        <Button variant="quiet" size="small" onClick={open}>Show the current order</Button>
      )}
    </div>
  );
}
