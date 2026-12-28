/**
 * Mission 44 (beyond RC4): what the backend's validation found, in plain words. The backend decides; an unknown code keeps
 * the backend's own message. Pure.
 */
import { spec } from "./automation-graph";
import type { Catalog, Definition, Issue } from "./multiclient-client";

const PLAIN: Record<string, string> = {
  CYCLE: "The steps form a circle. Remove one connection so that the workflow has an end.",
  TRIGGER_COUNT: "The workflow needs exactly one starting step (a trigger).",
  TRIGGER_HAS_INPUT: "This step starts the workflow, so nothing may lead into it.",
  UNREACHABLE_NODE: "Nothing leads into this step. Connect an earlier step to it.",
  DUPLICATE_NODE: "Two steps have the same name.",
  DUPLICATE_EDGE: "The same connection exists twice.",
  DANGLING_EDGE: "A connection leads to a step that does not exist.",
  UNKNOWN_NODE_TYPE: "This kind of step is not in the approved list.",
  BUDGET_BELOW_CEILING: "The steps together may cost more than the budget of one run. Raise the budget or lower the steps' limits.",
  BUDGET_ABOVE_LIMIT: "The budget of one run is higher than this client's spending limit.",
  BUDGET_LIMITS_INCONSISTENT: "The monthly limit is lower than the budget of one run.",
  FORMAT_NEEDS_NODE: "A presenter video needs the presenter step.",
  PROVIDER_NOT_AUTHORIZED: "This provider is not allowed for this client.",
  SUB_WORKFLOW_REPEATED: "The same automation is started twice.",
  DEFINED_TWICE: "This is set in the step and also in the workflow settings. Keep one of them.",
  TOPIC_ROTATION_INVALID: "Every topic of the rotation needs 3 to 200 characters and may appear only once.",
};

/** Type names of the catalogue inside a message, by the names people see. */
function named(catalog: Catalog, text: string): string {
  return text.replace(/\b[a-z]+(?:_[a-z]+)+\b/g, (w) => spec(catalog, w)?.label ?? w);
}

export function issueText(catalog: Catalog, i: Issue): string {
  const m = typeof i.message === "string" ? i.message : null;
  const type = m?.match(/^(.+) is mandatory and cannot be removed$/)?.[1];
  if (i.code === "MANDATORY_CONTROL_MISSING" && type) return `The step “${spec(catalog, type)?.label ?? type}” is missing. Every workflow must have it.`;
  const by = i.code === "CONTROL_BYPASSED" ? m?.match(/^every path into (\S+) must pass (\S+)$/) : null;
  if (by) return `A path reaches this step without “${spec(catalog, by[2])?.label ?? by[2]}”. Every path must go through it.`;
  if (i.code === "APPROVAL_GATE_MISSING") return "What this step makes never reaches a human approval. Connect it to the approval step.";
  const feed = i.code === "INCOMPATIBLE_CONNECTION" ? m?.match(/^(\S+) cannot feed (\S+)$/) : null;
  if (feed) return `“${spec(catalog, feed[1])?.label ?? feed[1]}” cannot lead into this step. Remove that connection.`;
  return (i.code && PLAIN[i.code]) || (m ? named(catalog, m).replace(/^./, (c) => c.toUpperCase()) : "not reported");
}

/** The part of a NODE_CONFIG_INVALID message about one field ("tone: Input should be ..."), so it is shown at the field. */
export function fieldIssue(issues: readonly Issue[], key: string): string | null {
  for (const i of issues)
    if (i.code === "NODE_CONFIG_INVALID")
      for (const part of (i.message ?? "").split("; ")) if (part.startsWith(`${key}:`) || part.startsWith(`${key}.`)) return part.slice(part.indexOf(":") + 1).trim();
  return null;
}

/**
 * Steps that do not wait for each other: no path leads from one to the other. Only steps the trigger leads to are compared;
 * nothing true can be said about a step that is not connected yet.
 */
export function sideBySide(catalog: Catalog, d: Definition): Map<string, string[]> {
  const next = new Map<string, string[]>();
  for (const e of d.edges) next.set(e.from, [...(next.get(e.from) ?? []), e.to]);
  const after = new Map<string, Set<string>>();
  for (const n of d.nodes) {
    const seen = new Set<string>();
    const todo = [...(next.get(n.id) ?? [])];
    while (todo.length) {
      const x = todo.pop() as string;
      if (seen.has(x)) continue;
      seen.add(x);
      todo.push(...(next.get(x) ?? []));
    }
    after.set(n.id, seen);
  }
  const linked = new Set(d.nodes.filter((n) => spec(catalog, n.type)?.category === "trigger").flatMap((n) => [n.id, ...after.get(n.id)!]));
  const out = new Map<string, string[]>();
  for (const a of d.nodes) if (linked.has(a.id)) out.set(a.id, d.nodes.filter((b) => b.id !== a.id && linked.has(b.id) && !after.get(a.id)!.has(b.id) && !after.get(b.id)!.has(a.id)).map((b) => b.id));
  return out;
}
