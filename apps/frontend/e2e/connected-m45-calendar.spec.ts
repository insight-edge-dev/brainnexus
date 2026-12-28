/**
 * Mission 45: week, month and list of the content calendar, filters, times on another clock, conflicts, moving and cancelling.
 * Fixture backend: these tests show what the page says and sends; what counts is decided and tested in the backend
 * (tests/test_m45_calendar.py).
 */
import { expect, test, type Page } from "@playwright/test";
import { usable } from "./fixtures/a11y";
import { baseFixtures } from "./fixtures/connected-backend";
import { CTX_EDITOR, CTX_VIEWER, installM37, m37Gets, posts, type Call } from "./fixtures/m37-backend";
import { CLEARED, REAL } from "./fixtures/m41-backend";
import { standOf } from "../src/lib/calendar-view";

test.use({ timezoneId: "Asia/Kolkata" });

const SHOTS = process.env.BN_E2E_SHOTS;
const DAY = "2027-02-10", T = "2026-12-20T09:00:00.000Z", JOB = "11111111-2222-4333-8444-555555555555";
const progress = (key: string, label: string) => ({ key, label, text: `${label}. Nothing is published.` });
const entry = (id: string, over: Record<string, unknown> = {}) => ({
  angle: null, approval_id: null, brand_id: "fx-brand-1", category: "education", channel_id: "fx-wa", content_execution_id: null, created_at: T, created_by: "x", decision_sha256: null, entry_id: id, financial: false,
  format: "text_post", knowledge_item_ids: [], language: null, last_error: null, media_status: null, plan_approval_id: null, planned_date: DAY, platform: "whatsapp", priority: 1, property_id: null, schedule_execution_id: null,
  scheduled_at_utc: `${DAY}T09:00:00.000Z`, slot_local: "09:00", source: "manual", source_execution_id: null, status: "PLANNED", synthetic: true, test_run: false, timezone: "UTC", topic: `Topic ${id}`, topic_key: id, trend_origin: false,
  updated_at: T, version: 3, workflow_id: "W12", conflicts: [], time_passed: false, publication_planned_for: null, publication_progress: null, ...over,
});
const ENTRIES = [
  entry("fx-a", { conflicts: ["fx-b"], publication_planned_for: `${DAY}T09:00:00.000Z`, publication_progress: progress("PLANNED", "Planned"), status: "APPROVED" }),
  entry("fx-b", { slot_local: "09:30", scheduled_at_utc: `${DAY}T09:30:00.000Z`, conflicts: ["fx-a"], status: "AWAITING_APPROVAL" }),
  entry("fx-c", { slot_local: "20:30", scheduled_at_utc: `${DAY}T20:30:00.000Z`, channel_id: "fx-yt", platform: "youtube", format: "short_video", status: "SCHEDULE_PREPARED" }),
  entry("fx-d", { planned_date: "2027-02-12", scheduled_at_utc: "2027-02-12T09:00:00.000Z", status: "APPROVED", publication_progress: progress("PUBLISHED_BY_HAND", "Published by hand") }),
  entry("fx-e", { planned_date: "2027-02-20", scheduled_at_utc: "2027-02-20T09:00:00.000Z", status: "CANCELLED" }),
];
const channel = (id: string, platform: string) => ({ channel_id: id, platform, label: `Fixture ${platform}`, posts_per_week: 3, timezone: "UTC", slots: ["09:00"], min_gap_minutes: 60, quiet_from: null, quiet_to: null, source: "configured", updated_by: "x" });
const pub = (id: string, over: Record<string, unknown>) => ({ job_id: id, brand_id: "fx-brand-1", platform: "whatsapp", account_id: "fx-acc", format: "text", content: { text: `Update ${id.slice(0, 4)}` }, state: "PENDING", not_before: `${DAY}T10:00:00.000Z`, updated_at: T, created_at: T, version: 1, synthetic: true, progress: progress("PLANNED", "Planned"), ...over });
const JOBS = [pub(JOB, {}), pub("22222222-2222-4333-8444-555555555555", { state: "PUBLISHED", progress: progress("TEST_ONLY", "Test run, not published") })];

const setting = (over: Record<string, unknown> = {}) => ({
  account_id: "fx-acc", account_name: "Fixture whatsapp", platform: "whatsapp", format: "text", timezone: "UTC", level: "main", weekly_target: 5, per_day: 1, version: 2, reason: "agreed with the client",
  changed_by: "fx-admin", changed_at: T, days: [], published: 2, planned: 1, ...over,
});
const full = (over: Record<string, unknown> = {}) => ({ day: DAY, published: 0, released: 0, planned: 1, full: false, over: false, ...over });

