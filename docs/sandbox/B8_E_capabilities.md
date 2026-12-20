# Batch 8 lane E: remaining capabilities, routing proposals, analytics interfaces, W25 revision (sandbox, pre-T00)

Status: **IMPLEMENTED + TESTED** in the sandbox, REVIEW_PENDING (a named independent reviewer is required). Nothing
is published, deployed, fetched, billed or approved. All outputs are sealed `Evidence` records with `synthetic: true`
and `applied: false`. Remaining items: `REMAINING_REQUIREMENTS.md` / `.csv`.

## Counts

| Measure | Before (B7) | After |
|---|---|---|
| Executable roles | 61/65 | 61/65: A07, A30, A31 and A32 stay blocked (see matrix) |
| Executable capabilities | 124/185 | **135/185** (+11) |

## New executable pairs (each one is a format variant; default plans keep the Batch 6 pins)

| WF step | Pair | Format (`W13Input.variant` / `W15Input.variant`) | Ticket (docs/h0) |
|---|---|---|---|
| W13.1 | A23 C076 Cannibalization diagnosis | `cannibalization` | BUILD-C076 (T040, CA44-C076) |
| W13.2 | A24 C069 XML sitemap | `sitemap` | BUILD-C069 (T034) |
| W13.2 | A24 C071 Structured data | `structured_data` | BUILD-C071 (T034) |
| W13.2 | A24 C074 Mobile/page experience | `page_experience` | BUILD-C074 (T034) |
| W13.3 | A25 C072 Image SEO | `image_seo` | BUILD-C072 (T033) |
| W13.3 | A25 C073 Video SEO pages | `video_seo` | BUILD-C073 (T033) |
| W13.3 | A25 C075 Content freshness | `content_freshness` | BUILD-C075 (T033) |
| W15.1 | A33 C059 Playlists and related videos (YouTube) | `playlists` | BUILD-C059 |
| W15.3 | A35 C060 End screen / profile links (YouTube) | `end_screen` | BUILD-C060 (T048) |
| W15.7 | A38 C062 Video search diagnostics (YouTube) | `youtube_diagnostics` | BUILD-C062 |
| W15.7 | A38 C103 Channel performance review (WhatsApp) | `whatsapp_channel_review` | BUILD-C103 |

RC4 sources:
- `roleMappings` (role, capability, W13|W15).
- `workflows[W13|W15].steps[i].owner`.
- `capabilities[Cxxx].inputs/execution/validation/metric`.

Spec gates kept:
- No harm is inferred from overlap alone.
- Unknown status is excluded from the sitemap, which is never submitted.
- Markup must match page-visible facts, and fabricated ratings are refused.
- Nothing unobserved passes, and no threshold is invented.
- Image rights must be verified (HELD when unknown).
- A video must be visible and distinct, and indexing stays unknown.
- An update needs a genuine reason, with no date-only refresh.
- Only approved, active assets are placed.
- Shorts end-screen limitation applies; unverified account eligibility is HELD; disclosure is required.
- YouTube segments are never merged; public play counts are not engaged views; no derived metrics.
- WhatsApp impressions and clicks are never assumed.
- A missing native metric is UNAVAILABLE, never zero.

Disposition note: `docs/h0/TICKET_MAPPING.csv` marks the `google_seo` capabilities `PROPOSED_DISABLED_ISOLATION_PROOF_REQUIRED`. This is the same disposition as the Batch 6 W13 steps (C064/C068/C070/C077/C079).
- The variants only analyse caller-supplied owned-site records.
- Nothing calls Google, crawls, submits or deploys.
- If the owner reads that disposition as "do not implement", roll back the SEO block alone (see Rollback).

C059, C060, C062 and C103 are `PROPOSED_APPLICABLE_ENABLED_ROUTE`.

## Wiring

**Planner** (marked block at the end of `planner.py`):
- `PLATFORM_STEP_CAPABILITY[(wf, step, "seo"|"journey", format)]` and `STEP_PIN_ALTERNATIVES`.
- The W15 `journey` labels gain `YouTube` and `WhatsApp Channels`. Instagram, Facebook, X and Telegram stay out, and a test proves they never route.

**Service** (marked block at the end of `service.py`): `submit_b6f` uses the request's `variant` as the run format. Without a variant, nothing changes.

**`b6f_pipeline`** (marked block at the end):
- C075 gets the run's `as_of`.
- C062 and C103 get `native` from a new `native_analytics` context item. It is resolved in the requester's scope from `brain.native_analytics`, which defaults to `DisabledNativeAnalytics`. A refusal is recorded as coverage NONE.
- Other runs keep their context unchanged.

## Feedback and analytics interfaces (`analytics/native_b8e.py`)

- **`NativeAnalyticsSource`** has these implementations:
  - `DisabledNativeAnalytics`: the default, with coverage NONE.
  - `RealPlatformAnalytics`: always refuses, and makes no call.
  - `SyntheticNativeAnalytics`: holds fixtures only. It refuses non-synthetic values and refuses another tenant or brand.
