/**
 * Batch 8 lane F: demonstration runs written by `./dev.sh demo run` (apps/backend/scripts/demo_run.py) as
 * `<runs dir>/<run id>/demo_manifest.json` plus per-scenario reports and media. Browser-safe types, a strict
 * manifest reader and URL helpers; the file-system side is `demo-runs-fs.ts` (server only).
 *
 * Everything in a demo run is SYNTHETIC: nothing was published, spent or sent to a real provider, approvals are
 * SANDBOX_SYNTHETIC and analytics are recorded synthetic observations. A manifest that claims otherwise is refused.
 */

export const RUN_ID = /^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$/;
export const MEDIA_PATH = /^[a-z][a-z0-9_-]{0,31}\/artifacts\/media\/[A-Za-z0-9][A-Za-z0-9._-]{0,119}$/;
/** MIME types a demo file may be served as; only these render inline (img/video/audio). SVG and text: download only. */
export const DEMO_MIME = ["image/png", "image/jpeg", "video/mp4", "audio/wav", "image/svg+xml", "application/x-subrip", "text/vtt", "application/json"] as const;
export type DemoMime = (typeof DEMO_MIME)[number];
export const INLINE_MIME: ReadonlySet<string> = new Set(["image/png", "image/jpeg", "video/mp4", "audio/wav"]);

export interface DemoMedia {
  path: string;
  mime_type: DemoMime;
  bytes: number;
  sha256: string;
  synthetic: true;
  publish: "BLOCKED";
}
export interface DemoStage {
  index: number;
  name: string;
  status: "PASS" | "HELD" | "BLOCKED" | "FAILED";
  reason: string;
}
export interface DemoScenario {
  scenario: string;
  title: string;
  workflow_id: string;
  channel_id: string;
  outcome: string;
  stages: DemoStage[];
  negatives: { name: string; passed: boolean }[];
  media: DemoMedia[];
  report: string;
}
export interface DemoManifest {
  schema: "bn.demo_run.v1";
  run_id: string;
  brand_id: string;
  brand_name: string;
  approval_status: string;
  stages: string[];
  scenarios: DemoScenario[];
  synthetic: true;
  real_publication: false;
  real_spend: false;
  real_provider_calls: false;
}
export interface DemoRunSummary {
  run_id: string;
  brand_name: string;
  approval_status: string;
  modified_at: string;
  media_count: number;
  scenarios: { scenario: string; workflow_id: string; outcome: string }[];
}
export interface DemoRunList {
  items: DemoRunSummary[];
  runs_dir_configured: boolean;
  synthetic: true;
}

type Obj = Record<string, unknown>;
const isObj = (v: unknown): v is Obj => typeof v === "object" && v !== null && !Array.isArray(v);
const str = (v: unknown, max = 600): v is string => typeof v === "string" && v.length <= max;
const STATUS = new Set(["PASS", "HELD", "BLOCKED", "FAILED"]);

function media(v: unknown): DemoMedia | null {
  if (!isObj(v) || !str(v.path) || !MEDIA_PATH.test(v.path) || v.path.includes("..")) return null;
  if (!(DEMO_MIME as readonly string[]).includes(String(v.mime_type))) return null;
  if (typeof v.bytes !== "number" || !Number.isInteger(v.bytes) || v.bytes < 0) return null;
  if (!str(v.sha256) || !/^[0-9a-f]{64}$/.test(v.sha256) || v.synthetic !== true || v.publish !== "BLOCKED") return null;
  return { path: v.path, mime_type: v.mime_type as DemoMime, bytes: v.bytes, sha256: v.sha256, synthetic: true, publish: "BLOCKED" };
}

function scenario(v: unknown): DemoScenario | null {
  if (!isObj(v) || !str(v.scenario, 32) || !/^[a-z][a-z0-9_-]{0,31}$/.test(v.scenario)) return null;
  if (!Array.isArray(v.stages) || !Array.isArray(v.media) || !Array.isArray(v.negatives)) return null;
  const stages: DemoStage[] = [];
  for (const s of v.stages) {
    if (!isObj(s) || typeof s.index !== "number" || !str(s.name, 120) || !STATUS.has(String(s.status))) return null;
    stages.push({ index: s.index, name: s.name, status: s.status as DemoStage["status"], reason: str(s.reason, 2000) ? s.reason : "" });
  }
  const files: DemoMedia[] = [];
  for (const m of v.media) {
    const x = media(m);
    // every file must belong to this scenario's own media directory
    if (!x || !x.path.startsWith(`${v.scenario}/`)) return null;
    files.push(x);
  }
  const negatives = v.negatives.filter(isObj).map((n) => ({ name: String(n.name ?? ""), passed: n.passed === true }));
  return {
    scenario: v.scenario,
    title: str(v.title, 200) ? v.title : v.scenario,
    workflow_id: str(v.workflow_id, 8) ? v.workflow_id : "",
    channel_id: str(v.channel_id, 120) ? v.channel_id : "",
    outcome: str(v.outcome, 40) ? v.outcome : "UNKNOWN",
    stages,
    negatives,
    media: files,
    report: str(v.report, 200) ? v.report : "",
  };
}

/** Strict reader: null unless the manifest is the expected schema and declares itself synthetic with no real effect. */
export function parseManifest(raw: unknown): DemoManifest | null {
  if (!isObj(raw) || raw.schema !== "bn.demo_run.v1" || raw.synthetic !== true) return null;
  if (raw.real_publication !== false || raw.real_spend !== false || raw.real_provider_calls !== false) return null;
  if (!str(raw.run_id, 80) || !RUN_ID.test(raw.run_id) || !Array.isArray(raw.scenarios)) return null;
  const scenarios: DemoScenario[] = [];
  for (const s of raw.scenarios) {
    const x = scenario(s);
    if (!x) return null;
    scenarios.push(x);
  }
  return {
    schema: "bn.demo_run.v1",
    run_id: raw.run_id,
    brand_id: str(raw.brand_id, 80) ? raw.brand_id : "",
    brand_name: str(raw.brand_name, 120) ? raw.brand_name : "",
    approval_status: str(raw.approval_status, 80) ? raw.approval_status : "UNKNOWN",
    stages: Array.isArray(raw.stages) ? raw.stages.filter((s): s is string => str(s, 120)) : [],
    scenarios,
    synthetic: true,
    real_publication: false,
    real_spend: false,
    real_provider_calls: false,
  };
}

export function demoMediaUrl(runId: string, path: string, download = false): string {
  const segs = path.split("/").map(encodeURIComponent).join("/");
  return `/api/demo/runs/${encodeURIComponent(runId)}/media/${segs}${download ? "?download=1" : ""}`;
}

export function demoMediaKind(mime: string): "image" | "video" | "audio" | "none" {
  if (!INLINE_MIME.has(mime)) return "none";
  return mime.startsWith("image/") ? "image" : mime.startsWith("video/") ? "video" : "audio";
}
