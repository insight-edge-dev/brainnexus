/**
 * Mission 48 (T06): the twenty pages of the company research. Fixture backend: what the pages say and send. The rules themselves are decided and tested in the backend
 * (tests/test_m48_company_*.py), and the whole way against the real server stands in e2e-integration/m48-company-journey.spec.ts.
 */
import { expect, test, type Page } from "@playwright/test";
import type { CiFact } from "../src/contracts/generated";
import { SCREENS, act, happened, pathOf, perYear, profileErrors, safeHref, toForm, toSettings } from "../src/lib/company-client";
import { SandboxApiError } from "../src/lib/sandbox-client";
import { usable } from "./fixtures/a11y";
import { CTX_EDITOR, CTX_VIEWER, err, installM37, posts, type Handler } from "./fixtures/m37-backend";
import { ANSWER, AT, HOLD, IDEAS, PROFILE, REVIEW, STALE, STATUS, WAITS, allGets, fact, job } from "./fixtures/m48-company";

async function open(page: Page, screen: string, o: { ctx?: unknown; kind?: "editor" | "viewer"; over?: Record<string, unknown>; handler?: Handler } = {}) {
  const log = await installM37(page, allGets(o.ctx ?? CTX_EDITOR, o.kind ?? "editor", o.over), (c, r) => {
    const own = o.handler?.(c, r);
    if (own) return own;
    // one address, three lists: what waits, what is out of date, what is known
    if (c.method === "GET" && c.path === `${AT}/statements`) {
      const q = new URLSearchParams(c.search);
      if (q.get("limit") === "1") return { body: { ...REVIEW, facts: [], total: { "evening courses": 6, "boat licences": 2 }[q.get("q") ?? ""] ?? 0 } };
      if (q.get("state") === "waiting") return { body: REVIEW };
      if (q.get("stale") === "true") return { body: STALE };
    }
    return undefined;
  });
  await page.goto(`${pathOf(screen)}?brand=fx-brand-a`);
  return log;
}

test("addresses, days and settings: only a web address is a link, an unknown day is said, and nothing of the profile gets lost", () => {
  expect([safeHref("https://a.example/x"), safeHref("javascript:alert(1)"), safeHref("data:text/html,x"), safeHref("x"), safeHref(null)]).toEqual(["https://a.example/x", null, null, null, null]);
  expect(happened({ event_from: null, event_to: null, event_confidence: "unknown" })).toBe("day not known");
  expect(happened({ event_from: "2020-05-01", event_to: "2020-05-31", event_confidence: "derived" })).toBe("1 May 2020 to 31 May 2020, worked out from the source");
  expect(perYear([{ event_from: "2019-01-01" }, { event_from: "2021-01-01" }, { event_from: null }])).toEqual([{ name: "2019", value: 1 }, { name: "2020", value: 0 }, { name: "2021", value: 1 }]);
  expect(toSettings(toForm(PROFILE.profile!.settings))).toEqual(PROFILE.profile!.settings);
  expect(Object.keys(profileErrors(toForm(null)))).toEqual(["history_from"]);
  expect(Object.keys(profileErrors({ ...toForm(null), history_from: "2030-01-01", rolling: false, history_to: "2020-01-01", website: "http://x", domains: "https://a.example", depth: "9" }, "2026-12-31")).sort()).toEqual(["depth", "domains", "history_from", "history_to", "website"]);
});

test("the same act sent again after a lost answer keeps its key; a refused act gets a new one", async () => {
  const keys: string[] = [];
  const send = (e: Error | null) => async (_p: string, _b: unknown, key: string) => { keys.push(key); if (e) throw e; return {}; };
  const lost = new SandboxApiError("no answer", 503, "BACKEND_UNAVAILABLE", null, true), refused = new SandboxApiError("no", 409, "WORK_OPEN", null, false);
  await expect(act("p", { a: 1 }, send(lost))).rejects.toThrow();
  await act("p", { a: 1 }, send(null));
  await expect(act("p", { a: 1 }, send(refused))).rejects.toThrow();
  await act("p", { a: 1 }, send(null));
  expect(keys[1]).toBe(keys[0]);
  expect(new Set(keys).size).toBe(3);
  expect(keys.every((k) => k.length >= 8)).toBe(true);
});

