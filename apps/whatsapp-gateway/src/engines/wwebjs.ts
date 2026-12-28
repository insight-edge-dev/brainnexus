/**
 * Engine B: whatsapp-web.js 1.34.8 (Apache-2.0, https://github.com/wwebjs/whatsapp-web.js) driving WhatsApp Web in
 * Chromium through Puppeteer (24.38.0, pinned by whatsapp-web.js). EXPERIMENTAL; the README itself says "WhatsApp
 * does not allow bots or unofficial clients on their platform". The library is loaded lazily (``loadWwebjs``) only in
 * real mode; Chromium is never downloaded (install scripts are disabled; ``BN_WA_CHROME_PATH`` must point to an
 * operator-installed browser). Tests drive this engine through ``WwebjsLibPort`` fakes and never launch a browser.
 *
 * - Isolation: one browser per account, ``LocalAuth`` with a per-account dataPath inside the account's 0700 session
 *   directory (deleted on revoke). No shared profile, no shared cookies.
 * - Resource limits: a process-wide ``BrowserPool`` (max concurrent browsers), launch timeout, V8 heap cap, no
 *   extensions, /dev/shm disabled; a browser over the pool limit is refused (ENGINE_CAPACITY), never queued silently.
 * - Recovery: a crashed browser or a non-terminal disconnect restarts with bounded exponential backoff (2 s doubling
 *   to 60 s, at most ``maxRestarts``), then RECOVERY_EXHAUSTED. LOGOUT revokes; TOS_BLOCK / SMB_TOS_BLOCK /
 *   PROXYBLOCK raise an enforcement block for ALL engines; CONFLICT stops without reconnecting.
 */
import type {
  Destination, EngineContext, EngineFactory, EngineHealth, EngineName, EngineSendResult, EngineSession, LookupResult,
  MediaInput,
} from "../types.ts";

export interface WwebjsChatPort {
  id: { _serialized: string };
  name?: string;
  isGroup?: boolean;
  isReadOnly?: boolean;
  fetchMessages?(o: { limit: number }): Promise<Array<{ id: { _serialized: string } }>>;
}

export interface WwebjsClientPort {
  on(event: string, cb: (...args: never[]) => void): void;
  initialize(): Promise<void>;
  destroy(): Promise<void>;
  logout(): Promise<void>;
  getChats(): Promise<WwebjsChatPort[]>;
  getChannels(): Promise<WwebjsChatPort[]>;
  getChatById(id: string): Promise<WwebjsChatPort>;
  sendMessage(chatId: string, content: unknown, options?: Record<string, unknown>):
    Promise<{ id: { _serialized: string }; ack?: number }>;
  /** Called with a callback when the underlying browser process exits (crash). */
  onBrowserExit(cb: () => void): void;
}

export interface WwebjsLibPort {
  createClient(o: { clientId: string; dataPath: string; executablePath: string | undefined; launchTimeoutMs: number;
                    heapMb: number }): WwebjsClientPort;
  createMedia(mime: string, dataB64: string, filename: string | null): unknown;
}

export async function loadWwebjs(): Promise<WwebjsLibPort> {
  const m = (await import("whatsapp-web.js")) as unknown as { default?: Record<string, unknown> } &
    Record<string, unknown>;
  const lib = (m.default ?? m) as { Client: new (o: unknown) => Record<string, unknown>;
    LocalAuth: new (o: unknown) => unknown; MessageMedia: new (mime: string, data: string, filename?: string | null) => unknown };
  return {
    createClient(o) {
      const c = new lib.Client({
        authStrategy: new lib.LocalAuth({ clientId: o.clientId, dataPath: o.dataPath }),
        puppeteer: { headless: true, executablePath: o.executablePath, timeout: o.launchTimeoutMs,
                     args: ["--no-first-run", "--disable-extensions", "--disable-dev-shm-usage",
                            "--disable-background-networking", `--js-flags=--max-old-space-size=${o.heapMb}`] },
      }) as unknown as WwebjsClientPort & { pupBrowser?: { on(e: string, cb: () => void): void } };
      const exits: Array<() => void> = [];
      c.onBrowserExit = (cb) => { exits.push(cb); };
      c.on("ready", (() => { c.pupBrowser?.on("disconnected", () => exits.forEach((f) => f())); }) as () => void);
      return c;
    },
    createMedia: (mime, data, filename) => new lib.MessageMedia(mime, data, filename),
  };
}

/** Process-wide browser slots. */
export class BrowserPool {
  readonly max: number;
  private used = 0;
  constructor(max: number) { this.max = max; }
  tryAcquire(): boolean {
    if (this.used >= this.max) return false;
    this.used++;
    return true;
  }
  release(): void { this.used = Math.max(0, this.used - 1); }
  get inUse(): number { return this.used; }
}

