import { randomUUID } from "node:crypto";

import { expect, type Page } from "@playwright/test";

export const EXAMPLE = "Order something spicy under ₹300 that arrives in 30 minutes, no peanuts, I’m vegetarian.";
export const PASSWORD = "a long password";

/** A new user for every test, so tests cannot disturb each other. */
export async function signUp(page: Page, profile: object = {}): Promise<string> {
  const email = `${randomUUID()}@example.com`;
  await page.goto("/login");
  const status = await page.evaluate(async (body) => (await fetch("/api/auth/signup", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  })).status, {
    email, password: PASSWORD, diet: "veg", city: "Pune", address: "12 Synthetic Street", ...profile,
  });
  expect(status).toBe(201);
  await page.goto("/");
  await expect(page.getByRole("button", { name: "Ask Genie" })).toBeEnabled();
  return email;
}

export async function say(page: Page, text: string) {
  await page.getByLabel("Message to Genie").fill(text);
  await page.getByRole("button", { name: "Send" }).click();
}

export const placeButton = (page: Page) => page.getByRole("button", { name: /^Place order for/ });
export const conversation = (page: Page) => page.getByRole("list", { name: "Conversation" });

/** The cart is next to the chat on a large screen, and in a drawer on a phone. */
export async function openCart(page: Page) {
  if (await page.getByRole("button", { name: /^Cart/ }).isVisible()) {
    await page.getByRole("button", { name: /^Cart/ }).click();
    return page.getByRole("dialog", { name: "Your cart" });
  }
  return page.getByRole("complementary", { name: "Your cart" });
}

/** The cart stays, but Genie's preview does not. Then the cart offers its own checkout. */
export async function newChat(page: Page) {
  await page.getByRole("button", { name: "New chat" }).click();
  await expect(page.getByRole("button", { name: "Ask Genie" })).toBeEnabled();
}

export async function closeCart(page: Page) {
  if (await page.getByRole("dialog").isVisible()) await page.keyboard.press("Escape");
}

/** Requests that change something, in the order in which the browser sent them. */
export function changes(page: Page): string[] {
  const sent: string[] = [];
  page.on("request", (request) => {
    const { pathname } = new URL(request.url());
    if (pathname.startsWith("/api/") && request.method() !== "GET") {
      sent.push(`${request.method()} ${pathname.replace(/[0-9a-f-]{36}/, "ID")}`);
    }
  });
  return sent;
}

export const messagesIn = (sent: string[]) => sent.filter((request) => request.endsWith("/messages")).length;
