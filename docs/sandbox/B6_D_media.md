# Batch 6 lane D: creative and multimedia pipeline (sandbox, pre-T00)

Status: IMPLEMENTED + TESTED in the sandbox. Independent review still needed (REVIEW_PENDING). Production HOLD; live publishing OFF; paid generation OFF.

## What exists
- `apps/backend/src/brain_nexus/media/` (standard library only, no new dependencies):
  - `inspect.py`: reads container headers from local bytes: PNG IHDR, JPEG SOFn, GIF, SVG root attributes (bounded regex, no XML parser), WAV RIFF (PCM peak/RMS/clipping/silence) and MP4/MOV boxes (`mvhd` duration, `tkhd` frame, `hdlr`, `stsd` fourcc). If a field can't be read it stays `None` and a problem is recorded; nothing is guessed.
  - `validation.py`: `MediaRules`, built from the existing **PROPOSED** YouTube Shorts and long-form profiles (`youtube_profiles.py`). A PASS has `approval_effect="NONE"`.
  - `subtitles.py`: generates cues from script segments and timings, renders SRT and WebVTT, parses them, and validates them under the existing `CAPTION_RULES`. It does no speech recognition and no machine translation.
  - `timeline.py`:
    - storyboards and scene edits (insert, move, remove, retime). Each edit bumps the version and sets `qa_invalidated`.
    - deterministic composition manifests (`MANIFEST_ONLY`, sha256, frame-snapped).
    - pacing report.
    - spec transformation. When a storyboard is too long, scenes are dropped and reported, never time-compressed. A frame change unbinds the scene assets.
  - `rights.py`: `Provenance` and `rights_decision`. The default licence status is `UNKNOWN`, which means BLOCKED. Synthetic assets are never publishable. CLEARED needs an evidence reference, the matching use, an unexpired licence, and provider and request ids for generated assets.
  - `store.py`: content-addressed local store scoped by tenant and brand.
    - Writes are atomic and idempotent. Reads check the content hash.
    - IDs are strict, so there is no path traversal. A lookup under another brand returns not found.
    - Recovery removes partial files and orphan objects.
    - Only synthetic assets get a `mock://` `MediaAssetRef`.
  - `preview.py`: two real local renders, both deterministic:
    - an SVG storyboard contact sheet (text is escaped);
    - a PNG layout wireframe (safe zone and headline band; no text or imagery).
  - `provider_tasks.py`:
    - builds `Operation.IMAGE` and `Operation.SPEECH` `ProviderRequest`s. Brief text goes in as an untrusted user message, and idempotency keys are brand scoped.
    - `submit` goes only through `ProviderGateway.execute`.
    - A real-provider voiceover with no owner-approved voice (`APPROVED_VOICES` is empty) is HELD and no request is built.
  - `jobs.py`: resumable, idempotent steps with an atomic journal.
    - A failed step leaves the journal at the last completed step, and `recover()` removes the orphans it stored. The re-run resumes at the failed step.
    - Changed inputs raise `JobConflict`: a corrected brief is a new job or version.
- `agents/central_brain/skills_media_b6.py`: six handlers (`uses_provider=False`) on those primitives.
- `sandbox/media_router.py` is mounted at `/sandbox/v1/creative`. It is not under `/sandbox/v1/media` because the existing `GET /sandbox/v1/media/{asset_id}` route would shadow it.
  - Endpoints: `GET /profiles` · `POST /subtitles` · `POST /subtitles/validate` · `POST /composition` · `POST /transform` · `POST /rights/check` · `POST /tasks/prepare` · `POST /assets` (raw body) · `GET /assets` · `GET /assets/{sha}` · `GET /assets/{sha}/validate`.
  - The asset endpoints need `BN_MEDIA_STORE_DIR` and return 503 when it is unset; there is no default directory.
  - Client principals are refused. Writes need `publisher` or `brand_editor`.

