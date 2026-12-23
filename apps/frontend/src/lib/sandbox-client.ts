/**
 * Typed client for the /sandbox/v1 contract, generated from the backend OpenAPI
 * (src/contracts/generated.ts). Browser calls go to the same-origin BFF proxy
 * (/api/sandbox/...); the backend bearer token never enters the browser.
 * No mock fallback: any failure throws SandboxApiError and the UI shows an error + Retry.
 */
import type {
  AgentFactoryCreate,
  AgentFactoryList,
  AgentFactoryResult,
  AgentList,
  ApprovalDecisionRequest,
  ApprovalDecisionResponse,
  ApprovalList,
  ArticleCreate,
  ArticleList,
  ArticleResult,
  ArticleRulesOut,
  AuditResponse,
  BrandList,
  CalendarActionResult,
  CalendarCancel,
  CalendarEntryCreate,
  CalendarEntryDetail,
  CalendarEntryList,
  CalendarEntryOut,
  CalendarExecutionSummary,
  CalendarList,
  CalendarPlanCreate,
  CalendarReschedule,
  ChannelConfigItem,
  ChannelConfigList,
  ChannelConfigUpdate,
  ChannelList,
  ContentRequestCreate,
  ContentRequestCreated,
  ContentRequestList,
  ContentRequestOut,
  ContextHandoffCreate,
  ContextHandoffList,
  ContextHandoffOut,
  ContextHandoffResult,
  ContextResponse,
  CredentialEventCreate,
  CredentialEventList,
  CredentialEventResult,
  CredentialRegistryOut,
  EvidenceDefinitionsOut,
  FactoryRolesOut,
  HealthResponse,
  ManualEvidenceCreate,
  ManualEvidenceList,
  ManualEvidenceResult,
  OnboardingCreate,
  OnboardingGatesOut,
  OnboardingList,
  OnboardingResult,
  PipelineRunCreate,
  PipelineRunList,
  PipelineRunOut,
  PipelineRunResult,
  PipelineScheduleResult,
  PolicyChangeCreate,
  PolicyChangeResult,
  PolicyImpactList,
  PolicyState,
  PromptOptimizationCreate,
  PromptOptimizationList,
  PromptOptimizationResult,
  PromptRegistryOut,
  PromptRollbackCreate,
  PromptRollbackResult,
  ReceiptList,
  RecoveryControlsOut,
  RecoveryEventCreate,
  RecoveryEventList,
  RecoveryEventResult,
  RecoveryResumeResult,
  ScheduleIntentList,
  ScheduleIntentOut,
  SecurityControlsOut,
  SpendResponse,
  ThinkTankCreate,
  ThinkTankList,
  ThinkTankPoolOut,
  ThinkTankResult,
  WorkflowExecutionList,
} from "../contracts/generated";
import { validateWire } from "../contracts/validate";

export class SandboxApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly errorCode: string,
    readonly correlationId: string | null,
    readonly retryable: boolean,
  ) {
    super(message);
    this.name = "SandboxApiError";
  }
}

function readError(json: unknown, status: number): { message: string; errorCode: string; correlationId: string | null; retryable: boolean } {
  if (json && typeof json === "object") {
    const o = json as Record<string, unknown>;
    return {
      message: typeof o.message === "string" && o.message ? o.message : `Request failed with HTTP ${status}`,
      errorCode: typeof o.error_code === "string" ? o.error_code : `HTTP_${status}`,
      correlationId: typeof o.correlation_id === "string" ? o.correlation_id : null,
      retryable: o.retryable === true,
    };
  }
  return { message: `Request failed with HTTP ${status}`, errorCode: `HTTP_${status}`, correlationId: null, retryable: status >= 500 };
}

