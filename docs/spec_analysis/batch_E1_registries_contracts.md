# Batch E1 — Registries and contracts: completing the READ_PARTIAL reviews (read-only spec analysis)

REF = `reference/frozen_rc4/`. **B** = `RC3_LOCKED_HANDOFF/RC2_LOCKED_HANDOFF/V501_LOCKED_BASELINE/` (relative to REF).
Nothing under `reference/` was modified or executed. The Python scripts were stored in the session scratchpad, run with `python -I`, and took the reference paths as arguments. The JSON was walked as data.
This batch **extends** batch A (contracts/API/T01–T02–T04), batch B (runtime), batch C (client/pricing) and ADR-0016 / `B25_contract_conflicts.csv` (C-01..C-15). Findings already in those documents are not repeated here.
Precedence note: everything in this batch is V5.0.1 (level 4). The RC3 tree and RC4 overlay (levels 2–3) may override any item below.

## 0. Coverage summary

| File (B/…) | Final status | Method |
|---|---|---|
| AI_CODING_AGENT_PROMPTS_V501.md | READ_FULL | 104 lines. The header was read. Each of the 11 `##` sections was checked by script to contain the matching `codingAgentsV501.json` prompt verbatim. Nothing else is in the file. |
| codingAgentsV501.json | READ_FULL | All 11 entries. MASTER, L00 and L02 were covered in batch A. This batch adds the L01, L03, L04, L05 and L06 lane text and the L02-A/B/C bodies. The shared preamble (1,315 chars) and the inherited block were proven identical across lanes. |
| executionV501.json | READ_FULL | Every field of all 52 records was walked. Deliverable and acceptance were read for all 52 tasks. `codingPrompt` was verified to be a template made of prefix, record fields and one of 2 tails. All 33 `productionInstruction` variants were enumerated. The DAG, overlay and lane parity were checked. |
| buildTicketsV501.json | READ_PARTIAL | All 185 records were walked for structure, IDs, dependencies, workflows, tests, prompt-to-field parity, templates and QA candidates. The 30 V4C tickets were read in full. |
| capabilityAcceptanceV44.json | READ_PARTIAL | All 185 rows were walked. Every templated field was read. name, owner, category, priority, workflows and action were proven identical to buildTickets. `expected` was proven to be a prefix of ticket `validation`. |
| BRAIN_NEXUS_Master_Specification_V501.json | READ_PARTIAL | All 46 top-level sections were walked. 26 embedded sections were proven equal to standalone files (§6.1). Read in full: meta, v501Alignment, v50Alignment keys, sources, roadmap, servers, decisions, clientAccess, sandboxEvidence, implementationDefaults, Parts 4/8/9/11/13/19/20-critical-path, workflows W20/W23/W24 and the agents A03/A48. |
| OPENAPI_V501.json | READ_FULL | **Byte-identical** to contracts/openapi-v501.json (SHA-256 `bf844ddd…db012` for both). |
| contracts/openapi-v501.json | READ_FULL | All 52 operation schemas were recursively flattened and every leaf constraint was examined (§4). info, security, responses and x-extensions were read. |
| contracts/openapi-v48.json | READ_FULL | Complete recursive diff v48→v49 over all 16 ops. info, security and responses were read. |
| contracts/openapi-v49.json | READ_FULL | Complete recursive diff v49→v501 over the 16 inherited ops. Content that did not change was examined through the v501 flatten. |
| contracts/openapi.json | READ_FULL | All 24 ops were walked: params, inline bodies, GET 200 schemas and descriptions. The 17 components were read in batch A. K17–K24 match the contract files except for `$schema`/`title`. |
| TEAM_QUERY_TREE_V501.json | READ_FULL | All 10 queries were read in full, including RACI. All 53 leaves were walked. For all 53, `expected` and `acceptanceProcedure` appear verbatim in TEAM_QUERY_TREE_V501.md (already READ_FULL). Leaf→task→lane was cross-checked against execution. |
| CLIENT_STUDIO_PRICING_CONTRACT_V501.json | READ_FULL | All 4 estimates were recomputed and every arithmetic identity holds. All 890 tool-item rows are derived verbatim from `toolDefinitions`. Every choice row matches the `platforms` tier text. terms, platforms and toolDefinitions were read in full. |

Registry counts actually found: **52 tasks** (44 `launchRequired`, 8 post-launch), **185 tickets** = 185 capabilities (C001–C129, 26 O-IDs, V4C01–V4C30), **65 agents**, **34 workflows** (W01–W34), **24 contracts**, **280 tests**, **28 chapters / 127 chapter requirements / 41 open decisions**, **11 coding-agent entries**, **53 QA501 leaves / 10 queries**, **52 v501 ops** (16 inherited + 36 new), **24 legacy 4.3.0 ops**, **16 v48 / 16 v49 ops**.

## 1. Restrictions on work before / at T00 (exact quotes)

