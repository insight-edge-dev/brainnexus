# ADR-0016 · Canonical contract representation (resolves blocker B-25)

| Field | Value |
|---|---|
| Status | **PROPOSED** — awaiting L00 decision + named independent reviewer (both PENDING) |
| Task | T04 Canonical API contracts (lane L00, owner role A45) — must be decided before the T04 freeze |
| Blocker | B-25 (`docs/h0/BLOCKERS_REGISTER.csv`) |
| Machine view | `docs/spec_analysis/B25_contract_conflicts.csv` (one row per conflict) |
| Prior analysis | `docs/spec_analysis/batch_A_contracts_api.md`, `docs/tasks/T04_CANONICAL_API_CONTRACTS.md` |

Path abbreviations: `B/` = `reference/frozen_rc4/RC3_LOCKED_HANDOFF/RC2_LOCKED_HANDOFF/V501_LOCKED_BASELINE/`; `RC3T` = `reference/frozen_rc4/RC3_LOCKED_HANDOFF/RC3_CORRECTIVE_OVERLAY/requirements/TEAM_REQUIREMENTS_TREE_RC3.json`; `RC3O/` = `reference/frozen_rc4/RC3_LOCKED_HANDOFF/RC3_CORRECTIVE_OVERLAY/`; `v501` = `B/contracts/openapi-v501.json`; `legacy` = `B/contracts/openapi.json`; JSON pointers abbreviate `…/requestBody/content/application~1json/schema` as `…`. Lines = 1-based line in the file.

## 1. Context and precedence check

The T04 deliverable (`RC3T#/executionTasks[id=T04]/deliverable`, identical in `B/executionV501.json`) requires: *"Reconcile K01–K16 with machine types, snake_case canonical event, scoped identity, typed endpoints and errors. Generated schemas in contracts/. Freeze schema versions; adapters translate legacy camelCase at boundary only. … preserve older 24 API contracts as baseline."* Acceptance: *"Schema validation, request/response integration and version conflict tests; no incompatible silent migration."* plus leaves QA501-Q01-01, QA501-Q08-01.

Superseding sources checked:
- `reference/current_handoff/` — no contract-representation statement; `CLIENT_SCOPE_CONFIRMATION.md` L13: *"The pinned Client Studio deliverables, pricing, capability and rights contracts are unchanged."* (relevant to C-05).
- RC4 overlay — `RC4_CLOSURE_ADDENDUM.md` L1–2: *"RC4 corrective contract — extends, does not replace RC3 … Existing RC3 contracts, roles, approvals and production gates remain effective."* No representation rule changed; IR10-C (*"Numeric equivalent native time-window boundaries share the same canonical series"*) assumes numeric time boundaries in the offline reference.
- RC3 overlay — adds `RC3O/corrective_files/contracts/openapi-v502-rc3.json` (9 POST `/v502/*` ops; info.description *"Synthetic in-process only. Real spend 0. Legacy V501 schema unchanged."*). It repeats the v501 conventions (epoch `number`, 3-item `scope`, `generation` ≥1, snake_case) and declares **no** `security` block.
- RC3 tree (level 3): `contracts` = 24 entries K01–K24; only text sources for K01–K16. No `openapi`, `epoch`, `date-time` or `camelCase` rule beyond the T04 deliverable.

Result: **no higher-precedence source resolves B-25**; it is a genuine T04 design decision.

## 2. Decision principle (proposed)

Separate the **canonical model** (Pydantic v2 in `core/contracts`, generated JSON Schema + OpenAPI in `contracts/`, used by the DB, Temporal payloads, K01 events and every new endpoint) from **compatibility adapters** (`/v501`+`/v502` reference command parity, legacy 4.3.0 shapes, Studio receipt). Adapters live only at the boundary, convert one way into the canonical model, are strict (unknown/duplicate/mixed keys reject) and are parity-tested against the reference fixtures. This is the literal T04 instruction ("adapters translate legacy camelCase at boundary only") generalised to all four conflicts.