export async function sandboxGet<T>(path: string, fetchImpl: typeof fetch = fetch): Promise<T> {
  let res: Response;
  try {
    res = await fetchImpl(`/api/sandbox/${path}`, {
      method: "GET",
      headers: { accept: "application/json" },
      cache: "no-store",
    });
  } catch {
    throw new SandboxApiError("Cannot reach the frontend proxy for the local backend.", 0, "NETWORK_ERROR", null, true);
  }
  let json: unknown = null;
  try {
    json = await res.json();
  } catch {
    json = null;
  }
  if (!res.ok) {
    const e = readError(json, res.status);
    throw new SandboxApiError(e.message, res.status, e.errorCode, e.correlationId, e.retryable);
  }
  const v = validateWire(json, "$", opaqueFor(path));
  if (!v.ok) {
    throw new SandboxApiError(`Response violates the snake_case/UTC wire contract: ${v.errors[0]}`, res.status, "WIRE_CONTRACT", null, false);
  }
  return json as T;
}

/** Central Brain step outputs and result count maps are typed agent payloads (e.g. W04 counts keyed by status), not wire envelopes, and the
 * console never renders them raw; every envelope key and timestamp is still checked (Batch 7 integration). */
const STEP_OUTPUT = /\.steps\[\d+\]\.output$|\.result\.counts$|\.result\.stages\[\d+\]\.(evidence|provenance|media)$/;
// ^ production runs are stored as Central Brain executions (objective.kind production_run_b9c), so /runs lists them
//   too: their stage payloads are the same agent payloads PRODUCTION_OPAQUE exempts (Batch 9 integration finding).
/** Batch 9: production-run stage evidence/provenance/media and run invariants/ai are agent payloads too (untyped in
 * the contract and never rendered raw); the run envelope and its timestamps are still checked. */
const PRODUCTION_OPAQUE = /\.stages\[\d+\]\.(evidence|provenance|media)$|^\$\.(invariants|ai|waiting_for)$|\.counts$/;
/** FM-6 pass 2: media capability-run outputs, render manifests/pacing, probes and checks are typed agent/renderer
 * payloads (untyped `object` in the contract, never rendered raw); envelope keys and timestamps are still checked. */
const CREATIVE_OPAQUE = /\.(runs|capability_runs)\[\d+\]\.output$|^\$\.(manifest|pacing|rendered|probe|checks)$|\.provider_tasks\[\d+\]$/;
/** Mission 37: the node catalogue's config_schema is a JSON Schema document (keys such as "$defs", "maxLength") and a run's
 * detail is the production pipeline's payload; neither is a wire envelope. Everything else is still checked. */
const AUTOMATION_OPAQUE = /\.config_schema$|\.detail$/;
/** Mission 39 lane G, narrow and documented backend wire gaps (reported to central; remove once fixed):
 * - GET /youtube/readiness `credentials` is keyed by environment-variable NAMES (GOOGLE_CLIENT_ID …) with values
 *   "present"/"absent" (publishing/youtube/config.py), so its keys are not snake_case. Only that object is exempt; it
 *   is rendered as name → present/absent, never as a value.
 * - GET /approvals/{id}/signoffs formats signed_at/expires_at with Python isoformat (microseconds, not ms-Z;
 *   sandbox/access_router.py). Only those two timestamp fields are exempt; every other key is still checked. */
const YT_READINESS_OPAQUE = /^\$\.credentials$/;
const SIGNOFF_TS = /^\$\.(history|requirement\.signers)\[\d+\]\.(signed_at|expires_at)$/;
/** Publication `content` is the submitter's platform payload and `receipt` / event `detail` are adapter payloads
 * (e.g. YouTube `publish_at` as Google returns it); the console shows only named fields from them. The job envelope,
 * its states and timestamps are still checked. */
const PUBLICATION_OPAQUE = /^\$(\.items\[\d+\])?\.(content|receipt|detail)$/;
/** Mission 39 lane G, WhatsApp gateway (sandbox/whatsapp_router.py), narrow and documented wire gaps (reported):
 * - GET whatsapp/readiness `credentials` is keyed by the secret NAME (BN_WA_GATEWAY_SECRET) → present/absent;
 * - POST whatsapp/accounts/{id}/qr `expires_at` is the gateway's isoformat (microseconds, +00:00), passed through;
 * - ledger / event `detail` are adapter and gateway payloads (e.g. observed_at isoformat), never rendered raw. */
