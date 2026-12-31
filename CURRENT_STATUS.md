# Current Status — updated 2026-12-31 (Mission 48: company research, Telegram and Facebook, repairs; Production HOLD)

> ### Mission 48, 2026-12-31 (branch `mission/m48-integration`, pull request 18, not merged, not deployed)
>
> - **Company research** (ADR-0089): a client's company, its approved websites, a history from a chosen first day, looks at intervals, statements that a second person approves,
>   twenty pages, subjects for content planning. Guide: `handover/COMPANY_RESEARCH_GUIDE.md`.
> - **Telegram channels and Facebook Pages** (ADR-0090): connect, plan, release, post, receipt, figures. `handover/PUBLISHING_ACTIVATION_GUIDE.md`, section 12.
> - **Topic queue** without a fixed number of subjects; a schedule without a subject says so.
> - The defects D1 to D11 of the 52 fault scenarios are repaired: `docs/sandbox/M48_FAULT_SCENARIOS.md`. The 627 requirements one by one: `docs/sandbox/M48_REQUIREMENTS_627.md`.
> - Everything new is switched off as shipped. Database head `0137_telegram_facebook` (order: 0135, 0136, 0138, 0139, 0137).
> - Tested with stand-ins and made-up websites only: **no real website, provider or platform was reached.** No independent human review. Production HOLD (T19, T47, T50, T51).

> ### Mission 48, 2026-12-30 (merged and installed as `5ec74e857`)
>
> - A Super Admin gives the two release roles on a client's team page or with an invitation. Before, only a setting on the server could. Database head `0135_release_roles`.
> - The worker plans an approved video on a channel with a standing permission by itself; each still needs its own release while part 4 of the amendment is not in force.
> - Whoever has to do the next step of a release is told in the notifications of the client.
> - PROPOSED ADR-0088. Tested with stand-ins only: **no real provider was called, nothing was uploaded or posted.** Production HOLD (T19, T47, T50, T51).

> ### Mission 47, 2026-12-28 night
>
> - One version holds everything of this mission: provider keys, budgets, people and roles, publishing accounts, uploads to YouTube, WhatsApp hand-over, articles, media at
>   Cloudinary, trading signals, compliance notices, AI review, automatic releases. Database head `0129_ai_governance` (order: 0125, 0126, 0130, 0132, 0127, 0134, 0128, 0131, 0129).
> - Built and switched off on a new server: real AI content, spending, publishing, Cloudinary. Each opens in the application after one switch in the form. The changes of the
>   specification (ADR-0078 to ADR-0087) are PROPOSED; nobody has accepted them.
> - **Start here:** `DEPLOYMENT_HANDOVER.md` for a server, `handover/KNOWN_ISSUES_AND_REMAINING_WORK.md` for what is open. **Nothing is deployed, nothing was published.**
> - Never tried with the real service: listed at the end of the known issues. Production HOLD (T19, T47, T50, T51).

> ### Before: 2026-12-26

> ### Creative correction and deployment preparation, 2026-12-26 evening
>
> - The owner ran the small real test (USD 3.42 in total: HeyGen 1.90, OpenAI 1.473, ElevenLabs 0.048) and **rejected the creative
>   quality** of its four pieces. They are kept as the "before" versions.
> - Reworked for every piece, not for these four: a creative director with a storyboard before any order, category places, drawn
>   animated diagrams with one worked example, presenter beside the diagram, brand mark and closing card, new covers and graphics.
>   Old pictures of other trades are left out of a piece and named as such.
> - The four pieces were composed again from the paid voice and presenter files at no cost. **Creative acceptance by the owner: PENDING.**
>   The presenter Short needs a third clip (30 % of the time on screen, 45 % asked for), so it stays HELD.
> - New real versions: `./dev.sh activate-benchmark --stage smoke --again D01,D06,D09,D10`, typed by the owner, at most USD 6.52.
>   Without `--again` finished pieces are used again.
> - Deployment: `docs/operations/M44_DEPLOY_RUNBOOK.md`. The whole stack starts under production rules on this computer; nothing is
>   deployed. Server, domain, sign-in provider, off-host backup and the named people are missing.
> - **Release and handover, 2026-12-26 night:** sign-in form, invitation page and sign-in bound to the browser; Keycloak overlay for a server
>   (PROPOSED); handover in `AI_DEPLOYMENT_HANDOVER.md` and `handover/`. Released through a pull request from `development/dec21-home` into
>   `main`. The repository stays public by the owner's decision. A colleague installs it; **nothing is deployed**.
> - No independent human review took place. Production HOLD (T19, T47, T50, T51).

> ### Before: Mission 44 integrated, 2026-12-26 morning

> **START HERE: `docs/operations/M44_MORNING_LAUNCH_HANDOFF.md`** (what works, what waits for the owner, in which order).
>
> - Branch `development/dec21-home`, not pushed. Every lane of Mission 44 is merged here. Database at `0061_owner_test_budget` (branch `feat/M45-generation` adds `0062_client_spending`, after `0063_platform_admins`, `0064_youtube_release` and `0080_sources_and_competitors`, and then `0078_content_archive`);
>   next free number `0062`. The backup before the last upgrade is the newest folder in `.local/backups`.
> - The app runs locally: frontend 3100, backend 8000, workers, development sign-in, simulated WhatsApp gateway. Three synthetic
>   demo clients produce on their own Temporal schedules.
> - **No real provider order was ever placed, USD 0 spent, nothing published or uploaded.** The small real test waits for the owner:
>   `.\dev.ps1 activate-benchmark --stage smoke` (at most USD 5.02; the answers are stored, D-55 is fixed). An AI session cannot give or type that permission.
> - The full real test (18 pieces) passes its checks with stand-ins (D-54 fixed); it follows only after the owner has accepted the small stage.
> - Production HOLD: no server (T19), no independent review (T47), no named GO (T50), no canary (T51).
> - Defects: `docs/sandbox/DEFECT_REGISTER_M44.md`. Features: `docs/sandbox/PRODUCT_COMPLETION_MATRIX.csv`. Tests: section B of the handoff.
> - The owner keeps the existing provider keys (no rotation).
>
> Everything below is history.

> ### Before: Mission 44 paused, 2026-12-25

