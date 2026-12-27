/**
 * SYNTHETIC sample records for the W02 / W03 research console in Offline Demo Mode. Shapes follow the generated
 * contract (ResearchRunList, ResearchConnectorList) and the backend report shapes (research_pipeline.finalize_w02 /
 * finalize_w03, skills_research rows). Failure codes and messages mirror the backend constants; every id, value
 * and evidence reference is a neutral placeholder ("offline-sample:..."). Nothing here was fetched, measured or
 * recorded and nothing here is evidence. The connector rows mirror source_connectors.CONNECTORS (names only).
 */
import type { ResearchConnectorList, ResearchRunList, ResearchRunResult } from "../contracts/generated";

const AT = "2026-12-18T09:00:00.000Z";
const D0 = "2025-12-01T00:00:00.000Z";
const D1 = "2026-12-01T00:00:00.000Z";

const W02_PENDING = "7a1c2a10-0000-4000-8000-000000000002";
const W02_HELD = "7a1c2a10-0000-4000-8000-000000001002";
const W03_PENDING = "7a1c2a10-0000-4000-8000-000000000003";
const W03_CONFLICT = "7a1c2a10-0000-4000-8000-000000001003";
const W03_PENDING_EV = "7a1c2a10-0000-4000-8000-000000002003";
const W03_NO_CANDIDATE = "7a1c2a10-0000-4000-8000-000000003003";

function base(execution_id: string, workflow: "W02" | "W03", status: string): ResearchRunResult {
  return {
    execution_id,
    status,
    spec_workflow_id: workflow,
    workflow,
    approval_id: null,
    approval_decision: null,
    failure_code: null,
    failure_message: null,
    route_to: null,
    kind: workflow === "W02" ? "historical_backfill" : "signal_opportunities",
    evidence_status: null,
    evidence_synthetic_only: null,
    queued: null,
    route_to_w04: [],
    approval_level: "sandbox_review",
    payload: null,
    report: null,
    created_at: AT,
    day1_hold: false,
    applied: false,
    published: false,
    synthetic: true,
  };
}

const srcRow = (o: Record<string, unknown>) => ({ category: "manual_research", method: "export", route_to: null, memory_eligible: false, synthetic: true, ...o });

// ---- W02: a backfill pending a human (one source admitted, one unavailable fetch, one gap) -------------------
const W02_PENDING_RUN: ResearchRunResult = {
  ...base(W02_PENDING, "W02", "AWAITING_APPROVAL"),
  approval_id: "b02c2a10-0000-4000-8000-000000000002",
  approval_decision: "PENDING",
  evidence_status: "SYNTHETIC_ONLY",
  evidence_synthetic_only: true,
  route_to_w04: ["src-sample-gap"],
  payload: "Offline sample historical backfill (synthetic placeholder text).",
  report: {
    sources: [
      srcRow({ source_id: "src-sample-1", connector_id: "synthetic_fixture", status: "AUTHORIZED", code: "ADMITTED", reason: "sample: synthetic fixture admitted" }),
      srcRow({ source_id: "src-sample-2", connector_id: "synthetic_fixture", status: "AUTHORIZED", code: "ADMITTED", reason: "sample: synthetic fixture admitted" }),
      srcRow({ source_id: "src-sample-gap", connector_id: "manual_import", status: "GAP", code: "SOURCE_NOT_AUTHORIZED", reason: "no authorization basis: connector stopped, gap routed to W04", route_to: "W04" }),
    ],
    queue: [
      { queue_id: "q-sample-1", source_id: "src-sample-1", connector_id: "synthetic_fixture", window_kind: "demand", start_at: D0, end_at: D1, span: 12, span_unit: "months", target: "12-24 months", target_status: "MEETS_TARGET" },
      { queue_id: "q-sample-2", source_id: "src-sample-2", connector_id: "synthetic_fixture", window_kind: "demand", start_at: D0, end_at: D1, span: 12, span_unit: "months", target: "12-24 months", target_status: "MEETS_TARGET" },
    ],
    manifests: [
      { queue_id: "q-sample-1", source_id: "src-sample-1", connector_id: "synthetic_fixture", window_kind: "demand", window_start_at: D0, window_end_at: D1, outcome: "OK", attempts: 1, backoff_s: [], record_count: 2, withheld: [], synthetic: true, reason: "sample: fixture returned", fetched_at: AT, manifest_sha256: "0".repeat(64) },
      { queue_id: "q-sample-2", source_id: "src-sample-2", connector_id: "synthetic_fixture", window_kind: "demand", window_start_at: D0, window_end_at: D1, outcome: "UNAVAILABLE", attempts: 3, backoff_s: [1, 2], record_count: null, withheld: [], synthetic: true, reason: "sample: source unavailable after bounded retries (never zero)", fetched_at: AT, manifest_sha256: "1".repeat(64) },
    ],
    coverage: [
      { source_id: "src-sample-1", window_kind: "demand", fetch_outcome: "OK", status: "PARTIAL", periods_usable: 1, months_covered: 1, route_to: null },
      { source_id: "src-sample-2", window_kind: "demand", fetch_outcome: "UNAVAILABLE", status: "UNAVAILABLE", periods_usable: null, months_covered: null, route_to: "W04" },
    ],
    records: [
      { record_id: "rec-sample-1", source_id: "src-sample-1", kind: "demand", metric: "search_interest", value: 42, unit: "index", period_start_at: D0, period_end_at: "2026-01-01T00:00:00.000Z", status: "VALID", reasons: [], synthetic: true, evidence_ref: "offline-sample:rec-1", usable: true },
      { record_id: "rec-sample-2", source_id: "src-sample-1", kind: "demand", metric: "search_interest", value: null, unit: "index", period_start_at: "2026-01-01T00:00:00.000Z", period_end_at: "2026-02-01T00:00:00.000Z", status: "MISSING", reasons: ["MISSING: sample: the export has no value for this month (never 0, never interpolated)"], synthetic: true, evidence_ref: "offline-sample:rec-2", usable: false },
    ],
    evidence_registry: { registry_id: "reg-sample-1", searchable_after_approval: ["rec-sample-1"], reporting_only: [], exclusions: [] },
    baselines: [],
    coverage_gaps: ["src-sample-2 demand: UNAVAILABLE (routed to W04; never counted as zero)", "src-sample-gap: SOURCE_NOT_AUTHORIZED (routed to W04)"],
  },
};

