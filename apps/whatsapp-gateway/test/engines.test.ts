/**
 * Engine adapters against fake library ports: no Baileys / whatsapp-web.js import, no socket, no browser.
 */
import assert from "node:assert/strict";
import { EventEmitter } from "node:events";
import { test } from "node:test";
import { BaileysSession, encryptedAuthState, type BaileysLibPort, type BaileysSocketPort } from "../src/engines/baileys.ts";
import { BrowserPool, WwebjsSession, type WwebjsClientPort, type WwebjsLibPort } from "../src/engines/wwebjs.ts";
import { SessionStore } from "../src/sessions.ts";
import type { ConnectionState, EngineContext, EngineSignal } from "../src/types.ts";
import { CH, GRP, KEY, T1, tempDir } from "./helpers.ts";

function ctx(account = "acct-1") {
  const states: [ConnectionState, string][] = [];
  const qrs: string[] = [];
  const signals: EngineSignal[] = [];
  const c: EngineContext = {
    tenantId: T1, accountId: account, vault: new SessionStore(tempDir(), KEY).vault(T1, account),
    events: { state: (s, d) => states.push([s, d]), qr: (q) => qrs.push(q), signal: (s) => signals.push(s) },
  };
  return { c, states, qrs, signals };
}

// ---- Baileys -----------------------------------------------------------------------------------------------------
class FakeSock implements BaileysSocketPort {
  ev = new EventEmitter();
  sendImpl: (jid: string, c: Record<string, unknown>) => Promise<{ key?: { id?: string | null } } | undefined> =
    async () => ({ key: { id: "3EB0ABC" } });
  sent: [string, Record<string, unknown>][] = [];
  ended = 0;
  loggedOut = 0;
  history: unknown = { messages: [] };
  async sendMessage(jid: string, c: Record<string, unknown>) {
    this.sent.push([jid, c]);
    return this.sendImpl(jid, c);
  }
  async groupFetchAllParticipating() {
    return { [GRP]: { id: GRP, subject: "Group" }, "1203-1@g.us": { id: "1203-1@g.us", isCommunityAnnounce: true } };
  }
  async newsletterFetchMessages() { return this.history; }
  async logout() { this.loggedOut++; }
  end() { this.ended++; }
}

function baileysLib() {
  const socks: FakeSock[] = [];
  const lib: BaileysLibPort = {
    makeWASocket: (cfg) => {
      assert.equal(cfg.printQRInTerminal, false);
      assert.equal(cfg.syncFullHistory, false);
      const s = new FakeSock();
      socks.push(s);
      return s;
    },
    initAuthCreds: () => ({ noiseKey: { private: Buffer.from("priv"), public: Buffer.from("pub") }, registered: false }),
    BufferJSON: {
      replacer: (_k, v) => (v && typeof v === "object" && (v as { type?: string }).type === "Buffer"
        ? { __b: Buffer.from((v as { data: number[] }).data).toString("base64") } : v),
      reviver: (_k, v) => (v && typeof v === "object" && "__b" in (v as object)
        ? Buffer.from((v as { __b: string }).__b, "base64") : v),
    },
    appStateSyncKeyFromObject: (o) => ({ wrapped: o }),
  };
  return { lib, socks };
}

const close = (code: number) => ({ connection: "close" as const, lastDisconnect: { error: { output: { statusCode: code } } } });

test("baileys: encrypted auth state round trip (creds + keys, Buffers preserved, app-state keys rebuilt, deletes)", async () => {
  const { lib } = baileysLib();
  const { c } = ctx();
  const a = await encryptedAuthState(lib, c);
  await a.saveCreds();
  await a.state.keys.set({ "pre-key": { "1": { k: Buffer.from("secret-prekey") }, "2": { k: Buffer.from("x") } },
                           "app-state-sync-key": { AAA: { keyData: "d" } } });
  const b = await encryptedAuthState(lib, c);
  assert.deepEqual((b.state.creds as { noiseKey: { private: Buffer } }).noiseKey.private, Buffer.from("priv"));
  const got = await b.state.keys.get("pre-key", ["1", "3"]);
  assert.deepEqual(got, { "1": { k: Buffer.from("secret-prekey") } });
  assert.deepEqual(await b.state.keys.get("app-state-sync-key", ["AAA"]), { AAA: { wrapped: { keyData: "d" } } });
  await b.state.keys.set({ "pre-key": { "1": null } });
  assert.deepEqual(await b.state.keys.get("pre-key", ["1"]), {});
});

