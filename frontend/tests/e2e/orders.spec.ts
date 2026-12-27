import { expect, type Page, test } from "@playwright/test";

import {
  changes, closeCart, conversation, EXAMPLE, newChat, openCart, placeButton, say, signUp,
} from "./helpers";

async function fillCart(page: Page) {
  await say(page, EXAMPLE);
  await expect(placeButton(page)).toBeEnabled({ timeout: 15_000 });
  return openCart(page);
}

/** Without a preview in the chat. */
async function fillCartOnly(page: Page) {
  await say(page, EXAMPLE);
  await expect(placeButton(page)).toBeEnabled({ timeout: 15_000 });
  await newChat(page);
  return openCart(page);
}

test("quick clicks become one request, and a refusal shows the real cart", async ({ page }) => {
  await signUp(page);
  const cart = await fillCart(page);
  const sent = changes(page);
  await cart.getByRole("button", { name: "One more" }).click();
  await expect(cart.getByRole("alert").filter({ hasText: "above the limit of ₹299" })).toBeVisible();
  await expect(cart.getByRole("status").filter({ hasText: /^1$/ })).toBeVisible();

  await cart.getByRole("button", { name: "Change" }).click();
  await page.getByLabel("Limit for the whole order").fill("");
  await page.getByRole("button", { name: "Save" }).click();
  await expect(cart.getByText("Up to ₹299")).toHaveCount(0);
  await expect(cart.getByText("No peanut")).toBeVisible();
  sent.length = 0;
  await cart.getByRole("button", { name: "One more" }).evaluate(async (button: HTMLButtonElement) => {
    for (let click = 0; click < 4; click++) {
      button.click();
      await new Promise((resolve) => setTimeout(resolve, 20)); // quicker than anybody can click
    }
  });
  await expect(cart.getByText("₹1,360").first()).toBeVisible();
  await expect.poll(() => sent).toEqual(["PUT /api/cart/items/D2114"]);
  await cart.getByRole("button", { name: /^Remove Mysore/ }).click();
  await expect(cart.getByText("Your plate is empty")).toBeVisible();
});

test("an old answer about the cart never replaces a newer one", async ({ page }) => {
  await signUp(page);
  const cart = await fillCart(page);
  await cart.getByRole("button", { name: "Change" }).click();
  await page.getByLabel("Limit for the whole order").fill("");
  await page.getByRole("button", { name: "Save" }).click();
  await expect(cart.getByText("Up to ₹299")).toHaveCount(0);

  // This answer is written now, but arrives only after the next change.
  let release = () => {};
  const held = new Promise<void>((resolve) => { release = resolve; });
  await page.route("**/api/cart", async (route) => {
    const response = await route.fetch();
    await held;
    await route.fulfill({ response });
  });
  const asked = page.waitForRequest("**/api/cart");
  await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
  await asked;
  await page.waitForTimeout(200);
  await cart.getByRole("button", { name: "One more" }).click();
  await expect(cart.getByText("₹544").first()).toBeVisible();
  const arrived = page.waitForResponse("**/api/cart");
  release();
  await arrived;
  await page.waitForTimeout(200);
  await expect(cart.getByText("₹544").first()).toBeVisible();
});

test("check out without Genie: address, two confirmations, tracking and history", async ({ page }) => {
  test.setTimeout(90_000); // the kitchen needs half a minute
  await signUp(page, { address: null, budget: 500 });
  await say(page, EXAMPLE);
  await expect(conversation(page).getByRole("paragraph").filter({ hasText: "Save a delivery address" })).toBeVisible();
  const cart = await openCart(page);
  await cart.getByRole("button", { name: "Change" }).click();
  await page.getByLabel("Limit for the whole order").fill("");
  await page.getByRole("button", { name: "Save" }).click();
  await expect(cart.getByText("Up to ₹299")).toHaveCount(0);
  for (let click = 0; click < 9; click++) await cart.getByRole("button", { name: "One more" }).click();
  await expect(cart.getByText("Above your usual budget of ₹500")).toBeVisible();

  const sent = changes(page);
  await cart.getByRole("button", { name: "Add address and check out" }).click();
  const checkout = page.getByRole("dialog", { name: "Check out" });
  await checkout.getByLabel("Where should it go?").fill("12 Synthetic Street");
  await checkout.getByRole("button", { name: "Save and continue" }).click();
  await expect(checkout.getByText("12 Synthetic Street, Pune")).toBeVisible();
  await expect(checkout.getByText("above your usual budget of ₹500")).toBeVisible();
  await checkout.getByRole("button", { name: "Confirm, 1 of 2" }).dblclick();
  await expect(checkout.getByText("Confirmation 2 of 2")).toBeVisible();
  expect(sent.filter((request) => request === "POST /api/orders")).toHaveLength(1);
  await checkout.getByRole("button", { name: "Yes, really order for ₹2,720" }).click();
  await expect(checkout.getByText("Order placed! Track its progress below.")).toBeVisible();
  await page.keyboard.press("Escape");
  await closeCart(page);

  await page.getByRole("link", { name: "Orders" }).click();
  // The heading always says what the status says, and changes with it without a reload.
  const step = (name: string) => page.locator("[aria-current=step]", { hasText: name });
  for (const [status, heading] of [
    ["Accepted", "Order accepted"], ["Preparing", "Being prepared"], ["On the way", "On its way to you"],
  ] as const) {
    await expect(step(status)).toBeVisible({ timeout: 20_000 });
    await expect(page.getByRole("heading", { name: heading })).toBeVisible();
    if (status === "Preparing") await expect(page.getByRole("button", { name: "Cancel order" })).toHaveCount(0);
  }
  await expect(page.getByRole("heading", { name: "Earlier" })).toBeVisible({ timeout: 20_000 });
});

