/**
 * Mission 45: four starts belong to the platform's own organization (a continuity check, a check of what runs out, a change of
 * an access key, a simulated comparison). Where a condition is missing the page names it and leads to where it is met; it is
 * never silently without its start. Portals as the backend answers them. Hermetic fixture backend (project
 * "connected-fixtures"): synthetic; the server side of the same way is test_m45_platform_own_brand.py.
 */
import { expect, test, type Page } from "@playwright/test";
import { MOCK_CONTINUITY_RUNS } from "../src/mock/guardian";
import { MOCK_SECURITY_CONTROLS, MOCK_SECURITY_EVENTS } from "../src/mock/workflows";
import { CTX_ADMIN, client, installM37, posts, summary, type Handler } from "./fixtures/m37-backend";
import { m41Gets, portalMe } from "./fixtures/m41-backend";

const EMPTY = { items: [], next_cursor: null, synthetic: true };
const OWN = "platform-operator", BRAND = "fx-own-brand";
const FORM = { "/continuity": "guardian-form", "/lifecycle": "guardian-form", "/security": "w23-form", "/benchmark": "benchmark-mock-form" } as const;
const PATHS = Object.keys(FORM) as (keyof typeof FORM)[];
const brand = (brand_id: string, tenant_id: string) => ({ brand_id, tenant_id, name: "Fixture Own Brand", voice_summary: null, memory_item_count: 0, synthetic: true });

type Who = "admin" | "both" | "publisher";
/** The answers for somebody of the platform's organization, which has `own` brands. */
function team(who: Who, own: boolean, reading = false): Record<string, unknown> {
  const roles = who === "admin" ? ["platform_admin"] : who === "both" ? ["platform_admin", "publisher"] : ["publisher"];
  const items = own && !reading ? [brand(BRAND, OWN)] : reading ? [brand("fx-brand-b", "fx-client-a")] : [];
  return {
    ...m41Gets("admin"),
    context: { ...CTX_ADMIN, actor_id: `fx-${who}`, roles },
    "portal/me": { ...portalMe("admin"), actor_id: `fx-${who}`, roles, platform_role: who === "publisher" ? "platform_operator" : "platform_admin" },
    brands: { ...EMPTY, items },
    channels: EMPTY,
    "platform/clients": { items: [{ ...summary(1), tenant_id: "fx-client-a", display_name: "Fixture Client A" }], total: 1, limit: 100, offset: 0 },
    [`clients/${OWN}`]: { ...client(), tenant_id: OWN, name: OWN, display_name: "Fixture Operator", entitlements: null, brands: own ? [{ brand_id: BRAND, name: "Fixture Own Brand", status: "active", settings: {}, version: 1 }] : [] },
    "continuity/runs": EMPTY,
    "lifecycle/runs": EMPTY,
    "security/controls": MOCK_SECURITY_CONTROLS,
    "security/credentials": { brand_id: BRAND, connectors: [], rotation_max_days: 90, note: "fixture", synthetic: true },
    "security/events": EMPTY,
    "benchmark/definition": { composed_script: {}, deliverables: [], niche: {}, orders: [], rules: [], samples: [], stages: [] },
    "benchmark/plan": {
      brand_id: null, by_provider: [], conflicts: [], fits: true, label: "fixture", left_out: [], lines: [], live_command: null, max_usd: null, media_store: "local", mode: "live", pending_owner: [],
      providers: {}, stage: "smoke", stage_maximum: "PENDING_OWNER", store_uploads: null, synthetic: true,
    },
    "benchmark/runs": EMPTY,
  };
}
/** An access key can be recorded for a client too, so /security names no missing brand and shows its form while a client is read. */
const STARTS = PATHS.filter((p) => p !== "/security");
const note = (page: Page) => page.getByTestId("platform-start");
async function sizes(page: Page) {
  for (const [width, height] of [[1440, 900], [390, 844]] as const) {
    await page.setViewportSize({ width, height });
    await expect(note(page).getByRole("link")).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  }
}

