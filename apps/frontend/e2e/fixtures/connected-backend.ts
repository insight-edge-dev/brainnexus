/**
 * Hermetic "connected" backend for the connected-fixtures Playwright project (home lane E).
 *
 * The connected-mode test server runs with BN_API_MODE=connected-sandbox and a BFF base that points at a closed
 * loopback port, so nothing can reach the live sandbox. Every browser request to the same-origin BFF (/api/**) is
 * answered here from the fixtures below; an unknown path gets the framework's plain 404 (`{"detail":"Not Found"}`),
 * which the console treats as "endpoint absent". Fixture ids use the `fx-` prefix so they can never collide with the
 * bundled offline mock data. Shapes follow real GET responses of the local sandbox (read 2026-12-21).
 */
import type { Page } from "@playwright/test";

export type Fixtures = Record<string, unknown>;

const T = "2026-12-21T10:00:00.000Z";

export function baseFixtures(): Fixtures {
  return {
    "system/health": {
      status: "ok",
      service: "backend-prototype",
      synthetic: true,
      checked_at: T,
      database: "ok",
      temporal: "ok",
      objectstore: "ok",
      worker_heartbeat: "sandbox-in-api",
      watchdog_last_seen: T,
      production: "HOLD",
      live_publishing: false,
      paid_usage: false,
      spend_cap_minor: 0,
    },
    context: {
      actor_id: "fx-operator",
      roles: ["publisher"],
      scopes: [{ tenant_id: "fx-tenant-1", brand_id: "fx-brand-1", property_id: "fx-property-1" }],
      synthetic: true,
    },
    brands: {
      next_cursor: null,
      items: [{ brand_id: "fx-brand-1", tenant_id: "fx-tenant-1", name: "Fixture Brand One", voice_summary: "fixture voice", memory_item_count: 0, synthetic: true }],
      synthetic: true,
    },
    approvals: {
      next_cursor: "50",
      deciding: { may_decide: false, people: 2, roles: ["sandbox_approver", "financial_reviewer"] },
      items: [
        {
          approval_id: "fx-approval-0001",
          brand_id: "fx-brand-1",
          property_id: "fx-property-1",
          subject_ref: "sandbox:content:explainer:Fixture pending draft",
          title: "sandbox:content:explainer:Fixture pending draft",
          asset_hash: "b".repeat(64),
          kind: "content",
          regulated: false,
          hold_reason: null,
          decision: "PENDING",
          approver_id: null,
          approver_kind: null,
          note: null,
          requested_at: T,
          revoked_reason: null,
          separation_of_duties: "OK",
          viewer_is_author: false,
          why_not: "ROLE",
          synthetic: true,
        },
        {
          approval_id: "fx-approval-0002",
          brand_id: "fx-brand-1",
          property_id: "fx-property-1",
          subject_ref: "sandbox:content:explainer:Fixture decided draft",
          title: "sandbox:content:explainer:Fixture decided draft",
          asset_hash: "c".repeat(64),
          kind: "content",
          regulated: false,
          hold_reason: null,
          decision: "GO",
          approver_id: "fx-approver",
          approver_kind: "SANDBOX_SYNTHETIC",
          note: null,
          requested_at: T,
          revoked_reason: null,
          separation_of_duties: "OK",
          viewer_is_author: false,
          why_not: "CLOSED",
          synthetic: true,
        },
      ],
      synthetic: true,
    },
    channels: {
      next_cursor: null,
      items: [
        { channel_id: "fx-brand-1-whatsapp-1", brand_id: "fx-brand-1", platform: "whatsapp", label: "Fixture WhatsApp 1", planning_scope: true, live_enabled: false, state: "PLANNING_SCOPE_LIVE_OFF", synthetic: true },
        { channel_id: "fx-brand-1-youtube-1", brand_id: "fx-brand-1", platform: "youtube", label: "Fixture YouTube 1", planning_scope: true, live_enabled: false, state: "PLANNING_SCOPE_LIVE_OFF", synthetic: true },
        { channel_id: "fx-brand-1-instagram", brand_id: "fx-brand-1", platform: "instagram", label: "Fixture Instagram", planning_scope: false, live_enabled: false, state: "OFF", synthetic: true },
      ],
      synthetic: true,
    },
    spend: {
      currency: "INR",
      spend_cap_minor: 0,
      real_cap_microcredits: 0,
      reserved_microcredits: 0,
      settled_microcredits: 4242,
      denied_attempts: 3,
      providers: [
        { provider_id: "mock", kind: "mock", cap_microcredits: 1000000, reserved_microcredits: 0, consumed_microcredits: 4242, calls_denied: 0, synthetic: true },
        { provider_id: "openai", kind: "real", cap_microcredits: 0, reserved_microcredits: 0, consumed_microcredits: 0, calls_denied: 3, synthetic: true },
      ],
      synthetic: true,
    },
    "workflows/executions": { next_cursor: null, items: [], synthetic: true },
    "content-requests": { next_cursor: null, items: [], total: 0, synthetic: true },
    receipts: { next_cursor: null, items: [], synthetic: true },
    audit: { next_cursor: null, chain_valid: true, chain_reason: "fixture chain verified", items: [], synthetic: true },
    providers: {
      items: [
        { provider_id: "mock", kind: "mock", decision: "MOCK_ALLOWED", enabled: true, configured: true, circuit_state: "CLOSED", last_error_kind: null, supported_operations: ["text"], approved_cap_microcredits: 1000000, real_calls_total: 0, synthetic: true },
        { provider_id: "openai", kind: "real", decision: "CORE_AFTER_APPROVAL", enabled: false, configured: true, circuit_state: "CLOSED", last_error_kind: null, supported_operations: ["text", "image"], approved_cap_microcredits: 0, real_calls_total: 0, synthetic: false },
      ],
      real_execution: "DISABLED",
      checked_at: T,
      synthetic: true,
    },
    "production/runs": {
      items: [
        {
          run_id: "fx-run-0001",
          run_status: "COMPLETED_WITH_HOLDS",
          pipeline: "whatsapp",
          brand_id: "fx-brand-1",
          topic: "Fixture production topic",
          counts: { PASS: 4, HELD: 1, BLOCKED: 14 },
          status_counts: [
            { status: "BLOCKED", count: 14 },
            { status: "HELD", count: 1 },
            { status: "PASS", count: 4 },
          ],
          created_at: T,
          synthetic: true,
        },
      ],
      synthetic: true,
    },
    "watchdog/state": {
      status: "OK",
      reason: "fixture watchdog current; 1 open incident(s)",
      checked_at: T,
      last_activity_at: T,
      age_s: 2.5,
      stale_after_s: 60,
      services: [{ service_id: "fx-backend-api", scope: "global", cadence_s: 15, grace_s: 15, state: "OK", last_heartbeat_at: T }],
      open_incidents: [
        { incident_id: "fx-incident-0001", service_id: "fx-backend-api", scope: "global", kind: "STALE_HEARTBEAT", severity: "SEV2", status: "OPEN", escalation_level: 1, acknowledged: false, service_recovered: true, opened_at: T },
      ],
      active_freezes: [],
      synthetic: true,
    },
  };
}

