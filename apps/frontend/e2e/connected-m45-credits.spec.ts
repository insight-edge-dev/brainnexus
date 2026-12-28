/**
 * Mission 45: the credits of a client and the content made from its calendar, seen by the people they are for. Every test has the answer of
 * portal/me, so the menu, the tabs and the closed pages are those of the real portal: once the client's own people, once a Super Admin who
 * reads that client. Fixture backend (project "connected-fixtures"); the rules themselves are tested in test_credit_api.py and
 * test_m45_commercial_api.py.
 */
import { expect, test, type Page } from "@playwright/test";
import type { CreditRunResult, CreditWalletOut } from "../src/contracts/generated";
import { MOCK_PIPELINE_RUNS } from "../src/mock/operations";
import { MOCK_BRAIN_EXECUTIONS } from "../src/mock/runs";
import { MOCK_CREDIT_LEDGER, MOCK_CREDIT_PRICE_BOOK, MOCK_CREDIT_RECONCILIATION, MOCK_CREDIT_RUNS, MOCK_CREDIT_WALLET } from "../src/mock/usage";
import { client, installM37, posts, summary } from "./fixtures/m37-backend";
import { m41Gets, portalMe } from "./fixtures/m41-backend";

const M = 1_000_000;
const B = "fx-brand-b";
const READING = `?tenant=fx-client-a&brand=${B}`;
/** Pages of the platform team: a client's person who follows a link there only reads that the page is closed. */
const CLOSED = ["/usage", "/spend", "/budget", "/continuity", "/lifecycle", "/platform"];
const EMPTY = { items: [], next_cursor: null, synthetic: true };
const APPROVER = { actor_id: "fx-approver", roles: ["sandbox_approver"], scopes: [{ tenant_id: "fx-client-a", brand_id: B, property_id: null }], synthetic: true };
const WALLET: CreditWalletOut = {
  brand_id: B, wallet_of: "client", wallet_exists: true, available_microcredits: 50 * M, reserved_microcredits: 4 * M, consumed_microcredits: 1 * M, granted_microcredits: 55 * M, open_reservations: 1, price_version: 4, stop: null, synthetic: true,
  work: [{ unit: "picture", name: "Single picture", microcredits: 2 * M }],
  open_holds: [{ hold_id: "h1", piece: "Single picture", quantity: 2, amount_microcredits: 4 * M, says: "MADE", used_microcredits: 4 * M, why: "the records say that it was made" }],
};
const run = (id: string, lines: Record<string, unknown>[]): CreditRunResult => ({ ...MOCK_CREDIT_RUNS.items[0], execution_id: id, wallet_of: "client", status: "AWAITING_APPROVAL", approval_id: `a-${id}`, approval_decision: "PENDING", ledger_results: lines, held: [], price_errors: [] });
const HELD = run("run-1", [{ op: "reserve", op_key: "Fair-prints", decision: "RESERVED", applied: true, unit: "picture", quantity: 2, text: "Fair-prints: held, 2 x Single picture" }]);

function gets(kind: "editor" | "admin", over: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    ...m41Gets(kind),
    brands: { ...EMPTY, items: [{ brand_id: B, tenant_id: "fx-client-a", name: "Fixture Brand", voice_summary: null, memory_item_count: 0, synthetic: true }] },
    "platform/clients": { items: [{ ...summary(1), tenant_id: "fx-client-a", display_name: "Fixture Client A" }], total: 1, limit: 100, offset: 0 },
    "clients/platform-operator": { ...client(), tenant_id: "platform-operator", name: "platform-operator", display_name: "Fixture Operator", brands: [] },
    "credits/wallet": WALLET, "credits/ledger": { ...MOCK_CREDIT_LEDGER, brand_id: B, items: [], reservations: [] }, "credits/reconciliation": { ...MOCK_CREDIT_RECONCILIATION, brand_id: B },
    "credits/price-book": { ...MOCK_CREDIT_PRICE_BOOK, brand_id: B }, "credits/runs": { items: [HELD], synthetic: true },
    ...over,
  };
}

async function fits(page: Page) {
  for (const [width, height] of [[390, 844], [1440, 900]]) {
    await page.setViewportSize({ width, height });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth), `sideways at ${width}`).toBeLessThanOrEqual(1);
  }
}
async function noClosedLink(page: Page) {
  const to = await page.locator("main a").evaluateAll((as) => as.map((a) => a.getAttribute("href") ?? ""));
  expect(to.filter((h) => CLOSED.some((c) => h === c || h.startsWith(`${c}/`) || h.startsWith(`${c}?`)))).toEqual([]);
}
const tab = (page: Page, name: string) => page.getByTestId("page-tabs").getByRole("link", { name, exact: true });