async function calendar(page: Page, query = `?day=${DAY}`, ctx: Parameters<typeof m37Gets>[0] = CTX_EDITOR, handler?: (c: Call) => { body: unknown; status?: number } | undefined) {
  const log = await installM37(page, { ...m37Gets(ctx), brands: baseFixtures().brands, "publishing/jobs": { items: JOBS }, "publishing/format-settings": { start: DAY, end: DAY, items: [setting({ days: [full()] })] } }, (c) => {
    const own = handler?.(c);
    if (own) return own;
    const q = new URLSearchParams(c.search);
    if (c.method !== "GET" || !c.path.startsWith("calendar/")) return undefined;
    if (c.path === "calendar/entries") return { body: { items: ENTRIES.filter((e) => e.planned_date >= (q.get("start") ?? "") && e.planned_date <= (q.get("end") ?? "")), counts: {}, next_cursor: null, synthetic: true } };
    if (c.path === "calendar/slot") {
      const near = q.get("slot_local") === "09:45" && q.get("planned_date") === DAY;
      return { body: { channel_id: q.get("channel_id"), timezone: q.get("timezone") ?? "UTC", scheduled_at_utc: `${q.get("planned_date")}T${q.get("slot_local")}:00.000Z`, notes: [], past: false, min_gap_minutes: 60, taken: false, conflicts: near ? [{ entry_id: "fx-b", topic: "Topic fx-b", planned_date: DAY, slot_local: "09:30", timezone: "UTC", minutes: 15 }] : [] } };
    }
    if (c.path === "calendar/config") return { body: { items: [{ ...channel("fx-wa", "whatsapp"), label: "Fixture WhatsApp channel with a long name" }, channel("fx-yt", "youtube")], synthetic: true } };
    if (c.path === "calendar/active-times") return { body: { items: [came("fx-wa", "whatsapp"), came("fx-yt", "youtube")] } };
    const e = ENTRIES.find((x) => c.path === `calendar/entries/${x.entry_id}`);
    return e ? { body: { entry: e, events: [], schedules: [], synthetic: true } } : { body: { items: [], next_cursor: null, synthetic: true } };
  });
  await page.goto(`/calendar${query}`);
  await expect(page.getByTestId("calendar-filters")).toBeVisible();
  return log;
}
const came = (id: string, platform: string, over: Record<string, unknown> = {}) => ({
  channel_id: id, platform, timezone: "UTC", state: "too_few", basis: "channel", since_days: 90, visits: 4, days: 2, pieces: 1, times: [], text: "Too few figures to say when readers come. It takes at least 60 visits (there are 4).",
  plan_slots: ["09:00"], plan_text: "The times saved for this channel are used. Too few figures to say when readers come. It takes at least 60 visits (there are 4).", ...over,
});
const topics = (page: Page) => page.getByTestId("calendar-entry").allTextContents();

test("week, month and list show the same stored entries, and a reload keeps what was chosen", async ({ page }) => {
  await calendar(page);
  await expect(page.getByTestId("calendar-entry")).toHaveCount(4);
  for (const name of await page.getByTestId("calendar-channel-row").locator("th").all())
    expect(await name.evaluate((th) => th.firstElementChild!.getBoundingClientRect().right <= th.getBoundingClientRect().right)).toBe(true); // it does not run into the first day
  await page.getByTestId("calendar-list-tab").click();
  await expect(page.getByTestId("calendar-list").getByTestId("calendar-entry")).toHaveCount(5);
  await page.getByTestId("calendar-filter-show").selectOption("out");
  await expect(page.getByTestId("calendar-entry")).toHaveCount(1);
  await expect(page.getByTestId("calendar-list")).toContainText("Published by hand");
  await page.getByTestId("calendar-filter-show").selectOption("scheduled");
  expect((await topics(page)).map((t) => t.match(/fx-\w/)?.[0])).toEqual(["fx-a", "fx-c"]); // planned is never among the published
  await page.getByTestId("calendar-filter-platform").selectOption("youtube");
  await expect(page.getByTestId("calendar-entry")).toHaveCount(1);
  await page.reload();
  await expect(page.getByTestId("calendar-list").getByTestId("calendar-entry")).toHaveCount(1);
  await expect(page.getByTestId("calendar-filter-show")).toHaveValue("scheduled");
  await page.getByTestId("calendar-filter-format").selectOption("carousel");
  await expect(page.getByTestId("calendar-none-left")).toBeVisible();
  await page.getByTestId("calendar-filters-reset").click();
  await page.getByTestId("calendar-month-tab").click();
  await expect(page.getByTestId("calendar-month").getByTestId("calendar-entry")).toHaveCount(5);
});

