/**
 * Mission 41 Lane E (operator-approved beyond RC4: OP-11, OP-13, OP-16): client and pure view helpers for the
 * real-provider benchmark (/sandbox/v1/benchmark/*). Request and response types are generated from the backend
 * contract; nothing here decides a verdict, an approval, a budget, a provider or a scope (the backend does).
 *
 * Honest display rules:
 * - a field the backend left out reads "not reported", never 0;
 * - an output is SYNTHETIC unless the backend itself reports synthetic=false;
 * - a QC pass is "pending human review" and human acceptance is always PENDING;
 * - publishing stays BLOCKED.
 *
 * The console starts MOCK runs only. A live run is human only: an interactive terminal (`./dev.sh benchmark run
 * --mode live`) after every activation record and approved cap exists, and the backend refuses it otherwise.
 */
import type {
  BenchmarkActivationPresence,
  BenchmarkDefinition,
  BenchmarkDeliverable,
  BenchmarkEvidenceOut,
  BenchmarkPlanOut,
  BenchmarkReadinessCount,
  BenchmarkReadinessOut,
  BenchmarkRunCreate,
  BenchmarkRunList,
  BenchmarkRunOut,
  BenchmarkRunSummary,
  MediaStatus,
} from "../contracts/generated";
import { mediaKind, type MediaKind } from "./creative-lab-client";
import { NOT_REPORTED } from "./reported";
import { SandboxApiError, sandboxGet, sandboxPost } from "./sandbox-client";

export type {
  BenchmarkActivationPresence,
  BenchmarkDefinition,
  BenchmarkEvidenceOut,
  BenchmarkPlanOut,
  BenchmarkReadinessCount,
  BenchmarkReadinessOut,
  BenchmarkRunList,
  BenchmarkRunOut,
  BenchmarkRunSummary,
};

export const LANE_E_LABEL = "Benchmark";
export const NOT_REPORTED_MOCK = "not reported (simulated AI service)";
export const RUN_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
export const STAGES = ["smoke", "full"] as const;
export type Stage = (typeof STAGES)[number];

/** What the console may send: a MOCK run (no live fields at all; the backend re-validates every field). */
export type MockRunBody = Pick<BenchmarkRunCreate, "brand_id" | "property_id" | "deliverables" | "samples" | "repair"> & { stage: Stage; scale: number };

const B = "benchmark";
const invalid = (what: string) => Promise.reject(new SandboxApiError(`Invalid ${what}.`, 400, "VALIDATION_FAILED", null, false));

export function mockRunBody(b: MockRunBody): BenchmarkRunCreate {
  const scale = Math.max(1, Math.min(4, Math.trunc(Number.isFinite(b.scale) ? b.scale : 1)));
  const body: BenchmarkRunCreate = { brand_id: b.brand_id, stage: b.stage, mode: "mock", scale };
  if (b.property_id) body.property_id = b.property_id;
  if (b.deliverables && b.deliverables.length) body.deliverables = [...b.deliverables];
  if (b.samples === false) body.samples = false;
  if (b.repair === false) body.repair = false;
  return body;
}

export const benchmarkApi = {
  definition: (f: typeof fetch = fetch) => sandboxGet<BenchmarkDefinition>(`${B}/definition`, f),
  plan: (stage: Stage, mode: "mock" | "live", f: typeof fetch = fetch) => sandboxGet<BenchmarkPlanOut>(`${B}/plan?stage=${stage}&mode=${mode}`, f),
  runs: (f: typeof fetch = fetch) => sandboxGet<BenchmarkRunList>(`${B}/runs?limit=50`, f),
  run: (runId: string, f: typeof fetch = fetch) => (RUN_ID.test(runId) ? sandboxGet<BenchmarkRunOut>(`${B}/runs/${runId}`, f) : invalid("run id")),
  evidence: (runId: string, f: typeof fetch = fetch) =>
    RUN_ID.test(runId) ? sandboxGet<BenchmarkEvidenceOut>(`${B}/runs/${runId}/evidence`, f) : invalid("run id"),
  readiness: (f: typeof fetch = fetch) => sandboxGet<BenchmarkReadinessOut>(`${B}/readiness`, f),
  /** A MOCK run (one Idempotency-Key per user intent: a double click cannot start it twice). */
  startMock: (b: MockRunBody, key: string, f: typeof fetch = fetch) =>
    b.brand_id ? sandboxPost<BenchmarkRunOut>(`${B}/runs`, mockRunBody(b), key, f) : invalid("brand"),
};

