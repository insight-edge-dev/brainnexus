/**
 * Workflow run tracking (Batch 7 lane G) over existing, generated contracts only:
 * - Central Brain executions: GET /sandbox/v1/brain/executions, GET /sandbox/v1/brain/executions/{execution_id}
 * - W13/W15/W31-W34 evidence runs (Batch 6 lane F): GET|POST /sandbox/v1/<prefix>/runs (POST needs an Idempotency-Key)
 * Every run ends pending an independent named human in Approvals, or HELD; nothing is applied or published.
 */
import type { B6FRunList, B6FRunResult, BrainExecutionList, BrainExecutionOut } from "../contracts/generated";
import { SandboxApiError, sandboxGet, sandboxPost } from "./sandbox-client";

export type EvidenceWorkflow = "W13" | "W15" | "W25" | "W31" | "W32" | "W33" | "W34";

export const EVIDENCE_WORKFLOWS: { id: EvidenceWorkflow; prefix: string; title: string; required: string[]; /** the server can read everything this run needs from what is recorded */ recorded?: boolean; /** what the run reads then, in plain words */ reads?: string; /** the pages where the same is worked on by hand */ pages?: { href: string; label: string }[] }[] = [
  { id: "W13", prefix: "seo-diagnostics", title: "Findability of a website (an analysis; nothing on the website is changed)", required: [] },
  { id: "W15", prefix: "journeys", title: "The way from first contact to the next step (a preparation)", required: ["asset_intent", "target_platform"] },
  // FM-6: W25 (Batch 7 lane E, /sandbox/v1/launch-readiness) was in the contract but not offered here.
  { id: "W25", prefix: "launch-readiness", title: "Before a launch (prepares the question; people decide)", required: ["launch_lanes"] },
  { id: "W31", prefix: "subscriptions", title: "Subscription and what it includes (calculated with test values; the owner decides the real ones)", required: [], recorded: true, reads: "Checks this client's plan, credits, credit prices and documents against what is recorded, and says where they do not agree. It changes nothing and takes no money.", pages: [{ href: "/platform/commercial", label: "Clients and credits" }, { href: "/platform/commercial/prices", label: "Prices and plans" }] },
  { id: "W32", prefix: "tenancy", title: "Clients kept apart, and their privacy (proof)", required: ["niche_config"], recorded: true, reads: "Checks from the records that this client's data is kept apart from every other client's, and that the privacy rules cover all of it. It changes and deletes nothing.", pages: [{ href: "/platform/commercial/applications", label: "Applications" }, { href: "/platform/commercial/data", label: "Clients' data" }] },
  { id: "W33", prefix: "monitoring", title: "Watching all brands (overview and proposals)", required: [], recorded: true, reads: "Looks at what the system has recorded for this brand: alerts, incidents, stops, work on hold, connections, links, the pieces of this month and what people decided. What is not recorded counts as not known." },
  { id: "W34", prefix: "certification", title: "Final check before release (lists; people still decide)", required: [] },
];

const SAFE_ID = /^[A-Za-z0-9_.-]+$/;

function prefixOf(wf: EvidenceWorkflow): string {
  const w = EVIDENCE_WORKFLOWS.find((x) => x.id === wf);
  if (!w) throw new SandboxApiError("Unknown workflow.", 400, "VALIDATION_FAILED", null, false);
  return w.prefix;
}

export const runsApi = {
  /** Without a client: the own organization, or the client the address names. */
  brainExecutions: (client?: { tenant_id: string; brand_id: string }) => sandboxGet<BrainExecutionList>(`brain/executions?${new URLSearchParams({ limit: "50", ...client })}`),
  brainExecution: (id: string) => {
    if (!SAFE_ID.test(id)) return Promise.reject(new SandboxApiError("Invalid identifier.", 400, "VALIDATION_FAILED", null, false));
    return sandboxGet<BrainExecutionOut>(`brain/executions/${id}`);
  },
  evidenceRuns: (wf: EvidenceWorkflow, brandId: string) =>
    sandboxGet<B6FRunList>(`${prefixOf(wf)}/runs?${new URLSearchParams({ brand_id: brandId, limit: "50" })}`),
  startEvidenceRun: (wf: EvidenceWorkflow, body: Record<string, unknown>, idempotencyKey: string) =>
    sandboxPost<B6FRunResult>(`${prefixOf(wf)}/runs`, body, idempotencyKey),
};

