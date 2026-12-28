/**
 * Mission 45: registering a page's source and journey, and the results of published pieces. Fixture backend: these tests show
 * what the pages say and send; what counts is decided and tested in the backend.
 */
import { expect, test, type Page } from "@playwright/test";
import { usable } from "./fixtures/a11y";
import { baseFixtures } from "./fixtures/connected-backend";
import { CTX_ADMIN, CTX_EDITOR, CTX_VIEWER, installM37, m37Gets, posts, type Call } from "./fixtures/m37-backend";
import { portalMe } from "./fixtures/m41-backend";

const JOB = "11111111-2222-4333-8444-555555555555";
const PAGE = "https://shop.example/course";
const T = "2026-12-26T09:00:00.000Z";
const SHOTS = process.env.BN_E2E_SHOTS;
const total = (how: string, clicks: number, conversions: number, taken_back = 0) => ({ how, clicks, conversions, taken_back, last_at: null });
const event = (id: string, kind: string, visit: string) => ({ event_id: id, journey: "course", visit, kind, occurred_at: T, recorded_via: "person", practice: false, evidence_ref: `export ${id}` });
const REPORT = {
  brand_id: "fx-brand-1", start: "2026-11-28", end: "2026-12-27", estimates: [
    { how: "reported", state: "estimated", start: "2026-12-28", end: "2027-01-24", value: 12, low: 4, high: 20, from_start: "2026-11-02", from_end: "2026-12-27", results: 24, assumption: "The next four weeks go like the last eight.", text: "About 12 results, probably between 4 and 20. In the last 8 weeks there were 24.", before: { start: "2026-11-30", end: "2026-12-27", value: 11, low: 3, high: 19, came: 22, inside: false } },
    { how: "practice", state: "too_few", start: "2026-12-28", end: "2027-01-24", value: null, low: null, high: null, from_start: "2026-11-02", from_end: "2026-12-27", results: 2, assumption: "The next four weeks go like the last eight.", text: "Too few results for an estimate: 2 in 8 weeks.", before: null },
  ],
  totals: [total("reported", 12, 3, 1), total("by_hand", 2, 1), total("practice", 5, 0)],
  journeys: [
    { journey: "course", name: "Course page", platform: "whatsapp", job_id: JOB, piece: "Three budgeting rules (fixture)", destination: PAGE, source: "shop-site", expires_on: "2027-01-31", practice: false, stopped: null, paths: [{ how: "reported", visits: 9, pages: [{ page: "https://shop.example/lesson", visits: 9 }], moves: [{ came_from: PAGE, page: "https://shop.example/lesson", visits: 8 }], rare: 2 }], helped: [{ how: "reported", results: 1 }], helped_by: [{ how: "reported", journey: "old", name: "Old page", results: 2 }], qualified: [{ how: "reported", definition: "def-2", visits: 4 }, { how: "reported", definition: "def-1", visits: 1 }], figures: [{ ...total("reported", 12, 3, 1), last_at: T }] },
    { journey: "old", name: "Old page", platform: "youtube", job_id: JOB, piece: "Fixture short", destination: PAGE, source: null, expires_on: "2026-12-01", practice: true, stopped: "the journey has ended", paths: [], helped: [], helped_by: [], qualified: [], figures: [] },
  ],
  sources: [{ source: "shop-site", provider: "own-website", provider_account: "shop.example", destination: PAGE, key_ref: "BN_CALLBACK_KEY_SHOP", key_present: false }],
  definitions: [
    { definition: "def-2", label: "Read the page", meaning: "Open for one minute.", recorded_at: T, in_force: true },
    { definition: "def-1", label: "Opened the page", meaning: "Open for ten seconds.", recorded_at: "2026-12-01T09:00:00.000Z", in_force: false },
  ],
  opted_out: 1,
  unknown: {
    reported: 1, by_hand: 1, taken_back: 1,
    items: [
      { result_id: "u-1", recorded_via: "callback", source: "own-website, shop.example", reported_as: "summer-sale", occurred_at: T, evidence_ref: null, taken_back: false },
      { result_id: "u-2", recorded_via: "person", source: "", reported_as: null, occurred_at: T, evidence_ref: "shop export, line 4", taken_back: false },
      { result_id: "u-3", recorded_via: "person", source: "", reported_as: null, occurred_at: T, evidence_ref: "shop export, line 9", taken_back: true },
    ],
  },
  events: [event("e-1", "click", "visit-one"), event("e-2", "click", "visit-two"), event("e-3", "conversion", "visit-two")],
};
const CHOICES = { pieces: [{ job_id: JOB, platform: "whatsapp", title: "Three budgeting rules (fixture)", practice: false, destinations: [PAGE] }], destinations: [PAGE], sources: [{ source: "shop-site", destination: PAGE }], consents: ["website-visitors"] };
const FINDING = { job_id: JOB, run_id: JOB, topic: "Stop loss basics", visits: 40, results: 14, text: "14 of 40 visits from this piece led to a result, 10 of 200 from the other 5 pieces. This was seen together; it does not show that the topic is the reason.", proposal: null };
const LEARNING = {
  brand_id: "fx-brand-1", applied_by_itself: false, rule: "A piece is named when enough was counted. A person proposes, another one approves.",
  groups: [
    { platform: "whatsapp", how: "reported", pieces: 6, visits: 240, results: 24, state: "found", text: "1 of 6 pieces stands out.", findings: [FINDING] },
    { platform: "whatsapp", how: "practice", pieces: 1, visits: 5, results: 0, state: "too_few", text: "Too little to say anything. It takes at least 5 published pieces with visits (there are 1).", findings: [] },
  ],
};

async function analytics(page: Page, ctx: Parameters<typeof m37Gets>[0], report: unknown, handler?: (c: Call) => { body: unknown; status?: number } | undefined) {
  const log = await installM37(page, { ...m37Gets(ctx), brands: baseFixtures().brands, conversions: report, "conversions/choices": CHOICES, "conversions/learning": LEARNING, "result-origins": { brand_id: "fx-brand-1", pieces: [], words: [], found_later: [] }, "analytics/runs": { items: [], next_cursor: null, synthetic: true }, "analytics/proposals": { items: [], next_cursor: null, synthetic: true } }, handler);
  await page.goto("/analytics");
  return log;
}

