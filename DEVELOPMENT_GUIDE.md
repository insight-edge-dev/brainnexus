# Development Guide

## Prerequisites (status in `docs/h0/ENVIRONMENT_INVENTORY.json`)
- Python 3.12 (PENDING install), Node ≥22.13 (26.15 OK), pnpm, Git, Docker Desktop with WSL2 (PENDING: WSL missing, engine unresponsive).

## Reference verification (read-only)
```sh
# from reference/frozen_rc4, with .venv-reference on PATH
python verify_release.py verify-directory .
python RC4_CORRECTIVE_OVERLAY/prepare_candidate_rc4.py <ABS_NEW_ABSENT_DIR>
sh RC4_CORRECTIVE_OVERLAY/run_candidate_rc4.sh <ABS_DIR>          # clean run needs POSIX host
python RC4_CORRECTIVE_OVERLAY/prepare_candidate_rc4.py --verify-only <ABS_DIR>
# Windows per-stage replay (non-official):
python tools/h0/replay_rc4_stages.py reference/frozen_rc4 <candidate> <logdir>
```

## Parallel work
1. Freeze T04 contracts + T05 schema first (L00 review).
2. `git worktree add ../bn-wt/<TASK-ID> -b feat/<TASK-ID>-<slug>` — one AI session per worktree, lane prompt from `AI_CODING_AGENT_PROMPTS_V501.md`.
3. Run tests locally before PR; record exact commands/output in `docs/evidence/<TASK-ID>/`.
4. The other developer reviews; L06 tasks additionally need the third reviewer.

## Tests required per component
Unit · contract (schema/OpenAPI) · negative/authorization · brand isolation · idempotency/duplicate · retry/recovery · cost-control · approval-bypass · disabled-platform deny.