## 3. Conflicts, options, recommendation

### C-01..C-04 Timestamps: RFC 3339 `date-time` vs numeric epoch
Evidence:
- K01 text: `RC3T#/contracts[0]/fields/occurred_at` = *"UTC ISO 8601"* (same for `received_at`); K17–K24 `fields/occurred_at` = *"UTC timestamp"*.
- Machine K01: `legacy#/components/schemas/event/properties/occurred_at` (L3369) `{type: string, format: date-time}`; K17–K24 files (e.g. `B/contracts/K17-incident.schema.json` L36–38) all `date-time`; legacy `task.deadline`, `result.createdAt`, `approval.expiresAt` also `date-time`.
- v501: every time field is `{type: number, minimum: 0}` — `expires` (7 ops), `expires_at` (7), `observed_at` (3), `occurred_at` (2: `conversion` L1813, `meter` L2137), `published_at` (1); 16 of 52 ops affected. v502: `negative_conversion_correction` `record.occurred_at` number (L297).
- Unit is POSIX **seconds** (float): reference clock `clock=time.time` (`B/runtime/hardening_v49.py` L77, L109 `type(t) in (int,float) … t>=0`).
- Intra-V4.7 split: `B/contracts/delivery-event-v47.schema.json` L69 `observed_at` date-time vs `B/contracts/content-passport-v47.schema.json` L358 `expires_at` number.
- Studio receipt `B/schemas/client-selection-v501.schema.json` L22–24 `createdAt` pattern `^…T..:..:..\.[0-9]{3}Z$`; F04 (FINDING_CLOSURE_V501, per batch A): *"Canonical lowercase UUIDv4 and UTC milliseconds"*.

Options: (A) RFC 3339 UTC strings everywhere, adapters for epoch; (B) epoch numbers everywhere, re-type K01/K17–K24; (C) epoch integer milliseconds everywhere.
**Recommend A**: canonical wire = RFC 3339 UTC, `Z` suffix, exactly millisecond precision (`YYYY-MM-DDTHH:MM:SS.mmmZ`); Python `datetime` must be tz-aware UTC (naive rejects); DB `timestamptz`. Reasons: K01/K17–K24 text and all 8 shipped K schemas already say ISO/date-time (B breaks the byte-compatible K17–K24 port in the T04 plan); F04 + Studio already pin ms-Z; epoch-float seconds lose determinism (float). v501/v502 adapter accepts finite epoch seconds ≥0 and converts; rejects bool/NaN/inf.
Open: rounding rule for sub-ms epoch input (proposal: reject sub-ms rather than round, to keep hash/idempotency stable) — **L00 to confirm**.

### C-05, C-06 Field naming: snake_case vs camelCase
Evidence: T04 deliverable (above) mandates *"snake_case canonical event … adapters translate legacy camelCase at boundary only"*. camelCase survives in `legacy#/components/schemas/task|result|source|approval` (e.g. `taskId`, `tenantId`, `leaseFence`, `createdAt`, `expiresAt`), in legacy query params of `GET /tasks/{taskId}` (`tenantId` L662) — while `GET /assets/{id}` in the **same file** uses `tenant_id` (L1260) — and in the Studio receipt (`createdAt`). v501 (52 ops) and v502 (9 ops): zero camelCase keys (scripted scan). K01–K24 all snake_case. `B/runtime/contract_semantics.py` rejects mixed aliases (*"conflicting scope aliases"*, per batch A).
**Recommend**: snake_case for all canonical models, events, query params and generated TS types. Boundary adapter only for (i) legacy 4.3.0 camelCase schemas and (ii) the pinned Studio receipt (kept camelCase on its own wire because `CLIENT_SCOPE_CONFIRMATION.md` pins it unchanged). Any payload carrying both `x_y` and `xY` for one field rejects. Impact on /v501: none.

