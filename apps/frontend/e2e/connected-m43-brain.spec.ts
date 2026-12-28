/**
 * Mission 43 (operator-approved beyond RC4; sandbox, pre-T00): the Central Brain monitor against the hermetic fixture
 * backend. What the backend reads and withholds is proved by test_m43_brain_monitor.
 */
import { expect, test, type Page } from "@playwright/test";
import { CTX_ADMIN, CTX_EDITOR, CTX_VIEWER, installM37, m37Gets } from "./fixtures/m37-backend";
import { evidenceBody, filterAgents, filterTasks, lineageGraph } from "../src/lib/brain-monitor";
import { backfillBody, signalsBody } from "../src/lib/research-client";
import type { FocusedTask, MonitorAgent, MonitorLineage } from "../src/contracts/generated";

const T = "2026-12-25T09:00:00.000Z";
const RUN = "a47f506c-69a3-46cb-ac1c-5bf5a795c41e";
const GEN = "696b63af-5fda-432c-a6a8-c8dfbbdce9b0";
const agent = (role_id: string, name: string, o: Partial<MonitorAgent> = {}): MonitorAgent => ({
  role_id, name, department: "Content", path: "EXECUTABLE", path_reason: "plan step", recently_active: false, steps: 0, failed_steps: 0, last_active_at: null, owns_steps_in: ["W09"], ran_in: [], has_handler: true, on_request: false, ...o,
});
const AGENTS = [
  agent("A15", "Writing Agent", { recently_active: true, steps: 3, failed_steps: 1, last_active_at: T, ran_in: ["W09"] }),
  agent("A21", "Subtitle Agent"),
  agent("A32", "Publishing Agent", { path: "BLOCKED_BY_POLICY", owns_steps_in: ["W14"] }),
];
const overview = {
  window_days: 7, since: T, clients: 1, counts: { registered: 3, executable: 2, recently_active: 1, executions: 2 }, agents: AGENTS,
  workflows: [{ workflow_id: "W09", name: "Short video", path: "EXECUTABLE", executable_steps: 7, steps: 7, agents: ["A15", "A21"], executions: 1, status_counts: [{ status: "AWAITING_APPROVAL", count: 1 }] }],
  synthetic: true, note: "registered, executable and recently active are different things",
};
const ex = (execution_id: string, kind: string, o = {}) => ({
  execution_id, tenant_id: "fx-client-a", brand_id: "fx-brand-a", kind, workflow_id: kind === "workflow" ? "W09" : null, pipeline: kind === "workflow" ? null : "shorts", status: "AWAITING_APPROVAL",
  run_status: null, state: "waiting_approval", topic: "Feed the sourdough starter", created_at: T, updated_at: T, ...o,
});
const explanation = {
  execution: ex(RUN, "production_run"),
  family: [{ ...ex(RUN, "production_run"), relation: "this" }, { ...ex(GEN, "workflow"), relation: "generation" }],
  decision: { summary: "Workflow W09 was planned with 7 step(s).", workflow_id: "W09", workflow_name: "Short video", topic: "Feed the sourdough starter", topic_reason: "scored 0.48 from client knowledge", strategy_refs: [], reason_codes: ["NO_CANDIDATE_SIGNAL"], approval_level: "sandbox_review", approval_reasons: ["a human decides every item"], missing_context: ["market_research"] },
  sources: [{ source_ref: "src-1", label: "Bakery handbook", level: "client", kind: "document", permission_basis: "client_supplied", freshness: "fresh", synthetic: true, items: 1 }],
  knowledge: [{ execution_id: GEN, step_id: "s1", role_id: "A15", capability_id: "C021", usage: "cited", purpose: "scripting", level: "shared", item_ref: "kn:shared:1", item_id: "1", title: null, node_path: "Bread", source_label: null, permission_basis: null, freshness: "fresh", claim_support: true, synthetic: true, score: 0.7, created_at: T }],
  context: [], memory: { category: 1, brand: 0, written: ["m1"] },
  routing: [{ execution_id: GEN, workflow_id: "W09", step_id: "s1", role_id: "A15", role_name: "Writing Agent", capability_id: "C021", authorized: true, status: "DRAFT", attempt: 1, selected_because: ["owns workflow W09 step 1"], rejected: [{ role_id: "A16", capability_id: "C022", reason: "not mapped to this workflow" }], restrictions: ["mock provider only"] }],
  providers: [{ request_id: "p1", provider_id: "mock", operation: "speech", model_id: "mock-speech", state: "SUCCEEDED", attempts: 1, error_kind: null, cost_microcredits: null, synthetic: true, created_at: T }],
  checks: [{ id: "stage:9", name: "Evidence matching", status: "PASS", state: "completed", reason: null }], proposals: [], costs_visible: false, detail_level: "internal",
  withheld: ["prompts", "model reasoning"], synthetic: true,
};
const STAGES = ["source", "research", "knowledge", "retrieval", "central_brain", "brief", "production", "quality", "approval", "publication", "performance", "learning"];
const lineage = {
  execution: explanation.execution, root_execution_id: RUN, withheld: [], synthetic: true, missing: ["publication", "performance"],
  nodes: STAGES.map((id) => {
    const recorded = id !== "publication" && id !== "performance";
    return {
      id, label: id === "central_brain" ? "Central Brain" : id[0].toUpperCase() + id.slice(1), recorded, state: !recorded ? null : id === "approval" ? "waiting_approval" : "completed", count: recorded ? 1 : 0,
      summary: id === "publication" ? "Nothing is published: live publishing is OFF and no verified receipt exists." : `${id} summary`,
      evidence: recorded ? [{ type: id === "source" ? "source" : "execution", id: `${id}-1`, label: `${id} record`, state: null, at: T, synthetic: true }] : [],
    };
  }),
  edges: STAGES.slice(1).map((target, i) => ({ source: STAGES[i], target, recorded: !["publication", "performance"].includes(target) && !["publication", "performance"].includes(STAGES[i]) })),
};
const task = (format: string, workflow_id: string, o: Partial<FocusedTask> = {}): FocusedTask => ({
  format, workflow_id, workflow_name: `${workflow_id} workflow`, step: 1, role_id: "A19", role_name: "Design Agent", capability_id: "C022", capability_name: "Storyboard", start: "objective", platforms: ["whatsapp"], prefix: null, page: null, ...o,
});
const TASKS = [
  task("carousel_storyboard", "W10", { platforms: ["whatsapp", "youtube"] }),
  task("cta_copy_placement", "W15", { start: "evidence_run", platforms: ["journey"], prefix: "journeys" }),
  task("weekly_trend_synthesis", "W02", { start: "page", platforms: ["research"], page: "/research" }),
];
const channel = (platform: string, i: number, brand = "fx-brand-a") => ({ brand_id: brand, channel_id: `${brand}-${platform}-${i}`, label: `${platform} channel ${i}`, live_enabled: false, planning_scope: true, platform, state: "PLANNING_SCOPE_LIVE_OFF", synthetic: true });
const gets = (ctx: unknown) => ({
  ...m37Gets(ctx),
  "brain-monitor/tasks": { items: TASKS, synthetic: true }, channels: { items: [channel("whatsapp", 1), channel("youtube", 1), channel("youtube", 2), channel("youtube", 1, "fx-brand-z")], synthetic: true },
  "brain-monitor/overview": overview, "brain-monitor/executions": { items: [ex(RUN, "production_run"), ex(GEN, "workflow")], more: false, synthetic: true },
  [`brain-monitor/executions/${RUN}`]: explanation, [`brain-monitor/executions/${RUN}/lineage`]: lineage,
});
const CODES = /\b(W\d{2}|A\d{2}|C\d{3})\b/;
const node = (page: Page, id: string) => page.locator(`.react-flow__node[data-id="${id}"]`);

