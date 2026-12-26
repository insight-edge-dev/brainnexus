/**
 * Loopback HTTP API (node:http, no framework). Every route requires the HMAC signature (auth.ts); there is no
 * unauthenticated route, not even health. Bodies are JSON, at most 24 MiB (media is base64 inline). Errors are
 * {"code", "message", "details"}; no stack traces, no request bodies, no QR payloads or session data in any log
 * (the server does not log requests at all). Responses carry Cache-Control: no-store.
 *
 * | Method | Path | Gateway call |
 * |---|---|---|
 * | GET  | /v1/health | health() |
 * | POST | /v1/accounts/connect · /qr · /status · /capabilities · /destinations · /disconnect · /revoke | lifecycle |
 * | POST | /v1/lease/observe | observeLease() |
 * | POST | /v1/kill | kill() |
 * | POST | /v1/enforcement/clear | clearBlock() (human-reviewed, initiated by the backend) |
 * | POST | /v1/send · /v1/reconcile | send() / reconcile() |
 * | GET  | /v1/audit/outbox?after=N | audit pull by the backend |
 */
import { createServer, type IncomingMessage, type Server, type ServerResponse } from "node:http";
import { ReplayGuard, verify } from "./auth.ts";
import type { Gateway, SendRequest } from "./gateway.ts";
import { GatewayError } from "./types.ts";

const MAX_BODY = 24 * 1024 * 1024;

function readBody(req: IncomingMessage): Promise<Buffer> {
  return new Promise((resolve, reject) => {
    const chunks: Buffer[] = [];
    let n = 0;
    req.on("data", (c: Buffer) => {
      n += c.length;
      if (n > MAX_BODY) {
        reject(new GatewayError(413, "BODY_TOO_LARGE", "request body too large"));
        req.destroy();
        return;
      }
      chunks.push(c);
    });
    req.on("end", () => resolve(Buffer.concat(chunks)));
    req.on("error", reject);
  });
}

function reply(res: ServerResponse, status: number, body: unknown): void {
  const data = Buffer.from(JSON.stringify(body));
  res.writeHead(status, { "content-type": "application/json", "content-length": data.length,
                          "cache-control": "no-store", "x-content-type-options": "nosniff" });
  res.end(data);
}

export function buildServer(gw: Gateway, secret: Buffer, guard = new ReplayGuard()): Server {
  const routes: Record<string, (b: Record<string, unknown>, q: URLSearchParams) => unknown> = {
    "GET /v1/health": () => gw.health(),
    "POST /v1/accounts/connect": (b) => gw.connect(b),
    "POST /v1/accounts/qr": (b) => gw.qr(b),
    "POST /v1/accounts/status": (b) => gw.status(b),
    "POST /v1/accounts/capabilities": (b) => ({ items: gw.capabilities(b) }),
    "POST /v1/accounts/destinations": async (b) => ({ items: await gw.destinations(b) }),
    "POST /v1/accounts/disconnect": (b) => gw.disconnect(b),
    "POST /v1/accounts/revoke": (b) => gw.revoke(b),
    "POST /v1/lease/observe": (b) => gw.observeLease(b),
    "POST /v1/kill": (b) => gw.kill(b),
    "POST /v1/enforcement/clear": (b) => gw.clearBlock(b),
    "POST /v1/send": (b) => gw.send(b as unknown as SendRequest),
    "POST /v1/reconcile": (b) => gw.reconcile(b),
    "GET /v1/audit/outbox": (_b, q) => gw.auditAfter(Number(q.get("after") ?? "0") || 0,
                                                     Number(q.get("limit") ?? "500") || 500),
  };
  return createServer(async (req, res) => {
    try {
      const url = new URL(req.url ?? "/", "http://127.0.0.1");
      const route = routes[`${req.method} ${url.pathname}`];
      const body = await readBody(req);
      const failure = verify(secret, guard, req.method ?? "", url.pathname + url.search, {
        timestamp: req.headers["x-bn-timestamp"] as string | undefined,
        nonce: req.headers["x-bn-nonce"] as string | undefined,
        signature: req.headers["x-bn-signature"] as string | undefined,
      }, body);
      if (failure) return reply(res, 401, { code: failure, message: "request authentication failed" });
      if (!route) return reply(res, 404, { code: "NOT_FOUND", message: "no such route" });
      let parsed: Record<string, unknown> = {};
      if (body.length) {
        try {
          const v = JSON.parse(body.toString("utf8")) as unknown;
          if (typeof v !== "object" || v === null || Array.isArray(v)) throw new Error("not an object");
          parsed = v as Record<string, unknown>;
        } catch {
          return reply(res, 400, { code: "BAD_JSON", message: "body is not a JSON object" });
        }
      }
      return reply(res, 200, await route(parsed, url.searchParams));
    } catch (e) {
      if (e instanceof GatewayError) {
        return reply(res, e.status, { code: e.code, message: e.message, details: e.details ?? null });
      }
      return reply(res, 500, { code: "INTERNAL", message: "internal error" });
    }
  });
}

/** Listens on loopback only. */
export function listen(server: Server, port: number, host: "127.0.0.1" = "127.0.0.1"): Promise<number> {
  return new Promise((resolve, reject) => {
    server.once("error", reject);
    server.listen(port, host, () => {
      const a = server.address();
      resolve(typeof a === "object" && a ? a.port : port);
    });
  });
}
