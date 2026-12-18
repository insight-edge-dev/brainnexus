# Batch F2 — Build tickets, capability acceptance and the 4 machine-indexed files

REF = `reference/frozen_rc4/`. **B** = `RC3_LOCKED_HANDOFF/RC2_LOCKED_HANDOFF/V501_LOCKED_BASELINE/`; **RC3T** = `RC3_LOCKED_HANDOFF/RC3_CORRECTIVE_OVERLAY/requirements/TEAM_REQUIREMENTS_TREE_RC3.json`. Nothing under `reference/` was modified or executed. JSON was walked read-only with `python -I` from a scratchpad script. This is read-only specification analysis, not gate evidence.

This batch completes the E1 gaps for `buildTicketsV501.json` and `capabilityAcceptanceV44.json`, reads the 4 current-authority `MACHINE_INDEXED` files, consolidates the C-01..C-24 contract-conflict matrix and proposes lane assignment for the 155 C/O tickets. F1 (master-spec chapters) and batches A–E are cited, not repeated. Precedence remains `current_handoff` > RC4 overlay > RC3 tree > V501.

## 0. Coverage summary

| File | Final status | Method |
|---|---|---|
| B/buildTicketsV501.json | READ_FULL | All 185 records walked. E1 structure/linkage verified again; all 155 C/O narrative fields (inputs, implementation, validation, metric, technology) read by aggregation and sample, with distinct-value and theme counts; all 30 V4C already read in E1. |
| B/capabilityAcceptanceV44.json | READ_FULL | All 185 rows walked. All distinct templates read; action/expected compared to buildTickets; scope compared to workflows; all 155 C/O `action`/`expected` covered by the comparison and distinct-value counts. |
| B/TEAM_QA_RESOLUTION_V501.json | READ_FULL | All 10 queries read in full (decision, owners, tasks, acceptance, status, RACI summary, leaves, productionState). |
| B/acceptanceApplicabilityV47.json | READ_FULL | All top-level keys read; all 574 rows counted and grouped; all 4 invariants and distinct field values read; roles/growth/delivery rows walked. |
| B/roleTriggersV48.json | READ_FULL | All 504 rows walked; fields, counts, templates and parity against buildTickets verified by script. |
| RC3T | READ_FULL | All 13 top-level sections walked. Counts, embedded registries, sources and hashes, trace index, UI register, query tree and prior blockers examined. |

Artifacts added by this batch: `docs/spec_analysis/C01_C24_CONTRACT_CONFLICTS.csv`, `docs/spec_analysis/F2_ticket_lane_proposal.csv`, `docs/spec_analysis/coverage/batch_F2.json`.

## 1. buildTicketsV501.json — 155-ticket narrative (closes E1 gap)

Corrected split of the 155 non-V4C tickets: **129 C-series (C001–C129) + 26 O-series (O01–O04, O27, O40, O41, O46, O47, O49–O65)**. E1 called the group "155 C/O"; the O-series are shared operating capabilities.

- Categories (155): Cross-platform 50; Shared operations 26; Google/Search 16; YouTube 13; Own Website/First-party 10; Instagram 9; WhatsApp Channels 9; Telegram 8; X 8; Facebook 6.
- Priority: P0 35, P1 85, P2 19, P3 16. P0 IDs: C017, C019, C030, C034, C035, C037, C038, C041, C042, C045, C046, C047, C048, C067, C068, C069, C074, C087, C102, C108, C109, C118, C120, C121, C123, C125, C126, O01, O02, O03, O04, O41, O46, O47, O54.
- Owners: all 65 roles appear. Workflows: 26 of 34 (W01–W26); W27–W34 appear only through V4C tickets. Dependencies: every one of the 155 has `dependency = [T04, T05, T06, T07, T08]` (same as E1); codingPrompt direct context adds T02, T03, T04, T05, T06, T07, T08, T42.
- `acceptance` (1 template): "Pass capability-specific validation and applicable independent P0 checks; record actual receipt/evidence. Tests linked by role are candidate tests; select exact applicability by workflow."
- `fallback` (1 template): "Use approved capability fallback; otherwise quarantine and escalate."
- `executionDependencyNote` (1 template): registry/DAG unchanged; resolve linked query leaves by exact private scope and signed evidence.
- `acceptanceEvidencePolicy`: one row per CA44 ID; candidate historical test links do not prove capability behavior; actual fixture, observed result, scope, adapter, release SHA and independent reviewer are required.
- Tests: 556 reference occurrences, 405 distinct. 155 are CA44 capability IDs; 250 distinct master test IDs (all 250 exist in the 280-row `test_execution_ledger.csv`; 0 unresolved). Median references per ticket: 2; known outliers C042 (80) and O64 (67) remain open from E1.
- Narrative types: **129 C rows use strings; 26 O rows use arrays** for `inputs`, `implementation`, `validation` and `metric` (U-01). Every C/O record has unique narrative text in each field (155 unique values per field), so there is no shared narrative template to quote.
- Technology: executionMode Hybrid 105 / "Local-first / authorized external input as needed" 50. `entitlement`, `hardware` and `status` are single templates across all 155:
  - entitlement: validate account/source rights, model weights, license, region, endpoint, permitted purpose and retention; no implied grant.
  - hardware: CORE for decision/state/validation; DATA for ingestion/analytics/local NLP; MEDIA for render/OCR/transcription; external GPU/provider only if benchmark requires.
  - status: "Recommended implementation; validate before activation".
  - Primary technology is 131 distinct combinations (OpenAI, GSC/Trends/DataForSEO, Meta Insights, FFmpeg, Promptfoo and others). For this project these are design candidates only; sandbox adapters stay mock/disabled per AGENTS.md and ADR-0017. Local component 150 distinct; fallback 120 distinct (mostly manual/human/unavailable); benchmark 155 unique.
