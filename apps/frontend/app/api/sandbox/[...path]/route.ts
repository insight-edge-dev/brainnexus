import { NextRequest, NextResponse } from "next/server";
import { sameOrigin } from "../../../../src/lib/bff-origin";
import { withClientAddress } from "../../../../src/lib/client-address";
import { DEV_PRINCIPAL_COOKIE, sessionOnly, tokenFor } from "../../../../src/lib/dev-principal";
import { proxyRange } from "../../../../src/lib/http-range";

/**
 * Same-origin BFF proxy for Connected Sandbox Mode.
 * The backend bearer token is read from a server-only env var (never NEXT_PUBLIC_*)
 * and is never sent to the browser. Only loopback backends are allowed, plus internal service host names listed
 * explicitly in the server-only BN_SANDBOX_API_ALLOWED_HOSTS (e.g. "backend" on a private container network).
 */
const BASE = /^http:\/\/([a-z0-9]([a-z0-9.-]{0,251}[a-z0-9])?)(:\d{1,5})?$/;
const LOOPBACK_HOSTS = new Set(["127.0.0.1", "localhost"]);
const SEGMENT = /^[A-Za-z0-9_.-]+$/;

function allowedHosts(): Set<string> {
  const extra = (process.env.BN_SANDBOX_API_ALLOWED_HOSTS ?? "")
    .split(",")
    .map((h) => h.trim().toLowerCase())
    .filter((h) => /^[a-z0-9]([a-z0-9.-]{0,251}[a-z0-9])?$/.test(h));
  return new Set([...LOOPBACK_HOSTS, ...extra]);
}

function backendBase(): string | null {
  const base = (process.env.BN_SANDBOX_API_BASE ?? "http://127.0.0.1:8000").replace(/\/+$/, "").toLowerCase();
  const m = BASE.exec(base);
  return m && allowedHosts().has(m[1]) ? base : null;
}

function unavailable(message: string, status: number, code: string): NextResponse {
  return NextResponse.json(
    {
      error_code: code,
      message,
      correlation_id: crypto.randomUUID(),
      retryable: true,
      details: null,
    },
    { status },
  );
}

