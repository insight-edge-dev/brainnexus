/**
 * Mission 45: a video beside comparable ones, over the same days after its publication. Fixture backend: these tests show what the
 * page says and sends; measuring, ranking and the test for chance are tested in the backend.
 */
import { expect, test, type Page } from "@playwright/test";
import { CTX_EDITOR, CTX_VIEWER, installM37, posts, type Call } from "./fixtures/m37-backend";
import { m39Gets } from "./fixtures/m39-backend";

const T = "2026-12-20T09:00:00.000Z";
const PATH = "youtube/accounts/fx-acc-yt/analytics/pieces";
const SHOTS = process.env.BN_E2E_SHOTS;
const METRICS = ["views", "estimated_minutes_watched", "average_view_duration_seconds", "subscribers_gained", "subscribers_lost", "likes", "comments", "shares"];

function piece(n: number, views: number | null, over: Record<string, unknown> = {}, place: number | null = n) {
  const metrics = { ...Object.fromEntries(METRICS.map((m) => [m, null])), views };
  return {
    job_id: `fx-job-${n}`, approval_id: null, video_id: `fxvideo000${n}`, title: `Fixture video ${n}`, format: "short_video", language: "en", seconds: 30, synthetic: true, published_at: `2026-12-0${n}T09:00:00.000Z`,
    period_start: `2026-12-0${n}`, period_end: `2026-12-1${n}`, state: "measured", state_text: "The figures of these days are stored.", metrics, fetched_at: T, age: "current",
    context: METRICS.filter((m) => m !== "subscribers_lost").map((metric) => (metric === "views" ? { metric, value: views, of: 5, median: place === null ? null : 700, place, missing: 0 } : { metric, value: null, of: 0, median: null, place: null, missing: 5 })),
    ...over,
  };
}
const EMPTY = { state: "not_fetched", state_text: "The days are over. Nobody has fetched the figures yet.", context: [], fetched_at: null, age: null };
const DIFFERENCE = {
  key: "k", format: "short_video", trait: "time", trait_label: "Time of publication", metric: "views", group: "published in the evening", others: "published in the morning", median_group: 1200, median_others: 700, pieces_group: 8, pieces_others: 9, jobs: [],
  question: "Does it matter that a video is published in the evening, or did these videos differ in something else from the ones that are published in the morning?",
};
const VIEW = { account_id: "fx-acc-yt", days: 7, enough: 5, timezone: "Asia/Kolkata", timezone_set: true, synthetic: true, waiting: 1, fetched: null, pieces: [piece(1, 1200), piece(2, 700), piece(3, null, {}, null), piece(4, null, EMPTY)], differences: [DIFFERENCE] };

async function open(page: Page, view: unknown, ctx: unknown = CTX_EDITOR, handler?: (c: Call) => { body: unknown; status?: number } | undefined) {
  const log = await installM37(page, { ...m39Gets(ctx), [PATH]: view }, handler);
  await page.goto("/workspace?tab=analytics");
  await expect(page.getByTestId("piece-performance")).toBeVisible();
  return log;
}
const rows = (page: Page) => page.getByTestId("piece-perf-table-row");

test("places, absent figures and missing figures are told apart", async ({ page }) => {
  await open(page, VIEW);
  await expect(rows(page)).toHaveCount(4);
  await expect(rows(page).nth(0)).toContainText("1 of 5, middle value 700");
  await expect(rows(page).nth(0)).toContainText("test data");
  await expect(rows(page).nth(2)).toContainText("not reported");
  await expect(rows(page).nth(3)).toContainText("Nobody has fetched the figures yet.");
  await expect(page.getByTestId("piece-perf-waiting")).toHaveText("1 video has no figures yet although the days are over.");
  await page.getByTestId("piece-perf-metric").selectOption("likes");
  await expect(rows(page).nth(0)).toContainText("not reported");
  await expect(rows(page).nth(0)).not.toContainText(/\b0\b/); // absent is not zero
});

test("a figure says what it counts, or that nobody has approved a meaning yet", async ({ page }) => {
  const views = { label: "Views", unit: "count", counts: "how often somebody started the video", window: "days of the platform", source_url: "https://support.google.com/youtube/answer/1" };
  await open(page, { ...VIEW, definitions: { views } });
  const meaning = page.getByTestId("piece-perf-meaning");
  await expect(meaning).toContainText("Views (count): how often somebody started the video. Days: days of the platform.");
  await expect(meaning.getByRole("link")).toHaveAttribute("href", views.source_url);
  await page.getByTestId("piece-perf-metric").selectOption("likes");
  await expect(meaning).toContainText("Nobody has recorded and approved yet what “Likes” counts.");
});

test("too few videos: no place, and it says how many are missing", async ({ page }) => {
  const x = piece(1, 40);
  await open(page, { ...VIEW, waiting: 0, differences: [], pieces: [{ ...x, context: [{ metric: "views", value: 40, of: 1, median: null, place: null, missing: 4 }] }] });
  await expect(page.getByTestId("piece-perf-place")).toHaveText("No comparison yet: 4 more measured videos are needed");
  await expect(page.getByTestId("piece-perf-no-difference")).toContainText("at least 5 measured videos");
  await expect(page.getByTestId("piece-perf-fetch")).toBeDisabled();
});

test("a difference is a question with its numbers, and nothing here changes anything", async ({ page }) => {
  await open(page, VIEW);
  const d = page.getByTestId("piece-perf-difference");
  await expect(d).toContainText("Middle value 1,200 for 8 videos published in the evening; 700 for 9 videos published in the morning.");
  await expect(d).toContainText("Does it matter that");
  await expect(d.getByRole("button")).toHaveCount(0);
  await expect(page.getByTestId("piece-performance")).toContainText("A difference is seen, not explained");
  await expect(page.getByTestId("piece-performance").getByRole("link", { name: "Learning Center" })).toHaveAttribute("href", "/learning");
  for (const width of [1920, 1366, 768, 390]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.getByTestId("piece-performance").evaluate((e) => e.scrollWidth - e.clientWidth), `at ${width}`).toBeLessThanOrEqual(1);
    if (SHOTS) await page.getByTestId("piece-performance").screenshot({ path: `${SHOTS}/piece-performance-${width}.png` });
  }
});

test("missing figures are fetched for the chosen days; a refusal is not a success", async ({ page }) => {
  let fail = true;
  const log = await open(page, VIEW, CTX_EDITOR, (c) => (c.method === "POST" && c.path === PATH ? (fail ? { status: 502, body: { error_code: "ANALYTICS_REFUSED", message: "analytics query refused (HTTP 403)", retryable: false } } : { body: { ...VIEW, waiting: 0, fetched: 1 } }) : undefined));
  await page.getByTestId("piece-perf-days").selectOption("28");
  await page.getByTestId("piece-perf-fetch").click();
  await expect(page.getByTestId("piece-performance")).toContainText("refused");
  await expect(page.getByTestId("piece-perf-action-done")).toHaveCount(0);
  fail = false;
  await page.getByTestId("piece-perf-fetch").click();
  await expect(page.getByTestId("piece-perf-action-done")).toHaveText("Figures of 1 video fetched (test data).");
  expect(posts(log.calls, PATH).map((c) => c.body)).toEqual([{ days: 28 }, { days: 28 }]);
});

test("a client reads the figures and is told why they cannot fetch", async ({ page }) => {
  await open(page, VIEW, CTX_VIEWER);
  await expect(page.getByTestId("piece-perf-fetch")).toBeDisabled();
  await expect(page.getByTestId("piece-perf-role-note")).toContainText("You have: Read-only.");
});
