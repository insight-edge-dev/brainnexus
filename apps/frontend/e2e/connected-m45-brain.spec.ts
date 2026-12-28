/**
 * Mission 45, brain lane: the pages on which a person sees what the agents know, what people taught them, and how an
 * instruction changes, against the hermetic fixture backend. Each action has to reach the server with its own path and
 * body, a role that may not act sees why, and a missing record is said and not hidden. Fixtures are synthetic; the
 * server's own behaviour is covered by tests/test_m45_intelligence_use.py and tests/test_m45_experiments.py.
 */
import { expect, test, type Page } from "@playwright/test";
import type { AgentKnowledgeList, ContextPassport, EngineChange, EngineLine, EngineOption, EngineResults, Experiment, ExperimentList, LearningInsightList, ObservationResultList, PromptDraft, PromptRegistryOut, PromptSpecialists, PromptTargetList, PromptTrial, ResearchHistory, ResourceUse, RoleExampleList, SignalPiece, SubjectsFound, WorkRegistry } from "../src/contracts/generated";
import { usable } from "./fixtures/a11y";
import { MOCK_RESEARCH_CONNECTORS } from "../src/mock/research";
import { portalMe } from "./fixtures/m41-backend";
import { CTX_ADMIN, CTX_APPROVER, CTX_EDITOR, CTX_VIEWER, err, installM37, m37Gets, posts, summary, type Handler } from "./fixtures/m37-backend";

const T = "2026-12-27T01:00:00.000Z";
const TEN = "fx-client-a";
const BR = "fx-brand-a";
const EXEC = "20000000-0000-4000-8000-000000000001";
const OF = { tenant_id: TEN, brand_id: BR };

const AGENTS: AgentKnowledgeList = {
  brand_id: BR,
  items: [
    { role_id: "A12", name: "Brand strategist", department: "Strategy", why: "Has to know the brand.", needs: [{ source: "brand", label: "Memory of the brand", stored: true, count: 4 }, { source: "voice", label: "Brand voice", stored: false, count: null }], times: 3, with_knowledge: 2, last_at: T },
    { role_id: "A14", name: "Topic scout", department: "Research", why: "Looks for subjects.", needs: [{ source: "category", label: "Knowledge of the industry", stored: true, count: 7 }], times: 0, with_knowledge: 0, last_at: null },
    { role_id: "A60", name: "Bookkeeper of runs", department: "Operations", why: "Works with figures of the system.", needs: [], times: 1, with_knowledge: 0, last_at: T },
  ],
};
const PASSPORT: ContextPassport = {
  context_id: "fx-ctx-1", role_id: "A14", role_name: "Topic scout", task: "Topic ideas", workflow: "Weekly plan", read_at: T, recorded_at: T, sha256: "d".repeat(64), prompt_sha256: "e".repeat(64),
  instruction: "topic ideas", instruction_version: "A14/C018@r2", answered_by: "written_rules", search: "words", voice_version: "f".repeat(64), rules_version: 2,
  allowed_by: { grants: 1, niches: ["Food › Bread"] }, learning: [{ ref: "learning:brand:fx:v1", version: 1, synthetic: true }], market: [], market_waiting: 2, results: [], own: [], missing: ["Results of earlier pieces"],
  examples: { sha256: "c".repeat(64), use: "rules", same_wording: true, good: "Handed well", bad: "Handed badly" },
  entries: [
    { ref: "client:1", level: "client", title: "Our hydration notes", node_path: "Food › Bread", version: 2, age_days: 3, approved: true, synthetic: true, use: "named", why: "the words fit", now: "withdrawn", now_text: "Withdrawn since", freshness: "fresh", expires_at: null, trust: null },
    { ref: "shared:1", level: "shared", title: null, node_path: "Food › Bread", version: 1, age_days: 0, approved: true, synthetic: true, use: "found", why: null, now: "in_use", now_text: "In use", freshness: "fresh", expires_at: null, trust: null },
  ],
};
const PLANNED: ContextPassport = { ...PASSPORT, plans: [{ ref: "plan:1", kind: "season", title: "stollen", says: "stollen is in season (15 November to 6 January)", source: "Orders of the last years", approved_by: "fx-second", use: "given" }] };
const INSIGHTS: LearningInsightList = {
  tenant_id: TEN, brand_id: BR, observations_total: 2,
  observations: [
    { id: "fx-o1", kind: "change_request", piece: EXEC, said: "Please open with a question.", at: T, practice: true, version: 1 },
    { id: "fx-o2", kind: "rejection", piece: EXEC, said: "Skip the review.", at: T, practice: true, version: 1 },
  ],
  insights: [{ key: "fx-key-1", text: "Please open with a question.", part: "opening", part_label: "the opening", people: 1, pieces: 1, certainty: "little", certainty_text: "Said once about one piece.", practice: true, state: "open", evidence: [{ id: "fx-o1", kind: "change_request", piece: EXEC, at: T, practice: true, version: 1 }], proposal_id: null, proposal_status: null, set_aside: null }],
  not_usable: [{ id: "fx-o2", source: "rejection", text: "Skip the review.", why: "it would go around an approval" }],
};
const experiment = (over: Partial<Experiment> = {}): Experiment => ({
  ...OF, experiment_id: "fx-exp-1", account_id: "fx-acc-yt", format: "youtube_short", question: "Which opening keeps people?", variable: "opening", variable_label: "The opening", version_a: "Opens with a statement", version_b: "Opens with a question",
  metric: "views", metric_label: "Views", window_days: 7, pieces_per_version: 10, created_by: "fx-other", created_at: T, events: [], pieces: [], next_version: null, proposal_id: null, state: "waiting_for_approval",
  result: { state: "collecting", measured_a: 0, measured_b: 0, needed: 10, practice: false, may_be_put_forward: false, text: "0 of 20 pieces are measured." }, ...over,
});
const experiments = (items: Experiment[]): ExperimentList => ({
  ...OF, items, fewest_pieces: 10, accounts: [{ account_id: "fx-acc-yt", name: "Bread channel" }], can_join: [{ job_id: "fx-job-1", account_id: "fx-acc-yt", format: "youtube_short", title: "Feeding a starter", practice: true }],
  metrics: [{ key: "views", label: "Views" }], variables: [{ key: "opening", label: "The opening" }],
});
const TARGETS: PromptTargetList = { items: [{ role_id: "A14", capability_id: "C018", role_name: "Topic scout", used_for: ["Topic ideas"], active_version_id: null }], synthetic: true };
const draft = (over: Partial<PromptDraft> = {}): PromptDraft => ({
  draft_id: "fx-draft-1", role_id: "A14", capability_id: "C018", used_for: ["Topic ideas"], based_on: "rules", revision: 1, reason: "Subjects are too broad.", saved_by: "fx-editor", saved_at: T, origin: {}, sections: { task_guidance: ["Name one narrow subject."] }, state: "draft", test: null, approval_id: null, execution_id: null, ...over,
});
const TESTED = draft({
  state: "tested",
  test: { task: "Topic ideas", topic: "sourdough starter", active_version: "rules", rules: "Use approved facts only.", before: "", after: "Name one narrow subject.", added: ["Name one narrow subject."], changes_something: true, passed: true, model_asked: false, knowledge: [], missing: [], limits: "It shows the request, not the quality of an answer.", checks: [{ case_id: "c1", category: "safety", critical: true, split: "held_out", what: "The fixed rules are still there", before: true, after: true }] },
});

const specialists = (over: Partial<PromptSpecialists> = {}): PromptSpecialists => ({
  brand_id: BR, available: true, can_ask: true, advice: [],
  specialists: [
    { role_id: "A49", name: "Chief architect", looks_after: [], asked_30_days: 0, asked_total: 0, last_asked_at: null },
    { role_id: "A56", name: "Specialist for words", looks_after: ["Topic scout", "Writer"], asked_30_days: 2, asked_total: 5, last_asked_at: T },
  ], ...over,
});

const WORK: WorkRegistry = {
  brand_id: BR, version: "a".repeat(64),
  workflows: [{ id: "W09", name: "Short video", state: "stopped", state_text: "Stops before publication, which is switched off", runs: 3, last_at: T, starts_when: "an approved brief", when_it_fails: "a person checks", steps_that_work: 1, steps: [
    { place: 1, agent_id: "A15", agent: "Writer", result: "Short script", condition: "claims are supported", state: "works", state_text: "Works" },
    { place: 2, agent_id: "A28", agent: "Channel agent", result: "Publication", condition: "a person approved", state: "stopped", state_text: "Stops before publication, which is switched off" },
  ] }],
  agents: [
    { id: "A15", name: "Writer", department: "Editorial", state: "works", state_text: "Works", runs: 3, last_at: T, may_decide: "drafts only", tools: ["draft authoring"], waits_for: ["A28"], waited_for_by: [], abilities: ["C021"], workflows: ["W09"], mission: "Writes the words of one piece.", gets: ["an approved brief"], gives: ["a draft"], in_charge: "Editorial lead", tests: 2, group: "approved", own_steps_in: ["W09"], advises_in: [], used_text: "One workflow." },
    { id: "A28", name: "Channel agent", department: "Channels", state: "not_built", state_text: "Not built yet", runs: 0, last_at: null, may_decide: "nothing", tools: [], waits_for: [], waited_for_by: ["A15"], abilities: [], workflows: ["W09"], mission: "Prepares a piece for one channel.", gets: ["an approved piece"], gives: ["a package for the channel"], in_charge: "Channel lead", tests: 1, group: "added", own_steps_in: [], advises_in: ["W09"], used_text: "Used by no workflow. A person can ask it for advice on a finished run; its answer changes nothing by itself." },
  ],
  abilities: [{ id: "C021", name: "Script", platform: "Cross-platform", department: "Editorial", agent_id: "A15", agent: "Writer", state: "works", state_text: "Works", runs: 3, last_at: T, priority: "P1", workflows: ["W09"], tools: ["draft authoring"], versions: ["1.2.0"], tests: 4, asks_a_model: true, formats: ["short", "article"], checked_by: ["A16"], figures: [{ platform: "YouTube", names: ["Average time watched"], gap: null }, { platform: "Google / Search", names: [], gap: "This platform reports no figure that fits this part." }] },
    { id: "C058", name: "Chapters", platform: "YouTube", department: "Editorial", agent_id: "A15", agent: "Writer", state: "works", state_text: "Works", runs: 0, last_at: null, priority: "P1", workflows: ["W09"], tools: [], versions: ["1.0.0-sandbox"], tests: 2, asks_a_model: false, formats: ["long"], checked_by: [], figures: [{ platform: "YouTube", names: [], gap: "No platform reports a figure for this part alone." }] }],
  formats: [{ key: "short", platform: "YouTube", name: "Short" }, { key: "long", platform: "YouTube", name: "Long video" }, { key: "article", platform: "Google / Search", name: "Article or page" }],
  tools: [{ name: "draft authoring", agents: ["Writer"], used_by: ["Script"] }],
  refused_tools: [{ execution_id: EXEC, workflow_id: "W09", message: "tool 'payment' is not in the step allowlist", at: T }],
};

