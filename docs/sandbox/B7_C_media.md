# Batch 7 lane C: local media rendering (sandbox, pre-T00)

Status: IMPLEMENTED + TESTED in the sandbox. Independent review still needed (REVIEW_PENDING). Production HOLD; live publishing OFF; paid generation OFF (real image/speech refused at the gateway).

## What changed since B6 lane D
B6 produced manifests only. This lane renders real files from synthetic inputs and from existing W08/W09/W10 step outputs:
- PNG and JPEG static creatives.
- 16:9 and 9:16 thumbnails.
- H.264/AAC MP4s for YouTube Shorts and long-form.
- SRT and WebVTT sidecars, with subtitles also burned in.
- Synthetic audio beds and mixed audio.
- Poster frames and low-resolution preview MP4s.

Every file goes into the existing brand-scoped content-addressed `LocalAssetStore` and carries provenance, a rights decision and its sha256.

## Modules (`apps/backend/src/brain_nexus/media/render/`)
- `engine.py`: finds FFmpeg only through the dev-only `imageio_ffmpeg.get_ffmpeg_exe()`.
  - FFmpeg is always called with an argument list, never a shell. Each call has its own working directory, a timeout, `-nostdin` and `-protocol_whitelist file,pipe`.
  - `probe()` parses the output of `ffmpeg -i`.
  - If FFmpeg is missing, or `BN_MEDIA_RENDERER=off`, every video or audio render returns a structured `RENDERER_UNAVAILABLE`. Images still render, because they need only Pillow.
  - Text uses only Pillow's bundled default font (Aileron), so no host fonts are involved. The same font file is passed to libass through `fontsdir`.
- `image.py`: Pillow renders driven by config.
  - `SANDBOX_LAYOUT` is labelled "SANDBOX LAYOUT - NOT BRAND APPROVED - SYNTHETIC". It uses the `skills_creative.SANDBOX_STYLE` palette and is not a brand profile.
  - Checks on each text block:
    - safe area;
    - fit: the font shrinks down to a 24 px floor, and text that still doesn't fit is reported, never silently clipped;
    - WCAG contrast, using `skills_creative.LEGIBILITY`. Contrast over a background image is reported as not verified.
  - Sizes:
    - WhatsApp and YouTube static dimensions come from `CREATIVE_PROFILES`.
    - Thumbnails use the PROPOSED profiles: 1280x720 for 16:9 and 1080x1920 for 9:16. The dimensions can be changed.
- `audio.py`:
  - Deterministic SYNTHETIC tone or silence beds, written as pure-Python WAV.
  - Voice and music assembly in FFmpeg: the music is ducked under the voice with `sidechaincompress`, the mix is normalised with `loudnorm` (I=-16, TP=-1.5), then trimmed or padded to length.
  - A non-synthetic input needs CLEARED rights with an evidence reference. Otherwise the render stops with `RIGHTS_NOT_CLEARED`.
- `video.py`: turns scene stills plus audio plus SRT into an MP4.
  - Encoding: libx264 High profile, `yuv420p`, AAC 48 kHz stereo, `+faststart`.
  - Determinism settings: `-threads 1`, bitexact flags and no metadata. Identical inputs give identical bytes; this is tested.
  - Subtitles are burned in with libass. The module also makes the poster PNG and the low-resolution MP4 preview.
- `pipelines.py` is the API for the run pipeline and the UI (see the next section).
- `samples.py` builds synthetic W08/W09/W10 step outputs by running the real handlers.
- `apps/backend/scripts/render_samples.py --out <dir> [--small] [--long-ms N]` writes one of each artifact plus `manifest.json`. It refuses any output directory inside the repo.

## API for Lane H (`brain_nexus.media.render.pipelines`)
`ctx = RenderContext(store=LocalAssetStore(root), tenant_id, brand_id, as_of, workdir=None, use="youtube", palette=None, gateway=None, principal=None, correlation_id="render", registry=None)`

