/**
 * Mission 45: the watch pages. What is not known never looks good, a check that does not run is said first, every action
 * sends what the person entered and is confirmed only after the server stored it. Fixture backend: the rules themselves are
 * tested in apps/backend. Every page is also checked at a phone's width.
 */
import { expect, test, type Page } from "@playwright/test";
import { usable } from "./fixtures/a11y";
import { client, CTX_ADMIN, CTX_EDITOR, err, installM37, m37Gets, posts, type Handler } from "./fixtures/m37-backend";
import { CATALOGUE } from "./fixtures/studio";

const T = "2026-12-26T09:00:00.000Z";
const now = () => new Date(Date.now() - 60_000).toISOString();
const SHOTS = process.env.BN_E2E_SHOTS; // a folder: keep pictures of the pages for a look by a person
const PASS = () => ({ at: now(), every_minutes: 5, failed: 0, running: true });
const measure = (m: string, state: string, value: number | null, unit: string, over: Record<string, unknown> = {}) => ({ measure: m, subject: "fx-host", value, unit, state, detail: {}, source: "fixture", measured_at: now(), old: false, ...over });
const ALERT = {
  alert_id: "00000000-0000-4000-8000-0000000000a1", tenant_id: "platform-operator", brand_id: null, source: "renewals", kind: "ends_soon", subject_type: null, subject_id: null, severity: "critical", level: "3d", title: "Fixture domain ends in 3 days",
  detail: "The domain ends soon.", action: "Renew it and record the proof.", link: "/platform/guardian/renewals", state: "open", first_seen_at: T, last_seen_at: T, occurrences: 4, notified_at: T, notify_count: 2, seen_at: null, seen_by: null, resolved_at: null, resolved_by: null, resolution: null,
};
const RENEWAL = {
  asset_id: "00000000-0000-4000-8000-0000000000b1", tenant_id: "platform-operator", brand_id: null, kind: "domain", name: "fixture.example", vendor: "Fixture registrar", owner_name: "Fixture Owner", secret_name: null, end_known: "date", ends_on: "2026-12-20", auto_renew: "unknown", payment: "unknown",
  proof: "Fixture invoice", proof_on: "2026-01-01", blocks_level: "global", blocks_key: "*", status: "ran_out", days_left: -7, blocks_now: true, version: 3, created_by: "fx-admin", created_at: T, updated_at: T, retired_at: null,
};
const MODEL = (o: object) => ({ provider_id: "openai", ordered: "fixture-model", served: "fixture-model-2026-03-05", state: "ok", request_id: "00000000-0000-4000-8000-000000000901", tenant_id: "fx-client", at: T, ...o });
const PLAN_ID = "00000000-0000-4000-8000-000000000911";
const PLANNED = { record_id: PLAN_ID, kind: "plan", plan: "Fixture plan B", source: "person", changed: true, orders_included: null, commercial_use: null, proof: "account page", person_name: "Fixture Owner", recorded_by: "fx-admin", recorded_at: T };
const PLAN = (o: object = {}) => ({ provider_id: "openai", state: "not_recorded", orders_wait: false, plan: null, record_id: null, history: [], ...o });
const CHANGED = PLAN({ provider_id: "heygen", state: "changed", orders_wait: true, plan: "Fixture plan B", record_id: PLAN_ID, history: [PLANNED] });
const RUNWAY = (over: Record<string, unknown> = {}) => ({ provider_id: "openai", unit: "usd_micro", balance: null, as_of: null, source: null, person_name: null, proof: null, used_since: null, used_last_day: 0, orders_total: 3, spike: null, left: null, per_day: null, days_left: null, level: null, state: "unknown", reason: "Nobody has stated a balance.", ...over });
const FAILED = { request_id: "fx-req-1", tenant_id: "fx-client-a", brand_id: "fx-brand-a", provider_id: "openai", operation: "text", model_id: null, error_class: "quota", provider_code: "fx_quota", http_status: 429, attempts: 1, at: T, retry_after_s: null, needs_settling: true, what_happened: "New orders to this provider wait. It was not tried again." };
const ENTRY = { record_id: "00000000-0000-4000-8000-0000000000c1", may: ["read"], what: "Made up data of a fixture.", terms_url: "https://terms.example/page", terms_read_on: "2026-12-20", terms: "Made up terms.", until: "2027-06-30", person_name: "Fixture Owner", recorded_by: "fx-other", recorded_at: T, decision: null, decided_person: null, decided_reason: null, decided_by: null, decided_at: null, stopped_person: null, stopped_reason: null, stopped_at: null };
const CONN = (o: object = {}) => ({ connector_id: "knowledge_rss", label: "Feeds of news and articles", does: ["read"], about: "Public pages and feeds.", state: "none", counts: null, waits: null, you_may_decide: false, history: [], ...o });
const LOST = { request_id: "00000000-0000-4000-8000-000000000902", tenant_id: "platform-operator", client_name: "Fixture organization", brand_id: "fx-brand-a", brand_name: "Fixture brand", provider_id: "heygen", operation: "video", model_id: "fixture-film", sent_at: T, since: T, needs_person: true, charged: "yes", provider_ref: "fx-film-1", reserved_micro_usd: 2_500_000, why: "Our program stopped before the answer came.", you_may_settle: true };
const LINK = { url: "https://fixture.example/offer", tenant_id: "fx-client-a", brand_id: "fx-brand-a", state: "not_checked", may_be_published: false, reason: "never checked", search: null, content: { state: "unknown", holds: [], found: [], unknown: [], notice: null, sha256: null, read_at: null, look_sha256: null, look: null }, last_check: null };
const CONNECTION = { tenant_id: "fx-client-a", platform: "youtube", account_id: "fx-acc-yt", brand_id: "fx-brand-a", name: "Fixture channel", state: "critical", posts_wait: true, text: "The permission was taken back.", code: "REVOKED", renewed_at: null, since: T, test_connection: true, ends_at: null };
const REFUSED = { person_tenant: "fx-client-a", actor_id: "fx-editor", aimed_client: "fx-client-b", sort: "outside", refused: 7, most_in_a_quarter: 6, first_at: T, last_at: T, code: "SCOPE_DENIED", route: "GET /sandbox/v1/clients/{tenant_id}" };
const QUEUED = { run_id: "00000000-0000-4000-8000-0000000000c1", tenant_id: "fx-client-a", brand_id: "fx-brand-a", automation_id: "fx-auto-1", name: "Fixture automation", trigger: "schedule", status: "queued", priority: 2, priority_name: "On schedule", created_at: T, started_at: null, attempt: 1, why: "CLIENT_SHARE", why_text: "This client uses its share of the places.", no_progress_since: null };
const ENDED = {
  item_id: "00000000-0000-4000-8000-0000000000d1", tenant_id: "fx-client-a", brand_id: "fx-brand-a", job_id: "fx-job-1", ending_id: "fx-end-1", platform: "youtube", platform_ref: null, todo: "take_down_or_renew", state: "open", created_at: T,
  outcome: null, report_note: null, observed_at: null, reported_by: null, settled_by: null, settled_at: null, why: "expired", ended_at: T,
};
const WAITS = { tenant_id: "fx-client-a", brand_id: "fx-brand-a", job_id: "fx-job-2", platform: "whatsapp", why: "APPROVAL_EXPIRED", since: T };
const RECEIVER = { receiver_id: "00000000-0000-4000-8000-0000000000e1", kind: "telegram", name: "Fixture duty phone", secret_name: "BN_ALERT_SENDER", target_name: "BN_ALERT_CHAT", min_severity: "critical", step: 1, after_minutes: null, enabled: false, version: 1, updated_by: "fx-admin", updated_at: T, last_delivery: null };
const SECOND = { ...RECEIVER, receiver_id: "00000000-0000-4000-8000-0000000000e2", name: "Fixture second person", target_name: "BN_ALERT_CHAT_SECOND", step: 2, after_minutes: 30, enabled: true, version: 2, last_delivery: { result: "failed", code: "HTTP_500", receipt: null, stand_in: false, at: T } };
const KEPT = (o: object = {}) => ({ version: 0, days: null, next: null, events: 1234, oldest_at: T, last_text: "No duration is recorded: the events are kept without end.", last_at: T, history: [], ...o });
const answer = (state: string, value: number | null, text: string) => ({ state, value, text });

