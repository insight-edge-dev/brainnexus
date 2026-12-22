@AGENTS.md

## Claude Code specifics
- Start each session: read `CURRENT_STATUS.md`, `TASK_QUEUE.md`; check `git status` and the current branch/worktree.
- Reference verification uses the isolated venv `.venv-reference` (jsonschema only); app code uses its own Python 3.12 environment once installed.
- Run Python against `reference/` with `-I` and pass paths as arguments; never execute from inside the extracted archives.
- Regenerate H0 views after registry questions: `python tools/h0/build_h0_artifacts.py reference/frozen_rc4 docs/h0`.
- When you read a reference file in full, mark it in `docs/h0/SPEC_COVERAGE.json` and rerun `tools/h0/build_spec_inventory.py`.
- Sandbox monorepo (`integration/monorepo-sandbox`, checked out in `D:/BRAIN NEXUS`): use `./dev.sh help`. Start with `./dev.sh up` (never resets data). The persistent DB is `bn_sandbox_dev`; tests use a disposable `bn_proto_test` in a throwaway container and are refused on any cluster holding a persistent DB. Run backend tests only with `./dev.sh test backend`. Never run `./dev.sh sandbox reset` without the user's explicit request. Regenerate contracts with `apps/backend/scripts/export_openapi.py` then `npm run gen:api` in `apps/frontend`.
- Host is Windows: prefer the Bash tool for POSIX scripts; the official `run_candidate_rc4.sh` needs a POSIX host for a clean run.
- Follow the **Standing directive** in `AGENTS.md` (RC4 is the minimum; multi-client SaaS; honest classification; no fabricated evidence). Parallel lanes: one worktree per lane, distinct `BN_CI_PG_PORT`/`BN_CI_TEMPORAL_PORT`; migrations and `packages/contracts` change only centrally.
- Local stack with automation (Mission 38): `./dev.sh idp up` (writes `.run/idp.env`, auto-loaded), then `./dev.sh up` and `./dev.sh workers start all` (or `BN_TEMPORAL_DISPATCH=queue ./dev.sh up`). Back up (`./dev.sh sandbox backup`) before `./dev.sh sandbox migrate`. Backend test paths are relative to `apps/backend` (`src/brain_nexus/tests/...`); do not pass `-p no:logging` (tests use `caplog`).
- Worktrees made by `./dev.sh worktree setup` link `apps/frontend/node_modules` to the main checkout (junction). Before `git worktree remove`, unlink it with `cmd //c rmdir <worktree>/apps/frontend/node_modules` (removes the link only); git otherwise deletes files through the link. `./dev.sh up` rebuilds the frontend when its sources changed (`.next/BN_SOURCE_REV`); never trust a connected run against an older build.
