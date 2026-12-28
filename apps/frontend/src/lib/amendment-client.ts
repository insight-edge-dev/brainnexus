/** Mission 47 (PROPOSED ADR-0080): people accept a change of the specification, part by part (/sandbox/v1/platform/amendments). */
import type { AmendmentDecisionIn, AmendmentEvidenceIn, AmendmentReviewIn, AmendmentState, AmendmentWithdrawalIn } from "../contracts/generated";
import { intentKey, registerErrorText } from "./multiclient-client";
import { sandboxGet, sandboxPost } from "./sandbox-client";

registerErrorText({
  AMENDMENT_NOT_INDEPENDENT: "The independent review needs another person: not the founder, not the integration lead, nobody who built this software.",
  AMENDMENT_OTHER_DOCUMENT: "This is another file than the one the founder decided about.",
  AMENDMENT_OTHER_DECISION: "The decision was replaced or withdrawn. Load the page again.",
  AMENDMENT_NOT_YOUR_REVIEW: "This review belongs to another person.",
  AMENDMENT_PART: "Answer each part with yes or no. Evidence is confirmed for an accepted part only.",
  AMENDMENT_EVIDENCE: "A piece of evidence is still open, so nobody can confirm the list yet.",
  AMENDMENT_EVIDENCE_CHANGED: "The evidence changed since this page was opened. Load it again.",
  AGENT_OR_CI_SESSION: "The program was started by an AI or test session. Nobody can accept anything in it.",
});

const BASE = "platform/amendments";
const send = (path: string, body: unknown) => sandboxPost<AmendmentState>(`${BASE}/${path}`, body, intentKey("amendment"));
export const amendmentApi = {
  get: () => sandboxGet<AmendmentState>(BASE),
  decide: (b: AmendmentDecisionIn) => send("decision", b),
  review: (b: AmendmentReviewIn) => send("review", b),
  evidence: (b: AmendmentEvidenceIn) => send("evidence", b),
  withdraw: (b: AmendmentWithdrawalIn) => send("withdrawal", b),
};
