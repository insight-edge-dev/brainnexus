/**
 * Mission 47 (PROPOSED ADR-0081; beyond RC4): countries, licences and trading signals in the browser. Hermetic fixture backend with invented people,
 * countries' records and prices: nothing is published. The rules themselves are proved by test_m47_finance_db and test_m47_signal_values.
 */
import { expect, test } from "@playwright/test";
import type { FinanceRecord, FinanceRecordsOut, FinanceSubject, TextCheckOut, TradingSignal } from "../src/contracts/generated";
import { usable } from "./fixtures/a11y";
import { CTX_ADMIN, CTX_EDITOR, err, installM37, m37Gets, posts } from "./fixtures/m37-backend";

const T = "2026-12-28T10:00:00.000Z";
const list = (kind: FinanceRecordsOut["kind"], items: FinanceSubject[] = []): FinanceRecordsOut => ({ kind, items, statement: "I compared this with the official sources.", connected_sources: [], built_in: kind === "asset_class" ? { commodities: 900, funds: 86400 } : {} });
const record = (value: Record<string, unknown>, state: FinanceRecord["state"], over: Partial<FinanceRecord> = {}): FinanceRecord => ({
  record_id: "11111111-1111-4111-8111-111111111111", version: 1, state, state_label: state === "authorized" ? "On record" : "Draft, counts for nothing", value, for_brand: null, written_at: T, ends_soon: false,
  decision: state === "authorized" ? { event: "authorized", person_name: "Olga Owner", adviser_name: "Example Adviser", adviser_qualification: "analyst", adviser_confirmation: "Letter of this week.", valid_until: "2027-06-30T23:59:59.000Z", reason: null, decided_at: T } : null, ...over,
});
const subject = (key: string, r: FinanceRecord): FinanceSubject => ({ subject_key: key, state: r.state, state_label: r.state_label, newest: r, in_force: r.state === "authorized" ? r : null, versions: [r] });

test("a country is put on record on one page with one confirmation, and withdrawn with a reason", async ({ page }) => {
  let countries = list("jurisdiction");
  let refuse = true;
  const log = await installM37(page, m37Gets(CTX_ADMIN), (c) => {
    if (c.path === "finance/records/asset_class") return { body: list("asset_class") };
    if (c.path === "finance/records/jurisdiction") return { body: countries };
    if (c.path === "finance/countries/IN") {
      const b = c.body as { value: Record<string, unknown>; confirm: boolean };
      if (b.confirm && refuse) return (refuse = false), err(409, "RECORD_INCOMPLETE", "this is still missing: an end date");
      return (countries = list("jurisdiction", [subject("IN", record(b.value, b.confirm ? "authorized" : "draft"))])), { status: 201, body: countries };
    }
    if (c.path === "finance/withdraw") return (countries = list("jurisdiction", [{ ...countries.items[0], state: "withdrawn", state_label: "Withdrawn", in_force: null }])), { status: 201, body: countries };
    return undefined;
  });
  await page.goto("/platform/finance");
  await expect(page.getByTestId("countries-none")).toBeVisible();
  await usable(page, "no country");
  await page.getByTestId("country-pick").selectOption({ label: "India" });
  await expect(page.getByRole("heading", { name: "India" })).toBeVisible();
  await expect(page.getByTestId("country-form")).not.toContainText("ERROR");
  await page.getByTestId("country-kind-trading_signal").selectOption("policy");
  await page.getByTestId("country-languages-en").check();
  await page.getByTestId("country-classes-commodities").check();
  await page.getByTestId("country-reach").selectOption("no");
  await page.getByTestId("country-limited").selectOption("no");
  await page.getByTestId("country-licences").fill("A registration as research analyst.");
  await page.getByTestId("country-disclosures").fill("The approved notice.");
  await page.getByTestId("source-title-0").fill("Example authority");
  await page.getByTestId("source-url-0").fill("https://example.org/rules");
  await page.getByTestId("source-day-0").fill("2026-12-28");
  await page.getByTestId("adviser-name").fill("Example Adviser");
  await page.getByTestId("adviser-qualification").fill("analyst");
  await page.getByTestId("adviser-confirmation").fill("Letter of this week.");
  const save = page.getByTestId("finance-save");
  await expect(save).toBeDisabled(); // no name and no confirmation yet
  await page.getByTestId("finance-name").fill("Olga Owner");
  await expect(save).toBeDisabled();
  await page.getByTestId("finance-accept").check();
  await usable(page, "the page of a country");
  await save.click();
  await expect(page.getByTestId("country-error")).toContainText("an end date"); // what is missing is named, and nothing is lost
  await page.getByTestId("finance-end").fill("2027-06-30");
  await save.click();
  await expect(page.getByTestId("country-done")).toContainText("India is on record.");
  const row = page.getByTestId("country");
  await expect(row).toContainText("On record");
  await expect(row).toContainText("Allowed under conditions: trading signals.");
  await expect(row).toContainText("Counts until 30 Jun 2027.");
  const sent = posts(log.calls, "finance/countries/IN").at(-1)!.body as Record<string, unknown>;
  expect(sent).toMatchObject({ confirm: true, full_name: "Olga Owner", ends_on: "2027-06-30", adviser: { name: "Example Adviser" }, value: { kinds: { trading_signal: "policy" }, languages: ["en"], asset_classes: ["commodities"], reaches_viewers_elsewhere: "no" } });
  await usable(page, "a country on record");
  await row.getByTestId("finance-withdraw").click();
  await page.getByTestId("finance-withdraw-dialog-reason").fill("the law changed");
  await expect(page.getByTestId("finance-withdraw-dialog-submit")).toBeDisabled();
  await page.getByTestId("finance-withdraw-name").fill("Olga Owner");
  await page.getByTestId("finance-withdraw-dialog-submit").click();
  await expect(row).toContainText("Withdrawn");
});