/* ---- small readers ------------------------------------------------------------------------------------------ */
type Obj = Record<string, unknown>;
const isObj = (v: unknown): v is Obj => !!v && typeof v === "object" && !Array.isArray(v);
const str = (v: unknown): string | null => (typeof v === "string" && v ? v : null);
const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);
const SHA = /^[0-9a-f]{64}$/;

/** Any reported value as text: strings as returned (the backend's "not reported ..." wording included), numbers as
 * numbers, objects summarised; absent → not reported (never 0). */
export function fieldText(v: unknown, max = 240): string {
  if (v === null || v === undefined || v === "") return NOT_REPORTED;
  if (typeof v === "string") return v.length > max ? `${v.slice(0, max - 1)}…` : v;
  if (typeof v === "number") return Number.isFinite(v) ? String(v) : NOT_REPORTED;
  if (typeof v === "boolean") return v ? "yes" : "no";
  if (Array.isArray(v)) return v.length ? `${v.length} item${v.length === 1 ? "" : "s"}` : "none";
  if (isObj(v)) {
    const parts = Object.entries(v)
      .filter(([, x]) => x !== null && x !== undefined && typeof x !== "object")
      .slice(0, 6)
      .map(([k, x]) => `${k}: ${String(x)}`);
    const s = parts.join(" · ") || `${Object.keys(v).length} field${Object.keys(v).length === 1 ? "" : "s"}`;
    return s.length > max ? `${s.slice(0, max - 1)}…` : s;
  }
  return NOT_REPORTED;
}

/** True when the value is a backend "not reported" text (shown muted, never as data). */
export function isNotReported(v: unknown): boolean {
  return v === null || v === undefined || (typeof v === "string" && /^not (reported|applicable)/.test(v));
}

export interface OriginView {
  synthetic: boolean;
  label: string;
  detail: string;
  media_status?: MediaStatus | null;
}

/** What the backend's one derivation says about each file of the run. */
function statusesOf(run: Pick<BenchmarkRunOut, "asset_statuses"> | null | undefined): Map<string, MediaStatus> {
  return new Map((run?.asset_statuses ?? []).map((a) => [a.sha256, a.media_status]));
}

/** Output origin. Only an explicit synthetic=false is real; an absent flag is never read as real. */
export function originView(synthetic: unknown, mode?: string | null, media_status?: MediaStatus | null): OriginView {
  if (synthetic === false)
    return {
      media_status,
      synthetic: false,
      label: "REAL provider output",
      detail: "Reported as real provider output: pending reconciliation review and independent human acceptance; never published from here.",
    };
  if (synthetic === true)
    return {
      media_status,
      synthetic: true,
      label: "SYNTHETIC",
      detail: mode === "live" ? "Test output inside a live run (a local step or a stand-in): never real evidence." : "Simulated AI service and local renderer: never real evidence, never publishable.",
    };
  return { media_status, synthetic: true, label: "SYNTHETIC", detail: `Origin ${NOT_REPORTED}: treated as test data (never as real output).` };
}

export type Tone = "ok" | "warn" | "bad" | "info" | "neutral";

/** Run status wording. PREPARED means outputs exist with human acceptance PENDING (never "done" or "accepted"). */
export function runStatusView(status: string | null | undefined): { tone: Tone; label: string; detail: string } {
  switch (status) {
    case "PREPARED":
      return { tone: "ok", label: "Prepared · human acceptance pending", detail: "Every step is recorded. Nothing is accepted, approved or published." };
    case "DENIED":
      return { tone: "bad", label: "Refused before any submission", detail: "The live preflight refused the run: nothing was submitted (network calls 0)." };
    case "HELD":
      return { tone: "warn", label: "Held", detail: "A sample halted (a refusal, a failure, or an uncertain charge awaiting reconciliation). It is never retried." };
    case "FAILED":
      return { tone: "bad", label: "Failed", detail: "An unexpected error ended the run; it is recorded, never hidden." };
    case "RUNNING":
    case "PLANNED":
    case "RECEIVED":
      return { tone: "info", label: status.charAt(0) + status.slice(1).toLowerCase(), detail: "The run is in progress (it runs synchronously in the request)." };
    case null:
    case undefined:
    case "":
      return { tone: "neutral", label: NOT_REPORTED, detail: "The system reported no status." };
    default:
      return { tone: "neutral", label: status.replace(/_/g, " "), detail: "A status this console does not recognise; shown as reported." };
  }
}

