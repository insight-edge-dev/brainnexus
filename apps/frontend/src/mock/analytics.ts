/**
 * SYNTHETIC sample records for the W16 / W17 / W18 analytics console in Offline Demo Mode.
 * Shapes follow the generated sandbox contract (AnalyticsRunList) and the backend report shapes
 * (analytics_pipeline.finalize_w16/w17/w18). Rule and flag texts mirror the backend constants; every number,
 * id and evidence reference is a neutral placeholder ("offline-sample:..."). Nothing here is measured, recorded
 * or real, and nothing here is evidence: records that model "manual" or "recorded" evidence only exercise the
 * display paths for those classes, and every one of them carries synthetic: true (both labels are shown). Every sample passes validateWire before it is rendered (offlineSample()).
 */
import type { AnalyticsRunList, AnalyticsRunResult } from "../contracts/generated";

const BRAND = "brand-synthetic-a";
const YT = "brand-synthetic-a-youtube-1";
const WA = "brand-synthetic-a-whatsapp-1";
const TG = "brand-synthetic-a-telegram-1";
const WS = "brand-synthetic-a-website";
const W_START = "2026-12-01T00:00:00.000Z";
const W_END = "2026-12-08T00:00:00.000Z";
const C_START = "2026-11-24T00:00:00.000Z";
const C_END = "2026-12-01T00:00:00.000Z";
const AT = "2026-12-18T09:00:00.000Z";

const W16_PENDING = "6f1c2a10-0000-4000-8000-000000000016";
const W16_HELD = "6f1c2a10-0000-4000-8000-000000001016";
const W17_GO = "6f1c2a10-0000-4000-8000-000000000017";
const W18_PENDING = "6f1c2a10-0000-4000-8000-000000000018";
const W18_HELD = "6f1c2a10-0000-4000-8000-000000001018";

function base(execution_id: string, workflow: "W16" | "W17" | "W18", status: string): AnalyticsRunResult {
  return {
    execution_id,
    status,
    spec_workflow_id: workflow,
    workflow,
    approval_id: null,
    approval_decision: null,
    failure_code: null,
    failure_message: null,
    kind: null,
    verdict: null,
    insufficient_evidence: null,
    evidence_synthetic_only: null,
    data_status: null,
    proposal_id: null,
    proposal_status: null,
    source_execution_ids: [],
    approval_level: null,
    payload: null,
    report: null,
    created_at: AT,
    applied: false,
    published: false,
    synthetic: true,
  };
}

// ---- W16: one report pending a human (manual + synthetic + missing + conflict + quarantine) -------------
const fact = (o: Record<string, unknown>) => ({
  version: 1,
  unit: "count",
  status: "RECORDED",
  missing_reason: null,
  measure_class: "native",
  window_start_at: W_START,
  window_end_at: W_END,
  window_days: 7,
  definition_version: 1,
  segment: null,
  ...o,
});

const W16_FACTS = [
  fact({ fact_id: "mf-sample00000001", platform: "youtube", channel_id: YT, metric: "views", value: 120, evidence_class: "manual", synthetic: true, evidence_ref: "offline-sample:manual-export-001", usable: true }),
  fact({ fact_id: "mf-sample00000002", platform: "youtube", channel_id: YT, metric: "watch_time", value: null, unit: "seconds", status: "MISSING", missing_reason: "sample: the export for this window has no watch time column", evidence_class: "manual", synthetic: true, evidence_ref: "offline-sample:manual-export-001", usable: false }),
  fact({ fact_id: "mf-sample00000003", platform: "whatsapp", channel_id: WA, metric: "reactions", value: 14, evidence_class: "synthetic", synthetic: true, evidence_ref: "offline-sample:synthetic-a", usable: false }),
  fact({ fact_id: "mf-sample00000004", platform: "whatsapp", channel_id: WA, metric: "reactions", value: 16, evidence_class: "synthetic", synthetic: true, evidence_ref: "offline-sample:synthetic-b", usable: false }),
];

const FLAG_MISSING = "MISSING: sample: the export for this window has no watch time column";
const FLAG_MANUAL = "MANUAL: manually recorded evidence, not a live API value";
const FLAG_SYN = "SYNTHETIC: labelled; cannot satisfy a gate or stand for a recorded value";
const FLAG_CONFLICT = "CONFLICT: another source reports a different value";

const viewMetric = (f: Record<string, unknown>, flags: string[]) => ({
  fact_id: f.fact_id,
  metric: f.metric,
  value: f.value,
  unit: f.unit,
  status: f.status,
  missing_reason: f.missing_reason,
  measure_class: f.measure_class,
  evidence_class: f.evidence_class,
  synthetic: f.synthetic,
  version: f.version,
  flags,
  window_start_at: f.window_start_at,
  window_end_at: f.window_end_at,
});