const ENDS = (o: object = {}) => ({ kind: "real_content", kind_label: "Real AI content on this server", key: "real_content:1", name: "Real AI content on this server", tenant_id: "platform-operator", brand_id: null, last_day: "2027-01-05", ends_at: "2027-01-06T00:00:00.000Z", days_left: 3, state: "critical", words: "ends in 3 days", stops: "No real text, picture, voice or film is ordered for anybody.", who: "The Super Admin approves again", page: "/spending", note: null, ...o });
const GETS: Record<string, unknown> = {
  "guardian/overview": { checks: PASS(), measurements: [measure("memory_used", "unknown", null, "percent"), measure("disk_used", "warning", 78, "percent"), measure("waiting", "ok", 0, "runs")], open_alerts: { critical: 1 } },
  "guardian/alerts": { items: [ALERT] },
  "guardian/ends-soon": { items: [ENDS(), ENDS({ kind: "work_exception", kind_label: "Work without a subscription", key: "work_exception:1", name: "Work without a subscription", tenant_id: "fx-client-a", last_day: "2027-01-06", days_left: -1, state: "ended", words: "has ended", stops: "No new paid work starts.", who: "The platform team", page: null })], no_end_known: [{ kind: "connection", kind_label: "Connection of a channel", name: "Fixture channel on Youtube", tenant_id: "fx-client-a", brand_id: "fx-brand", why: "The platform does not say when this permission ends.", page: "/platform/guardian/connections" }], steps: [14, 7, 3, 1], days: 60, at: T },
  "guardian/renewals": { items: [RENEWAL], not_listed: [{ kind: "certificate", name: "Certificate of the application", secret_name: null, blocks_level: null, blocks_key: null }], steps: [30, 15, 7, 3, 1] },
  "guardian/connectors": { items: [CONN(), CONN({ connector_id: "youtube", label: "YouTube channels of clients", does: ["read", "send"], state: "waiting", waits: ENTRY, you_may_decide: true, history: [ENTRY] })] },
  "guardian/providers": { runway: [RUNWAY(), RUNWAY({ provider_id: "heygen", balance: 9_000_000, left: 9_000_000, as_of: T, source: "person", person_name: "Fixture Owner", proof: "page", used_since: 0, per_day: 1_000_000, days_left: 9, state: "ok", reason: "Enough for now." })], models: [MODEL({}), MODEL({ ordered: "fixture-model-b", served: "fixture-model-c", state: "critical" }), MODEL({ provider_id: "heygen", ordered: "fixture-film", served: null, state: "unknown" })], plans: [PLAN(), CHANGED] },
  "provider-keys": { can_store: false, worker_running: false, not_yet: [{ provider_id: "whatsapp", name: "WhatsApp", text: "Fixture text." }], items: [{ provider_id: "openai", name: "OpenAI", app: false, what: "key", can_ask: true, fields: [{ name: "OPENAI_API_KEY", label: "Key", secret: true, required: true, hint: "" }], source: "file", state: "not_checked", file_has_key: true, in_use: null, check: null, waiting: null, waiting_check: null, open_since: null, no_answer: false, may_check: true, may_revoke: true, may_use_file: false, history: [] }] },
  "guardian/provider-errors": { days: 7, total: 1, counts: [{ provider_id: "openai", error_class: "quota", count: 1 }], items: [FAILED] },
  "guardian/open-orders": { answer_limit_minutes: 15, items: [LOST, { ...LOST, request_id: "00000000-0000-4000-8000-000000000903", tenant_id: "fx-client-a", client_name: "Fixture client", charged: "unknown", provider_ref: null, you_may_settle: false }] },
  "guardian/links": { checks_enabled: false, items: [LINK] },
  "guardian/connections": { items: [CONNECTION] },
  "guardian/refused-requests": { hours: 24, warn_from: 5, items: [REFUSED] },
  "guardian/endings": { items: [ENDED], waiting: [WAITS], sweep: { ...PASS(), at: null, running: false } },
  "guardian/queue": { items: [QUEUED], running: 0, waiting: 1, limits: { places: 4, kept_for_urgent: 1 } },
  "guardian/backups": { away: { key: null, destination: null, sending: false, copies: [], problem: null }, backup_at: null, backup_where: null, failed_at: null, restore_at: null, restore_problems: [], answers: { backup_age: answer("unknown", null, "No backup found."), restore_check: answer("unknown", null, "Never checked."), restore_time: answer("unknown", null, "Not measured."), backup_away: answer("unknown", null, "Not known.") } },
  "guardian/event-keeping": KEPT(),
  "studio/catalogue": CATALOGUE,
  "guardian/receivers": { delivery_enabled: false, items: [RECEIVER] },
};
const open = async (page: Page, path: string, ctx: unknown = CTX_ADMIN, over: Record<string, unknown> = {}, handler?: Handler) => {
  const log = await installM37(page, { ...m37Gets(ctx), ...GETS, ...over }, handler);
  await page.goto(path);
  await expect(page.getByTestId("guardian")).toBeVisible();
  return log;
};
/** Enter in a dialog: a reason, then send. */
async function say(page: Page, dialog: string, words: string) {
  await page.getByTestId(`${dialog}-reason`).fill(words);
  await page.getByTestId(`${dialog}-submit`).click();
}

