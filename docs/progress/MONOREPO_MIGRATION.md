# Monorepo consolidation (sandbox) — record and rollback

> Sandbox only (ADR-0021). Not the formal baseline, not evidence for any task or gate. `main` is unchanged by this branch.

## What was done (2026-12-18)
| Step | Commit | Notes |
|---|---|---|
| Branch `integration/monorepo-sandbox` from `main` @ `8ec4c72`, worktree `D:/BN-worktrees/monorepo-sandbox` | — | new worktree; existing worktrees untouched |
| Merge `proto/backend-foundation` (@`8e155c3`) | `96afd5d` | `--no-ff`, no conflicts |
| Merge `proto/frontend-foundation` (@`1dc89d6`) | `8ea45e4` | `--no-ff`, no conflicts |
| Merge `proto/watchdog` (@`7142e13`) | — | already contained (ancestor of the backend branch; no watchdog code exists) |
| `git mv prototypes/{backend,frontend} apps/` | `555969e` | pure rename; `git log --follow` reaches the original commits |
| Contracts → `packages/contracts/openapi.json` (single copy), schemas → `packages/schemas/`; compose `.env` repo-relative | `6b21668` | frontend copy of openapi.json removed (it was byte-identical) |
| Root `dev.sh`, VS Code workspace, env template, `.gitattributes`, docs | `496a340` + later | |

## Inventory at start
- Worktrees clean; no uncommitted work. `proto/watchdog` = `7142e13` (no own commits).
- Prototype branches only touched `prototypes/`; no overlap with `main` changes after the fork point `fadb622`.
- Migrations: `apps/backend/migrations/versions/0001_initial.py`, `0002_sandbox_approvals.py` (paths are `%(here)s`-relative).
- Hardcoded paths: `settings.py` compose `.env` (now repo-relative with legacy fallback); `run_local_sandbox.sh` uses `../frontend` (still valid under `apps/`).
- Hazard found: the backend pytest suite drops `bn_proto_test` and resets the `bn_proto_app` password. `./dev.sh test backend` therefore always uses a throwaway Postgres container.

## Validation
- Contracts: `export_openapi --check`, `export_schemas --check`, `gen_api --check` = ok (generated types unchanged except the header comment).
- Backend: pytest 194 passed (throwaway Postgres); parity with the original worktree: 194 passed.
- Frontend: tsc 0, eslint 0, `next build` 0, offline Playwright 40/40.
- Connected integration (live backend): 10 passed, 1 skipped (env-gated token test; token absence verified separately in pages, bundles and tracked files).
- Infra: `tools/infra/verify_dev_stack.py` 11/11 PASS; `docker compose config` valid.
- Data: every pre-existing approval, content request, workflow, channel and brand unchanged; audit chain valid with its prefix preserved. Additions came from the integration test's Studio run (synthetic).

## Runtime after cutover
- Frontend :3100 serves `D:/BN-worktrees/monorepo-sandbox/apps/frontend` (`.next`) with the same in-memory session token.
- Backend :8000 is still the original process started from `D:/BN-worktrees/proto-backend` (not restarted, to keep the synthetic data and credentials). Moving it means `./dev.sh sandbox --yes`, which resets and reseeds `bn_proto_test`.

## Rollback
1. Frontend runtime: stop the :3100 process, then start the previous build from `D:/BN-worktrees/proto-frontend/prototypes/frontend` (`.next` or `.next-redesign`, both still built) with `next start -H 127.0.0.1 -p 3100` and the same `BN_SANDBOX_API_TOKEN` / `BN_API_MODE=connected-sandbox` / `BN_SANDBOX_API_BASE=http://127.0.0.1:8000`.
2. Code: nothing to undo on `main` or the `proto/*` branches. To discard the integration work:
   `git worktree remove D:/BN-worktrees/monorepo-sandbox` then `git branch -D integration/monorepo-sandbox` (needs explicit approval).
3. Backend: unchanged; no rollback needed.

