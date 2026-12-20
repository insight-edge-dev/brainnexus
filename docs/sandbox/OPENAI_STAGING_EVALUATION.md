# OpenAI staging evaluation — preparation (sandbox, pre-T00) — 2026-12-19, batch 5 lane B

Status: **prepared by an AI agent. Not run, not approved, not a procurement decision, not gate evidence.**
Spec position: procurement P02 `CORE_AFTER_APPROVAL`, owner L02-B ("primary reasoning, research, imagery, speech as
applicable; use mocks now; procurement cap and model/rate snapshot before use"). Production HOLD · paid provider
execution OFF · real spend cap 0.

## What exists (code, all DB-free tested with zero sockets)

| Piece | File |
|---|---|
| Adapter (`OpenAIAdapter`, disabled by default, SDK `max_retries=0`) | `apps/backend/src/brain_nexus/connectors/adapters/openai_adapter.py` |
| Sandbox media store (sha256, `mock://` refs) | `apps/backend/src/brain_nexus/connectors/adapters/mock_media.py` |
| Structured-output validator (fail-closed subset) | `apps/backend/src/brain_nexus/connectors/json_subset.py` |
| Model routing + rate snapshots + worst-case bound | `apps/backend/src/brain_nexus/connectors/model_routing.py` |
| Config templates (no model names, no prices) | `apps/backend/config/providers.example.json`, `apps/backend/config/provider.env.example` |
| Smoke script (dry-run default) | `apps/backend/scripts/provider_smoke.py` |

Supported operations (verified in the installed `openai==3.63.0`): text, structured (JSON schema, strict), reasoning
(effort), embeddings, image generation (inline base64 only), speech, image input as content parts. **Video: not
supported** (no contract operation, nothing approved).

## Local files (git-ignored; verified with `git check-ignore`)

The central settings layer (`docs/operations/CONFIGURATION.md`) applies from Batch 6.

| File | Content | Created from |
|---|---|---|
| `.env` (repository root) | `OPENAI_API_KEY=<key>`, `BN_PROVIDER_REAL_ENABLED=0`, `BN_PROVIDER_CONFIG=.local/providers.json` | `.env.example` |
| `.local/providers.json` | owner-verified model ids per (operation, complexity), rate snapshots, `providers.openai.enabled` | `apps/backend/config/providers.example.json` |
| `.local/provider.env` | **legacy** (Batch 5); still read at lower precedence than the root `.env`. Move its key to `.env`, then delete it. | n/a |

## Secure API key setup (owner, locally; never in chat, never on a command line)

From the repository root (Git Bash; PowerShell: `.\dev.ps1` instead of `./dev.sh`, `Copy-Item` instead of `cp`):

```bash
cp .env.example .env
mkdir -p .local && cp apps/backend/config/providers.example.json .local/providers.json
git check-ignore -v .env .local/providers.json   # both must be reported as ignored
```

1. Open `.env` **in an editor** and paste the key after `OPENAI_API_KEY=`. Do not use `echo`, `export` or `set` with the key (shell history). Do not `cat` the file, and do not commit it. Keep `BN_PROVIDER_REAL_ENABLED=0`.
2. Recommended at the provider console (owner action):
   - a project-scoped key;
   - a project budget or usage limit at or below the approved cap;
   - key rotation after the evaluation.

**Presence checks:** these print only `present` or `absent` and a source name, and make no network call:

```bash
./dev.sh config check
apps/backend/.venv/Scripts/python.exe apps/backend/scripts/provider_smoke.py --dry-run
```

**Staging:** the key is injected into the backend's secrets file by the secret manager (`docs/operations/DEPLOYMENT.md`). It is never given to the frontend.

## Approval prerequisites before the FIRST real request (all required; none exists today)

1. **Owner-verified routes and rates** in `.local/providers.json`: L02-B fills `model_id` for the TEXT and STRUCTURED
   SIMPLE routes (and any other route to be evaluated) from the provider's current documentation, with `source:
   OWNER_VERIFIED` and `verified_at`; and a rate snapshot (`unit`, input/output microcredits per unit, `version`,
   `source: OWNER_VERIFIED`) per model from the provider's current price page plus the FX record (W29).
   The dry run must then report `ready_for_live: true`.
2. **Approved spend limit in the DB**: a `spend_limits` row for the tenant and `provider_id=openai` with
   `decision=APPROVED`, `source=PRIVATE_ACTUAL`, `synthetic=false`, unexpired, `approver_role=billing_approver`, and
   `approved_by <> requested_by` (independent human billing approver). Staged limits (migration 0010):
   `per_request_max_microcredits`, `per_run_max_microcredits`, `daily_max_microcredits`, `purpose`. No agent inserts it.
3. **Registry decision** for `openai` moved from `CORE_AFTER_APPROVAL` to `APPROVED` (gateway step 3) by the owner,
   recorded only in the git-ignored `.local/provider_gateway.json` (`BN_PROVIDER_GATEWAY_CONFIG` overrides the path;
   format in `docs/sandbox/PROVIDER_GATEWAY.md`).
4. **Gateway integration**: lane A's `ProviderGateway.execute` / `register_adapter_factory` / `route_resolver` /
   `rates` are merged (batch 5 integration; `connectors/provider_setup.py`, and `provider_smoke.py` loads
   `.local/provider_gateway.json` for the registry decision). Still missing: a staged-usage mode that lifts W29 `REAL_SPEND_DENIED` only for this
   approved, capped run (designed and approved separately; today real non-zero usage is still refused).
5. **Kill switches** reviewed: global/tenant/provider switches enabled for the run, and the operator knows the
   emergency disable (set `BN_PROVIDER_REAL_ENABLED=0` and restart, and/or disable the `provider:openai` kill switch).
6. **Named human GO for staging** (T50-style, written, with date), naming the operator and the cap.
7. `BN_PROVIDER_REAL_ENABLED=1` set in the root `.env` (development) or in the injected environment (staging) by
   that operator, only for the run; reset to 0 after. Production refuses it (HOLD).

## Proposed first evaluation (PROPOSAL — NOT AUTHORIZED)

- Scope: `provider_smoke.py --live`: exactly two requests (one TEXT, one STRUCTURED), SIMPLE route, 16 output tokens
  each, no media, no retries after an uncertain charge (the script stops at the first failure).
- Proposed hard cap: **$5** total evaluation budget (approved `spend_limits` row in microcredits at the recorded FX),
  per-request cap = worst case printed by the dry run, per-run cap = sum of both. **This $5 is not authorized by any
  prompt or by this document**; it needs prerequisites 1–7. The actual spend cap stays 0 until then.
- Expected evidence: the script's JSON lines (status, usage, request id, worst-case cost; never output text or key),
  the gateway audit events, the `provider_requests` rows, the W29 meter lines, and a reconciliation against the
  provider usage page. Evidence is real only if produced by that authorized run; nothing here is evidence.

Commands for that (future, authorized) run, from the repository root:

```bash
apps/backend/.venv/Scripts/python.exe apps/backend/scripts/provider_smoke.py --dry-run
apps/backend/.venv/Scripts/python.exe apps/backend/scripts/provider_smoke.py --live --confirm-spend \
  --max-microcredits <N within the approved limit> --tenant <tenant> --actor <operator id>
```

The live command refuses (exit 2, zero network) unless every gate passes: flag, confirmation, `BN_ENV` not `test`,
credential present, routes and OWNER_VERIFIED rates present, worst case ≤ N ≤ approved DB cap, gateway contract present.

## Error and charge handling (adapter → gateway)

| SDK condition | ErrorKind | Charge | Retry by gateway |
|---|---|---|---|
| `APITimeoutError` from connect/pool timeout, `APIConnectionError` from connect error | CONNECT_TIMEOUT | NONE | yes (bounded) |
| `APITimeoutError` from read/write timeout, connection lost after send | READ_TIMEOUT | POSSIBLE | **never**: reconcile |
| 429 `rate_limit_exceeded` (Retry-After parsed, clamped ≤ 3600 s) | RATE_LIMITED | NONE | after delay |
| 429 `insufficient_quota` | QUOTA_EXHAUSTED | NONE | no |
| 401 / 403 | AUTHENTICATION | NONE | no |
| 400/404/409/422 | INVALID_REQUEST | NONE | no |
| policy codes, `content_filter`, refusal output | CONTENT_POLICY | NONE (HTTP) / CONFIRMED (200 with usage) | no |
| 500/502/503 | SERVER_ERROR | NONE | yes (bounded) |
| 504 | SERVER_ERROR | POSSIBLE | **never**: reconcile |
| 200 but invalid/failed/incomplete output | RESPONSE_INVALID | CONFIRMED (usage present) | no |

Provider-side idempotency is not available in this SDK client (no idempotency header), so duplicate suppression is the
gateway ledger (`provider_requests` UNIQUE(tenant_id, idempotency_key)) and an uncertain charge is never re-sent.

## Batch 6 lane A update (2026-12-20): staging-evaluation usage accounting and the live gate

Status unchanged: **prepared, not run, not approved, not evidence.** Approved cap is 0; `--live` refuses.

New (details in `docs/sandbox/B6_A_staging_usage.md`):

- Isolated, **NON_BILLABLE** staging usage ledger (migration `0011_staging_usage`): append-only records
  RESERVED → SETTLED (provider-reported tokens, cost, variance vs. estimate) | RELEASED | UNCERTAIN → RECONCILED, plus
  CORRECTION rows. Commercial billing stays OFF; W29 metered lines keep `REAL_SPEND_DENIED`; W29 sees the staging
  ledger only as a separate `staging_usage` context item.
- Gateway gates for every real request (after the existing ADR-0017 gate): emergency shutdown, provider allow-list,
  **named-human authorization record** (`staging_eval_authorizations`, model allow-list, expiry, evidence ref),
  **independent billing approval** (the `spend_limits` approver is neither the requester nor the authorizer), model
  allow-list. Per-run/daily checks now run under the spend-account row lock (no concurrent over-reserve).
- Emergency shutdown: `staging_usage.shutdown(...)` (any tenant principal; audited) or `BN_STAGING_EVAL_SHUTDOWN=1`
  in the environment; checked before the reservation and before every attempt. Resume needs a named human
  authorizer or `billing_approver`.
- `provider_smoke.py --live` refusals are structured (`codes` + `reasons`, `network_calls: 0`), and also check the
  adapter `enabled` flag and `gateway.staging_readiness` (everything missing at once).

### SDK pin verification (installed source only; no network)

`openai==3.63.0` is the installed version and the pin in `pyproject.toml` / `uv.lock`
(`test_openai_sdk_pin.py`). Verified by introspection: `OpenAI(api_key, admin_api_key, max_retries, timeout,
base_url, http_client)`; `Responses.create(model, input, max_output_tokens, store, reasoning, text, timeout)`;
`Response.output_text` / `status` / `usage` / `error` / `incomplete_details`; `ResponseUsage.input_tokens`,
`output_tokens`, `total_tokens`, `input_tokens_details.cached_tokens`, `output_tokens_details.reasoning_tokens`;
`Embeddings.create` + `Usage.prompt_tokens`; `Images.generate`; `Speech.create`; `Chat.Completions.create`
exists but is not used; the error classes; `_idempotency_header = None` (no provider-side idempotency).

**A human must verify against the official OpenAI documentation (not verifiable offline):**

1. Each model id to be routed exists and is available to the project (models page / `GET /v1/models` from the
   owner's own console, not from this code).
2. The current input, cached-input and output price per token for each routed model (pricing page), with the date.
3. Whether reasoning tokens are billed as output tokens and counted in `max_output_tokens` for the chosen model.
4. Whether the chosen model accepts `max_output_tokens=16`, `store=false`, and `text.format=json_schema` (strict).
5. Project-level budget / usage limits available in the console and set at or below the approved cap.
6. Data-retention terms for `store=false` requests on the account.
7. Rate limits (RPM/TPM) of the project tier.

Commented, UNVERIFIED economical suggestions are in `apps/backend/config/providers.example.json`
(`_unverified_suggestions`, never read by code): `gpt-5.4-nano` (simple) / `gpt-5.4-mini` (standard) /
`text-embedding-3-small` — chosen only because they appear as literals in the installed SDK; **no price is given**.

### Exact ordered checklist before the FIRST real OpenAI call

Every step is a human action. No agent performs any of them.

1. Owner (L02-B) verifies model ids and prices (items 1–7 above) and writes them in `.local/providers.json`:
   routes `text/simple` and `structured/simple`, `source: OWNER_VERIFIED`, `verified_at`; one rate snapshot per model,
   `source: OWNER_VERIFIED`; and `providers.openai.enabled: true`.
2. Owner decides the USD→microcredit conversion and the staged limits (per-request, per-run, daily, total),
   proposed total **USD 5.00** (proposal only).
3. Owner records the registry decision `{"openai": "APPROVED"}` in the git-ignored `.local/provider_gateway.json`.
4. Owner puts the API key in the root `.env` with an editor (`OPENAI_API_KEY=`; never echoed), sets a
   project budget limit in the OpenAI console at or below the cap, and keeps `BN_PROVIDER_REAL_ENABLED=0`.
5. Run `provider_smoke.py --dry-run`. It must print `ready_for_live: true` and a worst-case total.
6. The named human authorizer (proposed role `account_owner`, owner decision pending) writes the authorization
   record with `staging_usage.authorize(...)`: provider `openai`, the routed model ids, an expiry, and a non-secret
   evidence reference such as the signed decision document. No endpoint or CLI exists for this yet: today it is
   a direct Python call against the staging DB. An authenticated operator endpoint is a follow-up.
7. An independent human `billing_approver` writes the APPROVED `spend_limits` row: `source=PRIVATE_ACTUAL`,
   `synthetic=false`, unexpired, `purpose=staging_evaluation`, all three staged limits, and `approved_by` different
   from both the requester and the authorizer. This is the only step that makes the cap greater than 0.
8. The operator confirms that no kill switch and no staging shutdown is active, and knows the stop commands:
   `staging_usage.shutdown`, `BN_STAGING_EVAL_SHUTDOWN=1`, or `BN_PROVIDER_REAL_ENABLED=0`.
9. A named human gives a written, dated GO for this single run, naming the operator, the tenant and N.
10. The operator sets `BN_PROVIDER_REAL_ENABLED=1` for the run only. Not in `BN_ENV=test`; production is HOLD.
11. Run `provider_smoke.py --live --confirm-spend --max-microcredits N --tenant <t> --actor <operator>`, with
    N ≥ the worst case and N ≤ the approved cap. The gateway re-checks every gate, makes at most two requests, and
    stops at the first failure.
12. Afterwards: set `BN_PROVIDER_REAL_ENABLED=0` and revoke the authorization (`staging_usage.revoke`).
    Reconcile every UNCERTAIN request with evidence (`gateway.reconcile`, `billing_approver`), and compare the
    staging ledger with the provider usage page. Any difference becomes a CORRECTION row with evidence. Rotate the key.
