/**
 * Thin typed client for /sandbox/v1/research (W02 historical backfill, W03 signal monitoring) plus the client-side
 * mirrors of the backend request models (ResearchBackfillCreate / ResearchSignalsCreate -> ResearchParams with
 * ResearchSourceIn, HistoricalRecordIn, TrendSignalIn). The backend re-validates everything and decides source
 * admission deterministically; this form only offers the manual export and synthetic fixture connectors. There is
 * no call here that enables a connector, fetches anything, approves or publishes.
 */
import type { Row } from "../components/forms/RowEditor";
import type {
  ObservationResultList,
  ResearchBackfillCreate,
  ResearchConnectorList,
  ResearchHistory,
  ResearchRunList,
  ResearchRunResult,
  ResearchSignalsCreate,
  SubjectsFound,
} from "../contracts/generated";
import { sandboxGet, sandboxPost } from "./sandbox-client";
import { ANALYTICS_ID, METRIC, RowCheck, duplicateErrors, noteErrors, numOrNull, str, windowErrors } from "./validators";

export type ResearchWorkflow = "W02" | "W03";

export const researchApi = {
  runs: (brandId: string, workflow?: ResearchWorkflow) => {
    const q = new URLSearchParams({ brand_id: brandId });
    if (workflow) q.set("workflow", workflow);
    return sandboxGet<ResearchRunList>(`research/runs?${q}`);
  },
  history: (brandId: string) => sandboxGet<ResearchHistory>(`research/history?${new URLSearchParams({ brand_id: brandId })}`),
  subjects: (brandId: string) => sandboxGet<SubjectsFound>(`research/subjects?${new URLSearchParams({ brand_id: brandId })}`),
  observations: (brandId: string) => sandboxGet<ObservationResultList>(`research/observations?${new URLSearchParams({ brand_id: brandId })}`),
  connectors: () => sandboxGet<ResearchConnectorList>("research/connectors"),
  submitBackfill: (body: ResearchBackfillCreate, idempotencyKey: string) => sandboxPost<ResearchRunResult>("research/backfills", body, idempotencyKey),
  submitSignals: (body: ResearchSignalsCreate, idempotencyKey: string) => sandboxPost<ResearchRunResult>("research/signals", body, idempotencyKey),
};

// ---- vocabularies (mirror contracts.ResearchSourceIn / HistoricalRecordIn / TrendSignalIn) ----
export const W02_TRIGGERS = ["missing_coverage", "new_universe", "scheduled_refresh"] as const;
export const W03_TRIGGERS = ["manual_observation", "poll", "webhook", "scheduled_release"] as const;
/** One step of the run done as another registered capability; "" keeps the usual one (Mission 43). */
export const W02_VARIANTS = ["weekly_trend_synthesis", "monthly_theme_synthesis"] as const;
export const W03_VARIANTS = ["emerging_signals", "unanswered_questions", "predictive_hypotheses"] as const;
export const SOURCE_CATEGORIES = ["manual_research", "search_demand", "platform_history", "news", "community", "telegram"] as const;
/** Only the admitted connectors are offered: real connectors are disabled and cannot be chosen here. */
export const FORM_CONNECTORS = ["synthetic_fixture", "manual_import"] as const;
export const FORM_METHODS = ["export", "manual_upload"] as const;
/** "none" is offered so the honest gap path (SOURCE_NOT_AUTHORIZED, routed to W04) can be exercised. */
export const FORM_AUTHORIZATIONS = ["synthetic_fixture", "owner_export", "none"] as const;
export const SIMULATE = ["ok", "delayed", "unavailable", "failed", "rate_limited", "transient"] as const;
export const RECORD_KINDS = ["demand", "content"] as const;
export const RECORD_UNITS = ["index", "count", "percent"] as const;
export const RECORD_BASES = ["period_native", "current_counter"] as const;
export const SIGNAL_KINDS = ["search_spike", "news_event", "community_question", "platform_trend", "scheduled_release"] as const;
export const LEVELS = ["low", "medium", "high"] as const;
export const STANCES = ["supports", "contradicts"] as const;

