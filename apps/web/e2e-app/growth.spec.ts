import { expect, test } from "@playwright/test";
import { axe, call, restaurant, uid } from "./helpers";

test("a customer orders takeaway from the restaurant's link and collects it against the pickup code", async ({ page, browser }, info) => {
  test.skip(info.project.name === "phone", "owner side is desktop; the customer side runs on a phone below");
  const tag = uid();
  await restaurant(page, tag);
  await page.goto("/app/customers");
  await page.getByLabel(/Takeaway: order ahead online/).check();
  await expect(page.getByText("Saved").first()).toBeVisible();
  const host = (await call(page, "get", "/qr-kit")).host as string;

  const phone = await browser.newContext({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true });
  const c = await phone.newPage();
  await c.goto(`http://${host}:4174/order`);
  await expect(c.getByRole("heading", { name: "Order ahead, collect when it's ready" })).toBeVisible();
  await c.getByRole("button", { name: "Add Masala papad" }).click();
  await c.getByRole("button", { name: /Review and order/ }).click();
  await c.getByLabel("Name for the order").fill("Ravi");
  await c.getByLabel("Mobile number").fill("98765 11111");
  await axe(c, "takeaway checkout");
  await c.getByRole("button", { name: /Place order/ }).click();
  await expect(c).toHaveURL(/\/pickup\//);
  const code = (await c.getByRole("region", { name: "Pickup code" }).locator("p.tnum").innerText()).trim();
  expect(code).toMatch(/^\d{4}$/);
  await expect(c.getByText("Order received")).toBeVisible();
  await axe(c, "pickup status");

  // The counter: the order arrives, the kitchen finishes it, payment, hand-over against the code.
  await page.goto("/app/takeaway");
  const card = page.getByRole("listitem", { name: `Takeaway ${code}, Ravi` });
  await expect(card).toBeVisible();
  await card.getByRole("button", { name: "Accept" }).click();
  const kds = await call(page, "get", "/kds/tickets");
  const ticket = kds.tickets.find((t: { takeaway: boolean }) => t.takeaway);
  expect(ticket.table_label).toBe(`Takeaway ${code}`);
  await call(page, "post", `/kds/tickets/${ticket.order_id}`, { to: "ready" });
  await expect(card.getByText("Ready")).toBeVisible();
  await axe(page, "takeaway queue");
  const sid = (await call(page, "get", "/takeaway")).orders[0].id;
  const desk = await call(page, "post", `/sessions/${sid}/bill`);
  const bill = desk.tables.find((t: { id: string }) => t.id === sid).bill;
  await call(page, "post", `/bills/${bill.id}/payments`, { method: "upi", amount_paise: bill.total_paise, idempotency_key: `pay-${tag}-0001` });
  await card.getByRole("button", { name: "Hand over" }).click();
  await page.getByLabel("Pickup code").fill(code);
  await page.getByRole("button", { name: "Hand over" }).last().click();
  await expect(page.getByText("Handed over")).toBeVisible();
  // The customer's page follows by itself.
  await expect(c.getByRole("listitem").filter({ hasText: "Collected" })).toHaveAttribute("aria-current", "step", { timeout: 15_000 });
  await phone.close();
});

test("a guest joins rewards from their phone and staff confirm the number", async ({ page, browser }, info) => {
  test.skip(info.project.name === "phone", "owner side is desktop; the guest side runs on a phone below");
  const tag = uid();
  await restaurant(page, tag);
  await page.goto("/app/customers");
  await page.getByLabel(/Rewards: guests can join/).check();
  await page.getByLabel("What members get").fill("A free starter on your next visit");
  const savedOffer = page.waitForResponse((r) => r.url().endsWith("/api/v1/tenant/growth") && r.request().postData()?.includes("join_offer") === true);
  await page.getByLabel("What members get").blur();
  expect((await savedOffer).ok()).toBeTruthy();
  await axe(page, "customers, empty");
  const host = (await call(page, "get", "/qr-kit")).host as string;

  const phone = await browser.newContext({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true });
  const g = await phone.newPage();
  await g.goto(`http://${host}:4174/rewards`);
  await expect(g.getByText("A free starter on your next visit")).toBeVisible();
  await g.getByLabel("Your name").fill("Meera");
  await g.getByLabel("Mobile number").fill("98111 22233");
  await g.getByLabel("Birthday").fill("08-24");
  await axe(g, "join rewards");
  await g.getByRole("button", { name: "Join" }).click();
  const region = g.getByRole("region", { name: "Show this code to staff" });
  await expect(region).toBeVisible();
  const code = (await region.locator("p.tnum").innerText()).trim();

  await page.goto("/app/takeaway");
  await page.getByRole("button", { name: "Confirm a member" }).click();
  await page.getByLabel("Their mobile number").fill("9811122233");
  await page.getByLabel("Code on their screen").fill(code);
  await page.getByRole("button", { name: "Confirm", exact: true }).click();
  await expect(page.getByText("Meera is now a member")).toBeVisible();

  await expect(g.getByRole("heading", { name: "Meera" })).toBeVisible({ timeout: 15_000 });
  await axe(g, "member profile");
  await page.goto("/app/customers");
  await expect(page.getByRole("button", { name: "Meera" })).toBeVisible();
  await page.getByRole("button", { name: "Meera" }).click();
  await expect(page.getByRole("dialog").getByText("08-24")).toBeVisible();
  await phone.close();
});
