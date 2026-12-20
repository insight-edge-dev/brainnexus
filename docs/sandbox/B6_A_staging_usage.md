# B6 lane A — staging-evaluation usage readiness (sandbox, pre-T00) — 2026-12-20

Status: **IMPLEMENTED + TESTED (AI agent). REVIEW_PENDING: needs a named independent human reviewer.**
Not run against any provider. No paid call. No network. Approved cap 0. Commercial billing OFF.

Requirements this works toward (IDs from `docs/h0/REQUIREMENTS_TRACEABILITY.json`; status there stays PENDING):
- QA501-Q03-07 `SPEND_USAGE`: estimates and caps kept separate from actual usage; no paid call or reservation
  without approval; actual meter reconciled to task/rate/cap/reservation.
- QA501-Q05-05 `COST_QUALITY`: over-budget deny; no unsupported per-token cost.
- Must-test invariants: unapproved paid call denied, unauthorized actor denied, duplicate execution never double-charges.

## What

| Piece | File |
|---|---|
| Migration (3 append-only tables, forced RLS, SELECT/INSERT grant only) | `apps/backend/migrations/versions/0011_staging_usage.py` |
| Ledger, authorization, allow-lists, shutdown/resume, readiness, W29 read model | `apps/backend/src/brain_nexus/connectors/staging_usage.py` |
| Gateway hooks: shutdown, auth gate, account lock, usage records, readiness | `apps/backend/src/brain_nexus/connectors/provider_gateway.py` |
| W29 context item `staging_usage` (NON_BILLABLE) | `apps/backend/src/brain_nexus/agents/central_brain/usage_pipeline.py` |
| `--live` structured refusals (+ adapter enabled, `staging_readiness`) | `apps/backend/scripts/provider_smoke.py` |
| Unverified, commented model suggestions (no prices) | `apps/backend/config/providers.example.json` |
| Tests | `test_staging_usage_db.py`, `test_provider_smoke_live.py`, `test_openai_sdk_pin.py` |

The gateway order for a real request is (first failure wins; the existing ADR-0017 steps are unchanged):
scope → kill switch → **STAGING_SHUTDOWN** → idempotency → approved provider / routed model / known rate → cap, staged
limits, real flag, adapter (existing `_real_gate`) → **PROVIDER_NOT_ALLOWLISTED → HUMAN_AUTHORIZATION_MISSING →
BILLING_APPROVAL_NOT_INDEPENDENT → MODEL_NOT_ALLOWLISTED** → **account row lock** → per-request/run/daily → circuit →
concurrency → atomic reservation (total cap) → `RESERVED` record → attempts (**shutdown checked before each**) →
`SETTLED` (tokens, cost, `variance = cost − estimate`) | `RELEASED` | `UNCERTAIN` (never retried) → `RECONCILED`
(billing_approver with evidence). Corrections: `staging_usage.correct` appends a `CORRECTION` row. It needs a
`billing_approver` who is not the requester, plus evidence.

## Limits

- Mock traffic is not recorded in the staging ledger, and the staging shutdown does not affect it.
- `AUTHORIZER_ROLES = {"account_owner"}` is a PROPOSAL (owner decision).
- No HTTP endpoint for authorize/revoke/shutdown/resume/correct yet: they are Python functions (a follow-up router).
- `Usage` (main-owned `provider_types.py`) has no cached-input or reasoning-token fields. Wanted change:
  `Usage.cached_input_units: int | None = None` and `Usage.reasoning_units: int | None = None`. The adapter would
  fill them from `input_tokens_details.cached_tokens` and `output_tokens_details.reasoning_tokens`.
- The W29 finalizer does not yet print the staging summary in its approval payload. The W29 finalize unit test uses
  a fake connection without query results, so this needs a coordinated change.

## Proposed ADR text (for DECISIONS.md, main session)

ADR-00xx (PROPOSED): A staging-evaluation real-provider request needs all of the following:
- a named-human authorization record (append-only, with a model allow-list, an expiry and evidence);
- an independent billing approval: the `spend_limits` approver differs from both the requester and the authorizer;
- every existing ADR-0017 gate.
Its usage is recorded only in a NON_BILLABLE append-only ledger, separate from commercial billing and from W29 metered
lines. An emergency shutdown denies before the reservation and before every attempt.

## Rollback

`git revert` the lane commits. The migration downgrade drops the three tables (`alembic downgrade 0010_provider_requests`
on a disposable DB only; never on `bn_sandbox_dev` without the owner).
