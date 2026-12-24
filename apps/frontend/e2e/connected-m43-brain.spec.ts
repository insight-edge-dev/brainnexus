/**
 * Mission 43 (operator-approved beyond RC4; sandbox, pre-T00): the Central Brain monitor against the hermetic fixture
 * backend. What the backend reads and withholds is proved by test_m43_brain_monitor.
 */
import { expect, test, type Page } from "@playwright/test";
import { CTX_ADMIN, CTX_EDITOR, CTX_VIEWER, installM37, m37Gets } from "./fixtures/m37-backend";
import { filterAgents, lineageGraph } from "../src/lib/brain-monitor";
import type { MonitorAgent, MonitorLineage } from "../src/contracts/generated";

const T = "2026-12-25T09:00:00.000Z";
const RUN = "a47f506c-69a3-46cb-ac1c-5bf5a795c41e";
const GEN = "696b63af-5fda-432c-a6a8-c8dfbbdce9b0";
const agent = (role_id: string, name: string, o: Partial<MonitorAgent> = {}): MonitorAgent => ({
  role_id, name, department: "Content", path: "EXECUTABLE", path_reason: "plan step", recently_active: false, steps: 0, failed_steps: 0, last_active_at: null, owns_steps_in: ["W09"], ran_in: [], ...o,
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
const gets = (ctx: unknown) => ({
  ...m37Gets(ctx), "brain-monitor/overview": overview, "brain-monitor/executions": { items: [ex(RUN, "production_run"), ex(GEN, "workflow")], more: false, synthetic: true },
  [`brain-monitor/executions/${RUN}`]: explanation, [`brain-monitor/executions/${RUN}/lineage`]: lineage,
});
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
});

test("one execution: decision, records and the path from source to learning", async ({ page }) => {
  const log = await installM37(page, gets(CTX_EDITOR));
  await page.goto("/intelligence/brain");
  await page.getByTestId("brain-execution").first().getByRole("button").click();
  await expect(page.getByTestId("brain-summary")).toContainText("7 step(s)");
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
  await expect(page.getByTestId("brain-routing")).toContainText("Not A16 C022: not mapped to this workflow");
  await page.getByTestId("brain-providers").locator("> summary").click();
  await expect(page.getByTestId("brain-providers")).toContainText("cost hidden for this role");
  await page.getByTestId("brain-knowledge").locator("> summary").click();
  await expect(page.getByTestId("brain-knowledge")).toContainText("title withheld");
  await expect(page.getByTestId("brain-withheld")).toContainText("prompts");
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

test("pure helpers: agent filters and a graph that never turns a missing record into a state", () => {
  expect(filterAgents(AGENTS, "", "not_executable").map((a) => a.role_id)).toEqual(["A32"]);
  expect(filterAgents(AGENTS, "w09 writing", "all").map((a) => a.role_id)).toEqual(["A15"]);
  const g = lineageGraph(lineage as unknown as MonitorLineage);
  expect(g.nodes.find((n) => n.id === "performance")).toMatchObject({ state: undefined, sub: "Not recorded" });
  expect(g.edges.filter((e) => e.state === "idle").map((e) => e.target)).toEqual(["publication", "performance", "learning"]);
});
