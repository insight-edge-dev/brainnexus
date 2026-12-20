/**
 * Client for lane D creative/media tools (/sandbox/v1/creative/*). Request bodies are generated; response types stay local (contracts/pending.ts, TODO-regen) until the routes declare response models.
 *
 * Reads: profiles (PROPOSED, never approvals), asset list / detail / validate. Tools: subtitle validation and the
 * rights check (pure checks; nothing is stored, rendered, sent or published). There is no upload, generation, render,
 * publish or licence-grant function here. 503 MEDIA_STORE_NOT_CONFIGURED is a normal, honestly shown state.
 */
import type {
  AssetValidateResponse,
  CreativeAssetList,
  CreativeProfilesView,
  MediaLicenseStatus,
  RightsCheckResponse,
  StoredAsset,
  SubtitleCheckResponse,
} from "../contracts/pending";
import type { RightsBody as RightsCheckRequest, SubtitleCheckBody as SubtitleCheckRequest } from "../contracts/generated";
import { absentReason, optionalGet, type Optional } from "./optional";
import { SandboxApiError, sandboxGet, sandboxPost } from "./sandbox-client";

export const STORE_NOT_CONFIGURED = "MEDIA_STORE_NOT_CONFIGURED";

/** Store-backed reads: data, endpoint absent (plain 404/405), or the local media store is not configured (503). */
export type StoreResult<T> = { state: "OK"; data: T } | { state: "UNAVAILABLE"; reason: string } | { state: "STORE_NOT_CONFIGURED"; message: string };

export async function storeGet<T>(path: string, what: string, fetchImpl: typeof fetch = fetch): Promise<StoreResult<T>> {
  try {
    return { state: "OK", data: await sandboxGet<T>(path, fetchImpl) };
  } catch (e) {
    if (e instanceof SandboxApiError && e.status === 503 && e.errorCode === STORE_NOT_CONFIGURED) return { state: "STORE_NOT_CONFIGURED", message: e.message };
    const r = absentReason(e, what);
    if (r) return { state: "UNAVAILABLE", reason: r };
    throw e;
  }
}

const b = (brandId: string) => `brand_id=${encodeURIComponent(brandId)}`;
const SHA = /^[0-9a-f]{64}$/;

export const creativeApi = {
  profiles: (): Promise<Optional<CreativeProfilesView>> => optionalGet<CreativeProfilesView>("creative/profiles", "creative profiles"),
  assets: (brandId: string) => storeGet<CreativeAssetList>(`creative/assets?${b(brandId)}`, "creative asset list"),
  asset: (brandId: string, sha: string) => {
    if (!SHA.test(sha)) return Promise.reject(new SandboxApiError("Invalid asset hash.", 400, "VALIDATION_FAILED", null, false));
    return storeGet<StoredAsset>(`creative/assets/${sha}?${b(brandId)}`, "creative asset detail");
  },
  validate: (brandId: string, sha: string, format: "short_video" | "long_video", role: "video" | "cover" | "voiceover") => {
    if (!SHA.test(sha)) return Promise.reject(new SandboxApiError("Invalid asset hash.", 400, "VALIDATION_FAILED", null, false));
    return storeGet<AssetValidateResponse>(`creative/assets/${sha}/validate?format=${format}&role=${role}&${b(brandId)}`, "creative asset validation");
  },
  subtitlesValidate: (body: SubtitleCheckRequest, key: string) => sandboxPost<SubtitleCheckResponse>("creative/subtitles/validate", body, key),
  rightsCheck: (body: RightsCheckRequest, key: string) => sandboxPost<RightsCheckResponse>("creative/rights/check", body, key),
};

export function isSha256(s: string): boolean {
  return SHA.test(s);
}

/**
 * Publish-rights label from a stored provenance (display only; the backend rights check decides). Anything not
 * CLEARED is BLOCKED; CLEARED still needs a rights check for a specific use.
 */
export function publishLabel(status: MediaLicenseStatus | string | null | undefined): { state: "BLOCKED" | "CHECK_REQUIRED"; text: string } {
  if (status === "CLEARED") return { state: "CHECK_REQUIRED", text: "Licence CLEARED: run a rights check for the intended use before any publish" };
  return { state: "BLOCKED", text: `BLOCKED for publish (licence ${status ?? "UNKNOWN"})` };
}

/** Backend as_of format (RFC 3339 UTC with ms). */
export function nowUtcMs(d: Date = new Date()): string {
  return d.toISOString();
}

/* ---- Batch 7 lane G: media download + preview (lane C adds GET /creative/assets/{sha}/download) ---- */

/** Content types rendered inline. Anything else (SVG included) is offered as a download only, never rendered. */
export const INLINE_IMAGE_TYPES = new Set(["image/png", "image/jpeg", "image/gif", "image/webp"]);
export const INLINE_VIDEO_TYPES = new Set(["video/mp4", "video/webm"]);

/** Same-origin BFF URL of an asset's bytes (never a backend URL or a credential). */
export function assetDownloadUrl(brandId: string, sha: string): string | null {
  if (!SHA.test(sha) || !brandId) return null;
  return `/api/sandbox/creative/assets/${sha}/download?${b(brandId)}`;
}

export type DownloadProbe =
  | { state: "AVAILABLE"; url: string; contentType: string | null }
  | { state: "UNAVAILABLE"; reason: string }
  | { state: "STORE_NOT_CONFIGURED"; message: string };

/** Probes the download endpoint (reads only the response headers; the body is cancelled). */
export async function probeDownload(brandId: string, sha: string, fetchImpl: typeof fetch = fetch): Promise<DownloadProbe> {
  const url = assetDownloadUrl(brandId, sha);
  if (!url) return { state: "UNAVAILABLE", reason: "invalid asset hash or brand" };
  let res: Response;
  try {
    res = await fetchImpl(url, { method: "GET", cache: "no-store" });
  } catch {
    throw new SandboxApiError("Cannot reach the frontend proxy for the local backend.", 0, "NETWORK_ERROR", null, true);
  }
  const ct = res.headers.get("content-type");
  if (res.ok) {
    void res.body?.cancel().catch(() => undefined);
    return { state: "AVAILABLE", url, contentType: ct ? ct.split(";")[0].trim().toLowerCase() : null };
  }
  let json: Record<string, unknown> = {};
  try {
    const j: unknown = await res.json();
    if (j && typeof j === "object") json = j as Record<string, unknown>;
  } catch {
    json = {};
  }
  const code = typeof json.error_code === "string" ? json.error_code : `HTTP_${res.status}`;
  const msg = typeof json.message === "string" ? json.message : `HTTP ${res.status}`;
  if (res.status === 503 && code === STORE_NOT_CONFIGURED) return { state: "STORE_NOT_CONFIGURED", message: msg };
  if ((res.status === 404 || res.status === 405) && code === `HTTP_${res.status}`) return { state: "UNAVAILABLE", reason: `the backend has no media download endpoint (HTTP ${res.status})` };
  throw new SandboxApiError(msg, res.status, code, typeof json.correlation_id === "string" ? json.correlation_id : null, json.retryable === true);
}

/** Inline preview kind: only when the stored record and the served bytes report the same allowed content type. */
export function previewKind(recordMime: string | null | undefined, servedType: string | null | undefined): "image" | "video" | null {
  const m = (recordMime ?? "").toLowerCase();
  if (!m || m !== (servedType ?? "").toLowerCase()) return null;
  if (INLINE_IMAGE_TYPES.has(m)) return "image";
  if (INLINE_VIDEO_TYPES.has(m)) return "video";
  return null;
}
