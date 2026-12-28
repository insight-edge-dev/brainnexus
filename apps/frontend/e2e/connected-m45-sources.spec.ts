/**
 * Mission 45: sources, guides and competitors, each with a backend that keeps what it is given. The same pages against the
 * real API and database: e2e-integration/knowledge-journeys.spec.ts.
 */
import { expect, test, type Page } from "@playwright/test";
import { usable } from "./fixtures/a11y";
import { aiUseReply, libraryBackend } from "./fixtures/m45-library";
import { CTX_EDITOR, T, err, installM37, posts, type Call, type Reply } from "./fixtures/m37-backend";

const NODE = "11111111-1111-4111-8111-111111111111";
const SRC = "clients/fx-client-a/knowledge-sources";
const BOOK = "clients/fx-client-a/brands/fx-brand-a/competitor-book";
const id = (n: number) => `00000000-0000-4000-8000-${String(n).padStart(12, "0")}`;
type Row = Record<string, unknown>;

function backend({ internet = false, may = true } = {}) {
  const lib = libraryBackend("editor", CTX_EDITOR);
  let n = 500;
  const source = (over: Row): Row => ({
    source_id: id(++n), tenant_id: "fx-client-a", level: "client", node_id: NODE, node_path: "Food / Baking", name: "Source", source_type: "website", collector: "website_fetch", collector_enabled: internet, network_access: internet,
    url: "https://example.com/news", terms_url: "https://example.com/terms", terms_reviewed_at: T, permission_basis: "licensed", robots_policy: "allowed", robots_checked_at: null, compliance_notes: null, competitor_label: null, fetch_interval_minutes: 1440,
    min_interval_minutes: 60, max_items_per_run: 20, rate_limit_per_minute: 10, retention_days: 365, backfill_days: 30, trust: "normal", fresh_for_days: null, freshness: "unknown", consecutive_failures: 0, last_collected_at: null, last_run_at: null, last_error_code: null,
    next_retry_at: null, next_collection_at: internet ? T : null, status: "active", synthetic: false, created_by: "fx-editor", created_at: T, updated_at: T, ai_use: "unknown", ai_use_by: null, ai_use_at: null, ai_use_note: null, ...over,
  });
  const sources: Row[] = [source({ name: "Baking news", consecutive_failures: 2, last_error_code: "ROBOTS_DISALLOWED" }), source({ name: "Sample feed", collector: "fixture", url: null, synthetic: true, collector_enabled: true, next_collection_at: T })];
  const runs: Row[] = [];
  const guide: { waiting: Row | null; in_force: Row | null } = { waiting: null, in_force: null };
  const rivals: Row[] = [];
  const notes: Row[] = [];
  let handed = false;
  const book = () => {
    const holds = (x: Row) => x.status === "active" && (x.kind === "observed" || (x.based_on as string[]).some((b) => notes.find((o) => o.note_id === b)?.status === "active"));
    for (const x of notes) x.holds = holds(x);
    const end = notes.filter((x) => x.kind === "concluded" && x.holds);
    return {
      brand_id: "fx-brand-a", may_change: may, notes, aspects: { themes: "Themes", gaps: "What they leave out" },
      competitors: rivals.map((r) => ({ ...r, observed: notes.filter((x) => x.kind === "observed" && x.holds).length, concluded: end.length, last_observed_on: notes.length ? "2026-12-20" : null })),
      study: { made_by: "fixed_rules", enough: end.length > 0, reason: end.length ? null : "Write down what you see first; then what you conclude from it.", patterns: [], not_seen: ["Titles"], entry_id: handed ? id(1) : null, entry_state: handed ? "waits_for_review" : null,
        steps: end.map((x) => ({ text: `Fill this gap with our own material: ${x.body}`, why: "Concluded from 1 observation at Mill (themes).", certainty: x.certainty, evidence: x.based_on })) },
    };
  };
  const entry = { entry_id: id(1), tenant_id: "fx-client-a", level: "client", scope: "client", title: "Guide: Food / Baking", kind: "text", node_id: NODE, node_path: "Food / Baking", brand_id: null, owner: "x", tags: [], agents: [], trust: "high", permission_basis: "client_supplied", purpose: "guide", state: "waits_for_review", synthetic: false, versions: 1, created_by: "fx-editor", created_at: T, updated_at: T, last_job: null, current: null };
  const handler = (c: Call): Reply => {
    const b = (c.body ?? {}) as Row & { name: string; body: string };
    if (c.path === SRC && c.method === "GET") return { body: { label: "x", level: "client", may_change: may, network_access: internet, tenant_id: "fx-client-a", sources } };
    if (c.path === SRC) {
      sources.unshift(source({ ...b }));
      return { status: 201, body: sources[0] };
    }
    if (c.path === "clients/fx-client-a/library/ai-use") return aiUseReply(c, [{ kind: "source", key: "source_id", name: "name", rows: sources }], "fx-editor", may);
    const m = c.path.match(new RegExp(`^${SRC}/([0-9a-f-]{36})(?:/(.+))?$`));
    if (m) {
      const s = sources.find((x) => x.source_id === m[1])!;
      if (m[2] === "runs") return { body: { source_id: m[1], runs } };
      if (m[2] === "status") Object.assign(s, { status: b.status, next_collection_at: b.status === "active" ? T : null });
      else if (m[2] === "collect") {
        const bad = s.collector !== "fixture";
        runs.unshift({ run_id: id(++n), source_id: m[1], tenant_id: "fx-client-a", level: "client", collector: s.collector, mode: b.mode, trigger: "manual", status: bad ? "failed" : "succeeded", error_code: bad ? "ROBOTS_DISALLOWED" : null, detail: null, new_count: bad ? 0 : 3, duplicate_count: 1, quarantined_count: 0, rejected_count: 0, attempt: 1, synthetic: !bad, started_at: T, finished_at: T });
        if (!bad) s.last_collected_at = T;
        return { body: runs[0] };
      } else if (c.method === "PATCH") Object.assign(s, b);
      return { body: s };
    }
    if (c.path === "clients/fx-client-a/library/guides" && c.method === "GET")
      return { body: { guides: guide.waiting || guide.in_force ? [{ entry, newest: guide.waiting ? 1 : 0, ...guide }] : [], parts: {}, may_change: { all: may, brand_id: null } } };
    if (c.path === `clients/fx-client-a/library/${id(7)}/guide-proposal`)
      return { body: { entry_id: id(7), version: 2, title: "House rules", node_id: NODE, brand_id: null, taken: 3, left_out: 1, parts: { audience: null, terms: [], restrictions: ["We never promise success"], strategy: "Content is educational", formats: [], visual: "Daylight only", fresh_days: null } } };
    if (c.path === `clients/fx-client-a/library/${id(8)}/guide-proposal`) return err(409, "NOT_IN_USE", "only a text that is in use can become a guide");
    if (c.path === "clients/fx-client-a/library/guides") {
      const { node_id: _n, brand_id: _b, newest: _v, note, ...parts } = b as Row; // eslint-disable-line @typescript-eslint/no-unused-vars
      guide.waiting = { version: 1, created_by: "fx-editor", created_at: T, reviewed_by: null, note, parts };
      return { status: 202, body: { entry, job: null, already_there: false } };
    }
    if (c.path === BOOK) return { body: book() };
    if (c.path === `${BOOK}/competitors`) {
      if (rivals.some((r) => r.name === b.name)) return err(409, "ALREADY_THERE", `${b.name} is in the list already`);
      rivals.push({ ...b, competitor_id: id(++n), created_at: T, updated_at: T });
    } else if (c.path === `${BOOK}/notes`) notes.unshift({ based_on: [], ...b, note_id: id(++n), status: "active", created_by: "fx-editor", created_at: T, synthetic: false });
    else if (c.path.endsWith("/withdraw")) Object.assign(notes.find((x) => c.path.includes(String(x.note_id)))!, { status: "withdrawn", withdrawn_by: "fx-editor", withdrawn_at: T, withdrawn_reason: b.reason });
    else if (c.path === `${BOOK}/study`) {
      handed = true;
      return { status: 202, body: { entry, job: null, already_there: false } };
    } else return lib.handler(c);
    return { body: book() };
  };
  return { gets: lib.gets, handler, sources };
}

