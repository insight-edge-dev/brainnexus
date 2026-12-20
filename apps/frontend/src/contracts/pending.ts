/**
 * LOCAL types for endpoints built by other Batch 6 lanes and not yet in packages/contracts/openapi.json.
 * Hand-written from the lane branches' response models (read-only):
 * - lane H `memory/sandbox_router.py` MemoryList + `memory/intelligence.py` row shapes   (/sandbox/v1/memory/*)
 * - lane E `sandbox/auth_router.py` AuthStatus / SessionView / LoginStartResponse / LogoutResponse   (/auth/v1/*)
 * - lane B `central_brain/intelligence/router.py` BrainTaskReadinessList + `base.py` BrainTaskReadiness
 * Main replaces these with generated types at integration (then delete this file). Do not add anything invented.
 */

// ---- lane H: brand memory (read-only) ---------------------------------------------------------------------------
export interface MemoryList<T> {
  brand_id: string;
  items: T[];
  real_embeddings: "DISABLED" | "ENABLED";
  embedder_id: string;
  synthetic: boolean;
}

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

// ---- lane E: auth (/auth/v1) ----------------------------------------------------------------------------------
export interface AuthStatus {
  oidc: "CONFIGURED" | "PENDING" | string;
  reason: string | null;
  login_available: boolean;
  rp_logout_available: boolean;
  session_cookie: string;
  dev_tokens_allowed: boolean;
}

export interface AuthSessionView {
  session_id: string;
  actor_id: string;
  roles: string[];
  scope: { tenant_id: string; brand_id: string | null; property_id: string | null };
  audience: "internal" | "client" | string;
  human: boolean;
  auth_method: string;
  idle_expires_in_s: number;
  absolute_expires_in_s: number;
}

export interface LoginStartRequest {
  redirect_uri: string;
  tenant_id: string;
  brand_id?: string | null;
  property_id?: string | null;
}

export interface LoginStartResponse {
  authorization_url: string;
  state: string;
  expires_in_s: number;
}

export interface CallbackRequest {
  state: string;
  code: string;
  redirect_uri: string;
}

export interface LogoutResponse {
  revoked: boolean;
  logout_url: string | null;
}

// ---- lane B: intelligence task readiness ------------------------------------------------------------------------
export interface BrainTaskReadiness {
  task_kind: string;
  title: string;
  template_id: string;
  template_version: string;
  operation: string;
  complexity: string;
  max_output_units: number;
  max_context_chars: number;
  repair_budget: number;
  input_schema: string;
  output_schema: string;
  fallback: "deterministic";
  tests: string[];
  model_ready: boolean;
  live_validated: false;
  blockers: string[];
}

export interface BrainTaskReadinessList {
  items: BrainTaskReadiness[];
  model_ready: number;
  live_validated: number;
  real_provider_calls: 0;
  checked_at: string;
  synthetic: true;
}

// ---- lane D: creative/media (/sandbox/v1/creative; routes declare no response_model) ---------------------------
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

export interface SubtitleCheckRequest {
  brand_id?: string | null;
  text: string;
  format: "srt" | "vtt";
  media_duration_ms?: number | null;
}

export interface SubtitleCheckResponse {
  cues: number;
  errors: string[];
  valid: boolean;
  synthetic: true;
}

export interface RightsCheckRequest {
  brand_id?: string | null;
  use: string;
  as_of: string;
  assets: { asset_sha256: string; provenance?: Partial<MediaProvenance> & { source: MediaSourceKind } | null }[];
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