- Implementation constraints extracted across the narrative (occurrence counts): permission/entitlement 150+, source lineage 195, independent review/gate 145, never fabricate 129, unavailable/metric gaps 138, manual/human fallback 97/54, rights/license/consent 31/10/12, hash/receipt binding 86/90, approval/hold 28/11, idempotency 4, freshness/stale 6/4. Representative constraints already encoded in rows: "If unsupported or permission absent, mark unavailable; never fabricate a zero or cross-platform equivalence" (C001 metric template family); "owner cannot waive independent compliance gate" (validation template); "No personal data exported without authorization" (C012 benchmark); "No guaranteed indexing" (Google search constraints); "No automatic posting of trending topics without permitted human publishing" (X); "Renderer cannot publish" (media chain, F1 §1).
- Applicable requirements: capability IDs C001–C129 and O-series; each ticket maps 1:1 to one capability, one owner role, one or more workflows and its CA44 acceptance row. The 155-ticket lane proposal is in §5 and `F2_ticket_lane_proposal.csv`.
- Carried E1 ticket anomalies still open (not re-analysed): BUILD-V4C28 omits T44/T45 references; BUILD-V4C17 has zero QA leaf candidates; V4C25/V4C26 P1 vs T44/T45 P0; C042/O64 test fan-out.

## 2. capabilityAcceptanceV44.json — 185 acceptance rows

- 185 rows: 159 string-valued rows (129 C + 30 V4C) and 26 O rows with list-valued `action`/`expected` (same U-01 schema split as buildTickets).
- Fields: `id` = `CA44-<capabilityId>`; `name` = ticket name + " — capability-specific acceptance" for all 185 (verified); `category`, `priority`, `owner`, `workflows` match buildTickets (verified in E1, rechecked); `scope` = `"; ".join(workflows)` for all 185.
- Templates: `setup` unique per capability because it interpolates `inputs`; `negative` is one template (missing/unauthorized input, stale version, invalid context, unsupported native metric → HELD/unavailable, no side effect or invented data, idempotent replay); `status` = `PENDING_IMPLEMENTATION`; `evidence` = "No actual fixture execution recorded. Independent staging acceptance required."
- `action` equals buildTickets `implementation` for all 185 rows.
- `expected` is a prefix of buildTickets `validation` for all 185 rows. For **77 C-series rows** it omits the trailing sentence " V4.7: exact format profile, component hash, required gate evidence and real native receipt where enabled." (U-02). For 108 rows it equals `validation`. The full acceptance text therefore is `buildTickets.validation`; CA44 `expected` alone weakens the V4.7 native-format/hash/receipt gate for those 77 rows.
- Acceptance criteria = capability-specific `validation` + applicable P0 independent checks + actual receipt/evidence. No synthetic or historical candidate link satisfies it.

## 3. Machine-indexed files (all 4 current-authority files read)

### 3.1 TEAM_QA_RESOLUTION_V501.json — 10 locked decisions

