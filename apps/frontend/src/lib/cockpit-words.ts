/**
 * The words of the decision cockpit (Mission 45). The server sends exact technical records; this page is read by people who
 * decide, so codes become words here and the stored ones stay in the folded technical details. An unknown record is
 * described in general words, never hidden and never guessed.
 */
import type { CockpitCard, CockpitMeasure, CockpitStreamItem } from "./cockpit-client";
import { humanize } from "./format";

const MEASURE: Record<string, [string, string]> = {
  executions_by_workflow_status: ["Runs", "could not be read"],
  pending_approvals: ["Open approval requests", "could not be read"],
  approved_items: ["Approved by a person", "could not be read"],
  policy_holds: ["Stopped by a rule", "could not be read"],
  failed_executions: ["Failed runs", "could not be read"],
  held_executions: ["Runs on hold", "could not be read"],
  thin_knowledge_holds: ["On hold: approved knowledge is missing", "could not be read"],
  evidence_gaps: ["Missing among figures entered by hand", "no figures were entered by hand in this period"],
  calendar_entries_by_status: ["Planned in the calendar", "could not be read"],
  platform_reach: ["Reach on the platforms", "this page does not read figures of the platforms yet; what was read is under Analytics"],
  platform_engagement: ["Reactions on the platforms", "this page does not read figures of the platforms yet; what was read is under Analytics"],
};
export const measureLabel = (m: Pick<CockpitMeasure, "measure_id" | "label">): string => MEASURE[m.measure_id]?.[0] ?? m.label;
export const measureMissing = (m: Pick<CockpitMeasure, "measure_id">): string => MEASURE[m.measure_id]?.[1] ?? "nobody measured it";

const STATUS: Record<string, string> = {
  RECEIVED: "Queued", PLANNED: "Queued", RUNNING: "Running", AWAITING_APPROVAL: "Waits for approval", PREPARED: "Done", HELD: "On hold",
  DENIED: "Refused", FAILED: "Failed", CANCELLED: "Stopped by a person",
};
export const statusWord = (s: string | null | undefined): string => (s ? (STATUS[s] ?? humanize(s)) : "not known");

/** `names`: the plain names of the work areas, from the list of workflows; without one it is "a run". */
export const workName = (id: string | number | null | undefined, names: Record<string, string>): string => (id && names[id]) || "Other runs";

export const SEVERITY: Record<CockpitCard["severity"], string> = { BLOCKING: "Stands still", ATTENTION: "Needs a look", INFO: "Planned" };
const KIND: Record<CockpitCard["kind"], string> = {
  APPROVAL_PENDING: "Approval", POLICY_HOLD: "Rule", FAILURE: "Run", THIN_KNOWLEDGE: "Missing knowledge", EVIDENCE_GAP: "Missing figures", CONTENT_PRIORITY: "Planned piece",
};
const REASON: [RegExp, string][] = [
  [/no admissible, unexpired candidate signal/i, "No topic with a valid source was found, so nothing was planned."],
  [/^(HELD|FAILED)$/, "No reason was stored."],
];
const sentence = (s: string) => {
  const t = s.replace(/^(?:HTTP \d{3} )?[A-Z][A-Z0-9_]{3,60}: /, "").trim();
  return t ? t[0].toUpperCase() + t.slice(1) + (/[.!?]$/.test(t) ? "" : ".") : "No reason was stored.";
};
const title = (s: string) => s.replace(/^Historical backfill(?: SYNTHETIC_ONLY)?$/, "Import of earlier figures").replace(/\s*\b(?:SYNTHETIC_ONLY)\b/g, "").trim();

export interface CardWords {
  key: string;
  kind: string;
  title: string;
  detail: string;
  action: string;
}

