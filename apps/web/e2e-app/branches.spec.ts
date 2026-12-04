import { expect, test } from "@playwright/test";
import { axe, restaurant, uid } from "./helpers";

test("an owner adds a branch, copies the menu and switches between branches", async ({ page }) => {
  await restaurant(page, uid());
  await page.goto("/app/settings?tab=restaurant");
  await expect(page.getByRole("combobox", { name: "Branch", exact: true })).toHaveCount(0); // one branch: no switcher

  await page.getByRole("button", { name: "Add a branch" }).click();
  await page.getByRole("dialog").getByLabel("Branch name").fill("Koramangala");
  await page.getByRole("dialog").getByRole("button", { name: "Add branch" }).click();
  await expect(page.getByRole("list", { name: "Branches" }).getByText("Koramangala")).toBeVisible();
  await axe(page, "branches");

  // Copy the first branch's menu into the new one.
  await page.getByRole("list", { name: "Branches" }).getByRole("listitem").filter({ hasText: "Koramangala" }).getByRole("button", { name: "Copy a menu here" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Copy menu" }).click();
  await expect(page.getByText(/Copied 2 dishes/)).toBeVisible();

  // Switch to the new branch: its floor is empty; the first branch still has its 3 tables.
  const sw = page.getByRole("combobox", { name: "Branch", exact: true });
  await expect(sw).toBeVisible();
  await sw.selectOption({ label: "Koramangala" });
  await page.waitForLoadState("load");
  await page.goto("/app/floor");
  await expect(page.getByRole("button", { name: /^Table T0/ })).toHaveCount(0);
  await page.getByRole("combobox", { name: "Branch", exact: true }).selectOption({ index: 1 });
  await page.waitForLoadState("load");
  await page.goto("/app/floor");
  await expect(page.getByRole("button", { name: /^Table T0/ })).toHaveCount(3);
});
