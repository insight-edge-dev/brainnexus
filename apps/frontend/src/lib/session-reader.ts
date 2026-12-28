/**
 * Reader for GET /auth/v1/session (generated `SessionView`, Batch 7 lane B: `user`, `memberships`, `mfa`, `acr`, `amr`,
 * `mfa_required_roles`). Optional fields the backend omits stay "not reported" (null / UNKNOWN), never a guess. Only
 * declared fields are kept, so nothing token-like can be carried into the UI. Roles are display only; the backend
 * decides every authorization (including whether a role needs MFA).
 */
import type { SessionMembership, SessionUser, SessionView } from "../contracts/generated";

export type MfaState = "VERIFIED" | "NOT_VERIFIED" | "UNKNOWN";

export interface ReadSession extends Omit<SessionView, "user" | "memberships" | "mfa" | "amr" | "acr" | "mfa_required_roles"> {
  user: SessionUser | null;
  /** null = the backend did not report memberships. */
  memberships: SessionMembership[] | null;
  mfa: MfaState;
  amr: string[];
  acr: string | null;
  mfa_required_roles: string[];
}

function str(v: unknown): string | null {
  return typeof v === "string" && v.trim() ? v : null;
}

function strList(v: unknown): string[] {
  return Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : [];
}

function obj(v: unknown): Record<string, unknown> | null {
  return v && typeof v === "object" && !Array.isArray(v) ? (v as Record<string, unknown>) : null;
}

/** `mfa` boolean as declared; without it, nothing is inferred (UNKNOWN). */
export function readMfa(raw: Record<string, unknown>): MfaState {
  if (typeof raw.mfa === "boolean") return raw.mfa ? "VERIFIED" : "NOT_VERIFIED";
  return "UNKNOWN";
}

function readUser(v: unknown): SessionUser | null {
  const o = obj(v);
  const id = o ? str(o.user_id) : null;
  return o && id ? { user_id: id, issuer: str(o.issuer) } : null;
}

function readMemberships(v: unknown): SessionMembership[] | null {
  if (!Array.isArray(v)) return null;
  const out: SessionMembership[] = [];
  for (const m of v) {
    const o = obj(m);
    const t = o ? str(o.tenant_id) : null;
    if (!o || !t) continue;
    out.push({ tenant_id: t, brand_id: str(o.brand_id), property_id: str(o.property_id), roles: strList(o.roles), kind: str(o.kind) ?? "unknown", current: o.current === true });
  }
  return out;
}

/** Parses a session body. Throws on a body without the required SessionView fields. */
export function readSession(json: unknown): ReadSession {
  const o = obj(json);
  const scope = o ? obj(o.scope) : null;
  if (!o || !str(o.session_id) || !str(o.actor_id) || !scope || !str(scope.tenant_id)) {
    throw new Error("session response lacks session_id, actor_id or scope.tenant_id");
  }
  return {
    session_id: o.session_id as string,
    actor_id: o.actor_id as string,
    roles: strList(o.roles),
    scope: { tenant_id: scope.tenant_id as string, brand_id: str(scope.brand_id), property_id: str(scope.property_id) },
    audience: str(o.audience) ?? "unknown",
    human: o.human === true,
    auth_method: str(o.auth_method) ?? "unknown",
    idle_expires_in_s: typeof o.idle_expires_in_s === "number" ? o.idle_expires_in_s : 0,
    absolute_expires_in_s: typeof o.absolute_expires_in_s === "number" ? o.absolute_expires_in_s : 0,
    user: readUser(o.user),
    memberships: readMemberships(o.memberships),
    mfa: readMfa(o),
    amr: strList(o.amr),
    acr: str(o.acr),
    mfa_required_roles: strList(o.mfa_required_roles),
  };
}

/** Roles of this session that the backend says require MFA. */
export function mfaRequiredHeld(s: ReadSession): string[] {
  return s.roles.filter((r) => s.mfa_required_roles.includes(r));
}

/** Name shown in the shell for a signed-in session: the account name; the internal user id only when there is none. */
export function sessionDisplayName(s: ReadSession): string {
  return s.actor_id || s.user?.user_id || "Signed in";
}

/** Remaining time as "12m" / "3h 5m" (display only; the backend enforces expiry). */
export function formatRemaining(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds <= 0) return "expired";
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  if (h > 0) return `${h}h ${m}m`;
  if (m > 0) return `${m}m`;
  return `${Math.floor(seconds)}s`;
}
