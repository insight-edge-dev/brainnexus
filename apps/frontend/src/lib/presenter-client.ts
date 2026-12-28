/**
 * Home lane B (2026-12-21): client + pure view helpers for presenter (avatar) video jobs
 * (/sandbox/v1/creative/video/presenter*). Types are generated from the backend contract.
 *
 * Connected mode shows only backend data: a job's preview/download links exist only for stored hashes the backend
 * returned; a missing cost bound is shown as "unknown" (never estimated here); errors are surfaced, never replaced
 * with sample data. Nothing here publishes, approves, or chooses a paid provider by itself.
 */
import type {
  CatalogAvatar,
  PresenterCancelResponse,
  PresenterCatalog,
  PresenterEstimate,
  PresenterEstimateBody,
  PresenterJob,
  PresenterJobList,
  PresenterReadiness,
  PresenterVideoBody,
  PresenterVideoResponse,
} from "../contracts/generated";
import { assetDownloadUrl, assetPreviewUrl } from "./creative-client";
import { sandboxGet, sandboxPost } from "./sandbox-client";

export type { CatalogAvatar, PresenterCatalog, PresenterEstimate, PresenterJob, PresenterReadiness, PresenterVideoResponse };

const q = (brandId: string) => `brand_id=${encodeURIComponent(brandId)}`;
export const MAX_SCRIPT_CHARS = 5000;
const ID = /^[A-Za-z0-9_-]{1,128}$/;

export const presenterApi = {
  readiness: (brandId: string) => sandboxGet<PresenterReadiness>(`creative/video/presenter/readiness?${q(brandId)}`),
  jobs: (brandId: string) => sandboxGet<PresenterJobList>(`creative/video/presenter/jobs?${q(brandId)}&limit=20`),
  submit: (body: PresenterVideoBody, key: string) => sandboxPost<PresenterVideoResponse>("creative/video/presenter", body, key),
  catalog: (brandId: string, source: "heygen" | "mock", use: PresenterUse) =>
    sandboxGet<PresenterCatalog>(`creative/video/presenter/catalog?${q(brandId)}&source=${source}&use=${use}`),
  estimate: (body: PresenterEstimateBody, key: string) => sandboxPost<PresenterEstimate>("creative/video/presenter/estimate", body, key),
  cancel: (brandId: string, jobId: string, key: string) =>
    sandboxPost<PresenterCancelResponse>(`creative/video/presenter/jobs/${encodeURIComponent(jobId)}/cancel`, { brand_id: brandId }, key),
};

export type PresenterUse = "long_form_intro" | "short_presenter";
export type PresenterWorkflow = "W08" | "W09";
export type PresenterDraft = { brandId: string; provider: "mock" | "heygen"; workflow: PresenterWorkflow; script: string; avatarId: string; voiceId: string; variant: number; retry: boolean };

/** W08 long-form: 16:9 long_form_intro; W09 Shorts: 9:16 short_presenter (the consent must name that use). */
export function workflowShape(w: PresenterWorkflow): { aspect: "16:9" | "9:16"; use: PresenterUse } {
  return w === "W09" ? { aspect: "9:16", use: "short_presenter" } : { aspect: "16:9", use: "long_form_intro" };
}

/** Client-side checks that mirror the backend contract (the backend still validates everything). */
export function presenterDraftErrors(d: PresenterDraft): string[] {
  const e: string[] = [];
  if (!d.brandId) e.push("Choose a brand.");
  const s = d.script.trim();
  if (!s) e.push("Write the presenter script.");
  if (d.script.length > MAX_SCRIPT_CHARS) e.push(`The script is above ${MAX_SCRIPT_CHARS} characters (HeyGen limit).`);
  if (!ID.test(d.avatarId)) e.push("Avatar id: letters, digits, _ or - only.");
  if (!ID.test(d.voiceId)) e.push("Voice id: letters, digits, _ or - only.");
  if (!Number.isInteger(d.variant) || d.variant < 0 || d.variant > 99) e.push("Variant must be 0–99.");
  return e;
}

export function presenterBody(d: PresenterDraft, taskId: string): PresenterVideoBody {
  return {
    brand_id: d.brandId,
    provider_id: d.provider,
    submit: true,
    retry: d.retry,
    workflow_id: d.workflow,
    video: { task_id: taskId, script: d.script, avatar_id: d.avatarId, voice_id: d.voiceId, aspect_ratio: workflowShape(d.workflow).aspect, use: workflowShape(d.workflow).use, variant: d.variant },
  } as PresenterVideoBody;
}

export type JobView = { tone: "ok" | "warn" | "bad" | "info"; label: string; detail: string; terminal: boolean; cancellable: boolean };