export const AI_USE = ["unknown", "allowed", "refused"] as const;

export const SOURCE_FIELDS = [
  { key: "source_id", label: "Source id", kind: "text", maxLength: 80 },
  { key: "category", label: "Category", kind: "select", options: SOURCE_CATEGORIES },
  { key: "connector_id", label: "Connector", kind: "select", options: FORM_CONNECTORS },
  { key: "method", label: "Method", kind: "select", options: FORM_METHODS },
  { key: "authorization", label: "Authorization basis (claim)", kind: "select", options: FORM_AUTHORIZATIONS },
  { key: "authorization_ref", label: "Authorization reference", kind: "text", maxLength: 200, hint: "optional" },
  { key: "ai_use", label: "May AI read it", kind: "select", options: AI_USE, hint: "without \"allowed\" the source is not taken; test data needs no answer" },
  { key: "simulate", label: "Simulated fetch outcome", kind: "select", options: SIMULATE },
] as const;

export const RECORD_FIELDS = [
  { key: "record_id", label: "Record id", kind: "text", maxLength: 80 },
  { key: "source_id", label: "Source id", kind: "text", maxLength: 80 },
  { key: "kind", label: "Kind", kind: "select", options: RECORD_KINDS },
  { key: "metric", label: "Metric", kind: "text", maxLength: 48 },
  { key: "value", label: "Value", kind: "number", hint: "blank = missing" },
  { key: "unit", label: "Unit", kind: "select", options: RECORD_UNITS },
  { key: "period_start_at", label: "Period start (UTC)", kind: "text", maxLength: 24 },
  { key: "period_end_at", label: "Period end (UTC)", kind: "text", maxLength: 24 },
  { key: "observed_at", label: "Observed at (UTC)", kind: "text", maxLength: 24 },
  { key: "basis", label: "Basis", kind: "select", options: RECORD_BASES },
  { key: "evidence_ref", label: "Evidence reference", kind: "text", maxLength: 200 },
  { key: "missing_reason", label: "Missing reason", kind: "text", maxLength: 200, hint: "only when the value is blank" },
  { key: "synthetic", label: "Synthetic", kind: "checkbox" },
] as const;

export const SIGNAL_FIELDS = [
  { key: "signal_id", label: "Signal id", kind: "text", maxLength: 80 },
  { key: "source_id", label: "Source id", kind: "text", maxLength: 80 },
  { key: "kind", label: "Kind", kind: "select", options: SIGNAL_KINDS },
  { key: "topic", label: "Topic", kind: "text", maxLength: 160 },
  { key: "claim", label: "Claim (untrusted until verified)", kind: "text", maxLength: 300 },
  { key: "observed_at", label: "Observed at (UTC)", kind: "text", maxLength: 24 },
  { key: "expires_at", label: "Expires at (UTC)", kind: "text", maxLength: 24 },
  { key: "risk", label: "Risk", kind: "select", options: LEVELS },
  { key: "urgency", label: "Urgency", kind: "select", options: LEVELS },
  { key: "evidence_ref", label: "Evidence reference", kind: "text", maxLength: 200, hint: "optional; one item" },
  { key: "evidence_stance", label: "Evidence stance", kind: "select", options: STANCES },
  { key: "synthetic", label: "Synthetic", kind: "checkbox" },
] as const;

