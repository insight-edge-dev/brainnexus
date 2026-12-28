/**
 * Thin typed client for /sandbox/v1/analytics (W16 metrics, W17 first-party attribution, W18 optimization
 * proposals), over the shared BFF helpers in sandbox-client.ts (wire-validated, no mock fallback).
 * Every POST needs a fresh Idempotency-Key per user intent; every run ends pending an independent human
 * or HELD. There is deliberately no approve, apply or publish call here: decisions happen only in Approvals.
 */
import type {
  AnalyticsAttributionCreate,
  AnalyticsMetricsCreate,
  AnalyticsOptimizationCreate,
  AnalyticsRunList,
  AnalyticsRunResult,
} from "../contracts/generated";
import { sandboxGet, sandboxPost } from "./sandbox-client";

export type AnalyticsWorkflow = "W16" | "W17" | "W18";

export const analyticsApi = {
  runs: (brandId: string, workflow?: AnalyticsWorkflow) => {
    const q = new URLSearchParams({ brand_id: brandId });
    if (workflow) q.set("workflow", workflow);
    return sandboxGet<AnalyticsRunList>(`analytics/runs?${q}`);
  },
  proposals: (brandId: string) => sandboxGet<AnalyticsRunList>(`analytics/proposals?${new URLSearchParams({ brand_id: brandId })}`),
  submitMetrics: (body: AnalyticsMetricsCreate, idempotencyKey: string) =>
    sandboxPost<AnalyticsRunResult>("analytics/metrics", body, idempotencyKey),
  submitAttribution: (body: AnalyticsAttributionCreate, idempotencyKey: string) =>
    sandboxPost<AnalyticsRunResult>("analytics/attribution", body, idempotencyKey),
  submitOptimization: (body: AnalyticsOptimizationCreate, idempotencyKey: string) =>
    sandboxPost<AnalyticsRunResult>("analytics/optimizations", body, idempotencyKey),
};

// ---- W18 request validation (mirrors AnalyticsOptimizationCreate / AnalyticsParams; the backend re-validates) ----
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
const REGION = /^[A-Z]{2}(-[A-Z0-9]{1,3})?$/;
const METRIC = /^[a-z][a-z0-9_]{1,47}$/;

export function parseSourceIds(raw: string): string[] {
  return raw
    .split(/[\s,]+/)
    .map((x) => x.trim())
    .filter(Boolean);
}

export function optimizationErrors(brandId: string, ids: string[], metric: string, note: string): string[] {
  const errors: string[] = [];
  if (!brandId) errors.push("Choose a brand first");
  if (ids.length === 0) errors.push("Reports: name at least one approved report");
  if (ids.length > 4) errors.push("Source runs: at most 4 execution IDs");
  if (ids.some((x) => !UUID.test(x))) errors.push("Source runs: each must be a lowercase UUID");
  if (new Set(ids).size !== ids.length) errors.push("Source runs: duplicate execution ID");
  if (metric && !METRIC.test(metric)) errors.push("Objective metric: lowercase letters, digits and _ (2-48, starts with a letter)");
  if (note) {
    const n = note.trim().length;
    if (n < 3 || n > 500) errors.push("Note: 3 to 500 characters");
  }
  return errors;
}

// ---- Batch 5 lane D: W16 metrics / W17 attribution request validation (mirror AnalyticsMetricsCreate /
// AnalyticsAttributionCreate -> AnalyticsParams with MetricObservationIn / FirstPartyEventIn; backend re-validates) ----
import type { Row } from "../components/forms/RowEditor";
import { ANALYTICS_ID, LINK_TAG, RowCheck, noteErrors, numOrNull, str, windowErrors } from "./validators";

export const W16_TRIGGERS = ["manual_import", "scheduled_cadence", "first_party_event"] as const;
/** Mission 43: specific results a W16, W17 or W18 request can ask for (its `variant`); none means the standard one. */
export const W16_VARIANTS = ["first_party_interaction_facts"] as const;
export const W17_VARIANTS = ["link_tag_validation", "funnel_metric_definitions"] as const;
export const W18_VARIANTS = ["first_party_interaction_signal"] as const;
export const W17_TRIGGERS = ["verified_outcome", "authorized_click", "journey_event", "qualified_visit"] as const;
export const OBS_PLATFORMS = ["whatsapp", "youtube", "website", "instagram", "facebook", "x", "linkedin", "telegram", "tiktok"] as const;
export const OBS_UNITS = ["count", "percent", "ratio", "seconds", "minutes"] as const;
export const MEASURE_CLASSES = ["native", "first_party", "calculated", "estimated"] as const;
export const OBS_SOURCES = ["synthetic", "manual_evidence", "recorded_export"] as const;
export const EVENT_KINDS = ["click", "qualified_visit", "verified_outcome"] as const;
export const EVENT_SOURCES = ["synthetic", "manual_evidence"] as const;
export const CONSENTS = ["granted", "withdrawn", "not_recorded"] as const;
export const ORIGINS = ["", "whatsapp", "youtube", "website"] as const;