No requirement found forbids *repository/sandbox engineering* before T00. Every restriction found limits **side effects, spend and evidence**:
- executionV501 `$[T00].fallback`: "Start sandbox without credentials; do not enable live side effects."
- executionV501 `sandboxStart` (51 of 52 tasks): "Draft/mock work can begin with no live credentials; follow sandbox planner, stub only authorized side effects." For T49: "Draft and rollback design start at H0; live completion requires all actual private migration and decision-closure evidence."
- Master `v501Alignment.decisions[D50-02]` "Development may start now" (LOCKED): "No new paid purchase, top-up, usage, trial, external publication or production recruitment. Use mock adapters, synthetic fixtures and existing authorized resources under no-incremental-spend policy."
- Master `mission72[M00]` "H0–2 · Start and assign" (dependency "T00, T49"), gate: "No external action; blocked credential does not stop sandbox."
- Master Part 20 "Critical path": "Do not start side effects before applicable gates pass. If external permissions unavailable, use approved manual fallback or keep blocked lane off."
- codingAgents L02 mission: "If three capacity slots are unavailable, report H72 schedule risk at T00; sandbox mock work may continue while actual interfaces wait."
- codingAgents L00 lane supplement: "Freeze V5.0.1, record H0, named owners, roles, private account status, protocol, versioned config and change control; reconcile all overlay task IDs."
- TEAM_QUERY_TREE `isolationPolicy`: "H0 only requires assignments; later stages require actual signed observations."
- Ordering constraints that apply early: L01 "Start watchdog before modules." T42 "Enforce tenant/brand isolation before any connector/portal". L02-A "Freeze shared interfaces before B/C integrations". T14 "Freeze test harness and mocks before content". M06 (H2–8): "Freeze K19 envelope now; T29 implementation after T06."

## 2. executionV501.json — per-task detail (T00–T06, T42, T49)

Common to all 52 tasks:
- `command` is always `sh runtime/verify_v501.sh`; `cwd` is "extracted execution kit root".
- `v50Overlay.executionDefault` is always `OFFLINE_FIRST_NO_NEW_SPEND_NO_LIVE`.
- `v501Overlay` is always {currentAuthority 5.0.1, noSpendNoLive true, actualEvidenceState `PENDING_PRIVATE`}.
- `independentVerifierLane` is `L06` for 46 tasks. It is `L06_SECOND_INDEPENDENT_REVIEWER` for the six L06-authored tasks (T14, T19, T47, T48, T50, T51).
- `v501Overlay.effectiveLane` equals `sublaneId ?? laneId` for every task.
- Each `codingPrompt` restates the prompt's "Effective V5.0.1 dependencies", and that list matches `dependency` for all 52 tasks.
- The DAG is acyclic (topological order starts T00, T01, T02, T49, T03, T04, T22, T05…).
- No launch-required task depends on a post-launch task.
- Each of the 53 QA leaves is linked to exactly one task.
- Phases in the prompts: MISSION_72 for 44 tasks, POST_LAUNCH_COMMERCIAL_REQUIRED for 7 (T38–T41, T43, T46, T48) and POST_LAUNCH for 1 (T18).

