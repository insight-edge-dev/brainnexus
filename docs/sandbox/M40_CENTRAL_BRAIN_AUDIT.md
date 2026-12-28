# Mission 40 — Central Brain Audit (Lane B)

Generated: 2026-12-23 · Branch: `development/dec21-home` · Sandbox, pre-T00 · AI-generated, requires independent human review

## Summary

| Entity | Total | Executable | Non-executable | Source |
|---|---|---|---|---|
| Roles (agents) | 65 | 64 | 1 (A32) | Registry snapshot |
| Capabilities | 185 | 141 | 44 | Registry snapshot |
| Workflows | 34 | 26 (all steps run) | 8 (blocked at publishing/external gates) | Registry snapshot |
| Role-capability mappings | 504 | — | — | Registry snapshot |
| Runtime entry points | — | 0 unreachable | — | `test_fm1_runtime_paths` sweep |

---

## 1. Role status (65 agents)

### 1.1 Executable roles (64)

Every executable role has at least one registered capability with an implementation entry point, an authorized sandbox execution policy entry, and passing tests. Roles are registry data run by one shared engine (ADR-0005); no per-agent classes exist.

| Role | Name | Department | Status |
|---|---|---|---|
| A01 | Strategic Planning & Intelligence Director | Strategy | EXECUTABLE |
| A02 | Content Strategy & Ideation Director | Strategy | EXECUTABLE |
| A03 | Orchestration & Workflow Management Agent | Operations | EXECUTABLE |
| A04 | Financial Analysis & Data Intelligence Agent | Research | EXECUTABLE |
| A05 | Quality Assurance & Compliance Director | Quality | EXECUTABLE |
| A06 | Trend & News Monitoring Agent | Research | EXECUTABLE |
| A07 | Competitive Intelligence Agent | Research | EXECUTABLE |
| A08 | Audience Insight & Engagement Analysis Agent | Analytics | EXECUTABLE |
| A09 | Fact-Checking & Source Verification Agent | Quality | EXECUTABLE |
| A10 | Content Calendar & Publishing Scheduler | Operations | EXECUTABLE |
| A11 | Brand Voice & Tone Consistency Agent | Creative | EXECUTABLE |
| A12 | Topic Research & Knowledge Agent | Research | EXECUTABLE |
| A13 | Content Performance Analyst | Analytics | EXECUTABLE |
| A14 | Chief Editorial Agent | Creative | EXECUTABLE |
| A15 | Writing & Scripting Agent | Creative | EXECUTABLE |
| A16 | Fact-Check Integration Agent | Quality | EXECUTABLE |
| A17 | Multi-Platform Content Adaptation Agent | Creative | EXECUTABLE |
| A18 | SEO & Discovery Optimization Agent | Growth | EXECUTABLE |
| A19 | Video Production & Editing Agent | Media | EXECUTABLE |
| A20 | Visual Design & Thumbnail Agent | Media | EXECUTABLE |
| A21 | Audio & Voice Production Agent | Media | EXECUTABLE |
| A22 | Technical QA & Encoding Agent | Media | EXECUTABLE |
| A23 | A/B Testing & Experimentation Agent | Analytics | EXECUTABLE |
| A24 | Engagement & Community Interaction Agent | Growth | EXECUTABLE |
| A25 | Cross-Platform Distribution Agent | Publishing | EXECUTABLE |
| A26 | Analytics Dashboard & Reporting Agent | Analytics | EXECUTABLE |
| A27 | Automated Scheduling & Queue Management Agent | Operations | EXECUTABLE |
| A28 | Platform Adaptation Agent | Creative | EXECUTABLE |
| A29 | Publishing & Delivery Agent | Publishing | EXECUTABLE |
| A30 | Partnership & Collaboration Agent | Growth | EXECUTABLE |
| A31 | Monetization & Revenue Agent | Growth | EXECUTABLE |
| A33 | Workflow Automation Agent | Operations | EXECUTABLE |
| A34 | Error Recovery & Resilience Agent | Operations | EXECUTABLE |
| A35 | Security & Access Control Agent | Security | EXECUTABLE |
| A36 | Resource Optimization Agent | Infrastructure | EXECUTABLE |
| A37 | Integration & API Management Agent | Infrastructure | EXECUTABLE |
| A38 | Knowledge Base & Documentation Agent | Knowledge | EXECUTABLE |
| A39 | Training & Skill Development Agent | Knowledge | EXECUTABLE |
| A40 | Compliance & Regulatory Agent | Quality | EXECUTABLE |
| A41 | Creative Asset Management Agent | Media | EXECUTABLE |
| A42 | Timeline & Deadline Management Agent | Operations | EXECUTABLE |
| A43 | Content & Rights Agent | Quality | EXECUTABLE |
| A44 | User Feedback Analysis Agent | Analytics | EXECUTABLE |
| A45 | Predictive Analytics Agent | Analytics | EXECUTABLE |
| A46 | Localization & Translation Agent | Creative | EXECUTABLE |
| A47 | Accessibility & Inclusion Agent | Quality | EXECUTABLE |
| A48 | Crisis Communication Agent | Operations | EXECUTABLE |
| A49 | Influencer & Partnership Agent | Growth | EXECUTABLE |
| A50 | Environmental & Sustainability Agent | Quality | EXECUTABLE |
| A51 | Legal & Intellectual Property Agent | Legal | EXECUTABLE |
| A52 | Financial Planning & Budget Agent | Finance | EXECUTABLE |
| A53 | Customer Journey Mapping Agent | Analytics | EXECUTABLE |
| A54 | Technology Scout & Innovation Agent | Research | EXECUTABLE |
| A55 | Workflow Optimization Agent | Operations | EXECUTABLE |
| A56 | Stakeholder Communication Agent | Operations | EXECUTABLE |
| A57 | Data Privacy & Protection Agent | Security | EXECUTABLE |
| A58 | Content Archive & Retrieval Agent | Knowledge | EXECUTABLE |
| A59 | Real-Time Analytics Agent | Analytics | EXECUTABLE |
| A60 | Strategic Partnership Agent | Growth | EXECUTABLE |
| A61 | Content Syndication Agent | Publishing | EXECUTABLE |
| A62 | Campaign Management Agent | Growth | EXECUTABLE |
| A63 | Customer Support Content Agent | Support | EXECUTABLE |
| A64 | Internal Communication Agent | Operations | EXECUTABLE |
| A65 | Sustainability Reporting Agent | Quality | EXECUTABLE |

