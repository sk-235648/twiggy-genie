import { randomUUID } from "node:crypto";

import { expect, test } from "@playwright/test";

import {
  changes, closeCart, conversation, EXAMPLE, messagesIn, openCart, PASSWORD, placeButton, say, signUp,
} from "../e2e/helpers";

/** The most important ways through the application, with the real backend, MCP server and database. */

test("from the signup to a cancelled order", async ({ page }) => {
  await page.goto("/signup");
  await page.getByLabel("Email").fill(`${randomUUID()}@example.com`);
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByText("Peanut", { exact: true }).click();
  await page.getByLabel("City").selectOption("Bengaluru");
  await page.getByLabel("Usual budget").fill("500");
  await page.getByLabel("Delivery address").fill("12 Synthetic Street");
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByText("menus in Bengaluru")).toBeVisible();

  const sent = changes(page);
  await page.getByRole("button", { name: EXAMPLE }).click();
  await expect(page.getByRole("article").first()).toBeVisible();
  await expect(placeButton(page)).toBeEnabled();
  const cart = await openCart(page);
  await expect(cart.getByText("Up to ₹299")).toBeVisible();
  await expect(cart.getByText("No peanut")).toBeVisible();
  await closeCart(page);

  await placeButton(page).dblclick();
  await expect(conversation(page).getByText(/ORD-\w+/).first()).toBeVisible();
  expect(messagesIn(sent)).toBe(2);
  await page.reload();
  await expect(conversation(page).getByText("You confirmed with the button")).toBeVisible();
  await expect(placeButton(page)).toHaveCount(0);

  await page.getByRole("link", { name: "Orders" }).click();
  await expect(page.getByText(/ORD-/)).toHaveCount(1);
  await page.getByRole("button", { name: "Cancel order" }).click();
  await page.getByRole("button", { name: "Yes, cancel it" }).click();
  await expect(page.getByText("Cancelled", { exact: true }).first()).toBeVisible();
});

test("above ₹2,000 it asks twice, and a changed cart withdraws the preview", async ({ page }) => {
  await signUp(page, { diet: "nonveg", city: "Mumbai" });
  await say(page, "10 chicken biryanis, please");
  await page.getByRole("button", { name: "Confirm, 1 of 2" }).click();
  await expect(conversation(page).getByText("Confirmation 2 of 2")).toBeVisible();
  const second = page.getByRole("button", { name: /^Yes, really order for/ });
  await expect(second).toBeEnabled();

  let cart = await openCart(page);
  await cart.getByRole("button", { name: "One less" }).click();
  await expect(cart.getByRole("status").filter({ hasText: /^9$/ })).toBeVisible();
  await closeCart(page);
  await expect(conversation(page).getByText("Your cart has changed since this preview.")).toBeVisible();
  await expect(second).toHaveCount(0);

  // The checkout starts again with the first confirmation.
  cart = await openCart(page);
  await cart.getByRole("button", { name: "Check out" }).click();
  const checkout = page.getByRole("dialog", { name: "Check out" });
  await checkout.getByRole("button", { name: "Confirm, 1 of 2" }).click();
  await checkout.getByRole("button", { name: /^Yes, really order for/ }).click();
  await expect(checkout.getByText("Order placed! Track its progress below.")).toBeVisible();
});

test("a new allergy withdraws the preview, and an old button does nothing", async ({ page, context }) => {
  await signUp(page, { city: "Bengaluru" });
  await say(page, EXAMPLE);
  await expect(placeButton(page)).toBeEnabled();
  const other = await context.newPage(); // the first tab hears nothing about this change
  await other.goto("/profile");
  await other.getByText("Dairy", { exact: true }).click();
  await other.getByRole("button", { name: "Save changes" }).click();
  await expect(other.getByText("Saved", { exact: true })).toBeVisible();

  await placeButton(page).click(); // the server refuses it, whatever this tab believes
  await expect(conversation(page).getByRole("paragraph").filter({ hasText: "so nothing was ordered" })).toBeVisible();
  await page.getByRole("link", { name: "Orders" }).click();
  await expect(page.getByText("No orders yet")).toBeVisible();
});

test("a reload in the middle of an answer never repeats it", async ({ page }) => {
  await signUp(page, { city: "Bengaluru" });
  const sent = changes(page);
  await say(page, EXAMPLE);
  await expect(page.getByRole("article").first()).toBeVisible();
  await page.reload();
  await expect(conversation(page).getByText(EXAMPLE)).toHaveCount(1);
  // The backend notices the disconnect through the proxy, so nothing new has started.
  await expect(conversation(page).getByText("This answer was interrupted here.")).toBeVisible();
  await expect(placeButton(page)).toHaveCount(0);
  expect(messagesIn(sent)).toBe(1);
  await expect((await openCart(page)).getByText("Your plate is empty")).toBeVisible();
  await closeCart(page);

  const add = page.getByRole("button", { name: /^Add option 2/ });
  await add.evaluate((button: HTMLButtonElement) => { button.click(); button.click(); button.click(); });
  await expect(placeButton(page)).toBeEnabled();
  expect(messagesIn(sent)).toBe(2);
  await expect((await openCart(page)).getByRole("status").filter({ hasText: /^1$/ })).toBeVisible();
});

test("the token opens the real MCP server, and logging out ends the session", async ({ page, request }) => {
  await signUp(page);
  await page.goto("/profile");
  await page.getByRole("button", { name: "Create token" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Create token" }).click();
  const token = await page.getByLabel("Token", { exact: true }).innerText();
  const initialize = (headers: Record<string, string>) => request.post("http://localhost:8101/mcp", {
    headers: { Accept: "application/json, text/event-stream", ...headers },
    data: {
      jsonrpc: "2.0", id: 1, method: "initialize",
      params: { protocolVersion: "2025-11-25", capabilities: {}, clientInfo: { name: "browser-test", version: "1" } },
    },
  });
  expect((await initialize({})).status()).toBe(401);
  expect((await initialize({ Authorization: `Bearer ${token}` })).status()).toBe(200);

  await page.getByRole("button", { name: "Log out" }).filter({ visible: true }).click();
  await expect(page).toHaveURL(/\/login$/);
  expect(await page.evaluate(async () => (await fetch("/api/profile")).status)).toBe(401);
});
