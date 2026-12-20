# B8 lane A — OpenAI real-execution readiness (sandbox, pre-T00) — 2026-12-20

Status: **IMPLEMENTED + TESTED (AI agent), REVIEW_PENDING.** A named independent human reviewer is still needed.
No provider API call, no spend. Only public documentation pages were fetched (URL only). The approved cap is 0 and
paid execution is OFF. Every documentation figure below was **AI-read from the official docs on 2026-12-20; owner
verification is pending**. Nothing is approved.

Requirement IDs (status in `docs/h0` stays PENDING): QA501-Q03-07 (estimates and caps kept apart from actual usage;
reconciliation), QA501-Q05-05 (over-budget deny; no unsupported cost), QA501-Q08-01 (typed structured output).

## 1. Verification (AI_DOCS_READ 2026-12-20, owner_approved false)

| Purpose | Model id (recommended) | USD / 1M tokens, Standard, ≤272K input | Source | Status |
|---|---|---|---|---|
| economical_generation, structured_output, creative_direction | `gpt-6-luna` | in 0.10 · cached 0.01 · cache write 0.125 · out 0.50 | developers.openai.com/api/docs/models/gpt-6-luna, /pricing | AI-read |
| financial_claim_extraction, compliance_assistance | `gpt-6.2-sol` (alt. luna) | in 2.00 · cached 0.10 · cache write 2.50 · out 10.00 | /models/gpt-6.2-sol, /pricing | AI-read |
| advanced_reasoning, research_planning | `gpt-6.2-sol` (alt. `gpt-6.3-astra`) | astra: in 8.00 · cached 0.40 · cache write 10.00 · out 40.00 | /models/gpt-6.3-astra, /pricing | AI-read |
| embeddings | `text-embedding-3-small` | in 0.02 | /models/text-embedding-3-small, /guides/embeddings | AI-read |
| image_generation | `gpt-image-2.6-flare` (alt. `-sunburst`) | text in 5.00 · image in 8.00 · image out 30.00; **no per-image price** | /models/gpt-image-2.6-flare, /api/reference/resources/images/methods/generate | AI-read; **BLOCKED** (cost bound) |
| speech_generation | **none** | — | /guides/text-to-speech, /deprecations | **BLOCKED** (no current model) |

Facts read (exact or near-exact wording on the page):

- **Structured outputs**: luna, sol and astra model pages list structured outputs. Guide (`/guides/structured-outputs`):
  "all fields … must be specified as `required`"; `additionalProperties: false` is required; optional = `null` union;
  supported string `minLength maxLength pattern format`, number `minimum maximum multipleOf exclusive*`, array
  `minItems maxItems`, `enum`, `anyOf`, `$defs/$ref`; unsupported `allOf not if/then/else dependent*`; 10 nesting
  levels; 5,000 properties; 1,000 enum values. The gateway subset (`gateway_policy._SUPPORTED`) is a subset of this
  list except `const`, which the guide does not list as a keyword (only in a size limit) → **UNVERIFIED for `const`**.
- **Reasoning** (`/guides/reasoning`): reasoning tokens are "billed as output tokens", reported in
  `output_tokens_details.reasoning_tokens`, and `max_output_tokens` limits "the total number of tokens the model
  generates, including reasoning tokens" (an exhausted budget ends `incomplete`). Effort values: none, minimal, low,
  medium, high, xhigh, max (model-dependent). luna accepts none…max (default medium); sol "rejects … `none`"; astra
  low…max.
- **Embeddings**: text-embedding-3-small default 1536, -large 3072, max input 8192; v3 can be shortened with
  `dimensions`. The sandbox `memory_embeddings` column is `vector(64)` → either `dimensions=64` (quality unverified)
  or a migration to 1536 (owner decision).
