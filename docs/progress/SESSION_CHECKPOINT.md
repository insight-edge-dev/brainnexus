# Session Checkpoint

> A new session should read this file first, then `CURRENT_STATUS.md` and `TASK_QUEUE.md`. Don't reread the whole Bible.

- **Updated:** 2026-12-18 (session 3, AI agent) · checkpoint #1 (recovery)
- **Latest local commit:** `1f1e485` "first commit" (owner; also on `origin/main` = github.com/insight-edge-dev/brainnexus, visibility UNVERIFIED because gh is not authenticated)
- **Current task:** session 3 recovery → local infra re-activation and health verification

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

## Next actions (in order)
1. HUMAN (optional, recommended): move the Docker disk to D:\DockerData with Docker Desktop > Settings > Resources > Advanced > Disk image location > Apply & restart (B-19). Then the AI reruns the verifier.
2. HUMAN: complete `docs/approvals/T00_APPROVAL_PACKAGE.md`.
3. AI sandbox (allowed now): OpenAPI → frontend types; T03/T22 prototypes. AI (only after T00): T01 → T02 → T04 using `docs/tasks/` and `docs/prompts/`. Without T00, the only optional work left is deeper reads of the 35 READ_PARTIAL files.

## Human decisions required
See `docs/approvals/T00_APPROVAL_PACKAGE.md`.
