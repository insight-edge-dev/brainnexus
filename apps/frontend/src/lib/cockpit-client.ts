/**
 * Typed client for /sandbox/v1/cockpit (W19 Decision cockpit and scoped reporting), through the same-origin BFF
 * proxy. Every response passes the snake_case / RFC 3339 ms-Z wire check (validateWire) and a shape check here;
 * a response that fails either throws SandboxApiError, so the UI shows an error, never invented data.
 * Types mirror packages/contracts/openapi.json (CockpitSnapshotOut, CockpitReportResult, CockpitReportList).
 */
import { validateWire } from "../contracts/validate";
import { SandboxApiError, sandboxGet, sandboxPost } from "./sandbox-client";

export type CockpitAudience = "founder" | "team" | "client";

export interface CockpitScope {
  audience: CockpitAudience | null;
  brand_id: string;
  decision: "ALLOW" | "DENY";
  allowed_sections: string[];
  denied_sections: string[];
  reasons: string[];
  requester_roles: string[];
  tenant_wide: boolean;
  foreign_brand_rows: number;
  enforced_by: string;
  browser_only_security: false;
  scope_sha256: string;
}

export interface CockpitBreakdown {
  count: number;
  [key: string]: string | number;
}

export interface CockpitMeasure {
  measure_id: string;
  label: string;
  definition: string;
  unit: "count";
  /** null = MISSING (never shown as zero) */
  value: number | null;
  status: "MEASURED" | "MISSING";
  missing_reason: string | null;
  source: string;
  last_seen_at: string | null;
  breakdown: CockpitBreakdown[];
  client_visible: boolean;
}

export type CockpitCardKind = "APPROVAL_PENDING" | "POLICY_HOLD" | "FAILURE" | "THIN_KNOWLEDGE" | "EVIDENCE_GAP" | "CONTENT_PRIORITY";

export interface CockpitCard {
  card_id: string;
  kind: CockpitCardKind;
  severity: "BLOCKING" | "ATTENTION" | "INFO";
  title: string;
  detail: string;
  record: { kind: string; id: string; [key: string]: unknown };
  basis: string;
  required_human_action: string;
  console_path: string;
  authority: "human_decides";
  performs_action: false;
  record_at: string | null;
  synthetic: boolean;
}

export interface CockpitStreamItem {
  event_ref: string;
  execution_id: string;
  workflow_id: string | null;
  kind: string;
  to_status: string | null;
  step_id: string | null;
  role_id: string | null;
  capability_id: string | null;
  created_at: string;
  recorded: true;
  source: string;
}

export interface CockpitSource {
  source: string;
  readable: boolean;
  rows: number;
  last_seen_at: string | null;
}

export interface CockpitStream {
  stream_status: "VERIFIED" | "STALE" | "EMPTY" | "DISCONNECTED" | "NOT_PERMITTED";
  label: string;
  last_seen_at: string | null;
  stale_after_s: number;
  items: CockpitStreamItem[];
  /** Unfinished runs without a recent record: their progress is unknown. */
  silent_traces?: { execution_id: string; workflow_id: string | null; last_seen_at: string; last_status: string; silent_for_s: number; label: string }[];
  live_nodes: string[];
  live_telemetry: false;
  sample: false;
  synthetic: true;
  sources: CockpitSource[];
  stream_sha256: string;
}

export interface CockpitClientMeasure {
  measure_id: string;
  label: string;
  definition: string;
  unit: "count";
  value: number | null;
  status: "MEASURED" | "MISSING";
  missing_reason: string | null;
  last_seen_at: string | null;
  breakdown: CockpitBreakdown[];
}

export interface CockpitClientView {
  brand_id: string | null;
  window_days: number | null;
  as_of: string | null;
  measures: CockpitClientMeasure[];
  stream_status: string | null;
  data_last_seen_at: string | null;
  excluded: string[];
  synthetic: true;
}

export interface CockpitException {
  card_id: string;
  kind: string;
  title: string;
  record: { kind: string; id: string; [key: string]: unknown };
  required_human_action: string;
}

