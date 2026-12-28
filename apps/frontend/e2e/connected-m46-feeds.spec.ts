/**
 * Mission 46: a feed of news or dates among the sources of the Intelligence Hub. It is entered by one person, its address is approved by another
 * one, and what is still missing stands in the row. Made-up data; what the server decides is tested in test_m46_feed_reader.py.
 */
import { expect, test, type Page } from "@playwright/test";
import { usable } from "./fixtures/a11y";
import { m41Gets } from "./fixtures/m41-backend";
import { T, err, installM37, posts, type Call, type Reply } from "./fixtures/m37-backend";

const ADDRESS = "https://news.example.org/feed.xml";
const ID = "00000000-0000-4000-8000-000000000001";
const SAY: Record<string, string> = {
  waiting: "A second person has to approve this address before it is read.",
  off: "Reading feeds is switched off on this installation.",
  no_record: "Two administrators of the platform have to approve the reader of feeds first.",
  ready: "This feed is read.",
};
type Row = Record<string, unknown>;
const feed = (state: string, may = false): Row => ({ state, sentence: SAY[state], may_approve: may, approved_at: state === "waiting" ? null : T });
const source = (over: Row): Row => ({
  source_id: ID, tenant_id: "fx-client-a", brand_id: "fx-brand-a", source_type: "rss_feed", name: "Bakers news", url: ADDRESS, status: "active", collector: "rss",
  permission_basis: "public_api_terms", freshness: "never_collected", last_collected_at: null, backfill_days: 14, retention_days: 180, schedule_state: "none",
  schedule_error: null, schedule_synced_at: null, sandbox_interval_seconds: null, fetch_interval_minutes: 1440, error_count: 0, config: {}, synthetic: false,
  created_at: T, updated_at: T, ...over,
});
const RUN = {
  collection_id: "fx-run", source_id: ID, status: "completed", mode: "incremental", trigger: "manual", actor_id: "fx-editor", collector: "rss", new_count: 2,
  duplicate_count: 1, rejected_count: 0, quarantined_count: 0, items_collected: 3, items_processed: 2, error_code: null, error_detail: null, cursor_before: {},
  cursor_after: {}, window_start: T, window_end: T, started_at: T, completed_at: T, created_at: T, idempotency_key: null, temporal_workflow_id: null, detail: {},
  synthetic: false,
};

async function open(page: Page, kind: "admin" | "editor", rows: Row[]) {
  const handler = (c: Call): Reply => {
    if (c.path === "intelligence/sources" && c.method === "GET") return { body: rows };
    if (c.path === "intelligence/sources") {
      rows.push(source({ ...(c.body as Row), source_id: "00000000-0000-4000-8000-000000000002", feed: feed("waiting") }));
      return { status: 201, body: rows[rows.length - 1] };
    }
    if (c.path.endsWith("/feed-approval")) {
      rows[0].feed = feed("ready");
      return { body: rows[0] };
    }
    if (c.path.endsWith("/collect")) return { status: 201, body: RUN };
    return c.method === "GET" ? undefined : err(404, "NOT_FOUND", c.path);
  };
  const log = await installM37(page, m41Gets(kind), handler);
  await page.goto("/intelligence");
  await page.getByTestId("tab-sources").click();
  return log;
}

test("one person enters a feed; it waits for another person and is not read meanwhile", async ({ page }) => {
  const log = await open(page, "editor", [source({ feed: feed("waiting") })]);
  await expect(page.getByTestId("feed-state")).toContainText("another person than the one who entered it");
  await expect(page.getByTestId("collect-now")).toBeDisabled();
  await expect(page.getByTestId("feed-approve")).toHaveCount(0);
  await page.getByTestId("source-type").selectOption("rss_feed");
  await page.getByTestId("source-how").selectOption("feed");
  await page.getByTestId("source-name").fill("Dates of the trade");
  await expect(page.getByTestId("register-source-submit")).toBeDisabled(); // no address yet
  await page.getByLabel("Address of the feed").fill("https://dates.example.org/year.ics");
  await page.getByTestId("register-source-submit").click();
  await expect(page.getByTestId("register-source")).toContainText("A second person has to approve this address");
  expect(posts(log.calls, "intelligence/sources")[0].body).toMatchObject({
    collector: "rss", source_type: "rss_feed", url: "https://dates.example.org/year.ics", sandbox_interval_seconds: null,
  });
  await expect(page.getByTestId("source-row")).toHaveCount(2);
});

test("another person approves the address; then it can be read", async ({ page }) => {
  const log = await open(page, "editor", [source({ feed: feed("waiting", true) })]);
  await page.getByTestId("feed-approve").click();
  await expect(page.getByTestId("feed-state")).toContainText("This feed is read. Address approved");
  expect(posts(log.calls, `intelligence/sources/${ID}/feed-approval`)[0].body).toEqual({ url: ADDRESS });
  await expect(page.getByTestId("feed-approve")).toHaveCount(0);
  await page.getByTestId("collect-now").click();
  await expect(page.getByTestId("sources-panel")).toContainText("2 new · 1 duplicate");
});

test("what the platform has not opened is named; its administrators get the way to it", async ({ page }) => {
  await open(page, "admin", [source({ feed: feed("no_record") })]);
  await expect(page.getByTestId("feed-state").getByRole("link", { name: "Open the connectors" })).toHaveAttribute("href", "/platform/guardian/providers");
  await expect(page.getByTestId("collect-now")).toBeDisabled();
});

test("the client's team sees the reason without that link, and switched off means not read", async ({ page }) => {
  await open(page, "editor", [source({ feed: feed("no_record") }), source({ source_id: "00000000-0000-4000-8000-000000000003", name: "Second", feed: feed("off") })]);
  await expect(page.getByTestId("feed-state").first()).toContainText("Two administrators of the platform");
  await expect(page.getByTestId("feed-state").getByRole("link")).toHaveCount(0);
  await expect(page.getByTestId("feed-state").nth(1)).toContainText("switched off on this installation");
  await expect(page.getByTestId("collect-now").nth(1)).toBeDisabled();
});

test("the sources can be used on a desk and on a phone", async ({ page }) => {
  await open(page, "editor", [source({ feed: feed("waiting", true) })]);
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 900 });
    const box = (await page.getByTestId("feed-approve").boundingBox())!;
    expect(box.x, `at ${width}`).toBeGreaterThanOrEqual(0);
    expect(box.x + box.width, `at ${width}`).toBeLessThanOrEqual(width);
  }
  await usable(page, "sources with a feed");
});
