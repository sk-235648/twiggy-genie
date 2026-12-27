/** Demo access: a new, ordinary account with a fictional profile. It uses the normal signup. */

import type { SignupRequest } from "./api";

export interface DemoProfile {
  label: string;
  details: string;
  veg: boolean;
  profile: Omit<SignupRequest, "email" | "password">;
}

export const DEMO_PROFILES: DemoProfile[] = [
  {
    label: "Vegetarian", details: "Peanut allergy · Bengaluru · ₹400", veg: true,
    profile: {
      diet: "veg", allergens: ["peanut"], city: "Bengaluru", budget: 400,
      address: "Flat 4, 12 Example Lane, Bengaluru",
    },
  },
  {
    label: "Non-vegetarian", details: "Shellfish allergy · Mumbai · ₹800", veg: false,
    profile: {
      diet: "nonveg", allergens: ["shellfish"], city: "Mumbai", budget: 800,
      address: "7 Placeholder Road, Mumbai",
    },
  },
];

function random(bytes: number): string {
  const values = crypto.getRandomValues(new Uint8Array(bytes));
  return Array.from(values, (value) => value.toString(16).padStart(2, "0")).join("");
}

/**
 * Nobody ever learns this password, so nobody can log in to the account a second time. Use the
 * result only as the body of the signup. Never store or show it.
 */
export function newDemoAccount({ profile }: DemoProfile): SignupRequest {
  return { ...profile, email: `demo-${random(8)}@example.com`, password: random(24) };
}