Every call below returns a `RenderBundle` with these fields:
- `status`: `RENDERED`, `RENDERED_WITH_ISSUES`, `RENDERER_UNAVAILABLE`, `FAILED` or `INPUT_INVALID`;
- `assets`: a list of `RenderedAsset`, each with `asset_sha256`, `mime_type`, dimensions, duration, codecs, provenance, rights, `publish_status="BLOCKED"` and `download_path`;
- `capability_runs`, `provider_tasks`, `checks`;
- `publish="BLOCKED"` and `approval_effect="NONE"`.

| Use | Call |
|---|---|
| Static creative (W10/W12) | `render_static_creative(ctx, *, headline, body="", footer="", profile_key="whatsapp:static_post", image_format="png", workflow_id="W10", image_task=None)` |
| W10 design | `render_w10_design(ctx, design: DesignOutput \| dict, *, profile_key="whatsapp:static_post")` renders one PNG per slide at the C024 element boxes |
| Thumbnail | `render_thumbnail(ctx, *, headline, variant="16:9" \| "9:16", image_format="jpeg", workflow_id=None, dims=None)` |
| Thumbnail from W08/W09 cover | `render_thumbnail_from_cover(ctx, cover: CoverOutput \| dict, *, fmt="short_video" \| "long_video", workflow_id="W09")` runs A20 C025 selection, then renders the selected concept |
| Shorts (W09) | `render_short_from_w09(ctx, storyboard: StoryboardOutput \| dict, captions: CaptionOutput \| dict \| None = None, *, audio_inputs=(voice, music), translations=(), dims=None, fps=None, burn_in=True, preview=True)` |
| Long-form (W08) | `render_longform_from_w08(ctx, storyboard, captions=None, *, ..., max_duration_ms=None)` |
| W12 WhatsApp | `render_static_creative(ctx, ..., profile_key="whatsapp:static_post", workflow_id="W12")` |
| Media capability | `invoke_capability(ctx, role_id, capability_id, workflow_id, inputs) -> CapabilityRun` |
| Provider (gateway only) | `request_image(ctx, ImageTask, provider_id="mock")`, `request_speech(ctx, VoiceTask, provider_id="mock")` |

The storyboard input is the A18 C022 step output, the captions are the A21 C031 output, and the cover is the A20 C056 output.

## HTTP (`/sandbox/v1/creative`; every route now has a typed `response_model`)
New routes:
- `GET /renderer`
- `POST /render/static`
- `POST /render/w10`
- `POST /render/thumbnail`
- `POST /render/video`
- `GET /assets/{sha}/download`

The download returns the bytes with their content type. Its headers are `X-Content-SHA256` (verified before the bytes are served), `X-Synthetic`, attachment disposition, `nosniff` and `no-store`. A tampered object returns 409; another brand gets 404; a client principal gets 403.

Rendering needs the `publisher` or `brand_editor` role and `BN_MEDIA_STORE_DIR`; without it the route returns 503.

The existing routes keep their exact response shapes; the B6 API tests pass unchanged.

**Contract change for regeneration:**
- new schemas: `CreativeProfilesResponse`, `SubtitlesResponse`, `SubtitleCheckResponse`, `CompositionResponse`, `TransformResponse`, `RightsCheckResponse`, `TaskPrepareResponse`, `PreparedRequestView`, `UploadedAssetResponse`, `AssetListResponse`, `AssetValidateResponse`, `RendererStatusResponse`, `RenderBundle`, `RenderedAsset`, `CapabilityRun`, plus the request bodies;
- the six new paths.

## Media capabilities connected to W08/W09/W10
These capabilities run from the owning step's pipeline through `invoke_capability`. It checks four things:
- registry `authorize_step` for the exact mapped triple;
- the role's tool allowlist;
- typed input and output;
- that the handler does not use a provider.