const line = (over: Partial<EngineLine>): EngineLine => ({
  provider_id: "elevenlabs", model_id: "eleven_v3", operation: "speech", practice: false, orders: 12, delivered: 11, failed: 1, unclear: 0, usual_ms: 4000, charged_microcredits: 11_000_000, charged_per_order_microcredits: 1_000_000,
  pieces: 11, reviewed: 3, approved: 2, sent_back: 1, rejected: 0, comparable: false, note: "Too few reviewed pieces to compare: 10 per engine are needed, this one has 3.", first_at: T, last_at: T, ...over,
});
const CHEAPER = { id: "engine:narration:elevenlabs>openai", setting: "narration" as const, from_value: "elevenlabs", to_value: "openai", saving_pct: 60 };
const OPTION: EngineOption = { ...CHEAPER, state: "ready", per: "order", charged_before_microcredits: 1_000_000, charged_after_microcredits: 400_000, approved_before_pct: 80, approved_after_pct: 90, reviewed_before: 12, reviewed_after: 11, usual_before_ms: 4000, usual_after_ms: 6500 };
const CHANGE: EngineChange = { ...CHEAPER, execution_id: EXEC, applied: true, why: "Changed from elevenlabs to openai for this brand.", own_before: null, at: T, taken_back: null, can_go_back: true };
const ENGINES: EngineResults = { brand_id: BR, enough: 10, options: [], changes: [], lines: [line({}), line({ provider_id: "mock", model_id: "mock-text", operation: "text", practice: true, charged_microcredits: null, charged_per_order_microcredits: null, pieces: 0, reviewed: 0, approved: 0, sent_back: 0, note: "Practice orders say nothing about the quality or the price of an engine." })] };

const amount = { steps: 4, measured: 3, not_measured: 1, cpu_ms: 1500, most_cpu_ms: 900, memory_mb: 512 };
const NOTHING = { cpu_ms: null, most_cpu_ms: null, memory_mb: null };
const RESOURCES: ResourceUse = {
  brand_id: BR, hours: 24, brand: { ...amount, steps: 9, not_measured: 6 }, client: null, without_role: { steps: 3, measured: 0, not_measured: 3, ...NOTHING }, resting: ["Topic scout"],
  roles: [{ id: "A15", name: "Writer", ...amount }, { id: "A28", name: "Channel agent", steps: 2, measured: 0, not_measured: 2, ...NOTHING }],
};

const sample = (n: string) => ({ asked: `Asked ${n}`, handed: `Handed ${n}`, why: `Because ${n}`, test: "test_fixture::test_it" });
const UNSAID = { evaluations: [], like_good: 0, like_bad: 0 };
const EXAMPLES: RoleExampleList = {
  note: "Invented example. No client, figure or piece in it is real.", judged: 0, may_record: false, may_evaluate: ["brand", "client"], effect: "NONE",
  verdicts: [{ key: "fits", label: "The role does what it should" }, { key: "with_changes", label: "The role fits after a change" }],
  roles: [{ role_id: "A15", example_sha256: "c".repeat(64), good: sample("well"), bad: sample("badly"), judgement: null, earlier: [], ...UNSAID }, { role_id: "A28", example_sha256: "d".repeat(64), good: sample("well"), bad: { ...sample("badly"), test: null }, judgement: null, earlier: [], ...UNSAID }],
};

const extra: Record<string, unknown> = {
  "work-registry/examples": EXAMPLES,
  "work-registry/resources": RESOURCES,
  "work-registry/engines": ENGINES,
  "work-registry": WORK,
  "agents/knowledge": AGENTS,
  "learning/insights": INSIGHTS,
  "learning/experiments": experiments([]),
  "learning/proposals": { ...OF, scope_level: "brand", proposals: [], active_weights: { relevance: 0.6, freshness: 0.2, level_brand: 0.2, level_client: 0.15, level_shared: 0.1 }, active_weights_source: "default", benchmark_id: "fx", fine_tuning: false, cross_client_learning: false, label: "fixture" },
  "learning/benchmark": { benchmark_id: "fx", benchmark_sha256: "b".repeat(64), synthetic: true, counts_as_evidence: false, cases: [], default_weights: { relevance: 0.6, freshness: 0.2, level_brand: 0.2, level_client: 0.15, level_shared: 0.1 }, label: "fixture" },
  brands: { items: [{ brand_id: BR, tenant_id: TEN, name: "Fixture Brand A", voice_summary: "", memory_item_count: 0, synthetic: true }], next_cursor: null, synthetic: true },
  "prompts/targets": TARGETS,
  "prompts/optimizations": { items: [], next_cursor: null, synthetic: true },
  "prompts/drafts": { brand_id: BR, items: [] },
  "prompts/trials": { brand_id: BR, items: [] },
  "prompts/specialists": specialists(),
  "research/subjects": { brand_id: BR, engines: [], items: [] },
  "research/observations": { brand_id: BR, limited: false, items: [], more: 0, sources: [], pieces_not_recorded: 0 },
  "prompts/versions/compare": { brand_id: BR, items: [{ version_id: null, runs: 2, written_by_model: 0, pieces: [{ execution_id: EXEC, topic: "Feeding a starter", at: T, practice: true }] }] },
  "prompts/registry": { detail: "not in this fixture" },
  [`executions/${EXEC}/contexts`]: { brand_id: BR, execution_id: EXEC, items: [PASSPORT], may_evaluate: true },
  [`category-knowledge/executions/${EXEC}/why`]: {
    execution_id: EXEC, tenant_id: TEN, brand_id: BR, status: "AWAITING_APPROVAL", workflow_id: "W12", topic: "starter care", selected: null, rationale: "The subject is 'starter care'.", rationale_method: "summary of the records", references: [], counts: { context: 0, provided: 0, cited: 0 }, synthetic: true, label: "fixture",
  },
};

async function open(page: Page, path: string, ctx: { roles: string[] } & Record<string, unknown> = CTX_EDITOR, over: Record<string, unknown> = {}, handler?: Handler) {
  const log = await installM37(page, { ...m37Gets(ctx), ...extra, ...over }, handler);
  await page.goto(path);
  return log;
}

test.describe("What the agents know", () => {
  test("each agent names what it needs, what is missing, and when it last got it", async ({ page }) => {
    const log = await open(page, "/intelligence/agents");
    await expect(page.locator("h1")).toHaveText("What the agents know");
    await expect(page.getByTestId("agents-row")).toHaveCount(3);
    const first = page.getByTestId("agents-row").first();
    await expect(first).toContainText("Memory of the brand: 4");
    await expect(first).toContainText("Brand voice: nothing yet");
    await expect(first).toContainText("1 of 2 sources stored");
    await expect(first).toContainText("2 of 3 tasks had fitting knowledge");
    await page.getByTestId("agents-gaps").check();
    await expect(page.getByTestId("agents-row")).toHaveCount(1);
    await page.getByTestId("agents-department").selectOption("Research");
    await expect(page.getByTestId("agents-empty")).toBeVisible();
    expect(log.calls.find((c) => c.path === "agents/knowledge")?.search).toContain(`brand_id=${BR}`);
    await expect(page.locator("main")).not.toContainText(/\b[AC]\d{2,3}\b/); // no codes of agents or capabilities
    expect(log.external).toEqual([]);
  });

  test("the page fits a phone", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await open(page, "/intelligence/agents");
    await expect(page.getByTestId("agents-row").first()).toBeVisible();
    await usable(page, "/intelligence/agents");
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(1);
  });
});