test("the five stages are readable next to each other on small phones", async ({ page, isMobile }) => {
  test.skip(!isMobile, "for phones");
  test.setTimeout(90_000);
  await signUp(page);
  await say(page, EXAMPLE);
  await placeButton(page).click();
  await expect(conversation(page).getByText(/is placed\. You can cancel it/)).toBeVisible();
  await page.getByRole("link", { name: "Orders" }).click();
  for (const status of ["Placed", "Preparing", "On the way"]) { // the current one is bold and wider
    if (status !== "Placed") await expect(page.locator("[aria-current=step]", { hasText: status })).toBeVisible({ timeout: 20_000 });
    for (const width of [320, 360, 390]) {
      await page.setViewportSize({ width, height: 700 });
      // The styles for the new width apply from the next frame on.
      await page.evaluate(() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done))));
      const names = await page.getByRole("list", { name: "Order status" }).evaluate((list) =>
        [...list.querySelectorAll("li > span:last-child")].map((name) => {
          const range = document.createRange();
          range.selectNodeContents(name.firstChild!);
          const { left, right } = range.getBoundingClientRect();
          return { left, right, size: parseFloat(getComputedStyle(name).fontSize) };
        }));
      expect(names).toHaveLength(5);
      names.forEach(({ left, right, size }, index) => {
        expect(size).toBeGreaterThanOrEqual(11);
        expect(left, `${status}, name ${index + 1} at ${width}`).toBeGreaterThan(index ? names[index - 1]!.right + 3 : 16);
        expect(right).toBeLessThan(width - 16);
      });
    }
  }
});

test("an order is cancelled with two clicks", async ({ page }) => {
  await signUp(page);
  const cart = await fillCartOnly(page);
  await cart.getByRole("button", { name: "Check out" }).click();
  await page.getByRole("dialog", { name: "Check out" }).getByRole("button", { name: /^Place order/ }).click();
  await expect(page.getByText("Order placed! Track its progress below.")).toBeVisible();
  await page.getByRole("dialog").getByRole("button", { name: "Cancel order" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Yes, cancel it" }).click();
  await expect(page.getByRole("dialog").getByText("Cancelled", { exact: true })).toBeVisible();
});

test("a lost answer to an order is checked with the same confirmation", async ({ page }) => {
  await signUp(page);
  const cart = await fillCartOnly(page);
  await cart.getByRole("button", { name: "Check out" }).click();
  const checkout = page.getByRole("dialog", { name: "Check out" });
  const confirmations: string[] = [];
  await page.route("**/api/orders", async (route) => {
    if (route.request().method() !== "POST") return route.continue();
    confirmations.push(route.request().postDataJSON().confirmation_id);
    if (confirmations.length > 1) return route.continue();
    await route.fetch(); // the order is placed, but the browser never hears about it
    await route.abort();
  });
  await checkout.getByRole("button", { name: /^Place order/ }).click();
  await expect(checkout.getByText("Checking again cannot order twice.")).toBeVisible();
  expect(confirmations).toHaveLength(1);
  await checkout.getByRole("button", { name: "Check again" }).click();
  await expect(checkout.getByText("Order placed! Track its progress below.")).toBeVisible();
  expect(new Set(confirmations).size).toBe(1);
  await page.keyboard.press("Escape");
  await closeCart(page);
  await page.getByRole("link", { name: "Orders" }).click();
  await expect(page.getByText(/ORD-/)).toHaveCount(1);
});