All 10 queries have `status = LOCKED_DECISION_PRIVATE_IMPLEMENTATION_REQUIRED` and `productionState = PENDING_PRIVATE_EVIDENCE`. 53 acceptance leaves in total.

| Query | Topic | Decision core | Owners | Tasks | Leaves |
|---|---|---|---|---|---|
| Q01 | Human approval | Autonomy inside explicit approved scope only; human approval for first live canary, new scope/vendor/cap/destination/access, regulated/high-risk claims, irreversible ops and production release; never waive policy/rights/independent QA. | L00/L02-A/L05/L06 | T04,T15,T19,T47,T50,T51 | 6 |
| Q02 | Brand intelligence | Six memory scopes + four classes; shared memory only approved public facts/niche patterns/generic SOPs/permitted anonymized learning; private brand/client data ACL-scoped and never implicitly copied; scope before query. | L02-A/L03/L05 | T03,T05,T16,T42 | 4 |
| Q03 | Content volume & controls | Client > brand > property > platform > format > tier; versioned pacing, limits, quality gates, calendar, manual override; proposal 7 WhatsApp + 3 YouTube (120 WA updates/mo, 60 Shorts + 8 long/mo per YT); no hard-coded five-brand limit; pacing never overrides compliance/quality/entitlement. | L04/L05 | T08,T12,T15,T16,T17,T44,T45 | 7 |
| Q04 | Developer accounts | Google/Meta account status UNKNOWN; inventory privately; no new account/spend; mock or manual fallback; WhatsApp Channels not assumed covered by Business messaging API. | L00/L01/L03 | T00,T07,T27 | 3 |
| Q05 | Self-hosted models & GPU | Permitted only after license/security/privacy/quality/throughput/isolation/cost benchmark; no GPU reservation/new server now; existing 12 GB for lightweight dev only; cloud GPU conditional on measured bottleneck, written cap and separate approval. | L00/L01/L02-A/L02-B/L04 | T01,T09,T13,T28,T46 | 5 |
| Q06 | Factual accuracy | A16 owns claim ledger; atomic claims, primary sources/independent corroboration, dates/geography/conflicts/calculations/lineage; correlated models are not independent sources; label uncertain, block unverifiable high-risk/financial, qualified human review for regulated content. | L02-A/L03/L04/L06 | T06,T07,T08,T12,T14 | 5 |
| Q07 | Memory poisoning | Raw ingestion quarantined; untrusted external/agent content; verify source/rights/claims/scope/PII/duplication and independent review before verified memory; version/TTL/origin/confidence/dependencies; revoke poison with correction/recall, no silent overwrite. | L01/L02-A/L03/L06 | T05,T06,T11,T14,T18,T42 | 6 |
| Q08 | Prompt injection | Separate instructions/data/tool output; sandbox parsers; strip executable/hidden content; block SSRF/secrets; read-only collectors; schema validate; server-side least-privilege tool auth with exact scope/approval; vault references only; detection is defense in depth, never authorization. | L00/L01/L02-A/L03/L06 | T04,T06,T07,T14,T27,T42 | 6 |
| Q09 | Independent auditor | Permanent charter; A44 independent risk/QA, A46 security, A37 performance, A52 evaluation, A64 agent evaluation, A41 compliance hold; L06 independent of builder; daily/hourly challenge; finder/verifier/approver separation; no self-approval. | L00/L01/L02-A/L06 | T14,T18,T19,T22,T47,T50,T51 | 7 |
| Q10 | Complete PRD | MASTER_PRD_V501 + Master Specification V501; 28 chapters, 65 roles, 185 capabilities/tickets, 34 workflows, 24 contracts, 280 original acceptance definitions, 52 tasks, 30 delivery profiles, 574 applicability rows; preserve every stable ID; actual private evidence required. | L00/L06 | T00,T01,T02,T49 | 4 |

RACI: each query records `actualNamedOwners` as PENDING for signed private H0; named owners must be distinct maker/verifier/release human.

### 3.2 acceptanceApplicabilityV47.json — 574 rows

