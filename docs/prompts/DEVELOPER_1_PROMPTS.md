# Developer 1 — AI coding-agent prompts (H2–8 foundation)

Proposed lanes for Developer 1 (UNSIGNED, see `docs/h0/TEAM_ALLOCATION.csv`): **L00** (T00 T01 T02 T04 T49), **L02-A/B/C**, L01 core infra (T11, T13). Your independent reviewer for these tasks is Developer 2; L06 tasks need the third reviewer.

Preconditions before pasting any prompt: T00 signed (named lanes + reviewers) → otherwise prompts may only produce a **draft branch**, never a merge. One prompt = one task = one worktree.

```
git worktree add ../bn-wt/T01 -b feat/T01-technology-lock
```

---

## Prompt D1-T01 · Technology lock (L00)
```
You are working in the BRAIN NEXUS repository, worktree ../bn-wt/T01, branch feat/T01-technology-lock.
First read: AGENTS.md, CLAUDE.md, CURRENT_STATUS.md, docs/tasks/T01_TECHNOLOGY_LOCK.md, docs/h0/ARCHITECTURE_ASSESSMENT.md, DECISIONS.md.
Task: implement ONLY T01 as defined in docs/tasks/T01_TECHNOLOGY_LOCK.md (official text quoted there).
Do:
- pyproject.toml requiring Python ==3.12.*, uv.lock with hashes (use `uv --tls-ca-store system` on this Windows host), .python-version.
- Re-resolve the stack listed in the task pack; prefer releases ≥14 days old; pin exactly; justify every dependency against a task ID in docs/architecture/TECH_LOCK.md.
- SBOM (CycloneDX) for Python; license + vulnerability scan report; record tool versions.
- tools/registry_pin_check.py + tests/contract/test_registry_pin.py asserting QA501-Q10-02 counts and source digests from reference/frozen_rc4 (read-only; portable paths).
- Benchmark harness skeleton for QA501-Q05-01 using MOCK providers only.
Don't: enable any real provider, call any paid API, add Celery/Valkey, modify reference/, invent versions, or mark the task VERIFIED.
Finish with: files changed, exact commands + outputs, test results, SBOM/lock digests in docs/evidence/T01/, open questions, rollback steps. Status may be at most TESTED → REVIEW_PENDING.
```

## Prompt D1-T02 · Repository and bootstrap (L00)
```
Worktree ../bn-wt/T02, branch feat/T02-repository-bootstrap (rebase on T01 when merged).
Read: AGENTS.md, docs/tasks/T02_REPOSITORY_BOOTSTRAP.md, ARCHITECTURE.md.
Implement ONLY T02: the 13 official modules (core agents prompt_registry workflows memory connectors media publishing analytics web infra tests config) as a Python package src/brain_nexus + web/ + infra/ + tests/; each module __init__.py and README.md mapping to task IDs — no fake features.
Environments dev/test/prod via pydantic-settings; prod refuses to start without an evidence flag.
CLI entrypoint `python -m brain_nexus` with `sandbox --check` and `verify`.
CI workflow files (.github/workflows/ci.yml) with ruff, type check, pytest, gitleaks, frozen lockfile install, compose config; deploy-production.yml that FAILS unless a validated evidence manifest (T47+T50) exists. Do not push or create a remote.
Tests: clean-clone sandbox, module import smoke, prod refusal, deploy gate blocks, no secrets.
Report as in D1-T01; evidence in docs/evidence/T02/.
```

## Prompt D1-T04 · Canonical API contracts (L00) — freeze point
```
Worktree ../bn-wt/T04, branch feat/T04-canonical-contracts (after T02 merged).
Read: AGENTS.md, docs/tasks/T04_CANONICAL_API_CONTRACTS.md, docs/spec_analysis/batch_A_contracts_api.md,
reference (read-only): …/V501_LOCKED_BASELINE/contracts/*.schema.json, contracts/openapi-v501.json, runtime/validate_contracts.py, runtime/contract_semantics.py, BRAIN_NEXUS_Master_Specification_V501.json (contracts K01–K24).
Implement ONLY T04:
- Pydantic v2 models in src/brain_nexus/core/contracts/ for K01–K24, content passport v47, delivery event v47, scope, task/result with fencing token, typed errors with enumerated deny reasons, feature switches (default deny; website-builder present and OFF).
- Generated JSON Schema + OpenAPI in contracts/ and TS types in web/src/contracts/; a `generate --check` command.
- snake_case canonical; camelCase only via boundary adapter.
- Tests: reference fixture parity, OpenAPI parity: 52 POST /v501/<verb> operationIds and request required fields from openapi-v501.json, plus the 24 legacy REST ops in contracts/openapi.json (the "preserve older 24 API contracts" reading is PENDING L00 confirmation); K02–K16 types are net-new, K17–K24 are ported byte-compatible, version-freeze, QA501-Q01-01 deny matrix (missing/expired/foreign/wildcard scope → deny, outbox unchanged), QA501-Q08-01 hostile-input tool authorization (deny even if model output complies).
No business logic beyond contracts. Contract changes after merge need a version bump + L00 review.
Report as in D1-T01; evidence in docs/evidence/T04/.
```

## Next for Developer 1 (after T04 freeze, not yet eligible)
T03 Agent handoff protocol · T05 Database & memory (Alembic, forced RLS) · T42 tenant isolation · T06 prompt execution engine (registry-driven 65 roles; LangGraph inside Temporal activities) · T09/T10 · T29/T30 metering · T34–T37 credits (mock). Prompts to be generated from `docs/tasks/` packs as each becomes eligible.
