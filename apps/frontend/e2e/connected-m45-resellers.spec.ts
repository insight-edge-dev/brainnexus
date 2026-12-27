/** Mission 45 (CA44-V4C24): own branding for resellers. Fixture backend; the rules are proved by test_m45_resellers. */
import { expect, test, type Page } from "@playwright/test";
import { portalNav } from "../src/lib/portal";
import { usable } from "./fixtures/a11y";
import { err, installM37, posts, type Handler } from "./fixtures/m37-backend";
import { m41Gets, portalMe, serveMedia } from "./fixtures/m41-backend";
import * as w from "./fixtures/work";

const SHOTS = process.env.BN_E2E_SHOTS;
const R = "platform/resellers", ID = "11111111-1111-4111-8111-111111111111", REF = "22222222-2222-4222-8222-222222222222", AS = "33333333-3333-4333-8333-333333333333";
const CLIENTS = [{ tenant_id: "fx-agency", name: "Fixture Agency Ltd" }, { tenant_id: "fx-client-a", name: "Fixture Client A" }];
const LOOK = { version: 2, shown_name: "Fixture Agency", button_colour: "#f2c14e", accent_colour: "#f2c14e", logo: { brand_id: "fx-agency-one", reference_id: REF, title: "Logo", held_because: null }, sender_name: "Fixture Agency", sender_address: "hello@agency.example", note: "Agreed with the owner", recorded_by: "fx-admin", recorded_at: w.WT };
const assigned = (over: Record<string, unknown> = {}) => ({ assignment_id: AS, tenant_id: "fx-client-a", client: "Fixture Client A", starts_on: "2026-12-01", ends_on: "2027-06-30", state: "in_force", note: "Contract of the agency", assigned_by: "fx-admin", ended_at: null, ended_because: null, ended_by: null, ...over });
const reseller = (over: Record<string, unknown> = {}) => ({ reseller_id: ID, name: "Fixture Agency Ltd", home_tenant_id: "fx-agency", home: "Fixture Agency Ltd", note: "Agreed with the owner", recorded_by: "fx-admin", recorded_at: w.WT, look: LOOK, clients: [assigned()], ...over });
const board = (resellers: unknown[] = []) => ({ resellers, clients: CLIENTS });
const LIST = { items: [], total: 0, limit: 25, offset: 0 };
const PNG = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==", "base64");

async function open(page: Page, first: unknown, handler?: Handler, kind: Parameters<typeof m41Gets>[0] = "admin") {
  const log = await installM37(page, m41Gets(kind, { "platform/clients": LIST, "platform/plans": { items: [] }, [R]: first }), handler);
  await page.goto("/platform/clients");
  return log;
}
async function shots(page: Page, name: string) {
  for (const [width, height] of [[1440, 900], [768, 1024], [390, 844]] as const) {
    await page.setViewportSize({ width, height });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth), `at ${width}`).toBeLessThanOrEqual(1);
    if (SHOTS) await page.screenshot({ path: `${SHOTS}/${name}-${width}.png`, fullPage: true });
  }
}

test("a reseller with its look and its clients; the sender is said to be only recorded", async ({ page }) => {
  await open(page, board([reseller({ clients: [assigned(), assigned({ assignment_id: AS.replace(/3/g, "4"), client: "Fixture Client B", state: "ended", ended_by: "fx-admin", ended_at: w.WT, ended_because: "The contract has ended" })] }), reseller({ reseller_id: ID.replace(/1/g, "5"), name: "Second Agency", home: null, home_tenant_id: null, look: null, clients: [] })]));
  const row = page.getByTestId("reseller").first();
  await expect(row.getByTestId("reseller-look")).toContainText("Shown name: Fixture Agency");
  await expect(row.getByTestId("reseller-look")).toContainText("Logo shown");
  await expect(row.getByTestId("reseller-look")).toContainText("hello@agency.example (recorded, not in use)");
  await expect(row.getByTestId("reseller-client").first()).toContainText("Fixture Client A, from 2026-12-01 until 2027-06-30");
  await expect(row.getByTestId("reseller-client").last()).toContainText("The contract has ended");
  await expect(row.getByTestId("reseller-end")).toHaveCount(1); // what has ended is not ended again
  await expect(page.getByTestId("reseller").last()).toContainText("No look recorded. Its clients see the usual look.");
  await shots(page, "resellers");
  await usable(page, "resellers");
});