const open = async (page: Page, path: string, how?: Parameters<typeof backend>[0]) => {
  const b = backend(how);
  const log = await installM37(page, b.gets, b.handler);
  await page.goto(path);
  return log;
};

test("sources: without the internet the page says so and offers what works; settings are kept", async ({ page }) => {
  const log = await open(page, "/intelligence/sources");
  await expect(page.getByTestId("sources-offline")).toContainText("switched off");
  await expect(page.getByTestId("sources-table-row")).toHaveCount(2);
  await page.getByTestId("sources-table-open").first().click();
  await expect(page.getByTestId("source-trouble")).toContainText("does not allow programs to read this page");
  await expect(page.getByTestId("source-read")).toBeDisabled();
  await page.getByTestId("source-every").selectOption({ label: "Every week" });
  await page.getByTestId("source-trust").selectOption("low");
  await page.getByTestId("source-days").fill("90");
  await page.getByTestId("source-save").click();
  await expect(page.getByTestId("source-action-done")).toHaveText("Saved.");
  expect(log.calls.find((c) => c.method === "PATCH")!.body).toEqual({ name: "Baking news", fetch_interval_minutes: 10080, trust: "low", fresh_for_days: 90 });
  await page.reload();
  await page.getByTestId("sources-table-open").first().click();
  await expect(page.getByTestId("source-days")).toHaveValue("90");
});