test("another clock moves an entry to its real day there", async ({ page }) => {
  const log = await calendar(page, `?day=${DAY}&view=list`);
  await expect(page.getByTestId("calendar-entry").filter({ hasText: "fx-c" })).toContainText("20:30");
  await page.getByTestId("calendar-zone").selectOption("mine");
  await expect(page.getByTestId("calendar-list").getByRole("region", { name: "Thursday 11 February" })).toContainText("02:00 Topic fx-c");
  await expect(page.getByTestId("calendar-entry").filter({ hasText: "fx-a" })).toContainText("14:30");
  expect(log.calls.filter((c) => c.path === "calendar/entries").map((c) => new URLSearchParams(c.search).get("start")).at(-1)).toBe("2027-02-09");
});

test("a clash is named, a new time is checked first, and a refusal of the backend is shown", async ({ page }) => {
  let answers = 0;
  const log = await calendar(page, `?day=${DAY}`, CTX_EDITOR, (c) => {
    if (c.path !== "calendar/entries/fx-a/reschedule") return undefined;
    answers += 1;
    return answers === 1 ? { status: 409, body: { error_code: "RELEASED_FOR_THIS_TIME", message: "people released this publication a moment ago", retryable: false, correlation_id: "c", synthetic: true } } : { body: { ...ENTRIES[0], planned_date: "2027-02-11", version: 4 } };
  });
  await expect(page.getByTestId("entry-conflict")).toHaveCount(2);
  await page.getByTestId("calendar-entry").filter({ hasText: "fx-a" }).click();
  await expect(page.getByTestId("detail-conflict")).toContainText("09:30 Topic fx-b");
  await expect(page.getByTestId("detail-publication")).toContainText("planned for 10 Feb 2027, 09:00 UTC");
  await page.getByTestId("move-button").click();
  const form = page.getByTestId("move-entry");
  await expect(page.getByTestId("move-save")).toBeDisabled(); // the old time is no new time
  await form.getByLabel("Local time").fill("09:45");
  await expect(form.getByTestId("slot-conflict")).toContainText("Closer than 60 minutes to: 09:30 Topic fx-b");
  await expect(form.getByTestId("slot-meaning")).toContainText("on your clock 2027-02-10 15:15 (Asia/");
  await form.getByLabel("Date").fill("2027-02-11");
  await expect(form.getByTestId("slot-conflict")).toHaveCount(0);
  await expect(form).toContainText("The planned publication of this piece moves to the same time.");
  await page.getByTestId("move-save").click();
  await expect(page.getByTestId("calendar-detail")).toContainText("people released this publication a moment ago");
  await expect(form).toBeVisible();
  await page.getByTestId("move-save").click();
  await expect(form).toHaveCount(0);
  expect(posts(log.calls, "calendar/entries/fx-a/reschedule").map((c) => c.body)).toEqual(Array(2).fill({ planned_date: "2027-02-11", slot_local: "09:45", timezone: "UTC", expected_version: 3 }));
});

