# Batch 8 lane C: media and content production (sandbox, pre-T00)

Status: IMPLEMENTED + TESTED in the sandbox. Independent review still needed (REVIEW_PENDING). Production HOLD; live publishing OFF; real image/speech generation refused at the gateway; every output is synthetic and publish BLOCKED.
Requirements touched: CA44-C024, C025, C028, C029, C030, C032, C063 (media capabilities; no new executable pairs).

## 1. Long-form C063 HELD: root cause and fix
- **What C063 measured.** The Batch 7 long-form MP4 was `duration 17900ms below 61000ms`. That is the PROPOSED long-form minimum, and it was the only violation: codec, frame size, pixel format and audio were all correct.
- **Why the file was short.** The scenario rendered a 20 s *sample* (`LONGFORM_SAMPLE_MS`), and whole shots were dropped from it, leaving 17.9 s. A full-length render was too slow for a sample to be avoided:
  - every still was decoded, scaled and padded once per output frame (`-loop 1`);
  - x264 ran on a single thread;
  - the WAV QA computed its PCM statistics in pure Python.
  The synthetic W08 sample script itself also timed at only 32 s.
- **Fix (encode, not check).** The C063 check is unchanged.
  - `video.render_timeline` now uses the ffconcat demuxer, so each still is decoded once, and the `fps` filter repeats frames.
  - Frames are snapped to 1/fps, and the timeline is trimmed exactly to the frame count.
  - `-tune stillimage` is used, with a fixed `-threads 4` (deterministic for a fixed count; tested).
  - `inspect._pcm_stats` uses C-level array and bytes operations. The values are identical to before (tested).
  - The W08 sample beats are timed at 8 s or more, giving 72 s.
  - The low-res preview now sets `setsar=1`. A rounded side had produced a 359-px display width.
- **Result.**
  - A full 1920x1080 72 s W08 render takes about 25 s, down from about 63 s for 81 s.
  - ffmpeg reports H.264 yuv420p 30 fps with AAC 48 kHz stereo, and the duration equals the storyboard.
  - C063 returns PASS → NEEDS_REVIEW, with `approval_effect` NONE.
  - A caller-requested sample below the minimum is now named as such in `checks.sample_truncated` and `checks.below_profile_minimum` and in the reason. It is still HELD.
  - A sample never exceeds `max_duration_ms`.
- **Integration action (file not owned by this lane).** `scenarios/render_adapter.py` must stop passing `max_duration_ms=LONGFORM_SAMPLE_MS`. The scenario's 125.8 s storyboard then renders in full and stage 8 is no longer HELD on encoding.

## 2. New production functions (`media/render/production.py`)
- `render_carousel` (W10) renders:
  - ordered slide PNGs; it refuses fewer than 2 slides or slides not numbered 1..N in order;
  - a contact-sheet PNG;
  - a sequence-manifest JSON;
  - an optional slideshow MP4.

  The slideshow audio runs **A43 C030 W10** clearance on the audio actually muxed into it. A synthetic bed is HELD/BLOCKED. C030 runs only on the pinned-registry triples W10 and W26.
- `prepare_voiceover`:
  - builds the gateway speech task. It is prepared only, unless a gateway is bound: mock answers with a reference, and a real provider without an approved voice is HELD.
  - writes a placeholder WAV labelled "SYNTHETIC voiceover placeholder … NOT a voice, NOT AI-generated speech";
  - writes SRT and VTT cues timed from the script or timeline, plus a timed-script JSON;
  - runs A21 C029 only for W08 and W09.
- `subtitle_sync_report` is deterministic and uses no ASR.
  - Timing errors: overlap, end before start, a cue past the media end, a cue outside its shot window.
  - Readability findings (CAPTION_RULES) are reported separately as warnings.
  - Every video render now carries `checks.subtitle_sync` against the *measured* duration.
- `render_w06_static`: no media capability is mapped to a W06 step, so only the render runs.
- `generate_image` goes through the gateway only. Its result is a reference; `provider_generated_pixels` is always false, and mock output is never used as pixels.

## 3. Storage
- **S3-compatible store** (`media/s3_store.py`):
  - same interface as `LocalAssetStore`; path-style requests; stdlib SigV4, checked against AWS's documented example signatures; the installed httpx.
  - selected with `BN_MEDIA_STORE_BACKEND=s3` plus `BN_MEDIA_S3_{ENDPOINT,BUCKET,REGION,PREFIX,ACCESS_KEY_ID,SECRET_ACCESS_KEY}`. Local stays the default.
  - an http endpoint is allowed only on loopback; credentials are `SecretStr` and never appear in repr or errors.
  - Tests use `httpx.MockTransport` only. The real Garage endpoint was **not exercised** (no credentials; lane rules).
