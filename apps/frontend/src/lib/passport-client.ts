/**
 * Mission 45 (T08, T12): the passport of a piece, related content, corrections, native versions and the ratings of people.
 * The backend decides everything; `can_…` and `why_not` in the answers only say what this person can do.
 */
import type {
  ClaimPathView,
  ApprovalDecisionRequest,
  BroadcastChangeIn,
  BroadcastIn,
  BroadcastsView,
  CalibrationView,
  CorrectionIn,
  CorrectionItemIn,
  CorrectionList,
  CorrectionOut,
  ExampleIn,
  DerivedView,
  DigestChangeIn,
  DigestIn,
  FeedbackIn,
  FeedbackSummary,
  FeedbackView,
  LimitIn,
  NativeBodyIn,
  NativeSettingsIn,
  NativeView,
  OverviewChangeIn,
  OverviewIn,
  OwnPostsView,
  PassportCheck,
  PassportView,
  PollChangeIn,
  PollIn,
  QualityRatingIn,
  RelatedView,
  RelationIn,
  RubricIn,
  TranslationIn,
} from "../contracts/generated";
import { intentKey, qs, registerErrorText } from "./multiclient-client";
import { sandboxApi, sandboxGet, sandboxPost } from "./sandbox-client";

const item = (id: string, what: string) => `content/items/${encodeURIComponent(id)}/${what}`;
const t = (tenant: string | null) => qs({ tenant_id: tenant ?? undefined });
const key = () => intentKey("piece");

export const passportApi = {
  /** From its claims to its results, read-only. */
  path: (id: string, tenant: string | null) => sandboxGet<ClaimPathView>(`${item(id, "path")}${t(tenant)}`),
  passport: (id: string, tenant: string | null) => sandboxGet<PassportView>(`${item(id, "passport")}${t(tenant)}`),
  record: (id: string, passport_sha256: string) => sandboxPost<PassportView>(item(id, "passport"), { passport_sha256 }, key()),
  related: (id: string, tenant: string | null) => sandboxGet<RelatedView>(`${item(id, "related")}${t(tenant)}`),
  addRelated: (id: string, body: RelationIn) => sandboxPost<RelatedView>(item(id, "related"), body, key()),
  proposeRelated: (id: string) => sandboxPost<RelatedView>(item(id, "related/propose"), {}, key()),
  decideRelated: (id: string, relation: string, accept: boolean) =>
    sandboxPost<RelatedView>(item(id, `related/${encodeURIComponent(relation)}/decision`), { accept }, key()),
  corrections: (q: { content_id?: string; brand_id?: string; tenant_id?: string }) => sandboxGet<CorrectionList>(`content/corrections${qs(q)}`),
  openCorrection: (id: string, body: CorrectionIn) => sandboxPost<CorrectionOut>(item(id, "corrections"), body, key()),
  correctionItem: (id: string, itemId: string, body: CorrectionItemIn) =>
    sandboxPost<CorrectionOut>(`content/corrections/${encodeURIComponent(id)}/items/${encodeURIComponent(itemId)}`, body, key()),
  closeCorrection: (id: string, note: string) => sandboxPost<CorrectionOut>(`content/corrections/${encodeURIComponent(id)}/close`, { note }, key()),
  native: (id: string, tenant: string | null) => sandboxGet<NativeView>(`${item(id, "native")}${t(tenant)}`),
  makeNative: (id: string, platform: string, format: string, language: string | null = null) => sandboxPost<NativeView>(item(id, "native"), { platform, format, language }, key()),
  editNative: (id: string, native: string, revision: number, body: NativeBodyIn) =>
    sandboxPost<NativeView>(item(id, `native/${encodeURIComponent(native)}/edit`), { revision, body }, key()),
  withdrawNative: (id: string, native: string, revision: number, note: string) =>
    sandboxPost<NativeView>(item(id, `native/${encodeURIComponent(native)}/withdraw`), { revision, note }, key()),
  askNative: (id: string, native: string, revision: number) => sandboxPost<NativeView>(item(id, `native/${encodeURIComponent(native)}/ask`), { revision }, key()),
  nativeSettings: (id: string, body: NativeSettingsIn) => sandboxPost<NativeView>(item(id, "native-settings"), body, key()),
  derived: (id: string, tenant: string | null) => sandboxGet<DerivedView>(`${item(id, "derived")}${t(tenant)}`),
  translate: (id: string, body: TranslationIn) => sandboxPost<DerivedView>(item(id, "derived/translation"), body, key()),
  planShort: (id: string, points: number[] | null) => sandboxPost<DerivedView>(item(id, "derived/short"), { points }, key()),
  cutShort: (id: string, derived: string, revision: number) => sandboxPost<DerivedView>(item(id, `derived/${encodeURIComponent(derived)}/cut`), { revision }, key()),
  decideDerived: (id: string, derived: string, revision: number, accept: boolean, note: string) =>
    sandboxPost<DerivedView>(item(id, `derived/${encodeURIComponent(derived)}/decision`), { revision, accept, note }, key()),
  feedback: (id: string, tenant: string | null) => sandboxGet<FeedbackView>(`${item(id, "feedback")}${t(tenant)}`),
  giveFeedback: (id: string, body: FeedbackIn) => sandboxPost<FeedbackView>(item(id, "feedback"), body, key()),
  decide: (approvalId: string, body: ApprovalDecisionRequest) => sandboxApi.decideApproval(approvalId, body, key()),
};