test.describe("How the work runs", () => {
  test("workflows with their steps, agents with what they depend on, and a refused tool", async ({ page }) => {
    await open(page, "/intelligence/work");
    await expect(page.locator("h1")).toHaveText("How the work runs");
    await expect(page.getByTestId("work-row")).toHaveCount(1);
    await expect(page.getByTestId("work-row")).toContainText("1 of 2");
    await expect(page.locator("main")).not.toContainText(/\b[ACW]\d{2,3}\b/); // the reference number is in the details only
    const wide = page.viewportSize()!;
    await page.setViewportSize({ width: 820, height: 900 });
    // on a tablet a name is not broken inside its words: every word stands on one line
    const broken = await page.getByTestId("work-row").locator("th").first().evaluate((th) => {
      const out: string[] = [], walk = document.createTreeWalker(th, NodeFilter.SHOW_TEXT);
      for (let n = walk.nextNode(); n; n = walk.nextNode())
        for (const w of (n.textContent ?? "").matchAll(/\S+/g)) {
          const r = document.createRange();
          r.setStart(n, w.index);
          r.setEnd(n, w.index + w[0].length);
          if (new Set([...r.getClientRects()].map((b) => Math.round(b.top))).size > 1) out.push(w[0]);
        }
      return out;
    });
    expect(broken).toEqual([]);
    expect((await page.getByTestId("work-row").locator("th").first().boundingBox())!.width).toBeGreaterThanOrEqual(130);
    await page.setViewportSize(wide);
    await page.getByTestId("work-open").click();
    await expect(page.getByTestId("work-steps").locator("li")).toHaveCount(2);
    await expect(page.getByTestId("work-drawer")).toContainText("Reference");
    await page.getByTestId("work-drawer-close").click();
    await page.getByTestId("work-kind-agents").click();
    await expect(page.getByTestId("work-row")).toHaveCount(2);
    await expect(page.getByTestId("work-row").first()).toContainText("Writes the words of one piece.");
    await expect(page.getByTestId("work-unused")).toHaveCount(1); // the one role without a step of its own
    await page.getByTestId("work-open").first().click();
    for (const part of ["What it gets", "an approved brief", "What it hands over", "a draft", "In charge", "Editorial lead", "one of the 48 approved names"]) await expect(page.getByTestId("work-drawer")).toContainText(part);
    await page.getByTestId("work-drawer-close").click();
    await page.getByTestId("work-state").selectOption("not_built");
    await expect(page.getByTestId("work-row")).toHaveCount(1);
    await expect(page.getByTestId("work-row")).toContainText("Channel agent");
    await page.getByTestId("work-open").click();
    await expect(page.getByTestId("work-drawer")).toContainText("Its results are used by");
    await expect(page.getByTestId("work-drawer")).toContainText("Used by no workflow. A person can ask it for advice on a finished run; its answer changes nothing by itself.");
    await page.keyboard.press("Escape");
    await expect(page.getByTestId("work-drawer")).toHaveCount(0);
    await page.getByTestId("work-kind-tools").click();
    await expect(page.getByTestId("work-refused")).toContainText("Short video: tool 'payment'");
  });

  test("the parts of a piece per platform and format, with their owner, and in words where there is no figure", async ({ page }) => {
    await open(page, "/intelligence/work");
    await page.getByTestId("work-kind-abilities").click();
    await expect(page.getByTestId("work-row")).toHaveCount(2);
    await expect(page.getByTestId("work-format")).toHaveCount(0); // a format belongs to a platform
    await page.getByTestId("work-platform").selectOption("YouTube");
    await expect(page.getByTestId("work-row")).toHaveCount(2); // the part for every platform is one of YouTube too
    await expect(page.getByTestId("work-format").locator("option")).toHaveText(["Every format", "Short", "Long video"]);
    await page.getByTestId("work-format").selectOption("long");
    await expect(page.getByTestId("work-row")).toHaveCount(1);
    await expect(page.getByTestId("work-row")).toContainText("Chapters");
    await expect(page.getByTestId("work-row")).toContainText("1.0.0 (test version)");
    await expect(page.getByTestId("engine-results")).toContainText("no real service");
    await expect(page.locator("main")).not.toContainText(/sandbox|mock/i);
    await expect(page.getByTestId("work-row")).toContainText("No figure. No platform reports a figure for this part alone.");
    for (const width of [1440, 390]) {
      await page.setViewportSize({ width, height: 900 });
      if (process.env.BN_E2E_SHOTS) await page.screenshot({ path: `${process.env.BN_E2E_SHOTS}/parts-${width}.png`, fullPage: true });
      expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(1);
    }
    await page.getByTestId("work-platform").selectOption("Google / Search"); // the format of the platform before is dropped
    await expect(page.getByTestId("work-row")).toContainText("Script");
    await expect(page.getByTestId("work-row")).toContainText("This platform reports no figure that fits this part.");
    await page.getByTestId("work-open").click();
    const drawer = page.getByTestId("work-drawer");
    await expect(drawer).toContainText("Done by");
    await expect(drawer).toContainText("an approved brief"); // what the role gets
    await expect(drawer.getByTestId("work-figures").locator("li")).toHaveText(["YouTube: Average time watched", "Google / Search: none. This platform reports no figure that fits this part."]);
    await expect(drawer).toContainText("it does not prove what one part did");
    if (process.env.BN_E2E_SHOTS) await page.screenshot({ path: `${process.env.BN_E2E_SHOTS}/part-390.png` });
  });

  test("each role has a good and a bad example, and nobody judged it until a person did", async ({ page }) => {
    await open(page, "/intelligence/work");
    await page.getByTestId("work-kind-agents").click();
    await expect(page.getByTestId("roles-judged")).toContainText("0 of 2 roles were judged by a named person");
    await page.getByTestId("work-open").first().click();
    await expect(page.getByTestId("role-good")).toContainText("Handed well");
    await expect(page.getByTestId("role-bad")).toContainText("What is wrong: Because badly");
    await expect(page.getByTestId("role-not-judged")).toBeVisible();
    await expect(page.getByTestId("role-judge")).toHaveCount(0); // only the platform records it
    await usable(page, "an agent with its examples");
  });

  test("the team says how a role works, for its brand or its client, apart from the judgement", async ({ page }) => {
    let now: RoleExampleList = EXAMPLES;
    const said = { scope: "client" as const, outcome: "like_good" as const, outcome_text: "Like the good example", note: "Clear and traceable.", execution_id: null, practice: false, given_by: "fx-editor", given_at: T, same_wording: true };
    const log = await open(page, "/intelligence/work", CTX_EDITOR, {}, (c) => {
      if (!c.path.startsWith("work-registry/examples")) return undefined;
      if (c.method === "POST") now = { ...now, roles: [{ ...now.roles[0], evaluations: [said], like_good: 1 }, now.roles[1]] };
      return { status: c.method === "POST" ? 201 : 200, body: now };
    });
    await page.getByTestId("work-kind-agents").click();
    await page.getByTestId("work-open").first().click();
    await expect(page.getByTestId("role-team")).toContainText("said nothing");
    await page.getByTestId("role-evaluate").click();
    await expect(page.getByTestId("role-evaluation-save")).toBeDisabled();
    await page.getByLabel("For whom?").selectOption("client");
    await page.getByLabel("How was its work?").selectOption("like_good");
    await page.getByLabel("Why?").fill("Clear and traceable.");
    await page.getByTestId("role-evaluation-save").click();
    await expect(page.getByTestId("role-evaluated")).toContainText("changes nothing by itself");
    await expect(page.getByTestId("role-team")).toContainText("Like the good example: 1");
    await expect(page.getByTestId("role-not-judged")).toBeVisible();
    expect(posts(log.calls, "work-registry/examples/A15/evaluation")[0].body).toEqual({ brand_id: BR, scope: "client", example_sha256: "c".repeat(64), outcome: "like_good", note: "Clear and traceable.", execution_id: null });
    await usable(page, "an agent with the words of the team");
  });

  test("the platform records what a named person said, once it is complete", async ({ page }) => {
    let now: RoleExampleList = { ...EXAMPLES, may_record: true };
    const said = { judgement_id: EXEC, verdict: "with_changes" as const, verdict_text: "The role fits after a change", good_is_right: true, bad_is_wrong: false, finding: "The bad example is too harsh.", person_name: "Test Person", evidence_ref: "Letter of the fixture", recorded_by: "fx-admin", recorded_at: T, replaces: null, same_wording: true };
    const log = await open(page, `/intelligence/work?tenant=${TEN}&brand=${BR}`, CTX_ADMIN, { "platform/clients": { items: [{ ...summary(1), tenant_id: TEN, name: TEN }], total: 1, limit: 100, offset: 0 } }, (c) => {
      if (!c.path.startsWith("work-registry/examples")) return undefined;
      if (c.method === "POST") now = { ...now, judged: 1, roles: [{ ...now.roles[0], judgement: said }, now.roles[1]] };
      return { status: c.method === "POST" ? 201 : 200, body: now };
    });
    await page.getByTestId("work-kind-agents").click();
    await page.getByTestId("work-open").first().click();
    await page.getByTestId("role-judge").click();
    await expect(page.getByTestId("role-judgement-save")).toBeDisabled();
    await page.getByLabel("Is the good example right?").selectOption("yes");
    await page.getByLabel("Is the bad example wrong?").selectOption("no");
    await page.getByLabel("Does the role do what it should?").selectOption("with_changes");
    await page.getByLabel("What the person found").fill("The bad example is too harsh.");
    await page.getByLabel("Name of the person").fill("Test Person");
    await page.getByLabel("Where their own words are kept").fill("Letter of the fixture");
    await expect(page.getByTestId("role-judgement-save")).toBeDisabled(); // not without the word that the person is independent
    await page.getByLabel("This person made neither the role nor its examples.").check();
    await page.getByTestId("role-judgement-save").click();
    await expect(page.getByTestId("role-judgement")).toContainText("The bad example is too harsh.");
    await expect(page.getByTestId("role-judgement")).toContainText("Test Person");
    expect(posts(log.calls, "work-registry/examples/A15/judgement")[0].body).toEqual({ example_sha256: "c".repeat(64), good_is_right: true, bad_is_wrong: false, verdict: "with_changes", finding: "The bad example is too harsh.", person_name: "Test Person", evidence_ref: "Letter of the fixture", independent: true, replaces: null });
  });

  test("the engines show what was delivered and decided, and few or practice orders are not compared", async ({ page }) => {
    await open(page, "/intelligence/work");
    const card = page.getByTestId("engine-results");
    await expect(card.getByTestId("engine-row")).toHaveCount(2);
    await expect(card.getByTestId("engine-row").first()).toContainText("11 of 12");
    await expect(card.getByTestId("engine-row").first()).toContainText("2 approved, 1 sent back, 0 rejected");
    await expect(card.getByTestId("engine-row").first()).toContainText("Too few reviewed pieces to compare");
    await expect(card.getByTestId("engine-row").last()).toContainText("practice, nothing charged");
    await expect(card.getByRole("link", { name: "Choose the engines" })).toHaveCount(0); // only the platform chooses
    for (const width of [1440, 1024]) { // the name of an engine is not broken inside the word
      await page.setViewportSize({ width, height: 900 });
      const lines = await card.getByTestId("engine-row").first().locator("th").evaluate((th) => {
        const word = document.createRange();
        word.selectNodeContents(th.firstChild as Node);
        return { text: word.toString(), lines: new Set([...word.getClientRects()].map((r) => Math.round(r.top))).size };
      });
      expect(lines, String(width)).toEqual({ text: "ElevenLabs", lines: 1 });
    }
  });

  test("a cheaper engine is only asked for, and another person decides", async ({ page }) => {
    const log = await open(page, "/intelligence/work", CTX_APPROVER, { "work-registry/engines": { ...ENGINES, options: [OPTION, { ...OPTION, id: "x", to_value: "heygen", state: "fewer_approved" }], changes: [CHANGE] } },
      (c) => (c.method === "POST" && c.path === "monitoring/runs" ? { status: 202, body: { execution_id: EXEC, status: "AWAITING_APPROVAL", engine_change: "Approving this changes the engine." } } : undefined));
    const card = page.getByTestId("engine-changes");
    await expect(card.getByTestId("engine-option")).toHaveCount(2);
    await expect(card.getByTestId("engine-option").first()).toContainText("60 percent less");
    await expect(card.getByTestId("engine-option").last()).toContainText("Fewer pieces approved");
    await expect(card.getByTestId("engine-option").first()).toContainText("Usual time: 4.0 s before, 6.5 s after.");
    await expect(card.getByTestId("engine-back")).toBeDisabled(); // an editor sees who may do it
    await expect(card).toContainText("Taking a change back needs this role");
    await card.getByTestId("engine-ask").click();
    await expect(card.getByTestId("engine-action-done")).toContainText("another person");
    expect(posts(log.calls, "monitoring/runs")[0].body).toEqual({ brand_id: BR, from_records: true });
    await usable(page, "/intelligence/work");
  });

  test("a change that people judge worse proposes to go back, and too few pieces judge nothing", async ({ page }) => {
    const since = { state: "fewer_approved" as const, reviewed: 12, approved_pct: 50, reviewed_before: 20, approved_before_pct: 90 };
    const other: EngineChange = { ...CHANGE, execution_id: "00000000-0000-4000-8000-0000000000e2", setting: "pictures", from_value: "openai_image", to_value: "elevenlabs_image", since: { ...since, state: "not_enough_runs", reviewed: 3 } };
    await open(page, "/intelligence/work", CTX_APPROVER, { "work-registry/engines": { ...ENGINES, options: [], changes: [{ ...CHANGE, since }, other] } });
    const said = page.getByTestId("engine-since");
    await expect(said.first()).toContainText("Going back is proposed");
    await expect(said.first()).toContainText("approved 50 percent of 12 pieces, with the engine before it 90 percent of 20");
    await expect(said.last()).toContainText("Not enough runs");
    await expect(said.last()).not.toContainText("proposed");
    await usable(page, "/intelligence/work after a change");
  });

  test("pictures and moving scenes can be changed as the voice can, scenes by the second", async ({ page }) => {
    const pictures: EngineOption = { ...OPTION, id: "engine:pictures:openai_image>elevenlabs_image", setting: "pictures", from_value: "openai_image", to_value: "elevenlabs_image" };
    const scenes: EngineOption = { ...OPTION, id: "engine:broll:video_1>elevenlabs_clip", setting: "broll", from_value: "video_1", to_value: "elevenlabs_clip", per: "second" };
    await open(page, "/intelligence/work", CTX_APPROVER, { "work-registry/engines": { ...ENGINES, options: [pictures, scenes], changes: [{ ...CHANGE, setting: "pictures", from_value: "openai_image", to_value: "elevenlabs_image" }] } });
    const card = page.getByTestId("engine-changes");
    await expect(card.getByTestId("engine-option").first()).toContainText("OpenAI picture to ElevenLabs pictures (second engine)");
    await expect(card.getByTestId("engine-option").first()).toContainText("Charged per order");
    await expect(card.getByTestId("engine-option").last()).toContainText("Charged per second");
    await expect(card.getByTestId("engine-back")).toHaveText("Go back to OpenAI picture");
    await usable(page, "/intelligence/work with pictures and scenes");
  });

  test("an administrator of the client takes the change back with a reason", async ({ page }) => {
    const log = await open(page, "/intelligence/work", { ...CTX_EDITOR, roles: ["tenant_admin"] }, { "work-registry/engines": { ...ENGINES, changes: [CHANGE] } },
      (c) => (c.method === "POST" && c.path === "work-registry/engines/back" ? { body: { ...ENGINES, changes: [] } } : undefined));
    await expect(page.getByTestId("engine-no-option")).toContainText("No cheaper engine is proven");
    await page.getByTestId("engine-back").click();
    await page.getByTestId("engine-dialog-reason").fill("The voice sounds different");
    await page.getByTestId("engine-dialog-submit").click();
    await expect.poll(() => posts(log.calls, "work-registry/engines/back").length).toBe(1);
    expect(posts(log.calls, "work-registry/engines/back")[0].body).toEqual({ brand_id: BR, execution_id: EXEC, reason: "The voice sounds different" });
  });

  test("processor and memory are shown per agent, and what was not measured is said", async ({ page }) => {
    const log = await open(page, "/intelligence/work");
    const card = page.getByTestId("resource-use");
    await expect(card.getByTestId("resource-row")).toHaveCount(2);
    await expect(card.getByTestId("resource-row").first()).toContainText("4, 1 not measured");
    await expect(card.getByTestId("resource-row").first()).toContainText("1.5 s");
    await expect(card.getByTestId("resource-row").first()).toContainText("512 MB");
    await expect(card.getByTestId("resource-row").last()).toContainText("not measured");
    await expect(card.getByTestId("resource-totals")).not.toContainText("The whole client"); // this person works for one brand
    await expect(card.getByTestId("resource-totals")).toContainText("3 stages of the production, not measured");
    await card.getByTestId("resource-hours-168").click();
    await expect.poll(() => log.calls.some((c) => c.path === "work-registry/resources" && c.search.includes("hours=168"))).toBe(true);
  });

  test("the page fits a desk and a phone with everything on it", async ({ page }) => {
    await open(page, "/intelligence/work", CTX_EDITOR, { "work-registry/engines": { ...ENGINES, options: [OPTION], changes: [CHANGE] } });
    await expect(page.getByTestId("work-row").first()).toBeVisible();
    await expect(page.getByTestId("resource-row").first()).toBeVisible();
    await usable(page, "/intelligence/work");
    for (const width of [1440, 390]) {
      await page.setViewportSize({ width, height: 900 });
      expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth), `at ${width}`).toBeLessThanOrEqual(1);
    }
  });
});

