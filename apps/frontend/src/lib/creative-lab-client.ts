/**
 * Mission 41 Lane C (operator-approved beyond RC4: OP-07, OP-11, OP-13, OP-16): client and pure view helpers for the
 * creative production lab (/sandbox/v1/creative/lab/*). Request and response types are generated from the backend
 * contract; nothing here decides a verdict, an approval, a budget or a scope (the backend does).
 *
 * Honest display rules: a field the backend left out reads "not reported"; every output is SYNTHETIC unless the backend
 * itself reports otherwise (only a production made from recorded provider media can be); a QC pass is
 * "pending human review", never accepted; publishing stays BLOCKED.
 */
import type {
  CreativeLabBatchBody,
  CreativeLabBatchOut,
  CreativeLabBriefList,
  CreativeLabBriefOut,
  CreativeLabBriefSummary,
  CreativeLabCopy,
  CreativeLabDnaAnalyzeOut,
  CreativeLabDnaLibrary,
  CreativeLabFormatsOut,
  CreativeLabItem,
  CreativeLabProductionBody,
  CreativeLabProductionOut,
  CreativeLabProviderAsset,
  CreativeLabProviderMedia,
  CreativeLabProviderMediaList,
  CreativeLabQcList,
  CreativeLabQcOut,
  CreativeLabQcSummary,
  CreativeLabRepairOut,
  CreativeQcCheck,
  CreativeQcReport,
  DataRequest,
  DataRow,
  DataSource,
  MediaRightsBody,
  MediaRightsResponse,
} from "../contracts/generated";
import { INLINE_AUDIO_TYPES, INLINE_IMAGE_TYPES, INLINE_VIDEO_TYPES } from "./creative-client";
import { humanize } from "./format";
import { NOT_REPORTED } from "./reported";
import { SandboxApiError, sandboxGet, sandboxPost } from "./sandbox-client";

export type {
  CreativeLabBatchOut,
  CreativeLabBriefList,
  CreativeLabBriefOut,
  CreativeLabBriefSummary,
  CreativeLabDnaAnalyzeOut,
  CreativeLabDnaLibrary,
  CreativeLabFormatsOut,
  CreativeLabItem,
  CreativeLabProductionOut,
  CreativeLabProviderAsset,
  CreativeLabProviderMediaList,
  CreativeLabQcList,
  CreativeLabQcOut,
  CreativeLabQcSummary,
  CreativeLabRepairOut,
  CreativeQcCheck,
  CreativeQcReport,
};

export const LANE_C_LABEL = "Creative production";
export const BRIEF_ID = /^bf-[0-9a-f]{16}$/;
export const REPORT_ID = /^qc-[0-9a-f]{16}$/;
export const ASPECTS = ["1:1", "4:5", "9:16", "16:9"] as const;
export type Aspect = (typeof ASPECTS)[number];
export const VERDICTS = ["QC_PASSED_PENDING_HUMAN_REVIEW", "REPAIR_REQUIRED", "HELD"] as const;
export type Verdict = (typeof VERDICTS)[number];

const LAB = "creative/lab";
const q = (brandId: string) => `brand_id=${encodeURIComponent(brandId)}`;
const invalid = (what: string) => Promise.reject(new SandboxApiError(`Invalid ${what}.`, 400, "VALIDATION_FAILED", null, false));

