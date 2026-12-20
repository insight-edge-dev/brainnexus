# Provider gateway (batch 5, lane A) — sandbox, pre-T00

Status: IMPLEMENTED + TESTED in the sandbox. This is the prototype of **PROPOSED** ADR-0017. It is not VERIFIED: that
needs an independent reviewer. Production is on HOLD, paid provider execution is OFF and the real spend cap is 0.
No real provider request has been made.

## Modules
| File | Role |
|---|---|
| `connectors/provider_gateway.py` | `ProviderGateway.execute` / `reconcile` / `health_report` / `register_adapter_factory`, plus `BudgetedHandle.execute`. The legacy `reserve`, `call_reserved`, `settle`, `invoke` and `generate` behave as before. |
| `connectors/gateway_policy.py` | `GatewaySettings`, local config loader, real-execution switch, backoff, cost estimation, request/response validation, JSON-Schema subset, `safe_text` redaction |
| `connectors/circuit_breaker.py` | Per-provider circuit breaker (CLOSED/OPEN/HALF_OPEN) and non-blocking concurrency limiter |
| `connectors/mock_adapter.py` | Deterministic `MockAdapter` for every `Operation`, with synthetic rates and a fault-injection script |
| `sandbox/providers_router.py` | `GET /sandbox/v1/providers`. Read-only; client principals get 403. |

## `execute` order (first failure wins; every outcome audited with the request correlation id)
1. **Scope.** The principal is the authority. The request's own tenant/brand must also match it.
2. **Routing.** `route_resolver` runs when `model_id` is unset; a refused route returns `ROUTE_REFUSED`. Then request validation: `REQUEST_INVALID`.
3. **Kill switches**, checked in order: global → tenant → provider → worker. They are checked again before **every** attempt, including between retries.
4. **Idempotency** over `provider_requests` UNIQUE (tenant, key):
   - SUCCEEDED → the stored outcome is replayed and the adapter is not called.
   - PENDING/SENT → `DUPLICATE_IN_FLIGHT`.
   - UNCERTAIN → HOLD `UNCERTAIN`.
   - FAILED/RECONCILED → structured refusal.
   - A concurrent UNIQUE race → `DUPLICATE_IN_FLIGHT`.
5. **Provider approved and cost known.**
   - The provider must be approved: `PROVIDER_NOT_APPROVED`.
   - A real request needs a routed model: `MODEL_NOT_ROUTED`.
   - An admissible rate is required. A real request needs an `OWNER_VERIFIED` rate; mock uses its `SYNTHETIC` rate.
   - The cost must be estimable from that rate.
   - Otherwise the result is `COST_UNKNOWN`.
6. **Cap and budgets.**
   - Mock: the synthetic cap and optional `mock_limits`.
   - Real: an approved `spend_limits` row (independent `billing_approver`, PRIVATE_ACTUAL, unexpired, cap > 0). It also needs `purpose='staging_evaluation'` and non-null per-request, per-run and daily limits. Otherwise the result is `NO_APPROVED_SPEND_CAP` or `STAGED_LIMITS_MISSING`.
   - `BN_PROVIDER_REAL_ENABLED=1` is required, and `BN_ENV=test` never counts. Otherwise: `REAL_EXECUTION_DISABLED`.
   - A registered factory is required: `ADAPTER_NOT_REGISTERED`.
   - Budget checks give `BUDGET_REQUEST_EXCEEDED`, `BUDGET_RUN_EXCEEDED` or `BUDGET_DAILY_EXCEEDED`.
7. **Circuit breaker and concurrency limit.** Refusals here are `CIRCUIT_OPEN` or `CONCURRENCY_LIMIT`, and no reservation is created.
8. **Adapter.** Only now is a real factory invoked. `real_adapter_constructions` counts every construction. `UNSUPPORTED_OPERATION` is refused here.
9. **Atomic reservation** of the estimate (`CAP_EXCEEDED`), then the `provider_requests` row is written as PENDING.
10. **Attempts.**
    - Before each attempt the row is set to `SENT` and `provider.attempt_started` is audited.
    - `timeout_s` is the smaller of the request/provider timeout and the time left before the total deadline.
    - Success: the response is validated per operation. The actual cost is usage × rate. If usage is missing, the reserved estimate is kept and `cost_status=ESTIMATED`. The cost is settled and the row set to SUCCEEDED. A bounded, redacted response summary goes into the audit record.
    - Retryable errors are retried with full-jitter exponential backoff, honouring Retry-After (capped). Retryable means `CONNECT_TIMEOUT`, `RATE_LIMITED` or `SERVER_ERROR` with charge `NONE`. Retries stop at `max_attempts` (default 3), the total deadline, an open circuit, cancellation or a kill switch. The reservation is then released and the row set to `FAILED_NOT_CHARGED`.
    - `QUOTA_EXHAUSTED`, `AUTHENTICATION`, `INVALID_REQUEST` and `CONTENT_POLICY` are never retried.
    - These cases are treated as **uncertain**: `READ_TIMEOUT`; any error with charge POSSIBLE/UNKNOWN/CONFIRMED; an invalid response; an unclassified adapter exception; an actual cost that would exceed the cap. They are never retried. The reservation and the row become `UNCERTAIN`, the amount stays reserved, and `provider.uncertain` is audited.
