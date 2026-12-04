import { expect, type Browser, type BrowserContext, type Page } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";

export const PASSWORD = "Tandoor-Nights-42";
export const uid = () => Math.random().toString(36).slice(2, 8);

export async function axe(page: Page, label: string) {
  // Let entrance animations and colour transitions finish: a half-faded dialog has no meaningful contrast to measure.
  // Two frames first, so a transition from a state change that just rendered (a button turning primary) has started.
  await page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))));
  await page.evaluate(() => Promise.all(document.getAnimations().filter((a) => a.effect?.getComputedTiming().iterations !== Infinity).map((a) => a.finished.catch(() => undefined))));
  const r = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
  expect(r.violations.map((v) => `${label}: ${v.id} ${v.nodes.map((n) => `${n.target.join(" ")} [${n.any.map((a) => a.message).join("; ")}]`).slice(0, 3).join(", ")}`)).toEqual([]);
}

export async function signUp(page: Page, name: string, email: string, restaurant: string) {
  await page.goto("/signup");
  await page.getByLabel("Your full name").fill(name);
  await page.getByLabel("Work email").fill(email);
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByLabel("Confirm password", { exact: true }).fill(PASSWORD);
  await page.getByRole("button", { name: "Continue" }).click();
  await page.getByLabel("Restaurant name").fill(restaurant);
  await page.getByLabel(/I agree/).check();
  await page.getByRole("button", { name: "Create restaurant" }).click();
  await expect(page).toHaveURL(/\/app\/setup$/);
}

/** Call the API as the signed-in person in this page (cookies + CSRF header), to set a restaurant up quickly. */
export async function call<T = any>(page: Page, method: "post" | "put" | "get", path: string, data?: unknown): Promise<T> { // eslint-disable-line @typescript-eslint/no-explicit-any
  const csrf = (await page.context().cookies()).find((c) => c.name === "dc_csrf")?.value ?? "";
  const r = await page.request[method](`/api/v1${path}`, method === "get" ? {} : { data, headers: { "x-csrf-token": decodeURIComponent(csrf) } });
  expect(r.ok(), `${method} ${path}: ${await r.text()}`).toBeTruthy();
  return r.json();
}

export async function restaurant(page: Page, tag: string) {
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
export async function teammate(browser: Browser, owner: Page, role: string, name: string, opts: Parameters<Browser["newContext"]>[0]): Promise<{ ctx: BrowserContext; page: Page }> {
  const invite = await call<{ link: string }>(owner, "post", "/staff/invites", { email: `${role}.${uid()}@example.com`, role });
  const ctx = await browser.newContext(opts);
  const page = await ctx.newPage();
  const r = await page.request.post("/api/v1/invites/accept", { data: { token: invite.link.split("token=")[1], full_name: name, password: PASSWORD } });
  expect(r.ok(), await r.text()).toBeTruthy();
  return { ctx, page };
}