/** Posts that are no version of one piece: the overview of a week, a question to the audience. */
export const postsApi = {
  view: (brand_id: string, tenant_id: string | null) => sandboxGet<OwnPostsView>(`content/posts${qs({ brand_id, tenant_id: tenant_id ?? undefined })}`),
  overview: (body: OverviewIn) => sandboxPost<OwnPostsView>("content/posts/overview", body, key()),
  changeOverview: (id: string, body: OverviewChangeIn) => sandboxPost<OwnPostsView>(`content/posts/overview/${encodeURIComponent(id)}`, body, key()),
  digest: (body: DigestIn) => sandboxPost<OwnPostsView>("content/posts/digest", body, key()),
  changeDigest: (id: string, body: DigestChangeIn) => sandboxPost<OwnPostsView>(`content/posts/digest/${encodeURIComponent(id)}`, body, key()),
  question: (body: PollIn) => sandboxPost<OwnPostsView>("content/posts/question", body, key()),
  changeQuestion: (id: string, body: PollChangeIn) => sandboxPost<OwnPostsView>(`content/posts/question/${encodeURIComponent(id)}`, body, key()),
  ask: (id: string, brand_id: string, revision: number) => sandboxPost<OwnPostsView>(`content/posts/${encodeURIComponent(id)}/ask`, { brand_id, revision }, key()),
  withdraw: (id: string, brand_id: string, revision: number, note: string) => sandboxPost<OwnPostsView>(`content/posts/${encodeURIComponent(id)}/withdraw`, { brand_id, revision, note }, key()),
};

/** The preparation of a live broadcast. A person goes live; nothing here starts one. */
export const broadcastsApi = {
  view: (brand_id: string, tenant_id: string | null) => sandboxGet<BroadcastsView>(`content/posts/broadcasts${qs({ brand_id, tenant_id: tenant_id ?? undefined })}`),
  make: (body: BroadcastIn) => sandboxPost<BroadcastsView>("content/posts/broadcasts", body, key()),
  change: (id: string, body: BroadcastChangeIn) => sandboxPost<BroadcastsView>(`content/posts/broadcasts/${encodeURIComponent(id)}`, body, key()),
  check: (id: string, body: { brand_id: string; revision: number; key: string; done: boolean; note: string | null }) => sandboxPost<BroadcastsView>(`content/posts/broadcasts/${encodeURIComponent(id)}/check`, body, key()),
  decide: (id: string, body: { brand_id: string; revision: number; sha256: string; prepared: boolean; note: string }) => sandboxPost<BroadcastsView>(`content/posts/broadcasts/${encodeURIComponent(id)}/decision`, body, key()),
  withdraw: (id: string, brand_id: string, revision: number, note: string) => sandboxPost<BroadcastsView>(`content/posts/broadcasts/${encodeURIComponent(id)}/withdraw`, { brand_id, revision, note }, key()),
};

