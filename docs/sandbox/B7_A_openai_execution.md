# B7 lane A — OpenAI execution path and Central Brain staging evaluation (sandbox, pre-T00) — 2026-12-20

Status: **IMPLEMENTED + TESTED (AI agent), REVIEW_PENDING.** A named independent human reviewer is still needed.
This work made no real provider call and no network call. No spend. The approved cap is 0. Paid execution is OFF.
Every real evaluation is refused, and the refusal lists every missing gate.

Requirement IDs (from `docs/h0/REQUIREMENTS_TRACEABILITY.json`; their status there stays PENDING):
- QA501-Q03-07 (estimates and caps kept apart from actual usage; reconciliation)
- QA501-Q05-05 (over-budget deny; no unsupported cost)
- QA501-Q08-01 and QA501-Q08-02 (typed structured output; instructions isolated from data)
- QA501-Q06-02 (model output is not corroboration)

## What

| Piece | File |
|---|---|
| Purpose routing (10 purposes), docs-read candidates, readiness warnings | `connectors/model_routing.py` (`PURPOSES`, `purpose_routes_from`, `resolve_purpose`, `purpose_readiness`) |
| Template: `purpose_routes` with candidates (`DOCS_READ_UNVERIFIED`, source URL, read date, informational docs-read prices); every `model_id` and rate is still null | `config/providers.example.json` |
| Run handle: each request takes its own reservation through `ProviderGateway.execute`, with a run ceiling; it halts on the first refusal, failure or uncertain charge | `connectors/provider_gateway.py` (`RunExecuteHandle`, `estimate_request`; additive) |
| Reports, failure classes (`FailureClass`), JSON artifact store, real-run gates, two-request smoke plan | `connectors/staging_eval.py` |
| Evaluation runner for the 12 intelligence tasks (mock = synthetic step reservation + `BudgetedHandle.execute`; real = `RunExecuteHandle`) | `agents/central_brain/intelligence/evaluation.py` |
| Provider-facing strict output schema + null cleanup (see Finding) | `agents/central_brain/intelligence/provider_schema.py` |
| API `/sandbox/v1/staging-eval` | `sandbox/staging_eval_router.py` (+ 1 import and 1 include line in `app.py`) |
| CLI (dry by default) | `scripts/staging_eval.py` |
| `image_response_format: null` now really omits `response_format` (it used to fall back to the default) | `connectors/adapters/openai_adapter.py` (`adapter_config_from`) |
| Tests | `tests/test_b7a_staging_eval.py` (41, DB-free), `tests/test_b7a_staging_eval_db.py` (9, throwaway DB) |

**Finding (fixed for the evaluation path):** `ModelTask.json_schema()` returns the raw pydantic schema, which
contains `$defs`. The gateway's fail-closed subset rejects `$defs`. As a result, all 12 "model-ready" tasks were
refused with `REQUEST_INVALID` before reaching any adapter; the B6 tests used a fake handle and did not show this.
`GatewaySchemaHandle` fixes it in three steps:
1. It sends a derived strict schema: refs inlined, objects closed, every property required, optional properties
   nullable, and only steering keywords kept.
2. It removes the nulls that this relaxation allowed.
3. The task's strict pydantic model still validates the output, as before.
Main should decide whether the engine wraps `rt.handle` the same way for every handler (see "Wanted").

## Endpoints (for lane G; all need an internal principal, a client principal gets 403; every POST needs an `Idempotency-Key`)

| Method / path | Response model | Notes |
|---|---|---|
| `GET /sandbox/v1/staging-eval/readiness` | `StagingEvalReadiness` | `real_execution`, `ready_for_real_run`, `missing[{code,detail}]`, `purposes[]` (status, candidates, warnings), `tasks[]` (12, route/refusal), `warnings`, `approved_cap_microcredits`, `proposed_initial_cap_usd`, `sdk` |
| `GET /sandbox/v1/staging-eval/smoke-plan` | `StagingSmokePlan` | 2 requests, worst case (UNKNOWN today), indicative docs-read bound, `network_calls: 0` |
| `POST /sandbox/v1/staging-eval/evaluations` | `EvalReport` | body `{mode: "mock"\|"real", task_kinds?, max_microcredits?}`; the report is persisted |
| `GET /sandbox/v1/staging-eval/evaluations` | `StagingEvalReportList` | the tenant's report summaries, newest first |
| `GET /sandbox/v1/staging-eval/evaluations/{report_id}` | `EvalReport` | 404 outside the tenant or brand |
| `GET /sandbox/v1/staging-eval/usage?days=30` | `StagingUsageSummary` | NON_BILLABLE ledger summary |
| `POST …/authorizations` | `StagingControlResult` | named human authorizer (`account_owner`, PROPOSED); expiry ≤ 7 days by default |
| `POST …/authorizations/revoke` | `StagingControlResult` | any principal of the tenant |
| `POST …/shutdown` | `StagingControlResult` | any principal of the tenant |
| `POST …/resume` | `StagingControlResult` | only a human authorizer or `billing_approver` (others get 403, and the attempt is audited) |
| `POST …/corrections` | `StagingControlResult` | only a `billing_approver`, with evidence; SELF_APPROVAL gives 403 |

