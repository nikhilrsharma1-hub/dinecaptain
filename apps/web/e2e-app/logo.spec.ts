import { expect, test } from "@playwright/test";
import { axe, restaurant, uid } from "./helpers";

// A real 16x16 red PNG, so the browser can decode and re-encode it.
const PNG = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAIAAACQkWg2AAAAFklEQVR4nGM4YGBAEmIY1TCqYfhqAACs5yAQdgOnkgAAAABJRU5ErkJggg==", "base64");

test("an owner uploads a logo and it shows in the app and on the QR cards", async ({ page }) => {
  await restaurant(page, uid());
  await page.goto("/app/settings?tab=branding");
  await page.locator('input[type="file"]').setInputFiles({ name: "logo.png", mimeType: "image/png", buffer: PNG });
  await expect(page.getByText("Logo saved")).toBeVisible();
  await expect(page.getByText("Change logo")).toBeVisible();
  const src = await page.locator("fieldset img").first().getAttribute("src");
  expect(src).toMatch(/^\/api\/v1\/public\/logo\/.+\?v=\d+$/);
  expect((await page.request.get(src!)).headers()["content-type"]).toBe("image/png");
  await axe(page, "branding with logo");

  await page.goto("/app/qr");
  await expect(page.locator(`img[src="${src}"]`).first()).toBeVisible();

  await page.goto("/app/settings?tab=branding");
  await page.getByRole("button", { name: "Remove" }).click();
  await expect(page.getByText("Upload logo")).toBeVisible();
});
