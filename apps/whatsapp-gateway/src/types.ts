/**
 * Shared engine contract of the BRAIN NEXUS WhatsApp gateway (Mission 39 lane WA; EXPERIMENTAL / PROPOSED beyond RC4).
 *
 * WhatsApp does not allow unofficial clients (https://faq.whatsapp.com/1217634902127718, accessed 2026-12-22): both
 * engines here are unofficial clients, so the gateway ships disabled, refuses staging/production, and is only ever
 * exercised with fake engines in tests. The RC4 path for WhatsApp Channels stays the manual admin work order (C102).
 */

export type EngineName = "baileys" | "wwebjs";
export const ENGINES: readonly EngineName[] = ["baileys", "wwebjs"];

/** Connection lifecycle. Allowed transitions: see LIFECYCLE. */
export type ConnectionState = "init" | "qr_pending" | "connected" | "disconnected" | "revoked";
export const LIFECYCLE: Readonly<Record<ConnectionState, readonly ConnectionState[]>> = {
  init: ["qr_pending", "connected", "disconnected", "revoked"],
  qr_pending: ["connected", "disconnected", "revoked", "qr_pending"],
  connected: ["disconnected", "revoked"],
  disconnected: ["init", "qr_pending", "connected", "revoked"],
  revoked: [],
};

export type DestinationType = "channel" | "group" | "community" | "direct";
export const DESTINATION_TYPES: readonly DestinationType[] = ["channel", "group", "community", "direct"];

export type CapabilityStatus = "SUPPORTED" | "UNSUPPORTED" | "UNVERIFIED";
export type Operation = "discover" | "send_text" | "send_media" | "lookup";

export interface Evidence {
  url: string;
  accessed: string;
  note: string;
}

export interface Capability {
  engine: EngineName;
  destination_type: DestinationType;
  operation: Operation;
  status: CapabilityStatus;
  /** REFUSED_BY_POLICY: the gateway refuses it whatever the library can do (e.g. direct messages). */
  policy: "EXPERIMENTAL_TEST_ACCOUNT_ONLY" | "REFUSED_BY_POLICY";
  evidence: Evidence[];
}

export interface Destination {
  id: string;
  type: DestinationType;
  name: string | null;
  /** Whether the connected account can post there, if the engine reports it; null = not reported. */
  can_post: boolean | null;
}

export interface MediaInput {
  mime: string;
  sha256: string;
  data: Buffer;
  caption: string | null;
  filename: string | null;
}

/** What an engine returns for one send. AMBIGUOUS: the request may have reached WhatsApp (never resent blindly). */
export interface EngineSendResult {
  outcome: "SENT" | "FAILED" | "AMBIGUOUS";
  message_id: string | null;
  server_ack: boolean;
  code: string;
  signal?: EngineSignal;
}

export interface LookupResult {
  found: boolean | null;
  message_id: string | null;
  code: string;
}

/**
 * Signals from an engine. ENFORCEMENT_* and RATE_LIMITED block the account for ALL engines (never evaded by
 * switching engines). LOGGED_OUT revokes. CONNECTION_REPLACED stops auto-reconnect.
 */
export type SignalCode =
  | "ENFORCEMENT_BANNED"
  | "ENFORCEMENT_RESTRICTED"
  | "ENFORCEMENT_TOS_BLOCK"
  | "RATE_LIMITED"
  | "LOGGED_OUT"
  | "CONNECTION_REPLACED"
  | "RECOVERY_EXHAUSTED";

export interface EngineSignal {
  code: SignalCode;
  detail: string;
  retry_after_s?: number;
}

export const BLOCKING_SIGNALS: ReadonlySet<SignalCode> = new Set<SignalCode>([
  "ENFORCEMENT_BANNED",
  "ENFORCEMENT_RESTRICTED",
  "ENFORCEMENT_TOS_BLOCK",
  "RATE_LIMITED",
]);

export interface EngineHealth {
  state: ConnectionState;
  healthy: boolean;
  last_error: string | null;
  restarts: number;
  since: string;
}

export interface EngineEvents {
  state(s: ConnectionState, detail: string): void;
  /** QR payload: held in memory for the authorized operator only; never logged, never audited. */
  qr(payload: string): void;
  signal(s: EngineSignal): void;
}

/** Key/value store an engine may use for its session material (encrypted at rest by the gateway). */
export interface SessionVault {
  read(name: string): Promise<Buffer | null>;
  write(name: string, data: Buffer): Promise<void>;
  remove(name: string): Promise<void>;
  list(prefix: string): Promise<string[]>;
  /** A private directory for engines that need a filesystem (Chromium userDataDir). */
  directory(sub: string): Promise<string>;
}

export interface EngineContext {
  tenantId: string;
  accountId: string;
  vault: SessionVault;
  events: EngineEvents;
}

export interface EngineSession {
  readonly engine: EngineName;
  start(): Promise<void>;
  stop(): Promise<void>;
  /** Unlink the device at WhatsApp when connected (best effort); the gateway deletes the session files after. */
  logout(): Promise<void>;
  health(): EngineHealth;
  discover(): Promise<Destination[]>;
  sendText(dest: Destination, text: string): Promise<EngineSendResult>;
  sendMedia(dest: Destination, media: MediaInput): Promise<EngineSendResult>;
  lookup(dest: Destination, marker: { message_id: string | null; content_sha256: string; sent_after: string }):
    Promise<LookupResult>;
}

export interface EngineFactory {
  readonly name: EngineName;
  /** true only for the fake engine used in tests and mock mode. */
  readonly synthetic: boolean;
  create(ctx: EngineContext): EngineSession;
}

/** Normalized receipt (both engines). synthetic is true for the fake engine. */
export interface Receipt {
  receipt_id: string;
  engine: EngineName;
  tenant_id: string;
  account_id: string;
  destination_id: string;
  destination_type: DestinationType;
  idempotency_key: string;
  content_sha256: string;
  status: "SENT" | "AMBIGUOUS" | "FAILED";
  message_id: string | null;
  server_ack: boolean;
  code: string;
  fence: number;
  sent_at: string;
  synthetic: boolean;
}

export class GatewayError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: Record<string, unknown> | undefined;
  constructor(status: number, code: string, message: string, details?: Record<string, unknown>) {
    super(message);
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

export const ID_RE = /^[A-Za-z0-9][A-Za-z0-9_.:-]{1,79}$/;
export const SHA_RE = /^[0-9a-f]{64}$/;
