# Final mission lane fm-4-media: media runtime, Range playback, codec alternatives (sandbox, pre-T00)

Status: IMPLEMENTED + TESTED in the sandbox; REVIEW_PENDING (independent human review needed). Production HOLD, live
publishing OFF, real spend cap 0. No provider was called; no secret was read. Tasks T08 (media factory) / T25 (asset
inventory); capabilities CA44-C025, C028, C029, C030, C032, C063.

## 1. Media handlers on the Central Brain runtime path
B9_2 listed A19 C028, A20 C025, A21 C029/C032, A22 C063 (W08/W09) and A43 C030 (W10/W26) as unreachable. They were in
fact called by the render pipelines through `pipelines.invoke_capability`, but that helper bypassed the engine (own
allowlist runtime, no plan validation, no evidence, nothing persisted). Now:
- `media/render/capability_runtime.py` builds a one-step `ExecutionPlan` for the exact triple at the step the role owns
  (W08/W09: A19 s3, A21 s4, A20 s5, A22 s7; W10: A20 s3, A43 s6; W26: A43 s2), mock spend / real cap 0, approval
  required, registry + plan digests, and runs `StepEngine.execute` (validate_plan, authorize_step, tool subset,
  inline-media guard on input and output, typed I/O, timeout, synthetic evidence receipt, AgentResult).
- `planner.py` (marked fm-4-media block): those capabilities are pin *alternatives* of exactly those steps; routing and
  every plan digest are unchanged (nothing added to `PLATFORM_STEP_CAPABILITY`; planner/W06 digest tests pass).
- Provider-backed implementations are refused before the engine (`SPEND_DENIED`). Failure classes map to
  DENIED / HELD / FAILED.
- Every run is persisted as a content-addressed JSON record (`media_capability_run.v1`) in the brand store and
  registered in `media_assets`; `CapabilityRun` gains `runtime, failure_class, execution_id, step_id, plan_sha256,
  evidence_id, evidence_digest, evidence_synthetic, manifest_version, workflow_version, record_sha256,
  record_download_path`.
- Human artefacts: C032 runs for every requested locale (`target_locales` on `/render/video` and `/localize`) and HOLDS
  a locale without a human translation; C030 uses only the stored provenance (upload = UNKNOWN => BLOCKED/HELD);
  C063 on a non-video is HELD `NO_RENDERED_MEDIA`.
- Records come from the actual asset: C063 from `inspect_bytes` of the stored/rendered MP4; C029 from the measured WAV
  plus EBU R128 loudness (`media/loudness.py`, FFmpeg `ebur128`, target -16 LUFS ±3 / TP -1 dBTP = the mixer's own
  loudnorm target, SANDBOX_ASSUMPTION_PENDING_OWNER, reported, never a failure). The provider-voice ingest
  (`production_b9.voiceover_from_speech`) now runs C029 on the decoded voice (W08/W09).

## 2. New / changed endpoints (`/sandbox/v1/creative`, typed, snake_case; writes need publisher/brand_editor)
| Route | Body | Response |
|---|---|---|
| `POST /qa/encoding` | `{asset_sha256, format, workflow_id: W08\|W09, manifest_duration_ms?}` | `MediaCapabilityResponse` |
| `POST /qa/audio` | `{asset_sha256, workflow_id: W08\|W09, script, language?, max_duration_ms?}` | `MediaCapabilityResponse` |
| `POST /localize` | `{workflow_id, source_segments[], target_locales[], translations[] (human), glossary[], source_asset_sha256?}` | `MediaCapabilityResponse` (+ `vtt_<locale>` assets) |
| `POST /audio/clearance` | `{workflow_id: W10\|W26, assets?: [{asset_sha256, role, title}]}` (empty = every stored audio asset) | `MediaCapabilityResponse`; 404 unknown asset; 422 nothing to clear |
| `POST /render/thumbnail/concepts` | `{workflow_id: W08\|W09\|W10, variant, concepts[{concept_id, headline, asset_sha256?, keywords[]}], template_id?, image_format?}` | `RenderBundle` (A20 C025 selects over stored imagery with stored provenance; selected concept composed via the brand template; no eligible concept => nothing rendered) |
| `GET /delivery/profiles` | — | `ProfilesReport` |
| `POST /render/delivery` | `{asset_sha256, profile_id?: vp9_opus_webm\|av1_opus_webm}` | `DeliveryApiResponse` |
| `POST /render/video` (changed) | `+ target_locales[]` | `RenderBundle` |
| `GET /assets/{sha}/download`, `/preview` (changed) | `Range`, `If-Range` | 200 / 206 (`Content-Range`) / 416 (`bytes */size`); `Accept-Ranges`, `ETag` always |
`MediaCapabilityResponse` = `{capability, workflow_id, status, reason, source_assets, runs: CapabilityRun[], assets,
synthetic, publish: BLOCKED, approval_effect: NONE}`. `/render/thumbnail` now registers its assets (was missing).
Range: scope, role and content hash are checked before any byte; single range only (multi-range or invalid syntax =>
full 200, as RFC 9110 allows); suffix and open ranges supported.

## 3. Codec licensing and delivery alternatives
Primary renders stay H.264/AAC MP4 (PROPOSED YouTube profiles). `BN_MEDIA_VIDEO_CODEC` selects a delivery transcode
profile (`h264_aac_mp4` default, `vp9_opus_webm`, `av1_opus_webm`); unknown => refused, never substituted. Public pages
read 2026-12-21 (web fetch, URL only): libvpx BSD-3-Clause + WebM Additional IP Rights Grant (royalty-free, Google's
necessarily-infringed claims, not further modifications, terminates on litigation); libopus BSD-3-Clause, royalty-free
grants from Xiph/Broadcom/Microsoft with termination clauses, other IETF disclosures per the page; libaom BSD-2-Clause +
AOM Patent License 1.0 (royalty-free for encoders/decoders, licensee licenses its own necessary claims and reproduces
the licence, defensive termination). trac.ffmpeg.org VP9 page blocked (not read). Nothing is decided:
`licence_decision: PENDING_OWNER`. Not legal advice.

Proposed production-image change for fm-7 (not applied): a build stage compiling FFmpeg from a pinned release tarball
(version and sha256 chosen by the owner) with `--disable-gpl --disable-nonfree --enable-shared --enable-libvpx
--enable-libopus --enable-libaom` (+ `--enable-libopenh264` only if option A of `B8_C_ffmpeg_licensing.md` is chosen),
copying `ffmpeg` + shared libs into the runtime image and setting `BN_FFMPEG_PATH=/opt/ffmpeg/bin/ffmpeg`,
`BN_MEDIA_FFMPEG_LICENSE_POLICY=lgpl_only`, `BN_MEDIA_VIDEO_CODEC=vp9_opus_webm`; ship the LGPL source offer and the
BSD/AOM notices. Without an H.264 encoder under `lgpl_only`, primary MP4 renders return RENDERER_UNAVAILABLE; making
VP9 the primary render requires the owner to change the PROPOSED YouTube profile codecs (C063 rules follow it).

## Blocked / remaining
| Item | Class | Dependency |
|---|---|---|
| FFmpeg build + codec choice, H.264 patent position | Pending owner decision / counsel | options A–E + delivery profile |
| Loudness target per platform | Pending owner decision | owner loudness policy |
| Human translations, music licences | External human artefacts | translator records, licence evidence refs |
| Real image/voice generation | Blocked by external authorization | billing approval, APPROVED cap |
| Playback test | Technically incomplete | no headless player; decode/probe only |

## Rollback
Revert the fm-4-media commits (no migration, no data change; run records are ordinary synthetic store assets).