/* ---- samples (L1..L4) -------------------------------------------------------------------------------------- */
export interface Preview {
  sha: string;
  mime: string | null;
  kind: MediaKind;
}

export interface SampleRow {
  sampleId: string;
  op: string;
  providerId: string;
  status: string;
  reason: string | null;
  origin: OriginView;
  preview: Preview | null;
  assets: number | null;
  durationMs: number | null;
  validation: string;
  reconciliation: string | null;
}

function previewOf(sha: unknown, assets: unknown): Preview | null {
  const s = str(sha);
  if (!s || !SHA.test(s)) return null;
  const list = Array.isArray(assets) ? assets.filter(isObj) : [];
  const a = list.find((x) => x.sha256 === s);
  const mime = a ? str(a.mime_type) : null;
  return { sha: s, mime, kind: mediaKind(mime) };
}

export function sampleRows(run: Pick<BenchmarkRunOut, "samples" | "mode" | "asset_statuses"> | null | undefined): SampleRow[] {
  const raw = run && Array.isArray(run.samples) ? run.samples.filter(isObj) : [];
  const statuses = statusesOf(run);
  return raw.map((s) => {
    const assets = Array.isArray(s.assets) ? s.assets.filter(isObj) : null;
    const primary = str(s.primary_sha256) ?? (assets && assets.length ? str(assets[0].sha256) : null);
    const val = isObj(s.validation) ? str(s.validation.verdict) : null;
    return {
      sampleId: str(s.sample_id) ?? NOT_REPORTED,
      op: str(s.op) ?? NOT_REPORTED,
      providerId: str(s.provider_id) ?? NOT_REPORTED,
      status: str(s.status) ?? NOT_REPORTED,
      reason: str(s.reason),
      origin: originView(s.status === "SUCCEEDED" || s.status === "PRODUCED" || s.status === "PRODUCED_WITH_FLAGS" ? s.synthetic : true, run?.mode, statuses.get(primary ?? "")),
      preview: previewOf(primary, assets),
      assets: assets ? assets.length : null,
      durationMs: num(s.duration_ms),
      validation: val ?? NOT_REPORTED,
      reconciliation: str(s.reconciliation),
    };
  });
}

/* ---- deliverables (D01..D12) -------------------------------------------------------------------------------- */
export interface Criterion {
  key: string;
  label: string;
  weight: number | null;
  score: number | null;
  failed: boolean | null;
}

export interface DeliverableRow {
  deliverableId: string;
  title: string;
  category: string;
  formatKey: string;
  platform: string;
  aspect: string;
  stages: string[];
  inRun: boolean;
  status: string;
  verdict: string | null;
  score: number | null;
  passScore: number | null;
  reportId: string | null;
  origin: OriginView;
  preview: Preview | null;
  criteria: Criterion[];
  failedChecks: { checkId: string; severity: string; detail: string }[];
  mandatoryHolds: string[];
  /** Every file the run recorded for it, finished files and layers. */
  files: { role: string | null; sha256: string; mime_type: string | null; synthetic: boolean; media_status?: MediaStatus | null }[];
  productionRunId: string | null;
  contentId: string | null;
  contentStatus: string | null;
  heldStages: string[];
  repair: string | null;
  humanAcceptance: "PENDING";
  /** Why it was not finished, and the words that were written for it. */
  blocked: string | null;
  /** Put together after the run, from the files the run had bought. */
  finishedLater: boolean;
  words: PieceWords | null;
}

export interface PieceWords {
  title: string;
  hook: string | null;
  keyMessage: string | null;
  points: { heading: string | null; text: string }[];
  closing: string | null;
  notice: string | null;
  pictures: string[];
}

function wordsOf(v: unknown): PieceWords | null {
  if (!isObj(v) || !str(v.title)) return null;
  return {
    title: str(v.title) as string,
    hook: str(v.hook),
    keyMessage: str(v.key_message),
    points: (Array.isArray(v.points) ? v.points.filter(isObj) : []).map((x) => ({ heading: str(x.heading), text: str(x.text) ?? "" })),
    closing: str(v.closing),
    notice: str(v.notice),
    pictures: (Array.isArray(v.pictures) ? v.pictures : []).flatMap((x) => (str(x) ? [str(x) as string] : [])),
  };
}

