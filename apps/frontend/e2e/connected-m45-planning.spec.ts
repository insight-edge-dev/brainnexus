/**
 * Mission 45: events, search words and seasons on the calendar page. Fixture backend: what the page says and sends; what counts
 * is decided and tested in the backend (tests/test_m45_planning.py).
 */
import { expect, test, type Page } from "@playwright/test";
import type { PlanningEntry, PlanningList } from "../src/contracts/generated";
import { usable } from "./fixtures/a11y";
import { baseFixtures } from "./fixtures/connected-backend";
import { CTX_APPROVER, CTX_EDITOR, CTX_VIEWER, err, installM37, m37Gets, posts, type Handler } from "./fixtures/m37-backend";
import { EMPTY_PLAN, planningErrors } from "../src/lib/planning";

const T = "2026-12-20T09:00:00.000Z";
const entry = (over: Partial<PlanningEntry> = {}): PlanningEntry => ({
  entry_id: "fx-p1", kind: "event", kind_label: "Event", title: "Harvest fair", language: "en", dates: [{ from: "2027-10-02", to: "2027-10-04" }, { from: "2028-10-01", to: "2028-10-03" }], lead_days: 21, all_year: null, from_day: null, to_day: null, intent: null, place: null,
  source: "Calendar of the town", remark: null, basis: "person", figures: null, state: "waiting", now: false, own: false, created_by: "fx-other", created_at: T, decided_by: null, decided_at: null, note: null, ...over,
});
const ITEMS = [
  entry(),
  entry({ entry_id: "fx-p2", kind: "word", kind_label: "Search word", title: "sourdough starter", intent: "learn", place: "title", dates: [], lead_days: null, state: "approved", now: true, decided_by: "fx-second", decided_at: T, note: "seen myself", source: "Search box of the shop" }),
  entry({ entry_id: "fx-p3", kind: "season", kind_label: "All year or season", title: "stollen", dates: [], lead_days: null, all_year: false, from_day: "11-15", to_day: "01-06", basis: "figures", created_by: "system:figures", source: "Figures of the platform: 3 videos, 12 months", figures: { months: [{ month: "2025-11", views: 4 }, { month: "2025-12", views: 9.5 }], videos: 3, asked_by: "fx-editor" } }),
  entry({ entry_id: "fx-p4", title: "Old fair", state: "withdrawn" }),
];
const answer = (items: PlanningEntry[], over: Partial<PlanningList> = {}): PlanningList => ({ tenant_id: "fx-client-a", brand_id: "fx-brand-1", items, can_write: true, can_approve: false, ...over });

async function open(page: Page, list: PlanningList | null, ctx: Parameters<typeof m37Gets>[0] = CTX_EDITOR, handler?: Handler) {
  const log = await installM37(page, { ...m37Gets(ctx), brands: baseFixtures().brands, "publishing/jobs": { items: [] }, "publishing/format-settings": { start: "2027-02-10", end: "2027-02-10", items: [] } }, (c, req) => {
    const own = handler?.(c, req);
    if (own) return own;
    if (c.method === "GET" && c.path === "planning") return list ? { body: list } : err(403, "FORBIDDEN", "only the team of the platform plans here");
    if (c.method === "GET" && c.path.startsWith("calendar/")) return { body: { items: [], counts: {}, next_cursor: null, synthetic: true } };
    return undefined;
  });
  await page.goto("/calendar?day=2027-02-10");
  await expect(page.getByTestId("calendar-filters")).toBeVisible();
  return log;
}

test("an event of two years is stored with its source, and the page says that a second person has to approve", async ({ page }) => {
  const log = await open(page, answer([]), CTX_EDITOR, (c) => (c.method === "POST" && c.path === "planning/entries" ? { status: 201, body: entry() } : undefined));
  await expect(page.getByTestId("planning-empty")).toContainText("not known");
  await page.getByTestId("planning-new").click();
  await expect(page.getByTestId("planning-submit")).toBeDisabled();
  await page.getByTestId("planning-title").fill("Harvest fair");
  await page.getByTestId("planning-source").fill("Calendar of the town");
  await page.getByLabel("First day", { exact: true }).fill("2027-10-02");
  await page.getByLabel("Last day", { exact: true }).fill("2027-10-04");
  await page.getByTestId("planning-more").click();
  await expect(page.getByTestId("planning-errors")).toContainText("Every date needs");
  await page.getByLabel("Date 2, first day").fill("2028-10-01");
  await page.getByLabel("Date 2, last day").fill("2028-10-03");
  await page.getByTestId("planning-submit").click();
  await expect(page.getByTestId("planning")).toContainText("Another person approves it before anything uses it.");
  const sent = posts(log.calls, "planning/entries")[0].body as Record<string, unknown>;
  expect(sent).toMatchObject({ brand_id: "fx-brand-1", kind: "event", title: "Harvest fair", source: "Calendar of the town", lead_days: 21, dates: [{ from: "2027-10-02", to: "2027-10-04" }, { from: "2028-10-01", to: "2028-10-03" }] });
  expect("season" in sent).toBe(false);
});