const W02_HELD_RUN: ResearchRunResult = {
  ...base(W02_HELD, "W02", "HELD"),
  failure_code: "SOURCE_NOT_AUTHORIZED",
  failure_message: "no admissible source: every connector stopped or refused; gaps routed to W04 manual evidence",
  route_to: "W04",
  evidence_status: "NO_USABLE_RECORDS",
  route_to_w04: ["src-sample-none"],
};

// ---- W03: one queue pending a human and three honest HOLDs ---------------------------------------------------
const W03_PENDING_RUN: ResearchRunResult = {
  ...base(W03_PENDING, "W03", "AWAITING_APPROVAL"),
  approval_id: "b03c2a10-0000-4000-8000-000000000003",
  approval_decision: "PENDING",
  evidence_synthetic_only: true,
  queued: 1,
  payload: "Offline sample signal queue (synthetic placeholder text).",
  report: {
    candidates: [
      { signal_id: "sig-sample-1", source_id: "src-sample-1", kind: "community_question", topic: "sample topic one", claim: "sample claim (untrusted until verified)", observed_at: AT, expires_at: "2026-12-25T09:00:00.000Z", risk: "low", urgency: "medium", evidence: [], synthetic: true, status: "CANDIDATE", reasons: [] },
      { signal_id: "sig-sample-old", source_id: "src-sample-1", kind: "news_event", topic: "sample expired topic", claim: "sample claim", observed_at: "2026-12-01T09:00:00.000Z", expires_at: "2026-12-02T09:00:00.000Z", risk: "low", urgency: "low", evidence: [], synthetic: true, status: "EXPIRED", reasons: ["expired: revalidate or archive"] },
    ],
    dossiers: [
      { dossier_id: "dos-sample-1", signal_id: "sig-sample-1", topic: "sample topic one", claim: "sample claim (untrusted until verified)", claim_status: "VERIFIED", status: "VERIFIED", supporting_sources: ["src-sample-1", "src-sample-2"], contradicting: [], evidence_refs: ["offline-sample:ev-1", "offline-sample:ev-2"], confidence: 0.6, synthetic: true, next_action: "queue for a human decision" },
    ],
    opportunities: [
      { opportunity_id: "opp-sample-1", signal_id: "sig-sample-1", dossier_id: "dos-sample-1", topic: "sample topic one", rationale: ["sample rationale (synthetic)"], score: 0.5, risk: "low", urgency: "medium", expires_at: "2026-12-25T09:00:00.000Z", synthetic: true, auto_publish: false, ranking_claim: null, status: "PROPOSED" },
    ],
    not_scored: [],
    queue: [
      { queue_id: "oq-sample-1", opportunity_id: "opp-sample-1", priority: "MEDIUM", urgency_overridden_by_risk: false, sla_hours: 48, sla_due_at: "2026-12-20T09:00:00.000Z", requires_human_approval: true, approval_level: "sandbox_review", dependencies: [], expires_at: "2026-12-25T09:00:00.000Z", dispatch: "NOT_DISPATCHED" },
    ],
    held_for_clarification: [],
  },
};