/** Mission 39 central: GET /youtube/quota `project_usage` is a map keyed by quota bucket, including Google API method
 * names such as "videos.insert" (publishing/youtube/quota.py); its keys are data, not wire field names, and its values
 * are integers rendered as bucket -> units. Only that map is exempt; every other key and timestamp is still checked. */
const YT_QUOTA_OPAQUE = /^\$\.project_usage$/;
const WA_READINESS_OPAQUE = /^\$\.credentials$/;
const WA_QR_OPAQUE = /^\$\.expires_at$/;
const WA_DETAIL_OPAQUE = /^\$\.items\[\d+\]\.detail$/;
/** Mission 40 closure: W03 audience context `audience.by_signal` is a map keyed by the caller-supplied signal id
 * (e.g. "sig-cricket-trend-001"), wherever a W03 result/report is returned (brain/executions, research runs,
 * readiness). Its keys are data, not wire field names; only that map is exempt. */
const SIGNAL_MAP_OPAQUE = /\.audience\.by_signal$/;
export function opaqueFor(path: string): ((p: string) => boolean) | undefined {
  const own = pathOpaque(path);
  return own ? (p) => SIGNAL_MAP_OPAQUE.test(p) || own(p) : (p) => SIGNAL_MAP_OPAQUE.test(p);
}
function pathOpaque(path: string): ((p: string) => boolean) | undefined {
  if (path === "whatsapp/readiness") return (p) => WA_READINESS_OPAQUE.test(p);
  if (/^whatsapp\/accounts\/[^/]+\/qr$/.test(path)) return (p) => WA_QR_OPAQUE.test(p);
  if (/^whatsapp\/accounts\/[^/]+\/(ledger|events)(\?|$)/.test(path)) return (p) => WA_DETAIL_OPAQUE.test(p);
  if (path.startsWith("publishing/jobs")) return (p) => PUBLICATION_OPAQUE.test(p);
  if (path === "youtube/readiness") return (p) => YT_READINESS_OPAQUE.test(p);
  if (path === "youtube/quota" || path.startsWith("youtube/quota?")) return (p) => YT_QUOTA_OPAQUE.test(p);
  if (/^approvals\/[^/]+\/signoffs$/.test(path)) return (p) => SIGNOFF_TS.test(p);
  if (path.startsWith("automations")) return (p) => AUTOMATION_OPAQUE.test(p);
  if (path.startsWith("production/")) return (p) => PRODUCTION_OPAQUE.test(p);
  if (path.startsWith("creative/")) return (p) => CREATIVE_OPAQUE.test(p);
  return path.startsWith("brain/executions") ? (p) => STEP_OUTPUT.test(p) : undefined;
}

/**
 * POST through the BFF proxy. Every state-changing call carries an Idempotency-Key
 * chosen by the caller (one key per user intent, so a double click cannot repeat it).
 */
export async function sandboxPost<T>(path: string, body: unknown, idempotencyKey: string, fetchImpl: typeof fetch = fetch): Promise<T> {
  return sandboxSend<T>("POST", path, body, idempotencyKey, fetchImpl);
}

/** PUT through the BFF proxy (idempotent by definition: the body is the full new value). */
export async function sandboxPut<T>(path: string, body: unknown, fetchImpl: typeof fetch = fetch): Promise<T> {
  return sandboxSend<T>("PUT", path, body, null, fetchImpl);
}

/** Mission 37: PATCH through the BFF proxy (partial update guarded by the body's expected_version). */
export async function sandboxPatch<T>(path: string, body: unknown, fetchImpl: typeof fetch = fetch): Promise<T> {
  return sandboxSend<T>("PATCH", path, body, null, fetchImpl);
}

