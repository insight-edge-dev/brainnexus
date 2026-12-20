/**
 * Read-only client for the consolidated staging-evaluation readiness (Batch 8 lane A / Batch 9 lane 1):
 * GET /sandbox/v1/staging-eval/{readiness,usage,evaluations}. Types are generated.
 *
 * Deliberately absent: authorization, revoke, shutdown/resume, corrections and evaluation-run calls. Those are named
 * human operator actions recorded by the backend; the console only shows what is still missing. Nothing here can send
 * a request to a provider. Supplier price fields (`docs_read_usd_per_1m`) are never read by the UI.
 */
import type { StagingEvalReadiness, StagingEvalReportList, StagingUsageSummary } from "../contracts/generated";
import { optionalGet, type Optional } from "./optional";

export type { StagingEvalReadiness, StagingEvalReportList, StagingUsageSummary };

export const stagingApi = {
  readiness: (): Promise<Optional<StagingEvalReadiness>> => optionalGet<StagingEvalReadiness>("staging-eval/readiness", "staging evaluation readiness"),
  usage: (): Promise<Optional<StagingUsageSummary>> => optionalGet<StagingUsageSummary>("staging-eval/usage?days=30", "staging evaluation usage"),
  reports: (): Promise<Optional<StagingEvalReportList>> => optionalGet<StagingEvalReportList>("staging-eval/evaluations?limit=20", "staging evaluation reports"),
};

/**
 * Human wording for the backend's fixed readiness codes (connectors/staging_eval.real_run_refusals and the readiness
 * route at base 4c9027e). An unknown code (e.g. one Lane 1 adds) is shown verbatim with its detail, never guessed.
 */
export const STAGING_CODE_TEXT: Record<string, string> = {
  REAL_EXECUTION_DISABLED: "Real execution switch is off (set only after authorization).",
  PROVIDER_CONFIG_MISSING: "Git-ignored provider configuration is missing.",
  ROUTE_PENDING_OWNER: "A model route still needs owner verification.",
  ROUTE_OR_PRICE_UNKNOWN: "A routed model or its configured price is unknown (fails closed).",
  ADAPTER_NOT_REGISTERED: "The real adapter is not registered.",
  ADAPTER_DISABLED: "The real adapter is disabled.",
  ADAPTER_CONFIG_INVALID: "The real adapter configuration is invalid.",
  CREDENTIAL_ABSENT: "No credential reference is configured (values are never shown).",
  NO_APPROVED_SPEND_CAP: "No approved spend cap (cap is 0 until independent billing approval).",
  CEILING_EXCEEDS_APPROVED_CAP: "The run ceiling exceeds the approved cap.",
  STAGING_READINESS_UNAVAILABLE: "Staging readiness could not be established.",
  TEST_ENVIRONMENT: "This is a test environment; real runs are refused.",
};
