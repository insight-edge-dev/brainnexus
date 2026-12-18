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

## Remaining risks
- `reference/` and `infra/compose/.env` are git-ignored, so they exist only in `D:/BRAIN NEXUS`. The worktree uses the legacy `.env` fallback.
- Checking this branch out in `D:/BRAIN NEXUS` (true single root) changes the main checkout's branch. It needs approval and is not done.
- `docker compose up` from a different checkout path changes bind-mount paths and would recreate the dev containers; run infra only from one checkout.
- The backend still runs from the old worktree until a reseeding restart is approved.
- Original worktrees must stay until removal is explicitly authorized.