async function sandboxSend<T>(method: "POST" | "PUT" | "PATCH", path: string, body: unknown, idempotencyKey: string | null, fetchImpl: typeof fetch): Promise<T> {
  let res: Response;
  const headers: Record<string, string> = { accept: "application/json", "content-type": "application/json" };
  if (idempotencyKey) headers["idempotency-key"] = idempotencyKey;
  try {
    res = await fetchImpl(`/api/sandbox/${path}`, {
      method,
      headers,
      body: JSON.stringify(body),
      cache: "no-store",
      credentials: "include",
    });
  } catch {
    throw new SandboxApiError("Cannot reach the frontend proxy for the local backend.", 0, "NETWORK_ERROR", null, true);
  }
  let json: unknown = null;
  try {
    json = await res.json();
  } catch {
    json = null;
  }
  if (!res.ok) {
    const e = readError(json, res.status);
    throw new SandboxApiError(e.message, res.status, e.errorCode, e.correlationId, e.retryable);
  }
  const v = validateWire(json, "$", opaqueFor(path));
  if (!v.ok) {
    throw new SandboxApiError(`Response violates the snake_case/UTC wire contract: ${v.errors[0]}`, res.status, "WIRE_CONTRACT", null, false);
  }
  return json as T;
}

/**
 * Offline Demo Mode: bundled synthetic sample data passes the same wire check as a backend response,
 * so a sample that drifts from the contract fails loudly instead of rendering.
 */
export function offlineSample<T>(data: T): Promise<T> {
  const v = validateWire(data);
  if (!v.ok) {
    return Promise.reject(new SandboxApiError(`Offline sample violates the snake_case/UTC wire contract: ${v.errors[0]}`, 0, "WIRE_CONTRACT", null, false));
  }
  return Promise.resolve(data);
}

const SAFE_ID = /^[A-Za-z0-9_.-]+$/;
function idSegment(id: string): string {
  if (!SAFE_ID.test(id)) throw new SandboxApiError("Invalid identifier.", 400, "VALIDATION_FAILED", null, false);
  return id;
}

