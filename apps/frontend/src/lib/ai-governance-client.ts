/** Mission 47 (PROPOSED ADR-0080): the AI agents that watch, review and check, and the people and rules above them. */
import type {
  AiPieceListenedIn,
  AiResponsibilityList,
  AiReviewModeIn,
  AiReviewOfPiece,
  AiReviewSetting,
  ContentRuleDecisionIn,
  ContentRuleIn,
  ContentRules,
  ReleaseLooksList,
  ReleaseReadinessOut,
  ReleaseReviewMoney,
  ReleaseReviewMoneyEnd,
  ReleaseReviewMoneyIn,
  StandingRoleIn,
  StandingRoleList,
} from "../contracts/generated";
import { intentKey, registerErrorText, seg } from "./multiclient-client";
import { sandboxGet, sandboxPost } from "./sandbox-client";

registerErrorText({
  FULL_NAME_REQUIRED: "Give the first and last name.",
  CONFIRMATION_REQUIRED: "Read the sentence and confirm it.",
  POLICY_SAME_PERSON: "You wrote these rules yourself. Rules for financial content need another person.",
  POLICY_OTHER_TEXT: "These are not the rules you read. Load the page again.",
  POLICY_NOT_OPEN: "Somebody decided about these rules already. Load the page again.",
  ALWAYS_REFUSED: "An allowed phrase says something the program always refuses. No rule can allow it.",
  NOTICE_REQUIRED: "Financial content always needs its required sentence.",
  SECRET_REFUSED: "This looks like a password or a key. Do not write one here.",
  ROLE_TAKEN: "Somebody holds this duty. Withdraw it first.",
  ROLE_CONFLICT: "These two duties belong to two different people.",
  ROLE_CHANGED: "Somebody changed this duty at the same moment. Load the page again.",
  ROLE_CHECK_FAILED: "This account does not fit the duty yet.",
  LISTENING_NOT_NEEDED: "This piece does not wait for somebody to listen to it. Load the page again.",
  ROLE_SUSPENDED: "This duty is suspended. A Super Admin confirms it in the AI Governance Center.",
  RELEASE_MONEY_TOO_MUCH: "One version needs less than this. Choose a smaller amount.",
  RELEASE_MONEY_MISSING: "Nobody has allowed money for these looks. A Super Admin does it in the AI Governance Center.",
  RELEASE_REVIEW_BY_WORKER: "On this server the agents look at each release by themselves, within an hour.",
});

const of = (tenant: string | null) => (tenant ? `?${new URLSearchParams({ tenant_id: tenant })}` : "");
export const aiGovernanceApi = {
  team: () => sandboxGet<AiResponsibilityList>("platform/ai-responsibilities"),
  releases: () => sandboxGet<ReleaseLooksList>("platform/ai-reviews/releases"),
  look: (id: string) => sandboxPost<ReleaseLooksList>(`platform/ai-reviews/releases/${seg(id)}/look`, {}, intentKey("release-look")),
  readiness: (id: string) => sandboxGet<ReleaseReadinessOut>(`platform/releases/${seg(id)}/readiness`),
  prepare: (id: string) => sandboxPost<ReleaseReadinessOut>(`platform/releases/${seg(id)}/readiness`, {}, intentKey("readiness")),
  money: () => sandboxGet<ReleaseReviewMoney>("platform/ai-reviews/money"),
  allowMoney: (b: ReleaseReviewMoneyIn) => sandboxPost<ReleaseReviewMoney>("platform/ai-reviews/money", b, intentKey("look-money")),
  endMoney: (b: ReleaseReviewMoneyEnd) => sandboxPost<ReleaseReviewMoney>("platform/ai-reviews/money/end", b, intentKey("look-money")),
  duties: () => sandboxGet<StandingRoleList>("platform/standing-roles"),
  duty: (duty: string, b: StandingRoleIn) => sandboxPost<StandingRoleList>(`platform/standing-roles/${seg(duty)}`, b, intentKey("duty")),
  rules: () => sandboxGet<ContentRules>("platform/content-rules"),
  write: (b: ContentRuleIn) => sandboxPost<ContentRules>("platform/content-rules", b, intentKey("content-rule")),
  decide: (id: string, b: ContentRuleDecisionIn) => sandboxPost<ContentRules>(`platform/content-rules/${seg(id)}/decisions`, b, intentKey("content-rule")),
  setting: (brand: string, tenant: string | null) => sandboxGet<AiReviewSetting>(`ai-review/brands/${seg(brand)}${of(tenant)}`),
  setMode: (brand: string, tenant: string | null, b: AiReviewModeIn) => sandboxPost<AiReviewSetting>(`ai-review/brands/${seg(brand)}${of(tenant)}`, b, intentKey("ai-review")),
  piece: (run: string, tenant: string | null) => sandboxGet<AiReviewOfPiece>(`ai-review/pieces/${seg(run)}${of(tenant)}`),
  listened: (run: string, tenant: string | null, b: AiPieceListenedIn) => sandboxPost<AiReviewOfPiece>(`ai-review/pieces/${seg(run)}/listened${of(tenant)}`, b, intentKey("ai-listen")),
};

/** The words for the answer of an agent. */
export const SAID: Record<string, readonly [string, string]> = {
  PASS: ["ok", "Everything in order"], HOLD: ["warn", "Waits for a person"], BLOCK: ["bad", "Stopped"], MISSING: ["idle", "Not checked yet"],
  pass: ["ok", "Everything in order"], hold: ["warn", "Waits for a person"], block: ["bad", "Stopped"], missing: ["idle", "Not looked at yet"], no_answer: ["warn", "Could not look"],
};
