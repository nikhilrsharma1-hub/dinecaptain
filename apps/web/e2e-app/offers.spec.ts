import { expect, test } from "@playwright/test";
import { axe, call, restaurant, uid } from "./helpers";

test("the owner builds a welcome offer; a new member uses it on the bill from their phone", async ({ page, browser }, info) => {
  test.skip(info.project.name === "phone", "owner side is desktop; the guest side runs on a phone below");
  test.setTimeout(150_000); // the whole journey: build, publish, join, order, bill, reward
  const tag = uid();
  const { qr, tables } = await restaurant(page, tag);
  const csrf = (await page.context().cookies()).find((c) => c.name === "dc_csrf")?.value ?? "";
  await page.request.patch("/api/v1/tenant/growth", { data: { members_enabled: true }, headers: { "x-csrf-token": decodeURIComponent(csrf) } });

  // Build the offer in three steps.
  await page.goto("/app/offers");
  await page.getByRole("button", { name: "Create an offer" }).click();
  await page.getByLabel("Name of the offer").fill("Welcome: free papad");
  await page.getByRole("radio", { name: "Free dish" }).click();
  await page.getByLabel("Dish").selectOption({ label: "Masala papad (₹90)" });
  await page.getByRole("button", { name: "Next" }).click();
  await page.getByLabel("Who can get it").selectOption("new");
  await page.getByRole("button", { name: "Next" }).click();
  const preview = page.getByLabel("How guests see it");
  await expect(preview.getByText("Masala papad free")).toBeVisible();
  await axe(page, "offer builder review");
  await page.getByRole("button", { name: "Publish offer" }).click();
  const row = page.getByRole("listitem", { name: "Welcome: free papad" });
  await expect(row.getByText("active")).toBeVisible();
  await axe(page, "offers list");

  // Points: 1 point per Rs 10.
  await page.getByRole("tab", { name: "Points" }).click();
  await page.getByLabel(/Members earn points/).check();
  await page.getByRole("button", { name: "Save programme" }).click();
  await expect(page.getByText("Points programme saved")).toBeVisible();

  // A guest joins (staff confirm) and is welcomed with the reward.
  const host = (await call(page, "get", "/qr-kit")).host as string;
  const phone = await browser.newContext({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true });
  const g = await phone.newPage();
  await g.goto(`http://${host}:4174/rewards`);
  await g.getByLabel("Your name").fill("Meera");
  await g.getByLabel("Mobile number").fill("98222 33344");
  await g.getByRole("button", { name: "Join" }).click();
  const code = (await g.getByRole("region", { name: "Show this code to staff" }).locator("p.tnum").innerText()).trim();
  await call(page, "post", "/members/confirm", { phone: "9822233344", code });
  await expect(g.getByRole("list", { name: "Your rewards" }).getByText("Welcome: free papad")).toBeVisible({ timeout: 15_000 });
  await axe(g, "member rewards");

  // At the table on the same phone: add the visit, order, get the bill, use the reward.
  await g.goto(`http://${host}:4174${qr}`);
  await g.getByRole("button", { name: "Add this visit to my rewards" }).click();
  await expect(g.getByText("This visit is on your rewards.")).toBeVisible();
  await g.getByRole("button", { name: "Add Masala papad" }).click();
  await g.getByRole("button", { name: /View your order/ }).click();
  await g.getByRole("button", { name: /Place order/ }).click();
  await expect(g.getByRole("heading", { name: /order/i }).first()).toBeVisible();
  // Wait for the order to reach the kitchen, then finish it there.
  await expect.poll(async () => (await call(page, "get", "/kds/tickets")).tickets.length, { timeout: 15_000 }).toBeGreaterThan(0);
  for (const t of (await call(page, "get", "/kds/tickets")).tickets) await call(page, "post", `/kds/tickets/${t.order_id}`, { to: "ready" });
  await g.getByRole("button", { name: "Bill" }).click();
  await g.getByRole("button", { name: /Get the final bill|Finish and pay/ }).click();
  const use = g.getByRole("region", { name: "Use a reward" });
  await use.getByRole("button", { name: "Use Welcome: free papad" }).click();
  await expect(g.getByText("Reward: Welcome: free papad")).toBeVisible();
  await axe(g, "bill with reward");
  // The bill is now free of the papad (and its tax).
  const desk = await call(page, "get", "/billing");
  const bill = desk.tables.find((t: { label: string }) => t.label === tables[0].label).bill;
  expect(bill.discount_paise).toBe(9000);
  expect(bill.total_paise).toBe(0);
  await phone.close();
});