test("licences, market prices and kinds of instruments have their forms, and an unconnected source is said", async ({ page }) => {
  const licence = { country: "IN", holder: "Example Research Ltd", what: "Research analyst", number: "R-1", authority: "Example authority", register_url: "https://example.org/register", kinds: ["trading_signal"], asset_classes: ["commodities"] };
  const log = await installM37(page, m37Gets(CTX_ADMIN), (c) => {
    if (c.path === "finance/records/asset_class") return { body: list("asset_class") };
    if (c.path === "finance/records/jurisdiction") return { body: list("jurisdiction") };
    if (c.path === "finance/records/market_data") return { body: list("market_data") };
    if (c.path === "finance/records/licence") return { body: list("licence", [subject("IN:R-1", record(licence, "authorized"))]) };
    if (c.path === "finance/instruments/carbon_rights") return { status: 201, body: { ...list("asset_class"), items: [subject("carbon_rights", record({ name: "Carbon rights", fresh_seconds: 600 }, "authorized"))] } };
    return undefined;
  });
  await page.goto("/platform/finance");
  await page.getByTestId("finance-tab-licences").click();
  await page.getByTestId("finance-client").selectOption({ index: 1 });
  await expect(page.getByTestId("licence")).toContainText("Example Research Ltd, India");
  await page.getByTestId("licence-open").click();
  await usable(page, "a licence");
  await page.getByTestId("finance-tab-prices").click();
  await expect(page.getByTestId("sources")).toContainText("Until then every trading signal stays held.");
  await page.getByTestId("source-open").click();
  await usable(page, "a source of prices");
  await page.getByTestId("finance-tab-instruments").click();
  await expect(page.getByTestId("instruments")).toContainText("Commodities: at most 15 minutes");
  await page.getByTestId("instrument-open").click();
  await page.getByTestId("instrument-name").fill("Carbon rights");
  await page.getByTestId("instrument-seconds").fill("600");
  await page.getByTestId("finance-name").fill("Olga Owner");
  await page.getByTestId("finance-accept").check();
  await page.getByTestId("finance-save").click();
  await expect(page.getByTestId("instrument")).toContainText("At most 10 minutes");
  expect(posts(log.calls, "finance/instruments/carbon_rights")[0].body).toEqual({ value: { name: "Carbon rights", fresh_seconds: 600 }, confirm: true, full_name: "Olga Owner" });
});

