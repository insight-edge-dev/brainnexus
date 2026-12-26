/**
 * Mission 43 (operator-approved beyond RC4; sandbox, pre-T00): client of the Central Brain monitor
 * (/sandbox/v1/brain-monitor). Everything shown comes from stored records; "not recorded" is never success. The one
 * thing it can start is a focused task, through the same endpoints every other Central Brain execution uses.
 */
import type { B6FRunResult, BrainExecutionOut, BrainObjectiveCreate, ChannelItem, FocusedTask, FocusedTaskList, MonitorAgent, MonitorExecutionList, MonitorExplanation, MonitorLineage, MonitorOverview, ProposedAnnexList, ProposedAnnexRunIn, ProposedAnnexRunOut } from "../contracts/generated";
import { qs, seg } from "./category-intel";
import type { FlowEdgeData, FlowNodeData } from "./flow-graph";
import { humanize } from "./format";
import { sandboxGet, sandboxPost } from "./sandbox-client";

export const brainMonitorApi = {
  overview: (tenantId: string | null, days: number) => sandboxGet<MonitorOverview>(`brain-monitor/overview${qs({ tenant_id: tenantId, days })}`),
  executions: (tenantId: string | null, f: { workflow_id?: string; status?: string; role_id?: string }) =>
    sandboxGet<MonitorExecutionList>(`brain-monitor/executions${qs({ tenant_id: tenantId, workflow_id: f.workflow_id || undefined, status: f.status || undefined, role_id: f.role_id || undefined, limit: 50 })}`),
  explain: (tenantId: string | null, id: string) => sandboxGet<MonitorExplanation>(`brain-monitor/executions/${seg(id)}${qs({ tenant_id: tenantId })}`),
  lineage: (tenantId: string | null, id: string) => sandboxGet<MonitorLineage>(`brain-monitor/executions/${seg(id)}/lineage${qs({ tenant_id: tenantId })}`),
  tasks: () => sandboxGet<FocusedTaskList>("brain-monitor/tasks"),
  annexes: () => sandboxGet<ProposedAnnexList>("brain/proposed-annexes"),
  runAnnex: (proposalId: string, body: ProposedAnnexRunIn, key: string) => sandboxPost<ProposedAnnexRunOut>(`brain/proposed-annexes/${seg(proposalId)}/runs`, body, key),
  startObjective: (body: BrainObjectiveCreate, key: string) => sandboxPost<BrainExecutionOut>("brain/executions", body, key),
  startEvidenceRun: (prefix: string, body: Record<string, unknown>, key: string) => sandboxPost<B6FRunResult>(`${seg(prefix)}/runs`, body, key),
};

export interface FocusedDraft {
  topic: string;
  platform: string;
  channel: string;
  intent: "informational" | "navigational" | "commercial";
  target?: string;
}
export const taskTitle = (t: FocusedTask): string => humanize(t.format);
export function filterTasks(tasks: readonly FocusedTask[], q: string): FocusedTask[] {
  const words = q.toLowerCase().split(/\s+/).filter(Boolean);
  return tasks.filter((t) => {
    const text = [t.format.replaceAll("_", " "), t.capability_id, t.capability_name, t.role_name, t.workflow_id, t.workflow_name].join(" ").toLowerCase();
    return words.every((w) => text.includes(w));
  });
}
/** The brand's channels a plan may be made for; a channel outside the planning scope is refused by the backend. */
export const channelsFor = (items: readonly ChannelItem[], brand: string | null, platform: string): ChannelItem[] =>
  items.filter((c) => c.brand_id === brand && c.platform === platform && c.planning_scope);
export function evidenceBody(t: FocusedTask, brand: string, d: FocusedDraft): Record<string, unknown> {
  return { brand_id: brand, variant: t.format, ...(t.workflow_id === "W15" ? { asset_intent: d.intent, target_platform: d.target ?? "whatsapp" } : {}) };
}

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
  return { nodes, edges };
}
