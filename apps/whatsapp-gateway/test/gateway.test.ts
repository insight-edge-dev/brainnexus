import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { existsSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import { capability, MATRIX, matrixComplete } from "../src/capabilities.ts";
import { Gateway } from "../src/gateway.ts";
import { GatewayState } from "../src/state.ts";
import { ACC, CH, connected, GRP, rejects, rig, T1, T2, tempDir, textReq } from "./helpers.ts";

// ---- lifecycle / QR ----------------------------------------------------------------------------------------------
test("connect needs the backend lease; QR only while qr_pending; pairing connects; QR never in the audit outbox", async () => {
  const r = rig();
  await rejects(r.gw.connect({ tenant_id: T1, account_id: ACC, engine: "baileys" }), "LEASE_NOT_HELD");
  r.gw.observeLease({ tenant_id: T1, account_id: ACC, engine: "baileys", fence: 1 });
  const v = await r.gw.connect({ tenant_id: T1, account_id: ACC, engine: "baileys", test_account: true });
  assert.equal(v.state, "qr_pending");
  const { qr } = r.gw.qr({ tenant_id: T1, account_id: ACC });
  assert.match(qr, /^SYNTHETIC-QR-/);
  const outbox = JSON.stringify(r.gw.auditAfter(0));
  assert.ok(!outbox.includes(qr), "the QR payload must never be audited");
  r.clock.t += 61_000;
  await rejects(() => r.gw.qr({ tenant_id: T1, account_id: ACC }), "QR_NOT_AVAILABLE"); // TTL expired
  await r.baileys.last().pair();
  assert.equal(r.gw.status({ tenant_id: T1, account_id: ACC }).state, "connected");
  await rejects(() => r.gw.qr({ tenant_id: T1, account_id: ACC }), "QR_NOT_AVAILABLE");
  const types = r.gw.auditAfter(0).events.map((e) => e.type);
  for (const t of ["connection.created", "qr.available", "qr.issued", "connection.state"]) assert.ok(types.includes(t), t);
});

test("disconnect then reconnect restores the stored session without a QR", async () => {
  const r = rig();
  await connected(r);
  await r.gw.disconnect({ tenant_id: T1, account_id: ACC });
  assert.equal(r.gw.status({ tenant_id: T1, account_id: ACC }).state, "disconnected");
  const v = await r.gw.connect({ tenant_id: T1, account_id: ACC, engine: "baileys" });
  assert.equal(v.state, "connected");
});

// ---- tenant isolation --------------------------------------------------------------------------------------------
test("tenant isolation: another tenant cannot see, QR, send to, revoke or reconcile the account", async () => {
  const r = rig();
  await connected(r);
  for (const f of [() => r.gw.status({ tenant_id: T2, account_id: ACC }),
                   () => r.gw.qr({ tenant_id: T2, account_id: ACC }),
                   () => r.gw.revoke({ tenant_id: T2, account_id: ACC }),
                   () => r.gw.reconcile({ tenant_id: T2, account_id: ACC, idempotency_key: "wa:job-1:1" })]) {
    await rejects(f, "ACCOUNT_NOT_FOUND");
  }
  // the same account id in another tenant is a different account: not found (T1's lease does not apply)
  await rejects(r.gw.send(textReq({ tenant_id: T2 })), "ACCOUNT_NOT_FOUND");
  // same account id in another tenant is a separate account with its own session directory
  await connected(r, "baileys", 1, T2, ACC);
  assert.notEqual(r.sessions.accountDir(T1, ACC), r.sessions.accountDir(T2, ACC));
  await r.gw.revoke({ tenant_id: T2, account_id: ACC });
  assert.equal(r.gw.status({ tenant_id: T1, account_id: ACC }).state, "connected");
  assert.ok(existsSync(r.sessions.accountDir(T1, ACC)));
});

// ---- kill switch -------------------------------------------------------------------------------------------------
test("kill switch (global and per account) is checked before every send and connect; persisted; fail closed", async () => {
  const dir = tempDir();
  const r = rig(dir);
  const s = await connected(r);
  r.gw.kill({ scope: "account", engaged: true, reason: "operator test", tenant_id: T1, account_id: ACC });
  await rejects(r.gw.send(textReq()), "KILL_SWITCH_ACCOUNT");
  r.gw.kill({ scope: "account", engaged: false, reason: "released", tenant_id: T1, account_id: ACC });
  r.gw.kill({ scope: "global", engaged: true, reason: "global stop" });
  await rejects(r.gw.send(textReq()), "KILL_SWITCH_GLOBAL");
  await rejects(r.gw.connect({ tenant_id: T1, account_id: "acct-2", engine: "baileys" }), "KILL_SWITCH_GLOBAL");
  assert.equal(s.sent.length, 0);
  // persisted across a restart
  const r2 = new Gateway({ factories: { baileys: r.baileys }, sessions: r.sessions, state: new GatewayState(dir) });
  assert.equal(r2.health().kill_switch_global, true);
  // corrupt state => global kill engaged (fail closed)
  const dir2 = tempDir();
  new GatewayState(dir2).save();
  writeFileSync(join(dir2, "state", "gateway-state.json"), "{not json");
  const st = new GatewayState(dir2);
  assert.equal(st.data.kill.global.engaged, true);
  assert.equal(st.failClosedReason, "STATE_UNREADABLE");
  await rejects(() => r.gw.kill({ scope: "everything", engaged: true, reason: "x y z" }), "VALIDATION_FAILED");
});

// ---- capabilities ------------------------------------------------------------------------------------------------
test("capability matrix: complete, evidence on every entry, nothing SUPPORTED without live verification", () => {
  assert.ok(matrixComplete());
  for (const e of ["baileys", "wwebjs"] as const) {
    for (const c of MATRIX[e]) {
      assert.ok(c.evidence.length >= 1 && c.evidence.every((x) => x.url && x.accessed === "2026-12-22"));
      assert.notEqual(c.status, "SUPPORTED", `${e}/${c.destination_type}/${c.operation}`);
    }
  }
  assert.equal(capability("baileys", "channel", "send_text").status, "UNVERIFIED");
  assert.equal(capability("baileys", "channel", "discover").status, "UNSUPPORTED");
  assert.equal(capability("baileys", "community", "send_text").status, "UNVERIFIED");
  assert.equal(capability("wwebjs", "community", "send_text").status, "UNSUPPORTED");
  assert.equal(capability("wwebjs", "direct", "send_text").policy, "REFUSED_BY_POLICY");
});

test("sends: direct refused by policy, unsupported type refused, UNVERIFIED only on a declared test account", async () => {
  const r = rig();
  await connected(r, "wwebjs");
  await rejects(r.gw.send(textReq({ engine: "wwebjs", destination: { id: "4911111111@c.us", type: "direct" } })),
                "DESTINATION_REFUSED_BY_POLICY");
  await rejects(r.gw.send(textReq({ engine: "wwebjs", destination: { id: GRP, type: "community" } })),
                "UNSUPPORTED_DESTINATION");
  const r2 = rig();
  await connected(r2, "baileys", 1, T1, ACC, false);
  await rejects(r2.gw.send(textReq()), "UNVERIFIED_REQUIRES_TEST_ACCOUNT");
  assert.equal(r2.gw.capabilities({ tenant_id: T1, account_id: ACC }).length, 16);
});

test("destination discovery never lists direct chats", async () => {
  const r = rig();
  await connected(r, "wwebjs");
  r.wwebjs.knobs.destinations = [{ id: CH, type: "channel", name: "News", can_post: true },
                                 { id: "4911@c.us", type: "direct", name: "Someone", can_post: true }];
  const d = await r.gw.destinations({ tenant_id: T1, account_id: ACC });
  assert.deepEqual(d.map((x) => x.type), ["channel"]);
});

// ---- idempotency / receipts --------------------------------------------------------------------------------------
test("normalized receipt; same key + same content returns the same receipt without a second engine call", async () => {
  const r = rig();
  const s = await connected(r);
  const a = await r.gw.send(textReq());
  assert.equal(a.duplicate, false);
  const rc = a.receipt;
  assert.deepEqual(Object.keys(rc).sort(), ["account_id", "code", "content_sha256", "destination_id",
    "destination_type", "engine", "fence", "idempotency_key", "message_id", "receipt_id", "sent_at", "server_ack",
    "status", "synthetic", "tenant_id"]);
  assert.equal(rc.status, "SENT");
  assert.equal(rc.synthetic, true);
  assert.equal(rc.fence, 1);
  const b = await r.gw.send(textReq());
  assert.equal(b.duplicate, true);
  assert.equal(b.receipt.receipt_id, rc.receipt_id);
  assert.equal(s.sent.length, 1);
  await rejects(r.gw.send(textReq({ text: "different content" })), "IDEMPOTENCY_CONFLICT");
  await rejects(r.gw.send(textReq({ idempotency_key: "wa:job-2:1" })), "DUPLICATE_CONTENT");
  assert.equal(s.sent.length, 1);
});

test("media: hash verified, mime allowlisted", async () => {
  const r = rig();
  const s = await connected(r);
  const data = Buffer.from("fake-png-bytes");
  const sha = createHash("sha256").update(data).digest("hex");
  const ok = await r.gw.send(textReq({ kind: "media", text: undefined, idempotency_key: "wa:job-m:1",
                                       media: { mime: "image/png", sha256: sha, data_b64: data.toString("base64"),
                                                caption: "c" } }));
  assert.equal(ok.receipt.status, "SENT");
  assert.deepEqual(s.sent[0]?.media?.data, data);
  await rejects(r.gw.send(textReq({ kind: "media", text: undefined, idempotency_key: "wa:job-m:2",
                                    media: { mime: "image/png", sha256: "0".repeat(64),
                                             data_b64: data.toString("base64") } })), "MEDIA_HASH_MISMATCH");
  await rejects(r.gw.send(textReq({ kind: "media", text: undefined, idempotency_key: "wa:job-m:3",
                                    media: { mime: "application/x-msdownload", sha256: sha,
                                             data_b64: data.toString("base64") } })), "VALIDATION_FAILED");
});

// ---- ambiguous / reconcile ---------------------------------------------------------------------------------------
test("engine crash after dispatch => AMBIGUOUS; never resent; reconcile found => SENT", async () => {
  const r = rig();
  const s = await connected(r);
  s.knobs.throwOnSend = true;
  const a = await r.gw.send(textReq());
  assert.equal(a.receipt.status, "AMBIGUOUS");
  s.knobs.throwOnSend = false;
  assert.equal((await r.gw.send(textReq())).receipt.status, "AMBIGUOUS"); // same key: stored outcome, no resend
  await rejects(r.gw.send(textReq({ idempotency_key: "wa:job-1:2" })), "AMBIGUOUS_UNRESOLVED");
  assert.equal(s.sent.length, 0);
  s.knobs.nextLookup.push({ found: true, message_id: "m-1", code: "FOUND" });
  const rc = await r.gw.reconcile({ tenant_id: T1, account_id: ACC, idempotency_key: "wa:job-1:1" });
  assert.equal(rc.found, true);
  assert.equal(rc.receipt?.status, "SENT");
  await rejects(r.gw.send(textReq({ idempotency_key: "wa:job-1:2" })), "DUPLICATE_CONTENT");
});

test("reconcile unknown => stays AMBIGUOUS (HOLD); verified absent => a new attempt is allowed", async () => {
  const r = rig();
  const s = await connected(r);
  s.knobs.nextSend.push({ outcome: "AMBIGUOUS", message_id: null, server_ack: false, code: "SEND_TIMEOUT" });
  await r.gw.send(textReq());
  const u = await r.gw.reconcile({ tenant_id: T1, account_id: ACC, idempotency_key: "wa:job-1:1" });
  assert.equal(u.found, null);
  assert.match(u.code, /^UNRESOLVED/);
  await rejects(r.gw.send(textReq({ idempotency_key: "wa:job-1:2" })), "AMBIGUOUS_UNRESOLVED");
  s.knobs.nextLookup.push({ found: false, message_id: null, code: "ABSENT" });
  const f = await r.gw.reconcile({ tenant_id: T1, account_id: ACC, idempotency_key: "wa:job-1:1" });
  assert.equal(f.found, false);
  assert.equal((await r.gw.send(textReq({ idempotency_key: "wa:job-1:2" }))).receipt.status, "SENT");
  assert.equal((await r.gw.reconcile({ tenant_id: T1, account_id: ACC, idempotency_key: "never" })).code,
               "NEVER_SENT");
});

test("an explicit supersede with a recorded resolution unblocks an ambiguous send (backend decides)", async () => {
  const r = rig();
  const s = await connected(r);
  s.knobs.nextSend.push({ outcome: "AMBIGUOUS", message_id: null, server_ack: false, code: "X" });
  await r.gw.send(textReq());
  await rejects(r.gw.send(textReq({ idempotency_key: "wa:job-1:2", supersedes: "wa:other" ,
                                    resolution: "HUMAN_CONFIRMED_ABSENT" })), "AMBIGUOUS_UNRESOLVED");
  const ok = await r.gw.send(textReq({ idempotency_key: "wa:job-1:2", supersedes: "wa:job-1:1",
                                       resolution: "HUMAN_CONFIRMED_ABSENT" }));
  assert.equal(ok.receipt.status, "SENT");
  assert.ok(r.gw.auditAfter(0).events.some((e) => e.type === "send.superseded"));
});

test("send timeout => AMBIGUOUS", async () => {
  const r = rig(tempDir(), { sendTimeoutMs: 50 });
  const s = await connected(r);
  s.knobs.hangOnSend = true;
  assert.equal((await r.gw.send(textReq())).receipt.code, "SEND_TIMEOUT");
});

test("a send in flight when the gateway died is AMBIGUOUS after restart (PENDING is durable first)", async () => {
  const dir = tempDir();
  const r = rig(dir, { sendTimeoutMs: 100 });
  const s = await connected(r);
  s.knobs.hangOnSend = true;
  const inflight = r.gw.send(textReq());
  await new Promise((res) => setImmediate(res));
  const reloaded = new GatewayState(dir); // a new process reading the state while the send is still in flight
  const recs = Object.values(reloaded.data.ledger);
  assert.equal(recs.length, 1);
  assert.equal(recs[0]?.status, "AMBIGUOUS");
  assert.equal(recs[0]?.code, "GATEWAY_RESTARTED_MID_SEND");
  assert.equal((await inflight).receipt.status, "AMBIGUOUS");
});

// ---- fences / leases ---------------------------------------------------------------------------------------------
test("lease fence: stale fence, wrong engine and unobserved fence are refused; fences only move forward", async () => {
  const r = rig();
  const s = await connected(r, "baileys", 3);
  await rejects(r.gw.send(textReq({ fence: 2 })), "FENCE_STALE");
  await rejects(r.gw.send(textReq({ fence: 4 })), "FENCE_MISMATCH");
  await rejects(r.gw.send(textReq({ engine: "wwebjs", fence: 3 })), "FENCE_MISMATCH");
  await rejects(() => r.gw.observeLease({ tenant_id: T1, account_id: ACC, engine: "baileys", fence: 2 }), "FENCE_STALE");
  await rejects(() => r.gw.observeLease({ tenant_id: T1, account_id: ACC, engine: "wwebjs", fence: 3 }),
                "FENCE_CONFLICT");
  // the backend grants the lease to wwebjs (fence 4): baileys can no longer send even though still connected
  r.gw.observeLease({ tenant_id: T1, account_id: ACC, engine: "wwebjs", fence: 4 });
  await rejects(r.gw.send(textReq({ fence: 3 })), "FENCE_STALE");
  await rejects(r.gw.send(textReq({ engine: "wwebjs", fence: 4 })), "NOT_CONNECTED");
  await r.gw.connect({ tenant_id: T1, account_id: ACC, engine: "wwebjs" });
  assert.equal(s.stopped, 1, "the previous engine session is stopped on a switch");
  await r.wwebjs.last().pair();
  assert.equal((await r.gw.send(textReq({ engine: "wwebjs", fence: 4 }))).receipt.engine, "wwebjs");
  assert.equal(s.sent.length, 0);
});

// ---- enforcement -------------------------------------------------------------------------------------------------
test("an enforcement / rate-limit signal from one engine blocks the account for ALL engines", async () => {
  const r = rig();
  const s = await connected(r);
  s.knobs.nextSend.push({ outcome: "FAILED", message_id: null, server_ack: false, code: "RATE_LIMITED",
                          signal: { code: "RATE_LIMITED", detail: "429", retry_after_s: 3600 } });
  assert.equal((await r.gw.send(textReq())).receipt.status, "FAILED");
  await rejects(r.gw.send(textReq({ idempotency_key: "wa:job-2:1", text: "other" })), "ACCOUNT_BLOCKED");
  r.gw.observeLease({ tenant_id: T1, account_id: ACC, engine: "wwebjs", fence: 2 });
  await rejects(r.gw.connect({ tenant_id: T1, account_id: ACC, engine: "wwebjs" }), "ACCOUNT_BLOCKED");
  await rejects(r.gw.send(textReq({ engine: "wwebjs", fence: 2, idempotency_key: "wa:job-3:1" })), "ACCOUNT_BLOCKED");
  // a rate-limit block expires by itself; a ban does not
  r.clock.t += 3601_000;
  await r.gw.connect({ tenant_id: T1, account_id: ACC, engine: "wwebjs" });
  const w = r.wwebjs.last();
  await w.pair();
  w.ctx.events.signal({ code: "ENFORCEMENT_BANNED", detail: "banned" });
  r.clock.t += 365 * 86_400_000;
  await rejects(r.gw.send(textReq({ engine: "wwebjs", fence: 2, idempotency_key: "wa:job-4:1" })), "ACCOUNT_BLOCKED");
  assert.equal(r.gw.clearBlock({ tenant_id: T1, account_id: ACC, reason: "human review: test account" }).cleared, true);
});

test("local rate limit: minimum interval and daily cap", async () => {
  const r = rig(tempDir(), { minSendIntervalMs: 60_000 });
  await connected(r);
  await r.gw.send(textReq());
  await rejects(r.gw.send(textReq({ idempotency_key: "wa:job-2:1", text: "second" })), "RATE_LIMITED_LOCAL");
  r.clock.t += 60_000;
  assert.equal((await r.gw.send(textReq({ idempotency_key: "wa:job-2:1", text: "second" }))).receipt.status, "SENT");
});

// ---- revocation --------------------------------------------------------------------------------------------------
test("revoke: logout at the engine, session files deleted, state revoked (terminal), LOGGED_OUT signal revokes", async () => {
  const r = rig();
  const s = await connected(r);
  const dir = r.sessions.accountDir(T1, ACC);
  assert.ok(existsSync(dir));
  const v = await r.gw.revoke({ tenant_id: T1, account_id: ACC });
  assert.equal(v.state, "revoked");
  assert.equal(s.loggedOut, 1);
  assert.ok(!existsSync(dir));
  await rejects(r.gw.send(textReq()), "NOT_CONNECTED");
  // a new connect after revoke starts from scratch (QR again)
  const again = await r.gw.connect({ tenant_id: T1, account_id: ACC, engine: "baileys", test_account: true });
  assert.equal(again.state, "qr_pending");
  await r.baileys.last().pair();
  r.baileys.last().ctx.events.signal({ code: "LOGGED_OUT", detail: "removed on phone" });
  // Mission 40 recovery: the engine session is detached synchronously, so nothing can be sent from the moment the
  // signal arrives, even while the session files are still being deleted.
  await rejects(r.gw.send(textReq({ idempotency_key: "wa:job-after-logout:1" })), "NOT_CONNECTED");
  // Revocation (engine logout, recursive session-file delete, terminal state) completes asynchronously. Wait for it
  // with a bound instead of a fixed 20 ms: under the parallel suite on Windows the delete took longer (flaky failure).
  const deadline = Date.now() + 5_000;
  while (r.gw.status({ tenant_id: T1, account_id: ACC }).state !== "revoked" && Date.now() < deadline) {
    await new Promise((res) => setTimeout(res, 10));
  }
  assert.equal(r.gw.status({ tenant_id: T1, account_id: ACC }).state, "revoked");
  assert.ok(!existsSync(dir));
});

test("input validation: ids, idempotency key, text bounds", async () => {
  const r = rig();
  await connected(r);
  await rejects(() => r.gw.status({ tenant_id: "../x", account_id: ACC }), "VALIDATION_FAILED");
  await rejects(r.gw.send(textReq({ idempotency_key: "short" })), "VALIDATION_FAILED");
  await rejects(r.gw.send(textReq({ text: " " })), "VALIDATION_FAILED");
  await rejects(r.gw.send(textReq({ text: "x".repeat(5000) })), "VALIDATION_FAILED");
});

test("the backend's capability_matrix.json copy equals the gateway matrix (drift check)", async () => {
  const { readFileSync } = await import("node:fs");
  const url = new URL("../../backend/src/brain_nexus/publishing/whatsapp/capability_matrix.json", import.meta.url);
  const copy = JSON.parse(readFileSync(url, "utf8")) as { items: unknown[] };
  assert.deepEqual(copy.items, [...MATRIX.baileys, ...MATRIX.wwebjs]);
});
