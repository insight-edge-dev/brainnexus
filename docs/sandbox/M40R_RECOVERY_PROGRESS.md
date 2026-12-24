# Mission 40 recovery: progress and resume (sandbox, pre-T00)

Started 2026-12-23 from `development/dec21-home` @ `2d74922`. Durable resume file: update it at every checkpoint.
Evidence: [`evidence/m40_recovery_verification.md`](evidence/m40_recovery_verification.md). Logs: `.run/m40r/` (git-ignored).
Production HOLD. Live/paid OFF. No provider call, publication or scraping happened in this recovery.

## Workstation migration (restored; regression still open), 2026-12-24

**Resume from `docs/operations/WORKSTATION_MIGRATION_RESUME.md`.** It has the restore result, the fixes for the four
failures below, the open test failures and the next tasks. The rest of this section is the source laptop's record.

The source laptop is frozen and development moves to a new Windows workstation. Follow
`RESTORE_INSTRUCTIONS.md` and `NEXT_DEVELOPMENT_TASKS.md` in the migration package
(`C:\Users\ABHISHEK KUMAR\Desktop\InsideEdge\BN_MIGRATION_20261224\package` on the source laptop).

- Lane G: r8 rerun found a real defect (`from_execution_proposal` without `.mappings()`, 500); fixed in `2d0a4b7`;
  r8 36 passed; reviewed and merged as `765e909`. Merged-tree targeted (lane H + lane G modules): 136 passed.
- Final integrated regression at `765e909` (logs `.run/m41/final/`): selftest, security (0 findings), contracts,
  migrations, config check, deploy check and the WhatsApp gateway (41) passed. **4 failures:** backend 4395 passed /
  1 failed (`test_m41_le_benchmark_api.py::test_roles_scope_and_isolation`: READY 7, expected 0), frontend 651 / 1
  (`connected-m41-ld.spec.ts:341`: the proposal body now carries `corrects_proposal_id: null`), connected integration
  120 / 2 (`automation-studio.spec.ts:102` "draft v2" not shown; `m41-portals-sign-in.spec.ts:159` access-denied
  panel not shown although the backend refused with 403). Causes not confirmed; details and suspected causes in the
  migration package's `NEXT_DEVELOPMENT_TASKS.md`.
- Source state at the freeze: services and infra stopped; DB `0045_rc4_governance` (125 tables, 39944 rows);
  Temporal namespace `brain-nexus-dev`: 137 workflows (128 completed, 8 open `CentralBrainWorkflow`, 0 failed),
  0 Temporal schedules; Garage bucket `bn-dev-artifacts`: 0 objects (media is on disk under `.local/media`).
- The section below (laptop checkpoint) is superseded.

## Laptop checkpoint (superseded), 2026-12-24 07:50 UTC (13:20 IST)

Operator directive: make a safe, resumable checkpoint before the laptop is transported. No full regression was
started. Nothing was pushed. No provider or paid call was made. No data was deleted and nothing was reset.

**State**
- The main checkout is clean: `development/dec21-home`, with this checkpoint's docs commit on top of `5859c68`. Local
  commits only.
- The persistent DB `bn_sandbox_dev` is at `0045_rc4_governance`, the single head. Verified backups (sha256 and
  `pg_restore --list`):
  - `.local/backups/20261224T033428Z`, taken before 0040–0044;
  - `.local/backups/20261224T062958Z`, taken before 0045 (1606 entries);
  - `.local/backups/20261224T074950Z`, this checkpoint (1629 entries); it is `LATEST`.
- The services were stopped in this order:
  1. `./dev.sh workers stop all`: core and media workers.
  2. `./dev.sh stop`: backend, dev IdP, frontend, WA gateway and watchdog. No PID file is left, and nothing listens on
     3100, 8000, 8090, 8091, 8092, 8189 or 47811.
  3. `./dev.sh infra stop`, which runs `compose stop`. It keeps the containers and the volumes
     `brain-nexus-dev_pgdata`, `_temporaldata`, `_garagedata` and `_garagemeta`.
- Postgres shut down cleanly and wrote its shutdown checkpoint.
- Temporal exited 137 about 1 s after the stop signal, with no error in its log. Its SQLite state is on the kept
  `temporaldata` volume; check its health first at resume.