export function sourceRow(i: number): Row {
  return { source_id: `src-synthetic-${i + 1}`, category: "manual_research", connector_id: "synthetic_fixture", method: "export", authorization: "synthetic_fixture", authorization_ref: "", ai_use: "unknown", simulate: "ok" };
}
export function recordRow(i: number): Row {
  return {
    record_id: `rec-synthetic-${i + 1}`,
    source_id: "src-synthetic-1",
    kind: "demand",
    metric: "search_interest",
    value: "",
    unit: "index",
    period_start_at: "2026-01-01T00:00:00.000Z",
    period_end_at: "2026-02-01T00:00:00.000Z",
    observed_at: "2026-12-01T00:00:00.000Z",
    basis: "period_native",
    evidence_ref: `synthetic:rec-${i + 1}`,
    missing_reason: "",
    synthetic: true,
  };
}
export function signalRow(i: number): Row {
  return {
    signal_id: `sig-synthetic-${i + 1}`,
    source_id: "src-synthetic-1",
    kind: "community_question",
    topic: "",
    claim: "",
    observed_at: "2026-12-18T09:00:00.000Z",
    expires_at: "2026-12-25T09:00:00.000Z",
    risk: "low",
    urgency: "low",
    evidence_ref: "",
    evidence_stance: "supports",
    synthetic: true,
  };
}

function sourceErrors(rows: Row[]): string[] {
  const out: string[] = [];
  if (rows.length < 1) out.push("Sources: at least one source");
  if (rows.length > 20) out.push("Sources: at most 20");
  rows.forEach((r, i) => {
    const c = new RowCheck(r, `Source ${i + 1}`)
      .pattern("source_id", "source id", ANALYTICS_ID)
      .oneOf("category", "category", SOURCE_CATEGORIES)
      .oneOf("connector_id", "connector", FORM_CONNECTORS)
      .oneOf("method", "method", FORM_METHODS)
      .oneOf("authorization", "authorization", FORM_AUTHORIZATIONS)
      .len("authorization_ref", "authorization reference", 3, 200, false)
      .oneOf("ai_use", "may AI read it", AI_USE)
      .oneOf("simulate", "simulated outcome", SIMULATE);
    out.push(...c.errors);
  });
  return [...out, ...duplicateErrors(rows, "source_id", "source_id")];
}

export interface BackfillDraft {
  brandId: string;
  trigger: string;
  variant?: string;
  demandStart: string;
  demandEnd: string;
  contentStart: string;
  contentEnd: string;
  sources: Row[];
  records: Row[];
  note: string;
}

export function backfillErrors(d: BackfillDraft): string[] {
  const out: string[] = [];
  if (!d.brandId) out.push("Choose a brand first");
  if (!(W02_TRIGGERS as readonly string[]).includes(d.trigger)) out.push("Why now: choose one of the list");
  out.push(...windowErrors("Demand window", d.demandStart, d.demandEnd));
  out.push(...windowErrors("Content window", d.contentStart, d.contentEnd, false));
  out.push(...sourceErrors(d.sources));
  if (d.records.length > 300) out.push("Records: at most 300");
  d.records.forEach((r, i) => {
    const c = new RowCheck(r, `Record ${i + 1}`)
      .pattern("record_id", "record id", ANALYTICS_ID)
      .pattern("source_id", "source id", ANALYTICS_ID)
      .oneOf("kind", "kind", RECORD_KINDS)
      .pattern("metric", "metric", METRIC)
      .oneOf("unit", "unit", RECORD_UNITS)
      .ts("period_start_at", "period start")
      .ts("period_end_at", "period end")
      .ts("observed_at", "observed at")
      .oneOf("basis", "basis", RECORD_BASES)
      .len("evidence_ref", "evidence reference", 3, 200)
      .missingValue("value", "missing_reason")
      .after("period_start_at", "period_end_at", "period end must be after period start");
    out.push(...c.errors);
  });
  out.push(...noteErrors(d.note));
  return out;
}