export interface CockpitSnapshot {
  brand_id: string;
  audience: CockpitAudience | null;
  window_days: number;
  as_of: string;
  gates: string[];
  scope: CockpitScope;
  measures: CockpitMeasure[];
  decision_cards: CockpitCard[];
  cards_meta: { dropped_without_record: number; truncated: number; order_rule: string } | null;
  activity_stream: CockpitStream | null;
  exceptions: CockpitException[];
  client_view: CockpitClientView | null;
  client_view_status: "APPROVED" | "PREVIEW_NOT_APPROVED" | "NONE_APPROVED";
  client_view_approval_id: string | null;
  last_report: { execution_id: string; status: string; approval_id: string | null; approval_decision: string | null; created_at: string | null } | null;
  performs_actions: false;
  published: false;
  synthetic: true;
}

export interface CockpitReportCreate {
  brand_id?: string | null;
  trigger?: "routine_reporting_window" | "approval_request" | "new_event_insight" | "user_review";
  window_days?: number;
}

export interface CockpitReportResult {
  execution_id: string;
  status: string;
  spec_workflow_id: string | null;
  approval_id: string | null;
  approval_decision: string | null;
  failure_code: string | null;
  failure_message: string | null;
  audience: string | null;
  stream_status: string | null;
  card_count: number | null;
  measure_count: number | null;
  exceptions: CockpitException[];
  client_view: CockpitClientView | null;
  client_view_sha256: string | null;
  created_at: string | null;
  performs_actions: false;
  published: false;
  synthetic: true;
}

export interface CockpitReportList {
  items: CockpitReportResult[];
  next_cursor: string | null;
  synthetic: true;
}

function shapeError(what: string): SandboxApiError {
  return new SandboxApiError(`Cockpit response does not match the ${what} contract.`, 200, "WIRE_CONTRACT", null, false);
}

function isObj(v: unknown): v is Record<string, unknown> {
  return typeof v === "object" && v !== null && !Array.isArray(v);
}

/** Runtime shape check: the safety flags must hold and a missing value must never arrive as a number. */
export function checkSnapshot(json: unknown): CockpitSnapshot {
  const v = validateWire(json);
  if (!v.ok) throw new SandboxApiError(`Response violates the snake_case/UTC wire contract: ${v.errors[0]}`, 200, "WIRE_CONTRACT", null, false);
  if (!isObj(json) || json.synthetic !== true || json.performs_actions !== false || json.published !== false) throw shapeError("snapshot");
  if (!Array.isArray(json.measures) || !Array.isArray(json.decision_cards) || !isObj(json.scope)) throw shapeError("snapshot");
  for (const m of json.measures as unknown[]) {
    if (!isObj(m) || (m.status === "MISSING" && m.value !== null) || (m.status === "MEASURED" && typeof m.value !== "number")) {
      throw shapeError("measure");
    }
  }
  for (const c of json.decision_cards as unknown[]) {
    if (!isObj(c) || c.performs_action !== false || !isObj(c.record) || typeof c.record.id !== "string" || !c.record.id) {
      throw shapeError("decision card");
    }
  }
  const s = json.activity_stream;
  if (s !== null && (!isObj(s) || !Array.isArray(s.live_nodes) || s.live_nodes.length !== 0 || s.live_telemetry !== false)) {
    throw shapeError("activity stream");
  }
  return json as unknown as CockpitSnapshot;
}

export function checkReport(json: unknown): CockpitReportResult {
  const v = validateWire(json);
  if (!v.ok || !isObj(json) || json.published !== false || json.performs_actions !== false || typeof json.execution_id !== "string") {
    throw shapeError("report");
  }
  return json as unknown as CockpitReportResult;
}

export const cockpitApi = {
  snapshot: async (windowDays: number, brandId?: string | null): Promise<CockpitSnapshot> => {
    const q = new URLSearchParams({ window_days: String(windowDays) });
    if (brandId) q.set("brand_id", brandId);
    return checkSnapshot(await sandboxGet<unknown>(`cockpit/snapshot?${q.toString()}`));
  },
  reports: async (): Promise<CockpitReportList> => {
    const json = await sandboxGet<CockpitReportList>("cockpit/reports");
    if (!Array.isArray(json.items)) throw shapeError("report list");
    json.items.forEach(checkReport);
    return json;
  },
  createReport: async (body: CockpitReportCreate, idempotencyKey: string): Promise<CockpitReportResult> =>
    checkReport(await sandboxPost<unknown>("cockpit/reports", body, idempotencyKey)),
};