function criteriaOf(v: unknown): Criterion[] {
  return (Array.isArray(v) ? v.filter(isObj) : []).map((c) => ({
    key: str(c.key) ?? NOT_REPORTED,
    label: str(c.label) ?? str(c.key) ?? NOT_REPORTED,
    weight: num(c.weight),
    score: num(c.score),
    failed: typeof c.failed === "boolean" ? c.failed : null,
  }));
}

/**
 * One row per deliverable of the definition (all twelve), merged with the run's recorded step when the run produced
 * it. A deliverable outside the run reads "not in this run"; a missing field reads "not reported".
 */
export function deliverableRows(def: Pick<BenchmarkDefinition, "deliverables"> | null | undefined, run: Pick<BenchmarkRunOut, "deliverables" | "mode" | "stage" | "asset_statuses"> | null | undefined): DeliverableRow[] {
  const defs: BenchmarkDeliverable[] = def && Array.isArray(def.deliverables) ? def.deliverables : [];
  const steps = new Map<string, Obj>();
  const statuses = statusesOf(run);
  for (const s of run && Array.isArray(run.deliverables) ? run.deliverables.filter(isObj) : []) {
    const id = str(s.deliverable_id);
    if (id) steps.set(id, s);
  }
  return defs.map((d) => {
    const s = steps.get(d.deliverable_id);
    const content = s && isObj(s.content) ? s.content : null;
    const repair = s && isObj(s.repair) ? s.repair : null;
    const held = content && Array.isArray(content.held_stages) ? content.held_stages.filter(isObj) : [];
    return {
      deliverableId: d.deliverable_id,
      title: (s ? str(s.title) : null) ?? d.title,
      category: d.category,
      formatKey: d.format_key,
      platform: d.platform,
      aspect: d.aspect,
      stages: [...d.stages],
      inRun: !!s,
      status: s ? (str(s.status) ?? NOT_REPORTED) : run ? "not in this run" : "no run selected",
      verdict: s ? str(s.verdict) : null,
      score: s ? num(s.score) : null,
      passScore: s ? num(s.pass_score) : null,
      reportId: s ? str(s.report_id) : null,
      origin: originView(s ? s.synthetic : true, run?.mode, statuses.get(str(s?.primary_sha256) ?? "")),
      preview: s ? previewOf(s.primary_sha256, s.assets) : null,
      criteria: s ? criteriaOf(s.criteria) : [],
      failedChecks: (s && Array.isArray(s.failed_checks) ? s.failed_checks.filter(isObj) : []).map((c) => ({
        checkId: str(c.check_id) ?? NOT_REPORTED,
        severity: str(c.severity) ?? NOT_REPORTED,
        detail: str(c.detail) ?? "",
      })),
      mandatoryHolds: s && Array.isArray(s.mandatory_holds) ? s.mandatory_holds.map((x) => (typeof x === "string" ? x : JSON.stringify(x))) : [],
      files: (s && Array.isArray(s.assets) ? s.assets.filter(isObj) : []).flatMap((a) => {
        const sha = str(a.sha256);
        return sha && SHA.test(sha) ? [{ role: str(a.role), sha256: sha, mime_type: str(a.mime_type), synthetic: a.synthetic !== false, media_status: statuses.get(sha) ?? null }] : [];
      }),
      productionRunId: content ? str(content.production_run_id) : null,
      contentId: content ? str(content.content_id) : null,
      contentStatus: content ? (str(content.run_status) ?? str(content.status)) : null,
      heldStages: held.map((h) => `${String(h.index ?? "?")}: ${str(h.status) ?? NOT_REPORTED}${str(h.reason) ? ` (${str(h.reason)})` : ""}`),
      repair: repair ? (num(repair.attempts_used) !== null ? `${num(repair.attempts_used)} of ${num(repair.max_attempts) ?? NOT_REPORTED} attempt(s)` : `repair ${str(repair.status) ?? NOT_REPORTED}`) : null,
      humanAcceptance: "PENDING",
      blocked: s && s.status === "BLOCKED" ? (str(s.message) ?? str(s.error_code)) : null,
      finishedLater: !!s && s.finished_after_run === true,
      words: s ? wordsOf(s.words) : null,
    };
  });
}