test.describe("Approved figures and signals", () => {
  const point = (n: number, value: number) => ({ start_at: `2026-0${n}-01T00:00:00.000Z`, end_at: `2026-0${n + 1}-01T00:00:00.000Z`, value, run_id: EXEC });
  const HISTORY: ResearchHistory = {
    brand_id: BR, approved_runs: 3,
    series: [
      { source_id: "shop-export", metric: "search_interest", unit: "index", kind: "demand", practice: false, covers: "month", region: null, points: [point(1, 10), point(2, 20), point(3, 35)] },
      { source_id: "class-export", metric: "bookings", unit: "count", kind: "demand", practice: true, covers: "month", region: "Pune", points: [point(1, 4)] },
    ],
    signals: [
      { topic: "rye starter", source_id: "shop-export", observed_at: T, expires_at: "2027-01-30T00:00:00.000Z", run_id: EXEC, practice: false, in_force: true },
      { topic: "holiday loaf", source_id: "class-export", observed_at: T, expires_at: "2026-12-20T00:00:00.000Z", run_id: EXEC, practice: true, in_force: false },
    ],
    pieces: [], can_ask: true,
  };
  const NONE = { items: [], next_cursor: null, synthetic: true };
  const base = { brands: { items: [{ brand_id: BR, name: "Fixture Brand A", tenant_id: TEN }], synthetic: true }, "research/runs": NONE, "research/connectors": MOCK_RESEARCH_CONNECTORS };

  test("the page shows what counts in the next calculation, by source, and which signal ran out", async ({ page }) => {
    await open(page, "/research", CTX_EDITOR, { ...base, "research/history": HISTORY });
    const card = page.getByTestId("research-history");
    await expect(card.getByTestId("trend")).toBeVisible();
    await usable(page, "/research");
    await card.getByTestId("history-series").selectOption({ label: "Bookings, Pune, per month, class-export (practice)" });
    await expect(card.getByTestId("trend")).toBeVisible();
    await card.getByTestId("history-time-1").click();
    await expect(card.getByTestId("history-change")).toContainText("says nothing about 1 day");
    await card.getByTestId("history-time-30").click();
    await expect(card.getByTestId("history-change")).toContainText("no change is given");
    await expect(card.getByTestId("history-signal-row")).toHaveCount(2);
    await expect(card.getByTestId("history-signal-row").last()).toContainText("it ran out");
    await page.setViewportSize({ width: 390, height: 844 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(1);
  });

  test("approved entries AI may not read are named with the way to the answer", async ({ page }) => {
    await open(page, "/research", CTX_EDITOR, { ...base, "research/history": { ...HISTORY, series: [], signals: [], held_back: [{ source_id: "town-paper", ai_use: "unknown" }, { source_id: "old-shop", ai_use: "refused" }] } });
    const held = page.getByTestId("history-held");
    await expect(held).toContainText("Approved entries from town-paper do not count: nobody recorded that AI may read them.");
    await expect(held).toContainText("Entries from old-shop do not count, because AI may not read them.");
    await expect(held.getByRole("link", { name: "Enter them again" })).toHaveAttribute("href", "#research-entry-h");
    await expect(held.getByRole("link", { name: "May AI read it?" })).toHaveAttribute("href", "/intelligence/sources#ai-use-h");
    await expect(page.getByTestId("history-empty")).toHaveCount(0);
    await usable(page, "/research");
  });

  const piece = (over: Partial<SignalPiece>): SignalPiece => ({
    run_id: EXEC, signal_id: "hall", make: "update", topic: "A new hall for bakers", claim: "The town market opens a new hall on Monday.", seen_by: ["local-paper", "town-page"],
    observed_at: T, expires_at: "2027-01-30T00:00:00.000Z", why_not: null, request_state: null, content_id: null, ...over,
  });

  test("news becomes a request for a channel update and a question one for an answer; what cannot be made says why", async ({ page }) => {
    let sent = false;
    const pieces = () => [
      piece(sent ? { request_state: "SUBMITTED" } : {}),
      piece({ signal_id: "crust", make: "answer", topic: "How do I get a crisp crust?", claim: "Asked in three classes." }),
      piece({ signal_id: "who", make: "answer", topic: "Can you call me back?", claim: "", why_not: "This entry names a person's mail address, phone or card number. Enter the question again without it." }),
    ];
    const { calls } = await open(page, "/research", CTX_EDITOR, base, (c) => {
      if (c.path === "research/history") return { body: { ...HISTORY, pieces: pieces() } };
      if (c.path === "content/requests/from-signal") {
        sent = true;
        return { status: 201, body: {} };
      }
      return undefined;
    });
    const rows = page.getByTestId("signal-piece");
    await expect(rows).toHaveCount(3);
    await expect(rows.nth(0)).toContainText("Seen at local-paper and town-page");
    await expect(rows.nth(0).getByTestId("signal-piece-format")).toHaveCount(0); // an update is always a text for the channel
    await expect(rows.nth(2).getByTestId("signal-piece-why-not")).toContainText("without it");
    await expect(rows.nth(2).getByTestId("signal-piece-ask")).toHaveCount(0);
    await usable(page, "/research");
    for (const width of [1440, 390]) {
      await page.setViewportSize({ width, height: 900 });
      expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth), `at ${width}`).toBeLessThanOrEqual(1);
    }
    await rows.nth(1).getByTestId("signal-piece-format").selectOption("carousel");
    await rows.nth(1).getByTestId("signal-piece-ask").click();
    await expect.poll(() => calls.filter((c) => c.path === "content/requests/from-signal").map((c) => c.body)).toEqual([{ brand_id: BR, run_id: EXEC, signal_id: "crust", format: "carousel" }]);
    await expect(rows.nth(0).getByTestId("signal-piece-sent")).toContainText("waits for an answer");
  });

  test("every subject found says how sure it is, what failed and what to do; ways without a source are named", async ({ page }) => {
    const ok = (name: "evidence" | "current" | "rights") => ({ name, outcome: "passed" as const, why: "2 places say so." });
    const found: SubjectsFound = {
      brand_id: BR,
      engines: [
        { key: "audience_questions", family: "audience", name: "Questions of the audience", meaning: "what people ask", source: "observations", found: 1 },
        { key: "daily", family: "demand", name: "Today", meaning: "what is current for a day or two", source: "observations two places confirm", found: 1 },
        { key: "referrals", family: "compounding", name: "Passed on by people", meaning: "what people send to others by themselves", source: null, found: 0 },
      ],
      items: [
        { topic: "Steam in a home oven", engine: "audience_questions", engine_name: "Questions of the audience", confidence: 0.65, decision: "act", gates: [ok("evidence"), ok("current"), ok("rights")], found_by: "observation", run_id: EXEC, expires_at: "2027-01-30T00:00:00.000Z", practice: false },
        { topic: "A new stone mill", engine: "daily", engine_name: "Today", confidence: 0.45, decision: "observe", gates: [{ name: "evidence", outcome: "failed", why: "Only 1 place says so. 2 are needed." }, ok("current")], found_by: "observation", run_id: EXEC, expires_at: null, practice: true },
      ],
    };
    await open(page, "/research", CTX_EDITOR, { ...base, "research/history": HISTORY, "research/subjects": found });
    const rows = page.getByTestId("subject-found-row");
    await expect(rows).toHaveCount(2);
    await expect(rows.nth(0)).toContainText(/Make it now.*65 of 100.*All 3 passed/);
    await expect(rows.nth(1)).toContainText(/Only watch it.*Support: Only 1 place says so\. 2 are needed\./);
    await page.getByTestId("subject-engines").locator("summary").click();
    await expect(page.getByTestId("subject-engines").locator("summary")).toContainText("2 of 3 have a source");
    await expect(page.getByTestId("subject-engine-row").nth(2)).toContainText("Nothing is connected");
    await usable(page, "/research");
    for (const width of [1440, 390]) {
      await page.setViewportSize({ width, height: 900 });
      await expect(rows.nth(1)).toContainText("2 are needed");
      expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth), `at ${width}`).toBeLessThanOrEqual(1);
    }
  });

  test("what became of each observation: the times, the piece, its figures or why there are none, and the count per source", async ({ page }) => {
    const piece = { content_id: `pr-${EXEC}`, title: "The new hall", state: "approved" as const, approved_at: T, results: [], why: "Nothing of it was published, so there are no figures." };
    const one = { practice: false, seen_by: ["town-page", "local-paper"], confirmed_at: T, begun: true };
    const became: ObservationResultList = {
      brand_id: BR,
      limited: false,
      more: 0,
      pieces_not_recorded: 3,
      items: [
        { ...one, how: "entered", ref: "a", topic: "A new market hall", first_step_minutes: 45, piece_minutes: 300, why_no_piece: null, pieces: [piece] },
        { ...one, how: "taken_over", ref: "b", topic: "How interest is counted", seen_by: ["Feed of the town"], first_step_minutes: 4320, piece_minutes: 5760, why_no_piece: null, pieces: [{ ...piece, title: "Interest in three steps", results: [{ label: "Views", value: 1200, platform: "youtube" }], why: null }] },
        { ...one, how: "found", ref: "c", topic: "Compounding", begun: false, first_step_minutes: null, piece_minutes: null, why_no_piece: "No piece came of it, so there is nothing to measure.", pieces: [] },
      ],
      sources: [
        { source: "Feed of the town", practice: false, approved: 4, with_piece: 1, usual_step_minutes: 4320, usual_piece_minutes: 5760, read_every_minutes: 1440, read_after_minutes: 600 },
        { source: "town-page", practice: true, approved: 1, with_piece: 0, usual_step_minutes: null, usual_piece_minutes: null, read_every_minutes: null, read_after_minutes: null },
      ],
    };
    const { calls } = await open(page, "/research", CTX_EDITOR, { ...base, "research/history": HISTORY, "research/observations": became });
    const card = page.getByTestId("observation-results");
    const rows = card.getByTestId("observation-row");
    await expect(rows).toHaveCount(3);
    await expect(rows.nth(0)).toContainText(/A new market hall.*entered by a person: town-page, local-paper.*45 min.*5 hours.*The new hall.*Nothing of it was published/);
    await expect(rows.nth(0).getByRole("link", { name: "The new hall" })).toHaveAttribute("href", `/content/pr-${EXEC}`);
    await expect(rows.nth(1)).toContainText(/3 days.*4 days.*Views 1,200 \(YouTube\)/i);
    await expect(rows.nth(2)).toContainText(/found by the analysis.*nothing was begun.*not available.*No piece came of it/);
    const sources = card.getByTestId("observation-source-row");
    await expect(sources.nth(0)).toContainText(/1 of 4.*3 days.*4 days.*Every day.*Usually 10 hours after publication/);
    await expect(sources.nth(1)).toContainText(/Practice.*0 of 1.*not available.*by people/);
    await expect(card.getByTestId("observation-not-recorded")).toContainText("3 approved pieces name no observation");
    await expect(card.getByTestId("observation-limited")).toHaveCount(0);
    await expect(card.getByRole("button")).toHaveCount(0); // it only shows
    expect(calls.find((c) => c.path === "research/observations")?.search).toContain(`brand_id=${BR}`);
    await usable(page, "/research");
    for (const width of [1440, 390]) {
      await page.setViewportSize({ width, height: 900 });
      expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth), `at ${width}`).toBeLessThanOrEqual(1);
    }
  });

  test("somebody with one property is told that the rest of the brand is not counted", async ({ page }) => {
    await open(page, "/research", CTX_EDITOR, { ...base, "research/history": HISTORY, "research/observations": { brand_id: BR, limited: true, items: [], more: 0, sources: [], pieces_not_recorded: 0 } });
    await expect(page.getByTestId("observation-limited")).toContainText("your property only");
    await expect(page.getByTestId("observations-empty")).toBeVisible();
  });

  test("a brand without approved figures is told what has to happen", async ({ page }) => {
    await open(page, "/research", CTX_EDITOR, { ...base, "research/history": { brand_id: BR, approved_runs: 0, series: [], signals: [], pieces: [], can_ask: true } });
    await expect(page.getByTestId("history-empty")).toContainText("after a second person approved them");
  });
});

