/**
 * Mission 45: what the agents know and really used, what people taught, and how an instruction changes.
 * GET agents/knowledge · executions/{id}/contexts · learning/insights · prompts/drafts · prompts/versions/compare, and their POSTs.
 */
import type {
  AgentKnowledge,
  AgentKnowledgeList,
  ContextPassportList,
  InsightDecisionIn,
  InsightProposeIn,
  LearningInsight,
  LearningInsightList,
  LearningProposalOut,
  PassportEntry,
  PromptBrandIn,
  PromptComparison,
  PromptDraft,
  PromptDraftIn,
  PromptDraftList,
  PromptTestIn,
  PromptTrial,
  PromptTrialDecisionIn,
  PromptTrialIn,
  PromptSpecialists,
  PromptTrialList,
  PromptTrialNoteIn,
  PromptTrialPiece,
  PromptVersionTest,
} from "../contracts/generated";
import { sandboxGet, sandboxPost } from "./sandbox-client";

const seg = encodeURIComponent;
const q = (brand: string, tenant?: string | null, more: Record<string, string> = {}) => `?${new URLSearchParams({ brand_id: brand, ...(tenant ? { tenant_id: tenant } : {}), ...more })}`;

export const intelApi = {
  agents: (brand: string, tenant?: string | null) => sandboxGet<AgentKnowledgeList>(`agents/knowledge${q(brand, tenant)}`),
  contexts: (executionId: string, brand: string, tenant?: string | null) => sandboxGet<ContextPassportList>(`executions/${seg(executionId)}/contexts${q(brand, tenant)}`),
  insights: (brand: string, tenant?: string | null) => sandboxGet<LearningInsightList>(`learning/insights${q(brand, tenant)}`),
  propose: (body: InsightProposeIn, key: string) => sandboxPost<LearningProposalOut>("learning/insights/propose", body, key),
  decide: (body: InsightDecisionIn, key: string) => sandboxPost<LearningInsightList>("learning/insights/set-aside", body, key),
  drafts: (brand: string, tenant?: string | null) => sandboxGet<PromptDraftList>(`prompts/drafts${q(brand, tenant)}`),
  saveDraft: (body: PromptDraftIn, key: string) => sandboxPost<PromptDraft>("prompts/drafts", body, key),
  testDraft: (id: string, of: PromptBrandIn, topic: string, key: string) => sandboxPost<PromptDraft>(`prompts/drafts/${seg(id)}/test`, { ...of, topic }, key),
  sendDraft: (id: string, of: PromptBrandIn, key: string) => sandboxPost<PromptDraft>(`prompts/drafts/${seg(id)}/send`, of, key),
  dropDraft: (id: string, of: PromptBrandIn, reason: string, key: string) => sandboxPost<PromptDraft>(`prompts/drafts/${seg(id)}/set-aside`, { ...of, reason }, key),
  specialists: (brand: string, tenant?: string | null) => sandboxGet<PromptSpecialists>(`prompts/specialists${q(brand, tenant)}`),
  askSpecialist: (executionId: string, of: PromptBrandIn, key: string) => sandboxPost<PromptSpecialists>(`prompts/versions/${seg(executionId)}/specialist`, of, key),
  compare: (brand: string, roleId: string, capabilityId: string, tenant?: string | null) => sandboxGet<PromptComparison>(`prompts/versions/compare${q(brand, tenant, { role_id: roleId, capability_id: capabilityId })}`),
  trials: (brand: string, tenant?: string | null) => sandboxGet<PromptTrialList>(`prompts/trials${q(brand, tenant)}`),
  startTrial: (body: PromptTrialIn, key: string) => sandboxPost<PromptTrial>("prompts/trials", body, key),
  trialStep: (id: string, what: "stop" | "resume" | "propose", body: PromptTrialNoteIn, key: string) => sandboxPost<PromptTrial>(`prompts/trials/${seg(id)}/${what}`, body, key),
  trialDecision: (id: string, body: PromptTrialDecisionIn, key: string) => sandboxPost<PromptTrial>(`prompts/trials/${seg(id)}/decision`, body, key),
  testVersion: (executionId: string, body: PromptTestIn, key: string) => sandboxPost<PromptVersionTest>(`prompts/versions/${seg(executionId)}/test`, body, key),
};

export type Tone = "ok" | "warn" | "bad" | "idle";

