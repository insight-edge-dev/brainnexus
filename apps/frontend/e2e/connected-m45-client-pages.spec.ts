/**
 * Mission 45: every page about one brand asks a Super Admin for the client in one place, remembers the choice from page to
 * page and in the address, and names client and brand in every request. Hermetic fixture backend (project
 * "connected-fixtures"): synthetic, never backend evidence (that is test_m45_client_pages.py).
 */
import { expect, test } from "@playwright/test";
import { CLIENT_READ_PAGES } from "../src/lib/client-read";
import { inReach } from "./fixtures/a11y";
import { client, installM37, summary, T, type Call } from "./fixtures/m37-backend";
import { m41Gets } from "./fixtures/m41-backend";

const EMPTY = { items: [], next_cursor: null, synthetic: true };
const BRAND = { tenant_id: "fx-client-a", name: "Fixture Brand", voice_summary: null, memory_item_count: 0, synthetic: true };
const gets = () => ({
  ...m41Gets("admin"),
  brands: { ...EMPTY, items: [{ ...BRAND, brand_id: "fx-brand-b" }] },
  channels: EMPTY,
  "platform/clients": { items: [{ ...summary(1), tenant_id: "fx-client-a", display_name: "Fixture Client A" }], total: 1, limit: 100, offset: 0 },
  "clients/platform-operator": { ...client(), tenant_id: "platform-operator", name: "platform-operator", display_name: "Fixture Operator", brands: [] },
});
/** What the shell and the chooser ask on every page; everything else is about the page itself. */
const SHELL = /^(\/api\/|work\/stops|watchdog\/|context|portal|notifications|platform|clients|system|providers|budget-policy|agents|spend|approvals|audit|receipts|workflows|brain\/registry|ai)/;
const own = (calls: Call[]) => calls.filter((c) => !SHELL.test(c.path));

test("before a client is chosen these pages ask for one and send no request about a brand", async ({ page }) => {
  test.setTimeout(240_000);
  const log = await installM37(page, gets());
  for (const path of CLIENT_READ_PAGES) {
    const from = log.calls.length;
    await page.goto(path);
    await expect(page.getByTestId("client-read-choose"), path).toContainText("Choose a client above");
    await expect.soft(page.locator("main select"), path).toHaveCount(2); // one client chooser, one brand chooser
    expect.soft(own(log.calls.slice(from)).map((c) => c.path), path).toEqual([]);
  }
});

test("a client picked on the overview is the one the pages about one brand open on", async ({ page }) => {
  await installM37(page, gets());
  await page.goto("/");
  await page.getByTestId("scope-client").selectOption("fx-client-a");
  await page.goto("/calendar");
  await expect(page.getByTestId("client-read")).toHaveAttribute("data-tenant", "fx-client-a");
});

test("one choice holds on every page, in the address and in every request, and nothing there can be sent", async ({ page }) => {
  test.setTimeout(300_000);
  const log = await installM37(page, gets());
  await page.goto(CLIENT_READ_PAGES[0]);
  await page.getByTestId("client-read-bar-tenant").selectOption("fx-client-a");
  await page.getByTestId("client-read-bar-brand").selectOption("fx-brand-b");
  await expect(page.getByTestId("client-read")).toHaveAttribute("data-brand", "fx-brand-b");
  for (const path of CLIENT_READ_PAGES) {
    const from = log.calls.length;
    await page.goto(path); // the plain address of the menu
    await expect(page.getByTestId("client-read"), path).toHaveAttribute("data-brand", "fx-brand-b");
    await expect(page, path).toHaveURL(/[?&]tenant=fx-client-a&brand=fx-brand-b/);
    await expect(page.getByTestId("client-read"), path).toHaveCount(1);
    await expect.soft(page.locator("main h1"), path).toHaveCount(1);
    await expect.poll(() => own(log.calls.slice(from)).length, { message: path }).toBeGreaterThan(0);
    await page.waitForLoadState("networkidle");
    for (const c of own(log.calls.slice(from))) {
      const q = new URLSearchParams(c.search);
      expect.soft([path, c.method, c.path, q.get("tenant_id"), q.get("brand_id")]).toEqual([path, "GET", c.path, "fx-client-a", "fx-brand-b"]);
    }
    await expect.soft(page.locator("main form button[type=submit]:enabled"), path).toHaveCount(0);
  }
});

