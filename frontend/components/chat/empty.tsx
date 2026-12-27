"use client";

import { ArrowRight, ArrowUpRight, ChevronDown } from "lucide-react";
import { useState } from "react";

import { Lamp } from "@/components/logo";
import { Button } from "@/components/ui/button";
import type { Diet } from "@/lib/api";
import { useConversation } from "@/lib/conversation";
import { useSession } from "@/lib/session";

const MEAT_AND_FISH: Diet[] = ["nonveg"];
const FOOD: { text: string; diets?: Diet[] }[] = [
  { text: "something spicy" },
  { text: "something mild" },
  { text: "South Indian food" },
  { text: "North Indian food" },
  { text: "Chinese food" },
  { text: "street food" },
  { text: "something healthy" },
  { text: "seafood", diets: MEAT_AND_FISH },
  { text: "a dessert" },
];
const PRICES = ["₹150", "₹200", "₹300", "₹500", "₹1,000"];
const MINUTES = ["20 minutes", "30 minutes", "45 minutes"];

function timeOfDay(hour: number): { greeting: string; meal: string } {
  if (hour >= 4 && hour < 11) return { greeting: "Good morning", meal: "breakfast" };
  if (hour >= 11 && hour < 16) return { greeting: "Good afternoon", meal: "lunch" };
  if (hour >= 16 && hour < 18) return { greeting: "Good afternoon", meal: "an evening snack" };
  return { greeting: "Good evening", meal: "dinner" };
}

/** The first thing a user sees: a sentence to complete, or an example to send. */
export function Empty() {
  const { profile } = useSession();
  const { say, status } = useConversation();
  const [{ greeting, meal }] = useState(() => timeOfDay(new Date().getHours()));
  const foods = FOOD.filter(({ diets }) => !diets || diets.includes(profile.diet));
  const [food, setFood] = useState("something spicy");
  const [price, setPrice] = useState("₹300");
  const [minutes, setMinutes] = useState("30 minutes");
  const disabled = status !== "ready";

  const examples = [
    "Order something spicy under ₹300 that arrives in 30 minutes, no peanuts, I’m vegetarian.",
    `Something nice for ${meal}`,
    "What can you find with paneer?",
  ];
  return (
    <section className="my-auto animate-rise py-4">
      <Lamp className="size-20 sm:size-24" />
      <p className="mt-3 text-lg text-muted">{greeting}. Genie is reading the menus in {profile.city}.</p>
      <form
        className="mt-3"
        onSubmit={(event) => {
          event.preventDefault();
          say(`I’d like ${food} under ${price} that arrives within ${minutes}.`);
        }}
      >
        {/* A sentence to fill in, so nobody has to think of the right words. */}
        <p className="font-display text-[1.75rem] font-extrabold leading-[1.45] tracking-tight sm:text-4xl sm:leading-[1.4]">
          I’d like <Word label="What" value={food} onChange={setFood} choices={foods.map(({ text }) => text)} />{" "}
          under <Word label="Highest price" value={price} onChange={setPrice} choices={PRICES} />{" "}
          within <Word label="Time" value={minutes} onChange={setMinutes} choices={MINUTES} />.
        </p>
        <Button type="submit" disabled={disabled} className="mt-5 text-lg">
          Ask Genie <ArrowRight className="size-5" aria-hidden />
        </Button>
      </form>

      <h2 className="mt-9 text-sm font-semibold text-muted">Or say it your way</h2>
      <ul className="mt-1 divide-y divide-line border-y border-line">
        {examples.map((text) => (
          <li key={text}>
            <button
              type="button" disabled={disabled} onClick={() => say(text)}
              className="group flex min-h-12 w-full items-center justify-between gap-4 py-2.5 text-left font-medium transition hover:text-deep disabled:opacity-60"
            >
              {text}
              <ArrowUpRight className="size-5 shrink-0 text-muted transition group-hover:-translate-y-0.5 group-hover:translate-x-0.5 group-hover:text-deep" aria-hidden />
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}

/** A word of the sentence that can be exchanged. A native list works well on every phone. */
function Word({ label, value, choices, onChange }: {
  label: string; value: string; choices: string[]; onChange: (value: string) => void;
}) {
  return (
    <span className="relative inline-flex items-center whitespace-nowrap border-b-4 border-orange text-deep transition focus-within:bg-orange-soft hover:bg-orange-soft">
      <span aria-hidden>{value}</span>
      <ChevronDown className="ml-0.5 size-6" strokeWidth={3} aria-hidden />
      <select
        aria-label={label} value={value} onChange={(event) => onChange(event.target.value)}
        className="absolute inset-0 w-full cursor-pointer appearance-none font-sans text-base opacity-0"
      >
        {choices.map((choice) => <option key={choice}>{choice}</option>)}
      </select>
    </span>
  );
}
