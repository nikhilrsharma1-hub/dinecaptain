import { expect, test, type Page, type APIRequestContext } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";

const PASSWORD = "Tandoor-Nights-42";
const uid = () => Math.random().toString(36).slice(2, 8);

async function axe(page: Page, label: string) {
  const r = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
  expect(r.violations.map((v) => `${label}: ${v.id} ${v.nodes.map((n) => n.target.join(" ")).slice(0, 3).join(", ")}`)).toEqual([]);
}

async function lastMailLink(request: APIRequestContext, to: string, path: string) {
  const mails = await (await request.get(`/api/v1/dev/outbox?to=${encodeURIComponent(to)}`)).json();
  const m = (mails[0].body_text as string).match(new RegExp(`(/${path}#token=[\\w-]+)`));
  return m![1];
}

async function signUp(page: Page, name: string, email: string, restaurant: string) {
  await page.goto("/signup");
  await page.getByLabel("Your full name").fill(name);
  await page.getByLabel("Work email").fill(email);
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByRole("button", { name: "Continue" }).click();
  await page.getByLabel("Restaurant name").fill(restaurant);
  await page.getByLabel(/I agree/).check();
  await page.getByRole("button", { name: "Create restaurant" }).click();
  await expect(page).toHaveURL(/\/app\/setup$/);
}

test("owner signs up, sets up, invites a captain who joins; password reset works", async ({ page, browser, request }) => {
  const tag = uid();
  const owner = `owner.${tag}@example.com`;
  await page.goto("/");
  await expect(page).toHaveURL(/\/login$/);
  await axe(page, "login");

  // Validation shows inline, before any request.
  await page.goto("/signup");
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page.getByText("Tell us your name.")).toBeVisible();
  await axe(page, "signup errors");

  await signUp(page, "Asha Rao", owner, `Udupi Tiffin ${tag}`);
  await expect(page.getByRole("heading", { name: "Set up your restaurant" })).toBeVisible();
  await axe(page, "setup");

  await page.getByRole("link", { name: /Restaurant profile/ }).click();
  await page.getByLabel("Outlet address").fill("12th Main, Indiranagar, Bengaluru");
  await page.getByRole("button", { name: "Save and continue" }).click();
  await expect(page).toHaveURL(/\/setup\/brand$/);
  await page.getByRole("button", { name: "Use colour #b4462b" }).click();
  await axe(page, "brand");
  await page.getByRole("button", { name: "Save and continue" }).click();
  await expect(page).toHaveURL(/\/app\/staff$/);

  const captain = `captain.${tag}@example.com`;
  await page.getByRole("button", { name: "Invite staff" }).click();
  await page.getByLabel("Email address").fill(captain);
  await page.getByRole("radio", { name: /Captain/ }).check();
  await page.getByRole("button", { name: "Send invite" }).click();
  await expect(page.getByText(`We've emailed ${captain}`)).toBeVisible();
  await axe(page, "invite sent");
  await page.getByRole("button", { name: "Done", exact: true }).click();
  await expect(page.getByText(captain)).toBeVisible();

  // The captain opens the emailed link in their own browser and joins.
  const link = await lastMailLink(request, captain, "join");
  const ctx = await browser.newContext();
  const cap = await ctx.newPage();
  await cap.goto(link);
  await expect(cap.getByRole("heading", { name: `Join Udupi Tiffin ${tag}` })).toBeVisible();
  await axe(cap, "join");
  await cap.getByLabel("Your full name").fill("Ravi Kumar");
  await cap.getByLabel("Choose a password").fill("Filter-Coffee-Strong-8");
  await cap.getByRole("button", { name: "Accept invite" }).click();
  await expect(cap).toHaveURL(/\/app$/);
  await expect(cap.getByRole("link", { name: "Staff" })).toHaveCount(0); // captains don't manage staff
  await ctx.close();

  await page.reload();
  await expect(page.getByText("Ravi Kumar")).toBeVisible();
  await page.getByRole("button", { name: "Mark done" }).click();

  await page.goto("/app");
  await expect(page.getByText("3/12")).toBeVisible();
  await axe(page, "overview");

  // Sign out, forget the password, reset it, sign in with the new one.
  await page.getByRole("button", { name: "Account menu" }).click();
  await page.getByRole("menuitem", { name: "Sign out" }).click();
  await expect(page).toHaveURL(/\/login$/);
  await page.getByRole("link", { name: "Forgot password?" }).click();
  await expect(page.getByRole("heading", { name: "Reset your password" })).toBeVisible();
  await page.getByLabel("Email").fill(owner);
  await page.getByRole("button", { name: "Send reset link" }).click();
  await expect(page.getByRole("heading", { name: "Check your email" })).toBeVisible();
  await page.goto(await lastMailLink(request, owner, "reset-password"));
  await page.getByLabel("New password", { exact: true }).fill("Masala-Dosa-Morning-7");
  await page.getByLabel("Confirm new password").fill("Masala-Dosa-Morning-7");
  await page.getByRole("button", { name: "Save new password" }).click();
  await expect(page.getByText("Password changed.")).toBeVisible();
  await expect(page).toHaveURL(/\/login$/);
  await page.getByLabel("Email").fill(owner);
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByText(/don't match/)).toBeVisible();
  await page.getByLabel("Password", { exact: true }).fill("Masala-Dosa-Morning-7");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/app$/);
});

test("signed-out visitors are sent to sign in, and come back after", async ({ page }) => {
  const tag = uid();
  await signUp(page, "Kiran Das", `kiran.${tag}@example.com`, `Kiran's Kitchen ${tag}`);
  await page.getByRole("button", { name: "Account menu" }).click();
  await page.getByRole("menuitem", { name: "Sign out" }).click();
  await page.goto("/app/settings?tab=branding");
  await expect(page).toHaveURL(/\/login\?next=/);
  await page.getByLabel("Email").fill(`kiran.${tag}@example.com`);
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/app\/settings\?tab=branding$/);
  await expect(page.getByText("Guest app preview")).toBeVisible();
});

test("pages pass accessibility checks in dark mode", async ({ page }) => {
  const tag = uid();
  await page.emulateMedia({ colorScheme: "dark" });
  await page.goto("/login");
  await axe(page, "login dark");
  await signUp(page, "Dev Patel", `dev.${tag}@example.com`, `Patel Bhojanalay ${tag}`);
  await axe(page, "setup dark");
  for (const path of ["/app", "/app/staff", "/app/settings?tab=account", "/app/settings?tab=branding"]) {
    await page.goto(path);
    await page.waitForLoadState("networkidle");
    await axe(page, `${path} dark`);
  }
});