## Remaining risks (part 1, superseded by part 2 below)
- ~~`reference/` and `infra/compose/.env` exist only in `D:/BRAIN NEXUS`~~ resolved: `D:/BRAIN NEXUS` is now the integration checkout.
- ~~Checking this branch out in `D:/BRAIN NEXUS` needs approval~~ done in part 2 (approved by the developer).
- ~~The backend still runs from the old worktree~~ resolved in part 2, without a reseed.

---

# Part 2 — single-root finalisation (2026-12-18, approved by the developer)

> Developer decisions: migrate the backend while preserving sandbox data; make `D:\BRAIN NEXUS` the active
> integration checkout; keep the old prototype worktrees. Sandbox only (ADR-0021); AI-run; **not gate evidence**.
> Machine-readable evidence: `docs/sandbox/evidence/2026-12-18_single_root_migration.json`.

## Final structure
```
D:\BRAIN NEXUS                      branch integration/monorepo-sandbox (main is untouched at 8e1251e)
  apps/backend  apps/frontend       the only running sources (:8000, :3100)
  packages/contracts  packages/schemas
  infra/compose/                    compose project `brain-nexus-dev` (unchanged; containers not recreated)
  tools/sandbox/                    migrate_legacy_to_sandbox.sh, compare_api_state.py, check_credential_isolation.py
  dev.sh  brain-nexus.code-workspace (single folder ".")
  reference/  reference_runs/       frozen material (git-ignored, untouched)
  infra/compose/.env                infra admin secrets (git-ignored)
  .local/  (git-ignored; NTFS ACL: current user, SYSTEM, Administrators only)
     sandbox.env                    app-role password, audit HMAC key + key id, dev bearer token
     data/sandbox_state.json        sandbox API state (Studio requests, drafts, receipts, workflows, idempotency)
     backups/<UTC>/                 dumps, exports, digests, migration logs
  .run/                             PID files and logs of processes started by dev.sh
D:\BN-worktrees\monorepo-sandbox    detached HEAD at d86d3fd (frees the branch; kept as rollback reference)
D:\BN-worktrees\proto-{backend,frontend,watchdog}   unchanged, kept
```

## Startup commands
`./dev.sh up` (normal; never resets) · `./dev.sh stop` · `./dev.sh health` / `status` · `./dev.sh infra up|stop|status|config`
· `./dev.sh backend|frontend|build` · `./dev.sh sandbox init|migrate|status|backup|guard-check|reset` ·
`./dev.sh test backend|contracts|frontend|integration|all`. `./dev.sh sandbox --yes` was removed (it reset data);
`apps/backend/scripts/run_local_sandbox.sh` now just runs `./dev.sh up`.

## Database safety mechanisms
1. **Separate targets** (`config/settings.py`): `BN_ENV=dev` → `bn_sandbox_dev` + `bn_sandbox_owner`/`bn_sandbox_app`
   (persistent); `BN_ENV=test` → `bn_proto_test` + `bn_proto_*` (disposable). No shared database or role.
2. **Fail-closed destructive setup** (`infra/bootstrap.assert_disposable_cluster`): drop/recreate/teardown run only
   for a non-persistent target, with `BN_TEST_PG_DISPOSABLE=1`, on a cluster holding no persistent database (by name
   or `bn:persistent` comment). pytest exits 4 before touching anything otherwise. `./dev.sh sandbox guard-check`
   demonstrates the refusal on the live cluster without calling any drop.
3. **Throwaway test Postgres**: `./dev.sh test backend` starts a pinned pgvector container on :55432 and removes it.
4. **Explicit reset only**: `./dev.sh sandbox reset` needs a TTY, the typed database name, a stopped backend, and
   takes a `pg_dump` + state-file backup first; the Python side also requires the name twice.
5. **Non-destructive start**: `up` runs `alembic upgrade head` (idempotent) and never seeds or drops; `sandbox init`
   creates only what is missing and its seed is `ON CONFLICT DO NOTHING`.
