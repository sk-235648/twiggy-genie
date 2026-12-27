import AxeBuilder from "@axe-core/playwright";
import { type Browser, expect, type Page, test } from "@playwright/test";

import { PASSWORD, signUp } from "./helpers";

const demo = (page: Page, name: "Vegetarian" | "Non-vegetarian") =>
  page.getByRole("button", { name: new RegExp(`^${name}`) });
const get = (page: Page, path: string) => page.evaluate(async (url) => {
  const response = await fetch(url);
  return { status: response.status, body: await response.json() };
}, path);

for (const { name, city, profile } of [
  { name: "Vegetarian", city: "Bengaluru", profile: { diet: "veg", allergens: ["peanut"], city: "Bengaluru", budget: 400 } },
  { name: "Non-vegetarian", city: "Mumbai", profile: { diet: "nonveg", allergens: ["shellfish"], city: "Mumbai", budget: 800 } },
] as const) {
  test(`one click opens a ${name} demo, and its password is nowhere to be found`, async ({ page, context }) => {
    const urls: string[] = [], logged: string[] = [];
    let password = "";
    page.on("console", (message) => logged.push(message.text()));
    page.on("request", (request) => {
      urls.push(request.url());
      if (request.url().endsWith("/api/auth/signup")) password = (request.postDataJSON() as { password: string }).password;
    });
    await page.goto("/login");
    await expect(page.getByText("After you log out, nobody can open it again.")).toBeVisible();
    await demo(page, name).click();
    await expect(page.getByText(`menus in ${city}`)).toBeVisible();
    const { body } = await get(page, "/api/profile");
    expect(body).toMatchObject(profile);

    expect(password.length).toBeGreaterThanOrEqual(32);
    const kept = await page.evaluate(() => JSON.stringify([{ ...localStorage }, { ...sessionStorage }, document.cookie, document.documentElement.outerHTML]));
    for (const place of [kept, urls.join(), logged.join(), JSON.stringify(await context.cookies())]) expect(place).not.toContain(password);

    await page.getByRole("link", { name: "Profile" }).click();
    await page.getByRole("button", { name: "Log out" }).filter({ visible: true }).click();
    await expect(page).toHaveURL(/\/login$/);
    expect((await get(page, "/api/profile")).status).toBe(401);
  });
}

test("many quick clicks create one account", async ({ page }) => {
  const signups: string[] = [];
  await page.route("**/api/auth/signup", async (route) => {
    signups.push((route.request().postDataJSON() as { email: string }).email);
    await new Promise((done) => setTimeout(done, 600));
    await route.continue();
  });
  await page.goto("/login");
  await demo(page, "Vegetarian").waitFor();
  // All in one moment, before the page can be drawn again. Then a person who is impatient.
  await page.evaluate(() => {
    const buttons = [...document.querySelectorAll<HTMLButtonElement>("[aria-labelledby=demo] button")];
    for (let round = 0; round < 3; round++) for (const button of buttons) button.click();
  });
  await demo(page, "Non-vegetarian").click({ force: true });
  await expect(demo(page, "Vegetarian")).toBeDisabled();
  await expect(page.getByText("menus in Bengaluru")).toBeVisible();
  expect(signups).toHaveLength(1);
});

test("two people with the same demo share nothing", async ({ browser }) => {
  const enter = async (from: Browser) => {
    const page = await (await from.newContext()).newPage();
    await page.goto("/login");
    await demo(page, "Vegetarian").click();
    await expect(page.getByText("menus in Bengaluru")).toBeVisible();
    return page;
  };
  const [one, two] = [await enter(browser), await enter(browser)];
  expect((await get(one, "/api/profile")).body.email).not.toBe((await get(two, "/api/profile")).body.email);

  await one.getByLabel("Message to Genie").fill("Order something spicy under ₹300");
  await one.getByRole("button", { name: "Send" }).click();
  await expect(one.getByRole("button", { name: /^Place order for/ })).toBeEnabled();
  expect((await get(one, "/api/cart")).body.items).toHaveLength(1);
  expect((await get(two, "/api/cart")).body.items).toHaveLength(0);
  const chat = await one.evaluate(() => localStorage.getItem("twiggy:conversation"));
  expect((await get(two, `/api/conversations/${chat}`)).status).toBe(404);
  await Promise.all([one.context().close(), two.context().close()]);
});

test("a failed attempt is explained and can be repeated", async ({ page }) => {
  const emails: string[] = [];
  page.on("request", (request) => {
    if (request.url().endsWith("/auth/signup")) emails.push((request.postDataJSON() as { email: string }).email);
  });
  await page.route("**/api/auth/signup", (route) => route.abort(), { times: 1 });
  await page.goto("/login");
  await demo(page, "Non-vegetarian").click();
  await expect(page.getByRole("alert").filter({ hasText: /connection/i })).toBeVisible();
  await demo(page, "Non-vegetarian").click();
  await expect(page.getByText("menus in Mumbai")).toBeVisible();
  expect(new Set(emails).size).toBe(2);
});

test("the login page with the demos fits small phones, and the normal login still works", async ({ page, isMobile }) => {
  const email = await signUp(page);
  await page.context().clearCookies();
  await page.goto("about:blank");
  await page.goto("/login");
  for (const width of isMobile ? [320, 360, 390] : [1280]) {
    await page.setViewportSize({ width, height: 800 });
    await expect(demo(page, "Non-vegetarian")).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth), `width ${width}`).toBeLessThanOrEqual(width);
  }
  expect((await new AxeBuilder({ page }).analyze()).violations.map(({ id }) => id)).toEqual([]);
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.keyboard.press("Enter"); // the demo buttons must not take part in the form
  await expect(page.getByText("menus in Pune")).toBeVisible();
  expect((await get(page, "/api/profile")).body.email).toBe(email);
});