- Edition 4.7.0; basis: V4.5 preserved 280 original + 185 capability acceptance definitions; 65 role identities; 24 V4.6 growth rows.
- 4 invariants: no row auto-passes/waives; first canary only enabled scoped routes; full certification never inherits canary results; every G46 growth row needs signed proof and core safety rows cannot be disabled.
- Breakdown: **574 = 465 acceptances (280 original = 250 T + 30 V4TEST; 185 capability = CA44-*) + 65 roles + 24 growth + 20 delivery**.
- Acceptances: all `canary_default = REVIEW_REQUIRED`, `full_certification = REQUIRED`, `actual_evidence = PENDING_PRIVATE`; 97 are `canary_core_gate = true`, 368 false. Priority: P0 225, P1 158, P2 40, P3 42. 405 acceptances share candidate tasks `[T04,T05,T06,T07,T08]` (250 T + 155 C/O CA44); the other 60 rows form 30 paired V4C sets. Phase_hint: PRE_CANARY_DEFAULT 449, POST_LAUNCH_ONLY 14, POST_CANARY_OBSERVATION 2.
- Roles: all 65 `REVIEW_REQUIRED`, `REQUIRED`, `PENDING_PRIVATE`.
- Growth (24): 17 P0 / 7 P1; 13 core gate true; `required_feature` = website 2, whatsapp_channels 4, google_seo 5, none 13. Candidate task sets vary by row (single row has the 8-task set T00,T14,T15,T19,T47,T49,T50,T51).
- Delivery (20): 14 P0 / 6 P1; all PRE_CANARY, REVIEW_REQUIRED/PENDING; 9 core gate true; 11 platform-specific rows (YouTube 3 with long_form/shorts/community+live, WhatsApp 2, website 2, X/Telegram/Instagram/Facebook 1 each) and 9 generic rows; each row has specific evidence text (hash-bound passport, render logs, replay/fencing, native receipt, etc.).
- Parity: deep-equal to RC3T `inheritedApplicability`; counts match `inheritedAcceptance = 574`.

### 3.3 roleTriggersV48.json — 504 role-capability-workflow mappings

- 504 rows = unique `(role, capability, workflow)` triples covering all 65 roles, 185 capabilities and 34 workflows; no duplicate triple. All `production_state = PENDING_PRIVATE`.
- Parity with buildTickets: 504/504 owner role, workflow membership, inputs, implementation and test list (`acceptance` field equals `tickets.tests`) match. No capability or workflow is missing.
- `owner_tasks`: 474 rows use `[T04,T05,T06,T07,T08]`; 30 rows use V4C task sets across 30 distinct sets (same candidate sets as the 30 V4C acceptance pairs).
- Templates: `trigger` = approved scoped `<workflow>` invocation requires `<capability name>`; upstream inputs and permissions verified; exact DNA lease acquired. `required_artifact` = independently reviewed execution artifact for `<capability>/<workflow>` binding task, lease, actual input/output digests, provider/manual evidence and release generation. `acceptance` = ticket test list.
- Requirement implication: each capability invocation needs a verified trigger (approved scope + permissions + lease), a reviewed artifact with digests/evidence, and ticket tests; production_state cannot be treated as passed.

### 3.4 TEAM_REQUIREMENTS_TREE_RC3.json — requirements, traceability, UI and blockers

