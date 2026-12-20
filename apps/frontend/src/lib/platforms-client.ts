/**
 * Final mission FM-6 (pass 2): client for the fm-5 platform connector surface (/sandbox/v1/platforms/*). Nothing here
 * sends, publishes or calls a platform: dispatch is always refused (live publishing OFF), OAuth code exchange is
 * disabled, receipts and imports are synthetic. Disabled platforms (Instagram, Facebook, X, Telegram, Google SEO) are
 * refused with PLATFORM_DISABLED and the website with WEBSITE_SCOPE_PENDING by the backend.
 */
import type {
  PlatformCancelBody,
  PlatformChannelConfigList,
  PlatformChannelConfigUpdate,
  PlatformChannelConfigView,
  PlatformChannelHealthList,
  PlatformConfigEventList,
  PlatformConnectorList,
  PlatformFormatResultView,
  PlatformImportCreate,
  PlatformImportList,
  PlatformImportView,
  PlatformLimitList,
  PlatformNativeAnalyticsView,
  PlatformNativeFeedbackView,
  PlatformOAuthStartView,
  PlatformQuotaOp,
  PlatformQuotaView,
  PlatformReadinessView,
  PlatformReceiptCreate,
  PlatformRequeueBody,
  PlatformWorkOrderCreate,
  PlatformWorkOrderList,
  PlatformWorkOrderView,
} from "../contracts/generated";
import { sandboxGet, sandboxPost, sandboxPut } from "./sandbox-client";
import { TS_MS } from "./validators";

const q = (o: Record<string, string>) => new URLSearchParams(o).toString();
const seg = (s: string) => encodeURIComponent(s);

export const platformsApi = {
  connectors: () => sandboxGet<PlatformConnectorList>("platforms/connectors"),
  limits: () => sandboxGet<PlatformLimitList>("platforms/format-limits"),
  readiness: (b: string) => sandboxGet<PlatformReadinessView>(`platforms/readiness?${q({ brand_id: b })}`),
  health: (b: string) => sandboxGet<PlatformChannelHealthList>(`platforms/health?${q({ brand_id: b })}`),
  channels: (b: string) => sandboxGet<PlatformChannelConfigList>(`platforms/channels?${q({ brand_id: b })}`),
  configEvents: (b: string, ch: string) => sandboxGet<PlatformConfigEventList>(`platforms/channels/${seg(ch)}/config-events?${q({ brand_id: b })}`),
  updateConfig: (ch: string, body: PlatformChannelConfigUpdate) => sandboxPut<PlatformChannelConfigView>(`platforms/channels/${seg(ch)}/config`, body),
  oauthStart: (ch: string, b: string, key: string) => sandboxPost<PlatformOAuthStartView>(`platforms/channels/${seg(ch)}/oauth/start`, { brand_id: b || null }, key),
  validate: (platform: string, content: Record<string, unknown>, key: string) => sandboxPost<PlatformFormatResultView>(`platforms/validate/${seg(platform)}`, { content }, key),
  quota: (operations: PlatformQuotaOp[], key: string) => sandboxPost<PlatformQuotaView>("platforms/quota-check", { operations }, key),
  workOrders: (b: string) => sandboxGet<PlatformWorkOrderList>(`platforms/work-orders?${q({ brand_id: b, limit: "50" })}`),
  workOrder: (b: string, id: string) => sandboxGet<PlatformWorkOrderView>(`platforms/work-orders/${seg(id)}?${q({ brand_id: b })}`),
  createWorkOrder: (body: PlatformWorkOrderCreate, key: string) => sandboxPost<PlatformWorkOrderView>("platforms/work-orders", body, key),
  dispatch: (id: string, body: PlatformCancelBody, key: string) => sandboxPost<PlatformWorkOrderView>(`platforms/work-orders/${seg(id)}/dispatch`, body, key),
  cancel: (id: string, body: PlatformCancelBody, key: string) => sandboxPost<PlatformWorkOrderView>(`platforms/work-orders/${seg(id)}/cancel`, body, key),
  requeue: (id: string, body: PlatformRequeueBody, key: string) => sandboxPost<PlatformWorkOrderView>(`platforms/work-orders/${seg(id)}/requeue`, body, key),
  receipt: (id: string, body: PlatformReceiptCreate, key: string) => sandboxPost<PlatformWorkOrderView>(`platforms/work-orders/${seg(id)}/receipts`, body, key),
  imports: (b: string) => sandboxGet<PlatformImportList>(`platforms/imports?${q({ brand_id: b, limit: "50" })}`),
  createImport: (body: PlatformImportCreate, key: string) => sandboxPost<PlatformImportView>("platforms/imports", body, key),
  nativeAnalytics: (platform: string, b: string) => sandboxGet<PlatformNativeAnalyticsView>(`platforms/native/${seg(platform)}/analytics?${q({ brand_id: b })}`),
  nativeFeedback: (platform: string, b: string) => sandboxGet<PlatformNativeFeedbackView>(`platforms/native/${seg(platform)}/feedback?${q({ brand_id: b })}`),
};