test("registered, executable and recently active agents are different numbers, and an agent leads to its executions", async ({ page }) => {
  const log = await installM37(page, gets(CTX_ADMIN));
  await page.goto("/intelligence/brain");
  await expect(page.getByTestId("brain-registered")).toContainText("3");
  await expect(page.getByTestId("brain-executable")).toContainText("2");
  await expect(page.getByTestId("brain-active")).toContainText("1");
  await page.getByTestId("brain-agent-filter").selectOption("idle");
  await expect(page.getByTestId("brain-agent")).toHaveCount(1);
  await expect(page.getByTestId("brain-agent")).toContainText("Not in this period");
  await page.getByTestId("brain-agent-filter").selectOption("active");
  await page.getByRole("button", { name: "Writing Agent" }).click();
  await expect.poll(() => log.calls.some((c) => c.path === "brain-monitor/executions" && c.search.includes("role_id=A15"))).toBe(true);
  await page.getByTestId("brain-client").selectOption("fx-client-1");
  await expect.poll(() => log.calls.some((c) => c.path === "brain-monitor/overview" && c.search.includes("tenant_id=fx-client-1"))).toBe(true);
  await page.getByTestId("brain-view-workflows").click();
  await expect(page.getByTestId("brain-workflows")).toContainText("7 of 7");
  await expect(page.getByTestId("brain-workflows")).toContainText("Writing Agent"); // people read names
  await expect(page.locator("main")).not.toContainText(CODES);
});