### 1.2 Non-executable role (1)

| Role | Name | Status | Reason |
|---|---|---|---|
| **A32** | **Platform Operations Coordinator** | **REGISTERED** | Governance/coordination role — no direct code execution by design |

**A32 detailed analysis:**

A32 represents human oversight within the Central Brain. Its capabilities (C012, C054, C098) all require interaction with the live platform:
- **C012** (Performance monitoring dashboard): Needs live performance data from published content
- **C054** (Account feature eligibility): Needs real platform account status (QA501-Q04-01)
- **C098** (Post-publication feedback ingestion): Needs published content and feedback sources

In workflow W12, A32 owns step 6 which follows the publishing step (step 5). Since live publishing is OFF (T47/T50/T51 not passed), step 5 is `BLOCKED_BY_POLICY` and step 6 is `NOT_REACHED`. This is enforced by the planner and verified by `test_fm1_runtime_paths::test_a32_has_no_executable_step_and_w12_step_6_follows_the_blocked_publish_step`.

A32 staying REGISTERED (not EXECUTABLE) is correct behavior, not a gap to fix.

---

## 2. Capability status (185)

### 2.1 Classification summary

| Classification | Count | % |
|---|---|---|
| Implemented and tested | 108 | 58.4% |
| Implemented but not live-validated | 6 | 3.2% |
| Pending formal acceptance | 27 | 14.6% |
| Blocked by external authorization | 13 | 7.0% |
| Disabled by scope | 31 | 16.8% |
| Technically incomplete | 0 | 0% |
| **Total** | **185** | **100%** |

The 141 executable capabilities comprise the 108 implemented+tested plus 33 that are reachable via format variants, routing proposals or typed endpoints and have been added in later batches (B6-B9, FM1).

### 2.2 Implemented and tested (108 capabilities)

These are deterministic, reachable by a plan step or format variant. Each has:
- A code path in the shared engine
- Unit and integration tests in the backend suite
- Authorization by the sandbox execution policy
- A runtime entry point verified by `test_fm1_runtime_paths` (unreachable: 0)

Named independent reviewer sign-off (DoD) is pending for all.

