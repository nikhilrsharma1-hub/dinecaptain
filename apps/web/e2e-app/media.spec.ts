import { expect, test } from "@playwright/test";
import { axe, restaurant, uid } from "./helpers";

const API = "http://127.0.0.1:8010";

const FOUND = {
  networks: ["192.168.1.0/24"], checked_every_address: false, at: 1700000000,
  devices: [
    { host: "192.168.1.64", vendor: "hikvision", model: "DS-7616NI-Q1", http_port: 80, recorder: true, rtsp_open: true },
    { host: "192.168.1.221", vendor: "dahua", model: "DH-IPC-HDW1230T1", recorder: false, rtsp_open: true },
  ],
};

test("a manager adds a connector, it finds the cameras, and one login adds them", async ({ page, request }) => {
  await restaurant(page, uid());
  await page.goto("/app/cameras");

  // ----- one click from the empty page: no token, no README, no command line -----
  await page.getByRole("button", { name: "Find my cameras automatically" }).click();
  await page.getByRole("dialog").getByLabel("Which computer will it run on?").fill("Billing counter PC");
  await page.getByRole("dialog").getByRole("button", { name: "Add connector" }).click();
  const row = page.getByRole("listitem", { name: "Connector Billing counter PC" });
  await expect(row.getByText("Not opened on the restaurant's computer yet")).toBeVisible();
  await expect(row.getByText("Download it on a computer at the restaurant that stays on")).toBeVisible();
  await expect(row.getByText("The download isn't published on this installation yet.")).toBeVisible(); // this test server has no builds
  const code = (await row.getByLabel("Pairing code").innerText()).trim();
  expect(code).toMatch(/^[A-Z2-9]{4}-[A-Z2-9]{4}$/);
  await expect(page.getByText(/README|python3|DCC_TOKEN/)).toHaveCount(0);
  await axe(page, "connector download");

  // ----- the program on the restaurant's computer pairs with the code from its file name, then reports what it found -----
  const paired = await (await request.post(`${API}/api/v1/connector/pair`, { data: { code } })).json();
  expect(paired.connector).toBe("Billing counter PC");
  const auth = { authorization: `Bearer ${paired.token}` };
  await expect(row.getByText("Searching the restaurant's network for cameras…")).toBeVisible();
  expect((await request.post(`${API}/api/v1/connector/heartbeat`, { headers: auth, data: { version: "0.3.0", platform: "Windows AMD64", found: FOUND } })).ok()).toBeTruthy();
  await expect(row.getByText(/Connected · Windows · version 0\.3\.0 · 0 cameras/)).toBeVisible();
  await expect(row.getByRole("listitem", { name: "DS-7616NI-Q1 at 192.168.1.64" })).toBeVisible();
  await expect(row.getByText("Dahua camera · 192.168.1.221")).toBeVisible();

  // ----- the recorder's login, typed once -----
  await row.getByRole("button", { name: "Add cameras from DS-7616NI-Q1 at 192.168.1.64" }).click();
  const dialog = page.getByRole("dialog", { name: "Add cameras from DS-7616NI-Q1 (192.168.1.64)" });
  await dialog.getByLabel("Password", { exact: true }).fill("s3cret!");
  await axe(page, "recorder login");
  await dialog.getByRole("button", { name: "Find its cameras" }).click();
  await expect(dialog.getByText("Asking Billing counter PC to read the camera list…")).toBeVisible();
  const cfg = await (await request.get(`${API}/api/v1/connector/config`, { headers: auth })).json();
  expect(cfg.poll_seconds).toBe(3);
  const job = cfg.jobs[0];
  expect(job).toMatchObject({ type: "read", host: "192.168.1.64", login: { username: "admin", password: "s3cret!" } });
  await request.post(`${API}/api/v1/connector/heartbeat`, { headers: auth, data: { results: [{ id: job.id, ok: true, result: {
    model: "DS-7616NI-Q1", rtsp_open: true, cameras: [
      { number: 1, name: "Entrance", online: true, stream: "rtsp://192.168.1.64:554/Streaming/Channels/102" },
      { number: 2, name: "Kitchen", online: false, stream: "rtsp://192.168.1.64:554/Streaming/Channels/202" },
    ] } }] } });  // prettier-ignore

  // ----- tick and add: online cameras are ticked already -----
  await expect(dialog.getByLabel("Add camera 1")).toBeChecked();
  await expect(dialog.getByLabel("Add camera 2")).not.toBeChecked();
  await expect(dialog.getByText("No signal")).toBeVisible();
  await dialog.getByLabel("Add camera 2").check();
  await dialog.getByLabel("Name for camera 1").fill("Front door");
  await axe(page, "pick cameras");
  await dialog.getByRole("button", { name: "Add 2 cameras" }).click();
  await expect(page.getByText("2 cameras added")).toBeVisible();
  const card = page.getByRole("listitem", { name: "Front door" });
  await expect(card.getByText("Through Billing counter PC")).toBeVisible();
  await expect(page.getByRole("listitem", { name: "Kitchen" })).toBeVisible();
  await expect(page.getByText("s3cret")).toHaveCount(0);

  // ----- the connector gets the cameras with the login inside, and reports it is sending them -----
  const cfg2 = await (await request.get(`${API}/api/v1/connector/config`, { headers: auth })).json();
  const front = cfg2.cameras.find((c: { name: string }) => c.name === "Front door");
  expect(front.local_url).toBe("rtsp://admin:s3cret%21@192.168.1.64:554/Streaming/Channels/102");
  await request.post(`${API}/api/v1/connector/heartbeat`, { headers: auth, data: { cameras: [{ id: front.id, status: "relaying" }] } });
  await expect(card.getByText("Relaying to the cloud")).toBeVisible();
  // The card shows the camera's newest picture once the connector has sent one (and says so until then).
  await expect(card.getByText("No recent picture.", { exact: false })).toBeVisible();
  const jpeg = Buffer.from("/9j/4AAQSkZJRgABAQEASABIAAD/2wBDAP//////////////////////////////////////////////////////////////////////////////////////wAALCAABAAEBAREA/8QAFAABAAAAAAAAAAAAAAAAAAAAA//EABQQAQAAAAAAAAAAAAAAAAAAAAD/2gAIAQEAAD8AN//Z", "base64");
  expect((await request.post(`${API}/api/v1/connector/frames/${front.id}`, { headers: { ...auth, "content-type": "image/jpeg" }, data: jpeg })).status()).toBe(204);
  await expect(card.getByRole("img", { name: "Latest picture from Front door" })).toBeVisible({ timeout: 10_000 });
  await row.getByRole("button", { name: "Add cameras from DS-7616NI-Q1 at 192.168.1.64" }).click();
  await expect(page.getByRole("dialog").getByText("Find its cameras", { exact: false })).toBeVisible(); // a new login is needed to add more
  await page.getByRole("dialog").getByRole("button", { name: "Cancel" }).click();

  // ----- removed: it stops at once -----
  await row.getByRole("button", { name: "Remove Billing counter PC" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Remove" }).click();
  await expect(page.getByText("No connector yet.", { exact: false })).toBeVisible();
  expect((await request.get(`${API}/api/v1/connector/config`, { headers: auth })).status()).toBe(401);
});