export const creativeLabApi = {
  formats: (f: typeof fetch = fetch) => sandboxGet<CreativeLabFormatsOut>(`${LAB}/formats`, f),
  briefs: (brandId: string, f: typeof fetch = fetch) => sandboxGet<CreativeLabBriefList>(`${LAB}/briefs?${q(brandId)}&limit=200`, f),
  brief: (brandId: string, briefId: string, f: typeof fetch = fetch) =>
    BRIEF_ID.test(briefId) ? sandboxGet<CreativeLabBriefOut>(`${LAB}/briefs/${briefId}?${q(brandId)}`, f) : invalid("brief id"),
  /** One batch of structured briefs; the Idempotency-Key is one per user intent (a double click cannot repeat it). */
  createBatch: (body: CreativeLabBatchBody, key: string, f: typeof fetch = fetch) => sandboxPost<CreativeLabBatchOut>(`${LAB}/briefs`, body, key, f),
  /** Stored provider media of the brand that a production may use (nothing is generated or paid for). */
  providerMedia: (brandId: string, f: typeof fetch = fetch) => sandboxGet<CreativeLabProviderMediaList>(`${LAB}/provider-media?${q(brandId)}`, f),
  /** A human approver's rights decision on one stored provider asset (append-only; the backend decides who may). */
  decideRights: (sha: string, body: MediaRightsBody, key: string, f: typeof fetch = fetch) =>
    SHA.test(sha) ? sandboxPost<MediaRightsResponse>(`creative/assets/${sha}/rights`, body, key, f) : invalid("asset hash"),
  produce: (body: CreativeLabProductionBody, key: string, f: typeof fetch = fetch) =>
    BRIEF_ID.test(body.brief_id) ? sandboxPost<CreativeLabProductionOut>(`${LAB}/productions`, body, key, f) : invalid("brief id"),
  qcList: (brandId: string, opts: { briefId?: string; verdict?: Verdict } = {}, f: typeof fetch = fetch) => {
    if (opts.briefId && !BRIEF_ID.test(opts.briefId)) return invalid("brief id");
    const extra = `${opts.briefId ? `&brief_id=${opts.briefId}` : ""}${opts.verdict ? `&verdict=${opts.verdict}` : ""}`;
    return sandboxGet<CreativeLabQcList>(`${LAB}/qc?${q(brandId)}&limit=200${extra}`, f);
  },
  qc: (brandId: string, reportId: string, f: typeof fetch = fetch) =>
    REPORT_ID.test(reportId) ? sandboxGet<CreativeLabQcOut>(`${LAB}/qc/${reportId}?${q(brandId)}`, f) : invalid("report id"),
  /** Bounded, component-first repair of a REPAIR_REQUIRED report (the backend enforces the per-item limits). */
  repair: (brandId: string, reportId: string, key: string, f: typeof fetch = fetch) =>
    REPORT_ID.test(reportId)
      ? sandboxPost<CreativeLabRepairOut>(`${LAB}/qc/${reportId}/repair`, { brand_id: brandId, ai_advisory: true }, key, f)
      : invalid("report id"),
  dna: (brandId: string, f: typeof fetch = fetch) => sandboxGet<CreativeLabDnaLibrary>(`${LAB}/dna?${q(brandId)}`, f),
  dnaAnalyze: (brandId: string, limit: number, key: string, f: typeof fetch = fetch) =>
    sandboxPost<CreativeLabDnaAnalyzeOut>(`${LAB}/dna/analyze`, { brand_id: brandId, limit: Math.max(1, Math.min(200, Math.trunc(limit))) }, key, f),
};

/** A detail that may have nothing to load yet (no brand or no selection): never shown as an empty record. */
export type Maybe<T> = { some: true; d: T } | { some: false };
export function maybe<T>(load: (() => Promise<T>) | null): Promise<Maybe<T>> {
  return load ? load().then((d): Maybe<T> => ({ some: true, d })) : Promise.resolve<Maybe<T>>({ some: false });
}

/* ---- verdicts ---------------------------------------------------------------------------------------------- */
export type Tone = "ok" | "warn" | "bad" | "info" | "neutral";
export interface VerdictView {
  tone: Tone;
  label: string;
  detail: string;
}

/** Deterministic wording per backend verdict. A pass is never "accepted": human acceptance is a separate step. */
export function verdictView(v: string | null | undefined): VerdictView {
  switch (v) {
    case "QC_PASSED_PENDING_HUMAN_REVIEW":
      return {
        tone: "ok",
        label: "QC passed · pending human review",
        detail: "Every fixed check passed. A named person still has to accept the piece; until then it cannot be published.",
      };
    case "REPAIR_REQUIRED":
      return { tone: "warn", label: "Repair required", detail: "Some checks failed that a repair can correct. Only the failing part is made again, a limited number of times." };
    case "HELD":
      return {
        tone: "bad",
        label: "Held",
        detail: "It waits for a person: a check that must pass failed, a fault cannot be repaired, the repairs are used up, or the quality stayed too low.",
      };
    case null:
    case undefined:
    case "":
      return { tone: "neutral", label: NOT_REPORTED, detail: "The system reported no verdict." };
    default:
      return { tone: "neutral", label: v.replace(/_/g, " "), detail: "A verdict this console does not recognise; shown as reported." };
  }
}

export function toneBadge(t: Tone): string {
  return t === "ok" ? "badge-ok" : t === "warn" ? "badge-warn" : t === "bad" ? "badge-bad" : t === "info" ? "badge-info" : "badge-neutral";
}

/** A score out of 100 as reported; absent → not reported (never 0). */
export function scoreText(score: number | null | undefined): string {
  return typeof score === "number" && Number.isFinite(score) ? `${Number.isInteger(score) ? score : score.toFixed(1)} / 100` : NOT_REPORTED;
}

