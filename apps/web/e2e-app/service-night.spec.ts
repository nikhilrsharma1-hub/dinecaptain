import { expect, test, type Browser, type BrowserContext, type Page } from "@playwright/test";
import fs from "node:fs";
import { call, PASSWORD, restaurant, uid } from "./helpers";

/**
 * One whole dinner service, every app at once, each person on their own device, with a video of every screen.
 * Runs against the local test server by default, or a real deployment with DC_BASE=https://app.staging.example.
 * Only runs when DC_SCENARIO is set: it is a recorded walkthrough, slower than the regular suites it overlaps.
 */
const BASE = process.env.DC_BASE ?? "http://localhost:4174";
const OUT = process.env.DC_VIDEO_DIR ?? "test-results/service-night";
const ADMIN = process.env.DC_ADMIN_EMAIL; // a platform admin on that deployment (DC_PLATFORM_ADMINS), for the last scene
test.use({ launchOptions: { slowMo: Number(process.env.DC_SLOWMO ?? 150) } });
test.skip(!process.env.DC_SCENARIO, "recorded walkthrough; set DC_SCENARIO=1");

type Device = { ctx: BrowserContext; page: Page; who: string };
const steps: { t: number; who: string; text: string }[] = [];
let t0 = 0;

const SIZES = { desktop: { width: 1280, height: 800 }, tablet: { width: 1024, height: 768 }, phone: { width: 390, height: 844 } };

async function device(browser: Browser, who: string, kind: keyof typeof SIZES): Promise<Device> {
  const size = SIZES[kind];
  const ctx = await browser.newContext({
    baseURL: BASE, viewport: size, deviceScaleFactor: 1, isMobile: kind === "phone", hasTouch: kind !== "desktop",
    locale: "en-IN", timezoneId: "Asia/Kolkata", recordVideo: { dir: `${OUT}/${who.split(" ")[0].toLowerCase()}`, size },
  });
  // A caption strip on every screen saying whose device it is and what they are doing. It ignores the pointer.
  await ctx.addInitScript((label: string) => {
    const paint = () => {
      if (!document.body || document.getElementById("dc-cap")) return;
      const el = document.createElement("div");
      el.id = "dc-cap";
      el.setAttribute("aria-hidden", "true");
      el.style.cssText = "position:fixed;left:0;right:0;bottom:0;z-index:2147483647;pointer-events:none;background:rgba(17,24,39,.86);color:#fff;font:600 15px/1.3 system-ui,sans-serif;padding:6px 10px";
      el.textContent = `${label} · ${sessionStorage.getItem("dc-cap") ?? ""}`;
      document.body.appendChild(el);
    };
    document.addEventListener("DOMContentLoaded", paint);
    new MutationObserver(paint).observe(document, { childList: true, subtree: true });
  }, who);
  const page = await ctx.newPage();
  return { ctx, page, who };
}

/** Caption the step on that person's screen and in the step log. */
async function say(d: Device, text: string) {
  steps.push({ t: (Date.now() - t0) / 1000, who: d.who, text });
  await d.page.evaluate(([who, t]) => {
    try { sessionStorage.setItem("dc-cap", t); } catch { /* about:blank */ }
    const el = document.getElementById("dc-cap");
    if (el) el.textContent = `${who} · ${t}`;
  }, [d.who, text]).catch(() => undefined);
}
const beat = (p: Page, ms = 900) => p.waitForTimeout(ms);

async function join(owner: Page, d: Device, role: string) {
  const invite = await call<{ link: string }>(owner, "post", "/staff/invites", { email: `${role}.${uid()}@example.com`, role });
  const token = invite.link.split("token=")[1];
  await say(d, `opens the invite link and joins as ${role}`);
  await d.page.goto(`/join#token=${token}`);
  await d.page.getByLabel("Your full name").fill(d.who.split(" (")[0]);
  await d.page.getByLabel("Choose a password").fill(PASSWORD);
  await d.page.getByRole("button", { name: "Accept invite" }).click();
  await expect(d.page).not.toHaveURL(/\/join/);
}