const W16_REPORT = {
  facts: W16_FACTS,
  quarantined: [
    {
      record_id: "raw-sample00000005",
      observation_id: "obs-sample-tg-1",
      reasons: ["NOT_AUTHORIZED: source recorded_export not permitted (unauthorized, quarantined: channel state NOT_IN_SCOPE: no authorized metric access; Telegram stays reporting-only even when enabled)"],
    },
  ],
  conflicts: [
    {
      platform: "whatsapp",
      channel_id: WA,
      metric: "reactions",
      window_start_at: W_START,
      window_end_at: W_END,
      fact_ids: ["mf-sample00000003", "mf-sample00000004"],
      values: [14, 16],
      resolution: "UNRESOLVED: correct the source or annotate; never averaged or picked",
    },
  ],
  entitlements: [
    { platform: "telegram", channel_id: TG, status: "NOT_AUTHORIZED", allowed_sources: [], memory_eligible: false, reason: "channel state NOT_IN_SCOPE: no authorized metric access; Telegram stays reporting-only even when enabled" },
    { platform: "website", channel_id: WS, status: "FIRST_PARTY_MANUAL_ONLY", allowed_sources: ["manual_evidence", "synthetic"], memory_eligible: false, reason: "website scope PENDING an owner decision: manual evidence or synthetic only, never tracked or inferred" },
    { platform: "whatsapp", channel_id: WA, status: "AUTHORIZED", allowed_sources: ["recorded_export", "manual_evidence", "synthetic"], memory_eligible: true, reason: "authorized channel of the brand (planning scope; no live connector call)" },
    { platform: "youtube", channel_id: YT, status: "AUTHORIZED", allowed_sources: ["recorded_export", "manual_evidence", "synthetic"], memory_eligible: true, reason: "authorized channel of the brand (planning scope; no live connector call)" },
  ],
  view: {
    platforms: [
      { platform: "whatsapp", channels: [{ channel_id: WA, metrics: [viewMetric(W16_FACTS[2], [FLAG_CONFLICT, FLAG_SYN]), viewMetric(W16_FACTS[3], [FLAG_CONFLICT, FLAG_SYN])] }] },
      { platform: "youtube", channels: [{ channel_id: YT, metrics: [viewMetric(W16_FACTS[0], [FLAG_MANUAL]), viewMetric(W16_FACTS[1], [FLAG_MISSING, FLAG_MANUAL])] }] },
    ],
    verdict: "SUFFICIENT",
    insufficient_evidence: false,
    evidence_synthetic_only: false,
    statements: [
      "4 metric fact(s), 1 missing (shown as MISSING, never 0), 1 observation(s) quarantined, 1 conflict(s).",
      "Reported per platform and channel: no cross-platform rank, no totals and no reach or follower sums.",
    ],
    ranking: null,
    totals: null,
    decision: "HOLD_FOR_HUMAN_APPROVAL",
  },
};

const W16_PENDING_RUN: AnalyticsRunResult = {
  ...base(W16_PENDING, "W16", "AWAITING_APPROVAL"),
  approval_id: "a16c2a10-0000-4000-8000-000000000016",
  approval_decision: "PENDING",
  kind: "metric_report",
  verdict: "SUFFICIENT",
  insufficient_evidence: false,
  evidence_synthetic_only: false,
  approval_level: "sandbox_review",
  payload: "Offline sample metric report (synthetic placeholder text).",
  report: W16_REPORT,
};

const W16_HELD_RUN: AnalyticsRunResult = {
  ...base(W16_HELD, "W16", "HELD"),
  failure_code: "INSUFFICIENT_EVIDENCE",
  failure_message: "insufficient evidence: no usable recorded or synthetic observation (nothing estimated)",
  kind: "metric_report",
  verdict: "INSUFFICIENT_EVIDENCE",
  insufficient_evidence: true,
  evidence_synthetic_only: false,
  approval_level: "sandbox_review",
  report: {
    facts: [],
    quarantined: [],
    conflicts: [],
    entitlements: [],
    view: {
      platforms: [],
      verdict: "INSUFFICIENT_EVIDENCE",
      insufficient_evidence: true,
      evidence_synthetic_only: false,
      statements: ["INSUFFICIENT EVIDENCE: no usable recorded observation; nothing was estimated or filled in."],
      ranking: null,
      totals: null,
      decision: "HOLD_FOR_HUMAN_APPROVAL",
    },
  },
};

