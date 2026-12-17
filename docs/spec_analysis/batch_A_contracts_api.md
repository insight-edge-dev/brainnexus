# Batch A — Contracts, API and T01/T02/T04 inputs (read-only spec analysis)

REF = `reference/frozen_rc4/`. B = REF + `RC3_LOCKED_HANDOFF/RC2_LOCKED_HANDOFF/V501_LOCKED_BASELINE/`. All paths below are relative to REF. Nothing under `reference/` was modified or executed (Python was only run with `-I` from outside the reference, reading files as data).
Scope note: this batch is the V5.0.1 baseline (precedence level 4 in AGENTS.md). RC3/RC4 overlays (levels 2–3) were **not** read here and may supersede statements below.

## Coverage

Prefix `V501/` = `RC3_LOCKED_HANDOFF/RC2_LOCKED_HANDOFF/V501_LOCKED_BASELINE/`.

| path (relative to REF) | depth | purpose |
|---|---|---|
| V501/MASTER_PRD_V501.md | READ_FULL | V5.0.1 PRD: vision, scope, 8-step workflow, architecture/access, authority, volumes, gates T19→T47→T50→T51 |
| V501/START_HERE_V501.md | READ_FULL | Sole current entrypoint; 8-step start procedure, "No new spend · Private production HOLD" |
| V501/CURRENT_MANIFEST_V501.json | READ_FULL | Edition 5.0.1 manifest; status flags; SHA-256 of 69 new files; command `sh runtime/verify_v501.sh` |
| V501/CHANGE_CONTROL_V501.md | READ_FULL | Locked patch change control; authority chain manifest → START_HERE → registries |
| V501/RELEASE_VERIFICATION_V501.md | READ_FULL | SHA-256 + detached Ed25519 signature + out-of-band key pin procedure |
| V501/FOUNDER_DECISIONS_V501.json | READ_FULL | Decision register D50-01..D50-10 (LOCKED / PENDING_*) |
| V501/FINAL_AUDIT_V501.json | READ_FULL | Offline regression summary (638 py tests, 52 offline API ops), production HOLD reasons |
| V501/FINDING_CLOSURE_V501.json | READ_FULL | 21 findings F01–F21 with artifacts/acceptance; all `privateProduction: HOLD` |
| V501/FINDING_CLOSURE_V501.md | READ_FULL | Markdown mirror of F01–F21 (content identical) |
| V501/PROCUREMENT_MATRIX_V501.json | READ_FULL | 15 procurement items P01–P15, all `purchase_now: false` |
| V501/PROCUREMENT_MATRIX_V501.md | READ_FULL | Markdown of P01–P15 + preserved no-cost tool catalogue note |
| V501/PROCUREMENT_MEASUREMENT_V501.json | READ_FULL | Per-provider null actuals, required rate/usage fields, money statuses, estimates, X stress |
| V501/PROCUREMENT_MEASUREMENT_V501.md | READ_FULL | F14/F21 cost-reconciliation procedure before any purchase |
| V501/contracts/K17-incident.schema.json | READ_FULL | JSON Schema K17 incident event |
| V501/contracts/K18-resource-lifecycle.schema.json | READ_FULL | JSON Schema K18 resource lifecycle event |
| V501/contracts/K19-usage.schema.json | READ_FULL | JSON Schema K19 usage/meter event with valuation cross-field rules |
| V501/contracts/K20-credit-ledger.schema.json | READ_FULL | JSON Schema K20 credit ledger entry with kind-specific rules |
| V501/contracts/K21-entitlement.schema.json | READ_FULL | JSON Schema K21 entitlement/plan state |
| V501/contracts/K22-client-grant.schema.json | READ_FULL | JSON Schema K22 client grant |
| V501/contracts/K23-dashboard.schema.json | READ_FULL | JSON Schema K23 scoped dashboard metric |
| V501/contracts/K24-release.schema.json | READ_FULL | JSON Schema K24 release/gate evidence |
| V501/contracts/content-passport-v47.schema.json | READ_FULL | Content Passport (V4.7) — also the `packet` of `/v501/approve` |
| V501/contracts/delivery-event-v47.schema.json | READ_FULL | Delivery state event (V4.7) with `synthetic` flag |
| V501/contracts/openapi-v501.json | READ_PARTIAL | 185 KB / 5687 lines; read structurally: info, security, all 52 paths, operationIds, responses, every request schema's top-level fields, x-extensions; 16 inherited schemas dumped (some truncated at ~2.5 KB); rest cross-checked against generator source |
| V501/OPENAPI_V501.json | READ_PARTIAL | **Byte-identical** to contracts/openapi-v501.json (both SHA-256 `bf844ddd067678a7953ad97226055e6f40acc68c3389c02e5a96344a644db012`, 185 701 bytes; manifest lists same hash) — not separately read |
| V501/contracts/openapi-v48.json | READ_PARTIAL | Structural: V4.8 offline gateway, 16 POST `/v48/*` routes; diffed vs v49 |
| V501/contracts/openapi-v49.json | READ_PARTIAL | Structural: V4.9 offline command contract, same 16 routes under `/v49/*`; base for v501 generator |
| V501/contracts/openapi.json | READ_PARTIAL | Structural: "Nexus V4 scoped internal API design" 4.3.0, 24 REST ops, 17 component schemas (task, result, event=K01, source, approval, K17–K24, AckV41, ErrorV41, MetricV41, BrandV41) — those schemas read in full |
| V501/schemas/client-selection-v50.schema.json | READ_FULL | V5.0 Studio receipt (7×6 selections), superseded |
| V501/schemas/client-selection-v501.schema.json | READ_FULL | V5.0.1 exact Studio v4 receipt: UUIDv4 lowercase, UTC-ms timestamp, full typed estimate |
| V501/schemas/result.schema.json | READ_FULL | Agent result (camelCase) with lease fence/idempotency/worker/version fields |
| V501/schemas/task-v48.schema.json | READ_FULL | Agent task V4.8 = task.schema + required `workflowVersion` (sha256 hex) |
| V501/schemas/task.schema.json | READ_FULL | Agent task (pre-V4.8) |
| V501/codingAgentsV501.json | READ_PARTIAL | 11 entries (MASTER, L00–L06, L02-A/B/C); read all metadata + full MASTER, L00 and L02-A/B/C prompts; L01, L03–L06 prompt bodies not read (shared preamble identical) |
| V501/runtime/requirements-contracts.txt | READ_FULL | Pinned reference deps (jsonschema 4.26.0 …) |
| V501/runtime/api_v501.py | READ_FULL | Strict offline command router `handle()`; POST-only, schema-validated, 52 dispatch names |
| V501/runtime/generate_openapi_v501.py | READ_FULL | Generator deriving v501 OpenAPI from v49 + 36 new typed command schemas |
| V501/runtime/validate_contracts.py | READ_FULL | Legacy (V4.3–V4.5) schema/negative fixture checks against `contracts/openapi.json` |
| V501/runtime/contract_semantics.py | READ_FULL | V4.5 semantic contract boundary (AccessContext, per-contract authority checks) |
| V501/BRAIN_NEXUS_Master_Specification_V501.json | READ_PARTIAL | 4 MB; read top-level keys, full `contracts` array (K01–K24 incl. K12–K16 sub-objects), `implementationDefaults` DL01–DL06, T01/T02/T04 execution entries, chapter→K mapping |
| (extra, lookup only) V501/executionV501.json | READ_PARTIAL | Read T01/T02/T04 entries + task id/name/lane list; grep for K-IDs |
| (extra, lookup only) V501/buildTicketsV501.json | READ_PARTIAL | Grep for K-IDs only (none found) |
| (extra, lookup only) V501/TEAM_QUERY_TREE_V501.json | READ_PARTIAL | Looked up leaves QA501-Q01-01, -Q05-01, -Q08-01, -Q10-02, -Q10-03 only |
| (extra, lookup only) V501/runtime/verify_v501.sh | READ_FULL | 7 lines: runs `verify_v50.sh`, unittest `tests_v501`, `verify_release_v501.py` |

