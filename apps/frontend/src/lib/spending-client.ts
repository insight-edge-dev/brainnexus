/**
 * Mission 45 (PROPOSED ADR-0076): a client's money for real AI content. The backend decides everything: who may allow money,
 * what is left, what a piece costs at most and whether it may start. Nothing here orders anything from a provider.
 */
import type { ActivationApprove, ActivationConfirm, ActivationEnd, ApprovalEnd, BudgetAllow, ClientSpendingOut, GenerationActivationOut, PaidOffer, PaidPiece, PaidStartBody, ProductionRunOut, SpendingApproval, SpendingMissing, StandingAllow } from "../contracts/generated";
import { intentKey, qs } from "./multiclient-client";
import { formatUtc } from "./format";
import { sandboxGet, sandboxPost } from "./sandbox-client";

const BASE = "client-spending";

export const spendingApi = {
  get: (tenant: string | null) => sandboxGet<ClientSpendingOut>(`${BASE}${qs({ tenant_id: tenant })}`),
  budget: (body: BudgetAllow) => sandboxPost<SpendingApproval>(`${BASE}/budgets`, body, intentKey("client-budget")),
  standing: (body: StandingAllow) => sandboxPost<SpendingApproval>(`${BASE}/standing`, body, intentKey("client-standing")),
  end: (seq: number, body: ApprovalEnd) => sandboxPost<SpendingApproval>(`${BASE}/${seq}/end`, body, intentKey("client-spending-end")),
  offer: (piece: PaidPiece) => sandboxPost<PaidOffer>(`${BASE}/offer`, piece, intentKey("paid-offer")),
  /** `key`: one key for one confirmed piece; the same key again returns the same run and sets no money aside twice. */
  start: (body: PaidStartBody, key: string) => sandboxPost<ProductionRunOut>(`${BASE}/runs`, body, key),
};

/** Two people open real content on a server (PROPOSED ADR-0078). */
const SERVER = "generation-activation";
export const REVIEWER_ROLES: readonly string[] = ["financial_reviewer", "release_reviewer"];
export const activationApi = {
  get: () => sandboxGet<GenerationActivationOut>(SERVER),
  approve: (body: ActivationApprove) => sandboxPost<GenerationActivationOut>(`${SERVER}/approve`, body, intentKey("activation-approve")),
  confirm: (body: ActivationConfirm) => sandboxPost<GenerationActivationOut>(`${SERVER}/confirm`, body, intentKey("activation-confirm")),
  end: (body: ActivationEnd) => sandboxPost<GenerationActivationOut>(`${SERVER}/end`, body, intentKey("activation-end")),
};

/** The day alone: "26 Mar 2027". */
export const dayOf = (ts: string): string => formatUtc(ts).split(",")[0];
/** An approval ends on a day, or it counts until somebody ends it or its amount is used up. */
export const untilText = (ts: string | null | undefined): string => (ts ? `until ${dayOf(ts)}` : "with no end date");
/** What was typed in "Ends after (days)": nothing is no end; `undefined` is not a number of days. */
export const daysOf = (v: string): number | null | undefined => (v.trim() === "" ? null : /^[1-9]\d{0,3}$/.test(v.trim()) && Number(v) <= 3660 ? Number(v) : undefined);

/** The exact amount: two places after the point as money is written, more only when there is more. */
export function usdOf(micro: number | null | undefined): string {
  if (micro === null || micro === undefined) return "not known";
  return `USD ${(micro / 1_000_000).toFixed(6).replace(/(\.\d\d\d*?)0+$/, "$1")}`;
}

/** What a person typed as US dollars, or null when it is no amount above zero. */
export function microOf(usd: string): number | null {
  const t = usd.trim();
  if (!/^\d{1,4}([.,]\d{1,4})?$/.test(t)) return null;
  const m = Math.round(Number(t.replace(",", ".")) * 1_000_000);
  return m > 0 ? m : null;
}

export const PERIOD: Record<string, string> = { day: "a day", week: "a week", month: "a month", total: "in total" };

export const STATE: Record<SpendingApproval["state"], { label: string; tone: "ok" | "warn" | "neutral" }> = {
  in_force: { label: "In force", tone: "ok" },
  used_up: { label: "Used up", tone: "warn" },
  expired: { label: "Expired", tone: "neutral" },
  prices_changed: { label: "Prices changed, approve again", tone: "warn" },
  ended: { label: "Ended", tone: "neutral" },
};