test("baileys: QR -> open -> connected; 515 restarts at once; 401 => LOGGED_OUT; 403 => enforcement block", async () => {
  const { lib, socks } = baileysLib();
  const { c, states, qrs, signals } = ctx();
  const s = new BaileysSession(lib, c, { sleep: async () => undefined });
  await s.start();
  socks[0]?.ev.emit("connection.update", { qr: "2@SYNTHETIC" }); // wired through the socket's event emitter
  assert.deepEqual(qrs, ["2@SYNTHETIC"]);
  await s.onUpdate(socks[0] as FakeSock, close(515));
  assert.equal(socks.length, 2, "515 restart required: a new socket at once");
  await s.onUpdate(socks[0] as FakeSock, { connection: "open" }); // a late event from the old socket is ignored
  assert.notDeepEqual(states.at(-1), ["connected", "OPEN"]);
  await s.onUpdate(socks[1] as FakeSock, { connection: "open" });
  assert.deepEqual(states.at(-1), ["connected", "OPEN"]);
  assert.equal(s.health().healthy, true);
  await s.onUpdate(socks[1] as FakeSock, close(401));
  assert.equal(signals.at(-1)?.code, "LOGGED_OUT");
  const x = ctx();
  const s2 = new BaileysSession(lib, x.c, { sleep: async () => undefined });
  await s2.start();
  await s2.onUpdate(socks.at(-1) as FakeSock, close(403));
  assert.equal(x.signals.at(-1)?.code, "ENFORCEMENT_RESTRICTED");
});

test("baileys: 440 never reconnects; transient closes reconnect with bounded backoff then RECOVERY_EXHAUSTED", async () => {
  const { lib, socks } = baileysLib();
  const a = ctx();
  const s = new BaileysSession(lib, a.c, { sleep: async () => undefined });
  await s.start();
  await s.onUpdate(socks[0] as FakeSock, close(440));
  assert.equal(socks.length, 1);
  assert.equal(a.signals.at(-1)?.code, "CONNECTION_REPLACED");
  const b = ctx();
  const delays: number[] = [];
  const { lib: lib2, socks: socks2 } = baileysLib();
  const s2 = new BaileysSession(lib2, b.c, { maxReconnects: 3, sleep: async (ms) => { delays.push(ms); } });
  await s2.start();
  for (let i = 0; i < 4; i++) {
    await s2.onUpdate(socks2.at(-1) as FakeSock, close(408));
  }
  assert.deepEqual(delays, [1000, 2000, 4000]);
  assert.equal(socks2.length, 4);
  assert.equal(b.signals.at(-1)?.code, "RECOVERY_EXHAUSTED");
  assert.equal(s2.health().state, "disconnected");
  void s;
});

test("baileys: send mapping (jid validation, SENT without ack, 429 => RATE_LIMITED signal, unknown error => AMBIGUOUS)", async () => {
  const { lib, socks } = baileysLib();
  const { c } = ctx();
  const s = new BaileysSession(lib, c, { sleep: async () => undefined });
  assert.equal((await s.sendText({ id: CH, type: "channel", name: null, can_post: null }, "x")).code, "NOT_CONNECTED");
  await s.start();
  socks[0]?.ev.emit("connection.update", { connection: "open" });
  const ch = { id: CH, type: "channel" as const, name: null, can_post: null };
  const ok = await s.sendText(ch, "hello");
  assert.deepEqual([ok.outcome, ok.message_id, ok.server_ack], ["SENT", "3EB0ABC", false]);
  assert.deepEqual(socks[0]?.sent[0], [CH, { text: "hello" }]);
  assert.equal((await s.sendText({ ...ch, id: "4915550000@s.whatsapp.net" }, "x")).code, "DESTINATION_JID_INVALID");
  (socks[0] as FakeSock).sendImpl = async () => { throw Object.assign(new Error("rate"), { output: { statusCode: 429 } }); };
  const rl = await s.sendText(ch, "x");
  assert.equal(rl.outcome, "FAILED");
  assert.equal(rl.signal?.code, "RATE_LIMITED");
  (socks[0] as FakeSock).sendImpl = async () => { throw new Error("socket closed mid-write"); };
  assert.equal((await s.sendText(ch, "x")).outcome, "AMBIGUOUS");
  (socks[0] as FakeSock).sendImpl = async () => ({});
  assert.equal((await s.sendText(ch, "x")).code, "SENT_WITHOUT_KEY");
  (socks[0] as FakeSock).sendImpl = async () => ({ key: { id: "M2" } });
  await s.sendMedia({ id: GRP, type: "group", name: null, can_post: null },
                    { mime: "application/pdf", sha256: "0".repeat(64), data: Buffer.from("pdf"), caption: "c",
                      filename: null });
  const last = socks[0]?.sent.at(-1)?.[1] as Record<string, unknown>;
  assert.deepEqual([last.mimetype, last.fileName, last.caption], ["application/pdf", "document.pdf", "c"]);
  const d = await s.discover();
  assert.deepEqual(d.map((x) => x.type).sort(), ["community", "group"]);
  (socks[0] as FakeSock).history = { messages: [{ key: { id: "M9" } }] };
  assert.equal((await s.lookup(ch, { message_id: "M9", sent_after: new Date().toISOString() })).found, true);
  assert.equal((await s.lookup(ch, { message_id: "M10", sent_after: new Date().toISOString() })).found, null);
  await s.logout();
  assert.equal(socks[0]?.loggedOut, 1);
  await s.stop();
  assert.equal(socks[0]?.ended, 1);
});

