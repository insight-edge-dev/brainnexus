/**
 * Mission 39 lane G: EXPERIMENTAL WhatsApp gateway client (PROPOSED beyond RC4; sandbox, pre-T00).
 *
 * Routes: apps/backend/src/brain_nexus/sandbox/whatsapp_router.py (all under /sandbox/v1/whatsapp). Request bodies
 * use the generated contract types; the responses are untyped in the contract (`dict[str, Any]`), so the shapes
 * below follow publishing/whatsapp/store.py, config.py and adapter.py. Rules the UI keeps:
 * - the RC4 manual admin work order is the default path; the experimental engines ship disabled;
 * - nothing reads as connected unless the backend reports `connection_state: "connected"` for that account;
 * - capability statuses are shown exactly as returned (UNVERIFIED / UNSUPPORTED); nothing is presented as supported;
 * - a QR payload is returned only by POST …/qr (no-store); it is held in component memory for display only and
 *   dropped at its expiry, never written to storage.
 */
import { absentReason, type Optional } from "./optional";
import { intentKey, qs, registerErrorText, seg } from "./multiclient-client";
import { sandboxGet, sandboxPost, sandboxPut } from "./sandbox-client";
import type {
  WhatsAppFromApproval,
  WhatsAppPlannedJob,
  ReleasePlaceBody,
  ReleaseReceiptBody,
  ReleaseRequestBody,
  ReleaseSignBody,
  ReleaseStatus,
  ReleaseView,
  WhatsAppKillBody,
  WhatsAppManualReceiptBody,
  WhatsAppPackage,
  WhatsAppSettingsBody,
  WhatsAppSwitchBody, Alike, AlikeBody,
} from "../contracts/generated";

export type { WhatsAppKillBody, WhatsAppManualReceiptBody, WhatsAppSettingsBody, WhatsAppSwitchBody };

export const WA_ENGINES = ["baileys", "wwebjs"] as const;
export type WaEngine = (typeof WA_ENGINES)[number];
export const WA_MODES = ["manual", "experimental"] as const;
export const WA_DEST_TYPES = ["channel", "group", "community"] as const;
/** Gateway lifecycle plus the backend's initial `none`. */
export const WA_STATES = ["none", "init", "qr_pending", "connected", "disconnected", "revoked"] as const;
/** store.py DEST_RE; a channel id ends in @newsletter, a group or community id in @g.us. */
export const WA_DEST_RE = /^[0-9-]{5,60}@(newsletter|g\.us)$/;
/** adapter.py WA_URL. */
export const WA_PLACEMENT_URL = /^https:\/\/(www\.)?whatsapp\.com\/channel\/[A-Za-z0-9]{10,64}(\/[0-9]{1,12})?$/;
/** Roles: store.py MANAGE_ROLES (human tenant_admin); adapter.py manual receipt (human publisher). */
export const WA_ROLES = {
  manage: { anyOf: ["tenant_admin"], what: "Managing a WhatsApp account (settings, connect, QR, engine switch, revoke, enforcement, kill switch)" },
  receipt: { anyOf: ["publisher"], what: "Recording a WhatsApp manual placement receipt" },
} as const;

export interface WaReadiness {
  status: string;
  env?: string | null;
  experimental_allowed?: boolean | null;
  experimental_reason?: string | null;
  gateway_flag?: boolean | null;
  gateway_url?: string | null;
  transport?: string | null;
  /** Keyed by secret NAME (BN_WA_GATEWAY_SECRET) → present / absent; never a value. */
  credentials?: Record<string, string> | null;
  default_path?: string | null;
  live_publishing_enabled?: boolean | null;
  engine_real_sends?: string | null;
  platform_terms?: string | null;
}

export interface WaLease {
  lease_id?: string | null;
  engine?: string | null;
  fence?: number | null;
  holder?: string | null;
  acquired_at?: string | null;
  heartbeat_at?: string | null;
  expires_at?: string | null;
  released_at?: string | null;
  active?: boolean | null;
  version?: number | null;
}

export interface WaGatewayView {
  engine?: string | null;
  state?: string | null;
  test_account?: boolean | null;
  healthy?: boolean | null;
  restarts?: number | null;
  last_error?: string | null;
  qr_available?: boolean | null;
  kill_switch?: string | null;
  blocked?: string | null;
  fence?: number | null;
  synthetic?: boolean | null;
  /** Present instead of the fields above when the gateway did not answer (e.g. GATEWAY_UNREACHABLE). */
  error?: string | null;
}

