# B7-H: end-to-end product scenarios (sandbox, pre-T00)

**Status:** IMPLEMENTED + TESTED (lane), REVIEW_PENDING. Synthetic sandbox only: Production HOLD, live publishing OFF,
paid execution OFF, real cap 0. Nothing here publishes, spends or calls a real provider.

## What
`apps/backend/src/brain_nexus/scenarios/` chains the **existing** sandbox API into four scenarios and writes usable
artifacts (copy, scripts, subtitles, previews) and a report (Markdown + JSON) per scenario:

| Scenario | Workflow | Route |
|---|---|---|
| `whatsapp` | W06 standard pipeline on WhatsApp | `POST /calendar/entries` -> `POST /pipeline/runs` -> `/pipeline/runs/{id}/schedule` |
| `shorts` | W09 YouTube Shorts | `POST /calendar/entries` (short_video) -> `/generate` -> `/schedule` |
| `longform` | W08 YouTube long-form | same, `long_video` |
| `static` | W10 static creative | same, `static_post` on WhatsApp |

13 stages, each `PASS | HELD | BLOCKED | FAILED` with reason + evidence: 1 brand/property/channel selection
(`/context`, `/brands`, `/channels`) · 2 W02 backfill + W03 signals (synthetic_fixture connector) + memory search ·
3 Central Brain plan · 4 mock-provider draft · 5 financial claims (all `UNVERIFIED`) · 6 review step + deterministic
content policy · 7 creative specs · 8 rendering · 9 independent approval (requester refused, wrong hash refused,
schedule-before-approval refused, a different `sandbox_approver` principal with `human: false` decides, repeat
refused) · 10 W14 preparation (`NOT_PUBLISHED`, A29 `BLOCKED_BY_POLICY`) · 11 the approval's
`SANDBOX_NO_EXTERNAL_CALL` receipt · 12 W16 with synthetic, labelled observations (submitter `SELF_APPROVAL`
refused, independent GO) · 13 W18.

Negative checks in every scenario: unauthorized financial content blocked (guaranteed-return objective `DENIED`,
buy-signal entry `422 POLICY_BLOCKED`, an injected claim stays `UNVERIFIED` and the content policy `BLOCK`s it, no
`VERIFIED` claim in the approved payload) · real publishing refused (health `live_publishing:false`, `HOLD`, schedule
not published, receipts synthetic) · spending refused (`/spend` real cap 0, real reserved/consumed 0, `/providers`
no real provider enabled and 0 real calls, an `openai` image task is prepared but `sent:false`). The DB-backed test
also checks `publish_records`=0, `provider_requests`=0, only synthetic `mock` reservations, and every GO approval
`SANDBOX_SYNTHETIC`, `approver_human=false`, approver != author.

## Honest holds (after connecting Lane C and Lane F: every scenario `COMPLETED_WITH_HOLDS`)
* **Stage 8 is real rendering** through Lane C `media.render.pipelines`. Output goes to a `LocalAssetStore` under
  `<out>/<scenario>/store`; every file is read back, its sha256 is verified, and it is copied to
  `artifacts/media/`. Media per scenario:
  * WhatsApp: a `render_static_creative` PNG (`whatsapp:static_post`, W12).
  * W10: `render_w10_design` slide PNGs.
  * W09: `render_short_from_w09` MP4, poster, preview and WAV, plus a `render_thumbnail_from_cover` 9:16 JPEG.
  * W08: `render_longform_from_w08` 20 s sample (`LONGFORM_SAMPLE_MS`), plus a 16:9 JPEG.

  `full_render` is true only for verified MP4/PNG/JPEG. A bundle reported `RENDERED_WITH_ISSUES` puts the stage
  in HELD with the bundle's reason. This currently happens for W08: C063 encoding QA is HELD on the short sample
  ("1 encoding defect") and C028 pacing is NEEDS_REVIEW. Everything rendered is synthetic, `publish: BLOCKED`,
  `approval_effect: NONE`. The Batch 6 previews (SVG storyboard, API-validated SRT/VTT, wireframes) are still written.
* **Stage 13 HELD** `POLICY_HOLD`: W18 refuses synthetic-only evidence. A real proposal needs recorded, approved
  first-party metrics, which cannot exist while publishing is OFF. Using `recorded_export` with invented numbers would
  fabricate evidence, so the runner does not do it.
* Stage 2 records W03 `HELD (NO_CANDIDATE_SIGNAL)` for the synthetic fixture signal. The stage passes because W02 ran
  and memory retrieval returned hits.

## Memory (Lane F)
The seed goes through the existing review path. A human writer without the editor role ingests the four synthetic
knowledge notes (`brand_document`, financial domain, objective topic tags), so each starts PENDING. An independent
human editor then calls `MemoryIntelligence.review(..., "APPROVED")`. Only these chunks are `claim_support`.

`retrieval_adapter.plan_evidence()` reads the context item `memory_evidence`. The view exposes its status, source
and trust, but not its value. It also reads `result.memory_evidence` (W12/W09/W08: claim-support ids, per-chunk usage
and origin, grounding quality). `BRAIN_MEMORY_LINKED = True`. Observed: W09/W08 have 2 claim-support chunks, all
human-origin. The drafts cite 0 of them (`material_claims_citing_memory: 0`), because the existing `topic_knowledge`
items come first. W06 and W10 get the context item only, which is Lane F's scope.

## Seams
* Render: connected (above).
* Retrieval: connected (above).
* `scenarios/claims_adapter.py::extract()` still runs `brain_financial_claims` with no handle (deterministic
  fallback) until Lane A lands. The output model is the same.

## Script
`python apps/backend/scripts/run_scenarios.py --out <dir> [--scenario whatsapp|shorts|longform|static|all]`
* In-process (default) on a disposable DB from the `BN_ENV` config. It seeds a per-run synthetic brand, property and
  knowledge, plus random in-memory dev tokens. It refuses `bn_sandbox_dev` (and any persistent target) unless
  `--allow-persistent-sandbox` is passed.
* `--base-url URL --brand-id B [--property-id P]`: needs `--allow-persistent-sandbox`, because a remote backend can't
  be proven disposable. Tokens come from the env vars named by `--requester-token-env` / `--approver-token-env` /
  `--operator-token-env`. Values are never printed or written. The runner refuses an approver that is the requester,
  and a requester that holds `sandbox_approver`.
* Exit codes: 0 means no stage or negative failed (holds allowed), 1 means failures, 3 means refused.

## Finding (resolved by main)
Central Brain content approvals stored `author_id = 'agent:A15'`, so a requester holding `sandbox_approver` could
approve its own run. Main's R16-02 fix (merged) now refuses the requester with `SELF_APPROVAL`. The runner keeps
its own guard: it refuses a requester that holds `sandbox_approver`.

## Requirements / references
R16-02 (separation of duties), ADR-0017 (gateway order, zero cap), ADR-0020 (regulated content, signals HOLD),
ADR-0021 (`/sandbox/v1` provisional). Workflows exercised: W02, W03, W05 (calendar entry), W06, W08, W09, W10, W14,
W16, W18.

## Limits
No new endpoint, capability, migration or contract change. Synthetic data only. Artifacts are previews, not
publishable media.

## Rollback
Delete `apps/backend/src/brain_nexus/scenarios/`, `apps/backend/scripts/run_scenarios.py`,
`apps/backend/src/brain_nexus/tests/test_b7h_scenarios.py` and this file. Nothing else depends on them.
