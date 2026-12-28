/**
 * Mission 47 (PROPOSED ADR-0079; beyond RC4): the page Budgets of the Super Admin. Hermetic fixture backend with invented people: nothing is ordered.
 * The rules themselves are proved by test_m47_spending_budgets_db, test_m47_provider_money_db and test_m47_budget_waits_db.
 */
import { expect, test } from "@playwright/test";
import type { SpendingBudgetsOut } from "../src/contracts/generated";
import { usable } from "./fixtures/a11y";
import { budget, decision, line, money, page as answer, T, totals } from "./fixtures/budgets";
import { CTX_ADMIN, err, installM37, m37Gets, type Call } from "./fixtures/m37-backend";
import { m41Gets } from "./fixtures/m41-backend";

const P = "spending-budgets";
const sent = (calls: Call[], path = P) => calls.filter((c) => c.method === "POST" && c.path === path).map((c) => c.body);
const CODE = "ABCD-EFGH-JKLM";
/** The two other reads of the page: no stop and no price decided yet, and one provider. */
const others = (c: Call) => (c.path === `${P}/decisions` ? { body: { items: [] } } : c.path === `${P}/providers` ? { body: money() } : undefined);
const FILLED: Partial<SpendingBudgetsOut> = {
  totals: [totals("day", { spent_microcredits: 1_000_000 }), totals("week", { spent_microcredits: 3_000_000 }),
    totals("month", {
      spent_microcredits: 6_000_000, held_microcredits: 1_500_000, reserved_microcredits: 250_000, unclear_microcredits: 40_000,
      providers: [{ id: "openai", name: "OpenAI", spent_microcredits: 6_000_000, reserved_microcredits: 250_000, unclear_microcredits: 40_000, held_microcredits: 1_500_000 }],
      clients: [{ id: "fx-client-a", name: "Fixture Client A", spent_microcredits: 5_000_000, reserved_microcredits: 0, unclear_microcredits: 0, held_microcredits: 1_500_000 }],
      tests: { spent_microcredits: 1_000_000, reserved_microcredits: 290_000, unclear_microcredits: 0, held_microcredits: 0 },
    })],
  budgets: [budget(), budget({ seq: 8, scope: "provider", provider_id: "openai", label: "OpenAI", state: "reached", max_microcredits: 7_790_000, left_microcredits: 0, per_piece_max_microcredits: null }),
    budget({ seq: 9, scope: "brand", client_id: "fx-client-a", client_brand_id: "fx-brand-a", label: "Fixture Client A · Fixture Brand A", period: "week", state: "paused", paused: true, ends_at: "2027-02-01T00:00:00.000Z" })],
  not_set: ["ElevenLabs", "HeyGen"],
  waiting: [{ client: "Fixture Client A · Fixture Brand A · Weekly picture", kind: "Pictures", since: T, reasons: ["the budget for this provider has not enough left in this period"] }],
};

test("without a budget the page says so and names the approved limit; the first one needs a name and the amount typed again", async ({ page }) => {
  let now = answer();
  const log = await installM37(page, m37Gets(CTX_ADMIN), (c) => {
    if (c.path === `${P}/history`) return { body: { items: now.budgets.length ? [decision()] : [], next_before: null } };
    if (c.path !== P) return others(c);
    if (c.method === "POST") return (now = answer({ budgets: [budget()], not_set: ["OpenAI", "ElevenLabs", "HeyGen"] })), { status: 201, body: now };
    return { body: now };
  });
  await page.goto("/platform/budgets");
  await expect(page.getByTestId("budgets-not-set")).toContainText("Not set: Everything together, OpenAI, ElevenLabs, HeyGen, Cloudinary.");
  await expect(page.getByTestId("budgets")).toContainText("OpenAI USD 10.00, ElevenLabs USD 10.00, HeyGen USD 10.00, all together USD 40.00");
  await expect(page.getByTestId("kpi-left")).toContainText("No limit set");
  await expect(page.getByTestId("budgets-history-empty")).toBeVisible();
  await usable(page, "no budget yet");
  await page.getByTestId("budget-new").click();
  const save = page.getByTestId("budget-submit");
  await page.getByTestId("budget-most").fill("41");
  await page.getByTestId("budget-reason").fill("the plan for this month");
  await expect(page.getByTestId("budget-form")).toContainText("At most USD 40.00: the approved limit of this installation.");
  await page.getByTestId("budget-most").fill("20");
  await page.getByTestId("budget-piece").fill("21");
  await expect(page.getByTestId("budget-form")).toContainText("One piece cannot cost more than the whole amount.");
  await page.getByTestId("budget-piece").fill("2");
  await page.getByTestId("budget-warn").fill("50, 100");
  await expect(page.getByTestId("budget-form")).toContainText("whole numbers from 1 to 99");
  await page.getByTestId("budget-warn").fill("80, 50");
  await page.getByTestId("budget-name").fill("Olga Owner");
  await page.getByTestId("budget-code").fill(CODE);
  await page.getByTestId("budget-typed").fill("2");
  await expect(save).toBeDisabled(); // another amount than the one above
  await page.getByTestId("budget-typed").fill("20");
  await usable(page, "the form of a budget");
  await save.click();
  await expect(page.getByTestId("budget-change-done")).toContainText("The budget is recorded in your name.");
  await expect(page.getByTestId("budget-decision")).toContainText("Before: no limit. After: USD 20.00, at most USD 2.00 for one piece, warnings at 50, 80 %.");
  expect(sent(log.calls)).toEqual([{ scope: "global", period: "month", max_microcredits: 20_000_000, per_piece_max_microcredits: 2_000_000, warn_percents: [50, 80], version: 0, reason: "the plan for this month", full_name: "Olga Owner", confirmation: "20", code: CODE }]);
});