async function proxy(req: NextRequest, ctx: { params: Promise<{ path: string[] }> }) {
  const { path } = await ctx.params;
  if (!path || path.length === 0 || !path.every((s) => SEGMENT.test(s))) {
    return unavailable("Invalid sandbox API path.", 400, "VALIDATION_FAILED");
  }
  const base = backendBase();
  if (!base) {
    return unavailable(
      "BN_SANDBOX_API_BASE must be a loopback http URL or an internal host listed in BN_SANDBOX_API_ALLOWED_HOSTS.",
      503,
      "CONFIG_ERROR",
    );
  }
  // Batch 7: a signed-in browser session (opaque HttpOnly cookie) acts as itself; the server-only dev token is used
  // only when there is no session. Cookie-authenticated unsafe calls carry this frontend's own Origin (backend CSRF).
  // Mission 45: somebody who wants to become a client has no sign-in. These calls carry no identity at all.
  const nobody = path[0] === "sign-up" && (path.length === 1 || (path.length === 2 && path[1] === "state"));
  const session = nobody ? undefined : req.cookies.get("__Host-bn_session")?.value;
  if (sessionOnly()) {
    if (!session && !nobody) return unavailable("Sign in required.", 401, "UNAUTHENTICATED");
    if (!["GET", "HEAD"].includes(req.method) && !sameOrigin(req)) {
      return unavailable("Same-origin request required.", 403, "ORIGIN_REQUIRED");
    }
  }
  // Batch 9 lane 5: the dev token may be one of the server-configured named principals (label cookie only; unknown
  // labels fall back to the default token). Each token is pinned to its own scope by the backend.
  const token = nobody ? undefined : tokenFor(req.cookies.get(DEV_PRINCIPAL_COOKIE)?.value)?.token;
  if (!token && !session && !nobody) {
    return unavailable(
      "Connected Sandbox Mode needs a server-only backend dev token. Set BN_SANDBOX_API_TOKEN.",
      503,
      "SANDBOX_TOKEN_NOT_CONFIGURED",
    );
  }
  const target = new URL(`${base}/sandbox/v1/${path.join("/")}`);
  const incoming = new URL(req.url);
  target.search = incoming.search;

  // Binary media reads (asset bytes, inline previews) accept any type; every other call is JSON.
  // Mission 44: the studio names the part after it (…/preview/image, /video, /audio).
  const studioPreview = path[0] === "studio" && (path[path.length - 2] === "preview" || path[path.length - 1] === "preview");
  const binary = req.method === "GET" && (studioPreview || ["download", "content", "preview"].includes(path[path.length - 1]));
  const headers: Record<string, string> = { accept: binary ? "*/*" : "application/json" };
  if (session) {
    headers.cookie = `__Host-bn_session=${session}`;
    const origin = sameOrigin(req);
    if (origin) headers.origin = origin;
  } else if (token) {
    headers.Authorization = `Bearer ${token}`;
  }
  withClientAddress(headers, req);
  const cid = req.headers.get("x-correlation-id");
  if (cid) headers["X-Correlation-ID"] = cid;
  // FM-6: media seeking. The Range header is forwarded on binary reads; a backend that already answers 206/416 is
  // passed through, and a full 200 is sliced here (the proxy buffers the body anyway) so <video>/<audio> can seek.
  const range = binary ? req.headers.get("range") : null;
  if (range) headers.Range = range;
  // Mission 45: the brand and property that are open on the page. The backend checks them; they never give a right.
  for (const h of ["X-BN-Brand", "X-BN-Property"]) {
    const v = req.headers.get(h);
    if (v && /^[A-Za-z0-9_.:-]{1,128}$/.test(v)) headers[h] = v;
  }
  const idem = req.headers.get("idempotency-key");
  if (idem) headers["Idempotency-Key"] = idem;
  let body: string | ArrayBuffer | undefined;
  // FM-6 pass 2: POST /creative/assets and /creative/references/logo are raw-bytes uploads (no JSON body in the contract).
  const rawUpload = req.method === "POST" && ["creative/assets", "creative/references/logo"].includes(path.join("/"));
  if (rawUpload) {
    headers["content-type"] = "application/octet-stream";
    body = await req.arrayBuffer();
  } else if (req.method === "POST" || req.method === "PUT" || req.method === "PATCH") {
    headers["content-type"] = "application/json";
    body = await req.text();
  }

  // Mission 45: the live events of an open page are handed on as they come, and end with the page.
  const live = req.method === "GET" && path.length === 1 && path[0] === "live";
  if (live) headers.accept = "text/event-stream";

  try {
    const res = await fetch(target, { method: req.method, headers, body, cache: "no-store", signal: live ? req.signal : undefined });
    if (live && res.ok && res.body && (res.headers.get("content-type") ?? "").startsWith("text/event-stream")) {
      return new NextResponse(res.body, { status: 200, headers: { "content-type": "text/event-stream", "Cache-Control": "no-store, no-transform", "X-Accel-Buffering": "no", "X-Content-Type-Options": "nosniff" } });
    }
    const data = await res.arrayBuffer();
    const outHeaders: Record<string, string> = {
      "content-type": res.headers.get("content-type") ?? "application/json",
    };
    const resCid = res.headers.get("x-correlation-id");
    if (resCid) outHeaders["X-Correlation-ID"] = resCid;
    outHeaders["X-Content-Type-Options"] = "nosniff";
    if (!outHeaders["content-type"].toLowerCase().startsWith("application/json")) {
      // Media bytes served same-origin: never executable as a document (an SVG opened directly runs no script).
      outHeaders["Content-Security-Policy"] = "sandbox; default-src 'none'; img-src 'self'; media-src 'self'; style-src 'unsafe-inline'";
      const disp = res.headers.get("content-disposition");
      if (disp && /^(attachment|inline)(;[^\r\n]*)?$/i.test(disp)) outHeaders["Content-Disposition"] = disp;
      if (binary) {
        for (const h of ["X-Preview-Source", "X-Preview-Stored-At"]) {
          const v = studioPreview ? res.headers.get(h) : null;
          if (v) outHeaders[h] = v;
        }
        outHeaders["Accept-Ranges"] = "bytes";
        outHeaders["Cache-Control"] = "private, no-store, no-transform";
        const out = proxyRange(res.status, res.headers.get("content-range"), data, range);
        if (out.contentRange) outHeaders["Content-Range"] = out.contentRange;
        return new NextResponse(out.body, { status: out.status, headers: outHeaders });
      }
    }
    return new NextResponse(data, { status: res.status, headers: outHeaders });
  } catch {
    return unavailable(
      "The service behind this page does not answer.",
      503,
      "BACKEND_UNAVAILABLE",
    );
  }
}

export const GET = proxy;
export const POST = proxy;
export const PUT = proxy;
// Mission 37: client, brand and account updates are PATCH with an expected_version (optimistic concurrency).
export const PATCH = proxy;
export const dynamic = "force-dynamic";
