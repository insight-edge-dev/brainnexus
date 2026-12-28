/**
 * Mission 43 (operator-approved, beyond RC4): the shared graph model of the workflow editor and the execution view.
 * Pure helpers (no React Flow import) so that layout, search and state wording can be tested on their own.
 */
import { Graph, layout as dagreLayout } from "@dagrejs/dagre";

export const FLOW_STATES = {
  not_started: { label: "Not started", tone: "idle", mark: "○" },
  queued: { label: "Queued", tone: "idle", mark: "…" },
  running: { label: "Running", tone: "live", mark: "▶" },
  waiting_dependency: { label: "Waiting for an earlier step", tone: "idle", mark: "⧗" },
  waiting_approval: { label: "Waiting for approval", tone: "wait", mark: "✋" },
  completed: { label: "Completed", tone: "ok", mark: "✓" },
  failed: { label: "Failed", tone: "bad", mark: "✕" },
  retrying: { label: "Retrying", tone: "live", mark: "↻" },
  held: { label: "Held", tone: "wait", mark: "‖" },
  skipped: { label: "Skipped", tone: "idle", mark: "↷" },
  cancelled: { label: "Cancelled", tone: "bad", mark: "⊘" },
} as const;
export type FlowState = keyof typeof FLOW_STATES;
/** A state this version does not know is shown as reported, never as success. */
export const flowState = (s: string | null | undefined) =>
  s && s in FLOW_STATES ? FLOW_STATES[s as FlowState] : { label: s ? s.replace(/_/g, " ") : "State not reported", tone: "idle" as const, mark: "?" };

/** The state of a whole run: a run ends as "cancelled" only because a person ended it (or stopped its client). */
export const runState = (s: string | null | undefined) => (s === "cancelled" ? { ...FLOW_STATES.cancelled, label: "Stopped by a person" } : flowState(s));

export interface FlowNodeData {
  id: string;
  label: string;
  /** Category: decides the icon and the accent colour (trigger, research, intelligence, generation, media, control, …). */
  kind: string;
  /** One short line under the label (agent, provider, duration …). */
  sub?: string;
  /** Execution state; undefined in the editor. */
  state?: string;
  /** How long the step took, or has been working so far. */
  time?: string;
  /** Address of the first picture this step made, shown instead of the icon. */
  picture?: string;
  /** A real provider made the result. */
  real?: boolean;
  tags?: string[];
  /** Validation problems (editor). */
  issues?: number;
  /** What the problems are, one per line; the first is shown on the step itself (editor). */
  problem?: string;
  /** How many other steps this one does not wait for, and their names (editor). */
  beside?: { count: number; names: string };
  /** A mandatory control: cannot be removed. */
  locked?: boolean;
  /** Nodes with the same group are drawn inside one labelled frame. */
  group?: string;
  position?: { x: number; y: number };
}
export interface FlowEdgeData {
  source: string;
  target: string;
  label?: string;
  /** taken = both ends ran, active = leads into the step running now, idle = not reached. */
  state?: "taken" | "active" | "idle";
}

export const FLOW_NODE_W = 208;
export const FLOW_NODE_H = 76;
const PAD = 22;
const HEAD = 26;

/**
 * What is wrong with an order of steps, or null (Mission 45, fails safe): a step named twice, a connection to a step that
 * is not there or to itself, or steps that wait for each other. Such an order is never drawn as if it were a workflow.
 */
export function orderFault(nodes: readonly { id: string }[], edges: readonly { source: string; target: string }[]): string | null {
  const ids = new Set(nodes.map((n) => n.id));
  if (ids.size !== nodes.length) return "one step is listed twice";
  if (edges.some((e) => !ids.has(e.source) || !ids.has(e.target))) return "a connection leads to a step that is not in the list";
  if (edges.some((e) => e.source === e.target)) return "a step waits for itself";
  const before = new Map([...ids].map((id) => [id, new Set<string>()]));
  for (const e of edges) before.get(e.target)!.add(e.source);
  const done = new Set<string>();
  for (let more = true; more; ) {
    more = false;
    for (const [id, needs] of before) if (!done.has(id) && [...needs].every((x) => done.has(x))) { done.add(id); more = true; }
  }
  return done.size === ids.size ? null : "some steps wait for each other in a circle";
}