- Logs: `.run/m41/checkpoint/` (git-ignored).
- Left running because it is not part of this project: a native Windows PostgreSQL service (`postgres.exe`) on host
  port 5432.
- Session tooling was copied from the temporary scratchpad to `.run/m41/session-scratchpad/` (git-ignored, local only):
  the prepared scripts (including `final_regression.sh`), the Mission 41 directive text and the lane briefs. Files over
  1 MB were not copied.

**Worktrees** (all clean)

| Worktree | Branch @ commit | State |
|---|---|---|
| `brainnexus` (main checkout) | `development/dec21-home` | Integration branch |
| `bn-worktrees/m41-journey-fixes` | `feat/M41-LG-journey-fixes` @ `8410a39` | Lane G WIP checkpoint commit; **not integrated** |
| `bn-worktrees/b9-5-frontend` | `batch9/b9-5-frontend` @ `1942bd5` | Batch 9 lane, already merged. `1942bd5` keeps stray regenerated contract files found uncommitted (dated 2026-12-20). **Do not merge it.** To restore the earlier state: `git reset --mixed HEAD~1` |
| `.claude/worktrees/agent-a4bd405d3d0418872` | `m39/e2e-scenarios` @ `4387f16` | Mission 39, untouched |
| `.claude/worktrees/agent-ac47f06b362ac8618` | `m39/lane-j-rc4-gaps` @ `64c933b` | Mission 39, untouched |

**Lane G: journey-finding fixes** (worktree above; test ports 55781 and 57581)
- Branch commits:
  - `7c7a808`, `f7e7b24`, `438bde9`, `1ac2d0d`;
  - the merge `7288fb5`, which brought in development with lanes E and H;
  - `1f5d041`;
  - the WIP commit `8410a39`. It holds finding 11: the finance-only policy rules follow the run's own classification,
    and an unknown classification still counts as financial.
- Verification:
  - r7 (production runs): 126 passed.
  - r8 (the LG module and the three-client journey) was stopped at the checkpoint after 28 passes and no failures. It
    must be rerun. Its log does not record the exact command.
  - Lane logs: `<worktree>/.run/m41-lg/` (r1–r8, t1–t15, sec1–sec6, `ramgate.log`).
- The lane changed existing tests: `test_m37_knowledge`, `test_m38_e2e_three_clients`, `test_m38_scheduler_db`,
  `test_m41_e2e_three_client_journey` and `test_m41_isolation_matrix`. Review each change and its reason before the
  merge; no justification report arrived before the checkpoint.

**Pending tests** (none is running)
1. Lane G: rerun r8, then review, merge, regenerate the contracts and run targeted tests on the merged tree.
2. Lane H's own targeted tests on the merged tree (`test_m41lh_0045_migration`, `test_m41lh_change_control`,
   `test_m41lh_owner_toggles`). They were deferred because memory was low.
3. The final integrated regression: `bash .run/m41/session-scratchpad/final_regression.sh full`, with logs in
   `.run/m41/final/`. It is prepared and has never been run.

**Resume, in order** (redirect every command to a file; never pipe startup into tail)
1. `./dev.sh infra up`. It starts the stopped containers and never recreates them or deletes volumes. Then check the
   Postgres and Temporal health.
2. Start the services:
   - `./dev.sh idp up`;
   - `env BN_TEMPORAL_DISPATCH=queue ./dev.sh up` (in queue mode, `up` starts both workers itself);
   - `./dev.sh wa up`.

   Then check them with `./dev.sh health`, `./dev.sh status` and `./dev.sh workers status`.
3. Rerun Lane G's r8 in its worktree, with at least 2.5 GB of memory free:
   `BN_CI_PG_PORT=55781 BN_CI_TEMPORAL_PORT=57581 ./dev.sh test backend src/brain_nexus/tests/test_m41_lg_journey_fixes.py src/brain_nexus/tests/test_m41_e2e_three_client_journey.py`.
   Then review and merge the lane as described above.
4. Run Lane H's targeted tests from the main checkout, on ports 55651 and 57451.
5. Run the final integrated regression (pending test 3).
6. Regenerate RC4 if anything changed, then write the final report (§32 A–F, with the §31 URLs).

Real providers stay human-only, and no activation record exists. The owner and L00 must first take decisions D1–D7
in `docs/sandbox/M41_REAL_BENCHMARK_APPROVAL_CHECKLIST.md`.