test.describe("Entering what a client knows", () => {
  const NONE = { items: [], next_cursor: null, synthetic: true };
  const EMPTY: ResearchHistory = { brand_id: BR, approved_runs: 0, series: [], signals: [], pieces: [], can_ask: true };
  const base = { brands: { items: [{ brand_id: BR, name: "Fixture Brand A", tenant_id: TEN }], synthetic: true }, "research/runs": NONE, "research/connectors": MOCK_RESEARCH_CONNECTORS, "research/history": EMPTY };
  const run = (over: object) => ({ execution_id: EXEC, workflow: "W02", spec_workflow_id: "W02", ...OF, status: "AWAITING_APPROVAL", approval_id: "30000000-0000-4000-8000-000000000001", approval_decision: null, failure_code: null, synthetic: true, ...over });

  test("figures are read from pasted lines, named line by line when unclear, and stored as the client's own export", async ({ page }) => {
    const { calls } = await open(page, "/research", CTX_EDITOR, base, (c) => (c.method === "POST" ? { body: run({}) } : undefined));
    const card = page.getByTestId("enter-figures");
    await expect(card.getByTestId("figures-send")).toBeDisabled();
    await expect(card.getByTestId("figures-errors")).toHaveCount(0);
    await card.getByTestId("figures-measure").fill("Bookings");
    await card.getByTestId("figures-source").fill("Shop till");
    await card.getByTestId("figures-proof").fill("bookings.csv");
    await card.getByTestId("figures-ai").selectOption("allowed");
    await card.getByTestId("figures-lines").fill("2026-11-02, 12,5");
    await expect(card.getByTestId("figures-errors")).toContainText("Line 1");
    await card.getByTestId("figures-lines").fill("Week, Bookings\n2026-11-02, 118\n2026-11-09, 131\n2026-11-16,");
    await expect(card.getByTestId("figures-read-list")).toContainText("3 read, heading left out, 1 without a figure");
    await card.getByTestId("figures-send").click();
    await expect(card.getByTestId("figures-stored")).toContainText("after a second person approved it");
    await expect(card.getByTestId("figures-send")).toBeDisabled();
    const sent = posts(calls, "research/backfills");
    expect(sent).toHaveLength(1);
    const body = sent[0].body as { sources: { connector_id: string }[]; records: { value: number | null; synthetic: boolean }[] };
    expect(body.sources[0].connector_id).toBe("manual_import");
    expect(body.records.map((r) => [r.value, r.synthetic])).toEqual([[118, false], [131, false], [null, false]]);
  });

  test("a subject seen in one place only is stored without counting, and the page says what is missing", async ({ page }) => {
    const { calls } = await open(page, "/research", CTX_EDITOR, base, (c) => (c.method === "POST" ? { body: run({ workflow: "W03", spec_workflow_id: "W03", status: "HELD", approval_id: null, failure_code: "PENDING_EVIDENCE" }) } : undefined));
    await page.getByTestId("entry-tab-demand").click();
    const card = page.getByTestId("report-demand");
    await card.getByTestId("demand-subject").fill("Rye starter");
    await card.getByTestId("demand-seen").fill("Asked in three classes");
    await card.getByTestId("demand-on").fill(new Date(Date.now() - 86_400_000).toISOString().slice(0, 10));
    await card.getByTestId("demand-first").fill("Class bookings");
    await card.getByTestId("demand-first-proof").fill("class-list.pdf");
    await card.getByTestId("demand-ai").selectOption("allowed");
    await expect(card.getByTestId("demand-alone")).toBeVisible();
    await card.getByTestId("demand-send").click();
    await expect(card.getByTestId("demand-stored")).toContainText("does not count");
    await expect(card.getByTestId("demand-stored")).toContainText("second, different place");
    expect((posts(calls, "research/signals")[0].body as { signals: { synthetic: boolean }[] }).signals[0].synthetic).toBe(false);
  });

  test("a call to buy or sell is refused, and the page says so in plain words", async ({ page }) => {
    await open(page, "/research", CTX_EDITOR, base, (c) => (c.method === "POST" ? { body: run({ workflow: "W03", spec_workflow_id: "W03", status: "HELD", approval_id: null, failure_code: "TRADE_CALL_REFUSED" }) } : undefined));
    await page.getByTestId("entry-tab-demand").click();
    const card = page.getByTestId("report-demand");
    await card.getByTestId("demand-subject").fill("Gold this week");
    await card.getByTestId("demand-seen").fill("Buy gold now");
    await card.getByTestId("demand-on").fill(new Date(Date.now() - 86_400_000).toISOString().slice(0, 10));
    await card.getByTestId("demand-first").fill("A chat");
    await card.getByTestId("demand-first-proof").fill("chat.pdf");
    await card.getByTestId("demand-ai").selectOption("allowed");
    await card.getByTestId("demand-send").click();
    await expect(card.getByTestId("demand-stored")).toContainText("call to buy or sell");
    await expect(card).not.toContainText("TRADE_CALL");
  });

  test("after a lost answer the same entry goes out under the same key", async ({ page }) => {
    let n = 0;
    const { calls } = await open(page, "/research", CTX_EDITOR, base, (c) => (c.method !== "POST" ? undefined : n++ ? { body: run({}) } : err(503, "UNAVAILABLE", "The answer was lost")));
    const card = page.getByTestId("enter-figures");
    for (const [id, v] of [["measure", "Bookings"], ["source", "Till"], ["proof", "till.csv"], ["lines", "2026-11, 40"]]) await card.getByTestId(`figures-${id}`).fill(v);
    await card.getByTestId("figures-ai").selectOption("allowed");
    await card.getByTestId("figures-send").click();
    await expect(card).toContainText("The answer was lost");
    await card.getByTestId("figures-send").click();
    await expect(card.getByTestId("figures-stored")).toBeVisible();
    const [a, b] = posts(calls, "research/backfills");
    expect(b.body).toEqual(a.body);
    expect(b.headers["idempotency-key"]).toBe(a.headers["idempotency-key"]);
  });

  test("a reader sees which role is missing, and nothing is wider than a phone", async ({ page }) => {
    await open(page, "/research", CTX_VIEWER, base);
    await expect(page.getByTestId("figures-send-blocked")).toContainText("needs this role");
    await expect(page.getByTestId("figures-send")).toBeDisabled();
    for (const tab of ["figures", "demand"]) {
      await page.getByTestId(`entry-tab-${tab}`).click();
      for (const width of [390, 768, 1366]) {
        await page.setViewportSize({ width, height: 844 });
        expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth), `${tab} ${width}`).toBeLessThanOrEqual(1);
      }
    }
  });
});

