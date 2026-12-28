/**
 * Hermetic stateful backend for the Mission 37 connected specs (connected-fixtures project). Every BFF request is
 * answered here; nothing reaches the live sandbox or any external host. Shapes follow the backend response models in
 * apps/backend/src/brain_nexus/sandbox/multiclient_router.py and memory/knowledge_router.py. Ids use the `fx-` prefix.
 * These are synthetic test fixtures, not evidence of any backend behaviour.
 */
import type { Page, Request } from "@playwright/test";
import { NO_SERVER } from "./activation";
import { setting } from "./ai-governance";
import { baseFixtures } from "./connected-backend";
import { workGets } from "./work";

export const T = "2026-12-21T10:00:00.000Z";

export interface Call {
  method: string;
  path: string;
  search: string;
  body: unknown;
  headers: Record<string, string>;
}

export type Reply = { status?: number; body: unknown } | undefined;
export type Handler = (c: Call, req: Request) => Reply;

export function err(status: number, code: string, message: string): Reply {
  return { status, body: { error_code: code, message, correlation_id: "fx-corr-0001", retryable: false, details: null } };
}

export const CTX_ADMIN = { actor_id: "fx-admin", roles: ["platform_admin"], scopes: [{ tenant_id: "platform-operator", brand_id: null, property_id: null }], synthetic: true };
export const CTX_EDITOR = { actor_id: "fx-editor", roles: ["tenant_admin", "brand_editor", "publisher"], scopes: [{ tenant_id: "fx-client-a", brand_id: null, property_id: null }], synthetic: true };
export const CTX_VIEWER = { actor_id: "fx-viewer", roles: ["client_viewer"], scopes: [{ tenant_id: "fx-client-a", brand_id: "fx-brand-a", property_id: null }], synthetic: true };
export const CTX_APPROVER = { actor_id: "fx-approver", roles: ["sandbox_approver", "brand_editor"], scopes: [{ tenant_id: "fx-client-a", brand_id: "fx-brand-a", property_id: null }], synthetic: true };

const counts = { brands: 1, accounts: 2, connected_accounts: 0, automations: 1, running_runs: 0, failed_runs: 1, pending_approvals: 2, members: 3 };

export function summary(i: number, status = "active") {
  return { tenant_id: `fx-client-${i}`, name: `fx-client-${i}`, display_name: `Fixture Client ${i}`, status, status_reason: null, plan_id: "fx-plan-std", version: 1, created_at: T, updated_at: T, counts };
}

export const OVERVIEW = {
  clients: { total: 3, onboarding: 0, active: 2, suspended: 1, archived: 0 },
  active_plans: 1,
  totals: { ...counts },
  provider_requests: { mock: 42, real: 0, cost_microcredits_real: 0 },
  credits: { allocated_microcredits: 3000000, spend_limit_microcredits: 1500000 },
  recent_audit: [{ tenant_id: "fx-client-a", event_type: "client.created", actor_id: "fx-admin", created_at: T }],
  infrastructure: { status: "ok", database: "ok", temporal: "ok", objectstore: "ok", worker_heartbeat: "ok", watchdog_last_seen: T },
  governance: { production: "HOLD", live_publishing: false, paid_execution: false, commercial_activation: false },
};

export function client(status = "active", version = 3) {
  return {
    tenant_id: "fx-client-a",
    name: "fx-client-a",
    display_name: "Fixture Client A",
    status,
    status_reason: null,
    plan_id: "fx-plan-std",
    settings: {},
    paid_execution_enabled: false,
    publishing_enabled: false,
    version,
    entitlements: { plan_id: "fx-plan-std", credit_allocation_microcredits: 1000000, spend_limit_microcredits: 500000, max_brands: 5, max_accounts: 20, max_automations: 10, max_concurrent_runs: 2, version: 4 },
    brands: [
      { brand_id: "fx-brand-a", name: "Fixture Brand A", status: "active", settings: { language: "en" }, version: 2 },
      { brand_id: "fx-brand-b", name: "Fixture Brand B", status: "active", settings: {}, version: 1 },
    ],
  };
}

export const PLANS = { items: [{ plan_id: "fx-plan-std", name: "Fixture Standard", description: null, entitlements: {}, limits: { max_brands: 5 }, price_status: "PENDING_OWNER", active: true, version: 2 }] };

export const LIFECYCLE = { items: [{ event_id: "fx-life-1", from_status: "onboarding", to_status: "active", reason: "fixture onboarding complete", actor_id: "fx-admin", created_at: T }] };