const PAGES: [string, string, unknown][] = [
  ...["", "/soon", "/renewals", "/providers", "/links", "/connections", "/endings", "/queue", "/capacity", "/backups", "/receivers"].map((p): [string, string, unknown] => [`/platform/guardian${p}`, p.slice(1) || (p ? "" : "overview"), CTX_ADMIN]),
  ...["", "/soon", "/renewals", "/links", "/connections", "/endings"].map((p): [string, string, unknown] => [`/workspace/watch${p}`, p.slice(1) || "queue", CTX_EDITOR]),
];
for (const [path, section, ctx] of PAGES) {
  test(`${path} shows its data and never scrolls sideways`, async ({ page }) => {
    await open(page, path, ctx);
    await expect(page.getByTestId("guardian")).toHaveAttribute("data-section", section);
    await expect(page.getByTestId("guardian-tabs").locator('[aria-current="page"]')).toHaveCount(1);
    await expect(page.getByTestId("state").first()).toBeVisible().catch(async () => expect(page.getByTestId("queue-item").first()).toBeVisible());
    for (const width of [1440, 1024, 768, 390]) {
      await page.setViewportSize({ width, height: 900 });
      const over = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
      expect(over, `${path} at ${width}: the page scrolls sideways`).toBeLessThanOrEqual(1);
      if (SHOTS) await page.screenshot({ path: `${SHOTS}/guardian${path.replaceAll("/", "-")}-${width}.png`, fullPage: true });
    }
    await usable(page, path);
  });
}

test("what ends soon says the day, what stops, who renews it and where, and never guesses an end", async ({ page }) => {
  const log = await open(page, "/platform/guardian/soon");
  const first = page.getByTestId("ends-item").first();
  for (const words of ["2027-01-05", "Ends in 3 days", "No real text", "The Super Admin approves again"]) await expect(first).toContainText(words);
  await expect(first.getByRole("link", { name: "Open the page" })).toHaveAttribute("href", "/spending");
  await expect(page.locator('[data-kind="work_exception"]')).toContainText("Ask the platform team");
  await expect(page.getByTestId("ends-unknown")).toContainText("does not say when");
  await page.getByTestId("ends-whose").selectOption("fx-client-a");
  await expect(page.getByTestId("ends-item")).toHaveCount(1);
  await expect(page.getByTestId("ends-item").getByTestId("state")).toHaveClass("badge badge-bad");
  await page.getByTestId("ends-days").selectOption("400");
  await expect.poll(() => log.calls.some((x) => x.path === "guardian/ends-soon" && x.search.includes("days=400"))).toBeTruthy();
});

test("a value nobody could read says not known, a measured zero says zero", async ({ page }) => {
  await open(page, "/platform/guardian/capacity");
  const memory = page.locator('[data-measure="memory_used"]');
  await expect(memory).toContainText("not known");
  await expect(memory.getByTestId("state")).toHaveText("Not known");
  await expect(page.locator('[data-measure="waiting"]')).toContainText("0 runs");
  await expect(page.locator('[data-measure="disk_used"]').getByTestId("state")).toHaveText("Look at it");
});

test("how long events are kept: nothing recorded is without end, a duration is typed by a person and counts later", async ({ page }) => {
  const rec = { days: 400, effective_from: "2027-01-04T09:00:00.000Z", person_name: "Fixture Owner", reason: "Fixture reason", recorded_by: "fx-admin", recorded_at: T };
  let stored: object = KEPT();
  const log = await open(page, "/platform/guardian/capacity", CTX_ADMIN, {}, (x) => {
    if (x.path !== "guardian/event-keeping") return undefined;
    if (x.method === "POST") stored = KEPT({ version: 1, next: { days: 400, from_at: rec.effective_from }, history: [rec] });
    return { status: x.method === "POST" ? 201 : 200, body: stored };
  });
  await expect(page.getByTestId("keeping-now")).toHaveText("Kept without end");
  await expect(page.getByTestId("keeping")).toContainText("1,234 events");
  await page.getByTestId("keeping-change").click();
  const send = page.getByTestId("keeping-dialog-submit");
  await page.getByTestId("keeping-dialog-reason").fill("Fixture reason");
  await page.getByTestId("keeping-person").fill("Fixture Owner");
  await expect(send).toBeDisabled(); // nothing is chosen for the person
  await page.getByTestId("keeping-forever").check();
  await expect(send).toBeDisabled(); // that is so already
  await page.getByTestId("keeping-limited").check();
  await expect(page.getByTestId("keeping-days")).toHaveValue("");
  await page.getByTestId("keeping-days").fill("5");
  await expect(send).toBeDisabled();
  await page.getByTestId("keeping-days").fill("400");
  await send.click();
  await expect(page.getByTestId("keeping-next")).toContainText("400 days");
  await expect(page.getByTestId("keeping-now")).toHaveText("Kept without end"); // it does not count yet
  expect(posts(log.calls, "guardian/event-keeping").map((x) => x.body)).toEqual([{ version: 0, days: 400, person_name: "Fixture Owner", reason: "Fixture reason" }]);
  await page.reload();
  await expect(page.getByTestId("keeping-next")).toBeVisible();
});

test("the three servers: measured values, a worker that is gone, and a server that sends nothing is not known", async ({ page }) => {
  const workers = (text: string, value: number | null, old = false) => measure("workers", value ? "ok" : "critical", value, "alive", { detail: { text }, old });
  const show = (m: unknown[]) => open(page, "/platform/guardian/capacity", CTX_ADMIN, { "guardian/overview": { checks: PASS(), measurements: m, open_alerts: {} } });
  const at = (k: string) => page.locator(`[data-server="${k}"]`);
  await show([measure("memory_used", "ok", 41, "percent"), measure("disk_used", "ok", 30, "percent"), workers("queue workers: core=1 scheduler=1 media=0 (no live poller: media)", 0)]);
  await expect(at("core")).toHaveAttribute("data-state", "ok");
  await expect(at("core")).toContainText("41 %");
  await expect(at("media")).toHaveAttribute("data-state", "critical");
  await expect(at("media")).toContainText("none runs");
  await expect(at("data")).toHaveAttribute("data-state", "unknown");
  await page.unrouteAll();
  await show([measure("memory_used", "unknown", 41, "percent", { old: true }), measure("disk_used", "ok", 30, "percent"), workers("queue workers: core=1 scheduler=1 media=1", 1, true)]);
  await expect(at("core")).toHaveAttribute("data-state", "unknown");
  await expect(at("core")).toContainText("not known");
  await expect(at("media")).toContainText("not known");
});