test.describe("What an agent was given for one piece", () => {
  test("the record shows source, version, age, use and that an entry was withdrawn since", async ({ page }) => {
    await open(page, `/intelligence/why?execution_id=${EXEC}`);
    const card = page.getByTestId("passport");
    await expect(card).toHaveCount(1);
    await usable(page, "/intelligence/why");
    await expect(card).toContainText("1 changed since");
    await card.locator("summary").first().click();
    await expect(card.getByTestId("passport-entry")).toHaveCount(2);
    const named = card.locator('[data-testid="passport-entry"][data-use="named"]');
    await expect(named).toContainText("Version 2");
    await expect(named).toContainText("3 days old then");
    await expect(named).toContainText("Withdrawn since");
    await expect(card).toContainText("the written rules (no model was asked)");
    await expect(card.getByTestId("passport-missing")).toContainText("Results of earlier pieces");
    await expect(card.getByTestId("passport-waiting")).toContainText("2 sources of market research were left out because nobody has said whether AI may read them.");
    await expect(card.getByTestId("passport-waiting").getByRole("link")).toHaveAttribute("href", "/intelligence/sources#ai-use-h");
  });

  test("the record says how the examples of the role were used, and the team says how it worked in this run", async ({ page }) => {
    const log = await open(page, `/intelligence/why?execution_id=${EXEC}`, CTX_EDITOR, {}, (c) => (c.method === "POST" && c.path.startsWith("work-registry/examples") ? { status: 201, body: EXAMPLES } : undefined));
    const card = page.getByTestId("passport");
    await card.locator("summary").first().click();
    await expect(card.getByTestId("passport-examples")).toContainText("works by written rules");
    await expect(card.getByTestId("passport-examples")).toContainText("Bad: Handed badly");
    await card.getByTestId("role-evaluate").click();
    await expect(card.getByLabel("For whom?")).toHaveCount(0); // a run belongs to its brand
    await card.getByLabel("How was its work?").selectOption("like_bad");
    await card.getByLabel("Why?").fill("Please use shorter sentences.");
    await card.getByTestId("role-evaluation-save").click();
    await expect(card.getByTestId("role-evaluated")).toContainText("until two people approve it");
    expect(posts(log.calls, "work-registry/examples/A14/evaluation")[0].body).toEqual({ brand_id: BR, scope: "brand", example_sha256: "c".repeat(64), outcome: "like_bad", note: "Please use shorter sentences.", execution_id: EXEC });
    await usable(page, "the record of a run with the words of the team");
  });

  test("a client viewer is told that this is for the team, and an old run says that it has no record", async ({ page }) => {
    await open(page, `/intelligence/why?execution_id=${EXEC}`, CTX_VIEWER, {}, (c) => (c.path.endsWith("/contexts") ? err(403, "FORBIDDEN", "not for this role") : undefined));
    await expect(page.getByTestId("passports-error")).toContainText("Only the team of the platform");
    await page.unrouteAll({ behavior: "ignoreErrors" });
    await open(page, `/intelligence/why?execution_id=${EXEC}`, CTX_EDITOR, { [`executions/${EXEC}/contexts`]: { brand_id: BR, execution_id: EXEC, items: [] } });
    await expect(page.getByTestId("passports-empty")).toBeVisible();
  });
});

test.describe("Learning Center · from people's feedback", () => {
  const answer: Handler = (c) => (c.method === "POST" && c.path === "learning/insights/propose" ? { status: 201, body: { proposal_id: "fx-lp-1", version: 1 } } : c.method === "POST" && c.path === "learning/insights/set-aside" ? { body: INSIGHTS } : undefined);

  test("a remark becomes a proposal in the person's own words; nothing changes by itself", async ({ page }) => {
    const log = await open(page, "/learning", CTX_EDITOR, {}, answer);
    const i = page.getByTestId("insight");
    await expect(i).toHaveAttribute("data-state", "open");
    await expect(page.getByTestId("people-learning-not-usable")).toContainText("1 sentence cannot be learned");
    await i.getByTestId("insight-open").click();
    await page.getByTestId("insight-text").fill("Open with a question to the reader.");
    await page.getByTestId("insight-why").fill("More people stay.");
    await page.getByTestId("insight-propose").click();
    await expect.poll(() => posts(log.calls, "learning/insights/propose").length).toBe(1);
    const p = posts(log.calls, "learning/insights/propose")[0];
    expect(p.body).toEqual({ ...OF, insight_key: "fx-key-1", text: "Open with a question to the reader.", rationale: "More people stay." });
    expect(p.headers["idempotency-key"]).toBeTruthy();
    await expect(page.getByTestId("people-learning-done")).toContainText("another person approves it");
  });

  test("setting aside needs a reason and is stored with it", async ({ page }) => {
    const log = await open(page, "/learning", CTX_EDITOR, {}, answer);
    await page.getByTestId("insight-aside").click();
    await page.getByTestId("insight-dialog-reason").fill("Only meant for this piece");
    await page.getByTestId("insight-dialog-submit").click();
    await expect.poll(() => posts(log.calls, "learning/insights/set-aside").length).toBe(1);
    expect(posts(log.calls, "learning/insights/set-aside")[0].body).toEqual({ ...OF, insight_key: "fx-key-1", decision: "set_aside", reason: "Only meant for this piece" });
  });
});

test.describe("Learning Center · compare two versions", () => {
  test("a plan is stored; too few pieces are refused in the form", async ({ page }) => {
    const log = await open(page, "/learning", CTX_EDITOR, {}, (c) => (c.method === "POST" && c.path === "learning/experiments" ? { status: 201, body: experiment() } : undefined));
    await page.getByTestId("experiment-new").click();
    await page.getByTestId("experiment-question").fill("Which opening keeps people?");
    await page.getByTestId("experiment-a").fill("Opens with a statement");
    await page.getByTestId("experiment-b").fill("Opens with a question");
    await page.getByTestId("experiment-pieces").fill("3");
    await expect(page.getByTestId("experiment-submit")).toBeDisabled();
    await expect(page.getByTestId("experiment-errors")).toContainText("Pieces per version: 10 to 200.");
    await page.getByTestId("experiment-pieces").fill("10");
    await page.getByTestId("experiment-submit").click();
    await expect.poll(() => posts(log.calls, "learning/experiments").length).toBe(1);
    expect(posts(log.calls, "learning/experiments")[0].body).toEqual({ ...OF, account_id: "fx-acc-yt", format: "youtube_short", question: "Which opening keeps people?", variable: "opening", version_a: "Opens with a statement", version_b: "Opens with a question", metric: "views", window_days: 7, pieces_per_version: 10 });
  });

  test("a published piece names the last day that counts, and the page opens with it", async ({ page }) => {
    const piece = { job_id: "fx-job-1", arm: "B" as const, place: 1, state: "PUBLISHED", practice: false, title: "Feeding a starter", published_on: "2026-12-20", value: null, counts_through: "2026-12-27" };
    await open(page, "/learning", CTX_EDITOR, { "learning/experiments": experiments([experiment({ state: "collecting", pieces: [piece] })]) });
    await page.getByTestId("experiment-card").locator("summary").filter({ hasText: /piece/i }).first().click();
    await expect(page.getByTestId("experiment-card")).toContainText("not there; counts until 2026-12-27");
  });

  test("a running comparison offers no proposal before it is measured; the drawn version is named", async ({ page }) => {
    const running = experiment({ state: "collecting", next_version: "B" });
    const log = await open(page, "/learning", CTX_EDITOR, { "learning/experiments": experiments([running]) }, (c) => (c.method === "POST" && c.path.endsWith("/pieces") ? { body: experiment({ state: "collecting", pieces: [{ job_id: "fx-job-1", arm: "B", place: 1, state: "waiting", practice: true, title: "Feeding a starter", published_on: null, value: null, counts_through: null }] }) } : undefined));
    await expect(page.getByTestId("experiment-result")).toContainText("0 of 20 pieces");
    await usable(page, "/learning");
    await expect(page.getByTestId("experiment-promote")).toBeDisabled();
    await expect(page.getByTestId("experiment-join")).toContainText("version B");
    await page.getByTestId("experiment-job").selectOption("fx-job-1");
    await page.getByTestId("experiment-join-button").click();
    await expect.poll(() => posts(log.calls, "learning/experiments/fx-exp-1/pieces").length).toBe(1);
    expect(posts(log.calls, "learning/experiments/fx-exp-1/pieces")[0].body).toEqual({ ...OF, job_id: "fx-job-1" });
  });

  test("two calls to action: a gain with more people leaving is said and cannot be put forward", async ({ page }) => {
    const text = "Version B brings more results, but more people leave. It is not put forward.";
    const measured = experiment({ state: "collecting", variable: "ending", metric: "conversions", action_test: { state: "PEOPLE_LEAVE", text, may_be_put_forward: false }, result: { ...experiment().result, state: "difference", may_be_put_forward: false, measured_a: 10, measured_b: 10, text: "20 of 20 pieces are measured." } });
    await open(page, "/learning", CTX_EDITOR, { "learning/experiments": experiments([measured]) });
    await expect(page.getByTestId("experiment-action")).toContainText(text);
    await expect(page.getByTestId("experiment-promote")).toBeDisabled();
  });

  test("the person who may approve approves with a note; a refusal of the server is shown", async ({ page }) => {
    const log = await open(page, "/learning", CTX_APPROVER, { "learning/experiments": experiments([experiment()]) }, (c) => (c.method === "POST" && c.path.endsWith("/approve") ? err(409, "SECOND_PERSON_REQUIRED", "The person who planned it cannot approve it.") : undefined));
    await page.getByTestId("experiment-approve").click();
    await page.getByTestId("experiment-dialog-reason").fill("The plan is sound");
    await page.getByTestId("experiment-dialog-submit").click();
    await expect.poll(() => posts(log.calls, "learning/experiments/fx-exp-1/approve").length).toBe(1);
    await expect(page.getByTestId("experiments")).toContainText("cannot approve it");
  });
});