- **Images**: API reference: `response_format` is "Unsupported for GPT image models, which always return
  base64-encoded images" → the template now sets `image_response_format: null`. Quality low…max/auto; sizes auto,
  1024x1024, 1536x1024, 1024x1536. **Naming discrepancy resolved:** both `gpt-image-2.5-*` and `gpt-image-2.6-*`
  exist (models page, pricing page, SDK 3.63.0 `ImageModel` literal); the guide's examples use 2.5, the API reference
  recommends 2.6. Per-image prices are published only for the deprecated `gpt-image-2` (e.g. 1024×1024 low $0.006,
  medium $0.053, high $0.211).
- **Speech** (re-verified, the earlier note was correct): "`tts-1`, `tts-1-hd`, and `gpt-4o-mini-tts` models are
  deprecated", shutdown **2027-01-06** (notice 2026-10-01); replacement `gpt-realtime-2.1-mini`, which "isn't a
  supported model for `/v1/audio/speech`" (Realtime API only). The `/v1/audio/speech` endpoint itself is not listed
  as deprecated, but no non-deprecated model serves it.
- **Deprecations** (`/deprecations`): `gpt-image-2` shutdown 2027-02-10; `gpt-5.4-nano` 2027-04-01 (→ gpt-6-luna);
  `gpt-4o-mini`/`gpt-4.1-mini` 2027-01-14; `gpt-5-mini`/`gpt-5-nano` 2026-12-11 (passed). None for luna, sol, astra,
  image 2.6, embeddings v3.
- **Pricing units**: per 1M tokens; above 272,000 input tokens "Long rates apply to all input and output tokens in
  that request" (luna 0.20/0.02/0.75); Batch/Flex about 50 % (luna); Fast mode 2×; regional processing +10 % for
  models released on or after 2026-03-05. The page shows no last-updated date.
- **SDK** (`pypi.org/project/openai`): latest 3.74.1 (released 2026-12-18), Python ≥3.10; installed **3.63.0**
  (2026-12-03). Introspected 3.63.0: `ResponseUsage.input_tokens_details.{cached_tokens, cache_write_tokens}`,
  `output_tokens_details.reasoning_tokens`, `ReasoningEffort` none…max, `images.generate(quality … xhigh|max,
  output_format, response_format)`, `EmbeddingModel` v3. `gpt-6.3-astra` is missing from the 3.63.0 `ChatModel`
  literal, but `model` accepts any string. **No upgrade required** (no dependency change).

Machine-readable form: `apps/backend/config/openai_models.example.json` (per purpose: model id, alternatives,
docs prices, `source_url`, `verified_at`, `verification: "AI_DOCS_READ"`, `owner_approved: false`,
`route_status: PENDING_OWNER`, blocker; per model: a *proposed* `1k_tokens` rate snapshot with `source:
PENDING_OWNER`). It assumes 1 microcredit = 1e-6 USD, which is PROPOSED; the conversion is an owner decision. No
gate or router reads this file.

## 2. Code (all Lane A files; no migration; no dependency change)

