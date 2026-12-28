/**
 * Gateway core: account lifecycle, QR hand-off, kill switches, lease fences, enforcement blocks, rate limits,
 * idempotent sends with normalized receipts, reconciliation, revocation and the audit outbox. Engine-agnostic: the
 * engines (fake / Baileys / whatsapp-web.js) plug in through ``EngineFactory``.
 *
 * Order for a send (first failure wins, every refusal audited):
 *   kill switch (global, account) -> account exists in THIS tenant -> enforcement block (all engines) -> lease fence
 *   (engine + exact fence observed from the backend) -> account connected on that engine -> capability/policy of the
 *   destination type (direct refused; UNVERIFIED only on a declared test account) -> idempotency key + content hash
 *   (duplicate / ambiguous-unresolved refused) -> local rate limit -> PENDING recorded -> engine call with timeout.
 * Any exception or timeout after the engine call started is AMBIGUOUS (the message may exist): never resent; only
 * reconcile() (engine lookup) or an explicit supersede after a recorded resolution allows a new attempt.
 */
import { createHash, randomUUID } from "node:crypto";
import { capability, MATRIX } from "./capabilities.ts";
import type { SessionStore } from "./sessions.ts";
import { acctKey, GatewayState, type LedgerRecord } from "./state.ts";
import type {
  Capability, ConnectionState, Destination, DestinationType, EngineFactory, EngineName, EngineSendResult,
  EngineSession, EngineSignal, Receipt,
} from "./types.ts";
import { BLOCKING_SIGNALS, DESTINATION_TYPES, ENGINES, GatewayError, ID_RE, LIFECYCLE, SHA_RE } from "./types.ts";

export interface GatewayOptions {
  factories: Partial<Record<EngineName, EngineFactory>>;
  sessions: SessionStore;
  state: GatewayState;
  now?: () => number;
  qrTtlMs?: number;
  sendTimeoutMs?: number;
  minSendIntervalMs?: number;
  maxSendsPerDay?: number;
  maxTextChars?: number;
  maxMediaBytes?: number;
}

interface Account {
  tenantId: string;
  accountId: string;
  acct: string;
  engine: EngineName;
  state: ConnectionState;
  testAccount: boolean;
  session: EngineSession | null;
  qr: { payload: string; expiresAt: number } | null;
  lastError: string | null;
  sends: number[];
}

export interface AuditEvent {
  seq: number;
  at: string;
  type: string;
  tenant_id: string | null;
  account_id: string | null;
  engine: EngineName | null;
  code: string;
  detail: Record<string, unknown>;
}

export interface SendRequest {
  tenant_id: string;
  account_id: string;
  engine: EngineName;
  fence: number;
  idempotency_key: string;
  destination: { id: string; type: DestinationType };
  kind: "text" | "media";
  text?: string;
  media?: { mime: string; sha256: string; data_b64: string; caption?: string | null; filename?: string | null };
  supersedes?: string | null;
  resolution?: "RECONCILED_ABSENT" | "HUMAN_CONFIRMED_ABSENT" | null;
}

const DAY_MS = 86_400_000;
const MIME_RE = /^(image\/(jpeg|png|webp)|video\/mp4|audio\/(mpeg|ogg|mp4)|application\/pdf)$/;

function need(cond: unknown, code: string, msg: string): asserts cond {
  if (!cond) throw new GatewayError(422, code, msg);
}

export function contentSha(req: Pick<SendRequest, "destination" | "kind" | "text" | "media">): string {
  const canon = JSON.stringify({ d: req.destination.id, t: req.destination.type, k: req.kind, x: req.text ?? null,
                                 m: req.media ? req.media.sha256 : null, c: req.media?.caption ?? null });
  return createHash("sha256").update(canon).digest("hex");
}

export class Gateway {
  private readonly accounts = new Map<string, Account>();
  private readonly outbox: AuditEvent[] = [];
  private seq = 0;
  /** Distinguishes outbox sequences across restarts (the backend dedups on boot_id:seq). */
  readonly bootId = randomUUID();
  private readonly o: Required<Omit<GatewayOptions, "factories" | "sessions" | "state">> & GatewayOptions;