> **START HERE: `docs/sandbox/M44_PAUSE_AND_RESUME.md`.** Mission 44 was paused by the owner on 2026-12-25. Its work is committed on
> `m44/real-generation` (`420ccce`, WIP), `m44/dashboards` (`9f09e66`, WIP), `m44/rc4` (`a840468`, finished) and
> `m44/studio-ui` (`f655936`, not started); nothing is merged here yet. Database unchanged at `0049_provider_selection`,
> backup `.local/backups/20261225T120123Z`. Application and containers are stopped.
> 0 real provider requests, USD 0 spent, nothing published or pushed. The owner keeps the existing provider keys (no rotation).
>
> Mission 43, the state of this branch: `docs/sandbox/M43_PROGRESS.md`. How to try it: `docs/sandbox/PRODUCT_TESTING_GUIDE.md`,
> section 14. Machine and restore: `docs/operations/WORKSTATION_MIGRATION_2026-12-24.md`.
>
> - Branch `development/dec21-home`, not pushed. Database at `0049_provider_selection`; backup before the migration:
>   `.local/backups/20261225T011948Z`. Migrations round trip: passed. Next free number: `0050`.
> - Final regression of Mission 43 (all backend test files once, in two groups):
>   - backend 4,911 passed on the first run; 6 failed and 8 could not start. Two product faults (a false contradiction in the
>     claim check; a failed look-up could stop a scheduled run) and five outdated or order-dependent tests were fixed, and
>     every affected file passed again on the fixed code. The complete suite was not repeated after those fixes;
>   - frontend 762 passed, 1 outdated menu list corrected and passed (type check, lint and build included);
>   - live integration 122 passed, 3 specs still described replaced screens; corrected and passed. Media walkthrough on a demo
>     client: 8 of 8;
>   - WhatsApp gateway 41, contracts, migrations, secret scan, config check, deploy check, selftest: passed.
> - Running for manual testing: frontend 3100, backend 8000, three workers, the development sign-in, simulated WhatsApp gateway.
>   Three synthetic demo clients (`demo-forex`, `demo-bakery`, `demo-fitness`) produce on their own Temporal schedules.
> - Production HOLD. 0 real provider requests, 0 external uploads, 0 publications, 0 activation records. No human review is
>   recorded.
> - RC4: 627 requirements: 301 implemented and tested in the sandbox, 84 partial, 126 waiting for governance, 69 disabled by
>   scope, 34 not live-validated, 13 externally blocked, 0 missing (`docs/sandbox/RC4_REQUIREMENTS_STATUS_M38.csv`).
> - **Owner:** `docs/approvals/M44_OWNER_APPROVAL_REQUEST.md`; rotate the exposed credentials
>   (`docs/operations/CREDENTIAL_ROTATION_2026-12-24.md`); name the reviewers and approvers; copy the backups to another disk.
>
> Everything below is history.