- **`FeedbackSource`** has `DisabledFeedbackSource` and `SyntheticFeedbackSource` (the same rules apply), plus `anonymize()`, which removes e-mails, phone numbers, handles and links.
- **Platforms:** youtube and whatsapp only.
- **Planned use:** A32 C012 can be built on `FeedbackSource` once W12 step 6 is reachable.

## Routing proposals: RC4 `teamDecisions[Q01]` (LOCKED)

The decision reads: "Autonomy within an explicit approved scope only. Draft, research, propose, classify, test, and run no-side-effect sandbox tasks autonomously within caps." Both proposals are no-side-effect: an advisory routing event, or a description proposal with `applied=false`. Neither changes a plan, an approval or a status.

`config/routing_proposals.py` (marked block):

| Profile | `RP-W21-DOMAIN-PROMPT-REVIEW` | `RP-W08-W09-DESCRIPTION-REFERENCES` |
|---|---|---|
| `BN_ENV=dev` / `development` with `BN_ROUTING_PROPOSALS` unset | **ON** (`SANDBOX_DEFAULT_ON`) | opt-in |
| `BN_ENV=dev` with `BN_ROUTING_PROPOSALS` set | as listed (an empty value turns both off) | as listed |
| test, or `BN_ENV` unset | opt-in (unchanged) | opt-in |
| `staging` / `production` | **always OFF** (the variable is ignored) until ADR acceptance | always OFF |

Why W08/W09 stays opt-in in the sandbox:
- The demo scenario runner, `scenarios/runner.py` (Lane F), reads the step-1 script only under C058/C021.
- C057 is a superset of the same contract.
- Once the runner also reads `C057`, add the proposal to `SANDBOX_DEFAULT_ON`.

## W25 database revision: migration `0018_revision_read` (down_revision `0015_memory_spaces`)

**What the migration adds:**
- The function `bn_schema_revision()`:
  - `SECURITY DEFINER`, `STABLE`, no arguments;
  - fixed `search_path = pg_catalog, public, pg_temp`;
  - returns only the sorted `version_num` string.
- `EXECUTE` is revoked from PUBLIC and granted to the application role only.
- **No grant on `alembic_version`** is added. The app role still cannot read the table or write it (tested).

**Basis:** least privilege, and the ADR-0036 (PROPOSED) definer pattern of `auth_session_lookup` (0013). The function reads no tenant data, so it needs no RLS predicate.

**W25 step 3** now reports the real revision (`b6f_pipeline._db_facts`). Before 0018 is applied, the call fails and the revision stays "unknown", as before.

## Other fixes

- **ADR ids:** `b6f_pipeline.ADR_IDS` now includes ADR-0035..0040.
  - Before the fix, `test_b7e_w25::test_pinned_task_and_adr_ids_match_the_sources` failed on base `ec1f30b`, after those ADRs were added to DECISIONS.md.
  - W34 no longer reports them as orphans.

## Expected-value changes (intended)

- `test_cb_registry.py`: executable capabilities 124 → 135. The role set is unchanged.
- `test_cb_skills.py`: the acceptance-module allowlist gains `test_cb_b8e_capabilities`.
- `test_cb_w06_youtube.py` `WHATSAPP_PLAN_DIGEST`:
  - Only the W06 step-9 rejection text for A38 C103 changed: "has no sandbox implementation" → "declared for ['W15'] only, not W06".
  - Every selected pair is unchanged (asserted).

## Contract changes (for regen; not committed)

- `B6FParams.w13.variant`, `w15.variant` (optional Literal).
- Optional rows:
  - `QueryRow.page`;
  - `PageAudit.lastmod/schema_items/viewport_meta/layout_overflow/cta_accessible/blocked_resources/page_weight_kb`;
  - `PageLinks.images/video/updated_at/expires_at/source_facts_changed/update_reason`;
  - `Stage.video_id/theme/library_approved/asset_active`;
  - `CtaSpec.surface/video_format/account_feature_eligible/disclosure_required/disclosed`.
- These reach the `/sandbox/v1/seo-diagnostics/runs` and `/sandbox/v1/journeys/runs` bodies.
- No new endpoint and no nav entry.

## Proposed ADR text (not added)

"A supporting-role routing proposal may run by default only in the local sandbox profile (RC4 Q01 no-side-effect sandbox autonomy), never in staging or production until its ADR is accepted. A capability format variant replaces exactly one step's pinned capability for an explicit request variant; default plans are unchanged."

## Rollback

- **Runtime:** set `BN_ROUTING_PROPOSALS=` in dev, which turns both proposals off.
- **Code:** revert the lane commits, or delete the following:
  - Files:
    - `skills_b8e_seo.py`, `skills_b8e_journey.py` and `analytics/native_b8e.py`;
    - the `Batch 8 lane E` blocks in `planner.py`, `skills.py`, `service.py`, `b6f_pipeline.py` and `routing_proposals.py`;
    - the optional fields marked in `b6f_params.py`.
  - Restore the expected values listed above.
- **SEO only:** drop `B8E_SEO_IMPLEMENTATIONS` from the `skills.py` block and `_B8E_SEO_VARIANTS` from the planner block.
- **Database:** downgrade `0018_revision_read`. This drops only the function.