6. **Role isolation**: CONNECT on `bn_sandbox_dev` only for `bn_sandbox_app`; default CONNECT-for-PUBLIC revoked on
   `postgres`, `template1`, `brain_nexus_dev` (`sandbox_db.py harden`, also part of `init`). Undo:
   `GRANT CONNECT, TEMPORARY ON DATABASE <db> TO PUBLIC` (prior ACLs: `.local/backups/<UTC>/datacl_before_harden.txt`).
7. **Persistent process state**: the sandbox API's Studio requests, drafts, receipts, workflow records and
   idempotency replays live in `.local/data/sandbox_state.json` (atomic rewrite; an unreadable file stops start-up).
8. **Audit key rotation**: the old chain was signed with an ephemeral in-memory key (`dev-ephemeral`) that could not be
   carried over without reading process memory. The new persistent key (`sandbox-dev-20261218`) appended an
   `audit.key_rotated` record (index 41) that pins rows 1..40 (head `18905ca4…`, SHA-256 of their full content) and the
   retiring process's own verification (`chain_valid=true`, taken via the API just before shutdown). Verification:
   rows 1..40 by linkage + pinned digest, rows 41+ by HMAC. What cannot be re-proven later is the old HMACs themselves.

## What was done (in order)
1. Inventory: all 5 worktrees clean, no stashes. Backup `.local/backups/20261218T113059Z/`: custom dump of
   `bn_proto_test`, schema, roles (no passwords), full-cluster `pg_dumpall` (contains SCRAM hashes; restricted folder).
   Both dumps restored into throwaway containers with identical per-table digests.
2. API state export through the frontend BFF (no token handling, nothing read from process memory): 8 Studio requests,
   8 draft assets, 8 workflow records, 0 receipts, audit 40 rows `chain_valid=true`.
