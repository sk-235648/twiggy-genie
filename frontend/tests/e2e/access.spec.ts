import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";

import { closeCart, EXAMPLE, newChat, openCart, placeButton, say, signUp } from "./helpers";

/** Everybody can use every state: contrast, names, structure, and nothing wider than the screen. */
async function check(page: Page, state: string) {
  const { violations } = await new AxeBuilder({ page }).analyze();
  expect.soft(
    violations.map(({ id, nodes }) => `${id}: ${nodes.map((node) => node.html.slice(0, 160)).join(" | ")}`),
    state,
  ).toEqual([]);
  // Not innerWidth: a phone zooms out if a page is too wide, and then reports the larger width.
  const content = await page.evaluate(() => document.documentElement.scrollWidth);
  expect.soft(content, `${state}: width`).toBeLessThanOrEqual(page.viewportSize()!.width);
}

test.beforeEach(async ({ page, isMobile }) => {
  test.setTimeout(90_000); // every check reads the complete page
  if (isMobile) await page.setViewportSize({ width: 360, height: 740 }); // a small phone
});

test("login and signup are accessible and fit the screen", async ({ page }) => {
  await page.goto("/login");
  await check(page, "login");
  await page.goto("/signup");
  await check(page, "signup");
});

test("the chat is accessible and fits the screen", async ({ page, isMobile }) => {
  await signUp(page);
  await check(page, "empty chat");
  await say(page, `${EXAMPLE} Think slowly.`); // so that this state lasts as long as the check
  await expect(page.getByRole("article").first()).toBeVisible();
  await check(page, "answering");
  await expect(placeButton(page)).toBeEnabled();
  await page.locator("summary").first().click();
  await check(page, "preview");
  if (isMobile) {
    await page.setViewportSize({ width: 320, height: 640 }); // the narrowest phones, cart filled
    await check(page, "preview at 320");
  }
});

test("cart, checkout, orders and profile are accessible and fit the screen", async ({ page }) => {
  await signUp(page);
  await say(page, EXAMPLE);
  await expect(placeButton(page)).toBeEnabled();
  const cart = await openCart(page);
  await check(page, "cart");
  await cart.getByRole("button", { name: "Change" }).click();
  await check(page, "conditions");
  await page.keyboard.press("Escape");
  await closeCart(page);
  await newChat(page);
  await (await openCart(page)).getByRole("button", { name: "Check out" }).click();
  await expect(page.getByRole("dialog").getByRole("button", { name: /^Place order/ })).toBeEnabled();
  await check(page, "checkout");
  await page.getByRole("dialog").getByRole("button", { name: /^Place order/ }).click();
  await expect(page.getByText("Order placed! Track its progress below.")).toBeVisible();
  await page.keyboard.press("Escape");
  await page.getByRole("link", { name: "Orders" }).click();
  await check(page, "orders");
  await page.getByRole("link", { name: "Profile" }).click();
  await check(page, "profile");
});

test("the keyboard is enough to order", async ({ page, isMobile }) => {
  test.skip(isMobile, "for computers");
  await signUp(page);
  await page.keyboard.press("Tab");
  await expect(page.getByRole("link", { name: "Skip to the content" })).toBeFocused();
  await page.getByLabel("Message to Genie").focus();
  await page.keyboard.type("Something spicy");
  await page.keyboard.press("Shift+Enter");
  await page.keyboard.type("please");
  await expect(page.getByLabel("Message to Genie")).toHaveValue("Something spicy\nplease");
  await page.keyboard.press("Enter");
  await expect(placeButton(page)).toBeEnabled();
  await placeButton(page).focus();
  await page.keyboard.press("Enter");
  await expect(page.getByText(/is placed\. You can cancel it/).first()).toBeVisible();
});

test("an unknown address leads back to Genie", async ({ page }) => {
  expect((await page.goto("/no-such-page"))!.status()).toBe(404);
  await check(page, "not found");
  await expect(page.getByRole("link", { name: "Back to Genie" })).toHaveAttribute("href", "/");
});