test("empty at the start; recording, the look and the assignment send exactly what was typed", async ({ page }) => {
  let now: unknown[] = [];
  const log = await open(page, board(), (c) => {
    if (c.path === `${R}/${ID}/logos`) return { body: { logos: [{ brand_id: "fx-agency-one", brand: "Agency brand", reference_id: REF, title: "Logo", held_because: null }, { brand_id: "fx-agency-one", brand: "Agency brand", reference_id: REF.replace(/2/g, "6"), title: "Old logo", held_because: "waits for a decision" }] } };
    if (!c.path.startsWith(R)) return undefined;
    if (c.method === "POST") now = [c.path === R ? reseller({ look: null, clients: [] }) : c.path.endsWith("/looks") ? reseller({ clients: [] }) : reseller()];
    return { status: c.method === "POST" ? 201 : 200, body: board(now) };
  });
  await expect(page.getByTestId("resellers-empty")).toContainText("No reseller is recorded");
  await page.getByTestId("reseller-new").click();
  await expect(page.getByTestId("reseller-name")).toHaveValue("");
  await expect(page.getByTestId("reseller-home")).toHaveValue("");
  await page.getByTestId("reseller-name").fill("Fixture Agency Ltd");
  await page.getByTestId("reseller-home").selectOption("fx-agency");
  await page.getByTestId("reseller-new-dialog-reason").fill("Agreed with the owner");
  await page.getByTestId("reseller-new-dialog-submit").click();
  expect(posts(log.calls, R)[0].body).toEqual({ name: "Fixture Agency Ltd", home_tenant_id: "fx-agency", note: "Agreed with the owner" });

  await page.getByTestId("reseller-set-look").click();
  for (const f of ["name", "button", "accent", "sender", "address"]) await expect(page.getByTestId(`look-${f}`)).toHaveValue("");
  await page.getByTestId("look-name").fill("Fixture Agency");
  await page.getByTestId("look-button").fill("yellow");
  await page.getByTestId("reseller-look-dialog-reason").fill("Agreed with the owner");
  await expect(page.getByTestId("reseller-look-dialog-submit")).toBeDisabled(); // no colour is written like that
  await page.getByTestId("look-button").fill("#f2c14e");
  await expect(page.getByTestId("look-logo-pick").locator("option").nth(2)).toBeDisabled(); // not approved yet
  await page.getByTestId("look-logo-pick").selectOption({ index: 1 });
  await page.getByTestId("look-address").fill("hello@agency.example");
  if (SHOTS) for (const [width, height] of [[1440, 900], [390, 844]] as const) (await page.setViewportSize({ width, height }), await page.screenshot({ path: `${SHOTS}/reseller-look-${width}.png` }));
  await page.getByTestId("reseller-look-dialog-submit").click();
  expect(posts(log.calls, `${R}/${ID}/looks`)[0].body).toEqual({ shown_name: "Fixture Agency", button_colour: "#f2c14e", accent_colour: null, logo: { brand_id: "fx-agency-one", reference_id: REF }, sender_name: null, sender_address: "hello@agency.example", expected_version: 0, note: "Agreed with the owner" });

  await page.getByTestId("reseller-assign").click();
  await expect(page.getByTestId("reseller-assign-dialog-submit")).toBeDisabled();
  await page.getByTestId("assign-client").selectOption("fx-client-a");
  await page.getByTestId("assign-from").fill("2026-12-01");
  await page.getByTestId("reseller-assign-dialog-reason").fill("Contract of the agency");
  await page.getByTestId("reseller-assign-dialog-submit").click();
  expect(posts(log.calls, `${R}/${ID}/clients`)[0].body).toEqual({ tenant_id: "fx-client-a", starts_on: "2026-12-01", ends_on: null, note: "Contract of the agency" });
  await expect(page.getByTestId("reseller-client")).toHaveCount(1);
});

test("a refusal is shown in the dialog, and what was typed stays", async ({ page }) => {
  await open(page, board([reseller()]), (c) => (c.method === "POST" && c.path.endsWith("/looks") ? err(422, "LOOK_COLOUR_NOT_READABLE", "links in this colour cannot be read on the dark pages: take a lighter one") : undefined));
  await page.getByTestId("reseller-set-look").click();
  await page.getByTestId("look-accent").fill("#203080");
  await page.getByTestId("reseller-look-dialog-reason").fill("Agreed with the owner");
  await page.getByTestId("reseller-look-dialog-submit").click();
  await expect(page.getByTestId("reseller-look-dialog")).toContainText("cannot be read");
  await expect(page.getByTestId("look-accent")).toHaveValue("#203080");
});

