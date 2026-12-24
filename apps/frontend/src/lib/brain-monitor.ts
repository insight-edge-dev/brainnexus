/**
 * Mission 43 (operator-approved beyond RC4; sandbox, pre-T00): client of the Central Brain monitor
 * (/sandbox/v1/brain-monitor). Read only. Everything comes from stored records; "not recorded" is never success.
 */
import type { MonitorAgent, MonitorExecutionList, MonitorExplanation, MonitorLineage, MonitorOverview } from "../contracts/generated";
import { qs, seg } from "./category-intel";
import { foldedLayout, type FlowEdgeData, type FlowNodeData } from "./flow-graph";
import { sandboxGet } from "./sandbox-client";

export const brainMonitorApi = {
  overview: (tenantId: string | null, days: number) => sandboxGet<MonitorOverview>(`brain-monitor/overview${qs({ tenant_id: tenantId, days })}`),
  executions: (tenantId: string | null, f: { workflow_id?: string; status?: string; role_id?: string }) =>
    sandboxGet<MonitorExecutionList>(`brain-monitor/executions${qs({ tenant_id: tenantId, workflow_id: f.workflow_id || undefined, status: f.status || undefined, role_id: f.role_id || undefined, limit: 50 })}`),
  explain: (tenantId: string | null, id: string) => sandboxGet<MonitorExplanation>(`brain-monitor/executions/${seg(id)}${qs({ tenant_id: tenantId })}`),
  lineage: (tenantId: string | null, id: string) => sandboxGet<MonitorLineage>(`brain-monitor/executions/${seg(id)}/lineage${qs({ tenant_id: tenantId })}`),
};

export const PATH_TEXT: Record<MonitorAgent["path"], { label: string; tone: "ok" | "warn" | "bad" | "idle" }> = {
  EXECUTABLE: { label: "Executable", tone: "ok" },
  PROPOSED_ONLY: { label: "Proposed only", tone: "warn" },
  BLOCKED_BY_POLICY: { label: "Blocked by policy", tone: "warn" },
  DISABLED_BY_SCOPE: { label: "Out of scope", tone: "idle" },
  NO_PATH: { label: "No path", tone: "bad" },
};

export type AgentFilter = "all" | "active" | "idle" | "not_executable";
export function filterAgents(agents: readonly MonitorAgent[], q: string, f: AgentFilter): MonitorAgent[] {
  const words = q.toLowerCase().split(/\s+/).filter(Boolean);
  return agents.filter((a) => {
    if (f === "active" && !a.recently_active) return false;
    if (f === "idle" && (a.recently_active || a.path !== "EXECUTABLE")) return false;
    if (f === "not_executable" && a.path === "EXECUTABLE") return false;
    const text = [a.role_id, a.name, a.department ?? "", ...a.owns_steps_in, ...a.ran_in].join(" ").toLowerCase();
    return words.every((w) => text.includes(w));
  });
}

const KINDS: Record<string, string> = {
  source: "data", research: "research", knowledge: "data", retrieval: "intelligence", central_brain: "brain", brief: "agent", production: "media",
  quality: "control", approval: "approval", publication: "publishing", performance: "analytics", learning: "learning",
};

/** The lineage as a canvas graph: a stage without a stored record is dimmed text, never a state. */
export function lineageGraph(l: MonitorLineage): { nodes: FlowNodeData[]; edges: FlowEdgeData[] } {
  const edges = l.edges.map((e): FlowEdgeData => ({ source: e.source, target: e.target, state: e.recorded ? "taken" : "idle" }));
  const nodes = l.nodes.map(
    (n): FlowNodeData => ({ id: n.id, label: n.label, kind: KINDS[n.id] ?? "agent", state: n.state ?? undefined, sub: n.recorded ? `${n.count} record${n.count === 1 ? "" : "s"}` : "Not recorded" }),
  );
  const at = foldedLayout(nodes, edges);
  return { nodes: nodes.map((n) => ({ ...n, position: at[n.id] })), edges };
}
