"use client";

import { useState } from "react";

import { AllergenChip } from "@/components/profile-fields";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Alert, Field } from "@/components/ui/field";
import { api, type Cart, messageOf } from "@/lib/api";
import { useCart } from "@/lib/cart";
import { ALLERGENS } from "@/lib/format";
import { useSession } from "@/lib/session";

/** Change or lift the limits of this order. Here the user does it deliberately, so no AI is asked. */
export function ConditionsDialog({ cart, onClose }: { cart: Cart; onClose: () => void }) {
  const { change } = useCart();
  const { profile } = useSession();
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const { max_total, vegetarian_only, jain_only, exclude_allergens } = cart.restrictions;
  const choices = [...new Set([...Object.keys(ALLERGENS), ...exclude_allergens])]
    .filter((allergen) => !profile.allergens.includes(allergen));

  async function save(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const limit = String(data.get("max_total") ?? "").trim();
    setBusy(true);
    try {
      await change(() => api.setRestrictions({
        max_total: limit === "" ? null : Number(limit),
        vegetarian_only: data.has("vegetarian_only"),
        jain_only: data.has("jain_only"),
        exclude_allergens: data.getAll("exclude_allergens").map(String),
      }));
      onClose();
    } catch (error) {
      setProblem(messageOf(error));
      setBusy(false);
    }
  }

  const check = "flex min-h-11 items-center gap-3 font-medium";
  return (
    <Dialog
      open onOpenChange={(open) => { if (!open) onClose(); }} title="For this order only"
      description="These limits come on top of your profile and end with this order."
    >
      <form onSubmit={save} className="space-y-4">
        <Field label="Limit for the whole order" hint="Leave it empty for no limit.">
          {(props) => (
            <div className="relative">
              <span className="pointer-events-none absolute left-3.5 top-2.5 text-muted" aria-hidden>₹</span>
              <input
                {...props} name="max_total" type="number" inputMode="numeric" min={0} step={1}
                className={`${props.className} pl-7`} defaultValue={max_total ?? undefined}
              />
            </div>
          )}
        </Field>
        <div>
          <label className={check}>
            <input type="checkbox" name="vegetarian_only" defaultChecked={vegetarian_only} className="size-5 accent-deep" />
            Vegetarian only
          </label>
          <label className={check}>
            <input type="checkbox" name="jain_only" defaultChecked={jain_only} className="size-5 accent-deep" />
            Jain only
          </label>
        </div>
        <fieldset>
          <legend className="mb-1.5 text-sm font-semibold">Also leave out</legend>
          <div className="flex flex-wrap gap-2">
            {choices.map((allergen) => (
              <AllergenChip
                key={allergen} name="exclude_allergens" value={allergen}
                defaultChecked={exclude_allergens.includes(allergen)}
              />
            ))}
          </div>
        </fieldset>
        {problem && <Alert>{problem}</Alert>}
        <Button type="submit" busy={busy} className="w-full">Save</Button>
      </form>
    </Dialog>
  );
}