/** The score of a finished piece. Of a test fixture only the layout is scored: that is never a quality for publication. */
export function pieceScore(score: number | null | undefined, fixture: boolean): string {
  return fixture ? "not applicable (test fixture, never publishable)" : scoreText(score);
}

/** The repair action is offered only for the latest REPAIR_REQUIRED report of an item (the backend re-checks both). */
export function repairOffered(out: Pick<CreativeLabQcOut, "latest_for_brief"> & { qc: Pick<CreativeQcReport, "verdict"> }): boolean {
  return out.qc.verdict === "REPAIR_REQUIRED" && out.latest_for_brief === true;
}

const SEVERITY_RANK: Record<string, number> = { blocker: 0, major: 1, minor: 2, info: 3 };

/** Failing checks first (blocker → info), then passing ones; stable within a group. */
export function orderedChecks(checks: readonly CreativeQcCheck[]): CreativeQcCheck[] {
  return checks
    .map((c, i) => ({ c, i }))
    .sort((a, b) => Number(a.c.passed) - Number(b.c.passed) || (SEVERITY_RANK[a.c.severity] ?? 9) - (SEVERITY_RANK[b.c.severity] ?? 9) || a.i - b.i)
    .map((x) => x.c);
}

/** Output origin. Only a backend that reports synthetic=false on the report AND the production could show REAL;
 * this lane never does (mock provider only, no real receipt), and an absent flag is never read as real. */
export function originView(qc: Pick<CreativeQcReport, "synthetic" | "output_origin">, production: Record<string, unknown> | null | undefined): { synthetic: boolean; text: string } {
  const prodSynthetic = production ? production.synthetic : undefined;
  if (qc.synthetic === false && prodSynthetic === false && qc.output_origin !== "synthetic_sandbox")
    return { synthetic: false, text: "Made from recorded AI provider media (each input has a provider request on record). Rights need a human decision before any use." };
  if (qc.synthetic === undefined && prodSynthetic === undefined) return { synthetic: true, text: `Origin ${NOT_REPORTED}: treated as test data (never as real output).` };
  return { synthetic: true, text: "TEST DATA (simulated AI service); not real AI output and not for publishing." };
}

/* ---- production outputs ------------------------------------------------------------------------------------- */
const isObj = (v: unknown): v is Record<string, unknown> => !!v && typeof v === "object" && !Array.isArray(v);
const str = (v: unknown): string | null => (typeof v === "string" && v ? v : null);
const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);
const SHA = /^[0-9a-f]{64}$/;

export type MediaKind = "image" | "video" | "audio" | "file";
export interface OutputAsset {
  role: string;
  sha: string;
  mime: string | null;
  kind: MediaKind;
  unitId: string | null;
  aspect: string | null;
  width: number | null;
  height: number | null;
  durationMs: number | null;
  reused: boolean;
  /** False only when the backend reports it: an output made from recorded provider media. */
  synthetic: boolean;
}

export function mediaKind(mime: string | null | undefined): MediaKind {
  const m = (mime ?? "").toLowerCase();
  if (INLINE_IMAGE_TYPES.has(m)) return "image";
  if (INLINE_VIDEO_TYPES.has(m)) return "video";
  if (INLINE_AUDIO_TYPES.has(m)) return "audio";
  return "file";
}

/** Every stored output the production reports (deduplicated by role + hash), in the order the backend listed them. */
export function productionAssets(production: Record<string, unknown> | null | undefined): OutputAsset[] {
  const raw = production && Array.isArray(production.assets) ? production.assets : [];
  const seen = new Set<string>();
  const out: OutputAsset[] = [];
  for (const a of raw) {
    if (!isObj(a)) continue;
    const sha = str(a.asset_sha256);
    const role = str(a.role);
    if (!sha || !SHA.test(sha) || !role || seen.has(`${role}|${sha}`)) continue;
    seen.add(`${role}|${sha}`);
    const mime = str(a.mime_type);
    out.push({
      role,
      sha,
      mime,
      kind: mediaKind(mime),
      unitId: str(a.unit_id),
      aspect: str(a.aspect),
      width: num(a.width),
      height: num(a.height),
      durationMs: num(a.duration_ms),
      reused: a.reused === true,
      synthetic: a.synthetic !== false,
    });
  }
  return out;
}

const DELIVERABLE = new Set(["static", "slide", "thumbnail", "video"]);
const SUPPORTING = new Set(["poster", "scene_keyframe", "preview", "audio_mix"]);

/** Deliverables (statics, slides, thumbnails, final video), supporting media (poster, scene key frames, low-res preview,
 * audio mix), component layers, and stored records (manifest, storyboard, captions, script). */