test("spent, reserved and left stand apart; a reached limit and what waits for it are said in words", async ({ page }) => {
  await installM37(page, m37Gets(CTX_ADMIN), (c) => (c.path === P ? { body: answer(FILLED) } : c.path === `${P}/history` ? { body: { items: [decision()], next_before: null } } : others(c)));
  await page.goto("/platform/budgets");
  await expect(page.getByTestId("kpi-spent")).toContainText("USD 6.00");
  await expect(page.getByTestId("kpi-reserved")).toContainText("USD 1.79");
  await expect(page.getByTestId("kpi-reserved")).toContainText("USD 0.04 unclear, may have been charged");
  await expect(page.getByTestId("kpi-left")).toContainText("USD 12.50");
  await expect(page.getByTestId("sums-providers")).toContainText("USD 0.00 of USD 7.79");
  await expect(page.getByTestId("sums-tests")).toContainText("USD 1.00 spent, USD 0.29 reserved");
  await expect(page.getByTestId("budgets-waiting")).toContainText("The budget for this provider has not enough left in this period.");
  await expect(page.locator('[data-testid=budget-row][data-scope=provider]')).toContainText("Limit reached");
  await expect(page.locator('[data-testid=budget-row][data-scope=global]')).toContainText("then it begins again by itself.");
  await expect(page.locator('[data-testid=budget-row][data-scope=brand]')).toContainText("The budget itself ends on");
  await page.getByTestId("overview-day").click();
  await expect(page.getByTestId("kpi-spent")).toContainText("USD 1.00");
  await expect(page.getByTestId("kpi-left")).toContainText("No limit set"); // the limit is one of the month
  await usable(page, "filled budgets");
});

