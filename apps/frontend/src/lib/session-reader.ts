/**
 * Tolerant reader for GET /auth/v1/session.
 *
 * The generated `SessionView` (Batch 6) has session_id, actor_id, roles, scope, audience, human, auth_method and the
 * two expiry counters. Batch 7 lane B extends the response with the signed-in user, tenant memberships and MFA state;
 * their exact field names are not in the regenerated contract yet, so this reader accepts the shapes listed below and
 * falls back to "Unknown" (never to a guess). It never reads, keeps or displays anything that looks like a token,
 * secret or credential, and it does not display e-mail addresses.
 *
 * Accepted extensions (all optional):
 * - `user`: `{display_name | name | preferred_username, user_id | subject | sub}`
 * - `memberships`: `[{tenant_id, roles?, brand_id?, status?}]`
 * - `mfa`: boolean | "VERIFIED"/"SATISFIED"/"PRESENT" | "REQUIRED"/"MISSING"/"NOT_VERIFIED" |
 *   `{verified | satisfied | present: boolean, method?, required?}`; or `amr: string[]` containing mfa|otp|hwk|webauthn
 * Roles shown from a session are display only; the backend decides every authorization.
 */
import type { SessionScope, SessionView } from "../contracts/generated";

export type MfaState = "VERIFIED" | "NOT_VERIFIED" | "UNKNOWN";

export interface SessionUser {
  display_name: string | null;
  user_id: string | null;
}

export interface SessionMembership {
  tenant_id: string;
  brand_id: string | null;
  roles: string[];
  status: string | null;
}

export interface ReadSession extends SessionView {
  user: SessionUser | null;
  memberships: SessionMembership[] | null;
  mfa: MfaState;
  mfa_method: string | null;
}

const SENSITIVE = /token|secret|password|credential|cookie|assertion|code_verifier|nonce/i;

function str(v: unknown): string | null {
  return typeof v === "string" && v.trim() ? v : null;
}

function strList(v: unknown): string[] {
  return Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : [];
}

function obj(v: unknown): Record<string, unknown> | null {
  return v && typeof v === "object" && !Array.isArray(v) ? (v as Record<string, unknown>) : null;
}

function readUser(v: unknown): SessionUser | null {
  const o = obj(v);
  if (!o) return null;
  const display = str(o.display_name) ?? str(o.name) ?? str(o.preferred_username);
  const id = str(o.user_id) ?? str(o.subject) ?? str(o.sub);
  if (!display && !id) return null;
  // An e-mail-shaped display value is not shown (personal data; the id or actor is enough to identify the session).
  return { display_name: display && !display.includes("@") ? display : null, user_id: id };
}

function readMemberships(v: unknown): SessionMembership[] | null {
  if (!Array.isArray(v)) return null;
  const out: SessionMembership[] = [];
  for (const m of v) {
    const o = obj(m);
    const t = o ? str(o.tenant_id) : null;
    if (!o || !t) continue;
    out.push({ tenant_id: t, brand_id: str(o.brand_id), roles: strList(o.roles), status: str(o.status) });
  }
  return out;
}

const MFA_YES = new Set(["VERIFIED", "SATISFIED", "PRESENT", "PASSED", "OK", "TRUE"]);
const MFA_NO = new Set(["REQUIRED", "MISSING", "NOT_VERIFIED", "NOT_SATISFIED", "ABSENT", "NONE", "FALSE"]);
const AMR_MFA = new Set(["mfa", "otp", "hwk", "webauthn", "swk", "totp"]);

export function readMfa(raw: Record<string, unknown>): { state: MfaState; method: string | null } {
  const m = raw.mfa;
  if (typeof m === "boolean") return { state: m ? "VERIFIED" : "NOT_VERIFIED", method: null };
  if (typeof m === "string") {
    const u = m.trim().toUpperCase();
    if (MFA_YES.has(u)) return { state: "VERIFIED", method: null };
    if (MFA_NO.has(u)) return { state: "NOT_VERIFIED", method: null };
    return { state: "UNKNOWN", method: null };
  }
  const o = obj(m);
  if (o) {
    const flag = [o.verified, o.satisfied, o.present].find((x) => typeof x === "boolean");
    const method = str(o.method);
    if (typeof flag === "boolean") return { state: flag ? "VERIFIED" : "NOT_VERIFIED", method: method && !SENSITIVE.test(method) ? method : null };
    const st = str(o.state) ?? str(o.status);
    if (st) return readMfa({ mfa: st });
  }
  const amr = strList(raw.amr);
  if (amr.length) return { state: amr.some((a) => AMR_MFA.has(a.toLowerCase())) ? "VERIFIED" : "NOT_VERIFIED", method: null };
  return { state: "UNKNOWN", method: null };
}

/** Parses a session body. Throws on a body without the required generated SessionView fields. */
export function readSession(json: unknown): ReadSession {
  const o = obj(json);
  const scope = o ? obj(o.scope) : null;
  if (!o || !str(o.session_id) || !str(o.actor_id) || !scope || !str(scope.tenant_id)) {
    throw new Error("session response lacks session_id, actor_id or scope.tenant_id");
  }
  const s: SessionScope = { tenant_id: scope.tenant_id as string, brand_id: str(scope.brand_id), property_id: str(scope.property_id) };
  const mfa = readMfa(o);
  return {
    session_id: o.session_id as string,
    actor_id: o.actor_id as string,
    roles: strList(o.roles),
    scope: s,
    audience: str(o.audience) ?? "unknown",
    human: o.human === true,
    auth_method: str(o.auth_method) ?? "unknown",
    idle_expires_in_s: typeof o.idle_expires_in_s === "number" ? o.idle_expires_in_s : 0,
    absolute_expires_in_s: typeof o.absolute_expires_in_s === "number" ? o.absolute_expires_in_s : 0,
    user: readUser(o.user),
    memberships: readMemberships(o.memberships),
    mfa: mfa.state,
    mfa_method: mfa.method,
  };
}

/** Name shown in the shell for a signed-in session. */
export function sessionDisplayName(s: ReadSession): string {
  return s.user?.display_name ?? s.user?.user_id ?? s.actor_id;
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