export function groupAssets(assets: readonly OutputAsset[]): { deliverables: OutputAsset[]; supporting: OutputAsset[]; layers: OutputAsset[]; records: OutputAsset[] } {
  const g = { deliverables: [] as OutputAsset[], supporting: [] as OutputAsset[], layers: [] as OutputAsset[], records: [] as OutputAsset[] };
  for (const a of assets) {
    if (DELIVERABLE.has(a.role)) g.deliverables.push(a);
    else if (SUPPORTING.has(a.role)) g.supporting.push(a);
    else if (a.role.startsWith("layer:")) g.layers.push(a);
    else g.records.push(a);
  }
  return g;
}

export interface PageView {
  pageId: string;
  unitId: string | null;
  role: string | null;
  aspect: string | null;
  frame: string;
  layoutFamily: string | null;
  composition: string | null;
  sha: string | null;
  layers: { name: string; sha: string; rendered: boolean }[];
  validation: string;
  violations: string[];
}

function validationOf(v: unknown): { verdict: string; violations: string[] } {
  if (!isObj(v)) return { verdict: NOT_REPORTED, violations: [] };
  const viol = Array.isArray(v.violations) ? v.violations.filter((x): x is string => typeof x === "string") : [];
  return { verdict: str(v.verdict) ?? NOT_REPORTED, violations: viol };
}

function frameText(v: unknown): string {
  return Array.isArray(v) && v.length === 2 && v.every((n) => typeof n === "number") ? `${v[0]}×${v[1]}` : NOT_REPORTED;
}

/** Static / carousel / thumbnail pages with their layer composition (which layers this render re-rendered). */
export function pageViews(production: Record<string, unknown> | null | undefined): PageView[] {
  const pages = production && Array.isArray(production.pages) ? production.pages : [];
  return pages.filter(isObj).map((p, i) => {
    const rendered = new Set(Array.isArray(p.rendered_layers) ? p.rendered_layers.filter((x): x is string => typeof x === "string") : []);
    const layers = isObj(p.layers)
      ? Object.entries(p.layers)
          .filter((e): e is [string, string] => typeof e[1] === "string" && SHA.test(e[1]))
          .map(([name, sha]) => ({ name, sha, rendered: rendered.has(name) }))
      : [];
    const val = validationOf(p.validation);
    return {
      pageId: str(p.page_id) ?? `page-${i + 1}`,
      unitId: str(p.unit_id),
      role: str(p.role),
      aspect: str(p.aspect),
      frame: frameText(p.frame),
      layoutFamily: str(p.layout_family),
      composition: str(p.composition),
      sha: str(p.asset_sha256),
      layers,
      validation: val.verdict,
      violations: val.violations,
    };
  });
}

export interface VideoView {
  sha: string | null;
  posterSha: string | null;
  previewSha: string | null;
  audioSha: string | null;
  frame: string;
  fps: number | null;
  aspect: string | null;
  durationMs: number | null;
  validation: string;
  violations: string[];
  captions: { cues: number | null; burnedIn: boolean | null; srt: string | null };
  audio: { voice: string | null; music: string | null; ducked: boolean | null; normalized: boolean | null; gainDb: number | null; target: string | null };
  scenes: { sceneId: string; role: string | null; layout: string | null; presenter: boolean; startMs: number | null; durationMs: number | null; keyframeSha: string | null }[];
  presenter: { providerId: string | null; synthetic: boolean | null } | null;
  repairedComponents: string[];
}

const bool = (v: unknown): boolean | null => (typeof v === "boolean" ? v : null);

export function videoView(production: Record<string, unknown> | null | undefined): VideoView | null {
  const v = production && isObj(production.video) ? production.video : null;
  if (!v) return null;
  const val = validationOf(v.validation);
  const a = isObj(v.audio) ? v.audio : {};
  const pres = isObj(v.presenter) ? v.presenter : null;
  return {
    sha: str(v.primary_sha256),
    posterSha: str(v.poster_sha256),
    previewSha: str(v.preview_sha256),
    audioSha: str(v.audio_sha256),
    frame: frameText(v.frame),
    fps: num(v.fps),
    aspect: str(v.aspect),
    durationMs: num(v.duration_ms),
    validation: val.verdict,
    violations: val.violations,
    captions: { cues: num(v.cues), burnedIn: bool(v.burned_in_captions), srt: str(v.srt) },
    audio: { voice: str(a.voice), music: str(a.music), ducked: bool(a.ducked), normalized: bool(a.normalized), gainDb: num(a.music_gain_db), target: str(a.target) },
    scenes: (Array.isArray(v.scenes) ? v.scenes : []).filter(isObj).map((s, i) => ({
      sceneId: str(s.scene_id) ?? `scene-${i + 1}`,
      role: str(s.role),
      layout: str(s.rendered_layout) ?? str(s.layout_family),
      presenter: s.presenter === true,
      startMs: num(s.start_ms),
      durationMs: num(s.duration_ms),
      keyframeSha: str(s.keyframe_sha256),
    })),
    presenter: pres ? { providerId: str(pres.provider_id), synthetic: bool(pres.synthetic) } : null,
    repairedComponents: Array.isArray(v.repaired_components) ? v.repaired_components.filter((x): x is string => typeof x === "string") : [],
  };
}