  constructor(opts: GatewayOptions) {
    this.o = { now: Date.now, qrTtlMs: 60_000, sendTimeoutMs: 45_000, minSendIntervalMs: 60_000, maxSendsPerDay: 30,
               maxTextChars: 4096, maxMediaBytes: 16 * 1024 * 1024, ...opts };
    if (opts.state.failClosedReason) this.audit("gateway.fail_closed", null, null, null, opts.state.failClosedReason, {});
  }

  private get st() { return this.o.state.data; }
  private iso(t = this.o.now()): string { return new Date(t).toISOString(); }

  // ---- audit -------------------------------------------------------------------------------------------------
  private audit(type: string, a: Pick<Account, "tenantId" | "accountId"> | null, tenant: string | null,
                engine: EngineName | null, code: string, detail: Record<string, unknown>): void {
    this.outbox.push({ seq: ++this.seq, at: this.iso(), type, tenant_id: a?.tenantId ?? tenant,
                       account_id: a?.accountId ?? null, engine, code, detail });
    if (this.outbox.length > 10_000) this.outbox.splice(0, this.outbox.length - 10_000);
  }

  auditAfter(after: number, limit = 500): { boot_id: string; events: AuditEvent[]; last_seq: number } {
    return { boot_id: this.bootId, events: this.outbox.filter((e) => e.seq > after).slice(0, Math.min(limit, 1000)),
             last_seq: this.seq };
  }

  // ---- helpers -----------------------------------------------------------------------------------------------
  private ids(tenantId: unknown, accountId: unknown): { tenantId: string; accountId: string } {
    need(typeof tenantId === "string" && ID_RE.test(tenantId), "VALIDATION_FAILED", "tenant_id is invalid");
    need(typeof accountId === "string" && ID_RE.test(accountId), "VALIDATION_FAILED", "account_id is invalid");
    return { tenantId, accountId };
  }

  private engineName(e: unknown): EngineName {
    need(typeof e === "string" && (ENGINES as readonly string[]).includes(e), "VALIDATION_FAILED", "unknown engine");
    if (!this.o.factories[e as EngineName]) {
      throw new GatewayError(409, "ENGINE_NOT_AVAILABLE", `engine ${e} is not enabled in this gateway`);
    }
    return e as EngineName;
  }

  /** Tenant isolation: an account is addressed by (tenant, account); another tenant's account is "not found". */
  private account(tenantId: unknown, accountId: unknown): Account {
    const id = this.ids(tenantId, accountId);
    const a = this.accounts.get(acctKey(id.tenantId, id.accountId));
    if (!a || a.tenantId !== id.tenantId) throw new GatewayError(404, "ACCOUNT_NOT_FOUND", "account not found");
    return a;
  }

  private killed(acct: string): string | null {
    if (this.st.kill.global.engaged) return "KILL_SWITCH_GLOBAL";
    if (this.st.kill.accounts[acct]?.engaged) return "KILL_SWITCH_ACCOUNT";
    return null;
  }

  private blocked(acct: string): string | null {
    const b = this.st.blocks[acct];
    if (!b) return null;
    if (b.until && Date.parse(b.until) <= this.o.now()) return null; // a rate-limit block may expire by itself
    return b.code;
  }

  private transition(a: Account, to: ConnectionState, detail: string): void {
    if (a.state === to && to !== "qr_pending") return;
    if (!LIFECYCLE[a.state].includes(to)) {
      this.audit("connection.transition_refused", a, null, a.engine, "INVALID_TRANSITION", { from: a.state, to });
      return;
    }
    const from = a.state;
    a.state = to;
    if (to !== "qr_pending") a.qr = null;
    if (to === "disconnected" || to === "revoked") a.lastError = detail || a.lastError;
    this.audit("connection.state", a, null, a.engine, to.toUpperCase(), { from, to, detail: detail.slice(0, 200) });
  }

  private onSignal(a: Account, s: EngineSignal): void {
    if (BLOCKING_SIGNALS.has(s.code)) {
      const until = s.code === "RATE_LIMITED" ? this.iso(this.o.now() + 1000 * Math.max(60, s.retry_after_s ?? 3600))
        : null;
      this.st.blocks[a.acct] = { code: s.code, detail: s.detail.slice(0, 200), at: this.iso(), until };
      this.o.state.save();
      this.audit("enforcement.blocked", a, null, a.engine, s.code, { all_engines: true, until });
    } else if (s.code === "LOGGED_OUT") {
      void this.revokeInternal(a, "LOGGED_OUT_BY_WHATSAPP");
    } else {
      this.audit("connection.signal", a, null, a.engine, s.code, { detail: s.detail.slice(0, 200) });
    }
  }