const signal = (over: Partial<TradingSignal> = {}): TradingSignal => ({
  signal_id: "22222222-2222-4222-8222-222222222222", version: 1, state: "held", state_label: "Held", instrument: "XAUUSD", asset_class: "commodities", market: "Spot metals", exchange: "Example Exchange", currency: "USD", direction: "long",
  analysis_at: T, market_data_at: T, timeframe: "1d", entry_low: "2398.50", entry_high: "2400.00", stop_loss: "2380", targets: ["2430", "2450.5"], risk_reward: ["1.50", "2.52"],
  texts: { en: { analysis: "Gold holds above 2380 and demand has been steady.", invalidation: "A close below 2380 ends this idea.", uncertainty: "The next rate decision can move the price." } },
  sources: [{ title: "Example statistics", url: "https://example.org/gold", looked_on: "2026-12-28" }], confidence: "medium", expires_at: "2026-12-30T10:00:00.000Z", countries: ["IN"], platform: "youtube", responsible: "Example Research Ltd", origin: "ai",
  written_at: T, written_by_you: true, price: null, words: [{ language: "en", text: "Trading signal: XAUUSD, Buy", sha256: "a".repeat(64) }], history: [{ event: "held", label: "Held", at: T, person: null, reason: null, receipt: null }],
  reasons: [{ code: "AMENDMENT_NOT_ACCEPTED", country: null, text: "The change of the specification for financial content is not accepted.", who: "owner" }, { code: "COUNTRY_NOT_VERIFIED", country: "IN", text: "The rules of this country are not on record.", who: "platform" }],
  may_check: true, may_approve: false, may_correct: true, may_recall: true, ...over,
});
const signals = (items: TradingSignal[], over = {}) => ({ brand_id: "fx-brand-a", items, may_write: true, why_not: null, asset_classes: ["commodities", "forex"], real_data: false, ...over });

test("a signal is written as values, held with every reason in words, corrected and recalled", async ({ page }) => {
  let items: TradingSignal[] = [];
  let refuse = true;
  const log = await installM37(page, m37Gets(CTX_EDITOR), (c) => {
    if (c.path === "finance/signals" && c.method === "GET") return { body: signals(items) };
    if (c.path === "finance/signals") {
      if (refuse) return (refuse = false), err(422, "SIGNAL_WRONG", "The stop is on the wrong side: below the entry for a buy, above it for a sell.");
      return (items = [signal()]), { status: 201, body: items[0] };
    }
    if (c.path.endsWith("/correct")) return (items = [signal({ version: 2, stop_loss: "2379" })]), { body: items[0] };
    if (c.path.endsWith("/recall")) return (items = [signal({ state: "recalled", state_label: "Recalled", reasons: [], may_check: false, may_correct: false, may_recall: false })]), { body: items[0] };
    return undefined;
  });
  await page.goto("/signals");
  await expect(page.getByTestId("signals-none")).toBeVisible();
  await usable(page, "no signal");
  await page.getByTestId("signal-new").click();
  for (const [id, v] of [["instrument", "XAUUSD"], ["market", "Spot metals"], ["exchange", "Example Exchange"], ["currency", "usd"], ["low", "2398.50"], ["high", "2400.00"], ["stop", "2410"], ["targets", "2430\n2450.5"], ["end", "2026-12-30T10:00"], ["responsible", "Example Research Ltd"], ["source", "Example statistics"], ["url", "https://example.org/gold"], ["analysis-en", "Gold holds above 2380 and demand has been steady."], ["ends-en", "A close below 2380 ends this idea."], ["unsure-en", "The next rate decision can move the price."]] as const)
    await page.getByTestId(`signal-${id}`).fill(v);
  await expect(page.getByTestId("signal-save")).toBeDisabled(); // no country yet
  await page.getByTestId("signal-country").selectOption({ label: "India" });
  await page.getByTestId("signal-in-hi").check();
  await usable(page, "the form of a signal");
  await page.getByTestId("signal-in-hi").uncheck();
  await page.getByTestId("signal-save").click();
  await expect(page.getByTestId("signal-form-error")).toContainText("The stop is on the wrong side");
  await page.getByTestId("signal-stop").fill("2380");
  await page.getByTestId("signal-save").click();
  const row = page.getByTestId("signal");
  await expect(row).toContainText("Target 2: 2450.5, gain to risk 2.52");
  await expect(page.getByTestId("signal-reasons")).toContainText("India: The rules of this country are not on record. Comes from the platform.");
  expect(posts(log.calls, "finance/signals").at(-1)!.body).toMatchObject({ brand_id: "fx-brand-a", signal: { currency: "USD", targets: ["2430", "2450.5"], stop_loss: "2380", countries: ["IN"], direction: "long", texts: { en: { invalidation: "A close below 2380 ends this idea." } } } });
  await usable(page, "a held signal");
  await row.getByTestId("signal-correct").click();
  await page.getByTestId("signal-stop").fill("2379");
  await expect(page.getByTestId("signal-save")).toBeDisabled(); // what was wrong is said first
  await page.getByTestId("signal-reason").fill("the stop was wrong");
  await page.getByTestId("signal-save").click();
  await expect(row).toContainText("Version 2");
  await row.getByTestId("signal-recall").click();
  await page.getByTestId("recall-dialog-reason").fill("no longer right");
  await page.getByTestId("recall-dialog-submit").click();
  await expect(row).toContainText("Recalled");
  await expect(row.getByTestId("signal-check")).toHaveCount(0);
});

