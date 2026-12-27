import { expect, test } from "@playwright/test";

import {
  changes, closeCart, conversation, EXAMPLE, messagesIn, newChat, openCart, placeButton, say, signUp,
} from "./helpers";

test("the official example, from the first word to the cancelled order", async ({ page }) => {
  await signUp(page);
  const sent = changes(page);
  let answer = () => {};
  const asked = new Promise<void>((resolve) => { answer = resolve; });
  await page.route("**/messages", async (route) => { await asked; await route.continue(); });
  await page.getByRole("button", { name: EXAMPLE }).click();

  // Everything appears when it is known, not only at the end.
  await expect(page.getByText("Reading your message")).toBeVisible();
  answer();
  const cards = page.getByRole("list", { name: "Suggestions" }).getByRole("article");
  await expect(cards).toHaveCount(6);
  await expect(page.getByRole("button", { name: "Stop the answer" })).toBeVisible();
  await expect(page.getByRole("button", { name: /^Add option 2/ })).toBeDisabled();
  const first = cards.first();
  await expect(first).toContainText("Mysore Masala Dosa (Regular)");
  await expect(first).toContainText("₹272");
  await expect(first).toContainText("Dish 4.7");
  await expect(first).toContainText("Restaurant 4.6");
  await expect(first).toContainText("18 min");
  await expect(first).toContainText("No listed allergens");
  await expect(cards.nth(3)).toContainText("Contains gluten, soy");

  // The preview needs an explicit click. Until then, there is no order.
  await expect(placeButton(page)).toBeEnabled();
  expect(sent).toEqual(["POST /api/conversations", "POST /api/conversations/ID/messages"]);
  await page.locator("summary", { hasText: "Searched restaurants" }).click();
  await expect(page.getByText("search_restaurants", { exact: true })).toBeVisible();
  await expect(page.getByText('"max_eta_minutes": 30')).toBeVisible();
  // The numbers of the AI are there for whoever opens them.
  await expect(page.getByText("Tokens read")).toBeHidden();
  await page.locator("summary", { hasText: "Finished in" }).click();
  await expect(page.getByText("Tokens read")).toBeVisible();
  await expect(page.getByText("8,240")).toBeVisible();
  await placeButton(page).dblclick();
  await expect(conversation(page).getByText(/is placed\. You can cancel it/)).toBeVisible();
  expect(messagesIn(sent)).toBe(2);
  await expect(conversation(page).getByText("This question is closed.")).toBeVisible();
  await expect(placeButton(page)).toHaveCount(0);

  await say(page, "Please cancel my order");
  await page.getByRole("button", { name: "Yes, cancel the order" }).click();
  await expect(conversation(page).getByText("Your order is cancelled.")).toBeVisible();
  const cart = await openCart(page);
  await expect(cart.getByText("Your plate is empty")).toBeVisible();
});

test("an old card cannot add a dish of newer suggestions", async ({ page }) => {
  await signUp(page);
  await say(page, EXAMPLE);
  await expect(placeButton(page)).toBeEnabled();
  await say(page, "Something sweeter");
  const now = page.getByRole("list", { name: "Suggestions", exact: true });
  await expect(now.getByRole("article")).toHaveCount(2);
  await expect(now.getByRole("button", { name: "Add option 2, Chole Bhature (Special)" })).toBeEnabled();
  const old = page.getByRole("list", { name: "Earlier suggestions" });
  await expect(old.getByRole("article")).toHaveCount(6);
  await expect(old.getByRole("button")).toHaveCount(0);
});

test("quick clicks on a card add the dish once", async ({ page }) => {
  await signUp(page);
  const sent = changes(page);
  await say(page, "Something sweeter");
  const add = page.getByRole("button", { name: "Add option 1, Pav Bhaji (Regular)" });
  await expect(add).toBeEnabled();
  await add.evaluate((button: HTMLButtonElement) => { button.click(); button.click(); button.click(); });
  await expect(placeButton(page)).toBeEnabled();
  expect(messagesIn(sent)).toBe(2);
  await expect(page.getByText("1 in cart")).toBeVisible();
});