// ---- W17: an attribution report a human approved (GO) ---------------------------------------------------
// Approver identity (Batch 5 lane D backend field; spread so it typechecks before contract regeneration).
const W17_APPROVER = { approver_id: "actor-sample-approver", approver_kind: "SANDBOX_SYNTHETIC" };

const W17_RUN: AnalyticsRunResult = {
  ...base(W17_GO, "W17", "AWAITING_APPROVAL"),
  ...W17_APPROVER,
  approval_id: "a17c2a10-0000-4000-8000-000000000017",
  approval_decision: "GO",
  kind: "attribution_report",
  verdict: "SUFFICIENT",
  insufficient_evidence: false,
  evidence_synthetic_only: false,
  approval_level: "sandbox_review",
  payload: "Offline sample attribution report (synthetic placeholder text).",
  report: {
    facts: [
      fact({ fact_id: "mf-sample00000101", platform: "website", channel_id: WS, metric: "verified_outcomes", value: 2, measure_class: "first_party", evidence_class: "manual", synthetic: true, evidence_ref: "offline-sample:ev-3;offline-sample:ev-4", segment: "youtube/yt-cta-1/manual", usable: true }),
      fact({ fact_id: "mf-sample00000102", platform: "website", channel_id: WS, metric: "verified_outcomes", value: 1, measure_class: "first_party", evidence_class: "manual", synthetic: true, window_start_at: C_START, window_end_at: C_END, evidence_ref: "offline-sample:ev-9", segment: "youtube/yt-cta-1/manual", usable: true }),
    ],
    funnels: [
      { period: "comparison", origin_platform: "youtube", link_tag: "yt-cta-1", evidence_class: "manual", synthetic: true, counts: { click: 2, qualified_visit: 1, verified_outcome: 1 }, calculated_ratios: { qualified_visit_per_click: 0.5, verified_outcome_per_qualified_visit: 1 }, event_ids: ["ev-7", "ev-8", "ev-9"] },
      { period: "current", origin_platform: "youtube", link_tag: "yt-cta-1", evidence_class: "manual", synthetic: true, counts: { click: 3, qualified_visit: 2, verified_outcome: 2 }, calculated_ratios: { qualified_visit_per_click: 0.6667, verified_outcome_per_qualified_visit: 1 }, event_ids: ["ev-1", "ev-2", "ev-3", "ev-4"] },
      { period: "current", origin_platform: "unknown", link_tag: "unlinked", evidence_class: "manual", synthetic: true, counts: { click: 0, qualified_visit: 0, verified_outcome: 1 }, calculated_ratios: { qualified_visit_per_click: null, verified_outcome_per_qualified_visit: null }, event_ids: ["ev-5"] },
    ],
    attribution: [
      {
        outcome_event_id: "ev-3",
        status: "ATTRIBUTED_TAGGED_LINK",
        link_tag: "yt-cta-1",
        origin_platform: "youtube",
        content_ref: "offline-sample-content-1",
        confidence: "medium",
        qualified_visit_on_path: true,
        synthetic: true,
        evidence: [
          { event_id: "ev-1", evidence_ref: "offline-sample:ev-1" },
          { event_id: "ev-3", evidence_ref: "offline-sample:ev-3" },
        ],
        reason: "last tagged click before the outcome (correlation, not proof of causation)",
      },
      {
        outcome_event_id: "ev-5",
        status: "UNATTRIBUTED",
        link_tag: null,
        confidence: "none",
        evidence: [{ event_id: "ev-5", evidence_ref: "offline-sample:ev-5" }],
        reason: "no tagged click before this outcome: explicitly unlinked (never guessed)",
      },
    ],
    causality: "correlation only: an attribution claim does not prove that the content caused the outcome",
    comparison: { status: "COMPARABLE", reasons: [], verified_outcomes: { current: 3, comparison: 1 } },
    rejection_log: [
      { event_id: "ev-6", kind: "REJECTED", reasons: ["consent withdrawn: processing stopped (deletion per policy)"], at: AT },
      { event_id: "ev-2", kind: "REPLAY_IGNORED", reasons: ["repeated event id: ignored with audit (no double count)"], at: AT },
    ],
  },
};

