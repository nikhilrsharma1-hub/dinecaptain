import { expect, test } from "@playwright/test";
import { axe, call, PASSWORD, signUp, uid } from "./helpers";

test("a manager hands a waiter who forgot their password a reset link", async ({ page, browser }) => {
  const tag = uid();
  await signUp(page, "Asha Rao", `asha.${tag}@example.com`, `Asha's Dhaba ${tag}`);
  const email = `ravi.${tag}@example.com`;
  const invite = await call<{ link: string }>(page, "post", "/staff/invites", { email, role: "waiter" });
  const joiner = await browser.newContext();
  const r = await joiner.request.post("/api/v1/invites/accept", { data: { token: invite.link.split("token=")[1], full_name: "Ravi Kumar", password: PASSWORD } });
  expect(r.ok()).toBeTruthy();

  await page.goto("/app/staff");
  await page.getByRole("button", { name: "Manage Ravi Kumar" }).click();
  await page.getByRole("menuitem", { name: "Password reset link" }).click();
  const dialog = page.getByRole("dialog", { name: "Password reset link" });
  await expect(dialog.getByText("Give this link to Ravi Kumar")).toBeVisible();
  await expect(dialog.getByRole("link", { name: "Send on WhatsApp" })).toHaveAttribute("href", /^https:\/\/wa\.me\/\?text=/);
  await axe(page, "reset link dialog");
  const link = await dialog.getByLabel("Password reset link").inputValue();
  expect(link).toMatch(/\/reset-password#token=/);

  // Ravi opens it on his own phone, where he is still signed in, and chooses a new password.
  const ravi = await joiner.newPage();
  await ravi.goto("/staff");
  await expect(ravi).toHaveURL(/\/staff$/);
  await ravi.goto(link);
  await ravi.getByLabel("New password", { exact: true }).fill("Kulfi-On-A-Stick-31");
  await ravi.getByLabel("Confirm new password").fill("Kulfi-On-A-Stick-31");
  await ravi.getByRole("button", { name: "Save new password" }).click();
  await expect(ravi.getByText("Password changed.")).toBeVisible();
  await ravi.getByLabel("Email").fill(email);
  await ravi.getByLabel("Password", { exact: true }).fill("Kulfi-On-A-Stick-31");
  await ravi.getByRole("button", { name: "Sign in" }).click();
  await expect(ravi).toHaveURL(/\/staff$/);
  await expect(ravi.getByRole("heading", { name: /Tasks|All clear/ }).first()).toBeVisible();
  await joiner.close();
});
