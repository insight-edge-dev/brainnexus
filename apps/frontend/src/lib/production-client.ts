/**
 * Client for the Batch 9 lane 3 production-run API (/sandbox/v1/production/*). All request/response types are
 * generated. The untyped `Record` members of the contract (`ai`, `waiting_for`, stage `provenance` and `media`) are read
 * through the tolerant readers below: absent or unexpected values show "Not reported", never a guess.
 */
import type { ProductionAdvance, ProductionRunCreate, ProductionRunList, ProductionRunOut, ProductionRunSummary, ProductionStageModel, StageOut } from "../contracts/generated";
import { optionalGet, type Optional } from "./optional";
import { SandboxApiError, sandboxGet, sandboxPost } from "./sandbox-client";

export type { ProductionRunCreate, ProductionRunList, ProductionRunOut, ProductionRunSummary, ProductionStageModel, StageOut };
export type ProductionPipeline = ProductionRunCreate["pipeline"];
export const PRODUCTION_PIPELINES: ProductionPipeline[] = ["whatsapp", "shorts", "longform", "static", "carousel"];
/** The console offers only these AI modes; `real` is shown disabled (needs owner verification, billing approval, a human GO). */
export const CONSOLE_AI_MODES = ["mock", "deterministic"] as const satisfies readonly NonNullable<ProductionRunCreate["ai_mode"]>[];
export const REAL_MODE_REASON = "requires owner verification, billing approval and a human GO (see /providers)";

const RUN_ID = /^[A-Za-z0-9_.:-]{1,128}$/;
function rid(id: string): string {
  if (!RUN_ID.test(id)) throw new SandboxApiError("Invalid run identifier.", 400, "VALIDATION_FAILED", null, false);
  return encodeURIComponent(id);
}

export const productionApi = {
  stages: (): Promise<Optional<ProductionStageModel>> => optionalGet<ProductionStageModel>("production/stages", "production stage model"),
  list: (): Promise<Optional<ProductionRunList>> => optionalGet<ProductionRunList>("production/runs?limit=50", "production run"),
  get: (runId: string) => sandboxGet<ProductionRunOut>(`production/runs/${rid(runId)}`),
  start: (body: ProductionRunCreate, key: string) => {
    if (body.ai_mode === "real") return Promise.reject(new SandboxApiError(`Real AI mode ${REAL_MODE_REASON}.`, 400, "REAL_MODE_NOT_OFFERED", null, false));
    return sandboxPost<ProductionRunOut>("production/runs", body, key);
  },
  advance: (runId: string, key: string, body: ProductionAdvance = { observations: [] }) => sandboxPost<ProductionRunOut>(`production/runs/${rid(runId)}/advance`, body, key),
};

const str = (v: unknown): string | null => (typeof v === "string" && v ? v : null);

/** Provenance kind of a stage: deterministic | mock | real, else null (unknown). Only `real` is AI-generated. */
export function provenanceKind(s: Pick<StageOut, "provenance">): "deterministic" | "mock" | "real" | null {
  const k = s.provenance?.kind;
  return k === "deterministic" || k === "mock" || k === "real" ? k : null;
}

export function provenanceText(kind: ReturnType<typeof provenanceKind>): string {
  if (kind === "real") return "AI-generated (real provider)";
  if (kind === "mock") return "mock output (synthetic, not AI-generated)";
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
export function isAwaiting(status: ProductionRunOut["run_status"]): boolean {
  return status === "AWAITING_APPROVAL" || status === "AWAITING_EVIDENCE" || status === "AWAITING_REVIEW";
}