### C-07, C-08, C-09 Scope shapes
Evidence:
- v501: `scope` = array of exactly 3 strings (`minItems 3, maxItems 3`, e.g. `#/paths/~1v501~1h0/post/…/properties/scope`) in 44 ops, plus `source_scope`/`target_scope` in `intel_memory_grant`; order defined by `B/runtime/hardening_v49.py` L18–21 (`scope_key` *"exact tenant/brand/property required"*; `route_scope(r)=route_key(r)[:3]`). All 9 v502 ops use the same array.
- v501 `route` = object `{tenant, brand, property, platform, account, format}` (all required, `additionalProperties:false`) in 17 ops (e.g. `dispatch`).
- K01 text lists `tenant_id, niche_id, property_id` (no `brand_id`); machine `event` adds required nullable `brand_id` (legacy L3414, L3440).
- K17–K24: `tenant_id` *"Derived authenticated scope"*, `brand_id`, `property_id` (nullable in schema).
- Legacy REST: body `tenant_id/brand_id/property_id` (e.g. `/publications`), camelCase in `task`/`result`.
**Recommend**: one canonical `Scope {tenant_id, brand_id|null, property_id|null}` (+ `niche_id` where K01/K02 require it) with the invariant *property ⇒ brand* (reference: "`brand None but property set` invalid scope"); one canonical `Route {scope, platform, account_id, format}`. Positional arrays never appear in canonical models; the v501/v502 adapter maps `[t,b,p]` → `Scope` and `route` → `Route`. K01 keeps **required-nullable `brand_id`** (follow the machine schema; null only for explicit agency scope). Scope in any body is a *claim to be checked*, never authority: server derives tenant/brand/property from the authenticated principal and denies on mismatch (K01 invariant *"derive tenant from authenticated identity, never trust request field alone"*; QA501-Q01-01).

### C-10 `generation` minimum 0 vs 1
Evidence: v501 `configure` (L63), `approve` (L547), `dispatch` (L662) `generation {integer, minimum 0}`; 10 newer v501 records (`observation` L1494 …) and v502 `work_enroll` (L529) `minimum 1, maximum 9223372036854775807`; `delivery-event-v47` L51 `config_generation minimum 1`. Runtime semantics (`hardening_v49.py`): `configure` treats `generation` as the **expected current** value (L151 `(old[0] if old else 0)==generation, 'stale generation'`) and stores `generation+1`; `approve`/`dispatch` require equality with the stored value (L157 `row['gen']==generation, 'stale route'`), so 0 can never succeed there.
**Recommend**: canonical `generation: int, 1 ≤ g ≤ 2^63−1` (an established config generation). The compare-and-swap input of configure becomes `expected_generation: int ≥ 0` (0 = "no prior config"). Adapter maps v501 `configure.generation` → `expected_generation`; tightening approve/dispatch to ≥1 changes no accepted behaviour (0 already fails at runtime) — parity tests must prove this.

### C-11 K02–K16 have no machine schemas
Evidence: only K17–K24 schema files exist (`find reference -name '*.schema.json'`: 15 files, none K01–K16); K01 exists only as `legacy#/components/schemas/event`. `RC3T#/contracts[1..10]` (K02–K11) have `fields` as name→prose maps (e.g. K02 `version: "Integer"`, K06 `lease_until: "UTC"`); `contracts[11..15]` (K12–K16) have **no `fields`** — keys are `components/proposedDefaults`, `interfaces/open`, `views/visuals`, `matrix/fallback`, `platformMetrics`. K13 `open`: *"Engineering selects actual framework, schema language, database, queue and API conventions."*
**Recommend**: (1) K01–K11: author typed Pydantic models from the field lists; every type not stated in the source is recorded in a per-contract `TYPING_NOTES` table with status `PROPOSED` and reviewed by L00 (no silent invention). (2) K12, K14, K15, K16: typed **registry/config documents** (not events), versioned and loaded as data. (3) K13: realised by the canonical endpoint set + the 24-operation baseline (§4). (4) Version all as `contracts/VERSION` major 1 at freeze; breaking change ⇒ major bump (version-conflict test).