export const TRIAL_STATE: Record<PromptTrial["state"] | "resumed", { text: string; tone: Tone }> = {
  running: { text: "Running", tone: "ok" },
  held: { text: "Held", tone: "bad" },
  resumed: { text: "Resumed", tone: "ok" },
  stopped: { text: "Stopped", tone: "idle" },
  proposed: { text: "Proposed", tone: "warn" },
  accepted: { text: "Accepted", tone: "ok" },
  declined: { text: "Declined", tone: "idle" },
};
export const PIECE_DECISION: Record<PromptTrialPiece["decision"], string> = {
  open: "no decision yet",
  approved: "approved as written",
  refused: "refused",
  changed: "changed by a person",
  taken_back: "approval taken back",
};

export const USE_TEXT: Record<PassportEntry["use"], string> = {
  named: "The result refers to it",
  given: "Was in the request",
  found: "Found, not used",
};

export const NOW_TONE: Record<PassportEntry["now"], Tone> = { in_use: "ok", withdrawn: "bad", expired: "warn", replaced: "warn", unknown: "idle" };

/** How ready a role is, and never more than what is stored. */
export function readiness(a: AgentKnowledge): { text: string; tone: Tone } {
  if (a.needs.length === 0) return { text: "Needs no client knowledge", tone: "idle" };
  const have = a.needs.filter((n) => n.stored).length;
  if (have === 0) return { text: "Nothing stored yet", tone: "bad" };
  if (have === a.needs.length) return { text: "Everything on its list is stored", tone: "ok" };
  return { text: `${have} of ${a.needs.length} sources stored`, tone: "warn" };
}

export function needText(n: AgentKnowledge["needs"][number]): string {
  if (!n.stored) return `${n.label}: nothing yet`;
  return n.count == null ? n.label : `${n.label}: ${n.count}`;
}

export function insightState(i: LearningInsight): { text: string; tone: Tone } {
  if (i.state === "set_aside") return { text: "Set aside", tone: "idle" };
  if (i.state === "open") return { text: "Could be learned", tone: "warn" };
  const s: Record<string, { text: string; tone: Tone }> = {
    PROPOSED: { text: "Proposal, not checked yet", tone: "warn" },
    EVALUATED: { text: "Waits for a second person", tone: "warn" },
    APPROVED: { text: "Approved, not in use yet", tone: "warn" },
    ACTIVE: { text: "In use for the next pieces", tone: "ok" },
    REJECTED: { text: "Rejected", tone: "bad" },
    HELD: { text: "Held for a correction", tone: "warn" },
    SUPERSEDED: { text: "Replaced by a newer version", tone: "idle" },
    ROLLED_BACK: { text: "Taken back", tone: "idle" },
  };
  return s[i.proposal_status ?? ""] ?? { text: "Proposal", tone: "warn" };
}

export const SAID_IN: Record<LearningInsightList["observations"][number]["kind"], string> = {
  change_request: "Change request",
  rejection: "Rejection",
  approval_note: "Note with an approval",
  correction: "Correction",
  wish: "Wish",
  example: "Example",
};

export const DRAFT_STATE: Record<PromptDraft["state"], { text: string; tone: Tone }> = {
  draft: { text: "Draft, not tested", tone: "idle" },
  tested: { text: "Tested", tone: "ok" },
  sent: { text: "Sent for approval", tone: "warn" },
  set_aside: { text: "Set aside", tone: "idle" },
};

export const SECTION_TEXT = {
  task_guidance: "How to do the task",
  output_format: "What the answer looks like",
  examples: "Approved examples",
  tone: "Tone",
} as const;
export type SectionKey = keyof typeof SECTION_TEXT;

export const linesOf = (s: string): string[] => s.split("\n").map((x) => x.trim()).filter(Boolean);

/** The form's own checks; the server checks again and also refuses lines that go around an approval. */
export function draftErrors(sections: Record<SectionKey, string>, reason: string): string[] {
  const all = (Object.keys(SECTION_TEXT) as SectionKey[]).flatMap((k) => linesOf(sections[k]));
  const out: string[] = [];
  if (all.length === 0) out.push("Write at least one line.");
  if (all.length > 10) out.push("At most 10 lines in all.");
  if (all.some((x) => x.length > 600)) out.push("A line has at most 600 characters.");
  if (reason.trim().length < 5) out.push("Say why the instruction should change (at least 5 characters).");
  return out;
}
