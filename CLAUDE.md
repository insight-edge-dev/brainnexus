@AGENTS.md

## Claude Code specifics
- Start each session: read `CURRENT_STATUS.md`, `TASK_QUEUE.md`; check `git status` and the current branch/worktree.
- Reference verification uses the isolated venv `.venv-reference` (jsonschema only); app code uses its own Python 3.12 environment once installed.
- Run Python against `reference/` with `-I` and pass paths as arguments; never execute from inside the extracted archives.
- Regenerate H0 views after registry questions: `python tools/h0/build_h0_artifacts.py reference/frozen_rc4 docs/h0`.
- When you read a reference file in full, mark it in `docs/h0/SPEC_COVERAGE.json` and rerun `tools/h0/build_spec_inventory.py`.
- Sandbox monorepo (`integration/monorepo-sandbox`): use `./dev.sh help`. Run backend tests only with `./dev.sh test backend` (the suite drops `bn_proto_test` and resets the `bn_proto_app` password; the runner uses a throwaway Postgres). Regenerate contracts with `apps/backend/scripts/export_openapi.py` then `npm run gen:api` in `apps/frontend`.
- Host is Windows: prefer the Bash tool for POSIX scripts; the official `run_candidate_rc4.sh` needs a POSIX host for a clean run.