3. Git: worktree `monorepo-sandbox` → `git switch --detach` (same commit, files unchanged); `D:\BRAIN NEXUS` →
   `git switch integration/monorepo-sandbox`; `main` merged into the integration branch (`b019b6a`, checkpoint #11 docs).
   No force, no worktree metadata edits, nothing deleted, nothing pushed.
4. Code: DB targets, guards, non-destructive init, audit rotation, state persistence, `sandbox_db.py`, new `dev.sh`,
   LF pinning for generated contracts (`.gitattributes`; a fresh CRLF checkout failed `test contracts`), tsconfig
   pre-registers `.next-test` (test builds never touch the served `.next`).
5. Rehearsal of the whole migration on a throwaway cluster loaded from the backup, including a backend on :8010 serving
   the imported state (one CRLF bug in the generated secrets file found and fixed there).
6. Cutover: final export → stop old frontend (PID 35080) and backend (launcher 11052 / interpreter 32848) → final dump
   (`4f94c5b6…`) → `tools/sandbox/migrate_legacy_to_sandbox.sh` (role names remapped; data rows proven unaffected) →
   verification: 15 tables identical (rows + content digests) and owners, effective ACLs, RLS, policies, triggers
   identical; also identical to the very first pre-migration digest → key rotation → state import → `./dev.sh up`.
7. Validation (below), including two full stop/start cycles with zero differences.

## Validation (AI-run, 2026-12-18; not gate evidence)
| Check | Result |
|---|---|
| Backend pytest (throwaway Postgres) | 209 passed (194 before + 15 new: targets, guards, reset confirmation, non-destructive init, rotation ×5, state file ×3, decision receipt + replay across restart) |
| Contracts (`export_openapi --check`, `export_schemas --check`, `gen_api --check`) | ok ×3 |
| Frontend tsc / eslint / `next build` (`.next-test`) | exit 0 |
| Offline Playwright | 40/40 |
| Connected integration (live :3100) | 11/11, **0 skipped** (token-exposure test now receives the token from `.local/sandbox.env`) |
| Content Studio | generation → draft → PENDING approval (integration test); approve of that test item → GO + synthetic receipt `SANDBOX_NO_EXTERNAL_CALL` |
| Credential isolation (`tools/sandbox/check_credential_isolation.py`) | 12/12 PASS (after revoking default PUBLIC CONNECT; 10/12 before) |
| Destructive-guard check on the live cluster | 3/3 REFUSED; both databases' digests unchanged |
| Infra (`tools/infra/verify_dev_stack.py`) | 11/11 PASS (before and after hardening) |
| Preservation, direct + via BFF (`tools/sandbox/compare_api_state.py`) | 0 differences after cutover; 0 after restart cycle 2 |
| Audit chain | valid: rows 1..40 anchored by rotation record 41, rows 41..46 HMAC-verified |
| Legacy `bn_proto_test` | untouched; identical to its pre-migration digest |

Defect found and fixed during validation: the first state-file version could not serialise receipt timestamps,
so the first live approval (of the integration test's own synthetic item, `0131a078…`) returned HTTP 500 after its
DB row was set to GO; its receipt lived only in that process's memory. Fixed (tagged datetime encoding; idempotency
writes persist too), covered by a new API test, and the decision was re-issued so the item has a persisted receipt.

## Runtime now
- Backend :8000: `D:\BRAIN NEXUS\apps\backend\.venv\Scripts\python.exe` → uvicorn, DB session `bn_sandbox_app@bn_sandbox_dev`.
- Frontend :3100: `node node_modules/next/dist/bin/next start` in `D:\BRAIN NEXUS\apps\frontend` (`.next`).
- Infra: `brain-nexus-dev-{postgres,temporal,objectstore}-1`, never recreated (up since before the migration); volumes intact.

## Rollback (part 2)
1. `./dev.sh stop` (stops only :8000/:3100 processes started by dev.sh).
2. Previous runtime: the legacy DB `bn_proto_test`, roles `bn_proto_*` and both prototype worktrees are untouched.
   The old in-memory credentials are gone, so start the old backend with a NEW app password (this is not a rotation
   of a running app's credential, none is running):
   `ALTER ROLE bn_proto_app PASSWORD '<new>'` (as admin), then in `D:/BN-worktrees/proto-backend/prototypes/backend`:
   `BN_ENV=dev BN_PROTO_APP_PASSWORD=<new> BN_PROTO_AUDIT_HMAC_KEY=<64 hex> BN_PROTO_DEV_TOKENS=<json> uvicorn …`
   (do **not** run its `run_local_sandbox.sh`, which drops and reseeds). Its audit endpoint will report
   `hmac mismatch` for the old rows (their key is gone); the data are intact. Frontend: `next start` in
   `D:/BN-worktrees/monorepo-sandbox/apps/frontend` with the matching token.
3. Git: `git -C "D:/BRAIN NEXUS" switch main` (after committing or stashing), then optionally
   `git -C D:/BN-worktrees/monorepo-sandbox switch integration/monorepo-sandbox`. No branch was deleted or rewritten.
4. Data restore if ever needed: `pg_restore` of `.local/backups/20261218T113059Z/bn_proto_test.dump` (or
   `migration/bn_proto_test.final.dump`) into a NEW database; `bn_sandbox_dev` backups via `./dev.sh sandbox backup`.
5. Hardening undo: `GRANT CONNECT, TEMPORARY ON DATABASE postgres, template1, brain_nexus_dev TO PUBLIC`.

## Remaining risks
- The legacy rows' HMACs can no longer be re-verified (key was ephemeral); integrity rests on the rotation record's
  pinned digest and the attestation captured from the retiring process.
- Studio idempotency replays from before the cutover were not exportable (0 imported); an old Idempotency-Key reused
  now would create a new request instead of replaying.
- `.local/` holds secrets and full-cluster dumps on the same disk, protected by NTFS ACL only (not encrypted).
- Windows: piping `./dev.sh up|backend|frontend` blocks (inherited pipe handle); redirect to a file instead.
- `bn_proto_test` and `bn_proto_*` remain on the dev cluster as the rollback source; drop only with explicit approval.
- Worktrees `monorepo-sandbox` (detached) and `proto-*` remain until removal is explicitly authorized.
