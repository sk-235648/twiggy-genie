import type { Allergen, Diet, Order, Restrictions } from "./api";

const rupeeFormat = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 0 });
const timeFormat = new Intl.DateTimeFormat("en-IN", { hour: "numeric", minute: "2-digit" });
const dateFormat = new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "short" });

export const rupees = (amount: number) => `₹${rupeeFormat.format(amount)}`;
export const clock = (iso: string) => timeFormat.format(new Date(iso));
export const day = (iso: string) => dateFormat.format(new Date(iso));
export const duration = (ms: number) =>
  ms < 1000 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(1)} s`;
export const count = (number: number, word: string) => `${number} ${word}${number === 1 ? "" : "s"}`;

export const DIETS: Record<Diet, { label: string; hint: string }> = {
  veg: { label: "Vegetarian", hint: "No egg, no meat" },
  jain: { label: "Jain", hint: "Vegetarian and Jain-friendly" },
  eggetarian: { label: "Eggetarian", hint: "Vegetarian and egg" },
  nonveg: { label: "Everything", hint: "With meat and fish" },
};

export const ALLERGENS: Record<Allergen, string> = {
  dairy: "Dairy",
  egg: "Egg",
  gluten: "Gluten",
  peanut: "Peanut",
  shellfish: "Shellfish",
  soy: "Soy",
  tree_nut: "Tree nuts",
};

/** The cities in the catalogue. Elsewhere there are no restaurants. */
export const CITIES = ["Bengaluru", "Chennai", "Delhi", "Hyderabad", "Mumbai", "Pune"];

export const allergenName = (allergen: string) =>
  ALLERGENS[allergen as Allergen] ?? allergen.replaceAll("_", " ");

const list = (allergens: string[]) =>
  allergens.map((allergen) => allergenName(allergen).toLowerCase()).join(", ");

/**
 * What the catalogue says about allergens. An empty list means only that none is listed, so this
 * never says that a dish is free of something.
 */
export const allergenText = (allergens: string[]) =>
  allergens.length ? `Contains ${list(allergens)}` : "No listed allergens";

export const SPICE = ["Not spicy", "Very mild", "Mild", "Medium", "Hot", "Very hot"];

export const STATUS: Record<Order["status"], string> = {
  PLACED: "Placed",
  ACCEPTED: "Accepted",
  PREPARING: "Preparing",
  OUT_FOR_DELIVERY: "On the way",
  DELIVERED: "Delivered",
  CANCELLED: "Cancelled",
};

/** The heading above an order that is not finished. */
export const STAGE: Record<Order["status"], string> = {
  ...STATUS,
  PLACED: "Order placed",
  ACCEPTED: "Order accepted",
  PREPARING: "Being prepared",
  OUT_FOR_DELIVERY: "On its way to you",
};

export function restrictionTexts(restrictions: Restrictions): string[] {
  return [
    restrictions.max_total !== null ? `Up to ${rupees(restrictions.max_total)}` : "",
    restrictions.jain_only ? "Jain only" : restrictions.vegetarian_only ? "Vegetarian only" : "",
    restrictions.exclude_allergens.length ? `No ${list(restrictions.exclude_allergens)}` : "",
  ].filter(Boolean);
}

export const TOOLS: Record<string, { doing: string; done: string }> = {
  search_restaurants: { doing: "Searching restaurants", done: "Searched restaurants" },
  get_menu: { doing: "Reading the menu", done: "Read the menu" },
  add_to_cart: { doing: "Changing your cart", done: "Changed your cart" },
  view_cart: { doing: "Looking at your cart", done: "Looked at your cart" },
  preview_order: { doing: "Preparing your order", done: "Prepared your order" },
  place_order: { doing: "Placing your order", done: "Sent your confirmation" },
  track_order: { doing: "Checking your order", done: "Checked your order" },
  cancel_order: { doing: "Cancelling your order", done: "Asked to cancel your order" },
};

/** The arguments of a tool call in a few words. The exact ones are in the opened trace. */
export function argumentTexts(args: Record<string, unknown>): string[] {
  const texts: string[] = [];
  const add = (name: string, text: (value: never) => string) => {
    const value = args[name];
    if (value !== undefined && value !== null && value !== false) texts.push(text(value as never));
  };
  add("dish", (value: string) => `“${value}”`);
  add("restaurant", (value: string) => value);
  add("cuisine", (value: string) => value);
  add("jain_only", () => "Jain only");
  if (args.jain_only !== true) add("vegetarian_only", () => "vegetarian");
  add("max_price", (value: number) => `up to ${rupees(value)}`);
  add("max_total", (value: number) => `limit ${rupees(value)}`);
  add("min_spice", (value: number) => `spice ${value} or more`);
  add("max_spice", (value: number) => `spice up to ${value}`);
  add("max_eta_minutes", (value: number) => `within ${value} min`);
  add("min_rating", (value: number) => `restaurant rated ${value}+`);
  add("exclude_allergens", (value: string[]) => (value.length ? `no ${list(value)}` : ""));
  add("quantity", (value: number) => `quantity ${value}`);
  return texts.filter(Boolean);
}