test("results: reported, by hand and practice stand apart, and a missing key is said", async ({ page }) => {
  const log = await analytics(page, CTX_EDITOR, REPORT);
  await expect(page.locator('[data-testid=journey-total][data-how="reported"]')).toContainText("12 clicks · 3 results · 1 taken back");
  await expect(page.locator('[data-testid=journey-total][data-how="practice"]')).toContainText("Practice, not real");
  const [real, practice] = [page.getByTestId("journey-estimate").nth(0), page.getByTestId("journey-estimate").nth(1)];
  await expect(page.getByTestId("journey-estimates")).toContainText("An estimate, not a result. It is in none of the figures");
  await expect(real).toContainText("28 Dec 2026 to 24 Jan 2027: About 12 results, probably between 4 and 20.");
  await expect(real).toContainText("It assumes: The next four weeks go like the last eight.");
  await expect(real.getByTestId("journey-estimate-before")).toHaveText("Four weeks ago the same rule said 11 (3 to 19). 22 results came: outside that range.");
  await expect(practice).toContainText("Too few results for an estimate");
  await expect(practice).not.toContainText("It assumes");
  const rows = page.getByTestId("journey-row");
  await expect(rows.nth(1)).toContainText("Not counting now: the journey has ended.");
  await expect(page.getByTestId("journey-source")).toContainText("no key named BN_CALLBACK_KEY_SHOP, so nothing is accepted");
  await expect(page.locator('[data-testid=journey-total][data-how="by_hand"]')).toContainText("2 clicks · 1 result"); // the results of unknown origin are not in it
  await expect(rows.nth(0).getByTestId("journey-qualified").nth(0)).toContainText("Reported by the website: 4 qualified visits (Read the page)");
  await expect(rows.nth(0).getByTestId("journey-qualified").nth(1)).toContainText("1 qualified visit (Opened the page, definition recorded 1 Dec 2026"); // never one sum
  await expect(rows.nth(0).getByTestId("journey-helped")).toHaveText("Reported by the website: helped with 1 result that counts for another piece.");
  await expect(rows.nth(0).getByTestId("journey-helped-by")).toHaveText("Reported by the website: before 2 results, the visit also came through “Old page”. They are counted once, here.");
  await expect(rows.nth(1).getByTestId("journey-helped")).toHaveCount(0);
  await expect(page.getByTestId("journey-definition")).toContainText("“Read the page”: Open for one minute.");
  const lost = page.getByTestId("journey-unknown");
  await expect(lost.locator("summary")).toContainText("Origin unknown: 2 results · 1 taken back");
  await lost.locator("summary").click();
  await expect(lost).toContainText("They count for no piece and are in none of the figures above.");
  await expect(lost.getByTestId("journey-unknown-row").nth(0)).toContainText("own-website, shop.example · reported as “summer-sale”");
  await page.getByTestId("journey-days").selectOption("7");
  await expect.poll(() => new Set(log.calls.filter((c) => c.path === "conversions").map((c) => new URLSearchParams(c.search).get("start"))).size).toBe(2);
  for (const width of [1920, 1440, 1366, 768, 390]) {
    await page.setViewportSize({ width, height: 900 });
    const over = await page.getByTestId("journey-results").evaluate((e) => [e.scrollWidth - e.clientWidth, document.documentElement.scrollWidth - window.innerWidth]);
    expect(Math.max(...over)).toBeLessThanOrEqual(1);
    if (SHOTS) await page.getByTestId("journey-results").screenshot({ path: `${SHOTS}/journeys-${width}.png` });
  }
  await expect(page.getByTestId("period-results")).toHaveCount(1); // the results of the period stand once, at the top
  await usable(page, "journeys");
});

test("before anything was counted the page says in one sentence why there is no estimate", async ({ page }) => {
  await analytics(page, CTX_EDITOR, { ...REPORT, estimates: [], journeys: [], events: [] });
  await expect(page.getByTestId("journey-estimates")).toContainText("Estimate for the next four weeks");
  await expect(page.getByTestId("journey-estimate-none")).toHaveText("There is no estimate yet, because no click or result of a published piece has been counted for this brand; it takes eight full weeks of counting with enough results in them.");
  await expect(page.getByTestId("journey-estimates")).not.toContainText("An estimate, not a result");
  await expect(page.getByTestId("journey-estimate")).toHaveCount(0);
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(1);
    if (SHOTS) await page.getByTestId("journey-results").screenshot({ path: `${SHOTS}/no-estimate-${width}.png` });
  }
});

test("the way through the pages is a sum of visits, and never says who came back", async ({ page }) => {
  await analytics(page, CTX_EDITOR, REPORT);
  const path = page.getByTestId("journey-path"); // the second journey has none
  await expect(path.locator("summary")).toHaveText("Reported by the website: 9 visits went on to another page");
  await expect(path.getByTestId("journey-path-page")).toBeHidden();
  await path.locator("summary").click();
  await expect(path.getByTestId("journey-path-page")).toHaveText("shop.example/lesson: 9 visits");
  await expect(path.getByTestId("journey-path-move")).toHaveText("shop.example/course → shop.example/lesson: 8 visits");
  await expect(path).toContainText("2 pages opened by fewer than 5 visits are not listed.");
  await expect(path).toContainText("Whether somebody came back is not known.");
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth), `paths at ${width}`).toBeLessThanOrEqual(1);
    if (SHOTS) await page.getByTestId("journey-row").first().screenshot({ path: `${SHOTS}/journey-path-${width}.png` });
  }
  await usable(page, "the way through the pages");
});

test("a consent covers the pages of a visit only when somebody says so", async ({ page }) => {
  const policy = { brand_id: "fx-brand-1", current: null, versions: [], disabled_platforms: [], next_cursor: null, synthetic: true };
  const log = await installM37(page, { ...m37Gets(CTX_EDITOR), brands: baseFixtures().brands, "brand-policy": policy, "registries/consent/entries": { items: [], next_cursor: null } }, (c) =>
    c.method === "GET" && /polic/.test(c.path) ? { body: policy } : undefined,
  );
  await page.goto("/policy");
  for (const [k, x] of [["subject", "website-visitors"], ["basis", "consent banner"], ["purpose", "measuring results"]]) await page.getByTestId(`registry-${k}`).fill(x);
  await expect(page.getByTestId("registry-consent-pages")).not.toBeChecked();
  await page.getByTestId("registry-submit").click();
  await expect.poll(() => posts(log.calls, "registries/consent/entries").length).toBe(1);
  await page.getByTestId("registry-consent-pages").check();
  await page.getByTestId("registry-submit").click();
  await expect.poll(() => posts(log.calls, "registries/consent/entries").length).toBe(2);
  expect(posts(log.calls, "registries/consent/entries").map((x) => (x.body as { value: unknown }).value)).toEqual([
    { basis: "consent banner", purpose: "measuring results" }, { basis: "consent banner", purpose: "measuring results", pages: true },
  ]);
});

