import { afterEach, describe, expect, it, vi } from "vitest";

import { api, ApiError, problemOf, whenSessionEnds } from "@/lib/api";
import { allergenText, argumentTexts, restrictionTexts, rupees } from "@/lib/format";

const answer = (status: number, body: unknown, headers?: HeadersInit) =>
  new Response(typeof body === "string" ? body : JSON.stringify(body), { status, headers });

afterEach(() => vi.unstubAllGlobals());

describe("problemOf", () => {
  it("keeps the backend's reason, code and waiting time", async () => {
    const problem = await problemOf(answer(429, { detail: "Too many.", code: "rate_limited", retry_after: 12 }));
    expect(problem).toMatchObject({ status: 429, message: "Too many.", code: "rate_limited", retryAfter: 12 });
    expect(problem.isUncertain).toBe(false);
  });

  it("puts what is invalid next to its field", async () => {
    const problem = await problemOf(answer(422, {
      detail: [{ loc: ["body", "budget"], msg: "must be a number" }, { loc: ["body", "allergens", 0], msg: "too long" }],
    }));
    expect(problem.fields).toEqual({ budget: "must be a number", allergens: "too long" });
  });

  it("understands a proxy's page, and that the message may have arrived anyway", async () => {
    const problem = await problemOf(answer(502, "<html>Bad gateway</html>"));
    expect(problem.message).not.toContain("<");
    expect(problem.isUncertain).toBe(true);
    const refused = await problemOf(answer(503, { detail: "Genie is not available.", code: "chat_unavailable" }));
    expect(refused.isUncertain).toBe(false);
  });
});

describe("requests", () => {
  it("are sent once, also without an answer", async () => {
    const fetch = vi.fn().mockRejectedValue(new TypeError("failed"));
    vi.stubGlobal("fetch", fetch);
    await expect(api.setQuantity("D1", 2)).rejects.toMatchObject({ status: 0, isUncertain: true });
    expect(fetch).toHaveBeenCalledTimes(1);
  });

  it("notice the end of a session, but not a wrong password", async () => {
    const ended = vi.fn();
    whenSessionEnds(ended);
    vi.stubGlobal("fetch", vi.fn(async () => answer(401, { detail: "Incorrect email or password" })));
    await expect(api.login({ email: "a@example.com", password: "x" })).rejects.toBeInstanceOf(ApiError);
    expect(ended).not.toHaveBeenCalled();
    await expect(api.cart()).rejects.toMatchObject({ status: 401 });
    expect(ended).toHaveBeenCalledTimes(1);
  });
});

describe("texts about food", () => {
  it("never promise that a dish is free of something", () => {
    expect(allergenText([])).toBe("No listed allergens");
    expect(allergenText(["dairy", "tree_nut"])).toBe("Contains dairy, tree nuts");
    expect(allergenText(["sesame"])).toBe("Contains sesame");
  });

  it("show limits exactly, also zero", () => {
    expect(rupees(212345)).toBe("₹2,12,345");
    expect(restrictionTexts({ max_total: 0, vegetarian_only: true, jain_only: false, exclude_allergens: ["peanut"] }))
      .toEqual(["Up to ₹0", "Vegetarian only", "No peanut"]);
  });

  it("describe a search in words and skip what is unknown", () => {
    expect(argumentTexts({
      vegetarian_only: true, max_price: 299, min_spice: 3, exclude_allergens: ["peanut"],
      max_eta_minutes: 30, jain_only: false, something_new: 1,
    })).toEqual(["vegetarian", "up to ₹299", "spice 3 or more", "within 30 min", "no peanut"]);
  });
});