export function backfillBody(d: BackfillDraft): ResearchBackfillCreate {
  return {
    brand_id: d.brandId,
    trigger: d.trigger as ResearchBackfillCreate["trigger"],
    ...(d.variant ? { variant: d.variant as ResearchBackfillCreate["variant"] } : {}),
    demand_window_start_at: d.demandStart.trim(),
    demand_window_end_at: d.demandEnd.trim(),
    content_window_start_at: d.contentStart.trim() || null,
    content_window_end_at: d.contentEnd.trim() || null,
    sources: d.sources.map(sourceBody),
    records: d.records.map((r) => ({
      record_id: str(r, "record_id"),
      source_id: str(r, "source_id"),
      kind: str(r, "kind"),
      metric: str(r, "metric"),
      value: numOrNull(str(r, "value")),
      unit: str(r, "unit"),
      period_start_at: str(r, "period_start_at"),
      period_end_at: str(r, "period_end_at"),
      observed_at: str(r, "observed_at"),
      basis: str(r, "basis"),
      evidence_ref: str(r, "evidence_ref"),
      synthetic: r.synthetic === true,
      missing_reason: str(r, "missing_reason") || null,
    })),
    note: d.note.trim() || null,
  };
}

function sourceBody(r: Row): Record<string, unknown> {
  return {
    source_id: str(r, "source_id"),
    category: str(r, "category"),
    connector_id: str(r, "connector_id"),
    method: str(r, "method"),
    authorization: str(r, "authorization"),
    authorization_ref: str(r, "authorization_ref") || null,
    ai_use: str(r, "ai_use"),
    simulate: str(r, "simulate"),
  };
}

export interface SignalsDraft {
  brandId: string;
  trigger: string;
  variant?: string;
  sources: Row[];
  signals: Row[];
  note: string;
}

export function signalsErrors(d: SignalsDraft): string[] {
  const out: string[] = [];
  if (!d.brandId) out.push("Choose a brand first");
  if (!(W03_TRIGGERS as readonly string[]).includes(d.trigger)) out.push("Why now: choose one of the list");
  out.push(...sourceErrors(d.sources));
  if (d.signals.length > 50) out.push("Signals: at most 50");
  d.signals.forEach((r, i) => {
    const c = new RowCheck(r, `Signal ${i + 1}`)
      .pattern("signal_id", "signal id", ANALYTICS_ID)
      .pattern("source_id", "source id", ANALYTICS_ID)
      .oneOf("kind", "kind", SIGNAL_KINDS)
      .len("topic", "topic", 3, 160)
      .len("claim", "claim", 3, 300)
      .ts("observed_at", "observed at")
      .ts("expires_at", "expires at")
      .oneOf("risk", "risk", LEVELS)
      .oneOf("urgency", "urgency", LEVELS)
      .len("evidence_ref", "evidence reference", 3, 200, false)
      .oneOf("evidence_stance", "evidence stance", STANCES)
      .after("observed_at", "expires_at", "expires at must be after observed at");
    out.push(...c.errors);
  });
  out.push(...noteErrors(d.note));
  return out;
}

export function signalsBody(d: SignalsDraft): ResearchSignalsCreate {
  return {
    brand_id: d.brandId,
    trigger: d.trigger as ResearchSignalsCreate["trigger"],
    ...(d.variant ? { variant: d.variant as ResearchSignalsCreate["variant"] } : {}),
    sources: d.sources.map(sourceBody),
    signals: d.signals.map((r) => {
      const ref = str(r, "evidence_ref");
      return {
        signal_id: str(r, "signal_id"),
        source_id: str(r, "source_id"),
        kind: str(r, "kind"),
        topic: str(r, "topic"),
        claim: str(r, "claim"),
        observed_at: str(r, "observed_at"),
        expires_at: str(r, "expires_at"),
        risk: str(r, "risk"),
        urgency: str(r, "urgency"),
        synthetic: r.synthetic === true,
        evidence: ref ? [{ evidence_ref: ref, source_id: str(r, "source_id"), stance: str(r, "evidence_stance"), synthetic: r.synthetic === true }] : [],
      };
    }),
    audience: [],
    note: d.note.trim() || null,
  };
}
