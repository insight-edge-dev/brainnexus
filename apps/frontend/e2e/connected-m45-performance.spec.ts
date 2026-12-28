/**
 * Mission 45: a video beside comparable ones, over the same days after its publication. Fixture backend: these tests show what the
 * page says and sends; measuring, ranking and the test for chance are tested in the backend.
 */
import { expect, test, type Page } from "@playwright/test";
import { usable } from "./fixtures/a11y";
import { CTX_EDITOR, CTX_VIEWER, installM37, posts, type Call } from "./fixtures/m37-backend";
import { m39Gets } from "./fixtures/m39-backend";
import { lastWeeks, weekOf } from "../src/components/m45/WeeklyCourse";

const T = "2026-12-20T09:00:00.000Z";
const PATH = "youtube/accounts/fx-acc-yt/analytics/pieces";
const SHOTS = process.env.BN_E2E_SHOTS;
const METRICS = ["views", "estimated_minutes_watched", "average_view_duration_seconds", "subscribers_gained", "subscribers_lost", "likes", "comments", "shares"];

function piece(n: number, views: number | null, over: Record<string, unknown> = {}, place: number | null = n) {
  const metrics = { ...Object.fromEntries(METRICS.map((m) => [m, null])), views };
  return {
    job_id: `fx-job-${n}`, approval_id: null, video_id: `fxvideo000${n}`, title: `Fixture video ${n}`, format: "short_video", language: "en", seconds: 30, synthetic: true, published_at: `2026-12-0${n}T09:00:00.000Z`,
    period_start: `2026-12-0${n}`, period_end: `2026-12-1${n}`, state: "measured", state_text: "The figures of these days are stored.", metrics, fetched_at: T, age: "current", weak: null,
    context: METRICS.filter((m) => m !== "subscribers_lost").map((metric) => (metric === "views" ? { metric, value: views, of: 5, median: place === null ? null : 700, place, missing: 0 } : { metric, value: null, of: 0, median: null, place: null, missing: 5 })),
    ...over,
  };
}
const EMPTY = { state: "not_fetched", state_text: "The days are over. Nobody has fetched the figures yet.", context: [], fetched_at: null, age: null };
const DIFFERENCE = {
  key: "k", format: "short_video", trait: "time", trait_label: "Time of publication", metric: "views", group: "published in the evening", others: "published in the morning", median_group: 1200, median_others: 700, pieces_group: 8, pieces_others: 9, jobs: [], confidence: "weak", confidence_text: "It is one of 4 looks at these videos, so chance may have made it. More videos will show.",
  question: "Does it matter that a video is published in the evening, or did these videos differ in something else from the ones that are published in the morning?",
};
const VIEW = { account_id: "fx-acc-yt", days: 7, enough: 5, timezone: "Asia/Kolkata", timezone_set: true, synthetic: true, waiting: 1, fetched: null, next_person: { actor_id: "fx-editor", name: "Fixture Editor", text: "plans a comparison, or leaves it." }, pieces: [piece(1, 1200), piece(2, 700), piece(3, null, {}, null), piece(4, null, EMPTY)], differences: [DIFFERENCE] };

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

const WEAK = {
  metric: "views", value: 300, median: 700, of: 5, part: "title", part_label: "Title", version: 2, version_sha256: "a".repeat(64), words: "Fixture video 2", file_sha256: null, status: "PROPOSED", applied: false,
  text: "It was seen 300 times; the middle value of 5 comparable videos is 700. This figure speaks about the title of version 2. Why it is low is not known: videos differ in more than one thing.",
  test: { account_id: "fx-acc-yt", brand_id: "fx-brand-a", format: "short_video", variable: "title", metric: "views", window_days: 7, pieces_per_version: 10, version_a: "The title is made as before", question: "Does another way of making the title change this figure in the first 7 days?" },
  test_text: "One test: only the title differs. 10 videos as before and 10 with the other way, each counted for 7 days; then it ends. Everything else stays as it is.",
};

