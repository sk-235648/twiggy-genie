"use client";

import clsx from "clsx";
import { CircleAlert, Minus, Plus, SlidersHorizontal, Trash2 } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { Allergens, Eta, VegMark } from "@/components/food";
import { ConditionsDialog } from "@/components/order/conditions-dialog";
import { OrderCard } from "@/components/order/order-card";
import { Slip, Total } from "@/components/order/slip";
import { Button } from "@/components/ui/button";
import { Alert } from "@/components/ui/field";
import { api, type Cart, type CartItem, messageOf } from "@/lib/api";
import { usePreviewInChat } from "@/lib/approval";
import { useCart } from "@/lib/cart";
import { useCheckout } from "@/lib/checkout";
import { restrictionTexts, rupees, STAGE } from "@/lib/format";
import { useOrders } from "@/lib/orders";

/** The cart, always as the server last described it. Genie and these buttons change the same one. */
export function CartPanel() {
  const { cart, problem, wanted, refresh } = useCart();
  const { orders } = useOrders();
  const current = orders?.find((order) => order.next_update_at !== null);

  if (!cart) {
    return problem
      ? <Alert>{problem} <button className="underline" onClick={() => void refresh()}>Try again</button></Alert>
      : <CartSkeleton />;
  }
  const waiting = wanted.size > 0;
  return (
    <div className="space-y-6">
      {cart.items.length > 0
        ? <Filled cart={cart} waiting={waiting} problem={problem} />
        : <Empty cart={cart} problem={problem} compact={current !== undefined} />}
      {current && (
        <section aria-label="Current order">
          <h2 className="mb-3 text-lg font-extrabold tracking-tight">{STAGE[current.status]}</h2>
          <OrderCard order={current} compact />
        </section>
      )}
    </div>
  );
}

function CartSkeleton() {
  return (
    <div aria-busy role="status" className="space-y-3">
      <span className="sr-only">Loading your cart</span>
      {["h-6 w-1/2", "h-16", "h-16", "h-11"].map((size, index) => (
        <div key={index} className={clsx("animate-pulse rounded-lg bg-line/60", size)} />
      ))}
    </div>
  );
}

function Empty({ cart, problem, compact }: { cart: Cart; problem: string | null; compact: boolean }) {
  return (
    <section aria-label="Cart">
      <Slip>
        <div className={clsx("flex flex-col items-center text-center", compact ? "py-3" : "py-9")}>
          {!compact && <Plate />}
          <p className="font-display text-lg font-bold">Your plate is empty</p>
          <p className="text-sm text-muted">Ask Genie for something, or add one of its suggestions.</p>
        </div>
        <Conditions cart={cart} />
      </Slip>
      {problem && <Alert className="mt-3">{problem}</Alert>}
    </section>
  );
}

function Plate() {
  return (
    <svg viewBox="0 0 120 64" className="mb-3 w-32" fill="none" aria-hidden>
      <ellipse cx="60" cy="42" rx="46" ry="15" fill="var(--color-sand)" stroke="var(--color-ink)" strokeWidth="2.500" />
      <ellipse cx="60" cy="40" rx="29" ry="8" fill="var(--color-card)" stroke="var(--color-line)" strokeWidth="2" />
      {[44, 60, 76].map((x, index) => (
        <path
          key={x} d={`M${x} 26c-4-5 4-7 0-13`} stroke="var(--color-orange)" strokeWidth="2.500"
          strokeLinecap="round" className="origin-center animate-steam"
          style={{ animationDelay: `${index * 0.3}s` }}
        />
      ))}
    </svg>
  );
}