export interface WaAccount {
  account_id: string;
  brand_id?: string | null;
  mode?: string | null;
  engine?: string | null;
  connection_state?: string | null;
  test_account?: boolean | null;
  destination_id?: string | null;
  destination_type?: string | null;
  enforcement_code?: string | null;
  enforcement_at?: string | null;
  enforcement_until?: string | null;
  transport?: string | null;
  synthetic?: boolean | null;
  live_enabled?: boolean | null;
  created_by?: string | null;
  version?: number | null;
  created_at?: string | null;
  updated_at?: string | null;
  lease?: WaLease | null;
  kill_switch?: string | null;
  blocked?: string | null;
  unresolved_ambiguous?: string[] | null;
  gateway?: WaGatewayView | null;
}

export interface WaAccountList {
  items: WaAccount[];
}

export interface WaQr {
  account_id: string;
  qr: string;
  expires_at: string;
  synthetic?: boolean | null;
}

export interface WaCapability {
  engine: string;
  destination_type: string;
  operation: string;
  status: string;
  policy?: string | null;
  evidence?: { url?: string | null; accessed?: string | null; note?: string | null }[] | null;
}

export interface WaCapabilities {
  account_id: string;
  engine?: string | null;
  mode?: string | null;
  items: WaCapability[];
}

export interface WaDestination {
  id: string;
  type: string;
  name?: string | null;
  can_post?: boolean | null;
}

export interface WaDestinations {
  account_id: string;
  items: WaDestination[];
}

export interface WaLeaseView {
  account_id: string;
  engine?: string | null;
  lease?: WaLease | null;
  unresolved_ambiguous?: string[] | null;
  blocked?: string | null;
}

export interface WaLedgerRow {
  seq: number;
  job_id?: string | null;
  attempt?: number | null;
  path?: string | null;
  engine?: string | null;
  fence?: number | null;
  gateway_key?: string | null;
  content_sha256?: string | null;
  state: string;
  code?: string | null;
  message_id?: string | null;
  synthetic?: boolean | null;
  actor_id?: string | null;
  created_at?: string | null;
}

export interface WaEvent {
  seq: number;
  event: string;
  engine?: string | null;
  code?: string | null;
  source?: string | null;
  actor_id?: string | null;
  created_at?: string | null;
}

export interface WaKillResult {
  scope: string;
  key: string;
  engaged: boolean;
  pushed_to_gateway?: string[] | null;
}

export interface WaManualReceiptResult {
  job_id: string;
  state: string;
  placement_url?: string | null;
  synthetic?: boolean | null;
  next?: string | null;
}

export const WA_CONTRACT = {
  readiness: "GET /sandbox/v1/whatsapp/readiness",
  accounts: "GET /sandbox/v1/whatsapp/accounts?brand_id",
  capabilities: "GET /sandbox/v1/whatsapp/accounts/{account_id}/capabilities",
  destinations: "GET /sandbox/v1/whatsapp/accounts/{account_id}/destinations",
  ledger: "GET /sandbox/v1/whatsapp/accounts/{account_id}/ledger",
  events: "GET /sandbox/v1/whatsapp/accounts/{account_id}/events",
} as const;

/** Connected only when the backend reports it for this account; every other state (or none) is not connected. */
export function isConnected(a: Pick<WaAccount, "connection_state"> | null | undefined): boolean {
  return !!a && a.connection_state === "connected";
}

/** Only an inline PNG data URL is rendered as an image; anything else is shown as text (never as a link). */
export function safeQrImage(v: string | null | undefined): string | null {
  return typeof v === "string" && /^data:image\/png;base64,[A-Za-z0-9+/=]{16,200000}$/.test(v) ? v : null;
}

/** Seconds until a QR expires (0 when expired or unparsable: an unparsable expiry is treated as expired). */
export function qrSecondsLeft(expiresAt: string | null | undefined, now: number = Date.now()): number {
  const t = typeof expiresAt === "string" ? Date.parse(expiresAt) : NaN;
  return Number.isNaN(t) ? 0 : Math.max(0, Math.floor((t - now) / 1000));
}