test("less money works at once; a pause needs only a reason; more money and the end of a pause need the person", async ({ page }) => {
  const now = answer(FILLED);
  let refuse = true;
  const log = await installM37(page, m37Gets(CTX_ADMIN), (c) => {
    if (c.path === `${P}/history`) return { body: { items: [], next_before: null } };
    if (c.path === `${P}/7/periods`) return { body: { items: [{ period_start: "2026-12-01T00:00:00.000Z", period_end: "2027-01-01T00:00:00.000Z", max_microcredits: 20_000_000, used_microcredits: 6_000_000 }, { period_start: "2026-11-01T00:00:00.000Z", period_end: "2026-12-01T00:00:00.000Z", max_microcredits: null, used_microcredits: 4_000_000 }] } };
    if (others(c)) return others(c);
    if (c.path === P && c.method === "POST" && refuse) return (refuse = false), err(409, "SPENDING_BUDGET_CHANGED", "changed");
    return c.path.startsWith(P) ? { status: c.method === "POST" ? 201 : 200, body: now } : undefined;
  });
  await page.goto("/platform/budgets");
  const all = page.locator("[data-testid=budget-row][data-scope=global]");
  await all.getByTestId("budget-periods").click();
  await expect(all.getByTestId("budget-past")).toContainText("USD 4.00 used of no limit");
  await all.getByTestId("budget-edit").click();
  await expect(page.getByTestId("budget-scope")).toBeDisabled();
  await page.getByTestId("budget-most").fill("10");
  await page.getByTestId("budget-reason").fill("less in January");
  await expect(page.getByTestId("budget-name")).toHaveCount(0);
  await page.getByTestId("budget-submit").click();
  await expect(page.getByTestId("budget-change-error")).toContainText("Somebody changed this budget meanwhile.");
  await page.getByTestId("budget-submit").click();
  await expect(page.getByTestId("budget-change-done")).toContainText("The budget is changed.");
  const lowered = { scope: "global", period: "month", max_microcredits: 10_000_000, per_piece_max_microcredits: 2_000_000, warn_percents: [50, 80], version: 1, reason: "less in January" };
  expect(sent(log.calls)).toEqual([lowered, lowered]);

  await all.getByTestId("budget-pause").click();
  await page.getByTestId("budget-step-reason").fill("we look at the bill first");
  await usable(page, "the pause of a budget");
  await page.getByTestId("budget-step-submit").click();
  await expect(page.getByTestId("budget-change-done")).toContainText("Paused.");
  expect(sent(log.calls, `${P}/7/pause`)).toEqual([{ reason: "we look at the bill first" }]);

  await page.locator("[data-testid=budget-row][data-scope=brand]").getByTestId("budget-continue").click();
  await page.getByTestId("budget-step-reason").fill("the bill is right");
  await expect(page.getByTestId("budget-step-submit")).toBeDisabled();
  await page.getByTestId("budget-name").fill("Olga Owner");
  await page.getByTestId("budget-code").fill(CODE);
  await page.getByTestId("budget-typed").fill("continue");
  await page.getByTestId("budget-step-submit").click();
  await expect(page.getByTestId("budget-change-done")).toContainText("It goes on.");
  expect(sent(log.calls, `${P}/9/continue`)).toEqual([{ reason: "the bill is right", full_name: "Olga Owner", confirmation: "continue", code: CODE }]);
});

test("a budget for one automation is chosen by name, and a program that may not raise says so", async ({ page }) => {
  let may = true;
  const log = await installM37(page, m37Gets(CTX_ADMIN), (c) => (c.path === `${P}/history` ? { body: { items: [], next_before: null } }
    : c.path === P ? { status: c.method === "POST" ? 201 : 200, body: answer(may ? {} : { may_raise: false, why_not: "the program was started by an AI or test session, which may never spend money" }) } : others(c)));
  await page.goto("/platform/budgets");
  await page.getByTestId("budget-new").click();
  await page.getByTestId("budget-scope").selectOption("automation");
  await page.getByTestId("budget-client").selectOption({ label: "Fixture Client A" });
  await page.getByTestId("budget-brand").selectOption({ label: "Fixture Brand A" });
  await page.getByTestId("budget-automation").selectOption({ label: "Weekly picture" });
  await page.getByTestId("budget-period").selectOption("week");
  await page.getByTestId("budget-most").fill("5");
  await page.getByTestId("budget-ends").fill("2027-01-31");
  await page.getByTestId("budget-reason").fill("a trial of four weeks");
  await page.getByTestId("budget-name").fill("Olga Owner");
  await page.getByTestId("budget-typed").fill("5,00");
  await page.getByTestId("budget-code").fill(CODE);
  await page.getByTestId("budget-submit").click();
  await expect.poll(() => sent(log.calls)).toEqual([{ scope: "automation", client_id: "fx-client-a", brand_id: "fx-brand-a", automation_id: "fx-auto-1", period: "week", max_microcredits: 5_000_000, warn_percents: [50, 80], ends_on: "2027-01-31",
    version: 0, reason: "a trial of four weeks", full_name: "Olga Owner", confirmation: "5.00", code: CODE }]);
  may = false;
  await page.reload();
  await expect(page.getByTestId("budgets")).toContainText("You can lower and pause here, not raise.");
  await page.getByTestId("budget-new").click();
  await page.getByTestId("budget-most").fill("5");
  await page.getByTestId("budget-reason").fill("no");
  await expect(page.getByTestId("budget-form")).toContainText("this program may not do that");
  await expect(page.getByTestId("budget-submit")).toBeDisabled();
});

