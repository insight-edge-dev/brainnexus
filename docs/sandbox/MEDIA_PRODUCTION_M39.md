# Media production (Mission 39 lane F, 2026-12-23)

Status: **sandbox, pre-T00**. Mock providers only. Nothing is published: every result carries `publish: BLOCKED` and `approval_effect: NONE`. Every render made with an unapproved brand style or a synthetic input is `synthetic: true`, and a synthetic render can never satisfy a gate. Work beyond RC4 is marked **PROPOSED**.

Code lives in `apps/backend/src/brain_nexus/media/composer/`:
- `spec`, `storyboard`, `brand`, `motion`, `compose`, `checks`, `package`, `request`, `produce`;
- `media/artifacts.py`;
- `sandbox/media_production_router.py`.

Tests:
- `tests/test_m39_media_production.py`, which needs no database;
- `tests/test_m39_media_production_db.py`, which uses the throwaway Postgres and Temporal.

## 1. Formats and per-format pipeline

`composer/spec.py` holds one `FormatSpec` per format. `spec_for` calls `publishing.platforms.descriptors.require_enabled`, so a disabled platform is refused with its own code (`PLATFORM_DISABLED`, …) before anything renders.

| key | platform | kind | frame | fps | duration | thumbnail | workflow | status |
|---|---|---|---|---|---|---|---|---|
| whatsapp_text | whatsapp | text | – | – | – | – | W12 | SANDBOX_CONFIG |
| whatsapp_static | whatsapp | image | 1080×1080 | – | – | – | W12 | SANDBOX_CONFIG |
| whatsapp_motion | whatsapp | video | 1080×1080 | 30 | 1–30 s | – | W12 | SANDBOX_ASSUMPTION_PENDING_OWNER |
| youtube_short | youtube | video | 1080×1920 (9:16) | 30 | 1–180 s (`formats.LIMIT`; the 60 s profile is reported as `profile_max_duration_s`) | 1080×1920 cover | W09 | PROPOSED |
| youtube_long | youtube | video | 1920×1080 (16:9) | 30 | 61–1800 s | 1280×720 | W08 | PROPOSED |
| static_post | (CREATIVE_PROFILES) | image | 1080×1080 | – | – | – | W10 | SANDBOX_CONFIG |
| carousel | (CREATIVE_PROFILES) | carousel | 1080×1080, 3–6 slides | – | – | – | W10 | SANDBOX_CONFIG |
| youtube_carousel | youtube | carousel | 1080×1080, 3–5 slides | – | – | – | W10 | SANDBOX_CONFIG |
| presenter_short / presenter_long | youtube | video + presenter section | as Short / Long | 30 | as Short / Long | as Short / Long | W09 / W08 | PROPOSED |

Every format goes through `produce.produce(ctx, ProductionRequest)`. That call reads inputs through the scope-checked store; a hash from another tenant or brand is `INPUT_ASSET_NOT_FOUND`. It then resolves the brand style (`brand.resolve_style`) and runs the per-kind pipeline:

- **text.** The WhatsApp body is built from the script and validated with `validation.validate_whatsapp`. The WhatsApp length limits are PENDING, so the result is `PRODUCED_WITH_FLAGS`.
- **image.** One brand-styled still is drawn with Pillow (chart scene, otherwise kinetic text), then checked by `checks.validate_image`: frame, mime, decode and size.
- **carousel.**
  - one slide per section, numbered `i/N`;
  - a contact sheet;
  - a sequence manifest.
  - Too many sections are refused with `SCRIPT_TOO_LONG_FOR_FORMAT`; slides are never truncated.