export const CONNECTORS = {
  items: [
    { platform: "youtube", label: "YouTube", state: "ENABLED_PLANNING", reason: "planning scope; live publishing OFF", live_enabled: false, oauth_supported: true, planning_channel_count: 3, publishing_method: "API_PREPARED_DISABLED", fallback_method: "MANUAL_ADMIN", analytics_source: "DISABLED", feedback_source: "DISABLED", sources: [] },
    { platform: "instagram", label: "Instagram", state: "DISABLED_BY_SCOPE", reason: "disabled by client scope (other_platforms_off)", live_enabled: false, oauth_supported: false, planning_channel_count: 0, publishing_method: "NONE", fallback_method: "NONE", analytics_source: "NONE", feedback_source: "NONE", sources: [] },
  ],
  live_publishing_enabled: false,
};

/** What the server says with an account (publishing/accounts.py): the state that is really there, and where it can go. */
const NEXT: Record<string, string[]> = {
  draft: ["archived", "disabled", "pending_authorization"], pending_authorization: ["archived", "connected_synthetic", "disabled", "draft"],
  connected_synthetic: ["archived", "disabled", "suspended"], suspended: ["archived", "connected_synthetic", "disabled"], disabled: ["archived", "draft"], archived: [],
};
const SAYS: Record<string, string> = {
  not_connected: "Connect it when you want to publish there; planning works without it.", unavailable: "There is no connection to this platform yet.", off: "Somebody switched it off. Nothing goes out here.",
  test: "A connection for testing: nothing reaches the channel.", by_hand: "A person posts here by hand and records the link.", not_ready: "Say that a person posts here by hand; then the channel can be used.",
  paused: "Paused. Nothing goes out here until somebody lets it go on; the connection stays.", waiting: "The owner of the channel has to sign in to it.", archived: "Kept for the record.",
};
export function account(id: string, platform: string, status: string, state: string, version = 1) {
  const wa = platform === "whatsapp";
  const real = status === "archived" ? "archived" : state !== "ENABLED_PLANNING" ? "unavailable" : status === "disabled" ? "off" : status === "suspended" ? "paused"
    : status === "connected_synthetic" ? (wa ? "by_hand" : "test") : wa ? "not_ready" : status === "pending_authorization" ? "waiting" : "not_connected";
  const next = wa && status === "draft" ? [...NEXT.draft, "connected_synthetic"] : NEXT[status] ?? [];
  return { connection_state: real, connection_text: SAYS[real], next_statuses: next, account_id: id, tenant_id: "fx-client-a", brand_id: "fx-brand-a", platform, handle: `@${id}`, display_name: `Fixture ${id}`, status, authorization_state: "none", credential_configured: false, platform_state: state, live_enabled: false, version, publishing_method: "NONE" };
}

export const ACCOUNTS = { items: [account("fx-acc-yt", "youtube", "draft", "ENABLED_PLANNING"), account("fx-acc-ig", "instagram", "disabled", "DISABLED_BY_SCOPE")], total: 2, limit: 25, offset: 0 };

export const KNOWLEDGE = {
  brand_id: "fx-brand-a",
  items: [{ item_id: "fx-item-1", kind: "guideline", title: "Fixture guideline", status: "ACTIVE", trust: "TRUSTED", source_ref: "fx-guide", created_at: T }],
  chunks: [
    { chunk_id: "00000000-0000-4000-8000-000000000001", chunk_index: 0, preview: "Fixture chunk by another editor", source_ref: "fx-doc-1", actor_id: "fx-other", may_decide: true, why_not: null, domain: "brand", approval_state: "PENDING", trust: "UNVERIFIED", created_at: T, review_decision: null },
    { chunk_id: "00000000-0000-4000-8000-000000000002", chunk_index: 0, preview: "Fixture chunk by this editor", source_ref: "fx-doc-2", actor_id: "fx-editor", may_decide: false, why_not: "OWN_WORK", domain: "brand", approval_state: "PENDING", trust: "UNVERIFIED", created_at: T, review_decision: null },
  ],
  chunks_total: 2,
  pending_review: 2,
};

export const USAGE = {
  tenant_id: "fx-client-a",
  month: "2026-12",
  credit_allocation_microcredits: 1000000,
  spend_limit_microcredits: 500000,
  reserved_ceiling_microcredits: 420000,
  by_brand: [{ key: "fx-brand-a", runs: 3, reserved_ceiling_microcredits: 420000, actual_cost_microcredits: null }],
  by_account: [],
  by_automation: [{ key: "fx-auto-1", runs: 3, reserved_ceiling_microcredits: 420000, actual_cost_microcredits: 0 }],
  wallets: [{ brand_id: "fx-brand-a", granted_microcredits: 1000000, available_microcredits: 580000, reserved_microcredits: 420000, consumed_microcredits: 0 }],
  supplier_costs: null,
  supplier_costs_visible: false,
  alerts: [{ code: "SPEND_80_PCT", message: "reserved ceilings reached 80% of the monthly limit", percent: 84 }],
  prices: "PENDING_OWNER",
  real_spend_authorized: false,
  limits_withheld: false,
};