test("one execution: decision, records and the path from source to learning", async ({ page }) => {
  const log = await installM37(page, gets(CTX_EDITOR));
  await page.goto("/intelligence/brain");
  await page.getByTestId("brain-execution").first().getByRole("button").click();
  await expect(page.getByTestId("brain-summary")).toHaveText("The workflow was planned with 7 step(s).");
  await expect(page.getByTestId("brain-codes")).toContainText("NO_CANDIDATE_SIGNAL");
  await expect(page.getByTestId("brain-open-run")).toHaveAttribute("href", `/executions/production/${RUN}`);
  await expect(page.getByTestId("flow-node")).toHaveCount(12);
  await expect(node(page, "publication")).toContainText("Not recorded");
  await node(page, "publication").click();
  await expect(page.getByTestId("lineage-panel")).toContainText("live publishing is OFF");
  await expect(page.getByTestId("lineage-panel")).toContainText("Not recorded");
  await expect(page.getByTestId("brain-sources")).toContainText("Bakery handbook");
  await page.getByTestId("brain-routing").locator("> summary").click();
  await page.getByTestId("brain-routing").getByText("1 rejected candidate(s)").click();
  await expect(page.getByTestId("brain-routing")).toContainText("Not another one: not mapped to this workflow");
  await page.getByTestId("brain-providers").locator("> summary").click();
  await expect(page.getByTestId("brain-providers")).toContainText("cost hidden for this role");
  await page.getByTestId("brain-knowledge").locator("> summary").click();
  await expect(page.getByTestId("brain-knowledge")).toContainText("title withheld");
  await expect(page.getByTestId("brain-withheld")).toContainText("prompts");
  await expect(page.locator("main")).not.toContainText(CODES);
  expect(log.calls.filter((c) => c.method !== "GET")).toEqual([]);
  expect(log.external).toEqual([]);
});

test("a client viewer gets its own content story, no agents, routing or providers", async ({ page }) => {
  const g = gets(CTX_VIEWER);
  const log = await installM37(page, { ...g, [`brain-monitor/executions/${RUN}`]: { ...explanation, detail_level: "client", routing: [], providers: [] } });
  await page.goto("/intelligence/brain");
  await expect(page.getByTestId("brain-execution")).toHaveCount(2);
  await expect(page.getByTestId("brain-agents")).toHaveCount(0);
  expect(log.calls.some((c) => c.path === "brain-monitor/overview")).toBe(false);
  await page.goto(`/intelligence/brain?execution_id=${RUN}`);
  await expect(page.getByTestId("brain-decision")).toBeVisible();
  await expect(page.getByTestId("brain-routing")).toHaveCount(0);
  await expect(page.getByTestId("brain-providers")).toHaveCount(0);
});