test("the first page names all twenty screens, and each has its own address", async ({ page }) => {
  await open(page, "overview");
  const links = page.getByTestId("company-directory").getByRole("link");
  await expect(links).toHaveCount(20);
  expect((await links.evaluateAll((l) => l.map((a) => [a.textContent, a.getAttribute("href")]))).sort()).toEqual(SCREENS.map((s) => [s.name, pathOf(s.id)]).sort());
  await expect(page.getByTestId("overview-waiting")).toContainText("4");
});

for (const s of SCREENS)
  test(`${s.name} opens at ${pathOf(s.id)} and can be used by everybody`, async ({ page }) => {
    test.setTimeout(60_000);
    await open(page, s.id);
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(s.name);
    await expect(page.getByTestId(`company-${s.id}`)).toBeVisible();
    await expect(page.getByTestId("loading-state")).toHaveCount(0);
    for (const bad of ["connection-error", "request-rejected", "not-found", "access-denied"]) await expect(page.getByTestId(bad)).toHaveCount(0);
    await usable(page, s.name);
    await page.setViewportSize({ width: 390, height: 844 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth), "the page is not wider than the phone").toBeLessThanOrEqual(1);
  });

test("a new company: the form says what is missing at the field, and sends the whole profile", async ({ page }) => {
  const log = await open(page, "configuration", {
    over: { profile: { may_change: true, profile: null, versions: [] }, status: { ...STATUS, profile: false, profile_status: null } },
    handler: (c) => (c.method === "PUT" ? { body: { profile: { ...PROFILE.profile, version: 1 }, changed: [] } } : undefined),
  });
  await page.getByTestId("profile-save").click();
  await expect(page.getByTestId("field-error")).toHaveText("Choose the first day.");
  await expect(page.getByTestId("profile-history_from")).toBeFocused();
  await page.getByTestId("profile-history_from").fill("2016-01-01");
  await page.getByTestId("profile-names").fill("Harbour School\n\n Harbour  School \nThe Harbour");
  await page.getByTestId("profile-save").click();
  await expect(page.getByTestId("profile-done")).toContainText("Saved.");
  const sent = posts(log.calls, `${AT}/profile`, "PUT")[0].body as { settings: Record<string, unknown>; expected_version: number | null };
  expect(sent.expected_version).toBeNull();
  expect(sent.settings).toMatchObject({ history_from: "2016-01-01", history_to: null, names: ["Harbour School", "The Harbour"], frequency: "manual", money_month_microcredits: 0 });
});

test("a source is approved only with its terms read and a right chosen, never by the person who proposed it", async ({ page }) => {
  const log = await open(page, "discovery", { handler: (c) => (c.method === "POST" && c.path.endsWith("/decision") ? { body: WAITS } : undefined) });
  const mine = page.locator('[data-source="s4"]'), other = page.locator('[data-source="s3"]');
  await expect(mine.getByTestId("source-approve")).toHaveCount(0);
  await expect(mine).toContainText("another person decides");
  await other.getByTestId("source-approve").click();
  const send = page.getByTestId("approve-dialog").getByRole("button", { name: "Approve this source" });
  await expect(send).toBeDisabled();
  await page.getByTestId("approve-terms").fill("https://site3.example/terms");
  await page.getByTestId("approve-read").check();
  await expect(send).toBeDisabled();
  await page.getByTestId("approve-basis").selectOption("open_license");
  await page.getByTestId("approve-ai").selectOption("allowed");
  await send.click();
  await expect(page.getByTestId("sources-done")).toContainText("Riverbank College is approved");
  expect(posts(log.calls, `${AT}/sources/s3/decision`)[0].body).toEqual({ decision: "approve", terms_url: "https://site3.example/terms", terms_read: true, permission_basis: "open_license", ai_use: "allowed", note: null, full_text: false, max_pages: 500, min_delay_ms: 2000 });
});

