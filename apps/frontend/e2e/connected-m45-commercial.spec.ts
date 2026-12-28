/**
 * Mission 45: the commercial pages. Fixture backend: these tests show what the pages say and send; the rules are tested in the
 * backend. Every amount is an invented example. Each page is also checked at six sizes of screen.
 */
import { expect, test, type Page } from "@playwright/test";
import { usable } from "./fixtures/a11y";
import type { BrandLimitList, ClientMessageAddress, ClientMessageAddresses, ClientsCommercial, ClientsData, CostReport, CostSum, CreditRunResult, CreditWalletOut, DeletionPreview, GrowthReport, InterfaceKeys, InvoiceList, InvoiceOut, MessageAddresses, MyData, MyPlan, OperationReport, OrderOut, PlansWithTerms, PriceVersion, PriceVersions, SignupOffer, SignupQueue, SubscriptionOut, SubscriptionView, SupplierInvoices, WalletOut } from "../src/contracts/generated";
import { CTX_ADMIN, CTX_EDITOR, CTX_VIEWER, client, err, installM37, m37Gets, posts } from "./fixtures/m37-backend";
import { portalMe } from "./fixtures/m41-backend";
import { MOCK_USAGE_CONTROLS } from "../src/mock/usage";

const T = "2026-12-26T09:00:00.000Z";
const LATER = "2027-01-26T09:00:00.000Z";
const M = 1_000_000;
const P = "platform/commercial";
const CLIENT = "fx-client-a";
const SHOTS = process.env.BN_E2E_SHOTS;

async function sizes(page: Page, name: string) {
  for (const [width, height] of [[1920, 1080], [1366, 768], [1024, 768], [768, 1024], [390, 844], [1440, 900]]) {
    await page.setViewportSize({ width, height });
    const wide = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(wide, `${name}: the page scrolls sideways at ${width}`).toBeLessThanOrEqual(1);
    if (SHOTS) await page.screenshot({ path: `${SHOTS}/${name}-${width}.png`, fullPage: true });
  }
  await usable(page, name);
}

const cost = (over: Partial<OrderOut["cost"]> = {}): OrderOut["cost"] => ({ class: "measured", currency: "USD", example: false, fx_rate: "70", fx_ref: "fx", inr_micropaisa: 210_000_000, micro: 30_000, rate_ref: null, ...over });
const order = (id: string, over: Partial<OrderOut> = {}): OrderOut => ({
  attempt: 1, brand_id: "fx-brand-a", brand_name: "Fixture brand", checked: "PASS", client_name: "Fixture client", content_id: "pr-1", content_title: "Fixture piece", cost: cost(), created_at: T,
  day: "2026-12-26", decision: "GO", delivered: true, department: "content_production", execution_id: "e1", format: "static", input_units: 10, model_id: "fixture-model", operation: "text", output_units: 5,
  part: "script", asset_sha256: null, platform: "instagram", provider_credits: null, provider_id: "openai", account: null, request_id: id, role_id: "A-1", role_name: "Script writer", seconds: 2, state: "SUCCEEDED", synthetic: false,
  tenant_id: CLIENT, tries: 1, workflow_id: "W", workflow_name: "Fixture workflow", ...over,
});
const SUM: CostSum = {
  classes: { measured: { orders: 1, usd_micro: 30_000, inr_micropaisa: 210_000_000, without_inr: 0 }, unknown: { orders: 1, usd_micro: 0, inr_micropaisa: 0, without_inr: 1 } },
  examples: true, failed_orders: 0, orders: 2, real_orders: 2, total_inr_micropaisa: null, total_usd_micro: null, unclear_orders: 1,
};
const COSTS: CostReport = {
  adjustments: [], beside_the_price: [{ provider_id: "openai", currency: "USD", invoices: 2, tax_micro: 1_800_000, fee_micro: null, without_tax: 1, without_fee: 2 }], start: "2026-11-28", end: "2026-12-27", group: "provider", group_count: 1, order_count: null, orders: null, totals: SUM,
  groups: [{ ...SUM, value: "openai", name: null, client_name: null }], pieces: { delivered: 1, with_real_orders: 1, inr_micropaisa_per_delivered: null },
};
const ORDERS: OrderOut[] = [
  order("r-done", { account: "main-account" }),
  order("r-waiting", { state: "PENDING", content_title: "Waiting piece", cost: cost({ class: "unknown", micro: null, inr_micropaisa: null, fx_rate: null, fx_ref: null }) }),
  order("r-lost", { state: "UNCERTAIN", content_title: "Lost piece", cost: cost({ class: "unknown", micro: null, inr_micropaisa: null, fx_rate: null, fx_ref: null }) }),
];

test("supplier costs: what is not known is never zero, and only an order that was not sent can be cancelled", async ({ page }) => {
  const log = await installM37(page, m37Gets(CTX_ADMIN), (c) => {
    if (c.path === `${P}/costs` && c.search.includes("group=file")) return { body: { ...COSTS, group: "file", groups: [{ ...SUM, value: "ab12cd34".repeat(8), name: "Fixture piece", client_name: "Fixture client" }] } };
    if (c.path === `${P}/costs`) return { body: c.search.includes("value=") ? { ...COSTS, orders: ORDERS, order_count: 3 } : COSTS };
    if (c.path.endsWith("/orders/r-waiting/cancel")) return posts(log.calls, c.path).length === 1 ? err(409, "ORDER_STARTED", "The order went out; its amount stays reserved.") : { body: { state: "CANCELLED" } };
    return undefined;
  });
  await page.goto("/platform/commercial/costs");
  await expect(page.getByTestId("cost-total")).toContainText("not known");
  await expect(page.getByTestId("cost-unknown")).toContainText("1");
  await expect(page.getByTestId("cost-table-row")).toContainText("₹2.10");
  await expect(page.getByTestId("cost-total")).not.toContainText("₹0");
  await expect(page.getByTestId("cost-beside-table-row")).toContainText("$1.80");
  await expect(page.getByTestId("cost-beside-table-row")).toContainText("not named"); // a missing fee is not zero
  await page.getByTestId("cost-open").click();
  await expect(page.getByTestId("cost-order-table-row")).toHaveCount(3);
  await expect(page.getByTestId("cost-order-table-row").filter({ hasText: "account main-account" })).toHaveCount(1);
  await expect(page.getByTestId("cost-order-table-row").filter({ hasText: "paid account unknown" })).toHaveCount(2);
  await expect(page.getByTestId("order-cancel")).toHaveCount(1); // the order that may have gone out has no such button
  await expect(page.getByTestId("cost-order-table-row").filter({ hasText: "Lost piece" })).toContainText("stays reserved");
  await page.getByTestId("order-cancel").click();
  await page.getByTestId("order-dialog-submit").click();
  await expect(page.getByTestId("order-dialog-reason-wrong")).toBeVisible();
  expect(log.calls.filter((c) => c.method === "POST")).toHaveLength(0);
  await page.getByTestId("order-dialog-reason").fill("the server stopped");
  await page.getByTestId("order-dialog-submit").click();
  await expect(page.getByTestId("order-dialog-error")).toContainText("stays reserved"); // a refusal is no success
  await expect(page.getByTestId("order-dialog-reason")).toHaveValue("the server stopped");
  await page.getByTestId("order-dialog-submit").click();
  await expect(page.getByTestId("order-dialog")).toBeHidden();
  await expect(page.getByText("The order was cancelled and its amount is free again.")).toBeVisible();
  expect(posts(log.calls, `${P}/clients/${CLIENT}/orders/r-waiting/cancel`)[0].body).toEqual({ reason: "the server stopped" });
  await page.getByTestId("cost-group").selectOption("file");
  await expect(page.getByTestId("cost-table-row")).toContainText("File ab12cd34 · Fixture piece · Fixture client");
  await sizes(page, "costs");
});

