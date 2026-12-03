import { expect, test } from "@playwright/test";
import { axe, call, restaurant, uid } from "./helpers";

test("feedback after paying, the owner's follow-up, test-mode WhatsApp, the overview and referral sharing", async ({ page, browser }, info) => {
  test.skip(info.project.name === "phone", "owner side is desktop; the guest side runs on a phone below");
  test.setTimeout(150_000);
  const tag = uid();
  const { qr } = await restaurant(page, tag);
  const csrf = decodeURIComponent((await page.context().cookies()).find((c) => c.name === "dc_csrf")?.value ?? "");
  const put = (path: string, data: unknown) => page.request.put(`/api/v1${path}`, { data, headers: { "x-csrf-token": csrf } });
  const patch = (path: string, data: unknown) => page.request.patch(`/api/v1${path}`, { data, headers: { "x-csrf-token": csrf } });
  await put("/tenant/review-link", { google_review_url: "https://g.page/r/example/review" });
  await patch("/tenant/growth", { members_enabled: true });
  const host = (await call(page, "get", "/qr-kit")).host as string;

  // A guest orders, pays, and rates the visit: privately, with a neutral review link after.
  const phone = await browser.newContext({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true });
  const g = await phone.newPage();
  await g.goto(`http://${host}:4174${qr}`);
  await g.getByRole("button", { name: "Add Masala papad" }).click();
  await g.getByRole("button", { name: /View your order/ }).click();
  await g.getByRole("button", { name: /Place order/ }).click();
  await expect.poll(async () => (await call(page, "get", "/kds/tickets")).tickets.length, { timeout: 15_000 }).toBeGreaterThan(0);
  for (const t of (await call(page, "get", "/kds/tickets")).tickets) await call(page, "post", `/kds/tickets/${t.order_id}`, { to: "ready" });
  await g.getByRole("button", { name: "Bill" }).click();
  await g.getByRole("button", { name: /Get the final bill|Finish and pay/ }).click();
  await expect.poll(async () => (await call(page, "get", "/billing")).tables[0]?.bill.id ?? null, { timeout: 15_000 }).not.toBeNull();
  const bill = (await call(page, "get", "/billing")).tables[0].bill;
  await call(page, "post", `/bills/${bill.id}/payments`, { method: "upi", amount_paise: bill.total_paise, idempotency_key: `pay-${tag}-0001` });
  const rate = g.getByRole("region", { name: "Rate your visit" });
  await expect(rate).toBeVisible({ timeout: 25_000 });
  await rate.getByRole("radiogroup", { name: "Food" }).getByRole("radio", { name: "2 of 5" }).click();
  await rate.getByRole("radiogroup", { name: "Service" }).getByRole("radio", { name: "1 of 5" }).click();
  await rate.getByLabel("Comment").fill("Papad was cold");
  await axe(g, "rate visit");
  await rate.getByRole("button", { name: "Send" }).click();
  await expect(g.getByRole("link", { name: /Review us on Google/ })).toHaveAttribute("href", "https://g.page/r/example/review");

  // The owner sees the complaint and records the follow-up.
  await page.goto("/app/growth?tab=feedback");
  await expect(page.getByText("“Papad was cold”")).toBeVisible();
  await expect(page.getByText("Needs a follow-up")).toBeVisible();
  await page.getByLabel("Follow-up note").fill("Called, apologised, next papad on us");
  await page.getByRole("button", { name: "Mark followed up" }).click();
  await expect(page.getByText("Followed up")).toBeVisible();
  await axe(page, "feedback");

  // WhatsApp in test mode: a test message goes to the log as sent (recorded, not delivered to anyone).
  await page.getByRole("tab", { name: "Messages" }).click();
  await page.getByLabel("Connection").selectOption("test");
  await page.getByRole("button", { name: "Save connection" }).click();
  await expect(page.getByText("Test mode: messages are recorded here, not sent")).toBeVisible();
  await page.getByLabel(/Takeaway: order received and ready to collect/).check();
  await expect(page.getByText("Switched on")).toBeVisible();
  await page.getByLabel("Send a test to").fill("98000 11111");
  await page.getByRole("button", { name: "Send test" }).click();
  const log = page.getByRole("table");
  await expect(log.getByText("welcome")).toBeVisible();
  await expect(log.getByText("sent", { exact: true })).toBeVisible();
  await axe(page, "messages");

  // Overview counts the real records.
  await page.getByRole("tab", { name: "Overview" }).click();
  await expect(page.getByText("Feedback").first()).toBeVisible();
  await expect(page.getByText("2 / 1")).toBeVisible();
  await axe(page, "growth overview");
  await phone.close();
});