test("quiet hours: saved with the posting times of the channel, shown, and a refusal of the backend stays in the form", async ({ page }) => {
  let quiet: Record<string, unknown> = {};
  const log = await calendar(page, `?day=${DAY}`, CTX_EDITOR, (c) => {
    if (c.path === "calendar/config" && c.method === "GET") return { body: { items: [{ ...channel("fx-wa", "whatsapp"), ...quiet }], synthetic: true } };
    if (c.path !== "calendar/config/fx-wa") return undefined;
    const b = c.body as Record<string, unknown>;
    if (b.quiet_from === "08:00") return { status: 422, body: { error_code: "SLOT_IN_QUIET_HOURS", message: "the posting time 09:00 is in the quiet hours", retryable: false, correlation_id: "c", synthetic: true } };
    quiet = { quiet_from: b.quiet_from, quiet_to: b.quiet_to };
    return { body: { ...channel("fx-wa", "whatsapp"), ...quiet } };
  });
  const table = page.getByTestId("calendar-config");
  await expect(table).toContainText("none");
  await table.getByRole("button", { name: "Edit" }).click();
  await page.getByTestId("config-quiet-from").fill("08:00");
  await page.getByTestId("config-quiet-to").fill("10:00");
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByText("the posting time 09:00 is in the quiet hours")).toBeVisible();
  await expect(table).toContainText("none"); // nothing was stored
  await page.getByTestId("config-quiet-from").fill("22:00");
  await page.getByTestId("config-quiet-to").fill("07:00");
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth), `quiet hours at ${width}`).toBeLessThanOrEqual(1);
    if (SHOTS) await page.locator(".card", { has: table }).screenshot({ path: `${SHOTS}/quiet-hours-${width}.png` });
  }
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(table).toContainText("22:00–07:00");
  await expect(page.getByTestId("config-quiet-from")).toHaveCount(0);
  const sent = () => log.calls.filter((c) => c.path === "calendar/config/fx-wa").at(-1)?.body;
  expect(sent()).toMatchObject({ quiet_from: "22:00", quiet_to: "07:00", min_gap_minutes: 60 });
  // another change keeps them; emptying both fields is sent as empty, not left out
  await table.getByRole("button", { name: "Edit" }).click();
  await page.getByLabel("Posts per week (0–21)").fill("4");
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByTestId("config-quiet-from")).toHaveCount(0);
  expect(sent()).toMatchObject({ posts_per_week: 4, quiet_from: "22:00", quiet_to: "07:00" });
  await table.getByRole("button", { name: "Edit" }).click();
  await page.getByTestId("config-quiet-from").fill("");
  await page.getByTestId("config-quiet-to").fill("");
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(table).toContainText("none");
  expect(sent()).toMatchObject({ quiet_from: null, quiet_to: null });
});

test("when readers come: known for a channel it can be taken over, too few figures say so and name no time", async ({ page }) => {
  const known = came("fx-wa", "whatsapp", {
    state: "known", visits: 120, days: 30, pieces: 6, times: [{ start: "14:00", end: "15:00", hours: 1, visits: 32 }, { start: "19:00", end: "21:00", hours: 2, visits: 41 }], text: "Most readers came at these times: 14:00 to 15:00 (32), 19:00 to 21:00 (41), of 120 visits on 30 days.",
    plan_slots: ["09:00"], plan_text: "The times saved for this channel are used; none of them is a time at which most readers come.",
  });
  let slots = ["09:00"];
  const log = await calendar(page, `?day=${DAY}`, CTX_EDITOR, (c) => {
    if (c.path === "calendar/active-times") return { body: { items: [known, came("fx-yt", "youtube")] } };
    if (c.path === "calendar/config" && c.method === "GET") return { body: { items: [{ ...channel("fx-wa", "whatsapp"), slots }, channel("fx-yt", "youtube")], synthetic: true } };
    if (c.path !== "calendar/config/fx-wa") return undefined;
    slots = (c.body as { slots: string[] }).slots;
    return { body: { ...channel("fx-wa", "whatsapp"), slots } };
  });
  const box = page.getByTestId("reader-times");
  await expect(box.locator("summary")).toHaveText("When readers come is known for 1 of 2 channels");
  await box.locator("summary").click();
  await expect(box.getByTestId("reader-times-row").nth(1)).toContainText("Too few figures to say when readers come");
  await page.getByTestId("config-row").nth(1).getByRole("button", { name: "Edit" }).click();
  await expect(page.getByTestId("config-reader-times")).toContainText("Too few figures");
  await expect(page.getByTestId("config-use-times")).toHaveCount(0); // no time is offered that nobody measured
  await page.getByTestId("config-row").first().getByRole("button", { name: "Edit" }).click();
  await expect(page.getByTestId("config-slots")).toHaveValue("09:00");
  await page.getByTestId("config-use-times").click();
  await expect(page.getByTestId("config-slots")).toHaveValue("14:00, 19:00");
  expect(log.calls.filter((c) => c.method !== "GET" && c.path.startsWith("calendar/config"))).toHaveLength(0); // a person saves it
  await usable(page, "times of the readers");
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByTestId("config-row").first()).toContainText("14:00, 19:00");
  await page.reload();
  await expect(page.getByTestId("config-row").first()).toContainText("14:00, 19:00");
});

test("when the times of the readers cannot be read, the page says so and still plans", async ({ page }) => {
  await calendar(page, `?day=${DAY}`, CTX_EDITOR, (c) => (c.path === "calendar/active-times" ? { status: 500, body: { error_code: "INTERNAL", message: "no answer", retryable: false, correlation_id: "c", synthetic: true } } : undefined));
  await expect(page.getByTestId("reader-times-error")).toBeVisible();
  await expect(page.getByTestId("plan-button")).toBeEnabled();
});