test("operation and growth are two reports: each shows its own figures only", async ({ page }) => {
  const none: CostSum = { ...SUM, orders: 0, real_orders: 0, classes: {}, examples: false, unclear_orders: 0 };
  const three: CostSum = { ...SUM, orders: 3, real_orders: 3, total_inr_micropaisa: 210_000_000, classes: {} };
  const operation: OperationReport = {
    start: "2026-11-28", end: "2026-12-27", costs: three, without_a_purpose: { ...none, orders: 1, real_orders: 1 }, beside_the_price: [],
    clients: [{ tenant_id: CLIENT, client_name: "Fixture client", costs: three, pieces: 2, pieces_delivered: 1, credits_used_microcredits: 12 * M }],
    shared_costs: [{ cost_id: "c1", name: "Server", category: "compute", purpose: null, currency: "INR", amount_micro: 5 * M, tax_micro: null, fee_micro: null, period_start: "2026-12-01", period_end: "2026-12-31", example: true }],
  };
  const growth: GrowthReport = {
    start: "2026-11-28", end: "2026-12-27", costs: none, departments: [], shared_costs: [], active_clients: 3, new_clients: 2, running_subscriptions: 1, subscription_events: { started: 1 },
    applications: { waiting: 1, approved: 0, refused: 2 },
  };
  await installM37(page, { ...m37Gets(CTX_ADMIN), [`${P}/costs`]: COSTS, [`${P}/reports/operation`]: operation, [`${P}/reports/growth`]: growth });
  await page.goto("/platform/commercial/costs");
  await page.getByTestId("costs-tab-operation").click();
  await expect(page.getByTestId("operation-total")).toContainText("₹2.10");
  await expect(page.getByTestId("operation-unassigned")).toContainText("no piece and no agent");
  await expect(page.getByTestId("operation-client-table-row")).toContainText("1 of 2");
  await expect(page.getByTestId("report-shared-table-row")).toContainText("Nobody decided yet what it is for");
  await expect(page.getByTestId("report-shared-table-row")).toContainText("not named");
  await sizes(page, "report-operation");
  await page.getByTestId("costs-tab-growth").click();
  await expect(page.getByTestId("report-operation")).toHaveCount(0);
  await expect(page.getByTestId("growth-total")).toContainText("No real orders");
  await expect(page.getByTestId("growth-applications")).toContainText("2 refused, 1 waiting");
  await expect(page.getByTestId("growth-events-row")).toContainText("Subscription started");
  await sizes(page, "report-growth");
});

test("a supplier's bill: the difference waits for a named person", async ({ page }) => {
  const now: SupplierInvoices = {
    new_lines: null, ignored_lines: null, waiting: [],
    invoices: [{ provider_id: "openai", invoice_id: "INV-1", revision: 1, currency: "USD", example: true, period_start: "2026-10-31T18:30:00.000Z", period_end: "2026-11-30T18:30:00.000Z", case_id: "case-1", price_micro: -500_000, tax_micro: 90_000, fee_micro: null,
      lines: [{ line_id: "1", meter: "requests", quantity: null, amount: "-0.50", revision: 1, replaced: false, charge: "PRICE" }, { line_id: "2", meter: "sales_tax", quantity: null, amount: "0.09", revision: 1, replaced: false, charge: "TAX" }] }],
    cases: [{ case_id: "case-1", provider_id: "openai", invoice_id: "INV-1", currency: "USD", kind: "DIFFERENCE", invoiced_micro: 5 * M, measured_micro: 3 * M, estimated_micro: 1 * M, booked_micro: 0, unknown_orders: 0,
      difference_micro: 1 * M, opened_at: T, opened_by: "fx-admin", decisions: [], latest: true, open: true }],
  };
  const log = await installM37(page, m37Gets(CTX_ADMIN), (c) =>
    c.path === `${P}/supplier-invoices` ? { status: c.method === "POST" ? 201 : 200, body: now } : c.path === `${P}/billing-cases/case-1` ? { status: 201, body: { ...now, cases: [{ ...now.cases[0], open: false }] } } : undefined,
  );
  await page.goto("/platform/commercial/supplier-bills");
  await expect(page.getByTestId("case-table-row")).toContainText("Differs by");
  await expect(page.getByTestId("bill-table-row")).toContainText("-0.50 USD");
  await page.getByTestId("case-decide").click();
  await page.getByTestId("case-dialog-submit").click();
  expect(posts(log.calls, `${P}/billing-cases/case-1`)).toHaveLength(0); // nobody named, no reason
  await page.getByTestId("case-dialog-person_name").fill("Example Person");
  await page.getByTestId("case-dialog-reason").fill("the invoice is right");
  await page.getByTestId("case-dialog-submit").click();
  await expect(page.getByTestId("case-table-empty")).toBeVisible();
  expect(posts(log.calls, `${P}/billing-cases/case-1`)[0].body).toMatchObject({ person_name: "Example Person", reason: "the invoice is right" });
  await sizes(page, "supplier-bills");
  await expect(page.getByTestId("bill-table-row")).toContainText("(tax)");
  await expect(page.getByTestId("bill-apart")).toContainText("Payment fees not named");
  await page.getByTestId("bill-correct").click();
  await expect(page.getByTestId("bill-dialog-lines")).toHaveValue("requests; -0.50\nsales_tax; 0.09; tax");
  await page.getByTestId("bill-dialog-lines").fill("Images; 2.50\nSales tax; 0.45; tax\nCard fee; ; fee");
  await page.getByTestId("bill-dialog-submit").click();
  await expect(page.getByTestId("bill-dialog")).toBeHidden();
  expect((posts(log.calls, `${P}/supplier-invoices`)[0].body as { lines: unknown[] }).lines).toEqual([
    { line_id: "1", meter: "images", quantity: null, amount: "2.50", charge: "PRICE" }, { line_id: "2", meter: "sales_tax", quantity: null, amount: "0.45", charge: "TAX" },
    { line_id: "3", meter: "card_fee", quantity: null, amount: null, charge: "PAYMENT_FEE" },
  ]);
});

const priceVersion = (version: number, state: PriceVersion["second"]["state"], own = false): PriceVersion => ({
  version, status: "EXAMPLE", currency: "INR", credit_price_micropaisa: 900 * M, credit_basis_micropaisa: null, spread_micropaisa: null, charges: { static: version * M }, effective_from: T, rolls_back_to: null,
  person_name: "Example Person", reason: "an example", recorded_by: "fx-other", recorded_at: T, in_force: false,
  second: { kind: "CREDIT_PRICE", ref: String(version), state, own, person_name: state === "refused" ? "Second Person" : null, reason: state === "refused" ? "too low" : null, decided_by: null, decided_at: null },
});

test("a plan can include articles, also when the price list does not ask for a price of an article", async ({ page }) => {
  const terms = { price_month_paisa: 100_000, price_year_paisa: null, credits_month_microcredits: 100 * M, credits_year_microcredits: 1200 * M, trial_days: 0, trial_microcredits: 0, grace_days: 5, unused_credits: "end", pipelines: ["static"], platforms: null, add_ons: [] };
  const v = { version: 1, status: "EXAMPLE" as const, terms, person_name: "Example Person", reason: "an example", recorded_by: "fx-other", recorded_at: T, second: { ...priceVersion(1, "not_needed").second, kind: "PLAN_TERMS" as const, ref: "fx-plan:1" } };
  const plans: PlansWithTerms = { items: [{ plan_id: "fx-plan", name: "Example plan", active: true, version: 1, limits: {}, terms: v, history: [v] }], pipelines: { static: "Picture", shorts: "Short video", article: "Article" } };
  const now: PriceVersions = { in_force: 1, pipelines: { static: "Picture", shorts: "Short video" }, work: { article: "Article" }, extra_key: "extra_percent", spread_note: "", items: [{ ...priceVersion(1, "not_needed"), in_force: true }] };
  const log = await installM37(page, { ...m37Gets(CTX_ADMIN), [`${P}/plans`]: plans, [`${P}/prices`]: now }, (c) => (c.path === `${P}/plans/fx-plan/terms` ? { status: 201, body: plans } : undefined));
  await page.goto("/platform/commercial/prices");
  await page.getByTestId("terms-edit").click();
  await expect(page.getByTestId("terms-p:article")).not.toBeChecked();
  await page.getByTestId("terms-p:article").check();
  await page.getByTestId("terms-dialog-person_name").fill("Example Person");
  await page.getByTestId("terms-dialog-reason").fill("with articles");
  await page.getByTestId("terms-dialog-submit").click();
  await expect(page.getByTestId("terms-dialog")).toBeHidden();
  expect((posts(log.calls, `${P}/plans/fx-plan/terms`)[0].body as { terms: { pipelines: unknown } }).terms.pipelines).toEqual(["static", "article"]);
});