test("when the checks do not run the page says that what it shows is old", async ({ page }) => {
  await open(page, "/platform/guardian", CTX_ADMIN, { "guardian/overview": { checks: { at: T, every_minutes: 5, failed: 0, running: false }, measurements: [measure("disk_used", "unknown", 40, "percent", { old: true })], open_alerts: {} } });
  await expect(page.getByTestId("checks-state")).toHaveAttribute("data-running", "false");
  await expect(page.getByTestId("checks-state")).toContainText("have not run since");
  await expect(page.getByTestId("measurement")).toContainText("too old");
});

test("the page says whether the watchdog passed its weekly challenge and what the daily look found", async ({ page }) => {
  await open(page, "/platform/guardian", CTX_ADMIN, { "guardian/overview": { checks: PASS(), open_alerts: {}, measurements: [
    measure("watchdog_alive", "ok", 1, "alive", { subject: "watchdog", detail: { text: "It writes its journal." } }),
    measure("watchdog_challenge", "critical", 2, "days", { subject: "watchdog", detail: { text: "It failed its last challenge: a stopped service was not noticed." } }),
    measure("unusual_look", "warning", 1, "figures", { subject: "all", detail: { text: "27 December: 1 of 12 figures unusual. 6 not judged: these clients have less than 14 days." } }),
  ] } });
  const row = (m: string) => page.locator(`[data-testid="measurement"][data-measure="${m}"]`);
  await expect(row("watchdog_alive")).toContainText("Watchdog");
  await expect(row("watchdog_alive")).toContainText("running");
  await expect(row("watchdog_challenge")).toContainText("Watchdog: last weekly challenge");
  await expect(row("watchdog_challenge")).toContainText("a stopped service was not noticed");
  await expect(row("watchdog_challenge")).toHaveAttribute("data-state", "critical");
  await expect(row("unusual_look")).toContainText("Unusual figures of the day");
  await expect(row("unusual_look")).toContainText("6 not judged");
});

test("seen is not solved: the alert stays open after somebody has seen it", async ({ page }) => {
  let seen = false;
  const log = await open(page, "/platform/guardian", CTX_ADMIN, {}, (c) => {
    if (c.path === `guardian/alerts/${ALERT.alert_id}/seen`) return (seen = true), { body: { ...ALERT, seen_by: "fx-admin", seen_at: T, events: [] } };
    if (c.path === "guardian/alerts") return { body: { items: [seen ? { ...ALERT, seen_by: "fx-admin", seen_at: T } : ALERT] } };
    return undefined;
  });
  await page.getByTestId("alert-seen").focus();
  await page.keyboard.press("Enter");
  await expect(page.getByTestId("alert-done")).toContainText("stays open");
  await expect(page.getByTestId("alert")).toContainText("seen by fx-admin");
  await expect(page.getByTestId("alert-seen")).toHaveCount(0);
  expect(posts(log.calls, `guardian/alerts/${ALERT.alert_id}/seen`)).toHaveLength(1);
});

test("a renewal is recorded with its new end and its proof, and a refused one stays open in the dialog", async ({ page }) => {
  let refuse = true;
  const path = `guardian/renewals/${RENEWAL.asset_id}/renew`;
  const log = await open(page, "/platform/guardian/renewals", CTX_ADMIN, {}, (c) => (c.path === path ? (refuse ? ((refuse = false), err(409, "VERSION_CONFLICT", "changed meanwhile")) : { body: { ...RENEWAL, status: "ok", version: 4 } }) : undefined));
  await expect(page.getByTestId("renewal")).toContainText("Stops now: all work");
  await expect(page.getByTestId("renewal-missing")).toContainText("Certificate of the application");
  await page.getByTestId("renewal-renew").click();
  await page.getByTestId("renew-dialog-reason").fill("Fixture invoice of the registrar");
  await expect(page.getByTestId("renew-dialog-submit")).toBeDisabled(); // no date yet
  await page.getByTestId("end-day").fill("2027-12-20");
  await page.getByTestId("renew-dialog-submit").click();
  await expect(page.getByTestId("renew-error")).toBeVisible();
  await expect(page.getByTestId("renewal-done")).toHaveCount(0);
  await page.getByTestId("renew-dialog-submit").click();
  await expect(page.getByTestId("renewal-done")).toContainText("Recorded for fixture.example");
  expect(posts(log.calls, path)[1].body).toMatchObject({ version: 3, end_known: "date", ends_on: "2027-12-20", proof: "Fixture invoice of the registrar" });
});

test("providers: another model than the ordered one is said, and no name is never good", async ({ page }) => {
  await open(page, "/platform/guardian/providers", CTX_ADMIN, {});
  const m = page.getByTestId("served-model");
  await expect(m).toHaveCount(3);
  await expect(m.nth(0).getByTestId("state")).toHaveText("As ordered");
  await expect(m.nth(1).getByTestId("state")).toHaveText("Another model");
  await expect(m.nth(1)).toContainText("The answer names fixture-model-c");
  await expect(m.nth(2).getByTestId("state")).toHaveText("Not named");
});

test("balances: unknown is never good, and a stated balance needs an amount, a name and a proof", async ({ page }) => {
  const log = await open(page, "/platform/guardian/providers", CTX_ADMIN, {}, (c) => (c.path === "guardian/balances" && c.method === "POST" ? { body: { provider_id: "openai", unit: "usd_micro", amount: 12_500_000, as_of: T, person_name: "Fixture Owner", proof: "account page", recorded_by: "fx-admin", recorded_at: T } } : undefined));
  const openai = page.locator('[data-provider="openai"]');
  await expect(openai.getByTestId("state")).toHaveText("Not known");
  await expect(page.locator('[data-provider="heygen"]').getByTestId("state")).toHaveText("Good");
  await expect(page.getByTestId("provider-error")).toContainText("It was not tried again.");
  await expect(page.getByTestId("provider-error")).toContainText("A person must settle it.");
  await openai.getByTestId("balance-state").click();
  await page.getByTestId("balance-dialog-reason").fill("Page of the account");
  await page.getByTestId("balance-amount").fill("about ten");
  await page.getByTestId("balance-name").fill("Fixture Owner");
  await expect(page.getByTestId("balance-dialog-submit")).toBeDisabled();
  await page.getByTestId("balance-amount").fill("12.50");
  await page.getByTestId("balance-dialog-submit").click();
  await expect(page.getByTestId("balance-done")).toContainText("Recorded for OpenAI");
  expect(posts(log.calls, "guardian/balances")[0].body).toMatchObject({ provider_id: "openai", amount: 12_500_000, person_name: "Fixture Owner", proof: "Page of the account" });
});

