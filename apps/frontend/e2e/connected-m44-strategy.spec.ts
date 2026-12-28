/**
 * Mission 44: the content strategy of a brand, the origin of a release and an unfinished run, against the hermetic fixture
 * backend. What the backend decides is proved by test_m44_content_strategy.py, test_m44_release_manifest.py and
 * test_m44_run_recovery.py. Every value here is invented for the test.
 */
import { expect, test, type Page } from "@playwright/test";
import { CTX_ADMIN, CTX_APPROVER, CTX_EDITOR, installM37, m37Gets, posts, type Call, type Reply } from "./fixtures/m37-backend";

type Ctx = Parameters<typeof m37Gets>[0];
const install = (page: Page, ctx: Ctx, gets: Record<string, unknown>, h?: (c: Call) => Reply | undefined) => installM37(page, { ...m37Gets(ctx), ...gets }, (c) => h?.(c) as Reply);

const PLAN = {
  goals: ["More people bake at home"], audience: "People who bake bread for the first time",
  pillars: [{ name: "Bread dough", share: 60, words: ["flour"] }, { name: "Crust", share: 40, words: [] }],
  channels: [{ platform: "youtube", formats: ["youtube_short"], posts_per_week: 3 }],
  tone: ["Plain words."], languages: ["en", "hi"], avoid: ["gold loan"], kpis: [{ metric: "views", target: null }],
};
const version = (over: Record<string, unknown> = {}) => ({
  strategy_id: "5b0f3c0a-0000-4000-8000-000000000001", ref: "strategy:brand:5b0f3c0a-0000-4000-8000-000000000001:v2", tenant_id: "fx-client-a", brand_id: "fx-brand-a",
  version: 2, status: "APPROVED", payload: PLAN, payload_sha256: "a".repeat(64), source: "person", basis: {}, valid_from: "2026-12-26", valid_to: null, expired: false,
  created_by: "fx-editor", edited_by: "fx-editor", created_at: "2026-12-26T08:00:00.000Z", updated_at: "2026-12-26T08:00:00.000Z", submitted_at: "2026-12-26T08:10:00.000Z",
  decided_by: "fx-approver", decided_at: "2026-12-26T09:00:00.000Z", decision_note: null, can: { edit: false, submit: false, decide: false, withdraw: true }, waits_for: null, ...over,
});
const overview = (versions: unknown[], inForce: string | null, over: Record<string, unknown> = {}) => ({
  tenant_id: "fx-client-a", brand_id: "fx-brand-a", in_force: inForce, versions, used_by_runs: 4, planned_items: 7, can_write: true,
  note: inForce ? "Planning, calendar and scripts follow this version." : "No approved strategy is in force.", ...over,
});