  private makeSession(a: Account): EngineSession {
    const f = this.o.factories[a.engine] as EngineFactory;
    return f.create({
      tenantId: a.tenantId, accountId: a.accountId, vault: this.o.sessions.vault(a.tenantId, a.accountId),
      events: {
        state: (s, detail) => this.transition(a, s, detail),
        qr: (payload) => {
          a.qr = { payload, expiresAt: this.o.now() + this.o.qrTtlMs };
          this.transition(a, "qr_pending", "");
          this.audit("qr.available", a, null, a.engine, "QR_AVAILABLE", {}); // never the payload
        },
        signal: (s) => this.onSignal(a, s),
      },
    });
  }

  private synthetic(engine: EngineName): boolean {
    return this.o.factories[engine]?.synthetic ?? false;
  }

  // ---- lifecycle ---------------------------------------------------------------------------------------------
  async connect(body: { tenant_id?: unknown; account_id?: unknown; engine?: unknown; test_account?: unknown }) {
    const { tenantId, accountId } = this.ids(body.tenant_id, body.account_id);
    const engine = this.engineName(body.engine);
    const acct = acctKey(tenantId, accountId);
    const k = this.killed(acct);
    if (k) throw new GatewayError(423, k, "a kill switch is engaged");
    const b = this.blocked(acct);
    if (b) throw new GatewayError(423, "ACCOUNT_BLOCKED", "an enforcement signal blocks this account for every engine",
                                  { signal: b });
    const fence = this.st.fences[acct];
    if (!fence || fence.engine !== engine) {
      throw new GatewayError(409, "LEASE_NOT_HELD", "the backend has not granted this engine the account lease");
    }
    let a = this.accounts.get(acct);
    if (a && a.state !== "revoked") {
      if (a.engine === engine && a.state !== "disconnected") return this.view(a);
      if (a.engine !== engine) { // switch authorized by the backend lease (fence moved to this engine)
        await a.session?.stop().catch(() => undefined);
        this.audit("engine.switched", a, null, engine, "ENGINE_SWITCHED", { from: a.engine, to: engine });
        a.engine = engine;
      }
      a.session = null;
      a.state = "disconnected";
    } else {
      a = { tenantId, accountId, acct, engine, state: "init", testAccount: body.test_account === true, session: null,
            qr: null, lastError: null, sends: [] };
      this.accounts.set(acct, a);
      this.audit("connection.created", a, null, engine, "INIT", { test_account: a.testAccount });
    }
    if (a.state === "disconnected") this.transition(a, "init", "reconnect");
    a.session = this.makeSession(a);
    try {
      await a.session.start();
    } catch (e) {
      this.transition(a, "disconnected", `START_FAILED:${(e as Error).name}`);
    }
    return this.view(a);
  }

  /** The QR payload, for the authorized human operator only (the backend enforces who). Never logged. */
  qr(body: { tenant_id?: unknown; account_id?: unknown }): { qr: string; expires_at: string } {
    const a = this.account(body.tenant_id, body.account_id);
    if (this.killed(a.acct)) throw new GatewayError(423, "KILL_SWITCH", "a kill switch is engaged");
    if (a.state !== "qr_pending" || !a.qr || a.qr.expiresAt <= this.o.now()) {
      throw new GatewayError(409, "QR_NOT_AVAILABLE", "no unexpired QR code for this account");
    }
    this.audit("qr.issued", a, null, a.engine, "QR_ISSUED", {});
    return { qr: a.qr.payload, expires_at: this.iso(a.qr.expiresAt) };
  }

  view(a: Account) {
    const h = a.session?.health();
    return { tenant_id: a.tenantId, account_id: a.accountId, engine: a.engine, state: a.state,
             test_account: a.testAccount, healthy: a.state === "connected" && (h?.healthy ?? false),
             restarts: h?.restarts ?? 0, last_error: a.lastError, qr_available: a.state === "qr_pending" && !!a.qr,
             kill_switch: this.killed(a.acct), blocked: this.blocked(a.acct), fence: this.st.fences[a.acct] ?? null,
             synthetic: this.synthetic(a.engine) };
  }

