import { expect, test } from "@playwright/test";
import { axe, signUp, uid } from "./helpers";

test("owner builds the floor plan, menu, stations and a shift, all saved for real", async ({ page }, info) => {
  const tag = uid();
  const desktop = info.project.name === "desktop";
  await signUp(page, "Asha Rao", `setup.${tag}@example.com`, `Malabar Table ${tag}`);

  // ----- floor plan -----
  await page.goto("/app/floor");
  await page.getByRole("button", { name: "Add a section" }).click();
  await page.getByLabel("Section name").fill("Indoor");
  await page.getByRole("button", { name: "Add section" }).click();
  await page.getByRole("button", { name: "Add tables" }).first().click();
  await page.getByLabel("How many?").fill("6");
  await page.getByRole("dialog").getByRole("button", { name: "Add tables" }).click();
  const t2 = page.getByRole("button", { name: "Table T02, 4 seats" });
  await expect(t2).toBeVisible();
  await expect(page.getByRole("button", { name: /^Table T0\d/ })).toHaveCount(6);
  await axe(page, "floor");

  // Move a table with the keyboard and edit it; both must survive a reload.
  // Measured against a table that stays put, so page scrolling after the reload can't skew it.
  const anchor = page.getByRole("button", { name: "Table T01, 4 seats" });
  const gap = async (el: typeof t2) => (await el.boundingBox())!.y - (await anchor.boundingBox())!.y;
  const before = await gap(t2);
  await t2.focus();
  for (let i = 0; i < 5; i++) await page.keyboard.press("Shift+ArrowDown");
  await page.keyboard.press("Enter");
  await page.getByLabel("Label").fill("Window");
  await page.getByLabel("Label").press("Enter");
  await page.getByRole("button", { name: "More seats" }).click();
  await expect(page.getByRole("button", { name: "Table Window, 5 seats" })).toBeVisible();
  await expect(page.getByText("All changes saved")).toBeVisible();
  await page.reload();
  const moved = page.getByRole("button", { name: "Table Window, 5 seats" });
  await expect(moved).toBeVisible();
  expect(await gap(moved)).toBeGreaterThan(before + 20);

  if (desktop) {
    // Drag with the mouse.
    const t5 = page.getByRole("button", { name: "Table T05, 4 seats" });
    const b = (await t5.boundingBox())!;
    await page.mouse.move(b.x + b.width / 2, b.y + b.height / 2);
    await page.mouse.down();
    await page.mouse.move(b.x + b.width / 2 + 60, b.y + b.height / 2 + 200, { steps: 6 });
    await page.mouse.up();
    await expect(page.getByText("All changes saved")).toBeVisible();
    await page.reload();
    expect((await page.getByRole("button", { name: "Table T05, 4 seats" }).boundingBox())!.y).toBeGreaterThan(b.y + 100);
  }
  await page.getByRole("button", { name: "Mark step done" }).click();
  await expect(page.getByRole("button", { name: "Mark step done" })).toHaveCount(0);

  // ----- kitchen stations -----
  await page.goto("/app/menu?tab=stations");
  await page.getByRole("button", { name: "Tandoor" }).click();
  await page.getByLabel("New station").fill("Main kitchen");
  await page.getByRole("button", { name: "Add station" }).click();
  await expect(page.getByText("Main kitchen", { exact: true })).toBeVisible();
  await axe(page, "stations");

  // ----- menu: import, edit with modifiers, publish -----
  await page.getByRole("tab", { name: /Dishes/ }).click();
  await page.getByRole("button", { name: "Import spreadsheet" }).click();
  await page.getByLabel("Menu rows").fill("Category,Name,Price,Type\nStarters,Paneer tikka,320,Veg\nStarters,Broken row,abc,Veg\nMains,Chicken chettinad,380.50,Non-veg");
  await expect(page.getByText("1 row needs fixing and will be skipped")).toBeVisible();
  await axe(page, "import dialog");
  await page.getByRole("button", { name: "Add 2 dishes to draft" }).click();
  await expect(page.getByText("Not published yet")).toBeVisible();

  await page.getByRole("button", { name: "Edit Paneer tikka" }).click();
  await page.getByLabel("Price (₹)").fill("340");
  await page.getByLabel("Kitchen station").selectOption({ label: "Tandoor" });
  await page.getByRole("button", { name: "dairy" }).click();
  await page.getByRole("button", { name: "Add group" }).click();
  await page.getByLabel("Group 1 name").fill("Spice level");
  await page.getByLabel("Guest must choose").check();
  await page.getByLabel("Group 1 option 1", { exact: true }).fill("Mild");
  await page.getByLabel("Group 1 option 2", { exact: true }).fill("Extra hot");
  await page.getByLabel("Group 1 option 2 extra price").fill("20");
  await axe(page, "dish dialog");
  await page.getByRole("button", { name: "Save dish" }).click();
  await expect(page.getByText("₹340")).toBeVisible();
  await expect(page.getByText("1 option group")).toBeVisible();

  await page.getByRole("button", { name: "Publish menu" }).click();
  await expect(page.getByText("Your menu is live")).toBeVisible();
  await expect(page.getByText(/Version 1 with 2 dishes/)).toBeVisible();
  // Sold out applies at once and needs no publish; a price change does.
  await page.getByRole("switch", { name: "Paneer tikka available" }).click();
  await expect(page.getByText("Sold out")).toBeVisible();
  await expect(page.getByText("You have unpublished changes")).toHaveCount(0);
  await page.getByRole("button", { name: "Edit Paneer tikka" }).click();
  await page.getByLabel("Price (₹)").fill("345");
  await page.getByRole("button", { name: "Save dish" }).click();
  await expect(page.getByText("You have unpublished changes")).toBeVisible();
  await axe(page, "menu");
  await page.getByRole("button", { name: "Publish changes" }).click();
  await expect(page.getByText(/Version 2 with 2 dishes/)).toBeVisible();
  await page.reload();
  await expect(page.getByText(/Version 2 with 2 dishes/)).toBeVisible();
  await page.getByRole("button", { name: /^Mains/ }).click();
  await expect(page.getByText("₹380.50")).toBeVisible();

  // ----- shifts -----
  await page.goto("/app/staff?tab=shifts");
  await page.getByRole("button", { name: "Add a shift" }).click();
  await page.getByLabel("Shift name").fill("Dinner");
  await page.getByLabel("Starts").fill("18:00");
  await page.getByLabel("Ends").fill("00:30");
  await page.getByRole("button", { name: "Add shift" }).click();
  await expect(page.getByText("6:00 pm to 12:30 am (next day) · Every day")).toBeVisible();
  // The owner can be the escalation captain for a section.
  const captain = page.getByLabel("Captain for Indoor, Dinner shift");
  await captain.selectOption({ label: "Asha Rao (Owner)" });
  await axe(page, "shifts");
  await page.reload();
  await expect(page.getByLabel("Captain for Indoor, Dinner shift")).toHaveValue(/.+/);

  // ----- setup progress reflects the real state -----
  await page.goto("/app/setup");
  await expect(page.getByRole("link", { name: /Floors and tables.*Done/ })).toBeVisible();
  await axe(page, "setup");
});