/* ---- evidence ------------------------------------------------------------------------------------------------ */
export const EVIDENCE_FIELDS: { key: string; label: string }[] = [
  { key: "content_identity", label: "Content identity" },
  { key: "client", label: "Client / brand" },
  { key: "research_evidence", label: "Research evidence" },
  { key: "creative_brief", label: "Creative brief" },
  { key: "provider", label: "Provider / model" },
  { key: "generation_status", label: "Generation status" },
  { key: "provider_request_id", label: "Provider request id" },
  { key: "provider_job_id", label: "Provider job id" },
  { key: "usage", label: "Usage" },
  { key: "reconciled_cost", label: "Reconciled cost" },
  { key: "asset_sha256", label: "Asset hash" },
  { key: "cloudinary_asset_id", label: "Cloudinary asset id" },
  { key: "technical_validation", label: "Technical validation" },
  { key: "quality_assessment", label: "Quality assessment" },
  { key: "revision_history", label: "Revision history" },
  { key: "dashboard_preview", label: "Dashboard preview" },
  { key: "human_acceptance", label: "Human acceptance" },
];

export interface EvidenceField {
  key: string;
  label: string;
  text: string;
  notReported: boolean;
}

/** The evidence record of one item (sample or deliverable) as label → text; human acceptance is always PENDING. */
export function evidenceFields(ev: Pick<BenchmarkEvidenceOut, "items"> | null | undefined, itemId: string): EvidenceField[] | null {
  const item = ev && Array.isArray(ev.items) ? ev.items.filter(isObj).find((i) => i.item_id === itemId) : undefined;
  if (!item) return null;
  return EVIDENCE_FIELDS.map(({ key, label }) => {
    const v = key === "human_acceptance" ? "PENDING" : item[key];
    let text = fieldText(v);
    if (key === "dashboard_preview" && isObj(v)) text = v.available === true ? `available (${str(v.mime_type) ?? `type ${NOT_REPORTED}`}) through the authorized media proxy` : `not available: ${str(v.reason) ?? NOT_REPORTED}`;
    if (key === "revision_history" && Array.isArray(v)) text = v.length ? `${v.length} QC report${v.length === 1 ? "" : "s"} (append-only)` : "none";
    if (key === "client" && isObj(v)) text = `${str(v.client_name) ?? str(v.tenant_id) ?? NOT_REPORTED} · ${str(v.brand_name) ?? str(v.brand_id) ?? NOT_REPORTED}`;
    if (key === "content_identity" && isObj(v)) text = `${str(v.content_id) ?? NOT_REPORTED} · ${str(v.status) ?? `status ${NOT_REPORTED}`}`;
    return { key, label, text, notReported: isNotReported(v) };
  });
}

/* ---- plan (maximum cost per operation) ---------------------------------------------------------------------- */
export interface CostRow {
  item: string;
  step: string;
  providerId: string;
  label: string;
  maxUsd: string;
  derivation: string;
}

/** A decimal amount as the backend sends it: a string such as "3.0000" (costs.usd) or a number. */
const amount = (v: unknown): number | null =>
  typeof v === "string" && /^\d+(\.\d+)?$/.test(v.trim()) ? Number(v.trim()) : num(v);

export function usdRange(low: unknown, high: unknown): string {
  const lo = amount(low);
  const hi = amount(high);
  if (lo === null && hi === null) return NOT_REPORTED;
  const f = (n: number) => `USD ${n.toFixed(n < 1 ? 3 : 2)}`;
  if (lo !== null && hi !== null && lo !== hi) return `${f(lo)}–${f(hi).replace("USD ", "")}`;
  return f((hi ?? lo) as number);
}

export function costRows(plan: Pick<BenchmarkPlanOut, "lines"> | null | undefined): CostRow[] {
  return (plan && Array.isArray(plan.lines) ? plan.lines.filter(isObj) : []).map((l) => ({
    item: str(l.item) ?? NOT_REPORTED,
    step: str(l.step) ?? NOT_REPORTED,
    providerId: str(l.provider_id) ?? "local",
    label: str(l.label) ?? NOT_REPORTED,
    maxUsd: str(l.label) === "PENDING_OWNER" ? "PENDING_OWNER" : str(l.label) === "NONE" ? "none (local work)" : usdRange(l.max_usd_low ?? null, l.max_usd_high ?? l.max_usd),
    derivation: str(l.derivation) ?? NOT_REPORTED,
  }));
}

