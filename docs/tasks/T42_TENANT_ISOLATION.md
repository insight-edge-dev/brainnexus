# T42 · Tenant isolation and resource fairness — task pack

Source: `executionTasks[T42]` in `TEAM_REQUIREMENTS_TREE_RC3.json` (identical in `executionV501.json`) and `### T42` in `TEAM_REQUIREMENTS_TREE_RC3.md`. Quoted text is official; everything else is the H0 proposal.

| Field | Value |
|---|---|
| Exact title | **Tenant isolation and resource fairness** (category SaaS) |
| Status | **NOT_STARTED** — gated by T00 (signed H0) + T04 and T05 merged |
| Lane / owner role | L02 (effective **L02-A**) · **A46 Security & Access Agent** · P0 · MISSION_72 |
| Predecessors | **T04, T05** |
| Dependents | T07, T17, T19, T37, T44, T45, T47 — on the critical path (`CRITICAL_PATH.md`) |
| Query leaves | QA501-Q02-04 `REVOKE_RECALL`, QA501-Q07-06 `REVOKE_SCOPE`, QA501-Q08-06 `CROSS_SCOPE` (verifier **L06**) |
| Inherited tests (4) | V4TEST23, CA44-V4C23, V4TEST28, CA44-V4C28 |
| Tickets (2) | BUILD-V4C23 (this task), BUILD-V4C28 (Mission 72 gate) |
| UI criteria | 02, 03, 04, 05, 15 |
| Developer track | **Dev 1 (backend-core)** — L02-A proposal, UNSIGNED |
| Named owner / independent reviewer | PENDING / PENDING · Estimate PENDING |

**Deliverable (official):** "Enforce tenant/brand isolation before any connector/portal; test cross-client, revoked grants and background jobs; expand fairness later."

**Acceptance (official):** "Cross-client and subset direct API/export/SSE denied; revocation immediate; one client exhaustion does not halt others." + QA501-Q02-04 expected "Revocation removes future retrieval and dependent summaries/cache/index entries, identifies and holds affected drafts/assets." + QA501-Q07-06 expected "Trust revocation scoped, versioned and propagates to all dependent outputs/embeddings/retrieval; no cross-tenant leak." + QA501-Q08-06 expected "All tool requests check exact tenant/property ACL; shared memory cannot authorize cross-scope effect or data fetch." Fallback: "Hold affected lane or authorized fallback; alert assigned owner".

## Design (PROVISIONAL-DEV ADRs)
- One deterministic scope guard (`core/authz`) used by API dependencies, export, SSE, Temporal activities and tool calls; scope from authenticated identity only; ADR-0016 `Scope` shape; database RLS (T05, ADR-0003) is the second layer.
- Background jobs: every Temporal workflow/activity input carries scope; activity re-sets RLS claims; no unscoped worker.
- Revocation: grant revoke bumps a versioned revocation record; retrieval/cache/embedding lookups check it; dependent summaries/drafts found via lineage and set HOLD.
- Fairness (minimum now, "expand later"): per-tenant concurrency/rate limits on task queues so one tenant's exhaustion cannot block others.

## Files / modules
`src/brain_nexus/core/authz/{scope_guard,grants,revocation}.py`, `src/brain_nexus/memory/revocation_propagation.py`, `src/brain_nexus/workflows/tenant_limits.py`, migrations added **after** T05 merge, `tests/security/test_tenant_isolation_*.py`, `tests/integration/test_fairness.py`.

## Required tests
Tenant A reads/writes/exports/streams tenant B data → deny (**must-test: unauthorized actor denied; cross-brand memory access denied**) · subset scope (brand within tenant) widening → deny · adversarial tenant IDs, embedding/cache hits, prompt replay → blocked · revoked grant denied on the next request · revocation propagates to index/cache/summaries; affected drafts HOLD · background job without scope → refuse · tenant A exhaustion → tenant B tasks proceed.

## Evidence
`docs/evidence/T42/`: deny matrix (API/export/SSE/job/tool), revocation-propagation report, fairness run, test argv/output UTC, release SHA, reviewer. Portal/connector paths that do not exist yet: HELD, not PASS.

## Rollback
Revert merge + Alembic downgrade of T42 migrations; the RLS layer from T05 stays.

## Parallelism / conflicts
Parallel with **T06** (Dev 1, different modules) and Dev 2 Guardian work. Shares `memory/` with T05 — start only after T05 merges. Prototypes on `proto/backend-foundation` are not evidence (ADR-0021).
