import { expect, test, type Page, type APIRequestContext } from "@playwright/test";
import { axe, PASSWORD, signUp, uid } from "./helpers";

async function lastMailLink(request: APIRequestContext, to: string, path: string) {
  const mails = await (await request.get(`/api/v1/dev/outbox?to=${encodeURIComponent(to)}`)).json();
  const m = (mails[0].body_text as string).match(new RegExp(`(/${path}#token=[\\w-]+)`));
  return m![1];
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
  await expect(page).toHaveURL(/\/app\/floor$/); // the next open step
  await page.getByRole("link", { name: "Staff" }).or(page.getByRole("button", { name: "Open menu" })).first().click();
  if (!page.url().endsWith("/app/staff")) await page.getByRole("link", { name: "Staff" }).click();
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
  await expect(cap).toHaveURL(/\/staff$/); // floor staff land on the screen they use all shift
  await expect(cap.getByText("All clear")).toBeVisible();
  await cap.getByRole("link", { name: "Open the management view" }).click();
  await expect(cap).toHaveURL(/\/app$/);
  await cap.goto("/app/live");
  await expect(cap.getByRole("heading", { name: "Live floor" })).toBeVisible();
  await expect(cap.getByRole("link", { name: "Staff" })).toHaveCount(0); // captains don't manage staff
  await ctx.close();

  await page.reload();
  await expect(page.getByText("Ravi Kumar")).toBeVisible();
  await page.getByRole("button", { name: "Mark step done" }).click();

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

test("the owner starts connecting their own domain and sees exactly what to add in DNS", async ({ page }) => {
  const tag = uid();
  await signUp(page, "Asha Rao", `domain.${tag}@example.com`, `Domain House ${tag}`);
  await page.goto("/app/settings");
  // The included address is live from the start.
  await expect(page.getByRole("heading", { name: "Your DineCaptain address" })).toBeVisible();
  await expect(page.getByText(/^https:\/\/domain-house-.*\.dinecaptain\.localhost$/)).toBeVisible();
  await page.getByLabel("Connect a domain").fill("10.0.0.5");
  await page.getByRole("button", { name: "Add domain" }).click();
  await expect(page.getByText("Enter a domain name, not an IP address.")).toBeVisible();
  const host = `order.dc-e2e-${tag}.in`;
  await page.getByLabel("Connect a domain").fill(`https://${host.toUpperCase()}/`);
  await page.getByRole("button", { name: "Add domain" }).click();
  const list = page.getByRole("list", { name: "Your domains" });
  const row = list.getByRole("listitem", { name: host });
  await expect(row.getByText("Waiting for DNS")).toBeVisible();
  await expect(row.getByText(`_dc-verify.${host}`)).toBeVisible();
  await expect(row.getByText("edge.dinecaptain.test", { exact: true })).toBeVisible();
  // Nothing is in DNS for this made-up name, so it must not go live.
  await row.getByRole("button", { name: "Check now" }).click();
  await expect(row.getByText(/Neither the CNAME nor the TXT record shows yet/)).toBeVisible({ timeout: 20_000 });
  await axe(page, "domains");
  if (process.env.DC_SHOTS) await page.screenshot({ path: `${process.env.DC_SHOTS}/07-domains-${test.info().project.name}.png`, fullPage: true });
  await row.getByRole("button", { name: `Remove ${host}` }).click();
  await page.getByRole("button", { name: "Remove domain" }).click();
  await expect(row).toHaveCount(0);
});