// ---- W18: a pending optimization proposal and a refused (HELD) one --------------------------------------
const W18_PENDING_RUN: AnalyticsRunResult = {
  ...base(W18_PENDING, "W18", "AWAITING_APPROVAL"),
  approval_id: "a18c2a10-0000-4000-8000-000000000018",
  approval_decision: "PENDING",
  kind: "optimization_proposal",
  data_status: "COMPARABLE",
  proposal_id: "opt-sample0000000001",
  proposal_status: "PENDING",
  source_execution_ids: [W17_GO],
  approval_level: "sandbox_review",
  payload: "Offline sample optimization proposal (synthetic placeholder text).",
  report: {
    signals: [
      { platform: "website", channel_id: WS, metric: "verified_outcomes", segment: "youtube/yt-cta-1/manual", current_value: 2, current_fact_id: "mf-sample00000101", window_days: 7, evidence_class: "manual", kind: "CHANGE", change_pct: 100, previous_value: 1, previous_fact_id: "mf-sample00000102", note: "like windows (same length, no overlap)" },
    ],
    hypotheses: [
      { hypothesis_id: "hyp-sample000001", priority: 1, signal_metric: "verified_outcomes", platform: "website", channel_id: WS, statement: "verified_outcomes moved 100% may relate to: call to action wording or placement changed", status: "UNTESTED", confidence: "low", supporting_fact_ids: ["mf-sample00000101", "mf-sample00000102"], needs_evidence: "a second, independent metric and a bounded experiment", candidate_variable: "cta", order: 0 },
      { hypothesis_id: "hyp-sample000002", priority: 1, signal_metric: "verified_outcomes", platform: "website", channel_id: WS, statement: "verified_outcomes moved 100% may relate to: landing step friction changed", status: "UNTESTED", confidence: "low", supporting_fact_ids: ["mf-sample00000101", "mf-sample00000102"], needs_evidence: "a second, independent metric and a bounded experiment", candidate_variable: "other", order: 1 },
    ],
    recommendation: { action: "bounded_experiment", hypothesis_id: "hyp-sample000001", variable: "cta_copy_and_placement", summary: "test one change on website brand-synthetic-a-website: verified_outcomes moved 100% may relate to: call to action wording or placement changed" },
    alternatives: [
      { action: "continue_observing", summary: "keep the current strategy; collect another like window" },
      { action: "no_change", summary: "record the signal only; no experiment" },
    ],
    threshold_level: "L2",
    compliance_hold: false,
    experiment: {
      experiment_id: "exp-sample000001",
      status: "PROPOSED_PENDING_APPROVAL",
      reason: "one variable, predeclared window; runs only after a named human approves",
      variable: "cta_copy_and_placement",
      platform: "website",
      channel_id: WS,
      window_days: 14,
      min_observations_per_arm: 30,
      simultaneous_changes: 1,
      permitted_features: ["organic variant on the same channel using native features only"],
      prohibited: ["paid promotion or traffic purchase", "simultaneous changes", "exposure manipulation", "automatic rollout"],
      stop_rules: ["compliance harm -> stop", "instrumentation mismatch -> suspend interpretation", "insufficient observations -> continue within the window or inconclusive"],
    },
    variants: [
      { variant_id: "exp-sample000001-control", arm: "control", version: 1, spec: "keep the current call to action unchanged (reference only, not copied)", status: "SPECIFICATION", applied: false },
      { variant_id: "exp-sample000001-variant_b", arm: "variant_b", version: 1, spec: "move the call to action to the first line and phrase it as one clear next step", status: "SPECIFICATION", applied: false },
    ],
    experiment_record: {
      experiment_id: "exp-sample000001",
      outcome: "INCONCLUSIVE_NOT_RUN",
      observations_per_arm: null,
      reasons: ["the experiment has not run: nothing was exposed or measured (no result is invented)", "below the predeclared minimum of 30 observations per arm", "no rule is promoted from an untested hypothesis"],
      rule_promotion: false,
    },
    memory_proposal: { proposal_id: "opt-sample0000000001", namespace: `brand:${BRAND}`, cross_brand: false, memory_write: "NONE", status: "PROPOSED", items: [] },
  },
};

const W18_HELD_RUN: AnalyticsRunResult = {
  ...base(W18_HELD, "W18", "HELD"),
  failure_code: "POLICY_HOLD",
  failure_message: `W18 sources refused: ${W16_PENDING}: not approved by a named human (decision PENDING)`,
  source_execution_ids: [W16_PENDING],
};

export const MOCK_ANALYTICS_RUNS: AnalyticsRunList = {
  items: [W18_PENDING_RUN, W18_HELD_RUN, W17_RUN, W16_PENDING_RUN, W16_HELD_RUN],
  next_cursor: null,
  synthetic: true,
};

export const MOCK_ANALYTICS_PROPOSALS: AnalyticsRunList = {
  items: [W18_PENDING_RUN, W18_HELD_RUN],
  next_cursor: null,
  synthetic: true,
};
