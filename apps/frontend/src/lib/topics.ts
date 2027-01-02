/** Mission 48: the topic queue of a brand (workflows/automation/topic_desk). Another person approves each subject; an automation takes the next approved one. */
import type { QueuedTopic, TopicAutomation, TopicDecisionIn, TopicLevelIn, TopicList, TopicOrderIn, TopicSuggestions, TopicsAdded, TopicsDecided, TopicsIn } from "../contracts/generated";
import type { Tone } from "./intelligence-use";
import { sandboxGet, sandboxPost, sandboxPut } from "./sandbox-client";

export interface TopicsOf {
  tenant_id: string | null;
  brand_id: string;
}
export type TopicState = QueuedTopic["state"];
export type TopicTab = "proposed" | "approved" | "scheduled" | "used" | "out";
export const TOPIC_TAB: Record<TopicTab, { text: string; states: TopicState[]; none: string }> = {
  proposed: { text: "Wait for a decision", states: ["proposed"], none: "No subject waits for a decision." },
  approved: { text: "Approved", states: ["approved"], none: "No approved subject is left. The next planned start makes nothing until one is approved." },
  scheduled: { text: "In work", states: ["scheduled"], none: "No run is working on a subject." },
  used: { text: "Used", states: ["used"], none: "No subject was used yet." },
  out: { text: "Refused or taken out", states: ["rejected", "withdrawn", "expired"], none: "Nothing was refused or taken out." },
};
export const TOPIC_STATE: Record<TopicState, { text: string; tone: Tone }> = {
  proposed: { text: "Waits for a second person", tone: "warn" },
  approved: { text: "Approved", tone: "ok" },
  scheduled: { text: "In work", tone: "ok" },
  used: { text: "Used", tone: "idle" },
  rejected: { text: "Refused", tone: "idle" },
  withdrawn: { text: "Taken out", tone: "idle" },
  expired: { text: "Its last day is over", tone: "idle" },
};
export type TopicKind = NonNullable<TopicsIn["pipeline"]>;
export const TOPIC_KIND: Record<TopicKind, string> = { whatsapp: "WhatsApp message", carousel: "Carousel", shorts: "Short video", longform: "Long video", static: "Picture" };
export const TOPIC_PRIORITY: Record<number, string> = { 1: "First", 2: "Normal", 3: "Later" };
const LANGUAGE: Record<string, string> = { en: "English", hi: "Hindi" };
export const topicLanguage = (tag: string): string => LANGUAGE[tag] ?? `language ${tag}`;
export const PAGE = 25;
export const MOST_AT_ONCE = 200;

export const topicsApi = {
  list: (of: TopicsOf, ask: { tab: TopicTab; automation?: string; q?: string; offset?: number }) => {
    const s = new URLSearchParams({ brand_id: of.brand_id, limit: String(PAGE), offset: String(ask.offset ?? 0) });
    if (of.tenant_id) s.set("tenant_id", of.tenant_id);
    if (ask.automation) s.set("automation_id", ask.automation);
    if (ask.q?.trim()) s.set("q", ask.q.trim());
    for (const x of TOPIC_TAB[ask.tab].states) s.append("state", x);
    return sandboxGet<TopicList>(`topics?${s}`);
  },
  add: (body: TopicsIn, key: string) => sandboxPost<TopicsAdded>("topics", body, key),
  decide: (body: TopicDecisionIn, key: string) => sandboxPost<TopicsDecided>("topics/decisions", body, key),
  withdraw: (id: string, body: TopicsOf & { note: string }, key: string) => sandboxPost<QueuedTopic>(`topics/${encodeURIComponent(id)}/withdraw`, body, key),
  putBack: (id: string, body: TopicsOf, key: string) => sandboxPost<QueuedTopic>(`topics/${encodeURIComponent(id)}/put-back`, body, key),
  order: (id: string, body: TopicOrderIn, key: string) => sandboxPost<QueuedTopic>(`topics/${encodeURIComponent(id)}/order`, body, key),
  level: (automation: string, body: TopicLevelIn) => sandboxPut<TopicAutomation>(`topics/automations/${encodeURIComponent(automation)}/level`, body),
  suggest: (automation: string, body: TopicsOf, key: string) => sandboxPost<TopicSuggestions>(`topics/automations/${encodeURIComponent(automation)}/suggestions`, body, key),
};

export interface TopicForm {
  lines: string;
  kind: TopicKind | "";
  language: string;
  reason: string;
  use_by: string;
  only: boolean;
}
export const EMPTY_TOPICS: TopicForm = { lines: "", kind: "", language: "", reason: "", use_by: "", only: false };
export const topicLines = (f: TopicForm): string[] => [...new Set(f.lines.split("\n").map((x) => x.trim().replace(/\s+/g, " ")).filter(Boolean))];

export function topicErrors(f: TopicForm): string[] {
  const l = topicLines(f);
  const out: string[] = [];
  if (l.length === 0) out.push("Write at least one subject.");
  if (l.length > MOST_AT_ONCE) out.push(`Add at most ${MOST_AT_ONCE} subjects at once. The queue itself has no limit.`);
  if (l.some((x) => x.length < 3 || x.length > 200)) out.push("Each subject has 3 to 200 characters.");
  if (f.reason.trim() && f.reason.trim().length < 3) out.push("Why: at least 3 characters, or leave it empty.");
  return out;
}

export function topicsBody(of: TopicsOf, f: TopicForm, automation?: string): TopicsIn {
  return {
    ...of,
    subjects: topicLines(f).map((subject) => ({ subject, ...(f.use_by ? { use_by: f.use_by } : {}) })),
    ...(f.kind ? { pipeline: f.kind } : {}),
    ...(f.language ? { language: f.language } : {}),
    ...(f.reason.trim() ? { reason: f.reason.trim() } : {}),
    ...(f.only && automation ? { automation_id: automation } : {}),
  };
}

/** Who had the idea, in words. */
export const fromWhom = (t: QueuedTopic): string =>
  t.proposed_by.startsWith("system:") ? `suggested by the program from ${t.source_label}${t.asked_by ? `, asked for by ${t.asked_by}` : ""}` : t.source === "list" ? `from the list of the automation, written by ${t.proposed_by}` : `added by ${t.proposed_by}`;

const n = (k: number, one: string, many: string) => `${k} ${k === 1 ? one : many}`;
/** What a request that names several subjects did, with the reason of each one that was left out. */
export const addedText = (r: TopicsAdded): string => (r.added.length ? `${n(r.added.length, "subject was", "subjects were")} added. Another person approves ${r.added.length === 1 ? "it" : "them"} before anything is made.` : "No subject was added.");
export const decidedText = (r: TopicsDecided): string => `${n(r.done.length, "subject was", "subjects were")} ${r.decision === "approved" ? "approved. The next start takes the first one" : "refused"}.`;
export const suggestedText = (r: TopicSuggestions): string => `${r.added.length ? `${n(r.added.length, "new subject waits", "new subjects wait")} for a decision.` : "No new subject was found."}${r.reason ? ` ${r.reason[0].toUpperCase()}${r.reason.slice(1)}` : ""}`;

export function levelErrors(level: string, to: string): string[] {
  if (!level.trim() && !to.trim()) return [];
  const a = Number(level);
  const b = Number(to);
  if (!Number.isInteger(a) || a < 1 || a > 500) return ["Below how many: a whole number from 1 to 500."];
  return Number.isInteger(b) && b >= a && b <= 1000 ? [] : ["Up to how many: a whole number, not less than the first one, at most 1,000."];
}
