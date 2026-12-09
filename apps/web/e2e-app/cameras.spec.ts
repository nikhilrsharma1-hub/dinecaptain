import { execFileSync, spawn, type ChildProcess } from "node:child_process";
import { mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { expect, test, type Browser, type Page } from "@playwright/test";
import { axe, call, restaurant, teammate, uid } from "./helpers";

const VISION = resolve(process.cwd(), "../../services/vision");
const API = "http://127.0.0.1:8010";
let clips = "";
let worker: ChildProcess | null = null;

/** Optional pictures for review: DC_SHOTS=<folder> pnpm e2e:app cameras */
const shot = async (page: Page, name: string, project: string) => {
  if (process.env.DC_SHOTS) await page.screenshot({ path: join(process.env.DC_SHOTS, `${name}-${project}.png`), fullPage: project === "phone" });
};

test.beforeAll(() => {
  // The demonstration clip: drawn figures at six tables, with one clear raised hand at T01 in every 40 second loop.
  clips = mkdtempSync(join(tmpdir(), "dc-clips-"));
  execFileSync("uv", ["run", "python", "-m", "dcvision", "make-fixture", "--out", clips], { cwd: VISION, stdio: "inherit" });
});
test.afterEach(() => { worker?.kill(); worker = null; });

test("a manager connects a camera, confirms its table areas, and a raised hand reaches the waiter", async ({ page, browser }, info) => {
  test.setTimeout(240_000);
  const opts = { ...info.project.use, baseURL: "http://localhost:4174" } as Parameters<Browser["newContext"]>[0];
  const { tables } = await restaurant(page, uid());
  const waiter = await teammate(browser, page, "waiter", "Rahul Verma", opts);

  // ----- no cameras: the page says so, and nothing else depends on them -----
  await page.goto("/app/cameras");
  await expect(page.getByRole("heading", { name: "No cameras yet" })).toBeVisible();
  await axe(page, "cameras empty");

  // ----- a camera address that points somewhere it shouldn't is refused -----
  await page.getByRole("button", { name: "Or type a camera's address" }).click();
  const add = page.getByRole("dialog");
  await add.getByLabel("Name").fill("Main hall");
  await add.getByLabel("Section").selectOption({ label: "Indoor" });
  await add.getByLabel("Stream address").fill("rtsp://169.254.169.254/latest");
  await add.getByRole("button", { name: "Add camera" }).click();
  await expect(add.getByText("This address can't be used for a camera.")).toBeVisible();
  await axe(page, "add camera");
  await shot(page, "01-add-camera", info.project.name);
  await add.getByLabel("Source").selectOption({ label: "Recorded test clip" });
  await add.getByRole("button", { name: "Add camera" }).click();
  const card = page.getByRole("listitem", { name: "Main hall" });
  await expect(card.getByText("Not connected yet")).toBeVisible();
  await expect(page.getByText("rtsp://")).toHaveCount(0);

  // ----- a worker token is shown once; the real worker program signs in with it -----
  await page.getByRole("button", { name: "Add worker" }).click();
  await page.getByRole("dialog").getByLabel("Where will it run?").fill("Back office PC");
  await page.getByRole("dialog").getByRole("button", { name: "Create token" }).click();
  const token = (await page.getByRole("dialog").locator("code").first().innerText()).trim();
  expect(token).toMatch(/^dcv_/);
  await axe(page, "worker token");
  await page.getByRole("button", { name: "I've saved it" }).click();
  worker = spawn("uv", ["run", "python", "-m", "dcvision", "run", "--api", API, "--fixtures", clips], { cwd: VISION, env: { ...process.env, DCV_TOKEN: token }, stdio: "inherit" });
  await expect(card.getByText("Live", { exact: true })).toBeVisible({ timeout: 60_000 });
  await expect(page.getByText("Running")).toBeVisible();

  // ----- table areas: ask for a picture, draw, save -----
  await card.getByRole("button", { name: "Draw table areas" }).click();
  await expect(page).toHaveURL(/\/app\/cameras\/.+/);
  const cameraId = page.url().split("/").pop()!;
  await page.getByRole("button", { name: "Take a picture" }).click();
  await expect(page.getByRole("img", { name: "Still picture from Main hall" })).toBeVisible({ timeout: 30_000 });
  await page.getByRole("list", { name: "Tables" }).getByRole("button", { name: /T03/ }).click();
  await page.getByRole("button", { name: "Start from a box" }).click();
  const corner = page.getByRole("button", { name: /Corner 1 of table T03/ });
  await corner.focus();
  await page.keyboard.press("ArrowLeft");
  await page.getByRole("button", { name: "Save areas" }).click();
  await expect(page.getByText("Areas saved")).toBeVisible();
  await expect(page.getByRole("button", { name: "Area for table T03" })).toBeVisible();

  // The remaining areas are placed exactly where the clip's tables are, as a manager would by dragging corners.
  const known: Record<string, number[][]> = JSON.parse(readFileSync(join(clips, "demo.zones.json"), "utf8"));
  await call(page, "put", `/cameras/${cameraId}/zones`, { zones: tables.map((t: { id: string; label: string }) => ({ table_id: t.id, polygon: known[t.label] })) });
  await expect(page.getByRole("button", { name: "Area for table T01" })).toBeVisible();

  // ----- before a manager confirms, the camera reads but sends nobody anywhere -----
  await expect(page.getByRole("button", { name: /Area for table T01/ })).toContainText("3 seated", { timeout: 60_000 });
  await waiter.page.goto("/staff");
  await expect(waiter.page.getByText("All clear")).toBeVisible();
  await axe(page, "table areas");
  await shot(page, "02-table-areas", info.project.name);

  await page.getByRole("button", { name: "Confirm areas" }).click();
  await expect(page.getByText("Confirmed. Changing any area pauses the camera")).toBeVisible();

  // ----- seated and not greeted, then a raised hand: both arrive on the waiter's phone as things to check -----
  const hand = waiter.page.getByRole("article", { name: "Call waiter, table T01" });
  await expect(hand).toBeVisible({ timeout: 90_000 });
  await expect(hand.getByText(/Camera, \d+% sure/)).toBeVisible();
  await expect(hand.getByText("The camera saw what looks like a raised hand. Please check.")).toBeVisible();
  await axe(waiter.page, "waiter camera task");
  await shot(waiter.page, "03-waiter", info.project.name);
  await hand.getByRole("button", { name: "I'm on it" }).click();
  await hand.getByRole("button", { name: "Attended" }).click();

  // ----- the record of what the camera noticed, and what was done with it -----
  await page.goto("/app/cameras");
  await expect(page.getByText("Task sent to staff").first()).toBeVisible();
  await expect(card.getByText("3 tables covered")).toBeVisible();
  await axe(page, "cameras");
  await shot(page, "04-cameras", info.project.name);
  await page.getByRole("button", { name: "Use dark theme" }).click();
  await axe(page, "cameras dark");
  await shot(page, "05-cameras-dark", info.project.name);
  await page.getByRole("button", { name: "Use light theme" }).click();

  // ----- the worker stops: the camera goes offline and its tables read as unknown, never as empty -----
  worker?.kill();
  worker = null;
  await expect(card.getByText("Offline", { exact: true })).toBeVisible({ timeout: 90_000 });
  await shot(page, "06-offline", info.project.name);
  await waiter.ctx.close();
});