| Capability | Workflows | What it does in the pipeline |
|---|---|---|
| A19 C028 | W08, W09 | pacing on the storyboard actually rendered |
| A22 C063 | W08, W09 | encoding QA on the real MP4 metadata against the PROPOSED profile; a sample shorter than the long-form minimum, or reduced dimensions, is reported HELD |
| A21 C029 | W08, W09 | voiceover request spec (mock, not sent) plus QA of the audio actually muxed |
| A21 C032 | W08, W09 | localized WebVTT sidecars from human translations only |
| A20 C025 | W08, W09, W10 | thumbnail concept selection that drives the render |

Not connected:
- **A43 C030** is mapped only to W10 and W26, and no W10 or W26 render has audio. An attempt on W09 is DENIED (tested).
- **W06:** no media capability is mapped to a W06 step in the pinned registry. A W06 YouTube storyboard or cover has the same output types and can be passed to these functions.

Plans, step pins and digests are unchanged: no `planner.py` or `skills.py` edit, and no expected-value change.

## Provenance and rights
- Every rendered asset has `source="synthetic"`, `license_status="SYNTHETIC"`, `synthetic=true`, `derived_from` (the input hashes) and `recorded_by` (the actor). This is because every input is synthetic: the SANDBOX layout, the synthetic bed, or a mock result.
- `rights_decision` therefore returns BLOCKED.
- A non-synthetic render would get licence `UNKNOWN`, which is also BLOCKED.
- The YouTube profiles stay PROPOSED, and a C063 PASS has no approval effect.
- Mock image and speech outputs are references only (`used_in_render: false`). The real provider is refused (tested with the real gateway: `real_adapter_constructions == 0`), and a real voiceover without an approved voice is HELD.

## Licences (record; production decision PENDING_OWNER)
- **Pillow 13.0.0:** MIT-CMU (HPND).
- **imageio-ffmpeg 0.8.2:** BSD-2 wrapper. It bundles an FFmpeg 9.0.2 build configured `--enable-gpl --enable-version3`, with libx264 (GPL), libass and freetype. That makes it a GPLv3 binary: **sandbox and dev only, excluded from production images.** Production video rendering needs a licensing decision, such as an LGPL FFmpeg build with a separately licensed H.264 encoder, or a hosted renderer.
- **Aileron Regular** (bundled inside Pillow): CC0 according to Pillow's documentation. Verify before production.

## Storage, schema and S3
- No migration was added; `0016_media_assets` was not needed. The local store keeps its metadata as JSON next to each object.
- No S3-compatible client exists in the repo. Non-synthetic assets need an `s3://` store plus a `media_assets` table with:
  - forced RLS on the tenant;
  - UNIQUE (tenant_id, brand_id, sha256);
  - provenance and licence columns.

  Both are recorded as an infrastructure need.

## Tests
- `tests/test_b7c_render.py`: 15 tests, DB-free. Files are rendered in `tmp_path` and measured with Pillow, `ffmpeg -i` and `media.inspect`.
- `tests/test_b7c_creative_api.py`: 4 tests, DB-backed.

## Limits
- No real voice, music or footage is produced. Scenes are text cards on the SANDBOX layout.
- Rendering runs synchronously in the request thread pool, and there is no Temporal activity yet.
- A full-size Short of about 17 s renders in about 15 s on the dev laptop.
- Playback is not tested by a player. The decode used for the poster and preview is the only decode check.

## Proposed ADR text
"Sandbox media is rendered locally and deterministically (Pillow + a dev-only FFmpeg). Every rendered asset is content addressed and brand scoped, and it carries provenance and its sha256. Synthetic or rights-unknown assets are publish BLOCKED. Renderers return RENDERER_UNAVAILABLE when FFmpeg is absent. Image and speech generation runs only through the provider gateway, and mock outputs are never used as pixels."

## Rollback
Revert the lane C commits. Shared-file edits are limited to `sandbox/media_router.py`, which is lane-owned: `response_model`s plus the new routes. There is no migration and no persistent data. Assets live only under `BN_MEDIA_STORE_DIR`.