test("strategy: a suggestion names its sources and leaves open what nobody told; it is saved as a draft", async ({ page }) => {
  const log = await install(page, CTX_EDITOR, {
    "content-strategy": overview([], null),
    "content-strategy/proposal": {
      tenant_id: "fx-client-a", brand_id: "fx-brand-a", is_proposal: true, suggested: { pillars: PLAN.pillars, languages: ["en"] },
      basis: { pillars: { from: "the approved notes of this brand", refs: ["item:1", "item:2"] }, languages: { from: "the brand's settings", refs: [] } },
      open: { goals: "nobody has written a goal for this brand", audience: "no approved note describes the audience" },
      valid_from: "2026-12-26", valid_to: "2027-03-26", note: "A suggestion. It counts for nothing until a person has completed it and another has approved it.",
    },
  }, (c) => (c.method === "PUT" && c.path === "content-strategy/draft" ? { body: version({ status: "DRAFT", version: 1, decided_by: null, decided_at: null }) } : undefined));
  await page.goto("/workspace/strategy");
  await expect(page.getByTestId("strategy-now")).toContainText("No approved strategy yet");
  await page.getByTestId("strategy-suggest").click();
  await expect(page.getByTestId("strategy-proposal-note")).toContainText("counts for nothing");
  await expect(page.getByTestId("strategy-form")).toContainText("the approved notes of this brand");
  await expect(page.getByTestId("strategy-form")).toContainText("nobody has written a goal for this brand");
  await expect(page.getByTestId("strategy-pillar")).toHaveCount(2);
  await page.getByTestId("strategy-save").click(); // what is missing is said, nothing is sent
  await expect(page.getByTestId("strategy-errors")).toBeVisible();
  expect(posts(log.calls, "content-strategy/draft", "PUT")).toEqual([]);
  await page.getByTestId("strategy-goals").fill("More people bake at home");
  await page.getByTestId("strategy-audience").fill(PLAN.audience);
  await page.getByTestId("strategy-tone").fill("Plain words.");
  if (process.env.BN_SHOTS) await page.screenshot({ path: `${process.env.BN_SHOTS}/strategy-form.png`, fullPage: true });
  await page.getByTestId("strategy-save").click();
  await expect.poll(() => posts(log.calls, "content-strategy/draft", "PUT").length).toBe(1);
  expect(posts(log.calls, "content-strategy/draft", "PUT")[0].body).toMatchObject({ brand_id: "fx-brand-a", from_proposal: true, strategy: { goals: ["More people bake at home"], pillars: [{ name: "Bread dough", share: 60 }, { share: 40 }] } });
  expect(log.external).toEqual([]);
});

test("strategy: the version in force says who approved it and what follows it; another person decides on the next", async ({ page }) => {
  const next = version({ strategy_id: "5b0f3c0a-0000-4000-8000-000000000002", version: 3, status: "SUBMITTED", decided_by: null, decided_at: null, can: { edit: false, submit: false, decide: true, withdraw: false }, waits_for: "another approver of the client" });
  const log = await install(page, CTX_APPROVER, { "content-strategy": overview([next, version()], version().strategy_id) }, (c) => (c.method === "POST" && c.path.endsWith("/decision") ? { body: { ...next, status: "REJECTED" } } : undefined));
  await page.goto("/workspace/strategy");
  await expect(page.getByTestId("strategy-now")).toContainText("In force: version 2");
  await expect(page.getByTestId("strategy-now")).toContainText(/Approved by fx-approver.*4 production run\(s\) and 7 calendar item\(s\)/);
  await expect(page.getByTestId("strategy-version")).toHaveCount(2);
  if (process.env.BN_SHOTS) await page.screenshot({ path: `${process.env.BN_SHOTS}/strategy.png`, fullPage: true });
  await page.getByTestId("strategy-refuse").click();
  await page.getByRole("dialog").getByRole("textbox").fill("The tone is missing a rule");
  await page.getByRole("dialog").getByRole("button", { name: /send back|refuse|reject/i }).click();
  await expect.poll(() => log.calls.filter((c) => c.path.endsWith("/decision")).length).toBe(1);
  expect(log.calls.find((c) => c.path.endsWith("/decision"))?.body).toMatchObject({ approve: false, note: "The tone is missing a rule" });
});

const STEP = (over: Record<string, unknown> = {}) => ({ ref: `step:${String(over.title ?? "Film the first loaf")}`, after: [], waits_for: [], done: null, can_mark: true, question_id: null, behind: null, tenant_id: "fx-client-a", brand_id: "fx-brand-a", rank: 1, title: "Film the first loaf", goal: PLAN.goals[0], owner: "fx-editor", owner_name: "Fixture Editor", due: "2026-12-28", metric: "views", target: 100, state: "this_week", strategy_version: 2, approved_by: "fx-approver", conflicts: [], ...over });

const ENTRY = (over: Record<string, unknown> = {}) => ({ ...STEP(), kind: "step", client_name: "Client A", brand_name: "Brand A", property_id: null, unit: null, gaps: [], ...over });