| Task | Lane / owner | Deps → dependents | Deliverable essentials (verbatim fragments) | Acceptance + QA leaves | Fallback |
|---|---|---|---|---|---|
| T00 Private readiness intake | L00 / A45 | none → T01, T02, T22, T49 | "Record named engineering leads L00–L06 and L02-A/B/C, actual independent reviewers and separate release owner, repository, three actual server specs, account entitlements, exact client-approved property/channel configurations (seven properties are proposal only; at least one eligible canary if individually verified; otherwise all HELD)… record task owner, real private CI command, evidence path, capacity/ETA and blocker. No placeholder evidence." | "Validate V4.3 nested scoped records, owner independence, dates, watchdog failure domain and at least one authorized canary." Leaves: QA501-Q04-01 ACCOUNT_INVENTORY ("absent account stays HELD, never infer approval from URL") and QA501-Q10-01 H0_ACTUAL ("map 52 tasks, 44 required, 8 postlaunch; actual owner/independent reviewer, CI argv/cwd, artifact, capacity and blockers") | Start sandbox without credentials |
| T01 Technology lock | L00 / A45 | T00 → T13 | (batch A) | Leaves: QA501-Q05-01 BENCHMARK_CRITERIA and QA501-Q10-02 REGISTRY_PIN ("28 chapters, 65 roles, 185 capabilities and tickets, 34 workflows, 24 contracts, 280 base tests and 574 inherited applicability rows unchanged") | "never guess version" |
| T02 Repository and bootstrap | L00 / A45 | T00 → T03, T04, T13, T22 | (batch A) | Leaf QA501-Q10-03 REPO_CURRENT: "Single current V5.0.1 entrypoint; archive prior authority; exact repository SHA, environment hashes, API contracts and negative tests" | "Use existing repository modules with manifest mapping." |
| T03 Agent handoff protocol | **L02-A** / A03 | **T02 only** (not T04) → T06, T09, T10, T20, T21, T23, T24 | "Pinned task envelope; receiver resolved from next workflow step and approved registry. Lease, acknowledgment, typed result, deadline, lineage, retry and terminal state… globally unique opaque task ID… Preserve exact five-part DNA scope… reject duplicate task ID across scopes. Migrate with collision scan and HOLD on conflicting historical IDs. Require explicit capabilityId and versioned exact role-capability-workflow mapping." | "Unknown receiver, stale context and duplicate handoff fail safely; lease expiry recovered." Leaf QA501-Q02-01 ACL_READ_WRITE | "Escalate to Orchestration Agent, never guess owner." |
| T04 Canonical API contracts | L00 / A45 | T02 → 14 tasks | (batch A / ADR-0016) | Leaves: QA501-Q01-01 AUTH_SCOPE ("missing/expired/foreign authority and fuzzy wildcards deny… unchanged outbox") and QA501-Q08-01 TOOL_AUTH ("Attempt publish, paid call, secret, scope or prompt mutation from hostile input; deny even model complies") | "Hold new provider until contract adapter passes." |
| T05 Database and memory | L02-A / A45 | T04 → 30 tasks | "PostgreSQL schema with client, brand, property, grant, task, receipt, event, memory, metric and approval tables. RLS forced; service identity from auth; per-brand memory by default. Include migration and index, retention, restore verification. V4.7: Durable atomic route generation, one-writer configuration/impacts, scope isolation; current publication authority binds exact passport hash and intent." | "Negative cross-brand and cross-tenant access, revocation, immutable artifact approvals, restore test." Leaves: QA501-Q02-02 MEMORY_SCOPES ("six inherited scopes and four classes enforced on storage, retrieval, embedding/filter/index/cache") and QA501-Q07-01 QUARANTINE ("verified store separate from DNA control history") | "Sandbox SQLite only for development; never expose it as production." Prior ref: `psql -v ON_ERROR_STOP=1 -f infra/schema.sql` |
| T06 Prompt execution | L02-A / A03 | T03, T04 → T08, T12, T29–T33 | "Load 65 versioned role manifests; per-capability typed domain inputs; strict structured result; model route, tool allowlist, prompt injection defense, timeouts, max retries, independent evaluation, rollback… human takeover fences agent execution and preserves revisions" | "Reject malformed or unsafe outputs, unauthorized tools, hidden instructions; no automatic prompt promotion." Leaves: QA501-Q06-01 CLAIM_LEDGER, QA501-Q07-02 PROMOTION ("Owner self-review… deny") and QA501-Q08-02 INSTRUCTION_DATA | "Hold and route to validated model or reviewer." |
| T42 Tenant isolation & fairness | L02-A / A46 | T04, T05 → T07, T17, T19, T37, T44, T45, T47 | "Enforce tenant/brand isolation before any connector/portal; test cross-client, revoked grants and background jobs; expand fairness later." | "Cross-client and subset direct API/export/SSE denied; revocation immediate; one client exhaustion does not halt others." Leaves: QA501-Q02-04 REVOKE_RECALL, QA501-Q07-06 REVOKE_SCOPE and QA501-Q08-06 CROSS_SCOPE ("Adversarial tenant IDs, embeddings/cache hits, prior permission and prompt replay blocked") | Hold affected lane |
| T49 Decision closure & migration | L00 / **A03** | T00 → T47 | "Start decision closure at H0; freeze defaults and record owner of missing inputs. Migration and rollback proof are due before T47; preserve stable IDs." | "Every inherited decision mapped, no orphan IDs, no silent changes, rollback tested." Leaf QA501-Q10-04 RELEASE_INTEGRITY | Hold affected lane |

`hardening` (T03, T05, T06, T09, T10, T11, T42): "Mandatory strict Agent DNA admission, versioned scoped memory, worker-bound claim and checkpoint; no generic legacy fixture execution. Dynamic expansion held until verified and approved."

Other numeric defaults found in tasks outside the focus set (sandbox values, to be tuned):
- T10: "lease 120s, heartbeat 30s… max 3 attempts with backoff; debate 2 rounds then escalate". DL02 repeats these.
- T22: "Provision independent watchdog at H2… Register and prepare H2–8, install and verify H8–18".
- T29: "Freeze envelope H2–8; implement after T06 H8–18".
- T28: RAM>80%, disk>75%.
- T24: RPO 15m/RTO 2h "only after measured drill".
- T35: "at least 100 races".

`releasePrerequisite` (T08, T09, T12, T15, T16): "Mandatory Mission 72 dependency despite P1 label; do not skip."

## 3. buildTicketsV501.json — ticket → task → lane

- 185 tickets, with `id == "BUILD-" + capabilityId` for every one. Owners cover all 65 roles.
- 14 categories: Cross-platform 50; Shared operations 26 (O01–O04, O27, O40, O41, O46, O47, O49–O65); Google/Search 16; YouTube 13; Own Website 10; Instagram, WhatsApp, Guardian and Commercial 9 each; Telegram and X 8 each; Facebook, SaaS and Monitoring & release 6 each.
- All 34 workflows are referenced. All 465 distinct test IDs resolve; they are drawn from 280 master tests plus 185 CA44 IDs.
- **No lane field.** For each ticket, the codingPrompt was verified to equal its record fields: "Effective V5.0.1 execution references" equals `dependency`, and the prompt also adds a "Direct dependency context" list.
- **155 C/O tickets** have `dependency = [T04, T05, T06, T07, T08]` and context `T02, T03, T04, T05, T06, T07, T08, T42`. Their lane is therefore **not determined by the spec**. They are consumed by T07 (L03, connectors) and T08 (L04, content SOPs: "Build W05–W15 with task records, 185 capability implementation tickets"). → **L00 decision needed (PENDING)**: assign each C/O ticket to L03, L04 or another lane, e.g. by owner role or workflow.
- **30 V4C tickets map 1:1 to a task**, given as the last item of `dependency`. Lane follows from that task:

| Tickets | Task(s) | Lane |
|---|---|---|
| V4C01–V4C09 | T20–T28 | L01 |
| V4C10–V4C14 | T29–T33 | L02-B |
| V4C15–V4C18 | T34–T37 | L02-C |
| V4C19–V4C21 | T38–T40 (post-launch) | L02-C |
| V4C22 | T41 | L05 |
| V4C23 | T42 | L02-A |
| V4C24 | T43 | L05 |
| V4C25, V4C26 | T44, T45 | L05 |
| V4C27 | T46 | L02-B |
| V4C28 | T47 | L06 |
| V4C29 | T48 | L06 |
| V4C30 | T49 | L00 |

  In every case the ticket's acceptance text equals the task's acceptance and the ticket owner equals the task owner.
- **No ticket maps to T00–T06** except through the generic T04–T08 references. T00–T06 are pure task work with no capability ticket.

Templates:
- 155 tickets share the same `acceptance` and `fallback`. The other 30 use "Authorized fallback or hold".
- `technology.entitlement`, `hardware` and `status` have 2 variants each. All 185 share one `executionDependencyNote`.
- `acceptanceEvidencePolicy` is a single template per CA44 ID: "Candidate historical test links do not prove capability behavior."
- `v501Overlay.linkedQueryAcceptanceCandidates`: the 155 C/O tickets all carry the same 12 leaves (Q01-01, Q02-02, Q03-01, Q04-02, Q06-01..03, Q07-01, Q07-02, Q08-01..03). In total 40 distinct leaves are used.

Anomalies:
- **BUILD-V4C28** omits `T44` and `T45` from its references, although executionV501 T47 depends on both. T47 acceptance also requires "founder/client dashboards T44/T45 pass".
- **BUILD-V4C17** (T36 settlement) has **zero** QA leaf candidates. It is the only such ticket.
- Priority skew: V4C25/V4C26 are P1 while tasks T44/T45 are P0.
- Test fan-out outliers: BUILD-C042 has 80 test refs and BUILD-O64 has 67. The median is 2.

## 4. OpenAPI — v48 → v49 → v501 → legacy (new findings only)

What is common to v48, v49 and v501:
- `openapi` 3.1.0, global `bearerAuth` and POST only.
- Responses are always 200/400/403/409 with descriptions only.
- No `components.schemas` and no `servers`.
- **Every object property is in `required`.** Optionality is expressed only as nullable unions, so there are no optional fields anywhere.

**v48 → v49** (all ops compared):
- configure: `interval`, `limit` and `window` minimum went from 0 to 1.
- reference: `body` went from a free object to `oneOf` url | file | manual.
- observation, conversion, experiment and meter: `record` went from an untyped open object (`additionalProperties` absent) to a closed typed object with full `required`.
- v48 has **8 open objects**; v49 has 3. The other ops are unchanged apart from the path prefix.

**v49 → v501** (inherited ops):
- approve: adds `task`, `fence ≥1` and `automatic`.
- observation: adds `route`, `generation ≥1`, `source_type` and `context` (`oneOf` an empty object or a rank context). `value`, `numerator` and `denominator` became `oneOf`-null; `denominator` is ≥1.
- conversion: adds `route`, `generation`, `provider_account`, `version` and `event_ref`.
- meter: adds `reservation`, `route`, `generation` and `proof_ref`. `asset` is now a sha256 pattern. `rate_version` changed from nullable to **required string**.
- `scope` gains an explicit `uniqueItems: false`. This applies on 38 ops; 6 ops omit the key and 8 have no scope.

