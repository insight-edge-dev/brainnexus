/**
 * SYNTHETIC lane B intelligence task readiness sample for Offline Demo Mode (shape: generated BrainTaskReadinessList
 * BrainTaskReadinessList). Two of the backend's task kinds are shown for illustration only; the backend returns all
 * of them. live_validated is always false and no real provider call has been made. Not evidence.
 */
import type { BrainTaskReadinessList } from "../contracts/generated";

const LIVE_BLOCKER =
  "live validation needs an owner-verified model route, an approved spend limit (real cap is 0) and an authorized staging run; no real provider call has been made";

export const MOCK_BRAIN_TASKS: BrainTaskReadinessList = {
  items: [
    {
      task_kind: "brain_decomposition",
      title: "Goal decomposition",
      template_id: "sample.brain_decomposition",
      template_version: "0.0.0-sample",
      operation: "reasoning",
      complexity: "complex",
      max_output_units: 1500,
      max_context_chars: 8000,
      repair_budget: 1,
      input_schema: "DecompositionIn",
      output_schema: "DecompositionOut",
      fallback: "deterministic",
      tests: ["sample::test_mock_path_valid_output[brain_decomposition]"],
      model_ready: true,
      live_validated: false,
      blockers: [LIVE_BLOCKER],
    },
    {
      task_kind: "brain_financial_claims",
      title: "Financial claim extraction (UNVERIFIED)",
      template_id: "sample.brain_financial_claims",
      template_version: "0.0.0-sample",
      operation: "structured",
      complexity: "standard",
      max_output_units: 2000,
      max_context_chars: 8000,
      repair_budget: 1,
      input_schema: "FinancialClaimsIn",
      output_schema: "FinancialClaimsOut",
      fallback: "deterministic",
      tests: [],
      model_ready: false,
      live_validated: false,
      blockers: ["mock-path tests missing", LIVE_BLOCKER],
    },
  ],
  model_ready: 1,
  live_validated: 0,
  real_provider_calls: 0,
  checked_at: "2026-12-18T09:00:00.000Z",
  synthetic: true,
};