test("a weak figure names the part of its version and one test, which a person completes", async ({ page }) => {
  const log = await open(page, { ...VIEW, pieces: [piece(1, 1200), piece(2, 300, { weak: WEAK })] }, CTX_EDITOR, (c) => (c.method === "POST" && c.path === "learning/experiments" ? { status: 201, body: {} } : undefined));
  const box = page.getByTestId("weak-part");
  await expect(box).toHaveCount(1);
  await expect(box.getByTestId("weak-part-version")).toHaveText("Title, version 2: “Fixture video 2”");
  await expect(box).toContainText("Why it is low is not known");
  await box.getByTestId("weak-part-open").click();
  await expect(box.getByTestId("weak-part-plan")).toBeDisabled();
  await box.getByTestId("weak-part-other").fill("It asks a question");
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(1);
    if (SHOTS) await box.screenshot({ path: `${SHOTS}/weak-part-${width}.png` });
  }
  await usable(page, "weak part");
  await box.getByTestId("weak-part-plan").click();
  await expect(box).toContainText("It starts when another person has approved it.");
  await expect(box.getByTestId("weak-part-open")).toHaveCount(0); // one test, not a second one
  expect(posts(log.calls, "learning/experiments").map((c) => c.body)).toEqual([{ ...WEAK.test, version_b: "It asks a question" }]);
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

const VIEWING = {
  account_id: "fx-acc-yt", job_id: "fx-job-1", title: "Fixture video 1", format: "short_video", synthetic: true, days: 7, period_start: "2026-12-01", period_end: "2026-12-07", over: true, state_text: null,
  traffic: {
    state: "reported", fetched_at: T, compared_with: 6, missing: 0,
    question: { source: "YT_SEARCH", more: true, text: "This video got a larger part of its views from “YouTube search” than every one of the 6 comparable videos. Did its subject, title or cover differ, or its day? A planned comparison of one of them can show it." },
    sources: [{ source: "SHORTS", label: "Swiping in Shorts", views: 700, engaged_views: null, minutes: 210, share: 0.58, middle_share: 0.9 }, { source: "YT_SEARCH", label: "YouTube search", views: 500, engaged_views: null, minutes: 190, share: 0.42, middle_share: 0.1 }],
  },
  retention: { state: "reported", fetched_at: T, points: [1.12, 0.9, 0.74, 0.61, 0.5, 0.44, 0.4, 0.37, 0.35, 0.33].map((watching, i) => ({ at: (i + 1) / 10, watching, beside_others: null })) },
};
const VIEWING_PATH = "youtube/accounts/fx-acc-yt/analytics/viewing";

test("where viewers came from: a comparison asks, and an absent answer is not 0", async ({ page }) => {
  let empty = false;
  const none = { ...VIEWING, traffic: { state: "not_fetched", fetched_at: null, sources: [], compared_with: 0, missing: 5, question: null }, retention: { state: "not_reported", fetched_at: T, points: [] } };
  const log = await open(page, VIEW, CTX_EDITOR, (c) => (c.path === VIEWING_PATH ? { body: empty ? none : VIEWING } : undefined));
  const box = page.getByTestId("video-viewing");
  await box.locator("summary").click();
  await expect(box.getByTestId("viewing-video").locator("option")).toHaveCount(4);
  await expect(box.getByTestId("viewing-traffic-row").nth(0)).toContainText("Swiping in Shorts");
  await expect(box.getByTestId("viewing-traffic-row").nth(0)).toContainText("not reported"); // engaged views were not in the answer
  await expect(box.getByTestId("viewing-compared")).toContainText("Beside the middle value of 6 videos of the same format.");
  await expect(box.getByTestId("viewing-question")).toContainText("Did its subject, title or cover differ");
  await expect(box.getByTestId("viewing-question").getByRole("link")).toHaveAttribute("href", "/learning");
  await expect(box.getByTestId("viewing-end")).toContainText("At the end: 33 % of the views");
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth), `viewers at ${width}`).toBeLessThanOrEqual(1);
    if (SHOTS) await box.screenshot({ path: `${SHOTS}/video-viewing-${width}.png` });
  }
  await usable(page, "where viewers came from");
  empty = true;
  await box.getByTestId("viewing-video").selectOption("fx-job-2");
  await expect(box.getByTestId("viewing-traffic-none")).toHaveText("Nobody has fetched this yet.");
  await expect(box.getByTestId("viewing-retention-none")).toContainText("That is unknown, not 0.");
  await box.getByTestId("viewing-fetch").click();
  await expect(box.getByTestId("viewing-action-done")).toContainText("gave no figures"); // asked, but nothing came: no success is claimed
  expect(posts(log.calls, VIEWING_PATH)[0].body).toEqual({ job_id: "fx-job-2", days: 7 });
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
  await expect(d.getByTestId("piece-perf-confidence")).toContainText("Not sure. It is one of 4 looks");
  await expect(page.getByTestId("piece-perf-next")).toHaveText("Next: Fixture Editor plans a comparison, or leaves it.");
  await expect(d.getByRole("button")).toHaveCount(0);
  await expect(page.getByTestId("piece-performance")).toContainText("A difference is seen, not explained");
  await expect(page.getByTestId("piece-performance").getByRole("link", { name: "Learning Center" })).toHaveAttribute("href", "/learning");
  for (const width of [1920, 1366, 768, 390]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.getByTestId("piece-performance").evaluate((e) => e.scrollWidth - e.clientWidth), `at ${width}`).toBeLessThanOrEqual(1);
    if (SHOTS) await page.getByTestId("piece-performance").screenshot({ path: `${SHOTS}/piece-performance-${width}.png` });
  }
  await usable(page, "performance of pieces");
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

