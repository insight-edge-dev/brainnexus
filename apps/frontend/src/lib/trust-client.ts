/**
 * Mission 45: claims two people stand behind (/claims) and everything withdrawn with the pieces that wait (/withdrawals).
 * The backend decides who may do what: `options` and `can_release` come with every record and the pages show only those.
 */
import type { ClaimDecisionIn, ClaimIn, ClaimList, ClaimOut, WithdrawalReleaseIn, WithdrawalReleaseOut, WithdrawalRestoreOut, WithdrawalList } from "../contracts/generated";
import { sandboxGet, sandboxPost } from "./sandbox-client";

const seg = encodeURIComponent;
const q = (brand: string, tenant?: string) => `?${new URLSearchParams({ brand_id: brand, ...(tenant ? { tenant_id: tenant } : {}) })}`;

export const trustApi = {
  claims: (brand: string, tenant?: string) => sandboxGet<ClaimList>(`claims${q(brand, tenant)}`),
  submit: (body: ClaimIn, key: string) => sandboxPost<ClaimOut>("claims", body, key),
  decide: (claimId: string, body: ClaimDecisionIn, key: string) => sandboxPost<ClaimOut>(`claims/${seg(claimId)}/decision`, body, key),
  withdrawals: (brand: string, tenant?: string) => sandboxGet<WithdrawalList>(`withdrawals${q(brand, tenant)}`),
  release: (id: string, body: WithdrawalReleaseIn, key: string) => sandboxPost<WithdrawalReleaseOut>(`withdrawals/${seg(id)}/release`, body, key),
  restoreShared: (itemId: string, reason: string, key: string) => sandboxPost<WithdrawalRestoreOut>(`platform/knowledge/shared/${seg(itemId)}/restore`, { reason }, key),
  restoreClient: (tenant: string, itemId: string, reason: string, key: string) =>
    sandboxPost<WithdrawalRestoreOut>(`clients/${seg(tenant)}/client-intelligence/${seg(itemId)}/restore`, { reason }, key),
};

export type ClaimState = ClaimOut["state"];
export type ClaimDecision = ClaimDecisionIn["decision"];

export const CLAIM_STATE: Record<ClaimState, { text: string; tone: "ok" | "warn" | "bad" | "idle" }> = {
  waiting_for_review: { text: "Waiting for a second person", tone: "warn" },
  waiting_for_second_review: { text: "Waiting for the second confirmation", tone: "warn" },
  in_use: { text: "In use", tone: "ok" },
  challenged: { text: "Doubted: not used, pieces wait", tone: "bad" },
  expired: { text: "Past its end date: not used", tone: "idle" },
  rejected: { text: "Rejected", tone: "bad" },
  withdrawn: { text: "Withdrawn", tone: "idle" },
};

export const CLAIM_ACTION: Record<ClaimDecision, { button: string; done: string; tone: "primary" | "success" | "danger"; explain: string }> = {
  supported: { button: "Support", done: "Supported", tone: "success", explain: "From now on the content may use this statement, unless it is a regulated one: that also needs a second confirmation." },
  expert_confirmed: { button: "Confirm", done: "Confirmed", tone: "success", explain: "The second confirmation of a regulated statement. From now on the content may use it." },
  rejected: { button: "Reject", done: "Rejected", tone: "danger", explain: "The statement is never used. The person who entered it can enter a corrected one." },
  challenged: { button: "Doubt it", done: "Doubted", tone: "danger", explain: "The statement is left out at once and every piece made with it waits, until another person upholds it or it is withdrawn." },
  upheld: { button: "Uphold", done: "Upheld", tone: "success", explain: "The doubt is answered: the statement is used again and the pieces that waited go on." },
  withdrawn: { button: "Withdraw", done: "Withdrawn", tone: "danger", explain: "The statement is never used again and every piece made with it waits until somebody releases it." },
};

export const CLAIM_KIND: Record<ClaimIn["kind"], string> = { fact: "A fact", number: "A figure", regulated: "A regulated statement (law, tax, investment rules)" };

export const CHECK_TEXT = {
  sources_opened: "I opened every source",
  words_support_it: "The words of the sources support the statement",
  figures_correct: "The figures are correct",
} as const;