| Change | File |
|---|---|
| `Usage.cached_input_units`, `cache_write_units`, `reasoning_units`; `RateSnapshot.cached_input_microcredits_per_unit`, `cache_write_microcredits_per_unit` (all optional) | `connectors/provider_types.py` |
| **Bug fixed:** settle used `gateway_policy.actual_cost`, which ignored `unit`. A `1k_tokens` rate was multiplied by raw tokens (1000× over-statement). The new unit-aware cost rounds each bucket up, prices cached input at the cached rate (else at the full input rate), makes cache writes without a price UNKNOWN, and makes inconsistent usage UNKNOWN (the estimate is kept, never 0). | `connectors/usage_cost_b8a.py`, used by `ProviderGateway._finish_success` |
| Adapter maps cached / cache-write / reasoning tokens (`responses_usage`). New `text_reasoning_effort` per model for TEXT/STRUCTURED (template: `gpt-6-luna: none`), because luna reasons by default and a 16-token smoke would otherwise end `incomplete`. | `connectors/adapters/openai_adapter.py` |
| `configure_gateway` resolves with `resolve_purpose` (OWNER_VERIFIED purpose routes; the purpose option is stripped) | `connectors/provider_setup.py` |
| `ProviderGateway.kill_switch_status` (read-only) | `connectors/provider_gateway.py` |
| `consolidated_readiness`, `smoke_report`; `EvalItemReport.cached_input_units / reasoning_units / provider_request_refs` | `connectors/staging_eval.py` |
| Evaluation telemetry sums the cached and reasoning detail into the report items | `agents/central_brain/intelligence/evaluation.py` |
| A live smoke now saves a `kind="smoke"` report to `BN_STAGING_EVAL_DIR`, listed by `GET /sandbox/v1/staging-eval/evaluations` | `scripts/provider_smoke.py` |
| `staging_eval.py readiness [--db] [--human]` (consolidated; exit 0 ready / 2 not); `./dev.sh openai readiness …` | `scripts/staging_eval.py`, `dev.sh` (marked block + case line) |
| Template: `image_response_format: null`, `text_reasoning_effort`, image and speech warnings corrected, candidate notes | `config/providers.example.json` |

Readiness checks: `environment`, `api_key` (boolean only), `provider_config`, `model_config`, `pricing`,
`registry_decision`, `budget_authorization`, `operator_authorization`, `billing_approval`, `kill_switch`,
`real_execution_flag`. Without `--db` the five DB-held checks are `NOT_CHECKED`, which is never ready.
Today (template): NOT READY. Missing: REAL_EXECUTION_DISABLED, CREDENTIAL_ABSENT, ADAPTER_DISABLED,
ROUTE_PENDING_OWNER, RATE_UNKNOWN, DB_GATES_NOT_CHECKED (with `--db` against a DB: NO_APPROVED_SPEND_CAP,
BILLING_APPROVAL_MISSING, HUMAN_AUTHORIZATION_MISSING, PROVIDER_NOT_APPROVED).

## 3. Owner command sequence for the first controlled evaluation (NOT performed; no agent performs any step)

> **Superseded by Batch 9 lane 1** (`docs/sandbox/B9_1_openai_activation.md`): steps 1, 2, 5, 6 and 8 are now
> `./dev.sh openai prepare-config | owner-verify | authorize | billing-approve | go` (interactive human only); the
> real-run gate also requires those records. Docs re-verified 2026-12-20 (no id/price change; 12h cache-write noted).

Two requests (1 TEXT + 1 STRUCTURED, `gpt-6-luna`, 16 output tokens each). The worst case at the proposed rates is
2 × (100 + 500) = 1,200 microcredits (≈ USD 0.0012). The proposed total cap is USD 5 (= 5,000,000 µcr if the
conversion is accepted). The actual cap stays 0 until step 6.