## Environment (as recovered)

- Persistent DB `bn_sandbox_dev`: revision `0039_competitor_sources_rls` (single head). It was not migrated or reset in
  this recovery. A read-only catalog check confirms FORCE RLS on `competitors`, `research_sources` and
  `competitor_sources`, plus both composite FKs.
- Backup `.local/backups/20261223T135452Z`: `sha256sum -c` OK (dump + state file).
- Stack: `./dev.sh idp up`, then `BN_TEMPORAL_DISPATCH=queue ./dev.sh up` (backend, frontend, watchdog, core and media
  workers), then `./dev.sh wa up` (WhatsApp gateway, fake engines). Never pipe startup output into `tail` on this host:
  detached native processes inherit the pipe handle and the pipe never closes.
- Never edit `dev.sh` while a `./dev.sh` command from the same checkout is running. Bash reads the script
  incrementally, and the running command resumes at a stale offset (seen once: `line 1029: syntax error` after a
  run that passed).

## Defects (Section 4)

| ID | Defect | State | Proof |
|---|---|---|---|
| A | Three-client E2E intermittent in the full suite | Analysed; not reproduced (passes in the full baseline and on the working tree under concurrent load). Teardown leak fixed. See evidence §A. | `.run/m40r/backend-baseline-2d74922.log`, `.run/m40r/rl-e2e-wt.log` |
| B | Rate limiter: forged-credential bypass, unbounded state | Fixed (verified credentials only, bounded LRU, global ceiling, trusted-proxy XFF). Follow-up regression found and fixed: in-process pipeline calls are never charged, and runner workload sessions count as verified. | `test_m40r_rate_limit_hardening.py` |
| C | Migration 0039 backfill/guard ran under FORCE RLS as the owner (no-op backfill, dead guard, failing FK validation) | Fixed in the migration file. Proven on real rows (backfill, fail-closed guard, rollback, FORCE restored). No live-DB change was needed (0 links there). | `test_m40r_migration_0039.py` (9/9 with `test_m40_intelligence_api.py`) |
| D | split_accent thumbnail / gradient_brand body contrast | Fixed in the design (band geometry, legibility tone, text on the measured region). The threshold is unchanged and bad palettes still fail. | `test_b7c_render.py`, render run 198/0 |
| E | Rotated dev credentials | Verified live: 3 current tokens 200, forged/near-miss/none 401, BFF 200. Old values not re-tested (they exist only in the agent transcript, which was deliberately not read). | evidence §E |
| + | `worker_heartbeat` hardcoded `"sandbox-in-api"` in queue mode | Fixed: Temporal poller list, cached, "not reported" on failure, degraded when a queue has no live poller. | `test_m40r_worker_heartbeat.py` |
| + | WhatsApp gateway: no start command; flaky revoke test | `./dev.sh wa up|status|stop` added (fake mode only). Test now waits for the async revoke with a bound and asserts the immediate send refusal. | gateway `npm test` 41/41 ×3 |

## Checkpoints

- `d6aa6c0` (local commit, not pushed): recovery fixes for defects B, C, D, the heartbeat, the gateway command and the
  E2E teardown. Final full regression PENDING when committed.
- Baseline full backend at `2d74922`: **3589 passed / 0 failed** (1:09:54), no volume leak. Worktree removed
  (junction unlinked first).

- `27ec902`: baseline result + RC4 partials audit split by publication gate (docs/tools only).
- Provider readiness (offline, names only): `evidence/m40r_provider_readiness.md`.

## Lanes in flight (operator directive 2026-12-24: implementation first, targeted tests, one integrated full run)

