/**
 * Mission 39 lane G: typed client for lane H's onboarding and approval routes (docs/sandbox/ONBOARDING_AND_APPROVALS.md).
 * - Invitations   POST/GET /clients/{tenant_id}/invitations · POST …/invitations/{id}/revoke {expected_version, reason}
 * - Lifecycle     POST /clients/{tenant_id}/team/{actor_id}/lifecycle {to, expected_version, reason} · GET …/events
 * - Sign-offs     GET /approvals/{approval_id}/signoffs · POST /approvals/{approval_id}/revision
 * The invitation token is returned exactly once (create response, Cache-Control: no-store). It is shown once in the
 * page for the administrator to hand over, never stored by the browser, never logged, never re-fetched.
 * The sign-off, member-event and lifecycle responses are untyped in the contract ({}); the shapes below are read
 * from apps/backend/src/brain_nexus/sandbox/access_router.py and core/team.py, and every field is optional here so
 * an absent one renders as "not reported".
 */
import type { InvitationCreated, InvitationIn, InvitationList, InvitationOut, SignInResult, TeamMember } from "../contracts/generated";
import { intentKey, qs, registerErrorText, seg } from "./multiclient-client";
import { sandboxGet, sandboxPost } from "./sandbox-client";

export type { InvitationCreated, InvitationOut } from "../contracts/generated";

export const INVITATION_STATUSES = ["pending", "accepted", "revoked", "expired", "locked"] as const;
/** core/team.py LIFECYCLE (display only; the backend enforces it: INVALID_TRANSITION). */
export const MEMBER_TRANSITIONS: Record<string, readonly ("active" | "suspended" | "removed")[]> = {
  invited: ["removed"],
  active: ["suspended", "removed"],
  suspended: ["active", "removed"],
  disabled: ["active", "suspended", "removed"],
  removed: [],
};
/** core/team.py TEAM_ROLES (Mission 39 adds financial_reviewer, Mission 48 the two roles of a release). The backend refuses others (ROLE_NOT_ALLOWED). */
export const INVITE_ROLES = ["tenant_admin", "brand_editor", "publisher", "sandbox_reviewer", "sandbox_approver", "financial_reviewer", "billing_approver", "release_reviewer", "release_human", "client_viewer"] as const;
export const TTL_MIN_H = 1;
export const TTL_MAX_H = 720;
export const EMAIL = /^[^\s@]{1,64}@[^\s@]{1,190}\.[^\s@]{2,}$/;

export interface MemberEvent {
  event_id?: string | null;
  actor_id?: string | null;
  from_status?: string | null;
  to_status?: string | null;
  member_version?: number | null;
  changed_by?: string | null;
  reason?: string | null;
  created_at?: string | null;
}
export interface MemberEventList {
  items: MemberEvent[];
  total?: number | null;
}

export interface SignerView {
  approver_id?: string | null;
  capacity?: "content" | "financial" | string | null;
  signed_at?: string | null;
}
export interface RequirementView {
  policy?: string | null;
  policy_source?: string | null;
  min_signers?: number | null;
  financial_review_required?: boolean | null;
  human_required?: boolean | null;
  regulated_content?: boolean | null;
  client_regulated?: boolean | null;
  run_min_approvers?: number | null;
  collected?: number | null;
  financial_collected?: boolean | null;
  signers?: SignerView[] | null;
  satisfied?: boolean | null;
  missing?: string[] | null;
  legacy_single_record?: boolean | null;
  /** Who else has to sign before it can be approved for publication or released (regulated content). */
  publication_missing?: string[] | null;
}
export interface SignoffRecord {
  signoff_id: string;
  approver_id?: string | null;
  capacity?: string | null;
  decision?: "approve" | "reject" | string | null;
  content_version?: number | null;
  asset_hash?: string | null;
  human?: boolean | null;
  signed_at?: string | null;
  expires_at?: string | null;
}
export interface SignoffView {
  approval_id: string;
  /** why somebody limited to one property may not change it */
  not_yours?: string | null;
  decision?: string | null;
  content_version?: number | null;
  asset_hash?: string | null;
  requirement?: RequirementView | null;
  history?: SignoffRecord[] | null;
  publish_authorization?: { authorized?: boolean | null; reason?: string | null } | null;
  synthetic?: boolean;
}

/** "1 of 2" progress, or null when the backend did not report both numbers. */
export function signoffProgress(r: RequirementView | null | undefined): { text: string; collected: number; needed: number } | null {
  if (!r || typeof r.collected !== "number" || typeof r.min_signers !== "number") return null;
  return { text: `${r.collected} of ${r.min_signers}`, collected: r.collected, needed: r.min_signers };
}

/** Why a sign-off record no longer counts (content version / asset changed, expired, a rejection), or null. */
export function signoffInvalidation(s: SignoffRecord, current: { content_version?: number | null; asset_hash?: string | null }, now: number = Date.now()): string | null {
  if (typeof s.content_version === "number" && typeof current.content_version === "number" && s.content_version !== current.content_version)
    return `content changed: signed v${s.content_version}, current v${current.content_version}`;
  if (s.asset_hash && current.asset_hash && s.asset_hash !== current.asset_hash) return "asset hash changed after signing";
  if (s.expires_at && !Number.isNaN(Date.parse(s.expires_at)) && Date.parse(s.expires_at) <= now) return "sign-off expired";
  return null;
}

