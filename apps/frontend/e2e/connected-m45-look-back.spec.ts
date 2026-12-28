/**
 * Mission 45 (TR13-06): the look back 7 and 30 days after a publication. Fixture backend: these tests show what the page says and
 * sends; what may be written is decided and tested in the backend.
 */
import { expect, test, type Page } from "@playwright/test";
import { usable } from "./fixtures/a11y";
import { baseFixtures } from "./fixtures/connected-backend";
import { CTX_ADMIN, CTX_EDITOR, CTX_VIEWER, installM37, m37Gets, posts, type Call } from "./fixtures/m37-backend";
import { m41Gets, portalMe } from "./fixtures/m41-backend";

const T = "2026-12-10T09:00:00.000Z";
const JOB = "11111111-2222-4333-8444-555555555555";
const NOTHING = { views: null, likes: null };
const figures = (views: number | null, before: number | null, pieces: number) => ({
  published_at: T, period_start: "2026-12-10", period_end: "2026-12-16", state: "measured", metrics: { ...NOTHING, views }, baseline: { pieces, metrics: { ...NOTHING, views: before } }, results: [],
});
const base = {
  ...figures(140, 100, 1), job_id: JOB, account_id: "yt-1", platform: "youtube", video_id: "vid00000001", format: "short_video", title: "Three budgeting rules (fixture)", synthetic: true, days: 7, due_on: "2026-12-17",
  step: "to_write", state_text: "The figures of these days are stored.", limits: ["This was a practice publication. Nobody outside saw it, so no figure says anything about real people.", "The figures show what happened, not why."],
  version: 0, review: null, earlier: [],
};
const later = { ...base, ...figures(null, null, 0), days: 30, due_on: "2027-01-09", period_end: "2027-01-08", state: "running", step: "not_yet", state_text: "These days are not over yet." };
const ROOM = { hours: 72, places: 2, running: 0, waiting: 0, came_in: 6, finished: 6, failed: 0, late: 0, hours_per_piece: 0.5, state: "room" };
const VIEW = {
  capacity: ROOM,
  brand_id: "fx-brand-1", days: [7, 30], items: [later, base], practice: true, waiting: 1, may_write: true, why_not: null, people: [{ actor_id: "fx-asha", name: "Asha" }],
  next_steps: [{ key: "go_on", label: "Go on as planned" }, { key: "compare", label: "Plan a comparison" }, { key: "more", label: "Make more pieces like this" }],
};
const REVIEW = {
  version: 1, figures: figures(140, 100, 1), limits: base.limits, finding: "It was watched longer than the one before it.", next_step: "compare", next_label: "Plan a comparison", next_text: "Compare two openings.",
  person: "fx-asha", person_name: "Asha", do_by: "2026-12-30", written_by: "fx-editor", written_by_name: "Editor", written_at: T,
};

async function open(page: Page, ctx: Parameters<typeof m37Gets>[0], view: unknown, handler?: (c: Call) => { body: unknown; status?: number } | undefined) {
  const log = await installM37(page, { ...m37Gets(ctx), brands: baseFixtures().brands, "analytics/runs": { items: [], next_cursor: null, synthetic: true }, "analytics/proposals": { items: [], next_cursor: null, synthetic: true }, "analytics/look-back": view }, handler);
  await page.goto("/analytics");
  return log;
}

test("without a publication the page says so and shows no figure", async ({ page }) => {
  await open(page, CTX_EDITOR, { ...VIEW, items: [], waiting: 0, practice: false });
  await expect(page.getByTestId("look-back-empty")).toContainText("No publication of this brand is confirmed yet");
  await expect(page.getByTestId("look-back-item")).toHaveCount(0);
});

test("the figures stand beside the starting figures with their limits, and a person writes what follows", async ({ page }) => {
  let view: unknown = VIEW;
  const log = await open(page, CTX_EDITOR, VIEW, (c) => {
    if (c.path !== "analytics/look-back") return undefined;
    if (c.method === "GET") return { body: view };
    view = { ...VIEW, waiting: 0, items: [later, { ...base, step: "written", version: 1, review: REVIEW }] };
    return { status: 201, body: view };
  });
  const items = page.getByTestId("look-back-item");
  await expect(items).toHaveCount(2);
  await expect(items.nth(0)).toContainText("due on 2027-01-09");
  const due = items.nth(1);
  await expect(due.getByRole("row", { name: /Views/ })).toContainText("140");
  await expect(due.getByRole("row", { name: /Views/ })).toContainText("100");
  await expect(due).toContainText("practice, not real");
  await expect(due.getByTestId("look-back-limits")).toContainText("not why");
  await due.getByTestId("look-back-open").click();
  await expect(due.getByTestId("look-back-save")).toBeDisabled();
  await due.getByLabel("What was found").fill("It was watched longer than the one before it.");
  await due.getByLabel("What comes next").selectOption("compare");
  await due.getByLabel("In your own words").fill("Compare two openings.");
  await due.getByLabel("Who does it").selectOption("fx-asha");
  await due.getByLabel("Until when").fill("2026-12-30");
  await due.getByTestId("look-back-save").click();
  await expect(due.getByTestId("look-back-review")).toContainText("Plan a comparison. Compare two openings. (Asha, until 2026-12-30)");
  expect(posts(log.calls, "analytics/look-back")[0].body).toMatchObject({ brand_id: "fx-brand-1", job_id: JOB, days: 7, expected_version: 0, next_step: "compare", person: "fx-asha", do_by: "2026-12-30" });
});

