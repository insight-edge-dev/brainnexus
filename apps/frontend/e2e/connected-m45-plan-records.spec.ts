/**
 * Mission 45: what happens with a plan, against the hermetic fixture backend: a step is done with what shows it, two priorities against each
 * other are decided by another person, days are kept, and the ways to do a plan come from counted pieces. What the backend decides is proved
 * by test_m45_plan_records.py. Every value here is invented for the test.
 */
import { expect, test, type Page } from "@playwright/test";
import { CTX_APPROVER, CTX_EDITOR, installM37, m37Gets, posts, type Call, type Reply } from "./fixtures/m37-backend";

const GOAL = "More people bake at home";
const channels = [{ platform: "youtube", formats: ["youtube_short"], posts_per_week: 5 }, { platform: "instagram", formats: ["static_graphic"], posts_per_week: 2 }];
const step = (title: string, over: Record<string, unknown> = {}) => ({
  ref: `step:${title}`, after: [], waits_for: [], done: null, can_mark: true, question_id: null, behind: null, tenant_id: "fx-client-a", brand_id: "fx-brand-a", rank: 1, title, goal: GOAL,
  owner: "fx-editor", owner_name: "Fixture Editor", due: "2026-12-28", metric: "views", target: 100, state: "this_week", strategy_version: 2, approved_by: "fx-approver", conflicts: [], ...over });
const entry = (title: string, over: Record<string, unknown> = {}) => {
  const s = Object.fromEntries(Object.entries(step(title)).filter(([k]) => !["after", "done", "can_mark"].includes(k)));
  return { ...s, kind: "step", client_name: "Client A", brand_name: "Brand A", property_id: null, unit: null, gaps: [], ...over };
};
const FILM = "Film the first loaf", RECIPE = "Write the recipe";
const version = {
  strategy_id: "5b0f3c0a-0000-4000-8000-000000000001", ref: "strategy:v2", tenant_id: "fx-client-a", brand_id: "fx-brand-a", version: 2, status: "APPROVED",
  payload: { goals: [GOAL], audience: "People who bake for the first time", pillars: [{ name: "Bread dough", share: 100, words: [] }], channels, tone: [], languages: ["en"], avoid: [], kpis: [],
    steps: [{ title: FILM, goal: GOAL, owner: "fx-editor", due: "2026-12-28", metric: "views", target: 100, after: [] }, { title: RECIPE, goal: GOAL, owner: "fx-editor", due: "2027-01-05", metric: "views", target: 100, after: [FILM] }],
    assumptions: ["None."], branded_share: 60 },
  payload_sha256: "a".repeat(64), source: "person", basis: {}, valid_from: "2026-12-26", valid_to: null, expired: false, created_by: "fx-editor", edited_by: "fx-editor",
  created_at: "2026-12-26T08:00:00.000Z", updated_at: "2026-12-26T08:00:00.000Z", submitted_at: "2026-12-26T08:10:00.000Z", decided_by: "fx-approver", decided_at: "2026-12-26T09:00:00.000Z",
  decision_note: null, can: { edit: false, submit: false, decide: false, withdraw: true }, waits_for: null, gaps: [] };
const question = (over: Record<string, unknown> = {}) => ({
  question_id: "q-1", brand_id: "fx-brand-a", first: FILM, second: RECIPE, question: "Only one of them fits into the week", evidence: "the calendar of the week", opened_by: "fx-editor",
  opened_at: "2026-12-27T08:00:00.000Z", outcome: null, reason: null, decided_by: null, decided_at: null, gone: [], can: { decide: false, take_back: true }, waits_for: "an approver who did not ask and does neither of the two", ...over });
const measured = { days: 28, pieces: 14, per_week: 3.5, why_not: null, branded: 3, other: 7, unknown: 4 };
const scenarios = {
  brand_id: "fx-brand-a", strategy_id: version.strategy_id, version: 2, first_day: "2027-01-01", last_day: "2027-01-28", measured, can_keep: true,
  ways: [
    { way: "as_planned", per_week: 7, pieces: 28, last_day: "2027-01-28", fits: false, channels, gives_up: "This brand has finished 3.5 a week. Up to 14 of the 28 pieces would be missing, or other work waits." },
    { way: "as_measured", per_week: 3.5, pieces: 14, last_day: "2027-01-28", fits: true, channels: [{ ...channels[0], posts_per_week: 2 }, { ...channels[1], posts_per_week: 1 }], gives_up: "14 pieces fewer until the same day." },
    { way: "later", per_week: 3.5, pieces: 28, last_day: "2027-02-25", fits: true, channels: [{ ...channels[0], posts_per_week: 2 }, { ...channels[1], posts_per_week: 1 }], gives_up: "All pieces, but 28 days later." }],
  balance: { wanted: 60, measured: 30, pieces: 10, unknown: 4, far_off: true },
  forecasts: [{ forecast_id: "f-1", strategy_version: 1, way: "as_planned", pieces: 20, first_day: "2026-12-01", last_day: "2026-12-31", reason: "We hire somebody", kept_by: "fx-editor", kept_at: "2026-12-01T08:00:00.000Z", came: 11, expected_by_now: 17, over: false }] };
