/**
 * Engine A: Baileys (npm "baileys" 7.3.0, MIT, https://github.com/WhiskeySockets/Baileys; docs https://baileys.wiki).
 * EXPERIMENTAL: Baileys is an unofficial WhatsApp Web client; using it violates WhatsApp's Terms (see
 * docs/sandbox/WHATSAPP_GATEWAY.md). The library is loaded lazily (``loadBaileys``) only in real mode; tests drive
 * this engine through ``BaileysLibPort`` fakes and never import the library or open a socket.
 *
 * - Auth state: an encrypted custom AuthenticationState (baileys.wiki/authentication/session-management.md: "Both
 *   parts must be saved and restored together"; serialize with BufferJSON; useMultiFileAuthState "is deprecated for
 *   production"). One sealed file per creds / key entry in the account's vault.
 * - Connection lifecycle from ``connection.update`` (baileys.wiki/concepts/connection.md): 515 restart at once; 401
 *   loggedOut -> revoke; 403 forbidden -> enforcement block (all engines); 411/440 -> stop, never reconnect; other
 *   codes -> bounded exponential backoff (1 s doubling to 30 s, at most ``maxReconnects``), then RECOVERY_EXHAUSTED.
 * - No QR is printed (printQRInTerminal false), the logger is silent, no history sync, not marked online.
 * - Sends: channel (@newsletter), group / community announcement group (@g.us). ``sendMessage`` resolves before
 *   the server ack (documented), so server_ack is false. A server 429 / 403 refuses and raises a blocking signal;
 *   any other error after dispatch is AMBIGUOUS.
 */
import type {
  Destination, EngineContext, EngineFactory, EngineHealth, EngineName, EngineSendResult, EngineSession, EngineSignal,
  LookupResult, MediaInput,
} from "../types.ts";

export interface ConnectionUpdate {
  connection?: "open" | "close" | "connecting";
  qr?: string;
  lastDisconnect?: { error?: { output?: { statusCode?: number } } | Error };
}

export interface BaileysSocketPort {
  // eslint-disable-next-line @typescript-eslint/no-explicit-any -- the library event map is not modelled here
  ev: { on(event: string, cb: (arg: any) => void): unknown };
  sendMessage(jid: string, content: Record<string, unknown>): Promise<{ key?: { id?: string | null } } | undefined>;
  groupFetchAllParticipating(): Promise<Record<string, { id: string; subject?: string; announce?: boolean;
    isCommunity?: boolean; isCommunityAnnounce?: boolean }>>;
  newsletterFetchMessages(jid: string, count: number, since: number, after: number): Promise<unknown>;
  logout(msg?: string): Promise<void>;
  end(error: Error | undefined): void | Promise<void>;
}

export interface BaileysLibPort {
  makeWASocket(cfg: Record<string, unknown>): BaileysSocketPort;
  initAuthCreds(): unknown;
  BufferJSON: { replacer: (k: string, v: unknown) => unknown; reviver: (k: string, v: unknown) => unknown };
  appStateSyncKeyFromObject(o: unknown): unknown;
}

/** Real library binding, loaded only when the gateway runs in real mode. */
export async function loadBaileys(): Promise<BaileysLibPort> {
  const m = (await import("baileys")) as unknown as Record<string, unknown> & {
    default: (cfg: Record<string, unknown>) => BaileysSocketPort;
    proto: { Message: { AppStateSyncKeyData: { fromObject(o: unknown): unknown } } };
  };
  return {
    makeWASocket: m.default,
    initAuthCreds: m.initAuthCreds as () => unknown,
    BufferJSON: m.BufferJSON as BaileysLibPort["BufferJSON"],
    appStateSyncKeyFromObject: (o) => m.proto.Message.AppStateSyncKeyData.fromObject(o),
  };
}

const SILENT = {
  level: "silent",
  child() { return SILENT; },
  trace() {}, debug() {}, info() {}, warn() {}, error() {}, fatal() {},
};

const safe = (s: string) => s.toLowerCase().replace(/[^a-z0-9._-]/g, (c) => `_${c.charCodeAt(0).toString(16)}`)
  .slice(0, 140);