Reports are stored in `BN_STAGING_EVAL_DIR`. The default is `.local/staging_eval`, which git ignores. There is one
subdirectory per tenant, named by a hash of the tenant id.

## Readiness today (template config, test DB)

Every one of the 10 purposes is `PENDING_OWNER`. Every one of the 12 tasks is `model_ready` with no route.

Missing gates:

- `REAL_EXECUTION_DISABLED`
- `PROVIDER_NOT_APPROVED`
- `NO_APPROVED_SPEND_CAP`
- `BILLING_APPROVAL_MISSING`
- `HUMAN_AUTHORIZATION_MISSING`
- `ROUTE_OR_PRICE_UNKNOWN`
- `ADAPTER_DISABLED`
- `CREDENTIAL_ABSENT` (in this worktree)
- `ADAPTER_NOT_REGISTERED` (in tests)

Warnings:

- Speech: every TTS model found in the docs is deprecated, with shutdown on 2027-01-06 (17 days away). The documented replacement is `gpt-realtime-2.1-mini`. No current dedicated TTS model was found.
- Image naming: the image guide names `gpt-image-2.5-*`, while the pricing and models pages name `gpt-image-2.6-*`.
- `gpt-image-2` shuts down on 2027-02-10, and `gpt-5.4-nano` on 2027-04-01.
- Image and speech cost: the gateway can only bound a per-image or per-character rate. Token-priced media output is refused as `COST_UNKNOWN`.
- Image parameter: check whether the chosen image model accepts `response_format`.
- The economical model must support strict structured outputs.

SDK: `openai==3.63.0`. I checked by introspection (`test_installed_sdk_supports_every_operation_the_adapter_uses`)
that the adapter can perform text, structured, reasoning, embeddings, image and speech requests. The adapter
already implemented all of them (B5). The existing MockTransport tests run each one end to end through the SDK.

## Remaining human steps (in order; no agent does any of them)

Follow `docs/sandbox/OPENAI_STAGING_EVALUATION.md` steps 1–12. The main ones:

1. The owner verifies the candidates against the official pages.
2. In `.local/providers.json`, the owner sets `purpose_routes[].model_id`, `source: OWNER_VERIFIED` and `verified_at`. They also add routes for text and structured `simple` (the smoke test needs them), OWNER_VERIFIED rate snapshots, and `providers.openai.enabled: true`.
3. The owner records the registry decision `APPROVED` in `.local/provider_gateway.json`.
4. The owner puts the key in the root `.env` using an editor.
5. A named human authorization, through `POST …/authorizations`.
6. An independent `billing_approver` writes the APPROVED `spend_limits` row (USD 5 PROPOSED; the conversion to microcredits is still PENDING_OWNER).
7. A written, dated human GO.
8. Set `BN_PROVIDER_REAL_ENABLED=1` only for the run.
9. Run `provider_smoke.py --live …` (2 requests).
10. Run `POST …/evaluations {"mode": "real", "max_microcredits": N}`.
11. Reconcile, revoke, and rotate the key.

## Limits / not done

- No paid request was made. The real path is tested only with an in-process fake adapter (`synthetic=False`) and test-DB approvals.
- Mock reports are synthetic and can never satisfy a gate. `evidence_eligible` is only a precondition: it still needs independent review.
- Mock answers from `MockAdapter` usually fail evidence provenance, so most mock items end as `FALLBACK` with `OUTPUT_INVALID`. This is the honest result, not a quality measure.
- The quality checks are deterministic: schema, provenance, length, task semantics, guard. No LLM judge is used.
- I could not verify offline which JSON Schema keywords OpenAI's strict mode accepts. `strict_schema` keeps only a conservative set, and the owner must verify it.
- `provider_setup.configure_gateway` (not owned by this lane) still uses `model_routing.resolve`. The evaluation path pre-routes by purpose itself.

## Wanted from main (not edited; outside lane ownership)

- `provider_setup.configure_gateway`: use `model_routing.resolve_purpose(request, purpose_routes_from(data), routes, rates)` in the resolver.
- The engine (or `model_tasks.run_model_task`): wrap the handle in `GatewaySchemaHandle`. Without it, any handler that calls a brain task in provider mode is refused with `REQUEST_INVALID`.
- `provider_types.Usage`: `cached_input_units` and `reasoning_units` (carried over from B6).
- No migration is needed: reports are JSON artifacts, and usage goes to the existing `staging_usage_records`.
- Contracts: regenerate them (10 new paths under `/sandbox/v1/staging-eval`).
- Nav entry: "Staging evaluation" → `/staging-eval` (readiness, smoke plan, reports, controls).

## Proposed ADR text (not added to DECISIONS.md)

"ADR-proposed: The provider-facing output schema of a model task is derived deterministically from its pydantic
model. The derivation keeps a closed object structure, requires every property, makes optional properties nullable,
and keeps only steering keywords. The strict pydantic model still validates the output afterwards. A relaxed
provider schema therefore never widens what is accepted."

## Rollback

`git revert` the lane commits. Everything is additive:
- the new modules;
- the `purpose_routes` block in the template;
- the two `app.py` lines;
- `RunExecuteHandle` / `estimate_request` at the end of `provider_gateway.py`;
- the purpose section at the end of `model_routing.py`.

There is no migration and no data. Delete `.local/staging_eval/` to remove the reports.
