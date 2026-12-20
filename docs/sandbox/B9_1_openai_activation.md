# B9 lane 1 — OpenAI activation (sandbox, pre-T00) — 2026-12-20

## Activation checklist: only genuine, mandatory human actions

Every technical blocker is now handled by code. What is left are decisions that only named humans can make. Each
command below refuses unless all of these hold:

- stdin and stdout are an interactive terminal;
- no AI-agent or CI marker is set (`CLAUDECODE`, `CODEX_SANDBOX`, `CI`, …);
- the human types back the exact phrase printed, which contains their full name, the action and a fresh random code.

An AI agent cannot complete these commands. **No agent has run any of them.**

| # | Who (roles PROPOSED) | Action | Exact command (repository root, Git Bash) |
|---|---|---|---|
| 0 | operator (technical) | Generate the git-ignored config. Not an approval. | `./dev.sh openai prepare-config` |
| 1 | Owner (`account_owner`) | Re-check model ids and prices on the official pages listed by the command, decide the µcr conversion (1 µcr = USD 0.000001, PROPOSED), then confirm. The file becomes OWNER_VERIFIED and its adapter is enabled. A backup is kept, and the file's SHA-256 is recorded. | `./dev.sh openai owner-verify --name "<full name>" --actor-id <id> --evidence-ref <dated decision ref>` |
| 2 | Owner (`account_owner`) | Approve the provider for the staging evaluation only, with the model allow-list. This also writes the named-human staging authorization and the registry override. | `./dev.sh openai authorize --name "<full name>" --actor-id <id> --evidence-ref <ref> --models gpt-6-luna` |
| 3 | **Independent** `billing_approver`, who is neither the owner/authorizer nor the operator (compared by actor id and by full name, case-insensitive) | Approve total USD 5 / request USD 0.05 / run USD 0.50 / day USD 1.00 or lower. Expires in ≤ 7 days. | `./dev.sh openai billing-approve --name "<full name>" --actor-id <id> --evidence-ref <ref> --operator-id <operator id> --operator-name "<operator full name>"` (optional lower limits: `--max-microcredits --per-request --per-run --daily`) |
| 4 | Owner (`account_owner`), not the operator | GO for **one** run: 2 requests, 2,000 µcr, ≤ 24 h. This is not a production GO; T50 stays pending. | `./dev.sh openai go --name "<full name>" --actor-id <id> --evidence-ref <ref> --operator-id <operator id>` |
| 5 | Owner, in the OpenAI console | Set the project budget to ≤ USD 5. Rotate the key after the run. | console |

Check the state at any time with `./dev.sh openai readiness --db --human`. The output ends with "REMAINING ACTIONS",
which lists who acts next and the exact command.

After the records exist, main runs the evaluation once:

```
BN_PROVIDER_REAL_ENABLED=1 ./dev.sh openai smoke --live --confirm-spend --max-microcredits 2000 --actor <operator id>
```

The run sets the flag for its own process only. It writes the `kind=smoke` report: connectivity, availability,
structured validity, expected-answer quality, latency, tokens and actual cost. It emits `usage-reconciliation`, then
**automatically ends the GO and revokes the provider approval and the staging authorization**. That revocation is
recorded as a REVOKE row with attestation `SYSTEM_AUTO_DISABLE`.

Stop at any time:

- `./dev.sh openai revoke --what ALL --reason "..."`
- `./dev.sh openai kill --reason "..."` (emergency shutdown)
- `BN_PROVIDER_REAL_ENABLED=0`

Stopping is never blocked.

Before the evaluation counts as evidence, the `billing_approver` reconciles it against the OpenAI usage export
(`POST /sandbox/v1/staging-eval/corrections`). A named independent reviewer must also review it.

## What was built (Lane 1)

Requirement IDs (the status in `docs/h0` stays PENDING):

- QA501-Q03-07: estimates and caps are kept apart from actual usage, and usage is reconciled.
- QA501-Q05-05: over-budget requests are denied, and an unknown cost is refused.
- QA501-Q08-01: structured output.