/** Encrypted AuthenticationState over the gateway vault (one sealed file per entry). */
export async function encryptedAuthState(lib: BaileysLibPort, ctx: EngineContext) {
  const ser = (v: unknown) => Buffer.from(JSON.stringify(v, lib.BufferJSON.replacer));
  const de = (b: Buffer) => JSON.parse(b.toString("utf8"), lib.BufferJSON.reviver) as unknown;
  const stored = await ctx.vault.read("creds.json");
  const creds = stored ? de(stored) : lib.initAuthCreds();
  const keys = {
    async get(type: string, ids: string[]) {
      const out: Record<string, unknown> = {};
      for (const id of ids) {
        const b = await ctx.vault.read(`key-${safe(type)}-${safe(id)}.json`);
        if (!b) continue;
        const v = de(b);
        out[id] = type === "app-state-sync-key" && v ? lib.appStateSyncKeyFromObject(v) : v;
      }
      return out;
    },
    async set(data: Record<string, Record<string, unknown | null>>) {
      for (const [type, entries] of Object.entries(data)) {
        for (const [id, v] of Object.entries(entries)) {
          const name = `key-${safe(type)}-${safe(id)}.json`;
          if (v === null || v === undefined) await ctx.vault.remove(name);
          else await ctx.vault.write(name, ser(v));
        }
      }
    },
  };
  return { state: { creds, keys }, saveCreds: () => ctx.vault.write("creds.json", ser(creds)) };
}

function statusOf(e: unknown): number | undefined {
  const o = e as { output?: { statusCode?: number } } | undefined;
  return o?.output?.statusCode;
}

export interface BaileysOptions {
  maxReconnects?: number;
  sleep?: (ms: number) => Promise<void>;
}

export class BaileysSession implements EngineSession {
  readonly engine: EngineName = "baileys";
  private readonly lib: BaileysLibPort;
  private readonly ctx: EngineContext;
  private readonly maxReconnects: number;
  private readonly sleep: (ms: number) => Promise<void>;
  private sock: BaileysSocketPort | null = null;
  private state: EngineHealth["state"] = "init";
  private lastError: string | null = null;
  private reconnects = 0;
  private stopped = false;
  private since = new Date().toISOString();

  constructor(lib: BaileysLibPort, ctx: EngineContext, o: BaileysOptions = {}) {
    this.lib = lib;
    this.ctx = ctx;
    this.maxReconnects = o.maxReconnects ?? 5;
    this.sleep = o.sleep ?? ((ms) => new Promise((r) => setTimeout(r, ms).unref()));
  }

  private set(s: EngineHealth["state"], detail: string) {
    this.state = s;
    this.since = new Date().toISOString();
    this.ctx.events.state(s, detail);
  }

  private signal(s: EngineSignal) { this.ctx.events.signal(s); }

  async start(): Promise<void> {
    this.stopped = false;
    const { state, saveCreds } = await encryptedAuthState(this.lib, this.ctx);
    const sock = this.lib.makeWASocket({ auth: state, printQRInTerminal: false, logger: SILENT,
                                         browser: ["BRAIN NEXUS (experimental)", "Desktop", "0.1"],
                                         markOnlineOnConnect: false, syncFullHistory: false });
    this.sock = sock;
    sock.ev.on("creds.update", () => { void saveCreds(); });
    sock.ev.on("connection.update", (u: ConnectionUpdate) => { void this.onUpdate(sock, u); });
  }

  /** Visible for tests. */
  async onUpdate(sock: BaileysSocketPort, u: ConnectionUpdate): Promise<void> {
    if (sock !== this.sock) return; // an old socket's late event
    if (u.qr) this.ctx.events.qr(u.qr);
    if (u.connection === "open") {
      this.reconnects = 0;
      this.lastError = null;
      this.set("connected", "OPEN");
      return;
    }
    if (u.connection !== "close" || this.stopped) return;
    const code = statusOf(u.lastDisconnect?.error);
    this.lastError = `CLOSE_${code ?? "UNKNOWN"}`;
    this.sock = null;
    if (code === 401) {
      this.set("disconnected", "LOGGED_OUT");
      this.signal({ code: "LOGGED_OUT", detail: "device removed (401)" });
      return;
    }
    if (code === 403) {
      this.set("disconnected", "FORBIDDEN");
      this.signal({ code: "ENFORCEMENT_RESTRICTED", detail: "WhatsApp refused the connection (403 forbidden)" });
      return;
    }
    if (code === 440 || code === 411) {
      this.set("disconnected", code === 440 ? "CONNECTION_REPLACED" : "MULTIDEVICE_MISMATCH");
      this.signal({ code: "CONNECTION_REPLACED", detail: `close ${code}: not reconnecting` });
      return;
    }
    if (code === 515) { // documented: sent after pairing, reconnect at once (not counted)
      await this.start();
      return;
    }
    if (this.reconnects >= this.maxReconnects) {
      this.set("disconnected", "RECOVERY_EXHAUSTED");
      this.signal({ code: "RECOVERY_EXHAUSTED", detail: `gave up after ${this.reconnects} reconnects` });
      return;
    }
    const delay = Math.min(30_000, 1000 * 2 ** this.reconnects);
    this.reconnects++;
    this.set("disconnected", `RECONNECTING_IN_${delay}MS`);
    await this.sleep(delay);
    if (!this.stopped) await this.start();
  }

