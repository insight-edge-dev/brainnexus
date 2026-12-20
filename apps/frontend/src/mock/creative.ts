/**
 * SYNTHETIC lane D creative samples for Offline Demo Mode (shapes: contracts/pending.ts, from batch6/b6-d-media).
 * The profile mirrors the backend's PROPOSED Shorts profile values (skills_video.SHORTS_PROFILE / CAPTION_RULES); it
 * is a proposal, never an approval (approved_count 0). The asset is a synthetic placeholder PNG record: inspected
 * from headers only, never decoded or played, and its licence is SYNTHETIC (never publishable). Not evidence.
 */
import type { AssetValidateResponse, CreativeAssetList, CreativeProfilesView } from "../contracts/pending";

const SHA = "a".repeat(64);

export const MOCK_CREATIVE_PROFILES: CreativeProfilesView = {
  items: [
    {
      profile_id: "proposed.youtube_shorts.visual.v1",
      platform: "youtube",
      format: "short_video",
      version: 1,
      status: "PROPOSED",
      approved_by: null,
      synthetic: true,
      width: 1080,
      height: 1920,
      aspect: "9:16",
      fps: 30,
      container: "mp4",
      video_codec: "h264",
      audio_codec: "aac",
      min_duration_s: null,
      max_duration_s: 60,
      safe_zone: { top_px: 220, bottom_px: 420, left_px: 60, right_px: 140 },
      caption_rules: { max_chars_per_line: 42, max_lines: 2, max_chars_per_second: 17.0, min_cue_s: 1.0 },
      thumbnail: { width: 1080, height: 1920, aspect: "9:16", layout: "brand_template_centered" },
      chapter_rules: null,
      media_package_spec_id: "sample.w09.package",
      pending_owner_fields: ["brand_palette", "typeface", "typeface_license", "permitted_rights", "approval_id"],
      derived_from: ["skills_video.SHORTS_PROFILE", "skills_video.CAPTION_RULES"],
      note: "PROPOSED by the sandbox from existing W08/W09 sandbox specifications; not an owner decision (offline sample).",
    },
  ],
  approved_count: 0,
  status: "PROPOSED",
  synthetic: true,
};

export const MOCK_CREATIVE_ASSETS: CreativeAssetList = {
  items: [
    {
      sha256: SHA,
      tenant_id: "tenant-synthetic-1",
      brand_id: "brand-synthetic-a",
      byte_size: 2048,
      label: "sample layout wireframe",
      duplicate: false,
      info: {
        format: "png",
        mime_type: "image/png",
        kind: "image",
        byte_size: 2048,
        sha256: SHA,
        width: 1080,
        height: 1920,
        aspect: "9:16",
        duration_ms: null,
        video_codec: null,
        audio_codec: null,
        sample_rate_hz: null,
        channels: null,
        bits_per_sample: null,
        tracks: [],
        audio_stats: null,
        problems: [],
        inspected_by: "stdlib-header-parser.v1",
      },
      provenance: {
        source: "synthetic",
        license_status: "SYNTHETIC",
        license_evidence_ref: null,
        licensor: null,
        expires_at: null,
        territories: [],
        uses: [],
        provider_id: null,
        request_id: null,
        derived_from: [],
        recorded_by: "sample-operator",
        synthetic: true,
      },
    },
  ],
  synthetic: true,
};

export const MOCK_CREATIVE_VALIDATE: AssetValidateResponse = {
  asset_sha256: SHA,
  report: { rules_id: "sample.youtube.short_video.cover", rules_status: "PROPOSED", verdict: "PASS", violations: [], unverifiable: [], checked: ["mime", "width", "height", "aspect"], approval_effect: "NONE" },
  synthetic: true,
};
