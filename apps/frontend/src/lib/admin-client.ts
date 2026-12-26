/**
 * Tenant identity administration (Batch 8 lane D) through the same-origin sandbox BFF (/api/sandbox/admin/* ->
 * /sandbox/v1/admin/*). The backend authorizes every call (OIDC session with MFA, tenant_admin on a tenant-wide
 * membership, no self-administration, configured role maxima); nothing here decides access.
 *
 * Batch 9 lane 5: every request/response type is the generated contract type (sandbox/auth_admin_router.py response
 * models); nothing here is hand-written any more.
 */
import type {
  AccountStatusOut,
  AdminAccess,
  AdminSessionList,
  AdminSessionOut,
  LoginDenialList,
  LoginDenialOut,
  MembershipCreate,
  MembershipList,
  MembershipOut,
  PlatformAdminList,
  RevokeResult,
  StatusUpdate,
} from "../contracts/generated";
import { safeIdpUrl } from "./auth-client";
import { SandboxApiError, sandboxGet, sandboxPost, sandboxPut } from "./sandbox-client";

export type { AdminAccess };
export type AdminMembership = MembershipOut;
export type AdminSession = AdminSessionOut;
export type LoginDenial = LoginDenialOut;
export type AccountStatusResult = AccountStatusOut;
export type MembershipCreateBody = MembershipCreate;

/** Human text for the backend's refusal reasons (GET /admin/access reason). */
export const ADMIN_REASON_TEXT: Record<string, string> = {
  ADMIN_SESSION_REQUIRED: "Identity administration needs a signed-in identity-provider session; the sandbox dev token never administers.",
  ADMIN_ROLE_REQUIRED: "Your membership in this tenant does not hold the tenant_admin role.",
  MFA_REQUIRED: "Sign in again with multi-factor authentication to administer.",
  ADMIN_SCOPE_REQUIRED: "Tenant administration needs a tenant-wide membership (signed in without a brand).",
  // Mission 45: platform administrators
  PLATFORM_ADMIN_REQUIRED: "Only a platform administrator sees this.",
  FORBIDDEN: "Only a human internal principal may administer.",
};

const SAFE_ID = /^[A-Za-z0-9_.:-]+$/;
function seg(id: string): string {
  if (!SAFE_ID.test(id) || id.length > 128) throw new SandboxApiError("Invalid identifier.", 400, "VALIDATION_FAILED", null, false);
  return encodeURIComponent(id);
}

function key(): string {
  return `admin-${crypto.randomUUID()}`;
}

export const adminApi = {
  access: () => sandboxGet<AdminAccess>("admin/access"),
  memberships: (includeInactive = false) =>
    sandboxGet<MembershipList>(`admin/memberships${includeInactive ? "?include_inactive=true" : ""}`),
  grant: (body: MembershipCreateBody) => sandboxPost<AdminMembership>("admin/memberships", body, key()),
  updateRoles: (membershipId: string, roles: string[]) => sandboxPut<AdminMembership>(`admin/memberships/${seg(membershipId)}/roles`, { roles }),
  remove: (membershipId: string) => sandboxPost<AdminMembership>(`admin/memberships/${seg(membershipId)}/remove`, {}, key()),
  setStatus: (userId: string, status: StatusUpdate["status"], reason: string) => sandboxPut<AccountStatusResult>(`admin/accounts/${seg(userId)}/status`, { status, reason } satisfies StatusUpdate),
  sessions: () => sandboxGet<AdminSessionList>("admin/sessions"),
  revokeSession: (sessionId: string) => sandboxPost<RevokeResult>(`admin/sessions/${seg(sessionId)}/revoke`, {}, key()),
  revokeActor: (actorId: string) => sandboxPost<RevokeResult>(`admin/actors/${seg(actorId)}/sessions/revoke`, {}, key()),
  // Mission 45: platform administrators (Super Admin)
  platformAdmins: () => sandboxGet<PlatformAdminList>("admin/platform-administrators"),
  decidePlatformAdmin: (requestId: string, decision: "confirm" | "refuse", note: string) => sandboxPost<PlatformAdminList>(`admin/platform-administrators/requests/${seg(requestId)}/decision`, { decision, note }, key()),
  endPlatformAdminSessions: (membershipId: string, reason: string) => sandboxPost<RevokeResult>(`admin/platform-administrators/${seg(membershipId)}/sessions/end`, { reason }, key()),
  removePlatformAdmin: (membershipId: string, reason: string) => sandboxPost<PlatformAdminList>(`admin/platform-administrators/${seg(membershipId)}/remove`, { reason }, key()),
  denials: () => sandboxGet<LoginDenialList>("admin/login-denials?limit=50"),
};

/** The identity-provider URL to navigate to (shared rule: https, or loopback http from a loopback console). */
export function adminIdpUrl(u: string | null | undefined, here?: string): string | null {
  return here === undefined ? safeIdpUrl(u) : safeIdpUrl(u, here);
}