test("a focused task is started from a topic and opens as an execution; the longer ones lead to their form", async ({ page }) => {
  const log = await installM37(page, { ...gets(CTX_EDITOR), [`brain-monitor/executions/${GEN}`]: { ...explanation, execution: ex(GEN, "workflow") }, [`brain-monitor/executions/${GEN}/lineage`]: lineage }, (c) => {
    if (c.path === "brain/executions") return { status: 202, body: { execution_id: GEN, status: "AWAITING_APPROVAL" } };
    if (c.path === "journeys/runs") return { status: 422, body: { error_code: "VALIDATION_FAILED", message: "not enough evidence", correlation_id: "fx", retryable: false } };
    return undefined;
  });
  await page.goto("/intelligence/brain");
  const box = page.getByTestId("focused-tasks");
  await box.locator("> summary").click();
  await expect(box.getByTestId("focused-task")).toHaveCount(3);
  await expect(box.getByRole("link", { name: "Open Research" })).toHaveAttribute("href", "/research?variant=weekly_trend_synthesis");
  await box.locator('[data-format="cta_copy_placement"]').getByRole("button", { name: "Start" }).click();
  await page.getByTestId("focused-intent").selectOption("commercial");
  await page.getByTestId("focused-start").click();
  await expect(page.getByTestId("focused-error")).toContainText("not enough evidence");
  await page.getByRole("button", { name: "Back to the list" }).click();
  await page.getByTestId("focused-search").fill("carousel");
  await box.getByRole("button", { name: "Start" }).click();
  await expect(page.getByTestId("focused-start")).toBeDisabled();
  await page.getByTestId("focused-topic").fill("Explain how to feed a starter");
  await page.getByTestId("focused-platform").selectOption("youtube");
  await expect(page.getByTestId("focused-channel").locator("option")).toHaveCount(2); // this brand's only
  await page.getByTestId("focused-start").click();
  await expect(page.getByTestId("brain-decision")).toBeVisible();
  const posts = log.calls.filter((c) => c.method === "POST");
  expect(posts.map((c) => c.body)).toEqual([
    { brand_id: "fx-brand-a", variant: "cta_copy_placement", asset_intent: "commercial", target_platform: "whatsapp" },
    { objective: "Explain how to feed a starter", brand_id: "fx-brand-a", platform: "youtube", channel_id: "fx-brand-a-youtube-1", format: "carousel_storyboard" },
  ]);
  expect(posts.every((c) => !!c.headers["idempotency-key"])).toBe(true);
});

test("proposed checks are labelled, and one that is switched off cannot be run", async ({ page }) => {
  const annex = (proposal_id: string, workflow_id: string, enabled: boolean) => ({ proposal_id, role_id: "A07", capability_id: "C010", workflow_id, source_workflow_id: workflow_id, status: "PROPOSED", enabled });
  const log = await installM37(page, { ...gets(CTX_EDITOR), "brain/proposed-annexes": { annexes: [annex("PX-1", "W09", true), annex("PX-2", "W09", false), annex("PX-3", "W12", true)] } }, (c) =>
    c.path === "brain/proposed-annexes/PX-1/runs"
      ? { status: 201, body: { proposal_id: "PX-1", proposal_status: "PROPOSED", advisory: true, target_execution_id: RUN, target_status: "AWAITING_APPROVAL", source_execution_id: RUN, source_step_id: "s1", run_status: "RECORDED", reason: null, output: null, warnings: ["advice only"], synthetic: true } }
      : undefined,
  );
  await page.goto(`/intelligence/brain?execution_id=${RUN}`);
  await expect(page.getByTestId("proposed-check")).toHaveCount(2);
  await expect(page.locator('[data-id="PX-2"]').getByRole("button")).toBeDisabled();
  await page.locator('[data-id="PX-1"]').getByRole("button").click();
  await expect(page.getByTestId("proposed-result")).toContainText("advice only");
  expect(log.calls.find((c) => c.method === "POST")?.body).toEqual({ brand_id: "fx-brand-a", target_execution_id: RUN });
  await expect(page.getByTestId("proposed-plain")).toHaveCount(0); // nothing said in plain words: no empty list
});

