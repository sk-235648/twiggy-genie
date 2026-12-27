"use client";

import { Check } from "lucide-react";

import { VegMark } from "@/components/food";
import { Field } from "@/components/ui/field";
import type { Diet, Profile, SignupRequest } from "@/lib/api";
import { allergenName, ALLERGENS, CITIES, DIETS } from "@/lib/format";

/** The food profile, for signup and for later changes. */
export function ProfileFields({ profile, errors }: {
  profile?: Profile;
  errors: Record<string, string>;
}) {
  const cities = !profile || CITIES.includes(profile.city) ? CITIES : [profile.city, ...CITIES];
  // An allergen that the catalogue does not know must stay visible, never disappear silently.
  const allergens = [
    ...Object.keys(ALLERGENS),
    ...(profile?.allergens ?? []).filter((allergen) => !(allergen in ALLERGENS)),
  ];
  return (
    <>
      <fieldset>
        <legend className="mb-1.5 text-sm font-semibold">What do you eat?</legend>
        <div className="grid grid-cols-2 gap-2">
          {(Object.keys(DIETS) as Diet[]).map((diet) => (
            <label
              key={diet}
              className="group flex cursor-pointer items-start gap-2.5 rounded-lg border border-line bg-white p-3 transition hover:border-ink/30 has-checked:border-deep has-checked:bg-orange-soft has-focus-visible:outline-3 has-focus-visible:outline-offset-2 has-focus-visible:outline-deep"
            >
              <input
                type="radio" name="diet" value={diet} required className="sr-only"
                defaultChecked={(profile?.diet ?? "veg") === diet}
              />
              <VegMark
                type={diet === "nonveg" ? "nonveg" : diet === "eggetarian" ? "egg" : "veg"} className="mt-1"
              />
              <span>
                <span className="block font-semibold">{DIETS[diet].label}</span>
                <span className="block text-sm leading-snug text-muted">{DIETS[diet].hint}</span>
              </span>
            </label>
          ))}
        </div>
      </fieldset>

      <fieldset aria-describedby="allergens-hint">
        <legend className="mb-1.5 text-sm font-semibold">Any allergies?</legend>
        <div className="flex flex-wrap gap-2">
          {allergens.map((allergen) => (
            <AllergenChip
              key={allergen} name="allergens" value={allergen}
              defaultChecked={profile?.allergens.includes(allergen)}
            />
          ))}
        </div>
        <p id="allergens-hint" className="mt-1.5 text-sm text-muted">
          Dishes that list these are never offered or added.
        </p>
        {errors.allergens && <p className="text-sm font-medium text-danger">{errors.allergens}</p>}
      </fieldset>

      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="City" error={errors.city}>
          {(props) => (
            <select {...props} name="city" required defaultValue={profile?.city ?? "Bengaluru"}>
              {cities.map((city) => <option key={city}>{city}</option>)}
            </select>
          )}
        </Field>
        <Field label="Usual budget" hint="Per order. Optional." error={errors.budget}>
          {(props) => (
            <div className="relative">
              <span className="pointer-events-none absolute left-3.5 top-2.5 text-muted" aria-hidden>₹</span>
              <input
                {...props} name="budget" type="number" inputMode="numeric" min={0} step={1}
                max={1_000_000} placeholder="500" className={`${props.className} pl-7`}
                defaultValue={profile?.budget ?? undefined}
              />
            </div>
          )}
        </Field>
      </div>

      <Field label="Delivery address" hint="Needed to place an order. You can add it later." error={errors.address}>
        {(props) => (
          <textarea
            {...props} name="address" rows={2} maxLength={500} autoComplete="street-address"
            placeholder="Flat, building, street" className={`${props.className} py-2.5`}
            defaultValue={profile?.address ?? undefined}
          />
        )}
      </Field>
    </>
  );
}

export function AllergenChip({ value, ...props }: { value: string } & React.ComponentProps<"input">) {
  return (
    <label className="group inline-flex min-h-11 cursor-pointer items-center gap-1.5 rounded-full border border-line bg-white px-4 font-medium transition hover:border-ink/30 has-checked:border-ink has-checked:bg-ink has-checked:text-paper has-focus-visible:outline-3 has-focus-visible:outline-offset-2 has-focus-visible:outline-deep sm:min-h-9 sm:text-sm">
      <input type="checkbox" value={value} className="sr-only" {...props} />
      <Check className="-ml-1 hidden size-4 group-has-checked:block" aria-hidden />
      {allergenName(value)}
    </label>
  );
}

/** Read the fields. An empty address or budget is sent as null, which clears it. */
export function readProfile(form: HTMLFormElement): Pick<SignupRequest, "city" | "diet" | "allergens" | "address" | "budget"> {
  const data = new FormData(form);
  const text = (name: string) => String(data.get(name) ?? "").trim();
  return {
    city: text("city"),
    diet: text("diet") as Diet,
    allergens: data.getAll("allergens").map(String),
    address: text("address") || null,
    budget: text("budget") === "" ? null : Number(text("budget")),
  };
}