const days = {
  brand_id: "fx-brand-a", today: "2026-12-27", kept: null,
  days: [{ day: "2026-12-27", version: 2, kept_by: "system:daily-plan", kept_at: "2026-12-27T00:01:00.000Z", steps: 2, done: 1, items: [
    { ref: `step:${RECIPE}`, kind: "step", title: RECIPE, goal: GOAL, owner: "fx-editor", owner_name: "Fixture Editor", due: "2027-01-05", state: "later", gaps: [], waits_for: [FILM], conflicts: [{ text: "Two things in one week.", evidence: "the steps" }], metric: "views", target: 100 }] }] };
const gets = (over: Record<string, unknown> = {}) => ({
  "content-strategy": { tenant_id: "fx-client-a", brand_id: "fx-brand-a", in_force: version.strategy_id, versions: [version], used_by_runs: 4, planned_items: 7, can_write: true, note: "Planning follows this version.",
    team: [{ actor_id: "fx-editor", name: "Fixture Editor" }], next_steps: [step(FILM), step(RECIPE, { rank: 2, due: "2027-01-05", state: "later", after: [FILM], waits_for: [FILM] })] },
  "content-strategy/priorities": { as_of: "2026-12-27", more: 0, brands_without_steps: 0, incomplete: 0, items: [entry(FILM), entry(RECIPE, { behind: FILM, waits_for: [FILM] })] },
  "content-strategy/questions": { open: [question()], ended: [], can_ask: true }, "content-strategy/days": days, "content-strategy/scenarios": scenarios, ...over });
type Ctx = Parameters<typeof m37Gets>[0];
const install = (page: Page, ctx: Ctx, over: Record<string, unknown> = {}, h?: (c: Call) => Reply | undefined) => installM37(page, { ...m37Gets(ctx), ...gets(over) }, (c) => h?.(c) as Reply);