/** Left-to-right (or top-to-bottom) automatic layout; positions are the nodes' top-left corners. */
export function autoLayout(nodes: readonly FlowNodeData[], edges: readonly FlowEdgeData[], dir: "LR" | "TB" = "LR"): Record<string, { x: number; y: number }> {
  const g = new Graph({ compound: true });
  g.setGraph({ rankdir: dir, nodesep: 34, ranksep: 62, marginx: 8, marginy: 8 });
  g.setDefaultEdgeLabel(() => ({}));
  const ids = new Set(nodes.map((n) => n.id));
  for (const n of nodes) {
    g.setNode(n.id, { width: FLOW_NODE_W, height: FLOW_NODE_H });
    if (n.group) {
      const gid = `group:${n.group}`;
      if (!g.hasNode(gid)) g.setNode(gid, {});
      g.setParent(n.id, gid);
    }
  }
  for (const e of edges) if (ids.has(e.source) && ids.has(e.target) && e.source !== e.target) g.setEdge(e.source, e.target);
  dagreLayout(g);
  const out: Record<string, { x: number; y: number }> = {};
  for (const n of nodes) {
    const p = g.node(n.id) as { x: number; y: number };
    out[n.id] = { x: Math.round(p.x - FLOW_NODE_W / 2), y: Math.round(p.y - FLOW_NODE_H / 2) };
  }
  return out;
}

/**
 * The automatic layout folded into rows of at most `perRow` steps, so that a long chain stays readable instead of being
 * shrunk to fit. A graph that is short enough keeps the plain layout. A group that ends up on two rows gets a frame on
 * each (see groupBoxes).
 */
export function foldedLayout(nodes: readonly FlowNodeData[], edges: readonly FlowEdgeData[], perRow = 4): Record<string, { x: number; y: number }> {
  const at = autoLayout(nodes, edges);
  const columns = [...new Set(Object.values(at).map((p) => p.x))].sort((a, b) => a - b);
  if (columns.length <= perRow + 1) return at;
  // a row ends when it is as wide as `perRow` plain columns (group frames make some columns wider apart)
  const width = perRow * (FLOW_NODE_W + 62) - 62;
  const rows: number[][] = [];
  for (const x of columns) {
    const row = rows[rows.length - 1];
    if (row && x + FLOW_NODE_W - row[0] <= width + 8) row.push(x);
    else rows.push([x]);
  }
  const out: Record<string, { x: number; y: number }> = {};
  const grouped = nodes.some((n) => n.group);
  let top = 0;
  for (const xs of rows) {
    const row = Object.entries(at).filter(([, p]) => xs.includes(p.x));
    const minY = Math.min(...row.map(([, p]) => p.y));
    for (const [id, p] of row) out[id] = { x: p.x - xs[0], y: top + p.y - minY };
    top += Math.max(...row.map(([, p]) => p.y)) - minY + FLOW_NODE_H + (grouped ? 70 + PAD + HEAD : 70);
  }
  return out;
}

/** The fold that shows the whole graph largest in a canvas of this size. */
export function fittedLayout(nodes: readonly FlowNodeData[], edges: readonly FlowEdgeData[], width: number, height: number): Record<string, { x: number; y: number }> {
  let best: { at: Record<string, { x: number; y: number }>; zoom: number } | null = null;
  for (let perRow = 1; perRow <= 9; perRow++) {
    const at = foldedLayout(nodes, edges, perRow);
    const ps = Object.values(at);
    if (!ps.length) return at;
    const w = Math.max(...ps.map((p) => p.x)) - Math.min(...ps.map((p) => p.x)) + FLOW_NODE_W + 2 * PAD;
    const h = Math.max(...ps.map((p) => p.y)) - Math.min(...ps.map((p) => p.y)) + FLOW_NODE_H + 2 * PAD + HEAD;
    const zoom = Math.min(1.1, width / w, height / h);
    if (!best || zoom > best.zoom + 0.01) best = { at, zoom };
  }
  return best!.at;
}

const ORDER = ["failed", "held", "cancelled", "waiting_approval", "retrying", "running"];
/** One state for several steps, by the same rule as the backend's (workflows/execution_graph.combine). */
export function combineStates(states: readonly string[]): string {
  if (!states.length) return "not_started";
  const worst = ORDER.find((s) => states.includes(s));
  if (worst) return worst;
  const rest = states.filter((s) => s !== "skipped");
  if (!rest.length) return "skipped";
  if (rest.every((s) => s === "completed")) return "completed";
  if (rest.includes("completed")) return rest.some((s) => s === "queued" || s === "waiting_dependency") ? "running" : "completed";
  return rest.includes("queued") ? "queued" : rest[0];
}

