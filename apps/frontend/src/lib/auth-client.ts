/**
 * Client for the lane E auth endpoints through the same-origin BFF (/api/auth/* -> /auth/v1/*).
 * The session is an opaque HttpOnly cookie: nothing here reads, stores or sends a token. Roles in a session are
 * display only; the backend decides every authorization.
 */
import type { AcceptCompleteIn, AcceptStartIn, AcceptStartOut, AuthStatus, CallbackRequest, LoginStartRequest, LoginStartResponse, LogoutResponse } from "../contracts/generated";
import { validateWire } from "../contracts/validate";
import { absentReason, type Optional } from "./optional";
import { SandboxApiError } from "./sandbox-client";
import { CLIENT_ID } from "./sign-in-link";
import { readSession, type ReadSession } from "./session-reader";

/** The backend reason when an identity provider is not configured (lane E core/oidc IDP_DECISION_PENDING). */
export const IDP_PENDING_TEXT = "Sign-in unavailable: identity provider decision pending";

async function call<T>(method: "GET" | "POST", name: string, body?: unknown, fetchImpl: typeof fetch = fetch): Promise<T> {
  let res: Response;
  try {
    res = await fetchImpl(`/api/auth/${name}`, {
      method,
      headers: body === undefined ? { accept: "application/json" } : { accept: "application/json", "content-type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
      cache: "no-store",
      // Same-origin BFF; the browser adds its Origin to POSTs (backend CSRF allowlist for cookie sessions).
      credentials: "include",
    });
  } catch {
    throw new SandboxApiError("The server cannot be reached.", 0, "NETWORK_ERROR", null, true);
  }
  let json: unknown = null;
  try {
    json = await res.json();
  } catch {
    json = null;
  }
  if (!res.ok) {
    const o = (json && typeof json === "object" ? json : {}) as Record<string, unknown>;
    const code = typeof o.error_code === "string" ? o.error_code : `HTTP_${res.status}`;
    const reason = typeof o.reason === "string" ? o.reason : null;
    const msg = typeof o.message === "string" && o.message ? o.message : `The server gave no reason (code ${res.status}).`;
    throw new SandboxApiError(reason && reason !== code ? `${msg} (${reason})` : msg, res.status, code, typeof o.correlation_id === "string" ? o.correlation_id : null, o.retryable === true, json);
  }
  const v = validateWire(json);
  if (!v.ok) throw new SandboxApiError(`Response violates the snake_case/UTC wire contract: ${v.errors[0]}`, res.status, "WIRE_CONTRACT", null, false);
  return json as T;
}

/** Signed-in session, signed out (401), or the auth API absent from this backend build (plain 404/405). */
export type SessionResult = { state: "SIGNED_IN"; session: ReadSession } | { state: "SIGNED_OUT"; reason: string } | { state: "UNAVAILABLE"; reason: string };

function parse(json: unknown): ReadSession {
  try {
    return readSession(json);
  } catch (e) {
    throw new SandboxApiError(`Session response violates the contract: ${e instanceof Error ? e.message : "unreadable"}`, 200, "WIRE_CONTRACT", null, false);
  }
}

export interface OwnBrand {
  brand_id: string;
  name: string;
}

/** The brands a refused sign-in offers: the person belongs to single brands of the client, and none was named. */
export function ownBrands(e: unknown): OwnBrand[] {
  const a = e instanceof SandboxApiError && e.status === 403 ? (e.answer as { reason?: unknown; brands?: unknown } | null) : null;
  if (a?.reason !== "BRAND_REQUIRED" || !Array.isArray(a.brands)) return [];
  return (a.brands as OwnBrand[]).filter((b) => CLIENT_ID.test(b?.brand_id ?? "") && typeof b.name === "string");
}

export const authApi = {
  status: async (fetchImpl?: typeof fetch): Promise<Optional<AuthStatus>> => {
    try {
      return { available: true, data: await call<AuthStatus>("GET", "status", undefined, fetchImpl) };
    } catch (e) {
      const r = absentReason(e, "auth status");
      if (r) return { available: false, reason: r };
      throw e;
    }
  },
  session: async (fetchImpl?: typeof fetch): Promise<SessionResult> => {
    try {
      return { state: "SIGNED_IN", session: parse(await call<unknown>("GET", "session", undefined, fetchImpl)) };
    } catch (e) {
      if (e instanceof SandboxApiError && e.status === 401) return { state: "SIGNED_OUT", reason: e.message };
      const r = absentReason(e, "auth session");
      if (r) return { state: "UNAVAILABLE", reason: r };
      throw e;
    }
  },
  login: (body: LoginStartRequest) => call<LoginStartResponse>("POST", "login", body),
  callback: async (body: CallbackRequest) => parse(await call<unknown>("POST", "callback", body)),
  /** An invited person signs in with the identity provider and takes the invitation up; the answer is their first session. */
  invitationStart: (body: AcceptStartIn) => call<AcceptStartOut>("POST", "invitation/start", body),
  invitationComplete: async (body: AcceptCompleteIn) => parse((await call<{ session: unknown }>("POST", "invitation/complete", body)).session),
  /** `everywhere`: revoke every session of this actor in this tenant (backend `?everywhere=true`). */
  logout: (everywhere = false) => call<LogoutResponse>("POST", everywhere ? "logout?everywhere=true" : "logout", {}),
  /** New opaque session cookie for the same session and deadline (POST /auth/v1/session/rotate). */
  rotate: async () => parse(await call<unknown>("POST", "session/rotate", {})),
};

/**
 * The identity-provider URL to navigate to: https always; http only for a loopback IdP while this console itself runs
 * on loopback (the development-only dev IdP, `./dev.sh idp up`). Never javascript:, data:, or a remote http: URL.
 * Batch 9 lane 5: one rule for the session page, the shell and /admin (the session page refused the loopback dev IdP).
 */
export function safeIdpUrl(u: string | null | undefined, here: string = typeof window === "undefined" ? "" : window.location.href): string | null {
  if (!u) return null;
  try {
    const url = new URL(u);
    if (url.protocol === "https:") return url.href;
    const loop = (h: string) => h === "127.0.0.1" || h === "localhost" || h === "[::1]";
    let self: URL | null = null;
    try {
      self = here ? new URL(here) : null;
    } catch {
      self = null;
    }
    return url.protocol === "http:" && loop(url.hostname) && !!self && loop(self.hostname) ? url.href : null;
  } catch {
    return null;
  }
}
