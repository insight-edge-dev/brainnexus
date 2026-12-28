/**
 * Mission 43 (operator-approved, beyond RC4; sandbox, pre-T00): typed client and pure helpers of the execution pages
 * (/sandbox/v1/executions). Every state shown comes from the backend's stored records.
 */
import type { ExecutionGraphOut, ExecutionPage, NodeInspector, ProviderHoldOut, RunDecisionOut } from "../contracts/generated";
import { qs, seg } from "./multiclient-client";
import { ldKey } from "./category-intel";
import { sandboxGet, sandboxPost } from "./sandbox-client";

export type ExecutionKind = "automation" | "production" | "workflow";
export type GraphView = "workflow" | "steps";
export const KIND_LABEL: Record<ExecutionKind, string> = {
  automation: "Automation run",
  production: "Content production",
  workflow: "Central Brain workflow",
};
/** What started a run, in words. */
export const STARTED: Record<string, string> = { manual: "Started by hand", schedule: "Started by its schedule", interval: "Started by its schedule", event: "Started by an event" };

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
  /** only the runs of one automation */
  automation_id?: string | null;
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

/** A Central Brain run that has not ended: a person continues it or ends it. */
export const runDecision = {
  go: (t: string | null, id: string) => sandboxPost<RunDecisionOut>(`executions/workflow/${seg(id)}/continue${qs({ tenant_id: t })}`, {}, ldKey("run")),
  /** Mission 45: wait for the provider that is away, or go on with another approved engine. It orders nothing. */
  provider: (t: string | null, id: string, choice: "wait" | "other_engine", engine?: string) =>
    sandboxPost<ProviderHoldOut>(`executions/production/${seg(id)}/provider-choice${qs({ tenant_id: t })}`, { choice, ...(engine ? { engine } : {}) }, ldKey("run")),
  end: (t: string | null, id: string, reason: string) => sandboxPost<RunDecisionOut>(`executions/workflow/${seg(id)}/end${qs({ tenant_id: t })}`, { reason }, ldKey("run")),
};

const count = (n: number, part: string) => `${n} ${part}${n === 1 ? "" : "s"}`;
function counted(parts: readonly string[]): string {
  const by = new Map<string, number>();
  for (const p of parts) by.set(p, (by.get(p) ?? 0) + 1);
  return [...by].map(([p, n]) => count(n, p)).join(", ");
}

/** Which parts are held, and which were not even ordered because of it. */
export function heldText(h: Pick<ProviderHoldOut, "held" | "provider">): string {
  const of = (b: "unavailable" | "not_ordered") => counted(h.held.filter((x) => x.because === b).map((x) => x.part));
  const rest = of("not_ordered");
  return `This piece is held because ${h.provider} is unavailable. Missing because of it: ${of("unavailable")}.${rest ? ` Not ordered any more: ${rest}.` : ""}`;
}

/** What is made already and is not paid for twice. */
export const keptText = (h: Pick<ProviderHoldOut, "kept">): string =>
  h.kept.length ? `Already made and kept: ${h.kept.map((k) => count(k.count, k.part)).join(", ")}.` : "Nothing was made before it stopped.";

/** "Until 24 Dec" includes the whole day: the backend's upper bound is exclusive. */
export function dayAfter(day: string): string | null {
  const t = day ? Date.parse(`${day}T00:00:00Z`) : NaN;
  return Number.isNaN(t) ? null : new Date(t + 86_400_000).toISOString();
}

/** `tenant`: only for a platform administrator, who reads another client. */
const DESIGN: Record<string, string> = {
  "V-CONTRAST": "text is hard to read on its background",
  "V-BLANK": "a picture is empty",
  "V-DUPLICATE": "two pictures are the same",
  "V-REUSE": "a picture was used before",
  "V-SUBJECT": "a picture does not show its subject",
};
/** Why a step stopped, in words: the codes of the design check become sentences, every other text stays as it is. */
export function reasonText(reason: string): string {
  const m = /^DESIGN_QUALITY_HELD: (.*)$/s.exec(reason);
  if (!m) return reason;
  const found = [...new Set(m[1].match(/[A-Z]+-[A-Z]+/g) ?? [])].map((c) => DESIGN[c]).filter(Boolean);
  return `The design check stopped this piece${found.length ? `: ${found.join("; ")}` : ""}. Make a new version or ask for a revision on its content page. (${m[1]})`;
}

export const executionHref = (kind: string, id: string, tenant: string | null = null) => `/executions/${encodeURIComponent(kind)}/${encodeURIComponent(id)}${tenant ? `?tenant=${encodeURIComponent(tenant)}` : ""}`;

/** How often the page asks again (ms): quickly while work runs, slowly while a person decides, never once finished. */
export function pollEvery(state: string, moving: boolean): number | null {
  if (moving) return 2000;
  return state === "waiting_approval" || state === "waiting_dependency" ? 15000 : null;
}

export function durationText(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) return "not reported";
  if (ms < 1000) return `${ms} ms`;
  if (ms < 59_950) return `${(ms / 1000).toFixed(1)} s`;
  const s = Math.round(ms / 1000); // rounded once, or 5 min 59.7 s reads "5 min 60 s"
  const m = Math.floor(s / 60);
  if (m < 60) return `${m} min ${s % 60} s`;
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

/** What the time beside a step says: how long it took, or how long it has been working. `now` is null before the first tick. */
export function stepTime(n: { state: string; started_at: string | null; duration_ms: number | null }, now: number | null): string | null {
  if (n.duration_ms !== null) return durationText(n.duration_ms);
  if ((n.state !== "running" && n.state !== "retrying") || !n.started_at || now === null) return null;
  const ms = now - Date.parse(n.started_at);
  return ms >= 0 ? durationText(Math.floor(ms / 1000) * 1000) : null;
}

/** Steps whose recorded times overlap with this one: they really ran at the same time. */
export function ranTogether(nodes: readonly { id: string; started_at: string | null; finished_at: string | null; state: string }[], id: string): string[] {
  const span = (n: { started_at: string | null; finished_at: string | null; state: string }) => {
    const a = Date.parse(n.started_at ?? "");
    const b = n.finished_at ? Date.parse(n.finished_at) : n.state === "running" || n.state === "retrying" ? Number.POSITIVE_INFINITY : Number.NaN;
    return Number.isNaN(a) || Number.isNaN(b) || b <= a ? null : ([a, b] as const);
  };
  const me = nodes.find((n) => n.id === id);
  const x = me ? span(me) : null;
  if (!x) return [];
  return nodes.filter((n) => {
    const y = n.id === id ? null : span(n);
    return !!y && y[0] < x[1] && x[0] < y[1];
  }).map((n) => n.id);
}