test("a qualified person approves the words on the page, and the test source is never called a market price", async ({ page }) => {
  let now = signal({ may_approve: true, may_check: false, may_correct: false, written_by_you: false, price: { price: "100", exchange_time: T, test: true } });
  const log = await installM37(page, m37Gets({ ...CTX_EDITOR, roles: ["financial_reviewer"] }), (c) => {
    if (c.path === "finance/signals") return { body: signals([now], { may_write: false, why_not: "Your account does not have the role for this." }) };
    if (c.path.endsWith("/approve")) return (now = { ...now, may_approve: false }), { body: now };
    return undefined;
  });
  await page.goto("/signals");
  await expect(page.getByTestId("signal-price")).toHaveText("Price of the test source: 100. It is no market price.");
  await expect(page.getByTestId("signals-role")).toContainText("does not have the role");
  await page.getByTestId("signal-approve").click();
  await expect(page.getByTestId("signal-words-en")).toContainText("Trading signal: XAUUSD, Buy");
  await page.getByTestId("approve-name").fill("Rita Reviewer");
  await expect(page.getByTestId("approve-send")).toBeDisabled();
  await page.getByTestId("approve-qualification").fill("analyst");
  await usable(page, "the approval of a signal");
  await page.getByTestId("approve-send").click();
  await expect(page.getByTestId("signal-done")).toContainText("Approved in your name.");
  expect(posts(log.calls, `finance/signals/${now.signal_id}/approve`)[0].body).toEqual({ version: 1, brand_id: "fx-brand-a", full_name: "Rita Reviewer", qualification_stated: "analyst", words_sha256: ["a".repeat(64)] });
});

test("a text can be tried: its kind, why, and what it would need", async ({ page }) => {
  const answer: TextCheckOut = {
    group: "trading_signal", label: "Trading signal", doubtful: false, decision: "HELD", found: [{ label: "Trading signal", why: "names a trade with its price", sentence: "Buy gold at 2400." }],
    reasons: [{ code: "SIGNAL_NOT_RECORDED", country: null, text: "It contains a call to trade that is not recorded as a signal with all its values.", who: "writer" }], checks: [{ id: "recommendation", state: "block", text: "It recommends a trade without a recorded signal." }],
  };
  await installM37(page, m37Gets(CTX_EDITOR), (c) => (c.path === "finance/signals" ? { body: signals([]) } : c.path === "finance/check-text" ? { body: answer } : undefined));
  await page.goto("/signals");
  await page.getByTestId("text-check").locator("summary").first().click();
  await page.getByTestId("text-in").fill("Buy gold at 2400.");
  await page.getByTestId("text-go").click();
  await expect(page.getByTestId("text-result")).toContainText("Trading signal: it names a trade with its price. “Buy gold at 2400.”");
  await expect(page.getByTestId("text-result")).toContainText("Not allowed");
  await usable(page, "a checked text");
});
