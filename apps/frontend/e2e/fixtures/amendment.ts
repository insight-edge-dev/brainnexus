/** Mission 47 (PROPOSED ADR-0080): answers of GET platform/amendments. Invented people and digests; nothing is accepted anywhere by this. */
import type { AmendmentDecision, AmendmentPart, AmendmentState } from "../../src/contracts/generated";

const T = "2026-12-28T10:00:00.000Z";
export const part = (n: number, over: Partial<AmendmentPart> = {}): AmendmentPart => ({
  part: n, title: `Part ${n} of the test`, in_force: false, since: null, answer: null, missing: ["the decision of the founder"],
  evidence_seen: "e".repeat(64), evidence_confirmed_by: null, evidence_confirmed_at: null,
  evidence: [
    { item: "FIRST_THING", title: "The first thing was tested", source: "release", reference: "Release 1: run 1", digest: "a".repeat(64), at: T, why: null, by_person: false },
    { item: "OUTSIDE_THING", title: "The letter of the adviser", source: null, reference: null, digest: null, at: null, why: "it is not recorded yet", by_person: true },
  ], ...over,
});
export const decision = (sha: string, over: Partial<AmendmentDecision> = {}): AmendmentDecision => ({
  seq: 7, document_sha256: sha, decision_sha256: "d".repeat(64), person_name: "Fay Founder", created_at: T, l00_actor: "fx-lead", l06_actor: "fx-independent", withdrawn: false,
  reviews: [{ role: "L00", person_name: null, result: null, remarks: null, at: null }, { role: "L06", person_name: null, result: null, remarks: null, at: null }], ...over,
});
export const amendment = (over: Partial<AmendmentState> = {}): AmendmentState => ({
  parts: [1, 2, 3, 4, 5, 6].map((n) => part(n)), decision: null, history: [], people: ["fx-lead", "fx-independent"], may_decide: false, may_review: [], may_confirm_evidence: false, may_withdraw: false,
  statements: { DECISION: "I am the founder.", L00: "I am the integration lead.", L06: "I took no part in the work.", EVIDENCE: "I looked at this list.", WITHDRAWN: "I withdraw this." }, ...over,
});
