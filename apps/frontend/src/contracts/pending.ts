/**
 * LOCAL types still missing from packages/contracts/openapi.json (Batch 7 lane G review of the Batch 6 regeneration).
 * Everything the generated contract now types (auth /auth/v1/*, BrainTaskReadiness*, MemoryList envelope) is imported
 * from `generated.ts` instead and was removed here. What remains:
 * - TODO-regen (memory rows): the generated `MemoryList.items` is `Record<string, unknown>[]`; the row shapes below are
 *   transcribed from lane H `memory/intelligence.py`. Delete once the backend declares typed item models.
 * - TODO-regen (creative): `/sandbox/v1/creative/*` routes declare no response_model (lane C, Batch 7, adds them).
 *   Delete each type once `npm run gen:api` produces it.
 * Do not add anything invented.
 */

import type { MemoryList as GeneratedMemoryList } from "./generated";

// ---- lane H: brand memory rows (TODO-regen: envelope is generated MemoryList, rows untyped there) ---------------

/** The generated envelope with its untyped `items` narrowed to one row type. */
export type MemoryList<T> = Omit<GeneratedMemoryList, "items"> & { items: T[] };

export type MemoryDomain = "general" | "brand" | "audience" | "performance" | "financial";
export const MEMORY_DOMAINS: MemoryDomain[] = ["general", "brand", "audience", "performance", "financial"];

export interface MemoryProvenance {
  source_kind: string;
  source_ref: string;
  actor_id: string | null;
  created_at: string;
  approval_state: string;
  origin: string;
  model_id: string | null;
  expires_at: string | null;
}

export interface MemorySearchItem {
  chunk_id: string;
  content: string;
  score: number;
  ranking: Record<string, unknown>;
  distance: number;
  domain: string;
  tags: string[];
  property_id: string | null;
  verification: "VERIFIED" | "UNVERIFIED";
  verified_financial_knowledge: boolean;
  provenance: MemoryProvenance;
  synthetic: boolean;
}

export interface MemoryFeedbackItem {
  feedback_id: string;
  subject_ref: string | null;
  chunk_id: string | null;
  signal: string;
  score: number | null;
  topic: string | null;
  note: string | null;
  actor_id: string | null;
  origin: string;
  synthetic: boolean;
  created_at: string;
}

export interface MemoryLearningItem {
  topic: string;
  events: number;
  mean_score: number | null;
  positive: number;
  negative: number;
  synthetic: boolean;
}

export interface MemoryProposalItem {
  proposal_id: string;
  kind: string;
  title: string;
  rationale: string;
  evidence: unknown;
  status: string;
  auto_apply: boolean;
  generated_by: string;
  synthetic: boolean;
  created_at: string;
}

export interface MemoryJobItem {
  job_id: string;
  chunk_id: string;
  embedder_id: string;
  state: string;
  reason: string | null;
  synthetic: boolean;
}

// ---- TODO-regen lane D/C: creative/media (/sandbox/v1/creative; routes declare no response_model) ---------------------------
// From batch6/b6-d-media sandbox/media_router.py, media/{store,inspect,rights,validation}.py and
// central_brain/youtube_profiles.py.
export type MediaSourceKind = "manual_upload" | "provider_generated" | "sandbox_rendered" | "brand_template" | "third_party" | "synthetic";
export type MediaLicenseStatus = "CLEARED" | "PENDING" | "UNKNOWN" | "EXPIRED" | "RESTRICTED" | "SYNTHETIC";
export const MEDIA_SOURCE_KINDS: MediaSourceKind[] = ["manual_upload", "provider_generated", "sandbox_rendered", "brand_template", "third_party", "synthetic"];
export const MEDIA_LICENSE_STATUSES: MediaLicenseStatus[] = ["UNKNOWN", "PENDING", "CLEARED", "EXPIRED", "RESTRICTED", "SYNTHETIC"];

export interface MediaProvenance {
  source: MediaSourceKind;
  license_status: MediaLicenseStatus;
  license_evidence_ref: string | null;
  licensor: string | null;
  expires_at: string | null;
  territories: string[];
  uses: string[];
  provider_id: string | null;
  request_id: string | null;
  derived_from: string[];
  recorded_by: string | null;
  synthetic: boolean;
}

export interface MediaTrackInfo {
  kind: "video" | "audio" | "other";
  codec_fourcc: string | null;
  codec: string | null;
  width: number | null;
  height: number | null;
}

export interface MediaInfo {
  format: "png" | "jpeg" | "gif" | "svg" | "wav" | "mp4" | "unknown";
  mime_type: string | null;
  kind: "image" | "audio" | "video" | "unknown";
  byte_size: number;
  sha256: string;
  width: number | null;
  height: number | null;
  aspect: string | null;
  duration_ms: number | null;
  video_codec: string | null;
  audio_codec: string | null;
  sample_rate_hz: number | null;
  channels: number | null;
  bits_per_sample: number | null;
  tracks: MediaTrackInfo[];
  audio_stats: Record<string, number> | null;
  problems: string[];
  inspected_by: string;
}

export interface StoredAsset {
  sha256: string;
  tenant_id: string;
  brand_id: string;
  byte_size: number;
  info: MediaInfo;
  provenance: MediaProvenance;
  label: string;
  duplicate: boolean;
}

export interface CreativeAssetList {
  items: StoredAsset[];
  synthetic: true;
}

export interface MediaValidationReport {
  rules_id: string;
  rules_status: string;
  verdict: "PASS" | "FAIL" | "UNVERIFIABLE";
  violations: string[];
  unverifiable: string[];
  checked: string[];
  approval_effect: "NONE";
}

export interface AssetValidateResponse {
  asset_sha256: string;
  report: MediaValidationReport;
  synthetic: true;
}

export interface ProposedCreativeProfile {
  profile_id: string;
  platform: "youtube";
  format: "short_video" | "long_video";
  version: number;
  status: "PROPOSED";
  approved_by: null;
  synthetic: true;
  width: number;
  height: number;
  aspect: string;
  fps: number;
  container: string;
  video_codec: string;
  audio_codec: string;
  min_duration_s: number | null;
  max_duration_s: number;
  safe_zone: Record<string, number>;
  caption_rules: Record<string, number>;
  thumbnail: Record<string, unknown>;
  chapter_rules: Record<string, number> | null;
  media_package_spec_id: string;
  pending_owner_fields: string[];
  derived_from: string[];
  note: string;
}

export interface CreativeProfilesView {
  items: ProposedCreativeProfile[];
  approved_count: number;
  status: "PROPOSED";
  synthetic: true;
}

export interface SubtitleCheckResponse {
  cues: number;
  errors: string[];
  valid: boolean;
  synthetic: true;
}

export interface RightsDecision {
  asset_sha256: string;
  publishable: boolean;
  status: "CLEARED" | "BLOCKED";
  reasons: string[];
}

export interface RightsCheckResponse {
  items: RightsDecision[];
  all_publishable: boolean;
  synthetic: true;
}