test("a history starts with a key, counts its parts, and is paused with a reason", async ({ page }) => {
  let jobs = [] as ReturnType<typeof job>[], tries = 0;
  const log = await open(page, "backfill", {
    handler: (c) => {
      if (c.path === `${AT}/work` && c.method === "GET") return { body: { jobs, may_change: true } };
      if (c.path === `${AT}/work`) { if (!tries++) return err(503, "BACKEND_UNAVAILABLE", "no answer"); jobs = [job()]; return { status: 202, body: jobs[0] }; }
      if (c.path.endsWith("/change")) { jobs = [job({ state: "paused", reason: "holidays", changed_by: "fx-editor" })]; return { body: jobs[0] }; }
      return undefined;
    },
  });
  await expect(page.getByTestId("backfill-from")).toHaveValue("2016-01-01");
  await page.getByTestId("backfill-from").fill("2020-01-01");
  await page.getByTestId("backfill-start").click();
  await expect(page.getByTestId("work-error")).toBeVisible();
  await page.getByTestId("backfill-start").click();
  await expect(page.getByTestId("work-done")).toContainText("26 parts");
  const starts = posts(log.calls, `${AT}/work`);
  expect(starts).toHaveLength(2);
  expect(starts[1].body).toEqual({ kind: "history", date_from: "2020-01-01", date_to: null, source_ids: [], max_pages: null });
  expect(starts[1].headers["idempotency-key"]).toBe(starts[0].headers["idempotency-key"]);
  await expect(page.getByTestId("work-parts")).toHaveText("10 of 26 parts have ended, 1 failed, 1 being read now");
  await expect(page.getByTestId("backfill-list")).not.toContainText("%");
  await page.getByTestId("work-pause").click();
  await page.getByTestId("work-dialog-reason").fill("holidays");
  await page.getByTestId("work-dialog-submit").click();
  await expect(page.getByTestId("work")).toHaveAttribute("data-state", "paused");
  await expect(page.getByTestId("work-go-on")).toBeVisible();
});

test("progress is read again while work is open, not while the page is hidden, and not after it has ended", async ({ page }) => {
  await page.clock.install();
  let state: "running" | "done" = "running";
  const log = await open(page, "progress", { handler: (c) => (c.path === `${AT}/work` ? { body: { may_change: true, jobs: [job({ state, finished_at: state === "done" ? "2026-12-30T10:00:00.000Z" : null })] } } : undefined) });
  await expect(page.getByTestId("work")).toBeVisible();
  const reads = () => log.calls.filter((c) => c.path === `${AT}/work`).length;
  const first = reads();
  await page.clock.runFor(16_000);
  await expect.poll(reads).toBeGreaterThan(first);
  await page.evaluate(() => Object.defineProperty(document, "visibilityState", { value: "hidden", configurable: true }));
  const hidden = reads();
  await page.clock.runFor(60_000);
  expect(reads()).toBe(hidden);
  state = "done";
  await page.evaluate(() => { Object.defineProperty(document, "visibilityState", { value: "visible", configurable: true }); document.dispatchEvent(new Event("visibilitychange")); });
  await expect(page.getByTestId("work")).toHaveAttribute("data-state", "done");
  const ended = reads();
  await page.clock.runFor(60_000);
  expect(reads()).toBe(ended);
});