const OWN = { name: "Fixture Agency", button_colour: "#f2c14e", accent_colour: "#f2c14e", logo: { version: 2, on_dark: false } };
const mark = (page: Page) => page.locator(".topbar .brand");
const accent = (page: Page) => page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue("--accent").trim());

test("the people of an assigned client see that name, logo and colours; the operator stays named below", async ({ page }) => {
  await installM37(page, m41Gets("editor", { "portal/me": { ...portalMe("editor"), look: OWN } }));
  await page.route("**/api/sandbox/portal/look/preview**", (r) => r.fulfill({ body: PNG, contentType: "image/png" }));
  await page.goto("/content");
  await expect(page.getByTestId("look-name")).toHaveText("Fixture Agency");
  await expect(mark(page)).not.toContainText(/brain nexus|synapse/i);
  await expect(page.getByTestId("look-logo")).toHaveAttribute("src", "/api/sandbox/portal/look/preview?v=2");
  await expect(page).toHaveTitle(/ · Fixture Agency$/);
  await expect.poll(() => accent(page)).toBe("#f2c14e");
  await expect(page.locator(".app-footer")).toContainText("Fixture Agency, on the platform Brain Nexus");
  await shots(page, "reseller-client");
  await usable(page, "content of a client of a reseller");
});

test("without a record everything looks as always, for a client and for the platform's team", async ({ page }) => {
  await installM37(page, m41Gets("editor", { "portal/me": { ...portalMe("editor"), look: null } }));
  await page.goto("/content");
  await expect(mark(page)).toContainText("BRAIN NEXUS");
  await expect(page).toHaveTitle(/ · Brain Nexus$/);
  await expect(page.getByTestId("look-name")).toHaveCount(0);
  await expect(page.locator(".app-footer")).toContainText("Brain Nexus · Every file");
  expect(await accent(page)).toBe("#89dfea");
  await open(page, board(), undefined, "approver"); // the page of the platform's administrators offers a client's person no such card
  await expect(page.getByTestId("resellers")).toHaveCount(0);
});

/** All text of the page a person can come to read (closed parts and labels too) without the footer. */
const wording = (page: Page) => page.evaluate(() => {
  const copy = document.body.cloneNode(true) as HTMLElement;
  copy.querySelectorAll("script, style, noscript, template, .app-footer, next-route-announcer").forEach((e) => e.remove());
  const labels = [...copy.querySelectorAll("*")].flatMap((e) => ["aria-label", "title", "placeholder", "alt"].map((a) => e.getAttribute(a) ?? ""));
  return [document.title, copy.textContent ?? "", ...labels].join("\n");
});
const OPERATOR = /.{0,60}(brain ?nexus|synapse).{0,40}/gi;
const CLIENT_PAGES = [...new Set(portalNav("client").flatMap((g) => g.items.map((i) => i.href!)))];
for (let n = 0; n < CLIENT_PAGES.length; n += 8) {
  const part = CLIENT_PAGES.slice(n, n + 8);
  test(`an assigned client reads the operator's name only in the footer: ${part.join(" ")}`, async ({ page }) => {
    test.setTimeout(120_000);
    await installM37(page, m41Gets("editor", { "portal/me": { ...portalMe("editor"), look: OWN } }));
    await serveMedia(page);
    await page.route("**/api/sandbox/portal/look/preview**", (r) => r.fulfill({ body: PNG, contentType: "image/png" }));
    const found: string[] = [];
    for (const path of part) {
      await page.goto(path);
      await expect(page.locator("main h1").first(), path).toBeVisible();
      await expect(page.getByTestId("look-name"), path).toHaveText("Fixture Agency");
      await expect(page.locator(".app-footer"), path).toContainText("on the platform Brain Nexus");
      await expect(page, path).toHaveTitle(/Fixture Agency/);
      await page.waitForTimeout(400); // what the page reads itself
      found.push(...((await wording(page)).match(OPERATOR) ?? []).map((t) => `${path}: ${t.trim()}`));
    }
    expect(found).toEqual([]);
  });
}