/** Why an engine switch is not offered (null = the backend may still refuse). Never offered past an ambiguous send. */
export function switchBlock(a: WaAccount): string | null {
  if ((a.unresolved_ambiguous ?? []).length) return `${a.unresolved_ambiguous!.length} send(s) have an unknown outcome (HOLD): reconcile or resolve them in Publishing history first. An engine switch is never used to bypass an ambiguous send.`;
  if (a.blocked) return `An enforcement signal (${a.blocked}) blocks every engine; switching engines is never used to evade it.`;
  if (a.mode !== "experimental") return "The account is on the manual work-order path.";
  return null;
}

/** Why connect is not offered (null = the backend decides). */
export function connectBlock(a: WaAccount, readiness: WaReadiness | null): string | null {
  if (readiness && readiness.experimental_allowed === false) return `The experimental engines are hard-disabled here${readiness.experimental_reason ? ` (${readiness.experimental_reason})` : ""}.`;
  if (a.mode !== "experimental" || !a.engine) return "Configure experimental mode and an engine first.";
  if (a.kill_switch) return `A kill switch is engaged (${a.kill_switch}).`;
  if (a.blocked) return `An enforcement signal (${a.blocked}) blocks every engine.`;
  if (a.connection_state === "connected") return "Already connected.";
  return null;
}

/** Client-side checks that mirror WhatsAppSettingsBody and store.configure (the backend still decides). */
export function settingsErrors(v: { mode: string; engine: string; destType: string; destId: string; reason: string }): string[] {
  const e: string[] = [];
  if (!(WA_MODES as readonly string[]).includes(v.mode)) e.push("Mode: manual or experimental");
  if (v.mode === "experimental" && !(WA_ENGINES as readonly string[]).includes(v.engine)) e.push("Engine: experimental mode needs baileys or wwebjs");
  if (!!v.destType !== !!v.destId.trim()) e.push("Destination: type and id go together");
  if (v.destId.trim()) {
    if (!WA_DEST_RE.test(v.destId.trim())) e.push("Destination id: digits then @newsletter (channel) or @g.us (group, community)");
    else if ((v.destType === "channel") !== v.destId.trim().endsWith("@newsletter")) e.push("Destination id does not match its type");
  }
  const r = v.reason.trim().length;
  if (r < 3 || r > 500) e.push("Reason: 3 to 500 characters (recorded in the audit trail)");
  return e;
}

/** Client-side checks that mirror WhatsAppManualReceiptBody and adapter.record_manual_receipt. */
export function receiptErrors(v: { url: string; observedAt: string; note: string }, now: number = Date.now()): string[] {
  const e: string[] = [];
  if (!WA_PLACEMENT_URL.test(v.url.trim())) e.push("Placement URL: a WhatsApp Channel update URL (https://whatsapp.com/channel/…)");
  const t = Date.parse(v.observedAt);
  if (Number.isNaN(t)) e.push("Observed at: a date and time");
  else if (t > now) e.push("Observed at: cannot be in the future");
  if (v.note.length > 500) e.push("Note: at most 500 characters");
  return e;
}

async function optional<T>(path: string, what: string): Promise<Optional<T>> {
  try {
    return { available: true, data: await sandboxGet<T>(path) };
  } catch (e) {
    const r = absentReason(e, what);
    if (r) return { available: false, reason: r };
    throw e;
  }
}

const A = (id: string) => `whatsapp/accounts/${seg(id)}`;

