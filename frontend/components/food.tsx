import clsx from "clsx";
import { Clock, Flame, Star } from "lucide-react";

import type { CartItem } from "@/lib/api";
import { allergenText, SPICE } from "@/lib/format";

const MARKS = {
  veg: { color: "border-leaf text-leaf", label: "Vegetarian" },
  egg: { color: "border-[#b7791f] text-[#b7791f]", label: "Contains egg" },
  nonveg: { color: "border-[#8a2c0d] text-[#8a2c0d]", label: "Non-vegetarian" },
};

/** The mark that every food package in India carries. */
export function VegMark({ type, className }: { type: CartItem["veg_type"]; className?: string }) {
  const { color, label } = MARKS[type];
  return (
    <span
      role="img" aria-label={label} title={label}
      className={clsx("inline-grid size-4 shrink-0 place-items-center rounded-[3px] border-2 bg-white", color, className)}
    >
      {type === "nonveg"
        ? <span className="border-x-4 border-b-[7px] border-x-transparent border-b-current" />
        : <span className="size-1.5 rounded-full bg-current" />}
    </span>
  );
}

export function Spice({ level }: { level: number }) {
  const label = SPICE[level] ?? `Spice ${level}`;
  return (
    <span className="inline-flex items-center gap-1" title={`Spice level ${level} of 5`}>
      <span className="flex" aria-hidden>
        {[1, 2, 3, 4, 5].map((step) => (
          <Flame
            key={step}
            className={clsx("-mr-0.5 size-3.5", step <= level ? "fill-orange text-deep" : "text-line")}
          />
        ))}
      </span>
      <span>{label}<span className="sr-only">, spice level {level} of 5</span></span>
    </span>
  );
}

/** Dishes and restaurants are rated separately, so a rating always says whose it is. */
export function Rating({ of, value }: { of: "Dish" | "Restaurant"; value: number }) {
  return (
    <span className="inline-flex items-center gap-1 whitespace-nowrap">
      <Star className="size-3.5 fill-[#e0a100] text-[#a87700]" aria-hidden />
      <span><span className="text-muted">{of}</span> <b className="figures font-semibold">{value.toFixed(1)}</b></span>
    </span>
  );
}

export function Eta({ minutes }: { minutes: number }) {
  return (
    <span className="inline-flex items-center gap-1 whitespace-nowrap">
      <Clock className="size-3.5 text-muted" aria-hidden />
      <span className="figures">{minutes} min</span>
    </span>
  );
}

export function Allergens({ allergens, className }: { allergens: string[]; className?: string }) {
  return (
    <span className={clsx(allergens.length ? "font-medium text-ink" : "text-muted", className)}>
      {allergenText(allergens)}
    </span>
  );
}