test("service night: booking, walk-ins, QR orders, kitchen, waiter, takeaway, split bill, till, reports, reset links", async ({ browser }) => {
  test.setTimeout(15 * 60_000);
  fs.mkdirSync(OUT, { recursive: true });
  const tag = uid();
  const remote = !BASE.includes("localhost");

  // Everyone's device starts recording at the same moment, so the videos line up side by side.
  const owner = await device(browser, "Asha (owner)", "desktop");
  const cashier = await device(browser, "Meera (cashier)", "desktop");
  const chef = await device(browser, "Arjun (chef, KDS)", "tablet");
  const host = await device(browser, "Kabir (host)", "tablet");
  const waiter = await device(browser, "Rahul (waiter)", "phone");
  const guest = await device(browser, "Guest at T01", "phone");
  const caller = await device(browser, "Online customer", "phone");
  const all = [owner, cashier, chef, host, waiter, guest, caller];
  t0 = Date.now();
  for (const d of all) await say(d, "waiting");

  // ---------- 1. the owner opens a restaurant and sets up the menu and tables ----------
  await say(owner, "signs up a new restaurant");
  const { qr } = await restaurant(owner.page, tag);
  await call(owner.page, "put", "/reception/online", { enabled: true });
  await owner.page.goto("/app/customers");
  await say(owner, "turns on online takeaway");
  await owner.page.getByLabel(/Takeaway: order ahead online/).check();
  await expect(owner.page.getByText("Saved").first()).toBeVisible();
  const tenantHost = (await call(owner.page, "get", "/qr-kit")).host as string;
  const site = remote ? `https://${tenantHost}` : `http://${tenantHost}:4174`;
  await say(owner, "opens the menu: dishes, prices, spice options");
  await owner.page.goto("/app/menu");
  await expect(owner.page.getByText("Paneer tikka").first()).toBeVisible();
  await beat(owner.page);

  // ---------- 2. the team joins from their own phones and tablets ----------
  await join(owner.page, chef, "chef");
  await join(owner.page, waiter, "waiter");
  await join(owner.page, cashier, "cashier");
  await join(owner.page, host, "manager"); // the host runs reception, a manager's screen
  await say(chef, "kitchen screen opens by itself");
  await chef.page.goto("/");
  await expect(chef.page).toHaveURL(/\/kds$/);
  await say(waiter, "waiter app opens by itself");
  await waiter.page.goto("/");
  await expect(waiter.page).toHaveURL(/\/staff$/);

  // ---------- 3. the cashier opens the till ----------
  await say(cashier, "opens the till with ₹1000 float");
  await cashier.page.goto("/");
  await expect(cashier.page).toHaveURL(/\/app\/billing$/);
  await cashier.page.getByRole("button", { name: "Open till shift" }).click();
  await cashier.page.getByLabel("Cash in the drawer now (₹)").fill("1000");
  await cashier.page.getByRole("button", { name: "Open shift" }).click();
  await expect(cashier.page.getByText("Cash expected in drawer")).toBeVisible();

  // ---------- 4. a customer books a table online; it lands on reception ----------
  await say(caller, "books a table for 4 on the restaurant's /reserve page");
  await caller.page.goto(`${site}/reserve`);
  await caller.page.getByLabel("Your name").fill("Mehta");
  await caller.page.getByLabel("Phone").fill("98765 43210");
  await caller.page.getByLabel("Guests").selectOption("4");
  const later = new Date(Date.now() + 75 * 60_000);
  const ist = new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).formatToParts(later);
  const part = (k: string) => ist.find((p) => p.type === k)!.value;
  await caller.page.getByLabel("Date").fill(`${part("year")}-${part("month")}-${part("day")}`);
  await caller.page.getByLabel("Time").fill(`${part("hour")}:${part("minute")}`);
  await caller.page.getByLabel("Anything we should know?").fill("Anniversary, window seat");
  await caller.page.getByRole("button", { name: "Request booking" }).click();
  await expect(caller.page.getByRole("heading", { name: "Booking received" })).toBeVisible();
  await say(host, "the online booking appears on reception");
  await host.page.goto("/app/reception");
  // Bookings for a day after midnight IST show on that day's list.
  const booking = host.page.getByRole("listitem", { name: /^Mehta, 4 guests/ });
  if (!(await booking.isVisible().catch(() => false))) await host.page.getByLabel("Day", { exact: true }).fill(`${part("year")}-${part("month")}-${part("day")}`);
  await expect(booking).toBeVisible();
  await expect(booking.getByText("Online")).toBeVisible();
  await beat(host.page);

  // ---------- 5. a guest at T01 scans the QR and orders, with an allergy ----------
  await say(guest, "scans the QR on table T01");
  await guest.page.goto(qr);
  await expect(guest.page.getByText("Table T01 · Indoor")).toBeVisible();
  await say(guest, "adds 2 masala papad and paneer tikka, extra hot");
  await guest.page.getByRole("button", { name: "Add Masala papad" }).click();
  await guest.page.getByRole("button", { name: "One more Masala papad" }).click();
  await guest.page.getByRole("button", { name: "Add Paneer tikka" }).click();
  const sheet = guest.page.getByRole("dialog");
  await sheet.getByLabel("Extra hot").check();
  await sheet.getByRole("button", { name: "Add · ₹340" }).click();
  await guest.page.getByRole("button", { name: /View your order/ }).click();
  await guest.page.getByLabel(/Any allergies/).fill("Peanut allergy");
  await say(guest, "places the order · ₹520, peanut allergy noted");
  await guest.page.getByRole("button", { name: "Place order · ₹520" }).click();
  await expect(guest.page.getByText("Order received by the kitchen.")).toBeVisible();

  // ---------- 6. kitchen gets it live, allergy in red ----------
  const ticket = chef.page.getByRole("article", { name: "Order 1, table T01" });
  await say(chef, "ticket arrives live with the allergy in red");
  await expect(ticket.getByText("ALLERGY · Peanut allergy")).toBeVisible();
  await expect(ticket.getByText("Extra hot")).toBeVisible();
  await beat(chef.page);
  await say(chef, "starts cooking");
  await ticket.getByRole("button", { name: "Start all" }).click();
  await say(guest, "sees ‘Preparing’ without refreshing");
  await expect(guest.page.getByText("Preparing", { exact: true })).toHaveCount(2);

  // ---------- 7. a walk-in waits, then the host seats them at T02 ----------
  await say(host, "adds a walk-in, Kapoor, to the waiting list");
  await host.page.getByRole("button", { name: "Add to waiting list" }).click();
  await host.page.getByRole("dialog").getByLabel("Name").fill("Kapoor");
  await host.page.getByRole("dialog").getByRole("button", { name: "Add" }).click();
  const waiting = host.page.getByRole("listitem", { name: "Kapoor, 2 guests" });
  await expect(waiting.getByText(/Waiting 0 min of 15 quoted/)).toBeVisible();
  await say(host, "tells Kapoor the table is ready and seats them at T02");
  await waiting.getByRole("button", { name: "Told table is ready" }).click();
  await waiting.getByRole("button", { name: "Seat" }).click();
  await host.page.getByRole("dialog").getByText("T02", { exact: true }).click();
  await host.page.getByRole("dialog").getByRole("button", { name: "Seat at table" }).click();
  await expect(host.page.getByText("Nobody waiting.")).toBeVisible();

  // ---------- 8. food ready → waiter serves; guest sees each step ----------
  await say(chef, "marks the order ready");
  await ticket.getByRole("button", { name: "Mark all ready" }).click();
  await expect(guest.page.getByText("Ready", { exact: true })).toHaveCount(2);
  const serve = waiter.page.getByRole("article", { name: "Food ready to serve, table T01" });
  await say(waiter, "‘food ready’ task pops up; takes it and serves");
  await expect(serve.getByText("Paneer tikka")).toBeVisible();
  await serve.getByRole("button", { name: "I'm on it" }).click();
  await serve.getByRole("button", { name: "Served" }).click();
  await expect(guest.page.getByText("Served", { exact: true })).toHaveCount(2);
  await expect(chef.page.getByText("No open tickets")).toBeVisible();

  // ---------- 9. guest calls the waiter ----------
  await say(guest, "taps Service → Call waiter");
  await guest.page.getByRole("button", { name: "Service" }).click();
  await guest.page.getByRole("button", { name: "Call waiter" }).click();
  await expect(guest.page.getByText("Sent, waiting for staff")).toBeVisible();
  const callCard = waiter.page.getByRole("article", { name: "Call waiter, table T01" });
  await say(waiter, "call from T01 arrives; ‘I'm on it’");
  await expect(callCard).toBeVisible();
  await callCard.getByRole("button", { name: "I'm on it" }).click();
  await expect(guest.page.getByText("Someone is on the way")).toBeVisible();
  await say(guest, "sees ‘Someone is on the way’");
  await beat(waiter.page);
  await callCard.getByRole("button", { name: "Attended" }).click();

  // ---------- 10. waiter takes Kapoor's order at T02 on the phone ----------
  await say(waiter, "takes Kapoor's order at T02");
  await waiter.page.getByRole("button", { name: "Order", exact: true }).click();
  await waiter.page.getByRole("radio", { name: "T02" }).click();
  await waiter.page.getByRole("button", { name: "Add Masala papad" }).click();
  await waiter.page.getByRole("button", { name: /Review 1 for table T02/ }).click();
  await waiter.page.getByRole("button", { name: "Send to kitchen" }).click();
  await expect(waiter.page.getByText("Order sent to the kitchen for table T02")).toBeVisible();
  const t02 = chef.page.getByRole("article", { name: "Order 2, table T02" });
  await say(chef, "T02's ticket arrives");
  await expect(t02).toBeVisible();

  // ---------- 11. takeaway ordered online, accepted, cooked, paid, handed over ----------
  await say(caller, "orders takeaway from the restaurant's /order page");
  await caller.page.goto(`${site}/order`);
  await expect(caller.page.getByRole("heading", { name: "Order ahead, collect when it's ready" })).toBeVisible();
  await caller.page.getByRole("button", { name: "Add Masala papad" }).click();
  await caller.page.getByRole("button", { name: /Review and order/ }).click();
  await caller.page.getByLabel("Name for the order").fill("Ravi");
  await caller.page.getByLabel("Mobile number").fill("98765 11111");
  await caller.page.getByRole("button", { name: /Place order/ }).click();
  await expect(caller.page).toHaveURL(/\/pickup\//);
  const code = (await caller.page.getByRole("region", { name: "Pickup code" }).locator("p.tnum").innerText()).trim();
  await say(caller, `gets pickup code ${code} and a live status page`);
  await say(owner, "accepts the takeaway order at the counter");
  await owner.page.goto("/app/takeaway");
  const card = owner.page.getByRole("listitem", { name: `Takeaway ${code}, Ravi` });
  await card.getByRole("button", { name: "Accept" }).click();
  const tw = chef.page.getByRole("article", { name: new RegExp(`Takeaway ${code}`) });
  await say(chef, "cooks T02 and the takeaway, marks both ready");
  await t02.getByRole("button", { name: "Start all" }).click();
  await t02.getByRole("button", { name: "Mark all ready" }).click();
  await tw.getByRole("button", { name: /Start all/ }).click();
  await tw.getByRole("button", { name: /Mark all ready/ }).click();
  await expect(card.getByText("Ready")).toBeVisible();
  await say(cashier, `takes ₹ for takeaway ${code} at the counter`);
  await cashier.page.getByRole("list", { name: "Occupied tables" }).getByRole("button", { name: new RegExp(code) }).click();
  await cashier.page.getByRole("button", { name: /Issue bill|Take payment/ }).first().click();
  if (await cashier.page.getByRole("dialog").count() === 0) await cashier.page.getByRole("button", { name: "Take payment" }).click();
  const twPay = cashier.page.getByRole("dialog");
  const due = await twPay.getByLabel("Amount towards the bill (₹)").inputValue();
  await twPay.getByLabel("Cash handed over (₹)").fill(due);
  await twPay.getByRole("button", { name: /^Record ₹/ }).click();
  await expect(cashier.page.getByText("Payment recorded")).toBeVisible();
  await say(owner, `checks pickup code ${code} and hands it over`);
  await card.getByRole("button", { name: "Hand over" }).click();
  await owner.page.getByLabel("Pickup code").fill(code);
  await owner.page.getByRole("button", { name: "Hand over" }).last().click();
  await expect(owner.page.getByText("Handed over")).toBeVisible();
  await say(caller, "status page turns to ‘Collected’ by itself");
  await expect(caller.page.getByRole("listitem").filter({ hasText: "Collected" })).toHaveAttribute("aria-current", "step", { timeout: 20_000 });

  // ---------- 12. T01 splits the bill: one pays online, the cashier takes the rest in cash ----------
  await say(guest, "opens the bill, splits it 2 ways, adds 10% tip");
  await guest.page.getByRole("button", { name: "Bill", exact: true }).click();
  await guest.page.getByRole("button", { name: "Finish and pay" }).click();
  await guest.page.getByRole("button", { name: "More people" }).click();
  await expect(guest.page.getByText("2 people · ₹273 each")).toBeVisible();
  await guest.page.getByRole("button", { name: "10%" }).click();
  await say(guest, "pays their share online (sandbox, no real money)");
  await guest.page.getByRole("button", { name: "Pay ₹300.30 (your share)" }).click();
  await expect(guest.page.getByText("Test mode. No real money moves.")).toBeVisible();
  await beat(guest.page);
  await guest.page.getByRole("button", { name: "Approve test payment" }).click();
  await expect(guest.page.getByText("Left to pay")).toBeVisible();
  await say(cashier, "sees T01's online payment, takes the other ₹273 in cash");
  const desk = cashier.page;
  await desk.getByRole("list", { name: "Occupied tables" }).getByRole("button", { name: /T01/ }).click();
  await expect(desk.getByText(/Online · ₹273/)).toBeVisible();
  await desk.getByRole("button", { name: "Take payment" }).click();
  const pay = desk.getByRole("dialog");
  await expect(pay.getByLabel("Amount towards the bill (₹)")).toHaveValue("273");
  await pay.getByLabel("Cash handed over (₹)").fill("500");
  await expect(pay.getByText("Change to give back: ₹227")).toBeVisible();
  await beat(desk);
  await pay.getByRole("button", { name: "Record ₹273" }).click();
  await expect(desk.getByText("Payment recorded")).toBeVisible();
  await say(guest, "phone says ‘Paid in full’ by itself");
  await expect(guest.page.getByText("Paid in full. Thank you!")).toBeVisible();
  await say(cashier, "prints the GST receipt");
  const href = await desk.getByRole("link", { name: "Print" }).getAttribute("href");
  const receipt = await cashier.ctx.newPage();
  await receipt.goto(href!);
  await expect(receipt.getByRole("article", { name: /^Bill INV-/ }).getByText("GST 5%")).toBeVisible();
  await receipt.close();
  await say(cashier, "closes table T01");
  await desk.getByRole("button", { name: "Close table" }).click();
  await desk.getByRole("dialog").getByRole("button", { name: "Close table" }).click();
  await expect(guest.page.getByRole("heading", { name: "Thank you for visiting" })).toBeVisible();
  await say(guest, "sees ‘Thank you for visiting’");

  // ---------- 13. reset task → T01 free again on the live floor ----------
  await say(owner, "watches the live floor");
  await owner.page.goto("/app/live");
  await expect(owner.page.getByRole("button", { name: /^Table T01, Needs reset/ })).toBeVisible();
  const reset = waiter.page.getByRole("article", { name: "Reset table, table T01" });
  await say(waiter, "clears and resets T01");
  await waiter.page.getByRole("button", { name: /^Tasks/ }).click();
  await reset.getByRole("button", { name: "I'm on it" }).click();
  await reset.getByRole("button", { name: "Table is ready" }).click();
  await say(owner, "T01 turns free on the live floor");
  await expect(owner.page.getByRole("button", { name: /^Table T01, Free/ })).toBeVisible();

  // ---------- 14. the booked party arrives and is seated at T01 ----------
  await say(host, "Mehta's party arrives; seats them at T01");
  await booking.getByRole("button", { name: "Seat" }).click();
  await host.page.getByRole("dialog").getByText("T01", { exact: true }).click();
  await host.page.getByRole("dialog").getByRole("button", { name: "Seat at table" }).click();
  await expect(host.page.getByRole("listitem", { name: /Table T01, occupied/ })).toBeVisible();

  // ---------- 15. Kapoor (T02) pays by UPI at the desk ----------
  await say(cashier, "T02 pays by UPI; closes the table");
  await desk.getByRole("list", { name: "Occupied tables" }).getByRole("button", { name: /T02/ }).click();
  await desk.getByRole("button", { name: /Issue bill|Take payment/ }).first().click();
  if (await desk.getByRole("dialog").count() === 0) await desk.getByRole("button", { name: "Take payment" }).click();
  await desk.getByRole("dialog").getByRole("tab", { name: "UPI" }).click();
  await desk.getByRole("dialog").getByRole("button", { name: /^Record ₹/ }).click();
  await expect(desk.getByText("Payment recorded")).toBeVisible();
  await desk.getByRole("button", { name: "Close table" }).click();
  await desk.getByRole("dialog").getByRole("button", { name: "Close table" }).click();

  // ---------- 16. end of shift: the drawer, the report and E-Operator agree ----------
  // Cash in: ₹273 from T01 plus the takeaway's cash. The till tells us what it expects; the count must match it.
  await say(cashier, "counts the drawer and closes the shift");
  const expected = (await desk.getByText("Cash expected in drawer").locator("xpath=following-sibling::dd").innerText()).replace(/[₹,]/g, "");
  expect(Number(expected)).toBeGreaterThan(1273); // float + T01's ₹273 cash + the takeaway's cash
  await desk.getByRole("button", { name: "Count and close" }).click();
  await desk.getByLabel("Cash counted in the drawer (₹)").fill(expected);
  await desk.getByRole("button", { name: "Close shift" }).click();
  await expect(desk.getByText("The drawer matches.")).toBeVisible();
  await desk.getByRole("button", { name: "Done" }).click();
  await say(owner, "reads the daily report");
  await owner.page.goto("/app/reports");
  await expect(owner.page.getByRole("heading", { name: "Daily report" })).toBeVisible();
  await expect(owner.page.getByText("plus ₹27.30 in tips")).toBeVisible();
  await beat(owner.page, 1500);
  await say(owner, "asks E-Operator how the night went");
  await owner.page.goto("/app/operator");
  await expect(owner.page.getByText(/Recorded sales today: ₹[\d,]+ from 3 orders/)).toBeVisible();
  await expect(owner.page.getByText("Table T01 paid ₹300.30 online.")).toBeVisible();
  await beat(owner.page, 1500);

  // ---------- 17. the waiter forgot their password: the owner hands over a reset link ----------
  await say(owner, "makes Rahul a password reset link (no email needed)");
  await owner.page.goto("/app/staff");
  await owner.page.getByRole("button", { name: "Manage Rahul" }).click();
  await owner.page.getByRole("menuitem", { name: "Password reset link" }).click();
  const dlg = owner.page.getByRole("dialog", { name: "Password reset link" });
  const link = await dlg.getByLabel("Password reset link").inputValue();
  await beat(owner.page, 1200);
  await dlg.getByRole("button", { name: "Done" }).click().catch(() => owner.page.keyboard.press("Escape"));
  await say(waiter, "opens the link, picks a new password, signs back in");
  await waiter.page.goto(link);
  await waiter.page.getByLabel("New password", { exact: true }).fill("Kulfi-On-A-Stick-31");
  await waiter.page.getByLabel("Confirm new password").fill("Kulfi-On-A-Stick-31");
  await waiter.page.getByRole("button", { name: "Save new password" }).click();
  await expect(waiter.page.getByText("Password changed.")).toBeVisible();
  const waiterEmail = (await call<{ members: { full_name: string; email: string }[] }>(owner.page, "get", "/staff")).members.find((m) => m.full_name.startsWith("Rahul"))!.email;
  await waiter.page.getByLabel("Email").fill(waiterEmail);
  await waiter.page.getByLabel("Password", { exact: true }).fill("Kulfi-On-A-Stick-31");
  await waiter.page.getByRole("button", { name: "Sign in" }).click();
  await expect(waiter.page).toHaveURL(/\/staff$/);

  // ---------- 18. DineCaptain support sees the restaurant in /admin ----------
  if (ADMIN) {
    await say(host, "(now DineCaptain support) opens the platform admin page");
    await host.page.goto("/login");
    const r = await host.page.request.post("/api/v1/auth/login", { data: { email: ADMIN, password: PASSWORD } });
    expect(r.ok(), `platform admin ${ADMIN} must exist on ${BASE} with the test password`).toBeTruthy();
    await host.page.goto("/admin");
    await host.page.getByLabel("Search restaurants").fill(`Coastal Table ${tag}`);
    const row = host.page.getByRole("row", { name: new RegExp(`Coastal Table ${tag}`) });
    await expect(row).toContainText("3 tables");
    await say(host, "sees tables, staff, orders and paid totals for this restaurant");
    await beat(host.page, 2000);
  }

  for (const d of all) await say(d, "done");
  await beat(owner.page, 1500);
  fs.writeFileSync(`${OUT}/steps.json`, JSON.stringify({ base: BASE, tag, started: new Date(t0).toISOString(), steps }, null, 1));
  for (const d of all) await d.ctx.close();
});