export const qualityApi = {
  view: (brand_id: string, tenant_id: string | null) => sandboxGet<CalibrationView>(`quality/calibration${qs({ brand_id, tenant_id: tenant_id ?? undefined })}`),
  feedback: (brand_id: string, tenant_id: string | null) => sandboxGet<FeedbackSummary>(`quality/feedback${qs({ brand_id, tenant_id: tenant_id ?? undefined })}`),
  adopt: (body: RubricIn) => sandboxPost<CalibrationView>("quality/rubrics", body, key()),
  rate: (body: QualityRatingIn) => sandboxPost<CalibrationView>("quality/ratings", body, key()),
  example: (body: ExampleIn) => sandboxPost<CalibrationView>("quality/examples", body, key()),
  limit: (body: LimitIn) => sandboxPost<CalibrationView>("quality/limits", body, key()),
};

export const CHECK_TEXT: Record<PassportCheck["state"], { label: string; badge: string }> = {
  pass: { label: "Fine", badge: "badge-ok" },
  open: { label: "Needs your look", badge: "badge-warn" },
  fail: { label: "Not fine", badge: "badge-bad" },
};

/** What the approval page needs to know before a publication: what stops it, and what a person has to look at. */
export function openChecks(checks: readonly PassportCheck[]): { stops: PassportCheck[]; look: PassportCheck[] } {
  return { stops: checks.filter((c) => c.state === "fail"), look: checks.filter((c) => c.state === "open") };
}

const NOT_DONE = "This could not be done.";
registerErrorText({
  CONTENT_CHANGED: "The piece changed since you opened it. Load the page again and look at it.",
  PASSPORT_CHANGED: "The piece is not the approved one any more. It needs a new approval.",
  NEWS_TAKEN_BACK: "The approval of the news this piece reports was taken back, so it does not go out.",
  NEWS_NOT_APPROVED: "Only approved news goes out. No valid approval is recorded for this news.",
  NEWS_RAN_OUT: "The news this piece reports ran out. Make a new update from what is true now.",
  PASSPORT_CHECKS_FAILED: "A check of this piece is not fine, so it cannot be approved for publication.",
  PASSPORT_CHECKS_OPEN: "Look at the open checks and confirm each of them.",
  CORRECTION_OPEN: "A mistake was found on this property. Nothing goes out while its correction is open, and afterwards each piece needs a new approval.",
  EVIDENCE_MISSING: "Say where the proof is kept.",
  SECOND_PERSON: "Another person has to do this step.",
  NOT_CORRECTED_YET: "The corrected version is not approved yet.",
  OBSERVATION_MISSING: "Say when you looked at the platform.",
  SIGNED_IN_PERSON_REQUIRED: "Sign in with your own account to do this.",
  ...Object.fromEntries(
    ["DAY_IS_OVER", "LATER_THAN_THE_WEEK", "NOTHING_THIS_WEEK", "NOT_A_WEEK", "NOT_PUBLIC", "ONE_LANGUAGE", "PIECE_TWICE", "WEEK_NOT_STARTED", "ALREADY_ACCEPTED", "ALREADY_ASKED", "ALREADY_DONE", "ALREADY_RELATED", "CORRECTION_CLOSED", "CORRECTION_EXISTS", "DOES_NOT_FIT", "FORMAT_NOT_POSSIBLE", "NOTHING_CHANGED", "NOT_FINISHED", "NO_WORDS",
      "OBSERVATION_TIME", "PLATFORM_OFF", "PUBLIC_PLACE_STAYS", "RIGHT_VERSION_MISSING", "SAME_PIECE", "VERSION_EXISTS", "WITHDRAWN", "NO_RUBRIC", "OWN_PIECE", "SCORES_MISSING", "ALREADY_RATED", "NO_LIMIT", "NOTHING_SAID", "CORRECTION_INCOMPLETE", "EXAMPLE_WITHOUT_REASON", "NOT_FINISHED_YET", "TRANSLATION_MISSING"].map((c) => [c, NOT_DONE]),
  ),
});
