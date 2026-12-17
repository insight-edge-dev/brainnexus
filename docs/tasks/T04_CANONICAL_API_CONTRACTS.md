# T04 · Canonical API contracts — task pack

Source: `executionTasks[T04]` (verified tree). Detailed contract inventory: `docs/spec_analysis/batch_A_contracts_api.md` (when complete).

| Field | Value |
|---|---|
| Lane / owner role | L00 · A45 |
| Dependencies | T02 (→ T00). Formal start after T02 merged |
| Dependents | T05, T06, T07, T14, T15, T29–T32, T34, T35, T37, T42 … (most of the system) — **freeze before parallel work** |
| Query leaves | QA501-Q01-01 `AUTH_SCOPE`, QA501-Q08-01 `TOOL_AUTH` (verifier L06) |
| Inherited tests | 400+ acceptance IDs list T04 as a candidate task (T001–T088, TA01–TA65, TR01-01…TR20-03, V4TEST10–23, CA44-C001…C129, CA44-O*, CA44-V4C*), growth G46-07, G46-09, delivery D47-01 |
| Tickets | 164 ticket dependencies |
| UI criterion | 04 |
| Owner / reviewer | PENDING (proposal: Developer 1 / Developer 2) |
| Estimate | PENDING — ASSUMPTION 10–16 h AI-assisted; largest H2–8 item |

**Deliverable (official, abridged quotes):** "Reconcile K01–K16 with machine types, snake_case canonical event, scoped identity, typed endpoints and errors. Generated schemas in contracts/. Freeze schema versions; adapters translate legacy camelCase at boundary only. V4.3 result and task lookup must include full tenant/brand/property scope and result fencing token; no task-only lookup. Use globally unique opaque task IDs … bind authorization at every read and write to exact stored scope. API task ID is never an authorization token. V4.6: … typed growth policy/property/destination/content graph/packaging/website-builder/human takeover and feature-switch contracts; enforce scoped decision/revision, receipts and denial by default. V4.7: Freeze typed Content Passport and native delivery profiles, exact account/format/action scope and delivery state contract; preserve older 24 API contracts as baseline."

**Acceptance (official):** "Schema validation, request/response integration and version conflict tests; no incompatible silent migration." + QA501-Q01-01 ("missing/expired/foreign authority and fuzzy wildcards deny"; capture deny reasons and **unchanged outbox**) + QA501-Q08-01 ("source instructions cannot grant authority… deny even model complies"). Fallback: "Hold new provider until contract adapter passes."

## Implementation plan
1. `src/brain_nexus/core/contracts/` (Pydantic v2 models = source of truth; T02 module `core`) → generated JSON Schema + OpenAPI in top-level `contracts/` (official: "Generated schemas in contracts/"); TS types generated into `web/src/contracts/`.
2. K01 canonical event envelope first (snake_case, tenant/niche/property/task/correlation/causation/actor, idempotency_key, payload_ref) — everything else references it.
3. Port K17–K24 JSON Schemas and content-passport-v47 / delivery-event-v47 **byte-compatible** (validate reference fixtures against new models).
4. Reconcile with the reference APIs (verified counts, batch A of the spec analysis):
   - `contracts/openapi-v501.json` (byte-identical to `OPENAPI_V501.json`, sha256 `bf844ddd…b012`): **52 paths, 52 operations, all POST** `/v501/<verb>` offline RPC commands; global bearerAuth; **no `components.schemas` and no typed error responses**. The parity test asserts the 52 operationIds and each request body's required fields; typed errors are net-new.
   - Legacy `contracts/openapi.json` 4.3.0: 24 REST operations + 17 component schemas (K01 `event`, task, result, K17–K24 …). This is the only place K17–K24 REST routes and a K01 schema exist; the official "preserve older 24 API contracts as baseline" most plausibly means these 24 operations (**interpretation PENDING L00 confirmation**).
   - Machine schemas exist only for K17–K24 (+K01 in legacy openapi). **K02–K16 typing is net-new work** derived from the Master Specification `contracts` array.
   - Representation conflicts to resolve in an ADR before freezing: date-time vs epoch integers, camelCase (V4 schemas, Studio receipt) vs snake_case (canonical event), differing scope shapes, `generation` minimum 0 vs 1. `/v501/stage-gate` accepts only T19|T47; `/v501/release-go` is T50.
5. Scoped identity types: `Scope(tenant_id, brand_id, property_id, account_id, route_id, generation:int, policy_revision)`; opaque ULID/UUIDv7 task IDs; result fencing token.
6. Feature-switch contract with **default deny**; website-builder switch exists and is OFF (website scope pending, B-12).
7. Error model: typed error codes, deny reasons enumerated (used by QA501-Q01-01 evidence).
8. camelCase→snake_case adapter at the boundary only.
9. Version freeze: `contracts/VERSION` + compatibility test that fails on breaking change without major bump.

## Required files
`src/brain_nexus/core/contracts/{envelope,scope,task,result,errors,passport,delivery,feature_switch,k17…k24}.py`, `contracts/generated/*.schema.json`, `contracts/openapi.json`, `web/src/contracts/*.ts` (generated), `tests/contract/test_reference_fixture_parity.py`, `tests/contract/test_openapi_parity.py`, `tests/contract/test_version_freeze.py`, `tests/security/test_auth_scope_matrix.py` (QA501-Q01-01), `tests/security/test_tool_auth_hostile_input.py` (QA501-Q08-01).

## Verification commands (proposed)
```
uv run python -m brain_nexus.contracts generate --check     # generated files up to date
uv run pytest tests/contract tests/security -q
```

## Tests (minimum)
Envelope required fields + snake_case · legacy camelCase accepted only via adapter · task lookup without full scope → deny · task ID as auth token → deny · foreign/expired/wildcard scope → deny with reason, outbox unchanged · hostile source text requesting publish/paid call/secret/scope change → deny · reference fixture parity (K17–K24, passport, delivery event) · OpenAPI parity (52 `/v501` POST operationIds + legacy 24 REST ops per item 4) · breaking change without version bump → fail.

## Evidence
`docs/evidence/T04/`: generated schema digests, parity reports, deny-matrix outputs, reviewer.

## Rollback
Contracts are versioned; revert the commit before any dependent task merges. After dependents merge, changes require a new contract version (no silent migration).
