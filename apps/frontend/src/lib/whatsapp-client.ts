/**
 * Mission 39 lane G: EXPERIMENTAL WhatsApp connection client (PROPOSED beyond RC4; sandbox, pre-T00).
 *
 * The WhatsApp gateway lane (apps/whatsapp-gateway, loopback only, ships disabled) has no backend routes in the
 * contract yet. This module is the explicit, typed statement of the routes the UI needs; they are INFERRED by this
 * lane, not a published contract. Until the backend serves them:
 * - a route-level 404/405 (`HTTP_404`) renders "Experimental, disabled" with the needed contract named;
 * - nothing is ever shown as connected unless the backend reports `state: "connected"` for that connection.
 * WhatsApp does not allow unofficial clients: the RC4 path for WhatsApp Channels stays the manual admin work order.
 *
 * Inferred routes (all under /sandbox/v1, development tokens only):
 *   GET  whatsapp/status                                    gateway status, engines, enabled flag, reasons
 *   GET  whatsapp/capabilities                              engine × destination × operation matrix with evidence
 *   GET  whatsapp/connections?brand_id=                     connections of the brand's WhatsApp accounts
 *   POST whatsapp/accounts/{account_id}/connect {engine}    start pairing (test accounts only)
 *   POST whatsapp/connections/{connection_id}/disconnect {reason}
 *   POST whatsapp/connections/{connection_id}/revoke {reason}  (terminal; destroys session material)
 */
import { absentReason, type Optional } from "./optional";
import { intentKey, qs, registerErrorText, seg } from "./multiclient-client";
import { sandboxGet, sandboxPost } from "./sandbox-client";

export const WA_ENGINES = ["baileys", "wwebjs"] as const;
export type WaEngine = (typeof WA_ENGINES)[number];
/** Gateway lifecycle (apps/whatsapp-gateway/src/types.ts LIFECYCLE on the WA lane branch). */
export const WA_STATES = ["init", "qr_pending", "connected", "disconnected", "revoked"] as const;

export interface WaReason {
  code: string;
  detail?: string | null;
}
export interface WaStatus {
  enabled: boolean;
  experimental?: boolean | null;
  engines?: string[] | null;
  gateway_reachable?: boolean | null;
  reasons?: WaReason[] | null;
  live_enabled?: false | null;
  synthetic?: boolean | null;
}
export interface WaCapability {
  engine: string;
  destination_type: string;
  operation: string;
  status: "SUPPORTED" | "UNSUPPORTED" | "UNVERIFIED" | string;
  policy?: string | null;
  evidence?: { url?: string | null; accessed?: string | null; note?: string | null }[] | null;
}
export interface WaCapabilityList {
  items: WaCapability[];
}
export interface WaConnection {
  connection_id: string;
  account_id: string;
  brand_id?: string | null;
  engine?: string | null;
  state?: string | null;
  healthy?: boolean | null;
  last_error?: string | null;
  signal?: string | null;
  /** A pairing image the backend may provide while state is qr_pending (data:image/png;base64 only). */
  qr_image?: string | null;
  updated_at?: string | null;
  synthetic?: boolean | null;
}
export interface WaConnectionList {
  items: WaConnection[];
}

export const WA_CONTRACT = {
  status: "GET /sandbox/v1/whatsapp/status",
  capabilities: "GET /sandbox/v1/whatsapp/capabilities",
  connections: "GET /sandbox/v1/whatsapp/connections?brand_id",
  connect: "POST /sandbox/v1/whatsapp/accounts/{account_id}/connect",
  disconnect: "POST /sandbox/v1/whatsapp/connections/{connection_id}/disconnect",
  revoke: "POST /sandbox/v1/whatsapp/connections/{connection_id}/revoke",
} as const;

async function optional<T>(path: string, what: string): Promise<Optional<T>> {
  try {
    return { available: true, data: await sandboxGet<T>(path) };
  } catch (e) {
    const r = absentReason(e, what);
    if (r) return { available: false, reason: r };
    throw e;
  }
}

/** Only an inline PNG data URL is rendered as the pairing image; anything else is ignored. */
export function safeQrImage(v: string | null | undefined): string | null {
  return typeof v === "string" && /^data:image\/png;base64,[A-Za-z0-9+/=]{16,200000}$/.test(v) ? v : null;
}

/** Connected only when the backend says so for this exact connection; anything else is not connected. */
export function isConnected(c: WaConnection | null | undefined): boolean {
  return !!c && c.state === "connected";
}

export const whatsappApi = {
  status: () => optional<WaStatus>("whatsapp/status", "WhatsApp gateway status"),
  capabilities: () => optional<WaCapabilityList>("whatsapp/capabilities", "WhatsApp capability"),
  connections: (brandId: string) => optional<WaConnectionList>(`whatsapp/connections${qs({ brand_id: brandId })}`, "WhatsApp connection"),
  connect: (accountId: string, engine: WaEngine) => sandboxPost<WaConnection>(`whatsapp/accounts/${seg(accountId)}/connect`, { engine }, intentKey("wa-connect")),
  disconnect: (id: string, reason: string) => sandboxPost<WaConnection>(`whatsapp/connections/${seg(id)}/disconnect`, { reason }, intentKey("wa-disconnect")),
  revoke: (id: string, reason: string) => sandboxPost<WaConnection>(`whatsapp/connections/${seg(id)}/revoke`, { reason }, intentKey("wa-revoke")),
};

registerErrorText({
  WHATSAPP_GATEWAY_DISABLED: "The experimental WhatsApp gateway is disabled in this build.",
  ENGINE_BLOCKED: "WhatsApp restricted or rate-limited this account: every engine is blocked for it (never evaded by switching engines).",
  REFUSED_BY_POLICY: "The gateway refuses this operation by policy (e.g. direct messages).",
});
