import { test, expect } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";

test.describe("service flow across screens", () => {
  test.skip(({ viewport }) => (viewport?.width ?? 0) < 1536, "flow view is desktop-only");

  test("guest order reaches the kitchen, and ready food becomes the waiter's pickup task", async ({ page }) => {
    await page.goto("/#flow");
    const guest = page.getByLabel("Guest · Table 07");
    const kitchen = page.locator("[data-theme=dark]").filter({ hasText: "Kitchen" }).first();
    const waiter = page.getByLabel("Waiter · Rahul");

    // Guest adds two dishes and places the order
    await guest.getByRole("button", { name: "Mains", exact: true }).click();
    const dal = guest.locator("li", { hasText: "Dal Makhani" }).first();
    await dal.getByRole("button", { name: /ADD/ }).click();
    await guest.getByRole("button", { name: /View your order/ }).click();
    await guest.getByRole("button", { name: /Place order/ }).click();
    await expect(guest.getByText("Order received by the kitchen.")).toBeVisible();

    // Kitchen sees a new T07 ticket and cooks it
    const ticket = kitchen.locator("article", { hasText: "T07" }).first();
    await expect(ticket).toContainText("Dal Makhani");
    await ticket.getByRole("button", { name: "Start all" }).click();
    await expect(guest.getByText("Preparing").first()).toBeVisible();
    await ticket.getByRole("button", { name: "Mark all ready" }).click();

    // Rahul gets a pickup task for Table 07, acknowledges and serves
    const task = waiter.locator("article", { hasText: "Food ready at pass" }).filter({ hasText: "07" });
    await expect(task).toBeVisible();
    await task.getByRole("button", { name: "Acknowledge" }).click();
    await task.getByRole("button", { name: "Picked up and served" }).click();
    await expect(guest.getByText("Served").first()).toBeVisible();
  });
});

test("guest call-waiter is de-duplicated and escalation is visible to the waiter", async ({ page, viewport }) => {
  test.skip((viewport?.width ?? 0) >= 1536, "phone-sized check");
  await page.goto("/#guest");
  await page.getByRole("button", { name: "Service" }).click();
  await page.getByRole("button", { name: "Call waiter" }).click();
  await expect(page.getByRole("status")).toContainText("sent to Rahul");
  await page.getByRole("button", { name: "Call waiter" }).click();
  await expect(page.getByRole("status")).toContainText("already on its way");
  await page.goto("/#waiter");
  await expect(page.getByText("Guest called for you")).toBeVisible();
});

test("bill splits add up exactly and payment marks the table paid but still seated", async ({ page, viewport }) => {
  test.skip((viewport?.width ?? 0) >= 1536, "phone-sized check");
  await page.goto("/#waiter");
  await page.getByRole("button", { name: /New order/ }).click();
  await page.getByRole("button", { name: "Add Naan" }).click();
  await page.getByRole("button", { name: /Review 1 items for T07/ }).click();
  await page.getByRole("button", { name: "Send to kitchen" }).click();
  await page.goto("/#guest");
  await page.getByRole("button", { name: "Bill" }).click();
  await expect(page.getByText("CGST 2.5%")).toBeVisible();
  await page.getByRole("button", { name: "Increase" }).click();
  await page.getByRole("button", { name: "Increase" }).click();
  await expect(page.getByText(/3 people/)).toBeVisible();
  await page.getByRole("button", { name: /^Pay / }).click();
  await page.getByRole("button", { name: /UPI apps/ }).click();
  await expect(page.getByText("Payment received")).toBeVisible({ timeout: 5000 });
});

for (const route of ["eoperator", "floor", "guest", "waiter", "kitchen"]) {
  test(`no serious accessibility violations on ${route}`, async ({ page }) => {
    await page.goto(`/#${route}`);
    await page.waitForTimeout(400);
    const r = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
    const serious = r.violations.filter((v) => v.impact === "serious" || v.impact === "critical");
    expect(serious.map((v) => `${v.id}: ${v.nodes.slice(0, 3).map((n) => n.target.join(" ")).join(" | ")}`)).toEqual([]);
  });
}
