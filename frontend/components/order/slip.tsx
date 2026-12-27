import clsx from "clsx";
import { MapPin } from "lucide-react";

import { VegMark } from "@/components/food";
import type { CartItem, Order, ShownPreview } from "@/lib/api";
import { restrictionTexts, rupees } from "@/lib/format";

/** The piece of paper that a cart, a preview and an order are printed on. */
export function Slip({ stamp, className, children }: {
  stamp?: { text: string; tone: "good" | "bad" | "warm" };
  className?: string;
  children: React.ReactNode;
}) {
  return (
    <div className={clsx("slip relative", className)}>
      <div className="slip-paper px-5 pt-4">{children}</div>
      {stamp && (
        <span
          key={stamp.text}
          className={clsx(
            "absolute -top-2.5 right-3 rotate-[5deg] animate-stamp rounded border-[3px] bg-card px-2 py-0.5",
            "font-display text-sm font-extrabold uppercase tracking-wide",
            stamp.tone === "good" && "border-leaf text-leaf",
            stamp.tone === "bad" && "border-danger text-danger",
            stamp.tone === "warm" && "border-deep text-deep",
          )}
        >
          {stamp.text}
        </span>
      )}
    </div>
  );
}

export function Lines({ items }: { items: (CartItem | Order["items"][number])[] }) {
  return (
    <ul className="space-y-1.5">
      {items.map((item) => (
        <li key={item.dish_id} className="flex items-baseline gap-2">
          <span className="figures min-w-7 shrink-0 whitespace-nowrap font-semibold">{item.quantity} ×</span>
          {"veg_type" in item && <VegMark type={item.veg_type} className="mt-[0.2em] self-start" />}
          <span className="min-w-0 flex-1">{item.name}</span>
          <span className="figures font-semibold">{rupees(item.line_total)}</span>
        </li>
      ))}
    </ul>
  );
}

export function Total({ amount, className }: { amount: number; className?: string }) {
  return (
    <p className={clsx("flex items-baseline justify-between", className)}>
      <span className="font-semibold">Total</span>
      <span className="figures font-display text-2xl font-extrabold tracking-tight">{rupees(amount)}</span>
    </p>
  );
}

/** Everything the user agrees to: the same in the chat and in the checkout. */
export function PreviewSlip({ preview, children }: { preview: ShownPreview; children: React.ReactNode }) {
  const conditions = restrictionTexts(preview.restrictions);
  return (
    <Slip
      stamp={preview.steps === 2 ? { text: `Confirmation ${preview.step} of 2`, tone: "warm" } : undefined}
    >
      <p className="font-display text-lg font-bold">{preview.restaurant.name}</p>
      <p className="mb-3 text-sm text-muted">Arrives in about {preview.eta_minutes} minutes</p>
      <Lines items={preview.items} />
      <Total amount={preview.total} className="tear mt-3 pt-2.5" />
      <p className="mt-1.5 flex items-start gap-1.5 text-sm text-muted">
        <MapPin className="mt-0.5 size-4 shrink-0" aria-hidden />
        <span className="min-w-0 break-words">
          {[preview.delivery.address, preview.delivery.city].filter(Boolean).join(", ")}
        </span>
      </p>
      {conditions.length > 0 && (
        <p className="mt-1 text-sm text-muted">Checked for this order: {conditions.join(" · ")}</p>
      )}
      <div className="py-4">{children}</div>
    </Slip>
  );
}
