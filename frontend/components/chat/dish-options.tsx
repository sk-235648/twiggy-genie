"use client";

import clsx from "clsx";
import { Check, Plus } from "lucide-react";

import { Allergens, Eta, Rating, Spice, VegMark } from "@/components/food";
import { Button } from "@/components/ui/button";
import type { EventOf, Option } from "@/lib/api";
import { useCart } from "@/lib/cart";
import { useConversation } from "@/lib/conversation";
import { rupees } from "@/lib/format";

/** The number stands on a tile that gets hotter with the dish. */
const HEAT = [
  "bg-sand", "bg-[#fbe6c8]", "bg-[#fbd3a0]", "bg-[#f9b06c]", "bg-orange", "bg-[#c93f12] text-white",
];

/**
 * Food cards with everything that the catalogue knows. It has no photographs, so none are shown.
 *
 * "Option 2" always means the latest cards. Older ones lose their button, so a click on them can
 * never add a different dish.
 */
export function DishOptions({ event, current }: { event: EventOf<"options">; current: boolean }) {
  return (
    <div>
      {!current && <p className="mb-2 text-sm font-medium text-muted">Earlier suggestions. The newest ones are further down.</p>}
      <ol className="grid gap-3 sm:grid-cols-2" aria-label={current ? "Suggestions" : "Earlier suggestions"}>
        {event.options.map((option, index) => (
          <li key={option.dish_id} className="animate-rise" style={{ animationDelay: `${index * 45}ms` }}>
            <DishCard option={option} current={current} />
          </li>
        ))}
      </ol>
    </div>
  );
}

function DishCard({ option, current }: { option: Option; current: boolean }) {
  const { say, status } = useConversation();
  const { cart } = useCart();
  const inCart = cart?.items.find((item) => item.dish_id === option.dish_id)?.quantity;
  return (
    <article
      aria-label={`Option ${option.number}: ${option.name}`}
      className={clsx(
        "flex h-full overflow-hidden rounded-xl border bg-card transition",
        current ? "border-line shadow-slip hover:border-ink/30" : "border-line/70 shadow-none",
        inCart && current && "border-leaf",
      )}
    >
      <div
        className={clsx(
          "grid w-10 shrink-0 place-items-center font-display text-2xl font-extrabold",
          current ? (HEAT[option.spice_level] ?? "bg-sand") : "bg-sand text-muted",
        )}
      >
        <span><span className="sr-only">Option </span>{option.number}</span>
      </div>
      <div className="flex min-w-0 flex-1 flex-col gap-1 p-3">
        <div className="flex items-start justify-between gap-2">
          <h2 className="flex items-start gap-1.5 font-display font-bold leading-snug">
            <VegMark type={option.veg_type} className="mt-0.5" /> {option.name}
          </h2>
          <p className="figures font-display text-lg font-extrabold leading-tight">{rupees(option.price)}</p>
        </div>
        <p className="truncate text-sm text-muted">{option.restaurant}</p>
        <div className="flex flex-wrap items-center gap-x-3 gap-y-0.5 text-sm">
          <Spice level={option.spice_level} />
          {option.eta_minutes !== null && <Eta minutes={option.eta_minutes} />}
        </div>
        <div className="flex flex-wrap gap-x-3 text-sm">
          <Rating of="Dish" value={option.dish_rating} />
          <Rating of="Restaurant" value={option.restaurant_rating} />
        </div>
        <div className="mt-auto flex items-end justify-between gap-2 pt-1">
          <p className="pb-1 text-sm leading-tight">
            <Allergens allergens={option.allergens} />
            {option.jain_friendly && <span className="block font-medium text-leaf">Jain-friendly</span>}
          </p>
          {current && (inCart
            ? (
              <p className="flex min-h-9 shrink-0 items-center gap-1 whitespace-nowrap text-sm font-bold text-leaf">
                <Check className="size-4" strokeWidth={3} aria-hidden /> {inCart} in cart
              </p>
            )
            : (
              <Button
                variant="quiet" size="small" disabled={status !== "ready"} className="shrink-0 px-3"
                aria-label={`Add option ${option.number}, ${option.name}`}
                // Through Genie, so that limits from the chat apply. The name excludes any mix-up.
                onClick={() => say(`Add option ${option.number}, ${option.name}`)}
              >
                <Plus className="size-4" strokeWidth={3} aria-hidden /> Add
              </Button>
            ))}
        </div>
      </div>
    </article>
  );
}
