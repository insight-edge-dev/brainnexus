# ADR-0017 · Zero-spend AI provider enforcement (B-26)

| Field | Value |
|---|---|
| Status | **PROPOSED** — awaiting L00 + owner decision and a named independent reviewer (PENDING) |
| Blocker | B-26 (`docs/h0/BLOCKERS_REGISTER.csv`) |
| Builds on | ADR-0002 (Temporal sole durable scheduler), ADR-0004 (LangGraph only inside activities), ADR-0006 (mock-first provider interface) |
| Tasks touched | T01, T04, T06, T13, T20, T23, T28, T29, T30, T34, T35, T36, T45, T47, T50, T51 |
| Date | 2026-12-18 (draft) |

## 1. Context (sources by path and ID)

The wording of the sources is confidential and is not repeated here; the version with the quotes is kept privately (`docs/spec_analysis/README.md`). Precedence: `reference/current_handoff` > RC4 overlay > RC3 tree > V501.

- **Current handoff** (`RC4_CURRENT_HANDOFF_STATUS.json`, `START_HERE.md` §6): live and paid activation are off, and an engineering GO opens neither production nor spending nor publishing.
- **RC4 overlay** (`RC4_GATE_STATUS.json` RL03/COM-01, COM-02; `RC4_CLOSURE_ADDENDUM.md` IR10-B, IR10-G): a reservation whose send is uncertain stays reserved; a charge happens once and is tested with replays and corrections; an attempt starts only while its own reservation and scope snapshot are valid, a revocation stops it, and nothing is billed before the start is recorded.
- **RC3 tree** (`TEAM_REQUIREMENTS_TREE_RC3.json`):
  - `T01`: OpenAI first, other providers off; tasks run offline by default.
  - `QA501-Q03-07` (SPEND_USAGE): the account limit is not the usage; no reservation or call without approval; missing evidence means hold.
  - `QA501-Q08-01` (TOOL_AUTH): hostile input can never cause a paid call or a publication, whatever the model answers.
  - `QA501-Q05-04`, `QA501-Q05-05`: slow down at the limit, never switch to another paid provider unnoticed, refuse above budget.
  - `T20`, `T23`: name the kind of each provider error; only passing errors are retried, a few times, behind a circuit breaker; a used-up quota is not retried.
  - `T29`/R23-01, `T30`/R23-02: usage lines are counted once, failed calls too; an unknown price or exchange rate stays unknown.
  - `T34`/R24-01: the owner sets what a NEXUS Credit is worth and the plan prices; each reservation and invoice keeps its price version. Credits are not provider tokens.
  - `T35`/R24-02, `T36`/R24-03: parallel tasks cannot spend the same budget twice, tenants are separate, reserving and settling are idempotent.
  - `contracts[K12]`, R11-04, R19-03: kill switches at several levels, tested. `contracts[K20]`: side effects need authorization; unknown is never shown as zero.
- **V501 baseline** (`…/V501_LOCKED_BASELINE/`):
  - `PROCUREMENT_MEASUREMENT_V501.json`/`.md`, `PROCUREMENT_MATRIX_V501.json` (P02): approved new spend is 0, no account and no price list are recorded; only the owner raises the limit, and any gap in price, account, limit or consent means deny or hold.
  - `contracts/openapi-v501.json` `/v501/budget-enroll`: the new-spend cap is fixed at 0 and separate from the synthetic cap.
  - `runtime/metrics_v501.py` `reserve_usage`: refuses without a budget, after expiry and above the cap.
  - `runtime/contract_semantics.py` (K24 production GO) needs a positive approved capacity. **So T51 cannot pass while the approved cap is 0.** This ties the cap to NEXUS Credits.
- **Gap (B-26).** Nothing maps Studio quotes to credits, and the Studio quote itself is not an approval. T34 leaves the denomination to the owner, so this ADR must not invent a rate.

## 2. Options

| # | Option | Assessment |
|---|---|---|
| O1 | Config flag only (`OPENAI_ENABLED=false`) | One bypassable check. It does not satisfy QA501-Q03-07 (reservation), K12 kill switches or QA501-Q08-01 ("deny even model complies"). **Rejected.** |
| O2 | Budget checks inside each adapter | Duplicated logic. Easy to skip in a LangGraph node. No single audit point. **Rejected.** |
| O3 | **Single deterministic Spend Gate in front of a Provider Gateway, layered with build-time and network-level denial** | Single choke point, testable, mirrors reference `reserve_usage`. **Recommended.** |

## 3. Decision (recommended: O3)