export interface BackendLog {
  /** "METHOD path" of every BFF request the page made. */
  requests: string[];
  /** Requests that left loopback (must stay empty). */
  external: string[];
}

/** Answer every BFF request from `fixtures`; anything else on /api/** is a plain 404. Non-loopback requests abort. */
export async function installBackend(page: Page, fixtures: Fixtures): Promise<BackendLog> {
  const log: BackendLog = { requests: [], external: [] };
  await page.route("**/*", (route) => {
    const req = route.request();
    const url = new URL(req.url());
    if (url.hostname !== "127.0.0.1" && url.hostname !== "localhost") {
      log.external.push(url.href);
      return route.abort();
    }
    if (!url.pathname.startsWith("/api/")) return route.continue();
    log.requests.push(`${req.method()} ${url.pathname}`);
    const key = url.pathname.replace(/^\/api\/sandbox\//, "");
    if (req.method() === "GET" && url.pathname.startsWith("/api/sandbox/") && key in fixtures) {
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(fixtures[key]) });
    }
    return route.fulfill({ status: 404, contentType: "application/json", body: JSON.stringify({ detail: "Not Found" }) });
  });
  return log;
}

/** Recursively collect string values (used to derive fabrication sentinels from the bundled offline mocks). */
export function collectStrings(v: unknown, out: Set<string> = new Set(), depth = 0): Set<string> {
  if (depth > 12 || v === null || v === undefined) return out;
  if (typeof v === "string") out.add(v);
  else if (Array.isArray(v)) for (const x of v) collectStrings(x, out, depth + 1);
  else if (typeof v === "object") for (const x of Object.values(v as Record<string, unknown>)) collectStrings(x, out, depth + 1);
  return out;
}
