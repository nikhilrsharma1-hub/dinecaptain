import { expect, test, type Browser, type BrowserContext, type Page } from "@playwright/test";
import { axe, PASSWORD, signUp, uid } from "./helpers";

/** Call the API as the signed-in person in this page (cookies + CSRF header), to set a restaurant up quickly. */
async function call<T = any>(page: Page, method: "post" | "put" | "get", path: string, data?: unknown): Promise<T> { // eslint-disable-line @typescript-eslint/no-explicit-any
  const csrf = (await page.context().cookies()).find((c) => c.name === "dc_csrf")?.value ?? "";
  const r = await page.request[method](`/api/v1${path}`, method === "get" ? {} : { data, headers: { "x-csrf-token": decodeURIComponent(csrf) } });
  expect(r.ok(), `${method} ${path}: ${await r.text()}`).toBeTruthy();
  return r.json();
}

async function restaurant(page: Page, tag: string) {
  await signUp(page, "Asha Rao", `live.${tag}@example.com`, `Coastal Table ${tag}`);
  const floor = await call(page, "post", "/sections", { name: "Indoor" });
  const tables = (await call(page, "post", "/tables/bulk", { section_id: floor.sections[0].id, count: 3 })).tables;
  const station = (await call(page, "post", "/stations", { name: "Tandoor" }))[0].id;
  const cat = (await call(page, "post", "/menu/categories", { name: "Starters" })).categories[0].id;
  await call(page, "post", "/menu/items", {
    category_id: cat, name: "Paneer tikka", description: "Charred cottage cheese, mint chutney", price_paise: 32000, station_id: station, allergens: ["dairy"],
    modifier_groups: [{ name: "Spice level", min_select: 1, max_select: 1, options: [{ name: "Mild" }, { name: "Extra hot", price_delta_paise: 2000 }] }],
  });
  await call(page, "post", "/menu/items", { category_id: cat, name: "Masala papad", price_paise: 9000, station_id: station, prep_minutes: 5 });
  await call(page, "post", "/menu/publish");
  const qr = (await call<{ path: string }>(page, "get", `/tables/${tables[0].id}/qr`)).path;
  return { qr, tables };
}

/** A teammate signed in on their own device. */
async function teammate(browser: Browser, owner: Page, role: string, name: string, opts: Parameters<Browser["newContext"]>[0]): Promise<{ ctx: BrowserContext; page: Page }> {
  const invite = await call<{ link: string }>(owner, "post", "/staff/invites", { email: `${role}.${uid()}@example.com`, role });
  const ctx = await browser.newContext(opts);
  const page = await ctx.newPage();
  const r = await page.request.post("/api/v1/invites/accept", { data: { token: invite.link.split("token=")[1], full_name: name, password: PASSWORD } });
  expect(r.ok(), await r.text()).toBeTruthy();
  return { ctx, page };
}