for (const path of STARTS) {
  test(`${path}: without a brand of its own the page says so and leads to where the administrator adds one`, async ({ page }) => {
    const log = await installM37(page, team("admin", false));
    await page.goto(path); // no client chosen
    await expect(note(page)).toContainText("only for a brand of the platform's own organization. It has no brand yet.");
    await sizes(page);
    await installM37(page, team("admin", false, true));
    await page.goto(`${path}?tenant=fx-client-a&brand=fx-brand-b`); // reading a client
    await expect(note(page)).toHaveAttribute("data-state", "no-brand");
    await expect(page.getByTestId(FORM[path])).toHaveCount(0);
    await expect(note(page)).toHaveCount(1);
    await sizes(page);
    await expect(note(page).getByRole("link")).toHaveAttribute("href", `/platform/clients/${OWN}`);
    expect(log.calls.filter((c) => c.method !== "GET" && /^(continuity|lifecycle|security|benchmark)\//.test(c.path))).toEqual([]);
  });
}

for (const path of PATHS) {
  test(`${path}: with a brand but without the role the page names the role, and a client can still be chosen`, async ({ page }) => {
    await installM37(page, team("admin", true));
    await page.goto(path);
    await expect(note(page)).toHaveAttribute("data-state", "no-role");
    await expect(note(page)).toContainText("Another person approves the result.");
    await expect(note(page).getByRole("link")).toHaveAttribute("href", `/workspace?tenant=${OWN}&tab=team`);
    await expect(page.getByTestId(FORM[path])).toHaveCount(0);
    await sizes(page);
    const clients = page.getByTestId("client-read-bar-tenant");
    await expect(clients.locator("option:checked")).toHaveText("The platform's own organization");
    await clients.selectOption("fx-client-a");
    await expect(page).toHaveURL(/tenant=fx-client-a&brand=fx-brand-a/);
  });

  test(`${path}: whoever may start it finds the start, also from the page of a client`, async ({ page }) => {
    await installM37(page, team("publisher", true));
    await page.goto(path);
    for (const [width, height] of [[1440, 900], [390, 844]] as const) {
      await page.setViewportSize({ width, height });
      await expect(page.getByTestId(FORM[path])).toBeVisible();
    }
    await expect(note(page)).toHaveCount(0);
    if (path === "/security") return;
    await installM37(page, team("both", true));
    await page.goto(`${path}?tenant=fx-client-a&brand=fx-brand-b`);
    await expect(note(page)).toHaveAttribute("data-state", "elsewhere");
    await expect(page.getByTestId(FORM[path])).toHaveCount(0);
    await note(page).getByRole("link", { name: "Open this page for Fixture Own Brand" }).click();
    await expect(page.getByTestId(FORM[path])).toBeVisible();
    await expect(page).toHaveURL(new RegExp(`${path}$`));
  });

  test(`${path}: a client's editor is told whose page it is, and nothing is asked for`, async ({ page }) => {
    const log = await installM37(page, m41Gets("editor"));
    for (const [width, height] of [[1440, 900], [390, 844]] as const) {
      await page.setViewportSize({ width, height });
      await page.goto(path);
      await expect(page.getByTestId("portal-guard")).toContainText("kept by the platform team");
    }
    await expect(page.getByTestId(FORM[path])).toHaveCount(0);
    expect(log.calls.filter((c) => /^(continuity|lifecycle|security|benchmark)\//.test(c.path))).toEqual([]);
  });
}

test("a check started from the page is about the platform's own brand and names it", async ({ page }) => {
  const done = { ...MOCK_CONTINUITY_RUNS.items[0], failure_message: "fixture: no watchdog" };
  const start: Handler = (c) => (c.method === "POST" && c.path === "continuity/checks" ? { status: 202, body: done } : undefined);
  const log = await installM37(page, team("publisher", true), start);
  await page.goto("/continuity");
  await page.getByTestId("guardian-submit").click();
  await expect(page.getByTestId("guardian-result")).toBeVisible();
  const sent = posts(log.calls, "continuity/checks");
  expect(sent).toHaveLength(1);
  expect(sent[0].body).toMatchObject({ brand_id: BRAND, from_records: true });
  expect(sent[0].search).toBe("");
});

test("an administrator records the change of a key for the client they read, and both limits are said", async ({ page }) => {
  const done = { ...MOCK_SECURITY_EVENTS.items[0], approval_id: "fx-approval-w23", approval_decision: "PENDING", status: "AWAITING_APPROVAL" };
  const start: Handler = (c) => (c.method === "POST" && c.path === "security/credential-events" ? { status: 202, body: done } : undefined);
  const log = await installM37(page, team("admin", false, true), start);
  await page.goto("/security"); // no client chosen: the chooser, no word about a brand of the platform
  await expect(page.getByTestId("client-read-choose")).toBeVisible();
  await expect(note(page)).toHaveCount(0);
  await page.goto("/security?tenant=fx-client-a&brand=fx-brand-b");
  await expect(page.getByTestId("client-read")).toContainText("Read-only, except for the record of a change of an access key.");
  const limits = page.getByTestId("w23-limits");
  for (const [width, height] of [[1440, 900], [390, 844]] as const) {
    await page.setViewportSize({ width, height });
    await expect(limits).toContainText("This record changes no key");
    await expect(limits).toContainText("a planned channel of the brand, not the account that is really connected");
    await expect(limits).toContainText("Somebody of the client who approves decides about it, never the person who recorded it.");
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  }
  await page.getByTestId("w23-connector").fill("fx-brand-b-youtube-1");
  await page.getByTestId("w23-grantee").fill("A27");
  await page.getByTestId("w23-description").fill("The key of this channel was renewed");
  await page.getByTestId("w23-submit").click();
  await expect(page.getByTestId("w23-result")).toBeVisible();
  const sent = posts(log.calls, "security/credential-events");
  expect(sent).toHaveLength(1);
  expect(sent[0].body).toMatchObject({ brand_id: "fx-brand-b", connector_id: "fx-brand-b-youtube-1" });
  expect(new URLSearchParams(sent[0].search).get("tenant_id")).toBe("fx-client-a");
});