**v501 hardening gaps** (input for T04 and ADR-0016; not in C-01..C-15):
1. **Unbounded strings:** 30 leaves, all inside `/v501/approve.packet`, the Content Passport. They are the route tenant/brand/property/platform/account/format, asset_id, creator, `qa.*.reviewer|evidence_ref` (7 gates), cta url/relation/approval_ref/health_ref, components path/mime, and source_refs/rights_refs items.
2. **Unbounded arrays:** `configure.config.actions`, `packet.source_refs` and `packet.rights_refs`.
3. **Open objects:** `packet.metadata`, `takeover.checkpoint`, `acquire-task.checkpoint` and `intel-control-history.body`.
4. **Missing `maximum`:** inherited integers have none, unlike the new ops' 2^63−1. Examples: configure/approve/dispatch `generation` (min 0), takeover/handback `fence` and `expected_revision`.
5. **ID-length inconsistency:** the 18 `intel-*` ops cap ids/refs at 128 characters while every other op caps them at 4096.
6. **Fence minimum inconsistency:** `acquire-task`, `takeover` and `handback` fence ≥0; `approve`, `work-enroll` and `usage-reserve` fence ≥1.
7. **Money units are inconsistent:** `intel-benchmark.b.candidate_cost_micro_inr`/`cost_cap_micro_inr` (10⁻⁶ INR), `inr_micropaisa`/`synthetic_cap_micropaisa`/`micropaisa_numerator` (10⁻⁸ INR), `budget-enroll.new_spend_cap_inr` (const 0, whole INR), and pricing-contract integers in whole INR. A canonical money type is needed (T30 says "integer minor/subminor units").
8. `experiment.record.metric` is a free string, while `observation.metric` is a 13-value enum.
9. `upload.base64` has maxLength 90,000,000 and no minLength.
10. QA gates: `packet.qa.{intelligence, editorial, visual, technical, platform, compliance, delivery_preflight}.result` is `const "PASS"` (7 noncompensating gates).

**Legacy 4.3.0 `openapi.json`** (new findings):
- Hash case: `/publications.asset_hash` accepts uppercase (`^[0-9a-fA-F]{64}$`), while v501 accepts lowercase only.
- Inconsistent scope on reads:
  - `GET /tasks/{taskId}` uses camelCase query parameters (tenantId/brandId/propertyId); the other routes use snake_case.
  - `/client/{property}/performance` takes tenant_id and brand_id only.
  - `/observability` and `/clients/{id}/brands|portfolio` take only `tenant_id`.
- The task `state` enum mixes 9 values: queued, running, held, succeeded, failed, cancelled, leased, completed, dead_letter. This differs from the master Part 04 lifecycle (discovered → … → learning, plus held, awaiting manual input, rejected, failed, retry scheduled, cancelled, correction) and from K06. The canonical state machine must be chosen (T03/T04).
- `/health` falls under global bearer security; whether the health endpoint needs authentication must be decided.
- `/publications`: mode `authorized_live` conditionally requires `release_evidence_ref` and `spend_limit_ref`.
- `/clients/{id}/grants`: `future_brands=true` requires `future_policy_ref`, plus an anyOf requiring non-empty brand_ids or property_ids (this matches CA02).

## 5. codingAgentsV501.json — lanes L01, L03–L06 (new)

Every lane prompt has the same structure: shared V5.0.1 preamble → a lane-specific V5.0.1 supplement → "INHERITED TECHNICAL REQUIREMENTS" (identical across lanes) → "Assigned lane … Mission 72: … Post-launch only: …" → "Inherited V4.8 responsibility: …" → identical closing block.

| Lane | Mission-72 tasks / post-launch | V5.0.1 lane supplement (verbatim) | Inherited V4.8 responsibility (verbatim) |
|---|---|---|---|
| L01 Infra + Guardian | T11, T13, T20–T28 / none | "Verified existing dev resources only; simulate providers, quotas, renewal/expiry, monitoring, capacity, restore, secure vault; no procurement, no GPU." | "Shared transactional DB/outbox and backup; authoritative provider account mapping, stale worker watchdog and manual/native side-effect reconciliation; immutable artifact store and scanner." |
| L03 Data / API | T07 / none | "Source rights and independent claim verification, Google/Meta/native account inventory in private, historical coverage gaps/manual fallback, route entitlements, no paid calls." | "Authorized data adapters, native metric definitions/denominators, freshness and manual reference quarantine, evidence issuer and independent publication/account entitlements. Deny inaccessible routes; manual input stays available." |
| L04 Content / media | T08, T12 / none | "Current per-format content/QA, titles, thumbnails, audio, captions, CTA, rights, factual evidence, and deliverable pacing; deterministic media/mock providers; no live signals or content without eligibility." | "All 30 formats, … audio rights, native account-specific constraints, real playback/rehearsal and delivery proof; maintain all creative workflows and source lineage." |
| L05 Dashboard / clients | T15, T16, T17, T44, T45 / T41, T43 | "Property/route tier controls, pending/approved/live separated, imported draft, per-format targets/actuals/freshness, manual upload/takeover, client ACL and private meter; all live OFF." | "Actual owner/client scoped UI, manual reference upload/review and takeover, platform toggles, observation history and safe cross-property view, verified conversion attribution and task cost lineage. Do not display invented measurements." |
| L06 Independent QA / release | T14, T19, T47, T50, T51 / T48 | "Independent auditor/challenger, red-team injection/poison/ACL/claim source/receipt replay, regression, benchmark and canary gates; cannot approve own fix. Validate actual evidence before live." | "Independent test owner; run all applicable approved requirements plus all 21 groups using private CI, real staging and negative/recursive tests, verify old routes denied, isolate OFF functions, verify rollback…" |

Missions: L01 "…Start watchdog before modules." L05 "…Consume T31 cost DNA from L02; no write ownership." L06 "Write tests early… 100 concurrent DB races…"

Parity: the lane task lists equal the executionV501 effectiveLane grouping exactly. The L02 list is the union of L02-A, L02-B and L02-C.

