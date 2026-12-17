# T01 · Technology lock — task pack

Source: `executionTasks[T01]` in `TEAM_REQUIREMENTS_TREE_RC3.json` (verified tree). Quoted text is official; everything else is the H0 proposal.

| Field | Value |
|---|---|
| Lane / owner role | L00 · A45 |
| Dependencies | **T00** (Private readiness intake — human H0 sign-off) → formal start BLOCKED until T00 signed; draft work allowed ("Draft/mock work can begin with no live credentials") |
| Dependents | T13 |
| Query leaves | QA501-Q05-01 `BENCHMARK_CRITERIA`, QA501-Q10-02 `REGISTRY_PIN` (verifier lane L06) |
| Inherited tests | growth G46-21 |
| Tickets | none directly |
| Owner / reviewer | PENDING (proposal: Developer 1 / Developer 2) |
| Estimate | PENDING — ASSUMPTION 4–6 h AI-assisted incl. SBOM + review |

**Deliverable (official):** "Use existing compatible runtime first; default Python 3.12, FastAPI/Pydantic 2, PostgreSQL 16 + pgvector, durable Temporal or existing equivalent, Docker Compose, FFmpeg. Pin exact verified packages/image digests in private lockfiles; no unverified upgrades. OpenAI primary; benchmark offline; optional providers disabled."

**Acceptance (official):** "Build on clean host with lockfile; generate SBOM; verify license and vulnerability review; compare existing stack with contract tests." + leaves QA501-Q05-01, QA501-Q10-02 with signed scope, command, independent reviewer, artifact proof. Fallback: "never guess version."

QA501-Q05-01 expected: "Held-out quality benchmark against accepted baseline; model/version/licence/privacy, task risk and sample threshold, measured resource and total cost." QA501-Q10-02 expected: "28 chapters, 65 roles, 185 capabilities and tickets, 34 workflows, 24 contracts, 280 base tests and 574 inherited applicability rows unchanged".

## Implementation plan
1. `pyproject.toml` (Python `==3.12.*`) + `uv.lock` **with hashes** (required anyway: this host's HTTPS is intercepted by AVG antivirus — B-18). Candidate pins already resolved for 3.12 (dry run 2026-12-17, packages ≤ 2026-12-03): fastapi 0.165.1, pydantic 2.14.4, sqlalchemy 2.1.9, alembic 1.20.1, psycopg 3.3.9, pgvector 0.5.1, temporalio 1.37.0, langgraph 1.2.25, langchain-core 1.9.0, langchain-openai 1.8.6, openai 3.63.0, boto3 1.44.18, opentelemetry-sdk 1.45.3, pytest 9.2.0, httpx 0.29.0. Re-resolve at implementation time; do not copy blindly.
2. Web: `package.json` + `pnpm-lock.yaml`; Node engine pinned (22.x LTS or 24.x LTS — decide in ADR; reference needs ≥22.13 with TS stripping).
3. Container images by digest (already pinned in `infra/compose/compose.dev.yml`).
4. FFmpeg version recorded (dev: 8.0.1 in Ubuntu; container image TBD).
5. SBOM: CycloneDX for Python (`cyclonedx-py` / `uv export`) and Node (`@cyclonedx/cyclonedx-npm`); license + vulnerability scan (`pip-audit`, `pnpm audit`, Trivy for images) — tool choice is a proposal.
6. `tools/registry_pin_check.py`: assert QA501-Q10-02 counts and source digests against the frozen tree (reuse `verify_tree.py` logic, portable paths).
7. Benchmark harness skeleton for QA501-Q05-01 — **offline, mock/no-spend only**; real model benchmark HELD (needs spend approval).

## Required files
`pyproject.toml`, `uv.lock`, `.python-version`, `package.json`, `pnpm-lock.yaml`, `docs/architecture/TECH_LOCK.md`, `sbom/*.json`, `tools/registry_pin_check.py`, `tests/contract/test_registry_pin.py`.

## Verification commands (proposed; become the task's real command after review)
```
uv sync --frozen && uv run pytest tests/contract/test_registry_pin.py -q
uv export --frozen --format requirements-txt --hashes > /dev/null
pnpm install --frozen-lockfile
docker compose -f infra/compose/compose.dev.yml --env-file infra/compose/.env.example config --quiet
```
Clean-host check: run the above in a fresh WSL user/container from a clean clone.

## Tests
Registry-pin parity (counts + digests) · lockfile frozen install · `--python 3.15` rejected by `requires-python` · no optional provider enabled by default (config test) · licence denylist test (fails build on disallowed licence).

## Evidence
`docs/evidence/T01/`: lockfile SHA-256s, SBOM files, scan reports, command logs with UTC, reviewer name. Signed H0 binding: PENDING.

## Rollback
Revert the T01 commit; lockfiles are additive. No runtime yet depends on them.
