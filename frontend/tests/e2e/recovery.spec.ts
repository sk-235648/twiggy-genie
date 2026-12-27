import { expect, test } from "@playwright/test";

import {
  changes, closeCart, conversation, EXAMPLE, messagesIn, openCart, placeButton, say, signUp,
} from "./helpers";

test("a reload stops the answer, shows what was done and never sends it again", async ({ page }) => {
  await signUp(page);
  const sent = changes(page);
  await say(page, EXAMPLE);
  await expect(page.getByRole("article").first()).toBeVisible();
  await page.reload();
  await expect(conversation(page).getByText("This answer was interrupted here.")).toBeVisible();
  await expect(conversation(page).getByText(EXAMPLE)).toBeVisible();
  await expect(conversation(page).getByRole("article")).toHaveCount(6);
  await expect(placeButton(page)).toHaveCount(0);
  expect(messagesIn(sent)).toBe(1);

  // The change that was already running has finished, once. The cart shows it, not the empty one
  // that this page has loaded first.
  await expect(conversation(page).getByText("Changed your cart")).toHaveCount(1);
  const cart = await openCart(page);
  await expect(cart.getByRole("status").filter({ hasText: /^1$/ })).toBeVisible();
  await expect(cart.getByRole("listitem").filter({ hasText: "Mysore Masala Dosa" })).toHaveCount(1);
  await closeCart(page);

  // The conversation continues. The dish is of another restaurant, so nothing is replaced.
  await page.getByRole("button", { name: "Add option 2, Kadai Paneer (Regular)" }).click();
  await expect(conversation(page).getByRole("paragraph").filter({ hasText: "The cart holds dishes from Sweet Corner 85." })).toBeVisible();
  expect(messagesIn(sent)).toBe(2);
});

test("an answer that continues during a reload is restored with its cart and button", async ({ page }) => {
  await signUp(page);
  const sent = changes(page);
  await say(page, "Something spicy, but the connection breaks");
  await expect(page.getByText("Nothing is sent again.")).toBeVisible();
  await page.reload();
  await expect(placeButton(page)).toBeEnabled();
  expect(messagesIn(sent)).toBe(1);
  const cart = await openCart(page);
  await expect(cart.getByText("₹272").first()).toBeVisible();
  await closeCart(page);

  // The restored button is the real one.
  await placeButton(page).click();
  await expect(conversation(page).getByText(/is placed\. You can cancel it/)).toBeVisible();
  await page.reload();
  await expect(conversation(page).getByText("You confirmed with the button")).toBeVisible();
  await expect(placeButton(page)).toHaveCount(0);
});

test("a broken connection is noticed, and the answer is fetched, not repeated", async ({ page }) => {
  await signUp(page);
  const sent = changes(page);
  await say(page, "Something spicy, but the connection breaks");
  await expect(placeButton(page)).toBeEnabled();
  expect(messagesIn(sent)).toBe(1);
  await expect(conversation(page).getByRole("article")).toHaveCount(6);
});

test("stopping keeps what was done and never sends anything again", async ({ page }) => {
  await signUp(page);
  const sent = changes(page);
  await say(page, EXAMPLE);
  await expect(page.getByRole("article").first()).toBeVisible();
  await page.getByRole("button", { name: "Stop the answer" }).click();
  await expect(page.getByText("Stopped. What had already started was finished.")).toBeVisible();
  await expect(page.getByLabel("Message to Genie")).toHaveValue("");
  expect(messagesIn(sent)).toBe(1);
});

test("a message that never arrived returns to the input", async ({ page }) => {
  await signUp(page);
  await say(page, "Tell me about ingredients");
  await expect(conversation(page).getByText("What would you like to eat?")).toBeVisible();
  const sent = changes(page);
  await page.route("**/messages", (route) => route.abort());
  await say(page, "Two dosas, please");
  await expect(page.getByText("Genie did not receive this message")).toBeVisible();
  await expect(page.getByLabel("Message to Genie")).toHaveValue("Two dosas, please");
  await expect(conversation(page).getByText("Two dosas, please")).toHaveCount(0);
  expect(messagesIn(sent)).toBe(1);
});

test("a second tab cannot answer an outdated question", async ({ page, context }) => {
  await signUp(page);
  await say(page, EXAMPLE);
  await expect(placeButton(page)).toBeEnabled();
  const other = await context.newPage();
  await other.goto("/");
  await expect(placeButton(other)).toBeEnabled();
  await say(other, "Something sweeter");
  await expect(other.getByRole("list", { name: "Suggestions", exact: true }).getByRole("article")).toHaveCount(2);

  await placeButton(page).click();
  await expect(page.getByRole("alert").filter({ hasText: "This conversation has changed" })).toBeVisible();
  await expect(conversation(page).getByText("Something sweeter")).toBeVisible();
  await expect(placeButton(page)).toHaveCount(0);
  await page.getByRole("link", { name: "Orders" }).click();
  await expect(page.getByText("No orders yet")).toBeVisible();
});

test("a new chat starts empty and keeps the cart", async ({ page }) => {
  await signUp(page);
  await say(page, EXAMPLE);
  await expect(placeButton(page)).toBeEnabled();
  await page.getByRole("button", { name: "New chat" }).click();
  await expect(page.getByRole("button", { name: "Ask Genie" })).toBeEnabled();
  await expect((await openCart(page)).getByText("₹272").first()).toBeVisible();
  await page.reload();
  await expect(page.getByRole("button", { name: "Ask Genie" })).toBeEnabled();
  await expect(conversation(page).getByRole("listitem")).toHaveCount(0);
  await expect((await openCart(page)).getByText("₹272").first()).toBeVisible();
});