test("a price can name single pictures and extra work, and what has no price is said", async ({ page }) => {
  const now: PriceVersions = {
    in_force: 1, pipelines: { static: "Picture" }, work: { picture: "Single picture", film_minute: "Film from a media job, one minute" }, extra_key: "extra_percent", spread_note: "",
    items: [{ ...priceVersion(1, "not_needed"), in_force: true, charges: { static: 5 * M, film_minute: 4 * M, extra_percent: 20 } }],
  };
  const plans: PlansWithTerms = { items: [], pipelines: { static: "Picture" } };
  const log = await installM37(page, { ...m37Gets(CTX_ADMIN), [`${P}/plans`]: plans }, (c) => (c.path === `${P}/prices` ? { status: c.method === "POST" ? 201 : 200, body: now } : undefined));
  await page.goto("/platform/commercial/prices");
  const line = page.locator('[data-testid="price-table-row"][data-key="1"]');
  await expect(line).toContainText("Extra work for a piece: up to 20 percent of its credits");
  await expect(line.getByTestId("price-missing")).toHaveText("No price, so it cannot be ordered: Single picture");
  await page.getByTestId("price-add").click();
  await page.getByTestId("price-dialog-price").fill("9");
  await page.getByTestId("price-dialog-c:picture").fill("1.5");
  await page.getByTestId("price-dialog-c:film_minute").fill("");
  await page.getByTestId("price-dialog-c:extra_percent").fill("101");
  await page.getByTestId("price-dialog-person_name").fill("Example Person");
  await page.getByTestId("price-dialog-reason").fill("an example");
  await page.getByTestId("price-dialog-submit").click();
  await expect(page.getByTestId("price-dialog-c:extra_percent-wrong")).toBeVisible();
  await page.getByTestId("price-dialog-c:extra_percent").fill("25");
  await page.getByTestId("price-dialog-submit").click();
  await expect(page.getByTestId("price-dialog")).toBeHidden();
  expect((posts(log.calls, `${P}/prices`)[0].body as { charges: unknown }).charges).toEqual({ static: 5 * M, picture: 1.5 * M, extra_percent: 25 });
});

test("a new price waits for a second person: the author has no button, another one approves it by name", async ({ page }) => {
  let approved = false;
  const now = (): PriceVersions => ({
    in_force: approved ? 4 : 1, pipelines: { static: "Picture" }, work: {}, extra_key: "extra_percent", spread_note: "",
    items: [priceVersion(5, "waiting", true), { ...priceVersion(4, approved ? "approved" : "waiting"), in_force: approved }, priceVersion(3, "refused"), { ...priceVersion(1, "not_needed"), in_force: !approved }],
  });
  const plans: PlansWithTerms = { items: [], pipelines: { static: "Picture" } };
  const log = await installM37(page, { ...m37Gets(CTX_ADMIN), [`${P}/plans`]: plans }, (c) => {
    if (c.path === `${P}/prices`) return { body: now() };
    if (c.path !== `${P}/second-person`) return undefined;
    approved = true;
    return { status: 201, body: priceVersion(4, "approved").second };
  });
  await page.goto("/platform/commercial/prices");
  const line = (v: string) => page.locator(`[data-testid="price-table-row"][data-key="${v}"]`);
  await expect(line("1")).toContainText("In use");
  await expect(line("1").getByTestId("second-waiting")).toHaveCount(0); // an entry from before keeps its state
  await expect(line("3")).toContainText("Refused, does not count");
  await expect(line("5")).toContainText("Another administrator has to approve it");
  await expect(line("5").getByTestId("second-approve")).toHaveCount(0);
  await expect(line("4")).toContainText("Does not count yet");
  await sizes(page, "second-person");
  await line("4").getByTestId("second-approve").click();
  await page.getByTestId("second-dialog-submit").click();
  await expect(page.getByTestId("second-dialog-person_name-wrong")).toBeVisible(); // nobody named
  expect(posts(log.calls, `${P}/second-person`)).toHaveLength(0);
  await page.getByTestId("second-dialog-person_name").fill("Second Person");
  await page.getByTestId("second-dialog-reason").fill("compared with the plan");
  await page.getByTestId("second-dialog-submit").click();
  await expect(line("4")).toContainText("In use");
  await expect(line("1")).not.toContainText("In use");
  expect(posts(log.calls, `${P}/second-person`)[0].body).toEqual({ kind: "CREDIT_PRICE", ref: "4", outcome: "APPROVED", person_name: "Second Person", reason: "compared with the plan" });
});

const SUB: SubscriptionOut = {
  add_ons: [], after_end: "STOP", billing_period: "month", charges: { static: 6 * M }, created_at: T, credits_per_period_microcredits: 60 * M, ends_at_period_end: false, grace_days: 4, grace_until: null, next_plan: null,
  offered_add_ons: [], payment_needed: false, period_end: LATER, period_no: 1, period_start: T, pipelines: ["static"], plan_id: "fx-plan", plan_name: "Example plan", plan_version: 1, platforms: null, price_paisa: 70_000,
  price_version: 1, simulated: true, state: "active", subscription_id: "s1", terms_status: "EXAMPLE", unused_credits: "end", version: 2, works: true,
};
const wallet = (free: number): WalletOut => ({ exists: true, available_microcredits: free * M, held_microcredits: 6 * M, used_microcredits: 0, used_this_period_microcredits: 0, balanced: true, ending: [], entries: [], holds: [] });
const LIMITS: BrandLimitList = {
  may_change: true,
  items: [{ brand_id: "fx-brand-a", brand_name: "Fixture brand", month_microcredits: 20 * M, used_microcredits: 6 * M, left_microcredits: 14 * M, version: 1, reason: "so agreed", changed_by: "fx-admin", changed_at: T },
    { brand_id: "fx-brand-b", brand_name: "Second brand", month_microcredits: null, used_microcredits: 0, left_microcredits: null, version: 0, reason: null, changed_by: null, changed_at: null }],
};
const PAPER: InvoiceOut = {
  invoice_id: "i1", kind: "INVOICE", corrects: null, status: "ISSUED", number: "SIM-2026-0001", period_start: T, period_end: LATER, currency: "INR", price_version: 1, lines: [{ text: "Example plan", quantity: 1, unit_paisa: 70_000, amount_paisa: 70_000 }],
  net_paisa: 70_000, tax_rate_percent: null, tax_note: null, tax_paisa: null, total_paisa: null, amount_due_paisa: 70_000, credited_paisa: 0, due_on: null, payment: "open", simulated: true, created_at: T, issued_at: T, events: [],
};

test("credits given by hand: a repeat after a lost answer carries the same key, and the page shows the stored balance", async ({ page }) => {
  let tries = 0;
  const log = await installM37(page, { ...m37Gets(CTX_ADMIN), [`${P}/clients`]: { items: [{ tenant_id: CLIENT, name: "Fixture client", client_status: "active", state: "active", plan_name: "Example plan", period_end: LATER, works: true, available_microcredits: 54 * M, held_microcredits: 6 * M, used_this_period_microcredits: 0, draft_documents: 0, unpaid_documents: 0 }] } satisfies ClientsCommercial, [`${P}/clients/${CLIENT}/subscription`]: { subscription: SUB, history: [], may_work: true, exception: null }, [`${P}/clients/${CLIENT}/credits`]: wallet(54), [`${P}/clients/${CLIENT}/brand-limits`]: LIMITS, [`${P}/clients/${CLIENT}/invoices`]: { items: [] } satisfies InvoiceList }, (c) =>
    c.path.endsWith("/credits/give") ? (++tries === 1 ? err(503, "UNAVAILABLE", "Not reachable at the moment.") : { body: wallet(64) }) : undefined,
  );
  await page.goto(`/platform/commercial/clients/${CLIENT}`);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Plan and credits of Fixture client");
  await expect(page.getByTestId("switched-off")).toBeVisible();
  await expect(page.getByTestId("credits-free")).toContainText("54");
  await page.getByTestId("credits-give").click();
  await page.getByTestId("give-dialog-credits").fill("0");
  await page.getByTestId("give-dialog-reason").fill("agreed on the phone");
  await page.getByTestId("give-dialog-submit").click();
  await expect(page.getByTestId("give-dialog-credits-wrong")).toBeVisible();
  await page.getByTestId("give-dialog-credits").fill("10");
  await page.getByTestId("give-dialog-submit").click();
  await expect(page.getByTestId("give-dialog-error")).toBeVisible();
  await expect(page.getByTestId("credits-free")).toContainText("54");
  await page.getByTestId("give-dialog-submit").click();
  await expect(page.getByTestId("credits-free")).toContainText("64");
  const sent = posts(log.calls, `${P}/clients/${CLIENT}/credits/give`);
  expect(sent.map((x) => (x.body as { microcredits: number }).microcredits)).toEqual([10 * M, 10 * M]);
  expect(sent[0].headers["idempotency-key"]).toBeTruthy();
  expect(sent[1].headers["idempotency-key"]).toBe(sent[0].headers["idempotency-key"]);
  await sizes(page, "client-account");
});