11. **`reconcile(p, key, actual_cost_microcredits=…, evidence_ref=…, actor=…)`**
    - Requires the `billing_approver` role and a non-secret evidence reference.
    - A human requester can never reconcile their own request (`SELF_APPROVAL`, R16-02).
    - With an actual cost: settled through a `reconcile` ledger entry, within the cap; otherwise `RECONCILE_EXCEEDS_CAP` (owner decision).
    - With `None`: released, as evidence of no charge.

Every error message and audit text passes through `core/redaction.py`. An API-key-shaped string from an adapter never reaches the audit log, the logs or the outcome (tested).

## Local configuration (git-ignored; never committed)
`.local/provider_gateway.json` (or the `BN_PROVIDER_GATEWAY_CONFIG` path) is read only by
`load_gateway_settings()`. It is never read implicitly under `BN_ENV=test`, and a default `ProviderGateway()` never reads it.
It holds non-secret settings only. A secret-like value makes the loader refuse the file.

```json
{
  "max_attempts": 3,
  "total_deadline_s": 120,
  "timeouts": {"openai": {"connect_timeout_s": 5, "request_timeout_s": 60}},
  "max_concurrency": {"openai": 1},
  "credential_refs": {"openai": {"env_var": "OPENAI_API_KEY"}},
  "registry_decision_overrides": {"openai": "APPROVED"}
}
```
`registry_decision_overrides` is the only way to lift `openai` from `CORE_AFTER_APPROVAL`, and it is an owner decision that has not been made.
Even with the override, a real call still needs every item below:
- an approved `spend_limits` row created by an independent billing approver, with staged limits;
- `BN_PROVIDER_REAL_ENABLED=1`;
- an `OWNER_VERIFIED` rate;
- a routed model id;
- a registered adapter factory.

## Health
`GET /sandbox/v1/providers` → `ProviderHealthList`:
- `items[]`: `provider_id`, `kind`, `decision`, `enabled`, `configured`, `circuit_state`, `last_error_kind`, `supported_operations`, `approved_cap_microcredits`, `real_calls_total`, `synthetic`;
- `real_execution`;
- `checked_at`;
- `synthetic: true`.

`configured` only means that a credential *reference* is configured. No value is ever read or returned.

## Design only: future "staging usage mode" for W29 (NOT implemented, NOT approved)
Today W29 `POST /usage/records` refuses any non-synthetic line with non-zero or unknown quantity (`REAL_SPEND_DENIED`). That refusal stays unchanged. A future, separately approved mode would work as follows:
1. **Gateway-originated records only.** A real usage line is admissible only when it is derived from a `provider_requests` row in state SUCCEEDED or RECONCILED, matched by `(tenant, provider, request_id, reservation_id)`. Free-form API intake of real usage stays refused.
2. **Separate authorization.** A distinct owner-approved flag, such as `spend_limits.purpose='staging_evaluation'`, plus a new signed approval reference. The flag would be checked by W29, not just by the gateway. Without it, the refusal stands.
3. **Metering.** Usage units come from the provider response and cost from the pinned `RateSnapshot.version`. Unknown usage stays UNKNOWN and is never 0. Uncertain requests are metered only after reconciliation, using the evidence reference.
4. **Invoice reconciliation.** Provider invoice and usage exports are matched against gateway rows per day. Any discrepancy pauses the provider through its kill switch and opens a billing-owner escalation.
5. **Tests before enabling.**
   - The real-usage refusal still holds when the flag is absent.
   - A replayed record never double-meters.
   - A metered amount can never exceed the reservation without a reconcile entry.

## Known limitations / schema needs (owner: main session)
- `provider_requests` has no `run_id` or requester columns. The per-run budget uses the reservation key prefix `pr:<sha256(run_id)[:16]>:`, and the requester comes from the `provider.requested` audit detail. Suggested schema change: `run_id`, `requested_by` and `requested_by_human` columns.
- There is no response-summary column. Duplicate replays read the bounded summary from the `provider.succeeded` audit record. Large responses, such as embeddings over 4096 floats or bodies over 32 KB, are not replayable and return `DUPLICATE_SUCCEEDED` with `response=None`.
- There is no `FAILED_CHARGED` state. An answered-but-invalid response is held as UNCERTAIN with charge CONFIRMED.
- `ProviderError` has no kinds for duplicate, uncertain or cost-unknown. The gateway puts the precise code in `GatewayOutcome.reason`.
- Circuit, concurrency and `real_calls` are per process and in memory.
