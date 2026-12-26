# Mission 41 Lane C: creative production (operator-approved beyond RC4)

Status: **IMPLEMENTED, TESTED in the sandbox** (synthetic outputs only), **REVIEW_PENDING** (no independent human
review yet). Sandbox, pre-T00. Operator items OP-07, OP-11, OP-13, OP-16 and OP-17 from
`docs/sandbox/PRODUCT_REQUIREMENTS_OPERATOR.md`. None of this is an RC4 requirement, and no RC4 control was changed.
The operator rejected the earlier template-like outputs (`docs/sandbox/CREATIVE_QUALITY_REJECTION_REPORT.md`): nothing
here counts a QC pass as commercial quality. A pass reads `QC_PASSED_PENDING_HUMAN_REVIEW`, and `human_acceptance` is
always `NOT_ACCEPTED` because human acceptance is a separate, independent step.

## What it does

| Step | Module | Notes |
| --- | --- | --- |
| Structured brief per item | `media/creative/brief.py` | `bn.creative_brief.v2`: audience, objective, evidence refs, angle, hook, key message, visual concept, art direction, layout family, palette, typography hierarchy, artwork requirement, brand/platform/financial restrictions, frames and safe zones, disclaimers, verified calculation, content units, claim ledger, timing plan. Deterministic for the same seed and items. A batch varies layout family, composition, palette scheme, type scale, artwork style and motion language, with a near-duplicate design check (weighted fingerprint similarity) and a copy-duplicate check. |
| Creative DNA (OP-07) | `media/creative/dna.py` | Reads only ELIGIBLE references: the source has a permission basis, neither the source nor the item is revoked, and the item is not quarantined or archived. Builds twelve dimensions from stored metadata (recorded vocabulary values, definitional derivations, or "not reported"). Stores no text, URL, colour, logo or media of a reference; it keeps only salted shingle hashes, which QC uses to prove that no reference text was copied. Status is computed at read time, so a revocation takes effect at once. Only ACTIVE profiles inform a brief, and the profiles a brief used are recorded in its evidence. |
| Verified numbers | `media/creative/finance.py`, `charts.py` | Chart and figure numbers come only from a calculation computed here and cross-checked by an independent method. Market data is refused, and no citation is invented. |
| Composition | `media/creative/html.py`, `render.py`, `batch_render.js`, `produce.py`, `artwork.py`, `fonts.py`, `palette.py`, `design.py` | Eight layout families. Each page is rendered once per aspect in one Chromium session (Playwright from the existing frontend toolchain), which blocks every non-`file:`/`data:` request. The layers are background, artwork, surface, chart and typography. Text boxes that hold variable copy are sized from the copy (estimated wrapped lines) where a fixed box failed at platform size (the poster's offset text column in a 9:16 video, a thumbnail's boosted headline), and a chart's end label is placed clear of every plotted line. Statics, slides and thumbnails are composited from the stored layers and checked against a one-pass render. Videos use layered scene timelines, chart build-up, subtitle sync, a ducked and loudness-normalised mix (SYNTHETIC narration guide and music bed), aspect frames with safe zones, the final encode, technical validation, a poster, a low-res preview and a thumbnail. The artwork request goes through the provider gateway (mock); because the mock returns no pixels, the render uses a procedural SVG stand-in and labels it as such. |
| QC (OP-16) | `media/creative/qc.py` | Weights: visual 20 · financial accuracy 20 · presentation 15 · originality 15 · brand 10 · readability/storytelling 10 · technical/platform 10. All checks are deterministic over what was rendered: measured text boxes and sizes, clipping and overflow, contrast, chart labels against the calculation, percent-aware number checks, the claim ledger, compliance, rights, authorization, frame, scale, loudness, caption timing, near-duplicates against batch peers, and the DNA copy check. Mandatory overrides (financial accuracy, rights, compliance, authorization) HOLD regardless of the score. The AI evaluation runs through the gateway (mock), is labelled advisory and carries weight 0. |
| Bounded repair (OP-16) | `media/creative/repair.py` | Component first: one typography, chart or artwork layer, or the audio and captions of a video, is re-rendered while the other stored layers are reused. Full regeneration happens only when needed. Each item is limited to at most 3 attempts and 30 deterministic render units, reserved before each attempt. The item is HELD when the limits are reached, when nothing can be repaired, or when quality stays below the threshold. |
| API | `sandbox/creative_lab_router.py` | `/sandbox/v1/creative/lab`: `GET /formats`, `POST/GET /briefs`, `GET /briefs/{id}`, `POST /dna/analyze`, `GET /dna`, `POST /productions`, `GET /qc`, `GET /qc/{id}`, `POST /qc/{id}/repair`. Only internal principals can call it (client principals are refused). Every call is brand scoped, and writes need publisher or brand_editor plus an executable client. Digests are re-verified on read. Responses always carry `publish: BLOCKED` and `approval_effect: NONE`. |
| Media jobs | `media/media_jobs.py`, `media/media_job_exec.py` | New `creative_render` job type (queue mode). The worker re-validates the stored brief, its digest and its scope. Media goes through the configured store abstraction (local, S3 or Cloudinary behind its activation records); Cloudinary is never called directly. |
| UI | `apps/frontend/app/creative/{briefs,qc,dna}`, `src/components/creative-lab/*`, `src/lib/creative-lab-client.ts`, delimited group in `src/lib/nav.ts` | Creative briefs (batch planner, every brief field, render action), QC & output (previews and playback through the authorized preview route, rubric, mandatory overrides, checks, advisory evaluation, repair history, bounded repair action, SYNTHETIC label) and Creative DNA (analysis, twelve dimensions, provenance, read-time status). Offline Demo Mode shows no sample output. |