test("a limit of credits for one brand: what is left is shown, empty takes it away, and another person's change is not overwritten", async ({ page }) => {
  let tries = 0;
  const path = `${P}/clients/${CLIENT}/brand-limits/fx-brand-a`;
  const log = await installM37(page, { ...m37Gets(CTX_ADMIN), [`${P}/clients/${CLIENT}/subscription`]: { subscription: SUB, history: [], may_work: true, exception: null }, [`${P}/clients/${CLIENT}/credits`]: wallet(54), [`${P}/clients/${CLIENT}/brand-limits`]: LIMITS, [`${P}/clients/${CLIENT}/invoices`]: { items: [] } satisfies InvoiceList }, (c) =>
    c.path !== path || c.method !== "PUT" ? undefined : ++tries === 1 ? err(409, "VERSION_CONFLICT", "Somebody changed this limit.") : { body: { ...LIMITS, items: [{ ...LIMITS.items[0], month_microcredits: null, left_microcredits: null, version: 2 }, LIMITS.items[1]] } },
  );
  await page.goto(`/platform/commercial/clients/${CLIENT}`);
  const first = page.getByTestId("brand-limit-table-row").first();
  await expect(first).toContainText("14");
  await expect(page.getByTestId("brand-limit-table-row").nth(1)).toContainText("No limit of its own");
  await first.getByTestId("brand-limit-edit").click();
  await page.getByTestId("brand-limit-dialog-credits").fill("-1");
  await page.getByTestId("brand-limit-dialog-reason").fill("no limit any more");
  await page.getByTestId("brand-limit-dialog-submit").click();
  await expect(page.getByTestId("brand-limit-dialog-credits-wrong")).toBeVisible();
  await page.getByTestId("brand-limit-dialog-credits").fill("");
  await page.getByTestId("brand-limit-dialog-submit").click();
  await expect(page.getByTestId("brand-limit-dialog-error")).toBeVisible();
  await expect(first).toContainText("14");
  await page.getByTestId("brand-limit-dialog-submit").click();
  await expect(first).toContainText("No limit of its own");
  expect(log.calls.filter((c) => c.path === path && c.method === "PUT")[0].body).toEqual({ month_microcredits: null, reason: "no limit any more", expected_version: 1 });
});

const PLAN: MyPlan = {
  subscription: SUB, history: [], may_work: true, exception: null, limits: [{ limit: "max_brands", text: "brands", allowed: 2, in_use: 1 }], credits: wallet(54), sees_documents: true, own_brands_only: false, monthly_credit_limit_microcredits: null,
  credit_price: { version: 1, currency: "INR", micropaisa: 900 * M, status: "EXAMPLE" }, payments_on: false,
};

test("without a subscription: the client reads why nothing new starts and what to do, and until when an exception lasts", async ({ page }) => {
  const without = { ...PLAN, subscription: null, credits: { ...PLAN.credits, exists: false } };
  const rest = { "my-plan/brand-limits": LIMITS, "my-plan/invoices": { items: [] } satisfies InvoiceList };
  await installM37(page, { ...m37Gets(CTX_EDITOR), "my-plan": { ...without, may_work: false } satisfies MyPlan, ...rest });
  await page.goto("/plan");
  await expect(page.getByTestId("plan-stopped")).toContainText("there is no subscription");
  await expect(page.getByTestId("plan-stopped")).toContainText("Ask the platform team to start one, or to allow work without one for a while");
  await sizes(page, "my-plan-none");
  await page.unrouteAll();
  await installM37(page, { ...m37Gets(CTX_EDITOR), "my-plan": { ...without, exception: { state: "in_force", origin: "person", valid_until: LATER, recorded_at: T, reason: null, actor_id: null } } satisfies MyPlan, ...rest });
  await page.goto("/plan");
  await expect(page.getByTestId("no-subscription")).toContainText("allows you to work without one until");
  await expect(page.getByTestId("plan-stopped")).toHaveCount(0);
});

test("a platform administrator allows work without a subscription with a reason and an end, and withdraws it", async ({ page }) => {
  const at = `${P}/clients/${CLIENT}/work-exception`;
  const none: SubscriptionView = { subscription: null, history: [], may_work: false, exception: null };
  const given: SubscriptionView = { ...none, may_work: true, exception: { state: "in_force", origin: "person", valid_until: LATER, recorded_at: T, reason: "a trial was agreed", actor_id: "fx-admin" } };
  const log = await installM37(page, { ...m37Gets(CTX_ADMIN), [`${P}/clients/${CLIENT}/subscription`]: none, [`${P}/clients/${CLIENT}/credits`]: wallet(0), [`${P}/clients/${CLIENT}/brand-limits`]: LIMITS, [`${P}/clients/${CLIENT}/invoices`]: { items: [] } satisfies InvoiceList }, (c) =>
    c.method !== "POST" ? undefined : c.path === at ? { status: 201, body: given } : c.path === `${at}/withdraw` ? { body: { ...none, exception: { ...given.exception!, state: "withdrawn", valid_until: null, reason: "the trial is over" } } } : undefined,
  );
  await page.goto(`/platform/commercial/clients/${CLIENT}`);
  const card = page.getByTestId("work-exception");
  await expect(card).toContainText("not allowed");
  await page.getByTestId("exception-give").click();
  await page.getByTestId("exception-dialog-days").fill("0");
  await page.getByTestId("exception-dialog-reason").fill("a trial was agreed");
  await page.getByTestId("exception-dialog-submit").click();
  await expect(page.getByTestId("exception-dialog-days-wrong")).toBeVisible();
  await page.getByTestId("exception-dialog-days").fill("28");
  await page.getByTestId("exception-dialog-submit").click();
  await expect(card).toContainText("given by fx-admin. Reason: a trial was agreed");
  const sent = posts(log.calls, at)[0].body as { reason: string; valid_until: string };
  expect(sent.reason).toBe("a trial was agreed");
  expect(Math.round((Date.parse(sent.valid_until) - Date.now()) / 86_400_000)).toBe(28);
  await sizes(page, "client-exception");
  await page.getByTestId("exception-withdraw").click();
  await page.getByTestId("exception-dialog-reason").fill("the trial is over");
  await page.getByTestId("exception-dialog-submit").click();
  await expect(card).toContainText("was withdrawn");
  await expect(page.getByTestId("no-subscription")).toContainText("No new paid work can start");
  expect(posts(log.calls, `${at}/withdraw`)[0].body).toEqual({ reason: "the trial is over" });
});

test("a client's own plan: an example price says so, a stopped plan says so, and a viewer sees no document", async ({ page }) => {
  await installM37(page, { ...m37Gets(CTX_EDITOR), "my-plan": { ...PLAN, subscription: { ...SUB, state: "suspended", works: false } }, "my-plan/brand-limits": LIMITS, "my-plan/invoices": { items: [PAPER] } satisfies InvoiceList });
  await page.goto("/plan");
  await expect(page.getByTestId("plan-stopped")).toContainText("No new work can start");
  await expect(page.getByTestId("my-credits")).toContainText("only an example");
  await expect(page.getByTestId("my-documents")).toContainText("simulated");
  await expect(page.getByTestId("my-documents")).toContainText("SIM-2026-0001");
  await sizes(page, "my-plan");
  await page.unrouteAll();
  const log = await installM37(page, { ...m37Gets(CTX_VIEWER), "my-plan": { ...PLAN, sees_documents: false, own_brands_only: true, credit_price: null, subscription: { ...SUB, price_paisa: null } }, "my-plan/brand-limits": { may_change: false, items: [LIMITS.items[0]] } satisfies BrandLimitList });
  await page.goto("/plan");
  await expect(page.getByTestId("brand-limit-table-row")).toHaveCount(1);
  await expect(page.getByTestId("brand-limit-edit")).toHaveCount(0);
  await expect(page.getByTestId("my-credits")).toBeVisible();
  await expect(page.getByTestId("own-brands-only")).toContainText("only the pieces of the brands you work for");
  await expect(page.getByTestId("my-documents")).toHaveCount(0);
  expect(log.calls.filter((c) => c.path === "my-plan/invoices")).toHaveLength(0);
});