test("a proposed result with plain lines has a name and shows them in order", async ({ page }) => {
  const id = "RA-A18-C022-W06";
  await installM37(page, { ...gets(CTX_EDITOR), "brain/proposed-annexes": { annexes: [{ proposal_id: id, role_id: "A18", capability_id: "C022", workflow_id: "W09", source_workflow_id: "W09", status: "PROPOSED", enabled: true }] } }, (c) =>
    c.path === `brain/proposed-annexes/${id}/runs`
      ? { status: 201, body: { proposal_id: id, proposal_status: "PROPOSED", advisory: true, target_execution_id: RUN, target_status: "AWAITING_APPROVAL", source_execution_id: RUN, source_step_id: "s5", run_status: "NEEDS_REVIEW", reason: null, output: { plain: ["0 to 2 s · title: Feeding a starter", "2 to 6 s · point: Equal weights"] }, warnings: [], synthetic: true } }
      : undefined,
  );
  await page.goto(`/intelligence/brain?execution_id=${RUN}`);
  await expect(page.getByTestId("proposed-check")).toContainText("This text as a sequence of scenes");
  await page.getByTestId("proposed-check").getByRole("button").click();
  await expect(page.getByTestId("proposed-plain").locator("li")).toHaveText(["0 to 2 s · title: Feeding a starter", "2 to 6 s · point: Equal weights"]);
});

test("an administrator sees the tasks but starts none of them", async ({ page }) => {
  await installM37(page, gets(CTX_ADMIN));
  await page.goto("/intelligence/brain");
  await page.getByTestId("focused-tasks").locator("> summary").click();
  await expect(page.getByTestId("focused-readonly")).toBeVisible();
  await expect(page.locator('[data-format="carousel_storyboard"]').getByRole("button")).toBeDisabled();
});

test("pure helpers: a run body names its variant only when one was chosen", () => {
  expect(filterTasks(TASKS, "trend w02").map((t) => t.format)).toEqual(["weekly_trend_synthesis"]);
  expect(evidenceBody(task("sitemap", "W13", { start: "evidence_run", prefix: "seo-diagnostics" }), "b", { topic: "", platform: "seo", channel: "", intent: "informational" })).toEqual({ brand_id: "b", variant: "sitemap" });
  const w02 = { brandId: "b", trigger: "missing_coverage", demandStart: T, demandEnd: T, contentStart: "", contentEnd: "", sources: [], records: [], note: "" };
  expect("variant" in backfillBody(w02)).toBe(false);
  expect(backfillBody({ ...w02, variant: "weekly_trend_synthesis" }).variant).toBe("weekly_trend_synthesis");
  expect(signalsBody({ brandId: "b", trigger: "poll", variant: "emerging_signals", sources: [], signals: [], note: "" }).variant).toBe("emerging_signals");
});

test("pure helpers: agent filters and a graph that never turns a missing record into a state", () => {
  expect(filterAgents(AGENTS, "", "not_executable").map((a) => a.role_id)).toEqual(["A32"]);
  expect(filterAgents(AGENTS, "w09 writing", "all").map((a) => a.role_id)).toEqual(["A15"]);
  const g = lineageGraph(lineage as unknown as MonitorLineage);
  expect(g.nodes.find((n) => n.id === "performance")).toMatchObject({ state: undefined, sub: "Not recorded" });
  expect(g.edges.filter((e) => e.state === "idle").map((e) => e.target)).toEqual(["publication", "performance", "learning"]);
});