## Storage

Migration `0044_creative_production` (down revision `0043_category_intelligence`) creates `creative_briefs`,
`creative_dna_profiles` and `creative_qc_reports`. All three use FORCE RLS, append-only triggers, a
`human_acceptance = 'NOT_ACCEPTED'` CHECK, and the `creative_render` job type in the media job CHECK. The downgrade is
refused while creative rows exist (`CREATIVE_ROWS_PRESENT`), so nothing is deleted. Drafted as `0043` on top of
0041; at the central merge it was renumbered to `0044` after `0042_content_items` (Lane A) and
`0043_category_intelligence` (Lane D), with its DDL unchanged.

## Formats

Results of a local scratch regression on 2026-12-24 (pure, no database; mock artwork summary; one brief per row;
"@1" = platform size, "@4" = 1/4-size preview). These are synthetic sandbox renders, not commercial acceptance.

| Format | Composition | QC result in the sandbox |
| --- | --- | --- |
| social static, educational graphic, market-education graphic, financial infographic (3 topics), YouTube thumbnail | fully composed layered statics | `QC_PASSED_PENDING_HUMAN_REVIEW` 98.0 @1; only B-KIT (no owner brand kit) fails, as a minor check |
| carousel (4 slides, 1:1) | fully composed layered slides | first pass `REPAIR_REQUIRED` 93.18 @1: a square data-hero slide (hero figure beside its chart) did not fit its type; one component repair (compact type layer, 2 render units) gave `QC_PASSED_PENDING_HUMAN_REVIEW` 97.55 with a minor V-SCALE |
| motion graphic (unvoiced, 3 scenes) | fully composed video (scenes, chart build-up, music bed, encode, validation) | `QC_PASSED_PENDING_HUMAN_REVIEW` 97.33 @1 (minor V-SCALE on one scene, B-KIT); the music bed is SYNTHETIC |
| faceless Short, long-form educational | fully composed voiced video (scenes, captions, ducked mix, encode, validation, thumbnail) | always `HELD`: P-NARRATION blocker, because the narration is a SYNTHETIC timing guide, not speech (faceless @1: 96.6 and 96.23; long-form @4: 96.61, which also fails T-SCALE as a preview). One faceless thumbnail with a timeline had a minor S-SIZE (small milestone labels) |
| AI presenter Short, hybrid Short | composed around a mock presenter placeholder | always `HELD`: P-PRESENTER and P-NARRATION blockers; no real presenter or voice without the guarded activation records (@4 only) |
| script and captions | script JSON/Markdown, SRT, WebVTT | `QC_PASSED_PENDING_HUMAN_REVIEW` 98.0 (text only) |

Defects the regression found at platform size and that were fixed in composition: a 9:16 poster scene clipped its
headline (the text column is now sized from its copy), a Shorts thumbnail shrank its headline (the head box is now
sized from the copy, steps keep titles only), a falling chart line ran through its end label (the label is placed
clear of every line, with a background halo), and a myth/fact lead unit did not open with the hook (S-HOOK).