test("by hand: a result belongs to a click that is still open; a person never types the code of a visit", async ({ page }) => {
  const log = await analytics(page, CTX_EDITOR, REPORT, (c) => (c.path === "conversions/events" ? { body: { event_id: JOB, kind: "conversion", counted: true, duplicate: false, practice: false, origin: "known" } } : undefined));
  await page.getByTestId("journey-record").locator("summary").click();
  await page.getByTestId("journey-record-kind").selectOption("conversion");
  await expect(page.getByTestId("journey-record-before").locator("option")).toHaveCount(2); // the second click already has its result
  await page.getByTestId("journey-record-before").selectOption("e-1");
  await page.getByTestId("journey-record-at").fill("2026-12-26T12:00");
  await expect(page.getByTestId("journey-record-go")).toBeDisabled();
  await page.getByTestId("journey-record-evidence").fill("shop export, week 52");
  await page.getByTestId("journey-record-go").click();
  await expect(page.getByTestId("journey-record-done")).toContainText("Recorded and counted once.");
  expect(posts(log.calls, "conversions/events")[0].body).toMatchObject({ journey: "course", visit: "visit-one", kind: "conversion", evidence_ref: "shop export, week 52", reverses: null });
});

test("a visitor who does not want to be measured: said once, stored by a person for one visit, shown as a number only", async ({ page }) => {
  const log = await analytics(page, CTX_EDITOR, REPORT, (c) => (c.method === "POST" && c.path === "conversions/events" ? { body: { event_id: "o-1", kind: "opt_out", counted: false, duplicate: false, practice: false, origin: "known" } } : undefined));
  await expect(page.getByTestId("journey-opted-out")).toHaveText("1 visit asked not to be measured in this period. It is in none of the figures.");
  await page.getByTestId("journey-record").locator("summary").click();
  await page.getByTestId("journey-record-kind").selectOption("opt_out");
  await expect(page.getByTestId("journey-record-before").locator("option")).toHaveCount(3); // both visits, also the one with a result
  await page.getByTestId("journey-record-at").fill("2026-12-27T10:00");
  await page.getByTestId("journey-record-evidence").fill("letter of 27 December");
  await expect(page.getByTestId("journey-record-go")).toBeDisabled(); // not before a visit is chosen
  await page.getByTestId("journey-record-before").selectOption("e-2");
  await page.getByTestId("journey-record-go").click();
  await expect(page.getByTestId("journey-record-done")).toContainText("in no figure any more");
  expect(posts(log.calls, "conversions/events")[0].body).toMatchObject({ kind: "opt_out", journey: "course", visit: "visit-two", reverses: null, definition: null });
  if (SHOTS) for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 900 });
    await page.getByTestId("journey-results").screenshot({ path: `${SHOTS}/visit-opt-out-${width}.png` });
  }
});

test("by hand: a result of unknown origin names no piece, and a qualified visit names its definition", async ({ page }) => {
  const log = await analytics(page, CTX_EDITOR, REPORT, (c) => {
    if (c.path !== "conversions/events") return undefined;
    const b = c.body as { journey: string | null; kind: string };
    return { body: { event_id: JOB, kind: b.kind, counted: b.journey !== null, duplicate: false, practice: false, origin: b.journey ? "known" : "unknown" } };
  });
  await page.getByTestId("journey-record").locator("summary").click();
  const kind = page.getByTestId("journey-record-kind");
  await kind.selectOption("qualified");
  await expect(kind.locator("option:checked")).toHaveText("Qualified visit: Read the page");
  await page.getByTestId("journey-record-before").selectOption("e-1");
  await page.getByTestId("journey-record-at").fill("2026-12-26T12:00");
  await page.getByTestId("journey-record-evidence").fill("site report");
  await page.getByTestId("journey-record-go").click();
  await expect(page.getByTestId("journey-record-done")).toContainText("Recorded and counted once.");
  await page.getByTestId("journey-record-journey").selectOption({ label: "Nobody knows which piece" });
  await expect(kind.locator("option")).toHaveText(["Result", "Result taken back"]);
  await kind.selectOption("reversal");
  await expect(page.getByTestId("journey-record-before").locator("option")).toHaveCount(2); // the one recorded by a person that still stands
  await kind.selectOption("conversion");
  await expect(page.getByTestId("journey-record-before")).toHaveCount(0);
  await page.getByTestId("journey-record-at").fill("2026-12-26T12:00");
  await page.getByTestId("journey-record-evidence").fill("shop export, line 12");
  await page.getByTestId("journey-record-go").click();
  await expect(page.getByTestId("journey-record-done")).toContainText("It counts for no piece.");
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth), `recording at ${width}`).toBeLessThanOrEqual(1);
    if (SHOTS) await page.getByTestId("journey-record").screenshot({ path: `${SHOTS}/journey-record-${width}.png` });
  }
  expect(posts(log.calls, "conversions/events").map((c) => c.body)).toMatchObject([
    { journey: "course", visit: "visit-one", kind: "qualified", definition: "def-2" }, { journey: null, visit: null, kind: "conversion", definition: null, reverses: null }]);
});

test("what a qualified visit is: recorded in words, with a fixed subject", async ({ page }) => {
  const policy = { brand_id: "fx-brand-1", current: null, versions: [], disabled_platforms: [], next_cursor: null, synthetic: true };
  const log = await installM37(page, { ...m37Gets(CTX_EDITOR), brands: baseFixtures().brands, "registries/consent/entries": { items: [], next_cursor: null }, "registries/visit_rule/entries": { items: [], next_cursor: null } }, (c) =>
    c.method === "GET" && /polic/.test(c.path) ? { body: policy } : c.method === "POST" && c.path === "registries/visit_rule/entries"
      ? { status: 201, body: { entry_id: JOB, registry: "visit_rule", subject_key: "qualified-visit", action: "RECORD", value: {}, note: null, author_id: "fx-editor", author_role: "publisher", synthetic: false, entry_sha256: "a".repeat(64), created_at: T, review: null, current: true, status: "PENDING_REVIEW", published: false } } : undefined);
  await page.goto("/policy");
  await page.getByTestId("registry-tab-visit_rule").click();
  await expect(page.getByTestId("registry-subject")).toHaveValue("qualified-visit");
  await page.getByTestId("registry-title").fill("Read the page");
  await page.getByTestId("registry-counts").fill("short");
  await expect(page.getByTestId("registry-submit")).toBeDisabled();
  await page.getByTestId("registry-counts").fill("Open for one minute.");
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth), `definition at ${width}`).toBeLessThanOrEqual(1);
    if (SHOTS) await page.getByTestId("registries-panel").screenshot({ path: `${SHOTS}/visit-rule-${width}.png` });
  }
  await page.getByTestId("registry-submit").click();
  await expect(page.getByTestId("registry-recorded")).toContainText("check of another approver");
  expect(posts(log.calls, "registries/visit_rule/entries")[0].body).toMatchObject({ subject_key: "qualified-visit", action: "RECORD", value: { label: "Read the page", meaning: "Open for one minute." } });
});