test("sources: read now, switch off and on, end for good; a failed reading is never called a success", async ({ page }) => {
  await open(page, "/intelligence/sources", { internet: true });
  await page.getByTestId("sources-table-open").nth(1).click();
  await page.getByTestId("source-read").click();
  await expect(page.getByTestId("source-action-done")).toContainText("3 new texts stored");
  await expect(page.getByTestId("source-run")).toContainText("3 new, 1 known already");
  await page.getByTestId("source-off").click();
  await expect(page.getByTestId("source-action-done")).toContainText("Switched off");
  await expect(page.getByTestId("source-read")).toBeDisabled();
  await page.getByTestId("source-on").click();
  await expect(page.getByTestId("source-read")).toBeEnabled();
  await page.keyboard.press("Escape");
  await page.getByTestId("sources-table-open").first().click();
  await page.getByTestId("source-read").click();
  await expect(page.getByTestId("source-action-error")).toBeVisible();
  await expect(page.getByTestId("source-action-done")).toHaveCount(0);
  await page.getByTestId("source-end").click();
  await page.getByTestId("source-end-dialog-reason").fill("not allowed");
  await page.getByTestId("source-end-dialog-submit").click();
  await expect(page.getByTestId("source-actions")).toHaveCount(0);
});

test("may AI read it: what nobody decided is listed, one answer holds for several and needs a reason, and it can be changed", async ({ page }) => {
  const log = await open(page, "/intelligence/sources");
  const answers = () => posts(log.calls, "clients/fx-client-a/library/ai-use").map((c) => c.body);
  await expect(page.getByTestId("ai-use-waiting")).toContainText("For 2 sources nobody has said whether AI may read it. Until then AI does not read it");
  await expect(page.getByTestId("ai-use-own")).toContainText("does not reach a brand's own entries");
  await expect(page.getByTestId("ai-use-own").getByRole("link", { name: "Knowledge base" })).toHaveAttribute("href", "/workspace?tab=knowledge");
  await expect(page.getByTestId("ai-use-allow")).toBeDisabled();
  await page.getByTestId("ai-use-all").click();
  await expect(page.getByTestId("ai-use-allow")).toBeDisabled(); // an answer without a reason is no answer
  await page.getByTestId("ai-use-why").fill("The owner allowed it in writing");
  await page.getByTestId("ai-use-allow").click();
  await expect(page.getByTestId("ai-use-last")).toContainText("Recorded for 2: AI may read this.");
  await expect(page.getByTestId("ai-use-none")).toHaveText("Nothing waits for an answer.");
  await expect(page.getByTestId("ai-use-waiting")).toHaveCount(0);
  expect(answers()[0]).toMatchObject({ answer: "allowed", note: "The owner allowed it in writing", items: [{ kind: "source" }, { kind: "source" }] });
  await page.reload();
  await page.getByTestId("ai-use-state-allowed").click();
  await expect(page.getByTestId("ai-use-table-row")).toHaveCount(2);
  await expect(page.getByTestId("ai-use-table-row").first()).toContainText("The owner allowed it in writing");
  await page.getByTestId("sources-table-open").first().click();
  const drawer = page.getByTestId("source");
  await expect(drawer.getByTestId("source-ai-use")).toContainText("AI may read it. fx-editor");
  await drawer.getByTestId("ai-use-why").fill("The contract ended");
  await expect(drawer.getByTestId("ai-use-allow")).toHaveCount(0);
  await drawer.getByTestId("ai-use-refuse").click();
  await expect(drawer.getByTestId("source-ai-use")).toContainText("AI may not read it. fx-editor");
  expect(answers()[1]).toMatchObject({ answer: "refused", items: [{ kind: "source" }] });
});