test("only the statements a person ticked are decided, each refusal is named, and there is no button for all", async ({ page }) => {
  const log = await open(page, "review", { handler: (c) => (c.path === `${AT}/statements/decisions` ? { body: { decision: "approve", decided: 1, results: [{ fact_id: "f1", done: true, item_id: "i1", why: null }, { fact_id: "f2", done: false, item_id: null, why: "STALE" }] } } : undefined) });
  await expect(page.getByTestId("review-row")).toHaveCount(3);
  await expect(page.getByRole("button", { name: /all|every/i }).filter({ hasText: /approve|refuse/i })).toHaveCount(0);
  await expect(page.getByTestId("review-chosen")).toHaveCount(0);
  const row = page.getByTestId("review-row").first();
  for (const words of ["On 4 May 2016 Harbour School launched", "site1.example", "Published", "Collected", "80 of 100"]) await expect(row).toContainText(words);
  await page.getByTestId("pick-f1").check();
  await page.getByTestId("pick-f2").check();
  await page.getByTestId("review-approve").click();
  await expect(page.getByTestId("review-dialog-list").getByRole("listitem")).toHaveCount(2);
  await page.getByTestId("review-dialog").getByRole("button", { name: "Approve these" }).click();
  await expect(page.getByTestId("review-done")).toContainText("1 statement was approved");
  await expect(page.getByTestId("review-left")).toContainText("its page says something else now");
  expect(posts(log.calls, `${AT}/statements/decisions`)[0].body).toEqual({ fact_ids: ["f1", "f2"], decision: "approve", note: null });
});

test("words of a website stay words: no element, no script, no link out of them", async ({ page }) => {
  await open(page, "review");
  const row = page.getByTestId("review-row").nth(2);
  await expect(row).toContainText("<img src=x onerror=");
  await expect(row).toContainText("day not known");
  await expect(row).toContainText("not reported");
  await expect(row.locator("img, script, b, a")).toHaveCount(0);
  await page.goto(`${pathOf("library")}?brand=fx-brand-a`);
  await page.getByTestId("page-open").first().click();
  await expect(page.getByTestId("page-text")).toContainText("<img src=x onerror=");
  await expect(page.getByTestId("page-text").locator("*")).toHaveCount(0);
  expect(await page.evaluate(() => (window as { hit?: number }).hit)).toBeUndefined();
  for (const a of await page.locator('main a[target="_blank"], dialog a[target="_blank"]').all()) {
    expect(await a.getAttribute("rel")).toBe("noopener noreferrer");
    expect(await a.getAttribute("href")).toMatch(/^https?:/);
  }
});

test("a question is answered with statements and their sources, or held", async ({ page }) => {
  let answer = ANSWER;
  await open(page, "ask", { handler: (c) => (c.path === `${AT}/questions` ? { body: answer } : undefined) });
  await page.getByTestId("ask-text").fill(ANSWER.question);
  await page.getByTestId("ask-send").click();
  const cited = page.getByTestId("citation");
  await expect(cited).toContainText("On 4 May 2020 Harbour School launched its course number 5.");
  await expect(cited.getByRole("link")).toHaveAttribute("href", "https://site1.example/news/5");
  answer = HOLD;
  await page.getByTestId("ask-text").fill("Who owns it?");
  await page.getByTestId("ask-send").click();
  await expect(page.getByTestId("answer")).toContainText("No approved statement answers this");
  await expect(page.getByTestId("citation")).toHaveCount(0);
});

test("a statement is taken back with a reason", async ({ page }) => {
  const log = await open(page, "facts", { handler: (c) => (c.path.endsWith("/revoke") ? { body: { fact_id: "f5", state: "revoked", pieces_held: 1 } } : undefined) });
  await expect(page.getByTestId("contradiction")).toContainText("300 and 340");
  await page.getByTestId("fact-revoke").click();
  await expect(page.getByTestId("revoke-dialog-submit")).toBeDisabled();
  await page.getByTestId("revoke-dialog-reason").fill("the page was wrong");
  await page.getByTestId("revoke-dialog-submit").click();
  await expect(page.getByTestId("facts-done")).toContainText("taken back");
  expect(posts(log.calls, `${AT}/statements/f5/revoke`)[0].body).toEqual({ reason: "the page was wrong" });
});