async function fits(page: Page, name: string) {
  for (const width of [390, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(1);
    if (process.env.BN_E2E_SHOTS) await page.screenshot({ path: `${process.env.BN_E2E_SHOTS}/${name}-${width}.png`, fullPage: true });
  }
}

test("a step is marked as done with what shows it; one that waits has no such button", async ({ page }) => {
  const log = await install(page, CTX_EDITOR, {}, (c) => (c.method === "POST" && c.path === "content-strategy/steps" ? { body: step(FILM, { state: "done", done: { at: "2026-12-27T09:00:00.000Z", by: "fx-editor", evidence: "x", result: 120 } }) } : undefined));
  await page.goto("/workspace/strategy");
  const steps = page.getByTestId("plan-steps");
  await expect(steps.getByTestId("plan-waits")).toHaveText(`Waits for “${FILM}”.`);
  await expect(steps.getByTestId("step-mark")).toHaveCount(1);
  await steps.getByRole("button", { name: `Mark as done: ${FILM}` }).click();
  await page.getByTestId("step-result").fill("120");
  await page.getByTestId("step-dialog-reason").fill("The film is in the library");
  await page.getByTestId("step-dialog-submit").click();
  await expect(page.getByTestId("step-mark-done")).toContainText("The step is done.");
  expect(posts(log.calls, "content-strategy/steps")[0].body).toMatchObject({ brand_id: "fx-brand-a", ref: `step:${FILM}`, done: true, evidence: "The film is in the library", result: 120 });
});

test("the ways to do a plan say what each one costs; one becomes the forecast or the rhythm of a new version", async ({ page }) => {
  const log = await install(page, CTX_EDITOR, {}, (c) => (c.method === "POST" && c.path === "content-strategy/forecasts" ? { body: scenarios } : c.method === "POST" && c.path === "content-strategy/days" ? { body: { ...days, kept: false } } : undefined));
  await page.goto("/workspace/strategy");
  const ways = page.getByTestId("plan-ways");
  await expect(ways.getByTestId("plan-measured")).toContainText("14 approved pieces in the last 28 days, 3.5 a week.");
  await expect(ways.getByTestId("plan-way")).toHaveCount(3);
  await expect(ways.locator('[data-way="later"]')).toContainText("All pieces, but 28 days later.");
  await expect(ways.getByTestId("plan-balance")).toContainText("30% of 10 pieces; the plan wants 60%. 4 without a page are not counted. That is far from the plan.");
  await expect(ways.getByTestId("plan-forecast")).toContainText("20 pieces until 31 Dec 2026: 11 came, 17 expected by now");
  await fits(page, "plan-records");
  await page.getByTestId("way-keep-as_measured").click();
  await page.getByTestId("reason-dialog-reason").fill("This is what we can do");
  await page.getByTestId("reason-dialog-submit").click();
  await expect(page.getByTestId("forecast-done")).toContainText("The forecast is kept.");
  expect(posts(log.calls, "content-strategy/forecasts")[0].body).toMatchObject({ strategy_id: version.strategy_id, way: "as_measured", reason: "This is what we can do" });
  await page.getByTestId("plan-day").locator("summary").click();
  await expect(page.getByTestId("plan-day")).toContainText("1 of 2 steps done");
  await expect(page.getByTestId("plan-day")).toContainText(`Waited for “${FILM}”. Two things in one week. Seen in the steps.`);
  await page.getByTestId("day-keep").click();
  await expect(page.getByTestId("days-done")).toContainText("Nothing changed since the last time.");
  await page.getByTestId("way-use-as_measured").click();
  await expect(page.getByLabel("Pieces per week on platform 1")).toHaveValue("2");
  await expect(page.getByTestId("strategy-branded")).toHaveValue("60");
  await page.getByTestId("step-title").first().fill("Film the second loaf"); // the step that waits for it goes along
  await expect(page.getByTestId("step-after").nth(1)).toContainText("Waits for: Film the second loaf");
});

test("a question between two priorities names what shows it and waits for another person", async ({ page }) => {
  const log = await install(page, CTX_EDITOR, { "content-strategy/questions": { open: [], ended: [question({ outcome: "both", reason: "There is room", decided_by: "fx-approver", decided_at: "2026-12-26T08:00:00.000Z" })], can_ask: true } },
    (c) => (c.method === "POST" && c.path === "content-strategy/questions" ? { body: { open: [question()], ended: [], can_ask: true } } : undefined));
  await page.goto("/workspace/strategy");
  await page.getByTestId("question-ask").click();
  await page.getByTestId("ask-first").selectOption(`step:${FILM}`);
  await page.getByTestId("ask-second").selectOption(`step:${RECIPE}`);
  await expect(page.getByTestId("ask-send")).toBeDisabled(); // a question without its reason is not sent
  await page.getByTestId("ask-question").fill("Only one of them fits into the week");
  await page.getByTestId("ask-evidence").fill("the calendar of the week");
  await page.getByTestId("ask-send").click();
  await expect(page.getByTestId("question-done")).toContainText("Another person decides it.");
  expect(posts(log.calls, "content-strategy/questions")[0].body).toMatchObject({ first: `step:${FILM}`, second: `step:${RECIPE}`, evidence: "the calendar of the week" });
  await expect(page.getByTestId("priorities")).toContainText(`By a decision it comes after “${FILM}”.`);
});

test("another person decides the question with a reason", async ({ page }) => {
  const other = await install(page, CTX_APPROVER, { "content-strategy/questions": { open: [question({ can: { decide: true, take_back: false }, waits_for: null })], ended: [], can_ask: true } },
    (c) => (c.method === "POST" && c.path === "content-strategy/questions/q-1/end" ? { body: { open: [], ended: [], can_ask: true } } : undefined));
  await page.goto("/workspace/strategy");
  await expect(page.getByTestId("question-withdrawn")).toHaveCount(0);
  await page.getByTestId("question-second").click();
  await page.getByTestId("reason-dialog-reason").fill("It is promised for a day");
  await page.getByTestId("reason-dialog-submit").click();
  await expect(page.getByTestId("question-done")).toContainText("It is decided.");
  expect(posts(other.calls, "content-strategy/questions/q-1/end")[0].body).toMatchObject({ outcome: "second", reason: "It is promised for a day" });
});
