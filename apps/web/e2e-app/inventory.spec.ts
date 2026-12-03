import { expect, test, type Browser } from "@playwright/test";
import { axe, restaurant, teammate, uid } from "./helpers";

const shot = async (page: import("@playwright/test").Page, name: string, project: string) => {
  if (process.env.DC_SHOTS) await page.screenshot({ path: `${process.env.DC_SHOTS}/${name}-${project}.png`, fullPage: project === "phone" });
};

test("stock runs out as guests order, the dish leaves the menu, and a delivery brings it back", async ({ page, browser }, info) => {
  test.setTimeout(120_000);
  const opts = { ...info.project.use, baseURL: "http://localhost:4174" } as Parameters<Browser["newContext"]>[0];
  const { qr } = await restaurant(page, uid());
  const chef = await teammate(browser, page, "chef", "Arjun Nair", opts);
  const guest = await (await browser.newContext(opts)).newPage();

  // ----- the manager starts tracking papad: 5 on the shelf, warn at 4 -----
  await page.goto("/app/inventory");
  await expect(page.getByRole("heading", { name: "Nothing tracked yet" })).toBeVisible();
  await axe(page, "inventory empty");
  await page.getByRole("button", { name: "Add ingredient" }).click();
  const add = page.getByRole("dialog");
  await add.getByRole("button", { name: "Add ingredient" }).click();
  await expect(add.getByText("Give it a name the kitchen uses.")).toBeVisible();
  await add.getByLabel("Name").fill("Papad");
  await add.getByLabel("Measured").selectOption({ label: "By count (pieces)" });
  await add.getByLabel("On the shelf now").fill("5");
  await add.getByLabel("Warn me when it drops to").fill("4");
  await axe(page, "add ingredient");
  await add.getByRole("button", { name: "Add ingredient" }).click();
  const papad = page.getByRole("listitem", { name: "Papad" });
  await expect(papad.getByText("5 pieces")).toBeVisible();
  await expect(papad.getByText("In stock")).toBeVisible();

  // ----- and paneer by weight, typed in kilograms -----
  await page.getByRole("button", { name: "Add ingredient" }).click();
  await add.getByLabel("Name").fill("Paneer");
  await add.getByLabel("On the shelf now").fill("2.5");
  await add.getByLabel("Unit").first().selectOption("big");
  await add.getByRole("button", { name: "Add ingredient" }).click();
  await expect(page.getByRole("listitem", { name: "Paneer" }).getByText("2.5 kg")).toBeVisible();

  // ----- each masala papad uses two -----
  await page.getByRole("tab", { name: "Recipes" }).click();
  const dishRow = page.getByRole("listitem", { name: "Masala papad" });
  await expect(dishRow.getByText("No recipe")).toBeVisible();
  await dishRow.getByRole("button", { name: "Recipe for Masala papad" }).click();
  const recipe = page.getByRole("dialog");
  await recipe.getByLabel("Add an ingredient").selectOption({ label: "Papad" });
  await recipe.getByRole("button", { name: "Save recipe" }).click();
  await expect(recipe.getByText("Enter how much of each ingredient one serving uses.")).toBeVisible();
  await recipe.getByRole("textbox", { name: "Papad" }).fill("2");
  await axe(page, "recipe");
  await shot(page, "01-recipe", info.project.name);
  await recipe.getByRole("button", { name: "Save recipe" }).click();
  await expect(dishRow.getByText("2 pieces Papad")).toBeVisible();

  // ----- a guest orders two: 4 used, 1 left, not enough for another -----
  await guest.goto(qr);
  await guest.getByRole("button", { name: "Add Masala papad" }).click();
  await guest.getByRole("button", { name: "One more Masala papad" }).click();
  await guest.getByRole("button", { name: /View your order/ }).click();
  await guest.getByRole("button", { name: /Place order/ }).click();
  await expect(guest.getByText("Order received by the kitchen.")).toBeVisible();
  await guest.getByRole("navigation").getByRole("button", { name: "Menu" }).click();
  // The guest's menu updates by itself: the dish can no longer be added.
  await expect(guest.getByRole("button", { name: "Add Masala papad" })).toHaveCount(0);
  await expect(guest.getByText(/Sold out/i).first()).toBeVisible();

  await page.goto("/app/inventory");
  await expect(page.getByRole("status").filter({ hasText: "Off the menu until restocked: Masala papad" })).toBeVisible();
  await expect(papad.getByText("1 piece", { exact: true })).toBeVisible();
  await expect(papad.getByText("Running low")).toBeVisible();
  await axe(page, "inventory low");
  await shot(page, "02-stock", info.project.name);

  // ----- E-Operator says so in plain words -----
  await page.goto("/app/operator");
  await expect(page.getByText(/Off the menu because of it: Masala papad\./)).toBeVisible();

  // ----- the chef takes a delivery from the kitchen; the dish comes back for the guest -----
  await chef.page.goto("/kds");
  await chef.page.getByRole("link", { name: "Stock" }).click();
  await expect(chef.page).toHaveURL(/\/app\/inventory$/);
  await expect(chef.page.getByRole("button", { name: "Add ingredient" })).toHaveCount(0);
  await chef.page.getByRole("button", { name: "Delivery of Papad" }).click();
  const move = chef.page.getByRole("dialog");
  await move.getByLabel("How much arrived?").fill("40");
  await expect(move.getByText("After this: 41 pieces on hand.")).toBeVisible();
  await axe(chef.page, "delivery");
  await move.getByRole("button", { name: "Record delivery" }).click();
  await expect(chef.page.getByRole("listitem", { name: "Papad" }).getByText("41 pieces")).toBeVisible();
  await expect(guest.getByRole("button", { name: "Add Masala papad" })).toBeVisible();

  // ----- waste needs a reason; the history shows every change -----
  await chef.page.getByRole("button", { name: "Waste of Papad" }).click();
  await move.getByLabel("How much was lost?").fill("3");
  await move.getByRole("button", { name: "Record waste" }).click();
  await expect(move.getByText("Say briefly what happened.")).toBeVisible();
  await move.getByLabel("What happened?").fill("Dropped a stack");
  await move.getByRole("button", { name: "Record waste" }).click();
  await page.goto("/app/inventory?tab=history");
  const rows = page.getByRole("row");
  await expect(rows.filter({ hasText: "Waste" }).filter({ hasText: "Dropped a stack" })).toContainText("38 pieces");
  await expect(rows.filter({ hasText: "Delivery" })).toContainText("by Arjun Nair");
  await expect(rows.filter({ hasText: "Used by an order" })).toContainText("Masala papad");
  await axe(page, "inventory history");
  await shot(page, "03-history", info.project.name);
  await page.getByRole("button", { name: "Use dark theme" }).click();
  await page.goto("/app/inventory");
  await axe(page, "inventory dark");
  await shot(page, "04-stock-dark", info.project.name);
  await chef.ctx.close();
});