test("the cart leads to Genie's preview instead of a second checkout", async ({ page }) => {
  await signUp(page);
  await say(page, EXAMPLE);
  await expect(placeButton(page)).toBeEnabled();
  const sent = changes(page);
  const preview = page.getByRole("group", { name: "Order preview" });

  let cart = await openCart(page);
  await expect(cart.getByRole("button", { name: "Check out" })).toHaveCount(0);
  await cart.getByRole("button", { name: "Review order" }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(preview).toBeFocused();
  await expect(placeButton(page)).toBeInViewport({ ratio: 1 });

  // From another page, too.
  await page.getByRole("link", { name: "Orders" }).click();
  await expect(page.getByRole("heading", { name: "Your orders" })).toBeVisible();
  await page.getByRole("button", { name: /^Cart/ }).click();
  await page.getByRole("button", { name: "Review order" }).click();
  await expect(preview).toBeFocused();
  await expect(placeButton(page)).toBeInViewport({ ratio: 1 });
  expect(sent).toEqual([]); // looking changes nothing

  // Once the preview is outdated, the cart has its own checkout again.
  cart = await openCart(page);
  await cart.getByRole("button", { name: /^Remove Mysore/ }).click();
  await expect(cart.getByText("Your plate is empty")).toBeVisible();
  await closeCart(page);
  await say(page, "Something sweeter");
  await page.getByRole("button", { name: "Add option 1, Pav Bhaji (Regular)" }).click();
  await expect(placeButton(page)).toBeEnabled();
  cart = await openCart(page);
  await expect(cart.getByRole("button", { name: "Review order" })).toBeEnabled();
  await cart.getByRole("button", { name: "One more" }).click();
  await expect(cart.getByRole("button", { name: "Check out" })).toBeEnabled();
  await expect(cart.getByRole("button", { name: "Review order" })).toHaveCount(0);
});

test("words about the progress are fully visible from their first moment", async ({ page }) => {
  await signUp(page);
  // Looks at every frame, because a fade would be over before anybody could check it.
  await page.evaluate(() => {
    const seen: Record<string, number> = {};
    Object.assign(window, { seen });
    const look = () => {
      for (const element of document.querySelectorAll("[aria-label=Conversation] p, [aria-label=Conversation] summary")) {
        const words = /(Reading your message|Choosing for you|Searching restaurants|Preparing your order)/.exec(element.textContent)?.[0];
        if (!words) continue;
        let opacity = 1;
        for (let at: Element | null = element; at; at = at.parentElement) opacity *= Number(getComputedStyle(at).opacity);
        seen[words] = Math.min(seen[words] ?? 1, opacity);
      }
      requestAnimationFrame(look);
    };
    look();
  });
  await say(page, EXAMPLE);
  await expect(placeButton(page)).toBeEnabled();
  const seen = await page.evaluate(() => (window as unknown as { seen: Record<string, number> }).seen);
  expect(Object.keys(seen)).toEqual(expect.arrayContaining(["Reading your message", "Searching restaurants"]));
  for (const [words, opacity] of Object.entries(seen)) expect(opacity, words).toBe(1);
});

test("while Genie works, there is always a word about it", async ({ page }) => {
  await signUp(page);
  await page.evaluate(() => {
    const silent: string[] = [];
    Object.assign(window, { silent });
    let since = 0, before = "";
    const look = (now: number) => {
      const answering = document.querySelector("[aria-label='Stop the answer']");
      const turn = document.querySelector("[aria-label=Conversation] > li:last-child");
      // Something moves: a word about the progress, a running tool, a busy button or a growing answer.
      const words = turn?.textContent ?? "";
      const alive = /…/.test(words) || words !== before || turn?.querySelector("[aria-busy]");
      before = words;
      const finished = turn?.querySelector("[aria-label='Order preview']");
      if (!answering || alive || finished || !turn) since = now;
      else if (now - since > 500) silent.push(turn.textContent.slice(-60));
      requestAnimationFrame(look);
    };
    requestAnimationFrame(look);
  });
  await say(page, "Something slowly");
  await expect(page.getByRole("button", { name: "Send" })).toBeVisible({ timeout: 15_000 });
  await say(page, EXAMPLE);
  await expect(placeButton(page)).toBeEnabled();
  expect(await page.evaluate(() => (window as unknown as { silent: string[] }).silent)).toEqual([]);
});

test("a preview is withdrawn when the cart, the profile or an order changes", async ({ page, context }) => {
  await signUp(page);
  await say(page, EXAMPLE);
  await expect(placeButton(page)).toBeEnabled();

  const cart = await openCart(page);
  await cart.getByRole("button", { name: "Change" }).click();
  await page.getByLabel("Limit for the whole order").fill("900");
  await page.getByRole("button", { name: "Save" }).click();
  await cart.getByRole("button", { name: "One more" }).click();
  await expect(cart.getByText("₹544").first()).toBeVisible();
  await closeCart(page);
  await expect(conversation(page).getByText("Your cart has changed since this preview.")).toBeVisible();
  await expect(placeButton(page)).toHaveCount(0);

  await say(page, "Make it two");
  await expect(placeButton(page)).toBeEnabled();
  await page.getByRole("link", { name: "Profile" }).click();
  await page.getByLabel("Delivery address").fill("34 Another Street");
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByText("Saved", { exact: true })).toBeVisible();
  await page.getByRole("link", { name: /^(Genie|Twiggy)/ }).first().click();
  await expect(conversation(page).getByText("Your profile has changed since this question.")).toBeVisible();
  await expect(placeButton(page)).toHaveCount(0);

  await say(page, "Make it two");
  await expect(placeButton(page)).toBeEnabled();
  const other = await context.newPage(); // the same cart in a second tab, without the preview
  await other.goto("/");
  await expect(placeButton(other)).toBeEnabled();
  await newChat(other);
  await (await openCart(other)).getByRole("button", { name: "Check out" }).click();
  const checkout = other.getByRole("dialog", { name: "Check out" });
  await checkout.getByRole("button", { name: /^Place order/ }).click();
  await expect(checkout.getByText("Order placed! Track its progress below.")).toBeVisible();
  await other.close();
  await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange"))); // back to the first tab
  await expect(conversation(page).getByText("Your cart has changed since this preview.").last()).toBeVisible();
  await expect(placeButton(page)).toHaveCount(0);
});

