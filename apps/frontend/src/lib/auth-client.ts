/**
 * Client for the lane E auth endpoints through the same-origin BFF (/api/auth/* -> /auth/v1/*).
 * The session is an opaque HttpOnly cookie: nothing here reads, stores or sends a token. Roles in a session are
 * display only; the backend decides every authorization.
 */
import type { AuthStatus, CallbackRequest, LoginStartRequest, LoginStartResponse, LogoutResponse, SessionView as AuthSessionView } from "../contracts/generated";
import { validateWire } from "../contracts/validate";
import { absentReason, type Optional } from "./optional";
import { SandboxApiError } from "./sandbox-client";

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
      credentials: "same-origin",
    });
  } catch {
    throw new SandboxApiError("Cannot reach the frontend proxy for the local backend.", 0, "NETWORK_ERROR", null, true);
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
    const msg = typeof o.message === "string" && o.message ? o.message : `Request failed with HTTP ${res.status}`;
    throw new SandboxApiError(reason && reason !== code ? `${msg} (${reason})` : msg, res.status, code, typeof o.correlation_id === "string" ? o.correlation_id : null, o.retryable === true);
  }
  const v = validateWire(json);
  if (!v.ok) throw new SandboxApiError(`Response violates the snake_case/UTC wire contract: ${v.errors[0]}`, res.status, "WIRE_CONTRACT", null, false);
  return json as T;
}

/** Signed-in session, signed out (401), or the auth API absent from this backend build (plain 404/405). */
export type SessionResult = { state: "SIGNED_IN"; session: AuthSessionView } | { state: "SIGNED_OUT"; reason: string } | { state: "UNAVAILABLE"; reason: string };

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
      return { state: "SIGNED_IN", session: await call<AuthSessionView>("GET", "session", undefined, fetchImpl) };
    } catch (e) {
      if (e instanceof SandboxApiError && e.status === 401) return { state: "SIGNED_OUT", reason: e.message };
      const r = absentReason(e, "auth session");
      if (r) return { state: "UNAVAILABLE", reason: r };
      throw e;
    }
  },
  login: (body: LoginStartRequest) => call<LoginStartResponse>("POST", "login", body),
  callback: (body: CallbackRequest) => call<AuthSessionView>("POST", "callback", body),
  logout: () => call<LogoutResponse>("POST", "logout", {}),
};

/** Only an https identity-provider URL is ever navigated to (never javascript:, data: or http:). */
export function safeIdpUrl(u: string | null | undefined): string | null {
  if (!u) return null;
  try {
    const url = new URL(u);
    return url.protocol === "https:" ? url.href : null;
  } catch {
    return null;
  }
}