test("somebody of a client gets neither the page nor a request for it, and a phone shows everything", async ({ page }) => {
  const log = await installM37(page, m41Gets("editor"), (c) => (c.path.startsWith(P) ? err(403, "PLATFORM_ADMIN_REQUIRED", "only a platform administrator can do this") : undefined));
  await page.goto("/");
  await expect(page.locator('a[href="/platform/budgets"]')).toHaveCount(0);
  await page.goto("/platform/budgets");
  await expect(page.getByTestId("budget-new")).toHaveCount(0);
  expect(sent(log.calls)).toEqual([]);

  await page.unrouteAll({ behavior: "ignoreErrors" });
  await page.setViewportSize({ width: 375, height: 800 });
  await installM37(page, m37Gets(CTX_ADMIN), (c) => (c.path === P ? { body: answer(FILLED) } : c.path === `${P}/history` ? { body: { items: [decision()], next_before: null } } : others(c)));
  await page.goto("/platform/budgets");
  await expect(page.getByTestId("budget-row")).toHaveCount(3);
  await expect(page.getByTestId("provider-line")).toHaveCount(1);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await page.getByTestId("budget-new").focus();
  await page.keyboard.press("Enter");
  await expect(page.getByTestId("budget-form")).toBeVisible();
  await usable(page, "budgets on a phone");
});

test("one channel, one piece and a time between two days can have a budget, with the most for a video and an automatic run", async ({ page }) => {
  const own = [budget({ seq: 11, scope: "property", client_id: "fx-client-a", client_brand_id: "fx-brand-a", client_property_id: "fx-page-a", label: "Fixture Client A · Fixture Brand A · Fixture channel", period: "custom", state: "planned", starts_at: "2027-01-10T00:00:00.000Z", ends_at: "2027-02-01T00:00:00.000Z", period_start: "2027-01-10T00:00:00.000Z", period_end: "2027-02-01T00:00:00.000Z" }),
    budget({ seq: 12, scope: "task", client_id: "fx-client-a", client_brand_id: "fx-brand-a", task_id: "fx-piece-1", label: "Fixture Client A · Fixture Brand A · Short videos, 28 Dec 2026", period: "once", period_end: null })];
  const log = await installM37(page, m37Gets(CTX_ADMIN), (c) => (c.path === `${P}/history` ? { body: { items: [], next_before: null } } : c.path === P ? { status: c.method === "POST" ? 201 : 200, body: answer({ budgets: own }) } : others(c)));
  await page.goto("/platform/budgets");
  await expect(page.locator("[data-testid=budget-row][data-scope=property]")).toContainText("It begins on");
  await expect(page.locator("[data-testid=budget-row][data-scope=task]")).toContainText("It counts until the piece is finished.");
  await expect(page.locator("[data-testid=budget-row]").getByTestId("budget-periods")).toHaveCount(0);
  const proof = async (amount: string) => {
    await page.getByTestId("budget-most").fill(amount);
    await page.getByTestId("budget-reason").fill("the campaign of January");
    await page.getByTestId("budget-name").fill("Olga Owner");
    await page.getByTestId("budget-typed").fill(amount);
    await page.getByTestId("budget-code").fill(CODE);
  };
  const said = { version: 0, reason: "the campaign of January", full_name: "Olga Owner", code: CODE };
  await page.getByTestId("budget-new").click();
  await page.getByTestId("budget-scope").selectOption("client");
  await page.getByTestId("budget-client").selectOption({ label: "Fixture Client A" });
  await page.getByTestId("budget-period").selectOption("custom");
  await proof("5");
  await expect(page.getByTestId("budget-submit")).toBeDisabled(); // no days yet
  await page.getByTestId("budget-starts").fill("2027-01-31");
  await page.getByTestId("budget-ends").fill("2027-01-10");
  await expect(page.getByTestId("budget-form")).toContainText("The last day is before the first one.");
  await page.getByTestId("budget-starts").fill("2027-01-04");
  await page.getByTestId("budget-video").fill("6");
  await expect(page.getByTestId("budget-form")).toContainText("One video cannot cost more than the whole amount.");
  await page.getByTestId("budget-video").fill("1,50");
  await page.getByTestId("budget-run").fill("2");
  await usable(page, "a budget between two days");
  await page.getByTestId("budget-submit").click();
  await expect.poll(() => sent(log.calls)).toEqual([{ scope: "client", client_id: "fx-client-a", period: "custom", max_microcredits: 5_000_000, per_video_max_microcredits: 1_500_000, per_run_max_microcredits: 2_000_000, warn_percents: [50, 80],
    starts_on: "2027-01-04", ends_on: "2027-01-10", confirmation: "5", ...said }]);
  await page.getByTestId("budget-new").click();
  await page.getByTestId("budget-scope").selectOption("task");
  await page.getByTestId("budget-client").selectOption({ label: "Fixture Client A" });
  await page.getByTestId("budget-brand").selectOption({ label: "Fixture Brand A" });
  await page.getByTestId("budget-task").selectOption({ label: "Short videos, 28 Dec 2026" });
  await expect(page.getByTestId("budget-period")).toHaveCount(0);
  await page.getByTestId("budget-most").fill("1");
  await expect(page.getByTestId("budget-form")).toContainText("There is already a budget for this");
});

