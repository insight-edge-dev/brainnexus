/**
 * Server-only (BFF) selection among sandbox DEV principals (Batch 9 lane 5).
 *
 * The backend dev tokens are each pinned server-side to ONE tenant/brand scope (BN_PROTO_DEV_TOKENS, development
 * only; refused when deployed). The operator may configure extra named tokens in the server-only env
 * `BN_SANDBOX_API_PRINCIPALS` = JSON {"<label>": "<token>"}; the browser may only choose a LABEL (cookie
 * `bn_dev_principal`), never sees a token, and the backend still authorizes every call for that principal's own
 * scope. Nothing here widens a scope: a label outside the configured map falls back to the default token.
 * A signed-in identity-provider session always takes precedence over every dev token.
 */
export const DEV_PRINCIPAL_COOKIE = "bn_dev_principal";
export const DEFAULT_LABEL = "default";
const LABEL = /^[a-z0-9][a-z0-9-]{0,31}$/;

/** A deployment must never inherit the private sandbox operator, even with stale secrets. */
export function sessionOnly(env: Record<string, string | undefined> = process.env): boolean {
  const mode = env.BN_ENV;
  return mode !== undefined && !["dev", "development", "test"].includes(mode);
}

export function configuredPrincipals(env: Record<string, string | undefined> = process.env): Map<string, string> {
  const out = new Map<string, string>();
  if (sessionOnly(env)) return out;
  const base = env.BN_SANDBOX_API_TOKEN;
  if (base) out.set(DEFAULT_LABEL, base);
  const raw = env.BN_SANDBOX_API_PRINCIPALS;
  if (!raw) return out;
  try {
    const o: unknown = JSON.parse(raw);
    if (!o || typeof o !== "object" || Array.isArray(o)) return out;
    for (const [k, v] of Object.entries(o as Record<string, unknown>)) {
      if (k !== DEFAULT_LABEL && LABEL.test(k) && typeof v === "string" && v.length >= 16) out.set(k, v);
    }
  } catch {
    return out;
  }
  return out;
}

/** The token for the chosen label, or the default token (unknown/absent labels never select anything else). */
export function tokenFor(label: string | undefined, env: Record<string, string | undefined> = process.env): { label: string; token: string } | null {
  const m = configuredPrincipals(env);
  if (label && LABEL.test(label) && m.has(label)) return { label, token: m.get(label) as string };
  const d = m.get(DEFAULT_LABEL);
  return d ? { label: DEFAULT_LABEL, token: d } : null;
}

export function isValidLabel(label: unknown, env: Record<string, string | undefined> = process.env): label is string {
  return typeof label === "string" && LABEL.test(label) && configuredPrincipals(env).has(label);
}