export function policyLabel(p: string | null | undefined): string {
  if (p === "single_independent" || p === "single") return "Single independent approver";
  if (p === "dual_independent") return "Dual independent (two distinct humans)";
  return p ? p : "not reported";
}

export const invitationsApi = {
  list: (tenantId: string, status?: string | null) => sandboxGet<InvitationList>(`clients/${seg(tenantId)}/invitations${qs({ status })}`),
  create: (tenantId: string, body: InvitationIn) => sandboxPost<InvitationCreated>(`clients/${seg(tenantId)}/invitations`, body, intentKey("invite")),
  revoke: (tenantId: string, invitationId: string, expectedVersion: number, reason: string) =>
    sandboxPost<InvitationOut>(`clients/${seg(tenantId)}/invitations/${seg(invitationId)}/revoke`, { expected_version: expectedVersion, reason }, intentKey("invite-revoke")),
};

export const memberLifecycleApi = {
  transition: (tenantId: string, actorId: string, to: "active" | "suspended" | "removed", expectedVersion: number, reason: string) =>
    sandboxPost<Partial<TeamMember> & { actor_id?: string; sign_in?: SignInResult | null }>(`clients/${seg(tenantId)}/team/${seg(actorId)}/lifecycle`, { to, expected_version: expectedVersion, reason }, intentKey("member-lifecycle")),
  events: (tenantId: string, actorId: string) => sandboxGet<MemberEventList>(`clients/${seg(tenantId)}/team/${seg(actorId)}/events`),
};

export const signoffsApi = {
  get: (approvalId: string) => sandboxGet<SignoffView>(`approvals/${seg(approvalId)}/signoffs`),
  /** A content change: new asset hash, content_version + 1; earlier sign-offs stop counting (CONTENT_UNCHANGED if same). */
  revise: (approvalId: string, body: { asset_hash: string; expected_content_version: number; reason: string }) =>
    sandboxPost<Record<string, unknown>>(`approvals/${seg(approvalId)}/revision`, body, intentKey("approval-revision")),
  /** Opens an approved piece again because its financial review is missing. Approves nothing. */
  askFinancial: (approvalId: string, body: { expected_content_version: number; reason: string }) =>
    sandboxPost<{ signatures_kept: boolean }>(`approvals/${seg(approvalId)}/financial-review`, body, intentKey("approval-financial")),
};

export const ONBOARDING_ERROR_TEXT: Record<string, string> = {
  INVITATION_INVALID: "That invitation does not exist.",
  INVITATION_ALREADY_USED: "That invitation was already accepted.",
  INVITATION_REVOKED: "That invitation was revoked.",
  INVITATION_EXPIRED: "That invitation expired.",
  INVITATION_LOCKED: "Too many failed identity checks: the invitation is locked.",
  INVITE_RATE_LIMITED: "Too many attempts: wait 15 minutes.",
  INVITATION_EXISTS: "A pending invitation already exists for that person.",
  ACTOR_TAKEN: "That actor id is already used in this client.",
  INVITATION_FINAL: "That invitation is final (accepted, revoked, expired or locked).",
  SELF_ESCALATION: "You cannot grant yourself more access.",
  MEMBER_NOT_EDITABLE: "That member cannot be changed in their current status.",
  TEAM_MEMBER_SUSPENDED: "That member is suspended.",
  TEAM_MEMBER_REMOVED: "That member was removed (terminal).",
  ACCOUNT_SCOPE_DENIED: "You have no access to that account.",
  DUPLICATE_APPROVER: "This person already signed this content version: a second, different person must sign.",
  HUMAN_APPROVER_REQUIRED: "This approval policy needs a human approver.",
  WORKLOAD_IDENTITY_REFUSED: "An automation or agent identity can never approve.",
  APPROVER_ROLE_REQUIRED: "Only an approver may approve this; a financial review needs a financial reviewer.",
  FINANCIAL_REVIEW_REQUIRED: "Regulated content also needs the approval of a financial reviewer.",
  APPROVAL_EXPIRED: "The approval expired: it must be signed again.",
  CONTENT_CHANGED: "The content changed after signing: earlier sign-offs no longer count.",
  ASSET_HASH_MISMATCH: "The asset hash does not match the approved content.",
  APPROVAL_FENCED: "A manual takeover fenced this approval.",
  APPROVAL_NOT_GO: "It is not approved yet.",
  INDEPENDENT_APPROVAL_INCOMPLETE: "Not enough independent sign-offs for the policy.",
  APPROVAL_FINAL: "This approval is final.",
  CONTENT_UNCHANGED: "That is the current asset hash: a revision needs new content.",
  ADMIN_APPROVER_SEPARATION: "An administrator cannot also be the content approver.",
};

registerErrorText(ONBOARDING_ERROR_TEXT);
