# Mission 40 recovery: progress and resume (sandbox, pre-T00)

Started 2026-12-23 from `development/dec21-home` @ `2d74922`. Durable resume file: update it at every checkpoint.
Evidence: [`evidence/m40_recovery_verification.md`](evidence/m40_recovery_verification.md). Logs: `.run/m40r/` (git-ignored).
Production HOLD. Live/paid OFF. No provider call, publication or scraping happened in this recovery.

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

## Next steps (in order)

1. Final full backend at `d6aa6c0` (worktree `bn-worktrees/m40r-final`, ports 55641/57441, log
   `.run/m40r/backend-final-d6aa6c0.log`): running. Do not start another full suite while it runs (memory).
2. Then in that worktree, one at a time: frontend, contracts, migrations, deploy check, volume-leak check.
3. Restart the stack on the current code (`./dev.sh stop` stops everything, IdP and gateway included). Then
   `./dev.sh idp up`, `BN_TEMPORAL_DISPATCH=queue ./dev.sh up`, `./dev.sh wa up`, each redirected to a file under
   `.run/m40r/`, never piped. Then connected integration, and check `worker_heartbeat` in live system health.
4. Evidence doc, then `CURRENT_STATUS.md` / `TASK_QUEUE.md` / `docs/h0/TASK_ALLOCATION.csv`, then a local commit (no push).
5. Then Sections 6-17 (RC4 partials, Intelligence Hub completion, automation UI, creative engine, Output Lab,
   provider readiness, security gaps, final deliverables).

## Cleanup owed

- Final worktree, after its runs: `cmd //c rmdir "C:/Users/ABHISHEK KUMAR/Desktop/InsideEdge/bn-worktrees/m40r-final/apps/frontend/node_modules"`,
  list any other reparse points, then `git worktree remove`.