/** The stage's planned uploads against the Cloudinary GO's request ceiling (each stored object is one upload request).
 *  Null when the plan's media store is not Cloudinary; a missing figure reads "not reported", never 0. */
export function storeUploadsText(plan: Pick<BenchmarkPlanOut, "store_uploads"> | null | undefined): string | null {
  const s = plan?.store_uploads;
  if (!isObj(s)) return null;
  const n = num(s.planned_uploads);
  const max = num(s.go_max_requests);
  if (n === null) return `planned uploads ${NOT_REPORTED} (${str(s.basis) ?? "no live definition"})`;
  const fit = s.fits_one_go === true ? "fits one GO" : s.fits_one_go === false ? "does NOT fit one GO: refused before any provider is paid" : `fit ${NOT_REPORTED}`;
  return `${n} planned uploads, one Cloudinary GO request each; one GO allows ${max ?? NOT_REPORTED} · ${fit}`;
}

/* ---- readiness matrix ---------------------------------------------------------------------------------------- */
export interface MatrixCell {
  check: string;
  label: string;
  status: string;
  tone: Tone;
  detail: string;
  source: string | null;
}

export function readinessTone(status: string | null | undefined): Tone {
  switch (status) {
    case "READY":
      return "ok";
    case "IMPLEMENTED":
      return "info";
    case "PENDING_OWNER":
      return "warn";
    case "HELD":
    case "MISSING":
      return "bad";
    default:
      return "neutral";
  }
}

/** The matrix's check columns in the backend's order (id + label). */
export function matrixChecks(r: Pick<BenchmarkReadinessOut, "checks"> | null | undefined): { check: string; label: string }[] {
  return (r && Array.isArray(r.checks) ? r.checks.filter(isObj) : []).map((c) => {
    const check = str(c.check) ?? NOT_REPORTED;
    return { check, label: str(c.label) ?? check };
  });
}

export function matrixRows(r: Pick<BenchmarkReadinessOut, "rows" | "checks"> | null | undefined): { providerId: string; cells: MatrixCell[] }[] {
  const checks = matrixChecks(r);
  return (r && Array.isArray(r.rows) ? r.rows.filter(isObj) : []).map((row) => {
    const raw = Array.isArray(row.cells) ? row.cells.filter(isObj) : [];
    const byCheck = new Map(raw.map((c) => [str(c.check) ?? "", c] as const));
    const order = checks.length ? checks : raw.map((c) => ({ check: str(c.check) ?? NOT_REPORTED, label: str(c.label) ?? NOT_REPORTED }));
    return {
      providerId: str(row.provider_id) ?? NOT_REPORTED,
      cells: order.map(({ check, label }) => {
        const c = byCheck.get(check);
        const status = c ? (str(c.status) ?? NOT_REPORTED) : NOT_REPORTED;
        return { check, label, status, tone: readinessTone(status), detail: c ? (str(c.detail) ?? "") : NOT_REPORTED, source: c ? str(c.source) : null };
      }),
    };
  });
}

const KINDS = [
  ["owner_verify", "OWNER_VERIFY"],
  ["provider_approve", "PROVIDER_APPROVE"],
  ["billing_approve", "BILLING_APPROVE"],
  ["go", "GO"],
] as const;

/** Activation records as presence only (OWNER_VERIFY / PROVIDER_APPROVE / BILLING_APPROVE / GO); absent → not reported.
 * A record that is present is still re-checked by the gateway on every request. */
export function activationText(rec: BenchmarkActivationPresence | null | undefined): string {
  if (!rec) return NOT_REPORTED;
  const have = KINDS.filter(([k]) => rec[k] === true).map(([, n]) => n);
  const miss = KINDS.filter(([k]) => rec[k] !== true).map(([, n]) => n);
  if (!miss.length) return "all four records present (presence only; the gateway re-checks every request)";
  return have.length ? `present: ${have.join(", ")}; missing: ${miss.join(", ")}` : `none recorded (missing: ${miss.join(", ")})`;
}

/** The matrix status counts as returned (a status the backend left out reads not reported, never 0). */
export function countOf(counts: readonly BenchmarkReadinessCount[] | null | undefined, status: string): string {
  const c = (counts ?? []).find((x) => x.status === status);
  return c && Number.isFinite(c.count) ? String(c.count) : NOT_REPORTED;
}