test("new screens pass accessibility checks in dark mode", async ({ page }) => {
  const tag = uid();
  await page.emulateMedia({ colorScheme: "dark" });
  await signUp(page, "Dev Patel", `dark2.${tag}@example.com`, `Night Kitchen ${tag}`);
  await page.goto("/app/floor");
  await page.getByRole("button", { name: "Add a section" }).click();
  await page.getByLabel("Section name").fill("Terrace");
  await page.getByRole("button", { name: "Add section" }).click();
  await page.getByRole("button", { name: "Add tables" }).first().click();
  await page.getByRole("dialog").getByRole("button", { name: "Add tables" }).click();
  await page.getByRole("button", { name: "Table T01, 4 seats" }).click();
  await axe(page, "floor dark");
  await page.goto("/app/menu");
  await page.getByRole("button", { name: "Add a category" }).click();
  await page.getByLabel("Category name").fill("Starters");
  await page.getByRole("button", { name: "Add category" }).click();
  await page.getByRole("button", { name: "Add dish" }).click();
  await page.getByLabel("Dish name").fill("Masala papad");
  await page.getByLabel("Price (₹)").fill("90");
  await axe(page, "dish dialog dark");
  await page.getByRole("dialog").getByRole("button", { name: "Add dish" }).click();
  await expect(page.getByText("₹90")).toBeVisible();
  await axe(page, "menu dark");
  await page.goto("/app/staff?tab=shifts");
  await page.getByRole("button", { name: "Add a shift" }).click();
  await page.getByLabel("Shift name").fill("Lunch");
  await page.getByRole("button", { name: "Add shift" }).click();
  await expect(page.getByText(/11:00 am to 4:00 pm/)).toBeVisible();
  await axe(page, "shifts dark");
});
