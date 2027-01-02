/**
 * Mission 37 (PROPOSED beyond RC4; sandbox, pre-T00): typed client for the multi-client SaaS surface through the
 * same-origin BFF (/api/sandbox/* -> /sandbox/v1/*). Every type is the generated contract type. The backend decides
 * every authorization, scope, limit, version conflict and approval; nothing here grants or assumes access.
 *
 * - /platform/*   platform administration (overview, clients, lifecycle, limits, plans; prices stay PENDING_OWNER)
 * - /clients/*    client profile, brands, lifecycle history
 * - /accounts/*   social account registry (credential = vault:// reference only; never a raw token)
 * - /knowledge/*  per-brand knowledge base (independent human review)
 * - /automations/* Automation Studio (templates, catalogue, validation, versions, approval, schedules, runs)
 */
import { creditsText } from "./credits";
import { humanize } from "./format";
import type {
  AccountCreate,
  AccountList,
  AccountOut,
  AccountTransition,
  AccountUpdate,
  AutomationCreate,
  AutomationList,
  AutomationOut,
  BrandIn,
  BrandOut,
  BrandUpdate,
  ClientCreate,
  ClientLimits,
  ClientList,
  ClientOut,
  ClientTransition,
  ClientUpdate,
  DocumentIn,
  DraftTestIn,
  DraftTestOut,
  IngestOut,
  ItemIn,
  ItemOut,
  KnowledgeOut,
  LifecycleList,
  PlanIn,
  PlanChangeIn,
  PlanChangePreview,
  PlanList,
  PlanOut,
  PlatformOverview,
  PropertyOut,
  ReviewIn,
  ReviewOut,
  RunList,
  RunOut,
  ScheduleIn,
  ScheduleProposalOut,
  ScheduleOut,
  SignInResult,
  RunTakenOver,
  TakeoverOut,
  TickOut,
  UsageOut,
  ValidationOut,
} from "../contracts/generated";
import { SandboxApiError, sandboxGet, sandboxPatch, sandboxPost, sandboxPut } from "./sandbox-client";

/** Run statuses that are still moving (the run detail page polls while one of these is reported). */
export const ACTIVE_RUN_STATUSES = ["queued", "running", "starting", "in_progress"] as const;
export const CANCELLABLE_RUN_STATUSES = ["queued", "running", "awaiting_approval", "held"] as const;
export const RETRYABLE_RUN_STATUSES = ["failed", "held"] as const;
/** Client team roles a client administrator may grant (display only; the backend refuses others: ROLE_NOT_ALLOWED). */
export const TEAM_ROLES = ["tenant_admin", "brand_editor", "publisher", "sandbox_reviewer", "sandbox_approver", "financial_reviewer", "billing_approver", "release_reviewer", "release_human", "client_viewer"] as const;
/** Only the platform administrator offers these (core/team.BY_PLATFORM): who decides about money of the platform, and the two people of a release. */
export const BY_PLATFORM: readonly string[] = ["billing_approver", "release_reviewer", "release_human"];
export const mayGive = (role: string, mine: readonly string[] | null | undefined): boolean => !BY_PLATFORM.includes(role) || !!mine?.includes("platform_admin");
/** The review and the GO belong to two people, and neither of them administers the client (core/team.check_roles). */
export const releaseRoleError = (roles: readonly string[]): string | null =>
  roles.includes("release_reviewer") && roles.includes("release_human")
    ? "The review and the GO of a publication belong to two different people: choose one of the two roles"
    : roles.includes("tenant_admin") && (roles.includes("release_reviewer") || roles.includes("release_human"))
      ? "An administrator cannot review or release publications: choose another person"
      : null;
export const moneyRoleError = (roles: readonly string[], brand: string): string | null =>
  roles.includes("billing_approver") && (roles.length > 1 || brand) ? "A billing approver has no other role and is there for the whole client: choose this role alone, and All brands" : null;
/** BCP-47-ish language tag accepted by the automation settings (mirror of the backend pattern). */
export const LANGUAGE_TAG = /^[a-z]{2,3}(-[A-Za-z0-9]{2,8})?$/;
export const APPROVAL_STAGES = ["content", "compliance", "final"] as const;
/** The mandatory approval stage: always required, cannot be removed. */
export const MANDATORY_APPROVAL_STAGE = "content";

export type {
  AccountOut,
  AutomationOut,
  BrandOut,
  ClientOut,
  ClientSummary,
  LifecycleEventOut,
  PlanOut,
  PlatformOverview,
  RunOut,
  ScheduleOut,
  ValidationOut,
} from "../contracts/generated";

const SAFE_ID = /^[A-Za-z0-9_.:-]{1,128}$/;
/** A path segment from an id the backend issued; anything else names no record, and no request is made for it. */
export function seg(id: string): string {
  if (!SAFE_ID.test(id)) throw new SandboxApiError("no record has this identifier", 404, "NOT_FOUND", null, false);
  return encodeURIComponent(id);
}

export function qs(params: Record<string, string | number | boolean | null | undefined>): string {
  const u = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== null && v !== undefined && v !== "") u.set(k, String(v));
  const s = u.toString();
  return s ? `?${s}` : "";
}

