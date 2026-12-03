import { expect, type Page } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";

export const PASSWORD = "Tandoor-Nights-42";
export const uid = () => Math.random().toString(36).slice(2, 8);

export async function axe(page: Page, label: string) {
  // Let entrance animations finish: a half-faded dialog has no meaningful contrast to measure.
  await page.evaluate(() => Promise.all(document.getAnimations().filter((a) => a.effect?.getComputedTiming().iterations !== Infinity).map((a) => a.finished.catch(() => undefined))));
  const r = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
  expect(r.violations.map((v) => `${label}: ${v.id} ${v.nodes.map((n) => `${n.target.join(" ")} [${n.any.map((a) => a.message).join("; ")}]`).slice(0, 3).join(", ")}`)).toEqual([]);
}

export async function signUp(page: Page, name: string, email: string, restaurant: string) {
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