Anomalies:
- **Type inconsistency.** In L00–L06, `taskIds` and `postLaunchTaskIds` are **comma-separated strings**, and the post-launch value is `""` when empty. In the L02-A/B/C entries both are **lists**.
- **Duplication.** `L02.sublanes[]` embeds the three sublane objects, and they are identical to the top-level L02-A/B/C entries. A loader must deduplicate.

## 6. Master Specification V501 — beyond contracts

### 6.1 Embedded sections identical to standalone files (deep-equal)
These 26 sections each equal a standalone file of the same name (`.json`), so a reader can work from the file instead:
- `execution` = executionV501, `buildTickets` = buildTicketsV501, `codingAgents` = codingAgentsV501, `mission72` = mission72V501.
- capabilityAcceptanceV44, dnaV44, immuneV44.
- auditV41, auditV42, auditV43, auditV44, auditV45, auditV46, auditV47.
- resilienceV45, growthV46, deliveryV47, nativeDeliveryProfilesV47.
- guardian, commercial, saas, releaseV4, roleAddenda.
- From v501Alignment: `v501Alignment.decisions` = FOUNDER_DECISIONS_V501.json and `v501Alignment.teamQueries` = TEAM_QUERY_TREE.queries.

`technology[]` equals `buildTickets[].technology` for 155 rows; the 30 V4C rows differ.

**Not identical:** in `decisionClosure` (DC01-01) and `launchV4` (GATE0, GATE3), the master carries **V501-corrected text**. It replaces the "first five property configurations" / "five brand configs" / "up to five scoped eligible brands" wording with "exact individually approved client/property configs" and "separately independently verified eligible scopes". The standalone decisionClosure.json and launchV4.json keep the old five-brand text. **Use the master versions.**

### 6.2 meta / authority
- `meta.effectiveAuthorityNotes.currentSections` = execution, buildTickets, codingAgents, mission72 and v501Alignment.
- `historySections` lists `auditV48` and `auditV49`, **which do not exist as master keys**. This is an anomaly.
- `localTestsPassed` 638, described as "504 inherited + 134 V5.0.1 offline Python reference"; a separate note gives 22 Node and 101 pricing tests.
- `v501Alignment` points to: PRD MASTER_PRD_V501.md, contract `contracts/openapi-v501.json`, verifier `runtime/verify_v501.sh`, scope CLIENT_SCOPE_DEFAULTS_V501.json and status `PRIVATE_PRODUCTION_HOLD`.
- **Stale "five brands" text in sections that are neither current nor history:**
  - `roadmap[2]`: "first validated brand and generic property; up to five eligible brands only after gates".
  - `decisions[D06]`: "five eligible brands staged".
  - Both conflict with D50-03 (seven-property proposal, "no hard-coded five").
  - → Treat them as superseded; candidate note for the task packs.

### 6.3 Agents (65)
- 65 unique IDs. Sources: Part 04 = 48, Part 06 = 12 (Prompt Intelligence), Part 07 = 5 (Agent Factory). The 14 departments are 12 core plus 2 shared.
- All 65 share `version` "1.0 reference contract".
- Every agent has `runtime` = {manifestVersion "2.0.0", executionStatus "registered design; disabled until tested", inputSchema `schemas/task.schema.json`, outputSchema `schemas/result.schema.json`, systemPrompt, toolCandidates (`TECH-<owned cap>`), the shared permissionRule "Default deny; tool categories in passport are not actual grants. Capability + tenant + source + side effect + approval must match.", and releaseCriteria test IDs}.
- 11 agents carry `review_independence`: A16, A22, A37, A41, A42, A43, A44, A46, A52, A53, A64.
- **The runtime manifests reference the pre-V4.8 `task.schema.json`, not `task-v48.schema.json`** (which requires `workflowVersion`). T06 must pick one schema.
- **`agents[].ownedCapabilities` omits all 30 V4C capabilities.** As a result 13 agents (A01, A02, A03, A04, A36, A37, A38, A40, A44, A45 …) disagree with `capabilities[].ownerId`. Capability owner and ticket owner agree for all 185. The role→capability admission manifest (T06, effectiveRoleCapabilitiesV45) must source ownership from `capabilities`/tickets, not `agents.ownedCapabilities`.
- 187 distinct `allowed_tools` strings (free text) give no machine tool IDs. The T06 allowlist needs a canonical tool registry; candidates are the master `toolCatalog` (42 entries) and `technology`.

### 6.4 Chapters read in full: data model, memory, security, observability, agents
**Part 4 (agents and authority).**
- Authority levels L1–L4.
- Decision states EXECUTE, EXPERIMENT, ESCALATE and BLOCK. Conflict precedence: "mandatory compliance/permissions → accuracy/safety → approved strategy → performance/relevance → speed/efficiency".
- Task states: "discovered → validated → prioritized → assigned → production → QA/compliance → approved/scheduled → published → measured → learning". Exception states: held, awaiting manual input, rejected, failed, retry scheduled, cancelled, correction.
- R04-01..R04-06.
- "A role definition can have zero or many concurrent approved workers. No always-on LLM requirement."