test("the client's editor finds the credits beside the plan and compares, holds and closes them", async ({ page }) => {
  const log = await installM37(page, gets("editor"), (c) => (c.method === "POST" && c.path === "credits/runs" ? { body: run("run-2", [{ op: "settle", decision: "SETTLED", applied: true, text: "Single picture: used, the records say that it was made" }]) } : undefined));
  await page.goto("/spending"); // a page that was in the menu before
  await expect(page.getByTestId("page-tabs")).toHaveAttribute("aria-label", "Plan & Credits");
  await tab(page, "Credit records").click();
  await expect(page).toHaveURL(/\/credits$/);
  await expect(tab(page, "Credit records")).toHaveAttribute("aria-current", "page");
  await expect(page.getByTestId("client-ledger-wallet")).toContainText("50");
  await expect(page.getByTestId("ledger-missing")).toHaveCount(0);
  await fits(page);
  await noClosedLink(page);
  await page.getByTestId("ledger-compare").click();
  await expect(page.getByTestId("ledger-done")).toContainText("Single picture: used");
  await page.getByTestId("ledger-hold").click();
  await page.getByTestId("ledger-hold-dialog-unit").selectOption("picture");
  await page.getByTestId("ledger-hold-dialog-quantity").fill("3");
  await page.getByTestId("ledger-hold-dialog-name").fill("Print for the fair");
  await page.getByTestId("ledger-hold-dialog-submit").click();
  await expect(page.getByTestId("ledger-hold-dialog")).toBeHidden();
  await page.getByTestId("ledger-close").click();
  await page.getByTestId("ledger-close-dialog-name").selectOption("Fair-prints");
  await page.getByTestId("ledger-close-dialog-what").selectOption("release");
  await page.getByTestId("ledger-close-dialog-submit").click();
  await expect(page.getByTestId("ledger-close-dialog")).toBeHidden();
  expect(posts(log.calls, "credits/runs").map((c) => (c.body as { brand_id: string; operations: { op: string }[] })).map((b) => [b.brand_id, ...b.operations.map((o) => o.op)])).toEqual([[B], [B, "reserve"], [B, "release"]]);
});

test("a client without credits of its own is told where they come from; no cost of a supplier and no closed page", async ({ page }) => {
  // the stand-in answers the price list of the platform on purpose: the page of a client shows no supplier cost even then
  expect(MOCK_CREDIT_PRICE_BOOK.audience).toBe("internal");
  await installM37(page, gets("editor", { "credits/wallet": { ...MOCK_CREDIT_WALLET, brand_id: B }, "credits/runs": { items: [], synthetic: true } }));
  await page.goto("/credits");
  await expect(page.getByTestId("credits-none-yet")).toContainText("They come with a subscription");
  await expect(page.getByTestId("w30-price-book")).toBeVisible();
  await expect(page.getByTestId("w30-supplier-cost")).toHaveCount(0);
  await expect(page.locator("main")).not.toContainText(/gross spread|cost of the supplier/i);
  await expect(page.getByTestId("w30-run-form")).toBeVisible();
  await noClosedLink(page);
  await fits(page);
});

test("who may not write a record or see the credits reads why; a person of chosen brands works with them and reads no total", async ({ page }) => {
  await installM37(page, gets("editor", { context: APPROVER, "portal/me": portalMe("approver") }));
  await page.goto("/credits");
  await expect(page.getByTestId("ledger-missing")).toContainText("needs this role");
  for (const id of ["ledger-compare", "ledger-hold", "ledger-close"]) await expect(page.getByTestId(id)).toBeDisabled();
  await page.unrouteAll({ behavior: "ignoreErrors" });
  const chosen = { "credits/wallet": { ...WALLET, available_microcredits: null, reserved_microcredits: null, consumed_microcredits: null, granted_microcredits: null }, "credits/reconciliation": { ...MOCK_CREDIT_RECONCILIATION, brand_id: B, state: "NOT_SHOWN", sums: {}, discrepancies: [] } };
  const log = await installM37(page, gets("editor", chosen), (c) => (c.method === "POST" && c.path === "credits/runs" ? { body: run("run-2", [{ op: "settle", decision: "SETTLED", applied: true, text: "Single picture: used, the records say that it was made" }]) } : undefined));
  await page.goto("/credits");
  await expect(page.getByTestId("client-ledger-whole")).toContainText("people who work for all of its brands");
  await expect(page.getByTestId("client-ledger-wallet")).toHaveCount(0);
  await expect(page.getByTestId("client-ledger-unbalanced")).toHaveCount(0); // not told is not wrong
  await page.getByTestId("ledger-compare").click();
  await expect(page.getByTestId("ledger-done")).toContainText("Single picture: used");
  expect(posts(log.calls, "credits/runs").map((c) => c.headers["x-bn-brand"])).toEqual([B]); // the server judges the run by this brand
  await fits(page);
  // access to one property of the brand: the server refuses, and the page says what is missing
  await page.unrouteAll({ behavior: "ignoreErrors" });
  await installM37(page, gets("editor"), (c) => (c.path.startsWith("credits/") ? { status: 403, body: { error_code: "SCOPE_DENIED", message: "the credits of a brand are shown to people who have access to the whole brand", correlation_id: "fx", retryable: false } } : undefined));
  await page.goto("/credits");
  await expect(page.getByTestId("credits-no-access")).toContainText("access to the whole brand");
  await fits(page);
});

