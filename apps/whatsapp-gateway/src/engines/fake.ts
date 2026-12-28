/**
 * Fake engine (tests and the gateway's mock mode). No library, no network. Every result is synthetic. Knobs let a
 * test script the next send / lookup outcome, emit signals, and simulate pairing.
 */
import { randomUUID } from "node:crypto";
import type {
  Destination, EngineContext, EngineFactory, EngineHealth, EngineName, EngineSendResult, EngineSession, LookupResult,
  MediaInput,
} from "../types.ts";

export interface FakeKnobs {
  nextSend: EngineSendResult[];
  nextLookup: LookupResult[];
  throwOnSend: boolean;
  hangOnSend: boolean;
  destinations: Destination[];
}

export class FakeSession implements EngineSession {
  readonly engine: EngineName;
  readonly ctx: EngineContext;
  readonly knobs: FakeKnobs;
  readonly sent: { dest: Destination; text?: string; media?: MediaInput; message_id: string }[] = [];
  private state: EngineHealth["state"] = "init";
  stopped = 0;
  loggedOut = 0;

  constructor(engine: EngineName, ctx: EngineContext, knobs: FakeKnobs) {
    this.engine = engine;
    this.ctx = ctx;
    this.knobs = knobs;
  }

  async start(): Promise<void> {
    const creds = await this.ctx.vault.read("creds.json");
    if (creds) { // a stored session reconnects without a QR
      this.state = "connected";
      this.ctx.events.state("connected", "SESSION_RESTORED");
      return;
    }
    this.state = "qr_pending";
    this.ctx.events.qr(`SYNTHETIC-QR-${randomUUID()}`);
  }

  /** Simulates the human scanning the QR on the test phone. */
  async pair(): Promise<void> {
    await this.ctx.vault.write("creds.json", Buffer.from(JSON.stringify({ synthetic: true, id: randomUUID() })));
    this.state = "connected";
    this.ctx.events.state("connected", "PAIRED");
  }

  async stop(): Promise<void> {
    this.stopped++;
    this.state = "disconnected";
  }

  async logout(): Promise<void> {
    this.loggedOut++;
  }

  health(): EngineHealth {
    return { state: this.state, healthy: this.state === "connected", last_error: null, restarts: 0,
             since: new Date(0).toISOString() };
  }

  async discover(): Promise<Destination[]> {
    return this.knobs.destinations;
  }

  private async out(dest: Destination, p: { text?: string; media?: MediaInput }): Promise<EngineSendResult> {
    if (this.knobs.throwOnSend) throw new TypeError("simulated engine crash after dispatch");
    if (this.knobs.hangOnSend) return new Promise(() => undefined);
    const r = this.knobs.nextSend.shift() ?? { outcome: "SENT", message_id: `fake-${randomUUID()}`, server_ack: true,
                                               code: "OK" };
    if (r.outcome !== "FAILED") this.sent.push({ dest, ...p, message_id: r.message_id ?? "unknown" });
    return r;
  }

  sendText(dest: Destination, text: string) { return this.out(dest, { text }); }
  sendMedia(dest: Destination, media: MediaInput) { return this.out(dest, { media }); }

  async lookup(): Promise<LookupResult> {
    return this.knobs.nextLookup.shift() ?? { found: null, message_id: null, code: "FAKE_UNKNOWN" };
  }
}

export class FakeEngineFactory implements EngineFactory {
  readonly name: EngineName;
  readonly synthetic = true;
  readonly sessions: FakeSession[] = [];
  readonly knobs: FakeKnobs = { nextSend: [], nextLookup: [], throwOnSend: false, hangOnSend: false,
                                destinations: [] };
  constructor(name: EngineName) {
    this.name = name;
  }
  create(ctx: EngineContext): FakeSession {
    const s = new FakeSession(this.name, ctx, this.knobs);
    this.sessions.push(s);
    return s;
  }
  last(): FakeSession {
    const s = this.sessions.at(-1);
    if (!s) throw new Error("no fake session created");
    return s;
  }
}