- **video.** Ten steps, in order:
  1. Probe the measured narration and presenter-clip durations (FFmpeg).
  2. Build a deterministic storyboard (`storyboard.build_storyboard`).
  3. Render each scene clip (Pillow PNG sequence, then FFmpeg).
  4. Join the clips with transitions (xfade/concat; offsets keep each scene's start).
  5. Mix the audio: narration placed with `adelay`, optional synthetic bed, `amix`, `loudnorm`, exact length.
  6. Time the subtitles from the narration placements (SRT and VTT).
  7. Do the final encode: h264/aac yuv420p, optional libass burn-in.
  8. Run the final validation.
  9. Render the thumbnail or cover, a poster and a preview.
  10. Store everything.

Every path then stores the **rights manifest**, the **validation report** and the **preview package**, and verifies the package after building it.

Result status:
- `PRODUCED`;
- `PRODUCED_WITH_FLAGS`, for human-review flags such as caption readability, loudness outside target or PENDING limits;
- `FAILED_VALIDATION`, when there is any hard violation.

### Storyboard (deterministic)

The storyboard always starts with an intro (1800 ms) and ends with an outro (2200 ms).

Each section becomes one scene of a fixed kind:
- `kinetic_text`;
- `bar_chart` / `line_chart`;
- `quote`;
- `presenter`.

Each scene's duration is `max(MIN_SCENE_MS[kind], 200 ms lead-in + narration + 350 ms tail)`, rounded up to whole frames.

Narration timing:
- A section with a measured narration duration (ElevenLabs from lane E, or the mock tone in tests) is budgeted from that measurement.
- Any other section is estimated from `words_per_second`.
- `narration_aligned` is true only when every narrated scene was measured.

Transitions are chosen by rule: the first scene is a cut, and each later transition lasts 400 ms.

Refusals:
- `SCRIPT_TOO_LONG_FOR_FORMAT`;
- `SCRIPT_TOO_SHORT_FOR_FORMAT`;
- `PRESENTER_SECTION_MISSING`;
- `NARRATION_TIMING_INVALID`;
- `FORMAT_NOT_VIDEO`;
- `CHART_PROHIBITED_IMAGERY`, for price/ticker/target-price wording on a chart.

Every chart needs a `source_ref`; there is no chart without a source.

`storyboard_sha256` is a digest of the whole body, so the same inputs always give the same storyboard.

### Brand-aware graphics

The palette and safe areas come from `templates.resolve_template` for the brand.

Text colour:
- A text colour that fails WCAG 4.5:1 against its background falls back to a compliant colour.
- `on_primary` is derived from the palette.

Fonts: only the bundled Aileron, or a brand font whose licence was verified. There are no system or network fonts.

Painters:
- intro and outro;
- kinetic text;
- animated bar and line charts;
- quote;
- lower third;
- a presenter placeholder.

A presenter clip gets a transparent lower-third overlay, and its last frame is held when the scene is longer than the clip.

### Presenter route (no lip-sync claim)

`produce.presenter_route_for(selection)` reads the lane E `provider_pipeline` selection:
- `external_audio_lipsync` / `provider_tts`: the clip's own audio is used.
- `assembly`: narration is laid over the presenter visuals by FFmpeg assembly, with **NO lip-sync**.

`lip_sync_claimed` is always `false`. For the external-audio route the note says it is provider-documented (HeyGen v3 `audio_asset_id`) and **not verified in the sandbox**.

Central Brain stage 14 (`production_b9c.presenter_pipeline_b`) runs as follows when the selection is `external_audio_lipsync` (`lip_sync()`):
- It obtains one narration per chunk through `POST /sandbox/v1/creative/voiceover/prepare`. In a real run this is ElevenLabs through the sole gateway; in a mock run it is the mock narrator.
- It does this **before** consent and reservation, so the billable key covers the audio.
- It submits `audio_sha256` / `audio_duration_ms` / `audio_provider` with each presenter task.
- The narration is stored in the segment state, so a resumed pass reuses the same audio.
- If no measured narration is available, the run holds with `PRESENTER_NARRATION_UNAVAILABLE` and nothing is submitted.
- Without that selection, behaviour is unchanged (the provider's own TTS).

## 2. Worker placement

- **Durable job types:** `production_render` (1800 s), `voiced_video` (900 s) and `delivery_transcode` (600 s) are `MediaJobWorkflow` job types. Their timeouts can be changed with `BN_MEDIA_JOB_TIMEOUT_<TYPE>_S`. Migration `0037_media_artifacts` widens the `media_jobs.job_type` check.
- **Queue mode:**
  - `media_job_execute` runs on the media queue and `core_media_job_finalize` on core.
  - `produce_dispatch`, `production_b9.render_voiced_video` and `delivery.transcode_delivery` dispatch through `remote.run_job` / `run_bundle` when `remote.should_dispatch(ctx)` is true (`BN_TEMPORAL_DISPATCH=queue`).
  - Dispatch never happens from inside a media worker (`bind_local_only`), so a media activity never waits on work that needs its own slot pool.
- **inprocess** (the development default) runs the same code in the API process.
- **Durable submission:** `POST /sandbox/v1/media/jobs` with `job_type: production_render` and `params` = `ProductionRequest`. The request is validated by the job layer, again on the worker.

## 3. Storage layout and integrity

Layout:
- **Local** (default): `BN_MEDIA_STORE_DIR/<tenant>/<brand>/objects/<sha[:2]>/<sha>`, plus `meta/`, plus `jobs/mj-<job>-a<attempt>.json`.
- **S3** (`BN_MEDIA_STORE_BACKEND=s3`; Garage in the dev stack; SigV4 via httpx, no new dependency):
  - `<prefix>/<tenant>/<brand>/objects/<sha>`;
  - `meta/<sha>.json`;
  - `jobs/<job>.json` (commit records, added in M39).
- Scope ids and hashes are validated, so there is no key traversal. Another tenant's key is never derived, and its metadata is never returned.

Write path and commit:
- Workers and finalize resolve the store with `media_jobs.job_store()`, which returns the local volume or S3.
- A job writes into a **local** per-job staging store; nothing reaches the brand store or the bucket before commit.
- `StagedStore.commit` puts every object and then **reads each one back and verifies its sha256**. On a mismatch it raises `AssetCorrupted` and writes no commit record.
- The commit record is written last.

Restart behaviour:
- A worker killed before commit leaves nothing in the store.
- A retry that finds a valid commit record (every output present and hash-valid) reuses it without rendering again.
- Test `test_media_worker_killed_before_commit_commits_nothing_and_another_worker_resumes` covers this.

Checksums:
- Reads always verify the sha256 (`AssetCorrupted`).
- The S3 PUT carries `x-amz-content-sha256`, and the ETag is checked against MD5.

Registration: `register_outputs` records the real backend and key (`backend='s3'`, `storage_key=<prefix>/<tenant>/<brand>/objects/<sha>`).

Worker credentials, **PROPOSED**:
- The worker guard still refuses every S3/AWS/provider credential.
- The one exception is the media artifact store's own key pair, `BN_MEDIA_S3_ACCESS_KEY_ID` / `BN_MEDIA_S3_SECRET_ACCESS_KEY`.
- That exception applies only when `BN_MEDIA_STORE_BACKEND=s3` **and** `BN_MEDIA_ARTIFACT_STORE_SCOPE=media-artifacts` are both set.
- The intent is a bucket-scoped, least-privilege key with no publish or provider authority. Owner review is required before any deployment.

Secure access (`media/artifacts.py`):
- **No public buckets and no pre-signed object-store URLs.** Bytes are served only by the backend.
- `POST /sandbox/v1/creative/production/artifacts/{sha}/access` mints an HMAC-SHA256 token over `(tenant, brand, sha, purpose, exp, nonce)`, with a TTL of at most 900 s.
- Signing key `BN_MEDIA_ACCESS_SIGNING_KEY` (at least 32 characters):
  - required in staging and production;
  - in development, a random key per process, so tokens die with a restart.
- `GET …/artifacts/content?token=` serves the bytes:
  - It takes the scope from the token.
  - It re-checks the access state on every read: registered in this brand, `ACTIVE`, not past retention, no active hold.
  - It returns `Cache-Control: private, no-store`, `X-Content-SHA256` and `nosniff`.

## 4. Rights model

Provenance:
- Every stored artifact has a `Provenance`.
- It is synthetic when the brand style is not owner-approved or any input is synthetic.
- `derived_from` holds the parent shas plus `ref:<source_ref>` entries: script/section/chart source refs, `voice_consent:<voice>`, the consent refs, and `presenter_consent:<avatar>`.

Rights manifest (`bn.rights_manifest.v1`):
- one record per input **and** per output;
- each record holds source, licence, consent status, provider and request ids, and the deterministic `rights_decision`;
- `publishable` is false unless every record is cleared, which never happens for synthetic artifacts;
- `missing_rights` refuses a production with any asset that has no record (`RIGHTS_RECORD_MISSING`).

Revocation (`artifacts.apply_revocation`, `POST …/artifacts/revocation-sweep`):
- It runs the M38 lane I sweep: direct holds on assets whose provenance references a tombstoned subject.
- It then propagates holds transitively along `provenance.derived_from` (`via='propagated'`).
- Every held asset is unservable (423 `ASSET_HELD_REVOKED_SOURCE`).
- **Synthetic** held assets are also soft-deleted (`SOFT_DELETED`, 410). Purge is requested when the tenant retention policy auto-purges synthetic assets.
- Non-synthetic held assets are listed as `needs_human_purge`.
- `physical_delete: NEVER_BY_CODE`, as in `retention.py`.

Retention: each registered output gets `retention.load_policy(tenant).days_for(...)`. The expiry sweep is unchanged (`/sandbox/v1/creative/lifecycle/sweep`).

## 5. Validation thresholds (`composer/checks.THRESHOLDS`)

| check | threshold | on failure |
|---|---|---|
| frame | exactly the produced frame (profile ÷ scale, even) | FAIL |
| fps | ±0.01 | FAIL |
| codecs | h264 video, aac audio, yuv420p | FAIL |
| duration | storyboard ± (1 frame + 40 ms); format min/max | FAIL |
| decode | full decode with no error | FAIL |
| loudness | −16 LUFS ±3 LU, true peak ≤ −1 dBTP (EBU R128, `ebur128 peak=true`) — **SANDBOX_ASSUMPTION_PENDING_OWNER** | flagged (PASS_WITH_FLAGS), never silently passed |
| subtitle sync | every cue inside its scene window ± 50 ms, no overlap, none after the media end | FAIL |
| caption readability | CAPTION_RULES reading speed / line length | flagged (human review) |
| thumbnail | YouTube cover rules (PROPOSED): 1280×720 long-form / 1080×1920 Shorts, jpeg/png, ≤ 2 MB | FAIL |
| still / slide | frame, mime, decode, size ≤ 5 MB | FAIL |

**Preview package** (`bn.preview_package.v1`):
- a deterministic zip with fixed timestamps and order;
- contents: `files/<role>.<ext>`, `manifest.json`, and `CHECKSUMS.sha256`;
- `verify_package` re-hashes every file and the manifest;
- masters above 24 MB are listed by hash and not inlined.

## 6. Routes (new or changed; the contract is regenerated centrally)

New, `/sandbox/v1/creative/production`:
- `GET /formats`
- `POST /render`
- `POST /artifacts/{sha}/access`
- `GET /artifacts/content`
- `POST /artifacts/revocation-sweep`

Changed: `POST /sandbox/v1/media/jobs` and `GET /sandbox/v1/media/jobs?job_type=` now accept `production_render`, `voiced_video` and `delivery_transcode`.

## 7. Limitations (honest)

**Unverified.** Nothing reached a real provider, a real bucket or a platform. These need live validation:
- loudness targets (PENDING_OWNER);
- WhatsApp text limits;
- the WhatsApp motion 30 s bound;
- YouTube thumbnail rules (PROPOSED).

**Lip-sync** for supplied audio is documented by the provider but not verified here. The assembly route never claims it.

**Presenter clips in tests** are FFmpeg `testsrc` mock clips: no avatar, no likeness.

**Tests are tiny renders** (1/8–1/16 frame, 4–8 fps). Full-resolution render time and memory have not been profiled.

**Content addressing:**
- Identical bytes share one asset row, which keeps the provenance of its **first** registration.
- If the first production lacked a source ref, a later identical render with that ref does not add it.
- Direct holds therefore follow the stored provenance. Propagated holds still follow `derived_from`.

**Deployment shape not exercised:**
- S3 for workers is tested with the in-memory S3 mock and the worker guard. A two-host deployment with a real Garage bucket has not been run.
- The scoped worker key is PROPOSED and needs owner review.

**Generated frontend types and `packages/contracts`** have not been regenerated in this lane (central step).