const W03_CONFLICT_RUN: ResearchRunResult = {
  ...base(W03_CONFLICT, "W03", "HELD"),
  failure_code: "CONFLICTING_EVIDENCE",
  failure_message: "conflicting evidence: held; clarification requested",
  queued: 0,
  report: {
    candidates: [],
    dossiers: [
      { dossier_id: "dos-sample-2", signal_id: "sig-sample-2", topic: "sample contested topic", claim: "sample claim", claim_status: "CONTESTED", status: "CONFLICTING", supporting_sources: ["src-sample-1"], contradicting: ["src-sample-2"], evidence_refs: ["offline-sample:ev-3", "offline-sample:ev-4"], confidence: 0, synthetic: true, next_action: "clarify with the source owner; never stated as fact" },
    ],
    opportunities: [],
    not_scored: [],
    queue: [],
    held_for_clarification: ["sig-sample-2"],
  },
};

const W03_PENDING_EV_RUN: ResearchRunResult = {
  ...base(W03_PENDING_EV, "W03", "HELD"),
  failure_code: "PENDING_EVIDENCE",
  failure_message: "no verified signal: pending evidence (route to W04 manual evidence)",
  route_to: "W04",
  queued: 0,
};

const W03_NO_CANDIDATE_RUN: ResearchRunResult = {
  ...base(W03_NO_CANDIDATE, "W03", "HELD"),
  failure_code: "NO_CANDIDATE_SIGNAL",
  failure_message: "no admissible, unexpired candidate signal (nothing to queue)",
  route_to: "W04",
  queued: 0,
};

export const MOCK_RESEARCH_RUNS: ResearchRunList = {
  items: [W03_PENDING_RUN, W03_CONFLICT_RUN, W03_PENDING_EV_RUN, W03_NO_CANDIDATE_RUN, W02_PENDING_RUN, W02_HELD_RUN],
  next_cursor: null,
  synthetic: true,
};

const real = (connector_id: string, provider_category: string, env: string) => ({
  connector_id,
  kind: "real",
  provider_category,
  entitlement: "UNKNOWN_PENDING_OWNER",
  paid: null,
  env_var_names: [env],
  admitted_now: false,
});

export const MOCK_RESEARCH_CONNECTORS: ResearchConnectorList = {
  items: [
    { connector_id: "manual_import", kind: "manual", provider_category: "owner manual export", entitlement: "OWNER_EXPORT", paid: false, env_var_names: [], admitted_now: true },
    { connector_id: "synthetic_fixture", kind: "mock", provider_category: "synthetic test fixture", entitlement: "SYNTHETIC", paid: false, env_var_names: [], admitted_now: true },
    real("search_trends_api", "search demand / trends", "BN_SEARCH_TRENDS_API_KEY_REF"),
    real("youtube_data_api", "platform history (YouTube)", "BN_YOUTUBE_DATA_API_KEY_REF"),
    real("whatsapp_channel_export", "platform history (WhatsApp)", "BN_WHATSAPP_EXPORT_TOKEN_REF"),
    real("news_feed_api", "news / events feed", "BN_NEWS_FEED_API_KEY_REF"),
    real("community_qa_api", "community questions", "BN_COMMUNITY_QA_API_KEY_REF"),
    real("telegram_bot_api", "Telegram (reporting-only)", "BN_TELEGRAM_BOT_TOKEN_REF"),
    real("serp_rank_api", "search rank checks", "BN_SERP_RANK_API_KEY_REF"),
    real("search_console_api", "own website: searches and clicks", "BN_SEARCH_CONSOLE_CREDENTIAL_REF"),
    real("url_inspection_api", "own website: is a page in the index", "BN_SEARCH_CONSOLE_CREDENTIAL_REF"),
    real("keyword_data_api", "keyword figures", "BN_KEYWORD_DATA_API_KEY_REF"),
    real("site_speed_check", "own website: speed and accessibility", "BN_SITE_SPEED_API_KEY_REF"),
    real("rich_results_check", "own website: structured data", "BN_RICH_RESULTS_CREDENTIAL_REF"),
  ],
  real_adapters_enabled: false,
  synthetic: true,
};