test("guest orders from the table, kitchen cooks, waiter serves, manager closes the table", async ({ page, browser }, info) => {
  test.setTimeout(120_000);
  const opts = { ...info.project.use, baseURL: "http://localhost:4174" } as Parameters<Browser["newContext"]>[0];
  const { qr } = await restaurant(page, uid());
  const chef = await teammate(browser, page, "chef", "Arjun Nair", opts);
  const waiter = await teammate(browser, page, "waiter", "Rahul Verma", opts);
  const guestCtx = await browser.newContext(opts);
  const guest = await guestCtx.newPage();

  // ----- guest scans the QR and orders -----
  await guest.goto(qr);
  await expect(guest.getByText("Table T01 · Indoor")).toBeVisible();
  await expect(guest.getByRole("heading", { name: "Starters" })).toBeVisible();
  await axe(guest, "guest menu");
  await guest.getByRole("button", { name: "Add Masala papad" }).click();
  await guest.getByRole("button", { name: "One more Masala papad" }).click();
  await guest.getByRole("button", { name: "Add Paneer tikka" }).click();
  const sheet = guest.getByRole("dialog");
  await expect(sheet.getByRole("button", { name: "Choose spice level" })).toBeDisabled();
  await sheet.getByLabel("Extra hot").check();
  await axe(guest, "guest dish sheet");
  await sheet.getByRole("button", { name: "Add · ₹340" }).click();
  await guest.getByRole("button", { name: /View your order/ }).click();
  await expect(guest.getByRole("button", { name: "Place order · ₹520" })).toBeVisible();
  await guest.getByLabel(/Any allergies/).fill("Peanut allergy");
  await axe(guest, "guest basket");
  await guest.getByRole("button", { name: "Place order · ₹520" }).click();
  await expect(guest.getByText("Order received by the kitchen.")).toBeVisible();
  await expect(guest.getByText("Received", { exact: true })).toHaveCount(2);
  await axe(guest, "guest order");

  // ----- kitchen: the ticket is already there, with the allergy in red -----
  await chef.page.goto("/");
  await expect(chef.page).toHaveURL(/\/kds$/);
  const ticket = chef.page.getByRole("article", { name: "Order 1, table T01" });
  await expect(ticket.getByText("ALLERGY · Peanut allergy")).toBeVisible();
  await expect(ticket.getByText("Extra hot")).toBeVisible();
  await axe(chef.page, "kitchen");
  await ticket.getByRole("button", { name: "Start all" }).click();
  // The guest's phone follows along without a refresh.
  await expect(guest.getByText("Preparing", { exact: true })).toHaveCount(2);
  await ticket.getByRole("button", { name: "Mark all ready" }).click();
  await expect(chef.page.getByRole("region", { name: "Ready, waiting for pickup" })).toBeVisible();
  await expect(guest.getByText("Ready", { exact: true })).toHaveCount(2);

  // ----- waiter: food to serve arrives on their phone -----
  await waiter.page.goto("/");
  await expect(waiter.page).toHaveURL(/\/staff$/);
  const serve = waiter.page.getByRole("article", { name: "Food ready to serve, table T01" });
  await expect(serve.getByText("Paneer tikka")).toBeVisible();
  await axe(waiter.page, "waiter tasks");
  await serve.getByRole("button", { name: "I'm on it" }).click();
  await serve.getByRole("button", { name: "Served" }).click();
  await expect(waiter.page.getByText("All clear")).toBeVisible();
  await expect(guest.getByText("Served", { exact: true })).toHaveCount(2);
  await expect(chef.page.getByText("No open tickets")).toBeVisible();

  // ----- guest calls the waiter; the call lands live and the guest hears back -----
  await guest.getByRole("button", { name: "Service" }).click();
  await guest.getByRole("button", { name: "Call waiter" }).click();
  await expect(guest.getByText("Sent, waiting for staff")).toBeVisible();
  await axe(guest, "guest service");
  const callCard = waiter.page.getByRole("article", { name: "Call waiter, table T01" });
  await expect(callCard).toBeVisible();
  await expect(callCard.getByText(/Reminder in/)).toBeVisible();
  await callCard.getByRole("button", { name: "I'm on it" }).click();
  await expect(guest.getByText("Someone is on the way")).toBeVisible();
  await callCard.getByRole("button", { name: "Attended" }).click();
  await expect(guest.getByText("Someone is on the way")).toHaveCount(0);

  // ----- waiter takes a second order at the table -----
  await waiter.page.getByRole("button", { name: "Order", exact: true }).click();
  await waiter.page.getByRole("radio", { name: "T02" }).click();
  await waiter.page.getByRole("button", { name: "Add Masala papad" }).click();
  await axe(waiter.page, "waiter order");
  await waiter.page.getByRole("button", { name: /Review 1 for table T02/ }).click();
  await waiter.page.getByRole("button", { name: "Send to kitchen" }).click();
  await expect(waiter.page.getByText("Order sent to the kitchen for table T02")).toBeVisible();
  await axe(waiter.page, "waiter tables");
  await expect(chef.page.getByRole("article", { name: "Order 2, table T02" })).toBeVisible();

  // ----- bill, then the manager closes the table from the live floor -----
  await guest.getByRole("button", { name: "Bill", exact: true }).click();
  await expect(guest.getByText("₹546")).toBeVisible(); // 520 + 5% tax
  await page.goto("/app/live");
  await expect(page.getByText("2/3")).toBeVisible();
  await axe(page, "live floor");
  await page.getByRole("button", { name: /^Table T01, Dining/ }).click();
  await expect(page.getByRole("dialog").getByText("Allergy: Peanut allergy")).toBeVisible();
  await axe(page, "live table");
  await page.getByRole("dialog").getByRole("button", { name: "Close table" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Close table" }).click();
  await expect(page.getByRole("button", { name: /^Table T01, Needs reset/ })).toBeVisible();
  await expect(guest.getByRole("heading", { name: "Thank you for visiting" })).toBeVisible();
  await axe(guest, "guest ended");
  // The reset task reaches the floor; finishing it frees the table.
  const reset = waiter.page.getByRole("article", { name: "Reset table, table T01" });
  await waiter.page.getByRole("button", { name: /^Tasks/ }).click();
  await reset.getByRole("button", { name: "I'm on it" }).click();
  await reset.getByRole("button", { name: "Table is ready" }).click();
  await expect(page.getByRole("button", { name: /^Table T01, Free/ })).toBeVisible();

  for (const c of [chef.ctx, waiter.ctx, guestCtx]) await c.close();
});

test("a QR code that isn't active says so plainly", async ({ page }) => {
  await page.goto("/t/this-token-does-not-exist");
  await expect(page.getByRole("heading", { name: "This QR code isn't active" })).toBeVisible();
  await axe(page, "guest unknown qr");
});