export const groupNodeId = (group: string) => `grp:${group}`;
/** Draws every group that is not in `open` as one step, so that a workflow is readable before its agents are opened. */
export function collapseGroups<E extends FlowEdgeData>(nodes: readonly FlowNodeData[], edges: readonly E[], open: ReadonlySet<string>): { nodes: FlowNodeData[]; edges: E[] } {
  const to = new Map<string, string>();
  const out: FlowNodeData[] = [];
  const members = new Map<string, FlowNodeData[]>();
  for (const n of nodes) if (n.group && !open.has(n.group)) members.set(n.group, [...(members.get(n.group) ?? []), n]);
  for (const n of nodes) {
    const m = n.group && members.get(n.group);
    if (!m || m.length < 2) out.push(n);
    else {
      const id = groupNodeId(n.group!);
      to.set(n.id, id);
      if (m[0] !== n) continue;
      const state = m.some((x) => x.state) ? combineStates(m.map((x) => x.state ?? "not_started")) : undefined;
      const done = m.filter((x) => x.state === "completed").length;
      out.push({ id, label: n.group!, kind: n.kind, state, sub: `${m.length} steps${state ? `, ${done} completed` : ""} · open`, tags: m.map((x) => x.label) });
    }
  }
  const seen = new Map<string, E>();
  for (const e of edges) {
    const source = to.get(e.source) ?? e.source;
    const target = to.get(e.target) ?? e.target;
    if (source === target) continue;
    const key = `${source}>${target}`;
    const had = seen.get(key);
    if (!had || (had.state !== "active" && e.state === "active") || (had.state === "idle" && e.state === "taken")) seen.set(key, { ...e, source, target });
  }
  return { nodes: out, edges: [...seen.values()] };
}

export interface FlowGroupBox {
  id: string;
  label: string;
  x: number;
  y: number;
  width: number;
  height: number;
}
export function groupBoxes(nodes: readonly FlowNodeData[], at: Record<string, { x: number; y: number }>): FlowGroupBox[] {
  const by = new Map<string, { x: number; y: number }[]>();
  for (const n of nodes) if (n.group && at[n.id]) by.set(n.group, [...(by.get(n.group) ?? []), at[n.id]]);
  const box = (id: string, label: string, ps: readonly { x: number; y: number }[]): FlowGroupBox => {
    const x = Math.min(...ps.map((p) => p.x)) - PAD;
    const y = Math.min(...ps.map((p) => p.y)) - PAD - HEAD;
    return { id, label, x, y, width: Math.max(...ps.map((p) => p.x)) + FLOW_NODE_W + PAD - x, height: Math.max(...ps.map((p) => p.y)) + FLOW_NODE_H + PAD - y };
  };
  return [...by].flatMap(([label, ps]) => {
    const whole = box(`group:${label}`, label, ps);
    const foreign = nodes.some((n) => n.group !== label && at[n.id] && at[n.id].x + FLOW_NODE_W > whole.x && at[n.id].x < whole.x + whole.width && at[n.id].y + FLOW_NODE_H > whole.y && at[n.id].y < whole.y + whole.height);
    if (!foreign) return [whole];
    // folded over several rows: one frame per row, so that no frame encloses a step of another group
    const parts: { x: number; y: number }[][] = [];
    for (const p of [...ps].sort((a, b) => a.y - b.y)) {
      const last = parts[parts.length - 1];
      if (last && p.y - Math.max(...last.map((q) => q.y)) <= FLOW_NODE_H + 60) last.push(p);
      else parts.push([p]);
    }
    return parts.map((q, i) => box(`group:${label}:${i}`, label, q));
  });
}

/** Ids of the nodes that match a search text (all words, any order) and, if given, one of the states or kinds. */
export function matchNodes(nodes: readonly FlowNodeData[], text: string, only: string = ""): string[] {
  const words = text.toLowerCase().split(/\s+/).filter(Boolean);
  return nodes
    .filter((n) => {
      const hay = `${n.label} ${n.kind} ${n.sub ?? ""} ${n.id} ${(n.tags ?? []).join(" ")} ${n.state ? flowState(n.state).label : ""}`.toLowerCase();
      return words.every((w) => hay.includes(w)) && (!only || n.state === only || n.kind === only);
    })
    .map((n) => n.id);
}