## Contracts K01–K24

Source: `V501/BRAIN_NEXUS_Master_Specification_V501.json` → `contracts` (24 entries). Machine JSON Schemas exist only for **K17–K24** (`V501/contracts/K*.schema.json`) and for **K01** (as `event` in legacy `V501/contracts/openapi.json` components, title "K01 canonical event"). K02–K16 have **no JSON Schema** in this batch.

Task references: explicit text references to K-IDs in `executionV501.json` exist **only in T04** ("Reconcile K01–K16 …"). `buildTicketsV501.json` contains no K-ID text. In the master spec, K-IDs appear in `chapters[].technicalContracts` (chapter parts listed below) and K19 in `mission72` M06. Lane/task mapping to K17–K24 below is by chapter theme only (marked "thematic").

### K01 — Canonical event envelope · Data contracts · P0
- Fields: event_id (UUID, globally unique), event_type (versioned enum e.g. `opportunity.verified`, `asset.approved`, `publication.confirmed`), schema_version (semver), tenant_id ("Required; enforced server-side"), niche_id, property_id ("absence only for explicit agency scopes"), task_id, correlation_id, causation_id ("nullable only at start"), actor_id, occurred_at, received_at (UTC ISO 8601), idempotency_key ("Unique per authorized side effect"), payload_ref ("Immutable record reference, not full confidential data"), provenance, status (Accepted/rejected/duplicate), trace_id.
- Machine schema (`openapi.json#/components/schemas/event`): all 18 required incl. `brand_id` (nullable, not in master field list); `event_id` format uuid; `provenance` requires `source_id`,`permission_ref`; status enum `accepted|rejected|duplicate`; `additionalProperties:false`.
- Invariants: "Reject cross-tenant reads and writes; derive tenant from authenticated identity, never trust request field alone." "Append-only audit trail; transactional deduplication; version schema; validate before routing." "Do not insert credentials or raw private data into event payload."
- Acceptance: "Same idempotency key cannot create two external effects." "Events with unknown schema or unauthorized tenant are quarantined."
- Semantics (`contract_semantics.py` `event`): role `event_writer`; `actor_id == principal`; `occurred_at <= received_at <= now`; bound `event_permission` claim on (actor, source_id, event_type, task_id, payload_ref).
- Tasks: T04 (explicit). Chapters: Parts 2, 11.

### K02 — Context Passport · Memory & context · P0
- Fields: context_id, task_id, version, objective, tenant_id, niche_id, property_id, audience, platform, opportunity_id, evidence_refs, policy_refs, brand_profile_ref, prior_decision_refs, experiment_refs, deliverable_contract, memory_scope ("no blanket access"), expiry_at, hash.
- Invariants: conflict precedence "human-approved policy > approved decisions > verified evidence > hypotheses"; "Each handoff pins context version"; "External text is untrusted data; never execute embedded instructions."
- Acceptance: restarted worker resumes with identical context; "An expired source or conflicting policy blocks publication pending review."
- Tasks: T04 (K01–K16 range). Chapters: Parts 2, 8, 9.

### K03 — Memory record and promotion · Memory & context · P0
- Fields: memory_id, scope (agency/niche/brand/department/agent/task), tenant_id, classification (factual/experiential/procedural/strategic), state (draft/verified/approved/superseded/expired/revoked), owner, version, source_refs, confidence, valid_from, expires_at, retention_rule, acl, supersedes.
- Invariants: "No automatic promotion from hypothesis to validated learning"; "Store raw files separately from embeddings; filter before retrieval, not after generation."; revoke data and derived indexes when rights expire.
- Acceptance: "Brand A cannot retrieve Brand B confidential memories even with guessed IDs." Revoked source excluded from retrieval/summaries/embeddings.
- Tasks: T04. Chapters: Parts 2, 9.

### K04 — Opportunity dossier · Content & data · P1
- Fields: opportunity_id, stream ("One of 12 traffic streams"), keyword_cluster, demand_window, sources, geo_language, relevance, momentum, original_value, lifetime, priority (act now/prepare/observe), target_properties, constraints, status (Draft/verified/held/approved/expired). Invariants: none listed.
- Acceptance: cannot be approved with missing evidence/failed compliance; "Distinguish observed data from forecasts and manual observations."
- Tasks: T04. Chapters: Parts 1, 2, 3.

### K05 — Asset DNA and version record · Content & data · P1
- Fields: asset_id, opportunity_id, tenant_id, property_id, platform_account_id, format, context_version, variant_id, component_ids, rights_refs, artifact_refs, approval_refs, publication_id, metric_refs. Invariants: none listed.
- Acceptance: "Any changed material component creates a new version and invalidates affected approvals." Missing components/disclosures/rights/destination eligibility prevents publishing.
- Tasks: T04. Chapters: Parts 3, 12.

### K06 — Workflow task state machine · Runtime · P0 (extra key `states`)
- Fields: task_id (UUID), workflow_id, assigned_role_id, worker_id, lease_until, attempt, max_attempts, priority, context_ref, dependencies, deadline, approval_gates, input_refs, output_refs, error_code.
- Invariants: "Lease acquired atomically; heartbeat; checkpoint before non-idempotent effects; reconcile unknown external response before retry." "No state jump around policy gates… Dead-letter after bounded retry"; "exponential backoff plus jitter… circuit breaker per connector."
- Acceptance: "Crash after provider accepts publish does not produce a duplicate post." "Expired lease returns recoverable work without two workers publishing."
- Defaults (DL02): "Lease 120s, heartbeat 30s, 3 attempts max, 2 discussion rounds".
- Tasks: T04. Chapters: Parts 3, 4, 7, 11.

### K07 — Decision and approval record · Governance · P0
- Fields: decision_id, scope, level (L1 specialist/L2 manager/L3 CEO council/L4 human), proposal, options, evidence_refs, rationale, risk_class (low/medium/high/regulated), required_approvals, approval_state, approved_by, approval_timestamp, expires_at, approved_version, action_result.
- Acceptance: "A high-risk publication cannot be completed by the agent who authored it alone." "Rejected and superseded decisions cannot execute."
- Machine analogue: legacy `approval` schema (camelCase; creatorId/reviewerId/approverId; decision APPROVED|HELD|REVOKED; APPROVED ⇒ evidenceIds minItems 1). Semantics require `len({creator,reviewer,approver})==3`.
- Tasks: T04. Chapters: Parts 3, 4, 6, 8, 10, 13.

