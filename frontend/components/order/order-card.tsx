"use client";

import clsx from "clsx";
import { Bike, Check, ChefHat, House, ReceiptText, Store } from "lucide-react";
import { useState } from "react";

import { Lines, Slip, Total } from "@/components/order/slip";
import { Button } from "@/components/ui/button";
import { Alert } from "@/components/ui/field";
import { messageOf, type Order } from "@/lib/api";
import { clock, count, day, rupees, STATUS } from "@/lib/format";
import { useOrders } from "@/lib/orders";

const STEPS = [
  { status: "PLACED", icon: ReceiptText },
  { status: "ACCEPTED", icon: Store },
  { status: "PREPARING", icon: ChefHat },
  { status: "OUT_FOR_DELIVERY", icon: Bike },
  { status: "DELIVERED", icon: House },
] as const;

const STAMP = { DELIVERED: "good", CANCELLED: "bad" } as const;

/** One order with its live status. Shows the newest version, whoever received it. */
export function OrderCard({ order: given, compact = false }: { order: Order; compact?: boolean }) {
  const { orders } = useOrders();
  const order = orders?.find(({ order_id }) => order_id === given.order_id) ?? given;
  const tone = order.status in STAMP ? STAMP[order.status as keyof typeof STAMP] : "warm";
  return (
    <Slip stamp={{ text: STATUS[order.status], tone }}>
      <p className="pr-24 font-display text-lg font-bold leading-tight">{order.restaurant.name}</p>
      <p className="mb-3 text-sm text-muted">
        {day(order.placed_at)}, {clock(order.placed_at)} · {order.order_id}
      </p>
      {order.status !== "CANCELLED" && <Progress order={order} />}
      {compact
        ? <p className="figures text-sm">{count(order.items.reduce((sum, item) => sum + item.quantity, 0), "portion")} · <b>{rupees(order.total)}</b></p>
        : <><Lines items={order.items} /><Total amount={order.total} className="tear mt-3 pt-2.5" /></>}
      <div className="space-y-2 pb-4 pt-2">
        {order.next_update_at && (
          <p className="text-sm text-muted">
            Realistic estimate: {order.eta_minutes} minutes. The status here is a quick simulation.
          </p>
        )}
        {order.can_cancel && <Cancel order={order} />}
      </div>
    </Slip>
  );
}

function Progress({ order }: { order: Order }) {
  const reached = new Map(order.history.map(({ status, at }) => [status, at]));
  const now = order.history.at(-1)?.status;
  return (
    // Wider than the text around it, so that all five names fit next to each other on small phones.
    <ol className="-mx-4 mb-4 mt-1 grid grid-cols-5" aria-label="Order status">
      {STEPS.map(({ status, icon: Icon }, index) => {
        const at = reached.get(status);
        const current = status === now && order.next_update_at !== null;
        return (
          <li key={status} aria-current={current ? "step" : undefined} className="relative flex flex-col items-center gap-1 text-center">
            {index > 0 && (
              <span
                aria-hidden
                className={clsx("absolute right-1/2 top-4 h-0.5 w-full transition-colors duration-500", at ? "bg-leaf" : "bg-line")}
              />
            )}
            <span
              className={clsx(
                "relative z-10 grid size-8 place-items-center rounded-full border-2 transition-colors duration-500",
                current ? "border-ink bg-orange text-ink" : at ? "border-leaf bg-leaf text-white" : "border-line bg-card text-muted",
              )}
            >
              {at && !current ? <Check className="size-4" strokeWidth={3} aria-hidden /> : <Icon className="size-4" aria-hidden />}
            </span>
            <span className={clsx("text-[0.6875rem] leading-tight min-[360px]:text-xs", current ? "font-bold" : at ? "font-medium" : "text-muted")}>
              {STATUS[status]}
              {!at && <span className="sr-only"> (not yet)</span>}
            </span>
          </li>
        );
      })}
    </ol>
  );
}

/** Two clicks, because it cannot be undone. */
function Cancel({ order }: { order: Order }) {
  const { cancel, refresh } = useOrders();
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  if (!asking) {
    return (
      <Button variant="quiet" size="small" onClick={() => setAsking(true)}>Cancel order</Button>
    );
  }
  return (
    <div className="animate-fade space-y-2">
      <p className="text-sm font-semibold">Cancel this order? That works only until the kitchen starts.</p>
      <div className="flex flex-wrap gap-2">
        <Button
          variant="danger" size="small" busy={busy}
          onClick={() => {
            setBusy(true);
            cancel(order.order_id).catch((error) => {
              setProblem(messageOf(error));
              setBusy(false);
              void refresh();
            });
          }}
        >
          Yes, cancel it
        </Button>
        <Button variant="quiet" size="small" disabled={busy} onClick={() => setAsking(false)}>Keep it</Button>
      </div>
      {problem && <Alert>{problem}</Alert>}
    </div>
  );
}