export const whatsappApi = {
  readiness: () => optional<WaReadiness>("whatsapp/readiness", "WhatsApp gateway readiness"),
  accounts: (brandId: string) => sandboxGet<WaAccountList>(`whatsapp/accounts${qs({ brand_id: brandId })}`),
  account: (id: string) => sandboxGet<WaAccount>(A(id)),
  status: (id: string) => sandboxGet<WaAccount>(`${A(id)}/status`),
  capabilities: (id: string) => sandboxGet<WaCapabilities>(`${A(id)}/capabilities`),
  destinations: (id: string) => sandboxGet<WaDestinations>(`${A(id)}/destinations`),
  lease: (id: string) => sandboxGet<WaLeaseView>(`${A(id)}/lease`),
  ledger: (id: string, limit = 50) => sandboxGet<{ items: WaLedgerRow[] }>(`${A(id)}/ledger${qs({ limit })}`),
  events: (id: string, limit = 50) => sandboxGet<{ items: WaEvent[] }>(`${A(id)}/events${qs({ limit })}`),
  settings: (id: string, body: WhatsAppSettingsBody) => sandboxPut<WaAccount>(`${A(id)}/settings`, body),
  connect: (id: string) => sandboxPost<WaAccount>(`${A(id)}/connect`, {}, intentKey("wa-connect")),
  qr: (id: string) => sandboxPost<WaQr>(`${A(id)}/qr`, {}, intentKey("wa-qr")),
  switchEngine: (id: string, body: WhatsAppSwitchBody) => sandboxPost<WaAccount>(`${A(id)}/lease/switch`, body, intentKey("wa-switch")),
  release: (id: string) => sandboxPost<WaAccount>(`${A(id)}/lease/release`, {}, intentKey("wa-release")),
  revoke: (id: string, reason: string) => sandboxPost<WaAccount>(`${A(id)}/revoke`, { reason }, intentKey("wa-revoke")),
  clearEnforcement: (id: string, reason: string) => sandboxPost<WaAccount>(`${A(id)}/enforcement/clear`, { reason }, intentKey("wa-clear")),
  killSwitch: (body: WhatsAppKillBody) => sandboxPost<WaKillResult>("whatsapp/kill-switch", body, intentKey("wa-kill")),
  manualReceipt: (jobId: string, body: WhatsAppManualReceiptBody) => sandboxPost<WaManualReceiptResult>(`whatsapp/jobs/${seg(jobId)}/manual-receipt`, body, intentKey("wa-receipt")),
  fromApproval: (body: WhatsAppFromApproval, key: string) => sandboxPost<WhatsAppPlannedJob>("whatsapp/jobs/from-approval", body, key),
  alike: (jobId: string, body: AlikeBody) => sandboxPost<Alike>(`whatsapp/jobs/${seg(jobId)}/alike`, body, intentKey("wa-alike")),
  contentPackage: (jobId: string) => sandboxGet<WhatsAppPackage>(`whatsapp/jobs/${seg(jobId)}/package`),
};

/** Same-origin address of the package (ZIP: instructions, exact text, file). */
export function whatsappPackageUrl(jobId: string): string | null {
  return /^[0-9a-f-]{36}$/.test(jobId) ? `/api/sandbox/whatsapp/jobs/${jobId}/package/download` : null;
}

/** Release by hand of one item (PROPOSED ADR-0075; closed by default; the backend decides every step). Same steps for every platform. */
export type ReleasePlatform = "whatsapp" | "youtube" | "telegram" | "facebook";
export const releaseApi = (platform: ReleasePlatform) => ({
  status: (jobId: string) => sandboxGet<ReleaseStatus>(`${platform}/jobs/${seg(jobId)}/release`),
  request: (jobId: string, body: ReleaseRequestBody) => sandboxPost<ReleaseView>(`${platform}/jobs/${seg(jobId)}/release`, body, intentKey("release-ask")),
  sign: (id: string, step: "review" | "go", body: ReleaseSignBody) => sandboxPost<ReleaseView>(`${platform}/releases/${seg(id)}/${step}`, body, intentKey(`release-${step}`)),
  place: (id: string, body: ReleasePlaceBody) => sandboxPost<ReleaseView>(`${platform}/releases/${seg(id)}/place`, body, intentKey("release-place")),
  receipt: (id: string, body: ReleaseReceiptBody) => sandboxPost<ReleaseView>(`${platform}/releases/${seg(id)}/receipt`, body, intentKey("release-receipt")),
  stop: (id: string, step: "not-placed" | "revoke", reason: string) => sandboxPost<ReleaseView>(`${platform}/releases/${seg(id)}/${step}`, { reason }, intentKey(`release-${step}`)),
});

/** Plain-language meaning of ledger states and codes the console shows (HOLD / fence / manual path). */
export const WA_LEDGER_TEXT: Record<string, string> = {
  MANUAL_WORK_ORDER: "Manual admin work order issued (the default path): a human posts and records the receipt.",
  MANUAL_RECEIPT: "A human publisher recorded a test receipt.",
  REQUESTED: "Send requested from the engine.",
  SENT: "The engine reported the send (test data).",
  AMBIGUOUS: "Outcome unknown: never resent before reconciliation.",
  RECONCILED_SENT: "Reconciled: the platform has the update.",
  RECONCILED_ABSENT: "Reconciled: the platform does not have the update.",
  RECONCILE_UNRESOLVED_HOLD: "HOLD: reconciliation could not decide; a human must resolve it.",
  HUMAN_RESOLVED: "Resolved by a human.",
  REFUSED: "Refused before sending.",
  FAILED: "Failed.",
};

