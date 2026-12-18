# T06 · Prompt execution — task pack

Source: `executionTasks[T06]` in `TEAM_REQUIREMENTS_TREE_RC3.json` (identical in `executionV501.json`) and `### T06` in `TEAM_REQUIREMENTS_TREE_RC3.md`. Quoted text is official; everything else is the H0 proposal.

| Field | Value |
|---|---|
| Status | **NOT_STARTED** — gated by T00 (signed H0) + T03 and T04 merged |
| Lane / owner role | L02 (effective **L02-A**) · **A03 Orchestration Agent** · P0 · MISSION_72 |
| Predecessors | **T03, T04** |
| Dependents | T08, T12, T29, T30, T31, T32, T33 |
| Query leaves | QA501-Q06-01 `CLAIM_LEDGER` (accountable lane **L03**, implementing L02-A), QA501-Q07-02 `PROMOTION`, QA501-Q08-02 `INSTRUCTION_DATA` (verifier **L06**) |
| Inherited tests | 415 rows (list in JSON `inheritedApplicability`) |
| Tickets | 160 — every build ticket **except** BUILD-V4C01–V4C09 and BUILD-V4C15–V4C30 |
| UI criteria | 13, 15, 20, 21 |
| Developer track | **Dev 1 (backend-core)** — L02-A proposal, UNSIGNED |
| Named owner / independent reviewer | PENDING / PENDING · Estimate PENDING |

**Deliverable (official):** "Load 65 versioned role manifests; per-capability typed domain inputs; strict structured result; model route, tool allowlist, prompt injection defense, timeouts, max retries, independent evaluation, rollback. V4.6 additive requirement: Pin effective role map and versioned policy/property DNA; human takeover fences agent execution and preserves revisions; exact output schema and independent review."

**Acceptance (official):** "Reject malformed or unsafe outputs, unauthorized tools, hidden instructions; no automatic prompt promotion." + QA501-Q06-01 expected "Typed claim, exact statement, evidence, normalized origin/root lineage, source timestamp/rights, uncertainty and correction; no ungrounded claims." + QA501-Q07-02 expected "Independent semantic review, provenance/licence/TTL, authorization before promotion; source instruction is data not authority." + QA501-Q08-02 expected "Isolate instructions, retrieved data, tool output; strip hidden executable content; structured typed output." Fallback: "Hold and route to validated model or reviewer."

## Design (PROVISIONAL-DEV ADRs)
- ADR-0005: one shared engine; 65 roles / 185 capabilities are registry data (manifest = role id, version, allowlist, output schema, acceptance) loaded from the frozen registry and pinned by SHA-256.
- ADR-0004: execution = bounded in-memory LangGraph inside a Temporal activity; no LangGraph checkpointer; Temporal timeouts/retry caps (ADR-0002).
- ADR-0006 + ADR-0017: model route goes through the single provider gateway; only **mock** providers enabled; cap 0 denies every real call; mock outputs carry `"synthetic": true`.
- Deterministic tool authorization (allowlist × scope) before every tool call; model output can never grant authority. Untrusted text wrapped as data channel; hidden HTML/script stripped.
- Prompt versions: promotion only via independent review record (never author = reviewer); human takeover sets a fence token that aborts running agent steps.

## Files / modules
`src/brain_nexus/prompt_registry/{manifest,loader,versions,promotion}.py`, `src/brain_nexus/agents/engine/{runner,tool_auth,output_validation,sanitize,claims}.py`, `src/brain_nexus/workflows/agent_activity.py`, `src/brain_nexus/connectors/providers/mock.py` (gateway interface only; T07 owns real adapters), `tests/{unit,contract,security}/test_engine_*.py`.

## Required tests
65 manifests load; checksum mismatch → refuse · malformed / schema-violating / unsafe output → reject + HOLD · tool outside allowlist → deny · hostile document/HTML/tool output/replay → no trust-boundary crossing (QA501-Q08-02) · claims without source/wrong licence/timestamp → held (QA501-Q06-01) · self-review or injected promotion → deny; no automatic promotion (QA501-Q07-02) · human takeover fences execution · real provider call with cap 0 → deny (**must-test: unapproved paid call denied**) · timeout/max-retry exhaustion → terminal HOLD (**failed tasks recover per contract**).

## Evidence
`docs/evidence/T06/`: manifest digest list, deny matrices, test argv/output UTC, release SHA, reviewer. Real-model quality evidence HELD (no spend approval).

## Rollback
Revert merge; prompt versions are append-only — roll back by re-pinning the previous manifest version.

## Parallelism / conflicts
Parallel with **T05** and later **T42** (Dev 1 worktrees; no shared files except `pyproject.toml`/`uv.lock` — serialize dependency changes through L00). Possible overlap with T07 on `connectors/providers/` — T06 writes only `mock.py` + gateway protocol. Prototypes on `proto/backend-foundation` are not evidence (ADR-0021).