| Item | Files |
|---|---|
| Config generator: idempotent. It never overwrites without `--force`, and makes a backup when it does. It never touches `.env` and never reads a secret. Every route and rate gets `AI_DOCS_READ`; adapter disabled; registry NOT approved; image ceilings UNKNOWN; source URLs under `_generated`. | `scripts/prepare_provider_config.py`, `dev.sh` (Batch 9 block) |
| New source `AI_DOCS_READ` for routes, purpose routes and rates. It is **never routable or admissible**: `routes_from` withholds the model, and `rate_known` and `rate_admissible` require OWNER_VERIFIED or SYNTHETIC. | `connectors/model_routing.py`, `provider_types.py` |
| Readiness has two new checks. `owner_verification` covers the config part and the DB record matching the file hash. `human_go` covers the GO. `remaining_human_actions[]` gives who / action / exact command, and `--human` prints them. A generated config now shows `model_config` and `pricing` as PASS, with `OWNER_VERIFICATION_PENDING` reported as a separate item. | `connectors/staging_eval.py`, `scripts/staging_eval.py` |
| `provider_activation_records` (migration `0019_billing_approval`): append-only (triggers), forced RLS, app role SELECT and INSERT only. The DB enforces: total ≤ 5,000,000 µcr; per request ≤ per run ≤ total; daily ≤ total; expiry ≤ 7 days; non-synthetic human rows. | `migrations/versions/0019_billing_approval.py` |
| Record and check logic: OWNER_VERIFY (config SHA-256), PROVIDER_APPROVE (+ `staging_eval_authorizations`), BILLING_APPROVE (independence by id and by name; limits capped by `PROPOSED_BUDGET` in code), GO (operator-bound, request count, µcr, ≤ 24 h), REVOKE (one kind or ALL). | `connectors/activation_b91.py` |
| Gateway: when `activation_required`, which `configure_gateway` and the smoke script always set, the only spend limit is the BILLING_APPROVE record. Each real request also needs: an owner verification of the loaded file's hash, a provider approval covering the model, a live GO for that operator that is not exhausted, and a GO budget. The new check runs after the existing ADR-0017 order, which is unchanged. | `connectors/provider_gateway.py`, `connectors/provider_setup.py` |
| Human-only CLI: `owner-verify`, `authorize`, `billing-approve`, `go`, `revoke`, `kill`, `status`. | `scripts/openai_activation.py`, `dev.sh` (winpty only when a human terminal is attached) |
| Image cost ceilings per (model, size, quality). An IMAGE request is admitted only with an explicit size and quality (never `auto`), n ≤ 4, an OWNER_VERIFIED ceiling, and that ceiling ≤ the model's OWNER_VERIFIED per-image rate. Otherwise it is refused (`IMAGE_*`). | `connectors/model_routing.py`, `provider_setup.py` |
| Smoke run: expected-answer quality check, auto-disable in `finally`, usage reconciliation event, run command printed by `smoke-plan`. | `scripts/provider_smoke.py`, `connectors/staging_eval.py` |

## Documentation re-verification (AI_DOCS_READ 2026-12-20; owner verification pending)

The following public pages were fetched (URL only; no API call):

- developers.openai.com/api/docs/: `pricing`, `models`, `models/gpt-6-luna`, `models/gpt-6.2-sol`,
  `models/gpt-image-2.6-flare`, `models/text-embedding-3-small`, `deprecations`, `guides/text-to-speech`,
  `guides/image-generation`
- pypi.org/project/openai

No model id or Standard short-context price used by the generated config changed. Details are in
`config/openai_models.example.json` → `reverification_b9`.

- **Economical choices.**

  | Purpose | Model |
  |---|---|
  | Text / structured / creative | `gpt-6-luna` (0.10 / 0.50 per 1M) |
  | Claims / compliance / reasoning / research | `gpt-6.2-sol` (2.00 / 10.00) |
  | Embeddings | `text-embedding-3-small` (0.02) |
  | Image | `gpt-image-2.6-flare` (token-priced) |
  | Speech | none |

- **New fact: cache writes have two retentions.** 30m: luna 0.125, sol 2.50. 12h: luna 0.25, sol 5.00. The snapshots
  use the 30m price, so prompt-cache retention must stay at the default (30m), or the 12h rate must be recorded.
- **Images.** "Select a model, quality, and size to estimate output tokens and image output cost": there is a
  calculator only. No per-image table and no output-tokens-per-size table exists for any current model. Per-image
  dollar tables exist only for the deprecated `gpt-image-2` (shutdown 2027-02-10).
- **Speech.** "The tts-1, tts-1-hd, and gpt-4o-mini-tts models are deprecated and will shut down on January 6, 2027".
  The replacement `gpt-realtime-2.1-mini` "isn't a supported model for /v1/audio/speech". "For new integrations, use
  the Realtime API".
- **SDK.** The latest release is 3.74.1 (Python 3.10+). The installed 3.63.0 is sufficient, so no dependency change
  is needed.

## Blocked items

- **Image generation: external input (TECHNICAL gate in place).** Ceilings are UNKNOWN because the docs publish no
  per-image price for current models. The owner must take per (size, quality) ceilings from the official calculator
  and record them as OWNER_VERIFIED, plus a per-image rate ≥ those ceilings. Until then image requests are refused.
- **Speech: BLOCKED (external + technical).**
  - The adapter's `/v1/audio/speech` path exists, but only deprecated models serve it, and they shut down in 17 days.
    We do not route a model that is days from shutdown.
  - The documented replacement needs a Realtime API (WebSocket) adapter. It is not built, and the installed SDK
    support for it is unverified.
- **Identity strength (limitation).** The terminal attestation proves that an interactive human typed the phrase. It
  is not authenticated identity. Code running with DB credentials could call `activation_b91` directly, and
  AGENTS.md forbids that.
  - Stronger path: API equivalents behind an OIDC session with MFA (Lane 6 / T00). Not built in this lane.
- **Owner decisions.** Roles (`account_owner` as authorizer and GO giver), the µcr conversion, the per-request, run
  and day split of the USD 5, and the `vector(64)` vs 1536 embedding dimension.

## Expected-value change, rollback

`test_b8e_revision_read` now expects the head `0019_billing_approval`; main relinearizes.

Rollback:

1. `git revert` the lane commit.
2. Run `alembic downgrade 0018_revision_read`. This drops `provider_activation_records`, the only data the lane adds.
3. Delete `.local/providers.json` and `.local/provider_gateway.json`, or restore their `.bak-*` copies.