export interface ScriptView {
  sha: string | null;
  durationMs: number | null;
  cues: number | null;
  captionErrors: string[];
  sections: { unitId: string | null; role: string | null; startMs: number | null; onScreen: string; narration: string }[];
}

export function scriptView(production: Record<string, unknown> | null | undefined): ScriptView | null {
  const s = production && isObj(production.script) ? production.script : null;
  if (!s) return null;
  return {
    sha: str(s.primary_sha256),
    durationMs: num(s.duration_ms),
    cues: num(s.cues),
    captionErrors: Array.isArray(s.caption_errors) ? s.caption_errors.map((x) => (typeof x === "string" ? x : JSON.stringify(x))) : [],
    sections: (Array.isArray(s.sections) ? s.sections : []).filter(isObj).map((x) => ({
      unitId: str(x.unit_id),
      role: str(x.role),
      startMs: num(x.start_ms),
      onScreen: str(x.on_screen) ?? "",
      narration: str(x.narration) ?? "",
    })),
  };
}

/** Artwork route as reported: the mock provider answers with a reference and no pixels, so the render uses the
 * deterministic procedural stand-in and the gateway answer is never shown as generated art. */
export function artworkText(production: Record<string, unknown> | null | undefined): string {
  const a = production && isObj(production.artwork) ? production.artwork : null;
  if (!a) return `Artwork route ${NOT_REPORTED}.`;
  const gw = isObj(a.gateway) ? a.gateway : {};
  const decision = str(gw.decision) ?? str(gw.status) ?? NOT_REPORTED;
  const provider = str(gw.provider_id) ?? str(gw.provider) ?? NOT_REPORTED;
  const used = a.used_in_render === true ? "used in the render" : a.used_in_render === false ? "not used in the render" : `use in render ${NOT_REPORTED}`;
  if (a.used_in_render === true)
    return `Provider image used in the render (style ${str(a.style) ?? NOT_REPORTED}). Provider ${provider}; request on record: ${str(gw.receipt) ?? NOT_REPORTED}.`;
  return `Drawn by this system as a stand-in (style ${humanize(str(a.style) ?? NOT_REPORTED).toLowerCase()}). Picture of an AI service: ${humanize(decision).toLowerCase()}, service ${provider}, ${used}.`;
}

export function msText(ms: number | null | undefined): string {
  return typeof ms === "number" && Number.isFinite(ms) ? `${(ms / 1000).toFixed(1)} s` : NOT_REPORTED;
}

/* ---- repair history --------------------------------------------------------------------------------------- */
export interface RepairEntry {
  kind: string;
  attempt: number | null;
  strategy: string | null;
  costUnits: number | null;
  reservedUnits: number | null;
  budgetUnits: number | null;
  verdict: string | null;
  score: number | null;
  reason: string | null;
  ofReportId: string | null;
  actions: { component: string; targets: string[]; checks: string[]; detail: string; costUnits: number | null }[];
}

/** The repair record stored with a report (an attempt, or the final hold when the limits stopped the repair). */
export function repairEntry(r: Record<string, unknown> | null | undefined): RepairEntry | null {
  if (!isObj(r)) return null;
  return {
    kind: str(r.kind) ?? NOT_REPORTED,
    attempt: num(r.attempt),
    strategy: str(r.strategy),
    costUnits: num(r.cost_units),
    reservedUnits: num(r.reserved_units),
    budgetUnits: num(r.budget_units),
    verdict: str(r.verdict),
    score: num(r.score),
    reason: str(r.reason),
    ofReportId: str(r.of_report_id),
    actions: (Array.isArray(r.actions) ? r.actions : []).filter(isObj).map((a) => ({
      component: str(a.component) ?? NOT_REPORTED,
      targets: Array.isArray(a.targets) ? a.targets.filter((x): x is string => typeof x === "string") : [],
      checks: Array.isArray(a.checks) ? a.checks.filter((x): x is string => typeof x === "string") : [],
      detail: str(a.detail) ?? "",
      costUnits: num(a.cost_units),
    })),
  };
}