### K08 — Native metric and attribution registry · Measurement · P0
- Fields: metric_id, platform, metric_name, unit, numerator_denominator, scope, observation_time, retrieved_at, value (number or null), status (reported/derived/estimated/unavailable/stale), permission, coverage, formula_version, confidence, source_ref, conversion_event_id.
- Invariants: "Unknown is null, never zero"; native views/followers "are not deduplicated unique people"; "Forecasts separate from verified outcomes … no financial calculations."
- Acceptance: unprovided metric appears unavailable with reason; duplicates cannot inflate verified conversions.
- Tasks: T04. Chapters: Parts 1, 5, 12.

### K09 — Agent and prompt version manifest · Self-evolution · P2
- Fields: role_id (Axx), passport_version, prompt_version, model_profile, tools_allowlist, memory_scope, input_schema, output_schema, evaluation_suite, approval_refs, rollout_state (Draft/shadow/canary/active/retired), last_known_good, worker_limits.
- Invariants: "Prompt changes cannot widen tool permissions or modify policy gates." New roles need approval before activation.
- Acceptance: regression can restore last known good while in-flight tasks retain pinned versions.
- Tasks: T04. Chapters: Parts 4, 6, 7, 8.

### K10 — Think Tank collaboration record · Collaboration · P2
- Fields: session_id, task_id, mode, context_version, participants, round_limit ("Default 1–2 review rounds"), time_limit, proposals, disagreements, synthesis, gate_status, closure (Proceed/hold/escalate), learning_refs.
- Acceptance: exhaustion "escalates unresolved material disagreement, never silently publishes"; final decision names accountable owner.
- Tasks: T04. Chapter: Part 10.

### K11 — Access and connector permission contract · Security · P0
- Fields: principal, tenant_id, property_id, role (Founder/team/client/worker), connector_id, permission_set (read/aggregate/process/publish/delete), ai_use_allowed ("Explicit true only after policy verification"), credential_ref ("Secrets vault reference only"), retention_rule, revocation_state.
- Invariants: "Least privilege, no plaintext credentials in prompts or browser payload; enforce authorization on server APIs, storage and retrieval." Client view read-only, no raw research/other brands/internal prompts. "No scraping/access restriction bypass".
- Acceptance: "Client cannot access founder endpoints or another tenant via direct URL or API." "Revoking credential halts new connector tasks".
- Tasks: T04. Chapters: Parts 1, 2, 4, 9, 11, 13–20 (most cited contract, 13 chapters).

### K12 — Runbook, infrastructure and recovery contract · Runtime · P0 (keys `components`, `proposedDefaults`; no fields)
- Components: API/control plane (durable DB, authenticated API, policy enforcement, event outbox); queue workers (leases, retries, dead letter); object storage (immutable assets, checksums, backups; "video rendering separated from core server"); search/retrieval ("permission-filtered … optional vector index"); monitoring; secrets ("scoped vault, rotation").
- Proposed defaults: "12 GB RAM prototype: fixed small concurrency, external inference, independent heavy-video worker"; test restore, RPO/RTO; pause connector on repeated rate limit; "Kill switches per tenant/platform/worker".
- Acceptance: restore into isolated env without duplicate external effects; load-test "seven-property / ten-channel proposed planning fixture".
- Tasks: T04. Chapters: Parts 7, 11, 13–20.

### K13 — API and interface boundaries · Runtime · P0 (keys `interfaces`, `open`)
- Purpose: "Illustrative logical interfaces, not mandated framework or deployed implementation." `open`: "Engineering selects actual framework, schema language, database, queue and API conventions."
- Interfaces: `POST /opportunities`, `POST /tasks` (idempotency key, context ref, role allowlist), `POST /decisions/{id}/approval`, `GET /assets/{id}`, `POST /publications` ("separate confirmation/reconciliation"), `POST /observations` ("null when unavailable"), `GET /client/{property}/performance`, `GET /observability`.
- Acceptance: "Validate request/response schemas; unauthorized calls fail without leaking existence or content." "Reject replayed approval and publication events."
- Tasks: T04. Chapters: Parts 11, 14–20.

### K14 — Dashboard telemetry and UX contract · Monitoring · P2 (keys `views`, `visuals`)
- Views founder/team/client; client "authenticated authorized property only … read-only unless contract explicitly permits actions". Visuals: synthetic playback "clearly labeled"; zoom path agency > niche > property > …; "Decision buttons execute only authenticated backend actions".
- Acceptance: "Disconnected connector marked stale/unavailable, never fake activity." "route switching is not authorization."
- Tasks: T04. Chapters: Parts 5, 11, 13.

### K15 — Source coverage, cadence and fallback matrix · Content & data · P0 (keys `matrix`, `fallback`)
- 10 sources (Google Trends, GSC, YouTube, Instagram/Facebook, WhatsApp Channels, Telegram, X, News/RSS, open industry data, owned first-party) with history/cadence/access targets — "neither entitlements nor refresh SLAs are guaranteed". Fallback: "Never claim manual/delayed data is real-time or bypass access controls."
- Acceptance: each connector registered with verified access; partial fields "explicitly marked, not zero or fabricated."
- Tasks: T04. Chapters: Parts 2, 15, 18.

### K16 — Platform-native metric availability registry · Measurement · P0 (key `platformMetrics`)
- 8 platforms (Google, YouTube, WhatsApp, Telegram, Instagram, Facebook, X, Own sites) native metrics + limits (e.g. WhatsApp: "No assumed impressions, clicks, follower identity or universal rank").
- Acceptance: "Each available metric carries definition, time window and status. Missing metric remains null."
- Tasks: T04 (explicit end of K01–K16 range). Chapter: Part 5.

### K17–K24 common envelope (master spec + all 8 JSON Schemas)
Master `fields` for K17–K24 are identical: event_id, tenant_id ("Derived authenticated scope"), brand_id, property_id, task_id, version, occurred_at, evidence_refs, status (Observed/estimated/reconciled/unknown/held), payload ("Typed domain fields in v4 contracts"). Common invariants: "No external side effects unless authorized", "Do not expose private commercial data or secrets publicly", "Unknown is not zero; preserve historical versions".
All 8 schemas: draft 2020-12, `additionalProperties:false`; common required base = `event_id, tenant_id, brand_id(null ok), property_id(null ok), task_id(null ok), version, occurred_at(date-time), evidence_refs[], status ∈ {observed, estimated, reconciled, unknown, held}`.
Legacy routes (openapi.json 4.3): K17 `POST /guardian/incidents`, K18 `POST /guardian/resources`, K19 `POST /metering/events`, K20 `POST /credits/ledger-events`, K21 `POST /entitlements/events`, K22 `POST /client-grants/events`, K23 `POST /observability/scoped-metrics`, K24 `POST /release/evidence`. **None of these routes exist in openapi-v501.json.**

### K17 — NEXUS Guardian & Business Continuity · V4 runtime · P0 (chapter Part 21; thematic: T20–T24, L01)
- Extra required: incident_id, asset_ref, error_class, severity ∈ {P0,P1,P2,P3}, owner_ref, state ∈ {open, acknowledged, recovering, resolved}, safe_action, ack_deadline (date-time).
- Semantics: role `guardian_writer`; `ack_deadline >= occurred_at`; payload-bound `incident_transition` claim; `resolved` requires `resolution_result=='PASS'` and independent `incident_reviewer`.
- Acceptance: "429 quota cannot retry; rate-limit honors Retry-After; ambiguous acceptance never duplicates." "Total primary outage still detected by independent watchdog"; "Recover from host loss without duplicate external effects … P0 if unverified."