  async stop(): Promise<void> {
    this.stopped = true;
    const s = this.sock;
    this.sock = null;
    if (s) await s.end(undefined);
    if (this.state !== "disconnected") this.set("disconnected", "STOPPED");
  }

  async logout(): Promise<void> {
    if (this.sock && this.state === "connected") await this.sock.logout("revoked by BRAIN NEXUS operator");
  }

  health(): EngineHealth {
    return { state: this.state, healthy: this.state === "connected" && !!this.sock, last_error: this.lastError,
             restarts: this.reconnects, since: this.since };
  }

  async discover(): Promise<Destination[]> {
    if (!this.sock) return [];
    const groups = await this.sock.groupFetchAllParticipating();
    // channels cannot be enumerated with this API (only looked up by a known JID): none are listed
    return Object.values(groups).map((g) => ({
      id: g.id, type: g.isCommunity || g.isCommunityAnnounce ? "community" : "group", name: g.subject ?? null,
      can_post: g.announce === true ? null : true,
    }));
  }

  private jidOk(d: Destination): boolean {
    return d.type === "channel" ? /^[0-9]{5,40}@newsletter$/.test(d.id) : /^[0-9-]{5,60}@g\.us$/.test(d.id);
  }

  private async out(d: Destination, content: Record<string, unknown>): Promise<EngineSendResult> {
    if (!this.sock || this.state !== "connected") {
      return { outcome: "FAILED", message_id: null, server_ack: false, code: "NOT_CONNECTED" };
    }
    if (!this.jidOk(d)) return { outcome: "FAILED", message_id: null, server_ack: false, code: "DESTINATION_JID_INVALID" };
    try {
      const m = await this.sock.sendMessage(d.id, content);
      const id = m?.key?.id ?? null;
      return id ? { outcome: "SENT", message_id: id, server_ack: false, code: "SENT_NO_ACK_YET" }
        : { outcome: "AMBIGUOUS", message_id: null, server_ack: false, code: "SENT_WITHOUT_KEY" };
    } catch (e) {
      const st = statusOf(e);
      if (st === 429) {
        return { outcome: "FAILED", message_id: null, server_ack: false, code: "RATE_LIMITED",
                 signal: { code: "RATE_LIMITED", detail: "WhatsApp rate limit (429)", retry_after_s: 3600 } };
      }
      if (st === 403) {
        return { outcome: "FAILED", message_id: null, server_ack: false, code: "FORBIDDEN",
                 signal: { code: "ENFORCEMENT_RESTRICTED", detail: "send refused (403)" } };
      }
      if (st === 400) return { outcome: "FAILED", message_id: null, server_ack: false, code: "BAD_REQUEST" };
      return { outcome: "AMBIGUOUS", message_id: null, server_ack: false, code: `SEND_ERROR_${st ?? "UNKNOWN"}` };
    }
  }

  sendText(d: Destination, text: string) { return this.out(d, { text }); }

  sendMedia(d: Destination, m: MediaInput) {
    const kind = m.mime.startsWith("image/") ? "image" : m.mime.startsWith("video/") ? "video"
      : m.mime.startsWith("audio/") ? "audio" : "document";
    const c: Record<string, unknown> = { [kind]: m.data, mimetype: m.mime };
    if (m.caption && kind !== "audio") c.caption = m.caption;
    if (kind === "document") c.fileName = m.filename ?? "document.pdf";
    return this.out(d, c);
  }

  async lookup(d: Destination, marker: { message_id: string | null; sent_after: string }): Promise<LookupResult> {
    if (!this.sock || d.type !== "channel" || !marker.message_id) {
      return { found: null, message_id: null, code: "LOOKUP_NOT_POSSIBLE" };
    }
    const since = Math.floor(Date.parse(marker.sent_after) / 1000) - 60;
    const raw = JSON.stringify(await this.sock.newsletterFetchMessages(d.id, 50, since, 0));
    // the raw response shape is not a stable documented contract: a match is "found"; no match stays unknown
    return raw.includes(marker.message_id) ? { found: true, message_id: marker.message_id, code: "FOUND_IN_HISTORY" }
      : { found: null, message_id: null, code: "NOT_FOUND_IN_RECENT_HISTORY" };
  }
}

export class BaileysFactory implements EngineFactory {
  readonly name: EngineName = "baileys";
  readonly synthetic = false;
  private readonly lib: BaileysLibPort;
  private readonly o: BaileysOptions;
  constructor(lib: BaileysLibPort, o: BaileysOptions = {}) {
    this.lib = lib;
    this.o = o;
  }
  create(ctx: EngineContext): BaileysSession { return new BaileysSession(this.lib, ctx, this.o); }
}
