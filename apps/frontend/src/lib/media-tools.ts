/**
 * Final mission FM-6 (pass 2): the fm-4 media operations not covered by the Render panel. Each entry is one contract
 * operation with a valid synthetic sample body (the backend re-validates everything). Every output is local, synthetic
 * and publish BLOCKED; nothing calls an image, video, voice or translation provider.
 */
import type { CapabilityRun, ProfilesReport } from "../contracts/generated";
import { sandboxGet, sandboxPost, SandboxApiError } from "./sandbox-client";
import { optionalGet } from "./optional";

const SHA0 = "<asset sha256 from the Library>";
const STORYBOARD = {
  storyboard_id: "sb-sample",
  frame: [1080, 1920],
  fps: 30,
  scenes: [
    { scene_id: "s1", duration_ms: 2500, on_screen_text: "Sample hook (synthetic)", narration: "Sample narration", visual: "title card" },
    { scene_id: "s2", duration_ms: 4000, on_screen_text: "Sample point (synthetic)", narration: "Second line", visual: "text card" },
  ],
};

export interface MediaOp {
  id: string;
  label: string;
  path: string;
  /** Who/what this needs, shown before submitting. */
  note: string;
  sample: (brand: string) => Record<string, unknown>;
}

export const MEDIA_OPS: MediaOp[] = [
  { id: "composition", label: "Compose timeline (pacing + manifest)", path: "creative/composition", note: "Checks pacing rules and builds the render manifest; preview SVG is offered as a download only.", sample: (b) => ({ brand_id: b, storyboard: STORYBOARD }) },
  { id: "transform", label: "Transform storyboard to a format", path: "creative/transform", note: "Re-times a storyboard for short or long video (profile PROPOSED).", sample: (b) => ({ brand_id: b, storyboard: STORYBOARD, target_id: "youtube_shorts", format: "short_video" }) },
  { id: "w06", label: "Make a picture with text", path: "creative/render/w06", note: "Headline, text and footer on one picture, drawn on this server.", sample: (b) => ({ brand_id: b, headline: "Sample headline (synthetic)", body: "Sample body", footer: "Sample footer", image_format: "png" }) },
  { id: "w10", label: "Make a designed set of pages", path: "creative/render/w10", note: "Paste the design that the Central Brain made for the pages; the sample is incomplete on purpose.", sample: (b) => ({ brand_id: b, profile_key: "whatsapp:carousel", design: {} }) },
  { id: "thumb-compose", label: "Compose thumbnail", path: "creative/render/thumbnail/compose", note: "Headline over an optional stored base image and template.", sample: (b) => ({ brand_id: b, headline: "Sample thumbnail (synthetic)", variant: "16:9", image_format: "png", base_asset_sha256: null, template_id: null }) },
  { id: "thumb-concepts", label: "Render thumbnail concepts", path: "creative/render/thumbnail/concepts", note: "Several cover concepts rendered locally for a human to choose.", sample: (b) => ({ brand_id: b, workflow_id: "W08", variant: "16:9", image_format: "png", template_id: null, concepts: [{ concept_id: "c1", headline: "Concept one", keywords: ["sample"] }, { concept_id: "c2", headline: "Concept two", keywords: [] }] }) },
  { id: "subtitles", label: "Make subtitles (SRT/VTT)", path: "creative/subtitles", note: "From script segments; no speech recognition or machine translation.", sample: (b) => ({ brand_id: b, language: "en", media_duration_ms: 6500, segments: [{ text: "Sample line one", start_ms: 0, end_ms: 2500 }, { text: "Sample line two", start_ms: 2500, end_ms: 6500 }] }) },
  { id: "subtitles-sync", label: "Check subtitle sync", path: "creative/subtitles/sync", note: "Drift and readability against the media duration.", sample: (b) => ({ brand_id: b, format: "srt", media_duration_ms: 6500, text: "1\n00:00:00,000 --> 00:00:02,500\nSample line one\n\n2\n00:00:02,500 --> 00:00:06,500\nSample line two\n" }) },
  { id: "qa-encoding", label: "Encoding QA (stored video)", path: "creative/qa/encoding", note: "Probes a stored video against its profile (capability run on the step engine).", sample: (b) => ({ brand_id: b, asset_sha256: SHA0, format: "short_video", workflow_id: "W08", manifest_duration_ms: null }) },
  { id: "qa-audio", label: "Audio QA + loudness (stored audio/video)", path: "creative/qa/audio", note: "EBU R128 loudness against a target that the owner has not confirmed yet; deviation is reported, never hidden.", sample: (b) => ({ brand_id: b, asset_sha256: SHA0, workflow_id: "W08", script: "Sample narration", language: "en", max_duration_ms: null }) },
  { id: "localize", label: "Localize (human translations only)", path: "creative/localize", note: "Uses supplied human translations; machine translation is not offered.", sample: (b) => ({ brand_id: b, workflow_id: "W08", source_segments: [{ text: "Sample line one" }], target_locales: ["hi-IN"], translations: [{ locale: "hi-IN", lines: ["<human translation>"], translator: "<named translator>", method: "human" }], glossary: [], source_asset_sha256: null }) },
  { id: "clearance", label: "Audio clearance (rights)", path: "creative/audio/clearance", note: "Checks recorded rights of music/sfx/voice assets; unknown rights are held.", sample: (b) => ({ brand_id: b, workflow_id: "W10", assets: [{ asset_sha256: SHA0, role: "music", title: "" }] }) },
  { id: "delivery", label: "Render delivery encode", path: "creative/render/delivery", note: "Re-encodes a stored video with a codec profile (the owner has to decide about the licence).", sample: (b) => ({ brand_id: b, asset_sha256: SHA0, profile_id: "vp9_opus_webm" }) },
  { id: "sweep", label: "Retention sweep", path: "creative/lifecycle/sweep", note: "Marks expired assets; physical deletion is never done by code (a human requests purges).", sample: (b) => ({ brand_id: b }) },
  { id: "expire", label: "Expire lifecycle entries", path: "creative/lifecycle/expire", note: "Applies expiry dates already recorded; nothing is deleted.", sample: (b) => ({ brand_id: b }) },
];