test("sources: a new one names what is still needed", async ({ page }) => {
  const log = await open(page, "/intelligence/sources");
  await page.getByTestId("source-new").click();
  await expect(page.getByTestId("source-form-save")).toBeDisabled();
  await page.getByTestId("source-form-name").fill("Bakers journal");
  await page.getByTestId("source-form-node").selectOption(NODE);
  await page.getByTestId("source-form-basis").selectOption("licensed");
  await page.getByTestId("source-form-url").fill("https://example.org/feed");
  await page.getByTestId("source-form-terms").fill("https://example.org/terms");
  await page.getByTestId("source-form-robots").selectOption("allowed");
  await expect(page.getByTestId("source-form-missing")).toHaveText("Still needed: your confirmation that you read the terms.");
  await page.getByTestId("source-form-read").check();
  await expect(page.getByTestId("source-form").getByText("AI does not read it until somebody says so.")).toBeVisible();
  await page.getByTestId("source-form-save").click();
  await expect(page.getByTestId("sources-action-done")).toContainText("It waits until reading from the internet is switched on");
  expect(posts(log.calls, SRC)[0].body).toMatchObject({ name: "Bakers journal", collector: "website_fetch", terms_reviewed: true, robots_policy: "allowed", trust: "normal" });
  expect(posts(log.calls, SRC)[0].body).not.toHaveProperty("ai_use"); // left open is sent as left open, never as a yes
  await expect(page.getByTestId("sources-table-row")).toHaveCount(3);
});

test("somebody who only reads sees sources and competitors without buttons", async ({ page }) => {
  await open(page, "/intelligence/sources", { may: false });
  await expect(page.getByTestId("source-new")).toHaveCount(0);
  await expect(page.getByTestId("ai-use-read-only")).toBeVisible();
  await expect(page.getByTestId("ai-use-pick")).toHaveCount(0);
  await page.getByTestId("sources-table-open").first().click();
  await expect(page.getByTestId("source-settings")).toHaveCount(0);
  await expect(page.getByTestId("source-actions")).toHaveCount(0);
  await page.goto("/intelligence/competitors");
  await expect(page.getByTestId("competitors-empty")).toBeVisible();
  await expect(page.getByTestId("rival-new")).toHaveCount(0);
});

test("guides: the rules of a text of the library stand in the form, and are stored only when a person sends them", async ({ page }) => {
  const log = await open(page, `/intelligence/guides?from=${id(7)}`);
  await expect(page.getByTestId("guide-from")).toContainText("House rules, version 2: 3 statements were sorted into the form");
  await expect(page.getByTestId("guide-from")).toContainText("1 fitted no part");
  await expect(page.getByTestId("guide-node")).toHaveValue(NODE);
  await expect(page.getByTestId("guide-restrictions")).toHaveValue("We never promise success");
  await expect(page.getByTestId("guide-visual")).toHaveValue("Daylight only");
  expect(posts(log.calls, "clients/fx-client-a/library/guides")).toHaveLength(0);
  await page.getByTestId("guide-strategy").fill("Teach, never sell");
  await page.getByTestId("guide-save").click();
  await expect(page.getByTestId("guide-waiting")).toContainText("Teach, never sell");
  await expect(page.getByTestId("guide-waiting")).toContainText("From the library: House rules, version 2");
  await expect(page.getByTestId("guide-from")).toBeHidden();
  await page.goto(`/intelligence/guides?from=${id(8)}`);
  await expect(page.getByTestId("guides")).toContainText("only a text that is in use can become a guide");
  await page.getByTestId("guide-from-drop").click();
  await expect(page.getByTestId("guide-node")).toBeVisible();
});

test("guides: the first version is written, waits for another person and is still there after a reload", async ({ page }) => {
  const log = await open(page, "/intelligence/guides");
  await expect(page.getByTestId("guides-empty")).toBeVisible();
  await page.getByTestId("guide-node").selectOption(NODE);
  await page.getByTestId("guide-write").click();
  await expect(page.getByTestId("guide-save")).toBeDisabled();
  await page.getByTestId("guide-audience").fill("Beginners");
  await page.getByTestId("guide-terms").fill("Crumb");
  await expect(page.getByTestId("guide-term-wrong")).toBeVisible();
  await page.getByTestId("guide-terms").fill("Crumb: the inside of a loaf");
  await page.getByTestId("guide-restrictions").fill("- Never promise success\nNo health claims");
  await page.getByTestId("guide-save").click();
  await expect(page.getByTestId("guide-waiting")).toContainText("No health claims");
  await expect(page.getByTestId("guide-in-force")).toContainText("Nothing is in force yet");
  expect(posts(log.calls, "clients/fx-client-a/library/guides")[0].body).toMatchObject({ terms: [{ term: "Crumb", meaning: "the inside of a loaf" }], restrictions: ["Never promise success", "No health claims"], newest: null });
  await page.reload();
  await page.getByTestId("guide-node").selectOption(NODE);
  await expect(page.getByTestId("guide-waiting")).toContainText("Beginners");
  await expect(page.getByTestId("guide-approve-link")).toHaveAttribute("href", /library\?entry=/);
});

