# Batch 9 lane 4: media production completion (sandbox, pre-T00)

Status: IMPLEMENTED + TESTED in the sandbox; REVIEW_PENDING (independent review needed). Production HOLD, live publishing
OFF, real spend cap 0. No provider was called; "provider" inputs in tests are hand-built fakes in the documented shapes.
Scope: task T08 (Media factory) and T25 (asset inventory) sandbox work; media capabilities C024, C025, C028, C029,
C030, C032, C063 are exercised by the existing pipelines. **No new executable (role, capability, workflow) pairs.**

## What was added
| Area | Module | Behaviour |
|---|---|---|
| FFmpeg deployment | `media/render/ffmpeg_caps.py`, `engine.py`, `video.py` | `BN_FFMPEG_PATH` (absolute; exclusive, no fallback to the dev wheel). Probe: version, configure flags, `--enable-gpl` / `--enable-nonfree` / `--enable-version3`, `licence_class` (a reading of flags, never a decision: `licence_decision=PENDING_OWNER`), binary sha256, encoders, decoders, filters. `BN_MEDIA_FFMPEG_LICENSE_POLICY=lgpl_only` refuses a GPL/nonfree build and libx264. `BN_MEDIA_H264_ENCODERS` preference (libx264, libopenh264, h264_qsv, h264_amf, h264_nvenc, h264_mf), each verified by a 3-frame trial encode; none usable → `RENDERER_UNAVAILABLE`. Without libass the captions ship as sidecars only (`render_info`). |
| Provider images | `media/provider_assets.py` | Images API `data[].b64_json` (strict base64) or `url` (only via an injected authorized fetcher + https allow-list; default refuses `IMAGE_URL_FETCH_NOT_AUTHORIZED`). Pillow verify + decompression-bomb bound; WebP → lossless PNG. Stored content-addressed with `Provenance(source=provider_generated, license_status=UNKNOWN, provider_id, request_id)`, model id in `recorded_by` + label. Mock/synthetic answers and missing ids are refused. Gateway `MediaAssetRef`s are re-hashed before ingest. |
| Provider speech | `provider_assets.ingest_provider_speech`, `production_b9.voiceover_from_speech` | mp3/wav/flac/aac/opus bytes (sniffed vs declared mime) → original + decoded 48 kHz WAV; duration measured; script cues re-timed to the measured duration; SRT/VTT; sync report; optional ducked mix over a SYNTHETIC bed. `production.prepare_voiceover` ingests a **non-synthetic** gateway answer automatically; the mock path stays the labelled "NOT a voice" placeholder. |
| Voiced video | `production_b9.render_voiced_video` | Shorts (W09) / long-form (W08) with the provider voice ducked (sidechaincompress) under a bed, voice-timed captions burned in + sidecars, poster + preview. Provider voice with UNKNOWN rights may be mixed only into an internal preview (`allow_uncleared_provider_voice`); music still needs CLEARED rights. |
| Thumbnails | `production_b9.compose_thumbnail` | Any stored PNG/JPEG (provider, upload, render) + headline through a template's safe area, palette and font. Text over an image is never reported contrast-OK (human review). |
| Brand templates | `media/templates.py`, `image.py` | Default `sandbox.template.v1` = SANDBOX_NOT_BRAND_APPROVED. Owner profiles from `BN_BRAND_TEMPLATES_FILE`; fonts under `BN_BRAND_FONTS_DIR`, sha256-pinned, licence in {OFL-1.1, Apache-2.0, CC0-1.0, UFL-1.0, MIT}. `APPROVED_BY_HUMAN_RECORD` only from a complete human record (kind human, approver ≠ author, not system/agent/service/ai). No code path writes an approval; the API is read-only. |
| Retention | `media/retention.py`, router `_registered` | Per-tenant policy file `BN_MEDIA_RETENTION_FILE` (synthetic / provider-generated / other days, 1..3650; invalid → defaults + error). Sweep: expire due assets; request purge only for synthetic assets when the tenant policy allows; non-synthetic listed for a human. `physical_delete: NEVER_BY_CODE`. No migration (0016 columns suffice). |
| Infra fix | `pipelines.stage_audio` | `audio_inputs` were never staged into the render workdir (assemble requires it); now copied with hash re-check. |

## UI contract (`/sandbox/v1/creative`, typed; client principals 403; writes need publisher/brand_editor)
| Route | Body / query | Response |
|---|---|---|
| `GET /renderer/capabilities` | — | `RendererCapabilitiesResponse` {capabilities: FFmpegCapabilities, env (names), owner_decision PENDING_OWNER, production_image_ffmpeg NOT_INCLUDED} |
| `GET /templates` | `brand_id?` | `TemplatesResponse` {items: ResolvedTemplate[] (status, brand_approved, palette, font_family, safe_areas, label, problems), approval_by_code NEVER} |
| `POST /render/thumbnail/compose` | `{headline, variant: 16:9\|9:16, base_asset_sha256?, template_id?, image_format?}` | `RenderBundle` kind `thumbnail`; `checks.template`, `checks.base_image.rights` |
| `GET /retention` | `brand_id?` | `RetentionPolicyResponse` |
| `POST /lifecycle/sweep` | `{brand_id?}` | `RetentionSweepResponse` {expired, purge_requested, purge_needs_human_request, physical_delete} |
| `POST /image/generate` (changed) | unchanged | `provider_generated_pixels: bool`, `synthetic: bool`, new `ingested` (only for a non-synthetic answer with a bound asset reader) |
| `GET /assets/{sha}/preview` (changed) | — | also `audio/mpeg` |
Contract changes for regen: the routes above, `MediaInfo.format` gains `mp3`, `ImageGenerateResponse` widened.

## Blocked / not done
| Item | Type | Missing dependency |
|---|---|---|
| Real image / voice generation | External | Billing approval, APPROVED cap, owner image ceiling; speech: no current `/v1/audio/speech` model (B8_A) |
| API ingest of real provider output | Technical (integration) | The gateway's OpenAI adapter must be built with a reader the media router can bind (`RenderContext.asset_reader`); Lane 1/main wiring. No byte-upload route labels anything provider-generated (by design). |
| Local-store refs for real assets | Technical (Lane 1 type) | `MediaAssetRef.storage_ref` allows only `s3://`/`mock://`; ingestion uses store records, not refs |
| Production FFmpeg | External (owner) | Licence choice A–E (`B8_C_ffmpeg_licensing.md`); nothing added to any image |
| Brand templates/fonts | External (owner) | Brand palette, licensed fonts and a human approval record |
| Physical purge | External (owner) | Human purge approval + owner operation |

## Owner decisions
1. FFmpeg distribution + encoder (set `BN_FFMPEG_PATH`, `BN_MEDIA_FFMPEG_LICENSE_POLICY`, `BN_MEDIA_H264_ENCODERS`); counsel on H.264 patents. On this dev host `h264_mf` (MediaFoundation) passes the trial encode, but the bundled binary itself is GPLv3.
2. Brand template profiles, fonts and approval records. 3. Retention days per tenant and the purge procedure.

## Rollback
Revert the lane 4 commits; no migration, no data change (retention only alters `retention_days` for newly registered assets).
