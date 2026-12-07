import { expect, test } from "@playwright/test";
import { axe, restaurant, uid } from "./helpers";

test("the host books a table, runs the waiting list and seats guests", async ({ page }) => {
  await restaurant(page, uid());
  await page.goto("/app/reception");
  await expect(page.getByRole("heading", { name: "Reception" })).toBeVisible();
  await axe(page, "reception empty");

  // A booking later today at T01.
  await page.getByRole("button", { name: "New booking" }).click();
  const dlg = page.getByRole("dialog");
  await dlg.getByLabel("Name").fill("Mehta");
  await dlg.getByLabel("Phone").fill("+91 98765 43210");
  await dlg.getByLabel("Guests").fill("4");
  const later = new Date(Date.now() + 45 * 60_000);
  await dlg.getByLabel("Date").fill(`${later.getFullYear()}-${String(later.getMonth() + 1).padStart(2, "0")}-${String(later.getDate()).padStart(2, "0")}`);
  await dlg.getByLabel("Time").fill(`${String(later.getHours()).padStart(2, "0")}:${String(later.getMinutes()).padStart(2, "0")}`);
  await dlg.getByLabel("Table", { exact: false }).first().selectOption({ index: 1 });
  await axe(page, "new booking");
  await dlg.getByRole("button", { name: "Save booking" }).click();
  const booking = page.getByRole("listitem", { name: /^Mehta, 4 guests/ });
  await expect(booking).toBeVisible();
  await expect(page.getByRole("listitem", { name: /held for Mehta/ })).toBeVisible();
  // On a reception tablet the guest's name and notes must not be cut off by the buttons.
  const size = page.viewportSize()!;
  await page.setViewportSize({ width: 1024, height: 768 });
  for (const line of await booking.locator("p.truncate").all()) expect(await line.evaluate((e) => e.scrollWidth <= e.clientWidth)).toBe(true);
  await page.setViewportSize(size);

  // Someone walks in: waiting list, told by WhatsApp-less button, then seated.
  await page.getByRole("button", { name: "Add to waiting list" }).click();
  await page.getByRole("dialog").getByLabel("Name").fill("Kapoor");
  await page.getByRole("dialog").getByRole("button", { name: "Add" }).click();
  const waiting = page.getByRole("listitem", { name: "Kapoor, 2 guests" });
  await expect(waiting.getByText(/Waiting 0 min of 15 quoted/)).toBeVisible();
  await waiting.getByRole("button", { name: "Told table is ready" }).click();
  await expect(waiting.getByText(/told table is ready/)).toBeVisible();
  await waiting.getByRole("button", { name: "Seat" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Seat at table" }).click();
  await expect(page.getByText("Nobody waiting.")).toBeVisible();

  // The booked party arrives.
  await booking.getByRole("button", { name: "Seat" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Seat at table" }).click();
  await expect(page.getByText(/No bookings waiting/)).toBeVisible();
  await expect(page.getByRole("listitem", { name: /occupied/ })).toHaveCount(2);
  await axe(page, "reception after seating");
});