| Lane | Worktree / branch | Scope | CI ports |
|---|---|---|---|
| S6A | merged `806b696` (worktree removed) | 12 of 16 placed as W08/W09/W10 format variants plus two media runs (A22 C063 W10 carousel slideshow encoding QA, A43 C030 W12 WhatsApp motion audio clearance). Not placed (owner/L00 decision needed): A18 C023 W07 s4 (Think Tank format fixed to "decision"; needs an API field), A19 C052 W09 s3 (long-form cut has no meaning in the 60 s Shorts flow), A18 C022 W06 s5 (would change today's WhatsApp carousel plans), A16 C019 W06 s4 (Batch 9 decision "W06 keeps C038"). Combined S6A+S6B targeted run: 224/0 | 55661/57461 |
| S6B | merged `7b89fb3` (worktree removed) | 4 of 10 placed: A35 C044 W15, A36 C125 W15, A36 C126 W15, A36 C122 W17. Not placed (owner/L00 decision needed): A42 C037 W04/W16/W26 (no approval subject in those flows), A42 C046 W14 (format slot taken, no body), A35 C060 W18 (YouTube excluded from analytics labels), A35 C121 W18 (no CTA destination in W18) | 55671/57471 |
| PB | merged `84b0517` (contracts regenerated centrally: ok, tsc clean) | Automation Studio: wire-shape run/schedule detail, fire lateness, per-client fire lock (`TENANT_BUSY` retry, `DEFERRED_TENANT_BUSY`), cascade auto-resume on client reactivation, brand monthly budget refusal, "not reported" fixes. Version approval stays single independent approver (existing contract). Lane tests: backend 41+36+63, frontend 517/0 | 55691/57491 |
| LB | merged `41e2306` (worktree removed; merged-tree targeted run 154/0: LB modules, migration heads 0039/0040/0041, S6A creative API, media production/workers/offhost ledger, media APIs) | Cloudinary store (OP-12): migration `0041_cloudinary_media_store`; selected only with `BN_MEDIA_STORE_BACKEND=cloudinary` + live activation records, else 503 `CLOUDINARY_NOT_AUTHORIZED` (no fallback); public id `bn/<env>/<tenant>/<brand>/<sha256>`, identity = public id + version + sha (no URL stored); authenticated delivery, signed short-lived fetches (client URLs off, TTL <= 300 s); DB/RLS owner check before any provider read; purge human-only; reconcile reports only. `./dev.sh cloudinary readiness|prepare-config|owner-verify|authorize|billing-approve|go|check|revoke`. No Cloudinary request made (fake transport). Lane tests: 33+79+82+334+78 passed, migrations single head 0041, frontend 521/0. Open: queue-mode workers need Cloudinary settings passed by hand; raw format, redirect and chunk re-send unverified live | 55701/57501 |
| LC | merged `4af23c9` (worktree removed; logs in `.run/m41/lanes/lc/`; merged-tree run 531/0 on 41 modules, migrations single head 0044 + round trip, contracts ok, tsc ok) | Creative production lab (OP-07/11/13/16): structured briefs `bn.creative_brief.v2` (deterministic, varied layout families, near-duplicate check, numbers only from verified calculations), Creative DNA from permitted references only (salted hashes, no copied text/media, revocation applied at read), layered HTML/Chromium composition with network blocked (statics, carousels, thumbnails, motion, Shorts, long-form, presenter/hybrid around a mock presenter), weighted QC 20/20/15/15/10/10/10 with mandatory HOLD on financial accuracy/rights/compliance/authorization, bounded component repair (3 attempts, 30 render units), `human_acceptance` CHECKed NOT_ACCEPTED; `/sandbox/v1/creative/lab` (9 paths, internal principals only); UI `/creative/briefs|qc|dna`. Migration renumbered centrally to `0044_creative_production` (after 0043). Owner/L00: Geist font licence confirmation, playbook copy compliance review, brand kit approval (B-KIT check fails until then), 4:5 safe zone and 30 s WhatsApp motion length, voice/presenter activation (voiced and presenter formats always HELD on mock), square data-hero layout rule, independent human review | 55731/57531 |
| LE | merged `a6b4abb` (worktree removed; merged-tree 83/0; contracts identical) | Real-provider benchmark path through the product pipeline (12 Forex deliverables, stages `first`/`full`; mock by default, live refuses without activation records), per-deliverable evidence record (§22 fields; mock values "not reported"), provider readiness matrix (5 providers x 15 checks), consolidated approval checklist with the maximum cost per operation and the exact live command, dashboard benchmark view | 55771/57571 |
| LA | merged `30128d3` (worktree removed) | Super Admin and Client portals (role-aware nav from `GET /portal/me`; the backend decides, the guard is UX only), Content Command Center (`/content` list with filters and status chips, `/content/{id}` detail: preview/playback through the Range proxy, script/captions, timeline, quality, versions, revisions, approval/schedule cards, actions through existing backend paths), `/content/published` (verified publications only; honest empty state while live publishing is OFF), content KPIs on `/`. Migration renumbered centrally to `0042_content_items` (after 0041 Cloudinary). Merged-tree checks: backend targeted 93/0, contracts ok, migrations single head 0042 + round trip, `./dev.sh test frontend` (typecheck, lint, build, Playwright offline + fixtures) 564/0. Open: client team still sees internal consoles (needs an owner/L00 role-model decision); viewer and platform-admin journeys proven by fixtures and backend tests only (no such dev IdP users); list paging in memory | 55711/57511 |
| S7 | merged `bb7c36a` (worktree removed; merged-tree targeted run 400/0 on 24 modules, contracts ok); RC4 regenerated `aed0b3e` | 11 of 24 placed as format variants/typed-endpoint variants (A28 C036 W08/W09, A28 C027 W10/W11/W12, A38 C048 W13/W17, A38 C127 W16/W18, A38 C062 W04, A38 C103 W04); 13 not placed (platform-label filters, no data). `RC4_PLACEMENT_DECISIONS.json`: 23 owner/L00 decision records, all applied (placed → unplaced). Regeneration: matrix triples implemented+tested 202 → 213, blocking triples 57 → 46 (unplaced 29, post-publication 17); requirement statuses unchanged (299 implemented+tested, 113 partial), none worse | 55741/57541 |
| S8 | merged `2ef7b8e` (worktree removed; merged-tree 102/0 conformance + contract tests, contracts ok, security 0) | RC4 contracts K02–K24 (T04): 20 PROPOSED JSON Schemas generated from the implementing models through `export_schemas.py`, field map `packages/schemas/rc4_contract_field_map.json` (323 RC4 field entries: 150 MAPPED, 167 MISSING, 6 NOT_APPLICABLE), 67 conformance tests on real producer output. No status changed: every contract still has MISSING fields (each needs a migration, a producer/API change or an L00 envelope decision); the classifier names them and refuses implemented+tested while any remain. L00 review pending; independent draft 2020-12 meta-schema check not run (no jsonschema environment on this host) | 55761/57561 |
| LD | merged `c9b23ff` (worktree removed) | Category intelligence (OP-05/06/08/09/15): taxonomy Industry→Category→Subcategory→Niche (platform_admin only, versioned, never deleted; synthetic seed 41 nodes / 6 industries), per-client authorization + per-brand niches (RLS re-check), three knowledge levels with one authorization-first composer (shared: curated or consented + independently reviewed promotion; client: per-brand grant only; brand memory unchanged), SSRF-safe acquisition (real collectors refuse `COLLECTOR_DISABLED` before any DNS/socket), per-execution knowledge references + `/why`, Learning Center (synthetic evaluation, independent approval, rollback; no fine-tuning). Migration renumbered to `0043_category_intelligence`; duplicate `brain_executions_id_scope_key` (also created by 0042) found by the merged-tree run and fixed (0042 owns it). Merged-tree checks: backend targeted 355/0, migrations single head 0043 + round trip, contracts ok, frontend 612/0. Open owner/L00: taxonomy read RLS exception, platform-admin oversight of compose and `/why`, approved-first context ranking, agents consuming active prompt/strategy versions | 55721/57521 |
| LF | merged `0d01b3b` (worktree removed; merged-tree 209/1: the 1 is recovery defect A, see below) | Three clients (Forex education, Real estate, Home workouts) through journey steps 1–15 on the product APIs and workers (16/16 in the lane), isolation matrix 114 rows (API 85, RLS 22 tables, workflow, media delivery), connected spec `e2e-integration/m41-three-client-journey.spec.ts` (central run pending). Product defect fixed: research and client-level knowledge collection kept running for a suspended/archived client (now 403 `CLIENT_SUSPENDED`/`CLIENT_ARCHIVED`). Owner findings in `docs/sandbox/evidence/m41_three_client_journey.md` (approved automation content cannot reach "scheduled"; no API from the W16 report to a Learning Center proposal; brief review does not separate reviewer and requester; `ScenarioRunner._s3_plan` hardcodes category "forex") | 55751/57551 |
| LG | `bn-worktrees/m41-journey-fixes` / `feat/M41-LG-journey-fixes` (base `834a528`) | Lane F journey findings that need no owner decision: brief review separation of duties (12), Content Command Center Cloudinary path through the live activation records (13), suspended/archived clients: analysis and brief generation refused, knowledge/research schedules paused and resumed (9, 8), `_s3_plan` category from the client's taxonomy instead of "forex" (11), W16/W18 → Learning Center proposal API (7), non-finance synthetic fixtures (10). Finding 6 stays an owner/L00 decision | 55781/57581 |
| LH | merged `fbf2507` (worktree removed; migration 0045, single head; persistent DB migrated after backup `20261224T062958Z`) | RC4 gaps no outside dependency blocks: owner toggles QA501-Q03-03 (requested/approved/staged/live per scope; OFF cancels queued work and releases reservations), post-launch challenge/replay QA501-Q07-05 and self-heal isolation QA501-Q09-02 (T18): sandbox replay, independent recheck, stale/poisoned proposals HELD with correction lineage, rollback | 55791/57591 |
| LI | merged `0f22e7f` (done centrally; worktree removed; spec fix `34198fb`) | Super Admin and Client portal sign-in through the dev IdP (development only): `dev-platform-admin` (platform_admin, operator tenant, MFA; never assignable through the admin API), `dev-client-viewer` (client_viewer); `/session` Super Admin sign-in; connected spec 2/2 on the live stack |
| PA | merged `572f6fc` | Intelligence Hub: migration 0040, fixture collectors (real collectors disabled), Temporal research schedules, analysis, daily briefs, knowledge promotion (independent review), Central Brain `market_research` context, `/intelligence` console. Lane tests: backend 75/0 (+133/0, 135/0), frontend 517/0, migrations ok | 55681/57481 |

Placing the 26 S6 triples makes 19 capabilities fully executable (C019 C022 C023 C024 C030 C033 C037 C039 C044 C046
C051 C052 C056 C060 C063 C121 C122 C125 C126), the only blockers of up to 48 partial requirements.

## Next steps (in order)

1. Done: final full backend at `d6aa6c0` 3626/0; migrations ok; deploy check ok; contracts stale since Mission 40
   (fixed by the central regeneration). Note: the RC4 classifier reads the frozen `docs/sandbox/RC4_AUDIT_M37.json`,
   so placed triples move RC4 rows only after that audit is regenerated centrally (S6B dry run: C044/C122/C125/C126
   move to implemented+tested).
2. Merge S6A, S6B, PA locally into `development/dec21-home`. Regenerate contracts (`export_openapi.py`, `npm run gen:api`)
   and traceability (`build_traceability.py` → `rc4_requirements_m38.py` → `rc4_partials_m40r.py`) centrally.
3. Back up (`./dev.sh sandbox backup`), then migrate the persistent DB to 0040. Restart the stack once (`./dev.sh stop`,
   `./dev.sh idp up`, `BN_TEMPORAL_DISPATCH=queue ./dev.sh up`, `./dev.sh wa up`; redirect each to a file, never pipe).
4. One integrated full regression (backend, frontend, connected integration, contracts, migrations, security).
5. Next batch: Automation Studio (Priority B), Content Studio (C), creative production (D).

## Mission 41 (queued 2026-12-24; operator asleep, autonomous within boundaries)

- **Recovery defect A reproduced and root-caused (2026-12-24):** `test_m38_e2e_three_clients` failed on the merged tree
  (the last media-job assertion saw a job that was not SUCCEEDED) and, rerun alone, at step 1 (the newest fire of
  `m38y-two` was correctly HELD with `TOPIC_ALREADY_PLANNED`). Both are test races: the fires API lists the newest slot
  first and the 30 s schedules keep firing while the test waits brand by brand, so it read a later fire and asserted on
  jobs still in flight. Fix (test only, no product change): take the earliest executed fire; freeze the jobs created
  before step 2, wait (bounded) for each to finish, and still require every one to have SUCCEEDED on the media worker.
- **Stale RC4 classification corrected (`19f8f09`):** W08/W09 partial → not live-validated (renders run on media
  workers since M38 lane B / M39 lane F; only the real presenter provider remains), T01 partial → governance-blocked
  (SBOM + licence inventory exist since M39 lane I; the licence review needs a named human). Requirement counts unchanged.

- **Central integration (2026-12-24, after the LC/S8/LF merges and the defect A fix at `834a528`):**
  - Backup `.local/backups/20261224T033428Z` (`sha256sum -c` OK, `pg_restore --list` 1349 entries). `./dev.sh sandbox migrate`: `bn_sandbox_dev` 0039 → **`0044_creative_production`** (single head).
  - Stack restarted in queue mode: all services OK, Temporal pollers core=1 scheduler=1 media=1, WhatsApp gateway OK (fake engines).
  - Connected suite, run 1: 115 passed, 3 failed, 2 skipped (journey skips: no niche selection and no execution yet for the default brand). The 3 failures were media renders `FAILED`, caused by `MEDIA_STORE_NOT_CONFIGURED`: `./dev.sh workers` passed `BN_MEDIA_STORE_DIR` to the core worker only. This was a launcher defect dating from M38 lane H (`b68888c`); the M38 runbook gives the media worker the shared volume. Fixed in `dev.sh`, with a new `./dev.sh selftest` check (all pass). The media worker was restarted and its role guard allows the variable.
- **Stale TECH_GAPS rows corrected (classifier text only; one requirement row changed text, no status change):**
  - poison/injection matrices: DONE in M39 lane J;
  - disabled real YouTube upload client with reconciliation: DONE in M39 lane YT (fake transport only);
  - T042 remaining text updated, still governance-blocked (live publishing OFF);
  - owner toggles and challenge/replay: assigned to lane LH.
- **Interruption (2026-12-24 ~04:25Z):** a transient API connection error (ENOTFOUND) stopped lanes LE, LG and LH
  mid-work. Their uncommitted work was intact in each worktree, and no test container was left behind. All three were
  resumed from their transcripts with their state unchanged. The local stack was unaffected (`./dev.sh health` all OK).
- **Lane I (directive item 8), done centrally:** merged `0f22e7f`; the worktree was removed after unlinking its
  `node_modules` junction (0 reparse points left). It adds dev IdP users `dev-platform-admin` (`platform_admin` in the
  operator tenant, MFA) and `dev-client-viewer` (`client_viewer`, brand-synthetic-a), plus a Super Admin sign-in button
  on `/session`. `platform_admin` can be granted only by server-side bootstrap: no admin API or configuration can
  assign it.
  - Activated on the live stack: `./dev.sh idp up` (new role maps), then `./dev.sh idp seed` (granted the two new users;
    the five existing ones were kept). Restarted in queue mode; health all OK.
  - Browser journeys (directive item 10), connected spec `m41-portals-sign-in.spec.ts`: **2 passed** against :3100
    (`34198fb`). The first run failed on a wrong expectation in the new spec: a client principal is refused with
    `FORBIDDEN` before any route check, so `PLATFORM_ADMIN_REQUIRED` is never reached. The spec now pins the code the
    backend actually returns. There is no product change.
  - Visual walk-through (Playwright browser):
    - Super Admin `/platform` shows 2 clients, 4 brands, 352 pending approvals, 507 mock / 0 real provider requests,
      governance HOLD/OFF and infrastructure OK; `/platform/clients` lists the 2 synthetic clients.
    - The read-only Client portal shows Overview and the Content Command Center (32 items; performance
      "not reported"). Its navigation has only Workspace, Brand and Account.
    - UX follow-up: the header shows the session's internal user id (a UUID) instead of a display name
      (`sessionDisplayName` prefers `user.user_id`, a Batch 7 decision).
- **Lanes E and H merged (2026-12-24):**
  - **LE**, merge `a6b4abb` (lane commit `99471ab`; no migration). The contract regenerated identical. Merged-tree
    tests: LE unit + live-DB, plus config, frontend-contract and infra-devex, **83 passed**. Selftest ok.
    - Reviewed: a live run needs a human principal, and the GO is bound to the caller's own actor id
      (`GO_OPERATOR_MISMATCH`). The CLI refuses AI/CI sessions and non-interactive terminals.
    - Approval checklist: `docs/sandbox/M41_REAL_BENCHMARK_APPROVAL_CHECKLIST.md`. Its commands were verified against
      the activation CLI.
  - **LH**, merge `fbf2507` (lane commit `e912f74`; migration `0045_rc4_governance`). The contract regenerated
    identical. `./dev.sh test migrations`: single head 0045, round trip ok.
  - `/benchmark` now sits in the Super Admin System group (`7007cb8`). Node-only unit specs m41/m41-le/m41-lh: 28
    passed. tsc ok.
  - The readiness matrix was regenerated on the main checkout (`74df166`; names and booleans only, secret scan 0).
  - Worktrees `m41-benchmark` and `m41-rc4-governance` were removed after unlinking their `node_modules` junctions (0
    reparse points left).
- **Persistent DB 0044 → `0045_rc4_governance`:**
  - Verified backup `.local/backups/20261224T062958Z` (`sha256sum -c` OK; `pg_restore --list` 1606 entries).
  - Migrated with `./dev.sh sandbox migrate`, then restarted in queue mode (logs in `.run/m41/integration-0045/`).
  - Health all OK; the workers poll core, scheduler and media; the WhatsApp gateway is OK.
  - `/benchmark` serves 200. `GET /owner-toggles` answers 403 to the default dev principal: it needs a tenant admin
    or the platform admin.
- **Live first stage, even with every human record in place:** today's code would refuse it in its own preflight.
  These are owner/L00 decisions D1–D7 in the checklist:
  - HeyGen worst case USD 6 per clip vs the proposed budget and the USD 5 avatar cap (D1, D2);
  - the OpenAI per-image ceiling is not owner-verified (D3);
  - the brand pipeline must select ElevenLabs and HeyGen (D4);
  - one Cloudinary GO allows 10 uploads vs 53–135 needed (D5);
  - the full stage is not defined (D6);
  - the earlier billable-key policy (D7).
- **Cloudinary in queue mode (directive item 11), `42acb64`:** dev.sh passes the Cloudinary selection and paths to both
  workers only when `BN_MEDIA_STORE_BACKEND=cloudinary` is selected.
  - The key pair goes to the media worker only, from the shell environment only (never read from the root `.env`), and
    only with `BN_MEDIA_ARTIFACT_STORE_SCOPE=media-artifacts`.
  - The core worker uses the credential-free index view.
  - Verified by the selftest (5 new checks, all passed), the worker role guard (placeholder values; both roles
    allowed) and the secret scan (0 findings).
  - Not live-validated: there is no activation record.
- Requirements persisted: `docs/sandbox/PRODUCT_REQUIREMENTS_OPERATOR.md` (OP-01..OP-17), AGENTS.md, CLAUDE.md (`baa3cb5`).
- Real-provider authorization: none exists (no owner verification, rate, route, cap or GO for OpenAI, ElevenLabs or
  HeyGen; no Cloudinary activation record). Re-checked 2026-12-24 with the read-only `./dev.sh <openai|heygen|elevenlabs|cloudinary> status`:
  OWNER_VERIFY, PROVIDER_APPROVE, BILLING_APPROVE and GO are all null for `tenant-sandbox` (`.run/m41/activation-status-*.txt`). No paid call or external upload is made: implement and mock-verify the
  full path, then hand the operator the exact activation steps and maximum costs.
- Slot plan (max 3 agents; each slot is reused as soon as it frees): Lane B Cloudinary store/delivery (backend-only) → Lane A dual
  dashboards + Content Command Center (after PB, frontend shell) → Lane D category intelligence (after PA merges) →
  Lane C creative production → Lane E real benchmark path (mock until authorized).
- Central RC4 regeneration after merges (fixes the stale classification): `build_traceability.py` →
  `rc4_audit_m37.py TRACEABILITY_MATRIX.csv RC4_AUDIT_M37.json` → `rc4_requirements_m38.py` → `rc4_partials_m40r.py`.
  Dry run with S6B only: implemented+tested capabilities 78 → 82, partial 46 → 42.
- Background task `wa up | tail` is a stalled shell wrapper, not the service: the gateway (PID 8832, :47811) is
  healthy. It ends by itself at the planned stack restart; stopping the wrapper could take the gateway down with it.

## Cleanup owed

- Final worktree (and S6A, S6B, PA worktrees after merge), after its runs: `cmd //c rmdir "C:/Users/ABHISHEK KUMAR/Desktop/InsideEdge/bn-worktrees/m40r-final/apps/frontend/node_modules"`,
  list any other reparse points, then `git worktree remove`.