- **Lifecycle** (migration `0016_media_assets`, down_revision `0015_memory_spaces`):
  - `media_assets` holds an immutable registry row per asset. UNIQUE (tenant, brand, sha256). CHECK: synthetic ⇔ SYNTHETIC licence, and `rights_status` may be non-BLOCKED only when the licence is CLEARED, so unknown rights block publish.
  - `media_asset_events` is append-only. A guard trigger enforces the state machine ACTIVE → SOFT_DELETED ↔ ACTIVE, ACTIVE → EXPIRED, and {SOFT_DELETED, EXPIRED} → PURGE_PENDING. It also refuses a scope mismatch and a non-human actor on a non-synthetic asset, and serializes transitions with an advisory lock.
  - Both tables have FORCE RLS with the brand predicate. The app role has SELECT and INSERT only, and `forbid_mutation` triggers refuse UPDATE, DELETE and TRUNCATE.
  - Nothing is ever physically deleted. Purge is an owner operation (PENDING).
  - The default retention of 90 days is a sandbox value; production retention is PENDING_OWNER.
  - Every render route now registers its assets.

## 4. UI contract (`/sandbox/v1/creative`; all typed; client principals 403; writes need publisher or brand_editor)
| Route | Body / query | Response |
|---|---|---|
| `POST /render/carousel` | `{design: DesignOutput, profile_key: whatsapp:carousel\|youtube:carousel, slideshow?, slide_ms?, width?, height?}` | `RenderBundle` kind `carousel`; asset roles `slide_N`, `contact_sheet`, `sequence_manifest` (application/json), `slideshow`, `audio` |
| `POST /render/w06` | `{headline, body?, footer?, image_format?}` | `RenderBundle` (workflow W06) |
| `POST /voiceover/prepare` | `{task_id, segments[] \| storyboard, workflow_id?, voice_id?, provider_id=mock, language, submit=false}` | `RenderBundle` kind `voiceover`; roles `voiceover_placeholder`, `srt`, `vtt`, `voiceover_script`; `checks.subtitle_sync`; `provider_tasks[0].decision` |
| `POST /subtitles/sync` | `{text, format: srt\|vtt, media_duration_ms, windows?: [[start,end]]}` | `SubtitleSyncResponse` (`in_sync`, `errors`, `readability_warnings`…) |
| `POST /image/generate` | `{image: ImageTask, provider_id=mock, submit=false}` | `ImageGenerateResponse` (`decision`, `asset` ref, `provider_generated_pixels: false`) |
| `GET /assets/{sha}/preview` | `brand_id?` | inline bytes for png, jpeg, gif, mp4, wav and vtt, with `X-Content-SHA256` and a CSP sandbox; 415 for other types |
| `GET /lifecycle` | `brand_id?` | `LifecycleListResponse` (`items: MediaAssetRecord[]`, `store_backend`) |
| `GET /assets/{sha}/lifecycle` | `brand_id?` | `AssetLifecycleResponse` (`asset`, `history`, `publish` {eligible, status, reasons}) |
| `POST /assets/{sha}/lifecycle` | `{action: soft_delete\|restore\|request_purge, reason?}` | `AssetLifecycleResponse`; 409 on an illegal transition |
| `POST /lifecycle/expire` | `{brand_id?}` | `{expired}` |

`submit=true` sends the task through `ProviderGateway`: mock answers, and every real provider is refused. The default is to prepare only, so no provider_requests rows are written.

## 5. Demo set
```
apps/backend/.venv/Scripts/python.exe apps/backend/scripts/render_samples.py --out <dir outside the repo> [--small]
```
This renders the WhatsApp W06 and W12 static posts, the W10 static and carousel (with slideshow), the 16:9 and 9:16 thumbnails, Shorts, the **full-length** long-form, and the voiceover. It writes `manifest.json` and `verification.json`. Every file is re-read, its sha256 recomputed, and it is measured with Pillow or `ffmpeg -i` (dimensions, codecs, duration, AAC track). Full size: 32/32 OK in about 40 s.

## Not done / blocked
| Item | Blocker |
|---|---|
| Real image or voice generation | External: an approved provider, voice and spend cap. |
| Real S3 round trip | External: Garage credentials for the media bucket; no test may reach it. |
| Production FFmpeg | Owner licence decision; see `B8_C_ffmpeg_licensing.md`. |
| Scenario stage 8 un-HELD | Integration: the one-line change in `render_adapter.py`. |
| A43 C030 for W12 | Registry: not executable for W12, and W12 has no audio render. |
| Playback test | Technical: no player; only decode for the poster and preview. |

## Rollback
1. Revert the lane C commits.
2. Downgrade `0016_media_assets`, which drops both tables and the guard function. Data in them is sandbox registry rows only; the assets stay in the store.
3. The shared-file edit is limited to the lane-owned `sandbox/media_router.py`.