const schema = (props: Record<string, unknown>) => ({ type: "object", title: "Cfg", additionalProperties: false, properties: props });
const PROVIDER = { provider: { type: "string", enum: ["mock", "openai"], default: "mock", title: "Provider" }, max_microcredits: { type: "integer", minimum: 0, maximum: 5000000, default: 2000, title: "Max Microcredits" } };

export const CATALOG = {
  schema_version: "bn.automation.v1",
  mandatory_controls: ["financial_claim_validation", "quality_assurance", "human_approval"],
  providers: ["heygen", "mock", "openai"],
  nodes: [
    { type: "manual_trigger", category: "trigger", label: "Manual trigger", operation: null, accepts: [], calls_provider: false, mandatory: false, config_schema: schema({}) },
    { type: "schedule_trigger", category: "trigger", label: "Schedule trigger", operation: null, accepts: [], calls_provider: false, mandatory: false, config_schema: schema({ note: { anyOf: [{ type: "string", maxLength: 200 }, { type: "null" }], default: null, title: "Note" } }) },
    { type: "research", category: "research", label: "Research (approved sources)", operation: null, accepts: ["manual_trigger", "schedule_trigger"], calls_provider: false, mandatory: false, config_schema: schema({ max_items: { type: "integer", minimum: 1, maximum: 50, default: 10, title: "Max Items" } }) },
    { type: "script_generation", category: "generation", label: "Script generation", operation: "text", accepts: ["research"], calls_provider: true, mandatory: false, config_schema: schema({ ...PROVIDER, tone: { type: "string", enum: ["educational", "friendly"], default: "educational", title: "Tone" } }) },
    { type: "financial_claim_validation", category: "control", label: "Financial claim validation", operation: null, accepts: ["script_generation"], calls_provider: false, mandatory: true, config_schema: schema({}) },
    { type: "quality_assurance", category: "control", label: "Quality assurance", operation: null, accepts: ["financial_claim_validation"], calls_provider: false, mandatory: true, config_schema: schema({ min_quality_score: { type: "number", minimum: 0, maximum: 1, default: 0.7, title: "Min Quality Score" } }) },
    { type: "human_approval", category: "control", label: "Independent human approval", operation: null, accepts: ["quality_assurance"], calls_provider: false, mandatory: true, config_schema: schema({ stage: { type: "string", enum: ["content", "compliance", "final"], default: "content", title: "Stage" } }) },
    { type: "scheduling_preparation", category: "delivery", label: "Scheduling preparation", operation: null, accepts: ["human_approval"], calls_provider: false, mandatory: false, config_schema: schema({}) },
  ],
};

const chain = ["manual_trigger", "research", "script_generation", "financial_claim_validation", "quality_assurance", "human_approval", "scheduling_preparation"];
export const DEFINITION = {
  schema_version: "bn.automation.v1",
  nodes: chain.map((t, i) => ({ id: `${t}_${i}`, type: t, config: {}, position: { x: 40 + 220 * i, y: 120 } })),
  edges: chain.slice(1).map((t, i) => ({ from: `${chain[i]}_${i}`, to: `${t}_${i + 1}` })),
  settings: { content_format: "whatsapp_text", budget_microcredits: 20000 },
};

export function automation(over: Record<string, unknown> = {}) {
  return {
    automation_id: "fx-auto-1",
    tenant_id: "fx-client-a",
    brand_id: "fx-brand-a",
    name: "Fixture automation",
    template_id: "whatsapp_educational",
    status: "draft",
    latest_version: 2,
    approved_version: null,
    production_enabled: false,
    version: 5,
    created_by: "fx-editor",
    versions: [
      { version: 2, state: "VALIDATED", definition_sha256: "a".repeat(64), validation: { valid: true, issues: [] }, estimated_cost_microcredits: 2000, created_by: "fx-editor", created_at: T, approved_by: null, approved_at: null, may_decide: true, why_not: null },
      { version: 1, state: "SUPERSEDED", definition_sha256: "b".repeat(64), validation: {}, estimated_cost_microcredits: null, created_by: "fx-other", created_at: T, approved_by: null, approved_at: null, may_decide: false, why_not: "NOT_OPEN" },
    ],
    latest_definition: DEFINITION,
    schedules: [{ schedule_id: "fx-sched-1", automation_id: "fx-auto-1", kind: "daily", spec: { times: ["09:00"] }, timezone: "Asia/Kolkata", status: "active", next_run_at: T, production_enabled: false, version: 0, missed_policy: "skip", account_id: null }],
    mandatory_controls: ["financial_claim_validation", "quality_assurance", "human_approval"],
    ...over,
  };
}