test("chosen subjects go to the queue; one that is there already cannot be chosen", async ({ page }) => {
  const log = await open(page, "planning", { handler: (c) => (c.path === `${AT}/ideas/propose` ? { body: { added: [{ subject: IDEAS.ideas[0].subject, topic_id: "t1" }], refused: [{ subject: IDEAS.ideas[1].subject, code: "ALREADY_PLANNED", why: "this subject is planned already" }] } } : undefined) });
  await expect(page.getByTestId("pick-topic:evening")).toBeDisabled();
  await page.getByTestId("pick-new:f11").check();
  await page.getByTestId("pick-story:x").check();
  await page.getByTestId("ideas-send").click();
  await expect(page.getByTestId("ideas-done")).toContainText("1 subject waits in the queue");
  await expect(page.getByTestId("ideas-left")).toContainText("planned already");
  expect(posts(log.calls, `${AT}/ideas/propose`)[0].body).toEqual({ keys: ["new:f11", "story:x"] });
});

test("a chart gives its numbers as a table, and coverage claims nothing about the internet", async ({ page }) => {
  await open(page, "coverage");
  await expect(page.getByTestId("coverage-count")).toContainText("110 of 119 pages that 1 approved source lists itself were read.");
  await expect(page.getByTestId("coverage-meaning")).toContainText("is not known and not counted");
  await expect(page.locator("main")).not.toContainText("%");
  await page.getByTestId("bars-table").click();
  await expect(page.getByTestId("bars").getByRole("row")).toHaveCount(12);
});

test("switched off, no way out and paused are said on every screen", async ({ page }) => {
  await open(page, "backfill", { over: { status: { ...STATUS, collecting: false, way_out: { open: false, why: "two administrators record this first" }, profile_status: "paused" } } });
  await expect(page.getByTestId("company-off")).toContainText("Collection is switched off on this installation.");
  await expect(page.getByTestId("company-no-way")).toContainText("Two administrators record this first.");
  await expect(page.getByTestId("company-paused")).toBeVisible();
});

test("a refusal is shown in words and nothing of the research stands beside it", async ({ page }) => {
  await open(page, "library", { handler: (c) => (c.path === `${AT}/status` ? err(403, "SCOPE_DENIED", "this brand is not yours") : undefined) });
  await expect(page.getByTestId("access-denied")).toContainText("this brand is not yours");
  await expect(page.getByTestId("page-row")).toHaveCount(0);
});

test("an account that only reads sees the statements and no button that would be refused", async ({ page }) => {
  const closed = (f: CiFact) => ({ ...f, may_decide: false });
  const handler: Handler = (c) => (c.method === "GET" && c.path === `${AT}/statements` ? { body: { ...REVIEW, may_change: false, facts: [fact(1), fact(2)].map(closed) } } : undefined);
  await open(page, "review", { ctx: CTX_VIEWER, kind: "viewer", handler });
  await expect(page.getByTestId("review-row")).toHaveCount(2);
  await expect(page.getByTestId("looks-only")).toBeVisible();
  await expect(page.locator('main input[type="checkbox"]')).toHaveCount(0);
  await page.goto(pathOf("ask"));
  await expect(page.getByTestId("looks-only")).toBeVisible();
  await expect(page.getByTestId("ask-send")).toHaveCount(0);
});

test("the Training Center leads to it", async ({ page }) => {
  await installM37(page, allGets(CTX_EDITOR));
  await page.goto("/intelligence/company?brand=fx-brand-a");
  await expect(page.getByTestId("page-tabs").getByRole("link", { name: "Company research" })).toHaveAttribute("aria-current", "page");
  await expect(page.getByTestId("page-tabs").getByRole("link", { name: "Training Center" })).toBeVisible();
});