test("what the results suggest is proposed by a person, stored, and says that nothing changes yet", async ({ page }) => {
  let stored = false;
  const log = await analytics(page, CTX_EDITOR, REPORT, (c) => {
    if (c.path !== "conversions/learning") return undefined;
    if (c.method === "POST") {
      stored = true;
      return { body: { proposal_id: JOB, status: "PROPOSED" } };
    }
    return { body: stored ? { ...LEARNING, groups: [{ ...LEARNING.groups[0], findings: [{ ...FINDING, proposal: { proposal_id: JOB, status: "PROPOSED" } }] }, LEARNING.groups[1]] } : LEARNING };
  });
  const groups = page.getByTestId("journey-learning-group");
  await expect(groups.nth(0)).toContainText("does not show that the topic is the reason");
  await expect(groups.nth(1)).toContainText("Too little to say anything.");
  await expect(groups.nth(1).getByRole("button")).toHaveCount(0);
  await page.getByTestId("journey-learning-propose").click();
  await expect(page.getByTestId("journey-learning-done")).toContainText("Nothing changes before another person approves it.");
  await expect(page.getByTestId("journey-learning-status")).toContainText("Proposal: proposed.");
  expect(posts(log.calls, "conversions/learning")[0].body).toEqual({ brand_id: "fx-brand-1", job_id: JOB, how: "reported" });
});

test("nothing registered: the page says what a journey is; a client viewer gets no form", async ({ page }) => {
  await analytics(page, CTX_EDITOR, { ...REPORT, journeys: [], sources: [], events: [], definitions: [], unknown: { reported: 0, by_hand: 0, taken_back: 0, items: [] }, totals: [total("reported", 0, 0), total("by_hand", 0, 0), total("practice", 0, 0)] });
  await expect(page.getByTestId("journey-empty")).toContainText("No journey is registered.");
  await expect(page.getByTestId("journey-unknown")).toHaveCount(0);
  await expect(page.getByTestId("journey-definition")).toContainText("so none is counted");
  await page.getByTestId("journey-record").locator("summary").click(); // without a journey only a result of unknown origin can be recorded
  await expect(page.getByTestId("journey-record-journey").locator("option")).toHaveText(["Choose a journey", "Nobody knows which piece"]);
  await page.unrouteAll({ behavior: "ignoreErrors" });
  await analytics(page, CTX_VIEWER, REPORT);
  await expect(page.getByTestId("journey-record-go")).toHaveCount(0);
  await expect(page.getByTestId("journey-learning-propose")).toHaveCount(0);
});

test("a journey is put together from what is published and registered", async ({ page }) => {
  const policy = { brand_id: "fx-brand-1", current: null, versions: [], disabled_platforms: [], next_cursor: null, synthetic: true };
  const log = await installM37(page, { ...m37Gets(CTX_EDITOR), brands: baseFixtures().brands, "conversions/choices": CHOICES, "brand-policy": policy, "registries/consent/entries": { items: [], next_cursor: null }, "registries/journey/entries": { items: [], next_cursor: null } }, (c) =>
    c.method === "GET" && /polic/.test(c.path) ? { body: policy } : c.method === "POST" && c.path === "registries/journey/entries"
      ? { status: 201, body: { entry_id: JOB, registry: "journey", subject_key: "course", action: "RECORD", value: {}, note: null, author_id: "fx-editor", author_role: "publisher", synthetic: false, entry_sha256: "a".repeat(64), created_at: T, review: null, current: true, status: "PENDING_REVIEW", published: false } } : undefined);
  await page.goto("/policy");
  await page.getByTestId("registry-tab-journey").click();
  await page.getByTestId("registry-subject").fill("course");
  await page.getByTestId("registry-title").fill("Course page");
  await page.getByTestId("registry-jobId").selectOption(JOB);
  await page.getByTestId("registry-destination").selectOption(PAGE);
  await page.getByTestId("registry-source").selectOption("shop-site");
  await expect(page.getByTestId("registry-submit")).toBeDisabled();
  await page.getByTestId("registry-consent").selectOption("website-visitors");
  await page.getByTestId("registry-expiresOn").fill("2027-01-31");
  await page.getByTestId("registry-submit").click();
  await expect(page.getByTestId("registry-recorded")).toContainText("check of another approver");
  expect(posts(log.calls, "registries/journey/entries")[0].body).toMatchObject({ subject_key: "course", action: "RECORD", value: { name: "Course page", job_id: JOB, destination: PAGE, source: "shop-site", consent: "website-visitors", expires_on: "2027-01-31" } });
});

test("a registered page says what depends on it before somebody revokes it", async ({ page }) => {
  const policy = { brand_id: "fx-brand-1", current: null, versions: [], disabled_platforms: [], next_cursor: null, synthetic: true };
  const entry = (id: string, subject: string, used_by: unknown) => ({
    entry_id: id, registry: "destination", subject_key: subject, action: "RECORD", value: { regulated: false }, note: null, author_id: "fx-editor", author_role: "publisher", synthetic: false, entry_sha256: "a".repeat(64),
    created_at: T, review: { decision: "APPROVED", reviewer_id: "fx-approver", reviewed_at: T }, current: used_by !== null, status: used_by === null ? "SUPERSEDED" : "ACTIVE", published: false, used_by,
  });
  const items = [entry("e1", PAGE, { published: 2, waiting: 1, journeys: 1, sources: 0 }), entry("e2", "https://shop.example/new", { published: 0, waiting: 0, journeys: 0, sources: 0 }), entry("e3", PAGE, null)];
  await installM37(page, { ...m37Gets(CTX_EDITOR), brands: baseFixtures().brands, "brand-policy": policy, "registries/consent/entries": { items: [], next_cursor: null }, "registries/destination/entries": { items, next_cursor: null } }, (c) =>
    c.method === "GET" && /polic/.test(c.path) ? { body: policy } : undefined,
  );
  await page.goto("/policy");
  await page.getByTestId("registry-tab-destination").click();
  await expect(page.getByTestId("registry-used-by")).toHaveText(["Used by: 2 published, 1 waiting to be published, 1 journey", "Not used yet"]);
});

