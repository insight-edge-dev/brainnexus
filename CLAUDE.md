@AGENTS.md

## Claude Code specifics
- Start each session: read `CURRENT_STATUS.md`, `TASK_QUEUE.md`; check `git status` and the current branch/worktree.
- Reference verification uses the isolated venv `.venv-reference` (jsonschema only); app code uses its own Python 3.12 environment once installed.
- Run Python against `reference/` with `-I` and pass paths as arguments; never execute from inside the extracted archives.
- Regenerate H0 views after registry questions: `python tools/h0/build_h0_artifacts.py reference/frozen_rc4 docs/h0`.
- When you read a reference file in full, mark it in `docs/h0/SPEC_COVERAGE.json` and rerun `tools/h0/build_spec_inventory.py`.
- Host is Windows: prefer the Bash tool for POSIX scripts; the official `run_candidate_rc4.sh` needs a POSIX host for a clean run.