export const mediaToolsApi = {
  run: (op: MediaOp, body: Record<string, unknown>, key: string) => sandboxPost<Record<string, unknown>>(op.path, body, key),
  deliveryProfiles: () => optionalGet<ProfilesReport>("creative/delivery/profiles", "delivery profiles"),
  /** Raw-body upload (POST /creative/assets?brand_id&label): the BFF forwards these bytes unchanged. */
  upload: async (brand: string, label: string, file: Blob, key: string, fetchImpl: typeof fetch = fetch) => {
    const res = await fetchImpl(`/api/sandbox/creative/assets?${new URLSearchParams({ brand_id: brand, label })}`, {
      method: "POST",
      headers: { "content-type": "application/octet-stream", "Idempotency-Key": key },
      body: file,
    });
    let json: Record<string, unknown> | null = null;
    try {
      json = (await res.json()) as Record<string, unknown>;
    } catch {
      json = null;
    }
    if (!res.ok) throw new SandboxApiError(String(json?.message ?? `Upload failed (HTTP ${res.status})`), res.status, String(json?.error_code ?? `HTTP_${res.status}`), null, false);
    return json ?? {};
  },
  _get: sandboxGet,
};

export const MAX_UPLOAD_BYTES = 64 * 1024 * 1024;

/** Which shape a media response has (drives the result view). */
export function resultKind(r: Record<string, unknown>): "bundle" | "capability" | "delivery" | "subtitles" | "sync" | "composition" | "transform" | "sweep" | "other" {
  if (typeof r.kind === "string" && "status" in r) return "bundle";
  if (typeof r.capability === "string" && Array.isArray(r.runs)) return "capability";
  if ("probe" in r && "source_asset_sha256" in r) return "delivery";
  if ("srt" in r && "vtt" in r) return "subtitles";
  if ("in_sync" in r) return "sync";
  if ("manifest" in r && "pacing" in r) return "composition";
  if ("profile_status" in r && "storyboard" in r) return "transform";
  if ("expired" in r) return "sweep";
  return "other";
}

export interface Loudness {
  integrated_lufs: number | null;
  loudness_range_lu: number | null;
  true_peak_dbtp: number | null;
  target_lufs: number | null;
  within_target: boolean | null;
  findings: string[];
  target_status: string | null;
}

const num = (v: unknown) => (typeof v === "number" && Number.isFinite(v) ? v : null);

/** EBU R128 summary from a capability run output (`output.loudness`), or null when not measured. */
export function readLoudness(run: Pick<CapabilityRun, "output">): Loudness | null {
  const l = run.output && typeof run.output === "object" ? (run.output as Record<string, unknown>).loudness : null;
  if (!l || typeof l !== "object") return null;
  const o = l as Record<string, unknown>;
  return {
    integrated_lufs: num(o.integrated_lufs),
    loudness_range_lu: num(o.loudness_range_lu),
    true_peak_dbtp: num(o.true_peak_dbtp),
    target_lufs: num(o.target_lufs),
    within_target: typeof o.within_target === "boolean" ? o.within_target : null,
    findings: Array.isArray(o.findings) ? o.findings.map(String) : [],
    target_status: typeof o.target_status === "string" ? o.target_status : null,
  };
}

/** A sample still carrying a placeholder (e.g. "<asset sha256 …>") must be edited before submitting. */
export function placeholderErrors(raw: string): string[] {
  return /<[^>]+>/.test(raw) ? ["Replace the <placeholder> values (e.g. an asset sha256 from the Library) before running."] : [];
}