/** Units text for the per-item repair budget: "reserved / budget"; any absent figure → not reported. */
export function budgetText(reserved: number | null | undefined, budget: number | null | undefined): string {
  return typeof reserved === "number" && typeof budget === "number" ? `${reserved} / ${budget} render units` : NOT_REPORTED;
}

/* ---- briefs ----------------------------------------------------------------------------------------------- */
export interface BatchRow {
  topic: string;
  /** A playbook topic key (sandbox copy, PENDING compliance review); empty = matched from the topic text. */
  topicKey: string;
  formatKey: string;
  platform: "youtube" | "whatsapp";
  aspect: Aspect | "";
  /** Use a layout that shows the picture large (worth a paid provider image). */
  artworkLed?: boolean;
  /** Mission 43: the subject area, the client's own approved words and supplied figures. */
  category?: Category;
  copy?: RowCopy;
  data?: RowData;
}

export type Category = NonNullable<CreativeLabItem["category"]>;
/** "" leaves it to the backend: the industry of the brand's primary niche. */
export const CATEGORIES: readonly { value: Category | ""; label: string }[] = [
  { value: "", label: "The brand's own area" },
  { value: "finance", label: "Finance and trading" },
  { value: "education", label: "Education" },
  { value: "technology", label: "Technology" },
  { value: "healthcare", label: "Healthcare" },
  { value: "real_estate", label: "Real estate" },
  { value: "general", label: "General" },
];
export const UNITS: readonly { value: DataRequest["unit"]; label: string }[] = [
  { value: "count", label: "Number" },
  { value: "INR", label: "Rupees" },
  { value: "percent", label: "Percent" },
  { value: "points", label: "Index points" },
];
export const SHAPES: readonly { value: DataRequest["shape"]; label: string }[] = [
  { value: "compare", label: "Comparison (bars)" },
  { value: "trend", label: "Change over time (line)" },
  { value: "snapshot", label: "Now and before (board)" },
];
export const BASES: readonly { value: DataSource["basis"]; label: string }[] = [
  { value: "client_records", label: "The client's own records" },
  { value: "official_publication", label: "An official publication" },
  { value: "licensed_feed", label: "A licensed data feed" },
  { value: "sample", label: "Sample figures (layout test only)" },
];

export interface RowCopy {
  scriptRef: string;
  headline: string;
  message: string;
  points: string;
  takeaway: string;
  sources: string;
}
export interface RowData {
  title: string;
  measure: string;
  unit: DataRequest["unit"];
  shape: DataRequest["shape"];
  basis: DataSource["basis"];
  source: string;
  asOf: string;
  asOfTime: string;
  market: boolean;
  rows: string;
}
export const emptyCopy = (): RowCopy => ({ scriptRef: "", headline: "", message: "", points: "", takeaway: "", sources: "" });
export const emptyData = (): RowData => ({ title: "", measure: "", unit: "count", shape: "compare", basis: "client_records", source: "", asOf: "", asOfTime: "", market: false, rows: "" });

const lines = (s: string): string[] => s.split(/\r?\n/).map((x) => x.trim()).filter(Boolean);

/** "Rent; 18,000" per line (snapshot: a third value). Returns the rows, or the first line that cannot be read. */
export function parseRows(textIn: string, shape: DataRequest["shape"]): { rows: DataRow[]; problem: string | null } {
  const rows: DataRow[] = [];
  const want = shape === "snapshot" ? 3 : 2;
  for (const line of lines(textIn)) {
    const parts = line.split(/[;\t]/).map((x) => x.trim());
    const nums = parts.slice(1).map((x) => (/^-?[\d,]*\.?\d+$/.test(x) ? Number(x.replace(/,/g, "")) : NaN));
    if (parts.length !== want || !parts[0] || nums.some((n) => !Number.isFinite(n)))
      return { rows, problem: `cannot read “${line.slice(0, 40)}”: use ${want === 3 ? "name; value; previous value" : "name; value"}` };
    rows.push({ label: parts[0], value: nums[0], ...(want === 3 ? { previous: nums[1] } : {}) });
  }
  const [lo, hi] = shape === "trend" ? [3, 12] : shape === "compare" ? [2, 8] : [2, 6];
  return { rows, problem: rows.length < lo || rows.length > hi ? `${lo} to ${hi} rows are needed` : null };
}

function copyProblem(c: RowCopy): string | null {
  if (!c.scriptRef.trim()) return "say where the words were approved";
  if (!c.headline.trim()) return "the approved words need a headline";
  if (lines(c.points).length > 8) return "at most eight points";
  if (lines(c.sources).length > 3) return "at most three sources";
  return null;
}