test("an application: closed says closed; open sends it once and keeps its state in this browser", async ({ page }) => {
  await installM37(page, { ...m37Gets(CTX_ADMIN), "sign-up": { open: false, plans: [] } satisfies SignupOffer });
  await page.goto("/sign-up");
  await expect(page.getByTestId("signup-closed")).toBeVisible();
  await expect(page.getByTestId("signup-form")).toHaveCount(0);
  await page.unrouteAll();
  const id = "11111111-2222-4333-8444-555555555555";
  const log = await installM37(page, { ...m37Gets(CTX_ADMIN), "sign-up": { open: true, plans: [{ plan_id: "fx-plan", name: "Example plan", price_month_paisa: null, trial_days: 5 }] } satisfies SignupOffer }, (c) =>
    c.path === "sign-up" && c.method === "POST"
      ? { status: 201, body: { request_id: id, secret: "s".repeat(43), state: "waiting" } }
      : c.path === "sign-up/state"
        ? { body: { request_id: id, state: "waiting", created_at: T, decided_at: null, reason: null } }
        : undefined,
  );
  await page.goto("/sign-up");
  await expect(page.getByRole("navigation", { name: "Primary" }).getByRole("link")).toHaveCount(0); // somebody from outside sees no menu of the console
  await expect(page).toHaveTitle("Become a client · Brain Nexus");
  await page.getByTestId("su-send").click();
  expect(posts(log.calls, "sign-up")).toHaveLength(0);
  for (const [k, v] of Object.entries({ company: "Example Works", contact_name: "Example Person", contact_email: "person@example.com", brand_name: "Example", about: "An invented company.", use: "clear, honest", proof: "We answer from its address." }))
    await page.getByTestId(`su-${k}`).fill(v);
  await page.getByTestId("su-agreed").check();
  await sizes(page, "sign-up");
  await page.getByTestId("su-send").click();
  await expect(page.getByTestId("signup-state")).toContainText("waits for a decision");
  expect(posts(log.calls, "sign-up")[0].body).toMatchObject({ company: "Example Works", words_to_use: ["clear", "honest"], agreed: true });
  await page.reload();
  await expect(page.getByTestId("signup-state")).toContainText("waits for a decision");
});

test("applications and clients' data: a person confirms, and a hold is named", async ({ page }) => {
  const queue: SignupQueue = {
    open: true, invitation: null,
    items: [{ request_id: "a1", company: "Example Works", website: null, contact_name: "Example Person", contact_email: "person@example.com", brand_name: "Example", plan_id: null, state: "waiting", created_at: T, client_id: null, accounts_proved: null, person_name: null, decision_reason: null, decided_by: null, decided_at: null, suggested_client_id: "example-works",
      answers: { about: "An invented company.", language: null, timezone: "UTC", platforms: ["instagram"], words_to_use: [], words_to_avoid: [], proof: "We answer from its address." } }],
  };
  const data: ClientsData = {
    rules: [{ rule: "ERASE", what: "what the client gave" }, { rule: "KEEP", what: "records about money" }], waiting_days: [7, 90], not_reached: ["Backups made before."],
    items: [{ tenant_id: CLIENT, name: "Fixture client", client_status: "active", on_hold: true, holds: [{ entry_id: "h1", reason: "a dispute is open", person_name: "Example Person", recorded_at: T }],
      requests: [{ request_id: "d1", kind: "DELETION", state: "requested", reason: "we leave", requested_by: "fx-editor", requested_at: T, decided_at: null, decision_reason: null, not_before: null, records_kept_to: null, result: null, done_at: null }] }],
  };
  const log = await installM37(page, { ...m37Gets(CTX_ADMIN), [`${P}/applications`]: queue, [`${P}/client-data`]: data, [`${P}/messages`]: { on: false, items: [] } });
  await page.goto("/platform/commercial/applications");
  await page.getByTestId("signup-approve").click();
  await page.getByTestId("signup-dialog-submit").click();
  await expect(page.getByTestId("signup-dialog")).toContainText("Please confirm."); // the proof was not looked at
  expect(log.calls.filter((c) => c.method === "POST")).toHaveLength(0);
  await page.getByTestId("signup-dialog-cancel").click();
  await sizes(page, "applications");
  await page.unrouteAll();
  const made: SignupQueue = { ...queue, items: [], invitation: { client_id: "example-works", invitation_id: "i1", email: "person@example.com", token: null, expires_at: T } };
  await installM37(page, { ...m37Gets(CTX_ADMIN), [`${P}/applications`]: made, [`${P}/client-data`]: data, [`${P}/messages`]: { on: false, items: [] } });
  await page.reload();
  await expect(page.getByTestId("signup-next").getByRole("link")).toHaveAttribute("href", "/platform/taxonomy/authorizations"); // what a new client still needs is named
  await page.goto("/platform/commercial/data");
  await expect(page.getByTestId("hold")).toContainText("a dispute is open");
  await expect(page.getByTestId("deletion-decide")).toBeVisible();
  await sizes(page, "clients-data");
  const open = { ...data.items[0].requests[0], state: "approved" as const, not_before: T, result: { finished: false, tries: 1, rows_erased: 1200, files_erased: 3, left: { memory_items: 2 }, kept: [{ what: "records about money", records: 7 }] } };
  await page.unrouteAll();
  await installM37(page, { ...m37Gets(CTX_ADMIN), [`${P}/client-data`]: { ...data, items: [{ ...data.items[0], requests: [open] }] }, [`${P}/messages`]: { on: false, items: [] } });
  await page.reload();
  await expect(page.getByTestId("deletion-not-finished")).toBeVisible(); // a deletion with something left is never called done
  await expect(page.getByTestId("deletion-left")).toHaveText("Left: memory items (2)");
  await page.getByTestId("deletion-kept").locator("summary").click();
  await expect(page.getByTestId("deletion-kept")).toContainText("records about money (7)");
  await expect(page.getByTestId("deletion-carry")).toBeVisible(); // and it can be carried out again
  await sizes(page, "clients-data-not-finished");
  const files = { ...open, result: { ...open.result, left: {}, files_left: 4 } }; // the records are gone, the files follow with the next try
  await page.unrouteAll();
  await installM37(page, { ...m37Gets(CTX_ADMIN), [`${P}/client-data`]: { ...data, items: [{ ...data.items[0], requests: [files] }] }, [`${P}/messages`]: { on: false, items: [] } });
  await page.reload();
  await expect(page.getByTestId("deletion-not-finished")).toBeVisible();
  await expect(page.getByTestId("deletion-left")).toHaveText("Left: files (4)");
  // files on record that nobody finds: one person says that they are lost, a second one confirms it
  const look: DeletionPreview = { request_id: "d1", rows: 12, tables: { memory_items: 12 }, undecided: {}, files_elsewhere: 0, folders: 0,
    missing: [{ place: "media files", records: 3, bytes_not_found: 900 }], loss_stated: null, loss_confirmed: false, problems: [{ code: "FILES_NOT_REACHED", text: "nothing of it is found: media files (3)" }] };
  const path = `${P}/clients/${CLIENT}/deletion/d1`;
  const stated = { ...look, loss_stated: { by: "fx-other", person_name: "Example Person", reason: "the disk is broken", at: T } };
  for (const seen of [look, stated]) {
    await page.unrouteAll();
    const said = await installM37(page, { ...m37Gets(CTX_ADMIN), [`${P}/client-data`]: { ...data, items: [{ ...data.items[0], requests: [open] }] }, [`${P}/messages`]: { on: false, items: [] }, [path]: seen },
      (c) => (c.path.endsWith("/files-lost") ? { body: data } : undefined));
    await page.reload();
    await page.getByTestId("deletion-carry").click();
    await expect(page.getByTestId("carry-missing")).toContainText("media files (3 on record)");
    await expect(page.getByTestId("carry-loss-stated")).toHaveCount(seen === look ? 0 : 1);
    await sizes(page, seen === look ? "carry-missing" : "carry-loss-stated");
    await page.getByTestId("carry-lost").click();
    await page.getByTestId("lost-dialog-person_name").fill("Second Person");
    await page.getByTestId("lost-dialog-reason").fill("looked at the disk");
    await page.getByTestId("lost-dialog-submit").click();
    await expect(page.getByTestId("lost-dialog")).toBeHidden();
    expect(posts(said.calls, `${path}/files-lost`)[0].body).toEqual({ person_name: "Second Person", reason: "looked at the disk" });
  }
});

