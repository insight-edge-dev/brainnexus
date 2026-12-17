# T02 · Repository and bootstrap — task pack

Source: `executionTasks[T02]` (verified tree).

| Field | Value |
|---|---|
| Lane / owner role | L00 · A45 |
| Dependencies | **T00** (human H0 sign-off) — formal start BLOCKED; draft allowed |
| Dependents | T03, T04, T13, T22 (first fan-out point) |
| Query leaf | QA501-Q10-03 `REPO_CURRENT` (verifier L06) |
| Inherited tests | V4TEST03, CA44-V4C03 |
| Tickets | BUILD-V4C03 |
| Owner / reviewer | PENDING (proposal: Developer 1 / Developer 2) |
| Estimate | PENDING — ASSUMPTION 4–8 h AI-assisted; CI on GitHub needs approved remote (B-02) |

**Deliverable (official):** "Create monorepo modules core, agents, prompt_registry, workflows, memory, connectors, media, publishing, analytics, web, infra, tests, config. Separate test/dev/prod; CI required checks and protected release branch. Do not commit secrets."

**Acceptance (official):** "Clean checkout runs sandbox and tests; production deploy job blocked without evidence." + QA501-Q10-03 expected: "Single current V5.0.1 entrypoint; archive prior authority; exact repository SHA, environment hashes, API contracts and negative tests." Procedure: "Clean extraction verification, no obsolete command headers or stale references; actual private repo setup commands recorded."

## Implementation plan
1. Layout (exact module names; Python package `brain_nexus`):
   ```
   src/brain_nexus/{core,agents,prompt_registry,workflows,memory,connectors,media,publishing,analytics,config}/
   web/            # Next.js app (T15/T17 later)
   infra/          # compose (exists as draft), docker, migrations wiring
   tests/{unit,contract,integration,security,e2e}/
   ```
   Each module gets `__init__.py` + `README.md` mapping it to task IDs — **no fake implementations**.
2. Environments: `config/{dev,test,prod}.toml` (prod values = references only; prod disabled flag); settings via pydantic-settings; `ENV=prod` refuses to start without evidence flag.
3. CI (GitHub Actions, enabled once remote approved): lint (ruff), type check (mypy/pyright), unit + contract tests, secret scan (gitleaks), lockfile frozen install, `docker compose config`. Required checks on `main`; protected `release/*`.
4. `deploy-production` job present but **hard-failing** unless an evidence manifest with T47/T50 approvals validates — acceptance "production deploy job blocked without evidence".
5. Single entrypoint: `brain-nexus` CLI (`python -m brain_nexus`) with `sandbox` and `verify` subcommands.
6. Pre-commit: gitleaks, ruff, end-of-file; `.gitignore` already excludes reference/ZIP/venv/.env.

## Required files
`pyproject.toml` (shared with T01), `src/brain_nexus/**/__init__.py`, `src/brain_nexus/__main__.py`, `config/*.toml`, `.github/workflows/ci.yml`, `.github/workflows/deploy-production.yml`, `.pre-commit-config.yaml`, `tests/unit/test_bootstrap.py`, `tests/security/test_no_secrets_committed.py`, `tests/contract/test_deploy_gate_blocks.py`.

## Verification commands (proposed)
```
git clone <local> /tmp/clean && cd /tmp/clean && uv sync --frozen && uv run python -m brain_nexus sandbox --check && uv run pytest -q
uv run python -m brain_nexus verify    # refuses production without evidence
```

## Tests
Clean-clone sandbox start · module import smoke for all 13 modules · prod config refuses to boot · deploy job fails without evidence manifest · gitleaks finds no secrets · `.env` ignored.

## Evidence
`docs/evidence/T02/`: clean-clone log, CI run URL/ID (when remote exists), repo SHA, env hashes.

## Rollback
Revert commit(s); bootstrap has no data or external effects.