/** Always shown next to Dispatch: the backend refuses it (live publishing OFF; production HOLD; T47/T50/T51 gates). */
export const DISPATCH_BLOCKER =
  "Dispatch is always refused (HTTP 409): live publishing is OFF and production is on HOLD; no request is ever sent. Publish manually and record a receipt instead.";
export const OAUTH_CALLBACK_BLOCKER =
  "OAuth code exchange is disabled: a callback only records the attempt outcome (no token is requested or stored, connected stays false) until a human authorizes the real YouTube client.";

/** Parse a JSON object typed by a human. */
export function parseObject(raw: string, label: string): { ok: true; value: Record<string, unknown> } | { ok: false; error: string } {
  try {
    const v: unknown = JSON.parse(raw || "{}");
    if (!v || typeof v !== "object" || Array.isArray(v)) return { ok: false, error: `${label} must be a JSON object` };
    return { ok: true, value: v as Record<string, unknown> };
  } catch {
    return { ok: false, error: `${label} must be valid JSON` };
  }
}

/** "kind=vault://…" lines -> credential refs (reference names only, never secret values). */
export function parseCredentialRefs(raw: string): { ok: true; value: { kind: string; ref: string }[] } | { ok: false; error: string } {
  const out: { kind: string; ref: string }[] = [];
  for (const line of raw.split("\n").map((l) => l.trim()).filter(Boolean)) {
    const i = line.indexOf("=");
    const kind = i > 0 ? line.slice(0, i).trim() : "";
    const ref = i > 0 ? line.slice(i + 1).trim() : "";
    if (!/^[a-z][a-z0-9_]{0,63}$/.test(kind)) return { ok: false, error: `Credential kind "${kind}" must be lowercase snake_case` };
    if (!ref.startsWith("vault://")) return { ok: false, error: `Credential "${kind}" must be a vault:// reference name, never a secret value` };
    if (out.some((x) => x.kind === kind)) return { ok: false, error: `Duplicate credential kind "${kind}"` };
    out.push({ kind, ref });
  }
  return { ok: true, value: out };
}

/** "method YYYY-MM-DDTHH:MM:SS.mmmZ" lines -> quota operations. */
export function parseQuotaOps(raw: string): { ok: true; value: PlatformQuotaOp[] } | { ok: false; error: string } {
  const out: PlatformQuotaOp[] = [];
  for (const line of raw.split("\n").map((l) => l.trim()).filter(Boolean)) {
    const [method, at] = line.split(/\s+/);
    if (!method || !at || !TS_MS.test(at)) return { ok: false, error: `"${line}": expected "<method> <UTC timestamp with ms>"` };
    out.push({ method, at });
  }
  if (out.length === 0) return { ok: false, error: "Add at least one operation" };
  return { ok: true, value: out };
}