**Part 8 (Agent DNA).**
- "Model cannot directly mutate another role, approved policy, production credential, client scope or registry."
- R08-03: "Unauthorized tool call blocks even when malicious prompt claims authority."

**Part 9 (memory — key input for T05).**
- Six scopes: agency, niche, brand, department, agent, task.
- Four classes: factual, experiential, procedural, strategic.
- Per-object fields: "tenant/niche/brand/department/role/task scope, visibility ACL, owner, purpose, provenance, timestamps, version, confidence, verification, retention/expiry, AI eligibility, transformation/republishing rights, dependencies and status".
- Write path: "collect eligible artifact → validate provenance and policy → stage candidate → independent verification or assigned approval → index only eligible data → publish scoped reference → revalidate/expire/delete dependent artifacts on revocation".
- The Context Passport field list is given in full (task/role/workflow/version IDs, scope, evidence IDs with timestamps/rights/confidence, prior decisions, SOP/prompt/metric versions, output schema, gates, next owner, deadline, state/checkpoints, escalation reason).
- R09-01..R09-05 (owner A48, workflow W20).
- Open decision: "Select storage/search technology and retention schedule after privacy and licensing review; no blanket indefinite memory."

**Part 11 (runtime, security, observability).**
- Event fields: "correlation/parent, actor/version, scope, idempotency key, event and receipt time, state, evidence references and schema version".
- "Persist state transitions transactionally or via outbox pattern."
- "Distinguish attempted publication, confirmed receipt, unknown and reconciled."
- Kill switch "at tenant/account/role/workflow scope".
- Observability list: queue age/depth, actor/role versions, retries, duplicate prevention, quotas, CPU/RAM/storage/render, freshness, held approvals, attribution coverage.
- Alerts carry "severity, scope, owner, action, dedup window and acknowledgement".
- Deployment priorities P0–P3.
- R11-01..R11-07.

**Part 13 (audit).** Requirement statuses: "proposed/approved/implemented/tested/pass/blocked/not applicable/needs decision". This set differs from the AGENTS.md status set; mapping it is an L00 item.

**Part 19 (infrastructure).**
- Three servers SV01–SV03; the `servers[]` section has details.
- Initial DB max connections 50, pool 10–20.
- Monitoring: "OTel, dashboard event stream, Grafana/Prometheus/Langfuse selectively".
- "three servers are not HA".

**Workflows:**
- W20 (memory handoff): "Do not depend on chat transcript or transient context alone".
- W23 (security): "No endpoint leaks cross-brand content despite manipulated IDs or tool arguments; no secrets retrieved into LLM context".
- W24 (recovery): "Crash after external acceptance before local confirmation → reconcile without duplicate placement".

**clientAccess CA01–CA06 (input for T17/T42).**
- CA03 roles: viewer, analyst ("export allowed only if scope includes export"), approver and client admin.
- CA05: "Revocation takes effect on next request; invalidate sessions/caches and short-lived asset URLs".
- CA04: "Do not send unauthorized rows to browser; server-side scope filtering before aggregate, pagination, lookup or cache."

Traceability: there are 127 chapter requirements (R01-01..R28-xx), each with ownerId, workflowId, testId, independentReviewer "A44" and capabilityIds. Every testId resolves among the 280 tests. 76 tests carry `requirementId`, and 21 TR14–TR20 tests are marked `status: "not executed"`.

## 7. TEAM_QUERY_TREE_V501.json (structure facts not in batch C)
- Every one of the 10 queries has status `LOCKED_DECISION_PRIVATE_IMPLEMENTATION_REQUIRED` / `PENDING_PRIVATE_EVIDENCE`.
- RACI `actualNamedOwners`: "Resolve in signed private H0; never publish names or identity values. Independent verifier cannot be task author, maker or release human."
- All 53 leaves share one `evidenceRequired` object: {source PRIVATE_ACTUAL, signedH0Assignment, exactScope, releaseSha, testCommandArgv, artifactPathAndSha256, namedDistinctVerifier, observedAtUTC, requiredOutcome "PASS_OR_INDEPENDENTLY_APPROVED_ISOLATED_WHEN_APPLICABLE", syntheticEvidence "REFERENCE_ONLY_NEVER_AUTHORIZES_PRODUCTION"}. → This is a ready-made schema for the repo's evidence files (input for ADR-0018).
- `phaseRequirements`: BEFORE_T47 44, BEFORE_T50 46, BEFORE_T51 48, CANARY_COMPLETE 50, FULL 53.
- For every leaf, `implementingLane` equals the effective lane of its task and `roleOwner` equals the task owner.
- Minor: Q05 `owners` includes L02-B (T46) but `raci.consultedLanes` does not. Each query's `consultedLanes` also includes its own accountable lane.