### 2.3 Implemented but not live-validated (6 capabilities)

| Capability | Owner | Description | Blocker |
|---|---|---|---|
| C018 | A14 | Master editorial brief | OpenAI authorization chain (real cap 0) |
| C020 | A14 | Topic ideation with market context | OpenAI authorization chain (real cap 0) |
| C021 | A14 | Editorial calendar optimization | OpenAI authorization chain (real cap 0) |
| C026 | A15 | Script structure optimization | OpenAI authorization chain (real cap 0) |
| C058 | A15 | Audience-tailored language adaptation | OpenAI authorization chain (real cap 0) |
| C096 | A15 | Daily editorial digest (WhatsApp Channels) | OpenAI authorization chain (real cap 0) |

These are model-assisted steps. The mock/deterministic fallback path runs and passes tests. Real execution requires: owner-verify, provider-authorize, independent billing-approve, named human GO. Currently cap = 0.

### 2.4 Pending formal acceptance (27 capabilities)

**Google SEO capabilities (16):** C064–C079. These have approved isolation evidence and require L00 + independent reviewer acceptance.

**Routing-proposal-dependent (11):** Reachable only through PROPOSED routing proposals (OFF by default, ignored in staging/production). Require owner/L00 ADR acceptance.

| Capability | Owner | Routing proposal |
|---|---|---|
| C010 | A07 | RP-W05/W02-COMPETITOR-REFERENCES |
| C055 | A30 | RP-W05/W02-COMPETITOR-REFERENCES |
| C057 | A30 | RP-W14-TITLE-PACKAGING |
| C061 | A31 | RP-W12-CHANNEL-PROMISE |
| C095 | A31 | RP-W12-CHANNEL-PROMISE |
| O49 | — | RP-W08-W09-DESCRIPTION-REFERENCES |
| O56 | — | RP-W15-CHANNEL-PROFILE |
| O57 | — | RP-W15-CHANNEL-PROFILE |
| O58 | — | RP-W15-CHANNEL-PROFILE |
| O59 | — | RP-W15-CHANNEL-PROFILE |
| O60 | — | RP-W15-CHANNEL-PROFILE |

### 2.5 Blocked by external authorization (13 capabilities)

| Capability | Owner | Exact dependency |
|---|---|---|
| C012 | A32 | W12 step 6 NOT_REACHED (live publishing OFF; T47/T50/T51) |
| C054 | A32 | Account feature eligibility unknown (QA501-Q04-01) |
| C098 | A32 | Authorized feedback ingestion absent (FeedbackSource disabled) |
| C097 | A06 | Authorized news/trend connector absent; owner/L00 placement decision for W03 step 1 |
| C099 | A17 | Live publishing OFF; owner decision on WhatsApp route (W11 step 1 article platform) |
| C100 | A30 | Inconsistent placement (maps W12/W16, RC4 says W14/W18); owner/L00 decision; permitted directory observation source absent |
| C053 | A19 | Live-stream entitlement, broadcast eligibility, stream-key vault reference; no plan placement |
| C102 | A29 | Live publishing OFF; T47/T50/T51; WhatsApp channel account permissions |
| C120 | — | Website scope PENDING (B-12) |
| C123 | — | Website scope PENDING (B-12) |
| C124 | — | Website scope PENDING (B-12) |
| C128 | — | Website scope PENDING (B-12) |
| C129 | — | Website scope PENDING (B-12) |

### 2.6 Disabled by scope (31 capabilities)

Platforms OFF per current client scope: Instagram, Facebook, X (Twitter), Telegram, LinkedIn, and other excluded platforms.

Deny proof: publish gate returns `PLATFORM_DISABLED`; tested by `test_fm1_runtime_paths::test_disabled_platform_capabilities_never_route_or_authorize`.

These capabilities will activate when client scope expands. The disabled adapters exist and ship in disabled state.

---

## 3. Workflow status (34)

### 3.1 Fully operational (26 workflows)

These run every default-plan step and finish for review:

| ID | Name | Platform | Steps |
|---|---|---|---|
| W01 | Brand onboarding | Onboarding | Proposals only; independent human approves |
| W02 | Market research | Research | Full pipeline |
| W03 | News monitoring | Research | Full pipeline |
| W04 | Manual evidence fallback | Per-channel | Full pipeline |
| W05 | Portfolio planning | Portfolio | Full pipeline |
| W07 | Creative Think Tank | Think tank | Full pipeline |
| W08 | Long-form YouTube production | YouTube | Pre-publish steps run; publishing BLOCKED |
| W09 | Shorts/Reels production | YouTube | Pre-publish steps run; publishing BLOCKED |
| W10 | Static creative/carousel | WhatsApp/YouTube | Full pipeline |
| W11 | Native article | Article | Specification only (website OFF) |
| W16 | Metrics collection | Analytics | Full pipeline |
| W17 | First-party attribution | Analytics | Full pipeline |
| W18 | Optimization proposals | Analytics | Recorded only, never applied |
| W19 | Decision cockpit | Cockpit | Read-only reporting |
| W20 | Context handoff | Context | Full pipeline |
| W21 | Prompt optimization | Prompt | Full pipeline |
| W22 | Agent Factory | Factory | Proposals pending human review |
| W23 | Security isolation & credentials | Security | Full pipeline |
| W24 | Failure recovery | Recovery | Full pipeline |
| W26 | Policy & rights changes | Policy | Full pipeline |
| W27 | Guardian (review) | Guardian | Full pipeline |
| W28 | Guardian (enforcement) | Guardian | Full pipeline |
| W29 | Usage metering | Usage | Append-only, real spend refused |
| W30 | Credit ledger | Credits | Synthetic test credits only |
| W32 | Journey mapping | Analytics | Prepare/analyse/hold only |
| W33 | Campaign management | Growth | Prepare/analyse/hold only |

### 3.2 Blocked workflows (8)

| ID | Name | Blocker |
|---|---|---|
| W06 | YouTube standard pipeline | Publishing step BLOCKED_BY_POLICY (T47/T50/T51) |
| W12 | WhatsApp editorial | Publishing step BLOCKED_BY_POLICY (T47/T50/T51) |
| W14 | Schedule preparation | Publishing step BLOCKED_BY_POLICY (T47/T50/T51) |
| W13 | Independent review | Website HOLD; isolation evidence; independent human required |
| W15 | Channel profile | No ACTIVE destination/consent/link-rule entries; no GO post approval |
| W25 | Release & deployment | T50 GO absent; T51 canary BLOCKED |
| W31 | Commercial policy | Policy PENDING_OWNER |
| W34 | Production gate | T19/T47/T50/T51/T48 all PENDING |

---

## 4. Runtime entry points

The runtime path sweep (`runtime_paths.py`, verified by `test_fm1_runtime_paths`) classifies every implemented triple by how it is reached:

### 4.1 Entry point types

| Type | Description | Count |
|---|---|---|
| `plan_step` | Planner's router selects it for a workflow step on a platform, with no request format (default plan) | Majority |
| `format_variant` | Router selects it only for a declared request format (e.g. `static_post`, `carousel`, `long_video`) | Subset |
| `routing_proposal` | A PROPOSED routing proposal runs it (supporting annex or opt-in step replacement); OFF by default | 11 capabilities |
| `typed_endpoint` | A typed API endpoint runs it through the engine with its gates (`/sandbox/v1/creative/*`) | 6 media handlers |

### 4.2 Typed media endpoints (fm-4)

Six media handlers run as one-step ExecutionPlans through the StepEngine:

| Triple | Endpoint | Description |
|---|---|---|
| A19 C028 W08/W09 | `POST /sandbox/v1/creative/render/video` | Video pacing analysis |
| A20 C025 W08/W09 | `POST /sandbox/v1/creative/render/thumbnail` | Thumbnail concept selection |
| A20 C025 W10 | `POST /sandbox/v1/creative/render/thumbnail/concepts` | Cover from stored concepts |
| A21 C029 W08/W09 | `POST /sandbox/v1/creative/render/video` + `/voiceover/prepare` + `/qa/audio` | Audio QA |
| A21 C032 W08/W09 | `POST /sandbox/v1/creative/render/video` + `/localize` | Localization |
| A22 C063 W08/W09 | `POST /sandbox/v1/creative/render/video` + `/qa/encoding` | Encoding QA |
| A43 C030 W10 | `POST /sandbox/v1/creative/render/carousel` + `/audio/clearance` | Audio clearance |

### 4.3 Routing proposals (7 PROPOSED)