- Release `5.0.2-RC3`; status `OFFLINE_REFERENCE_ONLY_PRIVATE_HOLD`; `noAuthorization = true`. Critical gate order: T19 → T47 → T50 → T51; T48 only after actual receipt and approved expansion.
- Counts (all matched): teamDecisions 10; teamLeaves 53; inheritedAcceptance 574; tasks 52; tickets 185; agents 65; capabilities 185; workflows 34; contracts 24; roleMappings 504; uiCriteria 46; traceRequirements 129; workflowStepOwners 191. The 627 figure in H0 docs = 574 inherited + 53 query leaves.
- Integrity: all 10 `sources` SHA-256 values match the standalone files. Embedded `teamDecisions`, `executionTasks`, `buildTickets`, `roleMappings`, `inheritedApplicability`, `teamQueryTree`, `agents`, `capabilities`, `workflows`, `contracts`, `uiRegister`, `correctedTraceability` and `priorBlockers` are deep-equal to their standalone sources.
- Corrected traceability: 129 requirement rows = 127 master chapter requirements + 2 supplemental rows (V44-TRACE-W11, V44-TRACE-W12); all `actualEvidence = PENDING_PRIVATE_APPLICABILITY`; closure rule requires both requirement and linked test expectations, a distinct named reviewer and no inference from local reference. `beforeAfter`: 12 chapters had empty declared capability links and 9 had empty workflow links; cross-index covers 185 capabilities (was 177); workflows 34→34; reverse test fields missing in baseline for R14–R28 and added for 127 in the separate index; W34 steps 1–6 mix A03/A44 raw owners; R28-01 distinct expected text preserved.
- UI register (`SYNAPSE_OS_ACCEPTANCE_REGISTER`): version 5.0.2-RC1, authority "V5.0.1 remains current engineering authority; additive handoff candidate only", `production_certified = false`; 46 criteria across 11 areas (Identity 5, Configuration 6, Intelligence 5, Operations 10, Performance 5, Governance 4, Guardian 3, Commercial 4, Delivery & release 1, Usability 2, Truth boundary 1). Dispositions: 9 "retain and regress", 37 "OPEN: implement or document explicit phase-specific deferral; independent evidence required". Required gates: T19, T47, T50, T51. Criteria link to tasks/K-contracts/queries; truth-boundary criterion 46 requires clear sample/demo labelling and no external execution.
- Prior blockers (`OPEN_BLOCKERS`, release label **5.0.2-RC2** — stale vs RC3 tree/RC4 current): 14 blockers, all `HOLD`:
  - P0: COV-02 (V44 W11/W12 → W14 native receipt authority), COV-03 (A44 owner/reviewer separation), PRIVATE-H0 (no private accounts/names/canary evidence).
  - P1: LIVE-01 (original site/TLS), PKG-05 (unsigned candidate/signature), RL03/COM-01 (cancel/settle atomic ledger), COM-02 (attempt/rate/currency lineage), RL06/RT04/RL09 (immutable observation freshness view), RL04/05-XR02 (negative correction authority), RL07 (PROMOTE cohort proof), RL08 (expiry scheduler/correction delivery), RT01-legacy-event (final canonical result binding), UI-46 (46-criterion product proof).
  - P2: LIVE-LINK-COVERAGE (unverified links). `scope_note`: suggested task links are references, not new authority; `no_live_or_paid_activation = true`.
- Task index (52): per task maps owner, dependencies, query leaves, ticket dependencies, inherited test acceptances/growth/delivery, role-capability mappings, UI criteria and `privateAcceptance = HOLD_PENDING_DISTINCT_SIGNED_H0_AND_ACTUAL_EVIDENCE`.

## 4. Contract-conflict matrix C-01..C-24

Machine view: `docs/spec_analysis/C01_C24_CONTRACT_CONFLICTS.csv` (one row per conflict; columns id, topic, source_a, value_a, source_b, value_b, recommended, requirement_ids, status, origin).

- C-01..C-15 are imported unchanged from `B25_contract_conflicts.csv` / ADR-0016 (timestamps, naming, scope/route shapes, generation minimum, K02–K16 typing, legacy 24 ops, errors/acks, security, version typing).
- C-16..C-24 are the proposals from batch E1 §9: string/array bounds; integer maxima; ID length; fence minimum; money units; hash case; open objects; task state machine; required-nullable style.
- All 24 rows are `PENDING_L00`. No choice is made by this analysis; L00 must confirm before the T04 freeze.

## 5. 155-ticket lane proposal

Reference has no lane field for the 155 C/O tickets (E1 §3). Proposal rule, deterministic and reviewable: map the ticket owner's department to the lane that owns that domain in `codingAgentsV501.json`:

| Lane | Owner departments | Tickets | Categories |
|---|---|---|---|
| L02-A core/runtime | Executive & Orchestration; Prompt Intelligence; Agent Factory; Infrastructure & Operations | 25 | Shared operations 23 + Cross-platform 2 (C035 asset naming, C045 account setup) |
| L03 data/API | Research & Data Intelligence; Growth & Content Strategy; Organic SEO & Authority; Performance & Experimentation; CTA & Conversion | 53 | Cross-platform 20; Google/Search 14; Own Website 10; YouTube 2; WhatsApp 2; X 2; Instagram 1; Facebook 1 |
| L04 content/media | Editorial & Knowledge; Creative & Media Production; Publishing & Distribution; Audience & Community; Compliance & Quality Assurance | 77 | Cross-platform 28; YouTube 11; Telegram 8; Instagram 8; WhatsApp 7; X 6; Facebook 5; Google/Search 2 |
| L05 dashboard/clients | none of the C/O owners | 0 | UI register criteria are L05/T44–T45 work, not capability tickets |
| L00 | none | 0 | — |

Full mapping with ticket IDs, capability IDs, owner roles, departments, workflows and rationale: `docs/spec_analysis/F2_ticket_lane_proposal.csv`. All rows carry `status = PROPOSAL_PENDING_L00`; this is not an authority change.

