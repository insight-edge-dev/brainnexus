/**
 * Typed client for the /sandbox/v1 contract, generated from the backend OpenAPI
 * (src/contracts/generated.ts). Browser calls go to the same-origin BFF proxy
 * (/api/sandbox/...); the backend bearer token never enters the browser.
 * No mock fallback: any failure throws SandboxApiError and the UI shows an error + Retry.
 */
import type {
  ActiveTimesList,
  AgentFactoryCreate,
  AgentFactoryList,
  AgentFactoryResult,
  AgentList,
  AnalysisRequest,
  AnalysisRunResult,
  ApprovalDecisionRequest,
  ApprovalDecisionResponse,
  ApprovalList,
  ArticleCreate,
  ArticleList,
  ArticleResult,
  ArticleRulesOut,
  AuditResponse,
  BrandList,
  BriefOut,
  BriefRequest,
  BriefReviewRequest,
  CalendarActionResult,
  CalendarCancel,
  CalendarEntryCreate,
  CalendarEntryDetail,
  CalendarEntryList,
  CalendarEntryOut,
  CalendarSlotCheck,
  CalendarExecutionSummary,
  CalendarList,
  CalendarPlanCreate,
  CalendarReschedule,
  ChannelConfigItem,
  ChannelConfigList,
  ChannelConfigUpdate,
  ChannelList,
  CollectRequest,
  CollectionRun,
  CompetitorAnalysis,
  CompetitorCreate,
  CompetitorOut,
  ContentRequestCreate,
  ContentRequestCreated,
  ContentRequestList,
  ContentRequestOut,
  ContextHandoffCreate,
  ContextHandoffList,
  ContextHandoffOut,
  ContextHandoffResult,
  ContextResponse,
  CreativeReferenceReport,
  CredentialEventCreate,
  CredentialEventList,
  CredentialEventResult,
  CredentialRegistryOut,
  EvidenceDefinitionsOut,
  FactoryRolesOut,
  FreshnessReport,
  HealthResponse,
  IntelligenceDashboard,
  ManualEvidenceCreate,
  ManualEvidenceList,
  ManualEvidenceResult,
  OnboardingCreate,
  OnboardingGatesOut,
  OnboardingList,
  OnboardingResult,
  OpportunityReport,
  PipelineRunCreate,
  PipelineRunList,
  PipelineRunOut,
  PipelineRunResult,
  PipelineScheduleResult,
  PolicyChangeCreate,
  PolicyChangeResult,
  PolicyImpactList,
  PolicyState,
  PromoteResult,
  PromptOptimizationCreate,
  PromptOptimizationList,
  PromptOptimizationResult,
  PromptRegistryOut,
  PromptRollbackCreate,
  PromptRollbackResult,
  PromptTargetList,
  ReceiptList,
  ReconcileReport,
  RecoveryControlsOut,
  RecoveryEventCreate,
  RecoveryEventList,
  RecoveryEventResult,
  RecoveryResumeResult,
  ResearchItemCreate,
  ResearchItemDetail,
  ResearchItemOut,
  RetentionResult,
  ScheduleIntentList,
  ScheduleIntentOut,
  ScheduleStatus,
  SecurityControlsOut,
  SourceBulkCreate,
  SourceBulkResult,
  SourceCreate,
  SourceOut,
  SourceRevokeResult,
  SourceUpdate,
  SpendResponse,
  ThinkTankCreate,
  ThinkTankList,
  ThinkTankPoolOut,
  ThinkTankResult,
  TrendReport,
  TrendSignalOut,
  WorkflowExecutionList,
} from "../contracts/generated";
import { validateWire } from "../contracts/validate";
import { clientPath } from "./client-read";
import { openBrandHeader } from "./open-brand";

export class SandboxApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly errorCode: string,
    readonly correlationId: string | null,
    readonly retryable: boolean,
    /** The whole answer of the server, for a refusal that offers a choice. */
    readonly answer: unknown = null,
  ) {
    super(message);
    this.name = "SandboxApiError";
  }
}