### C-13 Typed errors / acks (related to "typed endpoints and errors")
Evidence: v501 responses are description-only (`200/400/403/409`, e.g. L143–145 *"Offline command result, never production evidence"*); v502 only `200/409`; legacy `AckV41` (L5585, `record_id, status ∈ accepted|duplicate|held, trace_id, schema_version`) and `ErrorV41` (L5617, `code, message, trace_id, retryable`) on `200/400/401/403/404/409/429/503`.
**Recommend**: adopt AckV41/ErrorV41 field sets as canonical `Ack`/`Error` (snake_case already), add enumerated `code` (deny reasons for QA501-Q01-01 evidence); 404 also used for concealed scope (*"Not found or concealed scope"*).

### C-15 Minor: `version` typing
K02 `version` *"Integer"*; K03 *"Immutable version"*; K17–K24 `version` *"Contract/rate/policy version"* (string; reference fixture `'4.2'`); K01 `schema_version` *"Semantic version"*. **Recommend**: `schema_version` (semver string) on every envelope; domain `version` fields keep their per-contract type, documented in TYPING_NOTES.

## 4. Meaning of "preserve older 24 API contracts as baseline" (C-12)

Exact count (scripted over `legacy#/paths`, `info.version` = `4.3.0`, title *"Nexus V4 scoped internal API design"*, description *"Frozen internal design contracts, not deployed API"*): **24 operations = 17 POST + 7 GET**, on 24 distinct method/path pairs. `B/runtime/validate_contracts.py` L17–24 counts the operations of this file and asserts `count==24`.

| # | Op | operationId | Group |
|---|---|---|---|
| 1 | POST /tasks | submit_scoped_task | V4.1 core |
| 2 | POST /results | record_validated_result | V4.1 core |
| 3 | POST /events | ingest_authenticated_event (K01) | V4.1 core |
| 4 | POST /observations | register_permissioned_observation | V4.1 core |
| 5 | POST /approvals | record_independent_approval | V4.1 core |
| 6 | GET /tasks/{taskId} (+tenantId, brandId, propertyId) | read_authorized_task | V4.1 core |
| 7 | GET /health | service_health | V4.1 core |
| 8 | POST /opportunities | post_opportunities | K13 interface |
| 9 | POST /decisions/{id}/approval | post_decisions_id_approval | K13 interface |
| 10 | GET /assets/{id} (+tenant_id, brand_id, property_id) | get_assets_id | K13 interface |
| 11 | POST /publications | post_publications | K13 interface |
| 12 | GET /client/{property}/performance | get_client_property_performance | K13 interface |
| 13 | GET /observability | get_observability | K13 interface |
| 14 | GET /clients/{id}/brands | get_clients_id_brands | client/agency |
| 15 | GET /clients/{id}/portfolio | get_clients_id_portfolio | client/agency |
| 16 | POST /clients/{id}/grants | post_clients_id_grants | client/agency |
| 17 | POST /guardian/incidents | post_guardian_incidents | K17 |
| 18 | POST /guardian/resources | post_guardian_resources | K18 |
| 19 | POST /metering/events | post_metering_events | K19 |
| 20 | POST /credits/ledger-events | post_credits_ledger_events | K20 |
| 21 | POST /entitlements/events | post_entitlements_events | K21 |
| 22 | POST /client-grants/events | post_client_grants_events | K22 |
| 23 | POST /observability/scoped-metrics | post_observability_scoped_metrics | K23 |
| 24 | POST /release/evidence | post_release_evidence | K24 |

