# Session Checkpoint

> A new session should read this file first, then `CURRENT_STATUS.md` and `TASK_QUEUE.md`. Don't reread the whole Bible.

- **Newest checkpoint (2026-12-25):** Mission 44 paused, not completed: `docs/sandbox/M44_PAUSE_AND_RESUME.md`. The lines below are older.
- **Updated:** 2026-12-23 (AI agent) · Mission 40 in progress (checkpoint pending commit)
- **Latest local commit:** see `git log`; branch `development/dec21-home` local only, not pushed
- **Current task:** Mission 40 — professional product completion, creative excellence, output validation. Phases A, B, C, H complete. Lane C (creative) and Lane J (security) done. Code changes in image.py, pipelines.py, production.py, demo_packages.py. 13 deliverable documents created. See `docs/sandbox/M40_PROGRESS_AND_RESUME.md` and `CURRENT_STATUS.md` for details.

## Recovered state (from git, files and evidence logs)
| Item | State | Evidence |
|---|---|---|
| H0 pack, spec batches A–D | DONE (commits dc9c5fb, 7749487) | docs/h0, docs/spec_analysis |
| Compose stack hardened (healthchecks, limits, no-new-privileges) | DONE, committed by owner in 1f1e485 | infra/compose/compose.dev.yml |
| Image pull, pinned digests | DONE 2026-12-17 15:10 | docs/h0/evidence/infra/01_image_pull.log (uncommitted) |
| Stack up: postgres, temporal, garage all healthy | DONE 2026-12-17 15:11 | 02_stack_up.log (uncommitted) |
| Garage layout, bucket `bn-dev-artifacts`, key `bn-dev` | DONE 2026-12-17 15:12 | 03_garage_bootstrap.log (uncommitted) |
| `tools/infra/verify_dev_stack.py` | **MISSING**: referenced in compose but never written (interrupted) | — |
| Docker disk migration to D:\DockerData (B-19) | **NOT DONE**: vhdx still on C: (2.67 GB); D:\DockerData absent | 00_docker_pre_migration.log |
| Status docs after infra activation | **NOT UPDATED** (CURRENT_STATUS still says "stack not started") | — |
| Remote `origin` + push | Done by owner (not by the AI) | git branch -vv |
| 36 READ_PARTIAL spec files | still partial | docs/h0/SPEC_COVERAGE.json |
| B-18, B-22…B-26 | OPEN (human decisions) | docs/h0/BLOCKERS_REGISTER.csv |
| T00 sign-off | NOT GIVEN | — |

On 2026-12-18 at session start, Docker Desktop was stopped (WSL distros Ubuntu and docker-desktop were both Stopped). Nothing was half-run, and no installs were interrupted.

## Session 3 progress (checkpoint #2)
- Docker Desktop start FAILED: **AMD SVM disabled in firmware** since the 12:01 boot → B-08 REOPENED. Evidence: `docs/h0/evidence/infra/05_virtualization_regression_2026-12-18.log`. Volumes on C: untouched.
- Wrote `tools/infra/verify_dev_stack.py` (10 checks + engine preflight, incl. a forced-RLS tenant isolation probe and an S3 round trip with an ephemeral key). Compiles. **Not yet run against a live stack.**
- Redacted the Garage key ID in `03_garage_bootstrap.log`. Updated B-02, B-08 and B-19 in BLOCKERS_REGISTER.csv.
- Subagents: ADR-0017 (zero-spend) and ADR-0018 (signing) are written in `docs/decisions/`. ADR-0019 (B-22: import receipts only, Studio stays separate), ADR-0020 (B-23: generic-trading/tradomo need a named release_human; signals on HOLD) and the B-18 note (installs from WSL) are written. ADR-0016 (B-25) is in progress. SPEC_COVERAGE still needs to be updated with the full reads that the subagents reported.
- Key finding (ADR-0017): reference K24 requires an approved spend cap > 0 for production, so T51 cannot pass while the cap is 0.

## Session 3 close (checkpoint #3)
- All five ADR drafts and the B-18 note are done. DECISIONS.md has rows ADR-0016…0020 (PROPOSED). Blockers B-18 and B-22…B-26 are marked "OPEN (decision drafted)".
- SPEC_COVERAGE: 171 READ_FULL / 35 READ_PARTIAL / 276 NOT_REVIEWED (history) / 7 MACHINE_INDEXED. The inventory was rebuilt.
- `docs/approvals/T00_APPROVAL_PACKAGE.md` is the single list of human signatures and decisions, plus the two-developer parallel plan.
- Verifier preflight tested against the down engine: FAIL in 20 s, exit 1 (correct). The full check run is still pending B-08.
- Commands run: git log/status, docker desktop start, compose up (failed: no virtualization), systeminfo, build_spec_inventory.py, verify_dev_stack.py (preflight).
- Capacity recalculation (item 16) is NOT done, because the developer-hours input (B-14) is still missing.

## Checkpoint #4 (2026-12-18, after the 12:25 reboot)
- The owner re-enabled SVM, and a hypervisor is detected. Docker 29.10.2 is running. `compose up --wait` exit 0: postgres, temporal and objectstore are healthy, with the 2026-12-17 volumes intact.
- `python tools/infra/verify_dev_stack.py` → **11/11 PASS** (evidence: `docs/h0/evidence/infra/04_verify_dev_stack.json`). Confirmed afterwards: no ephemeral key and no `bn_probe` schema left behind. B-08 RESOLVED.

## Checkpoint #5 (2026-12-18, session 4: developer-supervised continuation)
- The developer authorized local, non-destructive, no-spend preparation. This is **not** T00. Basis: the T00 fallback "Start sandbox without credentials; do not enable live side effects".
- DECISIONS.md: ADR-0001…0009, 0012–0014 and 0016–0020 are now PROVISIONAL-DEV. ADR-0021 (prototype isolation), ADR-0022 (TLS per command) and ADR-0023 (Next.js/TS/Playwright) are new. `docs/decisions/DECISION_CLASSIFICATION.md` holds the A/B/C/D classes and the T00 field split.
- Worktrees: `D:/BN-worktrees/proto-backend` (branch proto/backend-foundation) and `D:/BN-worktrees/proto-frontend` (branch proto/frontend-foundation), both from fadb622. Code only under `prototypes/`.
- Background agents running: backend prototype, frontend prototype, spec batch E1 (registries/contracts) and E2 (tests/fixtures/logs) → `docs/spec_analysis/batch_E*.md` + `coverage/batch_E*_status.json` (the coordinator applies these to SPEC_COVERAGE).
- Inventory reconciliation: the 208 current-authority files = 169 READ_FULL + 35 READ_PARTIAL + 4 MACHINE_INDEXED. The 171 READ_FULL total includes 2 OVERLAY_HISTORY files.

## Checkpoint #6 (2026-12-18, session 4 close)
- Commits: main `aa2fba9` (ADRs, classification, packs, spec E1/E2) + this status commit; `proto/frontend-foundation` 86abc7d; `proto/backend-foundation` 7142e13. Nothing pushed.
- Verified by the coordinator: frontend tsc OK + Playwright 39/39; backend pytest 169/169; dev stack verifier 11/11 after the prototype work.
- Prototype DB footprint: database `bn_proto_test` + cluster roles `bn_proto_owner`/`bn_proto_app` (CONNECT only on that DB). Remove them with `prototypes/backend/scripts/bootstrap_db.py --teardown`.
- Known prototype limits: Playwright pinned to 2 workers (timeouts at the default); TS 6.0.3 (eslint-config-next); `langsmith` is a transitive dependency, never imported, tracing off; `POST /v501/tasks` is not a reference operation.

## Checkpoint #7 (2026-12-18, session 5: integrated sandbox phase, wave 1 launched)
- Developer instruction: do NOT record them as L00 and record no signatures until their designation is confirmed.
- Shared provisional contract: `docs/sandbox/SANDBOX_API_SURFACE.md` (`/sandbox/v1`; not T04, not /v501 parity). Coordinator-owned.
- New worktree `D:/BN-worktrees/proto-watchdog` (branch proto/watchdog from proto/backend-foundation) → `prototypes/watchdog/`.
- Wave 1 agents (no commits; the coordinator re-runs tests and commits): backend M1–M8 (review, sandbox API + OpenAPI export, Central Brain subset, memory, WhatsApp lifecycle, mock media/Garage, security tests; progress in `prototypes/backend/PROGRESS.md`) · watchdog (T22 sandbox; SQLite state; :8090) · frontend wave 1 (Playwright root cause, gen:api pipeline, BFF data layer) · spec F1 (master spec) · spec F2 (tickets, capabilities, 4 machine-indexed files, C-01…C-24 matrix, 155-ticket lane proposal).
- Wave 2 (after backend M2+ and frontend wave 1): wire the frontend pages to the live backend (dashboard views from Phase 8), Playwright e2e against the live stack.
- Coverage accounting: 201 + 3 + **4 MACHINE_INDEXED** = 208 (the 4 machine-indexed files are being classified in F2).

## Checkpoint #8 (2026-12-18, session 6: recovery after Freebuff interruption)
- **Current branches:** `main` (D:/BRAIN NEXUS); `proto/backend-foundation` (D:/BN-worktrees/proto-backend); `proto/frontend-foundation` (D:/BN-worktrees/proto-frontend); `proto/watchdog` (D:/BN-worktrees/proto-watchdog; clean, no wave-1 files).
- **Completed changes (local commits only):**
  - Backend sandbox wave 1: `/sandbox/v1` router/service/models, correlation-ID middleware, workflows result `draft`, migration `0002_sandbox_approvals.py`, deterministic OpenAPI export, `seed_sandbox.py`, `run_local_sandbox.sh`, 25 sandbox API tests.
  - Frontend sandbox wave 1: explicit modes (`connected-sandbox` default, `offline-demo`), server-only BFF proxy, generated API types (`gen:api`), `use-sandbox`/`sandbox-client`, connected views, mode indicator, connection error with retry, mode e2e + 6 connected integration tests.
  - Main docs: `docs/sandbox/SANDBOX_API_SURFACE.md`, `docs/spec_analysis/batch_F1_master_specification.md` (F1 completed; ends with `chapters done`), this checkpoint.