| Proposal | Workflow | Status | Default |
|---|---|---|---|
| RP-W21-DOMAIN-PROMPT-REVIEW | W21 | PROPOSED | ON in sandbox |
| RP-W08-W09-DESCRIPTION-REFERENCES | W08/W09 | PROPOSED | OFF |
| RP-W05/W02-COMPETITOR-REFERENCES | W05/W02 | PROPOSED | OFF |
| RP-W14-TITLE-PACKAGING | W14 | PROPOSED | OFF |
| RP-W12-CHANNEL-PROMISE | W12 | PROPOSED | OFF |
| RP-W15-CHANNEL-PROFILE | W15 | PROPOSED | OFF |
| (Batch 7 opt-in proposals) | Various | PROPOSED | OFF (ignored in staging/production) |

---

## 5. Orchestration quality

The Central Brain's planner and engine enforce these invariants:

### 5.1 Deterministic routing (no LLM decisions)

- **The planner never guesses an owner.** Step owners come from the workflow's registered step definitions and the spec's role-capability-workflow mappings (ADR-0005). If a pre-approval step has no executable capability, the entire plan is HELD and escalated to A03 (Orchestration Agent), never improvised.
- **Capability choice is deterministic:** mapped for (role, workflow) → platform compatible → implemented → authorized by sandbox policy. Tie-breaking: exact platform match over cross-platform, then lowest capability ID.

### 5.2 Publishing safety

- **Publishing roles never execute** while live publishing is OFF. Their steps are `BLOCKED_BY_POLICY` and the plan ends at a human approval gate. Steps that depend on a publication are `NOT_REACHED`.
- **Platform enable/disable is enforced by brand policy (W26).** A platform the brand's current policy version disables is refused (`DENY PLATFORM_DISABLED_BY_POLICY`) before any step runs.

### 5.3 Execution bounds

- **Time budget enforcement:** If the step count makes `executed_steps × attempts × step_timeout_s` exceed `total_timeout_s`, every step's timeout is reduced to fit (the total is never raised). Below `MIN_STEP_TIMEOUT_S` the plan is HELD instead of running with unsafe timeouts.
- **Bounded execution:** LangGraph is used only for bounded graphs *inside* an activity (ADR architecture rule). Temporal is the sole durable scheduler/state authority.

### 5.4 Security invariants

- Cross-brand memory access is denied by default; per-brand memory is the default
- Untrusted input is quarantined before processing
- Every event uses the K01 canonical envelope (tenant_id, property_id, task_id, correlation_id, idempotency_key)
- Deterministic code (never an LLM) decides: authN/authZ, tenant/brand scope, cost reservation, idempotency, approvals, publish authorization

### 5.5 Tested invariants

The following are verified by the backend test suite (3,451 tests at checkpoint #39):
- Disabled platforms cannot publish
- Cross-brand memory access denied
- Unauthorized actor denied
- Unapproved paid call denied
- Unapproved production action denied
- Duplicate execution never double-publishes
- Synthetic evidence rejected by gates
- Failed tasks recover per contract

---

## 6. Dependency-independent improvements remaining

**None in the capability registry.** All 44 non-executable capabilities are blocked by one or more of:
- External provider authorization (API keys, business accounts, credentials)
- Client scope decisions (platforms OFF/EXCLUDED)
- Governance gates (T47 independent review, T50 human GO, T51 canary)
- Owner/L00 routing decisions for PROPOSED proposals
- Website scope confirmation (B-12)

No capability can be advanced from its current classification without an external action.

---

## 7. Honest classification

**No fabricated evidence.** This audit is based on:
- Registry snapshot counts (verified: 65 roles, 185 capabilities, 34 workflows, 504 mappings)
- Runtime path sweep (`test_fm1_runtime_paths`: 0 unreachable triples)
- Backend test suite results (3,451/0 at checkpoint #39)
- Traceability matrix (1,217 triples, machine-generated by `tools/h0/build_traceability.py`)

All classifications are from the existing traceability matrix and remaining requirements document. No status was upgraded to make counts look better. The 141/185 executable count includes capabilities reachable only through PROPOSED routing proposals (OFF by default).

A32's non-executable status is by design (governance role, not a gap). The 6 not-live-validated capabilities have working mock paths but no real provider response has ever been processed.

---

*This audit was generated by an AI coding agent (Mission 40, Lane B). It requires independent human review per the standing directive. AI review does not replace the required independent human review (T47).*