// ---- whatsapp-web.js ---------------------------------------------------------------------------------------------
class FakeClient extends EventEmitter implements WwebjsClientPort {
  exit: (() => void) | null = null;
  destroyed = 0;
  initImpl: () => Promise<void> = async () => undefined;
  sent: [string, unknown][] = [];
  opts: { dataPath: string } | null = null;
  override on(e: string, cb: (...a: never[]) => void): this { return super.on(e, cb as never); }
  initialize() { return this.initImpl(); }
  async destroy() { this.destroyed++; }
  async logout() {}
  async getChats() { return [{ id: { _serialized: GRP }, name: "G", isGroup: true },
                             { id: { _serialized: "49@c.us" }, name: "P", isGroup: false }]; }
  async getChannels() { return [{ id: { _serialized: CH }, name: "C", isReadOnly: false }]; }
  async getChatById() { return { id: { _serialized: CH }, fetchMessages: async () => [{ id: { _serialized: "true_x" } }] }; }
  async sendMessage(id: string, content: unknown) {
    this.sent.push([id, content]);
    return { id: { _serialized: `true_${id}_ABC` }, ack: 1 };
  }
  onBrowserExit(cb: () => void) { this.exit = cb; }
}

function wLib() {
  const clients: FakeClient[] = [];
  const lib: WwebjsLibPort = {
    createClient: (o) => {
      const c = new FakeClient();
      c.opts = { dataPath: o.dataPath };
      assert.equal(o.heapMb, 512);
      clients.push(c);
      return c;
    },
    createMedia: (mime, data, filename) => ({ mime, data, filename }),
  };
  return { lib, clients };
}

test("wwebjs: per-account isolated data directory; browser pool limit refuses an extra browser", async () => {
  const { lib, clients } = wLib();
  const pool = new BrowserPool(1);
  const a = ctx("acct-a");
  const b = ctx("acct-b");
  const s1 = new WwebjsSession(lib, a.c, { pool, sleep: async () => undefined });
  await s1.start();
  assert.equal(pool.inUse, 1);
  const s2 = new WwebjsSession(lib, b.c, { pool, sleep: async () => undefined });
  await assert.rejects(s2.start(), { name: "EngineCapacity" });
  assert.deepEqual(b.states.at(-1), ["disconnected", "ENGINE_CAPACITY"]);
  await s1.stop();
  assert.equal(pool.inUse, 0);
  await s2.start();
  assert.notEqual(clients[0]?.opts?.dataPath, clients[1]?.opts?.dataPath);
  await s2.stop();
});