function readError(json: unknown, status: number): { message: string; errorCode: string; correlationId: string | null; retryable: boolean } {
  if (json && typeof json === "object") {
    const o = json as Record<string, unknown>;
    return {
      message: typeof o.message === "string" && o.message ? o.message : `The server gave no reason (code ${status}).`,
      errorCode: typeof o.error_code === "string" ? o.error_code : `HTTP_${status}`,
      correlationId: typeof o.correlation_id === "string" ? o.correlation_id : null,
      retryable: o.retryable === true,
    };
  }
  return { message: `The server gave no reason (code ${status}).`, errorCode: `HTTP_${status}`, correlationId: null, retryable: status >= 500 };
}

export async function sandboxGet<T>(path: string, fetchImpl: typeof fetch = fetch): Promise<T> {
  let res: Response;
  try {
    res = await fetchImpl(`/api/sandbox/${clientPath(path)}`, {
      method: "GET",
      headers: { accept: "application/json", ...openBrandHeader() },
      cache: "no-store",
    });
  } catch {
    throw new SandboxApiError("The server cannot be reached.", 0, "NETWORK_ERROR", null, true);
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
const STEP_OUTPUT = /\.steps\[\d+\]\.output$|\.result\.(counts|invariants|ai|waiting_for|state)$|\.result\.stages\[\d+\]\.(evidence|provenance|media)$/;
// ^ production runs are stored as Central Brain executions (objective.kind production_run_b9c), so /runs lists them
//   too: their stage payloads, invariants, AI summary and what they wait for are the same agent payloads PRODUCTION_OPAQUE
//   exempts (Batch 9 integration finding), and `state` is what a run keeps to be resumed (Mission 45: one real piece made
//   the whole list unreadable).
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
/** Mission 44: a voice's `characteristics` is a map keyed by the provider's own label names ("use case", "age"); its keys are
 * data. Only that map is exempt. */
const STUDIO_OPAQUE = /\.voice\.characteristics$/;
/** Mission 45: the passport counts the checked statements per verdict ("SUPPORTED": 2); those keys are data. Only that map is exempt. */
const PASSPORT_OPAQUE = /^\$\.components\[\d+\]\.detail\.verdicts$/;
/** Mission 47: the agreement with a website is told as two JSON Schema documents (keys such as "$defs", "maxLength"). Only they are exempt. */
const WEBSITE_OPAQUE = /^\$\.(page_schema|receipt_schema)$/;
/** Mission 47: the rules of the channels name each category by its identifier; those keys are data. Only that map is exempt. */
const POLICY_OPAQUE = /\.category_names$/;
export function opaqueFor(path: string): ((p: string) => boolean) | undefined {
  const own = pathOpaque(path);
  return own ? (p) => SIGNAL_MAP_OPAQUE.test(p) || own(p) : (p) => SIGNAL_MAP_OPAQUE.test(p);
}
function pathOpaque(path: string): ((p: string) => boolean) | undefined {
  if (/^publishing\/website-contract(\?|$)/.test(path)) return (p) => WEBSITE_OPAQUE.test(p);
  if (path.startsWith("studio/people")) return (p) => STUDIO_OPAQUE.test(p);
  if (/^content\/items\/[^/]+\/passport(\?|$)/.test(path)) return (p) => PASSPORT_OPAQUE.test(p);
  if (path === "whatsapp/readiness") return (p) => WA_READINESS_OPAQUE.test(p);
  if (/^whatsapp\/accounts\/[^/]+\/qr$/.test(path)) return (p) => WA_QR_OPAQUE.test(p);
  if (/^whatsapp\/accounts\/[^/]+\/(ledger|events)(\?|$)/.test(path)) return (p) => WA_DETAIL_OPAQUE.test(p);
  if (/^publishing\/policies([/?]|$)/.test(path)) return (p) => POLICY_OPAQUE.test(p);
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
  const headers: Record<string, string> = { accept: "application/json", "content-type": "application/json", ...openBrandHeader() };
  if (idempotencyKey) headers["idempotency-key"] = idempotencyKey;
  try {
    res = await fetchImpl(`/api/sandbox/${clientPath(path)}`, {
      method,
      headers,
      body: JSON.stringify(body),
      cache: "no-store",
      credentials: "include",
    });
  } catch {
    throw new SandboxApiError("The server cannot be reached.", 0, "NETWORK_ERROR", null, true);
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
function q(params: Record<string, string>): string {
  return new URLSearchParams(params).toString();
}

function stripEmpty(o: Record<string, string | undefined>): Record<string, string> {
  return Object.fromEntries(Object.entries(o).filter((e): e is [string, string] => !!e[1]));
}

function idSegment(id: string): string {
  if (!SAFE_ID.test(id)) throw new SandboxApiError("Invalid identifier.", 400, "VALIDATION_FAILED", null, false);
  return id;
}

const promptScope = (brandId: string, tenant?: string | null) => new URLSearchParams({ brand_id: brandId, ...(tenant ? { tenant_id: tenant } : {}) });

export const sandboxApi = {
  systemHealth: () => sandboxGet<HealthResponse>("system/health"),
  context: () => sandboxGet<ContextResponse>("context"),
  brands: () => sandboxGet<BrandList>("brands?limit=100"),
  channels: () => sandboxGet<ChannelList>("channels?limit=100"),
  approvals: () => sandboxGet<ApprovalList>("approvals?limit=100"),
  /** One page of the queue, newest first; working steps of the Central Brain only when asked for. */
  /** `tenant`: a platform administrator reads the queue of this client; the server answers nobody else and takes no decision there. */
  approvalQueue: (q: { decision: string | null; workingSteps: boolean; cursor: string | null; tenant?: string }) =>
    sandboxGet<ApprovalList>(
      `approvals?${new URLSearchParams(stripEmpty({ limit: "25", order: "newest", decision: q.decision ?? undefined, hide_working_steps: q.workingSteps ? undefined : "true", cursor: q.cursor ?? undefined, tenant_id: q.tenant }))}`,
    ),
  spend: () => sandboxGet<SpendResponse>("spend"),
  workflows: () => sandboxGet<WorkflowExecutionList>("workflows/executions?limit=100"),
  agents: () => sandboxGet<AgentList>("agents?limit=100"),
  audit: () => sandboxGet<AuditResponse>("audit?limit=100&newest_first=true"),
  receipts: () => sandboxGet<ReceiptList>("receipts?limit=100"),
  calendar: () => sandboxGet<CalendarList>("calendar?limit=100"),
  contentRequests: () => sandboxGet<ContentRequestList>("content-requests?limit=100"),
  newestContentRequests: () => sandboxGet<ContentRequestList>("content-requests?limit=10"),
  contentRequest: (id: string) => sandboxGet<ContentRequestOut>(`content-requests/${idSegment(id)}`),
  createContentRequest: (body: ContentRequestCreate, idempotencyKey: string) =>
    sandboxPost<ContentRequestCreated>("content-requests", body, idempotencyKey),
  decideApproval: (approvalId: string, body: ApprovalDecisionRequest, idempotencyKey: string) =>
    sandboxPost<ApprovalDecisionResponse>(`approvals/${idSegment(approvalId)}/decision`, body, idempotencyKey),
  // Content calendar (W05 planning, drafting, W14 scheduling preparation; publishing stays blocked)
  calendarEntries: (brandId: string, start: string, end: string) =>
    sandboxGet<CalendarEntryList>(`calendar/entries?${new URLSearchParams({ brand_id: brandId, start, end })}`),
  calendarEntry: (entryId: string) => sandboxGet<CalendarEntryDetail>(`calendar/entries/${idSegment(entryId)}`),
  /** What a time means before it is saved: the instant, what is too close, whether it has passed. */
  calendarSlot: (q: { brand_id: string; channel_id: string; planned_date: string; slot_local: string; timezone?: string; entry_id?: string }) =>
    sandboxGet<CalendarSlotCheck>(`calendar/slot?${new URLSearchParams(stripEmpty(q))}`),
  calendarSchedules: (brandId: string) =>
    sandboxGet<ScheduleIntentList>(`calendar/schedules?${new URLSearchParams({ brand_id: brandId })}`),
  calendarConfig: (brandId: string) => sandboxGet<ChannelConfigList>(`calendar/config?${new URLSearchParams({ brand_id: brandId })}`),
  /** When readers come, per channel, and the times a plan proposed now would use. */
  calendarActiveTimes: (brandId: string) => sandboxGet<ActiveTimesList>(`calendar/active-times?${new URLSearchParams({ brand_id: brandId })}`),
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
  // `tenant`: only an administrator of the platform names the client (Mission 45)
  promptOptimizations: (brandId: string, tenant?: string | null) => sandboxGet<PromptOptimizationList>(`prompts/optimizations?${promptScope(brandId, tenant)}`),
  promptTargets: (brandId: string, tenant?: string | null) => sandboxGet<PromptTargetList>(`prompts/targets?${promptScope(brandId, tenant)}`),
  promptRegistry: (brandId: string, roleId: string, capabilityId: string, tenant?: string | null) =>
    sandboxGet<PromptRegistryOut>(`prompts/registry?${promptScope(brandId, tenant)}&${new URLSearchParams({ role_id: roleId, capability_id: capabilityId })}`),
  rollbackPromptRelease: (brandId: string, executionId: string, body: PromptRollbackCreate, idempotencyKey: string, tenant?: string | null) =>
    sandboxPost<PromptRollbackResult>(`prompts/releases/${idSegment(executionId)}/rollback?${promptScope(brandId, tenant)}`, body, idempotencyKey),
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
  // Mission 40 (+ recovery PA): Client Intelligence Hub. SYNTHETIC fixture collection only; real collectors disabled.
  intelligenceDashboard: (brandId: string) => sandboxGet<IntelligenceDashboard>(`intelligence/dashboard?${q({ brand_id: brandId })}`),
  intelligenceCompetitors: (brandId: string) => sandboxGet<CompetitorOut[]>(`intelligence/competitors?${q({ brand_id: brandId })}`),
  createCompetitor: (brandId: string, body: CompetitorCreate, idempotencyKey: string) =>
    sandboxPost<CompetitorOut>(`intelligence/competitors?${q({ brand_id: brandId })}`, body, idempotencyKey),
  competitorAnalysis: (brandId: string, competitorId: string, windowDays = 28) =>
    sandboxGet<CompetitorAnalysis>(`intelligence/competitors/${idSegment(competitorId)}/analysis?${q({ brand_id: brandId, window_days: String(windowDays) })}`),
  intelligenceSources: (brandId: string) => sandboxGet<SourceOut[]>(`intelligence/sources?${q({ brand_id: brandId, limit: "200" })}`),
  createSource: (brandId: string, body: SourceCreate, idempotencyKey: string) =>
    sandboxPost<SourceOut>(`intelligence/sources?${q({ brand_id: brandId })}`, body, idempotencyKey),
  bulkCreateSources: (brandId: string, body: SourceBulkCreate, idempotencyKey: string) =>
    sandboxPost<SourceBulkResult>(`intelligence/sources/bulk?${q({ brand_id: brandId })}`, body, idempotencyKey),
  updateSource: (brandId: string, sourceId: string, body: SourceUpdate) =>
    sandboxPatch<SourceOut>(`intelligence/sources/${idSegment(sourceId)}?${q({ brand_id: brandId })}`, body),
  revokeSource: (brandId: string, sourceId: string, reason: string, idempotencyKey: string) =>
    sandboxPost<SourceRevokeResult>(`intelligence/sources/${idSegment(sourceId)}/revoke?${q({ brand_id: brandId, reason })}`, {}, idempotencyKey),
  approveFeed: (brandId: string, sourceId: string, url: string, idempotencyKey: string) =>
    sandboxPost<SourceOut>(`intelligence/sources/${idSegment(sourceId)}/feed-approval?${q({ brand_id: brandId })}`, { url }, idempotencyKey),
  collectSource: (brandId: string, sourceId: string, body: CollectRequest, idempotencyKey: string) =>
    sandboxPost<CollectionRun>(`intelligence/sources/${idSegment(sourceId)}/collect?${q({ brand_id: brandId })}`, body, idempotencyKey),
  sourceSchedule: (brandId: string, sourceId: string) =>
    sandboxGet<ScheduleStatus>(`intelligence/sources/${idSegment(sourceId)}/schedule?${q({ brand_id: brandId })}`),
  reconcileSchedules: (brandId: string, idempotencyKey: string) =>
    sandboxPost<ReconcileReport>(`intelligence/schedules/reconcile?${q({ brand_id: brandId })}`, {}, idempotencyKey),
  intelligenceCollections: (brandId: string, sourceId?: string) =>
    sandboxGet<CollectionRun[]>(`intelligence/collections?${q({ brand_id: brandId, limit: "50", ...(sourceId ? { source_id: sourceId } : {}) })}`),
  intelligenceItems: (brandId: string, filters: { item_type?: string; source_id?: string; competitor_id?: string; processing_status?: string } = {}) =>
    sandboxGet<ResearchItemOut[]>(`intelligence/items?${q({ brand_id: brandId, limit: "100", ...stripEmpty(filters) })}`),
  intelligenceItem: (brandId: string, itemId: string) =>
    sandboxGet<ResearchItemDetail>(`intelligence/items/${idSegment(itemId)}?${q({ brand_id: brandId })}`),
  promoteItem: (brandId: string, itemId: string, idempotencyKey: string) =>
    sandboxPost<PromoteResult>(`intelligence/items/${idSegment(itemId)}/promote?${q({ brand_id: brandId })}`, {}, idempotencyKey),
  createItem: (brandId: string, body: ResearchItemCreate, idempotencyKey: string) =>
    sandboxPost<ResearchItemOut>(`intelligence/items?${q({ brand_id: brandId })}`, body, idempotencyKey),
  intelligenceBriefs: (brandId: string) => sandboxGet<BriefOut[]>(`intelligence/briefs?${q({ brand_id: brandId })}`),
  generateBrief: (brandId: string, body: BriefRequest, idempotencyKey: string) =>
    sandboxPost<BriefOut>(`intelligence/briefs/generate?${q({ brand_id: brandId })}`, body, idempotencyKey),
  reviewBrief: (brandId: string, briefId: string, body: BriefReviewRequest, idempotencyKey: string) =>
    sandboxPost<BriefOut>(`intelligence/briefs/${idSegment(briefId)}/review?${q({ brand_id: brandId })}`, body, idempotencyKey),
  intelligenceTrends: (brandId: string) => sandboxGet<TrendSignalOut[]>(`intelligence/trends?${q({ brand_id: brandId })}`),
  trendReport: (brandId: string, windowDays = 7) =>
    sandboxGet<TrendReport>(`intelligence/analysis/trends?${q({ brand_id: brandId, window_days: String(windowDays) })}`),
  runAnalysis: (brandId: string, body: AnalysisRequest, idempotencyKey: string) =>
    sandboxPost<AnalysisRunResult>(`intelligence/analysis/run?${q({ brand_id: brandId })}`, body, idempotencyKey),
  opportunities: (brandId: string, windowDays = 14) =>
    sandboxGet<OpportunityReport>(`intelligence/opportunities?${q({ brand_id: brandId, window_days: String(windowDays) })}`),
  creativeReferences: (brandId: string, windowDays = 28) =>
    sandboxGet<CreativeReferenceReport>(`intelligence/creative-references?${q({ brand_id: brandId, window_days: String(windowDays) })}`),
  intelligenceFreshness: (brandId: string) => sandboxGet<FreshnessReport>(`intelligence/freshness?${q({ brand_id: brandId })}`),
  applyRetention: (brandId: string, idempotencyKey: string) =>
    sandboxPost<RetentionResult>(`intelligence/retention/apply?${q({ brand_id: brandId })}`, {}, idempotencyKey),
};
