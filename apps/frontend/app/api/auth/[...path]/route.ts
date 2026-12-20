import { NextRequest, NextResponse } from "next/server";
import { sameOrigin } from "../../../../src/lib/bff-origin";

/**
 * Same-origin BFF proxy for the lane E auth endpoints (/auth/v1/*). Batch 6 lane G.
 *
 * - Only fixed endpoints/methods are forwarded (status, session: GET; login, callback, logout, session/rotate: POST);
 *   logout forwards only `?everywhere=true`.
 * - Batch 7: the browser's Origin is forwarded only when it is this frontend's own origin (backend CSRF allowlist).
 * - No bearer/dev token is ever attached here: auth is the opaque HttpOnly session cookie only.
 * - Only the backend session cookie (__Host-bn_session) is forwarded upstream; Set-Cookie from the backend is passed
 *   back so the browser stores it HttpOnly. Browser JavaScript never sees a token.
 * - Same backend allowlist as the sandbox proxy: loopback, or hosts listed in server-only BN_SANDBOX_API_ALLOWED_HOSTS.
 */
const BASE = /^http:\/\/([a-z0-9]([a-z0-9.-]{0,251}[a-z0-9])?)(:\d{1,5})?$/;
const LOOPBACK_HOSTS = new Set(["127.0.0.1", "localhost"]);
const SESSION_COOKIE = "__Host-bn_session";
const ROUTES: Record<string, "GET" | "POST"> = { status: "GET", session: "GET", login: "POST", callback: "POST", logout: "POST", "session/rotate": "POST" };


function backendBase(): string | null {
  const extra = (process.env.BN_SANDBOX_API_ALLOWED_HOSTS ?? "")
    .split(",")
    .map((h) => h.trim().toLowerCase())
    .filter((h) => /^[a-z0-9]([a-z0-9.-]{0,251}[a-z0-9])?$/.test(h));
  const allowed = new Set([...LOOPBACK_HOSTS, ...extra]);
  const base = (process.env.BN_SANDBOX_API_BASE ?? "http://127.0.0.1:8000").replace(/\/+$/, "").toLowerCase();
  const m = BASE.exec(base);
  return m && allowed.has(m[1]) ? base : null;
}

function fail(message: string, status: number, code: string): NextResponse {
  return NextResponse.json({ error_code: code, message, correlation_id: crypto.randomUUID(), retryable: status >= 500, details: null }, { status });
}

async function proxy(req: NextRequest, ctx: { params: Promise<{ path: string[] }> }) {
  const { path } = await ctx.params;
  const name = path && path.length >= 1 && path.length <= 2 ? path.join("/") : "";
  const method = ROUTES[name];
  if (!method) return fail("Unknown auth endpoint.", 404, "NOT_FOUND");
  if (req.method !== method) return fail("Method not allowed.", 405, "METHOD_NOT_ALLOWED");
  const base = backendBase();
  if (!base) return fail("BN_SANDBOX_API_BASE must be a loopback http URL or an allowlisted internal host.", 503, "CONFIG_ERROR");

  const headers: Record<string, string> = { accept: "application/json" };
  const session = req.cookies.get(SESSION_COOKIE)?.value;
  if (session) headers.cookie = `${SESSION_COOKIE}=${session}`;
  const origin = sameOrigin(req);
  if (origin) headers.origin = origin;
  const qs = name === "logout" && new URL(req.url).searchParams.get("everywhere") === "true" ? "?everywhere=true" : "";
  let body: string | undefined;
  if (method === "POST") {
    headers["content-type"] = "application/json";
    body = await req.text();
  }
  try {
    const res = await fetch(`${base}/auth/v1/${name}${qs}`, { method, headers, body, cache: "no-store", redirect: "manual" });
    const out = new NextResponse(await res.arrayBuffer(), {
      status: res.status,
      headers: { "content-type": res.headers.get("content-type") ?? "application/json" },
    });
    for (const c of res.headers.getSetCookie()) {
      if (c.startsWith(`${SESSION_COOKIE}=`)) out.headers.append("set-cookie", c);
    }
    return out;
  } catch {
    return fail(`Cannot reach the local backend at ${base}. Start the backend and retry.`, 503, "BACKEND_UNAVAILABLE");
  }
}

export const GET = proxy;
export const POST = proxy;
export const dynamic = "force-dynamic";
