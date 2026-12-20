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