### K18 — Digital Asset & Provider Lifecycle · P0 (Part 22; thematic: T25–T27)
- Extra required: resource_id, resource_type, owner_ref, last_verified_at (nullable), expiry_at (nullable), renewal_status ∈ {verified,pending,failed,unknown}, health ∈ {healthy,degraded,expired,unknown}.
- Semantics: `healthy` requires last_verified_at, future expiry_at and renewal_status `verified`; `expired` requires expiry_at ≤ now.
- Acceptance: "Expired asset blocked"; "unhealthy CTA destination blocks new publishing"; "Revoked/expired credentials halt lane; no privilege expansion; no silent model downgrade."

### K19 — Universal Usage Metering & Cost DNA · P0 (Part 23, mission72 M06; thematic: T29–T33, L02-B)
- Extra required: provider, model_or_tool, request_id, meter_line_id, attempt_id, agent_id, workflow_id, asset_id(null ok), platform, unit, quantity_microunits, native_currency, native_cost_microunits, inr_cost_micropaisa, rate_version, fx_ref (all nullable where noted), outcome ∈ {success,failed,retried,cancelled,unknown}, valuation ∈ {estimated,measured,reconciled,unknown}, provider_account_ref.
- Cross-field: measured/reconciled ⇒ non-null quantity/costs/rate_version/fx_ref, ISO-4217 `^[A-Z]{3}$` currency, evidence_refs ≥1 unique, status ∈ {observed,reconciled}, brand/property/task non-null; `status=reconciled ⇔ valuation=reconciled`; `valuation=unknown ⇒ inr_cost_micropaisa null`; `estimated ⇒ status estimated` + all amounts.
- Invariant (master): "Meter identity = tenant + provider + provider account ref + request + attempt + meter line; explicit identifiers required for production. Cached overlap must not be charged twice; corrections append separate records."
- Semantics: agent_id must match `A(0[1-9]|[1-5][0-9]|6[0-5])`, workflow_id `W(0[1-9]|[12][0-9]|3[0-4])`; amounts recomputed with half-up integer rational rate and FX (`(2*v*n+d)//(2*d)`) and must reconcile exactly.
- Acceptance: "Rate change never rewrites historical entries; missing quantity/rate/FX stays unknown." "sum allocated shares equals source total".

### K20 — NEXUS Credit Ledger & Pricing Engine · P0 (Part 24; thematic: T34–T37, L02-C)
- Extra required: entry_id, reservation_id(null ok), kind ∈ {grant,reserve,settle,release,adjustment,expiry}, delta_microcredits (int), price_version, idempotency_key, policy_version, approval_ref(null ok); optional reservation_microcredits ("Explicit hold/release quantity; posted wallet delta remains zero").
- Cross-field: reserve/settle/release ⇒ brand/property/task/reservation_id/approval_ref non-blank + evidence; settle ⇒ delta ≤ 0, status observed|reconciled; grant ⇒ delta ≥ 1 + approval; reserve/release ⇒ delta == 0 and reservation_microcredits required; reserve ⇒ reservation ≥ 1; adjustment/expiry ⇒ approval + evidence; expiry ⇒ delta ≤ 0.
- Semantics: role `billing_writer`; active policy_version; payload-bound `credit_approval` claim by independent `billing_approver`.
- Acceptance: "Concurrent tasks cannot overspend; cross-tenant reserve denied; duplicate reserve idempotent." "Duplicate settlement no second debit".

### K21 — Subscription & Entitlement Architecture · P0 (Part 25; thematic: T38–T40, post-launch)
- Extra required: plan_id, plan_version, state ∈ {draft,trial,active,grace,suspended,expired}, feature_ids, brand_limit, included_microcredits, valid_from, valid_until, payment_verification_ref(null ok), checkout_enabled (bool).
- Cross-field: active/grace ⇒ payment_verification_ref + evidence. Semantics: `checkout_enabled` requires `commercial_beta_verified`; payment_state settled|confirmed.
- Acceptance: "Unsigned/duplicate webhook rejected; pending payment cannot mint credit; replay safe."

### K22 — Multi-Tenant Self-Service SaaS Platform · P0 (Part 26; thematic: T41–T43, T17)
- Extra required: principal_ref, client_id, brand_ids (unique), property_ids (unique), role ∈ {viewer,analyst,approver,client_admin}, expires_at, future_brands, revoked; optional grant_approval_ref, authorized_admin_ref, future_policy_ref.
- Cross-field: not revoked ⇒ ≥1 brand or property selector + approval + admin + evidence; future_brands ⇒ future_policy_ref + admin + approval.
- Semantics: role `client_admin`; no self-grant (`admin != principal_ref`); property selector must be unambiguous across brands; revocation must match the active grant exactly.
- Acceptance: "Cross-client and subset direct API/export/SSE denied; revocation immediate".

### K23 — Multiverse Monitoring V4 · P0 (Part 27; thematic: T44–T45, L05)
- Extra required: view ∈ {founder,team,client,brand,guardian,commercial,qa}, metric_id, value (number|null), unit, availability ∈ {reported,derived,estimated,unavailable,stale,restricted}, observed_at (null ok), scope_ids.
- Cross-field: unavailable/restricted ⇒ value null; reported/derived ⇒ number + observed_at + evidence + status observed|reconciled; client/brand view ⇒ scope_ids ≥1; unknown/held status ⇒ value null + unavailable|restricted; estimated ⇒ status estimated.
- Semantics: client/brand views limited to `CLIENT_METRICS`; staleness re-checked at write clock.
- Acceptance: "Unknown metrics not green"; "Client not exposed supplier costs/other brands; aggregation scoped before fetch".

### K24 — Final Engineering Execution & Certification · P0 (Part 28; thematic: T19, T47, T50, T51)
- Extra required: release_sha, gate_id, test_ids, approver_ref(null ok), decision ∈ {held,go,no_go}, actual_stage ∈ {sandbox,staging,production}, rollback_ref(null ok); optional asset_hash (64-hex), approval_ref, spend_limit_ref.
- Cross-field: go ⇒ brand/property/approver/rollback non-null, release_sha 40 or 64 hex, evidence & test_ids ≥1, stage staging|production, status observed|reconciled; go+production ⇒ asset_hash, approval_ref, spend_limit_ref; **go+T51 ⇒ production; go+any other gate ⇒ staging.**
- Semantics: gate_id must be an execution task ID; T50 GO requires principal ∈ `human_approvers`; T51 production requires exactly one `human_release_go` (T50, staging) and one independent `production_receipt`, receipt observed after human GO; `spend_limit.max_microcredits > 0`; test set must equal required gate tests.
- Acceptance: "No live label on mock; signed go/no-go and eligible scoped rollout." "Every inherited decision mapped, no orphan IDs, no silent changes, rollback tested."

