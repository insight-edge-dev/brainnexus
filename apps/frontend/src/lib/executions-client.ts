/**
 * Mission 43 (operator-approved, beyond RC4; sandbox, pre-T00): typed client and pure helpers of the execution pages
 * (/sandbox/v1/executions). Every state shown comes from the backend's stored records.
 */
import type { ExecutionGraphOut, ExecutionPage, NodeInspector } from "../contracts/generated";
import { qs, seg } from "./multiclient-client";
import { sandboxGet } from "./sandbox-client";

export type ExecutionKind = "automation" | "production" | "workflow";
export type GraphView = "workflow" | "steps";
export const KIND_LABEL: Record<ExecutionKind, string> = {
  automation: "Automation run",
  production: "Content production",
  workflow: "Central Brain workflow",
};

export interface HistoryQuery {
  tenant_id: string | null;
  brand_id: string | null;
  kind: string;
  state: string;
  workflow: string;
  role_id: string;
  since: string;
  until: string;
  q: string;
  include_children: boolean;
  cursor: string | null;
}

export const executionsApi = {
  history: (h: HistoryQuery) =>
    sandboxGet<ExecutionPage>(
      `executions${qs({ ...h, since: h.since ? `${h.since}T00:00:00Z` : null, until: dayAfter(h.until), include_children: h.include_children ? "true" : null, limit: 50 })}`,
    ),
  graph: (t: string | null, kind: ExecutionKind, id: string, view: GraphView) =>
    sandboxGet<ExecutionGraphOut>(`executions/${seg(kind)}/${seg(id)}/graph${qs({ tenant_id: t, view })}`),
  node: (t: string | null, kind: ExecutionKind, id: string, node: string, view: GraphView) =>
    sandboxGet<NodeInspector>(`executions/${seg(kind)}/${seg(id)}/nodes/${seg(node)}${qs({ tenant_id: t, view })}`),
};

/** "Until 24 Dec" includes the whole day: the backend's upper bound is exclusive. */
export function dayAfter(day: string): string | null {
  const t = day ? Date.parse(`${day}T00:00:00Z`) : NaN;
  return Number.isNaN(t) ? null : new Date(t + 86_400_000).toISOString();
}

export const executionHref = (kind: string, id: string, view?: GraphView) =>
  `/executions/${encodeURIComponent(kind)}/${encodeURIComponent(id)}${view === "steps" ? "?view=steps" : ""}`;
export const contentHref = (id: string) => `/content/${encodeURIComponent(id)}`;

/** How often the page asks again (ms): quickly while work runs, slowly while a person decides, never once finished. */
export function pollEvery(state: string, moving: boolean): number | null {
  if (moving) return 2000;
  return state === "waiting_approval" || state === "waiting_dependency" ? 15000 : null;
}

export function durationText(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) return "not reported";
  if (ms < 1000) return `${ms} ms`;
  const s = ms / 1000;
  if (s < 60) return `${s.toFixed(1)} s`;
  const m = Math.floor(s / 60);
  if (m < 60) return `${m} min ${Math.round(s % 60)} s`;
  const h = Math.floor(m / 60);
  return h < 48 ? `${h} h ${m % 60} min` : `${Math.floor(h / 24)} d ${h % 24} h`;
}

/** Real money in micro-credits (1 000 000 = 1 USD) or the plain fact that it is not known. */
export function usdText(micro: number | null | undefined): string {
  return micro === null || micro === undefined ? "not known" : `USD ${(micro / 1_000_000).toFixed(micro && micro < 10_000 ? 4 : 2)}`;
}

export interface TimelineLike {
  at: string;
  node: string;
  state: string;
}

/**
 * The stored states after the first `upto` recorded events. A step without a recorded event so far had not started.
 * `null` = the present: the states the backend reports now.
 */
export function replayStates(nodes: readonly { id: string; state: string }[], timeline: readonly TimelineLike[], upto: number | null): Record<string, string> {
  if (upto === null) return Object.fromEntries(nodes.map((n) => [n.id, n.state]));
  const out: Record<string, string> = Object.fromEntries(nodes.map((n) => [n.id, "not_started"]));
  for (const e of timeline.slice(0, upto)) if (e.node in out) out[e.node] = e.state;
  return out;
}

const FINISHED = new Set(["completed", "failed", "held", "skipped", "cancelled"]);
/** Edge states for a set of node states (the same rule as the backend's, used for the replay). */
export function replayEdge(source: string | undefined, target: string | undefined): "idle" | "active" | "taken" {
  if ((target === "running" || target === "retrying") && source && FINISHED.has(source)) return "active";
  return source === "completed" && target && target !== "cancelled" && (FINISHED.has(target) || target === "waiting_approval") ? "taken" : "idle";
}
