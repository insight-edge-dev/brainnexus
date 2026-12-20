/**
 * SYNTHETIC staging-evaluation readiness sample for Offline Demo Mode (shape: generated StagingEvalReadiness).
 * Placeholder purposes/tasks only: no model id, price, credential or approval appears here. Real execution DISABLED,
 * approved cap 0, nothing ready.
 */
import type { StagingEvalReadiness, StagingEvalReportList, StagingUsageSummary } from "../contracts/generated";

export const MOCK_STAGING_READINESS: StagingEvalReadiness = {
  real_execution: "DISABLED",
  ready_for_real_run: false,
  missing: [
    { code: "REAL_EXECUTION_DISABLED", detail: "BN_PROVIDER_REAL_ENABLED is not 1" },
    { code: "PROVIDER_CONFIG_MISSING", detail: "sample: provider configuration not found" },
  ],
  purposes: [
    { purpose: "text", operation: "text", complexity: "standard", model_id: null, status: "NOT_CONFIGURED", verified_at: null, warnings: [], candidates: [] },
    { purpose: "embeddings", operation: "embedding", complexity: "standard", model_id: null, status: "NOT_CONFIGURED", verified_at: null, warnings: [], candidates: [] },
  ],
  tasks: [{ task_kind: "sample_task", purpose: "text", operation: "text", complexity: "standard", model_id: null, model_ready: false, refused: "sample: no route" }],
  warnings: [],
  approved_cap_microcredits: 0,
  proposed_initial_cap_usd: "sample",
  real_calls_total: 0,
  sdk: { package: "sample" },
  checked_at: "2026-01-01T00:00:00.000Z",
  synthetic: true,
};

export const MOCK_STAGING_USAGE: StagingUsageSummary = {
  billing_scope: "NON_BILLABLE",
  commercial_billing: "OFF",
  corrected_requests: 0,
  input_units: 0,
  items: [],
  output_units: 0,
  purpose: "staging_evaluation",
  records: 0,
  requests: 0,
  reserved_open_microcredits: 0,
  settled_cost_microcredits: 0,
  uncertain_request_keys: [],
  variance_microcredits: 0,
  window_end: "2026-01-01T00:00:00.000Z",
  window_start: "2025-12-02T00:00:00.000Z",
};

export const MOCK_STAGING_REPORTS: StagingEvalReportList = { items: [], synthetic: true };