  status(body: { tenant_id?: unknown; account_id?: unknown }) {
    return this.view(this.account(body.tenant_id, body.account_id));
  }

  capabilities(body: { tenant_id?: unknown; account_id?: unknown; engine?: unknown }): Capability[] {
    if (body.account_id !== undefined) return [...MATRIX[this.account(body.tenant_id, body.account_id).engine]];
    const e = body.engine;
    need(typeof e === "string" && (ENGINES as readonly string[]).includes(e), "VALIDATION_FAILED", "unknown engine");
    return [...MATRIX[e as EngineName]];
  }

  async destinations(body: { tenant_id?: unknown; account_id?: unknown }): Promise<Destination[]> {
    const a = this.account(body.tenant_id, body.account_id);
    if (a.state !== "connected" || !a.session) throw new GatewayError(409, "NOT_CONNECTED", "account not connected");
    // direct chats are never listed (refused by policy); an engine that cannot enumerate a type returns none of it
    return (await a.session.discover()).filter((d) => d.type !== "direct");
  }

  async disconnect(body: { tenant_id?: unknown; account_id?: unknown }) {
    const a = this.account(body.tenant_id, body.account_id);
    await a.session?.stop().catch(() => undefined);
    a.session = null;
    if (a.state !== "revoked") this.transition(a, "disconnected", "OPERATOR_DISCONNECT");
    return this.view(a);
  }

  private async revokeInternal(a: Account, why: string): Promise<void> {
    const s = a.session;
    a.session = null;
    if (s) {
      await Promise.race([s.logout().catch(() => undefined), new Promise((r) => setTimeout(r, 10_000).unref())]);
      await s.stop().catch(() => undefined);
    }
    await this.o.sessions.revoke(a.tenantId, a.accountId);
    this.transition(a, "revoked", why);
    this.audit("session.deleted", a, null, a.engine, "SESSION_FILES_DELETED", {});
  }

  async revoke(body: { tenant_id?: unknown; account_id?: unknown }) {
    const a = this.account(body.tenant_id, body.account_id);
    await this.revokeInternal(a, "OPERATOR_REVOKE");
    return this.view(a);
  }

  // ---- control plane -----------------------------------------------------------------------------------------
  kill(body: { scope?: unknown; engaged?: unknown; reason?: unknown; tenant_id?: unknown; account_id?: unknown }) {
    need(typeof body.engaged === "boolean", "VALIDATION_FAILED", "engaged is a boolean");
    need(typeof body.reason === "string" && body.reason.length >= 3 && body.reason.length <= 500,
         "VALIDATION_FAILED", "reason is 3-500 characters");
    const at = this.iso();
    if (body.scope === "global") {
      this.st.kill.global = { engaged: body.engaged, reason: body.reason, at };
      this.audit("kill_switch.global", null, null, null, body.engaged ? "ENGAGED" : "RELEASED", {});
    } else if (body.scope === "account") {
      const { tenantId, accountId } = this.ids(body.tenant_id, body.account_id);
      const acct = acctKey(tenantId, accountId);
      if (body.engaged) this.st.kill.accounts[acct] = { engaged: true, reason: body.reason, at };
      else delete this.st.kill.accounts[acct];
      this.audit("kill_switch.account", { tenantId, accountId }, null, null, body.engaged ? "ENGAGED" : "RELEASED",
                 {});
    } else {
      throw new GatewayError(422, "VALIDATION_FAILED", "scope is global or account");
    }
    this.o.state.save();
    return { global: this.st.kill.global.engaged, scope: body.scope, engaged: body.engaged };
  }