registerErrorText({
  WAITS_FOR_RELEASE: "This is a real publication. It waits until a person may post it by hand; the system never uses it for a rehearsal.",
  MANUAL_RELEASE_CLOSED: "Real posting is closed in this installation.",
  MANUAL_RELEASE_OPEN: "A person is about to publish this by hand; the system does not touch it until that is finished.",
  MANUAL_WORK_ORDER_ISSUED: "The work order is with a person who posts by hand.",
  MANUAL_NOT_PLACED: "The person who held the work order recorded that nothing was posted.",
  SIGNED_IN_PERSON_REQUIRED: "Only a person signed in through the identity provider can do this.",
  RELEASE_ROLE_REQUIRED: "Your account does not have the role for this step.",
  SAME_PERSON: "Another person must do this step.",
  AUTHOR_NOT_KNOWN: "The person who made this is not signed in through the identity provider, so nobody can check that the reviewer is someone else.",
  ANOTHER_RELEASE_IS_OPEN: "One release at a time: finish or stop the open one first.",
  ALREADY_PUBLISHED: "This text or file was already posted to this channel.",
  SYNTHETIC_ITEM: "This is practice material. It can never be posted.",
  RIGHTS_NOT_CLEARED: "The rights of a file are not cleared for this platform.",
  HUMAN_REQUIRED: "Only a human tenant administrator manages WhatsApp accounts (service and client principals are refused).",
  HUMAN_PUBLISHER_REQUIRED: "Only a human publisher records a WhatsApp placement receipt.",
  NOT_EXPERIMENTAL: "The account is on the manual work-order path: configure experimental mode and an engine first.",
  USE_ENGINE_SWITCH: "An engine holds the lease: change engines with the audited engine switch, not the settings form.",
  SAME_ENGINE: "That engine is already selected.",
  ACCOUNT_BLOCKED: "An enforcement signal blocks every engine on this account; switching engines never evades it. A human must review and clear it.",
  AMBIGUOUS_SEND_UNRESOLVED: "A send has an unknown outcome: reconcile or resolve it first (never a blind engine switch).",
  REASON_REQUIRED: "A reason is required (an engine switch needs at least 10 characters).",
  LEASE_HELD: "Another engine holds the publishing lease.",
  NO_ACTIVE_LEASE: "There is no active lease to release.",
  NOT_BLOCKED: "There is no enforcement block on this account.",
  KILL_SWITCH_TENANT: "The WhatsApp kill switch is engaged for this client.",
  KILL_SWITCH_ACCOUNT: "The WhatsApp kill switch is engaged for this account.",
  KILL_SWITCH_PLATFORM: "A platform or global kill switch stops WhatsApp.",
  GATEWAY_UNREACHABLE: "The WhatsApp gateway did not answer (it is loopback-only and ships disabled).",
  QR_NOT_AVAILABLE: "No pairing code is available: the session is not waiting for pairing.",
  NOT_CONNECTED: "The engine is not connected.",
  DESTINATION_INVALID: "The destination id does not match its type.",
  DESTINATION_REFUSED_BY_POLICY: "Direct messages are refused by policy.",
  HARD_DISABLED_IN_STAGING: "The experimental WhatsApp engines are hard-disabled in staging.",
  HARD_DISABLED_IN_PRODUCTION: "The experimental WhatsApp engines are hard-disabled in production.",
  FENCE_STALE: "A newer engine lease exists: this holder was fenced out and must not send (the outcome is reconciled, never resent).",
  RECONCILIATION_REQUIRED: "The last attempt is ambiguous: reconcile before any new attempt.",
  LIVE_PUBLISHING_OFF: "A real placement receipt cannot be recorded while live publishing is OFF (production HOLD).",
  PLACEMENT_URL_INVALID: "Not a WhatsApp Channel update URL.",
  OBSERVED_AT_INVALID: "The observation time needs a timezone and cannot be in the future.",
  ASSET_HASH_MISMATCH: "The receipt's asset hash differs from the job's.",
  NO_OPEN_WORK_ORDER: "This job has no open manual work order.",
  NOT_A_WHATSAPP_JOB: "This publication job is not a WhatsApp job.",
  REAL_SEND_REQUIRES_LIVE_GATE: "Real sending is refused until it was approved with a real test delivery.",
});