All 8 K13 interfaces (`RC3T#/contracts[12]/interfaces`) appear in this set (ops 1, 4, 8–13). None of the 24 paths exists in v501 or v502.

Competing reading: the K-registry also has 24 entries (`RC3T#/counts.contracts` = 24; QA501-Q10-02 expects *"…34 workflows,24 contracts,280 base tests … unchanged"*). But that registry is already protected by QA501-Q10-02 and is called "contracts", not "API contracts"; the sentence sits in the V4.7 clause about API/delivery contracts, and V4.7 postdates the 4.3.0 API. **Recommended interpretation**: "older 24 API contracts" = these 24 legacy 4.3.0 operations; K01–K24 registry preservation is a separate, already-mandated invariant.

What "preserve as baseline" should mean (recommend): every one of the 24 operations keeps (a) a mapped canonical model/command, (b) its security semantics (scoped identity, full-scope task lookup, 404 concealment, 409 idempotency/version conflict), and (c) a parity test validating the legacy schema fixtures through the boundary adapter. It does **not** mean exposing them as live routes: the T04 coding prompt (`RC3T#/executionTasks[id=T04]/codingPrompt`) says *"Only api_v501.handle … is the current offline reference; deny all earlier live command routes"*, and D50-08 (per batch A) *"deny older live command routes"*. Whether the canonical HTTP surface should be REST-shaped like 4.3.0 or command-shaped like v501 is open question Q2.

## 5. Impact summary

- **52 `/v501` POST ops (+9 `/v502`)**: wire shapes unchanged for reference parity; handled by one strict `reference_compat` adapter: epoch→RFC 3339 (16 v501 ops, 1 v502), scope array→`Scope` (45 v501 ops, 9 v502), `route`→`Route` (17 v501, 1 v502), configure `generation`→`expected_generation`. Parity test asserts the 52 (+9) operationIds and required fields. Typed `Error`/`Ack` responses are added on the canonical side only. v502's missing `security` block (C-14) is not inherited: canonical endpoints all require bearer auth.
- **K01 envelope**: snake_case; `event_id` UUID; `occurred_at`/`received_at` RFC 3339 ms-Z with `occurred_at ≤ received_at ≤ now`; required-nullable `brand_id`; `schema_version` semver; scope fields server-derived and checked; `status ∈ accepted|rejected|duplicate`.
- **K17–K24**: ported byte-compatible (already snake_case + date-time) — no change.
- **Legacy task/result/source/approval**: snake_case canonical; camelCase only via adapter.

## 6. Consequences

+ One representation for DB, Temporal payloads, events and UI types; no positional scope; deterministic timestamps.
− Adapter + parity test maintenance for v501/v502/legacy/Studio shapes; K02–K16 typing is real design work (estimate PENDING).
Rollback: ADR is pre-implementation; rejecting it before T04 merge costs nothing. After dependants merge, changes need a new contract major version (no silent migration).

## 7. Open questions for L00

1. Confirm "older 24 API contracts" = the 24 legacy 4.3.0 operations in §4 (not the K01–K24 registry).
2. Canonical HTTP style: REST-shaped (4.3.0/K13) for new endpoints, command-RPC (v501), or REST for reads + commands for side effects?
3. Confirm RFC 3339 ms-Z canonical time; sub-ms epoch input: reject (proposed) or round?
4. K01 `brand_id`: confirm required-nullable (machine schema) over the master field list that omits it; and `niche_id` requiredness (*"Required for niche work"*).
5. Who signs off the PROPOSED types for K02–K11 fields the spec leaves untyped, and are K12/K14/K15/K16 acceptable as registry documents rather than event schemas?
6. Is `expected_generation` acceptable as the canonical name for the configure CAS input?
7. Does the v502 supplement (no `security` block) need its own parity scope inside T04, or is it owned by the commercial tasks named in `RC3_CLOSURE_CONTRACT.md`?
8. Named independent reviewer for this ADR: PENDING.
