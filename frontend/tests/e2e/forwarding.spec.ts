import { randomUUID } from "node:crypto";

import { expect, test } from "@playwright/test";

/** What the whole application relies on: one website for the browser, in front of the API. */

const account = () => ({
  email: `${randomUUID()}@example.com`, password: "a long password", diet: "veg", city: "Pune",
});

test("the session cookie works and stays out of reach of scripts", async ({ page, context }) => {
  await page.goto("/login");
  const status = (path: string, body?: object) =>
    page.evaluate(async ([path, body]) => {
      const response = await fetch(path, body ? {
        method: "POST", body, headers: { "Content-Type": "application/json" },
      } : undefined);
      return { status: response.status, cache: response.headers.get("cache-control") };
    }, [path, body && JSON.stringify(body)] as const);

  expect((await status("/api/profile")).status).toBe(401);
  expect((await status("/api/auth/signup", account())).status).toBe(201);
  expect(await status("/api/profile")).toEqual({ status: 200, cache: "no-store" });

  const [cookie] = await context.cookies();
  expect(cookie).toMatchObject({
    name: "twiggy_session", httpOnly: true, secure: true, sameSite: "Lax", domain: "localhost",
  });
  expect(await page.evaluate(() => document.cookie)).toBe("");
  expect((await status("/api/auth/logout", {})).status).toBe(204);
  expect((await status("/api/profile")).status).toBe(401);
});

test("the API sees whether a request comes from our own pages", async ({ page, request }) => {
  // A program without this header is refused, so the browser's 204 above proves that it arrives.
  expect((await request.post("/api/auth/logout")).status()).toBe(403);

  // For the browser, 127.0.0.1 is another website, and it marks the request as cross-site.
  const { baseURL } = test.info().project.use;
  await page.goto(`${baseURL!.replace("localhost", "127.0.0.1")}/login`);
  const [answer] = await Promise.all([
    page.waitForResponse((response) => response.url() === `${baseURL}/api/auth/logout`),
    page.evaluate((url) => void fetch(url, { method: "POST", mode: "no-cors" }).catch(() => {}),
      `${baseURL}/api/auth/logout`),
  ]);
  expect(answer.status()).toBe(403);
});

test("events arrive one by one and not only at the end", async ({ page }) => {
  await page.goto("/login");
  const { type, moments, last } = await page.evaluate(async (body) => {
    const post = (path: string, body?: object) => fetch(`/api${path}`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    });
    await post("/auth/signup", body);
    const { id } = await (await post("/conversations")).json();
    const started = performance.now();
    const response = await post(`/conversations/${id}/messages`, { turn: 1, text: "Something spicy" });
    const reader = response.body!.pipeThrough(new TextDecoderStream()).getReader();
    const moments: number[] = [];
    let last = "";
    for (let part = await reader.read(); !part.done; part = await reader.read()) {
      moments.push(performance.now() - started);
      last = part.value;
    }
    return { type: response.headers.get("content-type"), moments, last };
  }, account());
  expect(type).toContain("text/event-stream");
  expect(last).toContain('"type":"done"');
  expect(moments[0]).toBeLessThan(500);
  // The imitated Genie pauses three times, and each pause has to be noticeable here.
  const separate = moments.filter((moment, index) => index > 0 && moment - moments[index - 1]! > 100);
  expect(separate.length).toBeGreaterThanOrEqual(3);
  expect(moments.at(-1)! - moments[0]!).toBeGreaterThan(1000);
});