export const OBS_FIELDS = [
  { key: "observation_id", label: "Observation id", kind: "text", maxLength: 80 },
  { key: "platform", label: "Platform", kind: "select", options: OBS_PLATFORMS },
  { key: "channel_id", label: "Channel id", kind: "text", maxLength: 120 },
  { key: "metric", label: "Metric", kind: "text", maxLength: 48 },
  { key: "value", label: "Value", kind: "number", hint: "blank = missing" },
  { key: "unit", label: "Unit", kind: "select", options: OBS_UNITS },
  { key: "measure_class", label: "Measure class", kind: "select", options: MEASURE_CLASSES },
  { key: "window_start_at", label: "Window start (UTC)", kind: "text", maxLength: 24 },
  { key: "window_end_at", label: "Window end (UTC)", kind: "text", maxLength: 24 },
  { key: "observed_at", label: "Observed at (UTC)", kind: "text", maxLength: 24 },
  { key: "source", label: "Source", kind: "select", options: OBS_SOURCES },
  { key: "evidence_ref", label: "Evidence reference", kind: "text", maxLength: 200 },
  { key: "missing_reason", label: "Missing reason", kind: "text", maxLength: 200, hint: "only when the value is blank" },
  { key: "region", label: "Region", kind: "text", maxLength: 6, hint: "optional: IN or IN-MH; blank = the whole channel" },
] as const;

export const EVENT_FIELDS = [
  { key: "event_id", label: "Event id", kind: "text", maxLength: 80 },
  { key: "kind", label: "Kind", kind: "select", options: EVENT_KINDS },
  { key: "occurred_at", label: "Occurred at (UTC)", kind: "text", maxLength: 24 },
  { key: "source", label: "Source", kind: "select", options: EVENT_SOURCES },
  { key: "evidence_ref", label: "Evidence reference", kind: "text", maxLength: 200 },
  { key: "consent", label: "Consent", kind: "select", options: CONSENTS },
  { key: "link_tag", label: "Link tag", kind: "text", maxLength: 60, hint: "optional" },
  { key: "origin_platform", label: "Origin platform", kind: "select", options: ORIGINS },
  { key: "content_ref", label: "Content reference", kind: "text", maxLength: 120, hint: "optional" },
] as const;

export function obsRow(i: number): Row {
  return {
    observation_id: `obs-synthetic-${i + 1}`,
    platform: "youtube",
    channel_id: "",
    metric: "views",
    value: "",
    unit: "count",
    measure_class: "native",
    window_start_at: "2026-12-01T00:00:00.000Z",
    window_end_at: "2026-12-08T00:00:00.000Z",
    observed_at: "2026-12-09T00:00:00.000Z",
    source: "synthetic",
    evidence_ref: `synthetic:obs-${i + 1}`,
    missing_reason: "",
    region: "",
  };
}

export function eventRow(i: number): Row {
  return {
    event_id: `ev-synthetic-${i + 1}`,
    kind: "click",
    occurred_at: "2026-12-02T10:00:00.000Z",
    source: "synthetic",
    evidence_ref: `synthetic:ev-${i + 1}`,
    consent: "granted",
    link_tag: "",
    origin_platform: "",
    content_ref: "",
  };
}

function obsErrors(rows: Row[]): string[] {
  const out: string[] = [];
  if (rows.length > 200) out.push("Observations: at most 200");
  rows.forEach((r, i) => {
    out.push(
      ...new RowCheck(r, `Observation ${i + 1}`)
        .pattern("observation_id", "observation id", ANALYTICS_ID)
        .oneOf("platform", "platform", OBS_PLATFORMS)
        .len("channel_id", "channel id", 1, 120)
        .pattern("metric", "metric", METRIC)
        .oneOf("unit", "unit", OBS_UNITS)
        .oneOf("measure_class", "measure class", MEASURE_CLASSES)
        .ts("window_start_at", "window start")
        .ts("window_end_at", "window end")
        .ts("observed_at", "observed at")
        .oneOf("source", "source", OBS_SOURCES)
        .len("evidence_ref", "evidence reference", 3, 200)
        .missingValue("value", "missing_reason")
        .pattern("region", "region (a country as two capital letters, or a part of it like IN-MH)", REGION, false)
        .after("window_start_at", "window_end_at", "window end must be after window start").errors,
    );
  });
  return out;
}