test("somebody limited to one property reads the entries of the whole brand and records journeys of its own publications", async ({ page }) => {
  const policy = { brand_id: "fx-brand-1", current: null, versions: [], disabled_platforms: [], next_cursor: null, synthetic: true };
  const entry = { entry_id: JOB, registry: "destination", subject_key: PAGE, action: "RECORD", value: { regulated: false }, note: null, author_id: "fx-other", author_role: "publisher", synthetic: false, entry_sha256: "a".repeat(64), created_at: T, review: null, current: true, status: "PENDING_REVIEW", published: false, may_decide: false, why_not: "OTHER_PROPERTY" };
  const open = async (more: Record<string, unknown>, ctx: Parameters<typeof m37Gets>[0], at = "/policy") => {
    await installM37(page, { ...m37Gets(ctx), brands: baseFixtures().brands, "conversions/choices": CHOICES, "brand-policy": policy, "registries/consent/entries": { items: [], next_cursor: null }, "registries/journey/entries": { items: [], next_cursor: null }, "registries/destination/entries": { items: [entry], next_cursor: null }, ...more }, (c) =>
      c.method === "GET" && /polic/.test(c.path) ? { body: policy } : undefined);
    await page.goto(at);
    await page.getByTestId("registry-tab-destination").click();
    await expect(page.getByTestId("registries-panel")).toContainText(PAGE);
  };
  await open({ "portal/me": { ...portalMe("editor"), property_id: "fx-prop-a" } }, { ...CTX_EDITOR, roles: [...CTX_EDITOR.roles, "sandbox_approver"], limited_to_property: "fx-prop-a" });
  await expect(page.getByTestId("registry-submit-block")).toContainText("belongs to the whole brand");
  await expect(page.getByTestId("registry-submit")).toBeDisabled();
  await expect(page.getByTestId("registry-review-block")).toContainText("somebody who works for the whole brand checks it");
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth), `at ${width}`).toBeLessThanOrEqual(1);
  }
  await page.getByTestId("registry-tab-journey").click();
  await expect(page.getByTestId("registry-property")).toContainText("change only what belongs to it");
  await expect(page.getByTestId("registry-submit-block")).toHaveCount(0);
  await page.unrouteAll({ behavior: "ignoreErrors" });
  await open({ "portal/me": portalMe("editor") }, CTX_EDITOR); // somebody of the whole brand
  await expect(page.getByTestId("registry-submit-block")).toHaveCount(0);
  await page.unrouteAll({ behavior: "ignoreErrors" });
  await open({ "portal/me": portalMe("admin") }, CTX_ADMIN, "/policy?tenant=fx-client-a&brand=fx-brand-1");
  await expect(page.getByTestId("registry-submit")).toHaveCount(0);
  await expect(page.getByTestId("registry-property")).toHaveCount(0);
});

test("somebody limited to one property is told on the page of results what it may change", async ({ page }) => {
  await growth(page, { ...CTX_EDITOR, limited_to_property: "fx-prop-a" }, { "portal/me": { ...portalMe("editor"), property_id: "fx-prop-a" } });
  for (const id of ["next-steps", "journey-record"]) await page.getByTestId(id).locator("> summary").click();
  await expect(page.getByTestId("next-steps-role")).toContainText("change only what belongs to it");
  await expect(page.getByTestId("journey-record-role")).toContainText("change only what belongs to it");
  await page.unrouteAll({ behavior: "ignoreErrors" });
  await growth(page, CTX_EDITOR, { "portal/me": portalMe("editor") });
  for (const id of ["next-steps", "journey-record"]) await page.getByTestId(id).locator("> summary").click();
  await expect(page.getByTestId("journey-record-go")).toBeVisible();
  for (const id of ["next-steps-role", "journey-record-role"]) await expect(page.getByTestId(id), id).toHaveCount(0);
});

test("a page is registered with its notice and with what its forms may ask for", async ({ page }) => {
  const policy = { brand_id: "fx-brand-1", current: null, versions: [], disabled_platforms: [], next_cursor: null, synthetic: true };
  const log = await installM37(page, { ...m37Gets(CTX_EDITOR), brands: baseFixtures().brands, "brand-policy": policy, "registries/consent/entries": { items: [], next_cursor: null }, "registries/destination/entries": { items: [], next_cursor: null } }, (c) =>
    c.method === "GET" && /polic/.test(c.path) ? { body: policy } : c.method === "POST" && c.path === "registries/destination/entries"
      ? { status: 201, body: { entry_id: JOB, registry: "destination", subject_key: PAGE, action: "RECORD", value: {}, note: null, author_id: "fx-editor", author_role: "publisher", synthetic: false, entry_sha256: "a".repeat(64), created_at: T, review: null, current: true, status: "PENDING_REVIEW", published: false } } : undefined);
  await page.goto("/policy");
  await page.getByTestId("registry-tab-destination").click();
  await page.getByTestId("registry-subject").fill(PAGE);
  await page.getByTestId("registry-page-notice").fill("Too short");
  await expect(page.getByTestId("registry-submit")).toBeDisabled();
  await page.getByTestId("registry-page-notice").fill("This page belongs to a made up shop.");
  await page.getByTestId("registry-form-personal_data").check();
  await page.getByTestId("registry-form-payment").check();
  await page.getByTestId("registry-form-payment").uncheck();
  await page.getByTestId("registry-submit").click();
  await expect(page.getByTestId("registry-recorded")).toContainText("check of another approver");
  expect(posts(log.calls, "registries/destination/entries")[0].body).toMatchObject({ subject_key: PAGE, value: { regulated: false, notice: "This page belongs to a made up shop.", forms: ["personal_data"] } });
});

test("the meaning of a figure is recorded from a list, with the page of the platform as its source", async ({ page }) => {
  const policy = { brand_id: "fx-brand-1", current: null, versions: [], disabled_platforms: [], next_cursor: null, synthetic: true };
  const log = await installM37(page, { ...m37Gets(CTX_EDITOR), brands: baseFixtures().brands, "registries/consent/entries": { items: [], next_cursor: null }, "registries/metric/entries": { items: [], next_cursor: null } }, (c) =>
    c.method === "GET" && /polic/.test(c.path) ? { body: policy } : c.method === "POST" && c.path === "registries/metric/entries"
      ? { status: 201, body: { entry_id: JOB, registry: "metric", subject_key: "youtube:views", action: "RECORD", value: {}, note: null, author_id: "fx-editor", author_role: "publisher", synthetic: false, entry_sha256: "a".repeat(64), created_at: T, review: null, current: true, status: "PENDING_REVIEW", published: false } } : undefined);
  await page.goto("/policy");
  await page.getByTestId("registry-tab-metric").click();
  await page.getByTestId("registry-subject").selectOption("youtube:views");
  await page.getByTestId("registry-title").fill("Views");
  await page.getByTestId("registry-counts").fill("how often somebody started the video");
  await page.getByTestId("registry-sourceUrl").fill("http://support.google.com/youtube");
  await expect(page.getByTestId("registry-errors")).toContainText("https address");
  await expect(page.getByTestId("registry-submit")).toBeDisabled();
  await page.getByTestId("registry-sourceUrl").fill("https://support.google.com/youtube");
  await page.getByTestId("registry-submit").click();
  await expect(page.getByTestId("registry-recorded")).toContainText("check of another approver");
  expect(posts(log.calls, "registries/metric/entries")[0].body).toMatchObject({ subject_key: "youtube:views", value: { label: "Views", counts: "how often somebody started the video", window: null, source_url: "https://support.google.com/youtube" } });
});