export interface WwebjsOptions {
  pool: BrowserPool;
  executablePath?: string;
  launchTimeoutMs?: number;
  heapMb?: number;
  maxRestarts?: number;
  sleep?: (ms: number) => Promise<void>;
}

const ENFORCEMENT_STATES = new Set(["TOS_BLOCK", "SMB_TOS_BLOCK", "PROXYBLOCK"]);

export class WwebjsSession implements EngineSession {
  readonly engine: EngineName = "wwebjs";
  private readonly lib: WwebjsLibPort;
  private readonly ctx: EngineContext;
  private readonly o: Required<Omit<WwebjsOptions, "executablePath">> & WwebjsOptions;
  private client: WwebjsClientPort | null = null;
  private holdsSlot = false;
  private state: EngineHealth["state"] = "init";
  private lastError: string | null = null;
  private restarts = 0;
  private stopped = false;
  private since = new Date().toISOString();

  constructor(lib: WwebjsLibPort, ctx: EngineContext, o: WwebjsOptions) {
    this.lib = lib;
    this.ctx = ctx;
    this.o = { launchTimeoutMs: 120_000, heapMb: 512, maxRestarts: 5,
               sleep: (ms) => new Promise((r) => setTimeout(r, ms).unref()), ...o };
  }

  private set(s: EngineHealth["state"], detail: string) {
    this.state = s;
    this.since = new Date().toISOString();
    this.ctx.events.state(s, detail);
  }

  async start(): Promise<void> {
    this.stopped = false;
    if (!this.holdsSlot) {
      if (!this.o.pool.tryAcquire()) {
        this.set("disconnected", "ENGINE_CAPACITY");
        throw Object.assign(new Error("browser pool exhausted"), { name: "EngineCapacity" });
      }
      this.holdsSlot = true;
    }
    const dataPath = await this.ctx.vault.directory("wwebjs");
    const c = this.lib.createClient({ clientId: "account", dataPath, executablePath: this.o.executablePath,
                                     launchTimeoutMs: this.o.launchTimeoutMs, heapMb: this.o.heapMb });
    this.client = c;
    const mine = (f: (...a: never[]) => void) => ((...a: never[]) => { if (this.client === c) f(...a); });
    c.on("qr", mine(((qr: string) => this.ctx.events.qr(qr)) as (...a: never[]) => void));
    c.on("ready", mine((() => { this.restarts = 0; this.lastError = null; this.set("connected", "READY"); }) as
      (...a: never[]) => void));
    c.on("auth_failure", mine((() => {
      this.lastError = "AUTH_FAILURE";
      this.set("disconnected", "AUTH_FAILURE");
    }) as (...a: never[]) => void));
    c.on("change_state", mine(((s: string) => {
      if (ENFORCEMENT_STATES.has(s)) {
        this.ctx.events.signal({ code: "ENFORCEMENT_TOS_BLOCK", detail: `WhatsApp Web state ${s}` });
      }
    }) as (...a: never[]) => void));
    c.on("disconnected", mine(((reason: string) => { void this.onDisconnected(String(reason)); }) as
      (...a: never[]) => void));
    c.onBrowserExit(() => { if (this.client === c) void this.onDisconnected("BROWSER_EXITED"); });
    let timer: NodeJS.Timeout | undefined;
    try {
      await Promise.race([c.initialize(), new Promise((_, rej) => {
        timer = setTimeout(() => rej(Object.assign(new Error("launch timeout"), { name: "LaunchTimeout" })),
                           this.o.launchTimeoutMs);
        timer.unref();
      })]);
    } catch (e) {
      clearTimeout(timer);
      this.lastError = `START_${(e as Error).name}`;
      await this.onDisconnected(this.lastError);
      return;
    }
    clearTimeout(timer);
  }