test("strategy: a step says who does what for which goal until when; what is missing is named before it is sent", async ({ page }) => {
  const log = await install(page, CTX_EDITOR, { "content-strategy/priorities": { as_of: "2026-12-27", more: 0, brands_without_steps: 0, incomplete: 0, items: [ENTRY()] }, "content-strategy": overview([version()], version().strategy_id, { team: [{ actor_id: "fx-editor", name: "Fixture Editor" }], next_steps: [STEP(), STEP({ title: "Answer the questions", rank: 2, state: "stopped", conflicts: [{ text: "All work of this brand is stopped by a platform administrator.", evidence: "the stop of the work (brand)" }] })] }) },
    (c) => (c.method === "PUT" && c.path === "content-strategy/draft" ? { body: version({ status: "DRAFT", version: 3 }) } : undefined));
  await page.goto("/workspace/strategy");
  const steps = page.getByTestId("plan-steps").getByTestId("plan-step");
  await expect(page.getByTestId("priorities").getByTestId("plan-step")).toHaveCount(1);
  await expect(steps).toHaveCount(2);
  await expect(steps.first()).toContainText("Fixture Editor, until 28 Dec 2026. For: More people bake at home.");
  await expect(page.getByTestId("plan-conflict")).toContainText("Seen in the stop of the work (brand)");
  await page.getByTestId("strategy-edit").click();
  await page.getByTestId("strategy-goals").fill("");
  await expect(page.getByTestId("strategy-add-step")).toBeDisabled();
  await expect(page.getByTestId("step-why")).toContainText("Write a goal first");
  await page.getByTestId("strategy-goals").fill("More people bake at home");
  await page.getByTestId("strategy-add-step").click();
  await page.getByTestId("strategy-save").click();
  await expect(page.getByTestId("strategy-errors")).toContainText("Step 1 still needs what is done, who does it, a day.");
  expect(posts(log.calls, "content-strategy/draft", "PUT")).toEqual([]);
  await page.getByTestId("step-title").fill("Film the first loaf");
  await page.getByTestId("step-owner").selectOption("fx-editor");
  await page.getByTestId("step-due").fill("2027-01-05");
  await page.getByTestId("step-target").fill("250");
  await page.getByTestId("strategy-assumptions").fill("The shop answers within a day.");
  for (const width of [390, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(1);
    if (process.env.BN_E2E_SHOTS) await page.screenshot({ path: `${process.env.BN_E2E_SHOTS}/strategy-steps-${width}.png`, fullPage: true });
  }
  await page.getByTestId("strategy-save").click();
  await expect.poll(() => posts(log.calls, "content-strategy/draft", "PUT").length).toBe(1);
  expect(posts(log.calls, "content-strategy/draft", "PUT")[0].body).toMatchObject({ strategy: { assumptions: ["The shop answers within a day."], steps: [{ title: "Film the first loaf", goal: "More people bake at home", owner: "fx-editor", due: "2027-01-05", metric: "views", target: 250 }] } });
});

test("one list for the brands of a client: a launch nobody answers for stands above the step and the goal", async ({ page }) => {
  await install(page, CTX_EDITOR, { "content-strategy": overview([], null), "content-strategy/priorities": { as_of: "2026-12-27", more: 0, brands_without_steps: 1, incomplete: 1, items: [
    ENTRY({ kind: "launch", property_id: "fx-p1", title: "Finish the launch of Page one", goal: "Still open: goals", owner: null, owner_name: null, due: null, metric: "open points", target: 0, state: "open", strategy_version: null, approved_by: null, gaps: ["Nobody answers for it yet.", "It has no date yet."] }),
    ENTRY(), ENTRY({ kind: "goal", property_id: "fx-p2", title: "approved posts: Page two", goal: "Page two", metric: "approved posts", target: 30, unit: "posts", state: "later", strategy_version: null, approved_by: null })] } });
  await page.goto("/workspace/strategy");
  const rows = page.getByTestId("priorities").getByTestId("plan-step");
  await expect(rows).toHaveCount(3);
  await expect(rows.nth(0)).toContainText("Not complete");
  await expect(rows.nth(0)).toContainText("Launch. Brand A. Nobody yet, no date. Still open: goals. Done when no point is open.");
  await expect(rows.nth(0).getByTestId("plan-gap")).toHaveText(["Nobody answers for it yet.", "It has no date yet."]);
  await expect(rows.nth(0).getByRole("link")).toHaveAttribute("href", "/onboarding?tenant=fx-client-a&brand=fx-brand-a");
  await expect(rows.nth(2)).toContainText("Measured by approved posts, target 30 posts.");
  await expect(page.getByTestId("priorities")).toContainText("1 without a person or a date stands at the top.");
  for (const width of [390, 1440]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(1);
    if (process.env.BN_E2E_SHOTS) await page.screenshot({ path: `${process.env.BN_E2E_SHOTS}/priorities-${width}.png`, fullPage: true });
  }
});

test("Super Admin: the next steps of all clients in one order, each with its client, person and what stands against it", async ({ page }) => {
  await install(page, CTX_ADMIN, { "platform/content-strategies": { items: [] }, "platform/priorities": { as_of: "2026-12-27", more: 0, brands_without_steps: 1, incomplete: 0, items: [
    ENTRY({ kind: "trial", title: "A new version on trial is held: Script of a real piece", goal: "Held by the system since 2026-12-27: its pieces were approved as written less often. New pieces work with the version before.", owner: null, owner_name: null, due: null, metric: "decision", target: null, state: "open", strategy_version: null, approved_by: null, gaps: ["A person has to decide: stop the trial, or let it go on with a reason."] }),
    ENTRY({ state: "late", conflicts: [{ text: "The person who should do it is not an active member of the team any more.", evidence: "the team list, 2026-12-27" }] }),
    ENTRY({ tenant_id: "fx-client-b", brand_id: "fx-brand-b", title: "Ask for reviews", state: "later", client_name: "Client B", brand_name: "Brand B" })] } });
  await page.goto("/platform/strategies");
  await expect(page.getByTestId("plan-step")).toHaveCount(3);
  const trial = page.getByTestId("plan-step").first();
  await expect(trial).toContainText("Held");
  await expect(trial).toContainText("Trial of an instruction. Client A, Brand A. Held by the system since");
  await expect(trial).not.toContainText("Nobody yet");
  await expect(trial.getByTestId("plan-gap")).toContainText("stop the trial, or let it go on");
  await expect(trial.getByRole("link")).toHaveAttribute("href", "/prompts?tenant=fx-client-a&brand=fx-brand-a");
  await expect(page.getByTestId("plan-step").nth(1)).toContainText("Step of the strategy. Client A, Brand A. Fixture Editor");
  await expect(page.getByTestId("plan-conflict")).toContainText("Seen in the team list");
  await expect(page.getByTestId("plan-step").nth(2).getByRole("link")).toHaveAttribute("href", "/workspace/strategy?tenant=fx-client-b&brand=fx-brand-b");
  await expect(page.getByTestId("priorities")).toContainText("1 brand has no approved steps.");
});

test("Super Admin: where every brand stands, and an unsigned release is called unsigned", async ({ page }) => {
  const log = await install(page, CTX_ADMIN, {
    "platform/content-strategies": { items: [
      { tenant_id: "fx-client-a", client_name: "Client A", brand_id: "fx-brand-a", brand_name: "Brand A", in_force_version: 2, valid_to: null, latest_version: 3, latest_status: "SUBMITTED" },
      { tenant_id: "fx-client-b", client_name: "Client B", brand_id: "fx-brand-b", brand_name: "Brand B", in_force_version: null, valid_to: null, latest_version: null, latest_status: null }] },
    "platform/release": { state: "UNSIGNED", text: "nobody has signed this release", signed_at: null, key_id: null, release: "5.0.2-RC4", one_number: null, numbers: [], manifest: {
      source: { commit: "c".repeat(40), tree: "d".repeat(40), uncommitted_files: 0 }, migration_head: "0057_final_directive", sbom: { packages: 498, sha256: "e".repeat(64) },
      digests: { api_contract: "f".repeat(64), backend_lockfile: "1".repeat(64), frontend_lockfile: "2".repeat(64) }, images: [{ image: "postgres:16", digest: null }], tests: [],
      manifest_sha256: "3".repeat(64), created_at: "2026-12-26T08:00:00.000Z" } },
  });
  await page.goto("/platform/strategies");
  await expect(page.getByTestId("strategies-row")).toHaveCount(2);
  await page.goto("/platform/release");
  await expect(page.locator('[data-testid="release"][data-state="UNSIGNED"]')).toContainText("nobody has signed this release");
  await expect(page.getByTestId("release")).toContainText("none named");
  if (process.env.BN_SHOTS) await page.screenshot({ path: `${process.env.BN_SHOTS}/release.png`, fullPage: true });
  expect(log.external).toEqual([]);
});

test("a run whose program stopped: the page says why it stands still and ends it with a reason", async ({ page }) => {
  const id = "7c0f3c0a-0000-4000-8000-000000000009";
  let ended = false;
  const run = () => ({
    kind: "workflow", id, tenant_id: "fx-client-a", brand_id: "fx-brand-a", title: "Explain the crust", workflow: "W09", state: ended ? "cancelled" : "running", error_code: null,
    created_at: "2026-12-20T08:00:00.000Z", updated_at: "2026-12-20T08:01:00.000Z", attempt: 1, correlation_id: null, started_by: "fx-editor", parent: null, content_id: null, automation_id: null,
    production_run_id: null, test_run: false, client_view: false, unfinished: ended ? null : { can_end: true, can_continue: true, text: "The program that worked on this run has stopped. It waits for no decision and does not go on by itself: continue it or end it." },
    nodes: [], edges: [], timeline: [], current: [], next: [], moving: !ended, stalled: !ended, origin: "simulated", revision: ended ? "2" : "1", duration_ms: null, files: [], totals: null, costs_visible: false, output: null,
  });
  const log = await install(page, CTX_EDITOR, {}, (c) => {
    if (c.method === "GET" && c.path === `executions/workflow/${id}/graph`) return { body: run() };
    if (c.method === "POST" && c.path === `executions/workflow/${id}/end`) { ended = true; return { body: { id, result: "ended", status: "CANCELLED", scheduler: "terminated", approval_id: null } }; }
    return undefined;
  });
  await page.goto(`/executions/workflow/${id}`);
  await expect(page.getByTestId("run-unfinished")).toContainText("waits for no decision");
  await expect(page.getByTestId("run-continue")).toBeVisible();
  if (process.env.BN_SHOTS) await page.screenshot({ path: `${process.env.BN_SHOTS}/run.png`, fullPage: true });
  await page.getByTestId("run-end").click();
  await page.getByRole("dialog").getByRole("textbox").fill("left over from an old session");
  await page.getByRole("dialog").getByRole("button", { name: "End the run" }).click();
  await expect(page.getByTestId("run-unfinished")).toHaveCount(0);
  expect(posts(log.calls, `executions/workflow/${id}/end`)[0].body).toEqual({ reason: "left over from an old session" });
});

test("strategy: somebody of one property reads it and is told who changes it", async ({ page }) => {
  await install(page, { ...CTX_EDITOR, limited_to_property: "fx-prop-a" } as Ctx, {
    "content-strategy": overview([version({ can: { edit: false, submit: false, decide: false, withdraw: false } })], version().strategy_id, { can_write: false }),
  });
  await page.goto("/workspace/strategy");
  await expect(page.getByTestId("strategy-limit")).toContainText("This belongs to the whole brand.");
  await expect(page.getByTestId("strategy-edit")).toHaveCount(0);
});