test("more pieces can be planned only while the measured work leaves room", async ({ page }) => {
  await open(page, CTX_EDITOR, { ...VIEW, capacity: { ...ROOM, waiting: 3, late: 1, state: "full" } });
  await expect(page.getByTestId("look-back-capacity")).toContainText("Room for more pieces: no.");
  await expect(page.getByTestId("look-back-capacity")).toContainText("3 wait, 1 were begun late");
  await page.getByTestId("look-back-open").click();
  await expect(page.getByRole("option", { name: "Make more pieces like this" })).toBeDisabled();
  await page.unrouteAll({ behavior: "ignoreErrors" });
  await open(page, CTX_EDITOR, { ...VIEW, capacity: { ...ROOM, finished: 0, came_in: 0, hours_per_piece: null, state: "not_measured" } });
  await expect(page.getByTestId("look-back-capacity")).toContainText("not known");
  await page.unrouteAll({ behavior: "ignoreErrors" });
  const step = { ...REVIEW, next_step: "more", next_label: "Make more pieces like this", figures: { ...REVIEW.figures, capacity: ROOM } };
  await open(page, CTX_EDITOR, { ...VIEW, items: [{ ...base, step: "written", version: 1, review: step }] });
  await expect(page.getByTestId("look-back-review")).toContainText("Room for more pieces: yes. In the last 72 hours 6 came in and 6 were made");
  await page.getByTestId("look-back-open").click();
  await expect(page.getByRole("option", { name: "Make more pieces like this" })).toBeEnabled();
});

test("in the portal of a client its team sees it below the results and may write; an account that only reads does not", async ({ page }) => {
  const portal = (kind: "editor" | "viewer") =>
    installM37(page, m41Gets(kind, { brands: baseFixtures().brands, "analytics/look-back": VIEW }));
  await portal("editor");
  await page.goto("/analytics");
  await expect(page.getByTestId("client-performance")).toBeVisible();
  await expect(page.getByTestId("look-back-item")).toHaveCount(2);
  await expect(page.getByTestId("look-back-open")).toBeVisible();
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth), `at ${width}`).toBeLessThanOrEqual(1);
  }
  await page.unrouteAll({ behavior: "ignoreErrors" });
  const log = await portal("viewer");
  await page.goto("/analytics");
  await expect(page.locator("main h1")).toBeVisible();
  await expect(page.getByTestId("look-back")).toHaveCount(0);
  expect(log.calls.filter((c) => c.path === "analytics/look-back")).toEqual([]);
});

test("somebody limited to one property reads the look back of every piece and writes only about its own", async ({ page }) => {
  const why = "This piece does not belong to your property (fixture).";
  const other = { ...base, job_id: JOB.replace("1111", "2222"), title: "A piece of another page (fixture)", not_yours: why };
  await installM37(page, m41Gets("editor", { "portal/me": { ...portalMe("editor"), property_id: "fx-prop-a" }, brands: baseFixtures().brands, "analytics/look-back": { ...VIEW, items: [base, other] } }));
  await page.goto("/analytics");
  const items = page.getByTestId("look-back-item");
  await expect(items).toHaveCount(2);
  await expect(items.nth(0).getByTestId("look-back-open")).toBeVisible();
  await expect(items.nth(0).getByTestId("look-back-not-yours")).toHaveCount(0);
  await expect(items.nth(1)).toContainText("140"); // the figures are read
  await expect(items.nth(1).getByTestId("look-back-not-yours")).toHaveText(why);
  await expect(items.nth(1).getByTestId("look-back-open")).toHaveCount(0);
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth), `at ${width}`).toBeLessThanOrEqual(1);
  }
});

test("a Super Admin who reads a client sees it for that client, with the reason and without a button that writes", async ({ page }) => {
  const why = "Only the client's own team writes it (fixture).";
  const view = { ...VIEW, may_write: false, why_not: why, people: [], items: [base, { ...later, step: "figures_missing", state: "measured" }] };
  const log = await installM37(page, { ...m37Gets(CTX_ADMIN), "portal/me": portalMe("admin"), brands: baseFixtures().brands, "analytics/runs": { items: [], next_cursor: null, synthetic: true }, "analytics/proposals": { items: [], next_cursor: null, synthetic: true }, "analytics/look-back": view });
  await page.goto("/analytics?tenant=fx-client-a&brand=fx-brand-1");
  await expect(page.getByTestId("look-back-item")).toHaveCount(2);
  await expect(page.getByTestId("look-back-role")).toHaveText(why);
  for (const id of ["look-back-open", "look-back-fetch"]) await expect(page.getByTestId(id), id).toHaveCount(0);
  const calls = log.calls.filter((c) => c.path === "analytics/look-back");
  expect(calls.length).toBeGreaterThan(0);
  for (const c of calls) expect([c.method, new URLSearchParams(c.search).get("tenant_id"), new URLSearchParams(c.search).get("brand_id")]).toEqual(["GET", "fx-client-a", "fx-brand-1"]);
});

test("a client account does not see it, and the page fits a phone", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await open(page, CTX_EDITOR, VIEW);
  await expect(page.getByTestId("look-back-item")).toHaveCount(2);
  await usable(page, "look back");
  await page.unrouteAll({ behavior: "ignoreErrors" });
  await open(page, CTX_VIEWER, VIEW);
  await expect(page.locator("main h1")).toBeVisible();
  await expect(page.getByTestId("look-back")).toHaveCount(0);
});