test("wwebjs: simulated browser crash restarts with bounded backoff; recovery exhausted after the limit", async () => {
  const { lib, clients } = wLib();
  const pool = new BrowserPool(2);
  const x = ctx();
  const delays: number[] = [];
  const s = new WwebjsSession(lib, x.c, { pool, maxRestarts: 2, sleep: async (ms) => { delays.push(ms); } });
  await s.start();
  clients[0]?.emit("qr", "SYNTHETIC-QR");
  assert.deepEqual(x.qrs, ["SYNTHETIC-QR"]);
  clients[0]?.emit("ready");
  assert.equal(s.health().healthy, true);
  assert.equal(typeof clients[0]?.exit, "function", "the browser-exit hook is registered");
  await s.onDisconnected("BROWSER_EXITED");
  assert.equal(clients.length, 2);
  assert.equal(clients[0]?.destroyed, 1);
  await s.onDisconnected("BROWSER_EXITED");
  await s.onDisconnected("BROWSER_EXITED");
  assert.deepEqual(delays, [2000, 4000]);
  assert.equal(x.signals.at(-1)?.code, "RECOVERY_EXHAUSTED");
  assert.equal(pool.inUse, 0, "the browser slot is released when recovery gives up");
  // a late event from a dead client is ignored
  clients[0]?.emit("ready");
  assert.equal(s.health().state, "disconnected");
});

test("wwebjs: launch timeout => restart path; TOS_BLOCK => enforcement; LOGOUT => LOGGED_OUT; CONFLICT => no restart", async () => {
  const { lib, clients } = wLib();
  const pool = new BrowserPool(4);
  const t = ctx();
  const s = new WwebjsSession(lib, t.c, { pool, launchTimeoutMs: 20, maxRestarts: 0, sleep: async () => undefined });
  const first = new FakeClient();
  first.initImpl = () => new Promise(() => undefined);
  const orig = lib.createClient;
  let used = false;
  lib.createClient = (o) => {
    if (!used) {
      used = true;
      clients.push(first);
      return first;
    }
    return orig(o);
  };
  await s.start();
  assert.equal(t.signals.at(-1)?.code, "RECOVERY_EXHAUSTED");
  assert.match(s.health().last_error ?? "", /LaunchTimeout|RECOVERY/);
  for (const [reason, code] of [["TOS_BLOCK", "ENFORCEMENT_TOS_BLOCK"], ["LOGOUT", "LOGGED_OUT"],
                                ["CONFLICT", "CONNECTION_REPLACED"]] as const) {
    const y = ctx();
    const n = clients.length;
    const s3 = new WwebjsSession(lib, y.c, { pool, sleep: async () => undefined });
    await s3.start();
    await s3.onDisconnected(reason);
    assert.equal(y.signals.at(-1)?.code, code, reason);
    assert.equal(clients.length, n + 1, `${reason}: no restart`);
  }
  const z = ctx();
  const s4 = new WwebjsSession(lib, z.c, { pool, sleep: async () => undefined });
  await s4.start();
  clients.at(-1)?.emit("change_state", "SMB_TOS_BLOCK");
  assert.equal(z.signals.at(-1)?.code, "ENFORCEMENT_TOS_BLOCK");
});

test("wwebjs: send mapping, media, discovery, lookup", async () => {
  const { lib, clients } = wLib();
  const x = ctx();
  const s = new WwebjsSession(lib, x.c, { pool: new BrowserPool(1), sleep: async () => undefined });
  await s.start();
  clients[0]?.emit("ready");
  const ch = { id: CH, type: "channel" as const, name: null, can_post: null };
  const r = await s.sendText(ch, "hello");
  assert.deepEqual([r.outcome, r.server_ack, r.code], ["SENT", true, "SERVER_ACK"]);
  assert.equal((await s.sendText({ ...ch, id: "49@c.us" }, "x")).code, "DESTINATION_ID_INVALID");
  await s.sendMedia(ch, { mime: "image/png", sha256: "0".repeat(64), data: Buffer.from("img"), caption: null,
                          filename: "a.png" });
  assert.deepEqual(clients[0]?.sent.at(-1)?.[1], { mime: "image/png", data: Buffer.from("img").toString("base64"),
                                                    filename: "a.png" });
  clients[0]!.sendMessage = async () => { throw new Error("Evaluation failed"); };
  assert.equal((await s.sendText(ch, "x")).outcome, "AMBIGUOUS");
  assert.deepEqual((await s.discover()).map((d) => d.type), ["channel", "group"]);
  assert.equal((await s.lookup(ch, { message_id: "true_x" })).found, true);
  assert.equal((await s.lookup(ch, { message_id: "nope" })).found, null);
  await s.stop();
});
