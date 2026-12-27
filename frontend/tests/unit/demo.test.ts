import { afterEach, expect, test, vi } from "vitest";

import { DEMO_PROFILES, newDemoAccount } from "@/lib/demo";

afterEach(() => vi.restoreAllMocks());

test("every demo account has its own address and a strong password from the browser's secure source", () => {
  const secure = vi.spyOn(crypto, "getRandomValues");
  vi.spyOn(Math, "random").mockImplementation(() => { throw new Error("not secure"); });
  const accounts = Array.from({ length: 200 }, () => newDemoAccount(DEMO_PROFILES[0]!));
  expect(secure).toHaveBeenCalledTimes(400);
  expect(new Set(accounts.map(({ email }) => email)).size).toBe(200);
  expect(new Set(accounts.map(({ password }) => password)).size).toBe(200);
  for (const { email, password } of accounts) {
    expect(email).toMatch(/^demo-[0-9a-f]{16}@example\.com$/); // reserved, so it belongs to nobody
    expect(password).toMatch(/^[0-9a-f]{48}$/); // 192 bits
    expect(email).not.toContain(password.slice(0, 16));
  }
});

test("the label of a demo says what its profile contains", () => {
  const [veg, nonveg] = DEMO_PROFILES.map((demo) => newDemoAccount(demo));
  expect(DEMO_PROFILES.map(({ label, details }) => `${label} · ${details}`)).toEqual([
    "Vegetarian · Peanut allergy · Bengaluru · ₹400", "Non-vegetarian · Shellfish allergy · Mumbai · ₹800",
  ]);
  expect(veg).toMatchObject({ diet: "veg", allergens: ["peanut"], city: "Bengaluru", budget: 400 });
  expect(nonveg).toMatchObject({ diet: "nonveg", allergens: ["shellfish"], city: "Mumbai", budget: 800 });
});