test("words of the brand: a word is added once, kept with the version of the brand, and a refusal loses nothing", async ({ page }) => {
  const brand = { ...client().brands[0], settings: { language: "en", words: [{ word: "BrightPath", use: "write" }] } };
  const log = await installM37(page, { ...m37Gets(CTX_EDITOR), [`clients/${CLIENT}/brands/fx-brand-a`]: brand }, (c) =>
    c.method === "PATCH" ? (posts(log.calls, c.path, "PATCH").length === 1 ? err(409, "VERSION_CONFLICT", "brand changed since it was read") : { body: { ...brand, version: 3 } }) : undefined,
  );
  await page.goto("/workspace?tab=brand");
  await expect(page.getByTestId("brand-words-table-row")).toHaveCount(1);
  await page.getByTestId("brand-word-add").click();
  await page.getByTestId("brand-word-dialog-word").fill("brightpath");
  await page.getByTestId("brand-word-dialog-submit").click();
  await expect(page.getByTestId("brand-word-dialog-word-wrong")).toContainText("in the list already");
  await page.getByTestId("brand-word-dialog-word").fill("easy money");
  await page.getByTestId("brand-word-dialog-use").selectOption("never");
  await page.getByTestId("brand-word-dialog-instead").fill("a plan");
  await page.getByTestId("brand-word-dialog-submit").click();
  await expect(page.getByTestId("brand-word-dialog-error")).toBeVisible();
  await expect(page.getByTestId("brand-word-dialog-word")).toHaveValue("easy money");
  await page.getByTestId("brand-word-dialog-submit").click();
  await expect(page.getByTestId("brand-word-dialog")).toBeHidden();
  expect(posts(log.calls, `clients/${CLIENT}/brands/fx-brand-a`, "PATCH")[1].body).toEqual({ expected_version: 2, settings: { words: [{ word: "BrightPath", use: "write" }, { word: "easy money", use: "never", instead: "a plan" }] } });
  await sizes(page, "brand-words");
});

test("before a start: what the piece holds, what is free, and what is not part of the plan", async ({ page }) => {
  const plan = (free: number | null) => ({ ...PLAN, subscription: { ...SUB, works: true, state: "active", pipelines: ["static", "whatsapp"], charges: { static: 6 * M, whatsapp: 3 * M } }, credits: { ...PLAN.credits, exists: true, available_microcredits: free } });
  await installM37(page, { ...m37Gets(CTX_EDITOR), "portal/me": portalMe("editor"), "my-plan": plan(5 * M) });
  await page.goto("/production");
  await expect(page.getByTestId("piece-credits")).toContainText("holds 3 credits");
  await expect(page.getByTestId("piece-credits")).toContainText("5 credits are free");
  await page.getByTestId("production-pipeline").selectOption("static");
  await expect(page.getByTestId("piece-credits")).toContainText("Not enough credits");
  await page.getByTestId("production-pipeline").selectOption("carousel");
  await expect(page.getByTestId("piece-credits")).toContainText("not part of your plan");
  // a person of chosen brands is not told how much the whole organization has
  await page.unrouteAll();
  await installM37(page, { ...m37Gets(CTX_EDITOR), "portal/me": portalMe("editor"), "my-plan": { ...plan(null), own_brands_only: true, sees_documents: false } });
  await page.goto("/production");
  await expect(page.getByTestId("piece-credits")).toContainText("the start checks whether enough are free");
  await page.goto("/plan");
  await expect(page.getByTestId("credits-of-the-whole")).toBeVisible();
  await expect(page.getByTestId("plan-credit-records")).toHaveAttribute("href", "/credits");
  await expect(page.getByTestId("credits-free")).toHaveCount(0);
});

test("spending and limits: the real orders are shown from their own records, and zero only when these say zero", async ({ page }) => {
  const sum = (over: Partial<CostSum>): CostSum => ({ ...SUM, classes: {}, examples: false, failed_orders: 0, unclear_orders: 0, ...over });
  const none = { orders: 0, usd_micro: 0, inr_micropaisa: 0, without_inr: 0 };
  const two = { measured: { ...none, orders: 1, usd_micro: 30_000, without_inr: 1 }, estimated: { ...none, orders: 1, usd_micro: 1_200_000, without_inr: 1 } };
  const spent: CostReport = { ...COSTS, totals: sum({ orders: 2, real_orders: 2, classes: two, total_usd_micro: 1_230_000 }), groups: [{ ...sum({ orders: 2, real_orders: 2, classes: two, total_usd_micro: 1_230_000 }), value: "openai", name: null, client_name: null }] };
  let now: CostReport | null = spent;
  const log = await installM37(page, { ...m37Gets(CTX_ADMIN), "portal/me": portalMe("admin"), "usage/controls": MOCK_USAGE_CONTROLS }, (c) => (c.path === `${P}/costs` ? (now ? { body: now } : err(409, "CONFLICT", "The records are being written.")) : undefined));
  const at = async (path: string, kpi: string) => {
    await page.goto(path);
    return page.getByTestId(`${kpi}-value`);
  };
  for (const [path, kpi] of [["/spend", "kpi-real-spend"], ["/budget", "budget-real-spend"]]) {
    now = spent;
    await expect(await at(path, kpi)).toHaveText("$1.23");
    await expect(page.getByTestId(kpi)).toContainText("2 real orders");
    await expect(page.getByTestId(kpi)).toContainText("1 of them estimated");
    await expect(page.getByTestId("stored-spend-table-row")).toContainText("$1.20");
    await expect(page.locator("main")).not.toContainText(/zero spend|No real spending is recorded/i);
    await sizes(page, `stored${path.replace("/", "-")}`);
    // one order without an amount: the sum is a lower limit
    now = { ...spent, totals: sum({ orders: 3, real_orders: 3, classes: { ...two, unknown: { ...none, orders: 1, without_inr: 1 } }, total_usd_micro: null }) };
    await expect(await at(path, kpi)).toHaveText("at least $1.23");
    // not readable is not zero
    now = null;
    await expect(await at(path, kpi)).toHaveText("Could not be read");
    await expect(page.getByTestId("stored-spend-error")).toContainText("does not mean that nothing was spent");
    now = { ...COSTS, totals: sum({ orders: 0, real_orders: 0, total_usd_micro: null }), groups: [] };
    await expect(await at(path, kpi)).toHaveAttribute("data-state", "ZERO");
    await expect(page.getByTestId("stored-spend-table-empty")).toBeVisible();
  }
  expect(log.calls.filter((c) => c.method !== "GET")).toHaveLength(0);
});