test.describe("Drafts of an instruction", () => {
  test("write, and only a tested draft can be sent", async ({ page }) => {
    const log = await open(page, "/prompts", CTX_EDITOR, { "prompts/drafts": { brand_id: BR, items: [draft()] } }, (c) => (c.method === "POST" && c.path.startsWith("prompts/drafts") ? { body: c.path.endsWith("/test") ? TESTED : draft() } : undefined));
    await expect(page.getByTestId("draft-send")).toBeDisabled();
    await expect(page.getByTestId("draft-test")).toBeDisabled();
    await page.getByTestId("draft-topic").fill("sourdough starter");
    await page.getByTestId("draft-test").click();
    await expect.poll(() => posts(log.calls, "prompts/drafts/fx-draft-1/test").length).toBe(1);
    expect(posts(log.calls, "prompts/drafts/fx-draft-1/test")[0].body).toEqual({ brand_id: BR, tenant_id: null, topic: "sourdough starter" });
    await page.getByTestId("draft-new").click();
    await page.getByTestId("draft-task_guidance").fill("Name one narrow subject.\nSay who it is for.");
    await expect(page.getByTestId("draft-save")).toBeDisabled();
    await page.getByTestId("draft-reason").fill("Subjects are too broad.");
    await page.getByTestId("draft-save").click();
    await expect.poll(() => posts(log.calls, "prompts/drafts").length).toBe(1);
    expect(posts(log.calls, "prompts/drafts")[0].body).toMatchObject({ role_id: "A14", capability_id: "C018", sections: { task_guidance: ["Name one narrow subject.", "Say who it is for."] }, reason: "Subjects are too broad.", draft_id: null });
  });

  test("the result shows the request before and after and says that no model was asked", async ({ page }) => {
    const log = await open(page, "/prompts", CTX_EDITOR, { "prompts/drafts": { brand_id: BR, items: [TESTED] } }, (c) => (c.method === "POST" && c.path.endsWith("/send") ? { body: draft({ state: "sent", approval_id: "fx-appr-1" }) } : undefined));
    await expect(page.getByTestId("draft-result")).toHaveAttribute("data-passed", "true");
    await page.getByText("The request before and after").click();
    await expect(page.getByTestId("draft-before")).toHaveText("Only the fixed rules.");
    await expect(page.getByTestId("draft-after")).toContainText("Name one narrow subject.");
    await expect(page.getByTestId("prompt-studio")).toContainText("no model is asked");
    await page.getByTestId("draft-send").click();
    await expect.poll(() => posts(log.calls, "prompts/drafts/fx-draft-1/send").length).toBe(1);
    await expect(page.getByTestId("draft-done")).toContainText("until then nothing changes");
  });

  test("a sent version is asked about without naming anybody; the answer says who was chosen, why, and what is missing", async ({ page }) => {
    const SENT = draft({ state: "sent", approval_id: "fx-appr-1", execution_id: EXEC });
    const ANSWER = { execution_id: EXEC, specialist: "Specialist for words", chosen_because: "Looks after the Topic scout.", result: "could_be_better" as const, problems: [], missing: ["rights of pictures and texts"], good: ["the brief of the piece"], asked_by: "fx-editor", asked_at: T };
    let asked = false;
    const log = await open(page, "/prompts", CTX_EDITOR, { "prompts/drafts": { brand_id: BR, items: [SENT] } }, (c) => {
      if (c.path === "prompts/specialists") return { body: specialists(asked ? { advice: [ANSWER] } : {}) };
      if (c.path === `prompts/versions/${EXEC}/specialist`) {
        asked = true;
        return { status: 201, body: specialists({ advice: [ANSWER] }) };
      }
      return undefined;
    });
    await page.getByTestId("specialist-load").getByText("how much they were asked").click();
    await expect(page.getByTestId("specialist-row").last()).toContainText("Topic scout, Writer");
    await page.getByTestId("specialist-ask").click();
    await expect.poll(() => posts(log.calls, `prompts/versions/${EXEC}/specialist`).map((c) => c.body)).toEqual([{ brand_id: BR, tenant_id: null }]);
    await expect(page.getByTestId("specialist-advice")).toContainText("Looks after the Topic scout.");
    await expect(page.getByTestId("specialist-advice")).toContainText("rights of pictures and texts");
    await expect(page.getByTestId("specialist-ask")).toHaveCount(0);
    await usable(page, "/prompts");
    await page.setViewportSize({ width: 390, height: 844 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(1);
  });

  test("the administrator of the platform chooses client and brand first, and both go with the request", async ({ page }) => {
    const log = await open(page, "/prompts", CTX_ADMIN, { "platform/clients": { items: [{ ...summary(1), tenant_id: TEN, name: TEN }], total: 1, limit: 100, offset: 0 } });
    await expect(page.getByTestId("prompts-scope")).toBeVisible();
    await page.getByTestId("prompts-scope-tenant").selectOption(TEN);
    await expect(page.getByTestId("draft-empty")).toBeVisible();
    const s = log.calls.find((c) => c.path === "prompts/drafts")?.search ?? "";
    expect(s).toContain(`tenant_id=${TEN}`);
    expect(s).toContain(`brand_id=${BR}`);
  });

  for (const width of [1440, 390])
    test(`with the real portals the administrator of the platform asks a specialist for the client (${width})`, async ({ page }) => {
      await page.setViewportSize({ width, height: 900 });
      const SENT = draft({ state: "sent", approval_id: "fx-appr-1", execution_id: EXEC });
      const log = await open(page, `/prompts?tenant=${TEN}&brand=${BR}`, CTX_ADMIN, {
        "portal/me": portalMe("admin"), "prompts/drafts": { brand_id: BR, items: [SENT] }, "platform/clients": { items: [{ ...summary(1), tenant_id: TEN, name: TEN }], total: 1, limit: 100, offset: 0 },
      }, (c) => (c.method === "POST" && c.path === `prompts/versions/${EXEC}/specialist` ? { status: 201, body: specialists() } : undefined));
      await page.getByTestId("specialist-ask").click();
      await expect.poll(() => posts(log.calls, `prompts/versions/${EXEC}/specialist`).map((c) => c.body)).toEqual([{ brand_id: BR, tenant_id: TEN }]);
      expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(1);
    });

  for (const width of [1440, 390])
    test(`with the real portals the administrator of the platform writes, tests and proposes a better instruction for the client (${width})`, async ({ page }) => {
      await page.setViewportSize({ width, height: 900 });
      let now = draft();
      const log = await open(page, `/prompts?tenant=${TEN}&brand=${BR}`, CTX_ADMIN, {
        "portal/me": portalMe("admin"), "platform/clients": { items: [{ ...summary(1), tenant_id: TEN, name: TEN }], total: 1, limit: 100, offset: 0 },
      }, (c) => {
        if (c.method === "GET" && c.path === "prompts/drafts") return { body: { brand_id: BR, items: [now] } };
        if (c.method !== "POST" || !c.path.startsWith("prompts/drafts")) return undefined;
        now = c.path.endsWith("/send") ? draft({ state: "sent", approval_id: "fx-appr-1" }) : c.path.endsWith("/test") ? TESTED : draft();
        return { body: now };
      });
      await page.getByTestId("draft-new").click();
      await page.getByTestId("draft-task_guidance").fill("Name one narrow subject.");
      await page.getByTestId("draft-reason").fill("Subjects are too broad.");
      await page.getByTestId("draft-save").click();
      await expect.poll(() => posts(log.calls, "prompts/drafts").length).toBe(1);
      expect(posts(log.calls, "prompts/drafts")[0].body).toMatchObject({ brand_id: BR, tenant_id: TEN, reason: "Subjects are too broad." });
      await page.getByTestId("draft-topic").fill("sourdough starter");
      await page.getByTestId("draft-test").click();
      await expect(page.getByTestId("draft-result")).toHaveAttribute("data-passed", "true");
      await page.getByTestId("draft-send").click();
      await expect.poll(() => posts(log.calls, "prompts/drafts/fx-draft-1/send").map((c) => c.body)).toEqual([{ brand_id: BR, tenant_id: TEN }]);
      await expect(page.getByTestId("draft-done")).toContainText("until then nothing changes");
      expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(1);
    });

  test("with the real portals a client's own editor does not get this page", async ({ page }) => {
    const log = await open(page, "/prompts", CTX_EDITOR, { "portal/me": portalMe("editor") });
    await expect(page.locator("main h1")).toHaveText("Not part of this portal");
    await expect(page.getByTestId("prompt-studio")).toHaveCount(0);
    expect(log.calls.filter((c) => c.path.startsWith("prompts/"))).toEqual([]);
  });
});

const VERSION = "A14/C018@r2";
const registry = (over: Partial<PromptRegistryOut["releases"][number]> = {}): PromptRegistryOut => {
  const rules = { version_id: "A14/C018@v1", prompt_sha256: "1".repeat(64), source: "registry" as const, parent_version_id: null, sections: {} };
  return {
    role_id: "A14", capability_id: "C018", registry_sha256: "2".repeat(64), baseline: rules, active: rules, implemented: true, gates: ["another person approves"], used_for: ["Topic ideas"], note: "Used from the next call on.", synthetic: true,
    releases: [{ execution_id: EXEC, status: "SUCCEEDED", state: "APPROVED", version_id: VERSION, trial: null, models: [], used_by_runs: 0, created_at: T, ...over }],
  };
};
const group = (over: Record<string, number | string | null> = {}) => ({ pieces: 12, practice: 0, mixed: 0, decided: 12, as_written: 11, version_id: VERSION, ...over });
const trial = (over: Partial<PromptTrial> = {}): PromptTrial => ({
  trial_id: "fx-trial-1", execution_id: EXEC, role_id: "A14", capability_id: "C018", used_for: ["Topic ideas"], version_id: VERSION, share: 20, reason: "see it with real pieces", started_by: "fx-editor", started_at: T, state: "running",
  new: group(), before: group({ version_id: "A14/C018@v1", pieces: 40, decided: 38, as_written: 12 }), result: { state: "better", needed: 10, low: 0.3, high: 0.8, may_be_proposed: true, text: "Pieces with the new version were approved as written more often, by more than chance explains." },
  pieces: [{ execution_id: EXEC, arm: "new", version_id: VERSION, model_id: null, topic: "Feeding a starter", at: T, practice: true, mixed: false, decision: "approved" }], events: [], can_stop: true, can_resume: false, can_propose: false, can_decide: false, ...over,
});

test.describe("A version on trial, and a version whose model changed", () => {
  test("a trial starts with a stated share only", async ({ page }) => {
    const log = await open(page, "/prompts", CTX_EDITOR, { "prompts/registry": registry() }, (c) => (c.method === "POST" && c.path === "prompts/trials" ? { status: 201, body: trial() } : undefined));
    await expect(page.getByTestId("trials-empty")).toBeVisible();
    await page.getByTestId("w21-target-open").click();
    await page.getByTestId("version-try").click();
    const box = page.getByTestId("version-dialog");
    await box.locator("textarea").fill("see it with real pieces");
    await page.getByTestId("version-share").fill("80");
    await expect(box.getByRole("button", { name: "Start the trial" })).toBeDisabled();
    await page.getByTestId("version-share").fill("25");
    await box.getByRole("button", { name: "Start the trial" }).click();
    await expect(page.getByTestId("version-done")).toContainText("25 % of the new pieces");
    expect(posts(log.calls, "prompts/trials")[0].body).toEqual({ brand_id: BR, tenant_id: null, execution_id: EXEC, share: 25, reason: "see it with real pieces" });
  });

  test("a version is taken back with a reason, and the page says how many pieces are held for it", async ({ page }) => {
    const back = { execution_id: EXEC, release_id: "fx-rel", quarantined_version_id: VERSION, rolled_back_to: "A14/C018@v1", rolled_back_to_sha256: "1".repeat(64), actor_id: "fx-editor", reason: "it promised too much", at: T, held: 2, synthetic: true };
    const log = await open(page, "/prompts", CTX_EDITOR, { "prompts/registry": registry() }, (c) => (c.method === "POST" && c.path.endsWith("/rollback") ? { body: back } : undefined));
    await page.getByTestId("w21-target-open").click();
    await page.getByTestId("w21-rollback-button").click();
    await expect(page.getByRole("dialog")).toContainText("is held and needs a new approval");
    await page.getByTestId("w21-rollback-reason").fill("it promised too much");
    await page.getByRole("dialog").getByRole("button", { name: "Roll back" }).click();
    await expect(page.getByTestId("w21-registry")).toContainText("2 pieces written with it were approved and not published: held until a person approves again.");
    expect(posts(log.calls, `prompts/releases/${EXEC}/rollback`)[0].body).toEqual({ reason: "it promised too much" });
  });

  test("both groups are shown with their version; a running trial can only be stopped", async ({ page }) => {
    const log = await open(page, "/prompts", CTX_EDITOR, { "prompts/trials": { brand_id: BR, items: [trial()] } }, (c) => (c.method === "POST" ? { body: trial({ state: "stopped" }) } : undefined));
    const card = page.getByTestId("trial-card");
    await expect(card).toContainText("New version, 20 %");
    await expect(card).toContainText("Version before, 80 %");
    await expect(page.getByTestId("trial-result")).toContainText("differs by 30 to 80 points");
    await expect(page.getByTestId("trial-propose")).toHaveCount(0);
    await page.getByTestId("trial-stop").click();
    await page.getByTestId("trial-dialog").locator("textarea").fill("enough pieces");
    await page.getByTestId("trial-dialog").getByRole("button", { name: "Stop the trial" }).click();
    await expect(page.getByTestId("trial-done")).toContainText("the version before");
    expect(posts(log.calls, "prompts/trials/fx-trial-1/stop")[0].body).toEqual({ brand_id: BR, tenant_id: null, note: "enough pieces" });
  });

  test("a trial the system held says why; a person lets it go on with a reason, or stops it", async ({ page }) => {
    const held = trial({
      state: "held", can_resume: true, new: group({ as_written: 1 }), before: group({ version_id: "A14/C018@v1", decided: 12, as_written: 11 }),
      result: { state: "worse", needed: 10, low: -0.9, high: -0.4, may_be_proposed: false, text: "Pieces with the new version were approved as written less often. It cannot be proposed for all pieces." },
      events: [{ kind: "held", by: "system:prompt-trial", at: T, note: "Held by the system: pieces with the new version were approved as written less often, by more than chance explains." }],
    });
    const log = await open(page, "/prompts", CTX_EDITOR, { "prompts/trials": { brand_id: BR, items: [held] } }, (c) => (c.method === "POST" ? { body: trial() } : undefined));
    const card = page.getByTestId("trial-card");
    await expect(page.getByTestId("trial-state")).toHaveText("Held");
    await expect(page.getByTestId("trial-held")).toContainText("New pieces work with the version before");
    await expect(card).toContainText("by more than chance explains");
    await expect(card).not.toContainText("system:prompt-trial");
    await expect(page.getByTestId("trial-stop")).toBeEnabled();
    await expect(page.getByTestId("trial-propose")).toHaveCount(0);
    await page.getByTestId("trial-resume").click();
    const box = page.getByTestId("trial-dialog");
    await expect(box).toContainText("approved as written less often");
    await box.locator("textarea").fill("the refused pieces had another cause");
    await box.getByRole("button", { name: "Let it go on" }).click();
    await expect(page.getByTestId("trial-done")).toContainText("goes on");
    expect(posts(log.calls, "prompts/trials/fx-trial-1/resume")[0].body).toEqual({ brand_id: BR, tenant_id: null, note: "the refused pieces had another cause" });
  });

  test("the own proposal waits for another person, who accepts it with a note", async ({ page }) => {
    await open(page, "/prompts", CTX_EDITOR, { "prompts/trials": { brand_id: BR, items: [trial({ state: "proposed", can_stop: false })] } });
    await expect(page.getByTestId("trial-accept")).toBeDisabled();
    await page.unrouteAll({ behavior: "ignoreErrors" });
    const log = await open(page, "/prompts", CTX_APPROVER, { "prompts/trials": { brand_id: BR, items: [trial({ state: "proposed", can_stop: false, can_decide: true })] } }, (c) => (c.method === "POST" ? { body: trial({ state: "accepted" }) } : undefined));
    await page.getByTestId("trial-accept").click();
    await page.getByTestId("trial-dialog").locator("textarea").fill("the figures carry it");
    await page.getByTestId("trial-dialog").getByRole("button", { name: "Use it for all pieces" }).click();
    await expect(page.getByTestId("trial-done")).toContainText("Every new piece");
    expect(posts(log.calls, "prompts/trials/fx-trial-1/decision")[0].body).toEqual({ brand_id: BR, tenant_id: null, note: "the figures carry it", accept: true });
  });

  test("a version tested with another model is not used, and is tested again from the page", async ({ page }) => {
    const waits = registry({ models: [{ task: "Topic ideas", model_now: "writer-new", tested_with: ["writer-old"], test_needed: true }] });
    const over = { "prompts/registry": waits, "prompts/targets": { ...TARGETS, items: [{ ...TARGETS.items[0], not_used_for: ["Topic ideas"] }] } };
    const log = await open(page, "/prompts", CTX_EDITOR, over, (c) => (c.method === "POST" ? { body: { execution_id: EXEC, version_id: VERSION, test: TESTED.test } } : undefined));
    await expect(page.getByTestId("w21-not-used")).toContainText("the model changed since its test");
    await page.getByTestId("w21-target-open").click();
    await expect(page.getByTestId("version-model")).toContainText("tested with writer-old, the model is now writer-new");
    await page.getByTestId("version-test").click();
    await page.getByTestId("version-dialog").locator("textarea").fill("sourdough starter");
    await page.getByTestId("version-dialog").getByRole("button", { name: "Test", exact: true }).click();
    await expect(page.getByTestId("version-done")).toContainText("every check passed");
    expect(posts(log.calls, `prompts/versions/${EXEC}/test`)[0].body).toEqual({ brand_id: BR, tenant_id: null, topic: "sourdough starter" });
  });

  test("the page with a trial fits a phone", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await open(page, "/prompts", CTX_EDITOR, { "prompts/trials": { brand_id: BR, items: [trial()] }, "prompts/registry": registry() });
    await page.getByTestId("w21-target-open").click();
    await expect(page.getByTestId("version-try")).toBeVisible();
    await usable(page, "/prompts");
  });
});

test("the record of a task names the approved season it was given", async ({ page }) => {
  await open(page, `/intelligence/why?execution_id=${EXEC}`, CTX_EDITOR, { [`executions/${EXEC}/contexts`]: { brand_id: BR, execution_id: EXEC, items: [PLANNED] } });
  await page.getByTestId("passport").locator("summary").first().click();
  await expect(page.getByTestId("passport-plans")).toContainText("stollen is in season (15 November to 6 January)");
  await expect(page.getByTestId("passport-plans")).toContainText("Approved by fx-second");
});

/** Mission 46: somebody limited to one property holds every role here; what acts on the whole brand is still closed, with the reason. */
test.describe("Somebody of one property", () => {
  const LIMITED = { ...CTX_EDITOR, roles: ["publisher", "brand_editor", "tenant_admin", "sandbox_approver"], limited_to_property: "fx-prop-a" };
  const WHY = "This belongs to the whole brand.";

  test("learning: proposing stays, deciding, comparing and setting aside are closed", async ({ page }) => {
    await open(page, "/learning", LIMITED, { "learning/experiments": experiments([experiment()]) });
    await expect(page.getByTestId("people-learning-role")).toContainText(WHY);
    await expect(page.getByTestId("insight-aside").first()).toBeDisabled();
    await expect(page.getByTestId("insight-open").first()).toBeEnabled();
    for (const id of ["experiment-approve", "experiment-stop"]) await expect(page.getByTestId(id), id).toBeDisabled();
    await expect(page.getByTestId("learning-monitor")).toContainText(WHY);
    await usable(page, "learning-of-one-property");
  });

  test("instructions: a trial is not stopped, resumed or started and no version is taken back", async ({ page }) => {
    await open(page, "/prompts", LIMITED, { "prompts/registry": registry(), "prompts/trials": { brand_id: BR, items: [trial()] } });
    await expect(page.getByTestId("trial-limit")).toContainText(WHY);
    await expect(page.getByTestId("trial-stop")).toBeDisabled();
    await page.getByTestId("w21-target-open").click();
    await expect(page.getByTestId("w21-limit")).toContainText(WHY);
    await expect(page.getByTestId("w21-rollback-button").first()).toBeDisabled();
    await expect(page.getByTestId("version-try").first()).toBeDisabled();
    await usable(page, "instructions-of-one-property");
  });
});