test("competitors: a conclusion needs an observation, and falls with it", async ({ page }) => {
  await open(page, "/intelligence/competitors");
  await page.getByTestId("rival-new").click();
  await page.getByTestId("rival-name").fill("Mill");
  await page.getByTestId("rival-save").click();
  await page.getByTestId("rival-open").click();
  await expect(page.getByTestId("note-new-concluded")).toBeDisabled();
  await expect(page.getByTestId("study-hand-over")).toBeDisabled();
  await page.getByTestId("note-new-observed").click();
  await page.getByTestId("note-body").fill("They only show finished loaves.");
  await expect(page.getByTestId("note-missing")).toContainText("the evidence");
  await page.getByTestId("note-url").fill("https://example.com/v");
  await page.getByTestId("note-save").click();
  await page.getByTestId("note-new-concluded").click();
  await page.getByTestId("note-body").fill("show failed loaves");
  await page.getByTestId("note-based").check();
  await page.getByTestId("note-save").click();
  await expect(page.getByTestId("study-steps")).toContainText("show failed loaves");
  await page.getByTestId("study-hand-over").click();
  await expect(page.getByTestId("study-entry")).toContainText("another person approves it there");
  await page.getByTestId("notes-observed").getByTestId("note-withdraw").click();
  await page.getByTestId("note-withdraw-dialog-reason").fill("I was wrong");
  await page.getByTestId("note-withdraw-dialog-submit").click();
  await expect(page.getByTestId("notes-concluded")).toContainText("Does not count any more");
  await expect(page.getByTestId("study-steps")).toHaveCount(0);
  await expect(page.getByTestId("study-hand-over")).toBeDisabled();
});

for (const [w, h] of [[1920, 1080], [1366, 768], [1024, 768], [768, 1024], [390, 844]] as const)
  test(`sources, guides and competitors fit ${w} x ${h}`, async ({ page }) => {
    await page.setViewportSize({ width: w, height: h });
    await open(page, "/intelligence/sources");
    const fits = async () => expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
    await page.getByTestId("source-new").click();
    await fits();
    await page.getByTestId("sources-table-open").first().click();
    await expect(page.getByTestId("source-settings")).toBeVisible();
    await fits();
    if (w === 1366) await usable(page, "/intelligence/sources");
    await page.goto("/intelligence/guides");
    await page.getByTestId("guide-node").selectOption(NODE);
    await page.getByTestId("guide-write").click();
    await fits();
    if (w === 1366) await usable(page, "/intelligence/guides");
    await page.goto("/intelligence/competitors");
    await page.getByTestId("rival-new").click();
    await page.getByTestId("rival-name").fill("A competitor with a very long name that has to wrap");
    await page.getByTestId("rival-save").click();
    await page.getByTestId("rival-open").click();
    await page.getByTestId("note-new-observed").click();
    await expect(page.getByTestId("note-form")).toBeVisible();
    await fits();
    if (w === 1366) await usable(page, "/intelligence/competitors");
  });

test("somebody limited to one property reads guides, competitors and the knowledge; the pages say why nothing can be changed", async ({ page }) => {
  const b = backend({ may: false });
  const library = { entries: [], total: 0, counts: {}, brands_without_access: [], level: "client", tenant_id: "fx-client-a", may_feed: { all: false, brand_id: null } };
  await installM37(page, { ...b.gets, context: { ...CTX_EDITOR, limited_to_property: "fx-prop-a" } }, (c) => (c.path === "clients/fx-client-a/library" && c.method === "GET" ? { body: library } : b.handler(c)));
  const why = page.getByTestId("knowledge-limit");
  await page.goto("/intelligence/competitors");
  await expect(why).toContainText("This belongs to the whole brand.");
  await expect(page.getByTestId("rival-new")).toHaveCount(0);
  await page.goto("/intelligence/guides");
  await page.getByTestId("guide-node").selectOption(NODE);
  await expect(why).toContainText("This belongs to the whole brand.");
  await expect(page.getByTestId("guide-write")).toHaveCount(0);
  await page.goto("/intelligence/feed");
  await expect(why).toContainText("This belongs to the whole brand.");
  await expect(page.getByTestId("feed-form")).toHaveCount(0);
});