function dataProblem(d: RowData): string | null {
  if (d.title.trim().length < 4) return "the figures need a title";
  if (d.measure.trim().length < 2) return "say what the figures measure";
  if (d.source.trim().length < 2) return "name the source of the figures";
  if (!d.asOf) return "give the date of the figures";
  if (d.market && !d.asOfTime) return "market figures need their time";
  if (d.market && d.basis === "sample") return "market figures cannot be sample figures";
  return parseRows(d.rows, d.shape).problem;
}

const copyBody = (c: RowCopy): CreativeLabCopy => ({
  exact: true, // the words typed here are the piece: no sandbox playbook text is mixed in
  script_ref: c.scriptRef.trim(),
  headline: c.headline.trim(),
  key_message: c.message.trim(),
  points: lines(c.points),
  takeaway: c.takeaway.trim(),
  sources: lines(c.sources),
});
const dataBody = (d: RowData): DataRequest => ({
  title: d.title.trim(),
  measure: d.measure.trim(),
  unit: d.unit,
  shape: d.shape,
  rows: parseRows(d.rows, d.shape).rows,
  source: { name: d.source.trim(), basis: d.basis, as_of: d.asOf, as_of_time: d.asOfTime ? `${d.asOfTime} IST` : "" },
  market: d.market,
});

/** Client-side mirror of the batch body limits (the backend re-validates everything). */
export function batchErrors(seed: string, rows: readonly BatchRow[]): string[] {
  const e: string[] = [];
  if (!seed.trim()) e.push("Give the batch a seed (any text; the same seed and items give the same briefs).");
  if (seed.length > 80) e.push("The seed is above 80 characters.");
  if (rows.length < 1 || rows.length > 12) e.push("A batch has 1 to 12 items.");
  rows.forEach((r, i) => {
    if (r.topic.trim().length < 3 || r.topic.length > 120) e.push(`Item ${i + 1}: the topic needs 3 to 120 characters.`);
    if (!r.formatKey) e.push(`Item ${i + 1}: choose a format.`);
    const own = (r.copy && copyProblem(r.copy)) || (r.data && dataProblem(r.data));
    if (own) e.push(`Item ${i + 1}: ${own}.`);
  });
  return e;
}

export function batchBody(brandId: string, seed: string, rows: readonly BatchRow[], useResearch: boolean, useDna: boolean): CreativeLabBatchBody {
  const items: CreativeLabItem[] = rows.map((r) => ({
    topic: r.topic.trim(),
    format_key: r.formatKey,
    platform: r.platform,
    ...(r.topicKey ? { topic_key: r.topicKey } : {}),
    ...(r.aspect ? { aspect: r.aspect } : {}),
    ...(r.artworkLed ? { artwork_led: true } : {}),
    ...(r.category ? { category: r.category } : {}),
    ...(r.copy ? { copy_override: copyBody(r.copy) } : {}),
    ...(r.data ? { dataset: dataBody(r.data) } : {}),
  }));
  return { brand_id: brandId, seed: seed.trim(), items, use_research: useResearch, use_dna: useDna };
}

export type RightsDecision = MediaRightsBody["decision"];

/** The recorded rights of a stored provider asset, as the backend reports them; an elapsed licence is no clearance. */
export function rightsView(a: Pick<CreativeLabProviderAsset, "rights" | "rights_uses" | "rights_expires_at">, now: number = Date.now()): { label: string; badge: string } {
  if (a.rights === "CLEARED") {
    const end = a.rights_expires_at ? Date.parse(a.rights_expires_at) : null;
    if (end !== null && !(end > now)) return { label: "Licence ended", badge: "badge-bad" };
    return { label: `Cleared: ${a.rights_uses.map((u) => (u === "youtube" ? "YouTube" : u === "whatsapp" ? "WhatsApp" : u === "telegram" ? "Telegram" : u === "facebook" ? "Facebook" : u)).join(", ")}`, badge: "badge-ok" };
  }
  if (a.rights === "RESTRICTED") return { label: "Restricted", badge: "badge-bad" };
  if (a.rights === "REVOKED") return { label: "Withdrawn", badge: "badge-bad" };
  return { label: "Rights not decided", badge: "badge-warn" };
}

/** One choice per spoken unit: `narration:<sha>` or `presenter:<sha>` (a clip carries its own voice). */
export interface MediaPick {
  artwork: string;
  units: Record<string, string>;
}