test("credits of the client: compared with the records, held without an amount, and what was made waits for another person", async ({ page }) => {
  const wallet: CreditWalletOut = {
    brand_id: "fx-brand-1", wallet_of: "client", wallet_exists: true, available_microcredits: 50 * M, reserved_microcredits: 9 * M, consumed_microcredits: 1 * M, granted_microcredits: 60 * M, open_reservations: 3, price_version: 4, stop: null, synthetic: true,
    work: [{ unit: "picture", name: "Single picture", microcredits: 2 * M }, { unit: "voice_text", name: "Voice, 1,000 characters", microcredits: null }],
    open_holds: [
      { hold_id: "h1", piece: "Film, one minute", quantity: 3, amount_microcredits: 4 * M, says: "MADE", used_microcredits: 3 * M, why: "the records say that it was made" },
      { hold_id: "h2", piece: "Single picture", quantity: 2, amount_microcredits: 4 * M, says: "UNKNOWN", used_microcredits: 0, why: "no record says what became of it; a person decides" },
      { hold_id: "h3", piece: "Static post", quantity: null, amount_microcredits: 1 * M, says: "NOT_MADE", used_microcredits: 0, why: "the records say that nothing was made" },
    ],
  };
  const result = (id: string, lines: Record<string, unknown>[], over: Partial<CreditRunResult> = {}): CreditRunResult => ({ execution_id: id, spec_workflow_id: "W30", status: "AWAITING_APPROVAL", brand_id: "fx-brand-1", wallet_of: "client", approval_id: `a-${id}`, ledger_results: lines, held: [], activated: false, billed: false, synthetic: true, ...over }) as CreditRunResult;
  const held = (name: string) => ({ op: "reserve", op_key: name, decision: "RESERVED", applied: true, unit: "picture", quantity: 2, text: `${name}: held, 2 x Single picture at the approved price` });
  const runs = [result("run-2", [held("Fair-prints")]), result("run-1", [held("Refused")], { approval_decision: "REJECTED" })];
  let tries = 0;
  let stop: string | null = null;
  const log = await installM37(page, { ...m37Gets(CTX_EDITOR) }, (c) => {
    if (c.path === "credits/runs" && c.method === "POST")
      return ++tries === 1 ? err(503, "UNAVAILABLE", "Not reachable at the moment.") : { body: result("run-3", [{ op: "settle", op_key: "records:h1", decision: "SETTLED", applied: true, text: "Film, one minute: used, the records say that it was made" }]) };
    if (c.path === "credits/wallet") return { body: { ...wallet, stop } };
    if (c.path === "credits/runs") return { body: { items: runs, synthetic: true } };
    if (c.path === "credits/ledger") return { body: { brand_id: "fx-brand-1", reservations: [], synthetic: true, items: [{ transaction_id: "t1", kind: "reserve", reservation_id: "h1", idempotency_key: "k", granted_delta: 0, available_delta: -4 * M, reserved_delta: 4 * M, consumed_delta: 0, reason: "the work started", actor_id: "x", execution_id: null, created_at: T, synthetic: true }] } };
    return undefined; // the check of the balance cannot be read
  });
  await page.goto("/credits");
  await expect(page.getByTestId("client-ledger-wallet")).toContainText("50");
  await expect(page.getByTestId("ledger-open-row")).toHaveCount(3);
  await expect(page.getByTestId("ledger-open-row").nth(0)).toContainText("It was made");
  await expect(page.getByTestId("ledger-open-row").nth(1)).toContainText("No record knows");
  await expect(page.getByTestId("ledger-entries-row")).toContainText("Held for a piece");
  await expect(page.getByTestId("ledger-open-row").nth(1)).toContainText("not known yet"); // never "nothing"
  await expect(page.getByTestId("ledger-price-row").nth(1)).toContainText("no approved price");
  await expect(page.getByTestId("client-ledger-unread")).toContainText("the check of the balance");
  await expect(page.locator("main")).not.toContainText(/[$₹]/);
  await page.getByTestId("ledger-compare").click();
  await expect(page.getByTestId("client-ledger-holds")).toContainText("Not reachable at the moment.");
  await expect(page.getByTestId("ledger-done")).toHaveCount(0); // a refusal is no success
  await page.getByTestId("ledger-compare").click();
  await expect(page.getByTestId("ledger-done")).toContainText("Film, one minute: used");
  await expect(page.getByTestId("ledger-done")).toContainText("Another person confirms");
  // a hold: only work with a price can be chosen, and no amount is asked for or sent
  await page.getByTestId("ledger-hold").click();
  await expect(page.getByTestId("ledger-hold-dialog-unit").locator("option", { hasText: "Voice" })).toHaveCount(0);
  await page.getByTestId("ledger-hold-dialog-unit").selectOption("picture");
  await page.getByTestId("ledger-hold-dialog-quantity").fill("0");
  await page.getByTestId("ledger-hold-dialog-name").fill("Print for the fair");
  await page.getByTestId("ledger-hold-dialog-submit").click();
  await expect(page.getByTestId("ledger-hold-dialog-quantity-wrong")).toBeVisible();
  await page.getByTestId("ledger-hold-dialog-quantity").fill("3");
  await page.getByTestId("ledger-hold-dialog-submit").click();
  await expect(page.getByTestId("ledger-hold-dialog")).toBeHidden();
  // what was made: a hold that was refused before is not offered
  await page.getByTestId("ledger-close").click();
  await expect(page.getByTestId("ledger-close-dialog-name").locator("option", { hasText: "Refused" })).toHaveCount(0);
  await page.getByTestId("ledger-close-dialog-name").selectOption("Fair-prints");
  await page.getByTestId("ledger-close-dialog-what").selectOption("settle");
  await page.getByTestId("ledger-close-dialog-quantity").fill("1");
  await page.getByTestId("ledger-close-dialog-submit").click();
  await expect(page.getByTestId("ledger-close-dialog")).toBeHidden();
  const sent = posts(log.calls, "credits/runs").map((x) => (x.body as { operations: unknown[] }).operations);
  expect(sent).toEqual([[], [], [{ op: "reserve", op_key: "Print-for-the-fair", unit: "picture", quantity: 3 }], [{ op: "settle", op_key: "Fair-prints.end", reservation_op_key: "Fair-prints", quantity: 1 }]]);
  await sizes(page, "client-ledger");
  stop = "the subscription is suspended";
  await page.reload();
  await expect(page.getByTestId("client-ledger-stop")).toContainText("the subscription is suspended");
  await expect(page.getByTestId("ledger-hold")).toBeDisabled();
  await expect(page.getByTestId("ledger-compare")).toBeEnabled(); // what is open is still closed
});

test("spending: a client's person never asks for supplier costs and sees none", async ({ page }) => {
  const log = await installM37(page, { ...m37Gets(CTX_EDITOR), "portal/me": portalMe("editor"), "usage/controls": MOCK_USAGE_CONTROLS, [`${P}/costs`]: COSTS });
  for (const path of ["/spend", "/budget", "/usage", "/credits"]) {
    await page.goto(path);
    await page.waitForLoadState("networkidle");
    await expect(page.getByTestId("stored-spend")).toHaveCount(0);
    await expect(page.locator("main")).not.toContainText("$");
  }
  expect(log.calls.filter((c) => c.path.startsWith(P))).toHaveLength(0);
});

const NO_MESSAGES: MessageAddresses = { on: false, items: [], brands: [], most: 3 };
const MY_DATA: MyData = { holds: [], not_reached: [], on_hold: false, requests: [], rules: [], waiting_days: [7, 30] };
const address = (over: Partial<ClientMessageAddress> = {}): ClientMessageAddress => ({
  target_id: "t1", name: "Example shop", address: "https://hooks.example.com/pieces", brand_id: null, brand_name: null, state: "asked", asked_by: "fx-editor", asked_at: T, decided_person: null,
  decided_reason: null, decided_at: null, stopped_at: null, last_sent_at: null, sent: 0, given_up: 0, tries: 0, problem: null, next_at: null, tenant_id: CLIENT, client_name: "Fixture client", ...over,
});

test("your data: what a key did, that it ends soon, and that it ended with the person who made it", async ({ page }) => {
  const k = { key_id: "k1", name: "Example shop", brand_id: null, brand_name: null, per_minute: 60, created_by: "fx-editor", created_at: T, expires_at: LATER, last_used_at: T, revoked_at: null };
  const keys: InterfaceKeys = {
    on: true, address: "/interface/v1", brands: [], most: { keys: 5, per_minute: 120, days: 366 },
    items: [
      { ...k, may: ["pieces", "results", "ask"], state: "works", ends_soon: true, used: [{ day: "2026-12-26", asked: 1200, refused: 7 }, { day: "2026-12-25", asked: 34, refused: 0 }] },
      { ...k, key_id: "k2", name: "Old shop", may: ["pieces"], state: "maker_left", revoked_at: T, ends_soon: false, used: [], last_used_at: null },
    ],
  };
  await installM37(page, { ...m37Gets(CTX_EDITOR), "my-data": MY_DATA, "my-data/support-log": { items: [], limit: 100 }, "my-data/messages": NO_MESSAGES, "my-data/keys": keys });
  await page.goto("/my-data");
  const [one, two] = [page.getByTestId("keys-table-row").first(), page.getByTestId("keys-table-row").nth(1)];
  await expect(one).toContainText("the list of pieces, results, may ask for content");
  await expect(one.getByTestId("key-ends-soon")).toContainText("ends soon, make a new one");
  await expect(one.getByTestId("key-use")).toContainText("1,234 requests in 30 days, 7 refused");
  await one.getByTestId("key-use").locator("summary").click();
  await expect(one.getByTestId("key-use")).toContainText("2026-12-25: 34");
  await expect(two).toContainText("who made it is no administrator any more");
  await expect(two).toContainText("Never");
  await expect(two.getByTestId("key-withdraw")).toHaveCount(0);
  await sizes(page, "my-data-key-use");
});