const ANALYTICS = { "analytics/runs": { items: [], next_cursor: null, synthetic: true }, "analytics/proposals": { items: [], next_cursor: null, synthetic: true } };
const channelOf = (id: string, title: string, status = "connected") => ({
  access_expires_at: null, account_id: id, brand_id: "fx-brand-1", channel_title: title, connected_at: T, connected_by: "fx", connection_id: id, granted_scopes: [], last_health_code: null, last_refresh_at: null, live_enabled: false,
  mode: "sandbox", revoked_at: null, revoked_reason: null, scopes_sufficient: true, status, synthetic: true, updated_at: T, youtube_channel_id: `UC${id}`,
});
const compared = (id: string, current: boolean) => ({
  account_id: id, current, previous: current, synthetic: true, current_figures: current ? { state: "current", fetched_at: T } : null, previous_figures: current ? { state: "current", fetched_at: T } : null,
  metrics: [{ metric: "views", current: current ? 1200 : null, previous: current ? 1000 : null, delta: current ? 200 : null, delta_pct: current ? 20 : null }, { metric: "likes", current: null, previous: null, delta: null, delta_pct: null }],
});

test("analytics starts with what the channels report; the forms stand behind the results", async ({ page }) => {
  let stored = false;
  const log = await installM37(page, { ...m39Gets(CTX_EDITOR), ...ANALYTICS, brands: { items: [{ brand_id: "fx-brand-1", name: "Fixture brand", synthetic: true }], synthetic: true }, "youtube/connections": { items: [channelOf("fx-one", "Garden films"), channelOf("fx-two", "Kitchen films"), channelOf("fx-three", "Old films", "revoked")] } }, (c) => {
    if (c.method === "POST" && c.path === "youtube/accounts/fx-two/analytics/ingest") {
      stored = true;
      return { status: 201, body: {} };
    }
    if (c.path === "youtube/accounts/fx-three/analytics/compare") return { status: 503, body: { error_code: "X", message: "not now", retryable: true, correlation_id: "c", synthetic: true } };
    const m = /^youtube\/accounts\/(.+)\/analytics\/compare$/.exec(c.path);
    return m ? { body: compared(m[1], m[1] === "fx-one" || stored) } : undefined;
  });
  await page.goto("/analytics");
  const card = page.getByTestId("channel-figures"), row = page.getByTestId("channel-figures-table-row");
  await expect(row).toHaveCount(3);
  await expect(row.nth(0)).toContainText("1,200");
  await expect(row.nth(0)).toContainText("+200 (+20.0%)");
  await expect(row.nth(0)).toContainText("not reported"); // likes
  await expect(row.nth(1)).toContainText("Nobody has fetched these days yet");
  await expect(row.nth(1)).not.toContainText(/\b0\b/);
  await expect(row.nth(2)).toContainText("Could not be read");
  await expect(page.getByTestId("w16-form")).toBeHidden();
  await page.getByTestId("figures-7").click();
  await expect(card).toHaveAttribute("data-days", "7");
  await card.getByTestId("channel-figures-fetch").click();
  await expect(card.getByTestId("channel-figures-action-done")).toContainText("The figures of 1 channel are stored.");
  await expect(row.nth(1)).toContainText("1,200");
  await expect(card.getByTestId("channel-figures-fetch")).toHaveCount(0);
  const sent = posts(log.calls, "youtube/accounts/fx-two/analytics/ingest").map((c) => c.body as { start: string; end: string });
  expect(sent).toHaveLength(2);
  for (const s of sent) expect((Date.parse(s.end) - Date.parse(s.start)) / 86_400_000).toBe(6);
  for (const width of [1920, 1366, 768, 390]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth), `at ${width}`).toBeLessThanOrEqual(1);
    if (SHOTS) await page.screenshot({ path: `${SHOTS}/analytics-${width}.png`, fullPage: true });
  }
});