export function cardWords(c: CockpitCard, names: Record<string, string>): CardWords {
  const said = (t: string, detail: string, action: string): CardWords => ({ key: `${c.kind}|${t}|${detail}`, kind: KIND[c.kind] ?? "Record", title: t, detail, action });
  const why = REASON.find(([r]) => r.test(c.detail))?.[1] ?? sentence(c.detail);
  switch (c.kind) {
    case "APPROVAL_PENDING":
      return said(title(c.title) || "Approval request", c.synthetic ? "Waits for an independent person. Test material." : "Waits for an independent person.", "Decide under Approvals. Who asked cannot approve it.");
    case "POLICY_HOLD":
      return said("Stopped by a rule of the brand", why, "Compare it with the current rules under Policy.");
    case "FAILURE":
    case "THIN_KNOWLEDGE": {
      const failed = /\bFAILED\b/.test(c.title);
      const area = workName(c.record.workflow_id as string | null, names);
      const action = c.kind === "THIN_KNOWLEDGE" ? "Add or approve knowledge of the brand about this topic, then start it again if it is still wanted." : failed ? "Look at the cause; a person decides whether to start it again." : "Remove the cause, then start it again if it is still wanted.";
      return said(`${area === "Other runs" ? "A run" : area}: ${failed ? "failed" : "on hold"}`, why, action);
    }
    case "EVIDENCE_GAP":
      return said(c.title.replace(/uncovered metric\(s\) on/, "missing figures for"), sentence(c.detail.replace(/\b[A-Z_]{4,}\b/g, (x) => humanize(x).toLowerCase())), "Enter the missing figures under Evidence.");
    case "CONTENT_PRIORITY":
      return said(c.title, /last error/.test(c.detail) ? "The last try to make it failed." : "In the calendar, not started.", "Start the draft from the calendar. Nothing starts by itself.");
    default:
      return said(title(c.title), why, "Look at the record.");
  }
}

/** The same thing said ten times is one line with a number; it keeps the newest record. */
export function groupCards(cards: readonly CockpitCard[], names: Record<string, string>): { words: CardWords; card: CockpitCard; count: number }[] {
  const by = new Map<string, { words: CardWords; card: CockpitCard; count: number }>();
  for (const card of cards) {
    const words = cardWords(card, names), g = by.get(words.key);
    if (!g) by.set(words.key, { words, card, count: 1 });
    else {
      g.count++;
      if ((card.record_at ?? "") > (g.card.record_at ?? "")) g.card = card;
    }
  }
  return [...by.values()];
}

const EVENT: Record<string, string> = {
  step: "An agent finished a step", step_started: "An agent began a step", step_leased: "An agent began a step", handoff: "Handed to the next agent", policy: "Rules checked", memory: "Knowledge stored or read",
  routing: "Steps given to agents", retry: "Tried again",
};
export const eventWord = (i: Pick<CockpitStreamItem, "kind" | "to_status">): string => (i.to_status ? `Now: ${statusWord(i.to_status).toLowerCase()}` : (EVENT[i.kind] ?? humanize(i.kind)));

/** Records of one run that say the same directly after each other are one line. */
export function groupStream(items: readonly CockpitStreamItem[]): { item: CockpitStreamItem; count: number }[] {
  const out: { item: CockpitStreamItem; count: number }[] = [];
  for (const item of items) {
    const last = out[out.length - 1];
    if (last && last.item.execution_id === item.execution_id && eventWord(last.item) === eventWord(item)) last.count++;
    else out.push({ item, count: 1 });
  }
  return out;
}

const SOURCE: [RegExp, string][] = [
  [/W04 results/, "Figures entered by hand"], [/brain_execution_events/, "Steps of the runs"], [/brain_executions/, "Runs"], [/approvals/, "Approval requests"],
  [/audit_log/, "Audit record"], [/calendar/, "Calendar"], [/policy/, "Decisions by a rule"],
];
export const sourceWord = (s: string): string => SOURCE.find(([r]) => r.test(s))?.[1] ?? "Another source";
export const STREAM: Record<string, string> = { VERIFIED: "Up to date", STALE: "Old", EMPTY: "Nothing recorded", DISCONNECTED: "Could not be read", NOT_PERMITTED: "Not open to you" };