const STEP = (id: string, title: string, over: object = {}) => ({ content_id: id, title, platform: "whatsapp", format: "whatsapp", says: "Save this for later.", entry: null, figures: null, ...over });
const STEPS = {
  brand_id: "fx-brand-1",
  purposes: [{ key: "none", label: "Informs only" }, { key: "resource", label: "Offers something to read or use" }, { key: "registration", label: "Invites to register" }, { key: "follow", label: "Invites to follow one of our channels" }],
  places: [{ key: "text", label: "In the text" }, { key: "description", label: "In the description" }, { key: "spoken", label: "Spoken or shown in the video" }],
  pieces: [
    STEP("pr-1", "Three budgeting rules (fixture)"),
    STEP("pr-2", "Stop loss basics (fixture)", { entry: { entry_id: "s-2", status: "PENDING_REVIEW", author_id: "fx-somebody", created_at: T, value: { purpose: "resource", need: "a simple start", step: "read the free lesson", words: "Read the free lesson", where: "text", destination: PAGE, notice: null } }, figures: [{ how: "reported", clicks: 12, results: 3 }, { how: "by_hand", clicks: 0, results: 0 }] }),
  ],
  groups: [{ purpose: "resource", label: "Offers something to read or use", pieces: 3, measured: 1, figures: [{ how: "reported", clicks: 12, results: 3 }, { how: "by_hand", clicks: 0, results: 0 }] }],
};
const ACCOUNT = { account_id: "acc-1", platform: "whatsapp", display_name: "Fixture channel", handle: "fixture", status: "draft", brand_id: "fx-brand-1" };
const LOOK = (id: string, over: object) => ({
  entry_id: id, registry: "discovery", subject_key: "acc-1|directory|budget tips|en-in", action: "RECORD", note: null, author_id: "fx-somebody", author_role: "publisher", synthetic: false, entry_sha256: "a".repeat(64), created_at: T,
  current: true, status: "ACTIVE", published: false, review: { decision: "APPROVED", reviewer_id: "fx-approver", reviewed_at: T },
  value: { account_id: "acc-1", place: "Channel directory", words: "budget tips", locale: "en-IN", found: true, position: 7, seen_on: "2026-12-26" }, ...over,
});

const LINE = (metric: string, values: (number | null)[], over: object = {}) => ({
  channel_id: "ch-1", platform: "whatsapp", metric, kind: "native", unit: "count", practice: false, region: null, days: null, stands: true, change: null, ...over,
  points: values.map((value, i) => ({ start_at: "2026-11-24T00:00:00.000Z", end_at: `2026-12-${String(6 + 7 * i).padStart(2, "0")}T00:00:00.000Z`, value, reason: value === null ? "not shown for this channel" : null, run_id: "r-1" })),
});
const GROWTH = {
  brand_id: "fx-brand-1",
  channels: [
    { channel_id: "ch-1", platform: "whatsapp", label: "WhatsApp channel 1", unknown: ["reach", "poll_votes"], series: [LINE("followers", [1180, 1240, 1225], { change: -15 }), LINE("followers", [700, 720], { change: 20, region: "IN" }), LINE("followers", [310], { region: "IN-MH" }), LINE("unfollows", [12, null], { stands: false, days: 7 })] },
    { channel_id: "ch-2", platform: "whatsapp", label: "WhatsApp channel 2", unknown: ["followers"], series: [] },
  ],
  invitations: [{ content_id: "pr-3", title: "Budget video (fixture)", platform: "youtube", status: "ACTIVE", account_id: "acc-1", words: "Follow our channel for a daily tip", destination: "https://whatsapp.com/channel/fixture", figures: null }],
  accounts: [
    { account_id: "acc-1", platform: "whatsapp", name: "Fixture channel", last_day: "2027-01-05", withdrawn: null, automatic: [{ format: "channel_update", missing: ["TIMES", "DAY"] }], audience: { entry_id: "a-1", status: "ACTIVE", author_id: "fx-somebody", created_at: T, value: { what_was_seen: "who left and what people answered", seen_on: "2026-12-26", until: "2027-01-05" } } },
    { account_id: "acc-2", platform: "youtube", name: "Fixture videos", last_day: null, withdrawn: null, automatic: [], audience: null },
  ],
};

async function growth(page: Page, ctx: Parameters<typeof m37Gets>[0], more: Record<string, unknown> = {}) {
  const log = await installM37(page, { ...m37Gets(ctx), ...more, brands: baseFixtures().brands, conversions: REPORT, "conversions/choices": CHOICES, "conversions/learning": LEARNING, "next-steps": STEPS, "channel-growth": GROWTH, accounts: { items: [ACCOUNT], next_cursor: null, total: 1 }, "registries/discovery/entries": { items: [LOOK("d-1", {}), LOOK("d-2", { status: "PENDING_REVIEW", review: null, value: { ...LOOK("x", {}).value, words: "stock tips", found: false, position: null } })], next_cursor: null }, "analytics/runs": { items: [], next_cursor: null, synthetic: true }, "analytics/proposals": { items: [], next_cursor: null, synthetic: true } }, (c) =>
    c.method === "POST" && c.path.startsWith("registries/") ? { status: 201, body: LOOK("new", { status: "PENDING_REVIEW", review: null }) } : undefined);
  await page.goto("/analytics");
  await expect(page.getByTestId("journey-results")).not.toContainText("Loading"); // what stands above has its height now
  return log;
}

test("each piece says what it asks for; a piece that only informs asks for nothing", async ({ page }) => {
  const log = await growth(page, CTX_EDITOR);
  const box = page.getByTestId("next-steps");
  await box.locator("summary").click();
  const rows = box.getByTestId("next-step");
  await expect(rows.nth(0)).toContainText("Nobody has written down yet what this piece asks for.");
  await expect(rows.nth(0)).toContainText("Not measured"); // never shown as 0
  await expect(rows.nth(1)).toContainText("Reported by the website: 12 clicks, 3 results");
  await expect(rows.nth(1).getByTestId("next-step-approve")).toBeDisabled(); // an editor is no second person
  await expect(rows.nth(1).getByTestId("next-step-review-note")).toBeVisible();
  await expect(box.getByTestId("next-steps-group")).toContainText("3 pieces, 1 measured. Reported by the website: 12 clicks, 3 results");
  await rows.nth(0).getByTestId("next-step-edit").click();
  await expect(rows.nth(0).getByTestId("next-step-words")).toHaveCount(0);
  await rows.nth(0).getByTestId("next-step-need").fill("to know the three rules");
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth), `next steps at ${width}`).toBeLessThanOrEqual(1);
    if (SHOTS) await box.screenshot({ path: `${SHOTS}/next-steps-${width}.png` });
  }
  await usable(page, "next steps");
  await rows.nth(0).getByTestId("next-step-save").click();
  await expect(rows.nth(0).getByTestId("next-step-form")).toHaveCount(0);
  expect(posts(log.calls, "registries/next_step/entries")[0].body).toMatchObject({ subject_key: "pr-1", action: "RECORD", value: { purpose: "none", need: "to know the three rules" } });
  await rows.nth(0).getByTestId("next-step-edit").click();
  await rows.nth(0).getByTestId("next-step-purpose").selectOption("resource");
  await expect(rows.nth(0).getByTestId("next-step-where").locator("option")).toHaveText(["In the text"]); // WhatsApp has no description
  await rows.nth(0).getByTestId("next-step-need").fill("a simple start");
  await expect(rows.nth(0).getByTestId("next-step-save")).toBeDisabled();
});