/** Parses the optional JSON input of an evidence run: an object, without brand_id/note (set by the form). */
export function parseRunInput(wf: EvidenceWorkflow, raw: string): { ok: true; value: Record<string, unknown> } | { ok: false; errors: string[] } {
  const w = EVIDENCE_WORKFLOWS.find((x) => x.id === wf);
  const required = w?.recorded && !raw.trim() ? [] : (w?.required ?? []);
  let v: unknown = {};
  if (raw.trim()) {
    try {
      v = JSON.parse(raw);
    } catch {
      return { ok: false, errors: ["Input must be valid JSON"] };
    }
  }
  if (!v || typeof v !== "object" || Array.isArray(v)) return { ok: false, errors: ["Input must be a JSON object"] };
  const o = v as Record<string, unknown>;
  const errors: string[] = [];
  for (const k of ["brand_id", "note"]) if (k in o) errors.push(`Set ${k} with the form fields, not in the input`);
  for (const k of required) if (!(k in o)) errors.push(`${wf} input needs "${k}"`);
  if (raw.length > 50_000) errors.push("Input is too large (max 50,000 characters)");
  return errors.length ? { ok: false, errors } : { ok: true, value: o };
}

/* ---- tolerant views of the untyped Central Brain JSON columns (plan, steps, result, failure) ---- */

export interface PlanStepView {
  step_id: string;
  role_id: string;
  capability_id: string | null;
  action: string | null;
  disposition: string | null;
  gate: string | null;
}

export interface StepOutcomeView {
  step_id: string;
  status: string;
  attempt: number | null;
  warnings: string[];
  failure: string | null;
}

export interface BrainPlanView {
  workflow_id: string | null;
  workflow_name: string | null;
  steps: PlanStepView[];
  approval: { level: string | null; approver_role: string | null; reasons: string[] } | null;
}

const s = (v: unknown): string | null => (typeof v === "string" && v ? v : null);
const list = (v: unknown): string[] => (Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : []);
const rec = (v: unknown): Record<string, unknown> | null => (v && typeof v === "object" && !Array.isArray(v) ? (v as Record<string, unknown>) : null);

export function readPlan(plan: Record<string, unknown> | null | undefined): BrainPlanView | null {
  const p = rec(plan);
  if (!p) return null;
  const steps: PlanStepView[] = (Array.isArray(p.steps) ? p.steps : [])
    .map(rec)
    .filter((x): x is Record<string, unknown> => !!x && !!s(x.step_id))
    .map((x) => ({ step_id: x.step_id as string, role_id: s(x.role_id) ?? "", capability_id: s(x.capability_id), action: s(x.action), disposition: s(x.disposition), gate: s(x.gate) }));
  const a = rec(p.approval);
  return {
    workflow_id: s(p.workflow_id),
    workflow_name: s(p.workflow_name),
    steps,
    approval: a ? { level: s(a.level), approver_role: s(a.approver_role), reasons: list(a.reasons) } : null,
  };
}

function failureText(v: unknown): string | null {
  const f = rec(v);
  if (!f) return null;
  const code = s(f.code) ?? s(f.failure_class);
  const msg = s(f.message) ?? s(f.detail);
  return [code, msg].filter(Boolean).join(": ") || "failed";
}

export function readOutcomes(steps: Record<string, unknown>[] | null | undefined): Map<string, StepOutcomeView> {
  const m = new Map<string, StepOutcomeView>();
  for (const raw of steps ?? []) {
    const x = rec(raw);
    if (!x || !s(x.step_id)) continue;
    m.set(x.step_id as string, {
      step_id: x.step_id as string,
      status: s(x.status) ?? "UNKNOWN",
      attempt: typeof x.attempt === "number" ? x.attempt : null,
      warnings: list(x.warnings),
      failure: failureText(x.failure),
    });
  }
  return m;
}

