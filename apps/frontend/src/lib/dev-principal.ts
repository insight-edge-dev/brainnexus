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

/** Modes in which the private sandbox dev principals may exist. Anything else, including an unset BN_ENV, is deployed. */
export const DEV_MODES: readonly string[] = ["dev", "development", "test"];

/**
 * Mission 38 (K-S1): the build profile is inlined at build time by next.config.ts (`env.BN_BUILD_PROFILE`; the
 * Dockerfile builds with BN_BUILD_PROFILE=production). A runtime environment variable cannot change an inlined
 * value, so a production image never re-enables development authentication, whatever BN_ENV it is started with.
 */
export const BUILD_PROFILE: string = process.env.BN_BUILD_PROFILE ?? "";

/**
 * A deployment must never inherit the private sandbox operator, even with stale secrets. Fails closed: dev
 * principals exist only when BN_ENV is explicitly a development/test mode AND the build is not a production build.
 */
export function sessionOnly(env: Record<string, string | undefined> = process.env, buildProfile: string = BUILD_PROFILE): boolean {
  if (buildProfile === "production") return true;
  const mode = env.BN_ENV;
  return mode === undefined || !DEV_MODES.includes(mode);
}

/** Development-only authentication settings (names only are ever reported). */
export const DEV_AUTH_SETTINGS: readonly string[] = [
  "BN_SANDBOX_API_TOKEN", "BN_SANDBOX_API_PRINCIPALS", "BN_SANDBOX_DEMO_TOKEN", "BN_PROTO_DEV_TOKENS",
];

/**
 * Startup check (instrumentation.ts). Returns the problems (setting NAMES, never values) that make this server's
 * configuration unsafe: a production build started in a development mode, a non-deployed BN_ENV in a production
 * build, or development credentials present where only sessions are allowed.
 */
export function unsafeAuthConfig(env: Record<string, string | undefined> = process.env, buildProfile: string = BUILD_PROFILE): string[] {
  const problems: string[] = [];
  const mode = env.BN_ENV;
  if (buildProfile === "production" && !["production", "staging"].includes(mode ?? "")) {
    problems.push(`production build requires BN_ENV=production or staging (got ${mode === undefined ? "unset" : JSON.stringify(mode.slice(0, 16))})`);
  }
  if (sessionOnly(env, buildProfile)) {
    for (const k of DEV_AUTH_SETTINGS) if ((env[k] ?? "").trim() !== "") problems.push(`${k} is a development-only setting`);
  }
  return problems;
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
