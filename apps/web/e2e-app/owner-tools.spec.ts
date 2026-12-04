import { expect, test } from "@playwright/test";
import { axe, restaurant, uid } from "./helpers";

test("owner tools: incidents, period report, features, go-live check and legal pages", async ({ page }) => {
  await restaurant(page, uid());

  // Incidents
  await page.goto("/app/incidents");
  await page.getByRole("button", { name: "Report an incident" }).click();
  await page.getByRole("dialog").getByLabel("What happened").fill("Glass broken near T02");
  await page.getByRole("dialog").getByLabel("How serious").selectOption("high");
  await page.getByRole("dialog").getByRole("button", { name: "Record" }).click();
  const row = page.getByRole("listitem", { name: "Glass broken near T02" });
  await expect(row.getByText("Urgent")).toBeVisible();
  await axe(page, "incidents");
  await row.getByRole("button", { name: "Resolve" }).click();
  await page.getByRole("dialog").getByLabel("What was done").fill("Swept and dried");
  await page.getByRole("dialog").getByRole("button", { name: "Mark resolved" }).click();
  await expect(row.getByText(/Resolved.*Swept and dried/)).toBeVisible();

  // Period report
  await page.goto("/app/reports");
  await page.getByRole("tab", { name: "A period" }).click();
  await expect(page.getByText("Table turns")).toBeVisible();
  await expect(page.getByText("Service speed")).toBeVisible();
  await axe(page, "period report");

  // Go-live checklist reflects real records
  await page.goto("/app/setup/golive");
  await expect(page.getByRole("list", { name: "Go-live checklist" }).getByText("Menu published")).toBeVisible();
  await expect(page.getByRole("button", { name: "Open for service" })).toBeEnabled();

  // Switching off Reception removes it from the menu
  await page.goto("/app/settings?tab=restaurant");
  const recep = page.getByRole("checkbox", { name: /Reception/ });
  await recep.uncheck();
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByText(/Menus now show what you use/)).toBeVisible();
  await page.reload();
  await expect(page.getByRole("navigation", { name: "Workspace" }).getByRole("link", { name: "Reception" })).toHaveCount(0);

  // Legal pages
  await page.goto("/terms");
  await expect(page.getByRole("heading", { name: "Terms of service" })).toBeVisible();
  await page.goto("/privacy");
  await expect(page.getByRole("heading", { name: "Privacy policy" })).toBeVisible();
  await axe(page, "privacy");
});