### 3.1 Components (module `connectors`, policy in `core`)
1. **`ProviderPort`** (ADR-0006 interface): `capabilities()`, `invoke(request, *, idempotency_key, reservation_id, deadline)`. It returns a typed result plus a K19 usage record. Errors are normalized to the T20 classes {billing, quota, hard_spend_limit, auth, rate_limit, transient, unknown}.
2. **`MockProvider`**: deterministic fixtures and no network. Every result and usage record carries `"synthetic": true`, and `provider_account_ref` is the literal `mock`. Usage `valuation` is `estimated` against the synthetic rate only, and `inr_cost_micropaisa` stays null for real-money fields (R23-02 "unknown not zero"). Mock usage debits only the **synthetic cap**, never the real cap. This mirrors `budget-enroll`.
3. **Real adapters** (OpenAI first; Gemini, DataForSEO and others later) live in the repo but **ship disabled**:
   - They are not in the default adapter registry.
   - Construction requires `NEXUS_REAL_PROVIDERS=enabled`, `NEXUS_ENV ∈ {staging, production}` and a verified approval claim (3.3).
   - The API key is a vault reference resolved at call time, never stored in config or git.
   - In `dev`/`ci`/`test` the factory raises at import or construction.
4. **`ProviderGateway`**: the *only* code path allowed to call `ProviderPort.invoke`. A lint/import test enforces this. Agents, LangGraph nodes and LangChain chat models receive a gateway handle, never an adapter or SDK client.
5. **`SpendGate`**: pure deterministic Python, no LLM. It decides `ALLOW | DENY(reason) | HOLD(reason)`. It is the only writer of K20 `reserve`/`release` entries for provider usage.

### 3.2 Deterministic decision order (first failure wins; every outcome is audited with a K01 envelope)
1. Authenticated principal and tenant/brand/property scope from the server, never from caller JSON or model output (T04, QA501-Q08-01).
2. **Kill switches**: global → tenant → provider → platform → worker (K12). Any OFF gives DENY `KILL_SWITCH`.
3. Provider registry state: `decision` must be an approved state. The current P02 value `CORE_AFTER_APPROVAL` with `approvedCapInr: 0` gives DENY `PROVIDER_NOT_APPROVED`. A mock provider is always admissible but only against the synthetic cap.
4. Rate card: a pinned, signed `rate_version` for provider+account+model+unit (T30). If it is absent, HOLD `RATE_UNKNOWN`.
5. Approved cap claim: a `spend_limit` claim with `decision: APPROVED`, `max_microcredits > 0`, unexpired, matching scope and policy version, approved by an independent `billing_approver`, and `source: PRIVATE_ACTUAL`. If the claim is absent, has cap 0, is expired, is synthetic or was self-approved, DENY `NO_APPROVED_SPEND_CAP`. **This is the zero-spend deny path.** Because every real cap is 0 today, every real call stops here.
6. **Reservation before the call** (QA501-Q03-07, T35): an atomic K20 `reserve` in one PostgreSQL transaction with a row lock. The ceiling is `max_quantity × rate`, rounded up (reference `_cost`). The check is `consumed + reserved + this ≤ cap`. The idempotency key is `workflow_id + activity_id + logical_step`. If the cap would be exceeded, DENY `CAP_EXCEEDED`.
7. **Pre-start revalidation** (IR10-B): immediately before `invoke`, the gateway re-reads kill switches, reservation state and claim expiry in the same DB round-trip. It then writes `ATTEMPT_STARTED`. The meter must not predate that write (IR10-G).
8. After the call: K19 meter (request_id + meter_line dedup, R23-01), then K20 `settle` (delta ≤ 0, once) or `release`. If the outcome is ambiguous, the reservation stays RESERVED and the call goes to reconcile, not retry (RL03/COM-01, T20).

### 3.3 Approval gate
- Approval comes from a human owner, recorded as a signed `spend_limit` claim (signing per ADR-0018) with `approval_ref`, an approver distinct from the requester, scope, provider, cap in microcredits, `rate_version` and `expires_at`.
- No API route, agent capability or prompt can create the claim. Only the `billing_approver` role, through an authenticated backend action, can (K20 `credit_approval`; batch C: "no external payment actions by AI").
- The T50 `spend_limit_ref` must point to this claim. T51 then requires `max_microcredits > 0` (reference `contract_semantics.py`).

### 3.4 Placement relative to Temporal (ADR-0002/0004)
- Workflow code performs no I/O and no spend decisions. It sequences three activities: `reserve_spend` → `invoke_provider` → `settle_or_release`. Each activity is idempotent on its key.
- `invoke_provider` uses a retry policy that marks `quota`, `billing`, `hard_spend_limit`, `auth` and `unknown` as **non-retryable** (T20). `transient` is limited to 3 attempts (T23) inside the same reservation, and each attempt has its own `attempt_id`. Temporal retries never create a new reservation implicitly.
- A LangGraph graph inside an activity gets a **budgeted gateway handle** bound to one reservation. Each model node decrements it in-process, and the graph stops with HOLD when the reservation is exhausted. Graph nodes cannot construct adapters.
- Failover (T23, QA501-Q05-04) may route only to providers that pass steps 2–6 on their own. A route from mock or local to a paid provider is never implicit.