  /** Visible for tests (simulated crash / disconnect). */
  async onDisconnected(reason: string): Promise<void> {
    const c = this.client;
    this.client = null;
    if (c) await c.destroy().catch(() => undefined);
    if (this.stopped) return;
    this.lastError = reason;
    if (reason === "LOGOUT") {
      this.releaseSlot();
      this.set("disconnected", "LOGOUT");
      this.ctx.events.signal({ code: "LOGGED_OUT", detail: "logged out from the phone" });
      return;
    }
    if (ENFORCEMENT_STATES.has(reason)) {
      this.releaseSlot();
      this.set("disconnected", reason);
      this.ctx.events.signal({ code: "ENFORCEMENT_TOS_BLOCK", detail: `disconnected: ${reason}` });
      return;
    }
    if (reason === "CONFLICT") {
      this.releaseSlot();
      this.set("disconnected", "CONFLICT");
      this.ctx.events.signal({ code: "CONNECTION_REPLACED", detail: "session opened elsewhere" });
      return;
    }
    if (this.restarts >= this.o.maxRestarts) {
      this.releaseSlot();
      this.set("disconnected", "RECOVERY_EXHAUSTED");
      this.ctx.events.signal({ code: "RECOVERY_EXHAUSTED", detail: `gave up after ${this.restarts} restarts` });
      return;
    }
    const delay = Math.min(60_000, 2000 * 2 ** this.restarts);
    this.restarts++;
    this.set("disconnected", `RESTARTING_IN_${delay}MS`);
    await this.o.sleep(delay);
    if (!this.stopped) await this.start();
  }

  private releaseSlot() {
    if (this.holdsSlot) {
      this.holdsSlot = false;
      this.o.pool.release();
    }
  }

  async stop(): Promise<void> {
    this.stopped = true;
    const c = this.client;
    this.client = null;
    if (c) await c.destroy().catch(() => undefined);
    this.releaseSlot();
    if (this.state !== "disconnected") this.set("disconnected", "STOPPED");
  }

  async logout(): Promise<void> {
    if (this.client && this.state === "connected") await this.client.logout();
  }

  health(): EngineHealth {
    return { state: this.state, healthy: this.state === "connected" && !!this.client, last_error: this.lastError,
             restarts: this.restarts, since: this.since };
  }

  async discover(): Promise<Destination[]> {
    if (!this.client) return [];
    const [chats, channels] = await Promise.all([this.client.getChats(), this.client.getChannels()]);
    return [
      ...channels.map((c) => ({ id: c.id._serialized, type: "channel" as const, name: c.name ?? null,
                                can_post: c.isReadOnly === undefined ? null : !c.isReadOnly })),
      ...chats.filter((c) => c.isGroup).map((c) => ({ id: c.id._serialized, type: "group" as const,
                                                     name: c.name ?? null, can_post: null })),
    ];
  }

  private async out(d: Destination, content: unknown, options?: Record<string, unknown>): Promise<EngineSendResult> {
    if (!this.client || this.state !== "connected") {
      return { outcome: "FAILED", message_id: null, server_ack: false, code: "NOT_CONNECTED" };
    }
    const ok = d.type === "channel" ? /^[0-9]{5,40}@newsletter$/.test(d.id) : /^[0-9-]{5,60}@g\.us$/.test(d.id);
    if (!ok) return { outcome: "FAILED", message_id: null, server_ack: false, code: "DESTINATION_ID_INVALID" };
    try {
      const m = await this.client.sendMessage(d.id, content, options);
      return { outcome: "SENT", message_id: m.id._serialized, server_ack: (m.ack ?? 0) >= 1,
               code: (m.ack ?? 0) >= 1 ? "SERVER_ACK" : "SENT_NO_ACK_YET" };
    } catch (e) {
      return { outcome: "AMBIGUOUS", message_id: null, server_ack: false, code: `SEND_ERROR_${(e as Error).name}` };
    }
  }

  sendText(d: Destination, text: string) { return this.out(d, text); }

  sendMedia(d: Destination, m: MediaInput) {
    const media = this.lib.createMedia(m.mime, m.data.toString("base64"), m.filename);
    return this.out(d, media, m.caption ? { caption: m.caption } : undefined);
  }

  async lookup(d: Destination, marker: { message_id: string | null }): Promise<LookupResult> {
    if (!this.client || !marker.message_id) return { found: null, message_id: null, code: "LOOKUP_NOT_POSSIBLE" };
    const chat = await this.client.getChatById(d.id);
    if (!chat.fetchMessages) return { found: null, message_id: null, code: "LOOKUP_NOT_POSSIBLE" };
    const msgs = await chat.fetchMessages({ limit: 50 });
    return msgs.some((x) => x.id._serialized === marker.message_id)
      ? { found: true, message_id: marker.message_id, code: "FOUND_IN_HISTORY" }
      : { found: null, message_id: null, code: "NOT_FOUND_IN_RECENT_HISTORY" };
  }
}

export class WwebjsFactory implements EngineFactory {
  readonly name: EngineName = "wwebjs";
  readonly synthetic = false;
  private readonly lib: WwebjsLibPort;
  private readonly o: WwebjsOptions;
  constructor(lib: WwebjsLibPort, o: WwebjsOptions) {
    this.lib = lib;
    this.o = o;
  }
  create(ctx: EngineContext): WwebjsSession { return new WwebjsSession(this.lib, ctx, this.o); }
}
