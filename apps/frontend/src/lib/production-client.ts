/**
 * Client for the Batch 9 lane 3 production-run API (/sandbox/v1/production/*). All request/response types are
 * generated. The untyped `Record` members of the contract (`ai`, `waiting_for`, stage `provenance` and `media`) are read
 * through the tolerant readers below: absent or unexpected values show "Not reported", never a guess.
 */
import type { ProductionAdvance, ProductionRecoveryOut, ProductionRecoveryRequest, ProductionRunActivity, ProductionRunCreate, ProductionRunList, ProductionRunOut, ProductionRunSummary, ProductionStageModel, StageOut } from "../contracts/generated";
import { optionalGet, type Optional } from "./optional";
import { SandboxApiError, sandboxGet, sandboxPost } from "./sandbox-client";

export type { ProductionRecoveryOut, ProductionRecoveryRequest, ProductionRunActivity, ProductionRunCreate, ProductionRunList, ProductionRunOut, ProductionRunSummary, ProductionStageModel, StageOut };
export type ProductionPipeline = ProductionRunCreate["pipeline"];
export const PRODUCTION_PIPELINES: ProductionPipeline[] = ["whatsapp", "shorts", "longform", "static", "carousel"];
/** This page starts only these AI modes; a real piece is started and confirmed under "Create content" (`m45/RealRun`). */
export const CONSOLE_AI_MODES = ["mock", "deterministic"] as const satisfies readonly NonNullable<ProductionRunCreate["ai_mode"]>[];
export const REAL_MODE_REASON = "is started under Create content, where a person confirms its highest cost; the money is allowed under Spending approvals";

const RUN_ID = /^[A-Za-z0-9_.:-]{1,128}$/;
function rid(id: string): string {
  if (!RUN_ID.test(id)) throw new SandboxApiError("no run has this identifier", 404, "NOT_FOUND", null, false);
  return encodeURIComponent(id);
}

/** The newest runs this page lists; all of them are on /executions. */
export const RUNS_SHOWN = 50;

export const productionApi = {
  stages: (): Promise<Optional<ProductionStageModel>> => optionalGet<ProductionStageModel>("production/stages", "production stage model"),
  list: (): Promise<Optional<ProductionRunList>> => optionalGet<ProductionRunList>(`production/runs?limit=${RUNS_SHOWN}`, "production run"),
  get: (runId: string) => sandboxGet<ProductionRunOut>(`production/runs/${rid(runId)}`),
  start: (body: ProductionRunCreate, key: string) => {
    if (body.ai_mode === "real") return Promise.reject(new SandboxApiError(`A real piece ${REAL_MODE_REASON}.`, 400, "REAL_MODE_NOT_OFFERED", null, false));
    return sandboxPost<ProductionRunOut>("production/runs", body, key);
  },
  advance: (runId: string, key: string, body: ProductionAdvance = { observations: [] }) => sandboxPost<ProductionRunOut>(`production/runs/${rid(runId)}/advance`, body, key),
  /** Final mission (fm-3): W24 recovery assessment of a FAILED/HELD run; requester only; nothing is resumed here. */
  recover: (runId: string, body: ProductionRecoveryRequest, key: string) => sandboxPost<ProductionRecoveryOut>(`production/runs/${rid(runId)}/recovery`, body, key),
};

/** Stage provenance origin / answer_source as recorded (null = not reported). */
export function provenanceOrigin(s: Pick<StageOut, "provenance">): { origin: string | null; answer_source: string | null; ai_generated: boolean } {
  const p = s.provenance ?? {};
  return { origin: str(p.origin), answer_source: str(p.answer_source), ai_generated: p.ai_generated === true };
}

export const RECOVERY_TRIGGERS: NonNullable<ProductionRecoveryRequest["trigger"]>[] = ["worker_failure", "lost_heartbeat", "timeout", "connector_error", "service_restart", "corrupted_job", "storage_failure"];
export const RECOVERY_ACTIONS: NonNullable<ProductionRecoveryRequest["requested_action"]>[] = ["assess", "resume", "rollback"];

/** Why the Recovery action is unavailable (null = the backend may accept it). Mirrors production_b9c.recover. */
export function recoveryBlock(run: Pick<ProductionRunOut, "status" | "requested_by" | "activity">, actorId: string | null, offline: boolean): string | null {
  if (offline) return "Offline Demo Mode: recovery needs the system";
  if (run.status !== "FAILED" && run.status !== "HELD") return `Only a FAILED or HELD run can be repaired (this run is ${run.status})`;
  if (actorId && actorId !== run.requested_by) return `Only the requester (${run.requested_by}) can ask for recovery (NOT_RUN_REQUESTER)`;
  if (!run.activity?.recovery_endpoint) return "The run has no generation execution to recover (NO_RECOVERY_SUBJECT: it stopped before stage 5)";
  return null;
}

const str = (v: unknown): string | null => (typeof v === "string" && v ? v : null);

/** Provenance kind of a stage: deterministic | mock | real, else null (unknown). Only `real` is AI-generated. */
export function provenanceKind(s: Pick<StageOut, "provenance">): "deterministic" | "mock" | "real" | null {
  const k = s.provenance?.kind;
  return k === "deterministic" || k === "mock" || k === "real" ? k : null;
}

export function provenanceText(kind: ReturnType<typeof provenanceKind>): string {
  if (kind === "real") return "AI-generated (real provider)";
  if (kind === "mock") return "simulated output (test data, not AI-generated)";
  if (kind === "deterministic") return "deterministic code (not AI-generated)";
  return "not reported";
}

export interface WaitingFor {
  stage: string | null;
  approval_id: string | null;
  reason: string | null;
}
export function readWaiting(w: ProductionRunOut["waiting_for"]): WaitingFor | null {
  if (!w || typeof w !== "object") return null;
  return { stage: str(w.stage), approval_id: str(w.approval_id), reason: str(w.reason) };
}

export interface AiInfo {
  requested: string | null;
  effective: string | null;
  refusals: string[];
}
export function readAi(ai: ProductionRunOut["ai"]): AiInfo {
  const r = ai?.real_gate_refusals;
  const refusals = Array.isArray(r) ? r.map((x) => (typeof x === "string" ? x : JSON.stringify(x))) : [];
  return { requested: str(ai?.requested_mode), effective: str(ai?.effective_mode), refusals };
}

export interface StageMedia {
  sha: string;
  mime: string | null;
  publish: string | null;
}
export function readMedia(s: Pick<StageOut, "media">): StageMedia[] {
  const out: StageMedia[] = [];
  for (const m of s.media ?? []) {
    const sha = str(m.asset_sha256) ?? str(m.sha256);
    if (sha && /^[0-9a-f]{64}$/.test(sha)) out.push({ sha, mime: str(m.mime_type) ?? str(m.mime), publish: str(m.publish) });
  }
  return out;
}

/** A run waits on the requester's action (approval decision elsewhere, evidence or review); the backend decides. */
export const isWorking = (status: string): boolean => status === "QUEUED" || status === "RUNNING";

export function isAwaiting(status: ProductionRunOut["run_status"]): boolean {
  return status === "AWAITING_APPROVAL" || status === "AWAITING_EVIDENCE" || status === "AWAITING_REVIEW";
}
