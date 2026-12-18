# T03 · Agent handoff protocol — task pack

Source: `executionTasks[T03]` in `TEAM_REQUIREMENTS_TREE_RC3.json` (identical in `executionV501.json`) and `### T03` in `TEAM_REQUIREMENTS_TREE_RC3.md`. Quoted text is official; everything else is the H0 proposal.

| Field | Value |
|---|---|
| Status | **NOT_STARTED** — formal start gated by T00 (signed H0) + T02 merged; draft/mock work only before that |
| Lane / owner role | L02 (effective **L02-A**) · **A03 Orchestration Agent** · P0 · MISSION_72 |
| Predecessors | **T02** (→ T00) |
| Dependents | T06, T09, T10, T20, T21, T23, T24 |
| Query leaf | QA501-Q02-01 `ACL_READ_WRITE` (implementing L02-A, verifier **L06**) |
| Inherited tests (9) | V4TEST01, V4TEST02, V4TEST04, V4TEST05, CA44-V4C01, CA44-V4C02, CA44-V4C04, CA44-V4C05, G46-11 |
| Tickets (4) | BUILD-V4C01, BUILD-V4C02, BUILD-V4C04, BUILD-V4C05 (all also depend on T05, T11 + one Guardian task — T03 supplies only the handoff part) |
| UI criteria | 20, 21 |
| Developer track | **Dev 1 (backend-core)** — L02-A proposal in `TEAM_ALLOCATION.csv`, UNSIGNED |
| Named owner / independent reviewer | PENDING / PENDING · Estimate PENDING |

**Deliverable (official):** "Pinned task envelope; receiver resolved from next workflow step and approved registry. Lease, acknowledgment, typed result, deadline, lineage, retry and terminal state. Every handoff carries correlation, scope and evidence. Use a globally unique opaque task ID across all tenant/brand/property/niche/role scopes, including outbox/results/evidence links. Preserve exact five-part DNA scope in durable task records and verify each lookup against authorized scope; reject duplicate task ID across scopes. Migrate with collision scan and HOLD on conflicting historical IDs. Require explicit capabilityId and versioned exact role-capability-workflow mapping."

**Acceptance (official):** "Unknown receiver, stale context and duplicate handoff fail safely; lease expiry recovered." + QA501-Q02-01 expected "Brand/client/property scoped identity on every read and write; no cross-tenant guess-ID or unauthorized copy." Procedure: "Distinct tenant A/B negative access; same authorized scope read/write positive; check all stores." Fallback: "Escalate to Orchestration Agent, never guess owner."

## Design (PROVISIONAL-DEV ADRs)
- ADR-0002: Temporal owns durability — lease = activity heartbeat timeout, deadline = schedule-to-close, retry = bounded RetryPolicy; **no separate lease scheduler** (no double orchestration). Handoff records are data written by activities.
- ADR-0005: receiver resolved deterministically from workflow step + the 504 `roleMappings` registry (role, capability, workflow); never from LLM output. Unknown receiver → HOLD + escalate to A03.
- ADR-0016: K01 envelope fields snake_case (`capability_id` internally; `capabilityId` only via boundary adapter); task ID = opaque UUIDv7/ULID, never an auth token.
- **Open conflict (PENDING L00):** the official "five-part DNA scope" (tenant/brand/property/niche/role) is wider than the ADR-0016 canonical `Scope {tenant_id, brand_id|null, property_id|null}` (+ `niche_id` only where K01/K02 require it) — no role, niche optional. Durable task records must store the five-part scope as well until ADR-0016 is amended.
- Durable task records need PostgreSQL tables, but T05 (schema) comes after T03 — ship a repository protocol + in-memory impl now; the PostgreSQL table is added by/after T05.
- Duplicate handoff: unique key on (task_id) globally + idempotency_key; replay returns stored result, never re-executes.

## Files / modules
`src/brain_nexus/agents/handoff/{envelope,resolver,lease,lineage,errors}.py`, `src/brain_nexus/workflows/handoff_activity.py`, `src/brain_nexus/agents/handoff/repository.py` (protocol + in-memory impl; PostgreSQL impl lands with T05), `tools/task_id_collision_scan.py`, `tests/{unit,contract,security}/test_handoff_*.py`. Envelope types are imported from T04 `core/contracts` (draft until frozen).

## Required tests
Unknown receiver → HOLD/escalate · stale context (old generation/policy revision) → reject · duplicate handoff → single execution (**must-test: duplicate execution never double-publishes**) · lease expiry → recovered by Temporal retry, terminal state recorded · missing `capability_id` / unmapped role-capability-workflow → reject · task lookup with foreign/missing scope → deny (**unauthorized actor denied**) · same task ID in two scopes → reject · collision scan HOLDs on conflicting IDs · QA501-Q02-01 tenant A/B matrix across all stores (positive same-scope read/write).

## Evidence
`docs/evidence/T03/`: test argv + output with UTC, collision-scan report, QA501-Q02-01 matrix, release SHA, reviewer. Synthetic fixtures are `"synthetic": true` and cannot close the leaf.

## Rollback
Revert the T03 merge; no persisted data before T05. After T05, handoff tables roll back by Alembic downgrade.

## Parallelism / conflicts
Runs in parallel with **T04** (Dev 1, separate worktree, `core/contracts`) and **T22** (Dev 2, `analytics/watchdog`). Conflict risk: T03 imports the K01 envelope that T04 owns — rebase on T04 freeze before REVIEW_PENDING. Sandbox prototypes on `proto/backend-foundation` (`prototypes/backend`) may seed code but are **not evidence** (ADR-0021).