test("weeks: a missing week is a gap and is fetched by a person; practice does not count beside real figures", async ({ page }) => {
  await page.clock.setFixedTime(new Date("2026-12-27T10:00:00Z")); // a Sunday: this week is not over
  const snap = (start: string, end: string, views: number | null, over: Record<string, unknown> = {}) => ({
    snapshot_id: `${start}-${String(over.synthetic ?? true)}`, account_id: "fx-acc-yt", level: "channel", video_id: null, source: "analytics_api", period_start: start, period_end: end, revision: 1, metrics: { views }, availability: {}, synthetic: true,
    content_sha256: "a".repeat(64), job_id: null, approval_id: null, title: null, fetched_at: T, state: "current", superseded: false, ...over,
  });
  const items = [snap("2026-12-14", "2026-12-20", 900), snap("2026-12-07", "2026-12-13", 700, { superseded: true }), snap("2026-12-14", "2026-12-19", 5)];
  expect(lastWeeks("2026-12-27", 2)).toEqual(["2026-12-07", "2026-12-14"]);
  expect(lastWeeks("2026-12-28", 1)).toEqual(["2026-12-21"]);
  expect(weekOf(items as never, "2026-12-14")?.metrics).toEqual({ views: 900 });
  expect(weekOf(items as never, "2026-12-07")).toBeNull(); // replaced, and no newer answer in the list
  expect(weekOf([...items, snap("2026-11-02", "2026-11-08", 3, { synthetic: false })] as never, "2026-12-14")).toBeNull();
  const log = await open(page, VIEW, CTX_EDITOR, (c) =>
    c.path === "youtube/accounts/fx-acc-yt/analytics/snapshots" ? { body: { items } } : c.method === "POST" && c.path.endsWith("/analytics/ingest") ? { status: 201, body: {} } : undefined);
  const card = page.getByTestId("weekly-course");
  await expect(card.getByTestId("trend")).toBeVisible();
  await card.getByTestId("trend-table").click();
  await expect(card.getByRole("columnheader").first()).toHaveText("Week");
  await card.getByTestId("trend-table").click();
  await expect(card.getByTestId("weekly-gaps")).toHaveText("11 of 12 weeks have no stored figures. They stay empty and are not counted as zero.");
  await card.getByTestId("weekly-metric").selectOption("likes");
  await expect(card.getByTestId("trend-empty")).toContainText("YouTube did not report this figure");
  await card.getByTestId("weekly-fetch").click();
  await expect(card.getByTestId("weekly-action-done")).toContainText("11 weeks are stored.");
  const sent = posts(log.calls, "youtube/accounts/fx-acc-yt/analytics/ingest").map((c) => c.body);
  expect(sent).toHaveLength(11);
  expect(sent[10]).toMatchObject({ start: "2026-12-07", end: "2026-12-13" });
});