export const sandboxApi = {
  systemHealth: () => sandboxGet<HealthResponse>("system/health"),
  context: () => sandboxGet<ContextResponse>("context"),
  brands: () => sandboxGet<BrandList>("brands?limit=100"),
  channels: () => sandboxGet<ChannelList>("channels?limit=100"),
  approvals: () => sandboxGet<ApprovalList>("approvals?limit=100"),
  spend: () => sandboxGet<SpendResponse>("spend"),
  workflows: () => sandboxGet<WorkflowExecutionList>("workflows/executions?limit=100"),
  agents: () => sandboxGet<AgentList>("agents?limit=100"),
  audit: () => sandboxGet<AuditResponse>("audit?limit=100"),
  receipts: () => sandboxGet<ReceiptList>("receipts?limit=100"),
  calendar: () => sandboxGet<CalendarList>("calendar?limit=100"),
  contentRequests: () => sandboxGet<ContentRequestList>("content-requests?limit=100"),
  contentRequest: (id: string) => sandboxGet<ContentRequestOut>(`content-requests/${idSegment(id)}`),
  createContentRequest: (body: ContentRequestCreate, idempotencyKey: string) =>
    sandboxPost<ContentRequestCreated>("content-requests", body, idempotencyKey),
  decideApproval: (approvalId: string, body: ApprovalDecisionRequest, idempotencyKey: string) =>
    sandboxPost<ApprovalDecisionResponse>(`approvals/${idSegment(approvalId)}/decision`, body, idempotencyKey),
  // Content calendar (W05 planning, drafting, W14 scheduling preparation; publishing stays blocked)
  calendarEntries: (brandId: string, start: string, end: string) =>
    sandboxGet<CalendarEntryList>(`calendar/entries?${new URLSearchParams({ brand_id: brandId, start, end })}`),
  calendarEntry: (entryId: string) => sandboxGet<CalendarEntryDetail>(`calendar/entries/${idSegment(entryId)}`),
  calendarSchedules: (brandId: string) =>
    sandboxGet<ScheduleIntentList>(`calendar/schedules?${new URLSearchParams({ brand_id: brandId })}`),
  calendarConfig: (brandId: string) => sandboxGet<ChannelConfigList>(`calendar/config?${new URLSearchParams({ brand_id: brandId })}`),
  updateCalendarConfig: (brandId: string, channelId: string, body: ChannelConfigUpdate) =>
    sandboxPut<ChannelConfigItem>(`calendar/config/${idSegment(channelId)}?${new URLSearchParams({ brand_id: brandId })}`, body),
  createCalendarEntry: (body: CalendarEntryCreate, idempotencyKey: string) =>
    sandboxPost<CalendarEntryOut>("calendar/entries", body, idempotencyKey),
  planCalendar: (body: CalendarPlanCreate, idempotencyKey: string) =>
    sandboxPost<CalendarExecutionSummary>("calendar/plan", body, idempotencyKey),
  generateEntry: (entryId: string, idempotencyKey: string) =>
    sandboxPost<CalendarActionResult>(`calendar/entries/${idSegment(entryId)}/generate`, {}, idempotencyKey),
  scheduleEntry: (entryId: string, idempotencyKey: string) =>
    sandboxPost<CalendarActionResult>(`calendar/entries/${idSegment(entryId)}/schedule`, {}, idempotencyKey),
  rescheduleEntry: (entryId: string, body: CalendarReschedule, idempotencyKey: string) =>
    sandboxPost<CalendarEntryOut>(`calendar/entries/${idSegment(entryId)}/reschedule`, body, idempotencyKey),
  cancelEntry: (entryId: string, body: CalendarCancel, idempotencyKey: string) =>
    sandboxPost<CalendarEntryOut>(`calendar/entries/${idSegment(entryId)}/cancel`, body, idempotencyKey),
  cancelSchedule: (intentId: string, body: CalendarCancel, idempotencyKey: string) =>
    sandboxPost<ScheduleIntentOut>(`calendar/schedules/${idSegment(intentId)}/cancel`, body, idempotencyKey),
  // W26 brand policy and rights changes (restricts only; a human confirms each version)
  policy: (brandId: string) => sandboxGet<PolicyState>(`policy?${new URLSearchParams({ brand_id: brandId })}`),
  policyImpacts: (brandId: string, policyId: string) =>
    sandboxGet<PolicyImpactList>(`policy/impacts?${new URLSearchParams({ brand_id: brandId, policy_id: policyId })}`),
  changePolicy: (body: PolicyChangeCreate, idempotencyKey: string) =>
    sandboxPost<PolicyChangeResult>("policy/changes", body, idempotencyKey),
  // W20 context handoffs (Context Passport + durable task record; a human accepts each handoff)
  contextHandoffs: (brandId: string) => sandboxGet<ContextHandoffList>(`context/handoffs?${new URLSearchParams({ brand_id: brandId })}`),
  contextHandoff: (taskId: string) => sandboxGet<ContextHandoffOut>(`context/handoffs/${idSegment(taskId)}`),
  createContextHandoff: (body: ContextHandoffCreate, idempotencyKey: string) =>
    sandboxPost<ContextHandoffResult>("context/handoffs", body, idempotencyKey),
  // W04 permitted manual data fallback (labelled manual observations; a human approves each snapshot)
  evidenceDefinitions: (platform: "whatsapp" | "youtube") =>
    sandboxGet<EvidenceDefinitionsOut>(`evidence/definitions?${new URLSearchParams({ platform })}`),
  evidenceSnapshots: (brandId: string) => sandboxGet<ManualEvidenceList>(`evidence/snapshots?${new URLSearchParams({ brand_id: brandId })}`),
  fileManualEvidence: (body: ManualEvidenceCreate, idempotencyKey: string) =>
    sandboxPost<ManualEvidenceResult>("evidence/manual", body, idempotencyKey),
  // W07 Creative Think Tank (a recommendation pending a named human; nothing is produced or published)
  thinkTankPool: () => sandboxGet<ThinkTankPoolOut>("think-tank/pool"),
  thinkTankSessions: (brandId: string) => sandboxGet<ThinkTankList>(`think-tank/sessions?${new URLSearchParams({ brand_id: brandId })}`),
  createThinkTankSession: (body: ThinkTankCreate, idempotencyKey: string) =>
    sandboxPost<ThinkTankResult>("think-tank/sessions", body, idempotencyKey),
  // W21 prompt optimization (a release pending a human; never promoted automatically)
  promptOptimizations: (brandId: string) =>
    sandboxGet<PromptOptimizationList>(`prompts/optimizations?${new URLSearchParams({ brand_id: brandId })}`),
  promptRegistry: (brandId: string, roleId: string, capabilityId: string) =>
    sandboxGet<PromptRegistryOut>(`prompts/registry?${new URLSearchParams({ brand_id: brandId, role_id: roleId, capability_id: capabilityId })}`),
  rollbackPromptRelease: (brandId: string, executionId: string, body: PromptRollbackCreate, idempotencyKey: string) =>
    sandboxPost<PromptRollbackResult>(`prompts/releases/${idSegment(executionId)}/rollback?${new URLSearchParams({ brand_id: brandId })}`, body, idempotencyKey),
  // W22 Agent Factory (proposals only: nothing becomes executable, the registry never changes)
  factoryRoles: () => sandboxGet<FactoryRolesOut>("factory/roles"),
  factoryProposals: (brandId: string) => sandboxGet<AgentFactoryList>(`factory/proposals?${new URLSearchParams({ brand_id: brandId })}`),
  // W23 security and credentials (vault references only; nothing is applied to a vault, provider or connector)
  securityControls: () => sandboxGet<SecurityControlsOut>("security/controls"),
  securityCredentials: (brandId: string) => sandboxGet<CredentialRegistryOut>(`security/credentials?${new URLSearchParams({ brand_id: brandId })}`),
  securityEvents: (brandId: string) => sandboxGet<CredentialEventList>(`security/events?${new URLSearchParams({ brand_id: brandId })}`),
  createCredentialEvent: (body: CredentialEventCreate, idempotencyKey: string) =>
    sandboxPost<CredentialEventResult>("security/credential-events", body, idempotencyKey),
  // W21 / W22 submissions (each run ends pending a named human other than the requester)
  createPromptOptimization: (body: PromptOptimizationCreate, idempotencyKey: string) =>
    sandboxPost<PromptOptimizationResult>("prompts/optimizations", body, idempotencyKey),
  createFactoryProposal: (body: AgentFactoryCreate, idempotencyKey: string) =>
    sandboxPost<AgentFactoryResult>("factory/proposals", body, idempotencyKey),
  // W01 universe and brand onboarding (proposals only: no memory write, policy version or activation)
  onboardingGates: () => sandboxGet<OnboardingGatesOut>("onboarding/gates"),
  onboardingRuns: (brandId: string) => sandboxGet<OnboardingList>(`onboarding/runs?${new URLSearchParams({ brand_id: brandId })}`),
  createOnboardingRun: (body: OnboardingCreate, idempotencyKey: string) =>
    sandboxPost<OnboardingResult>("onboarding/runs", body, idempotencyKey),
  // W06 standard content pipeline (ends pending a human; step 8 is prepare-only scheduling after a human GO)
  pipelineRuns: (brandId: string) => sandboxGet<PipelineRunList>(`pipeline/runs?${new URLSearchParams({ brand_id: brandId })}`),
  pipelineRun: (brandId: string, executionId: string) =>
    sandboxGet<PipelineRunOut>(`pipeline/runs/${idSegment(executionId)}?${new URLSearchParams({ brand_id: brandId })}`),
  createPipelineRun: (body: PipelineRunCreate, idempotencyKey: string) =>
    sandboxPost<PipelineRunResult>("pipeline/runs", body, idempotencyKey),
  preparePipelineSchedule: (brandId: string, executionId: string, idempotencyKey: string) =>
    sandboxPost<PipelineScheduleResult>(`pipeline/runs/${idSegment(executionId)}/schedule?${new URLSearchParams({ brand_id: brandId })}`, {}, idempotencyKey),
  // W11 native articles (specifications only; website publishing disabled)
  articleRules: () => sandboxGet<ArticleRulesOut>("articles/rules"),
  articles: (brandId: string) => sandboxGet<ArticleList>(`articles?${new URLSearchParams({ brand_id: brandId })}`),
  createArticle: (body: ArticleCreate, idempotencyKey: string) => sandboxPost<ArticleResult>("articles", body, idempotencyKey),
  // W24 failure recovery (proposals; a resume only after a human GO of a plan that allows it)
  recoveryControls: () => sandboxGet<RecoveryControlsOut>("recovery/controls"),
  recoveryEvents: (brandId: string) => sandboxGet<RecoveryEventList>(`recovery/events?${new URLSearchParams({ brand_id: brandId })}`),
  createRecoveryEvent: (body: RecoveryEventCreate, idempotencyKey: string) =>
    sandboxPost<RecoveryEventResult>("recovery/events", body, idempotencyKey),
  resumeRecovery: (brandId: string, executionId: string, idempotencyKey: string) =>
    sandboxPost<RecoveryResumeResult>(`recovery/events/${idSegment(executionId)}/resume?${new URLSearchParams({ brand_id: brandId })}`, {}, idempotencyKey),
  // Mission 40: Client Intelligence Hub
  intelligenceDashboard: (brandId: string) =>
    sandboxGet<Record<string, unknown>>(`intelligence/dashboard?${new URLSearchParams({ brand_id: brandId })}`),
  intelligenceCompetitors: (brandId: string) =>
    sandboxGet<Record<string, unknown>[]>(`intelligence/competitors?${new URLSearchParams({ brand_id: brandId })}`),
  createCompetitor: (brandId: string, body: Record<string, unknown>, idempotencyKey: string) =>
    sandboxPost<Record<string, unknown>>(`intelligence/competitors?${new URLSearchParams({ brand_id: brandId })}`, body, idempotencyKey),
  intelligenceSources: (brandId: string) =>
    sandboxGet<Record<string, unknown>[]>(`intelligence/sources?${new URLSearchParams({ brand_id: brandId })}`),
  createSource: (brandId: string, body: Record<string, unknown>, idempotencyKey: string) =>
    sandboxPost<Record<string, unknown>>(`intelligence/sources?${new URLSearchParams({ brand_id: brandId })}`, body, idempotencyKey),
  intelligenceItems: (brandId: string) =>
    sandboxGet<Record<string, unknown>[]>(`intelligence/items?${new URLSearchParams({ brand_id: brandId })}`),
  createItem: (brandId: string, body: Record<string, unknown>, idempotencyKey: string) =>
    sandboxPost<Record<string, unknown>>(`intelligence/items?${new URLSearchParams({ brand_id: brandId })}`, body, idempotencyKey),
  intelligenceBriefs: (brandId: string) =>
    sandboxGet<Record<string, unknown>[]>(`intelligence/briefs?${new URLSearchParams({ brand_id: brandId })}`),
  generateBrief: (brandId: string, body: Record<string, unknown>, idempotencyKey: string) =>
    sandboxPost<Record<string, unknown>>(`intelligence/briefs/generate?${new URLSearchParams({ brand_id: brandId })}`, body, idempotencyKey),
  intelligenceTrends: (brandId: string) =>
    sandboxGet<Record<string, unknown>[]>(`intelligence/trends?${new URLSearchParams({ brand_id: brandId })}`),
};