| # | Who | Action | Recorded |
|---|---|---|---|
| 1 | Owner (L02-B) | Re-check §1 on the official pages. Copy `config/providers.example.json` to `.local/providers.json`. Set routes `text/simple` and `structured/simple` to `gpt-6-luna` (`source: OWNER_VERIFIED`, own `verified_at`); add the rate snapshot from `openai_models.example.json` with `source: OWNER_VERIFIED`; set `providers.openai.enabled: true`. Decide the µcr conversion. | git-ignored file, owner's dated note |
| 2 | Owner | `.local/provider_gateway.json`: `{"registry_decision_overrides": {"openai": "APPROVED"}}` (format per `gateway_policy.load_gateway_settings`) | git-ignored file |
| 3 | Owner | Put `OPENAI_API_KEY=` in the root `.env` with an editor (never echoed). Set an OpenAI project budget ≤ USD 5 in the console. Keep `BN_PROVIDER_REAL_ENABLED=0`. | console setting |
| 4 | Operator | `./dev.sh openai readiness --human`, then `./dev.sh openai smoke-plan` (worst case must be KNOWN) | output kept as evidence |
| 5 | Named human authorizer (`account_owner`, PROPOSED) | `POST /sandbox/v1/staging-eval/authorizations` with `Idempotency-Key` and `{"allowed_models": ["gpt-6-luna"], "expires_at": "<≤7 days>", "evidence_ref": "<signed decision doc>"}` | `staging_eval_authorizations` row + audit |
| 6 | **Independent** `billing_approver` (≠ requester, ≠ authorizer) | Write one APPROVED `spend_limits` row: `provider_id=openai`, `source=PRIVATE_ACTUAL`, `synthetic=false`, `purpose=staging_evaluation`, `max_microcredits` ≤ 5,000,000, per-request / per-run / daily limits, `approver_role=billing_approver`, `expires_at` set. There is **no endpoint or script** for this (technical gap, deliberately left manual). | `spend_limits` row |
| 7 | Operator | `./dev.sh openai readiness --db --human` → must print `READY` (exit 0) except `real_execution_flag` | output |
| 8 | Named human | Written, dated GO for this single run (operator, tenant, N) | decision record |
| 9 | Operator | `BN_PROVIDER_REAL_ENABLED=1` for this shell only, then `apps/backend/.venv/Scripts/python.exe apps/backend/scripts/provider_smoke.py --live --confirm-spend --max-microcredits 2000 --tenant <tenant> --actor <operator-id>` | `provider_requests`, `staging_usage_records` (RESERVED→SETTLED), audit, `kind=smoke` report (`event: report`) |
| 10 | Operator | `unset BN_PROVIDER_REAL_ENABLED`; `POST …/staging-eval/authorizations/revoke` | REVOKE row |
| 11 | `billing_approver` | Compare `GET …/staging-eval/usage` and the report with the OpenAI usage export. Reconcile any UNCERTAIN request (`gateway.reconcile`, never retried). Any difference → `POST …/corrections` with evidence. | RECONCILED / CORRECTION rows |
| 12 | Owner | Rotate the key | — |

Kill switch / rollback at any moment: `POST /sandbox/v1/staging-eval/shutdown` (any tenant principal), or
`BN_STAGING_EVAL_SHUTDOWN=1`, or `BN_PROVIDER_REAL_ENABLED=0`. Resume only by an authorizer or billing approver
(`POST …/resume`). Then the Central Brain evaluation: `POST /sandbox/v1/staging-eval/evaluations {"mode": "real",
"max_microcredits": N}` after adding the OWNER_VERIFIED purpose routes needed (sol for claims/compliance/reasoning:
its default reasoning effort is medium, so task `max_output_units` must leave room for reasoning).

## 4. Blocked / open

- **Speech (external + technical):** no current model for `/v1/audio/speech`; the replacement requires a Realtime API
  adapter (not built; out of scope). Deprecated models shut down in 17 days. Do not route speech.
- **Image cost bound (technical, owner input):** 2.6 is token-priced with no per-image price. The gateway refuses
  (`COST_UNKNOWN`) until the owner sets a conservative per-image ceiling rate (unit `image`) from the official
  calculator.
- **Embedding dimension (owner decision):** `vector(64)` sandbox vs 1536 default (a migration would be needed).
- **µcr conversion, staged limits, authorizer role, billing approver (external):** owner decisions; cap 0.
- **`const` keyword in strict mode:** UNVERIFIED (see §1).
- **Long-context rates (>272K input):** the snapshots hold short-context rates only. Brain tasks stay far below 272K,
  but the per-request limit must keep requests below it.
- Pre-existing order dependency, not caused by this lane: `test_gateway_db.py::test_daily_budget` fails only when run
  after `test_provider_gateway.py` in one session. It fails identically at base `ec1f30b`, and passes alone.

## Rollback

`git revert` the lane commit. The new fields are optional with defaults. The new module and tests are additive. No
migration and no data. `.local/staging_eval/` holds only reports (delete to remove).
