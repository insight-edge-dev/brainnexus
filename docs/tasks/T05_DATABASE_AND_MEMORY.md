# T05 · Database and memory (forced RLS) — task pack

Source: `executionTasks[T05]` in `TEAM_REQUIREMENTS_TREE_RC3.json` (identical in `executionV501.json`) and `### T05` in `TEAM_REQUIREMENTS_TREE_RC3.md`. Quoted text is official; everything else is the H0 proposal.

| Field | Value |
|---|---|
| Status | **NOT_STARTED** — gated by T00 (signed H0) + T04 merged/frozen |
| Lane / owner role | L02 (effective **L02-A**) · **A45 Systems Operations Agent** · P0 · MISSION_72 |
| Predecessors | **T04** (→ T02 → T00) |
| Dependents (30) | T07 T09 T11 T13 T14 T15 T16 T17 T20 T21 T23–T35 T37–T43 (see `TASK_ALLOCATION.csv`) — freeze schema early |
| Query leaves | QA501-Q02-02 `MEMORY_SCOPES`, QA501-Q07-01 `QUARANTINE` (verifier **L06**) |
| Inherited tests | 450 rows (list in JSON `inheritedApplicability`) |
| Tickets | 177 — every build ticket **except** BUILD-V4C03, BUILD-V4C17, BUILD-V4C25–V4C30 (`TICKET_MAPPING.csv`) |
| UI criteria | 03, 15 |
| Developer track | **Dev 1 (backend-core)** — L02-A proposal, UNSIGNED |
| Named owner / independent reviewer | PENDING / PENDING · Estimate PENDING |

**Deliverable (official):** "PostgreSQL schema with client, brand, property, grant, task, receipt, event, memory, metric and approval tables. RLS forced; service identity from auth; per-brand memory by default. Include migration and index, retention, restore verification. V4.7: Durable atomic route generation, one-writer configuration/impacts, scope isolation; current publication authority binds exact passport hash and intent."

**Acceptance (official):** "Negative cross-brand and cross-tenant access, revocation, immutable artifact approvals, restore test." + QA501-Q02-02 expected "Six inherited scopes and four classes enforced on storage, retrieval, embedding/filter/index/cache, shared public/niche SOP only after verified promotion." (procedure: "Cross-client prompt, vector index, summaries and cache cannot leak raw/confidential memory; verified allowed shared artifact positive.") + QA501-Q07-01 expected "New external/raw/unknown source quarantined; verified store separate from DNA control history; explicit trust status and scope." (procedure: "Poisoned/revoked content cannot enter trusted index; permitted reviewed source positive.") Fallback: "Sandbox SQLite only for development; never expose it as production."

## Design (PROVISIONAL-DEV ADRs)
- ADR-0003: SQLAlchemy 2 + Alembic, reversible migrations; `ENABLE` **and** `FORCE ROW LEVEL SECURITY` on every scoped table; app role is not table owner and has no `BYPASSRLS`; claims set per transaction via `SET LOCAL app.tenant_id/brand_id/property_id` from the authenticated service identity (never from request body).
- PostgreSQL 16 + pgvector (T01 pins, ADR-0014 digests); embeddings and vector search filtered by the same RLS scope. Quarantine store physically separate from verified store (QA501-Q07-01).
- ADR-0016: `Scope {tenant_id, brand_id|null, property_id|null}` (+ `niche_id` where required; property ⇒ brand) and `Route {scope, platform, account_id, format}`; `generation` ≥1, configure uses `expected_generation` ≥0 as compare-and-swap (`UPDATE … WHERE generation = :expected`), single-writer config.
- Approvals/artifacts immutable (insert-only + trigger rejecting UPDATE/DELETE); publication authority row binds `passport_sha256` + intent.
- SQLite fallback **not used** for RLS tests (no RLS in SQLite); allowed only for non-scoped dev smoke.

## Files / modules
`src/brain_nexus/core/db/{session,claims,base}.py`, `src/brain_nexus/memory/{models,repository,quarantine,promotion,retention}.py`, `infra/migrations/` (Alembic env + versions), `infra/db/roles.sql`, `tools/db_restore_verify.py`, `tests/integration/db/`, `tests/security/test_rls_*.py`.

## Required tests
Cross-tenant and cross-brand read/write/vector search denied (**must-test: cross-brand memory access denied**) · RLS still enforced for table-owner-like path (FORCE) · missing claims → zero rows/deny · grant revocation removes access immediately · approval/artifact UPDATE/DELETE rejected · stale route generation write rejected · quarantined source absent from trusted index; reviewed source positive · migration up/down/up round-trip · backup → restore into fresh DB → row counts + checksums match · retention job deletes only expired rows.

## Evidence
`docs/evidence/T05/`: migration logs, `pg_class.relforcerowsecurity` dump, RLS deny matrix, restore-verify report with SHA-256, test argv/output UTC, release SHA, reviewer.

## Rollback
`alembic downgrade` to base (tested in CI); before dependents merge, revert the commit. After dependents, forward-fix migrations only.

## Parallelism / conflicts
Parallel with **T06** (Dev 1, second worktree: `prompt_registry/`, `agents/engine/`) and Dev 2 work (T22). T05 is the **only writer of `infra/migrations/versions/`** until merged; T42 and T03's PostgreSQL repository follow it. Prototype code on `proto/backend-foundation` is a starting point only, not evidence (ADR-0021).