test("a balance is read from the provider by a person: refused with its reason while reading is off, then stored with its time", async ({ page }) => {
  await open(page, "/platform/guardian/providers", CTX_ADMIN);
  await expect(page.getByTestId("read-balance-last")).toHaveText("ElevenLabs: not read yet.");
  await expect(page.getByTestId("read-balance")).toBeDisabled();
  await expect(page.getByTestId("read-balance-why")).toContainText("switched off");
  await expect(page.getByTestId("read-balance-why").getByRole("link")).toHaveAttribute("href", "/avatar-studio/lists");

  const on = { ...CATALOGUE, switch: { ...CATALOGUE.switch, on: true } };
  let asked = 0;
  const read = { ...on, credits: { allowed: 131_000, used: 2_500, held: 500, spent_since: 0, left: 128_000, read_at: T } };
  const log = await open(page, "/platform/guardian/providers", CTX_ADMIN, {}, (c) => {
    if (c.path === "studio/catalogue") return { body: asked > 1 ? read : on };
    if (c.path !== "studio/catalogue/credits" || c.method !== "POST") return undefined;
    asked += 1;
    return asked === 1 ? err(502, "BALANCE_NOT_READ", "The balance was not read: the provider did not answer. What was read before stays.") : { body: read };
  });
  await page.getByTestId("read-balance").click();
  await expect(page.getByTestId("read-balance-error")).toContainText("What was read before stays.");
  await expect(page.getByTestId("read-balance-last")).toHaveText("ElevenLabs: not read yet.");
  await page.getByTestId("read-balance").click();
  await expect(page.getByTestId("read-balance-done")).toContainText("read and stored");
  await expect(page.getByTestId("read-balance-last")).toContainText("128,000 credits left of 131,000 credits");
  expect(posts(log.calls, "studio/catalogue/credits")).toHaveLength(2);
  await page.reload();
  await expect(page.getByTestId("read-balance-last")).toContainText("128,000 credits left");
});

test("links: with checks switched off nothing counts as checked and the button says why", async ({ page }) => {
  await open(page, "/workspace/watch/links", CTX_EDITOR);
  await expect(page.getByTestId("links-off")).toContainText("posts with a link wait");
  await expect(page.getByTestId("link").getByTestId("state")).toHaveText("Not checked");
  await expect(page.getByTestId("link-check")).toBeDisabled();
});

test("links: what a page says to search engines stands next to the link and does not stop it", async ({ page }) => {
  const link = (url: string, search: unknown) => ({ ...LINK, url, state: "healthy", may_be_published: true, reason: null, search });
  await open(page, "/workspace/watch/links", CTX_EDITOR, { "guardian/links": { checks_enabled: true, items: [
    link("https://fixture.example/a", { state: "warning", points: ["it has no title", "it names another page as the original (https://fixture.example/b)"], robots_read: false, read_at: T }),
    link("https://fixture.example/b", { state: "ok", points: [], robots_read: true, read_at: T }),
    link("https://fixture.example/c", { state: "unknown", points: [], robots_read: true, read_at: T })] } });
  const said = page.getByTestId("link-search");
  await expect(said.nth(0)).toHaveText("Search engines: it has no title; it names another page as the original (https://fixture.example/b). The file robots.txt could not be read.");
  await expect(said.nth(1)).toHaveText("Search engines: nothing on this page keeps them away.");
  await expect(said.nth(2)).toContainText("not known now");
  await expect(page.getByTestId("link").first().getByTestId("state")).toHaveText("Works");
  await usable(page, "links, search engines");
});

test("links: what stands on the page, what stops a real post and what nobody could see", async ({ page }) => {
  const notice = "This page belongs to a made up shop.";
  const link = (url: string, content: unknown) => ({ ...LINK, url, state: "healthy", may_be_published: true, reason: null, content: { ...LINK.content, look_sha256: "c".repeat(64), ...(content as object) } });
  await open(page, "/workspace/watch/links", CTX_EDITOR, { "guardian/links": { checks_enabled: true, items: [
    link("https://fixture.example/a", { state: "hold", notice: { words: notice, found: "hidden" }, sha256: "a".repeat(64), read_at: T,
      holds: [{ code: "PAGE_NOTICE_MISSING", text: "the registered notice does not stand visibly on the page this piece leads to" }], found: ["A form asks for a payment"], unknown: ["The page runs scripts; what they add or hide was not read"] }),
    link("https://fixture.example/b", { state: "ok", notice: { words: notice, found: "visible" }, sha256: "b".repeat(64), read_at: T, holds: [], found: ["No button and no link leads to another registered page"], unknown: [] })] } });
  const said = page.getByTestId("link-content");
  await expect(said.nth(0)).toContainText("Real posts wait");
  await expect(said.nth(0).getByTestId("link-notice")).toContainText("visitors do not see it");
  await expect(said.nth(0).getByTestId("link-hold")).toHaveText("A real post waits: the registered notice does not stand visibly on the page this piece leads to.");
  await said.nth(0).locator("summary").click();
  await expect(said.nth(0)).toContainText("A form asks for a payment");
  await expect(said.nth(0).getByTestId("link-unknown")).toHaveText("Not known: The page runs scripts; what they add or hide was not read");
  await expect(said.nth(0)).toContainText("a".repeat(64));
  await expect(said.nth(1)).toContainText("Page read");
  await expect(said.nth(1).getByTestId("link-hold")).toHaveCount(0);
  await usable(page, "links, what stands on the page");
});