## Limitations and what stays disabled

- No real provider call. Artwork, the AI evaluation and the presenter use the mock provider and are labelled
  SYNTHETIC. Real OpenAI, ElevenLabs or HeyGen output needs the guarded activation records (OP-11).
- No upload, publishing, external fetch or account action. Creative DNA reads stored research rows only.
- Copy is sandbox playbook text, `SANDBOX_TEXT_PENDING` compliance review. The brand kit is PENDING (B-KIT minor
  failure everywhere). The Geist font licence needs owner confirmation. The 4:5 safe zone is a sandbox assumption, and
  the WhatsApp motion length (30 s) is a sandbox assumption.
- The repair budget counts deterministic render units, not provider spend. The per-item repair lock is
  process-local; in queue mode the media-job idempotency key also prevents duplicate work.
- Known composition limits found at platform size: a square data-hero slide with a long hero figure beside its
  chart needs the compact-type repair; some scenes and thumbnails still shrink text slightly (minor V-SCALE) or use
  small milestone labels in a timeline thumbnail (minor S-SIZE). QC reports these; nothing hides them.
- The scratch regression above ran without the database and with the mock artwork summary; queue-mode production
  through real media workers was not run end to end (the API test simulates the queue-mode job record).
- Human acceptance, the independent review and any publication are outside this lane.

## Tests (run in this worktree on 2026-12-24)

Backend, `BN_CI_PG_PORT=55731 BN_CI_TEMPORAL_PORT=57531 ./dev.sh test backend <files>` (throwaway Postgres and
Temporal, one run at a time):

- Lane C, final code: `test_m41_lc_0043_migration`, `test_m41_lc_api`, `test_m41_lc_brief`, `test_m41_lc_dna`,
  `test_m41_lc_layout`, `test_m41_lc_produce`, `test_m41_lc_qc`, `test_m41_lc_repair`: 82 passed.
- Existing tests whose expected migration head changed (`test_b8e_revision_read`, `test_m40r_migration_0039`,
  `test_m40r_migration_0040`, `test_m41_lb_0041_migration`), run with the Lane C files before the last composition
  fixes: 86 passed in that run.
- Existing media, presenter, claims, Cloudinary and creative/media API suites (`test_m38_media_workers`,
  `test_m39_media_production`, `test_m39_media_production_db`, `test_m40_compositor`, `test_m40_creative_system`,
  `test_m40r_s6a_creative`, `test_m40r_s6a_creative_api`, `test_media_contracts`; `test_m37_presenter_timeline`,
  `test_m37_presenter_orchestration_db`, `test_m38_presenter_pipeline_db`, `test_heygen_presenter_api`,
  `test_b9b_claims`, `test_b8b_claims_pipeline`, `test_m41_lb_cloudinary_store`, `test_m41_lb_cloudinary_db`,
  `test_b7c_creative_api`, `test_b8c_media_api`, `test_fm4_media_api`): 165 and 155 passed. No module outside
  `media/creative` imports the Lane C package except `media_jobs`, `media_job_exec` and the lab router.

Contracts: `export_openapi.py` and `npm run gen:api` regenerated the contract (only `CreativeLab*`/`CreativeQc*`
schemas and the nine lab paths were added; nothing changed or was removed); `./dev.sh test contracts` passed.

Frontend: `npx tsc --noEmit` and `npx eslint` on the new files passed; `BN_NEXT_DIST_DIR=.next-test npx next build`
succeeded; Playwright against that build (`BN_E2E_PORT=3281 BN_E2E_CONNECTED_PORT=3331`):
`e2e/m41-lane-c-units.spec.ts` + `e2e/connected-m41-lane-c.spec.ts` 19 passed (pure units, the offline views, and
the connected views against hermetic fixtures, which are not backend evidence), and the existing nav-dependent specs
`e2e/b9-lane-5.spec.ts` + `e2e/m37-offline.spec.ts` 23 passed. The full frontend suite and the full backend suite were
not run.

## Rollback

Revert the lane commit. If the migration was applied to a database, first confirm that no creative rows exist (the
downgrade refuses while rows exist), then run `alembic downgrade 0043_category_intelligence`. The persistent sandbox
database was never migrated by this lane.