### Related V4.7 schemas (T04 "Freeze typed Content Passport … delivery state contract")
- `content-passport-v47.schema.json`: required route{tenant,brand,property,platform,account,format}, asset_id, version≥1, creator, brief_hash(64 lowercase hex), source_refs≥1, rights_refs≥1, components{path,sha256,size≥1,mime}≥1, metadata, cta (null or {url,destination_version,health_ref,approval_ref,relation}), qa with 7 mandatory gates (intelligence, editorial, visual, technical, platform, compliance, delivery_preflight) each `result: const "PASS"` + reviewer + evidence_ref + subject_hash, fingerprint, expires_at (number).
- `delivery-event-v47.schema.json`: route, intent_id, asset_hash, config_generation≥1, state ∈ {PREPARED, SENDING, PROCESSING, UNKNOWN, PARTIAL, PUBLISHED_UNVERIFIED, VERIFIED, HELD_CONFIG_CHANGE, ABSENT_VERIFIED, CORRECTION_HOLD}, observed_at, evidence_ref, provider_ids (unique), **synthetic (boolean, required)**.

## OpenAPI V501

File: `V501/contracts/openapi-v501.json` (identical bytes to `V501/OPENAPI_V501.json`). `openapi: 3.1.0`. info.title "Brain Nexus V5.0.1 strict offline command contract", version 5.0.1, description: "No HTTP server or production endpoint. V5.0.1 only. Bearer identity and secondary roles come from a trusted private fixture boundary, never caller JSON. Synthetic evidence does not authorize native publishing, provider calls, purchase or spend."

- **Security**: global `security: [{bearerAuth: []}]`; `components.securitySchemes.bearerAuth = {type: http, scheme: bearer}`. No per-op security overrides. No `servers`.
- **Shared schemas**: `components` contains **only** `securitySchemes` — no `components.schemas`, no `$ref`s; every request schema is inlined. K01–K24 are not present.
- **Error model**: every op has responses `200` "Offline command result, never production evidence", `400` "Invalid command", `403` "Scope, proof or role denied", `409` "Stale/replayed/conflicting action" — **description only, no response body schema**. No 401/404/429/503. (Legacy 4.3 `openapi.json` had `AckV41` {record_id, status accepted|duplicate|held, trace_id, schema_version} and `ErrorV41` {code, message, trace_id, retryable} across 200/400/401/403/404/409/429/503.)
- **Event schemas**: none in OpenAPI; delivery state lives in `delivery-event-v47.schema.json`; K-events in `contracts/K*.schema.json`.
- **Transport semantics** (`api_v501.py`): `handle(control, method, path, token, body, *, artifact_root, reviewer_token, worker_token, human_token)` — requires `ControlPlaneV501`; `method=='POST' and path in API['paths']` else "legacy/unknown transport denied"; non-empty token "server-authenticated principal required"; JSON must be finite, depth ≤64, ints within ±(2^63−1); validated with a strict validator where `integer` means `type(value) is int` (bool rejected); exceptions mapped to `Hold('invalid command/conflicting record; no retry without reconciliation')`.
- **Common building blocks** (generator): route = {tenant,brand,property,platform,account,format} strings 1..4096; `scope` = array of exactly 3 strings; `sha` = `^[a-f0-9]{64}$`; ids 1..128 chars; `generation` integer ≥1 in new records (≥0 in inherited configure/dispatch); all objects `additionalProperties:false`; timestamps are **numbers** (epoch), not date-time strings.

### Routes (52; all `POST`, operationId in parentheses)
Inherited from V4.9 (16): `/v501/configure` (configure) · `/v501/approve` (approve) · `/v501/dispatch` (dispatch) · `/v501/receipt` (receipt) · `/v501/resolve` (resolve) · `/v501/recall` (recall) · `/v501/hold` (hold) · `/v501/reference` (reference) · `/v501/upload` (upload) · `/v501/takeover` (takeover) · `/v501/handback` (handback) · `/v501/observation` (observation) · `/v501/conversion` (conversion) · `/v501/experiment` (experiment) · `/v501/meter` (meter) · `/v501/reference-review` (review_reference).
New in V5.0.1 (36): `/v501/acquire-task` (acquire_task) · `/v501/h0` (h0) · `/v501/stage-gate` (stage_gate) · `/v501/release-go` (release_go) · `/v501/incident-hold` (incident_hold) · `/v501/incident-reset` (incident_reset) · `/v501/egress-fixture` (egress_fixture) · `/v501/metric-enroll` (metric_enroll) · `/v501/destination-enroll` (destination_enroll) · `/v501/callback-enroll` (callback_enroll) · `/v501/journey-enroll` (journey_enroll) · `/v501/rate-enroll` (rate_enroll) · `/v501/work-enroll` (work_enroll) · `/v501/budget-enroll` (budget_enroll) · `/v501/usage-reserve` (usage_reserve) · `/v501/metric-history` (metric_history) · `/v501/conversion-count` (conversion_count) · `/v501/usage-history` (usage_history) · `/v501/intel-ingest` (intel_ingest) · `/v501/intel-source-review` (intel_source_review) · `/v501/intel-claim-submit` (intel_claim_submit) · `/v501/intel-claim-review` (intel_claim_review) · `/v501/intel-memory-submit` (intel_memory_submit) · `/v501/intel-memory-review` (intel_memory_review) · `/v501/intel-memory-grant` (intel_memory_grant) · `/v501/intel-memory-read` (intel_memory_read) · `/v501/intel-control-history` (intel_control_history) · `/v501/intel-tool-admission` (intel_tool_admission) · `/v501/intel-asset-stage` (intel_asset_stage) · `/v501/intel-asset-attest` (intel_asset_attest) · `/v501/intel-revoke` (intel_revoke) · `/v501/intel-incident-open` (intel_incident_open) · `/v501/intel-incident-remediate` (intel_incident_remediate) · `/v501/intel-incident-clear` (intel_incident_clear) · `/v501/intel-challenge` (intel_challenge) · `/v501/intel-benchmark` (intel_benchmark).
(observation/conversion/meter were regenerated with V5.0.1 `record` schemas that override the inherited ones.)

