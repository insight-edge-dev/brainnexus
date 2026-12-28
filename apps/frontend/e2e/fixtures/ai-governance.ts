/** Mission 47 (PROPOSED ADR-0080): answers about the AI agents. Invented people, clients and digests. */
import type { AiResponsibilityList, AiReviewOfPiece, AiReviewSetting, AiReviewVerdict, ContentRule, ContentRules, ReleaseLooksList, ReleaseReviewMoney, StandingRoleList } from "../../src/contracts/generated";

const T = "2026-12-28T10:00:00.000Z";
const agent = (key: string, title: string, over: Partial<AiResponsibilityList["items"][number]> = {}): AiResponsibilityList["items"][number] => ({
  key, title, role_id: "A52", capability_id: "O52", agent: "Evaluation Agent", does: `${title}, in the test.`, may: "Reads. Can hold.", given: "The final piece", gives: "pass, hold or block", knows: "Approved knowledge", passes_on: "Anything but a clear yes",
  instructions: ["ai_content_review 1"], done: 0, held: 0, simulated: 0, last_at: null, checks: [], checks_known: false, checks_failed: [], state: "no_record", ...over,
});
export const TEAM: AiResponsibilityList = {
  days: 30, disagreements: 1, never_decided_by_ai: ["a regulated piece", "a budget"], counts_as_check: false, releases_count: false, checks: ["Backups"],
  items: [agent("reviewer", "Independent AI Reviewer", { done: 4, held: 1, simulated: 2, last_at: T, state: "works" }), agent("incidents", "Incident Detection", { instructions: [], checks: ["Backups"], checks_known: true, checks_failed: ["Backups"], state: "problem" }), agent("learning", "Learning and Optimization")],
};
export const setting = (over: Partial<AiReviewSetting> = {}): AiReviewSetting => ({
  brand_id: "fx-brand-a", mode: "OFF", ended: false, last: null, may_change: true, statements: { off: "The agents stop.", review: "The agents check, I decide.", routine: "Routine pieces of this brand may go on after a clean check." }, ...over,
});
const verdict = (kind: AiReviewVerdict["kind"], title: string, over: Partial<AiReviewVerdict> = {}): AiReviewVerdict => ({
  kind, title, role_id: "A52", result: "PASS", simulated: false, at: T, until: T, reasons: ["Everything that has to be checked was checked and is in order."], found: [], checks: [], model: null, same_model_as_maker: null, ...over,
});
export const piece = (run: string, over: Partial<AiReviewOfPiece> = {}): AiReviewOfPiece => ({
  run_id: run, mode: "REVIEW", checked: true, simulated: false, goes_on: "person", why: ["The first piece on a new place waits for a person."], makers: [{ role_id: "A20" }], earlier: 0, publishing: "This is not an approval for publishing.",
  listening: { needed: false, may: false, statement: "I listened to it from start to end.", asset_sha256: "a".repeat(64), heard: false, person_name: null, at: null },
  checks: [verdict("REVIEW", "Review"), verdict("VERIFY", "Second check"), verdict("COMPLIANCE", "Rules", { result: "HOLD", reasons: ["A qualified person decides about this piece."], found: [{ excerpt: "12% profit", rule: "regulated claim", what: "a figure about a result", action: "PERSON" }] })], ...over,
});
export const NOT_CHECKED = (run: string): AiReviewOfPiece => piece(run, { mode: "OFF", checked: false, why: [], makers: [], checks: [] });
export const rule = (over: Partial<ContentRule> = {}): ContentRule => ({
  policy_id: "00000000-0000-4000-8000-0000000000a1", for_tenant: "fx-client-1", for_brand: null, category: "general", language: "hi", version: 1, title: "Rules for the first client", allowed: [], forbidden: ["चमत्कारी"], notice_required: false, action: "HOLD",
  policy_sha256: "b".repeat(64), created_at: T, written_by: "fx-other", state: "draft", valid_until: null, person_name: null, person_role: null, qualification_stated: null, qualification_stated_by: null, reason: null, decided_at: null, may_decide: true, may_end: false, ...over,
});
export const rules = (...items: ContentRule[]): ContentRules => ({ items, you: "platform_admin", may_write: true, always_refused: ["a promised result"] });
const look = (role: "reviewer" | "verifier" | "security", title: string, over: Partial<ReleaseLooksList["items"][number]["reviews"][number]> = {}): ReleaseLooksList["items"][number]["reviews"][number] => ({
  role, title, role_id: "A52", result: "pass", simulated: false, at: T, until: T, evidence: ["apps/one.py"], findings: "Every question was answered with yes.", uncertainty: "It did not start the program.", checks: [], found: [], ...over,
});
export const LOOKS: ReleaseLooksList = { items: [{ change_id: "00000000-0000-4000-8000-0000000000c1", commit: "c".repeat(40), at: T, files: 3, kinds: ["routine"], reviews: [
  look("reviewer", "Review"), look("verifier", "Second check", { result: "hold", findings: "Fewer checks than before." }), look("security", "Security", { result: "no_answer", at: null, until: null, evidence: [], findings: "The agent could not look." })] }] };
export const duties = (over: Partial<StandingRoleList["duties"][number]> = {}): StandingRoleList => ({ in_force: false, people: ["fx-admin", "fx-tester"], duties: [
  { duty: "builder", title: "Builds the release", state: "open", account: null, person_name: null, since: null, looked_at: null, why: [], ...over }] });
export const lookMoney = (over: Partial<ReleaseReviewMoney> = {}): ReleaseReviewMoney => ({ state: "missing", ready: false, closed_because: null, month_microcredits: null, release_microcredits: null,
  used_microcredits: 0, most_microcredits: 3_000_000, person_name: null, since: null, code_needed: false, command: null, ...over });
export const governanceGets = (): Record<string, unknown> => ({ "platform/ai-responsibilities": TEAM, "platform/ai-reviews/releases": LOOKS, "platform/content-rules": rules(), "platform/standing-roles": duties(), "platform/ai-reviews/money": lookMoney() });