/** One line for each thing that is missing, with the person who can give it. */
export const missingText = (m: SpendingMissing): string => `${m.detail.charAt(0).toUpperCase()}${m.detail.slice(1)}.`;

/** Whether new pieces of this client can be real, and what decides that. */
export function modeOf(s: ClientSpendingOut): { real: boolean; label: string; text: string } {
  if (!s.open) return { real: false, label: "Simulated content", text: `New pieces are simulated and cost nothing. ${s.closed_because ? missingText(s.closed_because) : "Real content is switched off."}` };
  // somebody who approves no spending reads that it is in force, and no amount
  const budget = s.in_force?.budget ?? s.budgets.some((b) => b.state === "in_force");
  const standing = s.in_force?.standing ?? s.standing.filter((b) => b.state === "in_force").length;
  if (!budget) return { real: false, label: "Simulated content", text: "New pieces are simulated and cost nothing. Real content is switched on here, but no approved budget of this client is in force." };
  return {
    real: true, label: "Real content is possible",
    text: [
      "A person starts a real piece by confirming its highest cost; every other piece is simulated.",
      standing ? `${standing} automation${standing === 1 ? " makes" : "s make"} real pieces within an approved amount.` : "",
    ].filter(Boolean).join(" "),
  };
}

/** What an approval has used: billed, ordered, unclear and set aside are never added up without a word. */
export function usedText(a: Pick<SpendingApproval, "spent_microcredits" | "reserved_microcredits" | "unclear_microcredits" | "held_microcredits">): string {
  const parts = [`${usdOf(a.spent_microcredits)} spent`];
  if (a.reserved_microcredits) parts.push(`${usdOf(a.reserved_microcredits)} ordered, not billed yet`);
  if (a.held_microcredits) parts.push(`${usdOf(a.held_microcredits)} set aside for pieces being made`);
  if (a.unclear_microcredits) parts.push(`${usdOf(a.unclear_microcredits)} unclear, may have been charged`);
  return parts.join(", ");
}

/** Texts for the refusals a person can meet on these pages. */
export const SPENDING_ERROR_TEXT: Record<string, string> = {
  CLIENT_SPENDING_OFF: "Real AI content for clients is switched off on this installation.",
  CLIENT_SPENDING_NOT_HERE: "Real AI content for clients is not allowed on this installation.",
  ACTIVATION_NOT_A_SERVER: "This is for a server. On this computer the development rules apply.",
  ACTIVATION_MISSING: "Nobody has opened real AI content on this server yet.",
  ACTIVATION_NOT_CONFIRMED: "The approval of the Super Admin still waits for the reviewer.",
  ACTIVATION_ENDED: "Real AI content was ended on this server.",
  ACTIVATION_EXPIRED: "The end date of the approval for this server has passed. The Super Admin approves again.",
  ACTIVATION_PRICES_CHANGED: "The price list has changed. Load the page again and look at the new prices.",
  ACTIVATION_SAFEGUARDS_CHANGED: "The rules about money in the program have changed. The Super Admin and the reviewer decide again.",
  ACTIVATION_RELEASE_NOT_PASSED: "No release has passed both checks on this server yet.",
  ACTIVATION_SAME_PERSON: "The person who approved cannot confirm it. Another person has to do it, with another account and another name.",
  ACTIVATION_NOT_OPEN: "This approval was ended, replaced or already confirmed. Load the page again.",
  ACTIVATION_NOT_POSSIBLE: "These values are not possible.",
  ACTIVATION_LIMIT_INVALID: "These amounts are not possible.",
  ACTIVATION_CHECKS_REQUIRED: "Every point has to be checked.",
  ACTIVATION_REVIEWER_REQUIRED: "The confirmation comes from the reviewer.",
  AGENT_OR_CI_SESSION: "The program was started by an AI or test session, which may never spend money.",
  CLIENT_APPROVER_REQUIRED: "Only the Super Admin or a billing approver of the whole client can do this.",
  START_CODE_REQUIRED: "Type the code from your own terminal.",
  START_CODE_INVALID: "This code does not work. Make a new one in your own terminal.",
  CLIENT_RUN_NOT_POSSIBLE: "This piece cannot be made for real now.",
  CLIENT_FIGURE_CHANGED: "The highest cost has changed. Look at it and confirm again.",
  CLIENT_APPROVAL_REPLACED: "Somebody changed this approval. Load the page again.",
  CLIENT_LIMIT_INVALID: "These amounts are not possible.",
};