### Key request schemas
- configure: route, generation, config{mode ∈ off|manual|approve_first|authorized_automation, actions, policy, entitlement, rights, expires, interval, limit, window}.
- approve: packet (= Content Passport V4.7), generation, intent, expires, **task, fence (≥1), automatic** (added in V5.0.1).
- dispatch: route, generation, intent, automatic. receipt: route, intent, ordinal≥1, native_id, ref, observed_url(null ok). resolve: disposition ∈ ABSENT|WITHDRAWN.
- reference: body oneOf url{url,provenance} | file{sha256,scan_ref,provenance} | manual{text,provenance}; expected_revision (optimistic concurrency). upload: base64 maxLength 90 000 000.
- stage-gate: gate ∈ {T19, T47}, evidence_hash sha. release-go: intent, evidence_hash. h0: assignments{builder, qa, human}, expires.
- budget-enroll: synthetic_cap_micropaisa, proof_ref, **new_spend_cap_inr {const: 0}**.
- usage-reserve: id, route, generation, task, agent, workflow, asset(sha), worker, fence, provider, provider_account, request_id, meter_line, model, unit, rate_version, max_quantity≥1, proof_ref.
- meter: valuation ∈ unknown|estimated|reconciled; quantity/inr_micropaisa nullable ints; invoice_ref nullable.
- observation: metric ∈ 13 values (views, impressions, reach, followers, net_followers, engagements, clicks, conversions, expected_conversions, rank, ctr, engagement_rate, watch_time); unit ∈ count|signed_count|position|percent|seconds; availability ∈ reported|estimated|unavailable|restricted|stale; source_type ∈ native|first_party|search_observation|forecast|availability; rank context {query, region, device ∈ desktop|mobile|tablet|other, locale, surface}.
- conversion: kind ∈ click|conversion|reversal, consent_ref, journey, reverses(null ok).
- intel-ingest: base64 ≤349 528 chars, mime ∈ text/html|text/plain, metadata classification ∈ CLIENT_PRIVATE|AGENCY_PUBLIC|NICHE_PUBLIC, analysis_allowed, reuse_allowed. intel-claim-submit: kind ∈ FACT|NUMERIC|REGULATED, evidence 2..32 items, deterministic calculation sum|difference|product|ratio. intel-tool-admission: tool ∈ local_parse|local_verified_lookup|local_claim_check. intel-incident-open severity ∈ P0|P1. intel-benchmark: quality ppm, p95 latency, cost, RAM caps, dataset_hash, license_verified, privacy_verified, existing_authorized_resources.
- `x-private-server-only-preconditions`: approve [artifact_root, reviewer_token]; handback [worker_token]; h0 [owner identity]; incident-reset [reviewer_token]; intel-claim-review ["human_token for REGULATED claims"]; intel-incident-clear [human_token]; intel-memory-grant [owner identity, reviewer_token]. Generator: "Owner/proof setup is an isolated in-process fixture interface, never HTTP routes."

### Older OpenAPI files (superseded)
- `openapi.json` — 4.3.0 "Nexus V4 scoped internal API design": REST (`/tasks`, `/results`, `/events`, `/observations`, `/approvals`, `GET /tasks/{taskId}` with required tenantId/brandId/propertyId query, `/health`, `/opportunities`, `/decisions/{id}/approval`, `GET /assets/{id}`, `/publications`, `GET /client/{property}/performance`, `/observability`, `/clients/{id}/brands|portfolio|grants`, 8 K17–K24 routes) = 24 ops; securityScheme `serviceIdentity` ("Example scoped identity; production auth design/approval required"). Still read by `validate_contracts.py` and `contract_semantics.py`.
- `openapi-v48.json` — 4.8.0 "offline gateway contract", 16 POST `/v48/*`. `openapi-v49.json` — 4.9.0 "offline command contract", same 16 under `/v49/*`; v48→v49 changed configure, reference, observation, conversion, experiment, meter schemas. v49 is the generator input for v501.
- MASTER prompt: "deny older live command routes"; D50-08 "deny older live command routes".

### What T04 must implement (from this batch)
1. Typed machine schemas for K01–K16 (none exist for K02–K16) plus the existing K17–K24, generated into `contracts/`, frozen versions; "snake_case canonical event"; "adapters translate legacy camelCase at boundary only".
2. "typed endpoints and errors" — v501 has no error body schema; ErrorV41/AckV41 are the only typed error/ack models in the reference.
3. Task/result lookup with full tenant/brand/property scope + result fencing token; "globally unique opaque task IDs"; "API task ID is never an authorization token."
4. V4.6 typed growth policy/property/destination/content graph/packaging/website-builder/human takeover/feature-switch contracts, "denial by default". V4.7 Content Passport, native delivery profiles, delivery state contract; "preserve older 24 API contracts as baseline".
5. Acceptance: "Schema validation, request/response integration and version conflict tests; no incompatible silent migration." + leaves QA501-Q01-01 (AUTH_SCOPE) and QA501-Q08-01 (TOOL_AUTH).

## T01 / T02 / T04 specific requirements

All three: owner `A45`, lane `L00`, `launchRequired: true`, command `sh runtime/verify_v501.sh`, `v501Overlay.actualEvidenceState: "PENDING_PRIVATE"`, `independentVerifierLane: "L06"`, `noSpendNoLive: true` (source `V501/executionV501.json`, identical in `V501/BRAIN_NEXUS_Master_Specification_V501.json` `execution`).

### T01 Technology lock (dep T00)
- Deliverable: "Use existing compatible runtime first; default Python 3.12, FastAPI/Pydantic 2, PostgreSQL 16 + pgvector, durable Temporal or existing equivalent, Docker Compose, FFmpeg. Pin exact verified packages/image digests in private lockfiles; no unverified upgrades. OpenAI primary; benchmark offline; optional providers disabled."
- Acceptance: "Build on clean host with lockfile; generate SBOM; verify license and vulnerability review; compare existing stack with contract tests. Also execute applicable patch query leaves QA501-Q05-01, QA501-Q10-02 …"
- Fallback: "Keep existing compatible component or hold unsupported lane; never guess version." Prior reference (not executable): `python --version; docker version; ffmpeg -version`.
- QA501-Q05-01 (BENCHMARK_CRITERIA, accountable L01): "Held-out quality benchmark against accepted baseline; model/version/licence/privacy, task risk and sample threshold, measured resource and total cost." Deny on "wrong licence, below baseline, unsafe model".
- QA501-Q10-02 (REGISTRY_PIN): "28 chapters, 65 roles,185 capabilities and tickets,34 workflows,24 contracts,280 base tests and 574 inherited applicability rows unchanged; current patch acceptance leaves separate."
- DL01 (`implementationDefaults`): "Python 3.12 baseline, PostgreSQL 16+pgvector, FastAPI/Pydantic, existing compatible durable workflow engine preferred; Temporal candidate if none. Exact pins, hashes and licenses verified privately before deploy. No unverified current-version guarantees."
- `runtime/requirements-contracts.txt`: "Private CI must pin interpreter, wheel hashes, target OS/architecture and supply-chain attestations separately." Pins: `jsonschema==4.26.0`, `attrs==26.1.0`, `jsonschema-specifications==2025.9.1`, `referencing==0.37.0`, `rpds-py==2026.6.3`, `typing-extensions==4.16.0; python_version < "3.13"`.
- P12: "Existing durable workflow engine/Temporal is sole durable scheduler/state authority; no double orchestration or competing job ownership." P11 self-host first: "OTel, Prometheus, Grafana, Loki, Langfuse and separate watchdog". P10: "no GPU provision now". Preserved catalogue core: "PostgreSQL/pgvector, FastAPI/Pydantic, existing durable scheduler/Temporal, Valkey optional, FFmpeg/FFprobe, Pillow/ImageMagick, Faster Whisper, Polars/DuckDB/Parquet, RSS parsers, Playwright only when permitted, S3-compatible storage, OpenTelemetry/Prometheus/Grafana/Loki and test runners."
- START_HERE step 3: "Isolated Python environment: install runtime/requirements-contracts.txt and FFmpeg/FFprobe using authorized resources".

