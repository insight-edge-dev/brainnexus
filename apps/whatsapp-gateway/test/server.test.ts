/**
 * The HTTP surface on an ephemeral loopback port (127.0.0.1 only) and the configuration gates.
 */
import assert from "node:assert/strict";
import { randomBytes } from "node:crypto";
import type { AddressInfo } from "node:net";
import { after, test } from "node:test";
import { sign } from "../src/auth.ts";
import { ConfigError, loadConfig } from "../src/config.ts";
import { buildServer, listen } from "../src/server.ts";
import { ACC, rig, T1 } from "./helpers.ts";

const SECRET = randomBytes(32);

async function start() {
  const r = rig();
  const server = buildServer(r.gw, SECRET);
  const port = await listen(server, 0);
  after(() => new Promise<void>((res) => server.close(() => res())));
  const call = async (method: string, path: string, body?: unknown, opts: { nonce?: string; secret?: Buffer;
    unsigned?: boolean } = {}) => {
    const data = Buffer.from(body === undefined ? "" : JSON.stringify(body));
    const ts = String(Date.now());
    const nonce = opts.nonce ?? randomBytes(12).toString("hex");
    const headers: Record<string, string> = { "content-type": "application/json" };
    if (!opts.unsigned) {
      headers["x-bn-timestamp"] = ts;
      headers["x-bn-nonce"] = nonce;
      headers["x-bn-signature"] = sign(opts.secret ?? SECRET, method, path, ts, nonce, data);
    }
    const res = await fetch(`http://127.0.0.1:${port}${path}`, { method, headers, body: data.length ? data : undefined });
    return { status: res.status, json: await res.json() as Record<string, unknown>, headers: res.headers };
  };
  return { r, server, call };
}

test("listens on loopback only; every route (even health) requires a valid HMAC; replay refused", async () => {
  const { server, call } = await start();
  assert.equal((server.address() as AddressInfo).address, "127.0.0.1");
  assert.equal((await call("GET", "/v1/health", undefined, { unsigned: true })).json.code, "AUTH_MISSING");
  assert.equal((await call("GET", "/v1/health", undefined, { secret: randomBytes(32) })).json.code,
               "AUTH_SIGNATURE_INVALID");
  const ok = await call("GET", "/v1/health", undefined, { nonce: "nonce-replay-0123456789" });
  assert.equal(ok.status, 200);
  assert.equal(ok.headers.get("cache-control"), "no-store");
  const replay = await call("GET", "/v1/health", undefined, { nonce: "nonce-replay-0123456789" });
  assert.deepEqual([replay.status, replay.json.code], [401, "AUTH_REPLAY"]);
  assert.equal((await call("POST", "/v1/nope", {})).status, 404);
});

test("lifecycle over HTTP: lease observe, connect, QR, status; errors carry codes, never stacks", async () => {
  const { r, call } = await start();
  assert.equal((await call("POST", "/v1/lease/observe", { tenant_id: T1, account_id: ACC, engine: "baileys",
                                                          fence: 1 })).status, 200);
  const c = await call("POST", "/v1/accounts/connect", { tenant_id: T1, account_id: ACC, engine: "baileys",
                                                         test_account: true });
  assert.equal(c.json.state, "qr_pending");
  const q = await call("POST", "/v1/accounts/qr", { tenant_id: T1, account_id: ACC });
  assert.match(String(q.json.qr), /^SYNTHETIC-QR-/);
  assert.equal(q.headers.get("cache-control"), "no-store");
  await r.baileys.last().pair();
  assert.equal((await call("POST", "/v1/accounts/status", { tenant_id: T1, account_id: ACC })).json.state, "connected");
  const e = await call("POST", "/v1/accounts/status", { tenant_id: "tenant-b", account_id: ACC });
  assert.deepEqual([e.status, e.json.code], [404, "ACCOUNT_NOT_FOUND"]);
  assert.ok(!("stack" in e.json));
  const caps = await call("POST", "/v1/accounts/capabilities", { engine: "wwebjs" });
  assert.equal((caps.json.items as unknown[]).length, 16);
  const outbox = await call("GET", "/v1/audit/outbox?after=0");
  assert.ok((outbox.json.events as unknown[]).length > 0);
  assert.ok(!JSON.stringify(outbox.json).includes(String(q.json.qr)));
  assert.equal((await call("POST", "/v1/kill", { scope: "global", engaged: true, reason: "test stop" })).status, 200);
  assert.equal((await call("POST", "/v1/send", { tenant_id: T1, account_id: ACC })).json.code, "KILL_SWITCH_GLOBAL");
});

test("config: staging/production refused; secrets required; real mode needs both flags and is refused under test", () => {
  const base = { BN_ENV: "dev", BN_WA_GATEWAY_SECRET: "s".repeat(40), BN_WA_SESSION_KEY: "ab".repeat(32) };
  assert.equal(loadConfig(base).mode, "fake");
  assert.equal(loadConfig(base).host, "127.0.0.1");
  for (const env of ["production", "prod", "staging"]) {
    assert.throws(() => loadConfig({ ...base, BN_ENV: env }), ConfigError);
  }
  assert.throws(() => loadConfig({ ...base, BN_WA_GATEWAY_SECRET: "short" }), /BN_WA_GATEWAY_SECRET/);
  assert.throws(() => loadConfig({ ...base, BN_WA_SESSION_KEY: "nothex" }), /BN_WA_SESSION_KEY/);
  assert.throws(() => loadConfig({ ...base, BN_WA_ENGINE_MODE: "real" }), /BN_WHATSAPP_GATEWAY_ENABLED/);
  assert.throws(() => loadConfig({ ...base, BN_WA_ENGINE_MODE: "real", BN_WHATSAPP_GATEWAY_ENABLED: "1" }),
                /BN_PROVIDER_REAL_ENABLED/);
  assert.throws(() => loadConfig({ ...base, BN_WA_ENGINE_MODE: "real", BN_WHATSAPP_GATEWAY_ENABLED: "1",
                                   BN_PROVIDER_REAL_ENABLED: "1", NODE_TEST_CONTEXT: "child" }), /never used under test/);
  assert.throws(() => loadConfig({ ...base, BN_WA_ENGINES: "baileys,whapi" }), /unknown engines/);
  // the error text names variables, never their values
  try {
    loadConfig({ ...base, BN_WA_SESSION_KEY: "SECRET-VALUE-XYZ" });
  } catch (e) {
    assert.ok(!(e as Error).message.includes("SECRET-VALUE-XYZ"));
  }
});
