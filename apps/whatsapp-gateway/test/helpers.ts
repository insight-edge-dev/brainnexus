import { randomBytes } from "node:crypto";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after } from "node:test";
import { FakeEngineFactory } from "../src/engines/fake.ts";
import { Gateway, type SendRequest } from "../src/gateway.ts";
import { SessionStore } from "../src/sessions.ts";
import { GatewayState } from "../src/state.ts";

export const KEY = randomBytes(32);

export function tempDir(): string {
  const d = mkdtempSync(join(tmpdir(), "bn-wa-test-"));
  after(() => rmSync(d, { recursive: true, force: true }));
  return d;
}

export interface Rig {
  gw: Gateway;
  baileys: FakeEngineFactory;
  wwebjs: FakeEngineFactory;
  dir: string;
  clock: { t: number };
  sessions: SessionStore;
}

export function rig(dir = tempDir(), opts: { minSendIntervalMs?: number; sendTimeoutMs?: number } = {}): Rig {
  const baileys = new FakeEngineFactory("baileys");
  const wwebjs = new FakeEngineFactory("wwebjs");
  const clock = { t: Date.parse("2026-12-22T10:00:00Z") };
  const sessions = new SessionStore(dir, KEY);
  const gw = new Gateway({ factories: { baileys, wwebjs }, sessions, state: new GatewayState(dir),
                           now: () => clock.t, minSendIntervalMs: opts.minSendIntervalMs ?? 0,
                           sendTimeoutMs: opts.sendTimeoutMs ?? 2000 });
  return { gw, baileys, wwebjs, dir, clock, sessions };
}

export const T1 = "tenant-a";
export const T2 = "tenant-b";
export const ACC = "acct-wa-1";
export const CH = "120363000000000001@newsletter";
export const GRP = "120363000000000002@g.us";

/** lease observed + connected + paired on the given engine; returns the fake session. */
export async function connected(r: Rig, engine: "baileys" | "wwebjs" = "baileys", fence = 1, tenant = T1,
                                account = ACC, test_account = true) {
  r.gw.observeLease({ tenant_id: tenant, account_id: account, engine, fence });
  await r.gw.connect({ tenant_id: tenant, account_id: account, engine, test_account });
  const f = engine === "baileys" ? r.baileys : r.wwebjs;
  const s = f.last();
  await s.pair();
  return s;
}

export function textReq(over: Partial<SendRequest> = {}): SendRequest {
  return { tenant_id: T1, account_id: ACC, engine: "baileys", fence: 1, idempotency_key: "wa:job-1:1",
           destination: { id: CH, type: "channel" }, kind: "text", text: "Weekly market notes (synthetic)", ...over };
}

export async function rejects(p: Promise<unknown> | (() => unknown), code: string): Promise<void> {
  try {
    await (typeof p === "function" ? p() : p);
  } catch (e) {
    if ((e as { code?: string }).code === code) return;
    throw new Error(`expected ${code}, got ${(e as { code?: string }).code ?? (e as Error).message}`);
  }
  throw new Error(`expected ${code}, got success`);
}