test("the emergency stop works at once with a reason, and only a named person ends it", async ({ page }) => {
  let stops: SpendingBudgetsOut["stops"] = [];
  const log = await installM37(page, m37Gets(CTX_ADMIN), (c) => {
    if (c.path === `${P}/history`) return { body: { items: [], next_before: null } };
    if (c.path === `${P}/decisions`) return { body: { items: stops.map((s) => ({ provider_id: s.provider_id, name: s.name, change: "stopped", tolerance_percent: null, human_name: s.by, reason: s.reason, created_at: s.at })) } };
    if (c.path === `${P}/stop`) stops = [{ provider_id: null, name: "Everything", by: "Olga Owner", at: T, reason: "a wrong bill" }];
    if (c.path === `${P}/release`) stops = [];
    if (others(c)) return others(c);
    return c.path.startsWith(P) ? { status: c.method === "POST" ? 201 : 200, body: answer({ stops }) } : undefined;
  });
  await page.goto("/platform/budgets");
  await page.getByTestId("budgets-stop").click();
  await expect(page.getByTestId("budget-name")).toHaveCount(0);
  await page.getByTestId("budget-step-reason").fill("a wrong bill");
  await usable(page, "the emergency stop");
  await page.getByTestId("budget-step-submit").click();
  await expect(page.getByTestId("budgets-stopped")).toContainText("Emergency stop: Everything.");
  await expect(page.getByTestId("budgets-stop")).toHaveCount(0);
  await expect(page.getByTestId("budgets-decisions")).toContainText("Emergency stop: Everything");
  expect(sent(log.calls, `${P}/stop`)).toEqual([{ reason: "a wrong bill" }]);
  await page.getByTestId("budgets-release").click();
  await page.getByTestId("budget-step-reason").fill("the bill is right");
  await page.getByTestId("budget-name").fill("Olga Owner");
  await page.getByTestId("budget-code").fill(CODE);
  await expect(page.getByTestId("budget-step-submit")).toBeDisabled();
  await page.getByTestId("budget-typed").fill("release");
  await page.getByTestId("budget-step-submit").click();
  await expect(page.getByTestId("budgets-stopped")).toHaveCount(0);
  expect(sent(log.calls, `${P}/release`)).toEqual([{ reason: "the bill is right", full_name: "Olga Owner", confirmation: "release", code: CODE }]);
  await page.getByTestId("provider-stop").click();
  await page.getByTestId("budget-step-reason").fill("the voice sounds wrong");
  await page.getByTestId("budget-step-submit").click();
  await expect.poll(() => sent(log.calls, `${P}/stop`).at(-1)).toEqual({ reason: "the voice sounds wrong", provider_id: "openai" });
});