> Resume from `docs/progress/SESSION_CHECKPOINT.md` (#39; home laptop: Mission 40 complete, 2026-12-23).
> Mission 40 recovery / Mission 41 resume file (single progress document): `docs/sandbox/M40R_RECOVERY_PROGRESS.md`.
>
> **Laptop checkpoint 2026-12-24 07:50 UTC (13:20 IST):**
> - Every development service and infra container is stopped cleanly.
> - Nothing is pushed. No provider or paid call was made. No data was deleted or reset.
> - Persistent DB: `0045_rc4_governance`, with verified checkpoint backup `.local/backups/20261224T074950Z`.
> - Lane G is saved but not integrated (`feat/M41-LG-journey-fixes` @ `8410a39`).
>
> Resume steps, pending tests and worktrees: `docs/sandbox/M40R_RECOVERY_PROGRESS.md`, section
> "Laptop checkpoint (resume here)" (superseded by the workstation migration below).
>
> **Workstation migration 2026-12-24 (source laptop frozen):** development moves to a new Windows workstation.
> - Package: `C:\Users\ABHISHEK KUMAR\Desktop\InsideEdge\BN_MIGRATION_20261224\package` (outside the repo):
>   Git bundle of every ref, encrypted state archive (DB dumps, Temporal/Garage/Postgres volume copies, `.env`,
>   `.local`, `.run`, `reference/`), `MIGRATION_MANIFEST.md`, `RESTORE_INSTRUCTIONS.md`, `NEXT_DEVELOPMENT_TASKS.md`.
> - Lane G is merged (`765e909`); every service and infra container on the source laptop is stopped; DB at
>   `0045_rc4_governance`; final backup `.local/backups/20261224T105730Z`. Do not restart the source stack once the
>   destination runs (8 open Central Brain workflows would then exist twice).
> - Final integrated regression at `765e909` (logs `.run/m41/final/`): selftest, security (0 findings), contracts,
>   migrations, config check, deploy check and the WhatsApp gateway (41) passed. **4 failures:** backend 4395 passed /
>   1 failed (`test_m41_le_benchmark_api.py::test_roles_scope_and_isolation`: READY 7, expected 0), frontend 651 / 1
>   (`connected-m41-ld.spec.ts:341`: the proposal body now carries `corrects_proposal_id: null`), connected integration
>   120 / 2 (`automation-studio.spec.ts:102` "draft v2" not shown; `m41-portals-sign-in.spec.ts:159` access-denied
>   panel not shown although the backend refused with 403). Causes not confirmed; details and suspected causes in the
>   migration package's `NEXT_DEVELOPMENT_TASKS.md`.

- **Mission 40 recovery + Mission 41 (2026-12-24, laptop, IN PROGRESS; AI-run, not gate evidence):** branch `development/dec21-home` (local commits only, nothing pushed).
  - Persistent DB `bn_sandbox_dev` is at **`0045_rc4_governance`**, the single code head.
    - It was migrated 0039 → 0044 after verified backup `.local/backups/20261224T033428Z`.
    - It was migrated 0044 → 0045 after verified backup `.local/backups/20261224T062958Z`.
    - Checkpoint backup `.local/backups/20261224T074950Z` (sha256 OK, `pg_restore --list` 1629 entries) was taken before the services stopped.
  - The stack ran in queue mode (core, scheduler and media pollers). It is **stopped** at the laptop checkpoint (`./dev.sh workers stop all`, `./dev.sh stop`, `./dev.sh infra stop` = `compose stop`; volumes kept).
  - **0 provider requests of any kind, 0 real spend, 0 uploads, 0 publications.** No provider activation record exists (`./dev.sh <openai|heygen|elevenlabs|cloudinary> status`: all null).
  - **Recovery defects A–E:** fixed or verified:
    - A: the three-client E2E intermittent, reproduced on the merged tree; two test races fixed in `834a528`, with no product change;
    - B: rate limiter;
    - C: migration 0039;
    - D: contrast design, threshold unchanged;
    - E: rotated dev credentials.

    Full backend at `d6aa6c0`: 3626/0.
  - **Merged lanes (each with merged-tree targeted tests):**
    - S6A + S6B RC4 placements, PA Intelligence Hub (0040), PB Automation Studio;
    - LB Cloudinary media store (0041, fail-closed, no Cloudinary request made);
    - LA Super Admin / Client portals + Content Command Center (0042);
    - LD category intelligence (0043);
    - S7 RC4 placements, LC creative production (0044), S8 PROPOSED RC4 contract schemas;
    - LF three-client journey + isolation matrix.

    Also merged:
    - LI Super Admin / Client portal sign-in (`0f22e7f`);
    - LE real-provider benchmark path, mock until a human authorizes real providers (`a6b4abb`);
    - LH RC4 owner toggles + challenge/replay/self-heal isolation, migration 0045 (`fbf2507`). Its own targeted tests on the merged tree are PENDING.

    **Not integrated:** LG journey-finding fixes (`feat/M41-LG-journey-fixes` @ `8410a39`, WIP checkpoint commit). Its verification run r8 was stopped at the checkpoint after 28 passes; it must be rerun and the lane reviewed before merging.
  - **Connected suite on the merged stack:** 119 passed / 0 failed / 1 skipped, after fixing a launcher defect: the queue-mode media worker had no `BN_MEDIA_STORE_DIR` (`b662dcf`).
  - **RC4 (regenerated `902c2c0`, `tools/sandbox/rc4_requirements_m38.py`):** 627 requirements = 301 implemented+tested (sandbox), 110 partial, 34 not live-validated, 69 disabled by scope, 13 externally blocked, 100 governance-blocked. Capabilities 185 = 78 implemented+tested, 23 partial, 23 governance-blocked, 12 not live-validated, 2 externally blocked, 47 disabled by scope.
  - **Corrections to the Mission 40 entry below:** "44 non-executable capabilities all blocked externally" and "34 partial capabilities remain externally blocked" were not accurate. On the regenerated audit only 2 capabilities are externally blocked; the 23 partial ones have workflows without an RC4 placement (29 unplaced triples, mostly owner/L00 decisions recorded in `docs/sandbox/RC4_PLACEMENT_DECISIONS.json`) or wait on the publication gate (17 post-publication triples).

- **Mission 40 (2026-12-23, laptop, COMPLETE; AI-run, not gate evidence):** branch `development/dec21-home` (local only, not pushed). DB **`0038_intelligence_hub`** (applied to running stack). **0 non-mock provider requests, 0 real spend, 0 publications.**
  - **Phase A (Baseline):** Verified M39 checkpoint, stack health (6/6 services, IdP 11/11), disk 56 GB free.
  - **Phase B (Output Lab):** Generated 38 baseline files across 6 content types (WhatsApp, Shorts, Longform, Static, Carousel, Presenter). All synthetic, 0 provider requests.
  - **Lane C (Creative — CORRECTIVE):** Operator rejected Pillow output quality as not commercially acceptable (15 specific findings). Corrective response:
    - Built HTML/CSS compositor module (`brain_nexus.media.render.compositor`): 12 template families (8 static/carousel + 4 video scene cards), 3 SVG chart generators, Playwright (headless Chromium) screenshot renderer.
    - Generated 9 benchmark compositions: 3 static concepts, 2 thumbnails, 4 carousel slides — all rendered to `.local/m40/benchmark-final/`.
    - Quality assessment: PARTIAL improvement — structurally better layouts, SVG data viz, branded palettes. Some templates still have moderate empty space. No stock photos or custom fonts in sandbox.
  - **Lane D (Video production):** 4 HTML/CSS compositor scene card templates (title/body/end/disclosure) wired into video rendering pipeline with graceful Pillow fallback. 7 benchmark renders generated (25-712 KB). Dramatic visual upgrade over Pillow text-on-white.
  - **Lane B (Central Brain audit):** All 65 roles, 185 capabilities, 34 workflows individually audited. A32 sole non-executable role (governance, by design). 44 non-executable capabilities all blocked externally.
  - **Lane J (Security — expanded):** OIDC+PKCE, server-side sessions, forced RLS, deny-by-default authz, 0 secret findings. 15 known gaps classified by severity → incident response resolved; rate limiting shipped broken (caused the S11 regression) and was fixed at closure verification (in-process, pending review). New gap found and fixed: `competitor_sources` lacked tenant_id/FORCE RLS (migration 0039). Invariants not re-verified on a completed full run after the final fixes.
  - **Lane A (Contracts — partial):** Standard error response schemas (ErrorBody 400-503) added to all 4 multiclient API routers. 34 partial capabilities remain externally blocked.
  - **Lane I (Content quality):** `assess_output()` multi-dimension scoring (7 functions, brand_voice/clarity/attribution/disclaimer/completeness/visual/advice). Compositor-aware scoring.
  - **Lane E (Brand intelligence — verified):** Brand palette → compositor pipeline is complete: BrandStyle.palette flows through RenderContext to all 12 compositor templates.
  - **Phase C (Audit) — CORRECTED at closure verification:** the figures first reported here (1,217 triples, 134 implemented+tested, 444 pending …) match no generator output and are withdrawn. Regenerated with `tools/sandbox/rc4_requirements_m38.py --reference reference/frozen_rc4` on the M40 tree: 627 requirements = 272 implemented+tested (sandbox), 149 partial, 33 not live-validated, 69 disabled by scope, 13 externally blocked, 91 governance-blocked (unchanged from M39). Original text follows for the record: 1,217 traceability triples, 134 implemented+tested requirements, 444 pending, 40 disabled, 32 externally blocked, 8 not live-validated.
  - **Phase E (Benchmark):** Topic-diversified benchmark: 5 financial topics (compound interest, emergency fund, rupee cost averaging, starting early, risk and return), 21 deliverables across 7 content types, 234 files, 78 MB total, 0 provider requests.
  - **Phase F (SaaS journey):** 3 synthetic client journeys validated (M38X/M38Y/M38Z), multi-tenancy invariants documented, test coverage mapped.
  - **Phase H (Provider plan):** Real Provider Validation Plan created (documentation only, all providers remain disabled).
  - **Continuation (operator directive, Parts 1-10):**
    - **Part 2 (Financial defects):** All 11 operator-identified defects resolved. Currency-aware `_fmt()` with ₹/IN default and lakhs/crores. `FinancialVizSpec` model with validation. Quality rubric HOLD on fabricated sources. 8 corrected benchmarks generated and visually verified.
    - **Part 3 (Intelligence Hub):** Migration 0038 (8 tables with forced RLS), models (15 source types, 15 item types), `IntelligenceService` (tenant-scoped, role-gated), 15-endpoint router, 4 Central Brain context providers. Mounted in `app.py`.
    - **Part 4 (Creative system):** `CreativeBrief → ArtDirection → HeroVisualSpec → MockImageGenerator` pipeline. `brief_from_intelligence()` builds briefs from Intelligence Hub. `to_compositor_kwargs()` extracts currency/locale for compositor. Full pipeline verified.
    - **Part 5 (Website audit):** W11 article pipeline (7 steps) and W13 SEO (C069-C076) CONFIRMED IMPLEMENTED. Website builder classified PROPOSED.
    - **Part 6 Lane J (Rate limiting):** `TokenBucket` per (tenant, endpoint_group) with RFC 9110 headers. 5 endpoint groups. Incident response runbook (4 severity levels).
    - **Part 7 (Intelligence tests):** 25 Level 1 tests (models, service, router, Central Brain, multi-tenant isolation). Level 2/3 require running stack.
    - **Part 9 (Deliverables):** 7 new documents + 3 updated. Total 28+ deliverables.
    - **New test files (127 tests, zero deprecation warnings):** `test_m40_financial_integrity.py` (36), `test_m40_creative_system.py` (20), `test_m40_intelligence_hub.py` (25), `test_m40_rate_limit.py` (19), `test_m40_compositor.py` (27).
    - **Latest continuation:** Rate limiter wired into app.py middleware (429 + RFC 9110 headers), art direction palette defaults (6 moods), compound_growth_chart rate normalization fix, 5 creative-pipeline benchmark artifacts generated, all datetime.utcnow() deprecations fixed, full compositor template test coverage.
  - **Closure verification (2026-12-23):** rate limiter fixed (3576/8 → the 8 fixed; targeted 111/0). Migration `0039_competitor_sources_rls` applied to `bn_sandbox_dev` (backup `.local/backups/20261223T135452Z`). Pillow layout contrast is now measured on real pixels. Dev tokens rotated. Final full backend re-run NOT completed (stopped by the operator). See `docs/sandbox/evidence/m40_closure_verification.md`.
  - **S1-S13 completion run (2026-12-23):** All 13 sections complete. Stack verified (CORRECTED: 6 services; IdP and workers were not running), Intelligence Hub runtime (8 tables + 15 endpoints + live data), Research dashboard frontend (6 tabs), Central Brain integration proof (W02+W03 executions), three-client E2E validation (cross-brand isolation), Dashboard UX (all pages via Playwright), creative benchmark (12/12 templates + quality rubric), provider readiness audit (all disabled, 0 calls), website integration (29 articles held, publishing off), workload simulation (52 requests, 50 executions), regression suite (CORRECTED: 3062 passed / 343 failed / 173 errors was a rate-limiter regression, not CI-only behaviour; see `docs/sandbox/evidence/m40_closure_verification.md`), completeness audit (378 routes, 386 modules, 208 test files, 49 pages).
  - **Remaining:** Connected API integration tests (343, need dev server in test mode), Hindi content (needs real LLM), real provider execution (governance-blocked).
  - **Commits (14):** `4fc85d5`, `06ecabd`, `3bed7da`, `d621f2b`, `259e058`, `d8782a9`, `8310778`, `0eee5e8`, `6e8b2fe`, `a37616e`, `cd5b7ac`, `3e18e49`, `7255a65`, `55d1c5d`.
  - **Deliverables (38+):** original 18 + continuation 10+ + evidence 10 (see `M40_CLOSURE.md`).

- **Mission 39 (2026-12-23, laptop, checkpoint #39; AI-run, not gate evidence):** branch `development/dec21-home` (local only, not pushed). DB **`0036_rc4_gaps`**. Audit valid. **0 non-mock provider requests, 0 real spend, 0 publications.**
  - **Lanes:** A/B WhatsApp gateway (experimental, disabled), C/D YouTube (mock OAuth + sandbox transport), E ElevenLabs/HeyGen readiness, F media production, G multi-client UI, H onboarding/approvals, I infra hardening (distroless images), J RC4 gap closure. §5 publishing engine, §6 Temporal Schedules, §7 scenarios A–E.
  - **Tests:** backend **3451/0** (1 isolation defect found and fixed), frontend **495/0**, integration **106/0** (IdP live), WhatsApp **41/0**, scenarios A–E **18/0**. Contracts ok, migrations ok (single head 0036), config ok, deploy ok (8 topologies), selftest ok, security 0 findings.
  - **Images:** `bn-backend:m39` (distroless) and `bn-frontend:m39` built; auth check PASS, backend smoke 7/7. Trivy: backend 1 CRITICAL + 2 HIGH (orjson, no fix), 1 HIGH (aws-smithy-json, Temporal vendored); frontend 1 HIGH (glibc, no fix). All upstream.
  - **Volume leak:** verified fixed (dangling 9→9, total 15→15 through full regression).
  - **RC4:** 272 implemented+tested (+2 from M38), 149 partial, 33 not live-validated, 69 disabled by scope, 13 externally blocked, 91 governance-blocked.
  - **Closure:** `docs/sandbox/M39_CLOSURE.md`. Deliverables: PRODUCT_TESTING_GUIDE.md, traceability matrix, scenario tests, production images.
  - **Storage:** C: ~60 GB free after approved cleanup and VHDX compaction. Docker `docker_data.vhdx` ~34 GB.

- **Mission 38 (2026-12-22, laptop, checkpoint #38; AI-run, not gate evidence):** branch `development/dec21-home` (local only, not pushed). DB **`0031_manual_takeover`** (backup `.local/backups/20261222T112026Z`). Audit valid. **0 non-mock provider requests, 0 real spend, 0 publications.**
  - **Security:** K-S1 (production images cannot re-enable dev auth) and K-S5 (reviewed trusted-issuer recovery evidence; GitHub Actions app refused; bound, fresh, single-use) are implemented. Plan catalogue and platform client directory policies (0029). ADR-0069..0071 are PROPOSED and pending independent security review.
  - **Built:** lanes A–I plus the central work:
    - Temporal Schedule scheduler, with fires on a dedicated `-scheduler` queue;
    - durable media jobs on dedicated media workers;
    - bounded repair;
    - Studio and dashboards;
    - client maturity;
    - automatic mock OpenAI→HeyGen presenter pipeline;
    - egress/revocation;
    - infra/devex;
    - manual takeover fence (0031).
  - **Automatic execution:** yes, in the sandbox. Three synthetic clients' schedules fire through Temporal, run on the core worker plus a separate media worker, and reach the approval queue. Suspension blocks only the suspended client. Shown by `test_m38_e2e_three_clients.py`, mock providers only.
  - **Tests:** backend **3204/0**, frontend **441/0**, integration **100/0** (on a fresh build), three-client/media/scheduler re-run **30/30**. Contracts ok, migrations ok, secret scan 0, deploy check ok.
  - **Closure (`docs/sandbox/M38_CLOSURE.md`):**
    - all 9 lanes are integrated and clean; stale processes are stopped;
    - the earlier "integration 95/0" had run against a stale pre-M37 frontend build; this is fixed in `dev.sh`;
    - images from the integrated tree: backend 51 HIGH (0 fixable), frontend 0 HIGH. A distroless candidate reaches 10 HIGH and is not adopted yet.
  - **RC4:** 270 implemented+tested, 151 partial, 33 not live-validated, 69 disabled by scope, 13 externally blocked, 91 governance-blocked, 0 missing.

- **Mission 37 (2026-12-22, laptop, checkpoint #37; AI-run, not gate evidence):** branch `development/dec21-home` (local only, not pushed). DB **`0023_multi_client`**; audit valid; **0 non-mock provider requests, 0 real spend, 0 publications**. Standing directive added to `AGENTS.md`/`CLAUDE.md`.
  - **Built:** multi-client hierarchy (client lifecycle incl. suspend/archive, brands, plans without prices, limits, social-account registry with vault refs only), Automation Studio (typed versioned definitions, mandatory controls, independent approval, schedules with DST handling, duplicate-proof scheduler tick through the production-run pipeline), per-brand knowledge API, usage/credits summaries, platform admin + client workspace + Automation Studio UI, distributed workers (I-2 done, I-3 partial), HeyGen timeline + script orchestration (mock only), bounded structured repair (opt-in), distroless frontend image, Codex `3877fb3` merged locally. Multi-client/Automation Studio are **PROPOSED** beyond RC4.
  - **RC4 audit:** `docs/sandbox/RC4_AUDIT_M37.md` (all 185 capabilities classified; 141 executable; counts unchanged: 64/65 roles).
  - **Tests:** backend **2918/0**, frontend **391/0**, integration **95/0**, contracts ok, secret scan 0, deploy check ok.
  - **Not done:** Temporal Schedule driver for the tick, distributed-render route (L00), I-3 render pipelines on media workers, real HeyGen/OpenAI execution (held by owner records), Lane H beyond repair wiring. Decisions pending: K-S1, K-S5, two reviewed RLS policy exceptions, `on_invalid="hold"` adoption.

- **Home session (2026-12-21/22, laptop, checkpoint #36; AI-run, not gate evidence):** branch `development/dec21-home` (local only) from `00de2fe`; 5 lanes (OpenAI, HeyGen, content pipeline, deployment, frontend) + integration fixes. DB **`0022_video_jobs`**; audit valid; zero real requests, spend and publications.
  - **Tests:** backend **2839/0**, frontend **340**, integration **95**, contracts ok, migrations ok, secret scan 0, npm audit 0, deploy/topology check ok, Trivy 0 fixable.
  - **Keys:** OpenAI and HeyGen present (presence only); webhook secret empty; real execution OFF. Both providers NOT READY only on owner/human records (rates, consent, owner-verify, authorize, billing approval, GO) and the run-time flag. Smoke plans: `docs/sandbox/ACTIVATION_SMOKE_TESTS.md`.

- **Day 2 (2026-12-19, desktop, branch `development/dec19-workflows`, local commits only, not pushed):** **W10** static images and carousels (specifications only, nothing rendered; commit `19658c6`) and **W26** compliance, policy and rights changes (append-only brand policy versions, approval revocation, calendar holds, schedule cancellation, memory retraction, enforcement in planner and reviews; migration `0005_policy_changes`; API `/sandbox/v1/policy`; console page Policy & Rights) and **W20** memory retrieval and context handoff with T03 alignment (Context Passport, deny-by-default envelope, durable task records with globally unique task IDs, receipt, memory feedback; registry-resolved receivers enforced in `validate_plan`; migration `0006_context_handoffs`; API `/sandbox/v1/context`; console page Context Handoffs; commit `bf3dc3b`) and **W08** long-form YouTube video (specifications only: chaptered script, 16:9 storyboard, versioned cut manifest with chapter markers, captions, thumbnail, metadata with a chapter list, creative QA; holds when approved knowledge is too thin for three chapters; Studio and calendar format `long_video`; commit `f4562af`) and **W04** permitted manual data fallback (backend + API `/sandbox/v1/evidence`; console page not built). Executable now **22 roles / 31 capabilities** (was 17/19 at the start of day 1's count, 17/23 after W10, 20/27 after W26/W20, 20/29 after W08). **Development paused on the owner's instruction (2026-12-19); waiting for the next instruction.** **Verified on this desktop (AI-run):** 157 DB-free backend unit tests via a scratch harness (pytest needs the throwaway Postgres), contracts ok×3, frontend tsc + eslint + build + offline Playwright 40/40. **Verification 2026-12-19 (after SVM was re-enabled, B-08 resolved again; AI-run, not gate evidence):** persistent DB was at 0002. It was backed up to `.local/backups/20261219T082338Z` (checksums OK) and migrated to **0006_context_handoffs (head)**, with row counts unchanged and the audit chain valid. The missing synthetic knowledge pack was seeded idempotently (`memory_items` 8). `./dev.sh up`: all 6 services OK. Health: HOLD, live false, paid false, cap 0. Watchdog: 0 incidents. `./dev.sh test backend` **462/0**; `./dev.sh test integration` **19/19**, after rebuilding a stale served `.next` and fixing an innerText/textContent test bug in `connected.spec.ts`. Details are in checkpoint #23.

- **Phase:** H0 readiness prepared by an AI agent. **The H0 clock has not started**: there is no L00/L06 acknowledgement and no kickoff time (B-01). Formal task start is gated on T00 (B-21).
- **Release verification:** integrity VERIFIED (inner digest, 489 manifest hashes, 302-file candidate). The **official regression on Linux (WSL2 Ubuntu, fresh candidate, unmodified scripts) passed 934/934 with exit 0**; see `docs/h0/RELEASE_VERIFICATION.md` §4. This was AI-executed, so L06 and a human must witness or repeat it. The owner digest still needs out-of-band confirmation (B-11).
- **Environment:** WSL2 + Ubuntu 26.04.1 OK · Docker Desktop on WSL2 OK (hello-world PASS; disk image still on C:, relocation pending approval, B-19) · Python 3.12.10 + uv 0.13.17 · Node 26.15.0 (Windows) / v22.23.5 (Linux verification).
- **Local stack:** ACTIVE (dev only). On 2026-12-18 after SVM was re-enabled: PostgreSQL 16 + pgvector 0.8.7, Temporal (namespace `brain-nexus-dev`, UI :8233) and Garage are all healthy; `tools/infra/verify_dev_stack.py` gave **11/11 PASS**, including forced-RLS tenant isolation and an S3 round trip (`docs/h0/evidence/infra/04_verify_dev_stack.json`; AI-run, not gate evidence). The Docker disk is still on C: (B-19).
- **Spec analysis:** current authority (208 files): 207 READ_FULL / 1 READ_PARTIAL (master spec; gaps documented in batch E1 §11 and F1) / 0 MACHINE_INDEXED. Batches A–F are kept privately, see `docs/spec_analysis/README.md`; F2 completed build tickets, capability acceptance, the 4 current machine-indexed files, C-01..C-24 matrix and the 155-ticket lane proposal. The 3 remaining MACHINE_INDEXED files are overlay history.
- **Registry counts:** all verified (627 / 52 / 185 / 65 / 185 / 34 / 24 / 504 / 46).
- **Application code:** none on `main`. **Sandbox monorepo** (ADR-0021; not baseline, not evidence) on branch `integration/monorepo-sandbox`: `apps/backend` (FastAPI, forced RLS, zero-spend gateway, publish gate, Temporal + LangGraph, `/sandbox/v1` API) + `apps/frontend` (Next.js premium operator console, Content Studio) + `packages/contracts|schemas`, persistent DB `bn_sandbox_dev`, tests on disposable DBs only, `./dev.sh up` never resets data. Last verified (AI-run, laptop, 2026-12-18): contracts ok×3, backend **321 passed**, offline Playwright 40/40, connected **12/12**, `./dev.sh health` 6/6. **Central Brain V1: sandbox prototype working** (`docs/progress/CENTRAL_BRAIN_V1.md`): 65 roles registered, **17 roles / 19 capabilities implemented, tested and executable** (W12 WhatsApp: A14, A15, A28, A43; W09 YouTube Shorts: A15, A18, A19, A21, A20, A28, A22, manifest-only media; W05 portfolio: A10, A12, A13, A04, A03; W14 scheduling preparation: A27, A42, A29 prepare-only, publish blocked; 2026-12-19: backend 382 passed, connected 15/15), Content Calendar for 7 WhatsApp + 3 YouTube channels, deterministic routing (no LLM reasoning), mock-only spend, ends at a pending human approval; API `/sandbox/v1/brain/*` and an opt-in Content Studio engine. **T22 watchdog: sandbox foundation running** as a separate process on :8090 (stdlib only, own SQLite state, mock sinks; freeze consumers not wired yet). Formal T03/T05/T06/T22 status stays NOT_STARTED (T00). Persistent DB `bn_sandbox_dev` is at revision `0004_calendar_scheduling` (backup taken first in `.local/backups/`). New machine: `docs/setup/LAPTOP_SETUP.md`.
- **Git:** working branch `integration/monorepo-sandbox`; `main` = H0 docs only, not merged. Remote `origin` = GitHub `insight-edge-dev/brainnexus`. **On 2026-12-18 the GitHub API reported it as PUBLIC** (unauthenticated read; `private: false`), with 3 commits pushed on 2026-12-17 (`1f1e485`). Those commits contain H0 docs derived from the confidential spec (requirement registries, client scope mapping, developer prompts) and the commit author e-mail. No credentials, reference archives or DB dumps were found in any branch. **No push until a human makes the repo private and authorizes it (B-02).** H0 commit 1 is `dc9c5fbca0a85e5a76397565101cdb02dcf5e825`. These are **not** the official baseline SHA.
- **GitHub sync 2026-12-19, update:** on the owner's explicit instruction ("push anyway", repo still PUBLIC), `integration/monorepo-sandbox` was pushed to `origin` at `7e8fc9c` (no force). The spec-derived files listed below are therefore now public (owner-accepted deviation, extends B-02). `main` was not merged or pushed (`origin/main` = `421558b`). Original assessment: **blocked by confidentiality.** `origin/main` = `421558b` (PR #1 merged the integration branch up to `3ac60ed`). Local `integration/monorepo-sandbox` = 12 commits ahead (`046288a` … `4925b29` plus the end-of-day docs commit). Those commits add spec-derived material that is not public yet: `prompt_registry/data/registry_snapshot.json` (agent manifests, authority, tools, gates and test references extracted from the confidential RC3 requirements tree; the Central Brain cannot run without it), H0 intake/preflight outputs, the client readiness report, the T00 approval package and readiness matrix, and evidence logs with local user paths. No credentials, env files or DB dumps were found (secret scan + `check_credential_isolation.py` 9/9 PASS). A clean public branch is not possible without either publishing the snapshot or refactoring the engine to load it from a git-ignored local file, which is feature work and was not started. Nothing was merged or pushed; local `main` = `origin/main`. Unblock: the owner makes the repo private (or provides a private remote), **or** approves the snapshot refactor plus a doc split. Handover meanwhile: git bundle over a private channel (`docs/setup/LAPTOP_SETUP.md` §14).
- **Decisions:** ADR-0001…0026 are PROVISIONAL-DEV (developer direction, not the formal L00/client acceptance). Classification: `docs/decisions/DECISION_CLASSIFICATION.md`.
- **Production:** HOLD. Live/paid: OFF. Website scope: pending confirmation.
- **Open blockers:** 23 of 26 (B-08 resolved again on 2026-12-18; B-02 partial). Decisions drafted: B-18, B-22…B-26. Nothing technical is blocking; what is left needs human sign-offs and decisions.
- **H0 readiness (2026-12-18):** `docs/h0/H0_READINESS_MATRIX.md`. The Bible's `preflight.py` on the AI-built intake: h0 phase 14 missing / discovery 166 missing, **all human inputs, 0 technical gaps**; 25 checklist items: 6 AI-verified, 8 partial (human-gated), 11 blocked on human/client, 0 independently accepted. Client summary: `docs/h0/H0_CLIENT_READINESS_REPORT.md`.
- **State (owner direction 2026-12-19):** H0 technical readiness **COMPLETE** · formal H0 acceptance **PENDING** (not fabricated; see `docs/h0/H0_READINESS_MATRIX.md`) · operating model: two developers + AI-assisted development · mode: authorized sandbox engineering (product development resumed).
- **Owner decisions 2026-12-19:** repo stays **public** (formal private-repo requirement unmet, recorded deviation B-02; private intake lives in git-ignored `.local/h0`). Team = two developers. Preflight what-if: **minimum to pass the H0 check = 2 developers + 1 non-developer independent QA + owner/founder as release approver**.
- **Parallel batch 1 (2026-12-19, checkpoint #24; AI-run, not gate evidence):** five lanes in isolated worktrees, merged in order: W04 console page, W21 prompt optimization, W23 security isolation and credentials, W22 Agent Factory, W07 Creative Think Tank. Executable **37 roles / 46 capabilities** (was 22/31). `./dev.sh test backend` **548/0**, `./dev.sh test integration` **21/21**, frontend 47/47, contracts ok; persistent DB still 0006, audit valid, publish_records 0. Defects found at integration and fixed: W04 `observed_at` and `counts` wire format, W07 missing `votes_decide`.
- **Parallel batch 3 (2026-12-19, checkpoint #26; AI-run, not gate evidence):** five lanes: W16 metrics, W17 first-party attribution, W18 optimization proposals (recorded/synthetic evidence only, never applied), W29 usage metering (migration 0008, append-only, real spend refused), W30 synthetic credit ledger (migration 0009, no real prices or billing), W24 DB-enforced recovery claims (migration 0007), cancellation fix, read-only watchdog state endpoint, console pages /onboarding /pipeline /articles /recovery and W21/W22/W23 forms. Executable **47 roles / 69 capabilities**; workflows **23 / 34**. W06 YouTube not implemented; W15 BLOCKED. Backend **763/0**, frontend **108/108**, integration **38/38**, contracts ok; DB **0009_credit_ledger** (backup `20261219T111500Z`), audit valid, publish_records 0, no non-synthetic spend.
- **Infrastructure checkpoint (2026-12-19, laptop, checkpoint #29; AI-run, not gate evidence):** the Batch 6 configuration and deployment requirement, done centrally (no Batch 6 lanes running; main Batch 6 prompt not received).
  - **Configuration:** one typed layer for development, staging, production and test (ADR-0027, PROPOSED). Root `.env` (template `.env.example`) for local credentials; staging/production read no files and fail closed.
  - **Tooling:** `dev.ps1`; `./dev.sh config check | deploy check | test security | test migrations`. Backend tests now use a throwaway Temporal too.
  - **Deployment (prepared, not deployed):** Dockerfiles, deploy compose template, `/livez` and `/readyz`, CI workflow with no deploy job. Docs in `docs/operations/`.
  - **Tests:** backend **1114/0**, frontend **163/163**, integration **43/43**, contracts ok, security 0 findings, migration round trip ok.
  - **DB:** 0010, unchanged; audit valid; zero real spend and zero publish records. OpenAI key absent on this laptop.
  - **Blockers:** staging/production identity provider, T01 digests, T13 Temporal topology, DBA review, backup/alerting, proxy/TLS.
- **Batch 6 accelerated (2026-12-20, laptop, checkpoint #30; AI-run, not gate evidence):** eight parallel lanes merged centrally.
  - **Counts:** executable **55/65 roles, 116/185 capabilities**; 33/34 workflows have executable steps (W25 blocked).
  - **New end-to-end workflows:** W13, W15, W31–W34 (prepare, analyse and hold only).
  - **Added:** staging usage ledger and live-call gates (cap 0), 12 model-ready Central Brain tasks (none live-validated), media pipeline (manifest-first), OIDC foundation (blocked: no crypto dependency, IdP pending), brand memory semantic layer (real embeddings disabled), 7 console pages.
  - **Tests:** backend **1452/0**, frontend **214/214**, integration **43/43**, contracts ok, security 0, migrations ok.
  - **DB:** `0012_memory_embeddings`; audit valid; zero spend and zero publish.
  - **Owner decisions:** listed in checkpoint #30.
- **Office sync and continuation (2026-12-21, desktop, checkpoint #35; AI-run, not gate evidence):** `main` synced to `2680c77`; branch `development/dec21-office` (local only). DB backed up and migrated to **0021_platform_connectors**; 6/6 services healthy (HOLD, live/paid off, cap 0).
  - **OpenAI:** key present in the root `.env` (value not read); NOT READY only on human records + run-time flag; nothing sent.
  - **HeyGen pilot:** v3 adapter (disabled), `Operation.VIDEO`, webhook verifier, consented avatar tasks, presenter endpoint, `./dev.sh heygen …`; `docs/sandbox/HEYGEN_INTEGRATION.md`. Not purchased; no key; no real call.
  - **VPS:** `docs/operations/VPS_DEPLOYMENT_PLAN.md` + templates; nothing purchased or deployed.
  - **Content readiness:** `docs/sandbox/CONTENT_PRODUCTION_READINESS.md` + 67 synthetic eval cases (62 match, 1 known deviation, 4 model-gated).
  - **Tests:** targeted only (134 + 500 + 8 passed), contracts ok, security 0, deploy check ok. No full regression run.
- **Final development completion mission (2026-12-21, laptop, checkpoint #34; AI-run, not gate evidence):** 7 lanes merged into `development/batch4-laptop` (local only). Engineering release candidate in the sandbox; **not production ready, nothing live-validated or formally accepted.**
  - **Counts:** **64/65 roles, 141/185 capabilities** (A07/A30/A31 via PROPOSED opt-in annexes), 34/34 workflows; 0 counted capabilities without a runtime path; traceability `docs/sandbox/TRACEABILITY_MATRIX.csv` (0 technically incomplete).
  - **Tests:** backend 2233/0, frontend 267/267, integration 95/0/0, contracts ok, security 0, migrations ok, Trivy 0 fixable. **DB:** `0021_platform_connectors`; audit valid; zero publish, real provider requests, real spend.
  - **OpenAI:** technically ready (Realtime speech, strict cost bounds); NOT executed: owner-verify, authorize, independent billing-approve and GO records missing. Cap 0.
- **Batch 9 final accelerated completion mission (2026-12-21, laptop, checkpoint #33; AI-run, not gate evidence):** six lanes merged into `development/batch4-laptop` (local only, not pushed). **Not production complete; nothing live-validated or formally accepted.**
  - **Counts:** executable **61/65 roles, 137/185 capabilities**, 34/34 workflows; remaining 48 capabilities classified in `docs/sandbox/REMAINING_REQUIREMENTS.md`.
  - **New:** OpenAI activation records and human-only CLI (0019), 19-stage Central Brain production runs (`/production`), provider media ingest/templates/retention/FFmpeg licence policy, release hardening (digest pins, backup-before-migrate, restore drill).
  - **OpenAI:** technical readiness complete; evaluation NOT executed (no owner verification, provider authorization, independent billing approval or GO recorded). Cap 0.
  - **Tests:** backend **1973/0**, frontend **248/248**, integration **59/0/0**, contracts ok, security 0. **DB:** `0019_billing_approval`; audit valid; zero publish, zero real provider requests, zero real spend.
- **Batch 8 final core product completion (2026-12-20, laptop, checkpoint #32; AI-run, not gate evidence):** six lanes merged into `development/batch4-laptop` (local only, not pushed). Implemented and tested in the sandbox; **nothing live-validated, nothing formally accepted**.
  - **Counts:** executable **61/65 roles, 135/185 capabilities**, 34/34 workflows with executable steps (W25 preparation only). Remaining gaps: `docs/sandbox/REMAINING_REQUIREMENTS.md`.
  - **Demonstration ready (synthetic):** `./dev.sh demo init` + `./dev.sh demo run all` (5 demos × 14 stages: 1–13 PASS, optimization HELD on synthetic evidence), `/demo` page with previews/downloads; tenant administration `/admin` with a loopback dev IdP (`./dev.sh idp ...`); model-assisted claim pipeline (assist OFF by default, nothing ever auto-verified); full-length long-form, carousel, voiceover preparation, media lifecycle.
  - **OpenAI:** `./dev.sh openai readiness --db --human` → NOT READY (12 missing; key absent). Owner sequence in `docs/sandbox/B8_A_openai_verification.md` §3. Cap 0.
  - **Tests:** backend **1805/0**, frontend **233/233**, integration **54/54**, contracts ok, security 0, migrations ok. **DB:** `0018_revision_read` (backups verified first); audit valid; zero spend, provider requests and publish records.
- **Batch 7 accelerated product completion (2026-12-20, laptop, checkpoint #31; AI-run, not gate evidence):** eight lanes merged centrally into `development/batch4-laptop` (local only, not pushed).
  - **Counts:** executable **61/65 roles, 124/185 capabilities**; **34/34** workflows have executable steps (W25 is preparation only: step 6 HELD pending T47/T50, step 7 BLOCKED by T51). 7 of the 8 new capabilities run only under PROPOSED routing proposals that are OFF by default.
  - **Working end to end (sandbox):** OIDC login with server-side sessions, tenant memberships and privileged-role MFA (loopback IdP test; no production IdP); real local rendering of PNG/JPEG statics, thumbnails, W10 slides and H.264 MP4 (Shorts 9:16, long-form 16:9) with subtitles, all synthetic and publish BLOCKED; Central Brain ↔ brand memory retrieval (synthetic embedding space only); WhatsApp, Shorts, long-form and static scenarios COMPLETED_WITH_HOLDS; console `/runs`, Render panel, sign-in shell.
  - **OpenAI:** staging evaluation API/CLI and two-request smoke plan ready; `ready_for_real_run=false` (8 missing items). No real request; authorized cap 0.
  - **Tests:** backend **1630 passed / 0 failed**, frontend **229/229**, integration **51 passed / 1 skipped**, contracts ok, security 0, migrations ok.
  - **DB:** `0015_memory_spaces` (backup `20261220T085555Z` verified first); audit valid; zero spend, zero provider requests, zero publish records.
  - **Owner decisions:** listed in checkpoint #31 and `TASK_QUEUE.md`.
- **Parallel batch 5 (2026-12-19, laptop, checkpoint #28; AI-run, not gate evidence):** provider infrastructure and real-AI readiness, local branch `development/batch4-laptop` (not pushed).
  - **Gateway:** hardened (typed execute, retries, circuit breaker, budgets, uncertain-charge reconciliation, health `/providers`).
  - **OpenAI adapter:** on SDK 3.63.0, **disabled by default**; routes and rates `PENDING_OWNER`; smoke script dry-run only.
  - **Central Brain:** typed model tasks and prompt assembly; media asset contracts; YouTube profiles **proposed only**.
  - **Console:** `/research`, `/providers`, W16/W17/W29/W30 forms.
  - **W27/W28:** Guardian, with 9 pairs.
  - **Reliability:** watchdog-gated W24 resume; synthetic sandbox approver.
  - **Executable:** **51 / 65 roles**, **83 / 185 capabilities**, **27 / 34 workflows**.
  - **Tests:** backend **1078/0**, frontend **163/163**, integration **43/43**, contracts ok.
  - **DB:** **0010_provider_requests** (backup `20261219T165234Z`). Audit valid. All zero: `publish_records`, provider requests, real spend.
  - **OpenAI:** the first real request still needs owner-verified routes and rates, an APPROVED decision, an independent staged spend limit, a W29 staged-usage mode and a named human GO. The $5 proposal is not authorized.
- **Parallel batch 4 (2026-12-19, laptop, checkpoint #27; AI-run, not gate evidence):** the laptop was synced to `main` `7729602`, with local branch `development/batch4-laptop` (not pushed). Persistent DB backed up (`20261219T125734Z`) and migrated 0004 → **0009_credit_ledger**. Lanes: approval separation of duties on every subject + final decisions; `/analytics` (W16–W18); `/usage` + `/credits` (W29/W30); W06 YouTube routing (holds at `CREATIVE_PROFILE_PENDING`); W02 + W03 with typed source connectors. Also fixed: cancel during finalize. Added the API readiness matrix `docs/sandbox/API_INTEGRATION_READINESS.md`. Executable **51 / 65 roles**, **74 / 185 capabilities**, **25 / 34 workflows**. Backend **832/0**, frontend **142/142**, integration **39/39**, contracts ok; audit valid; publish_records 0; no real spend.
- **Parallel batch 2 (2026-12-19, checkpoint #25; AI-run, not gate evidence):** six lanes plus a shared A16 C038 fact-check: W01 onboarding, W06 standard pipeline, W11 native article (specification only, website OFF), W19 decision cockpit (+ `/cockpit` page), W24 failure recovery, and console pages for W07/W21/W22/W23. Executable **44 roles / 55 capabilities**; workflows with executable steps **18 / 34**. Batch 1 defects fixed (W07 timeout → HELD + escalation, W07/W22/W23 wire formats; A56/A60 own no step, so not implemented; backup pointer). Integration fixes: client principals refused on internal endpoints; two event kinds that violated a DB CHECK constraint. Backend **668/0**, frontend **80/80**, integration **27/27**, contracts ok; DB still 0006 (backup `20261219T101756Z`), audit valid, publish_records 0. Resumed after a power outage from `7c60877` without redoing work.
- **Next:** waiting for the owner's instruction (W10 + W26 + W20 + W08 + W04 backend verified against Postgres and Temporal on 2026-12-19). Candidates: the W04 console page; then the development order continues: remaining agents and workflows in the spec dependency order → advanced Central Brain. HUMAN: decide the 25 pending sandbox approvals (incl. the W05 portfolio of 2026-12-18) and the GitHub confidentiality question above. Formal: H0 acceptance PENDING; T00 unsigned.