  /** The backend reports the lease it granted (DB-fenced). Fences only move forward. */
  observeLease(body: { tenant_id?: unknown; account_id?: unknown; engine?: unknown; fence?: unknown }) {
    const { tenantId, accountId } = this.ids(body.tenant_id, body.account_id);
    need(typeof body.engine === "string" && (ENGINES as readonly string[]).includes(body.engine),
         "VALIDATION_FAILED", "unknown engine");
    need(Number.isSafeInteger(body.fence) && (body.fence as number) >= 1, "VALIDATION_FAILED", "fence >= 1");
    const acct = acctKey(tenantId, accountId);
    const cur = this.st.fences[acct];
    if (cur && (body.fence as number) < cur.fence) {
      throw new GatewayError(409, "FENCE_STALE", "a newer lease was already observed", { current: cur.fence });
    }
    if (cur && body.fence === cur.fence && cur.engine !== body.engine) {
      throw new GatewayError(409, "FENCE_CONFLICT", "this fence belongs to another engine");
    }
    this.st.fences[acct] = { engine: body.engine as EngineName, fence: body.fence as number, observed_at: this.iso() };
    this.o.state.save();
    this.audit("lease.observed", { tenantId, accountId }, null, body.engine as EngineName, "LEASE_OBSERVED",
               { fence: body.fence });
    return this.st.fences[acct];
  }

  /** Operator-only: clear an enforcement block after a human review (audited; never automatic, never by a switch). */
  clearBlock(body: { tenant_id?: unknown; account_id?: unknown; reason?: unknown }) {
    const { tenantId, accountId } = this.ids(body.tenant_id, body.account_id);
    need(typeof body.reason === "string" && body.reason.length >= 3, "VALIDATION_FAILED", "reason is required");
    const acct = acctKey(tenantId, accountId);
    const prior = this.st.blocks[acct];
    delete this.st.blocks[acct];
    this.o.state.save();
    this.audit("enforcement.cleared", { tenantId, accountId }, null, null, "BLOCK_CLEARED",
               { prior: prior?.code ?? null });
    return { cleared: !!prior };
  }

  health() {
    return { status: this.st.kill.global.engaged ? "KILLED" : "OK", kill_switch_global: this.st.kill.global.engaged,
             engines: ENGINES.filter((e) => this.o.factories[e]).map((e) => ({ engine: e, synthetic: this.synthetic(e) })),
             accounts: this.accounts.size, fail_closed: this.o.state.failClosedReason };
  }

  // ---- send ----------------------------------------------------------------------------------------------------
  private record(r: LedgerRecord): Receipt {
    const { acct: _a, superseded_by: _s, reconciled: _r, ...rest } = r;
    return { ...rest, status: r.status === "PENDING" ? "AMBIGUOUS" : r.status };
  }