test("publications: one whose approval ended says what a person has to do and leads to the piece", async ({ page }) => {
  await calendar(page, `?day=${DAY}`, CTX_EDITOR, (c) => (c.path === "publishing/jobs" && c.method === "GET" ? { body: { items: [{ ...JOBS[0], content_id: "pr-fx", progress: { key: "PLAN_AGAIN", label: "Has to be planned again", text: "A person plans it again." } }] } } : undefined));
  const row = page.getByTestId("calendar-publication");
  await expect(row).toContainText("Has to be planned again");
  await expect(row).toContainText("A person plans it again.");
  await expect(row.getByTestId("publication-piece")).toHaveAttribute("href", "/content/pr-fx");
});

test("publications: moved and cancelled here, a closed one offers neither", async ({ page }) => {
  let moved = 0;
  const log = await calendar(page, `?day=${DAY}`, CTX_EDITOR, (c) => {
    if (c.path === `publishing/jobs/${JOB}/cancel`) return { body: { ...JOBS[0], state: "CANCELLED" } };
    if (c.path !== `publishing/jobs/${JOB}/reschedule`) return undefined;
    moved += 1;
    return moved === 1 ? { status: 409, body: { error_code: "MOVE_IN_CALENDAR", message: "this piece has an entry in the calendar: move the entry", retryable: false, correlation_id: "c", synthetic: true } } : { body: JOBS[0] };
  });
  const rows = page.getByTestId("calendar-publication");
  await expect(rows).toHaveCount(2);
  await expect(rows.nth(1)).toContainText("Test run, not published");
  await expect(rows.nth(1).getByRole("button")).toHaveCount(0);
  await rows.nth(0).getByTestId("publication-move").click();
  await page.getByLabel(/New time on your clock/).fill("2027-02-11T15:30");
  await page.getByRole("button", { name: "Save new time" }).click();
  await expect(rows.nth(0)).toContainText("move the entry");
  await page.getByRole("button", { name: "Save new time" }).click();
  await expect(page.getByTestId("move-publication")).toHaveCount(0);
  expect(posts(log.calls, `publishing/jobs/${JOB}/reschedule`).map((c) => c.body)).toEqual(Array(2).fill({ not_before: "2027-02-11T10:00:00.000Z" }));
  await rows.nth(0).getByTestId("publication-cancel").click();
  await page.getByRole("button", { name: "Cancel publication" }).click();
  await expect.poll(() => posts(log.calls, `publishing/jobs/${JOB}/cancel`).length).toBe(1);
});

test("a day with too much or no place left is named, and a new time on a full day is warned about", async ({ page }) => {
  const days = [full({ planned: 2, over: true }), full({ day: "2027-02-11", planned: 0, published: 1, full: true })];
  await calendar(page, `?day=${DAY}`, CTX_EDITOR, (c) => (c.path === "publishing/format-settings" ? { body: { start: DAY, end: DAY, items: [setting({ days })] } } : undefined));
  const notes = page.getByTestId("limit-days").getByRole("listitem");
  await expect(notes.nth(0)).toHaveText("2027-02-10, Fixture whatsapp, text: 2 pieces on this day, 1 allowed. 1 must move to another day.");
  await expect(notes.nth(1)).toHaveText("2027-02-11, Fixture whatsapp, text: the limit of 1 is reached. Nothing more goes out on this day.");
  await page.getByTestId("publication-move").first().click();
  await page.getByLabel(/New time on your clock/).fill("2027-02-11T15:30");
  await expect(page.getByTestId("move-full")).toContainText("2027-02-11 is full for this format on the channel: 1 piece already, 1 allowed.");
  await page.getByLabel(/New time on your clock/).fill("2027-02-12T04:00"); // still the 11th on the clock of the channel
  await expect(page.getByTestId("move-full")).toContainText("2027-02-11 is full");
  await page.getByLabel(/New time on your clock/).fill("2027-02-12T15:30");
  await expect(page.getByTestId("move-full")).toHaveCount(0);
});