/** Deterministic, honest status wording per backend state (no state is ever inferred client-side). */
export function jobView(job: Pick<PresenterJob, "state" | "synthetic" | "failure_code" | "hold_reason" | "cancel_requested_at">): JobView {
  const fail = job.failure_code ?? "";
  switch (job.state) {
    case "COMPLETED":
      return { tone: job.synthetic ? "info" : "ok", label: job.synthetic ? "Completed (test placeholder)" : "Completed (provider video)", detail: job.synthetic ? "Simulated path: a locally rendered stand-in clip; no avatar and no AI video." : "Provider video stored with provenance; rights UNKNOWN, publish BLOCKED.", terminal: true, cancellable: false };
    case "HELD":
      return { tone: "warn", label: "Held", detail: job.hold_reason ?? "held", terminal: false, cancellable: true };
    case "REFUSED":
      return { tone: "warn", label: "Refused before sending", detail: fail || "the gateway refused; nothing was sent or billed", terminal: false, cancellable: true };
    case "FAILED":
      return { tone: "bad", label: "Failed", detail: fail || "failed", terminal: true, cancellable: false };
    case "CANCELLED":
      return { tone: "info", label: "Cancelled", detail: "cancelled", terminal: true, cancellable: false };
    case "UNCERTAIN":
      return { tone: "bad", label: "Outcome uncertain", detail: `${fail || "unknown"}; never re-sent, reconcile by provider video id`, terminal: false, cancellable: !job.cancel_requested_at };
    case "SUBMITTED":
    case "PROCESSING":
      return { tone: "info", label: job.state === "SUBMITTED" ? "Submitted" : "Processing", detail: job.cancel_requested_at ? "cancel requested; the provider may still render and bill" : "rendering at the provider; reconcile by id", terminal: false, cancellable: !job.cancel_requested_at };
    default:
      return { tone: "info", label: "In flight", detail: "another request holds this render", terminal: false, cancellable: false };
  }
}

/** Cost bound text. Microcredits: 1,000,000 = 1 USD (the gateway's unit). Null => unknown, never guessed. */
export function costText(micro: number | null | undefined, synthetic: boolean, note?: string | null): string {
  if (micro === null || micro === undefined) return `unknown${note ? ` (${note})` : ""}`;
  if (synthetic) return `$${(micro / 1_000_000).toFixed(2)} in test credits (simulated; no spend)`;
  return `≤ $${(micro / 1_000_000).toFixed(2)} worst case (bound × configured rate)`;
}

export type JobLinks = { preview: string | null; download: string | null; thumbnail: string | null; captions: string | null };

export function jobLinks(brandId: string, job: Pick<PresenterJob, "asset_sha256" | "thumbnail_sha256" | "captions_sha256">): JobLinks {
  return {
    preview: job.asset_sha256 ? assetPreviewUrl(brandId, job.asset_sha256) : null,
    download: job.asset_sha256 ? assetDownloadUrl(brandId, job.asset_sha256) : null,
    thumbnail: job.thumbnail_sha256 ? assetPreviewUrl(brandId, job.thumbnail_sha256) : null,
    captions: job.captions_sha256 ? assetDownloadUrl(brandId, job.captions_sha256) : null,
  };
}

/** Why the chosen avatar/voice cannot be submitted, from the backend catalog view (null = selectable). Selection is
 * never permission: the backend re-checks consent on every submission path. */
export function selectionProblem(catalog: PresenterCatalog | null, avatarId: string, voiceId: string): string | null {
  if (!catalog) return "The avatar catalog is not loaded.";
  if (catalog.state === "UNAVAILABLE" || catalog.state === "INVALID") return `Catalog ${catalog.state}: ${catalog.note}`;
  const a = catalog.avatars.find((x) => x.avatar_id === avatarId);
  if (!a) return "Choose an avatar from the catalog.";
  if (!a.selectable) return `Blocked: ${a.blocked_reason ?? a.consent.status}`;
  if (!a.approved_voice_ids.includes(voiceId)) return "The consent for this presenter does not cover this voice.";
  return null;
}

export function avatarLabel(a: CatalogAvatar): string {
  const name = a.name || a.avatar_id;
  return a.selectable ? `${name} (${a.avatar_id})` : `${name} (${a.avatar_id}) · blocked: ${a.consent.status}`;
}

/** Estimate wording: per clip and per generated video. Null stays "unknown" (never guessed here). */
export function estimateText(e: PresenterEstimate): string {
  const clips = `${e.clips.length} clip${e.clips.length === 1 ? "" : "s"} (≤ ${e.chunk_limit_chars} chars each)`;
  if (e.per_video_microcredits === null || e.per_video_microcredits === undefined) return `${clips}; cost unknown (${e.cost_note})`;
  const per = (m: number) => (e.synthetic ? `$${(m / 1_000_000).toFixed(2)} in test credits` : `≤ $${(m / 1_000_000).toFixed(2)}`);
  const clip = e.per_clip_max_microcredits === null || e.per_clip_max_microcredits === undefined ? "" : `; per clip ${per(e.per_clip_max_microcredits)}`; // a client reads the whole amount only
  return `${clips}${clip}; per video ${per(e.per_video_microcredits)}${e.synthetic ? " (simulated; no spend)" : " worst case"}`;
}