test("a season over the new year, and one worked out from figures; too few figures are said", async ({ page }) => {
  const log = await open(page, answer([]), CTX_EDITOR, (c) =>
    c.method !== "POST" ? undefined : c.path === "planning/entries" ? { status: 201, body: ITEMS[2] } : err(409, "FIGURES_DO_NOT_CARRY", "There are figures for 4 months in a row; at least 12 are needed."));
  await page.getByTestId("planning-new").click();
  await page.getByTestId("planning-kind").selectOption("season");
  await page.getByTestId("planning-title").fill("stollen");
  await page.getByTestId("planning-figures").click();
  await expect(page.getByTestId("planning")).toContainText("at least 12 are needed");
  await page.getByTestId("planning-season").selectOption("season");
  await page.getByTestId("planning-from-day").fill("31");
  await page.getByTestId("planning-from-month").selectOption("11");
  await page.getByTestId("planning-source").fill("Orders of the last years");
  await expect(page.getByTestId("planning-errors")).toContainText("a day that exists");
  await page.getByTestId("planning-from-day").fill("15");
  await page.getByTestId("planning-to-day").fill("6");
  await page.getByTestId("planning-to-month").selectOption("1");
  await page.getByTestId("planning-submit").click();
  await expect.poll(() => posts(log.calls, "planning/entries").length).toBe(1);
  expect(posts(log.calls, "planning/entries")[0].body).toMatchObject({ kind: "season", title: "stollen", season: { all_year: false, from_day: "11-15", to_day: "01-06" } });
  expect(posts(log.calls, "planning/seasons/from-figures")[0].body).toMatchObject({ title: "stollen", language: "en" });
});

test("another person approves with a note; the own entry cannot be approved", async ({ page }) => {
  const mine = entry({ entry_id: "fx-p5", title: "My own fair", own: true });
  const log = await open(page, answer([...ITEMS, mine], { can_write: false, can_approve: true }), CTX_APPROVER, (c) => (c.method === "POST" ? { body: { ...ITEMS[0], state: "approved" } } : undefined));
  const rows = page.getByTestId("planning-row");
  await expect(rows).toHaveCount(4); // the withdrawn one only on request
  await expect(page.getByTestId("planning-new")).toBeDisabled();
  await expect(rows.filter({ hasText: "stollen" })).toContainText("Seasonal, 15 November to 6 January");
  await expect(rows.filter({ hasText: "stollen" })).toContainText("worked out for fx-editor");
  await rows.filter({ hasText: "stollen" }).getByText("The figures", { exact: true }).click();
  await expect(rows.filter({ hasText: "stollen" })).toContainText("December 2025: 9.5");
  await expect(rows.filter({ hasText: "sourdough starter" })).toContainText("counts today");
  await expect(rows.filter({ hasText: "sourdough starter" })).toContainText("People search for this to learn something; meant for the title");
  await expect(rows.filter({ hasText: "My own fair" }).getByTestId("planning-approve")).toBeDisabled();
  await expect(rows.filter({ hasText: "My own fair" })).toContainText("another person decides");
  await rows.filter({ hasText: "Harvest fair" }).getByTestId("planning-approve").click();
  await expect(page.getByTestId("planning-dialog")).toContainText("Calendar of the town");
  await page.getByTestId("planning-dialog").locator("textarea").fill("checked in the calendar");
  await page.getByTestId("planning-dialog").getByRole("button", { name: "Approve" }).click();
  await expect.poll(() => posts(log.calls, "planning/entries/fx-p1/decision").length).toBe(1);
  expect(posts(log.calls, "planning/entries/fx-p1/decision")[0].body).toMatchObject({ brand_id: "fx-brand-1", decision: "approved", note: "checked in the calendar" });
  await page.getByTestId("planning-all").click();
  await expect(rows).toHaveCount(5);
});

test("a client does not see the planning of the team, and the part fits a phone", async ({ page }) => {
  await open(page, null, CTX_VIEWER);
  await expect(page.getByTestId("calendar-publications")).toBeVisible();
  await expect(page.getByTestId("planning")).toHaveCount(0);
  await page.unrouteAll({ behavior: "ignoreErrors" });
  await page.setViewportSize({ width: 390, height: 844 });
  await open(page, answer(ITEMS));
  await expect(page.getByTestId("planning-row")).toHaveCount(3);
  await expect(page.getByTestId("planning-new")).toBeHidden(); // on a phone this part is one line until somebody opens it
  await page.getByTestId("fold-seasons").locator("> summary").click();
  await page.getByTestId("planning-new").click();
  await usable(page, "/calendar");
});

test("the form names what is missing", () => {
  expect(planningErrors(EMPTY_PLAN).length).toBe(3);
  const ok = { ...EMPTY_PLAN, title: "Fair", source: "town calendar", dates: [{ from: "2027-01-02", to: "2027-01-02" }] };
  expect(planningErrors(ok)).toEqual([]);
  expect(planningErrors({ ...ok, dates: [{ from: "2027-01-02", to: "2027-01-01" }] })).toHaveLength(1);
  expect(planningErrors({ ...ok, lead_days: "x" })).toHaveLength(1);
});

test("somebody of one property reads the entries: they count for the whole brand", async ({ page }) => {
  await open(page, answer(ITEMS, { can_approve: true }), { ...CTX_EDITOR, limited_to_property: "fx-prop-a" } as typeof CTX_EDITOR);
  await expect(page.getByTestId("planning-limit")).toContainText("This belongs to the whole brand.");
  await expect(page.getByTestId("planning-new")).toBeDisabled();
  await expect(page.getByTestId("planning-approve").first()).toBeDisabled();
  await expect(page.getByTestId("planning-withdraw")).toHaveCount(0);
});