test("a limit is changed with a reason, a refusal is no success, and the page reads it again", async ({ page }) => {
  let tries = 0;
  const log = await calendar(page, `?day=${DAY}`, CTX_EDITOR, (c) => {
    if (c.method !== "PUT") return undefined;
    tries += 1;
    return tries === 1 ? { status: 409, body: { error_code: "VERSION_CONFLICT", message: "somebody changed this meanwhile", retryable: false, correlation_id: "c", synthetic: true } } : { body: { version: 3 } };
  });
  const card = page.getByTestId("format-limits");
  await expect(card.getByTestId("limits-table-row")).toContainText("2 of 5 published");
  await card.getByRole("button", { name: /Change/ }).click();
  await expect(card.getByTestId("limit-day")).toHaveValue("1");
  await expect(card.getByTestId("limit-form")).toContainText("Last change by fx-admin: agreed with the client");
  await expect(card.getByTestId("limit-save")).toBeDisabled(); // no reason yet
  await card.getByTestId("limit-day").fill("101");
  await card.getByTestId("limit-reason").fill("the client wants fewer");
  await expect(card.getByRole("alert")).toContainText("whole number up to 100");
  await expect(card.getByTestId("limit-save")).toBeDisabled();
  await card.getByTestId("limit-day").fill("0");
  await card.getByTestId("limit-target").fill("");
  await card.getByTestId("limit-save").click();
  await expect(card.getByTestId("limits-action-error")).toBeVisible();
  await expect(card.getByTestId("limits-action-done")).toHaveCount(0);
  const before = log.calls.filter((c) => c.path === "publishing/format-settings").length;
  await card.getByTestId("limit-save").click();
  await expect(card.getByTestId("limits-action-done")).toContainText("Saved for Fixture whatsapp, text.");
  await expect.poll(() => log.calls.filter((c) => c.path === "publishing/format-settings").length).toBeGreaterThan(before);
  expect(posts(log.calls, "publishing/format-settings/fx-acc/text", "PUT")[1].body).toEqual({ level: "main", weekly_target: null, per_day: 0, reason: "the client wants fewer", expected_version: 2 });
});

test("without the role everything can be read and nothing changed, and the page says why", async ({ page }) => {
  const log = await calendar(page, `?day=${DAY}`, CTX_VIEWER);
  await page.getByTestId("calendar-entry").filter({ hasText: "fx-a" }).click();
  await expect(page.getByTestId("detail-block")).toContainText("needs this role");
  for (const id of ["schedule-button", "move-button", "cancel-entry-button", "plan-button", "add-entry-button"]) await expect(page.getByTestId(id)).toBeDisabled();
  await expect(page.getByTestId("publication-move")).toBeDisabled();
  await expect(page.getByTestId("limits-role-note")).toBeVisible();
  await expect(page.getByTestId("format-limits").getByRole("button")).toHaveCount(0);
  expect(log.calls.filter((c) => c.method !== "GET")).toEqual([]);
});

test("every view fits every width, and works with the keyboard", async ({ page }) => {
  await calendar(page);
  for (const view of ["week", "month", "list"]) {
    await page.getByTestId(`calendar-${view}-tab`).focus();
    await page.keyboard.press("Enter");
    await expect(page.getByTestId(`calendar-${view}-tab`)).toHaveAttribute("aria-pressed", "true");
    for (const width of [1920, 1440, 1366, 1024, 768, 390]) {
      await page.setViewportSize({ width, height: 900 });
      expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth), `${view} at ${width}`).toBeLessThanOrEqual(1);
      if (view === "week" && width >= 1366) // all seven days beside the menu, without scrolling sideways
        expect(await page.locator(".week-grid").evaluate((e) => e.scrollWidth - e.clientWidth), `week at ${width}`).toBeLessThanOrEqual(1);
      if (width === 390) // the posting frequency: one card per channel, nothing cut off
        expect(await page.locator(".table-wrap", { has: page.getByTestId("calendar-config") }).evaluate((e) => e.scrollWidth - e.clientWidth), "posting frequency").toBeLessThanOrEqual(1);
      if (SHOTS && [1920, 1440, 1366, 768, 390].includes(width)) await page.screenshot({ path: `${SHOTS}/calendar-${view}-${width}.png`, fullPage: true });
    }
    await usable(page, `calendar, ${view}`);
  }
  await page.getByTestId("calendar-entry").first().focus();
  await page.keyboard.press("Enter");
  await expect(page.getByTestId("calendar-detail")).toBeVisible();
  await page.getByTestId("move-button").click();
  if (SHOTS) await page.getByTestId("calendar-detail").screenshot({ path: `${SHOTS}/calendar-detail-390.png` });
});