test("a Super Admin who reads the client sees its credits and the price list with costs, and nothing to press", async ({ page }) => {
  const log = await installM37(page, gets("admin"));
  await page.goto(`/credits${READING}`);
  await expect(page.getByTestId("client-ledger-wallet")).toContainText("50");
  for (const id of ["ledger-compare", "ledger-hold", "ledger-close", "ledger-missing"]) await expect(page.getByTestId(id)).toHaveCount(0);
  await fits(page);
  await page.unrouteAll({ behavior: "ignoreErrors" });
  const again = await installM37(page, gets("admin", { "credits/wallet": { ...MOCK_CREDIT_WALLET, brand_id: B } }));
  await page.goto(`/credits${READING}`);
  await expect(page.getByTestId("w30-supplier-cost").first()).toBeVisible();
  await expect(page.getByTestId("w30-run-form")).toHaveCount(0);
  await expect(page.getByTestId("credits-none-yet")).toHaveCount(0);
  expect([...log.calls, ...again.calls].filter((c) => c.method !== "GET")).toEqual([]);
});

const APPROVED = { ...MOCK_PIPELINE_RUNS, items: [{ ...MOCK_PIPELINE_RUNS.items[0], status: "AWAITING_APPROVAL", approval_decision: "GO" }] };
const ENTRIES = { counts: {}, items: [{ entry_id: "cal-1", brand_id: B, channel_id: "fx-ch", platform: "youtube", format: "youtube_short", topic: "First topic", status: "PLANNED", planned_date: "2026-12-30", version: 1 }] };

test("content from the calendar: the client's editor finds it beside the production and starts it; who may not reads why", async ({ page }) => {
  const over = { "pipeline/runs": APPROVED, "calendar/entries": ENTRIES };
  const log = await installM37(page, gets("editor", over), (c) => (c.method === "POST" ? { status: 409, body: { error_code: "ILLEGAL_TRANSITION", message: "The entry was changed in the meantime.", correlation_id: "fx", retryable: false } } : undefined));
  await page.goto("/content");
  await expect(page.locator('#app-menu a[href="/pipeline"]')).toHaveCount(0); // no entry of its own
  await tab(page, "From the calendar").click();
  await expect(page).toHaveURL(/\/pipeline$/);
  await page.getByTestId("w06-entry").selectOption("cal-1");
  await page.getByTestId("w06-submit").click();
  await expect(page.getByTestId("w06-form")).toContainText("The entry was changed in the meantime.");
  expect(posts(log.calls, "pipeline/runs").map((c) => c.body)).toEqual([{ brand_id: B, entry_id: "cal-1" }]);
  await expect(page.getByTestId("w06-schedule-button")).toBeEnabled();
  await noClosedLink(page);
  await fits(page);
  await page.unrouteAll({ behavior: "ignoreErrors" });
  await installM37(page, gets("editor", { ...over, context: APPROVER, "portal/me": portalMe("approver") }));
  await page.goto("/pipeline");
  await expect(page.getByTestId("w06-missing")).toContainText("needs this role");
  await expect(page.getByTestId("w06-form")).toHaveCount(0);
  await expect(page.getByTestId("w06-schedule-button")).toBeDisabled();
  await page.unrouteAll({ behavior: "ignoreErrors" });
  await installM37(page, gets("admin", over));
  await page.goto(`/pipeline${READING}`);
  await expect(page.getByTestId("w06-run")).toHaveCount(1);
  for (const id of ["w06-form", "w06-missing", "w06-schedule-button"]) await expect(page.getByTestId(id)).toHaveCount(0);
});

test("runs by hand: pages of the platform team are named for a client's person, never a link; a Super Admin keeps them", async ({ page }) => {
  const over = { "brain/executions": MOCK_BRAIN_EXECUTIONS };
  await installM37(page, gets("editor", over));
  await page.goto("/runs");
  await expect(page.getByTestId("runs-kept-by-platform")).toContainText("Business continuity");
  await expect(page.getByTestId("runs-kept-by-platform")).toContainText("Asset lifecycle");
  await expect(page.getByTestId("runs-other-consoles").getByRole("link", { name: "Content Pipeline" })).toBeVisible();
  await noClosedLink(page);
  await fits(page);
  await page.unrouteAll({ behavior: "ignoreErrors" });
  await installM37(page, gets("admin", over));
  await page.goto(`/runs${READING}`);
  await expect(page.getByTestId("runs-other-consoles").getByRole("link", { name: "Business continuity" })).toBeVisible();
  await expect(page.getByTestId("runs-kept-by-platform")).toHaveCount(0);
});