test("above ₹2,000, the chat asks twice", async ({ page }) => {
  await signUp(page);
  await say(page, "Something sweeter");
  await page.getByRole("button", { name: "Add option 2, Chole Bhature (Special)" }).click();
  await expect(placeButton(page)).toBeEnabled();
  await say(page, "A feast for ten");
  await page.getByRole("button", { name: "Confirm, 1 of 2" }).click();
  await expect(conversation(page).getByText("Nothing is ordered yet.")).toBeVisible();
  await expect(conversation(page).getByText("Confirmation 2 of 2")).toBeVisible();
  await expect(page.getByRole("button", { name: "Confirm, 1 of 2" })).toHaveCount(0);
  await page.getByRole("button", { name: "Yes, really order for ₹2,860" }).click();
  await expect(conversation(page).getByText(/is placed\. You can cancel it/)).toBeVisible();
});

test("a question offers answers, and text is never treated as HTML", async ({ page }) => {
  await signUp(page);
  await say(page, "Something nice");
  await expect(page.getByText("What are you in the mood for?").first()).toBeVisible();
  await page.getByRole("button", { name: "South Indian" }).click();
  await expect(conversation(page).getByText("<b>What would you like to eat?</b>")).toBeVisible();
  await expect(page.getByRole("button", { name: "South Indian" })).toBeDisabled();
});

test("problems are explained, and only safe messages can be repeated", async ({ page }) => {
  await signUp(page);
  await say(page, "This is too busy");
  await expect(page.getByRole("button", { name: /^Try again in \d s$/ })).toBeDisabled();
  await expect(page.getByRole("button", { name: "Try again", exact: true })).toBeEnabled();
  await say(page, "An unknown outcome");
  await expect(conversation(page).getByText("Please check your orders")).toBeVisible();
  await expect(page.getByRole("button", { name: /^Try again/ })).toHaveCount(0);

  await say(page, "These are too many");
  await expect(page.getByRole("alert").filter({ hasText: "You can send again in" })).toBeVisible();
  await expect(page.getByLabel("Message to Genie")).toHaveValue("These are too many");
  await expect(conversation(page).getByText("These are too many")).toHaveCount(0);
  await say(page, "Genie is switched off");
  await expect(page.getByRole("alert").filter({ hasText: "The cart and checkout still work" })).toBeVisible();
});