function Filled({ cart, waiting, problem }: { cart: Cart; waiting: boolean; problem: string | null }) {
  const { open, review } = useCheckout();
  const preview = usePreviewInChat();
  const { change } = useCart();
  const [clearing, setClearing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // An address can be added in the checkout itself.
  const missingAddress = cart.problems.some((found) => found.code === "address_missing");
  const blocking = cart.problems.filter((found) => found.code !== "address_missing" && !found.dish_id);
  const canOpen = cart.can_checkout || (missingAddress && cart.problems.length === 1);

  return (
    <section aria-label="Cart" aria-busy={waiting}>
      <Slip>
        <div className="flex items-start justify-between gap-3">
          <div>
            <h2 className="text-lg font-bold leading-tight">{cart.restaurant?.name}</h2>
            {cart.eta_minutes !== null && <p className="text-sm text-muted"><Eta minutes={cart.eta_minutes} /></p>}
          </div>
          <button
            type="button" disabled={clearing}
            className="-mr-2 -mt-1.5 min-h-11 rounded-lg px-2 text-sm font-semibold text-muted hover:text-danger"
            onClick={() => {
              setClearing(true);
              change(api.clearCart).then(() => setError(null), (reason) => setError(messageOf(reason)))
                .finally(() => setClearing(false));
            }}
          >
            Clear
          </button>
        </div>
        <ul className="tear mt-3 divide-y divide-line">
          {cart.items.map((item) => (
            <Line key={item.dish_id} item={item} problem={cart.problems.find((found) => found.dish_id === item.dish_id)?.message} />
          ))}
        </ul>
        <Total amount={cart.total} className={clsx("tear pt-3 transition-opacity", waiting && "opacity-50")} />
        {cart.over_usual_budget && cart.usual_budget !== null && (
          <p className="mt-1 rounded-md bg-orange-soft px-2.5 py-1.5 text-sm font-medium">
            Above your usual budget of {rupees(cart.usual_budget)}
          </p>
        )}
        <Conditions cart={cart} />
        {[...blocking.map((found) => found.message), problem, error].filter(Boolean).map((text) => (
          <Alert key={text} className="mt-3">{text}</Alert>
        ))}
        {/* Only one place asks for the yes. If Genie has asked already, this leads there. */}
        {preview
          ? (
            <Button variant="quiet" className="my-4 w-full text-lg" disabled={waiting || preview === "busy"} onClick={review}>
              Review order
            </Button>
          )
          : (
            <Button className="my-4 w-full text-lg" disabled={!canOpen || waiting} onClick={open}>
              {missingAddress ? "Add address and check out" : "Check out"}
            </Button>
          )}
      </Slip>
    </section>
  );
}

function Line({ item, problem }: { item: CartItem; problem?: string }) {
  const { wanted, setQuantity } = useCart();
  const quantity = wanted.get(item.dish_id) ?? item.quantity;
  const step = "grid size-11 place-items-center rounded-md text-deep transition hover:bg-orange-soft disabled:text-line sm:size-9";
  return (
    <li className="animate-fade py-3">
      <div className="flex items-start gap-2">
        <VegMark type={item.veg_type} className="mt-1" />
        <div className="min-w-0 flex-1">
          <p className={clsx("font-semibold leading-snug", quantity === 0 && "text-muted line-through")}>{item.name}</p>
          <Allergens allergens={item.allergens} className="text-sm" />
        </div>
        <p className="figures font-semibold">{rupees(item.unit_price * quantity)}</p>
      </div>
      <div className="mt-1.5 flex items-center justify-between">
        <div className="flex items-center rounded-lg border border-line bg-white" role="group" aria-label={`Quantity of ${item.name}`}>
          <button
            type="button" className={step} aria-label="One less" disabled={quantity <= 0}
            onClick={() => setQuantity(item.dish_id, quantity - 1)}
          >
            <Minus className="size-4" strokeWidth={3} aria-hidden />
          </button>
          <output className="figures min-w-7 text-center font-bold">{quantity}</output>
          <button
            type="button" className={step} aria-label="One more"
            onClick={() => setQuantity(item.dish_id, quantity + 1)}
          >
            <Plus className="size-4" strokeWidth={3} aria-hidden />
          </button>
        </div>
        <button
          type="button" aria-label={`Remove ${item.name}`} title="Remove" disabled={quantity === 0}
          className="grid size-11 place-items-center rounded-md text-muted transition hover:bg-danger-soft hover:text-danger disabled:opacity-40 sm:size-9"
          onClick={() => setQuantity(item.dish_id, 0)}
        >
          <Trash2 className="size-4" aria-hidden />
        </button>
      </div>
      {problem && (
        <p className="mt-1.5 flex gap-1.5 text-sm font-medium text-danger">
          <CircleAlert className="mt-0.5 size-4 shrink-0" aria-hidden /> {problem}
        </p>
      )}
    </li>
  );
}

/** What was said for this order only, on top of the profile. */
function Conditions({ cart }: { cart: Cart }) {
  const [open, setOpen] = useState(false);
  const texts = restrictionTexts(cart.restrictions);
  if (!texts.length && !cart.items.length) return null;
  return (
    <div className="tear mt-3 pt-2">
      <div className="flex items-center justify-between gap-2">
        <h3 className="text-sm font-semibold">For this order</h3>
        <button
          type="button" onClick={() => setOpen(true)}
          className="-mr-2 inline-flex min-h-11 items-center gap-1 rounded-lg px-2 text-sm font-semibold text-deep hover:bg-orange-soft sm:min-h-8"
        >
          <SlidersHorizontal className="size-3.5" aria-hidden /> Change
        </button>
      </div>
      {texts.length > 0
        ? (
          <ul className="flex flex-wrap gap-1.5">
            {texts.map((text) => <li key={text} className="rounded-full bg-sand px-2.5 py-0.5 text-sm font-medium">{text}</li>)}
          </ul>
        )
        : <p className="text-sm text-muted">No extra limits. Your <Link href="/profile" className="underline">profile</Link> always applies.</p>}
      {open && <ConditionsDialog cart={cart} onClose={() => setOpen(false)} />}
    </div>
  );
}