  async send(req: SendRequest): Promise<{ receipt: Receipt; duplicate: boolean }> {
    const { tenantId, accountId } = this.ids(req.tenant_id, req.account_id);
    const acct = acctKey(tenantId, accountId);
    const deny = (status: number, code: string, msg: string, details?: Record<string, unknown>): never => {
      this.audit("send.refused", { tenantId, accountId }, null, null, code, {});
      throw new GatewayError(status, code, msg, details);
    };
    const k = this.killed(acct);
    if (k) deny(423, k, "a kill switch is engaged");
    const a = this.account(tenantId, accountId);
    const b = this.blocked(acct);
    if (b) deny(423, "ACCOUNT_BLOCKED", "an enforcement signal blocks this account for every engine", { signal: b });
    need(typeof req.idempotency_key === "string" && /^[A-Za-z0-9_.:-]{8,200}$/.test(req.idempotency_key),
         "VALIDATION_FAILED", "idempotency_key is 8-200 safe characters");
    const fence = this.st.fences[acct];
    if (!fence || req.engine !== fence.engine || req.fence !== fence.fence) {
      deny(409, fence && req.fence < fence.fence ? "FENCE_STALE" : "FENCE_MISMATCH",
           "the request does not carry the current publishing lease", { current_engine: fence?.engine ?? null });
    }
    if (a.engine !== req.engine || a.state !== "connected" || !a.session) {
      deny(409, "NOT_CONNECTED", "the account is not connected on the lease-holding engine");
    }
    const d = req.destination;
    need(d && typeof d.id === "string" && d.id.length >= 3 && d.id.length <= 120, "VALIDATION_FAILED",
         "destination.id is invalid");
    need((DESTINATION_TYPES as readonly string[]).includes(d.type), "VALIDATION_FAILED", "destination.type invalid");
    const op = req.kind === "media" ? "send_media" : "send_text";
    need(req.kind === "text" || req.kind === "media", "VALIDATION_FAILED", "kind is text or media");
    const cap = capability(a.engine, d.type, op);
    if (cap.policy === "REFUSED_BY_POLICY") deny(403, "DESTINATION_REFUSED_BY_POLICY", `${d.type} sends are refused`);
    if (cap.status === "UNSUPPORTED") deny(422, "UNSUPPORTED_DESTINATION", `${a.engine} cannot ${op} to ${d.type}`);
    if (cap.status === "UNVERIFIED" && !a.testAccount) {
      deny(403, "UNVERIFIED_REQUIRES_TEST_ACCOUNT", "UNVERIFIED capabilities run only on a declared test account");
    }
    let media = null;
    if (req.kind === "text") {
      need(typeof req.text === "string" && req.text.trim().length > 0 && req.text.length <= this.o.maxTextChars,
           "VALIDATION_FAILED", `text is 1-${this.o.maxTextChars} characters`);
    } else {
      const m = req.media;
      need(m && typeof m.mime === "string" && MIME_RE.test(m.mime), "VALIDATION_FAILED", "media.mime not allowed");
      need(typeof m.sha256 === "string" && SHA_RE.test(m.sha256), "VALIDATION_FAILED", "media.sha256 invalid");
      const data = Buffer.from(String(m.data_b64 ?? ""), "base64");
      need(data.length > 0 && data.length <= this.o.maxMediaBytes, "VALIDATION_FAILED", "media size out of range");
      need(createHash("sha256").update(data).digest("hex") === m.sha256, "MEDIA_HASH_MISMATCH",
           "media bytes do not match media.sha256");
      need(m.caption == null || (typeof m.caption === "string" && m.caption.length <= this.o.maxTextChars),
           "VALIDATION_FAILED", "caption too long");
      media = { mime: m.mime, sha256: m.sha256, data, caption: m.caption ?? null, filename: m.filename ?? null };
    }
    const csha = contentSha(req);
    const lkey = this.o.state.ledgerKey(acct, req.idempotency_key);
    const prior = this.st.ledger[lkey];
    if (prior) {
      if (prior.content_sha256 !== csha) deny(409, "IDEMPOTENCY_CONFLICT", "idempotency key reused with other content");
      this.audit("send.duplicate", a, null, a.engine, prior.status, { idempotency_key: req.idempotency_key });
      return { receipt: this.record(prior), duplicate: true };
    }
    for (const r of Object.values(this.st.ledger)) {
      if (r.acct !== acct || r.destination_id !== d.id || r.content_sha256 !== csha || r.superseded_by) continue;
      if (r.status === "SENT") {
        deny(409, "DUPLICATE_CONTENT", "this content was already sent to this destination",
             { idempotency_key: r.idempotency_key, message_id: r.message_id });
      }
      if (r.status === "AMBIGUOUS" || r.status === "PENDING") {
        if (req.supersedes !== r.idempotency_key || !req.resolution) {
          deny(409, "AMBIGUOUS_UNRESOLVED", "an earlier send of this content has an unknown outcome: reconcile first",
               { idempotency_key: r.idempotency_key });
        }
        r.superseded_by = req.idempotency_key;
        this.audit("send.superseded", a, null, a.engine, req.resolution as string,
                   { superseded: r.idempotency_key, by: req.idempotency_key });
      }
    }
    const now = this.o.now();
    a.sends = a.sends.filter((t) => t > now - DAY_MS);
    const last = a.sends.at(-1);
    if (a.sends.length >= this.o.maxSendsPerDay) deny(429, "RATE_LIMITED_LOCAL", "daily send cap reached");
    if (last !== undefined && now - last < this.o.minSendIntervalMs) {
      deny(429, "RATE_LIMITED_LOCAL", "minimum interval between sends not reached",
           { retry_after_s: Math.ceil((this.o.minSendIntervalMs - (now - last)) / 1000) });
    }
    const rec: LedgerRecord = {
      receipt_id: randomUUID(), engine: a.engine, tenant_id: tenantId, account_id: accountId, destination_id: d.id,
      destination_type: d.type, idempotency_key: req.idempotency_key, content_sha256: csha, status: "PENDING",
      message_id: null, server_ack: false, code: "IN_FLIGHT", fence: req.fence, sent_at: this.iso(now),
      synthetic: this.synthetic(a.engine), acct, superseded_by: null, reconciled: false,
    };
    this.st.ledger[lkey] = rec;
    a.sends.push(now);
    this.o.state.save(); // PENDING is durable before the engine is called (a crash => AMBIGUOUS on restart)
    const dest: Destination = { id: d.id, type: d.type, name: null, can_post: null };
    let res: EngineSendResult;
    const session = a.session as EngineSession;
    try {
      const call = req.kind === "text" ? session.sendText(dest, req.text as string)
        : session.sendMedia(dest, media as NonNullable<typeof media>);
      let timer: NodeJS.Timeout | undefined;
      const timeout = new Promise<EngineSendResult>((resolve) => {
        timer = setTimeout(() => resolve({ outcome: "AMBIGUOUS", message_id: null, server_ack: false,
                                           code: "SEND_TIMEOUT" }), this.o.sendTimeoutMs);
        timer.unref();
      });
      res = await Promise.race([call, timeout]);
      clearTimeout(timer);
    } catch (e) {
      res = { outcome: "AMBIGUOUS", message_id: null, server_ack: false, code: `ENGINE_ERROR_${(e as Error).name}` };
    }
    if (res.signal) this.onSignal(a, res.signal);
    rec.status = res.outcome;
    rec.message_id = res.message_id;
    rec.server_ack = res.server_ack;
    rec.code = res.code.slice(0, 64);
    this.o.state.save();
    this.audit(`send.${res.outcome.toLowerCase()}`, a, null, a.engine, rec.code,
               { idempotency_key: rec.idempotency_key, destination_type: d.type, content_sha256: csha,
                 fence: req.fence });
    return { receipt: this.record(rec), duplicate: false };
  }