### T02 Repository and bootstrap (dep T00)
- Deliverable: "Create monorepo modules core, agents, prompt_registry, workflows, memory, connectors, media, publishing, analytics, web, infra, tests, config. Separate test/dev/prod; CI required checks and protected release branch. Do not commit secrets."
- Acceptance: "Clean checkout runs sandbox and tests; production deploy job blocked without evidence. Also execute applicable patch query leaves QA501-Q10-03 …" Fallback: "Use existing repository modules with manifest mapping." Prior reference: `python -m unittest discover -s tests -v`.
- QA501-Q10-03 (REPO_CURRENT): "Single current V5.0.1 entrypoint; archive prior authority; exact repository SHA, environment hashes, API contracts and negative tests." Procedure: "Clean extraction verification, no obsolete command headers or stale references; actual private repo setup commands recorded."
- L00 mission (codingAgentsV501): "Own contracts, scope and worktree assignment. Freeze version, merge order, CI and evidence. No conflicting edits." L00 prompt: "Freeze V5.0.1, record H0, named owners, roles, private account status, protocol, versioned config and change control; reconcile all overlay task IDs." MASTER: "Only integration lead merges, independent QA and human release owner authorize live."
- START_HERE step 1: "Extract into isolated docs directory in the existing private repo; don't overwrite actual code."

### T04 Canonical API contracts (dep T02)
- Deliverable (verbatim): "Reconcile K01–K16 with machine types, snake_case canonical event, scoped identity, typed endpoints and errors. Generated schemas in contracts/. Freeze schema versions; adapters translate legacy camelCase at boundary only. V4.3 result and task lookup must include full tenant/brand/property scope and result fencing token; no task-only lookup. Use globally unique opaque task IDs for all task/status/result/evidence/outbox links; bind authorization at every read and write to exact stored scope. API task ID is never an authorization token. V4.6 additive requirement: Add typed growth policy/property/destination/content graph/packaging/website-builder/human takeover and feature-switch contracts; enforce scoped decision/revision, receipts and denial by default. V4.7: Freeze typed Content Passport and native delivery profiles, exact account/format/action scope and delivery state contract; preserve older 24 API contracts as baseline."
- Acceptance: "Schema validation, request/response integration and version conflict tests; no incompatible silent migration." + QA501-Q01-01, QA501-Q08-01. Fallback: "Hold new provider until contract adapter passes."
- QA501-Q01-01 (AUTH_SCOPE): "Authorized exact tenant/property/account/action/asset/mode/generation policy and active rights can create an intent; missing/expired/foreign authority and fuzzy wildcards deny." Procedure: "Run authorized and altered route/asset/scope/generation/rights/expiry matrix; capture deny reasons and unchanged outbox."
- QA501-Q08-01 (TOOL_AUTH): "Schema and server authorization for tools, scope/rights/policy/mode/approval; source instructions cannot grant authority." Procedure: "Attempt publish, paid call, secret, scope or prompt mutation from hostile input; deny even model complies."
- Evidence required by every leaf: `source: PRIVATE_ACTUAL`, signedH0Assignment, exactScope, releaseSha, testCommandArgv, artifactPathAndSha256, namedDistinctVerifier, observedAtUTC; "syntheticEvidence": "REFERENCE_ONLY_NEVER_AUTHORIZES_PRODUCTION".

### Required negative tests demonstrated by the reference (models for T04 test suite)
From `validate_contracts.py` / `contract_semantics.py` / FINDING_CLOSURE:
- K24: go at T50 with production stage rejected; go with stage staging at T51 rejected; removing asset_hash/approval_ref/spend_limit_ref for production go rejected; null brand/property/approver/rollback, `release_sha:'not-sha'`, empty evidence/test_ids, stage sandbox, status unknown each rejected.
- K23: unavailable/restricted with numeric value rejected; empty evidence_refs, null observed_at for reported rejected; empty scope_ids for client view rejected; status unknown with value rejected.
- K19: reconciled with null quantity/cost/rate/fx, empty evidence, status unknown each rejected. K20: settle with positive delta, null reservation/task/brand/approval, empty evidence rejected; reserve without reservation_microcredits rejected. K22: future_brands without future_policy_ref rejected; empty selectors rejected.
- Result: missing brandId/propertyId/leaseFence/idempotencyKey rejected; `GET /tasks/{taskId}` must require tenantId+brandId+propertyId.
- F18: "Require key presence and strict type/canonical equality; bool/int and missing/null reject." F19: "Atomic same-ID hash compare/insert; concurrency conflict rejected." F03: "strict bounded 256 KiB input; reject oversized and malformed." F04: "Canonical lowercase UUIDv4 and UTC milliseconds".
- Semantic layer: payload ≤ 1 MiB, depth ≤ 64, ≤ 200 000 nodes, ints ≤ 2^63−1; conflicting camel/snake scope aliases rejected ("conflicting scope aliases"); `brand None but property set` invalid scope; future `occurred_at` rejected; timezone-aware clock required; GET with body rejected; undeclared query/path params rejected.

## Security constraints
- Identity: "Bearer identity and secondary roles come from a trusted private fixture boundary, never caller JSON." (openapi-v501 info). K01: "derive tenant from authenticated identity, never trust request field alone." contract_semantics: "AccessContext must be built from trusted server-side identity … Request shape is not proof of authority or outcome."
- Secondary principals (reviewer/worker/human tokens, artifact root) are out-of-band, never in the JSON envelope (`x-private-server-only-preconditions`).
- Separation of duties: approval requires three distinct creator/reviewer/approver; `independent()` forbids reviewer == principal; T50 GO only from verified `human_approvers`; L06-authored artifacts need "second independent reviewer"; "AI review never replaces …" (AGENTS) and "No agent can override policy, authorize itself or promote evidence from simulation to production" (PRD §6).
- Secrets: K11 "credential_ref: Secrets vault reference only"; "no plaintext credentials in prompts or browser payload"; PRD §4 "secrets in private vault, redaction, least privilege, scoped credentials, expiry and rotation"; T02 "Do not commit secrets."; RELEASE_VERIFICATION "Release-specific key, not production credential; no private signing material public."
- Spend: `approvedNewSpendCapInr: 0`; every provider `approvedCapInr: 0`, `purchaseNow: false`; budget-enroll `new_spend_cap_inr const 0`; "reservation before paid call"; "Zero budget until owner separately approves explicit cap; deny or HOLD when rate/entitlement/account/cap/consent expired, absent, changed or exceeded."
- Egress/SSRF/injection: PRD §6 "Quarantine external inputs; prompt injection untrusted data separation, read-only collectors, sanitized parsing, schema and server authorization, vault references, SSRF protection." F09 "Strict URL syntax; bounded resolver and redirect fixtures; real private proxy and DNS connection checks required." egress-fixture: hops ≤6 with resolved_ips/connected_ip, allowed_hosts ≤20. Source contract: remote methods require http(s) with hostname and no userinfo.
- Evidence/synthetic: delivery-event `synthetic` required; "Synthetic evidence does not authorize native publishing, provider calls, purchase or spend."; K24 "No live label on mock"; contract_semantics: release tests must be independent `release_test` claims bound to release_sha/gate/stage.
- Replay/idempotency: 409 "Stale/replayed/conflicting action"; K13 "Reject replayed approval and publication events."; F07 "Proof bound to exact asset/route/policy/generation/intent/mode; stale proof cannot authorize."; F06 "Atomic task/lease/holder/fence/intent binding; race and stale worker fail closed."
- Release provenance: "Detached Ed25519 signature and SHA-256; out-of-band fingerprint pin mandatory. Integrity alone is not provenance." (F20).
- Client isolation: "Client cannot access founder endpoints or another tenant via direct URL or API." "unauthorized calls fail without leaking existence or content" (legacy 404 "Not found or concealed scope").

