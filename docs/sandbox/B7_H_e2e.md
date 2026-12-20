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

## Honest holds (current result: every scenario `COMPLETED_WITH_HOLDS`)
* **Stage 8 HELD** `FULL_RENDER_PENDING_LANE_C`: rendered today = SVG storyboard contact sheet, composition
  manifest, SRT + WebVTT (validated by the API), PNG layout wireframes. Not rendered: mp4, voiceover, final cover/slide
  images.
* **Stage 13 HELD** `POLICY_HOLD`: W18 refuses synthetic-only evidence. A real proposal needs recorded, approved
  first-party metrics, which cannot exist while publishing is OFF. Using `recorded_export` with invented numbers would
  fabricate evidence, so the runner does not do it.
* Stage 2 records W03 `HELD (NO_CANDIDATE_SIGNAL)` for the synthetic fixture signal. The stage passes because W02 ran
  and memory retrieval returned hits.

## Seams for main at integration (kept tiny)
* `scenarios/render_adapter.py::render(api, who, *, brand_id, kind, execution, out_dir) -> RenderResult`: swap the
  body for Lane C `media/render`, set `RENDERER`, and return `full_render=True` only for files that were really
  rendered. The stage then turns PASS. The test follows `full_render`.
* `scenarios/retrieval_adapter.py`: `search()` (memory search) and `plan_evidence()` (plan context refs). Set
  `BRAIN_MEMORY_LINKED` and return Lane F's retrieval provenance.
* `scenarios/claims_adapter.py::extract()`: today `brain_financial_claims` runs with no handle (deterministic
  fallback). Lane A swaps in the gateway path. The output model is unchanged.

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

## Finding (owner decision; not changed here)
Central Brain content approvals store `author_id = 'agent:A15'`, not the requesting human. An actor holding
`publisher` + `sandbox_approver` (for example dev.sh `sandbox-operator`) can request a W06/W09/W10 run and approve
the resulting content. I observed this in a lane exploration run: the decision returned 200 GO and
`separation_of_duties` reported `OK`. R16-02 currently holds for content only through role separation. Proposed fix
(core/central_brain owner): record the requesting actor, e.g. `requested_by` on the approval, and refuse
`is_self_decision(requested_by, actor)` in `decide_approval`. The production gate is not affected: it needs a
non-synthetic `release_human`.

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
