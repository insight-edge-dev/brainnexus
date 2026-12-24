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

export interface FlowNodeData {
  id: string;
  label: string;
  /** Category: decides the icon and the accent colour (trigger, research, intelligence, generation, media, control, …). */
  kind: string;
  /** One short line under the label (agent, provider, duration …). */
  sub?: string;
  /** Execution state; undefined in the editor. */
  state?: string;
  tags?: string[];
  /** Validation problems (editor). */
  issues?: number;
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
 * The automatic layout folded into rows of `perRow` steps, so that a long chain stays readable instead of being shrunk to
 * fit. A graph that is short enough, or that has groups (a frame must stay in one piece), keeps the plain layout.
 */
export function foldedLayout(nodes: readonly FlowNodeData[], edges: readonly FlowEdgeData[], perRow = 4): Record<string, { x: number; y: number }> {
  const at = autoLayout(nodes, edges);
  const columns = [...new Set(Object.values(at).map((p) => p.x))].sort((a, b) => a - b);
  if (columns.length <= perRow + 1 || nodes.some((n) => n.group)) return at;
  const out: Record<string, { x: number; y: number }> = {};
  let top = 0;
  for (let c = 0; c < columns.length; c += perRow) {
    const xs = columns.slice(c, c + perRow);
    const row = Object.entries(at).filter(([, p]) => xs.includes(p.x));
    const minY = Math.min(...row.map(([, p]) => p.y));
    for (const [id, p] of row) out[id] = { x: columns[xs.indexOf(p.x)], y: top + p.y - minY };
    top += Math.max(...row.map(([, p]) => p.y)) - minY + FLOW_NODE_H + 70;
  }
  return out;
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
  return [...by].map(([label, ps]) => {
    const x = Math.min(...ps.map((p) => p.x)) - PAD;
    const y = Math.min(...ps.map((p) => p.y)) - PAD - HEAD;
    return { id: `group:${label}`, label, x, y, width: Math.max(...ps.map((p) => p.x)) + FLOW_NODE_W + PAD - x, height: Math.max(...ps.map((p) => p.y)) + FLOW_NODE_H + PAD - y };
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
