import { randomUUID } from "node:crypto";

import { expect, test } from "@playwright/test";

import { conversation, PASSWORD, say, signUp } from "./helpers";

test("sign up, order profile and login again", async ({ page, isMobile }) => {
  await page.goto("/");
  await expect(page).toHaveURL(/\/login$/); // and no word about a session that never existed
  await page.getByRole("link", { name: "Create an account" }).click();
  await expect(page.getByRole("heading", { name: "Your food profile" })).toBeVisible();
  const email = `${randomUUID()}@example.com`;
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByText("Jain", { exact: true }).click();
  await page.getByText("Peanut", { exact: true }).click();
  await page.getByLabel("City").selectOption("Chennai");
  await page.getByLabel("Usual budget").fill("0");
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByText("menus in Chennai")).toBeVisible();

  await page.getByRole("link", { name: "Profile" }).click();
  await expect(page.getByRole("radio", { name: /Jain/ })).toBeChecked();
  await expect(page.getByRole("checkbox", { name: "Peanut" })).toBeChecked();
  await expect(page.getByLabel("Usual budget")).toHaveValue("0"); // a real budget, not none
  await page.getByLabel("Usual budget").fill("");
  await page.getByText("Dairy", { exact: true }).click();
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByText("Saved", { exact: true })).toBeVisible();
  await page.reload();
  await expect(page.getByLabel("Usual budget")).toHaveValue("");
  await expect(page.getByRole("checkbox", { name: "Dairy" })).toBeChecked();

  await page.getByRole("button", { name: "Log out" }).filter({ visible: true }).click();
  await expect(page).toHaveURL(/\/login$/);
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password", { exact: true }).fill("a wrong password");
  await page.getByRole("button", { name: "Log in" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "Incorrect" })).toBeVisible();
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  if (isMobile) await page.getByRole("button", { name: "Log in" }).tap();
  else await page.keyboard.press("Enter");
  await expect(page.getByText("menus in Chennai")).toBeVisible();
});

test("an email that is taken and an invalid field are explained in the form", async ({ page }) => {
  const email = await signUp(page);
  await page.goto("/signup");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByLabel("Email")).toHaveAccessibleDescription(/already registered/);
  await expect(page.getByLabel("Email")).toBeFocused();
  await page.getByLabel("Email").fill(`${randomUUID()}@example.com`);
  await page.getByLabel("Delivery address").fill("something invalid");
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByLabel("Delivery address")).toHaveAccessibleDescription(/not valid/);
});

test("logging out leaves nothing for the next user", async ({ page }) => {
  await signUp(page);
  await say(page, "Tell me about ingredients");
  await expect(conversation(page).getByText("What would you like to eat?")).toBeVisible();
  await page.getByLabel("Message to Genie").fill("a private draft");
  await page.getByRole("link", { name: "Profile" }).click();
  await page.getByRole("button", { name: "Log out" }).filter({ visible: true }).click();
  await expect(page).toHaveURL(/\/login$/);
  const stored = await page.evaluate(() => JSON.stringify([{ ...localStorage }, { ...sessionStorage }]));
  expect(stored).not.toContain("draft");
  expect(stored).not.toContain("conversation");

  await signUp(page);
  await expect(page.getByLabel("Message to Genie")).toHaveValue("");
  await expect(page.getByText("Tell me about ingredients")).toHaveCount(0);
});

test("after an expired session, a draft returns only to its owner", async ({ page, context }) => {
  const email = await signUp(page);
  await page.getByLabel("Message to Genie").fill("Two dosas, please");
  await context.clearCookies();
  await page.getByRole("button", { name: "Send" }).click();
  await expect(page.getByText("Your session has ended")).toBeVisible();
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByRole("button", { name: "Log in" }).click();
  await expect(page.getByLabel("Message to Genie")).toHaveValue("Two dosas, please");

  await context.clearCookies(); // now another person continues in the same tab
  await page.goto("about:blank"); // or the page could go to the login by itself and interrupt the next step
  await signUp(page);
  await expect(page.getByLabel("Message to Genie")).toHaveValue("");
});

test("another tab does not keep showing the previous user", async ({ page, context }) => {
  await signUp(page);
  await page.getByLabel("Message to Genie").fill("mine");
  const other = await context.newPage();
  await other.goto("/profile");
  await other.getByRole("button", { name: "Log out" }).filter({ visible: true }).click();
  await expect(page).toHaveURL(/\/login$/);
});

test("the MCP token is created on request, shown once and never stored", async ({ page }) => {
  await signUp(page);
  await page.getByRole("link", { name: "Profile" }).click();
  await page.getByRole("button", { name: "Create token" }).click();
  await expect(page.getByText("it stops working")).toBeVisible();
  await page.getByRole("dialog").getByRole("button", { name: "Create token" }).click();
  const token = await page.getByLabel("Token", { exact: true }).innerText();
  expect(token).toMatch(/^test-token-/);
  await expect(page.getByLabel("Settings", { exact: true })).toContainText(`Bearer ${token}`);
  await expect(page.getByLabel("Server address", { exact: true })).toContainText("-api-two.vercel.app/mcp");
  const stored = () => page.evaluate(() => JSON.stringify([{ ...localStorage }, { ...sessionStorage }]));
  expect(await stored()).not.toContain(token);
  await page.reload();
  await expect(page.getByRole("button", { name: "Create token" })).toBeVisible();
  await expect(page.getByText(token)).toHaveCount(0);
});
