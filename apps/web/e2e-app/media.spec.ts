import { expect, test } from "@playwright/test";
import { axe, restaurant, uid } from "./helpers";

const API = "http://127.0.0.1:8010";

test("a manager adds a site connector and a camera that comes through it", async ({ page, request }) => {
  await restaurant(page, uid());
  await page.goto("/app/cameras");
  // This test server has no media server: connectors send pictures over HTTPS instead, and the page says so.
  await expect(page.getByText(/about one picture a second/)).toBeVisible();

  // ----- a connector token is shown once -----
  await page.getByRole("button", { name: "Add connector" }).click();
  await page.getByRole("dialog").getByLabel("Where will it run?").fill("Billing counter PC");
  await page.getByRole("dialog").getByRole("button", { name: "Create token" }).click();
  const dialog = page.getByRole("dialog", { name: "Connector token" });
  const token = (await dialog.locator("code").first().innerText()).trim();
  expect(token).toMatch(/^dcc_/);
  await expect(dialog.getByText("DCC_TOKEN")).toBeVisible();
  await axe(page, "connector token");
  await page.getByRole("button", { name: "I've saved it" }).click();
  await expect(page.getByText("Never connected · 0 cameras")).toBeVisible();

  // ----- a camera on the restaurant's private network, read by that connector -----
  await page.getByRole("button", { name: "Add your first camera" }).click();
  const add = page.getByRole("dialog");
  await add.getByLabel("Name").fill("Patio");
  await add.getByLabel("Source").selectOption({ label: "Through a site connector" });
  await expect(add.getByLabel("Site connector")).toHaveValue(/.+/);
  await expect(add.getByLabel("Where is the camera reached?")).toHaveCount(0);
  await add.getByLabel("Stream address").fill("rtsp://admin:pw@192.168.1.64:554/s1");
  await axe(page, "add relayed camera");
  await add.getByRole("button", { name: "Add camera" }).click();
  const card = page.getByRole("listitem", { name: "Patio" });
  await expect(card.getByText("Through Billing counter PC")).toBeVisible();
  await expect(card.getByText("Waiting for the connector")).toBeVisible();
  await expect(page.getByText("admin:pw")).toHaveCount(0);
  await expect(card.getByRole("button", { name: "Watch live" })).toHaveCount(1); // near-live from the connector's pictures

  // ----- the connector program signs in, gets only its camera, and reports it is relaying -----
  const auth = { authorization: `Bearer ${token}` };
  const cfg = await (await request.get(`${API}/api/v1/connector/config`, { headers: auth })).json();
  expect(cfg.cameras.map((c: { name: string }) => c.name)).toEqual(["Patio"]);
  const beat = await request.post(`${API}/api/v1/connector/heartbeat`, { headers: auth, data: { version: "0.1.0", cameras: [{ id: cfg.cameras[0].id, status: "relaying" }] } });
  expect(beat.ok()).toBeTruthy();
  await expect(card.getByText("Relaying to the cloud")).toBeVisible();
  await expect(page.getByText(/Connected · version 0\.1\.0 · 1 cameras/)).toBeVisible();

  // ----- revoked: the token stops working at once -----
  await page.getByRole("button", { name: "Revoke Billing counter PC" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Revoke" }).click();
  await expect(page.getByText("No connector.", { exact: false })).toBeVisible();
  expect((await request.get(`${API}/api/v1/connector/config`, { headers: auth })).status()).toBe(401);
});