export function intentKey(prefix: string): string {
  const r = typeof crypto !== "undefined" && "randomUUID" in crypto ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(36).slice(2)}`;
  return `${prefix}-${r}`;
}

// ---- Automation Studio wire shapes (the contract types these as open objects) -----------------------------------
export interface NodeCatalogEntry {
  type: string;
  category: string;
  label: string;
  operation: string | null;
  accepts: string[];
  calls_provider: boolean;
  mandatory: boolean;
  config_schema: JsonSchema;
  /** Mission 43: what the node really does, the component that does it, when, and how many are allowed. */
  executes?: string;
  execution?: string;
  when?: string;
  max_count?: number | null;
  feeds?: string[];
}
export interface Catalog {
  schema_version: string;
  nodes: NodeCatalogEntry[];
  mandatory_controls: string[];
  providers: string[];
}
export interface JsonSchema {
  type?: string;
  title?: string;
  description?: string;
  properties?: Record<string, JsonSchema>;
  required?: string[];
  enum?: unknown[];
  const?: unknown;
  default?: unknown;
  minimum?: number;
  maximum?: number;
  minLength?: number;
  maxLength?: number;
  maxItems?: number;
  items?: JsonSchema;
  anyOf?: JsonSchema[];
  additionalProperties?: boolean | JsonSchema;
  $defs?: Record<string, JsonSchema>;
}
export interface DefNode {
  id: string;
  type: string;
  config: Record<string, unknown>;
  position?: { x: number; y: number } | null;
  /** Mission 43: frame on the canvas; drawing only. */
  group?: string | null;
}
export interface DefEdge {
  from: string;
  to: string;
}
/** Mission 38 lane A (assumed shape, reconciled centrally): what each step prefers; compiled to mock while paid execution is OFF. */
export interface ProviderPreferences {
  script?: "mock" | "openai";
  presenter?: "mock" | "heygen";
}
/** Mission 38 lane A (assumed shape): approval stages beyond the mandatory one and the approver count (never below 1). */
export interface ApprovalRequirements {
  stages?: string[];
  min_approvers?: number;
}
export interface DefSettings {
  content_format: string;
  content_categories?: string[];
  language?: string;
  audience?: string | null;
  creative_profile?: string | null;
  topic_hint?: string | null;
  budget_microcredits: number;
  account_ids?: string[];
  // Mission 38 lane A additions (assumed names; the backend validates with extra=forbid and is authoritative).
  content_instructions?: string | null;
  creative_profile_id?: string | null;
  provider_preferences?: ProviderPreferences | null;
  monthly_budget_microcredits?: number | null;
  approval_requirements?: ApprovalRequirements | null;
  // Mission 39 lane G: backend fields the Studio did not send yet (workflows/automation/definition.py).
  /** Each recurring run takes the next topic (the calendar allows one active entry per topic per channel). */
  topic_rotation?: string[];
  budget_limits?: { max_runs_per_day?: number | null } | null;
  /** Mission 43: "knowledge" takes the topic from the brand's approved stored knowledge. */
  topic_source?: "requested" | "knowledge" | "queue";
  on_no_topic?: "hold" | "use_requested";
  /** Mission 44: "learning" lets the brand's approved format shares choose among the formats of this automation. */
  format_source?: "fixed" | "learning";
}
/** Mission 43: GET /automations/{id}/compare (workflows/automation/definition.py diff). */
export interface FieldChange {
  field: string;
  kind: "added" | "removed" | "changed";
  from?: unknown;
  to?: unknown;
}
export interface VersionCompare {
  from_version: number;
  to_version: number;
  identical: boolean;
  nodes: { added: { id: string; type: string }[]; removed: { id: string; type: string }[]; changed: { id: string; type: string; changes: FieldChange[] }[] };
  edges: { added: DefEdge[]; removed: DefEdge[] };
  settings: FieldChange[];
  layout_changed: string[];
}
export interface Definition {
  schema_version: string;
  nodes: DefNode[];
  edges: DefEdge[];
  settings: DefSettings;
}
export interface Template {
  template_id: string;
  label: string;
  content_format: string;
  pipeline: string;
  definition: Definition;
  estimate: Estimate | null;
}
export interface Estimate {
  basis?: string;
  lines?: { node: string; type: string; provider: string; ceiling_microcredits: number }[];
  ceiling_microcredits?: number;
  mock_cost_microcredits?: number | null;
  real_execution_authorized?: boolean;
}
export interface Issue {
  code?: string;
  message?: string;
  node?: string | null;
}
/** Mission 40 PB: the version's approval progress under the brand / client policy (absent = not reported). */
export interface VersionRow {
  version: number;
  state: string;
  definition_sha256?: string;
  validation?: { valid?: boolean; issues?: Issue[] } | null;
  estimated_cost_microcredits?: number | null;
  created_by?: string;
  created_at?: string;
  approved_by?: string | null;
  approved_at?: string | null;
  /** Mission 46: may this signed-in person approve it, and why not (the server asks what its decision asks). */
  may_decide?: boolean;
  why_not?: PropertyOut["why_not"];
}
export type AutomationDetail = AutomationOut & {
  versions?: VersionRow[];
  latest_definition?: Definition;
  schedules?: ScheduleRow[];
  mandatory_controls?: string[];
  /** Mission 45: how many subjects it can still make, from its list or the client's own notes (null: it is given one each time). Mission 48: `queue`, the
   * approved subjects of the brand; `suggested` wait for a decision. */
  subjects?: { source: "list" | "notes" | "queue"; left: number; held_back: number; suggested?: number } | null;
  created_by?: string;
  updated_at?: string;
  /** Mission 40 PB: the brand's, else the client's, approval_policy that the content approvals of the runs meet. */
  approval_policy?: { policy: string; source: "brand" | "client" | "default" | string; required_signers: number } | null;
  /** Mission 46: why somebody limited to one property may not change it (null: the property is no reason). */
  not_yours?: string | null;
  /** Whether a version names accounts. Without one, a schedule or a run for an account of the own property is still theirs. */
  names_accounts?: boolean;
};
export type AutomationRow = AutomationOut & { runs?: number; last_run_at?: string | null; updated_at?: string; created_at?: string; not_yours?: string | null };
/** Mission 40 PB: start delay vs the nominal slot and run duration, in seconds (null = not reported, never 0). */
export interface RunTiming {
  scheduled_for?: string | null;
  started_at?: string | null;
  finished_at?: string | null;
  start_delay_s?: number | null;
  duration_s?: number | null;
}
export type RunRow = Omit<RunOut, "timing"> & {
  brand_id?: string;
  schedule_id?: string | null;
  account_id?: string | null;
  attempt?: number;
  scheduled_for?: string | null;
  created_at?: string;
  started_at?: string | null;
  finished_at?: string | null;
  created_by?: string;
  detail?: Record<string, unknown>;
  timing?: RunTiming | null;
  not_yours?: string | null;
};
export type AccountRow = AccountOut & {
  publishing_method?: string;
  property_id?: string | null;
  owner_actor_id?: string | null;
  credential_ref?: string | null;
  language?: string | null;
  timezone?: string | null;
  target_audience?: string | null;
  posting_frequency?: { per_day?: number };
  content_categories?: string[];
  approved_formats?: string[];
  instructions?: string | null;
  approval_required?: boolean;
  budget_microcredits?: number | null;
  status_reason?: string | null;
  updated_at?: string;
};
// ---- Mission 38 wire shapes (hand-typed: lanes A and E are built in parallel; central reconciles at merge) --------
/** GET /automations/schedules/{id} → temporal (lane A). Every field may be absent: absent = not reported. */
export interface TemporalScheduleState {
  schedule_id?: string | null;
  state?: "active" | "paused" | "absent" | string | null;
  next_action_times?: string[] | null;
  recent_actions?: { scheduled_at?: string | null; started_at?: string | null; run_id?: string | null }[] | null;
  overlap_policy?: string | null;
  catchup_window_s?: number | null;
}
export type ScheduleRow = ScheduleOut & {
  missed_policy?: string;
  overlap_policy?: string | null;
  account_id?: string | null;
  last_run_at?: string | null;
  /** The last time that passed without a start, and why it is or is not made up; null = none was missed. */
  missed?: { at: string; recorded: boolean; why: string } | null;
  /** Mission 48: the last start was refused by a check and made nothing (no approved subject, a spending limit); the schedule goes on. */
  last_skipped?: { at: string; code: string; why: string } | null;
  /** Why the schedule is paused: CASCADE:* (automatic; resumes when the cause clears), ESCALATED_*, or none (a human). */
  status_reason?: string | null;
  temporal_state?: string | null;
  consecutive_failures?: number | null;
  not_yours?: string | null;
};
/** Mission 40 PB: fire timing (seconds; null = not reported). */
export interface FireTiming {
  nominal_slot?: string | null;
  activity_scheduled_at?: string | null;
  activity_started_at?: string | null;
  queue_delay_s?: number | null;
  attempt?: number | null;
  run_start_delay_s?: number | null;
  run_duration_s?: number | null;
}
/** One scheduler fire (GET /automations/schedules/{id} fires[] and the run detail's fire). */
export interface FireRow {
  fire_id?: string;
  slot?: string | null;
  source?: string | null;
  outcome?: string | null;
  reason?: string | null;
  explanation?: string | null;
  run_id?: string | null;
  run_status?: string | null;
  workflow_id?: string | null;
  attempts?: number | null;
  escalated?: boolean | null;
  timing?: FireTiming | null;
  history?: { outcome?: string | null; reason?: string | null; at?: string | null; explanation?: string | null }[] | null;
  detail?: { timing?: FireTiming; tenant_busy?: { attempt?: number; max_attempts?: number; retry_in_s?: number | null }; history?: { outcome?: string | null; reason?: string | null; at?: string | null }[] } | null;
  created_at?: string | null;
  updated_at?: string | null;
}
export type ScheduleDetail = ScheduleRow & { temporal?: TemporalScheduleState | null; fires?: FireRow[] | null; in_sync?: boolean | null };
/** Wire shape of GET /automations/schedules/{id} (automation_router.ScheduleStateOut). */
export interface ScheduleStateWire {
  schedule?: ScheduleRow;
  temporal?: (Omit<TemporalScheduleState, "recent_actions"> & { recent_actions?: { scheduled_at?: string | null; started_at?: string | null; workflow_id?: string | null; run_id?: string | null }[] | null; task_queue?: string | null }) | null;
  fires?: FireRow[] | null;
  in_sync?: boolean | null;
  synthetic?: boolean;
}
/** The backend says "present" for a live Temporal Schedule; the Studio says "active". Recent actions get their run from the fire history. */
export function scheduleDetailFromWire(w: ScheduleStateWire): ScheduleDetail {
  const fires = Array.isArray(w.fires) ? w.fires : null;
  const t = w.temporal;
  const temporal: TemporalScheduleState | null =
    t === null || t === undefined
      ? null
      : {
          ...t,
          state: t.state === "present" ? "active" : (t.state ?? null),
          recent_actions: Array.isArray(t.recent_actions)
            ? t.recent_actions.map((x) => ({ scheduled_at: x.scheduled_at ?? null, started_at: x.started_at ?? null, run_id: x.run_id ?? fires?.find((f) => f.workflow_id && f.workflow_id === x.workflow_id)?.run_id ?? null }))
            : null,
        };
  return { ...(w.schedule as ScheduleRow), temporal, fires, in_sync: typeof w.in_sync === "boolean" ? w.in_sync : null };
}
export interface SchedulePatch {
  spec?: Record<string, unknown>;
  timezone?: string;
  missed_policy?: "skip" | "run_once";
  overlap_policy?: string;
  expected_version: number;
}
export interface RunStage {
  stage: string;
  status: string;
  started_at?: string | null;
  finished_at?: string | null;
  error_code?: string | null;
  explanation?: string | null;
}
export type RunDetail = RunRow & {
  stages?: RunStage[] | null;
  production_run_id?: string | null;
  /** Mission 40 PB: the backend's failure block (code, plain-language explanation, message). */
  failure?: { error_code?: string | null; explanation?: string | null; message?: string | null } | null;
  /** The scheduler fire that created the run (slot, outcome, attempts, timing, earlier attempts). */
  fire?: FireRow | null;
  /** The independent human approval the run waits for (decided in Approvals, never here). */
  waiting_for?: { approval_id?: string | null; [k: string]: unknown } | null;
  published?: boolean;
};
/** Wire shape of GET /automations/runs/{id} (automation_router.RunDetailOut). */
export interface RunDetailWire {
  run?: RunRow;
  status?: string;
  production_run_id?: string | null;
  stages?: RunStage[] | null;
  progress?: { production_run_id?: string | null; run_status?: string | null; waiting_for?: RunDetail["waiting_for"]; error?: string | null } | null;
  failure?: RunDetail["failure"];
  controls?: Record<string, unknown> | null;
  fire?: FireRow | null;
  timing?: RunTiming | null;
  synthetic?: boolean;
  published?: boolean;
}
/** Flatten the run detail: the run row plus stages, failure, fire, timing and the approval it waits for. A progress
 * read error, or no production run at all, means stage progress is not reported (null), never an empty list. */
export function runDetailFromWire(w: RunDetailWire): RunDetail {
  const run = (w.run ?? {}) as RunRow;
  return {
    ...run,
    status: w.status ?? run.status,
    production_run_id: w.production_run_id ?? null,
    stages: w.progress?.error || !w.production_run_id ? null : Array.isArray(w.stages) ? w.stages : null,
    failure: w.failure ?? null,
    fire: w.fire ?? null,
    timing: w.timing ?? run.timing ?? null,
    waiting_for: w.progress?.waiting_for ?? null,
    published: w.published,
  };
}
/** A page of one automation. `tenant` is set only for a platform administrator who looks at a client: the address then names
 * the client, so the page opens on it in a new tab, after a reload and from a shared link too. */
export function automationHref(automationId: string, tenant: string | null, brandId?: string | null, page = ""): string {
  const q = tenant ? `?tenant=${encodeURIComponent(tenant)}${brandId ? `&brand=${encodeURIComponent(brandId)}` : ""}` : "";
  return `/automations/${encodeURIComponent(automationId)}${page}${q}`;
}

/** Mission 38 central: the brand's manual-takeover fence (GET/POST /automations/takeovers/{brand_id}). */
export type TakeoverState = TakeoverOut;
/** Mission 40 PB: GET /automations/{id}/budget (read-only preflight: nothing is reserved). */
export interface BudgetCheck {
  scope: "account" | "automation" | "automation_runs_per_day" | "brand" | "client_credits" | "client" | string;
  ref?: string | null;
  code: string;
  limit: number;
  reserved: number;
  ceiling: number;
  remaining: number;
  fits: boolean;
}
export interface BudgetPreflight {
  automation_id: string;
  version?: number | null;
  basis?: "approved" | "test" | string;
  ceiling_microcredits?: number | null;
  checks?: BudgetCheck[] | null;
  fits?: boolean | null;
  refusal_code?: string | null;
  reservation?: string;
  synthetic?: boolean;
}
/** "started N min late" for a scheduled run (seconds after its nominal slot); null → not reported, never 0. */
export function startDelayText(s: number | null | undefined): string {
  if (typeof s !== "number" || !Number.isFinite(s)) return "not reported";
  if (s < 60) return "started on time";
  const m = Math.round(s / 60);
  return m < 120 ? `started ${m} min late` : `started ${Math.round(m / 60)} h late`;
}
/** A duration in seconds as text; null → not reported. */
export function secondsText(s: number | null | undefined): string {
  if (typeof s !== "number" || !Number.isFinite(s) || s < 0) return "not reported";
  return s < 1 ? `${Math.round(s * 1000)} ms` : s < 120 ? `${s.toFixed(s < 10 ? 1 : 0)} s` : `${Math.round(s / 60)} min`;
}
/** Plain words for a schedule's pause cause (core/schedule_resume.py; store.EXPLAIN). */
export function pauseCauseText(reason: string | null | undefined): string | null {
  if (!reason || reason === "NO_SUBJECT_LEFT") return null; // that one belongs to a schedule that is on
  if (reason.startsWith("CASCADE:")) {
    const c = reason.slice("CASCADE:".length);
    const what = c === "YOUTUBE_REVOKED" ? "the YouTube channel connection was revoked" : c.startsWith("BRAND_") ? `the brand is ${c.slice(6).toLowerCase()}` : c.startsWith("ACCOUNT_") ? `the account is ${c.slice(8).toLowerCase()}` : c.toLowerCase();
    return `Paused automatically because ${what}; it resumes by itself when every cause clears.`;
  }
  if (reason === "ESCALATED_CONSECUTIVE_FAILURES") return "Paused after repeated consecutive failures; a human must resume it.";
  return reason;
}
/** GET /automations/{id}/versions/{v} (assumed; not in lane A's list): one version with its definition, for diffs. */
export type VersionDetail = VersionRow & { definition?: Definition | null };

/** The answer to a change: also what the sign-in service did (Mission 47). */
export type TeamMemberChanged = TeamMember & { sign_in?: SignInResult | null };

export interface TeamMember {
  actor_id: string;
  display_name?: string | null;
  roles?: string[] | null;
  brand_id?: string | null;
  status?: string | null;
  version?: number | null;
  created_at?: string | null;
  updated_at?: string | null;
  /** Mission 39 lane H: account scope (null/absent = every account in the brand scope). */
  account_ids?: string[] | null;
  status_reason?: string | null;
  /** Mission 45: chosen brands ("selected") or all of the scope above. */
  access_mode?: "all" | "selected" | null;
  include_new_brands?: boolean | null;
  access_expires_at?: string | null;
}
export interface TeamList {
  items: TeamMember[];
  total?: number | null;
}
export interface TeamCreate {
  actor_id: string;
  display_name: string;
  roles: string[];
  brand_id: string | null;
  account_ids?: string[] | null;
}
export interface TeamPatch {
  roles?: string[];
  brand_id?: string | null;
  account_ids?: string[] | null;
  status?: "active" | "disabled";
  expected_version: number;
}
export interface NotificationRow {
  notification_id: string;
  kind?: string | null;
  severity?: "info" | "warning" | "critical" | string | null;
  title?: string | null;
  detail?: string | null;
  subject_type?: string | null;
  subject_id?: string | null;
  brand_id?: string | null;
  created_at?: string | null;
  read_at?: string | null;
}
export interface NotificationList {
  items: NotificationRow[];
  total?: number | null;
}
export interface AuditRow {
  seq: number;
  action?: string | null;
  actor_id?: string | null;
  subject_type?: string | null;
  subject_id?: string | null;
  brand_id?: string | null;
  created_at?: string | null;
}
export interface AuditList {
  items: AuditRow[];
  total?: number | null;
}
export interface MediaRow {
  sha256: string;
  kind?: string | null;
  mime?: string | null;
  bytes?: number | null;
  brand_id?: string | null;
  created_at?: string | null;
  source?: "render" | "provider" | "upload" | string | null;
  synthetic?: boolean | null;
  run_id?: string | null;
}
export interface MediaList {
  items: MediaRow[];
  total?: number | null;
}
export interface AnalyticsCounts {
  runs?: { total?: number | null; succeeded?: number | null; failed?: number | null; held?: number | null } | null;
  content_packages?: number | null;
  approvals_pending?: number | null;
  provider_requests?: { mock?: number | null; real?: number | null } | null;
}
export type AnalyticsBrand = AnalyticsCounts & { brand_id: string };
export interface ClientAnalytics {
  month?: string | null;
  brands?: AnalyticsBrand[] | null;
  totals?: AnalyticsCounts | null;
}

export interface KnowledgeItem {
  item_id: string;
  kind: string;
  title: string;
  status?: string;
  trust?: string;
  source_ref?: string;
  created_at?: string;
  /** Mission 45: what the person who added it stated, and whether it is used now. */
  preview?: string;
  confidence?: "low" | "medium" | "high" | null;
  confidence_reason?: string | null;
  expires_at?: string | null;
  state?: "in_use" | "expired" | "replaced" | "withdrawn";
}
export interface KnowledgeChunk {
  chunk_id: string;
  chunk_index?: number;
  preview?: string;
  source_ref?: string;
  actor_id?: string;
  domain?: string;
  approval_state?: string;
  trust?: string;
  created_at?: string;
  review_decision?: string | null;
  may_decide?: boolean;
  why_not?: PropertyOut["why_not"];
}

const T = (tenantId: string | null | undefined) => (tenantId ? { tenant_id: tenantId } : {});

export const platformApi = {
  overview: () => sandboxGet<PlatformOverview>("platform/overview"),
  clients: (p: { q?: string; status?: string; limit?: number; offset?: number }) =>
    sandboxGet<ClientList>(`platform/clients${qs({ q: p.q?.trim(), status: p.status, limit: p.limit ?? 25, offset: p.offset ?? 0 })}`),
  createClient: (body: ClientCreate) => sandboxPost<ClientOut>("platform/clients", body, intentKey("client")),
  transition: (tenantId: string, body: ClientTransition) => sandboxPost<ClientOut>(`platform/clients/${seg(tenantId)}/status`, body, intentKey("client-status")),
  setLimits: (tenantId: string, body: ClientLimits) => sandboxPut<ClientOut>(`platform/clients/${seg(tenantId)}/limits`, body),
  plans: () => sandboxGet<PlanList>("platform/plans"),
  // Mission 45: the old and the new limits of a plan change, and the change with exactly those numbers.
  planPreview: (tenantId: string, planId: string | null) => sandboxGet<PlanChangePreview>(`platform/clients/${seg(tenantId)}/plan-preview${qs({ plan_id: planId })}`),
  changePlan: (tenantId: string, body: PlanChangeIn) => sandboxPost<ClientOut>(`platform/clients/${seg(tenantId)}/plan`, body, intentKey("client-plan")),
  savePlan: (body: PlanIn) => sandboxPut<PlanOut>("platform/plans", body),
};

export const clientsApi = {
  get: (tenantId: string) => sandboxGet<ClientOut>(`clients/${seg(tenantId)}`),
  update: (tenantId: string, body: ClientUpdate) => sandboxPatch<ClientOut>(`clients/${seg(tenantId)}`, body),
  lifecycle: (tenantId: string) => sandboxGet<LifecycleList>(`clients/${seg(tenantId)}/lifecycle`),
  addBrand: (tenantId: string, body: BrandIn) => sandboxPost<BrandOut>(`clients/${seg(tenantId)}/brands`, body, intentKey("brand")),
  brand: (tenantId: string, brandId: string) => sandboxGet<BrandOut>(`clients/${seg(tenantId)}/brands/${seg(brandId)}`),
  /** Mission 37 commercial usage summary (reserved ceilings, wallets; supplier costs internal-only; prices PENDING_OWNER). */
  usage: (tenantId: string, month?: string | null) => sandboxGet<UsageOut>(`clients/${seg(tenantId)}/usage${qs({ month })}`),
  updateBrand: (tenantId: string, brandId: string, body: BrandUpdate) => sandboxPatch<BrandOut>(`clients/${seg(tenantId)}/brands/${seg(brandId)}`, body),
  // Mission 38 lane E (hand-typed; PROPOSED beyond RC4).
  team: (tenantId: string) => sandboxGet<TeamList>(`clients/${seg(tenantId)}/team`),
  addMember: (tenantId: string, body: TeamCreate) => sandboxPost<TeamMember>(`clients/${seg(tenantId)}/team`, body, intentKey("team")),
  updateMember: (tenantId: string, actorId: string, body: TeamPatch) => sandboxPatch<TeamMemberChanged>(`clients/${seg(tenantId)}/team/${seg(actorId)}`, body),
  notifications: (tenantId: string, p: { limit?: number; offset?: number; unread?: boolean }) =>
    sandboxGet<NotificationList>(`clients/${seg(tenantId)}/notifications${qs({ limit: p.limit ?? 25, offset: p.offset ?? 0, unread: p.unread ? "true" : null })}`),
  markRead: (tenantId: string, id: string) => sandboxPost<NotificationRow>(`clients/${seg(tenantId)}/notifications/${seg(id)}/read`, {}, intentKey("notification-read")),
  audit: (tenantId: string, p: { limit?: number; offset?: number; action?: string }) =>
    sandboxGet<AuditList>(`clients/${seg(tenantId)}/audit${qs({ limit: p.limit ?? 25, offset: p.offset ?? 0, action: p.action?.trim() })}`),
  media: (tenantId: string, p: { brand_id?: string; kind?: string; limit?: number; offset?: number }) =>
    sandboxGet<MediaList>(`clients/${seg(tenantId)}/media${qs({ brand_id: p.brand_id, kind: p.kind, limit: p.limit ?? 24, offset: p.offset ?? 0 })}`),
  analytics: (tenantId: string, month?: string | null) => sandboxGet<ClientAnalytics>(`clients/${seg(tenantId)}/analytics${qs({ month })}`),
};

export const accountsApi = {
  list: (tenantId: string | null, p: { brand_id?: string; platform?: string; status?: string; q?: string; limit?: number; offset?: number }) =>
    sandboxGet<Omit<AccountList, "items"> & { items: AccountRow[] }>(`accounts${qs({ ...T(tenantId), brand_id: p.brand_id, platform: p.platform, status: p.status, q: p.q?.trim(), limit: p.limit ?? 50, offset: p.offset ?? 0 })}`),
  create: (tenantId: string | null, body: AccountCreate) => sandboxPost<AccountRow>(`accounts${qs(T(tenantId))}`, body, intentKey("account")),
  get: (tenantId: string | null, id: string) => sandboxGet<AccountRow>(`accounts/${seg(id)}${qs(T(tenantId))}`),
  update: (tenantId: string | null, id: string, body: AccountUpdate) => sandboxPatch<AccountRow>(`accounts/${seg(id)}${qs(T(tenantId))}`, body),
  transition: (tenantId: string | null, id: string, body: AccountTransition) => sandboxPost<AccountRow>(`accounts/${seg(id)}/status${qs(T(tenantId))}`, body, intentKey("account-status")),
};

export const knowledgeApi = {
  list: (brandId: string, tenantId?: string | null) => sandboxGet<Omit<KnowledgeOut, "items" | "chunks"> & { items: KnowledgeItem[]; chunks: KnowledgeChunk[] }>(`knowledge${qs({ brand_id: brandId, tenant_id: tenantId ?? undefined })}`),
  ingest: (body: DocumentIn) => sandboxPost<IngestOut>("knowledge/documents", body, intentKey("kb-doc")),
  review: (chunkId: string, body: ReviewIn) => sandboxPost<ReviewOut>(`knowledge/chunks/${seg(chunkId)}/review`, body, intentKey("kb-review")),
  addItem: (body: ItemIn) => sandboxPost<ItemOut>("knowledge/items", body, intentKey("kb-item")),
  withdrawItem: (itemId: string, body: { brand_id: string; reason: string }) => sandboxPost<ItemOut>(`knowledge/items/${seg(itemId)}/withdraw`, body, intentKey("kb-withdraw")),
};

export const automationsApi = {
  templates: () => sandboxGet<{ items: Template[] }>("automations/templates"),
  catalog: () => sandboxGet<Catalog>("automations/catalog"),
  validateDraft: (tenantId: string | null, brandId: string, definition: Definition, automationId?: string) =>
    sandboxPost<ValidationOut>(`automations/validate${qs(T(tenantId))}`, { brand_id: brandId, definition, ...(automationId ? { automation_id: automationId } : {}) }, intentKey("validate")),
  list: (tenantId: string | null, p: { brand_id?: string; status?: string; q?: string; limit?: number; offset?: number }) =>
    sandboxGet<Omit<AutomationList, "items"> & { items: AutomationRow[] }>(`automations${qs({ ...T(tenantId), brand_id: p.brand_id, status: p.status, q: p.q?.trim(), limit: p.limit ?? 50, offset: p.offset ?? 0 })}`),
  create: (tenantId: string | null, body: AutomationCreate) => sandboxPost<AutomationDetail>(`automations${qs(T(tenantId))}`, body, intentKey("automation")),
  get: (tenantId: string | null, id: string) => sandboxGet<AutomationDetail>(`automations/${seg(id)}${qs(T(tenantId))}`),
  saveVersion: (tenantId: string | null, id: string, body: { expected_latest_version: number; definition: Definition; name?: string }) =>
    sandboxPost<AutomationDetail>(`automations/${seg(id)}/versions${qs(T(tenantId))}`, body, intentKey("version")),
  validateVersion: (tenantId: string | null, id: string, v: number) =>
    sandboxPost<ValidationOut>(`automations/${seg(id)}/versions/${v}/validate${qs(T(tenantId))}`, {}, intentKey("validate-version")),
  approveVersion: (tenantId: string | null, id: string, v: number, note: string) =>
    sandboxPost<AutomationDetail>(`automations/${seg(id)}/versions/${v}/approve${qs(T(tenantId))}`, { note }, intentKey("approve")),
  /** Mission 43: what changes between two versions; an old version as a new draft; a mock test of one version. */
  compare: (tenantId: string | null, id: string, base: number, other: number) => sandboxGet<VersionCompare>(`automations/${seg(id)}/compare${qs({ ...T(tenantId), base, other })}`),
  restoreVersion: (tenantId: string | null, id: string, v: number, expectedLatest: number) =>
    sandboxPost<AutomationDetail>(`automations/${seg(id)}/versions/${v}/restore${qs(T(tenantId))}`, { expected_latest_version: expectedLatest }, intentKey("restore")),
  testVersion: (tenantId: string | null, id: string, v: number, idempotencyKey: string) => sandboxPost<RunRow>(`automations/${seg(id)}/versions/${v}/test-run${qs(T(tenantId))}`, {}, idempotencyKey),
  /** Mission 44: one mock test of the definition as it stands in the editor; nothing of it is saved. */
  testDefinition: (tenantId: string | null, body: DraftTestIn, idempotencyKey: string) => sandboxPost<DraftTestOut>(`automations/test-definition${qs(T(tenantId))}`, body, idempotencyKey),
  setStatus: (tenantId: string | null, id: string, status: "active" | "paused" | "archived", expectedVersion: number) =>
    sandboxPost<AutomationDetail>(`automations/${seg(id)}/status${qs(T(tenantId))}`, { status, expected_version: expectedVersion }, intentKey("automation-status")),
  clone: (tenantId: string | null, id: string, name: string) => sandboxPost<AutomationDetail>(`automations/${seg(id)}/clone${qs(T(tenantId))}`, { name }, intentKey("clone")),
  scheduleProposal: (tenantId: string | null, brandId: string, accountId?: string) => sandboxGet<ScheduleProposalOut>(`automations/schedule-proposal${qs({ ...T(tenantId), brand_id: brandId, account_id: accountId })}`),
  addSchedule: (tenantId: string | null, id: string, body: ScheduleIn) => sandboxPost<ScheduleOut>(`automations/${seg(id)}/schedules${qs(T(tenantId))}`, body, intentKey("schedule")),
  setScheduleStatus: (tenantId: string | null, scheduleId: string, status: "active" | "paused" | "archived", expectedVersion: number) =>
    sandboxPost<ScheduleOut>(`automations/schedules/${seg(scheduleId)}/status${qs(T(tenantId))}`, { status, expected_version: expectedVersion }, intentKey("schedule-status")),
  /** One Idempotency-Key per user intent: the caller keeps the key across a retry of the same click. */
  startRun: (tenantId: string | null, id: string, trigger: "manual" | "test", idempotencyKey: string, accountId?: string | null) =>
    sandboxPost<RunRow>(`automations/${seg(id)}/runs${qs(T(tenantId))}`, { trigger, ...(accountId ? { account_id: accountId } : {}) }, idempotencyKey),
  runs: (tenantId: string | null, p: { brand_id?: string; automation_id?: string; status?: string; limit?: number; offset?: number }) =>
    sandboxGet<Omit<RunList, "items"> & { items: RunRow[] }>(
      `automations/runs${qs({ ...T(tenantId), brand_id: p.brand_id, automation_id: p.automation_id, status: p.status, limit: p.limit ?? 50, offset: p.offset ?? 0 })}`,
    ),
  /** Mission 38 lane A: one run with its stage-level progress and the production run it drives. */
  run: (tenantId: string | null, runId: string) => sandboxGet<RunDetailWire>(`automations/runs/${seg(runId)}${qs(T(tenantId))}`).then(runDetailFromWire),
  /** Mission 38 lane A: the schedule with its Temporal Schedule state (next fires, recent actions) and recent fires. */
  schedule: (tenantId: string | null, scheduleId: string) => sandboxGet<ScheduleStateWire>(`automations/schedules/${seg(scheduleId)}${qs(T(tenantId))}`).then(scheduleDetailFromWire),
  /** Mission 38 lane A: partial schedule edit guarded by expected_version (VERSION_CONFLICT otherwise); returns the schedule row. */
  patchSchedule: (tenantId: string | null, scheduleId: string, body: SchedulePatch) => sandboxPatch<ScheduleRow>(`automations/schedules/${seg(scheduleId)}${qs(T(tenantId))}`, body),
  /** Mission 40 PB: would one more run fit every budget (account, automation, brand, client)? Read-only. */
  budget: (tenantId: string | null, id: string) => sandboxGet<BudgetPreflight>(`automations/${seg(id)}/budget${qs(T(tenantId))}`),
  /** Mission 38 central: the brand's manual-takeover fence. */
  takeover: (tenantId: string | null, brandId: string) => sandboxGet<TakeoverState>(`automations/takeovers/${seg(brandId)}${qs(T(tenantId))}`),
  takeOver: (tenantId: string | null, brandId: string, reason: string) => sandboxPost<TakeoverState>(`automations/takeovers/${seg(brandId)}/take${qs(T(tenantId))}`, { reason }, intentKey("takeover")),
  handBack: (tenantId: string | null, brandId: string, expectedFence: number) =>
    sandboxPost<TakeoverState>(`automations/takeovers/${seg(brandId)}/release${qs(T(tenantId))}`, { expected_fence: expectedFence }, intentKey("handback")),
  /** Assumed (not in lane A's list): one version with its definition, used only for the version diff. */
  version: (tenantId: string | null, id: string, v: number) => sandboxGet<VersionDetail>(`automations/${seg(id)}/versions/${v}${qs(T(tenantId))}`),
  cancelRun: (tenantId: string | null, runId: string, reason: string) => sandboxPost<RunRow>(`automations/runs/${seg(runId)}/cancel${qs(T(tenantId))}`, { reason }, intentKey("cancel")),
  /** Mission 45: a person carries this one run on; the automation goes on. */
  takeRunOver: (tenantId: string | null, runId: string, reason: string) => sandboxPost<RunTakenOver>(`automations/runs/${seg(runId)}/take-over${qs(T(tenantId))}`, { reason }, intentKey("takeover-run")),
  retryRun: (tenantId: string | null, runId: string) => sandboxPost<RunRow>(`automations/runs/${seg(runId)}/retry${qs(T(tenantId))}`, {}, intentKey("retry")),
  tick: (tenantId: string | null) => sandboxPost<TickOut>(`automations/scheduler/tick${qs(T(tenantId))}`, { execute: true }, intentKey("tick")),
};

/** True while a run is still moving (a polling status, or any stage reported as running). */
export function isRunMoving(r: { status: string; stages?: { status: string }[] | null } | null | undefined): boolean {
  if (!r) return false;
  if ((ACTIVE_RUN_STATUSES as readonly string[]).includes(r.status)) return true;
  return (r.stages ?? []).some((s) => s.status === "running");
}

/** YYYY-MM (or blank = current month). */
export function monthValid(m: string): boolean {
  return m === "" || /^\d{4}-(0[1-9]|1[0-2])$/.test(m);
}

/** Plain-language explanation of the backend refusal codes this surface returns (the backend message is shown too). */
export const ERROR_TEXT: Record<string, string> = {
  NO_APPROVED_FACTS: "Nothing approved that AI may read says anything about this subject, so nothing was written.",
  NO_KNOWLEDGE_TOPIC: "No subject could be chosen from the client's approved notes, so nothing was made.",
  NO_APPROVED_TOPIC: "No approved subject is left in the list of subjects, so nothing was started. Approve or add one; the next planned start takes it.",
  NO_TOPIC_QUEUE: "This automation does not take its subjects from the list of the brand. Choose that in its settings first.",
  SOURCE_NOT_USABLE: "A note this subject rests on is no longer approved, readable for AI or valid.",
  CLIENT_SUSPENDED: "This client is suspended: nothing new can be created or run until a platform administrator reactivates it.",
  CLIENT_ARCHIVED: "This client is archived: it is read-only.",
  PLAN_LIMITS_CHANGED: "The plan was edited while you were reading it. The limits are shown again: check them and confirm once more.",
  PLAN_UNAVAILABLE: "This plan cannot be used: it is switched off, or one of its limits is out of range. Correct it under Plans.",
  NOTHING_TO_CHANGE: "The client has this plan and these limits already.",
  LIMIT_EXCEEDED: "The client's plan limit is reached. A platform administrator can raise the limit.",
  VERSION_CONFLICT: "Someone changed this record after you loaded it. Reload, review the latest version and try again.",
  SELF_APPROVAL: "The author of a version cannot approve it: an independent human approver must decide.",
  APPROVER_REQUIRED: "Only an approver or an administrator of the client may approve.",
  NOT_VALIDATED: "Only a validated version can be approved or test-run. Validate it first.",
  APPROVAL_REQUIRED: "Activation and manual runs need an approved version.",
  BRAND_SCOPED_PRINCIPAL_REQUIRED: "Your account cannot start this here. Somebody with an account for this one brand can start it. For accounts of the whole client, a platform administrator has to switch on the background service first.",
  ACCOUNT_BUDGET_EXCEEDED: "The account's monthly budget would be exceeded. Nothing was run.",
  CLIENT_CREDITS_USED_UP: "The client's credits for this month would not be enough. Nothing was run. A Super Admin can raise them.",
  BRAND_CREDITS_USED_UP: "This brand has reached its limit of credits for this month. Nothing was run. An administrator of the client can change the limit under Plan and credits.",
  CLIENT_SPEND_LIMIT_EXCEEDED: "The client's monthly spending limit would be exceeded. Nothing was run.",
  CONCURRENCY_LIMIT: "The client's concurrent-run limit is reached. Wait for a run to finish.",
  PLATFORM_DISABLED: "This platform is disabled by the client scope; it cannot be connected or published to.",
  WEBSITE_SCOPE_PENDING: "Website scope is pending an owner decision; it stays held.",
  SECRET_REFUSED: "That field looks like a password or key. Enter only the place where it is kept, never the key itself.",
  CREDENTIAL_REF_INVALID: "The place of the key does not have the right form. It looks like vault://clients/name/channel.",
  CREDENTIAL_REF_REQUIRED: "First enter the place where the key of this account is kept.",
  MANDATORY_CONTROL_MISSING: "Financial claim validation, quality assurance and independent human approval are mandatory and cannot be removed.",
  PLATFORM_ADMIN_REQUIRED: "This needs a platform administrator.",
  PLATFORM_SCOPE_REQUIRED: "Platform administration needs a tenant-wide membership in the platform operator tenant.",
  CLIENT_ADMIN_REQUIRED: "This change needs an administrator of the client.",
  ADMIN_SCOPE_REQUIRED: "Client administration needs a tenant-wide membership (no brand).",
  SCOPE_DENIED: "Your account has no access to that client or brand.",
  FORBIDDEN: "Your account may not do that.",
  RUNNER_REQUIRED: "Starting the due runs by hand needs an administrator of this client.",
  INVALID_TRANSITION: "That status change is not allowed from the current status.",
  AUTOMATION_ARCHIVED: "An archived automation cannot change.",
  AUTOMATION_NOT_ACTIVE: "A manual run needs an active automation.",
  ACCOUNT_NOT_ELIGIBLE: "The account is disabled, archived or not in this brand.",
  SCHEDULE_INVALID: "The schedule is invalid (times HH:MM, weekdays 0–6, approved intervals, IANA timezone).",
  RUN_FINISHED: "The run already finished.",
  NOT_RETRYABLE: "Only failed or held runs can be retried.",
  RETRY_EXHAUSTED: "The retry limit is reached; escalate to a human.",
  TEMPLATE_UNKNOWN: "Unknown template.",
  IDEMPOTENCY_KEY_REQUIRED: "The request needs an Idempotency-Key.",
  BRAND_NOT_ACTIVE: "The brand is not active.",
  DEFINITION_TOO_LARGE: "The workflow definition exceeds 200 kB.",
  UNKNOWN_PLATFORM: "Unknown platform.",
  BRAND_ARCHIVED: "An archived brand cannot add accounts.",
  HUMAN_REQUIRED: "This is a human action.",
  VALIDATION_FAILED: "The system rejected the input.",
  // Mission 38 (lanes A and E)
  // Mission 45: properties, routes and access per person
  PROPERTY_SWITCH_OFF: "This function is switched off for the property. An administrator can switch it on under Launch a client.",
  DATE_PASSED: "Its time passed while nothing could be sent. It does not go out by itself any more: a person chooses a new time or starts it again.",
  PROPERTY_NOT_ACTIVE: "The property is not active yet. Finish its steps under Launch a client and ask for activation.",
  PROPERTY_NOT_FOUND: "This brand has no property that can do this. Add one under Launch a client.",
  PROPERTY_ARCHIVED: "This property is archived: it can only be read.",
  PROPERTY_EXISTS: "This brand has a property with this name already.",
  NOT_READY: "Some points are still open. They are listed in the last step.",
  REGULATED_STAYS: "A property with regulated topics keeps that mark once it has left the draft.",
  DESTINATION_NOT_APPROVED: "This address is not approved for the property. Propose it in the step Addresses.",
  DESTINATION_EXISTS: "This address is on the list already.",
  DESTINATION_INVALID: "Use a full address that starts with https:// and has no password in it.",
  ALREADY_DECIDED: "Somebody decided about this address already.",
  ROUTE_NOT_REGISTERED: "This account is not set up for this kind of content. Add it in the step Accounts.",
  ROUTE_OFF: "This way out is switched off in the step Accounts.",
  ROUTE_MANUAL_ONLY: "Here a person has to start each publication; it does not run by itself.",
  ROUTE_NOT_VERIFIED: "The permission for this account is not confirmed yet.",
  NOTHING_ASKED: "There is no open request any more. If the property was changed in the meantime, it has to be asked again.",
  ROUTE_COLLISION: "This account does this for another property already.",
  ACCOUNT_OF_OTHER_PROPERTY: "This account belongs to another property.",
  PUBLICATION_WAITS: "Not changed: a publication of this account still waits. Finish or cancel it under Publishing first.",
  OTHER_PROPERTY_USES_ACCOUNT: "Not changed: another property still works through this account.",
  ACCOUNT_MOVED: "This account was given to another property in the meantime. Check the publication again.",
  ACCOUNT_NOT_CONNECTED: "Connect the account first, in the workspace where the accounts of the brand stand.",
  APPROVER_UNKNOWN: "One of the approvers is not in the team of this client, or cannot approve.",
  BRAND_REQUIRED: "Choose the brand first: this is done for one brand at a time.",
  ANALYST_REQUIRED: "Your access here is to look only. Figures and downloads need the right to analyse.",
  ACCESS_WITHDRAWN: "The access to this brand was withdrawn, so the work was stopped.",
  ROLE_NOT_HELD: "The person's team role does not cover this. Change the team role first.",
  PROPERTY_ROLE_NOT_ALLOWED: "For a single property a person can look, analyse or approve. Give the whole brand for more.",
  ADMIN_SEES_EVERYTHING: "An administrator works for the whole client. Change the team role first.",
  END_IN_THE_PAST: "The end date is in the past. To end access now, take it off the list.",
  ALREADY_WITHDRAWN: "This access was withdrawn already.",
  TOO_MUCH_FOR_ONE_FILE: "This is too much for one file. Choose one brand or another month.",
  // Mission 45: platform administrators and seen incidents
  LAST_PLATFORM_ADMIN: "This is the last platform administrator who can act. Add another one first.",
  SELF_ADMINISTRATION: "Nobody changes their own access: another administrator has to do this.",
  REQUEST_CLOSED: "This request was answered already or has expired. A new one can be made on the server.",
  MEMBERSHIP_INACTIVE: "This administrator was removed already.",
  PLATFORM_ADMIN_NOT_IN_TEAM: "Platform administrators are managed on the page People & access, not in a team list.",
  PLAN_CHANGE_NEEDS_CONFIRMATION: "A new plan changes the limits. Change it under Plan, where both are shown.",
  ALREADY_ACKNOWLEDGED: "Somebody acknowledged this incident already.",
  WATCHDOG_STATE_UNAVAILABLE: "The incidents cannot be read right now, so nothing was recorded. Try again later.",
  LAST_ADMIN: "This is the client's last active administrator: make somebody else an administrator first.",
  ROLE_NOT_ALLOWED: "That role cannot be granted here (platform roles and machine identities are not client team roles).",
  MEMBER_EXISTS: "That actor is already a member of this client.",
  MEMBER_NOT_FOUND: "That member is not part of this client.",
  APPROVAL_BELOW_MANDATORY: "Approval requirements cannot go below the mandatory independent human approval.",
  REAL_PROVIDER_HELD: "A real provider was preferred, but paid work is switched off: the run uses the simulated provider.",
  SCHEDULE_NOT_FOUND: "The schedule no longer exists.",
  RUN_NOT_FOUND: "The run no longer exists.",
  TEMPORAL_UNAVAILABLE: "The clock that starts scheduled runs cannot be reached, so its state is not known.",
  // Mission 40 PB (Automation Studio): budgets, approvals, takeover, scheduler fairness
  AUTOMATION_MONTHLY_BUDGET_EXCEEDED: "The automation's monthly budget would be exceeded. Nothing was run.",
  AUTOMATION_DAILY_RUN_LIMIT: "The automation reached its maximum runs per day. Nothing was run.",
  BRAND_BUDGET_EXCEEDED: "The brand's monthly budget would be exceeded. Nothing was run.",
  DUPLICATE_APPROVER: "You already signed this item: the dual independent policy needs a second, different human approver.",
  HUMAN_APPROVER_REQUIRED: "Approval needs a named human; workload identities cannot approve.",
  WORKLOAD_IDENTITY_REFUSED: "A workload identity (runner or agent) can never approve.",
  APPROVER_ROLE_REQUIRED: "Only an approver or an administrator of the client may approve.",
  TAKEOVER_ACTIVE: "A human has taken manual control of this brand: automation is blocked until hand-back.",
  TAKEOVER_ALREADY_ACTIVE: "A manual takeover of this brand is already active.",
  TAKEOVER_NOT_ACTIVE: "No manual takeover of this brand is active.",
  CONTENT_REJECTED: "A person rejected this content. Nothing is scheduled.",
  SCHEDULING_HELD: "The content is approved, but its schedule could not be prepared. The run's stages show why.",
  CONTINUATION_FAILED: "The run failed after the approval. The run's stages show where.",
  TAKEOVER_FENCED: "A manual takeover happened after this run was queued: its result and approval request are void.",
  FENCE_CONFLICT: "The takeover changed since it was loaded. Reload and try again.",
  TENANT_BUSY_RETRY: "Another scheduled fire of this client was running: this fire waited and retried (one running fire per client).",
  DEFERRED_TENANT_BUSY: "Another fire of this client kept running through every retry: this slot was deferred and nothing ran (recorded).",
  MISSED_SLOT: "The slot fired more than 15 minutes late and the missed-run policy is 'skip'.",
  NOT_FOUND: "That record does not exist in your scope.",
};

/**
 * Mission 39 lane G: surface-specific hint tables (publishing, YouTube, onboarding, WhatsApp) register their codes here
 * so ActionError explains them; an existing code is never overridden.
 */
export function registerErrorText(extra: Record<string, string>): void {
  for (const [k, v] of Object.entries(extra)) if (!(k in ERROR_TEXT)) ERROR_TEXT[k] = v;
}

/** Why something was refused, for a reader; the code itself belongs into the attributes or the details for support. */
export const inWords = (code: string): string => ERROR_TEXT[code] ?? `${humanize(code)}.`;

export function explainError(e: unknown): { code: string; message: string; hint: string | null; correlationId: string | null } {
  if (e instanceof SandboxApiError) return { code: e.errorCode, message: e.message, hint: ERROR_TEXT[e.errorCode] ?? null, correlationId: e.correlationId };
  if (e && typeof e === "object" && !(e instanceof Error) && "error_code" in e && "message" in e) {
    const s = e as { error_code: string; message: string; correlation_id?: string | null }; // what `useSandbox` keeps of a refused read
    return { code: s.error_code, message: s.message, hint: ERROR_TEXT[s.error_code] ?? null, correlationId: s.correlation_id ?? null };
  }
  return { code: "UNKNOWN", message: e instanceof Error ? e.message : "Unknown error", hint: null, correlationId: null };
}

/** An amount as reported, in credits; absent → "not reported" (never 0). These are sandbox credits, not a price. */
export function microcredits(n: number | null | undefined): string {
  if (typeof n !== "number" || !Number.isFinite(n)) return "not reported";
  return creditsText(n);
}

export const CLIENT_STATUSES = ["onboarding", "active", "suspended", "archived"] as const;
/** Mirrors core/clients.py TRANSITIONS (display only; the backend refuses anything else with INVALID_TRANSITION). */
export const CLIENT_TRANSITIONS: Record<string, readonly ("active" | "suspended" | "archived")[]> = {
  onboarding: ["active", "suspended", "archived"],
  active: ["suspended"],
  suspended: ["active", "archived"],
  archived: [],
};
export const ACCOUNT_STATUSES = ["draft", "pending_authorization", "connected_synthetic", "suspended", "disabled", "archived"] as const;
const ACCOUNT_STATUS_WORDS: Record<string, string> = { draft: "Draft", pending_authorization: "Waits for its owner", connected_synthetic: "Connected for testing", suspended: "Paused", disabled: "Switched off", archived: "Archived" };
/** The state of an account in the words the client reads too (ClientChannels). A connection for testing is never called connected. */
export const accountStatusLabel = (s: string): string => ACCOUNT_STATUS_WORDS[s] ?? humanize(s);
/** What is really there (publishing/accounts.py connection_state); its sentence comes with the account. A connection for testing is never a real one. */
export const CONNECTION_WORDS: Record<string, string> = {
  connected: "Connected", renewal_failed: "Connected, renewal failed", needs_sign_in: "Needs a new sign-in", permission_missing: "Permission missing", disconnected: "Disconnected",
  test: "Connected for testing", by_hand: "Posted by hand", not_ready: "Not set up yet", waiting: "Waits for its owner", not_connected: "Not connected", paused: "Paused",
  off: "Switched off", closed: "Closed at the moment", unavailable: "Not available yet", archived: "Archived",
};
export const CONTENT_FORMATS = ["whatsapp_text", "whatsapp_image", "whatsapp_carousel", "youtube_short", "youtube_longform", "static_graphic", "carousel", "presenter_video", "article"] as const;
export const VAULT_REF = /^vault:\/\/[A-Za-z0-9/_.-]{3,250}$/;
export const SLUG = /^[a-z0-9][a-z0-9-]{1,62}$/;
/** Client-side mirror of the backend's credential detector (the backend re-checks; SECRET_REFUSED). */
export const SECRETISH = /(sk-[A-Za-z0-9]{16,}|ya29\.|EAA[A-Za-z0-9]{20,}|AIza[0-9A-Za-z_-]{20,}|-----BEGIN)/;
export const INTERVALS = [60, 120, 180, 240, 360, 480, 720, 1440] as const;
export const HHMM = /^([01]\d|2[0-3]):[0-5]\d$/;