export function run(id: string, status: string, error: string | null = null) {
  return { run_id: id, automation_id: "fx-auto-1", automation_version: 2, trigger: "manual", status, synthetic: true, idempotency_key: `fx-key-${id}`, estimated_cost_microcredits: 2000, actual_cost_microcredits: null, error_code: error, attempt: 1, created_at: T, detail: {} };
}

export const RUNS = { items: [run("fx-run-failed", "failed", "CLIENT_SPEND_LIMIT_EXCEEDED"), run("fx-run-queued", "queued")], total: 2, limit: 100, offset: 0 };

export const TEMPLATES = {
  items: [{ template_id: "whatsapp_educational", label: "WhatsApp educational post", content_format: "whatsapp_text", pipeline: "whatsapp", definition: DEFINITION, estimate: { basis: "CONFIGURED_CEILING_NOT_A_PRICE", lines: [], ceiling_microcredits: 2000, mock_cost_microcredits: 0, real_execution_authorized: false } }],
};

export const VALID = { valid: true, issues: [], warnings: [], order: [], estimate: { basis: "CONFIGURED_CEILING_NOT_A_PRICE", lines: [{ node: "script_generation_2", type: "script_generation", provider: "mock", ceiling_microcredits: 2000 }], ceiling_microcredits: 2000, mock_cost_microcredits: 0, real_execution_authorized: false } };

/** Mission 46: the server says who may approve a version; the author of version 2 reads that it is their own work. */
const ownVersion = (ctx: unknown) => {
  const a = automation();
  const own = (ctx as { actor_id?: string } | null)?.actor_id === "fx-editor";
  return own ? { ...a, versions: a.versions.map((v) => (v.version === 2 ? { ...v, may_decide: false, why_not: "OWN_WORK" } : v)) } : a;
};

/** GET fixtures for every Mission 37 page, on top of the shell's base fixtures. */
export function m37Gets(ctx: unknown = CTX_EDITOR): Record<string, unknown> {
  return {
    ...baseFixtures(),
    ...workGets(),
    context: ctx,
    "generation-activation": NO_SERVER,
    "platform/overview": OVERVIEW,
    "platform/clients": { items: [summary(1), summary(2, "suspended")], total: 2, limit: 25, offset: 0 },
    "platform/plans": PLANS,
    "clients/fx-client-a": client(),
    "clients/fx-client-a/lifecycle": LIFECYCLE,
    "clients/fx-client-a/brands/fx-brand-a": client().brands[0],
    "clients/fx-client-a/usage": USAGE,
    "platforms/connectors": CONNECTORS,
    accounts: ACCOUNTS,
    "clients/fx-client-a/properties": { items: [], total: 0 },
    knowledge: KNOWLEDGE,
    "automations/templates": TEMPLATES,
    "automations/catalog": CATALOG,
    automations: { items: [{ ...automation(), runs: 2, last_run_at: T }], total: 1, limit: 25, offset: 0 },
    "automations/runs": RUNS,
    "automations/fx-auto-1": ownVersion(ctx),
    "ai-review/brands/fx-brand-a": setting({ may_change: false }),
  };
}

/**
 * Answers /api/** from `gets` (GET) and `handler` (any method, checked first). Unknown → 404 like the framework.
 * Returns the call log (method, path, query, parsed body, headers).
 */
export async function installM37(page: Page, gets: Record<string, unknown>, handler?: Handler): Promise<{ calls: Call[]; external: string[] }> {
  const calls: Call[] = [];
  const external: string[] = [];
  await page.route("**/*", (route) => {
    const req = route.request();
    const url = new URL(req.url());
    if (url.hostname !== "127.0.0.1" && url.hostname !== "localhost") {
      external.push(url.href);
      return route.abort();
    }
    if (!url.pathname.startsWith("/api/")) return route.continue();
    let body: unknown = null;
    try {
      body = req.postDataJSON();
    } catch {
      body = req.postData();
    }
    const path = url.pathname.replace(/^\/api\/sandbox\//, "");
    const c: Call = { method: req.method(), path, search: url.search, body, headers: req.headers() };
    calls.push(c);
    const r = handler?.(c, req);
    if (r) return route.fulfill({ status: r.status ?? 200, contentType: "application/json", body: JSON.stringify(r.body) });
    if (c.method === "GET" && url.pathname.startsWith("/api/sandbox/") && path in gets) {
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(gets[path]) });
    }
    return route.fulfill({ status: 404, contentType: "application/json", body: JSON.stringify({ detail: "Not Found" }) });
  });
  return { calls, external };
}

export function posts(calls: Call[], path: string, method = "POST"): Call[] {
  return calls.filter((c) => c.method === method && c.path === path);
}
