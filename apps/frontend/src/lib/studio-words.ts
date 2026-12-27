/**
 * The Content Studio in words. Records name programs, numbered agents and states in capitals; a reader gets what happened and who did it.
 */
import { humanize, platformLabel } from "./format";

/** What every draft of this page is. It is never called finished or professional work. */
export const STAND_IN = "Stand-in text. No AI service wrote it: a program put stored sentences together, to try out the way from the order to the approval. It is not a finished piece and says nothing about the quality of one.";

const WHO: Record<string, string> = { system: "The system", central_brain: "The system", content_writer: "The writing step", sandbox_reviewer: "A person" };
export const whoText = (role: string): string => WHO[role] ?? humanizeCode(role.replace(/^[A-Z]{1,2}\d{1,3}\s+(?=\S)/, ""));

const STEP: Record<string, string> = {
  reserve_spend: "Set test units aside", generate_draft: "Write the draft", request_approval: "Ask for approval", await_sandbox_approval: "Wait for the decision",
  editorial_brief: "Plan the piece", adapt_for_channel: "Fit it to the channel", claims_and_compliance: "Check statements and rules", publish: "Publish",
  community_feedback: "Read what people answer", short_script: "Write the script", chapter_script: "Write the script by chapters", storyboard: "Plan the pictures",
  shorts_cut: "Plan the cut", longform_cut: "Plan the cut", captions_qa: "Check the subtitles", cover_variants: "Plan the covers", metadata_candidate: "Write title and description",
  creative_qa: "Check the whole plan", visual_concept: "Plan the look", copy_deck: "Write the texts of the pictures", design_spec: "Lay the pictures out", accessibility_qa: "Check that everybody can read it",
};
export const stepText = (step: string): string => STEP[step] ?? humanize(step);

const STATE: Record<string, string> = {
  APPROVAL_PENDING: "Waits for approval", AWAITING_APPROVAL: "Waits for approval", APPROVED: "Approved", REJECTED: "Rejected", WITHDRAWN: "Withdrawn", PENDING: "Waiting",
  COMPLETED: "Done", DRAFT: "Written", NEEDS_REVIEW: "A person looks at it", BLOCKED_BY_POLICY: "Not done here", NOT_REACHED: "Not done here", SKIPPED: "Left out", HELD: "Stopped",
  DENIED: "Refused", FAILED: "Failed", CANCELLED: "Cancelled", RUNNING: "In progress", HOLD_FOR_HUMAN_APPROVAL: "A person decides", BLOCKED: "Stopped", PASSED: "Nothing found",
};
export const stateText = (state: string): string => STATE[state] ?? humanize(state);

const STOPPED: Record<string, string> = {
  POLICY_HOLD: "a rule stopped it", MISSING_CONTEXT: "too little approved knowledge", SPEND_DENIED: "no test units left", SCOPE_DENIED: "not allowed for this account", POLICY_BLOCKED: "a rule forbids it",
  TIMEOUT: "it took too long", TRANSIENT: "a service did not answer", CANCELLED: "cancelled",
};
export const stoppedText = (failure: string): string => STOPPED[failure] ?? "it did not work";

const n = (x: number, one: string, many: string) => `${x} ${x === 1 ? one : many}`;
const humanizeCode = (s: string) => (/^[a-z]+(_[a-z]+)*$/.test(s) ? humanize(s) : s);

type Claim = { status?: string; claims?: unknown; note?: string };
/** What the check of the statements found, from its record; never the sentence of the program. */
export function claimText(c: Claim): string {
  if (!Array.isArray(c.claims)) return c.status === "PASSED" ? "A practice check. It proves nothing." : "The statements were not checked, because the work stopped before.";
  const said = c.claims.filter((x) => (x as { status?: string }).status !== "NO_MATERIAL_CLAIM").length;
  if (!said) return "The draft states nothing that would need a proof.";
  return `${n(said, "statement", "statements")} in the draft. ${c.status === "BLOCKED" ? "At least one is not allowed, so the work stopped." : "They rest on the brand's own knowledge alone; nobody checked them independently. A person decides."}`;
}

/** How the draft was fitted to its channel; an older record or the short test draft has no rounds. */
export function adaptText(rounds: unknown, platform: string): string | null {
  return Array.isArray(rounds) ? `Fitted to ${platformLabel(platform)}${rounds.length ? ` in ${n(rounds.length, "round", "rounds")}` : "; nothing had to be changed"}.` : null;
}