test("your data: another system gets messages only after the operator allowed its address", async ({ page }) => {
  let now: MessageAddresses = { ...NO_MESSAGES, brands: [{ brand_id: "fx-brand-a", name: "Fixture brand" }] };
  const keys: InterfaceKeys = { on: true, address: "/interface/v1", brands: [], items: [], most: { keys: 5, per_minute: 120, days: 366 } };
  const log = await installM37(page, { ...m37Gets(CTX_EDITOR), "my-data": MY_DATA, "my-data/support-log": { items: [], limit: 100 }, "my-data/keys": keys }, (c) => {
    if (c.path === "my-data/messages/t1/signing-key") return { body: { target_id: "t1", key: "bns_example" } };
    if (c.path === "my-data/messages/t1/stop") now = { ...now, items: [address({ state: "stopped", stopped_at: T })] };
    else if (c.path !== "my-data/messages") return undefined;
    else if (c.method === "POST") now = { ...now, items: [address()] };
    return { status: c.method === "POST" && c.path === "my-data/messages" ? 201 : 200, body: now };
  });
  await page.goto("/my-data");
  await expect(page.getByTestId("messages-off")).toContainText("No message is sent");
  await expect(page.getByTestId("message-ask")).toHaveCount(0);
  now = { ...now, on: true };
  await page.reload();
  await page.getByTestId("message-ask").click();
  await page.getByTestId("message-dialog-name").fill("Example shop");
  await page.getByTestId("message-dialog-address").fill("http://hooks.example.com");
  await page.getByTestId("message-dialog-submit").click();
  await expect(page.getByTestId("message-dialog-address-wrong")).toBeVisible();
  expect(posts(log.calls, "my-data/messages")).toHaveLength(0);
  await page.getByTestId("message-dialog-address").fill("https://hooks.example.com/pieces");
  await page.getByTestId("message-dialog-submit").click();
  const row = page.getByTestId("messages-table-row");
  await expect(row).toContainText("Waits for the operator");
  await expect(row.getByTestId("signing-key-show")).toHaveCount(0);
  expect(posts(log.calls, "my-data/messages")[0].body).toEqual({ name: "Example shop", address: "https://hooks.example.com/pieces", brand_id: null });
  now = { ...now, items: [address({ state: "allowed", decided_person: "Example Person", decided_at: T, sent: 4, last_sent_at: T, tries: 2, problem: "It answered with an error.", next_at: LATER })] };
  await page.reload();
  await expect(row.getByTestId("message-problem")).toContainText("did not arrive. It answered with an error.");
  await row.getByTestId("signing-key-show").click();
  await expect(page.getByTestId("signing-key-text")).toHaveText("bns_example");
  await sizes(page, "my-data-messages");
  await page.getByTestId("signing-key-close").click();
  await expect(page.locator("main")).not.toContainText("bns_example");
  await row.getByTestId("message-stop").click();
  await page.getByTestId("message-end-submit").click();
  await expect(row).toContainText("Stopped");
  await expect(row.getByTestId("message-stop")).toHaveCount(0);
});

test("clients' data: a named person of the operator allows an address, with a reason", async ({ page }) => {
  let now: ClientMessageAddresses = { on: true, items: [address()] };
  const data = { items: [], rules: [], not_reached: [], waiting_days: [7, 30] };
  const log = await installM37(page, { ...m37Gets(CTX_ADMIN), [`${P}/client-data`]: data }, (c) => {
    if (c.path === `${P}/messages/${CLIENT}/t1`) now = { ...now, items: [address({ state: "allowed", decided_person: "Example Person", decided_reason: "It is theirs.", decided_at: T })] };
    else if (c.path !== `${P}/messages`) return undefined;
    return { body: now };
  });
  await page.goto("/platform/commercial/data");
  const row = page.getByTestId("message-desk-table-row");
  await expect(row).toContainText("https://hooks.example.com/pieces");
  await row.getByTestId("message-decide").click();
  await page.getByTestId("message-decision-submit").click();
  await expect(page.getByTestId("message-decision-person_name-wrong")).toBeVisible();
  await page.getByTestId("message-decision-outcome").selectOption("allow");
  await page.getByTestId("message-decision-person_name").fill("Example Person");
  await page.getByTestId("message-decision-reason").fill("It is theirs.");
  await page.getByTestId("message-decision-submit").click();
  await expect(row).toContainText("Gets messages");
  expect(posts(log.calls, `${P}/messages/${CLIENT}/t1`).map((x) => x.body)).toEqual([{ outcome: "allow", person_name: "Example Person", reason: "It is theirs." }]);
  await sizes(page, "message-desk");
});

test("your data: a key for another system is shown once and can be withdrawn", async ({ page }) => {
  const item = (over: Partial<InterfaceKeys["items"][number]> = {}): InterfaceKeys["items"][number] => ({
    key_id: "k1", name: "Example shop", brand_id: null, brand_name: null, per_minute: 60, state: "works", created_by: "fx-editor", created_at: T, expires_at: LATER, last_used_at: null, revoked_at: null, may: ["pieces"], ends_soon: false, used: [], ...over,
  });
  const KEY = `bnk.${CLIENT}.${"x".repeat(43)}`;
  const mine: MyData = { holds: [], not_reached: [], on_hold: false, requests: [], rules: [], waiting_days: [7, 30] };
  let now: InterfaceKeys = { on: false, address: "/interface/v1", items: [], brands: [{ brand_id: "fx-brand-a", name: "Fixture brand" }], most: { keys: 5, per_minute: 120, days: 366 } };
  const log = await installM37(page, { ...m37Gets(CTX_EDITOR), "my-data": mine, "my-data/support-log": { items: [{ at: T, what: "opened a file of a piece", read_only: true, reason: null }], limit: 100 }, "my-data/messages": NO_MESSAGES }, (c) => {
    if (c.path === "my-data/keys/k1/withdraw") now = { ...now, items: [item({ state: "withdrawn", revoked_at: T })] };
    else if (c.path === "my-data/keys" && c.method === "POST") {
      if (posts(log.calls, c.path).length === 1) return err(409, "INTERFACE_OFF", "The operator has not switched this on.");
      now = { ...now, items: [item({ brand_id: "fx-brand-a", brand_name: "Fixture brand" })] };
      return { status: 201, body: { ...now, key: KEY } };
    } else if (c.path !== "my-data/keys") return undefined;
    return { body: now };
  });
  await page.goto("/my-data");
  await expect(page.getByTestId("keys-off")).toContainText("No other system can read anything");
  await expect(page.getByTestId("key-make")).toHaveCount(0);
  await expect(page.getByTestId("export-start")).toBeEnabled(); // the rest of the page is as before
  await expect(page.getByTestId("access")).toContainText("the last 100 changes and the last 100 looks");
  await expect(page.getByTestId("access")).toContainText("Opened a file of a piece");
  await expect(page.getByTestId("access")).not.toContainText("No, changed"); // opening a file changes nothing
  now = { ...now, on: true };
  await page.reload();
  await page.getByTestId("key-make").click();
  await page.getByTestId("key-dialog-days").fill("400");
  await page.getByTestId("key-dialog-submit").click();
  await expect(page.getByTestId("key-dialog-name-wrong")).toBeVisible();
  await expect(page.getByTestId("key-dialog-days-wrong")).toContainText("1 to 366");
  expect(posts(log.calls, "my-data/keys")).toHaveLength(0);
  await page.getByTestId("key-dialog-name").fill("Example shop");
  await page.getByTestId("key-dialog-days").fill("30");
  await page.getByTestId("key-dialog-brand").selectOption("fx-brand-a");
  await page.getByTestId("key-dialog-pieces").uncheck();
  await page.getByTestId("key-dialog-submit").click();
  await expect(page.getByTestId("key-dialog")).toContainText("Choose at least one thing");
  expect(posts(log.calls, "my-data/keys")).toHaveLength(0);
  await page.getByTestId("key-dialog-pieces").check();
  await page.getByTestId("key-dialog-calendar").check();
  await page.getByTestId("key-dialog-submit").click();
  await expect(page.getByTestId("key-dialog-error")).toContainText("not switched this on"); // a refusal is no success
  await expect(page.getByTestId("key-made")).toHaveCount(0);
  await page.getByTestId("key-dialog-submit").click();
  await expect(page.getByTestId("key-text")).toHaveText(KEY);
  expect(posts(log.calls, "my-data/keys")[1].body).toEqual({ name: "Example shop", brand_id: "fx-brand-a", days: 30, per_minute: 60, may: ["pieces", "calendar"] });
  await expect(page.getByTestId("keys-table-row")).toContainText("Only Fixture brand");
  await sizes(page, "my-data-key");
  await page.getByTestId("key-kept").click();
  await expect(page.locator("main")).not.toContainText(KEY);
  await page.getByTestId("key-withdraw").click();
  await page.getByTestId("key-end-submit").click();
  await expect(page.getByTestId("keys-table-row")).toContainText("Withdrawn");
  await expect(page.getByTestId("key-withdraw")).toHaveCount(0);
  await page.reload();
  await expect(page.getByTestId("keys-table-row")).toContainText("Withdrawn");
  await expect(page.locator("main")).not.toContainText(KEY);
});

test("what the operator opened is a short list first, and the whole one when it is asked for", async ({ page }) => {
  const items = Array.from({ length: 60 }, (_, i) => ({ at: T, what: `read page ${i + 1}`, read_only: true, reason: null }));
  await installM37(page, { ...m37Gets(CTX_EDITOR), "my-data": MY_DATA, "my-data/support-log": { items, limit: 200 }, "my-data/messages": NO_MESSAGES, "my-data/keys": { on: true, address: "/interface/v1", brands: [], items: [], most: { keys: 5, per_minute: 120, days: 366 } } });
  await page.goto("/my-data");
  const rows = page.getByTestId("access-table-row");
  await expect(rows).toHaveCount(10);
  await page.getByTestId("access-all").click();
  await expect(rows).toHaveCount(60);
  await expect(page.getByTestId("access-all")).toHaveCount(0);
});
