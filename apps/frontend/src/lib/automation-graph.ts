/**
 * Pure editing rules for the constrained workflow editor (Mission 37; PROPOSED beyond RC4; sandbox, pre-T00).
 *
 * These mirror workflows/automation/definition.py so the editor can refuse an edit immediately and explain why. They
 * are a convenience, never the authority: every draft is re-validated by POST /automations/validate and again by the
 * backend on save, approval, activation and run (mandatory controls, provider authorization, budgets, cycles).
 */
import type { Catalog, DefEdge, Definition, DefNode, Issue, JsonSchema, NodeCatalogEntry } from "./multiclient-client";

const NODE_ID = /^[a-z][a-z0-9_]{0,39}$/;

export function spec(catalog: Catalog, type: string): NodeCatalogEntry | undefined {
  return catalog.nodes.find((n) => n.type === type);
}

export function isMandatory(catalog: Catalog, type: string): boolean {
  return catalog.mandatory_controls.includes(type) || !!spec(catalog, type)?.mandatory;
}

/** Category order for the palette (unknown categories go last, in catalogue order). */
export const CATEGORY_ORDER = ["trigger", "research", "intelligence", "generation", "media", "control", "delivery", "analytics"];

export function groupByCategory(catalog: Catalog): [string, NodeCatalogEntry[]][] {
  const m = new Map<string, NodeCatalogEntry[]>();
  for (const n of catalog.nodes) m.set(n.category, [...(m.get(n.category) ?? []), n]);
  return [...m.entries()].sort((a, b) => rank(a[0]) - rank(b[0]));
  function rank(c: string) {
    const i = CATEGORY_ORDER.indexOf(c);
    return i < 0 ? 99 : i;
  }
}

/** Why `from -> to` cannot be connected, or null when the catalogue allows it. */
/** The name of a step as the drawing shows it; numbered only where the workflow has several of a kind. */
export function stepName(catalog: Catalog, d: Definition, id: string): string {
  const n = d.nodes.find((x) => x.id === id);
  if (!n) return "a step that is not there";
  const label = spec(catalog, n.type)?.label ?? n.type;
  const same = d.nodes.filter((x) => x.type === n.type);
  return same.length > 1 ? `${label} (${same.indexOf(n) + 1})` : label;
}

export function connectError(catalog: Catalog, d: Definition, from: string, to: string): string | null {
  if (from === to) return "A node cannot connect to itself.";
  const a = d.nodes.find((n) => n.id === from);
  const b = d.nodes.find((n) => n.id === to);
  if (!a || !b) return "Unknown node.";
  const sb = spec(catalog, b.type);
  if (!sb) return `${b.type} is not in the approved catalogue.`;
  if (sb.category === "trigger") return "A trigger cannot have inputs.";
  if (!sb.accepts.includes(a.type)) {
    const la = spec(catalog, a.type)?.label ?? a.type;
    const allowed = sb.accepts.map((t) => spec(catalog, t)?.label ?? t).join(", ") || "nothing";
    return `${la} cannot feed ${sb.label}. ${sb.label} accepts: ${allowed}.`;
  }
  if (d.edges.some((e) => e.from === from && e.to === to)) return "These nodes are already connected.";
  if (reaches(d.edges, to, from)) return "That connection would create a cycle; workflows must be acyclic.";
  return null;
}

function reaches(edges: DefEdge[], start: string, goal: string): boolean {
  const seen = new Set<string>();
  const stack = [start];
  while (stack.length) {
    const x = stack.pop() as string;
    if (x === goal) return true;
    if (seen.has(x)) continue;
    seen.add(x);
    for (const e of edges) if (e.from === x) stack.push(e.to);
  }
  return false;
}

export function connect(d: Definition, from: string, to: string): Definition {
  return { ...d, edges: [...d.edges, { from, to }] };
}

export function disconnect(d: Definition, from: string, to: string): Definition {
  return { ...d, edges: d.edges.filter((e) => !(e.from === from && e.to === to)) };
}

/** Removing a mandatory control is refused here and by the backend (MANDATORY_CONTROL_MISSING). */
export function removeError(catalog: Catalog, d: Definition, id: string): string | null {
  const n = d.nodes.find((x) => x.id === id);
  if (!n) return "Unknown node.";
  if (isMandatory(catalog, n.type)) {
    const remaining = d.nodes.filter((x) => x.type === n.type && x.id !== id).length;
    if (remaining === 0) return `${spec(catalog, n.type)?.label ?? n.type} is a mandatory control and cannot be removed.`;
  }
  return null;
}

export function removeNode(d: Definition, id: string): Definition {
  return { ...d, nodes: d.nodes.filter((n) => n.id !== id), edges: d.edges.filter((e) => e.from !== id && e.to !== id) };
}

export function newNodeId(d: Definition, type: string): string {
  const base = type.replace(/[^a-z0-9_]/g, "_").replace(/^[^a-z]+/, "n").slice(0, 34) || "node";
  for (let i = 1; i < 1000; i++) {
    const id = `${base}_${i}`;
    if (!d.nodes.some((n) => n.id === id) && NODE_ID.test(id)) return id;
  }
  return `${base}_${Date.now() % 100000}`;
}