test("on a phone the week comes first and the parts below it are one line each until they are opened", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await calendar(page);
  await expect(page.getByTestId("calendar-grid")).toBeVisible();
  const parts = [["fold-plan", "calendar-plan"], ["fold-add", "calendar-add-entry"], ["fold-frequency", "calendar-config"], ["fold-limits", "format-limits"]] as const;
  for (const [, inside] of parts) await expect(page.getByTestId(inside)).toBeHidden();
  const height = () => page.evaluate(() => document.documentElement.scrollHeight);
  const closed = await height();
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/calendar-folded-390.png`, fullPage: true });
  await usable(page, "calendar on a phone, folded");
  for (const [fold, inside] of parts) {
    await page.getByTestId(fold).locator("> summary").focus();
    await page.keyboard.press("Enter");
    await expect(page.getByTestId(inside)).toBeVisible();
  }
  expect(await height()).toBeGreaterThan(closed * 1.4);
  // what was opened and typed is still there when the phone is turned, and on a wide screen nothing is folded
  await page.getByTestId("calendar-add-entry").getByLabel("Topic").fill("A topic I am writing");
  await page.setViewportSize({ width: 844, height: 390 });
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(page.getByTestId("calendar-add-entry").getByLabel("Topic")).toHaveValue("A topic I am writing");
  await expect(page.getByTestId("calendar-add-entry")).toBeVisible();
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.reload();
  for (const [fold, inside] of parts) {
    await expect(page.getByTestId(inside)).toBeVisible();
    await expect(page.getByTestId(fold).locator("> summary")).toBeHidden();
  }
});

test("a piece that needs a person again stands under what needs attention, never under scheduled", () => {
  const at = (key: string) => standOf({ status: "APPROVED", last_error: null, publication_progress: { key, label: key, text: key } });
  expect(["APPROVE_AGAIN", "PLAN_AGAIN", "UNKNOWN", "CORRECTING"].map(at)).toEqual(["problem", "problem", "problem", "problem"]);
  expect([at("WITHDRAWN"), at("CORRECTED"), at("PLANNED"), at("WAITING_FOR_RELEASE")]).toEqual(["cancelled", "out", "scheduled", "scheduled"]);
});

test("an entry whose piece stopped shows why and what to do, and does not count as waiting for a decision", async ({ page }) => {
  const stopped = { content_id: "ar-fx-1", status: "held", label: "Held", reason: "The client was suspended, so the work on this piece stopped.", next_step: "when the client is active again, a person tries the automation run again or asks for a new version" };
  const held = entry("fx-h", { status: "AWAITING_APPROVAL", stopped });
  expect([standOf(held as never), standOf({ ...held, stopped: null } as never)]).toEqual(["problem", "decision"]);
  await calendar(page, `?day=${DAY}&view=list`, CTX_EDITOR, (c) =>
    c.path === "calendar/entries" ? { body: { items: [held, entry("fx-w", { status: "AWAITING_APPROVAL" })], counts: {}, next_cursor: null, synthetic: true } }
      : c.path === "calendar/entries/fx-h" ? { body: { entry: held, events: [], schedules: [], synthetic: true } } : undefined);
  const row = page.getByTestId("calendar-list").locator("li").filter({ hasText: "Topic fx-h" });
  await expect(row).toContainText("HELD"); // written as in the content list
  await expect(row).not.toContainText("Awaiting approval");
  await expect(page.locator(".kpi", { hasText: "Waiting for a decision" })).toContainText("1");
  await row.getByTestId("calendar-entry").click();
  const said = page.getByTestId("detail-stopped");
  await expect(said).toContainText("The client was suspended, so the work on this piece stopped. Next: when the client is active again");
  await expect(said.getByRole("link", { name: /Open the piece/ })).toHaveAttribute("href", "/content/ar-fx-1");
  await expect(page.getByTestId("calendar-detail")).not.toContainText("Draft is waiting for human approval");
});

test("a piece planned outside the season of its subject says so; a subject nobody confirmed is not known", async ({ page }) => {
  const of: Record<string, Record<string, unknown>> = {
    "Topic fx-a": { state: "seasonal", from_day: "11-01", to_day: "01-06", in_season: true, text: "Seasonal, 1 November to 6 January. In season now.", basis: "person" },
    "Topic fx-b": { state: "all_year", text: "Wanted all year.", basis: "figures" },
  };
  const log = await calendar(page, `?day=${DAY}&view=list`, CTX_EDITOR, (c) =>
    c.path === "planning/seasons"
      ? { body: { brand_id: "fx-brand-1", items: new URLSearchParams(c.search).getAll("subject").map((subject) => ({ subject, state: "not_known", from_day: null, to_day: null, in_season: null, text: "Not known.", source: null, basis: null, confirmed_at: null, waiting: false, ...of[subject] })) } }
      : undefined);
  const row = (id: string) => page.getByTestId("calendar-list").getByRole("listitem").filter({ hasText: `Topic ${id}` });
  await expect(row("fx-a").getByTestId("season")).toHaveText("Season 1 Nov to 6 Jan Planned outside the season");
  await expect(row("fx-b").getByTestId("season")).toHaveText("All year");
  await expect(row("fx-c").getByTestId("season")).toHaveText("Season not known");
  expect(new URLSearchParams(log.calls.filter((c) => c.path === "planning/seasons").at(-1)!.search).get("brand_id")).toBe("fx-brand-1");
  await row("fx-b").getByTestId("calendar-entry").click();
  await expect(page.getByTestId("calendar-detail").getByTestId("season")).toContainText("Wanted all year. Confirmed by a person, from recorded figures.");
  await usable(page, "calendar with seasons");
});

test("a brand with several pages plans for one of them, and the calendar says for which", async ({ page }) => {
  const pages = [{ property_id: "fx-p1", name: "The bakery", kind: "branded", status: "active" }, { property_id: "fx-p2", name: "Kitchen tools", kind: "adjacent", status: "draft" }];
  const mine = entry("fx-a", { property_id: "fx-p2", property_name: "Kitchen tools", property_kind: "adjacent" });
  const log = await calendar(page, `?day=${DAY}&view=list`, CTX_EDITOR, (c) => {
    if (c.path === "calendar/config") return { body: { items: [channel("fx-wa", "whatsapp")], pages, synthetic: true } };
    if (c.path === "calendar/entries" && c.method === "GET") return { body: { items: [mine], counts: {}, next_cursor: null, synthetic: true } };
    if (c.path === "calendar/entries") return { status: 201, body: mine };
    if (c.path === "calendar/entries/fx-a") return { body: { entry: mine, events: [], schedules: [], synthetic: true } };
    return undefined;
  });
  await expect(page.getByTestId("calendar-entry")).toContainText("for Kitchen tools (neighbouring subject)");
  await page.getByTestId("calendar-entry").click();
  await expect(page.getByTestId("detail-page")).toHaveText("For Kitchen tools (neighbouring subject)");
  await page.getByLabel("Topic", { exact: true }).fill("How to choose a kitchen knife");
  await expect(page.getByTestId("add-entry-button")).toBeDisabled(); // the work belongs to one page: a person says to which
  await expect(page.getByTestId("plan-button")).toBeDisabled();
  await page.getByTestId("entry-page").selectOption({ label: "Kitchen tools (neighbouring subject)" });
  await expect(page.getByTestId("entry-page-waits")).toContainText("not active yet");
  await usable(page, "calendar with a page to choose");
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/calendar-page-${page.viewportSize()!.width}.png`, fullPage: true });
  await page.getByTestId("add-entry-button").click();
  await expect.poll(() => posts(log.calls, "calendar/entries").length).toBe(1);
  expect(posts(log.calls, "calendar/entries")[0].body).toMatchObject({ property_id: "fx-p2", topic: "How to choose a kitchen knife" });
});