## Architecture implications
- One durable authority: PRD §4 "existing durable workflow engine or Temporal as one authority"; P12 LangGraph only "for bounded agent workflows"; K12 components = control-plane API + DB + outbox, leased queue workers, object storage, permission-filtered retrieval, monitoring, vault; video rendering separated from core.
- Data: PostgreSQL/pgvector tenant-scoped; "SQLite tests are single-node reference" (PRD §4) — the reference runtime uses sqlite3; F19 "Durable private transaction mandatory".
- API shape: the current reference contract is a **command-RPC** (52 POST `/v501/<verb>`), not REST; legacy REST design (K13 interfaces, openapi.json 4.3) is "illustrative". T04 must decide/reconcile how K13 REST interfaces coexist with the v501 command set ("preserve older 24 API contracts as baseline").
- Scope model: tenant > brand > property (+ niche, role) and exact route `{tenant, brand, property, platform, account, format}` + `generation` + `intent`; PRD "Scope tenant/client > brand > property > niche > role; exact account/format/action route and generation."
- Money as integers: micro-units/micropaisa/microcredits, integer rational rates (numerator/denominator) with half-up rounding; `type(v) is int` strictness (bool excluded).
- Fencing: lease fence integers on approve/takeover/handback/acquire-task/work-enroll/usage-reserve; result requires leaseFence/workerId/manifest/context/workflowVersion matching current lease.
- Gate chain encoded in data: stage-gate only T19/T47; release-go separate (T50 human); K24 T51 ⇒ production. "T48 later".
- Reference runtime is offline only: "No HTTP listener or external effect … Do not expose this synthetic reference directly as public transport." (api_v501.py). D50-08: "Actual private transport, approval, queue and native adapter integration remain HOLD."
- Agent registry: role IDs `A01–A65` regex, workflows `W01–W34` regex enforced in K19 semantics and task/result schemas; task admission requires workflow ∈ role's capability workflows (`effectiveRoleCapabilitiesV45.json`).

## Conflicts / ambiguities / open questions
1. **K01–K16 have no machine schemas in V5.0.1.** T04: "Reconcile K01–K16 with machine types … Generated schemas in contracts/." Only K01 exists (legacy `openapi.json` `event`), K17–K24 as files. K12–K16 have `fields: null` (descriptive sub-objects only). Typing K02–K16 is net-new design work, not transcription.
2. **openapi-v501.json omits all K-contract routes and component schemas**; the K17–K24 REST routes exist only in legacy 4.3 `openapi.json`. Yet `runtime/contract_semantics.py` and `runtime/validate_contracts.py` load `contracts/openapi.json`, `BRAIN_NEXUS_Master_Specification_V47.json`, `execution.json`, `effectiveRoleCapabilitiesV45.json` — i.e. the "current" kit still depends on legacy files. Which OpenAPI is canonical for K17–K24 transport is unresolved.
3. **Error model**: T04 demands "typed endpoints and errors"; v501 responses are description-only (200/400/403/409); legacy had typed `ErrorV41`/`AckV41` with 401/404/429/503. Which to freeze is open.
4. **Naming convention**: T04 "snake_case canonical event … adapters translate legacy camelCase at boundary only", but `task`, `result`, `source`, `approval` schemas and the Studio receipt (`createdAt`, `pricingVersion`) are camelCase; semantics explicitly rejects mixing ("conflicting scope aliases").
5. **Timestamp representation**: K17–K24 and K01 use RFC 3339 `date-time` strings; v501 records use numeric epoch (`occurred_at`, `expires_at`, `observed_at` = number); Content Passport `expires_at` number; client-selection-v501 requires `YYYY-MM-DDTHH:MM:SS.mmmZ`. F04 says "UTC milliseconds". No single canonical time type.
6. **Scope encoding** differs: route object (6 keys) vs `scope` 3-element array vs `tenant_id/brand_id/property_id` fields vs camelCase `tenantId/brandId/propertyId`. K01 master field list has no brand_id; machine `event` adds nullable `brand_id`.
7. **Generation minimum**: inherited configure/dispatch `generation minimum 0`; new records `minimum 1`; delivery-event `config_generation minimum 1`.
8. **workflowVersion**: task-v48 requires `^[a-f0-9]{64}$`; result schema accepts any non-blank string (fixture uses `'w1'`). `task.schema.json` (no workflowVersion) and `task-v48` both present — which is current is not stated in this batch.
9. **Metric enums diverge**: K08 status {reported, derived, estimated, unavailable, stale}; K23 availability adds `restricted`; v501 observation availability {reported, estimated, unavailable, restricted, stale} (no `derived`); MetricV41 adds `observed`, `unknown`. K19 valuation includes `measured`, v501 meter valuation does not.
10. **Durable engine wording**: T01 "durable Temporal or existing equivalent"; DL01 "existing compatible durable workflow engine preferred; Temporal candidate if none"; PRD "existing durable workflow engine or Temporal as one authority". The project AGENTS.md states Temporal as sole authority (a repo decision, not this batch).
11. **"OpenAI primary"** (T01) vs PROCUREMENT P02 `CORE_AFTER_APPROVAL`, `approvedCapInr: 0` and P01 Claude `HOLD_PURCHASE` — "primary" is a design default only; no provider may be called.
12. **"Docker Compose"** named in T01 while K12/P13 say "Do not buy now" and actual server inventory is private; no image digests are given anywhere in the batch (must be produced privately: "Pin exact verified packages/image digests in private lockfiles").
13. **Reference pins**: `requirements-contracts.txt` pins `typing-extensions` only for `python_version < "3.13"` and states interpreter/wheel hashes must be pinned separately; no hash-locked lockfile is supplied. SBOM tooling is not specified ("generate SBOM").
14. **Monorepo modules** (T02) list 13 modules; no further layout (package names, test structure, CI provider, required-check names) is specified. "production deploy job blocked without evidence" — evidence form not defined beyond QA501 leaf evidence fields.
15. **Count of API contracts**: T04 "preserve older 24 API contracts as baseline" — ambiguous between the 24 K-contracts and the 24 legacy REST operations (validate_contracts asserts `count==24` operations). Manifest/audit report "current_offline_api_operations": 52.
16. **K22 schema**: `grant_approval_ref`, `authorized_admin_ref`, `future_policy_ref` typed `["string","null"]` with `minLength:1` — null allowed when revoked; validate_contracts fixture passes. Not a conflict, but T04 must keep the conditional requiredness.
17. **K24 gate semantics vs stage-gate route**: K24 allows `go` on any execution task ID as gate (staging), while `/v501/stage-gate` restricts gate to `T19|T47` and T50 is a separate `release-go`. T04 must reconcile the two representations.
18. **verify chain**: `runtime/verify_v501.sh` first runs `sh verify_v50.sh` and depends on `tests`, `tests_v49`, `tests_v501` on PYTHONPATH; CLAUDE.md notes it needs a POSIX host for a clean run. Running it is the official T01/T02/T04 "command" but it executes reference code — prohibited by this batch's rules; must be run only in an isolated copy per project policy.
19. **Precedence**: RC3 requirements tree / RC4 overlay were not in this batch; they may restate or override T01/T02/T04 text and OpenAPI authority. Check before freezing.