/** The provider media chosen for a production; undefined when nothing is chosen (sandbox placeholders are used). */
export function providerMediaBody(p: MediaPick): CreativeLabProviderMedia | undefined {
  const of = (role: string) => Object.fromEntries(Object.entries(p.units).filter(([, v]) => v.startsWith(`${role}:`)).map(([u, v]) => [u, v.slice(role.length + 1)]));
  const narration = of("narration");
  const presenter = of("presenter");
  if (!p.artwork && !Object.keys(narration).length && !Object.keys(presenter).length) return undefined;
  return { ...(p.artwork ? { artwork_sha256: p.artwork } : {}), narration, presenter };
}

/** Why this choice cannot be rendered yet (the backend checks again). Real speech is all spoken units or none. */
export function mediaPickProblem(p: MediaPick, unitIds: readonly string[]): string | null {
  const n = unitIds.filter((u) => p.units[u]).length;
  return n > 0 && n < unitIds.length ? `Choose a voice or presenter clip for every scene (${n} of ${unitIds.length} chosen), or for none.` : null;
}

/** Formats the backend lists for a platform (a disabled platform is listed under `refused`, never offered). */
export function formatsFor(f: Pick<CreativeLabFormatsOut, "formats">, platform: string): { key: string; label: string; kind: string; aspects: string[]; artworkLed: boolean; needsData?: true; needsCopy?: true }[] {
  return f.formats
    .filter((x) => x.platform === platform && typeof x.key === "string")
    .map((x) => ({
      key: String(x.key),
      label: typeof x.label === "string" ? x.label : String(x.key),
      kind: typeof x.kind === "string" ? x.kind : NOT_REPORTED,
      aspects: Array.isArray(x.aspects) ? x.aspects.filter((a): a is string => typeof a === "string") : [],
      artworkLed: Array.isArray(x.layouts) && x.layouts.includes("editorial_split"),
      ...(x.requires_dataset === true ? { needsData: true as const } : {}),
      ...(x.requires_copy === true ? { needsCopy: true as const } : {}),
    }));
}

/** Briefs grouped by batch, in the backend's order (newest batch first, then slot). */
export function batches(items: readonly CreativeLabBriefSummary[]): { batchId: string; briefs: CreativeLabBriefSummary[] }[] {
  const out: { batchId: string; briefs: CreativeLabBriefSummary[] }[] = [];
  for (const b of items) {
    const last = out[out.length - 1];
    if (last && last.batchId === b.batch_id) last.briefs.push(b);
    else out.push({ batchId: b.batch_id, briefs: [b] });
  }
  return out;
}

/* ---- Creative DNA ------------------------------------------------------------------------------------------ */
export interface DnaInsightView {
  dimension: string;
  value: string;
  status: string;
  basis: string;
}

/** A profile's insights in the library's dimension order; a dimension it does not report reads "not reported". */
export function dnaInsights(profile: Record<string, unknown>, dimensions: readonly string[]): DnaInsightView[] {
  const ins = isObj(profile.insights) ? profile.insights : {};
  return dimensions.map((d) => {
    const i = isObj(ins[d]) ? (ins[d] as Record<string, unknown>) : null;
    const status = i ? (str(i.status) ?? NOT_REPORTED) : NOT_REPORTED;
    const value = i && status !== "not_reported" ? (str(i.value) ?? NOT_REPORTED) : NOT_REPORTED;
    return { dimension: d, value, status, basis: i ? (str(i.basis) ?? NOT_REPORTED) : NOT_REPORTED };
  });
}

export function dnaStatusView(status: string | null | undefined): { tone: Tone; label: string; detail: string } {
  switch (status) {
    case "ACTIVE":
      return { tone: "ok", label: "Active", detail: "Eligible: its source and reference are still permitted, so it may inform a brief." };
    case "SOURCE_REVOKED":
      return { tone: "bad", label: "Source revoked", detail: "Its source was revoked: it no longer informs any brief." };
    case "AI_USE_NOT_ALLOWED":
      return { tone: "warn", label: "AI may not read it", detail: "Nobody recorded that AI may read its source, or somebody refused it: it informs no brief. An administrator answers this under Knowledge Sources." };
    case "REFERENCE_REVOKED":
      return { tone: "bad", label: "Reference revoked", detail: "The reference was revoked, quarantined or archived: it no longer informs any brief." };
    case "REFERENCE_UNAVAILABLE":
      return { tone: "warn", label: "Reference unavailable", detail: "The reference or its source is no longer present: it no longer informs any brief." };
    default:
      return { tone: "neutral", label: status ? status.replace(/_/g, " ") : NOT_REPORTED, detail: "Status as reported by the system." };
  }
}