test("where a channel was found is one look on one day, never a rank", async ({ page }) => {
  const log = await growth(page, CTX_EDITOR);
  const box = page.getByTestId("channel-found");
  await box.locator("summary").click();
  await expect(box).toContainText("so this is no rank of the channel and no promise");
  await expect(box.getByTestId("channel-found-note").nth(0)).toContainText("Fixture channel · Channel directory · “budget tips” · en-IN · 2026-12-26");
  await expect(box.getByTestId("channel-found-note").nth(0)).toContainText("at place 7 of the list this person saw");
  await expect(box.getByTestId("channel-found-note").nth(1)).toContainText("Was not there");
  await box.getByTestId("channel-found-place").fill("Search in WhatsApp");
  await box.getByTestId("channel-found-words").fill("Savings");
  await expect(box.getByTestId("channel-found-save")).toBeDisabled();
  await box.getByTestId("channel-found-on").fill("2026-12-27");
  await box.getByTestId("channel-found-found").selectOption("no");
  await expect(box.getByTestId("channel-found-position")).toHaveCount(0);
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth), `looks at ${width}`).toBeLessThanOrEqual(1);
    if (SHOTS) await box.screenshot({ path: `${SHOTS}/channel-found-${width}.png` });
  }
  await usable(page, "where a channel was found");
  await box.getByTestId("channel-found-save").click();
  await expect(box).toContainText("Stored. Another person confirms the note.");
  expect(posts(log.calls, "registries/discovery/entries")[0].body).toMatchObject({ subject_key: "acc-1|search in whatsapp|savings|en-in", value: { account_id: "acc-1", place: "Search in WhatsApp", words: "Savings", locale: "en-IN", found: false, position: null, seen_on: "2026-12-27" } });
});

test("a result whose origin was found later: two people, beside the counted results and never in them", async ({ page }) => {
  const word = (over: object) => ({ result_id: "u-1", entry_id: "o-1", status: "ACTIVE", job_id: "job-1", piece: "Course page (fixture)", basis: "The order names the code of this post.", author_id: "fx-somebody", created_at: T, ...over });
  const ORIGINS = { brand_id: "fx-brand-1", pieces: [{ job_id: "job-1", platform: "whatsapp", title: "Course page (fixture)", went_out_at: "2026-01-01T00:00:00.000Z" }, { job_id: "job-2", platform: "whatsapp", title: "Newer than the result", went_out_at: "2027-06-01T00:00:00.000Z" }], words: [word({})], found_later: [{ job_id: "job-1", piece: "Course page (fixture)", results: 1 }] };
  const log = await installM37(page, { ...m37Gets(CTX_EDITOR), brands: baseFixtures().brands, conversions: REPORT, "conversions/choices": CHOICES, "conversions/learning": LEARNING, "result-origins": ORIGINS, "analytics/runs": { items: [], next_cursor: null, synthetic: true }, "analytics/proposals": { items: [], next_cursor: null, synthetic: true } }, (c) =>
    c.method === "POST" && c.path.startsWith("registries/origin/") ? { status: 201, body: LOOK("new", { registry: "origin", status: "PENDING_REVIEW", review: null }) } : undefined);
  await page.goto("/analytics");
  const box = page.getByTestId("journey-unknown");
  await box.locator("summary").click();
  await expect(box.getByTestId("found-later")).toContainText("“Course page (fixture)” 1 result.");
  await expect(box.getByTestId("found-later")).toContainText("not added to the counted results");
  const rows = box.getByTestId("journey-unknown-row");
  await expect(rows.nth(0)).toContainText("Found later: came from “Course page (fixture)”. fx-somebody says: The order names the code of this post.");
  await expect(rows.nth(2).getByTestId("origin")).toHaveCount(0); // taken back: nothing to find out
  await rows.nth(1).getByTestId("origin-edit").click();
  await expect(rows.nth(1).getByTestId("origin-piece").locator("option")).toHaveCount(2); // a piece that went out after the result is not offered
  await rows.nth(1).getByTestId("origin-piece").selectOption("job-1");
  await expect(rows.nth(1).getByTestId("origin-save")).toBeDisabled(); // how it is known is missing
  await rows.nth(1).getByTestId("origin-basis").fill("shop export, line 4, names the post");
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth), `found later at ${width}`).toBeLessThanOrEqual(1);
    if (SHOTS) await box.screenshot({ path: `${SHOTS}/found-later-${width}.png` });
  }
  await usable(page, "found later");
  await rows.nth(1).getByTestId("origin-save").click();
  await expect(rows.nth(1).getByTestId("origin-done")).toContainText("It holds after another person approved it.");
  await rows.nth(0).getByTestId("origin-revoke").click();
  await expect.poll(() => posts(log.calls, "registries/origin/entries").map((x) => x.body)).toMatchObject([
    { subject_key: "u-2", action: "RECORD", value: { job_id: "job-1", basis: "shop export, line 4, names the post" } },
    { subject_key: "u-1", action: "REVOKE", value: {} },
  ]);
});

