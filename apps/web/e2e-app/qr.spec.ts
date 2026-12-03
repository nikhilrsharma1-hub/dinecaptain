import { expect, test } from "@playwright/test";
import { axe, call, restaurant, signUp, uid } from "./helpers";

test("owner prints branded table codes, and staff-opened tables keep a photographed code from starting a visit", async ({ page, browser }, info) => {
  test.skip(info.project.name === "phone", "owner setup is desktop; the guest side runs on a phone below");
  const tag = uid();
  const { tables } = await restaurant(page, tag);
  await page.goto("/app/qr");
  await expect(page.getByRole("heading", { name: "QR codes" })).toBeVisible();
  const cards = page.getByRole("article", { name: /Card for table/ });
  await expect(cards).toHaveCount(3);
  // Each card carries that table's own code, on the restaurant's included address.
  const kit = await call(page, "get", "/qr-kit");
  const urls = kit.sections.flatMap((s: { tables: { url: string }[] }) => s.tables.map((t) => t.url));
  for (const [i, url] of urls.entries()) {
    await expect(cards.nth(i).locator("svg[data-qr-url]")).toHaveAttribute("data-qr-url", url);
    expect(url).toMatch(new RegExp(`^http://[a-z0-9-]+\\.dinecaptain\\.localhost:4174/t/[\\w-]+$`));
  }
  await expect(page.getByRole("article", { name: "Restaurant menu card" })).toBeVisible();
  await axe(page, "qr kit");

  // Staff open tables first.
  await page.getByRole("radio", { name: /Staff open the table first/ }).click();
  await expect(page.getByRole("radio", { name: /Staff open the table first/ })).toHaveAttribute("aria-checked", "true");

  const phone = await browser.newContext({ viewport: { width: 412, height: 915 }, isMobile: true, hasTouch: true });
  const guest = await phone.newPage();
  await guest.goto(urls[0]);
  await expect(guest.getByRole("heading", { name: "Your table isn't open yet" })).toBeVisible();
  await axe(guest, "table not open");
  await call(page, "post", `/ops/tables/${tables[0].id}/seat`);
  // The guest's phone notices by itself.
  await expect(guest.getByRole("heading", { name: "Welcome. Order from your table." })).toBeVisible({ timeout: 15_000 });

  // Replacing a code stops the old printed one.
  await page.getByRole("button", { name: `Replace the code for table ${tables[1].label}` }).click();
  await page.getByRole("button", { name: "Replace code" }).click();
  await expect(page.getByText(`Table ${tables[1].label} has a new code`)).toBeVisible();
  const other = await phone.newPage();
  await other.goto(urls[1]);
  await expect(other.getByRole("heading", { name: "This QR code isn't active" })).toBeVisible();

  // The restaurant code opens the menu to browse, with no ordering.
  await guest.goto(kit.menu_url);
  await expect(guest.getByRole("heading", { name: "Our menu" })).toBeVisible();
  await expect(guest.getByText("Paneer tikka")).toBeVisible();
  await expect(guest.getByRole("button", { name: /^Add / })).toHaveCount(0);
  await axe(guest, "browse-only menu");
  await phone.close();

  // Print view: four cards to an A4 sheet, the print dialog stubbed out.
  await page.addInitScript(() => { window.print = () => undefined; });
  await page.goto("/app/qr/print?layout=sheet");
  await expect(page.getByRole("article", { name: /Card for table/ })).toHaveCount(3);
  await page.goto("/app/qr/print?layout=tent");
  await expect(page.getByRole("article", { name: /Card for table/ })).toHaveCount(6); // two faces per tent card
});

test("owner renames the included address without breaking old links, and gets guided DNS steps to share", async ({ page, browser }, info) => {
  test.skip(info.project.name === "phone", "settings flow is desktop");
  const tag = uid();
  await signUp(page, "Ravi Menon", `addr.${tag}@example.com`, `Harbour Kitchen ${tag}`);
  const before = await call(page, "get", "/domains");
  const oldHost = before.domains.find((d: { kind: string }) => d.kind === "default").hostname as string;

  await page.goto("/app/settings");
  await expect(page.getByRole("heading", { name: "Your DineCaptain address" })).toBeVisible();
  await page.getByRole("button", { name: "Change", exact: true }).click();
  const slug = `harbour-${tag}`;
  await page.getByLabel("New address").fill(slug);
  await page.getByRole("button", { name: "Save address" }).click();
  await expect(page.getByText(`Your address is now ${slug}.dinecaptain.localhost`)).toBeVisible();
  await expect(page.getByText(`Earlier address, still sending guests here: ${oldHost}`)).toBeVisible();

  // Someone opening the old address lands on the new one.
  const anon = await browser.newContext();
  const visitor = await anon.newPage();
  await visitor.goto(`http://${oldHost}:4174/login`);
  await expect(visitor).toHaveURL(`http://${slug}.dinecaptain.localhost:4174/login`);

  // Their own subdomain: records with the short names DNS panels want, steps per provider, and a link to share.
  await page.getByLabel("Connect a domain").fill(`order.${tag}.in`);
  await page.getByRole("button", { name: "Add domain" }).click();
  const item = page.getByRole("listitem", { name: `order.${tag}.in` });
  await expect(item.getByText("Waiting for DNS")).toBeVisible();
  await expect(item.getByText("edge.dinecaptain.test", { exact: true })).toBeVisible();
  await expect(item.getByText("_dc-verify.order", { exact: true })).toBeVisible();
  await item.getByLabel("Where is the domain's DNS managed?").selectOption("cloudflare");
  await expect(item.getByText(/DNS only/)).toBeVisible();
  await expect(item.getByRole("link", { name: "Send on WhatsApp" })).toHaveAttribute("href", /wa\.me/);
  await axe(page, "own domain guide");

  // A bare domain is connected with an A record to the platform's address.
  await page.getByLabel("Connect a domain").fill(`${tag}kitchen.in`);
  await page.getByRole("button", { name: "Add domain" }).click();
  const bare = page.getByRole("listitem", { name: `${tag}kitchen.in` });
  await expect(bare.getByText("203.0.113.10", { exact: true })).toBeVisible();

  // The web person opens the shared link: records and a check button, no account.
  const share = (await call(page, "get", "/domains")).domains.find((d: { hostname: string }) => d.hostname === `order.${tag}.in`).share_path;
  await visitor.goto(`http://localhost:4174${share}`);
  await expect(visitor.getByRole("heading", { name: `order.${tag}.in` })).toBeVisible();
  await expect(visitor.getByText(/Harbour Kitchen .* asked you to connect/)).toBeVisible();
  await expect(visitor.getByRole("button", { name: "Check DNS now" })).toBeVisible();
  await axe(visitor, "shared dns steps");
  await anon.close();
});