test("the consent list under the brand policy is asked for the chosen client, and nothing there can be changed", async ({ page }) => {
  const entry = {
    entry_id: "11111111-1111-4111-8111-111111111111", registry: "consent", subject_key: "newsletter-list", action: "RECORD", value: { basis: "opt-in form", purpose: "newsletter" }, note: null,
    author_id: "fx-editor", author_role: "brand_editor", synthetic: false, entry_sha256: "a".repeat(64), created_at: T, review: null, current: false, status: "PENDING_REVIEW", published: false, used_by: null,
  };
  const policy = { brand_id: "fx-brand-b", current: null, versions: [], disabled_platforms: [], synthetic: true };
  const log = await installM37(page, { ...gets(), policy }, (c) => {
    if (!c.path.startsWith("registries/")) return undefined;
    const q = new URLSearchParams(c.search);
    return q.get("tenant_id") === "fx-client-a" && q.get("brand_id") === "fx-brand-b"
      ? { body: { items: c.path === "registries/consent/entries" ? [entry] : [], next_cursor: null } }
      : { status: 404, body: { error_code: "NOT_FOUND", message: "brand not found" } };
  });
  await page.goto("/policy?tenant=fx-client-a&brand=fx-brand-b");
  await expect(page.getByTestId("registry-entry")).toContainText("newsletter-list");
  await expect(page.getByTestId("registry-approve")).toBeDisabled();
  await expect(page.getByTestId("registry-review-block")).toHaveText("Only the client's own team decides here.");
  await inReach(page, "registry-entries", "registry-approve", "registry-reject");
  await page.getByTestId("registry-tab-journey").click();
  await expect.poll(() => log.calls.filter((c) => c.path === "registries/journey/entries").length).toBeGreaterThan(0);
  await expect(page.getByTestId("registry-form")).toHaveCount(0);
  expect(log.calls.filter((c) => c.path.startsWith("conversions") || (c.path.startsWith("registries/") && c.method !== "GET"))).toEqual([]);
});

test("the runs of every kind are asked for the chosen client, and none can be started there", async ({ page }) => {
  const run = {
    execution_id: "00000000-0000-4000-8000-0000000000e1", status: "AWAITING_APPROVAL", spec_workflow_id: "W34", workflow: "W34", approval_id: null, from_records: false,
    steps: [{ step: 1, capability_id: "V4C25", status: "COMPLETED", findings: ["a run of the chosen client"], holds: [] }], holds: [], gates_pending: [], created_at: T,
    acceptance_evidence: false, applied: false, published: false, synthetic: true,
  };
  const log = await installM37(page, { ...gets(), "brain/executions": EMPTY }, (c) => {
    if (!c.path.endsWith("/runs")) return undefined;
    const q = new URLSearchParams(c.search);
    return q.get("tenant_id") === "fx-client-a" && q.get("brand_id") === "fx-brand-b"
      ? { body: { ...EMPTY, items: [run] } }
      : { status: 404, body: { error_code: "NOT_FOUND", message: "brand not found" } };
  });
  await page.goto("/runs?tenant=fx-client-a&brand=fx-brand-b");
  const kinds = page.getByTestId("evidence-workflow-select");
  await expect(kinds).toBeVisible();
  for (const kind of await kinds.locator("option").evaluateAll((all) => all.map((o) => (o as HTMLOptionElement).value))) {
    const from = log.calls.length;
    await kinds.selectOption(kind);
    await expect(page.getByTestId("evidence-steps"), kind).toContainText("a run of the chosen client");
    if (kind !== "W34") await expect.poll(() => log.calls.slice(from).filter((c) => c.path.endsWith("/runs")).length, { message: kind }).toBe(1);
    await expect(page.getByTestId("evidence-submit"), kind).toHaveCount(0);
  }
  expect(log.calls.filter((c) => c.path.endsWith("/runs") && c.method !== "GET")).toEqual([]);
});

test("the order of the steps on the strategy page is asked for the chosen client only", async ({ page }) => {
  const list = { as_of: "2026-12-27", more: 0, brands_without_steps: 1, incomplete: 0, items: [] };
  const log = await installM37(page, { ...gets(), "clients/fx-client-a": client(), "content-strategy/priorities": list });
  await page.goto("/workspace/strategy?tenant=fx-client-a&brand=fx-brand-b");
  await expect(page.getByTestId("priorities")).toContainText("1 brand has no approved steps");
  const asked = log.calls.filter((c) => c.path === "content-strategy/priorities").map((c) => new URLSearchParams(c.search).get("tenant_id"));
  expect(asked.length).toBeGreaterThan(0);
  expect(new Set(asked)).toEqual(new Set(["fx-client-a"])); // before the client was known the page asked for the operator's own brands and was refused
});

test("a knowledge page opened for a client never asks for one while the clients are still being read", async ({ page }) => {
  await installM37(page, { ...gets(), "clients/fx-client-a": client() });
  let go = () => {};
  const until = new Promise<void>((r) => (go = r));
  await page.route("**/api/sandbox/platform/clients*", async (route) => (await until, route.fallback()));
  await page.goto("/intelligence/library?tenant=fx-client-a");
  await expect(page.locator("main")).toContainText("Loading the clients…");
  await expect(page.getByTestId("library-no-client")).toHaveCount(0);
  go();
  await expect(page.getByTestId("library-scope-tenant")).toHaveValue("fx-client-a");
  await expect(page.getByTestId("library-no-client")).toHaveCount(0);
});