/** Holds and pending gates from a result, plus the failure (the reasons a run is held). */
export function heldReasons(e: Pick<BrainExecutionOut, "result" | "failure">): string[] {
  const r = rec(e.result) ?? {};
  const out = [...list(r.holds).map((h) => `Hold: ${h}`), ...list(r.gates_pending).map((g) => `Gate pending: ${g}`)];
  const stop = s(r.stop_reason) ?? s(r.reason);
  if (stop) out.push(`Stop reason: ${stop}`);
  const f = failureText(e.failure);
  if (f) out.push(`Failure: ${f}`);
  return out;
}

// ---- Final mission FM-6: "what is the AI doing" summary of one Central Brain execution ----
// Built only from fields the backend already records (plan steps, step views, status, approval, result holds). Output
// payloads are never rendered raw: only their top-level field names are listed. Amounts are not in this record, so
// budget is described by the cost reservation ids the steps carry (amounts live on Spend & Usage).

export interface StepActivity {
  step_id: string;
  role_id: string;
  capability_id: string | null;
  status: string;
  tools_used: string[];
  output_fields: string[];
  confidence: number | null;
  reservation_id: string | null;
  next_handoff: string | null;
  evidence_count: number;
}

export interface AiActivity {
  /** RUNNING: the step in progress (first planned step without a recorded outcome); otherwise null. */
  active: { step_id: string; role_id: string; capability_id: string | null; index: number; total: number } | null;
  completed: number;
  total: number;
  steps: StepActivity[];
  reservations: string[];
  approval: string;
  held: string[];
}

/** contracts.py ExecutionStatus: only these are in progress; every other status is terminal for the Brain. */
const IN_PROGRESS = new Set(["RECEIVED", "PLANNED", "RUNNING"]);

export function readActivity(e: Pick<BrainExecutionOut, "status" | "plan" | "steps" | "result" | "failure" | "approval_id">): AiActivity {
  const plan = readPlan(e.plan);
  const planned = plan?.steps ?? [];
  const steps: StepActivity[] = [];
  for (const raw of e.steps ?? []) {
    const x = rec(raw);
    if (!x || !s(x.step_id)) continue;
    const out = rec(x.output);
    steps.push({
      step_id: x.step_id as string,
      role_id: s(x.role_id) ?? "",
      capability_id: s(x.capability_id),
      status: s(x.status) ?? "UNKNOWN",
      tools_used: list(x.tools_used),
      output_fields: out ? Object.keys(out).slice(0, 12) : [],
      confidence: typeof x.confidence === "number" ? x.confidence : null,
      reservation_id: s(x.reservation_id),
      next_handoff: s(x.next_handoff),
      evidence_count: Array.isArray(x.evidence_ids) ? x.evidence_ids.length : 0,
    });
  }
  const done = new Set(steps.map((x) => x.step_id));
  const total = planned.length || steps.length;
  let active: AiActivity["active"] = null;
  const status = (e.status ?? "").toUpperCase();
  if (IN_PROGRESS.has(status)) {
    const i = planned.findIndex((p) => !done.has(p.step_id));
    if (i >= 0) active = { step_id: planned[i].step_id, role_id: planned[i].role_id, capability_id: planned[i].capability_id, index: i + 1, total };
  }
  const reservations = [...new Set(steps.map((x) => x.reservation_id).filter((x): x is string => !!x))];
  const a = plan?.approval;
  const approval = e.approval_id
    ? `Waiting on / decided in Approvals (approval ${e.approval_id.slice(0, 8)}…) by ${a?.approver_role ?? "a named approver"}, never the requester.`
    : a
      ? `Required before anything proceeds: ${a.level ?? "level not recorded"} by ${a.approver_role ?? "an approver"} (not yet requested).`
      : "No approval recorded for this execution.";
  return { active, completed: steps.filter((x) => x.status !== "FAILED").length, total, steps, reservations, approval, held: heldReasons(e) };
}