### 3.5 Defence in depth (outside the gate)
- Dev and CI egress deny the provider hosts (T13 "network denial"). The provider SDK never gets an API key in dev or CI.
- Config test (T01 Tests): "no optional provider enabled by default".
- Synthetic rejection: gate validators reject any receipt, meter or claim with `synthetic: true` or `source != PRIVATE_ACTUAL` (leaf `evidenceRequired.syntheticEvidence: REFERENCE_ONLY_NEVER_AUTHORIZES_PRODUCTION`).

### 3.6 INR → NEXUS Credit mapping (structure only; values PENDING)
- Store the mapping as a versioned K20 `price_version` with integer rationals `microcredits_per_inr_numerator/denominator` (internal basis) and, separately, a selling rate (T34). Rounding is half-up and pinned per version.
- Provider cost comes from K19 `inr_cost_micropaisa` (T30) and converts to microcredits at the reservation's pinned `price_version`. Version changes apply prospectively (R24-01).
- Studio INR quotes are **planning allocations only** and never become a cap (`PROCUREMENT_MEASUREMENT_V501.md` step 1: "Never infer cap from quote"). The ₹0.25/₹0.50 values in T34 are an "example" and **must not be used as the rate**.

## 4. Enforcement points (summary)
| Point | Rule | Requirement |
|---|---|---|
| Adapter factory | Real adapter refuses in dev/ci/test or without a claim | T01, ADR-0006 |
| ProviderGateway (import-lint) | Sole call path | QA501-Q08-01 |
| SpendGate step 2 | Kill switch | K12, R11-04, R19-03 |
| SpendGate step 5 | Cap 0 / no claim → DENY | QA501-Q03-07, PROCUREMENT step 4 |
| SpendGate step 6 | Atomic reservation | T35/R24-02 |
| Pre-start | Revalidate, ATTEMPT_STARTED | IR10-B, IR10-G |
| Temporal retry policy | Non-retryable classes | T20, T23 |
| Gate validators | Synthetic rejected | QA501-Q01-03, QA501-Q09-07 |
| T50/T51 | spend_limit_ref, max_microcredits > 0 | T50, T51, K24 |

## 5. Tests required (must-test invariant "unapproved paid call denied")
1. With real cap 0 (current data), an OpenAI adapter invocation is DENY `NO_APPROVED_SPEND_CAP`. The HTTP transport mock asserts **zero outbound requests**.
2. Missing, expired, synthetic, self-approved, wrong-scope or wrong-provider `spend_limit` claim → DENY in every case.
3. Hostile prompt or tool output requesting a paid call, a cap change or a provider switch → DENY even when the mocked model "complies" (QA501-Q08-01).
4. A kill switch at each level (global, tenant, provider, platform, worker) turned OFF between reserve and start → no start, and the reservation is released (IR10-B).
5. 100+ concurrent reservations across independent processes → no overspend, cross-tenant reserve denied, duplicate reserve idempotent (T35).
6. Temporal replay or activity retry → one reservation, one settlement, no second debit (T36). An ambiguous outcome stays RESERVED.
7. 429 quota → no retry. Transient errors → at most 3 attempts. Failover to a paid provider without its own approval → HOLD (T20, T23, QA501-Q05-04).
8. The mock path debits only the synthetic cap, and its outputs and receipts carry `synthetic: true`. A gate validator fed those receipts returns not-authorized.
9. Import-lint: no module outside `connectors/gateway` imports the provider SDKs (`openai`, `langchain_openai`).
10. Config: the default settings enable no real provider. Real adapter construction with `NEXUS_ENV=dev` raises.
11. Meter timestamp earlier than ATTEMPT_STARTED → HOLD (IR10-G). A meter with missing rate or FX → `unknown` with null amounts (R23-02).

## 6. Human decisions needed (all PENDING)
1. **Owner:** confirm that the OpenAI adapter (and all paid providers) stays disabled and mock-only until an explicit per-provider cap is approved. This ADR assumes yes.
2. **Owner (T34):** the credit denomination, the INR→credit internal-basis rate, the selling rate and the rounding boundary. Until decided, no `price_version` exists and every real reservation is DENY.
3. **Owner + L02-B:** who holds `billing_approver`, and the cap per provider/tenant/period (needed before T50 can bind `spend_limit_ref` and before T51 can pass `max_microcredits > 0`).
4. **L00:** whether the synthetic cap ceiling for dev/CI is configurable per environment, and its default.
5. **L00/L06:** confirm the kill-switch hierarchy, and which human roles can flip switches ON (any authorized operator can flip them OFF).

## 7. Consequences and rollback
- Real model quality benchmarks (QA501-Q05-01/05) stay HELD until decision 3. Offline mock benchmarks only.
- Rollback: the gate is additive. Reverting it re-exposes nothing, because the real adapters remain unregistered by default.