test("connectors: without a record nothing runs; one administrator records it, another one approves it, one is enough to stop it", async ({ page }) => {
  const on = CONN({ connector_id: "knowledge_website_fetch", label: "Pages of websites", state: "approved", counts: { ...ENTRY, decision: "APPROVED", decided_person: "Second Fixture", decided_reason: "read the terms", decided_by: "fx-second", decided_at: T } });
  const own = CONN({ connector_id: "knowledge_public_api", label: "Public interfaces", state: "waiting", waits: ENTRY, you_may_decide: false });
  const list = { items: [...(GETS["guardian/connectors"] as { items: object[] }).items, on, own] };
  const log = await open(page, "/platform/guardian/providers", CTX_ADMIN, { "guardian/connectors": list }, (c) => (c.method === "POST" && c.path.startsWith("guardian/connectors/") ? { body: on } : undefined));
  const row = (key: string) => page.locator(`[data-connector="${key}"]`);
  await expect(row("knowledge_rss")).toContainText("It does not run: nobody recorded what it may do.");
  await expect(row("knowledge_website_fetch").getByTestId("connector-counts")).toContainText("May read data: Made up data of a fixture. Until 30 Jun 2027.");
  await expect(row("knowledge_public_api")).toContainText("Another administrator decides.");
  await row("knowledge_rss").getByTestId("connector-record").click();
  await page.getByTestId("connector-what").fill("Headlines of public feeds.");
  await page.getByTestId("connector-url").fill("https://terms.example/feeds");
  await page.getByTestId("connector-read").fill("2026-12-20");
  await page.getByTestId("connector-until").fill("2027-06-30");
  await page.getByTestId("connector-name").fill("Fixture Owner");
  await say(page, "connector-dialog", "Allowed with the name of the source.");
  await expect(page.getByTestId("connector-dialog")).toHaveCount(0);
  await row("youtube").getByTestId("connector-approve").click();
  await page.getByTestId("connector-decide-name").fill("Second Fixture");
  await say(page, "connector-decide", "I read the terms too");
  await expect(page.getByTestId("connector-decide")).toHaveCount(0);
  await row("knowledge_website_fetch").getByTestId("connector-stop").click();
  await page.getByTestId("connector-decide-name").fill("Second Fixture");
  await say(page, "connector-decide", "The terms changed");
  await expect.poll(() => log.calls.filter((c) => c.method === "POST").map((c) => [c.path, c.body])).toEqual([
    ["guardian/connectors/knowledge_rss/records", { may: ["read"], what: "Headlines of public feeds.", terms_url: "https://terms.example/feeds", terms_read_on: "2026-12-20", terms: "Allowed with the name of the source.", until: "2027-06-30", person_name: "Fixture Owner" }],
    ["guardian/connectors/youtube/review", { record_id: ENTRY.record_id, approve: true, person_name: "Second Fixture", reason: "I read the terms too" }],
    ["guardian/connectors/knowledge_website_fetch/stop", { person_name: "Second Fixture", reason: "The terms changed" }]]);
});

test("links: a person records the look at a page on a phone, and another one approves it", async ({ page }) => {
  const look = { entry_id: "00000000-0000-4000-8000-0000000000e1", state: "waiting", looked_by: "fx-other", approved_by: null, looked_on: "2026-12-27", device: "Made up phone", notice: "seen", touch: "too_small", form: "no_form", thanks: "no_form", remark: null };
  const link = (url: string, content: object) => ({ ...LINK, url, state: "healthy", may_be_published: true, reason: null, content: { ...LINK.content, state: "hold", look_sha256: "c".repeat(64), ...content } });
  const log = await open(page, "/workspace/watch/links", CTX_EDITOR, { "guardian/links": { checks_enabled: true, items: [link("https://fixture.example/a", {}), link("https://fixture.example/b", { look }), link("https://fixture.example/c", { look: { ...look, state: "out_of_date" } }), link("https://fixture.example/d", { look_sha256: null })] } });
  const at = page.getByTestId("page-look");
  await expect(at.nth(0)).toContainText("Not looked at by a person.");
  await expect(at.nth(1)).toContainText("It counts after another person approved it.");
  await expect(at.nth(1).getByTestId("page-look-record")).toContainText("Buttons and fields: No, too small or too close together.");
  await expect(at.nth(2)).toContainText("The page changed since a person looked at it.");
  await expect(at.nth(3)).toContainText("Check the link first");
  await at.nth(0).getByTestId("page-look-open").click();
  await page.getByTestId("page-look-on").fill("2026-12-27");
  await page.getByTestId("page-look-device").fill("Made up phone, browser");
  await page.getByTestId("page-look-says-notice").selectOption("seen");
  await page.getByTestId("page-look-says-touch").selectOption("easy");
  await page.getByTestId("page-look-says-form").selectOption("refuses_wrong_input");
  await page.getByTestId("page-look-says-thanks").selectOption("no_form");
  await expect(page.getByTestId("page-look-save")).toBeDisabled();
  await page.getByTestId("page-look-says-thanks").selectOption("appears");
  await page.getByTestId("page-look-save").click();
  await expect.poll(() => log.calls.filter((c) => c.method === "POST" && c.path === "registries/page_look/entries").map((c) => c.body)).toEqual([{
    subject_key: "https://fixture.example/a", action: "RECORD", brand_id: "fx-brand-a", note: null,
    value: { looked_on: "2026-12-27", page_sha256: "c".repeat(64), device: "Made up phone, browser", notice: "seen", touch: "easy", form: "refuses_wrong_input", thanks: "appears" } }]);
});

test("connections: the Super Admin sees whose requests were refused, a client never asks for it", async ({ page }) => {
  await open(page, "/platform/guardian/connections");
  await expect(page.getByTestId("refused")).toHaveAttribute("data-sort", "outside");
  await expect(page.getByTestId("refused")).toContainText("fx-editor");
  await expect(page.getByTestId("refused")).toContainText("7 requests");
  await expect(page.getByTestId("refused")).toContainText("aimed at fx-client-b · wanted to see: clients");
  const asked: string[] = [];
  page.on("request", (q) => { if (q.url().includes("refused-requests")) asked.push(q.url()); });
  await page.goto("/workspace/watch/connections");
  await expect(page.getByTestId("connection").first()).toBeVisible();
  await expect(page.getByTestId("refused")).toHaveCount(0);
  expect(asked).toEqual([]);
});

test("connections: a lost account says that its posts wait and leads to where it is disconnected", async ({ page }) => {
  await open(page, "/workspace/watch/connections", CTX_EDITOR);
  await expect(page.getByTestId("connection")).toContainText("Its posts wait.");
  await expect(page.getByTestId("connection-open")).toHaveAttribute("href", "/workspace?tab=connections");
});

test("ended rights: one person reports, the same person cannot confirm, the page takes nothing down itself", async ({ page }) => {
  let item: Record<string, unknown> = ENDED;
  const log = await open(page, "/platform/guardian/endings", CTX_ADMIN, {}, (c) => {
    if (c.path === `guardian/endings/${ENDED.item_id}/report`) return { body: (item = { ...ENDED, state: "reported", outcome: "taken_down", report_note: "Removed on the channel", observed_at: T, reported_by: "fx-admin" }) };
    if (c.path === `guardian/endings/${ENDED.item_id}/confirm`) return err(409, "SECOND_PERSON_REQUIRED", "another person");
    if (c.path === "guardian/endings") return { body: { ...(GETS["guardian/endings"] as object), items: [item] } };
    return undefined;
  });
  await expect(page.getByTestId("sweep-off")).toContainText("can be incomplete");
  await expect(page.getByTestId("ending-waiting")).toContainText("Ask for a new one");
  await page.getByTestId("ending-report").click();
  await say(page, "ending-dialog", "Removed on the channel");
  await expect(page.getByTestId("ending-done")).toContainText("Another person has to confirm");
  await expect(page.getByTestId("ending")).toHaveAttribute("data-state", "reported");
  expect(posts(log.calls, `guardian/endings/${ENDED.item_id}/report`)[0].body).toMatchObject({ tenant_id: "fx-client-a", outcome: "taken_down", note: "Removed on the channel" });
  await page.getByTestId("ending-confirm").click();
  await expect(page.getByTestId("ending-error")).toContainText("Another person has to confirm this");
  await expect(page.getByTestId("ending")).toHaveAttribute("data-state", "reported");
});