## 8. CLIENT_STUDIO_PRICING_CONTRACT_V501.json (completion)
Verified identities, holding for all 4 estimates (proposedPremium ₹212,000; proposedBalanced ₹112,000; allPremium ₹542,000; allBalanced ₹252,000):
- `brand.monthly = directUsage + sharedAllocation`
- `directUsage = Σ directTools = Σ enabled choice.incremental`
- `moduleTotal = Σ directUsage`
- `estimated = moduleTotal + sharedResearch + infra + avatarSlots`
- `monthly = estimated + contingency + hostingAllowance`
- `Σ brand.monthly = monthly`
- `Σ vendors = paidToolUsage`
- `firstMonthAllocation = monthly + 22,000`
- `daily = round(monthly/30)`

Contingency is **not** a flat 15%. It is the amount that brings `estimated × 1.15` up to the next ₹5,000 (e.g. 175,128 → 205,000, so contingency = 29,872, about 17%). This matches the terms wording "15% operating buffer rounded up".

Units are whole INR integers, unlike the ledger's micropaisa (see §4 item 7).

Tiers used across the estimates: off 64, premium 52, balanced 52. The tier text is fully specified in `platforms[]` per tier (summary, deliverables, tool allocations, mediaNote).

The `developmentTool` (Claude Max 20x, ₹22,000, first month only) conflicts in status with PROCUREMENT P01 `HOLD_PURCHASE`. Batch A/C note this; it is a planning number only.

## 9. Items for ADR-0016 (new; propose as C-16..C-24, PENDING L00)
- **C-16 String/array bounds:** give the Content Passport (`approve.packet`) and `configure.actions` explicit maxLength/maxItems. The proposal is to reuse 4096/1..4096 and to cap ref arrays (e.g. ≤64) in the canonical schema; the adapter rejects larger input.
- **C-17 Integer maxima:** apply 2^63−1 (or a DB-native bound) to every integer, including those in inherited ops.
- **C-18 ID length:** choose one canonical ID bound. The intel ops use 128 and the rest use 4096. Proposal: canonical opaque IDs ≤128, with 4096 kept only for free-text refs.
- **C-19 Fence minimum:** 0 vs 1. Proposal: fence ≥1 everywhere, with 0 meaning "no lease" rejected.
- **C-20 Money units:** micro-INR vs micropaisa vs whole INR. Proposal: one `Money{amount_minor:int, unit:"INR_micropaisa"}` type, with converters at the adapter.
- **C-21 Hash format:** accept lowercase hex only (legacy uppercase converted at the boundary).
- **C-22 Open objects:** type or size-bound `metadata`, `checkpoint` and `control-history.body`, with a max-bytes limit.
- **C-23 Task state machine:** legacy 9-state enum vs Part 04 lifecycle vs K06. Pick the K06/Temporal mapping.
- **C-24 Required-nullable style:** confirm "all fields required; nullability explicit" as the canonical Pydantic convention (`extra="forbid"`; no defaults that hide missing fields).

## 10. Items for task packs
- **T00:** the H0 record fields are listed in §2. The evidence-record schema comes from §7 `evidenceRequired`. Note M00 gate "blocked credential does not stop sandbox".
- **T03:** depends only on T02. It may start in parallel with T04, but must consume T04's envelope when frozen. It needs a collision-scan migration and a five-part DNA scope (tenantId, brandId, nicheId, propertyId, roleId in the legacy task schema).
- **T05:** the table list and memory model come from Part 9 and QA leaves Q02-02/Q07-01. Use DB pool 10–20 / max 50 as the initial setting (Part 19 / SV01).
- **T06:** the agent runtime manifests (65) give systemPrompt, specific I/O, toolCandidates and releaseCriteria. Resolve the task.schema vs task-v48 question. Derive the tool allowlist from a canonical registry, not from the free-text `allowed_tools`.
- **T42:** CA01–CA06 together with leaves Q02-04/Q07-06/Q08-06 make up the negative-test matrix (direct URL/IDOR, subset, aggregate, export, SSE, revocation, background jobs).
- **T49:** `decisionClosure` comes from the **master** (V501-corrected). It has 33 entries; migration and rollback proof are due before T47.
- **L00:** assign lanes to the 155 C/O tickets. Fix the V4C28 references (T44/T45). Decide QA coverage for V4C17. Normalize codingAgents list types in any loader.

## 11. Remaining gaps (exact)
- **buildTicketsV501.json:** per-record narrative (`inputs`, `implementation`, `validation`, `metric`, `technology.primary/localComponent/fallback/benchmark`) for the 155 C001–C129/O-series tickets was not read record by record. Structure, linkage and templates were verified for all of them.
- **capabilityAcceptanceV44.json:** per-row `action` and `expected` for the same 155 rows. They are proven equal to (or a prefix of) the ticket narrative above, so this is the same gap.
- **Master spec:**
  - Narrative of chapters 1–3, 5–7, 10, 12, 14–18 and 20–28. Their structure, requirement IDs, K/W links and counts were walked.
  - Agent narrative beyond A03 and A48. For all 65 agents, id, department, name, authority and memory were read, and the runtime fields were checked by script.
  - `capabilities` narrative for the C/O rows (same content as the tickets), `tests` narrative (280; only samples read), `downloads` (123), `toolCatalog` (42), `referenceURLs` (26), `sourcesV2` DS08–DS10.
  - Steps of the workflows other than W20/W23/W24, and the `v50Alignment` bodies (historical).