  async reconcile(body: { tenant_id?: unknown; account_id?: unknown; idempotency_key?: unknown }) {
    const a = this.account(body.tenant_id, body.account_id);
    need(typeof body.idempotency_key === "string", "VALIDATION_FAILED", "idempotency_key is required");
    const r = this.st.ledger[this.o.state.ledgerKey(a.acct, body.idempotency_key)];
    if (!r) return { found: false, code: "NEVER_SENT", receipt: null }; // no record: the gateway never called the engine
    if (r.status === "SENT") return { found: true, code: "ALREADY_SENT", receipt: this.record(r) };
    if (r.status === "FAILED") return { found: false, code: "RECORDED_FAILED", receipt: this.record(r) };
    if (a.state !== "connected" || !a.session || a.engine !== r.engine) {
      return { found: null, code: "ENGINE_UNAVAILABLE_FOR_LOOKUP", receipt: this.record(r) };
    }
    if (capability(r.engine, r.destination_type, "lookup").status === "UNSUPPORTED") {
      return { found: null, code: "LOOKUP_UNSUPPORTED", receipt: this.record(r) };
    }
    let lk;
    try {
      lk = await a.session.lookup({ id: r.destination_id, type: r.destination_type, name: null, can_post: null },
                                  { message_id: r.message_id, content_sha256: r.content_sha256, sent_after: r.sent_at });
    } catch {
      return { found: null, code: "LOOKUP_FAILED", receipt: this.record(r) };
    }
    if (lk.found === true) {
      r.status = "SENT";
      r.message_id = lk.message_id ?? r.message_id;
      r.reconciled = true;
      r.code = "RECONCILED_SENT";
    } else if (lk.found === false) {
      r.status = "FAILED";
      r.reconciled = true;
      r.code = "RECONCILED_ABSENT";
    }
    this.o.state.save();
    this.audit("send.reconciled", a, null, r.engine, lk.found === null ? "UNRESOLVED_HOLD" : r.code,
               { idempotency_key: r.idempotency_key });
    return { found: lk.found, code: lk.found === null ? `UNRESOLVED:${lk.code}` : r.code, receipt: this.record(r) };
  }

  /** Stops every engine session (process shutdown). */
  async close(): Promise<void> {
    await Promise.all([...this.accounts.values()].map((a) => a.session?.stop().catch(() => undefined)));
  }
}
