/**
 * Tenant identity administration (Batch 8 lane D) through the same-origin sandbox BFF (/api/sandbox/admin/* ->
 * /sandbox/v1/admin/*). The backend authorizes every call (OIDC session with MFA, tenant_admin on a tenant-wide
 * membership, no self-administration, configured role maxima); nothing here decides access.
 *
 * TODO-regen: these shapes mirror the backend response models in sandbox/auth_admin_router.py; replace them with the
 * generated types once main regenerates packages/contracts/openapi.json and src/contracts/generated.ts.
 */
import { SandboxApiError, sandboxGet, sandboxPost, sandboxPut } from "./sandbox-client";

export interface AdminAccess {
  can_administer: boolean;
  reason: string | null;
  actor_id: string;
  tenant_id: string;
  auth_method: string;
  mfa: boolean;
  assignable_roles: string[];
  privileged_roles: string[];
  statuses: string[];
  issuer_configured: boolean;
}

export interface AdminMembership {
  membership_id: string;
  user_id: string;
  tenant_id: string;
  brand_id: string | null;
  property_id: string | null;
  actor_id: string;
  roles: string[];
  kind: string;
  human: boolean;
  active: boolean;
  created_by: string;
  created_at: string;
  revoked_at: string | null;
  revoked_by: string | null;
  subject: string;
  last_login_at: string | null;
  account_status: string;
  account_status_reason: string | null;
  mfa_required_roles: string[];
  revoked_sessions?: number;
  previous_membership_id?: string | null;
}

export interface AdminSession {
  session_id: string;
  actor_id: string;
  user_id: string | null;
  brand_id: string | null;
  property_id: string | null;
  roles: string[];
  auth_method: string;
  mfa: boolean;
  created_at: string;
  last_seen_at: string;
  idle_expires_at: string;
  absolute_expires_at: string;
}

export interface LoginDenial {
  chain_index: number;
  recorded_at: string;
  reason: string | null;
  subject_hash: string | null;
  brand_id: string | null;
  property_id: string | null;
}

export interface AccountStatusResult {
  user_id: string;
  tenant_id: string;
  status: string;
  previous_status: string;
  revoked_sessions: number;
}

export interface MembershipCreateBody {
  subject: string;
  actor_id: string;
  brand_id: string | null;
  roles: string[];
  kind: "internal" | "client";
}

/** Human text for the backend's refusal reasons (GET /admin/access reason). */
export const ADMIN_REASON_TEXT: Record<string, string> = {
  ADMIN_SESSION_REQUIRED: "Identity administration needs a signed-in identity-provider session; the sandbox dev token never administers.",
  ADMIN_ROLE_REQUIRED: "Your membership in this tenant does not hold the tenant_admin role.",
  MFA_REQUIRED: "Sign in again with multi-factor authentication to administer.",
  ADMIN_SCOPE_REQUIRED: "Tenant administration needs a tenant-wide membership (signed in without a brand).",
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
    sandboxGet<{ items: AdminMembership[] }>(`admin/memberships${includeInactive ? "?include_inactive=true" : ""}`),
  grant: (body: MembershipCreateBody) => sandboxPost<AdminMembership>("admin/memberships", body, key()),
  updateRoles: (membershipId: string, roles: string[]) => sandboxPut<AdminMembership>(`admin/memberships/${seg(membershipId)}/roles`, { roles }),
  remove: (membershipId: string) => sandboxPost<AdminMembership>(`admin/memberships/${seg(membershipId)}/remove`, {}, key()),
  setStatus: (userId: string, status: string, reason: string) => sandboxPut<AccountStatusResult>(`admin/accounts/${seg(userId)}/status`, { status, reason }),
  sessions: () => sandboxGet<{ items: AdminSession[] }>("admin/sessions"),
  revokeSession: (sessionId: string) => sandboxPost<{ revoked_sessions: number }>(`admin/sessions/${seg(sessionId)}/revoke`, {}, key()),
  revokeActor: (actorId: string) => sandboxPost<{ revoked_sessions: number }>(`admin/actors/${seg(actorId)}/sessions/revoke`, {}, key()),
  denials: () => sandboxGet<{ items: LoginDenial[] }>("admin/login-denials?limit=50"),
};

/**
 * The identity-provider authorization URL to navigate to: https always; http only for a loopback IdP while this
 * console itself runs on loopback (the development-only dev IdP, ./dev.sh idp up). Never javascript:/data:.
 */
export function adminIdpUrl(u: string | null | undefined, here: string = typeof window === "undefined" ? "" : window.location.href): string | null {
  if (!u) return null;
  try {
    const url = new URL(u);
    if (url.protocol === "https:") return url.href;
    const loop = (h: string) => h === "127.0.0.1" || h === "localhost";
    const self = here ? new URL(here) : null;
    return url.protocol === "http:" && loop(url.hostname) && !!self && loop(self.hostname) ? url.href : null;
  } catch {
    return null;
  }
}