export interface MetricsDraft {
  brandId: string;
  trigger: string;
  variant?: string;
  start: string;
  end: string;
  observations: Row[];
  note: string;
}

export function metricsErrors(d: MetricsDraft): string[] {
  const out: string[] = [];
  if (!d.brandId) out.push("Choose a brand first");
  if (!(W16_TRIGGERS as readonly string[]).includes(d.trigger)) out.push("Why now: choose one of the list");
  out.push(...windowErrors("Reporting window", d.start, d.end));
  out.push(...obsErrors(d.observations));
  out.push(...noteErrors(d.note));
  return out;
}

function obsBody(r: Row): Record<string, unknown> {
  const value = numOrNull(str(r, "value"));
  return {
    observation_id: str(r, "observation_id"),
    platform: str(r, "platform"),
    channel_id: str(r, "channel_id"),
    metric: str(r, "metric"),
    value,
    unit: str(r, "unit"),
    measure_class: str(r, "measure_class"),
    window_start_at: str(r, "window_start_at"),
    window_end_at: str(r, "window_end_at"),
    observed_at: str(r, "observed_at"),
    source: str(r, "source"),
    evidence_ref: str(r, "evidence_ref"),
    synthetic: str(r, "source") === "synthetic",
    missing_reason: value === null ? str(r, "missing_reason") : null,
    ...(str(r, "region") ? { region: str(r, "region") } : {}),
  };
}

export function metricsBody(d: MetricsDraft): AnalyticsMetricsCreate {
  return {
    brand_id: d.brandId,
    trigger: d.trigger as AnalyticsMetricsCreate["trigger"],
    ...(d.variant ? { variant: d.variant as AnalyticsMetricsCreate["variant"] } : {}),
    window_start_at: d.start.trim(),
    window_end_at: d.end.trim(),
    observations: d.observations.map(obsBody),
    note: d.note.trim() || null,
  };
}

export interface AttributionDraft {
  brandId: string;
  trigger: string;
  variant?: string;
  start: string;
  end: string;
  compStart: string;
  compEnd: string;
  events: Row[];
  note: string;
  /** Mission 45: the server reads the brand's stored visits and results itself; no typed event is sent. */
  fromRecords?: boolean;
}

export function attributionErrors(d: AttributionDraft): string[] {
  const out: string[] = [];
  if (!d.brandId) out.push("Choose a brand first");
  if (!(W17_TRIGGERS as readonly string[]).includes(d.trigger)) out.push("Why now: choose one of the list");
  out.push(...windowErrors("Reporting window", d.start, d.end));
  out.push(...windowErrors("Comparison window", d.compStart, d.compEnd, false));
  const typed = d.fromRecords ? [] : d.events;
  if (typed.length > 200) out.push("Events: at most 200");
  typed.forEach((r, i) => {
    out.push(
      ...new RowCheck(r, `Event ${i + 1}`)
        .pattern("event_id", "event id", ANALYTICS_ID)
        .oneOf("kind", "kind", EVENT_KINDS)
        .ts("occurred_at", "occurred at")
        .oneOf("source", "source", EVENT_SOURCES)
        .len("evidence_ref", "evidence reference", 3, 200)
        .oneOf("consent", "consent", CONSENTS)
        .pattern("link_tag", "link tag", LINK_TAG, false)
        .oneOf("origin_platform", "origin platform", ORIGINS)
        .len("content_ref", "content reference", 1, 120, false).errors,
    );
  });
  out.push(...noteErrors(d.note));
  return out;
}

export function attributionBody(d: AttributionDraft): AnalyticsAttributionCreate {
  return {
    brand_id: d.brandId,
    trigger: d.trigger as AnalyticsAttributionCreate["trigger"],
    ...(d.variant ? { variant: d.variant as AnalyticsAttributionCreate["variant"] } : {}),
    window_start_at: d.start.trim(),
    window_end_at: d.end.trim(),
    comparison_window_start_at: d.compStart.trim() || null,
    comparison_window_end_at: d.compEnd.trim() || null,
    ...(d.fromRecords ? { from_records: true } : {}),
    events: (d.fromRecords ? [] : d.events).map((r) => ({
      event_id: str(r, "event_id"),
      kind: str(r, "kind"),
      occurred_at: str(r, "occurred_at"),
      source: str(r, "source"),
      evidence_ref: str(r, "evidence_ref"),
      synthetic: str(r, "source") === "synthetic",
      consent: str(r, "consent"),
      link_tag: str(r, "link_tag") || null,
      origin_platform: str(r, "origin_platform") || null,
      content_ref: str(r, "content_ref") || null,
    })),
    observations: [],
    note: d.note.trim() || null,
  };
}