- **Incomplete changes (wave 1, not done before the interruption; not started in recovery):**
  - Watchdog worktree: `prototypes/watchdog/` is absent; T22 sandbox not started.
  - Spec F2 (tickets, capabilities, 4 machine-indexed files, C-01…C-24 matrix, 155-ticket lane proposal) has no output files.
  - `prototypes/backend/PROGRESS.md` (named in checkpoint #7) does not exist.
  - No pushes; T00 sign-off still absent.
- **Test results (AI re-run 2026-12-18T09:48Z; prototype only, not gate evidence):** backend pytest 194/194 (25 in `test_sandbox_api.py`); backend OpenAPI `--check` ok; frontend `gen:api:check` ok, typecheck/lint/build exit 0, Playwright offline-demo 40/40, Playwright connected integration 6/6 against the local stack. Leftover dev servers were stopped. Full details in each prototype `TEST_RESULTS.txt`.
- **Exact next task:** finish the remaining wave 1 outputs — spec F2, then T22 watchdog prototype (separate process on :8090, SQLite state); afterwards wave 2 frontend/backend wiring. T00 remains the gate for real tasks.
- **Relevant paths:** `prototypes/backend/src/brain_nexus/sandbox/`, `prototypes/backend/scripts/`, `prototypes/backend/contracts/openapi.json`, `prototypes/frontend/app/api/sandbox/[...path]/route.ts`, `prototypes/frontend/src/contracts/generated.ts`, `prototypes/frontend/e2e-integration/connected.spec.ts`, `docs/sandbox/SANDBOX_API_SURFACE.md`.

## Checkpoint #9 (2026-12-18, session 7: specification F2 complete)
- **F2 completed (read-only spec analysis):** `buildTicketsV501.json` and `capabilityAcceptanceV44.json` are READ_FULL (155 C/O narrative and all 185 acceptance rows); all 4 current-authority MACHINE_INDEXED files are READ_FULL (`TEAM_QA_RESOLUTION_V501.json`, `acceptanceApplicabilityV47.json`, `roleTriggersV48.json`, `TEAM_REQUIREMENTS_TREE_RC3.json`); C-01..C-24 matrix consolidated; 155-ticket lane proposal produced.
- **Artifacts:** `docs/spec_analysis/batch_F2_tickets_capabilities.md`; `docs/spec_analysis/C01_C24_CONTRACT_CONFLICTS.csv` (24 rows, all PENDING_L00); `docs/spec_analysis/F2_ticket_lane_proposal.csv` (L02-A 25 / L03 53 / L04 77 / L05 0, all PROPOSAL_PENDING_L00); `docs/spec_analysis/coverage/batch_F2.json`.
- **Coverage reconciled (208-file inventory):** current authority = 207 READ_FULL + 1 READ_PARTIAL (BRAIN_NEXUS_Master_Specification_V501.json; gaps remain) + 0 MACHINE_INDEXED. Whole inventory 489 = 209 READ_FULL + 1 READ_PARTIAL + 3 MACHINE_INDEXED (overlay history) + 276 NOT_REVIEWED. `SPEC_COVERAGE.json` and `SPEC_INVENTORY.csv` rebuilt.
- **Unresolved (carried):** U-01 O-series narrative arrays vs C-series strings; U-02 77 C-series CA44 `expected` rows omit the V4.7 sentence (use buildTickets `validation`); U-03 lane proposal pending L00; U-04 C-01..C-24 pending L00; U-05 no actual evidence/authority (574 rows, 53 leaves, 37 open UI criteria, 14 HOLD blockers); U-06 stale OPEN_BLOCKERS release label RC2; U-07 E1 ticket anomalies (V4C28 refs, V4C17 zero leaves, priority skew, test fan-out).
- **Exact next task:** T22 watchdog prototype in `D:/BN-worktrees/proto-watchdog` (separate process on :8090, SQLite state); do not start until a new session/instruction. T00 remains the gate for real tasks.
- **No remote push, paid API or production action in this session.**

## Checkpoint #10 (2026-12-18, session 8: premium UI redesign of the sandbox frontend)
- Developer request: client-demo-quality UI for the sandbox operator console. Prototype only (ADR-0021); **not** a task, not gate evidence.
- `proto/frontend-foundation` @ `1dc89d6` (worktree `D:/BN-worktrees/proto-frontend`): design system, app shell (sidebar with Planned modules, topbar, compact safety strip with all six disclosures), redesigned Overview/Platforms/Approvals/Spend, new Content Studio, Workflows and System Health pages. No new dependencies. Backend unchanged.
- Behaviour change: in Connected Sandbox Mode, Approve/Reject are enabled for PENDING non-signal items only when `/sandbox/v1/context` grants `sandbox_approver`, behind a confirmation dialog with an Idempotency-Key. The backend decides and issues synthetic receipts only. Signal items stay HOLD. Offline Demo Mode keeps all approvals disabled.
- Verification (AI-run): tsc 0, eslint 0, next build 0; offline Playwright 40/40; connected integration 10 passed / 1 skipped (env-gated token test; token absence checked separately across 7 pages + static bundles); no browser console errors.
- Runtime: backend :8000 untouched (same process). Frontend :3100 now serves the redesigned build (`.next-redesign`, PID at cutover 28844) with the **same** ephemeral dev token, carried over in memory from the old process (never written to disk). The old frontend process was stopped. `.next` was rebuilt as well, so `run_local_sandbox.sh` will also serve the redesign.
- Side effect: test and demo runs created extra synthetic content requests and PENDING approvals in the sandbox (in-memory requests + `bn_proto_test` rows). They are synthetic and are cleared by re-running bootstrap/seed.

## Checkpoint #11 (2026-12-18, session 8: sandbox monorepo consolidation)
- Branch `integration/monorepo-sandbox` @ `d86d3fd` in the new worktree `D:/BN-worktrees/monorepo-sandbox` (from `main` @ `8ec4c72`). `--no-ff` merges of `proto/backend-foundation` and `proto/frontend-foundation` (history kept); `proto/watchdog` was already contained and has no watchdog code. Not merged to `main`.
- Layout: `apps/backend`, `apps/frontend` (pure `git mv`), `packages/contracts/openapi.json` (single authoritative copy), `packages/schemas/`. Root `dev.sh` (setup/infra/sandbox/backend/frontend/watchdog/test/health/stop), `brain-nexus.code-workspace`, `apps/frontend/.env.example`, `.gitattributes`. Not created: `apps/watchdog`, `packages/api-client` (no code / a single consumer).
- Hazard fixed in tooling: the backend pytest suite drops `bn_proto_test` and resets the `bn_proto_app` password. `./dev.sh test backend` always uses a throwaway Postgres container. Never run pytest against the dev stack.
- Validation (AI-run, not gate evidence): contracts --check ok ×3; pytest 194 passed (parity with the original worktree: 194); tsc/eslint/build 0; offline Playwright 40/40; connected integration 10 passed + 1 env-gated skip; `verify_dev_stack.py` 11/11; token absent from pages, bundles and tracked files; live data intact (all pre-existing records unchanged, audit chain valid with its prefix preserved).
- Runtime: frontend :3100 = `monorepo-sandbox/apps/frontend` (same in-memory session token). Backend :8000 = original process from `proto-backend` (not restarted; moving it needs `./dev.sh sandbox --yes`, which reseeds the synthetic DB).
- Record, risks and rollback: `docs/progress/MONOREPO_MIGRATION.md` on the integration branch. Original worktrees kept; deleting them needs explicit authorization.

## Checkpoint #12 (2026-12-18, session 9: single-root monorepo finalised)
- Developer decisions: migrate the backend preserving data; `D:/BRAIN NEXUS` = active integration checkout; keep old worktrees.
- `D:/BRAIN NEXUS` → `integration/monorepo-sandbox` (worktree `monorepo-sandbox` detached at `d86d3fd` to free the branch). `main` merged INTO integration (`b019b6a`); `main` itself unchanged at `8e1251e`. Nothing pushed.
- DB separation: persistent `bn_sandbox_dev` (`bn_sandbox_owner`/`bn_sandbox_app`, marker `bn:persistent`) vs disposable `bn_proto_test` (tests, throwaway container only). Destructive setup fails closed (flag + no persistent DB on the cluster); reset needs typed confirmation + backup. Default PUBLIC CONNECT revoked on shared DBs.
- Data: backup `.local/backups/20261218T113059Z` (restores verified) → legacy data copied to `bn_sandbox_dev` (15 tables identical; ACL/RLS/policies identical). In-memory API state exported via the BFF and persisted to `.local/data/sandbox_state.json`. Audit key rotated (`dev-ephemeral` → `sandbox-dev-20261218`, rotation record 41 pins rows 1..40). Legacy `bn_proto_test` untouched.
- Runtime: backend :8000 and frontend :3100 from `D:/BRAIN NEXUS/apps/*`; infra containers never recreated. Secrets in `.local/sandbox.env` (git-ignored, ACL-restricted).
- Validation (AI-run, not gate evidence): pytest 209; contracts ok×3; tsc/eslint/build 0; offline Playwright 40/40; connected 11/11 with 0 skips; credential isolation 12/12; guard-check 3/3 refused; verify_dev_stack 11/11; preservation compare 0 differences after cutover and after a full restart cycle. Evidence: `docs/sandbox/evidence/2026-12-18_single_root_migration.json`.
- Defect fixed during validation: state file could not serialise receipt datetimes (one synthetic test approval re-issued).

## Checkpoint #13 (2026-12-18 17:35 IST, session 9: independent re-verification)
- A second AI session re-ran everything on `D:/BRAIN NEXUS` (`integration/monorepo-sandbox`) without changing code: `./dev.sh status` all OK; `sandbox guard-check` refuses all 3 destructive paths; contracts ok ×3; backend pytest 209 passed (throwaway Postgres, container removed); offline Playwright 40/40; connected integration 11/11, **0 skipped** (the token test runs now); `tools/sandbox/check_credential_isolation.py` 12/12; working tree clean after the tests.
- Runtime confirmed: backend :8000 = `D:/BRAIN NEXUS/apps/backend/.venv`; frontend :3100 serves `D:/BRAIN NEXUS/apps/frontend/.next` (served buildId matches; old worktree builds differ). No tracked code/script references the old worktrees (only history records).
- Data: every record in the pre-migration API snapshot (10 approvals, 7 content requests, 7 workflows, 19 channels, 1 brand) is present in `bn_sandbox_dev` with identical content and decisions; audit chain valid.
- New restore point: `./dev.sh sandbox backup` → `.local/backups/20261218T120212Z` (git-ignored).
- VS Code opened with `brain-nexus.code-workspace` (single root `D:/BRAIN NEXUS`).
- Kept for rollback (do not delete without authorization): `D:/BN-worktrees/proto-*`, `D:/BN-worktrees/monorepo-sandbox` (detached at `d86d3fd`), legacy DB `bn_proto_test`.

## Checkpoint #14 (2026-12-18, session 10: GitHub sync and laptop handoff preparation)
- Inventory: `D:/BRAIN NEXUS` on `integration/monorepo-sandbox`, HEAD was `1643024` (clean). `main` `8e1251e` is 8 commits ahead of `origin/main` (`1f1e485`). The `proto/backend-foundation`, `proto/frontend-foundation` and `proto/watchdog` branches are ancestors of the integration branch (no unique history; `proto/watchdog` has no watchdog code). Worktrees under `D:/BN-worktrees/*` are kept.
- **Push BLOCKED:** `gh` is not logged in. An unauthenticated GitHub API read returned `insight-edge-dev/brainnexus` as **`visibility: public`** (organization-owned). Per the developer's instruction, nothing was pushed. What is already public: 3 commits of H0 docs (no reference archives, no dumps, no `.env`) and the commit author e-mail.
- Secret audit (all 6 refs, 549 objects): the 9 real values in `.local/sandbox.env` and `infra/compose/.env` were searched in every blob. App DB password, audit HMAC key, bearer token, Postgres password and Garage secrets: **0 occurrences**. Only non-secret identifiers matched (DB user and DB name, audit key ID label). Pattern scan (GitHub/OpenAI/AWS/Google/Slack keys, private keys, DSNs with passwords): only the placeholders in `infra/compose/.env.example`. No e-mail addresses or phone numbers in file contents.
- `.gitignore` hardened: `*.dump`, `*.pgdump`, `*.backup`, `*.sql.gz|bz2`, `backups/`, `*.log`, `logs/` (curated `docs/**/evidence/**/*.log` stay tracked). Frontend `.env.example` comment fixed (no more reference to the removed `sandbox --yes`).
- New `docs/setup/LAPTOP_SETUP.md`: portable setup, reference checksums (outer `8dadfadb…c4db`, inner `19ae96c8…7497`, both re-verified against `docs/h0/RELEASE_VERIFICATION.md`; `verify-directory` PASS 490), separate-transfer list, fresh credentials on the laptop, and caveats on restoring a DB under a different audit key.
- No code changes; the tests were not re-run (the last full results are in checkpoint #13). Central Brain V1 and T22 watchdog: NOT STARTED.

## Checkpoint #15 (2026-12-18, session 11: laptop baseline — Milestone 0)
- Machine: Windows 11 laptop, repo at `C:/Users/<user>/Desktop/InsideEdge/brainnexus`, branch `integration/monorepo-sandbox` at `3ac60ed` (clean). Note: `main` (`421558b`) now has the same tree as the integration branch because a human merged PR #1 on GitHub; the AI did not merge. GitHub API (unauthenticated, 2026-12-18) still reports the repo **public** (B-02 open) → nothing pushed.
- Tools: Git 2.45.1, Python 3.12.3 (+3.14 present, unused), uv 0.13.17 (installed `pip --user`, pinned), Node 24.11.0 / npm 11.6.2 (desktop used Node 26; all frontend suites pass on 24), Docker 29.4.1 / Compose v5.1.3 (WSL2 backend). 16 GB RAM, ~48 GB free on C:. `gh` not installed.
- Port conflict: a native Windows service `postgresql-x64-18` holds :5432 (not ours; left untouched). The local `infra/compose/.env` sets `POSTGRES_PORT=15432`; every script reads that value.
- Fresh secrets: `infra/compose/.env` generated (values never printed); `.local/sandbox.env` created by `./dev.sh sandbox init`. No desktop DB backup was transferred → fresh `bn_sandbox_dev` (revision 0002, synthetic seed). Garage layout/bucket bootstrapped (needs `MSYS_NO_PATHCONV=1` in Git Bash).
- Reference: both archives found in the user's Downloads (names without ` (4)`); sha256 and sizes match `LAPTOP_SETUP.md`; extracted to git-ignored `reference/`; `verify_release.py verify-directory` → PASS 490.
- Baseline (AI-run, not gate evidence): contracts ok×3 · guard-check 3/3 refused · backend **209 passed** · offline Playwright **40/40** · connected integration **11/11** · `verify_dev_stack.py` **11/11** · credential isolation **9/10**: the one FAIL is "bn_sandbox_app denied on bn_proto_test", because that legacy desktop DB does not exist on a fresh cluster (connection fails with "database does not exist" instead of "permission denied"); not a leak, check left unchanged.

## Checkpoint #16 (2026-12-18, session 11: Central Brain V1 + T22 watchdog foundation, sandbox pre-T00)
- Commits (local, not pushed — B-02): `1eaa397` Central Brain core · `f8238a1` sandbox API + opt-in Content Studio engine · `08ccb10` T22 watchdog foundation + cancel-during-planning fix · `c2d11f6` brand-memory repeat check. Notes: `docs/progress/CENTRAL_BRAIN_V1.md`.
- Agents: 65 registered · 4 implemented/tested/executable (A14 C018, A15 C096, A28 C036, A43 C034; W12). Routing is deterministic rules, not LLM reasoning.
- `bn_sandbox_dev`: backup `.local/backups/20261218T174617Z`, then `./dev.sh sandbox init` (non-destructive) → revision `0003_central_brain` + synthetic knowledge pack. Audit chain valid.
- Watchdog: `./dev.sh up` now registers and starts it before backend/frontend (:8090). Freeze consumers are not wired yet; live outage drill needs a named human for reset.
- Tests (AI-run): backend 209 → **321 passed** · contracts ok×3 · offline Playwright 40/40 · connected 11 → **12/12** · health 6/6. An intermittent cancellation failure (1 in 4) was a real race, fixed with a deterministic regression test.

## Checkpoint #17 (2026-12-18, session 11: H0 readiness consolidation)
- H0 = Mission 72 M00 (T00 + T49 start; leaves QA501-Q04-01, Q10-01, Q10-04). Intake draft built from repo facts (`tools/h0/build_h0_intake.py`) and checked with the Bible's `preflight.py`: h0 14 / discovery 166 missing paths, all human inputs. What-if: 14 task-specific sandbox commands pass the command-structure checks.
- Evidence (AI-run, synthetic, not gate evidence): `docs/h0/evidence/sandbox_tasks/` (14/14 exit 0), `verification_20261218/` (backend 321, contracts ok×3, credential isolation PASS 9/9 + 1 N/A, guard 3/3, DB rev 0003 with audit valid, health 6/6), `release_integrity/laptop_reverify.log` (PASS 490).
- Fix: the credential-isolation check reports an absent legacy `bn_proto_test` as N/A (verified via pg_database), never as PASS.
- Docs: `docs/h0/H0_READINESS_MATRIX.md`, `docs/h0/H0_CLIENT_READINESS_REPORT.md`, T00 package Part E.

## Checkpoint #18 (2026-12-19, session 11: owner decisions applied)
- A stalled background wrapper (`./dev.sh backend | tail -1`) was resolved by ending only its `tail.exe`. The backend (listener PID in `.run/backend.pid`), frontend and watchdog stayed healthy with no restart; the watchdog recorded 0 incidents.
- Repo stays public (owner): B-02 recorded as a decided deviation. `build_h0_intake.py` now takes a private assignments overlay and refuses to write a filled intake outside `.local/`.
- Two-developer team: the Bible preflight shows the minimum staffing that passes is 2 developers + 1 non-developer QA + owner/founder as approver. Tested end to end with role handles: HOLD `['mode']` only (test files deleted).

## Next actions (in order)
0. HUMAN: fill `.local/h0/assignments.json` (2 developers + 1 independent QA + owner as approver). The repo stays public, so push only on explicit request (no force, no merge).
1. HUMAN (optional, recommended): move the Docker disk to D:\DockerData with Docker Desktop > Settings > Resources > Advanced > Disk image location > Apply & restart (B-19). Then the AI reruns the verifier.
2. HUMAN: complete `docs/approvals/T00_APPROVAL_PACKAGE.md`.
3. AI sandbox (allowed now): H0 technical work is complete (see `docs/h0/H0_READINESS_MATRIX.md` §7); remaining H0 items are human inputs. Optional sandbox next: wire the watchdog freeze check into approvals/publish (needs publishing owner); T03 alignment. Start with `./dev.sh up`; never `./dev.sh sandbox reset` without an explicit request. AI (only after T00): T01 → T02 → T04 using `docs/tasks/` and `docs/prompts/`. Without T00, the only optional work left is deeper reads of the 35 READ_PARTIAL files.

## Human decisions required
See `docs/approvals/T00_APPROVAL_PACKAGE.md`.

## Checkpoint #19 (2026-12-19, session 12: product development resumed, W09 YouTube Shorts)
- State recorded: H0 technical readiness COMPLETE · formal acceptance PENDING · two developers + AI · authorized sandbox engineering.
- W09 "Shorts / native short-video production" executable for the 3 authorized YouTube channels: `skills_video.py` (A15 C021, A18 C022, A19 C051, A21 C031, A20 C056, A28 C027, A22 C039). Specs and manifests only; nothing rendered, voiced or uploaded.
- Engine changes: shared `skill_base.py`; planner fits per-step timeouts to the unchanged 300 s total (`PLAN_BUDGET` hold below 5 s); routing and `authorize_step` require the implementation to be declared for the workflow (bug found by tests); `finalize` generalized (candidate = A28, verdict = last executed step; W09 adds a `media` summary). Studio record gains `spec_workflow_id` and `media` (contracts regenerated).
- Verified (AI-run): backend 344 passed · contracts ok×3 · frontend 40/40 · connected 13/13 · health 6/6 · watchdog 0 incidents · audit chain valid. Only the backend and frontend were restarted.
- Next: W05 opportunity scoring / ideation and calendar; W14 scheduling preparation (publish blocked).

## Checkpoint #20 (2026-12-19, session 12: W05 + content calendar + W14 scheduling preparation)
- Integrated pipeline: W05 plan → human portfolio approval → W12/W09 draft per entry → human approval → W14 prepare. A prepared schedule is never sent (`publish_state` pinned to `NOT_PUBLISHED` by a DB CHECK; publish step BLOCKED_BY_POLICY; retry plan not armed).
- Executable: 17 roles / 19 capabilities of 65 / 185 (A29 prepare-only). Migration `0004_calendar_scheduling` (4 tables, forced RLS, append-only events). API `/sandbox/v1/calendar/*`; console page `/calendar`.
- Verified (AI-run): backend 382 passed · contracts ok×3 · frontend 40/40 · connected 15/15 · audit chain valid (282 rows) · publish_records 0. `bn_sandbox_dev` backed up, then migrated to 0004. Only the backend and frontend were restarted.
- Left for a human: the W05 portfolio proposed on `bn_sandbox_dev` by the e2e run is PENDING in Approvals (the AI does not decide approvals on the persistent sandbox).
- Next: W10 static creative / carousel (spec only), then compliance (W26) and W20 / T03 handoff alignment.

## Checkpoint #21 (2026-12-19, session 12 end of day; resume here)
- **Done today (sandbox, pre-T00):** W09 YouTube Shorts (`f0bd4dd`); W05 portfolio + content calendar + W14 scheduling preparation (`a0b6734`); Content Calendar console page (`4925b29`); end-of-day docs (this commit). W12 stays operational.
- **Counts:** 65 roles / 185 capabilities registered; **17 roles / 19 capabilities executable** (A29 prepare-only; publish step BLOCKED_BY_POLICY).
- **Tests (AI-run, not gate evidence):** backend 382 passed · contracts ok×3 · frontend 40/40 · connected 15/15.
- **Database:** `bn_sandbox_dev` at `0004_calendar_scheduling`; audit chain valid (282 rows); publish_records 0; schedule_intents 0. Backups: `.local/backups/20261218T193603Z` (pre-migration) and `.local/backups/20261218T195745Z` (end of day). Git-ignored.
- **Safety:** production HOLD · live publishing OFF · paid usage OFF · spend cap ₹0 · credential isolation 9/9 PASS · watchdog 0 open incidents · no credentials in outgoing commits.
- **Pending sandbox approvals (human):** 25, incl. "Content portfolio 2026-12-18 (18 items)". The AI does not decide them.
- **GitHub:** integration branch pushed to the PUBLIC repo at `7e8fc9c` on the owner's explicit instruction after a confidentiality warning (spec-derived registry snapshot + H0 docs now public; owner-accepted deviation, B-02). `main` NOT merged (`origin/main` = `421558b`). Details and unblock options: `CURRENT_STATUS.md` (Git line). Local handover bundle: `.local/handover/` (private channel only).
- **Formal:** H0 acceptance PENDING; T00 unsigned.
- **Resume tomorrow:**
  ```bash
  cd "C:/Users/ABHISHEK KUMAR/Desktop/InsideEdge/brainnexus"
  git switch integration/monorepo-sandbox && git status --short   # expect clean
  ./dev.sh up        # starts only what is down; never resets data
  ./dev.sh health && ./dev.sh status   # expect 6/6 OK, revision 0004, audit valid, publish_records 0
  ```
- **Next task:** W10 static images and carousel specifications (see `TASK_QUEUE.md`), then W26 → W20/T03 → remaining agents/workflows → advanced Central Brain.

## Checkpoint #22 (2026-12-19, day 2 on the desktop `D:/BRAIN NEXUS`, branch `development/dec19-workflows`; resume here)
- **Environment:** Docker Desktop cannot start: AMD SVM virtualization is disabled in firmware (`HCS_E_HYPERV_NOT_INSTALLED`, B-08 regressed). A human must enable SVM in the BIOS and reboot. Python venv, Node deps and the frozen reference files are present. App startup, health, watchdog and DB status were **not** checked this session.
- **Done (sandbox, pre-T00, local commits only, not pushed):**
  - W10 static images and carousels (specifications only, nothing rendered), `19658c6`.
  - W26 compliance, policy and rights changes, `7e4d02c`. Six handlers (A42 C046, A43 C034 W26 variant, A41 O41, A46 O46, A29 C040 W26 queue update prepare-only, A48 C035), `core/policy.py` (append-only, hashed, per-brand policy versions; policy only gets stricter; revert = a new version), migration `0005_policy_changes`, approval decision `REVOKED`, calendar `APPROVED → REJECTED`, memory retraction, the `brand_policy` context item, planner `PLATFORM_DISABLED_BY_POLICY`, and brand-policy BLOCK findings in the W09/W10/W12 reviews.
  - API `/sandbox/v1/policy` (state, impacts, POST changes) and the console page Policy & Rights.
  - The requester cannot confirm their own policy version (`SELF_APPROVAL`).
  - W20 memory retrieval and context handoff + T03 alignment, `bf3dc3b`: W20 variants of A48 C035 (Context Passport, then memory feedback), A46 O46 (deny-by-default envelope), A03 O03 (durable task record, then receipt with a SHA-256 seal, not a signature); migration `0006_context_handoffs` (task ID = primary key, five-part scope, only the human decision may change); finalize re-checks policy, subject, decisions and sources (`STALE_CONTEXT`); `validate_plan` refuses a non-registry-owner step (unknown receiver); API `/sandbox/v1/context/handoffs`; console page Context Handoffs. No new capability pairs.
  - W08 long-form YouTube video, specifications only, `f4562af`: A15 C058 chaptered script (holds when approved knowledge is too thin for 3 chapters; nothing invented), A19 C052 versioned manifest with chapter markers, W08 variants of A18 C022 (16:9), A21 C031, A20 C056, A28 C027 (chapter list), A22 C039; planner `long_video` → W08; context takes up to 10 knowledge items for long form; Studio/calendar format `long_video`; shared `caption_qa` fix (minimum cue time for split beats).
  - W04 permitted manual data fallback, backend + API (next commit): A42 C046 W04 variant (method registry, separate purposes; scrape/API claims blocked, independent source held), new A09 C047 (labelled manual evidence, stale → refresh ticket, conflicts), new A38 C048 (coverage; missing stays null, never zero), A48 C035 W04 variant (snapshot, AI-index exclusion, human approval); `/sandbox/v1/evidence`; no migration. Console page NOT started.
- **PAUSED** on the owner's instruction (2026-12-19). Do not continue development until instructed.
- **Counts:** executable 22 roles / 31 capabilities of 65 / 185.
- **Verified (AI-run, not gate evidence):** 157 DB-free backend unit tests (11 `test_cb_*` modules via a scratch harness) · contracts ok×3 · frontend tsc + eslint + build + offline Playwright 40/40.
- **NOT run (Docker down):** `./dev.sh test backend` (incl. the new `test_policy_changes.py`, `test_context_handoffs.py`, `test_cb_longform_api.py`, `test_evidence_api.py`, the W10 calendar test, `test_rls`), `./dev.sh test integration` (incl. the new W26 and W20 HELD-path tests and the W08 Studio test), migrations 0005/0006, `./dev.sh up`/health.
- **Database:** the persistent DB on this desktop was not touched or migrated.
- **Resume:** after SVM is enabled: start Docker → `./dev.sh sandbox backup` → `./dev.sh sandbox migrate` (to 0006) → `./dev.sh up` → `./dev.sh health && ./dev.sh status` → `./dev.sh test backend` → `./dev.sh test integration`, then fix whatever fails.
- **Next task:** none until the owner instructs. Candidates then: the W04 console page, then the remaining workflows in dependency order.

## Checkpoint #23 (2026-12-19, day 2 desktop: verification only, no new features; resume here)
- **Environment restored:** `VirtualizationFirmwareEnabled=True` (B-08 resolved again), WSL default version 2, `docker-desktop` running, Docker Engine 29.10.2. Infra healthy: PostgreSQL 16 + pgvector 0.8.7, Temporal (UI :8233), Garage.
- **Persistent DB `bn_sandbox_dev`:** it was at **0002_sandbox_approvals**, not 0003 as recorded earlier. Backed up first to `.local/backups/20261219T082338Z` (dump + state + SHA256SUMS; `sha256sum -c` OK). Then `./dev.sh sandbox migrate` applied 0003…0006 and it is now at **0006_context_handoffs (head)**. Row counts from before the migration were unchanged and the audit chain stayed valid. The `LATEST` backup pointer still names 20261218T113059Z (minor).
- **Seed:** `memory_items` was 0, because the synthetic brand-knowledge pack had never been seeded on this desktop. `./dev.sh sandbox init` ran the idempotent seed (`ON CONFLICT DO NOTHING`; created nothing else; secrets file kept) and `memory_items` is now 8. After the verification runs: audit 100 rows valid=True, approvals 16, publish_records 0.
- **Services (`./dev.sh up`/`status`):** backend, system health, frontend, BFF, Temporal UI and watchdog all OK. Production HOLD; live_publishing false; paid_usage false; spend cap 0. Watchdog is monitoring-only with 0 incidents; its notification receipt is HELD (B-13).
- **Tests (AI-run, not gate evidence):** `./dev.sh test backend` **462 passed / 0 failed** (102.6 s). That includes W10 calendar 12, cb_api 9, W08 long-form 3, W20 handoffs 4, W04 evidence 4, W26 policy 4 and test_rls 14. `./dev.sh test integration` **19/19 passed**, after the two fixes below. Live W04 probe: no token or a bad token → 401; definitions served for whatsapp; other platforms refused.
- **Findings fixed:**
  - (1) The served frontend `.next` was a stale build from 2026-12-18. It had no /calendar, /policy or /handoffs pages, and caused 9 integration failures. Fixed by `./dev.sh build`. This is operational, not a code defect: rebuild after frontend changes, because test builds go to `.next-test`.
  - (2) Missing knowledge seed (above). It caused 4 Studio Central Brain tests to fail with `MISSING_CONTEXT`.
  - (3) A test bug in `apps/frontend/e2e-integration/connected.spec.ts` (W26/W20 tests). They read the KPI with `innerText` but asserted with `toHaveText`, which compares `textContent`. Both now read `textContent`. The app behaviour was correct.
- **Remaining:**
  - W04 console page not built (held by instruction).
  - Formal H0 acceptance PENDING; T00 unsigned.
  - B-13 notification receipt HELD.
  - Pending sandbox approvals await human decisions.
  - Docker disk still on C: (B-19).
- **Next task:** none until the owner instructs.

## Checkpoint #24 (2026-12-19, day 2 desktop: parallel development batch 1; resume here)
- **Method:** five background lanes, each in its own git worktree under `.claude/worktrees/` (git-excluded locally), branched from `f95fa89`. They ran only DB-free tests. The main session merged them in dependency order (W04 page → W21 → W23 → W22 → W07), resolved the additive conflicts in the shared orchestration files, regenerated contracts after each merge and ran the full suites. There were no migrations and no new dependencies.
- **Added (sandbox, pre-T00, local commits only; all end PENDING an independent human approval, self-approval refused, `synthetic: true`):**
  - **W21** prompt optimization and controlled promotion: A50–A54 O50–O54, A40 O40, `/sandbox/v1/prompts`. Never promoted automatically. Any held-out regression or safety failure rejects. A human rollback is available.
  - **W22** Agent Factory and capacity scaling: A61–A65 O61–O65 + a W22 variant of A45 C045, `/sandbox/v1/factory`. It produces proposals only; the registry and execution policy hashes are checked unchanged.
  - **W23** security isolation and credentials lifecycle: A44 C042, A45 C045, A47 O47 + a W23 variant of A46 O46, `/sandbox/v1/security`. Credentials are vault references only, and raw secrets are refused and redacted (`core/redaction.py`). Ten deny-path probes, including a forced-RLS probe. Containment is planned, never applied.
  - **W07** Creative Think Tank: A55 O55 + W07 variants of A44 C042, A03 O03, A04 O04, A18 C022, A48 C035, `/sandbox/v1/think-tank`. At most 2 rounds and 6 participants. Evidence decides, never a majority vote; dissent is preserved; thin knowledge → HELD.
  - **W04** console page Manual Evidence (`/evidence`).
- **Counts:** executable **37 roles / 46 capabilities** of 65 / 185 (was 22 / 31). Workflows with executable variants: W04 W05 W07 W08 W09 W10 W12 W14 W20 W21 W22 W23 W26 (13 of 34).
- **Verified (AI-run, not gate evidence):** `./dev.sh test backend` 548 passed / 0 failed; `./dev.sh test integration` 21/21; `./dev.sh test frontend` 47/47; contracts ok×3. Services: 6/6 OK; HOLD; live false; paid false; cap 0. Persistent DB: still 0006; audit 382 rows valid=True; publish_records 0.
- **Defects found at integration and fixed:**
  - W04 `observed_at` echoed in the typed form → now RFC 3339 ms-Z.
  - W04 `counts` keys were upper-case → now snake_case. The console was updated to read them.
  - W07 POST summary lacked `votes_decide`.
  - An indentation slip in my own W22 merge resolution, caught by compileall before the commit.
- **Known gaps:**
  - There are no console pages for W07/W21/W22/W23. Their responses must be checked against the console wire validator before pages are built; for example, W07 `votes` is keyed by option IDs like `opt-1`.
  - `test_cb_execution.py` is DB-backed; the agents' "DB-free" list was wrong.
  - W07 step timeout ends FAILED, where the spec says escalate/hold.
  - A56 O56 (W07) and A60 O60 (W23) are mapped to those workflows but own no step; not implemented.
  - Real telemetry, evaluation runs, vault/provider actions, canary and activation: provider or human pending.
- **Remaining workflows, classified:**
  - Independent (next): W01, W06, W11, W19, W24.
  - Dependency-bound: W16 → W17 → W18 (metrics, on W04 manual data); W15.
  - External provider: W02, W03, W13.
  - Human/production gate: W25, W34.
  - Commercial V4: W27–W33. W29 metering and W30 credit ledger are possible as zero-spend sandbox ledgers; pricing and entitlements need owner decisions.
- **Next task:** none until the owner instructs.

## Checkpoint #25 (2026-12-19, day 2 desktop: parallel development batch 2; resume here)
- **Method:** six background lanes in isolated worktrees (`.claude/worktrees/`). Lanes A/D/E/F branched from `43d7a3f`. The main session first built the shared A16 fact-check module (`8de3ce4`); lanes B/C branched from it. The lanes ran DB-free tests only. The main session merged them in finish order (A → D → F → E → B → C), resolved the additive conflicts in the shared orchestration files, regenerated contracts and ran the full suites. There were no migrations and no new dependencies. A power outage / API disconnect hit after `7c60877`; resumed from it without redoing work: services restarted on the new code, frontend rebuilt, remaining tests run.
- **Added (sandbox, pre-T00, local commits only; every run ends PENDING an independent human or HELD, self-approval refused, `synthetic: true`, nothing published):**
  - **Shared:** A16 C038 content factual QA for W06 + W11. The planner routes one capability per step, so A16 C019 is deliberately not implemented.
  - **W01** universe and brand onboarding: A01 O01, A02 O02 + W01 variants of A46 O46, A41 O41, A45 C045, A48 C035. API `/sandbox/v1/onboarding`. Readiness checklist, isolation failure blocks. Knowledge/policy are proposals only (no memory write, no policy version). A new brand is an L4 proposal.
  - **W06** standard pipeline: no new pair. W06 variants reuse the W12/W10 handlers plus new W06 A03 O03 / A41 O41 handlers. API `/sandbox/v1/pipeline`. At most one bounded redraft after a fact-check return. Scheduling only after the human GO, via W14 (prepare only). Steps 9–10 are NOT_REACHED (no publication, no fabricated metrics). WhatsApp only; YouTube HELD.
  - **W11** native article (specification only, website OFF): A17 C014, A15 C065, A25 C066, A24 C067 + W11 variants of A28 C036, A41 O41. API `/sandbox/v1/articles`. Synthetic research is never support. Live-site checks NOT_RUN. Indexing/ranking NOT_ASSUMED.
  - **W19** decision cockpit: A37 C050 + W19 variants of A46 O46, A38 C048, A04 O04, A45 C045. API `/sandbox/v1/cockpit`, console page `/cockpit`. Real RLS-scoped rows only; MISSING is never 0. Cards link to human decisions and never act. The client view is pending approval.
  - **W24** failure recovery: A29 C041 (reconcile only) + W24 variants of A45 C045, A03 O03, A47 O47, A44 C042. API `/sandbox/v1/recovery`. Bounded backoff with jitter, then dead-letter. An irreversible action is never retried. A resume needs the human GO and uses a new derived key. The watchdog is read read-only and fails closed.
  - **Console pages (lane F):** `/think-tank`, `/prompts`, `/factory`, `/security` + shared `src/components/ui/workflow.tsx` (KindBadge PROPOSAL/SYNTHETIC/PENDING_APPROVAL/HELD/EXECUTABLE, ExecutionSteps, ApprovalLink). Nav entry `/cockpit`.
- **Batch 1 defects resolved:**
  - W07 timeout now ends HELD with a recorded human escalation (workflow-aware `status_for_failure`).
  - W07 `votes` is now a list of `{option_id, votes}`; legacy rows are served in list form.
  - W22 `scale_up_at`/`scale_down_at` renamed `*_utilization`.
  - W23 timestamps now ms-Z.
  - W21: no defect found.
  - A56/A60 own no step in any of the 34 workflows (`workflow_references: []`; advisers to A50/A51 only), so they are not implemented.
  - `.local/backups/LATEST` was stale: fixed, and `dev.sh` backups now update it.
- **Integration defects found and fixed:**
  - Generic endpoints (executions, approvals, audit …) were readable by a `client_viewer` token. A client principal is now refused everywhere except its context and the W19 cockpit view.
  - The event kinds `escalation` (W07 timeout) and `recovery_resume` (W24) violated the `brain_execution_events` CHECK constraint, so a real W07 timeout would have crashed finalize. They are now `approval`/`handoff` with the event named in the payload, and a new DB-backed test covers the path.
  - `test_article_api` left publish-gate DENY rows behind, which broke four zero-`publish_records` assertions. It now cleans up its own rows.
  - The `test_recovery_api` self-approval probe used the wrong actor.
  - The registry counts in the tests were inconsistent after the merges.
  - No offline or connected test covered `/cockpit`; both were added.
- **Counts:** executable **44 / 65 roles**, **55 / 185 capabilities** (was 37 / 46). Workflows with executable steps: **18 / 34** (W01 W04 W05 W06 W07 W08 W09 W10 W11 W12 W14 W19 W20 W21 W22 W23 W24 W26).
- **Verified (AI-run, not gate evidence):**
  - `./dev.sh test backend` 668 passed / 0 failed.
  - Contracts ok×3.
  - `./dev.sh test frontend` 80/80 (tsc, eslint, build).
  - `./dev.sh test integration` 27/27.
  - Live read-only wire check of the 9 new GET endpoints: 0 errors.
  - Services 6/6 OK; HOLD; live false; paid false; cap 0.
  - Persistent DB `0006_context_handoffs` (head; no migration needed). Backed up first to `.local/backups/20261219T101756Z` (checksums OK). Audit 576 rows valid=True. `publish_records` 0.
- **Known limitations:**
  - W24 claim ownership has a narrow race window; it needs a unique claim row (migration).
  - `BN_WATCHDOG_STATE` is not set for the API, so the W24 watchdog state reads `available: false` (fails closed).
  - W06 has no YouTube drafting variant.
  - The W19 run stores up to 500 rows per source in the execution context.
  - W26 re-checks W11 approvals against the whole package text.
  - No submit forms exist yet for W21/W22/W23 on the console. W01/W06/W11/W24 have API endpoints but no console pages.
  - DB-backed W01/W06/W11/W24 paths are exercised by backend tests on the throwaway DB, not by connected UI tests.
- **Next task:** none until the owner instructs (Batch 3 not started).

## Checkpoint #26 (2026-12-19, day 2 desktop: parallel development batch 3; resume here)
- **Method:**
  - The main session first committed step-level capability pins (`STEP_CAPABILITY`, `67eadca`).
  - Five background lanes then branched from it in isolated worktrees. They shared one rules file and ran DB-free tests only.
  - The main session merged them in finish order (B → E → C → D → A) and resolved the additive conflicts in the shared orchestration files. `sandbox/models.py` was rebuilt as HEAD + the lane tail after a garbled merge.
  - It chained the migrations 0007 → 0008 → 0009 and backed up the persistent DB before migrating.
  - It regenerated the contracts, rebuilt the frontend, restarted only the backend and frontend, and ran every suite. No new dependencies.
- **Added (sandbox, pre-T00, local commits only):** every run ends PENDING an independent named human or HELD, self-approval is refused, `synthetic: true`, and nothing is published, applied, billed or paid.
  - **W16** native metrics collection: W16 variants of A42 C046, A45 C045, A38 C048, A09 C047, A48 C035, A37 C050. Steps 1 and 3 are pinned.
    - Only recorded exports, manual evidence or explicitly synthetic observations are accepted, each with an evidence reference.
    - MISSING stays null with a reason, never 0 or interpolated. Conflicts are annotated, not averaged.
    - Telegram is reporting-only. With no usable observation the run is HELD (`INSUFFICIENT_EVIDENCE`).
  - **W17** first-party attribution: A36 C125, A36 C126, A38 C127 + variants.
    - The website scope is PENDING, so first-party events may only be manual evidence or synthetic.
    - Consent is required and there is no identity inference.
    - Every claim carries a confidence and evidence ids. Comparisons are like-for-like periods only, and there are no financial metrics.
  - **W18** controlled optimization proposals: A39 C049, A35 C044 + variants of A38 C048, A37 C050, A04 O04, A40 O40, A48 C035.
    - Inputs are only W16/W17 runs that an independent human approved (GO on the same hash, not synthetic-only).
    - Hypotheses are UNTESTED, there is one change per experiment, and variants are specifications only.
    - After GO the proposal is recorded, never applied.
  - The analytics API is `/sandbox/v1/analytics`. No migration.
  - **W29** usage metering and cost DNA: A38 V4C10/V4C11/V4C13 (pinned), A36 V4C12, A44 V4C14. API `/sandbox/v1/usage`. Migration **0008** adds 5 append-only tables (`forbid_mutation` triggers, forced RLS, SELECT+INSERT only).
    - Request and meter lines are deduplicated. A rate change never rewrites history.
    - An unknown quantity, rate or FX stays UNKNOWN. Allocation shares sum exactly to the source total.
    - Invoice discrepancies are routed to a billing owner (OPEN escalation, never auto-resolved).
    - Non-synthetic usage with a non-zero quantity is refused (`REAL_SPEND_DENIED`, plus a DB CHECK).
  - **W30** credit ledger (synthetic test credits only): A01 V4C15, A45 V4C16/V4C17, A44 V4C18 (all pinned). API `/sandbox/v1/credits`. Migration **0009**: wallets, reservations, append-only ledger entries and append-only price book, all forced RLS.
    - The wallet balance identity is enforced by a CHECK. Overspend is prevented by a row lock plus a conditional UPDATE.
    - Reserve and settle are idempotent, and a settle never exceeds its reservation. A declined charge is not counted.
    - The price book holds SYNTHETIC rates or PENDING_OWNER rates (null); `commercial` is always false and changes are prospective only.
    - A client sees no supplier cost.
    - Shared key with W29: `spend_reservations.reservation_id` (FK) and `usage_record_id` (text, no FK).
  - **Registry:** a capability record's `owner_id` now counts as ownership. The V4C01–V4C30 owners appear only there, not in any agent's `owned_capabilities`.
  - **Reliability:**
    - Migration **0007** `recovery_claims`: a UNIQUE claim per (tenant, failed execution, generation), inserted in the run-creation transaction. A concurrent or duplicate W24 event gets 409 `RECOVERY_ALREADY_CLAIMED` and is audited.
    - A CANCELLED subject is never retried or resumed (defect fixed in A47 classification and in the resume endpoint).
    - `GET /sandbox/v1/watchdog/state`: read-only SQLite (`mode=ro`, `query_only`), path from env only, bounded size, allowlisted fields, MISSING/STALE/INVALID reported honestly, client principals refused. The watchdog is untouched and stays independent.
    - Tests added for bounded retries, cancellation and escalation.
  - **Console (lane D):**
    - Pages `/onboarding`, `/pipeline`, `/articles`, `/recovery`.
    - Submission forms for W21 (`/prompts`), W22 (`/factory`) and W23 (`/security`), all through the BFF, with client validation mirroring the backend and fresh Idempotency-Keys.
    - No approve, publish or activate control anywhere; the requester notice states that SELF_APPROVAL is refused.
- **Not done / blocked:**
  - **W06 YouTube variant:** not implemented. The W08 script output has no `body`, A18 C023 has no YouTube creative profile (owner decision), and A28 C027 would also win for WhatsApp (pins are per step, not per platform).
  - **W15 BLOCKED:** no published placement (live publishing OFF; A29 has no W15 prepare-only step), no destination/CTA implementations (A33–A36 caps), website scope PENDING, no regulated-CTA policy or allowlist.
  - **Analytics and usage console pages:** not built this batch.
- **Counts:** executable **47 / 65 roles** (+A35, A36, A39), **69 / 185 capabilities** (+14). Workflows with executable steps: **23 / 34** (adds W16 W17 W18 W29 W30).
- **Verified (AI-run, not gate evidence):**
  - `./dev.sh test backend` **763 passed / 0 failed / 0 skipped**, including the 32 new DB-backed tests (concurrent claims, ledger concurrency, append-only grants, forced RLS).
  - Contracts ok×3.
  - `./dev.sh test frontend` **108/108**.
  - `./dev.sh test integration` **38/38**.
  - Live read-only wire check of 16 GET endpoints through the BFF: 0 errors.
  - Services 6/6 OK; HOLD; live false; paid false; real spend cap 0.
  - Persistent DB **`0009_credit_ledger`** (head). Backed up first to `.local/backups/20261219T111500Z` (checksums OK); existing table checksums unchanged by the migration.
  - Audit 698 rows valid=True. `publish_records` 0. Non-synthetic spend reservations 0. Non-synthetic approvals 0. All 10 new tables have RLS enabled and forced.
- **Finding (pre-existing, not changed):** one GO approval (2026-12-18, legacy sandbox content flow, `SANDBOX_SYNTHETIC`) has approver = author `sandbox-operator`. It is synthetic and cannot satisfy a gate. The legacy (non-Central-Brain) sandbox approval path should refuse self-approval like the Central Brain does.
- **Owner decisions open:**
  - W29: refuse vs store-and-hold for real non-zero usage; invoice tolerance (0 now) and who is the billing owner.
  - W30: synthetic ledger operations apply at finalize, before the pricing-review GO (only price versions wait for GO).
  - Whether a REJECTED recovery approval releases the claim.
  - Set `BN_WATCHDOG_STATE` for the dev API (the endpoint reads MISSING now).
  - YouTube creative profile for W06.
  - Website scope (unlocks recorded first-party exports for W17).
- **Next task:** none until the owner instructs (Batch 4 not started).

## Checkpoint #27 (2026-12-19, laptop: sync to main + parallel batch 4; resume here)
- **Sync:**
  - Laptop `main` fast-forwarded `421558b` → `77296020` (PR #3, checkpoint #26); the working tree was clean, nothing to preserve.
  - Branch `development/batch4-laptop` from `7729602`. Local commits only, not pushed, `main` untouched.
- **Environment:**
  - Docker Desktop started. Existing venv, node_modules and compose volumes reused (no dependency changes since `f6ac358`).
  - Persistent DB was at `0004`. Backed up to `.local/backups/20261219T125734Z` (checksums OK), then migrated to **`0009_credit_ledger`**. Row counts unchanged and audit valid. The `approvals` checksum changed only because 0005+ add columns.
  - Baseline on the laptop before lane code: backend **763/0**.
  - The watchdog opened 2 STALE_HEARTBEAT incidents for the 17 h outage. They were left open: the reset needs a named human.
- **Method:**
  - Five lanes in worktrees `../bn-worktrees/lane-*`; venv and node_modules are junctions. A shared rules file was used, and each lane had its own throwaway-DB port.
  - Merge order C → B → A → E → D. The planner and test-list conflicts were additive, so both sides were kept. Contracts were regenerated once.
  - **Worktree note:** before removing a lane worktree, delete its `.venv` and `node_modules` junctions first (`rmdir`), so the main checkout's folders are never followed.
- **Added (sandbox, pre-T00):**
  - **Lane A (security):**
    - `core/separation.py`: one deterministic separation-of-duties check, used by `decide_approval`, the publish gate and production authorization.
    - SELF_APPROVAL (409) is refused for every subject kind (legacy content, `task:`, `brain:`), for both approve and reject. The refusal is audited (`approval.decision_refused`, R16-02) and the row is unchanged.
    - A decided approval is final: 409 `ALREADY_DECIDED`. Before, a second decision re-decided and minted a second receipt.
    - `ApprovalItem.separation_of_duties` (read-time `VIOLATED_LEGACY`) and `viewer_is_author`.
    - The Approvals page disables decisions for the author and badges legacy self-approvals.
    - The historical desktop row is not touched. On the laptop DB there is no GO row at all.
    - Recovery claims and the watchdog router were reviewed: no defect.
  - **Lane B:** `/analytics` (W16/W17/W18), read-only.
    - MISSING is shown as Missing (never 0); conflicts are not averaged; confidence and evidence ids are shown.
    - Proposals show status and are never applied. A W18 submission form was added.
  - **Lane C:** `/usage` (W29) and `/credits` (W30), read-only.
    - Unknown is shown as Unknown; discrepancies stay OPEN to the billing owner.
    - Supplier cost appears only for the internal audience.
    - Synthetic credits (µcr, not money); there are no billing controls.
  - **Lane D:** W06 on YouTube.
    - Platform/format-scoped pins (`PLATFORM_STEP_CAPABILITY`, `PLATFORM_SCOPED_VARIANTS`); WhatsApp plans are byte-identical.
    - A W08/W09 script → W06 draft adapter (`w06_youtube.py`).
    - The run HOLDs at s5 with `CREATIVE_PROFILE_PENDING`: `APPROVED_YOUTUBE_CREATIVE_PROFILES` is empty, and none was invented. Long-form holds at s4 (fact-check of a template count sentence).
    - No new pairs (variants only).
  - **Lane E:** W02 historical backfill and W03 live signal monitoring (`/sandbox/v1/research`).
    - Typed `SourceConnectorPort` with manual and synthetic adapters; real stubs are disabled, `scrape`/`rank_check` are never admitted, retries are bounded, failed counts are null (never 0).
    - New pairs: A05 C005, A05 C001, A06 C002, A08 C008, A11 C015.
  - **Main session:**
    - Fixed a cancel that lands during `cb_finalize`, which used to fail the workflow and leave the run RUNNING. `cb_finalize` is now shielded. The regression test fails on the old code and passes with the fix.
    - Nav entries for Analytics, Usage Metering and Credit Ledger.
    - Fixed a connected-test race in the W23 form.
    - Wrote `docs/sandbox/API_INTEGRATION_READINESS.md` (16 services plus research connectors; no key needed now).
- **Counts (live registry, verified):** executable **51 / 65 roles**, **74 / 185 capabilities**, workflows with executable steps **25 / 34** (adds W02, W03).
- **Verified (AI-run on the laptop, not gate evidence):**
  - `./dev.sh test backend` **832 passed / 0 failed**.
  - `./dev.sh test contracts` ok×3.
  - `./dev.sh test frontend` **142/142** (Turbopack, main checkout).
  - `./dev.sh test integration` **39/39**. The first run was 37/39; the 2 test defects were fixed (Analytics no longer planned; W23 select race).
  - Services 6/6 OK; HOLD, live false, paid false, cap 0.
  - DB `0009_credit_ledger`; audit 521 rows valid; `publish_records` 0; non-synthetic spend reservations 0; non-synthetic approvals 0; no migration this batch.
- **Pre-existing issue:** `test_policy_changes` fails only when run right after `test_publishing` (it asserts a global `publish_records` count). It passes in suite order and was not changed.
- **Owner decisions open (new):**
  - Approved YouTube creative profiles (short_video, long_video).
  - Whether W08 template count/navigation sentences are claims for the W06 fact-check.
  - Whether W06-YouTube attaches W08/W09 media packages.
  - W03 sandbox thresholds chosen by lane E: cohort ≥ 50, baseline ≥ 3 periods, SLA 24/72/168 h, sensitive list, two-source verification.
  - A05 pin split (C005 for s2, C001 for s6).
  - Purge vs quarantine for revoked sources.
  - Whether a resume must refuse when the watchdog state is MISSING or STALE (today it is allowed).
  - Whether REJECTED is final (today: final).
  - A second named approver identity for manual end-to-end approvals (the dev operator can no longer approve its own items).
  - Offline analytics samples carry `synthetic: false` manual rows under the offline notice (UI fixture only): confirm, or relabel.
- **Not done:**
  - W16/W17 submission forms.
  - Usage/credit submission forms.
  - A `/research` console page.
  - Approver name in analytics summaries.
  - Response models for `/usage/controls` and ledger reservations.
  - W27 (stretch).
  - Watchdog-freeze wiring (no specified contract).
- **Next task:** none until the owner instructs (Batch 5 not started).

## Checkpoint #28 (2026-12-19, laptop: parallel batch 5, provider infrastructure and real-AI readiness; resume here)

Branch `development/batch4-laptop` (local only, **not pushed, not merged to main**). Base `f7c3877` → main base commit
`459b6fa` → five lanes in isolated worktrees, merged centrally. AI-run, **not gate evidence**. Production HOLD, live
publishing OFF, paid provider execution OFF, real spend cap 0, **zero real provider requests**.

- **Main session (shared contracts):**
  - `connectors/provider_types.py`: typed operations, errors, charge status, media refs, adapter protocol.
  - Migration **`0010_provider_requests`**:
    - a `provider_requests` ledger with forward-only states, `UNIQUE(tenant_id, idempotency_key)` and forced RLS;
    - an `UNCERTAIN` reservation state and a `reconcile` ledger kind;
    - staged `spend_limits` columns: per request, per run, daily, purpose.
  - `openai==3.63.0` pinned.
  - `connectors/provider_setup.py` wires the adapter and routing into the Central Brain gateway (registration only).
- **Lane A, gateway hardening:**
  - Typed `execute`: timeouts; bounded full-jitter backoff; Retry-After; error classification; circuit breaker; concurrency limit; cancellation.
  - Idempotency through the ledger; redaction; correlation IDs; worst-case cost; per-request, run, daily and total budgets; atomic reservation.
  - An UNCERTAIN charge is never re-sent; it goes to `reconcile()`.
  - Health is served at `GET /sandbox/v1/providers`.
  - `_real_gate` fails closed. Its reasons:
    - `PROVIDER_NOT_APPROVED`, `MODEL_NOT_ROUTED`, `COST_UNKNOWN`, `NO_APPROVED_SPEND_CAP`;
    - `STAGED_LIMITS_MISSING`, `REAL_EXECUTION_DISABLED`, `ADAPTER_NOT_REGISTERED`.
- **Lane B, OpenAI adapter:**
  - Built on the official SDK, disabled by default, SDK retries off.
  - Operations: text, structured, reasoning, embeddings, image, speech, image input. Video is not supported.
  - Config routing: templates with every model and rate `PENDING_OWNER`; no model names or prices in Git.
  - `scripts/provider_smoke.py`: dry-run by default; the live mode needs every gate plus `--confirm-spend`.
  - Docs: `docs/sandbox/OPENAI_STAGING_EVALUATION.md`.
- **Lane C, Central Brain:**
  - Typed model tasks: A14 `editorial_brief` and A15 `draft_copy`, deterministic by default; mock output unchanged.
  - Prompt assembly with brand isolation, provenance, untrusted-input quarantine and context limits.
  - Bounded validation and repair, deterministic fallback, evaluation hooks, token tracking.
  - Media asset contracts: no inline binary in workflow histories.
  - Proposed YouTube Shorts and long-form profiles: **PROPOSED, not approved**. W06 still holds at `CREATIVE_PROFILE_PENDING`.
- **Lane D, console:**
  - New pages: `/research` (W02/W03) and `/providers` (read-only; no enable, configure or test-call control).
  - Forms: W16, W17, W29 and W30 (synthetic).
  - Approver identity shown on analytics.
  - Typed usage controls and credit reservations.
  - Every offline fixture is labelled synthetic.
- **Lane E, W27/W28 and reliability:**
  - W27 Guardian continuity and W28 asset/provider lifecycle: 9 new pairs (A47 V4C01/V4C03/V4C05, A45 V4C02/V4C06/V4C07, A03 V4C04, A46 V4C08, A63 V4C09). API: `/sandbox/v1/continuity`, `/sandbox/v1/lifecycle`.
  - `config/provisional_defaults.py` (all **PROVISIONAL**, owner to confirm): W03 cohort 50, baseline 3, windows 24/72/168 h, two independent sources.
  - W24 resume refuses unless the watchdog is OK (`WATCHDOG_UNHEALTHY`).
  - A rejected recovery keeps its claim and history.
  - Structural template sentences are checked against the generated structure; financial claims are not exempt.
  - Synthetic sandbox approver `sandbox-synthetic-approver` (`human: false`; never a named human; never acknowledges watchdog incidents).
- **Integration fixes by the main session:**
  - Lane E conflicts in `app.py` and `sandbox/models.py` were additive.
  - Contracts regenerated; lane D's local types replaced with generated ones.
  - The smoke live path now loads the ignored gateway settings. Before, an owner-recorded APPROVED decision could never take effect.
  - The `/providers` page showed the mock's synthetic allowance (1,000,000 µcr) as if it were an approved cap. It is now labelled SYNTHETIC; tests assert cap ZERO for every real provider. Found by the connected run, which first gave 42/43.
- **Counts (live registry, verified):** executable **51 / 65 roles**, **83 / 185 capabilities**, workflows with executable steps **27 / 34** (adds W27, W28). Not executable: W13, W15, W25, W31–W34.
- **Verified (AI-run on the laptop):**
  - `./dev.sh test backend` **1078 passed / 0 failed**.
  - `./dev.sh test contracts` ok×3.
  - `./dev.sh test frontend` **163/163**.
  - `./dev.sh test integration` **43/43**, after the providers-cap fix.
  - Services 6/6 OK; HOLD, live false, paid false, cap 0.
  - DB backed up to `.local/backups/20261219T165234Z`, then migrated 0009 → **0010_provider_requests**.
  - Audit 805 rows, valid.
  - All zero: `publish_records`, `provider_requests`, `spend_limits`, non-synthetic reservations, non-synthetic approvals, non-zero real usage.
  - `/sandbox/v1/providers`: real execution DISABLED; `openai` `CORE_AFTER_APPROVAL`, not enabled, no credential reference, 0 real calls, cap 0.
  - Smoke dry-run: `network_calls: 0`, `ready_for_live: false`.
- **Before the first real OpenAI request (all missing; owner or human actions):**
  1. Owner-verified model ids and rates in `.local/providers.json`.
  2. Registry decision `APPROVED` in `.local/provider_gateway.json`.
  3. An independently approved `spend_limits` row: billing_approver ≠ requester, `PRIVATE_ACTUAL`, staged limits, `purpose='staging_evaluation'`.
  4. A W29 staged-usage mode, designed and approved (real non-zero usage is still refused).
  5. A named human GO naming the operator and the cap.
  6. `BN_PROVIDER_REAL_ENABLED=1`, set only for the run.

  The proposed $5 evaluation is **not authorized**. The client's $100 balance is not a spending authorization.
- **Owner decisions open (new):**
  - The W27/W28 provisional thresholds, and HOLD on any P0.
  - `BN_BACKUP_DIR`: currently unset, so backups read MISSING and P0 HOLD.
  - An unknown subscription → HOLD.
  - The mechanism for a new attempt after a rejected recovery (not implemented).
  - YouTube profiles: palette, typeface licence, rights.
  - Media mime and duration defaults.
  - Note: STALE watchdog incidents now block W24 resumes.
  - Lane A follow-ups (not done):
    - ErrorKinds DUPLICATE, UNCERTAIN_CHARGE and COST_UNKNOWN;
    - `provider_requests.run_id` and `requested_by` columns;
    - a FAILED_CHARGED state.
- **Not done:** console pages for `/continuity` and `/lifecycle` (API only).
- **Next task:** none. **Batch boundary: wait for the owner's instruction (Batch 6 not started).**

## Checkpoint #29 (2026-12-19, laptop: infrastructure checkpoint, Batch 6 configuration and deployment architecture; resume here)

Branch `development/batch4-laptop`, local only: **not pushed, not merged to main**. This was the owner's "additional requirement for Batch 6". The main Batch 6 prompt has not been received, so no Batch 6 lanes were running; it was done centrally on this branch. AI-run, **not gate evidence**. Production HOLD · live publishing OFF · paid execution OFF · real spend cap 0 · H0 pending · T00 unsigned.

- **Centralized configuration (ADR-0027, PROPOSED):**
  - `config/environment.py` is the single loader. Environments are `development` (alias `dev`), `staging`, `production` and `test`.
  - Precedence: runtime env > root `.env` > legacy `.local/provider.env` / `infra/compose/.env` > safe defaults. Files are read **only in development**.
  - `config/settings.py` validates at startup and fails closed. In staging/production:
    - every address, DB identity and secret must be injected;
    - dev tokens, the disposable-DB flag, compose files and the reset flag are refused;
    - production also refuses loopback and `BN_PROVIDER_REAL_ENABLED` other than 0.
  - Error messages name keys only.
  - `RuntimeConfig` now drives the Temporal client and the health probes; there is no hardcoded loopback.
  - `BN_CONFIG_FILES=0` (test harness, export script, CI) means tests can never read a developer's real credentials.
- **Duplicate loaders removed:**
  - `settings._read_env_file`;
  - the smoke script's own parser (it now uses the central layer, and reports `credential_source` without the value);
  - the provider-config path computation (`provider_setup.provider_config_path`).

  The watchdog stays independent: invariant test T22 enforces no app imports, and it reads `BN_WATCHDOG_PROBE_HOSTS` itself.
- **Secrets:**
  - New root `.env.example` with placeholders; `OPENAI_API_KEY` is empty and `BN_PROVIDER_REAL_ENABLED=0`.
  - The root `.env` is git-ignored (verified). `.local/provider.env` is still honoured as a legacy source.
  - No root `.env` or `provider.env` exists on this laptop, so the OpenAI key is **absent**.
  - Presence check: `./dev.sh config check` (names and sources only, no request).
- **New commands:**
  - `dev.ps1`: PowerShell wrapper around Git Bash.
  - `./dev.sh config check`.
  - `./dev.sh deploy check [--build]`.
  - `./dev.sh test security`.
  - `./dev.sh test migrations`.
  - Ports are env-driven (`BN_BACKEND_PORT`, `BN_FRONTEND_PORT`, `BN_WATCHDOG_PORT`).
  - **Reliability fix:** `./dev.sh test backend` now starts its own throwaway Temporal as well as the throwaway Postgres.
    - **Problem:** test runs had filled the shared dev Temporal to its 1 GiB limit, which caused `RPCError`/`WORKFLOW_UNAVAILABLE` failures: 1 failure in the first run, 7 in a later one.
    - **Fix:** the dev Temporal container was restarted non-destructively (its volume was kept); the tests no longer touch it.
- **Deployment preparation (PREPARED, NOT DEPLOYED):**
  - Multi-stage, non-root `apps/backend/Dockerfile` and `apps/frontend/Dockerfile` (Next `standalone` only when `BN_NEXT_OUTPUT=standalone`), with `HEALTHCHECK` and graceful shutdown.
  - An allowlist root `.dockerignore`.
  - `infra/deploy/compose.yml` and `deploy.env.example`:
    - only the frontend is published, on loopback, behind the TLS proxy; the `data` network is internal;
    - `read_only`, `cap_drop ALL`, resource limits, restart policies;
    - secrets come only from `env_file` paths outside the repository;
    - profiles `migrate`, `bundled-db`, `bundled-temporal`.
  - `infra/watchdog/deploy.json`.
  - Probes `/livez` (process) and `/readyz` (DB + Temporal; 503 until ready), outside the API contract.
  - `scripts/deploy_db.py status|provision|migrate`: non-destructive; staging/production only.
  - The BFF accepts internal backend hosts only when listed in `BN_SANDBOX_API_ALLOWED_HOSTS`.
- **CI (`.github/workflows/ci.yml`; no deploy job, no secrets, disposable DBs only):**
  - secret scan;
  - backend with a migration round trip;
  - frontend with contracts;
  - dependency audit;
  - container build verification.
- **Docs:** `docs/operations/CONFIGURATION.md` (environment-variable reference and environment differences), `DEPLOYMENT.md` (staging, production preparation, migration, rollback, backup/restore, HTTPS) and `DEVELOPER_HANDOVER.md`. Also updated: `OPENAI_STAGING_EVALUATION.md` and the README.
- **Verified (AI-run on the laptop):**
  - `./dev.sh test backend` **1114 passed / 0 failed** (final run, throwaway Temporal).
    - The first full run gave 1113/1 and a later one 1107/7; both failures came from the dev Temporal memory exhaustion and were resolved as above.
  - New `test_config_environment.py`: 36 tests.
  - `./dev.sh test migrations`: one head; upgrade → downgrade base → upgrade passed.
  - `./dev.sh test security`: 0 findings. 3 synthetic fixtures are allow-listed by fingerprint with reasons.
  - `./dev.sh test contracts` ok×3, unchanged (probes are excluded from the schema).
  - `./dev.sh test frontend` **163/163**.
  - `./dev.sh test integration` **43/43**.
  - `./dev.sh deploy check`: valid with all profiles.
  - Services 6/6 OK; `/livez` 200; `/readyz` ready.
  - Provider dry-run: `network_calls 0`, key absent.
  - DB `0010_provider_requests`, unchanged (no migration). Audit 947 rows, valid.
  - All zero: `publish_records`, `provider_requests`, `spend_limits`, non-synthetic reservations and approvals.
- **Not verified locally:** the Docker image builds. No base images were cached; the CI `containers` job and `./dev.sh deploy check --build` cover them.
- **Remaining infrastructure blockers:**
  1. A staging/production identity provider. The API refuses to start outside development/test, deliberately.
  2. T01 digests for base images and action SHAs.
  3. The T13 Temporal topology; object storage and the Garage licence.
  4. A DBA review of managed-DB provisioning (roles, RLS).
  5. Watchdog alert channel (B-13); backup storage, retention and a restore drill; `BN_BACKUP_DIR`.
  6. The reverse proxy, domain and certificate (website scope pending).
  7. Pinning the `pip-audit` version (`BN_PIP_AUDIT_VERSION`).
- **Next task:** superseded by checkpoint #30 (Batch 6 accelerated).


## Checkpoint #30 (2026-12-20, laptop: Batch 6 accelerated development, 8 parallel lanes; resume here)
AI-run sandbox work, pre-T00. Not gate evidence; every item still needs a named independent human reviewer.
- **Base and branch:** `a7472c5` on `development/batch4-laptop`. Eight lanes ran in `bn-worktrees/b6-*` (branches `batch6/b6-*`) and were merged centrally, followed by one contract regeneration.
- **Counts (registry `counts()`):**
  - Executable roles **55/65** (was 51; new: A23, A26, A33, A34).
  - Executable capabilities **116/185** (was 83; +6 lane C, +21 lane F, +6 lane D).
  - Workflows with executable steps **33/34**; only W25 is blocked.
  - Caveat: lane D's 6 media capabilities are executable pairs with real handlers and tests, but no workflow plan routes to them yet (existing step routes are pinned). They run via `/sandbox/v1/creative`.
  - Lane C's 6 are format variants of pinned steps, routed only when their format is requested.
- **Lanes:**
  - **A, staging usage (migration 0011_staging_usage):**
    - Append-only NON_BILLABLE staging ledger with atomic reservations.
    - Per-request, run, daily and total limits; reconciliation; UNCERTAIN handling.
    - Provider and model allowlists, named-human authorization, independent billing approval, emergency shutdown.
    - W29 context item; `provider_smoke.py --live` gives structured refusals; openai 3.63.0 pin verified by introspection.
    - Real cap 0. See `docs/sandbox/B6_A_staging_usage.md` and `OPENAI_STAGING_EVALUATION.md` (12-step pre-call checklist).
  - **B, Central Brain intelligence:** 12 model-backed tasks, each with:
    - a strict output schema, bounded prompts and provenance;
    - a deterministic fallback;
    - an output guard that strips and refuses authority (approve, publish, scope, spend);
    - financial claims always UNVERIFIED.
    - Every task is `model_ready`, none `live_validated`. Readiness at `GET /sandbox/v1/brain/intelligence/tasks`.
  - **C, capabilities:** A05 C003/C004, A06 C006, A11 C007 (research format variants); A15 C020 (W12 WhatsApp opening hook); A17 C078 (W11 glossary).
    - Wraps `validate_plan` and `_build_inputs` for declared variants (ADR-0030 PROPOSED).
  - **D, media (no migration):** stdlib-only package `media/`:
    - inspection from headers, validation, SRT/VTT subtitles, storyboard/timeline manifests;
    - rights and provenance (unknown means BLOCKED), a local content-addressed store, SVG/PNG previews;
    - gateway-only image/voice task preparation (real refused).
    - PROPOSED YouTube Shorts and long-form profiles. Router `/sandbox/v1/creative`.
  - **E, auth:** OIDC foundation:
    - PKCE login, strict JWS validation, server-side membership, client vs internal roles, approver separation;
    - hashed sessions with idle and absolute expiry, logout; router `/auth/v1`.
    - Staging/production refuse auth with `IDP_DECISION_PENDING`.
    - **No crypto library in the venv**: every token is refused with `CRYPTO_DEPENDENCY_PENDING`. Migration for memberships and sessions is not written (RLS design needs an ADR).
  - **F, workflows:** W13, W15, W31, W32, W33, W34 are wired end to end:
    - routers `/sandbox/v1/seo-diagnostics|journeys|subscriptions|tenancy|monitoring|certification`;
    - analysis, preparation and dry-run only, website HOLD, commercial inputs PENDING_OWNER;
    - W34 checklists never produce acceptance evidence.
    - W25 blocked: no W25 handlers; T50/T51 gated.
  - **G, frontend:** pages `/continuity`, `/lifecycle`, `/budget`, `/readiness`, `/media`, `/session` (+ `/auth/callback`, auth BFF), `/memory`.
    - Shared loading, empty, error and unavailable states; nav updated.
    - Lane-local types in `src/contracts/pending.ts`; replacing them with generated types is a follow-up.
  - **H, brand memory (migration 0012_memory_embeddings; lane number 0013 relinearized):**
    - chunking and embedding jobs, a synthetic hashing embedder (real embeddings DISABLED);
    - scoped search with ranking, exact and near duplicates, feedback, learning;
    - PROPOSED-only optimization proposals, revocation and TTL, an evaluation dataset;
    - model output UNVERIFIED until independent human approval.
    - Read router `/sandbox/v1/memory/*`.
- **Integration fixes (main):**
  - `dev.sh` backup now fails closed. With Docker down it had written a 0-byte dump and moved LATEST; the bad backup is kept as `INVALID-empty-dump-20261220T062354Z`.
  - Migrations relinearized: 0010 → 0011 → 0012.
  - Additive merge resolution in `app.py`, `planner.py` and `skills.py`.
  - W06 WhatsApp plan digests recomputed. A field diff shows only two rejection-reason texts changed; routing is unchanged.
  - Connected nav test: Brand Memory is now a link (intended).
  - Nav label "Budget Overview" → "Budget & Limits": it collided with "Overview".
- **Verified (AI-run, laptop):**
  - `./dev.sh test backend` **1452 passed / 0 failed** (was 1114).
  - `./dev.sh test frontend` **214/214** (was 163).
  - `./dev.sh test integration` **43/43**.
  - contracts ok×3; security 0 findings; migration round trip ok (single head 0012).
  - Services 6/6 OK; readyz ready.
  - DB `bn_sandbox_dev` at **0012_memory_embeddings**, migrated after backup `20261220T070537Z` (also `20261220T062506Z`). Audit 1373 rows, valid.
  - Zero: publish_records, provider_requests, spend_limits, non-synthetic reservations, staging usage records and authorizations, real embeddings, non-synthetic approvals.
  - `config check` valid; real-enabled flag false; OpenAI key absent.
- **Owner decisions needed:**
  1. ADR-0028…0034 (all PROPOSED).
  2. Routing for roles that own no step (A07, A30, A31 outside W15, A49, A56, A59, A60).
  3. The `cryptography` pin.
  4. IdP vendor, issuer, client, audience, role maps, redirect allowlist, timeouts, MFA.
  5. The `account_owner` authorizer role, model ids and prices, the USD-to-microcredit conversion, the $5 staging cap.
  6. Commercial plans, payment and invoice policy.
  7. Media profiles, voices, rights registry, s3 store.
  8. Platform enablement (Instagram, Facebook, X, Telegram).
  9. Embedding model and dimension.
  10. Whether W25 preparation may run before T47.
- **Next task:** none. Batch boundary; wait for the owner's instruction.

## Checkpoint #31 (2026-12-20, laptop: Batch 7 accelerated product completion and end-to-end execution, 8 lanes; resume here)
AI-run sandbox work, pre-T00. Not gate evidence; every item still needs a named independent human reviewer.
- **Base and branch:** `79cb776` on `development/batch4-laptop`. Eight lanes ran in `bn-worktrees/b7-*` (branches `batch7/*`, base `1eabe12` = dependency pins) and were merged centrally; contracts regenerated once (`7235942`).
- **Dependencies (`1eabe12`, versions selected by compatibility + OSV check, no known vulnerabilities):** `cryptography==51.0.0` (Apache-2.0 OR BSD-3), `pillow==13.0.0` (MIT-CMU); dev-only `imageio-ffmpeg==0.8.2` (bundled GPLv3 FFmpeg 9.0.2, sandbox rendering only, excluded from production images via `--no-dev`).
- **Counts (registry `counts()`, live):** executable roles **61/65** (was 55), capabilities **124/185** (was 116), workflows with executable steps **34/34** (W25 preparation only). Caveats: 7 of lane D's 8 new capabilities run only under PROPOSED routing proposals that are OFF by default; lane C added no new executable pairs (it connected existing media capabilities to render pipelines).
- **Lanes:**
  - **A, OpenAI execution:** the 12 model tasks reach the gateway (strict provider schema; the raw `$defs` schema was refused by the gateway, so no task could ever reach an adapter before). Purpose routing for the 10 requested purposes with `DOCS_READ_UNVERIFIED` candidates (developers.openai.com read 2026-12-20 by an AI agent; owner verification pending). `/sandbox/v1/staging-eval/*` + `scripts/staging_eval.py`; evaluation reports (quality, schema validity, latency, tokens, cost, failure class). Two-request smoke plan prepared; readiness `ready_for_real_run=false` with 8 missing items. **No real request was made; authorized cap 0.**
  - **B, authentication:** cryptography-backed JWS verification, issuer-origin discovery/JWKS/token exchange, migration `0013_identity` (users, tenant_memberships, auth_sessions, SECURITY DEFINER `auth_session_lookup`), `__Host-bn_session` cookie, CSRF Origin allowlist, rotate, logout (incl. everywhere), privileged-role MFA. Loopback-IdP end-to-end test (real RSA): login → cookie → authorized call → cross-tenant 403 → approver without MFA 403 → with MFA GO → rotate → logout → 401. No production IdP configured; dev auth refused in staging/production.
  - **C, media rendering:** `media/render/` (Pillow images, FFmpeg H.264/AAC video with libass subtitles, synthetic audio beds), render API under `/sandbox/v1/creative`, scoped download with checksum header, `scripts/render_samples.py`. Shorts 1080x1920, long-form 1920x1080, static PNG/JPEG, thumbnails, W10 slides, SRT/VTT. All labelled synthetic sandbox layouts; publish BLOCKED.
  - **D, agents and routing:** A49, A56–A60 (W21 advisory reviews), A57/A58, A15 C057, A08 C009 (`unanswered_questions` only; `UNKNOWN_NO_INDEX` without an index). Routing proposals `RP-W21-DOMAIN-PROMPT-REVIEW`, `RP-W08-W09-DESCRIPTION-REFERENCES` (PROPOSED, OFF). Not executable: A07, A30, A31, A32.
  - **E, W25 + registries:** W25 steps 1–5 run (step 5 HELD for a human), step 6 request only (HELD; T50 pending T47), step 7 BLOCKED (T51). Consent/destination/link-rule registries (migration `0014_registries`), deny by default; W15 consumes them; W34 known ids T00–T51 + ADR ids.
  - **F, brain ↔ memory:** retrieval adapter, embedding spaces (migration `0015_memory_spaces`), memory evidence in W12/W09/W08; only approved human-origin knowledge supports claims. Only the synthetic 64-dim space is usable.
  - **G, frontend:** generated types (pending.ts keeps memory rows only), signed-in shell + sign-out, `/runs`, Central Brain plan in Content Studio, media preview/download and Render panel, BFF session-cookie principal.
  - **H, end-to-end:** `scenarios/` + `scripts/run_scenarios.py`: WhatsApp, Shorts, long-form, static — all COMPLETED_WITH_HOLDS (stage 13 HELD everywhere; long-form stage 8 HELD on encoding QA); negative checks pass (no financial content verified, no publish, no spend).
- **Integration fixes:** R16-02 self-approval gap on Central Brain runs (`43ff0aa`); migration chain relinearized + 0013 downgrade order (`cc33bbe`); strict schema for every provider-mode task (`eea7432`); scenario no-spend check as a baseline delta (`318a6cf`); Brain execution payloads emit echoed `*_at` timestamps in the wire form and the console treats step outputs / result count maps as typed payloads; `dev.sh` gives the sandbox backend a local media store (`.local/media`, git-ignored; explicit `BN_MEDIA_STORE_DIR` wins); Render panel disabled with a reason when the store is not configured; two connected spec bugs (eager skip message, unsupported-intent input).
- **Tests (final):** backend **1630 passed / 0 failed**, frontend offline **229/229**, connected integration **51 passed / 1 skipped** (asset preview before any stored asset), contracts ok (no drift), security 0 findings, migrations round trip ok (single head `0015_memory_spaces`).
- **DB:** backup `.local/backups/20261220T085555Z` (sha256 OK, `pg_restore --list` valid) before migrating `bn_sandbox_dev` 0012 → **0015_memory_spaces**. Audit chain valid (1718 rows). Zero: publish_records, provider_requests, spend_limits, staging_usage_records, staging_eval_authorizations, non-synthetic reservations/ledger/approvals/usage/embeddings.
- **Owner decisions:** ADR-0028–0040 (PROPOSED); routing proposals; IdP (vendor, issuer, client, role maps, MFA values, timeouts, membership admin); OpenAI model ids, prices, FX and the $5 cap + authorizer role; FFmpeg GPL production licensing and font licence; brand profile/palette; YouTube profiles, voices, object store (S3); embedding model; `alembic_version` read grant for W25 step 3; a rights registry.
- **Next:** waiting for the owner. Do not start another infrastructure batch automatically.

## Checkpoint #32 (2026-12-20, laptop: Batch 8 final core product completion and demonstration readiness, 6 lanes; resume here)
AI-run sandbox work, pre-T00. Not gate evidence; every item still needs a named independent human reviewer. Nothing is live-validated or formally accepted.
- **Base and branch:** `ec1f30b` on `development/batch4-laptop`; lanes in `bn-worktrees/b8-*` (branches `batch8/b8-*`) merged centrally; migrations relinearized 0016 → 0017 → 0018; contracts regenerated once (`fc2a26a`).
- **Counts (registry `counts()`, live):** executable roles **61/65** (A07, A30, A31, A32 blocked: own no step / need native data / W12 step 6 unreachable while publishing is OFF), capabilities **135/185** (+11 W13/W15 format variants, lane E), workflows with executable steps **34/34** (W25 preparation only). Remaining 50 capabilities: `docs/sandbox/REMAINING_REQUIREMENTS.md|csv` (31 disabled platforms, 5 website, publishing/live, supporting roles, C019 routing, C101 not started).
- **Lanes:**
  - **A, OpenAI readiness:** official docs re-read 2026-12-20 (URLs/quotes in `docs/sandbox/B8_A_openai_verification.md`, AI_DOCS_READ, owner verification pending); template `config/openai_models.example.json`; gateway cost fix (rate units were ignored: 1000× overstatement for `1k_tokens` rates); cached/reasoning/cache-write usage; purpose routing in `configure_gateway`; `./dev.sh openai readiness [--db] [--human]` (11 checks, exit 0/2) + `smoke-plan`; 12-step owner activation sequence. Speech blocked (TTS models deprecated, shutdown 2027-01-06; replacement needs a Realtime adapter); image cost unbounded without a per-image ceiling.
  - **B, claims pipeline:** `claims_b8b` inside W12/W09/W08/W06 claims steps: extraction, evidence retrieval, claim-to-source mapping, unsupported/contradiction detection, compliance assist, evaluation, revision proposals (never applied), duplicate detection. 9 labelled fixtures (accurate, prediction, guaranteed return, misleading promotion, injection in brief and memory, fabricated sources, contradiction, brand-policy violation). Model assist OFF by default; verified count always 0.
  - **C, media:** long-form encode fixed (root cause: per-frame still decoding made full renders too slow, so a 20 s sample failed C063 duration; now full 125.8 s renders, C063 PASS); carousel (slides, contact sheet, slideshow), voiceover preparation (placeholder bed labelled NOT a voice), subtitle sync checks, W06 render, gateway-only image generation, S3-compatible store (SigV4, MockTransport-tested), `0016_media_assets` lifecycle; FFmpeg production licensing options documented (`B8_C_ffmpeg_licensing.md`); Aileron CC0 per dotcolon.net.
  - **D, auth administration:** `/sandbox/v1/admin/*` memberships, roles, removal, account status, sessions and revocation, denied-login audit, MFA re-check per request, `/auth/v1/readiness`; `0017_identity_admin`; loopback dev OIDC provider + `./dev.sh idp up|stop|status|env|seed`; `/admin` page.
  - **E, capabilities:** 11 W13/W15 variants; analytics/feedback interfaces (disabled, synthetic fixtures); `RP-W21-DOMAIN-PROMPT-REVIEW` ON in the dev profile only (RC4 Q01), always OFF in staging/production; `0018_revision_read` (SECURITY DEFINER `bn_schema_revision()`), W25 step 3 reports the real revision; ADR id list fix.
  - **F, demo:** synthetic "Demo Brand (SYNTHETIC)"; `./dev.sh demo init|run|list`; 5 demos × 14 stages; `/demo` page with previews/downloads; asset-preview connected test now creates its own synthetic asset (no skip).
- **Integration fixes:** `dev.sh` conflicts (demo/openai/idp blocks); claims test expected pairs 124 → 135; long-form scenario renders in full; `./dev.sh openai readiness --db` gets the sandbox DB env; auth-admin spec objective (unsupported intent / no approved knowledge are correct holds); secret-scan allowlist entry for the AWS-published SigV4 example key.
- **Demonstrations (persistent DB, synthetic):** `.local/demo/runs/20261220T104301Z-cb4aef/` — whatsapp W06, shorts W09, longform W08, static W10, carousel W10: stages 1–13 PASS, stage 14 HELD (W18 refuses synthetic-only evidence) in all five. Long-form MP4 1920x1080 125.8 s H.264/AAC; Shorts 1080x1920 50.6 s. Sample set `.local/demo/media/batch8/` (32/32 verified); Batch 7 samples preserved in `.local/demo/media/batch7/`.
- **Auth demonstration (connected, dev IdP):** tenant admin sign-in with MFA → operator request → independent MFA approval (self-approval refused) → admin revoke → logout: `auth-admin.spec.ts` 2/2.
- **Tests (final):** backend **1805 passed / 0 failed**, frontend offline **233/233**, connected integration **54 passed / 0 skipped**, contracts ok, security 0 findings, migrations round trip ok (single head `0018_revision_read`), production images built locally, not deployed or pushed (`brain-nexus-backend:7aa7793` 532 MB, `brain-nexus-frontend:7aa7793` 386 MB); the backend image has no FFmpeg (dev-only imageio-ffmpeg excluded), so video rendering there reports RENDERER_UNAVAILABLE until a production FFmpeg licence is chosen. Unverified: base images were pulled by tag (`python:3.12-slim-bookworm`, `node:24-bookworm-slim`), not pinned by digest as ADR-0027 requires for release builds; no image scan; no deployment target.
- **DB:** backups `.local/backups/20261220T093957Z` and `20261220T102011Z` (sha256 OK, 51 TABLE DATA) before migrating `bn_sandbox_dev` 0015 → **0018_revision_read**. Audit chain valid (2299 rows). Zero publish_records, provider_requests, spend_limits, staging usage/authorizations; zero non-synthetic reservations/ledger/approvals/usage/embeddings; all recent approvals `approver_human=false` (synthetic). OpenAI readiness NOT READY (12 missing; no root `.env`, key absent).
- **Owner decisions:** ADR-0028–0044 (PROPOSED); routing proposals and A07/A30/A31 placement; Google SEO capability disposition (TICKET_MAPPING marks it PROPOSED_DISABLED_ISOLATION_PROOF_REQUIRED; lane E variants analyse caller-supplied records only); IdP vendor/issuer/client/MFA values/role maxima; OpenAI ids/prices, µcr conversion, $5 cap, authorizer and independent billing approver; FFmpeg/H.264 licence, retention, libass; claims thresholds and `BN_CLAIMS_MODEL_ASSIST`; embedding dimension; demo brand visibility in `/media`.
- **Next:** stop after Batch 8 (owner instruction). Do not start another infrastructure cycle.

## Checkpoint #33 (2026-12-21, laptop: Final accelerated completion mission, Batch 9, 6 lanes; resume here)
AI-run sandbox work, pre-T00. Not gate evidence; every item still needs a named independent human reviewer. Nothing is live-validated or formally accepted.
- **Base and branch:** `4c9027e` on `development/batch4-laptop` (local only, not pushed); lanes in `bn-worktrees/b9-*` (branches `batch9/b9-*`) merged centrally; one migration `0019_billing_approval`; contracts regenerated once (`d3bc2ae`); integration fixes `157e580`, `7fd02f7`.
- **Counts (registry `counts()`, live):** executable roles **61/65** (A07, A30, A31, A32 blocked by external authorization), capabilities **137/185** (+A16 C019 W11 `claim_ledger`, +A33 C101 W15 `whatsapp_invite` fail-closed), workflows with executable steps **34/34**. All 48 remaining capabilities are classified in `docs/sandbox/REMAINING_REQUIREMENTS.md|csv` (none technically incomplete: disabled by scope, blocked by external authorization, or pending formal acceptance).
- **Lanes:**
  - **1, OpenAI activation:** `prepare_provider_config.py` wrote the git-ignored `.local/providers.json` / `provider_gateway.json` (AI_DOCS_READ, owner_verified false, adapter disabled); append-only `provider_activation_records` (0019, forced RLS, total ≤ $5, expiry ≤ 7 days); human-only CLI `./dev.sh openai owner-verify|authorize|billing-approve|go|revoke|kill|status` (TTY + typed code, refuses agent/CI markers, independence of operator/authorizer/billing approver); image ceilings; smoke auto-revoke. Choices: text/structured `gpt-6-luna`, reasoning/research `gpt-6.2-sol`, embeddings `text-embedding-3-small`, image `gpt-image-2.6-flare` (no published per-image price → COST_UNKNOWN until an owner ceiling), speech none (TTS shutdown 2027-01-06; Realtime adapter not built). `docs/sandbox/B9_1_openai_activation.md`.
  - **2, capabilities:** C019, C101, W10/W11 claims wiring, deterministic semantic claim mapping, google_seo isolation proof tests (pending acceptance), ADR id fix, classified remaining-requirements matrix. Unreachable handlers reported: A19 C028, A20 C025, A21 C029/C032, A22 C063, A43 C030 have no runtime entry point.
  - **3, AI content production:** `/sandbox/v1/production/stages|runs|runs/{id}|runs/{id}/advance`; 19 stages (research → optimization proposals) for whatsapp/shorts/longform/static/carousel, in-process calls with the caller's credentials, per-stage provenance; mock answers fail task schemas → deterministic fallback (labelled, never "AI output").
  - **4, media:** FFmpeg caps/licence policy (`lgpl_only` default; `h264_mf` on this host), provider image/speech ingest, voiced video, templates, retention + lifecycle sweep, thumbnail/compose routes.
  - **5, frontend:** generated admin types, IdP loopback fix, media panels, read-only staging readiness on `/providers`, dev-principal switch (demo brand in `/media`), `/production` page.
  - **6, security/deploy:** image-layout REPO_ROOT fix, RLS catalog test, deploy safety, backup-before-migrate, restore drill, audit verify, base images and CI actions pinned by digest/SHA, migration lock timeout, `SECURITY_VERIFICATION.md`, `DEPLOYMENT.md`.
- **Integration fixes:** demo-token key in `load_sandbox_env`; `scenarios/demo.py` REPO_ROOT in the image layout; media creative routes use the configured gateway; paged approvals/receipts (`Api.all_items`) in production runs and demos; `useSandbox` never shows a previous scope's data; `/runs` exempts production-run stage payloads from the snake_case check; production stage 5 holds `TOPIC_ALREADY_PLANNED` and takes the next free calendar slot; specs page approvals and plan a unique topic; ADR-0045..0049 PROPOSED.
- **Demonstrations (persistent DB, synthetic):** `.local/demo/runs/20261220T181228Z-2807e6/`: whatsapp W06, shorts W09, longform W08, static W10, carousel W10 → stages 1–13 PASS, 14 HELD (synthetic evidence) in all five. Shorts MP4 1080x1920 50.2 s, long-form 1920x1080 125.4 s, H.264/AAC, full decode 0 errors; 42/42 manifest hashes match; previews (inline) and downloads (attachment) through `/api/demo/runs/...` byte-identical; traversal refused (400). Known limitation: the demo media route ignores Range requests (always 200 full file).
- **Tests (final code):** backend **1973 passed / 0 failed**, frontend offline **248/248**, connected integration **59 passed / 0 failed / 0 skipped** (dev IdP), contracts ok, secret scan 0 findings, production images `brain-nexus-backend:7fd02f7` (532 MB) and `brain-nexus-frontend:7fd02f7` (386 MB) built from digest-pinned bases (not pushed, not deployed; backend image import smoke ok with `--network none`). Not done: image vulnerability scan (docker scout needs a login); orjson 3.13.0 PYSEC-2026-4403..4406 has no fixed release (transitive).
- **DB:** backup `.local/backups/20261220T170844Z` (sha256 OK) before migrating `bn_sandbox_dev` → **0019_billing_approval** (single head). Audit chain valid (3441 rows). publish_records 0; spend_limits 0; staging usage/authorizations 0; provider_activation_records 0; provider_requests 27, all `mock`, synthetic, charge NONE; non-synthetic reservations 0; approvals with a human approver 0.
- **OpenAI evaluation:** NOT EXECUTED. Technical readiness complete; `./dev.sh openai readiness --db --human` NOT READY only on human records (owner verification, provider authorization, independent billing approval, GO) and the run-time flag. Authorized cap remains 0; no real request was ever sent.
- **Next:** stop (owner instruction: no further broad batch). Human actions are listed in `TASK_QUEUE.md`.

## Checkpoint #34 (2026-12-21, laptop: final development completion mission, 7 lanes + central integration; resume here)
AI-run sandbox work, pre-T00. Not gate evidence; nothing is live-validated or formally accepted; every item needs a named independent human reviewer.
- **Base and branch:** `b48eb85` → `development/batch4-laptop` (local only, not pushed). Lanes `final/fm-1..7` in `bn-worktrees/fm-*`. Reference package verified byte-identical (sha256 `19ae96c8…7497`) to `reference/current_handoff`.
- **Counts (registry + `tools/h0/build_traceability.py`):** **64/65** roles, **141/185** capabilities, 34/34 workflows with executable steps; every counted triple has a runtime entry point (sweep test, unreachable 0). A07/A30/A31 (C010 C055 C061 C095) run only as PROPOSED opt-in advisory routing annexes (OFF by default). A32 blocked (W12 step 6 needs publication confirmation + authorized feedback). Traceability: `docs/sandbox/TRACEABILITY_MATRIX.csv|md` (1217 rows, 0 technically incomplete).
- **Lanes:** fm-1 routing proposals + runtime-path sweep + traceability; fm-2 Realtime speech adapter (`gpt-realtime-2.1-mini`), strict cost bounds (UTF-8 byte input bound; image ×1000 overstatement fixed), 429 quota / Retry-After, `openai reconcile`, docs re-verified 2026-12-21, `OPENAI_ACTIVATION_GUIDE.md`; fm-3 schema-valid mock answers through the real validation path, purpose routing, production-run `activity` + per-stage `provenance.origin`, recovery endpoint, agent-selection id fix; fm-4 media capabilities through the StepEngine (6 handlers incl. A20 C025 W10 via `/render/thumbnail/concepts`), HTTP Range 206/416, loudness, delivery codec profiles (VP9/AV1 WebM options); fm-5 WhatsApp/YouTube connectors (migration `0021_platform_connectors`, manual work orders + verified synthetic receipts, OAuth prep with exchange disabled, vault refs, deny proofs for IG/FB/X/Telegram/google_seo, website pending); fm-6 action matrix for 37 routes, Range in BFF, registries/usage/media/platform/production panels, role-aware controls; fm-7 tracing refusal, MFA floor, post-restore session revocation, image hardening (trixie backend, no package managers), local Trivy scan, deploy templates, `websockets==17.4` declared.
- **Integration fixes:** media requests carry routing purpose/quality and Realtime-bounded units; `reconcile` forwarding; purpose tags on legacy brief/draft and embeddings; `/platforms` single connection error; provider readiness `read_at` RFC 3339; connected wire check over all 36 pages (found the `/providers` defect); token-shaped test fixtures built at runtime; ADR-0050..0055 PROPOSED.
- **Demonstrations:** `.local/demo/runs/20261220T202002Z-e617d4/` 5 scenarios × 14 stages (1–13 PASS, 14 HELD synthetic evidence); long-form 1920x1080 125.8 s, Shorts 1080x1920 50.6 s, 0 decode errors, 42/42 hashes; Range 206/416 via `/api/demo`. Production runs on the demo brand (5 pipelines): 14–15 stages PASS, waiting at stage 16 for an independent human approval (not decided; nothing published).
- **Tests:** backend complete regression **2231 passed + 2 intended expected-value updates (re-run: pass) = 2233/0**; later edits verified by targeted tests; frontend offline **267/267**; connected integration **95 passed / 0 failed / 0 skipped** (dev IdP); contracts ok; secret scan 0; migrations round trip ok (single head 0021); production images `brain-nexus-backend:9e68584` (525 MB) / `brain-nexus-frontend:9e68584` (386 MB) built from digest-pinned bases, deploy templates refuse missing variables, Trivy 0.77.0: 0 fixable findings, OS-layer residuals without upstream fix documented.
- **DB:** backup `.local/backups/20261220T195650Z` (sha256 OK) → migrated `bn_sandbox_dev` to **0021_platform_connectors**; audit chain valid (5688 rows). publish_records 0; real provider requests 0 (139 mock, charge NONE); spend_limits 0; activation records 0; non-synthetic reservations 0; human approvers 0; platform work orders sent 0; live channels 0.
- **OpenAI:** technically ready; `.local/providers.json` regenerated (speech → Realtime). Readiness NOT READY only on human records (owner-verify, authorize, independent billing-approve, GO) + run-time flag. Evaluation NOT executed; cap 0.
- **Next:** none technical without an external decision. Human actions in `TASK_QUEUE.md` and `docs/sandbox/OPENAI_ACTIVATION_GUIDE.md`.

## Checkpoint #35 (2026-12-21, office desktop: sync + HeyGen pilot integration + VPS preparation + content readiness; resume here)
AI-run sandbox work, pre-T00. Not gate evidence; nothing is live-validated or formally accepted; every item needs a named independent human reviewer.
- **Sync:** local `main` fast-forwarded `7729602` → `2680c77` (242 commits; `c9d80d2` included). New branch `development/dec21-office` (local only, not pushed). The old `development/dec19-workflows` was clean and already contained in main. `./dev.sh setup`: 7 Python packages (openai, cryptography, pillow, imageio-ffmpeg + deps) and 349 npm packages added.
- **DB:** backup `.local/backups/20261221T065628Z` (sha256 OK) → `bn_sandbox_dev` migrated `0009_credit_ledger` → **`0021_platform_connectors` (head)**; audit chain valid (698 rows); publish/provider_requests/spend_limits 0. `./dev.sh up`: 6/6 healthy (HOLD, live false, paid false, cap 0).
- **OpenAI:** a root `.env` appeared during the session (not created by the AI); `OPENAI_API_KEY` reads as set (value never read); `real_enabled_flag` false. `.local/providers.json` + `provider_gateway.json` prepared (AI_DOCS_READ, disabled). Readiness NOT READY on 11 items, all human records + the run-time flag. Dry smoke plan: 2 requests, indicative ≤ $0.0000322, cap proposal $5. Nothing sent.
- **HeyGen pilot (P06 SCOPE_AFTER_APPROVAL, A19 C052 "HeyGen pilot"), commit `17b2134` + `640b281`:** `Operation.VIDEO` through the single gateway; HeyGen API v3 adapter (disabled, stdlib transport, poll/retrieve, MP4 check, charge classification, idempotency key); webhook verifier (HMAC-SHA256, event dedup; no route mounted); consented avatar tasks (consent registry, voice/brand/use/expiry checks, duration and cost bounds); presenter Studio endpoint `POST /sandbox/v1/creative/video/presenter` (mock path; real path held; publish BLOCKED); `./dev.sh heygen readiness|estimate|prepare-config|catalog`; `--provider heygen` in the human activation CLI; `heygen` added to `staging_usage.ALLOWED_PROVIDERS` (**needs owner acceptance**). Guide `docs/sandbox/HEYGEN_INTEGRATION.md`. Readiness NOT READY: purchase, credential, consent, engine/rate PENDING_OWNER, human records, run-time flag.
- **Lane V (VPS preparation, merged `f298cf5`):** `docs/operations/VPS_DEPLOYMENT_PLAN.md` + `infra/deploy/{proxy,monitoring,host,backup}` templates; `deploy_check.sh` validates the monitoring overlay. Authority: T13 three servers (CORE 12 GB / DATA 32 GB / MEDIA 64 GB), SV01–SV03 minimums, watchdog in a separate failure domain; no purchase without measured need + written authorization. Nothing purchased or deployed.
- **Lane C (content readiness + evaluation cases, merged `01e73c4`):** `docs/sandbox/CONTENT_PRODUCTION_READINESS.md`; 67 synthetic eval cases (financial compliance, factual accuracy, brand consistency, content quality, media quality) + schema + runner `python -m brain_nexus.analytics.content_eval` → 62 MATCH, 1 KNOWN_DEVIATION (CE-FC-011 negated-guarantee false positive), 4 NOT_RUN_MODEL_GATED, 0 mismatch. Wiring gaps G1–G7 listed in the doc (not fixed).
- **Tests (targeted, no full regression):** HeyGen + gateway/routing/readiness/media set 500 passed after one fix; presenter API 8/8; lane C + HeyGen after merge **134 passed**; contracts ok×3 (regenerated); secret scan 0 findings; deploy check exit 0; frontend `tsc --noEmit` ok. Not run: full backend regression, frontend Playwright, connected integration (the `/providers` list now includes `heygen`; unverified there).
- **Next:** human actions only: OpenAI guide steps 1–5; HeyGen purchase + guide §4; VPS decisions D-0…D-12; owner acceptance of the heygen staging allow-list entry. No push or merge to main without authorization.

## Checkpoint #36 (2026-12-21/22, home laptop: sync + 5 parallel lanes + central integration; resume here)
AI-run sandbox work, pre-T00. Not gate evidence; nothing is live-validated or formally accepted; every item needs a named independent human reviewer.
- **Sync:** local `main` fast-forwarded `2680c77` → `00de2fe` (= origin/main, PR #5; office checkpoint `1c3ada1` included). New branch **`development/dec21-home`** (local only, not pushed). Codex's unmerged `origin/infra/production-deployment` (`3877fb3`, T13 frontend access guard) was inspected and **not** touched or duplicated. Setup: `uv` is only reachable as `python -m uv` on this laptop (a PATH shim was used for `./dev.sh setup`).
- **Environment:** DB backups `.local/backups/20261221T153211Z` and `20261221T173109Z` (sha256 OK) → `bn_sandbox_dev` migrated `0021` → **`0022_video_jobs`** (head); audit chain valid (10,434 rows at the end). Services 6/6 healthy (backend, frontend, BFF, Temporal, object storage, watchdog; dev IdP on :8189 must be up before `./dev.sh up`). Keys: `OPENAI_API_KEY` and `HEYGEN_API_KEY` **present** (presence only, never read); `HEYGEN_WEBHOOK_SECRET` empty (no public ingress; polling is the primary path); `BN_PROVIDER_REAL_ENABLED=0`. `./dev.sh heygen prepare-config` added a **disabled** PENDING_OWNER HeyGen section to `.local/providers.json` (backup `providers.json.bak-20261221T173422Z`).
- **Lane A (OpenAI, merged `1b8fc48`):** image size/quality/n rules per the docs read 2026-12-21 (7 pages unfetchable → PENDING_OWNER); `provider_image_size_for_frame`; strict-schema limits before reservation; bounded structured repair (≤3, each attempt reserved; `structured_output.py`, not yet wired into `model_tasks`); error decision table (408/504/timeouts UNCERTAIN, never re-sent; Retry-After above cap stops); **strict cost bound fix** (bound could be below settlement; smoke worst case now 1,750 µcr); negation-aware disclosure rule (`disclosure.negated_guarantee.v1`, PENDING_COMPLIANCE_OWNER_REVIEW; CE-FC-011 now MATCH, eval 63 MATCH / 0 mismatch); deterministic editorial/brand-voice rules (advisory); staging-eval `inputs` (G4) + mock modality evaluations.
- **Lane B (HeyGen, merged `9ba1165`):** v3 contract re-verified; captions/thumbnail retrieval; durable video jobs + state machine + billable-key idempotency (migration 0022, forced RLS); reconciliation by provider id (never re-submitted); signed webhook route `POST /sandbox/v1/webhooks/heygen/{tenant_id}` with durable dedup (optional); consent at every submission incl. retries; consent-gated catalog (human-only fetch, cached in `.local`) and Studio avatar/voice selection; presenter in W09 Shorts and W08 long-form; script-to-presenter gate; cost estimate endpoint; smoke plan; `docs/sandbox/ACTIVATION_SMOKE_TESTS.md`. ADR-0059..0061 PROPOSED.
- **Lane C (content pipeline, merged `cacf576`):** per-stage timing/inputs/outputs/errors/recovery/cost bound; 15-stage content view; package completeness for WhatsApp/Shorts/long-form/static/carousel/presenter; G1, G2, G3 fixed; G7 palette rule (PENDING_OWNER); offline demo packages (`scripts/demo_packages.py`). ADR-0062 PROPOSED.
- **Lane D (deployment, merged `175f9e4`):** core/media worker entrypoints with a deterministic role guard (`workflows/worker_main.py`); topology overlays (workers, proxy, DB TLS, media host, watchdog host); `tools/ci/topology_check.py` in `deploy_check.sh`; local topology up-check under a throwaway project; restore drill template; worker alerts. Integration requirements I-1..I-11 and decisions D-13..D-15 in `docs/operations/DEPLOYMENT_INTEGRATION_HOME.md`. ADR-0065..0067 PROPOSED.
- **Lane E (frontend, merged `cd11cc2`):** connected mode shows "not reported" instead of policy-looking defaults; watchdog state on /health; OpenAI/HeyGen readiness cards; stage progress; safety banner cross-checked with /system/health; hermetic `connected-fixtures` Playwright project. ADR-0068 PROPOSED.
- **Integration fixes (this session):** HeyGen in the central config check (`6fc5d6d`); production image sizes delegate to the gateway helper (`b7e97ec`); /production shows the content pipeline (`33e8edd`); **claims false positive fixed** — evidence negation scoped to clauses sharing a concept with the claim (W08 heading "Placing a stop-loss." was CONTRADICTED; W08 presenter now READY) (`ae5500b`, pending claims-owner review); W34 ADR pins (`9bf263b`); connected carousel writes its sequence manifest (`88671f8`); **OpenAI script → HeyGen**: `GET /sandbox/v1/production/runs/{id}/presenter-script` returns gate-validated chunks as ready-to-submit presenter requests (hash-checked, read-only) (`0d284e2`, `8da6307`).
- **Tests (final code `8da6307`):** backend **2839 passed / 0 failed** (full suite run alone; an earlier concurrent run had 1 failure from pytest temp-dir cleanup by parallel sessions, not reproducible alone); frontend **340 passed**; connected integration **95 passed**; contracts ok×3; migrations round trip ok (head 0022); secret scan 0 findings; npm audit 0 vulnerabilities (pip-audit not installed locally, runs in CI when `BN_PIP_AUDIT_VERSION` is set); `deploy_check.sh` ok (7 topology combinations); images built from the final code, Trivy **0 fixable** (unfixed Debian OS findings remain, incl. 1 CRITICAL in the frontend's Debian 12 base, no fix available).
- **Demonstrations:** offline packages for all six types COMPLETE (0 provider requests, 0 network); connected production runs whatsapp/shorts/longform/static/carousel all **AWAITING_APPROVAL with complete packages**, 11–12 mock requests each, 0 real; W09 and W08 presenter clips COMPLETED (mock); presenter-script endpoint READY (1 and 2 requests). DB: 0 non-mock provider requests, 0 real spend, 0 publish records, 0 staging authorizations/usage, 6 mock video jobs all publish BLOCKED.
- **Counts:** 64/65 roles, 141/185 capabilities executable, 0 technically incomplete (traceability regenerated, unchanged).
- **Next (human):** OpenAI guide steps 1–5; HeyGen: signed-in rate table + engine, consent records, owner-verify/authorize/billing-approve/GO (`ACTIVATION_SMOKE_TESTS.md`); compliance-owner review of the disclosure and claims-negation rules; ADR-0056..0068 decisions (PROPOSED: 0059–0062, 0065–0068); VPS decisions D-0..D-15; Codex branch merge order; push/merge of `development/dec21-home` only on instruction.

## Checkpoint #37 (2026-12-22, home laptop: Mission 37 — RC4 completion audit, multi-client SaaS, Automation Studio; resume here)
AI-run sandbox work, pre-T00. Not gate evidence; nothing is live-validated or formally accepted; every item needs a named independent human reviewer. Beyond-RC4 items are **PROPOSED**, not client-approved scope. Branch `development/dec21-home` (local only, **not pushed**), `22248e1` → `a275c15`+docs.

**Governance unchanged:** Production HOLD · live publishing OFF · paid provider execution OFF (`BN_PROVIDER_REAL_ENABLED=0`, cap 0) · commercial activation OFF (prices `PENDING_OWNER`) · H0/T00 pending · T19 → T47 → T50 → T51 (T48 later) · Website/Client Studio scope pending.

**Standing directive (§2):** `AGENTS.md` "Standing directive (owner, Mission 37, 2026-12-22)" + `CLAUDE.md` bullet (`dcd3840`). No confidential spec text added.

**RC4 audit (§3):** `tools/sandbox/rc4_audit_m37.py` → `docs/sandbox/RC4_AUDIT_M37.md|json`. Reconciles "0 technically incomplete" with 141/185: the 44 non-executable capabilities are classified (disabled by scope, governance-blocked, external-blocked, proposed), not missing code. Capability classes: 78 implemented+tested (sandbox), 46 partial, 6 not live-validated, 11 proposed, 11 governance-blocked, 2 external-blocked, 31 disabled by scope. Traceability regenerated: unchanged (64/65 roles, 141/185 capabilities, 0 unreachable).

**What was built (by lane):**
- **A1 technical gaps (`c1f7c05`):** watchdog `:8090` healthcheck in `compose.yml` + topology check; "not reported" (never 0) action summaries on /policy /handoffs /calendar /evidence; `dev.sh` frontend tests from worktrees, Windows `uv` discovery (`find_uv`), per-run pytest `--basetemp`; Central Brain bounded structured-output repair `on_invalid="hold"` (≤3 attempts, each reserved within the existing ceiling, gateway claim checks intact, output never altered, HOLD on exhaustion, every attempt recorded) — **opt-in, no task uses it yet**; frontend runtime → digest-pinned distroless Node 24/Debian 13 (Trivy 0 CRITICAL / 0 HIGH; was 1 CRITICAL + 9 HIGH; no shell in the image).
- **A2 distributed workers (`3f6c56a`):** `BN_TEMPORAL_DISPATCH=inprocess|queue`, deterministic workflow ids + Temporal dedup, core/media queues, role guard, heartbeat, status endpoint, graceful shutdown, crash recovery. I-2 done, **I-3 partial** (W08/W09/presenter/audio render pipelines still in-process). Staging/production default to `queue`: no workers → 503. `dev.sh` does not start workers. Proposed route `POST /sandbox/v1/media/distributed-renders` not built (contract change, L00).
- **A3 / Lane I HeyGen (`e7b5ea0`):** presenter timeline assembly (W08/W09; order, hash, completeness, resolution, loudness, subtitle sync, provenance manifest) and OpenAI script → HeyGen orchestration: `POST /creative/video/presenter/timeline|orchestrate`, `POST|GET /production/runs/{id}/presenter-video`. Hash-checked chunks, consent pre-flight + per submission, billable-key idempotency (re-run = REUSED), in-flight segments reconciled by id never re-sent, failed segments only with `retry_failed`. **Mock provider only; no real HeyGen clip has gone through it.** Integration added a suspension guard (non-dry-run) (`4b3471d`). Gaps: no upscaling (mock 640×360), presenter-only (not interleaved with W08 scene cards), synchronous assembly (should move to a media activity).
- **Lanes B/C/E/F/G backend (`a0ca2d9`, `9ef361e`, `86d58e1`; migration `0023_multi_client`):** client org lifecycle (onboarding/active/suspended/archived; append-only lifecycle events; archived terminal), brands, plans (no prices) + entitlements/limits, social-account registry (vault refs only, raw tokens refused, live_enabled DB-pinned false, disabled platforms cannot activate), Automation Studio (closed catalogue of 19 node types, typed versioned DAG, mandatory controls, independent approval, compile to the production-run engine), schedules (daily/weekly/interval, IANA tz, DST gap/overlap, missed-run policy, duplicate-proof tick `FOR UPDATE SKIP LOCKED`, per-client concurrency/budget, cancel/retry ≤3), per-brand knowledge base API, usage/credits summaries (supplier costs internal roles only; missing actual cost = not reported). Suspension blocks new automation runs, production runs, content requests, account changes and presenter submission; history stays readable. Platform admin is narrow (MFA-privileged role, audited in both chains, per-tenant scoped reads; SELECT-only platform policy on `tenants`). Docs: `docs/sandbox/MULTI_CLIENT_SAAS.md`. **PROPOSED (beyond RC4).** Production schedules/automations DB-pinned disabled; scheduler tick is API-driven — **no Temporal Schedule driver yet**.
- **Frontend C/D/F (`799a1ab`):** /platform (KPIs, governance, worker health, audit), /platform/clients (5-step onboarding), client detail (lifecycle with reason + version, limits, brands), /platform/plans (no price field), /workspace (org/brand switcher limited to memberships; brand settings, accounts, knowledge base, activity, Billing & Credits), /automations, automation detail (versions, approval, schedules, runs, history), constrained workflow editor (catalogue palette, compatibility rules, undeletable mandatory controls, live backend validation, versioned save; never executes). All through the BFF; offline mode shows no sample data.
- **Lane K deployment (`dfb5b69`):** Codex `3877fb3` merged locally (textually clean; **human review pending**); rollback + release-ledger templates; `docs/operations/CODEX_BRANCH_REVIEW_3877fb3.md`, `DEPLOYMENT_GAP_ANALYSIS_M37.md`. Nothing purchased, no DNS change, no deploy.
- **Lane H (Central Brain intelligence):** only the bounded repair above; no further changes this mission.

**Integration fixes:** suspension guard on presenter orchestration; fake `sk-` fixture literals split at runtime (secret scan stays un-allow-listed); regression fixes (`a275c15`): revision pin → 0023, reviewed RLS catalogue exceptions for `subscription_plans` (global, no tenant data, platform-admin writes) and `tenants_platform_read` (SELECT-only) — **these two policies need L00/human review**; overview real-count test asserts DB ground truth instead of an assumed 0.

**Validation (merged code, AI-run):**
- Backend full suite: first run on the merge **2915 passed / 3 failed** (the three above, all from 0023); after fixes the 4 affected files 26/26; **clean full re-run 2918 passed / 0 failed** (20 min, throwaway Postgres :55472).
- Frontend `./dev.sh test frontend`: **391 passed / 0 failed** (tsc, eslint, build, offline + connected-fixtures).
- Connected integration `./dev.sh test integration`: **95 passed** (requires the backend started with the dev IdP env from `.run/idp.env`, exported literally — it is not shell-sourceable).
- Contracts ok×3 (regenerated for the presenter routes); secret scan 0 findings; `./dev.sh deploy check` OK (8 topology combinations, rollback refusals). Migration round trip ok (single head 0023). Container scan: A1 lane Trivy results above; not re-run on the merged tree.
- Persistent DB `bn_sandbox_dev` at **0023** (backup `.local/backups/20261221T204626Z` before migrating); audit chain valid (11,200 rows); provider_requests 463, **0 non-mock**; publish_records **0**; social_accounts/automations 0 (none created in the persistent DB).
- Readiness: OpenAI and HeyGen both NOT READY (owner/human records + run-time flag); 0 network calls. Keys present (presence only, never read or printed); HeyGen webhook secret empty.

**Open for humans (decisions):** K-S1 (bake `BN_ENV=production` into the frontend image) and K-S5 (reject the GitHub Actions app id as evidence signer) — fix now or follow-up; which Central Brain tasks adopt `on_invalid="hold"`; the two RLS policy exceptions; Codex branch independent review; distributed-render route (contract, L00); Temporal Schedule driver for the tick; push/merge of `development/dec21-home` only on instruction.

## Checkpoint #38 (2026-12-22, home laptop: Mission 38 — security hardening, automation execution, multi-client maturity; resume here)
AI-run sandbox work, pre-T00. Not gate evidence; nothing is live-validated or formally accepted; every item needs a named independent human reviewer. Beyond-RC4 items are **PROPOSED**. Branch `development/dec21-home` (local only, **not pushed, not merged**), `acb0482` → `5af7028` + this checkpoint commit.

**Governance unchanged:** Production HOLD · live publishing OFF · paid provider execution OFF (`BN_PROVIDER_REAL_ENABLED=0`, cap 0) · commercial activation OFF · H0/T00 pending · T19 → T47 → T50 → T51 (T48 later) · independent human and financial-compliance review pending. No human approval was recorded or simulated.

**Security (§1, ADR-0069/0070, PROPOSED, independent security acceptance pending):**
- **K-S1:** the frontend image is built with `BN_BUILD_PROFILE=production` and `BN_ENV=production`. Startup exits with 78 on any dev-login setting or token, and dev auth cannot be re-enabled at runtime. The backend image refuses dev, test or empty `BN_ENV`. The standalone check `tools/ci/image_auth_check.sh` (8 refusals) runs in CI, plus Playwright `m38-auth-hardening`.
- **K-S5:** `tools/ci/recovery_evidence.py` accepts evidence only from the reviewed issuer file `infra/deploy/release/trusted_recovery_issuers.json`, which is `PENDING_OWNER`.
  - GitHub-operated apps (incl. the Actions app) are refused.
  - Evidence must match repo, environment, target, commit and artifact, and be fresh.
  - Evidence is single-use (`consumed_evidence.txt`); self-attestation is refused; the verifier fails closed.
  - It is bound to the release ledger (lane H, K-S6) and has an adversarial self-test.
- **K-S4:** compose env guard.
- **Logs:** structured JSON logs with redaction.

**DB policies (§2, ADR-0071, PROPOSED, pending L00/security review):** migration `0029_platform_directory`.
- **Plan catalogue:** read by authenticated clients, non-sensitive fields only.
- **Platform client directory:** `SECURITY DEFINER` functions gated on the platform-admin session. Admin fields only, read-only, audited. No tenant content, memory, credentials, media, financials or analytics.

**Lanes merged (migrations re-chained centrally: 0023 → 0029 → 0024 → 0030 → 0025 → 0027 → 0031, single head):**
- **A, Temporal scheduling (`0d4ce56`):** Temporal Schedules per automation schedule.
  - Deterministic ids; slots materialized from `schedule.py` (DST-safe).
  - Pause/resume, overlap and catch-up mapping.
  - Guarded fires (suspension, account eligibility, budget, concurrency, takeover); `sched:{id}:{slot}` dedup.
  - Fire history, escalation, worker-side runner identity.
  - **Central fix (`ae5e4f4`):** fire activities run on their own `<core>-scheduler` queue with their own slots and threads (`BN_WORKER_MAX_SCHEDULER_FIRES`, default 2). Before this, blocking fires starved the runs' Central Brain activities (a deadlock).
- **B, media workers (`0653b2e`, migration 0025):** durable `MediaJobWorkflow` on `proto-media`.
  - Heartbeat, cancellation, limits and idempotency.
  - Staged atomic commit; tenant-scoped artifacts.
  - The kill/restart test shows no corruption and no added provider request (no duplicate spend).
- **C, bounded repair (`ca21a1d`):** in Central Brain execution, `on_invalid="hold"`.
  - ≤3 attempts, each within the original ceiling; every attempt recorded; HOLD on exhaustion.
  - Claims are never repaired away; approved content is never altered.
  - Plus a deterministic quality rubric and knowledge dedup.
- **D, frontend:** Automation Studio and multi-client dashboards (`39b9836`), against the real backend shapes.
- **E, client maturity (`d94dfd1`, migration 0027):** team roster, notifications, audit history, media library, analytics, brand policy validation, account suspension.
- **F, automatic OpenAI → HeyGen presenter pipeline inside production stage 14 (`aefdbfc`), mock only.** Steps: script gate, claim checks, consent, cost reservation, submission, bounded polling, retrieval, timeline on media workers, render, QC, approval queue. Route `GET /production/runs/{id}/presenter-pipeline`.
- **G, RC4 audit:** `docs/sandbox/RC4_REQUIREMENTS_STATUS_M38.md|csv` (627 requirements), reclassified after integration (`5af7028`).
- **H, infra/devex (`cea5a98`):**
  - Dev tooling: IdP env auto-load, `./dev.sh workers|worktree|selftest`.
  - Deploy/recovery guards: K-S4/K-S6, the rollback template refusals, and the synthetic local restore drill.
  - Observability: worker readiness monitoring; `docs/operations/SECURITY_VERIFICATION.md`.
- **I, egress and revocation (`903b3f3`, migration 0030):** egress-validating fetcher and sandboxed parser (quarantine only); revocation tombstones across replay, restore and re-ingest; derived-artefact holds.
- **Central, manual takeover fence (`919c2e1`, migration 0031; QA501-Q01-02, G46-11):** per brand.
  - Take revokes the pending approvals of automated runs and holds those runs.
  - Automation is blocked while a takeover is active (`TAKEOVER_ACTIVE`).
  - Stale runs and workers are voided (`TAKEOVER_FENCED`/`APPROVAL_FENCED`); hand-back keeps the fence.

**§11 acceptance (`test_m38_e2e_three_clients.py`; automatic, no manual trigger):**
- **Setup:** 3 synthetic client orgs, onboarded only through the API. Each has team members, brands, 2 accounts per brand, knowledge, policies and different automations (WhatsApp educational, YouTube Short, static, carousel, long-form presenter).
- **Execution:** Temporal Schedules fire on their own. The real core worker factory (core + scheduler workers) and a **separate media worker process** run them, in queue dispatch.
- **Results:**
  - Every run reaches `awaiting_approval`.
  - Media jobs are `SUCCEEDED` on `media:<pid>@…`.
  - The presenter pipeline reaches `READY_FOR_APPROVAL`.
- **Suspension:** suspending one client mid-flight skips its fires (`CLIENT_SUSPENDED`), with no new runs, while the others keep firing.
- **Isolation:** cross-client reads 404/403; usage, analytics and media scoped.
- **Safety:** 0 added non-mock provider requests; 0 publish records.

**Validation (final code `ca05d9f`; `5af7028` and this commit change docs/tools only):**
- Backend full suite `./dev.sh test backend`: **3204 passed / 0 failed** (throwaway Postgres :55472 / Temporal :57272).
- Frontend `./dev.sh test frontend`: **441 passed / 0 failed**.
- Connected integration `./dev.sh test integration`: **95 passed / 0 failed** (live stack on 0031, dev IdP, core + media workers polling).
- Contracts ok, tsc clean; migration round trip ok (single head `0031_manual_takeover`).
- Secret scan 0 findings; `./dev.sh deploy check` OK (8 topology combinations, 17 rollback refusals, recovery-evidence self-test).
- **Lane-run scans, not re-run centrally on the final tree:**
  - image auth check OK;
  - Trivy: frontend 0 HIGH/CRITICAL; backend 51 HIGH Debian OS findings, 0 fixable;
  - npm audit 0;
  - pip-audit: `orjson 3.13.0` (4 PYSEC, no fix, transitive, not imported) and `pillow 13.0.0` CVE-2026-137940 (no fix; `ImageMath` unused).
- RC4 requirements: **270** implemented+tested (sandbox), **151** partial, **33** not live-validated, **69** disabled by scope, **13** externally blocked, **91** governance-blocked, **0** missing. Traceability: 1217 rows, 64/65 roles, 141/185 capabilities, 0 unreachable.

**Persistent DB (`bn_sandbox_dev`):**
- Backup `.local/backups/20261222T112026Z` → migrated `0023` → **`0031_manual_takeover`**.
- Audit chain valid (11,474 rows).
- provider_requests 467, **all synthetic, charge NONE**; publish_records **0**; spend_limits 0.
- No automations were created in the persistent DB; the §11 demonstration runs on throwaway resources.

**Answer to §15:** yes, **in the sandbox**. Scheduled workflows for multiple synthetic clients execute automatically, without manual intervention:
- Temporal Schedules start them;
- the core worker (with its scheduler queue) runs them;
- a separate media worker process renders the media;
- they stop at the approval queue.

Shown by the AI-run acceptance test with mock providers only. This is not gate evidence, not live-validated, and production scheduling stays disabled.

**Known gaps:**
- **Providers:** no real OpenAI/HeyGen execution (owner records, run-time flag); mock presenter clips are low resolution; the presenter poll blocks about 7.5 s per pass.
- **Media workers:** no S3 for media workers; job RUNNING status is updated lazily; progress is stage-level; no separate media image.
- **Client maturity:** `dual_independent` approval not enforced in lane E's flows; no invitation flow; cascade-paused schedules are not auto-resumed; media library `run_id` is null.
- **Central Brain:** `MAX_BRAIN_REPAIRS` stays 1; the lexical quality rules are PROPOSED.
- **Revocation:** no off-host tombstone ledger (QA501-Q07-03 partial).
- **Observability and supply chain:** no `/metrics`; workers' JSON logs are not wired; no SBOM.
- **Temporal:** API-side Temporal client has no mTLS; no periodic schedule reconcile job.

**Resume:**
```bash
./dev.sh idp up                 # dev IdP (writes .run/idp.env, auto-loaded)
./dev.sh up > .run/up.log 2>&1  # never resets data; do not pipe into tail (the server inherits the pipe)
./dev.sh workers start all      # core (+ scheduler queue) :8091, media :8092
./dev.sh health && ./dev.sh workers status && ./dev.sh sandbox status
BN_CI_PG_PORT=55472 BN_CI_TEMPORAL_PORT=57272 ./dev.sh test backend
./dev.sh test frontend && ./dev.sh test integration
```

### Checkpoint #38 closure addendum (2026-12-22, same session; AI-run, not gate evidence)

Full record: `docs/sandbox/M38_CLOSURE.md`. HEAD is the closure commit after `a435ef0`; not pushed, not merged.

**Agents and processes:**
- All 9 Mission 38 lanes (A–I) and 5 Mission 37 worktrees are merged into HEAD and clean.
- Lane F is fully integrated. Its "waiting" state came from a never-ending wait loop it had started (`grep 'passed'`
  on a `-q` log, plus `pgrep`, which Git Bash lacks). The loop was stopped.
- An orphan test media worker, polling a removed throwaway Temporal, was stopped.

**Corrections:**
- **Integration 95/0 was against a stale build.** The earlier figure ran against a pre-Mission-37 frontend build,
  because `dev.sh up` rebuilt only a missing build. Now:
  - `up` rebuilds on any source change (`.next/BN_SOURCE_REV`);
  - integration is **100/0** on a fresh build, adding `/automations`, `/workspace` and the live `PLATFORM_ADMIN_REQUIRED`
    refusal on `/platform*`.
- **403 rendering.** A 403 is shown as "Not permitted" (backend code kept), not as a connection error. Frontend
  **441/0**.
- **`node_modules` damage.** `git worktree remove` deleted files through a `node_modules` junction into the main
  checkout. They were restored with `npm ci` from the unchanged lockfile, and the leftover directory was removed safely
  (its 481 files were identical to the merged branch). A rule was added to `CLAUDE.md`.

**Images from the integrated tree (`eee6fef`):**
- **Auth check:** OK.
- **Trivy:** backend 211 findings, **51 HIGH, 0 fixable**; frontend 0 HIGH/CRITICAL.
- **Distroless candidate:** `docs/operations/evaluations/backend-distroless.Dockerfile` reaches **10 HIGH**
  (sqlite 6, libuuid 4). It passes the compatibility smoke checks but is **not adopted**: the watchdog `sh -c`
  entrypoints need a reviewed launcher change first.

**Verification re-run on the final code:** `test_m38_e2e_three_clients` + `test_m38_media_workers` +
`test_m38_scheduler_db`: **30/30 passed**. Backend full suite 3204/0 stands; code after `ca05d9f` changed only docs,
tools, `dev.sh` and the frontend.

**Persistent DB:** 0031; audit valid (12,022 rows); 475 provider requests all synthetic/charge NONE; 0 publications.

**Status:** Mission 38 is closed technically and ready for Mission 39 when the owner instructs. Human reviews and
decisions are listed in `TASK_QUEUE.md`.