test("the state of a chosen entry can be read, whatever it is", async ({ page }) => {
  test.setTimeout(120_000);
  const items = [
    entry("fx-1", { media_status: REAL, asset_count: 0, conflicts: ["fx-2"] }),
    entry("fx-2", { status: "AWAITING_APPROVAL", media_status: REAL, time_passed: true }),
    entry("fx-3", { status: "SCHEDULE_PREPARED", media_status: CLEARED, publication_progress: progress("PUBLISHED_BY_HAND", "Published by hand") }),
    entry("fx-4", { status: "REJECTED", media_status: { ...REAL, origin: "OWN_RENDER" }, publication_progress: progress("FAILED", "Failed") }),
    entry("fx-5", { status: "CANCELLED", media_status: { ...REAL, origin: "UPLOADED" }, publication_progress: progress("PLANNED", "Planned") }),
    entry("fx-6", { status: "DISCARDED" }),
  ];
  await calendar(page, `?day=${DAY}`, CTX_EDITOR, (c) => {
    if (c.method !== "GET") return undefined;
    if (c.path === "calendar/entries") return { body: { items, counts: {}, next_cursor: null, synthetic: true } };
    const e = items.find((x) => c.path === `calendar/entries/${x.entry_id}`);
    return e ? { body: { entry: e, events: [], schedules: [], synthetic: true } } : undefined;
  });
  for (const view of ["week", "month", "list"]) {
    await page.getByTestId(`calendar-${view}-tab`).click();
    for (const e of items) {
      await page.getByTestId("calendar-entry").filter({ hasText: e.topic }).click();
      await expect(page.getByTestId("calendar-detail")).toHaveAttribute("data-status", e.status);
      await usable(page, `${view} with ${e.status} chosen`);
    }
  }
});