export function addNode(catalog: Catalog, d: Definition, type: string, at?: { x: number; y: number }): { d: Definition; id: string } | { error: string } {
  const s = spec(catalog, type);
  if (!s) return { error: `${type} is not in the approved catalogue.` };
  if (s.category === "trigger" && d.nodes.some((n) => spec(catalog, n.type)?.category === "trigger")) return { error: "Exactly one trigger is allowed; remove the current trigger first." };
  if (s.max_count && d.nodes.filter((n) => n.type === type).length >= s.max_count) return { error: `At most ${s.max_count} ${s.label} node(s).` };
  if (d.nodes.length >= 60) return { error: "A workflow has at most 60 nodes." };
  const id = newNodeId(d, type);
  const maxX = d.nodes.reduce((m, n) => Math.max(m, n.position?.x ?? 0), 0);
  const node: DefNode = { id, type, config: {}, position: at ?? { x: maxX + 270, y: 280 } };
  return { d: { ...d, nodes: [...d.nodes, node] }, id };
}

export function moveNode(d: Definition, id: string, x: number, y: number): Definition {
  return { ...d, nodes: d.nodes.map((n) => (n.id === id ? { ...n, position: { x: Math.max(0, Math.round(x)), y: Math.max(0, Math.round(y)) } } : n)) };
}

export function setConfig(d: Definition, id: string, config: Record<string, unknown>): Definition {
  return { ...d, nodes: d.nodes.map((n) => (n.id === id ? { ...n, config } : n)) };
}

/** The canvas frame a node belongs to (drawing only; never affects execution). */
export function setGroup(d: Definition, id: string, group: string | null): Definition {
  return { ...d, nodes: d.nodes.map((n) => (n.id === id ? { ...n, group } : n)) };
}

/** Positions for nodes saved without one (layout only; never affects execution). */
export function layout(d: Definition): Definition {
  let i = 0;
  return { ...d, nodes: d.nodes.map((n) => (n.position ? n : { ...n, position: { x: 40 + 270 * i++, y: 120 } })) };
}

export function issuesByNode(issues: Issue[] | null | undefined): Map<string | null, Issue[]> {
  const m = new Map<string | null, Issue[]>();
  for (const i of issues ?? []) {
    const k = typeof i.node === "string" ? i.node : null;
    m.set(k, [...(m.get(k) ?? []), i]);
  }
  return m;
}

// ---- strict config fields from the node's JSON Schema --------------------------------------------------------
export type FieldKind = "enum" | "integer" | "number" | "string" | "string-list" | "boolean";
export interface ConfigField {
  key: string;
  label: string;
  kind: FieldKind;
  nullable: boolean;
  options: string[];
  min?: number;
  max?: number;
  maxLength?: number;
  maxItems?: number;
  default?: unknown;
  description?: string;
}

/** Only fields the schema declares; additionalProperties is false on every node config (extra=forbid). */
export function configFields(schema: JsonSchema | null | undefined): ConfigField[] {
  const out: ConfigField[] = [];
  for (const [key, raw] of Object.entries(schema?.properties ?? {})) {
    let s = raw;
    let nullable = false;
    if (raw.anyOf) {
      const nonNull = raw.anyOf.filter((x) => x.type !== "null");
      nullable = nonNull.length < raw.anyOf.length;
      s = { ...(nonNull[0] ?? {}), title: raw.title, default: raw.default, description: raw.description };
    }
    const base = { key, label: raw.title ?? key.replace(/_/g, " "), nullable, default: raw.default, description: raw.description, options: [] as string[] };
    if (s.enum || s.const !== undefined) out.push({ ...base, kind: "enum", options: (s.enum ?? [s.const]).map(String) });
    else if (s.type === "integer") out.push({ ...base, kind: "integer", min: s.minimum, max: s.maximum });
    else if (s.type === "number") out.push({ ...base, kind: "number", min: s.minimum, max: s.maximum });
    else if (s.type === "boolean") out.push({ ...base, kind: "boolean" });
    else if (s.type === "array" && (s.items?.type === "string" || !s.items)) out.push({ ...base, kind: "string-list", maxItems: s.maxItems, maxLength: s.items?.maxLength });
    else out.push({ ...base, kind: "string", maxLength: s.maxLength });
  }
  return out;
}

/** Client-side check of one config value; the backend's NODE_CONFIG_INVALID is authoritative. */
export function fieldError(f: ConfigField, v: unknown): string | null {
  if (v === undefined || v === null || v === "") return null;
  if (f.kind === "integer" || f.kind === "number") {
    if (typeof v !== "number" || !Number.isFinite(v) || (f.kind === "integer" && !Number.isInteger(v))) return `${f.label}: ${f.kind === "integer" ? "a whole number" : "a number"}`;
    if (f.min !== undefined && v < f.min) return `${f.label}: at least ${f.min}`;
    if (f.max !== undefined && v > f.max) return `${f.label}: at most ${f.max}`;
  }
  if (f.kind === "enum" && !f.options.includes(String(v))) return `${f.label}: one of ${f.options.join(", ")}`;
  if (f.kind === "string" && typeof v === "string" && f.maxLength !== undefined && v.length > f.maxLength) return `${f.label}: at most ${f.maxLength} characters`;
  if (f.kind === "string-list" && Array.isArray(v) && f.maxItems !== undefined && v.length > f.maxItems) return `${f.label}: at most ${f.maxItems} entries`;
  return null;
}

/** Strips keys the schema does not declare (strict fields only) and empty optional values. */
export function cleanConfig(fields: ConfigField[], config: Record<string, unknown>): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const f of fields) {
    const v = config[f.key];
    if (v === undefined || v === "" || (Array.isArray(v) && v.length === 0 && f.default === undefined)) continue;
    out[f.key] = v;
  }
  return out;
}