## Rendered locally vs manifest-only
- **Rendered locally:** the SVG storyboard contact sheet and the PNG layout wireframe.
- **Manifest only:** video, voiceover audio, final thumbnails or creatives, music, and encoding.
- **Inspected, not decoded:** uploaded files are checked from headers only. `C063` reports `playback_tested=false`.

## Capabilities made executable (registry `executable_pair`)
| Role | Capability (requirement) | Workflows | Notes |
|---|---|---|---|
| A19 | C028 Video edit pacing (CA44-C028) | W08, W09 | manifest and pacing; nothing rendered |
| A20 | C025 Thumbnail concept selection (CA44-C025) | W08, W09, W10 | clipping, bait and rights checks; PNG wireframe hash |
| A21 | C029 Audio quality and voice (CA44-C029) | W08, W09 | voiceover request spec (not sent), WAV QA; voice HELD |
| A21 | C032 Localization (CA44-C032) | W08, W09 | human translations only, glossary, source timing |
| A22 | C063 Video encoding and playback QA (CA44-C063) | W08, W09 | MP4 metadata checked against the PROPOSED profile; HELD with no export |
| A43 | C030 Music and sound effects clearance (CA44-C030) | W10, W26 | unknown licence is BLOCKED; cleared still needs an independent human |

Existing routes don't change. `planner.py` (lane D block) pins with `setdefault`:
- W08 steps 3, 4, 5, 7 → C052, C031, C056, C039
- W09 steps 3, 4, 5, 7 → C051, C031, C056, C039
- W10 steps 3, 4, 6 → C024, C033, C034
- W12 step 4 → C034
- W26 step 2 → C034

No workflow plan routes to the new pairs today. The handlers can be called directly, and `/sandbox/v1/creative` exposes the same primitives.

## Not implemented (missing dependency)
| Capability (requirement) | Missing dependency |
|---|---|
| A19 C053 Live stream preparation (CA44-C053) | an owner-approved YouTube channel with live-streaming entitlement, a stream-key vault reference, and live API scope. None exist, and no live account is authorized. |
| A19 C080 Reel creative (CA44-C080), A20 C081 Reel cover (CA44-C081), C082 Carousel sequencing (CA44-C082), C083 Feed visual/post (CA44-C083) | Instagram is not an authorized planning channel (`PLATFORM_LABELS` has whatsapp, youtube and portfolio only), and there is no owner-approved Instagram creative profile. |
| A19 C090 Facebook Reel/video (CA44-C090) | Facebook is not an authorized channel, and there is no approved Facebook profile. |
| A20 C115 Original chart and resource post (CA44-C115) | X is not an authorized channel, there is no approved X profile, and there is no source-data policy for original charts. |

## Owner decisions (PENDING_OWNER)
- Approve or replace the PROPOSED YouTube Shorts and long-form profiles. A PASS stays non-approving until then.
- Approve voices (`provider_tasks.APPROVED_VOICES`, empty today).
- Set the audio QA thresholds (`AudioRules`) and the pacing rules (`PacingRules`). Both are sandbox assumptions.
- Choose a rights registry and evidence source. Licence CLEARED is only what the owner records.
- Provision an object store (`s3://`) for non-synthetic assets.

## Schema needs
None in this lane: migration `0014_media_assets` was **not** added, because the local store keeps metadata next to the objects. When the s3 store is provisioned, a `media_assets` table should hold the metadata, with forced RLS on the tenant predicate, a UNIQUE (tenant_id, brand_id, sha256), and provenance plus licence columns.

## Proposed ADR text
"Media assets are content addressed and brand scoped. Licence status defaults to UNKNOWN, which blocks publication. Media steps produce manifests; only previews named in B6_D_media.md are rendered locally. Image and speech generation runs only through the provider gateway, and only for mock until a real provider is approved."

## Rollback
Revert the lane D commits. Shared edits are additive marked blocks:
- the lane D block at the end of `skills.py`;
- the lane D block at the end of `planner.py`;
- two lines in `app.py`;
- the expected-value updates in `test_cb_registry.py` (83 → 89) and `test_cb_skills.py` (adds the acceptance module `test_media_b6_skills`).

No migration and no data to roll back.