test("orders without a known outcome: only who may settle one is asked, with an amount and evidence, once", async ({ page }) => {
  const path = `guardian/open-orders/${LOST.request_id}/settle`;
  let settled = false;
  const log = await open(page, "/platform/guardian/providers", CTX_ADMIN, {}, (c) => {
    if (c.path === path) { settled = true; return { body: { request_id: LOST.request_id, settled: true, charged_micro_usd: 1_250_000 } }; }
    return c.path === "guardian/open-orders" && settled ? { body: { answer_limit_minutes: 15, items: [] } } : undefined;
  });
  await expect(page.getByTestId("open-order")).toHaveCount(2);
  await expect(page.getByTestId("open-order-settle")).toHaveCount(1);
  await expect(page.getByTestId("open-order").nth(1)).toContainText("A billing approver of this client settles it.");
  for (const width of [390, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    await page.getByTestId("open-order-settle").click();
    await page.getByTestId("settle-yes").check();
    await page.getByTestId("settle-usd").fill("much");
    await page.getByTestId("settle-dialog-reason").fill("Invoice of December, line 7");
    await expect(page.getByTestId("settle-dialog-submit")).toBeDisabled();
    if (SHOTS) await page.screenshot({ path: `${SHOTS}/open-order-${width}.png` });
    if (width === 390) await page.keyboard.press("Escape");
  }
  await page.getByTestId("settle-usd").fill("1.25");
  await page.getByTestId("settle-dialog-submit").click();
  await expect(page.getByTestId("settle-done")).toContainText("The cost is recorded.");
  await expect(page.getByTestId("open-order")).toHaveCount(0);
  expect(posts(log.calls, path).map((c) => c.body)).toEqual([{ tenant_id: "platform-operator", charged_usd: "1.25", evidence: "Invoice of December, line 7" }]);
});

test("queue: a run that counts as running and does not move is not shown as work", async ({ page }) => {
  await open(page, "/platform/guardian/queue", CTX_ADMIN, { "guardian/queue": { items: [{ ...QUEUED, status: "running", why: null, why_text: null, started_at: T, no_progress_since: T }], running: 1, waiting: 0, limits: { places: 4, kept_for_urgent: 1 } } });
  await expect(page.getByTestId("queue-still")).toContainText("No progress since");
  await expect(page.getByTestId("queue-item")).not.toContainText("At work");
});

test("queue: a client's team sees why work waits and may not take the places kept for urgent work", async ({ page }) => {
  const path = `guardian/queue/${QUEUED.run_id}/priority`;
  const log = await open(page, "/workspace/watch", CTX_EDITOR, {}, (c) => (c.path === path ? { body: { run_id: QUEUED.run_id, priority: 1, priority_name: "Next" } } : undefined));
  await expect(page.getByTestId("queue-item")).toContainText("This client uses its share");
  await page.getByTestId("queue-move").click();
  await expect(page.getByTestId("priority-0")).toHaveCount(0);
  await say(page, "priority-dialog", "A person waits for it");
  await expect(page.getByTestId("queue-done")).toContainText("Fixture automation: Next.");
  expect(posts(log.calls, path)[0].body).toEqual({ tenant_id: "fx-client-a", priority: 1, reason: "A person waits for it" });
});

test("alert receivers: only names of settings are asked, a new receiver is off, and a test that was not sent is no success", async ({ page }) => {
  const log = await open(page, "/platform/guardian/receivers", CTX_ADMIN, {}, (c) => {
    if (c.path === `guardian/receivers/${RECEIVER.receiver_id}/test`) return { body: { result: "not_sent", code: "DELIVERY_OFF", receipt: null, stand_in: false, at: null } };
    if (c.path === "guardian/receivers" && c.method === "POST") return { body: { ...RECEIVER, name: "Fixture second phone" } };
    return undefined;
  });
  await expect(page.getByTestId("delivery-off")).toBeVisible();
  await page.getByRole("button", { name: "Send a test" }).click();
  await expect(page.getByTestId("receiver-error")).toContainText("switched off on this server");
  await page.getByTestId("receiver-add").click();
  await say(page, "receiver-dialog", "Fixture second phone");
  await expect(page.getByTestId("receiver-done")).toContainText("still off");
  expect(posts(log.calls, "guardian/receivers")[0].body).toEqual({ kind: "telegram", name: "Fixture second phone", secret_name: "BN_ALERT_SENDER", target_name: "BN_ALERT_CHAT", min_severity: "critical", step: 1, after_minutes: null });
});

test("alert receivers: a second person is told when nobody answers, and a message that did not arrive is shown", async ({ page }) => {
  const list = { delivery_enabled: true, items: [RECEIVER] as unknown[] };
  const log = await open(page, "/platform/guardian/receivers", CTX_ADMIN, { "guardian/receivers": list }, (c) => {
    if (c.path === "guardian/receivers" && c.method === "POST") { list.items = [RECEIVER, SECOND]; return { body: { ...SECOND, enabled: false } }; }
    if (c.path === `guardian/receivers/${SECOND.receiver_id}`) return { body: { ...SECOND, after_minutes: 60, version: 3 } };
    return undefined;
  });
  await expect(page.getByTestId("no-second-step")).toBeVisible();
  await page.getByTestId("receiver-add").click();
  await page.getByLabel("When it is told").selectOption("2");
  await say(page, "receiver-dialog", "Fixture second person");
  await expect(page.getByTestId("receiver-done")).toContainText("still off");
  expect(posts(log.calls, "guardian/receivers")[0].body).toEqual({ kind: "telegram", name: "Fixture second person", secret_name: "BN_ALERT_SENDER", target_name: "BN_ALERT_CHAT_SECOND", min_severity: "critical", step: 2, after_minutes: 30 });
  const row = page.getByTestId("receiver").nth(1);
  await expect(row.getByTestId("receiver-step")).toHaveText("Second step: after 30 minutes without an answer");
  await expect(row).toContainText("not delivered (HTTP_500)");
  await expect(page.getByTestId("no-second-step")).toHaveCount(0);
  await row.getByTestId("receiver-wait").selectOption("60");
  await expect(page.getByTestId("receiver-done")).toContainText("after 60 minutes");
  expect(posts(log.calls, `guardian/receivers/${SECOND.receiver_id}`)[0].body).toEqual({ version: 2, enabled: true, min_severity: "critical", after_minutes: 60 });
});

test("backups: nothing found is not known, never good", async ({ page }) => {
  await open(page, "/platform/guardian/backups");
  for (const s of await page.getByTestId("backup-answer").all()) await expect(s).toHaveAttribute("data-state", "unknown");
  await expect(page.getByTestId("guardian-backups")).toContainText("No backup found.");
  await expect(page.getByTestId("copies-missing")).toContainText("a public key, an approved destination");
});

test("backups: an encrypted copy says where it lies, who approved that, and that nobody has opened it yet", async ({ page }) => {
  const away = {
    key: { keys: [`age1${"q".repeat(58)}`], recorded_by: "Fixture Owner", recorded_at: T }, sending: false, problem: null,
    destination: { n: 2, kind: "s3", address: "https://store.fixture.example/copies", region: "eu-central-1", keep_days: 90, approved_by: "Fixture Owner", approved_at: T, reason: "Fixture reason" },
    copies: [{ name: "20261228T010203Z", sha256: "0".repeat(64), bytes: 1_200_000_000, holds: [{ file: "brain_nexus.dump", bytes: 1_100_000_000 }], revision: null, made_at: T, sent_at: T, sent_to: 2, keep_until: T, looked_at: T, found: false, returned_at: null, returned_ok: null }],
  };
  await open(page, "/platform/guardian/backups", CTX_ADMIN, { "guardian/backups": { ...(GETS["guardian/backups"] as object), away } });
  await expect(page.getByTestId("copies-missing")).toContainText("the switch for sending");
  const copy = page.getByTestId("backup-copy");
  await expect(copy).toContainText("1.20 GB");
  await expect(copy).toContainText("Not found, or changed");
  await expect(copy).toContainText("Nobody has opened it again yet.");
  await expect(page.getByTestId("guardian-copies-away")).toContainText("approved by Fixture Owner");
  await page.setViewportSize({ width: 390, height: 900 });
  await copy.locator("summary").click();
  expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(1);
});

test("a changed plan holds the orders until a person tested the right with two answers and a name", async ({ page }) => {
  let tested = false;
  const log = await open(page, "/platform/guardian/providers", CTX_ADMIN, {}, (c) => {
    if (c.path === "guardian/plans/heygen/test") return (tested = true), { body: { ...CHANGED, state: "tested", orders_wait: false } };
    if (c.path === "guardian/plans") return err(409, "PLAN_UNCHANGED", "on record already");
    if (c.path === "guardian/providers" && tested) return { body: { ...(GETS["guardian/providers"] as object), plans: [PLAN(), { ...CHANGED, state: "tested", orders_wait: false }] } };
    return undefined;
  });
  const at = (p: string) => page.locator(`[data-plan-of="${p}"]`);
  await expect(at("openai")).toHaveAttribute("data-state", "not_recorded");
  await expect(at("openai").getByTestId("plan-test")).toHaveCount(0); // nothing to test yet
  await expect(at("heygen")).toContainText("Orders wait");
  await at("heygen").getByTestId("plan-test").click();
  const send = page.getByTestId("plan-test-dialog-submit");
  await page.getByTestId("plan-test-dialog-reason").fill("the page of the account");
  await page.getByTestId("plan-orders-yes").check();
  await page.getByTestId("plan-test-person").fill("Fixture Owner");
  await expect(send).toBeDisabled(); // one answer is missing
  await page.getByTestId("plan-use-yes").check();
  await send.click();
  await expect(at("heygen")).toHaveAttribute("data-state", "tested");
  expect(posts(log.calls, "guardian/plans/heygen/test").map((c) => c.body)).toEqual([{ record_id: PLAN_ID, orders_included: true, commercial_use: true, person_name: "Fixture Owner", proof: "the page of the account" }]);
  await at("heygen").getByTestId("plan-state").click();
  await page.getByTestId("plan-person").fill("Fixture Owner");
  await page.getByTestId("plan-dialog-reason").fill("the page of the account");
  await page.getByTestId("plan-dialog-submit").click();
  await expect(page.getByTestId("plan-dialog-error")).toBeVisible(); // a refusal stays in the dialog, nothing is reported as done
});

test("a role that may not read gets the reason instead of an empty page", async ({ page }) => {
  await open(page, "/platform/guardian/providers", CTX_ADMIN, {}, (c) => (c.path === "guardian/providers" ? err(403, "ROLE_REQUIRED", "for the platform team") : undefined));
  await expect(page.getByTestId("runway")).toHaveCount(0);
  await expect(page.getByTestId("runway-state")).toBeVisible();
});

test("an evidence run takes what the system recorded, unless somebody types observations", async ({ page }) => {
  const run = { execution_id: "00000000-0000-4000-8000-0000000000a9", status: "AWAITING_APPROVAL", workflow: "W28", spec_workflow_id: "W28", approval_id: null, from_records: true, guardian_status: "NOT_GREEN", p0: [], report: null, payload: null, created_at: T, probed: false, restored: false, recharged: false, applied: false, published: false, synthetic: true };
  // a check is started for a brand of the platform's own organization, by a person of it who may start it (connected-m45-platform-start.spec.ts)
  const own = { brand_id: "fx-own-brand", tenant_id: "platform-operator", name: "Fixture brand", synthetic: true };
  const log = await installM37(page, { ...m37Gets({ ...CTX_ADMIN, roles: ["platform_admin", "publisher"] }), brands: { items: [own], next_cursor: null, synthetic: true }, "clients/platform-operator": { ...client(), tenant_id: "platform-operator", brands: [{ brand_id: own.brand_id, name: own.name, status: "active", settings: {}, version: 1 }] }, "lifecycle/runs": { items: [run], next_cursor: null, synthetic: true } }, (c) => (c.path === "lifecycle/checks" ? { status: 202, body: run } : undefined));
  await page.goto("/lifecycle");
  await expect(page.getByTestId("guardian-basis")).toContainText("had recorded");
  await page.getByTestId("guardian-submit").click();
  await expect.poll(() => posts(log.calls, "lifecycle/checks").length).toBe(1);
  expect(posts(log.calls, "lifecycle/checks")[0].body).toMatchObject({ brand_id: own.brand_id, from_records: true });
  await page.getByText("For technicians").click();
  await page.getByTestId("guardian-observations").fill('{"assets": []}');
  await page.getByTestId("guardian-submit").click();
  await expect.poll(() => posts(log.calls, "lifecycle/checks").length).toBe(2);
  expect(posts(log.calls, "lifecycle/checks")[1].body).toMatchObject({ from_records: false, assets: [] });
});