Known boundary cases for L00 to confirm: C035 (asset naming) and C045 (account/channel setup) follow their Infrastructure owner to L02-A although C045 overlaps L03 account/route entitlements; C046 (source permission registry), C102/C108 (publishing adapters), C109/C118 (platform compliance workflows) follow their owners to L04 although they overlap L03 adapters/entitlements; O27/O40/O41 are shared-operations capabilities assigned to L04/L03/L04 by owner department; cross-lane ownership of shared capabilities may need a support-role note instead of a single lane.

## 6. Coverage reconciliation against the 208-file inventory

Before F2: current authority (authority_level <= 4) 208 = 201 READ_FULL + 3 READ_PARTIAL + 4 MACHINE_INDEXED. After applying `coverage/batch_F2.json`:

- **Current authority 208 = 207 READ_FULL + 1 READ_PARTIAL (BRAIN_NEXUS_Master_Specification_V501.json) + 0 MACHINE_INDEXED.**
- All 4 current-authority MACHINE_INDEXED files are now READ_FULL: TEAM_QA_RESOLUTION_V501.json, acceptanceApplicabilityV47.json, roleTriggersV48.json, TEAM_REQUIREMENTS_TREE_RC3.json.
- The 3 remaining MACHINE_INDEXED rows are overlay history (SYNAPSE_OS_ACCEPTANCE_REGISTER.json, OPEN_BLOCKERS.json, TRACEABILITY_CORRECTION_INDEX.json), outside current authority; their content was verified deep-equal through RC3T but their standalone status is left unchanged.
- Whole inventory 489 = 209 READ_FULL + 1 READ_PARTIAL + 3 MACHINE_INDEXED + 276 NOT_REVIEWED.
- Master-spec gap remains as reported by E1 §11 / F1 intro: F1 covers chapters 1–28 only; narrative for 280 tests sampling, downloads (123), toolCatalog (42), referenceURLs (26), full workflow steps beyond W20/W23/W24, agent narrative beyond A03/A48 and v50Alignment bodies has no completed F2/previous output. Do not mark it READ_FULL without that work.

## 7. Unresolved requirements and conflicts

- **U-01 Narrative schema split:** 26 O-series rows store `inputs`/`implementation`/`validation`/`metric` as arrays; 129 C rows store strings. Affects both buildTicketsV501 and capabilityAcceptanceV44. Loaders/contracts must normalise or explicitly type both (L00/T04/T06).
- **U-02 CA44 expected truncation:** 77 C-series `capabilityAcceptanceV44.expected` values omit the V4.7 sentence (exact format profile, component hash, required gate evidence, real native receipt where enabled). Use buildTickets `validation` as the full acceptance criterion or fix CA44 (L00/T08/T12).
- **U-03 Lane ownership:** 155 C/O ticket lanes are absent in the reference; proposal is in §5 pending L00.
- **U-04 Contract representation:** C-01..C-24 all PENDING L00; ADR-0016 still lists its open questions (including C-12 legacy-24 meaning, C-24 style, HTTP style, sub-ms time). C-16..C-24 need an ADR/T04 decision record.
- **U-05 No actual evidence/authority:** all 574 applicability rows and 65 roles are PENDING_PRIVATE/REVIEW_REQUIRED; all 53 query leaves PENDING_PRIVATE_EVIDENCE; all 10 QA decisions locked; 37/46 UI criteria OPEN; 14/14 prior blockers HOLD; `noAuthorization = true`. No requirement here authorizes live/paid action or T00 completion.
- **U-06 Stale release label in priorBlockers:** OPEN_BLOCKERS says `5.0.2-RC2` while RC3T is `5.0.2-RC3` and current handoff is RC4; treat blocker links as references until mapped to current authority.
- **U-07 E1 ticket anomalies carried forward:** BUILD-V4C28 omits T44/T45 references; BUILD-V4C17 has zero QA leaf candidates; V4C25/V4C26 P1 vs T44/T45 P0; test fan-out outliers C042 (80 refs) and O64 (67 refs).
- **U-08 Constraints that must stay explicit in implementation:** per-capability permission/entitlement validation, no fabricated metrics (unavailable ≠ zero), source/freshness/rights lineage, hash/receipt binding, independent review and no owner waiver, manual/human fallback, idempotent replay, regulated/high-risk holds, and no live side effects in sandbox.