test("how a channel develops: an unknown figure is never 0, a click is no follower, a tired audience holds", async ({ page }) => {
  const log = await growth(page, CTX_EDITOR);
  const box = page.getByTestId("channel-growth");
  await box.locator("summary").click();
  await expect(box).toHaveAttribute("open", "");
  await expect(box.getByTestId("growth-last")).toContainText("1,225 on 2026-12-20. -15 since 2026-12-13. Why is not known from this figure.");
  await expect(box.getByTestId("growth-unknown")).toContainText("Nobody has entered: reach, votes in polls. That is unknown, not 0.");
  await expect(box.getByTestId("growth-regions")).toContainText("They are not added up, and a region nobody entered is unknown.");
  await expect(box.getByTestId("growth-line").locator("option")).toHaveText(["Followers", "Followers, only India", "Followers, only India (IN-MH)", "People who left, per 7 days"]);
  await box.getByTestId("growth-line").selectOption({ label: "Followers, only India" });
  await expect(box.getByTestId("growth-last")).toContainText("720 on 2026-12-13. +20 since 2026-12-06.");
  await expect(box.getByTestId("growth-channel").locator("option")).toHaveCount(1); // a channel without a figure is not offered
  await expect(box.getByTestId("trend-point")).toHaveCount(0); // days beside each other make a line
  await box.getByTestId("growth-line").selectOption({ label: "People who left, per 7 days" });
  await expect(box.getByTestId("trend-point")).toHaveText(/^12 2026-12-\d\d$/); // the only known day stands as a point with its value
  await expect(box.locator(".chart")).toHaveAttribute("aria-label", /Only 2026-12-\d\d is known: 12\./);
  await expect(box.getByTestId("growth-last")).toContainText("Not known on 2026-12-13: not shown for this channel.");
  await expect(box.getByTestId("invitation")).toContainText("invites to Fixture channel");
  await expect(box.getByTestId("invitation")).toContainText("Not measured");
  await expect(box.getByTestId("invitations")).toContainText("A click is no follower.");
  const first = box.getByTestId("audience-account").nth(0), second = box.getByTestId("audience-account").nth(1);
  await expect(first.getByTestId("audience-state")).toContainText("Not tired, counts until 2027-01-05");
  await expect(first.getByTestId("audience-automatic")).toContainText("held. Missing: the shortest gap and the quiet hours, the most posts on one day.");
  await expect(second.getByTestId("audience-state")).toContainText("Nobody has said anything about this audience.");
  await expect(second.getByTestId("audience-tired")).toHaveCount(0);
  await second.getByTestId("audience-edit").click();
  await second.getByTestId("audience-looked").fill("answers under the last ten videos");
  await second.getByTestId("audience-on").fill("2026-12-26");
  await second.getByTestId("audience-until").fill("2026-12-20");
  await expect(second.getByTestId("audience-save")).toBeDisabled();
  await second.getByTestId("audience-until").fill("2027-01-10");
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth), `channels at ${width}`).toBeLessThanOrEqual(1);
    if (SHOTS) await box.screenshot({ path: `${SHOTS}/channel-growth-${width}.png` });
  }
  await usable(page, "how the channels develop");
  await second.getByTestId("audience-save").click();
  await expect(second.getByTestId("audience-form")).toHaveCount(0);
  await first.getByTestId("audience-tired").click();
  await expect.poll(() => posts(log.calls, "registries/audience/entries").length).toBe(2);
  expect(posts(log.calls, "registries/audience/entries").map((x) => x.body)).toMatchObject([
    { subject_key: "acc-2", action: "RECORD", value: { what_was_seen: "answers under the last ten videos", seen_on: "2026-12-26", until: "2027-01-10" } },
    { subject_key: "acc-1", action: "REVOKE", value: {} },
  ]);
});

test("an invitation to a channel names the channel and its page", async ({ page }) => {
  const log = await growth(page, CTX_EDITOR);
  const box = page.getByTestId("next-steps");
  await box.locator("summary").click();
  const row = box.getByTestId("next-step").nth(0);
  await row.getByTestId("next-step-edit").click();
  await expect(row.getByTestId("next-step-account")).toHaveCount(0);
  await row.getByTestId("next-step-purpose").selectOption("follow");
  for (const [k, x] of [["need", "a short tip every day"], ["step", "read a tip every morning"], ["words", "Follow our channel for a daily tip"]]) await row.getByTestId(`next-step-${k}`).fill(x);
  await row.getByTestId("next-step-account").selectOption("acc-1");
  await expect(row.getByTestId("next-step-save")).toBeDisabled(); // the page of the channel is missing
  await row.getByTestId("next-step-destination").fill("https://whatsapp.com/channel/fixture");
  await row.getByTestId("next-step-save").click();
  await expect(row.getByTestId("next-step-form")).toHaveCount(0);
  expect(posts(log.calls, "registries/next_step/entries")[0].body).toMatchObject({ subject_key: "pr-1", value: { purpose: "follow", account_id: "acc-1", destination: "https://whatsapp.com/channel/fixture" } });
});

for (const [who, ctx] of [["a person with rights elsewhere", CTX_EDITOR], ["a platform administrator", CTX_ADMIN]] as const)
test(`reading another client as ${who}: results, channels and next steps are shown for that client, and nothing there can be changed`, async ({ page }) => {
  const ORIGINS = { brand_id: "fx-brand-1", pieces: [{ job_id: JOB, platform: "whatsapp", title: "Course page (fixture)", went_out_at: "2026-01-01T00:00:00.000Z" }], words: [], found_later: [] };
  const log = await installM37(page, { ...m37Gets(ctx), brands: baseFixtures().brands, conversions: REPORT, "conversions/learning": LEARNING, "next-steps": STEPS, "channel-growth": GROWTH, "result-origins": ORIGINS, "registries/discovery/entries": { items: [LOOK("l-1", {})] }, accounts: { items: [ACCOUNT], total: 1, limit: 100, offset: 0 }, "analytics/runs": { items: [], next_cursor: null, synthetic: true }, "analytics/proposals": { items: [], next_cursor: null, synthetic: true } });
  await page.goto("/analytics?tenant=fx-client-a&brand=fx-brand-1");
  await expect(page.locator('[data-testid=journey-total][data-how="reported"]')).toContainText("12 clicks");
  for (const id of ["next-steps", "channel-growth", "channel-found", "journey-unknown"]) await page.getByTestId(id).locator("> summary").click();
  await expect(page.getByTestId("next-step").first()).toBeVisible();
  await expect(page.getByTestId("audience")).toBeVisible();
  await expect(page.getByTestId("channel-found-note")).toHaveCount(1);
  await expect(page.getByTestId("journey-unknown-row").first()).toBeVisible();
  await expect(page.getByTestId("journey-learning-finding")).toContainText("Stop loss basics");
  // this account could write for its own client; here there is no form and no button that stores something
  for (const id of ["journey-record", "journey-learning-propose", "origin-edit", "next-step-edit", "next-step-approve", "audience-edit", "audience-approve", "audience-tired", "channel-found-form", "channel-found-approve"])
    await expect(page.getByTestId(id), id).toHaveCount(0);
  for (const path of ["conversions", "conversions/learning", "next-steps", "channel-growth", "result-origins", "registries/discovery/entries"]) {
    const calls = log.calls.filter((c) => c.path === path);
    expect(calls.length, path).toBeGreaterThan(0);
    for (const c of calls) expect([c.method, new URLSearchParams(c.search).get("tenant_id"), new URLSearchParams(c.search).get("brand_id")], path).toEqual(["GET", "fx-client-a", "fx-brand-1"]);
  }
  expect(log.calls.filter((c) => c.method !== "GET")).toEqual([]);
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth), `client read at ${width}`).toBeLessThanOrEqual(1);
    if (SHOTS) await page.screenshot({ path: `${SHOTS}/client-read-${ctx === CTX_ADMIN ? "admin" : "other"}-${width}.png`, fullPage: true });
  }
});

test("a read-only account is not offered what each piece asks for", async ({ page }) => {
  await growth(page, CTX_VIEWER);
  await expect(page.getByTestId("next-steps")).toHaveCount(0);
  await expect(page.getByTestId("channel-found")).toHaveCount(0);
  await expect(page.getByTestId("channel-growth")).toHaveCount(0);
});
