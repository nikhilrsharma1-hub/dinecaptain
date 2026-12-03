import { expect, test, type Browser } from "@playwright/test";
import { axe, call, restaurant, teammate, uid } from "./helpers";

test("guests split the bill: one pays online, the cashier takes the rest, and the till, report and E-Operator agree", async ({ page, browser }, info) => {
  test.setTimeout(120_000);
  const opts = { ...info.project.use, baseURL: "http://localhost:4174" } as Parameters<Browser["newContext"]>[0];
  const { qr } = await restaurant(page, uid());
  const cashier = await teammate(browser, page, "cashier", "Meera Iyer", opts);
  const guestCtx = await browser.newContext(opts);
  const guest = await guestCtx.newPage();

  // ----- the cashier starts the day by opening the till -----
  await cashier.page.goto("/");
  await expect(cashier.page).toHaveURL(/\/app\/billing$/);
  await expect(cashier.page.getByText("No tables are occupied right now.")).toBeVisible();
  await cashier.page.getByRole("button", { name: "Open till shift" }).click();
  await cashier.page.getByLabel("Cash in the drawer now (₹)").fill("1000");
  await cashier.page.getByRole("button", { name: "Open shift" }).click();
  await expect(cashier.page.getByText("Cash expected in drawer")).toBeVisible();

  // ----- a table orders; the kitchen and floor do their part (driven through the API here, covered in live.spec) -----
  await guest.goto(qr);
  await guest.getByRole("button", { name: "Add Masala papad" }).click();
  await guest.getByRole("button", { name: "One more Masala papad" }).click();
  await guest.getByRole("button", { name: "Add Paneer tikka" }).click();
  await guest.getByRole("dialog").getByLabel("Extra hot").check();
  await guest.getByRole("dialog").getByRole("button", { name: "Add · ₹340" }).click();
  await guest.getByRole("button", { name: /View your order/ }).click();
  await guest.getByRole("button", { name: "Place order · ₹520" }).click();
  await expect(guest.getByText("Order received by the kitchen.")).toBeVisible();
  const kds = await call(page, "get", "/kds/tickets");
  for (const to of ["preparing", "ready"]) await call(page, "post", `/kds/tickets/${kds.tickets[0].order_id}`, { to });
  for (const t of (await call(page, "get", "/ops/board")).tasks) {
    await call(page, "post", `/ops/tasks/${t.id}/ack`);
    await call(page, "post", `/ops/tasks/${t.id}/done`);
  }

  // ----- guest asks for the bill, splits it in two, tips, and pays their half online -----
  await guest.getByRole("button", { name: "Bill", exact: true }).click();
  await axe(guest, "guest bill open");
  await guest.getByRole("button", { name: "Finish and pay" }).click();
  await expect(guest.getByText("Invoice INV-000001")).toBeVisible();
  await guest.getByRole("button", { name: "More people" }).click();
  await expect(guest.getByText("2 people · ₹273 each")).toBeVisible();
  await guest.getByRole("button", { name: "10%" }).click();
  await axe(guest, "guest bill pay");
  await guest.getByRole("button", { name: "Pay ₹300.30 (your share)" }).click();
  await expect(guest).toHaveURL(/\/pay\/sandbox\//);
  await expect(guest.getByText("Test mode. No real money moves.")).toBeVisible();
  await expect(guest.getByRole("heading", { name: "₹300.30" })).toBeVisible();
  await axe(guest, "sandbox pay");
  await guest.getByRole("button", { name: "Approve test payment" }).click();
  await expect(guest).toHaveURL(/\/t\/.+tab=bill/);
  await expect(guest.getByText("Paid so far")).toBeVisible();
  await expect(guest.getByText("Left to pay")).toBeVisible();
  await axe(guest, "guest bill part paid");

  // ----- the cashier sees the online payment and takes the other half in cash -----
  const desk = cashier.page;
  await desk.getByRole("list", { name: "Occupied tables" }).getByRole("button").click();
  await expect(desk.getByText("Invoice INV-000001", { exact: false })).toBeVisible();
  await expect(desk.getByText(/Online · ₹273/)).toBeVisible();
  await expect(desk.getByText(/Guest phone/)).toBeVisible();
  await axe(desk, "billing desk");
  await desk.getByRole("button", { name: "Take payment" }).click();
  const pay = desk.getByRole("dialog");
  await expect(pay.getByLabel("Amount towards the bill (₹)")).toHaveValue("273");
  await pay.getByLabel("Cash handed over (₹)").fill("500");
  await expect(pay.getByText("Change to give back: ₹227")).toBeVisible();
  await axe(desk, "take payment");
  await pay.getByRole("button", { name: "Record ₹273" }).click();
  await expect(desk.getByText("Payment recorded")).toBeVisible();
  await expect(desk.getByRole("button", { name: "Close table" })).toBeVisible();
  // The guest's phone hears about it without a refresh.
  await expect(guest.getByText("Paid in full. Thank you!")).toBeVisible();
  await axe(guest, "guest bill paid");

  // ----- printable receipt -----
  const href = await desk.getByRole("link", { name: "Print" }).getAttribute("href");
  const receipt = await cashier.ctx.newPage();
  await receipt.goto(href!);
  const paper = receipt.getByRole("article", { name: "Bill INV-000001" });
  await expect(paper.getByText("GST 5%")).toBeVisible();
  await expect(paper.getByText("₹546")).toBeVisible();
  await expect(paper.getByText("Paid in full. Thank you for visiting.")).toBeVisible();
  await axe(receipt, "receipt");
  await receipt.close();

  // ----- close the table, then count the drawer: 1000 float + 273 cash -----
  await desk.getByRole("button", { name: "Close table" }).click();
  await desk.getByRole("dialog").getByRole("button", { name: "Close table" }).click();
  await expect(desk.getByText("No tables are occupied right now.")).toBeVisible();
  await expect(guest.getByRole("heading", { name: "Thank you for visiting" })).toBeVisible();
  await desk.getByRole("button", { name: "Count and close" }).click();
  await desk.getByLabel("Cash counted in the drawer (₹)").fill("1273");
  await axe(desk, "close shift");
  await desk.getByRole("button", { name: "Close shift" }).click();
  await expect(desk.getByText("The drawer matches.")).toBeVisible();
  await desk.getByRole("button", { name: "Done" }).click();
  await desk.getByRole("button", { name: "Use dark theme" }).click();
  await axe(desk, "billing desk dark");

  // ----- the owner's daily report and E-Operator say the same thing -----
  await page.goto("/app/reports");
  await expect(page.getByRole("heading", { name: "Daily report" })).toBeVisible();
  await expect(page.getByText("plus ₹27.30 in tips")).toBeVisible();
  await expect(page.getByRole("row", { name: /Total ₹546 ₹27.30/ })).toBeVisible();
  await expect(page.getByRole("row", { name: /Cash 1 ₹273 ₹0/ })).toBeVisible();
  await axe(page, "daily report");

  await page.goto("/app/operator");
  await expect(page.getByRole("heading", { name: "The floor is quiet. Nothing is waiting." })).toBeVisible();
  await expect(page.getByText(/Recorded sales today: ₹546 from 1 order/)).toBeVisible();
  await expect(page.getByText("Table T01 paid ₹300.30 online.")).toBeVisible();
  await page.getByRole("button", { name: "How are sales today?" }).click();
  await expect(page.getByText(/Recorded sales today/)).toHaveCount(2);
  await axe(page, "e-operator");
  await page.getByRole("button", { name: "Use dark theme" }).click();
  await axe(page, "e-operator dark");

  for (const c of [cashier.ctx, guestCtx]) await c.close();
});

test("a declined online payment leaves the bill unpaid and the guest can try again", async ({ page, browser }, info) => {
  const opts = { ...info.project.use, baseURL: "http://localhost:4174" } as Parameters<Browser["newContext"]>[0];
  const { qr } = await restaurant(page, uid());
  const guestCtx = await browser.newContext(opts);
  const guest = await guestCtx.newPage();
  await guest.goto(qr);
  await guest.getByRole("button", { name: "Add Masala papad" }).click();
  await guest.getByRole("button", { name: /View your order/ }).click();
  await guest.getByRole("button", { name: "Place order · ₹90" }).click();
  await expect(guest.getByText("Order received by the kitchen.")).toBeVisible();
  await guest.getByRole("button", { name: "Bill", exact: true }).click();
  // The bill can't be frozen while the kitchen is still cooking for this table.
  await guest.getByRole("button", { name: "Finish and pay" }).click();
  await expect(guest.getByText(/The kitchen is still preparing 1 dish/)).toBeVisible();
  const kds = await call(page, "get", "/kds/tickets");
  for (const to of ["preparing", "ready"]) await call(page, "post", `/kds/tickets/${kds.tickets[0].order_id}`, { to });
  await guest.getByRole("button", { name: "Finish and pay" }).click();
  await guest.getByRole("button", { name: "Pay ₹94.50" }).click();
  await guest.getByRole("button", { name: "Decline test payment" }).click();
  await expect(guest).toHaveURL(/\/t\/.+tab=bill/);
  await expect(guest.getByRole("button", { name: "Pay ₹94.50" })).toBeVisible();
  await expect(guest.getByText("Paid in full")).toHaveCount(0);
  await guestCtx.close();
});