test("each provider shows our budget and its own balance apart, where a price comes from, and what an unclear order means", async ({ page }) => {
  const busy = line({
    budgets: [budget({ scope: "provider", provider_id: "openai", label: "OpenAI" })], renews_at: "2027-01-01T00:00:00.000Z", health: "look", health_notes: ["OpenAI: the balance lasts about 5 days"],
    wallet: { unit: "usd_micro", balance: 9_000_000, left: 7_500_000, as_of: T, source: "person", days_left: 5, state: "warning", reason: "" }, price_state: "above", price_words: "A price is higher than the most that was approved for it. Nothing is ordered from this provider.",
    prices: [{ model_id: "fx-words-1", name: "made, one 1,000 tokens", microcredits: 9900, before_microcredits: 9000, most_microcredits: 9500, version: "2026-12" }], ceilings_version: 3, tolerance_percent: 10, ceilings_by: "Olga Owner", ceilings_at: T,
    may_order: false, why_not: ["a price of this provider is higher than the most that was approved for it"],
    usage: [{ period_start: "2026-12-01T00:00:00.000Z", orders: 12, finished: 10, estimated_microcredits: 2_000_000, actual_microcredits: 1_200_000, reserved_microcredits: 300_000, unclear_microcredits: 40_000, higher: 0 },
      { period_start: "2026-11-01T00:00:00.000Z", orders: 3, finished: 3, estimated_microcredits: 500_000, actual_microcredits: 510_000, reserved_microcredits: 0, unclear_microcredits: 0, higher: 1 }],
    unclear: [{ request_id: "fx-request", client_name: "Fixture Client A", brand_name: "Fixture Brand A", operation: "text", sent_at: T, reserved_micro_usd: 40_000, why: "no answer came" }],
  });
  const free = line({ provider_id: "cloudinary", name: "Cloudinary", approved_microcredits: null, ever_microcredits: null, price_state: "none", price_words: "No confirmed price is on record. Nothing with a price is ordered from this provider.", price_page: "https://cloudinary.com/pricing", prices: [], prices_since: null });
  const log = await installM37(page, m37Gets(CTX_ADMIN), (c) => (c.path === `${P}/providers` || c.path.startsWith(`${P}/providers/`) ? { status: c.method === "POST" ? 201 : 200, body: money([busy, free]) }
    : c.path === `${P}/history` ? { body: { items: [], next_before: null } } : c.path === P ? { body: answer() } : others(c)));
  await page.goto("/platform/budgets");
  const one = page.locator("[data-testid=provider-line][data-provider=openai]");
  await expect(one).toContainText("Orders nothing");
  await expect(one.getByTestId("provider-why")).toContainText("A price of this provider is higher");
  await expect(one.getByTestId("provider-facts")).toContainText("USD 12.50 left of USD 20.00 each month");
  await expect(one.getByTestId("provider-facts")).toContainText("$7.50 left; stated by a person");
  await expect(one.getByTestId("provider-facts")).toContainText("Expected at most USD 2.00, cost USD 1.20, USD 0.30 reserved, USD 0.04 unclear");
  await expect(one).toContainText("One order may have been charged");
  await expect(one.getByRole("link", { name: "Settle it" })).toHaveAttribute("href", "/platform/guardian/providers");
  await one.getByTestId("provider-prices").locator("summary").click();
  await expect(one.getByTestId("provider-prices")).toContainText("USD 0.0099");
  await expect(one.getByTestId("provider-prices")).toContainText("A price or a bill may be 10 % higher. Set by Olga Owner");
  await one.getByTestId("provider-usage").locator("summary").click();
  await expect(one.getByTestId("provider-usage")).toContainText("1 cost more than expected");
  const two = page.locator("[data-testid=provider-line][data-provider=cloudinary]");
  await expect(two.getByTestId("provider-facts")).toContainText("none of its own");
  await expect(two.getByTestId("provider-facts")).toContainText("not known");
  await expect(two.getByTestId("provider-most")).toHaveCount(0);
  await usable(page, "what each provider costs");

  await one.getByTestId("provider-most").click();
  await one.getByTestId("price-most").fill("0.0094");
  await one.getByTestId("price-reason").fill("not above this");
  await expect(one.getByTestId("price-form")).toContainText("Below the price of today");
  await expect(one.getByTestId("budget-name")).toHaveCount(0); // lower: nobody is asked
  await one.getByTestId("price-most").fill("0.0105");
  await expect(one.getByTestId("price-submit")).toBeDisabled();
  await one.getByTestId("budget-name").fill("Olga Owner");
  await one.getByTestId("budget-code").fill(CODE);
  await one.getByTestId("budget-typed").fill("openai");
  await usable(page, "the most for each price");
  await one.getByTestId("price-submit").click();
  await expect(one.getByTestId("price-done")).toContainText("The most for each price of OpenAI is recorded.");
  expect(sent(log.calls, `${P}/providers/openai/prices`)).toEqual([{ lines: [{ model_id: "fx-words-1", name: "made, one 1,000 tokens", most_microcredits: 10_500 }], tolerance_percent: 10, version: 3, reason: "not above this",
    full_name: "Olga Owner", confirmation: "openai", code: CODE }]);
});
