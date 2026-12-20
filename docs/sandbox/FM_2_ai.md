# Final mission lane fm-2-ai: real OpenAI execution behind the existing gates (sandbox, pre-T00) — 2026-12-21

**Status: IMPLEMENTED + TESTED (AI agent), REVIEW_PENDING.** A named independent human reviewer is still needed.

- No provider request was made and nothing was spent.
- Only public documentation pages were fetched; only the URLs were sent.
- The approved cap is 0. Nothing is approved.

Requirement IDs (status in `docs/h0` unchanged, PENDING):

- QA501-Q03-07: estimates and caps are separate from actual usage, and usage is reconciled.
- QA501-Q05-05: over-budget requests are denied, and an unknown cost is refused.
- QA501-Q08-01: typed structured output.

Operator guide: `docs/sandbox/OPENAI_ACTIVATION_GUIDE.md`.

## What changed

| Item | Files |
|---|---|
| **Documentation re-verified (AI_DOCS_READ, 2026-12-21).** Model ids and Standard prices for text, structured, reasoning and embeddings are unchanged. New in this check: `gpt-realtime-2.1-mini` prices; the realtime and audio deprecations (2027-01-20 and 2027-06-01); the transcribe shutdown on 2027-02-26; 429 billing codes; 503 `Retry-After-Ms`. The vision multiplier for luna and sol is **not published**. URLs and quotes are in `reverification_fm2`. | `config/openai_models.example.json` |
| **Speech over the Realtime API.** One bounded WebSocket session per SPEECH request through the installed SDK `client.realtime.connect`, with `max_retries=0` and no reconnect. Sequence: `session.update` (audio only, `audio/pcm` 24 kHz, VAD off) → wait for `session.updated` → `response.create` (`conversation:"none"`, script as **user** content, `max_output_tokens` ≤ 4096). Output is collected from `response.output_audio.delta` until `response.done`, then stored as a WAV asset. | `connectors/adapters/openai_realtime_speech.py`, `openai_adapter.py` (`realtime_speech_models`) |
| **Charge semantics.** Every failure before `response.create` is charge NONE (retryable where the kind allows it). After it, a failure is POSSIBLE (UNCERTAIN, reconciled, never retried); a `response.done` that carries usage is CONFIRMED. A deadline/cancel watchdog closes the socket. A 429 handshake carries `Retry-After`. An audio stream larger than the token bound is aborted. | same |
| **Legacy `/v1/audio/speech` OFF** by default (`legacy_speech_enabled`), because only deprecated models serve it (shutdown 2027-01-06). | `openai_adapter.py` |
| **Strict cost bound for real money.** For non-synthetic token rates, input is bounded by UTF-8 **bytes** (the old ~2 chars/token heuristic under-estimated digits and CJK text) plus per-message framing. Image *input* needs an OWNER_VERIFIED `image_input_max_units_per_image`. Token-priced SPEECH needs `audio_output_microcredits_per_unit`, and its output is priced at max(text, audio). Synthetic (mock) rates keep the old heuristic. | `gateway_policy.strict_token_estimate`, `provider_types` (optional fields) |
| **Actual cost.** Audio output is priced separately; when the split is unknown, the higher rate is used. **Bug fixed:** image usage reported in tokens was multiplied by a *per-image* rate, which over-stated the cost by about 1000× and forced UNCERTAIN. A real per-image rate is now a ceiling: the actual cost is UNKNOWN, so the reserved ceiling is kept (ESTIMATED) until reconciliation. | `usage_cost_b8a.py` |
| **Image count.** `image_ceiling_problem` now admits only `n=1`, because the adapter always sends `n=1`. | `model_routing.py` |
| **HTTP errors.** All five 429 billing codes become QUOTA_EXHAUSTED (never retried). A 5xx now honours `Retry-After-Ms` / `Retry-After`. | `openai_adapter.classify_sdk_error` |
| **Smoke plan.** It shows the amount the gateway will really reserve. | `staging_eval.smoke_plan` |
| **Config generator.** Speech → `gpt-realtime-2.1-mini` (AI_DOCS_READ, never routed before owner verification). Also sets `realtime_speech_models` and `image_detail: high`. The realtime rate snapshot includes the audio output price. | `scripts/prepare_provider_config.py`, `config/providers.example.json` |
| **AI smoke operator.** An `ai-…` actor, or any AI/CI session, is audited as **not human** (`requester_human=false`). | `scripts/provider_smoke.py` (`operator_is_human`) |
| **Reconcile CLI.** `openai reconcile` is human-only and for the `billing_approver`. It settles or releases an UNCERTAIN request through `ProviderGateway.reconcile` and never re-sends it. | `scripts/openai_activation.py` |

## Routing coverage (item 5)

`test_fm2_routing_coverage.py` runs `configure_gateway` against the generated config. Owner verification is simulated in memory only.

Routable:

- all 12 brain tasks, generic and purpose-tagged;
- the 7 production-run tasks;
- the smoke requests;
- every operation × complexity for text, structured, reasoning, embedding and speech;
- media voice-over → `gpt-realtime-2.1-mini`.

Not routable, so other lanes must change their files:

- **fm-4-media (`media/provider_tasks.py`).**
  - `prepare_image` stores its media purpose (`thumbnail`, …) under `options["purpose"]`. That is the routing key, so the request is refused with `unknown purpose`. Fix: rename the option to `media_purpose`, set `options["purpose"]="image_generation"`, and add an explicit `quality`. `n` must be 1.
  - `prepare_voiceover` sets `max_output_units=len(script)`. Realtime audio needs about 20 tokens per second (≈ 1.3 per character). Use `min(4096, ceil(1.5*len(script))+64)` and keep scripts ≤ 2,000 characters.
  - Voices must be built-in Realtime voices (`marin`, `cedar`, …), and `APPROVED_VOICES` is an owner decision.
- **fm-3-brain (`model_tasks.run_model_task` / `claims_b8b`).** Generic tasks route by (operation, complexity) only. Claims and compliance therefore get `gpt-6-luna`, not the purpose route `gpt-6.2-sol`, unless the request carries `options["purpose"]`. Fix: tag the request with the task's purpose (`intelligence.evaluation.TASK_PURPOSE`).
- **`memory/embeddings.py`** stays synthetic-only (`REAL_EMBEDDINGS_ENABLED` false). The `vector(64)` dimension needs `options["dimensions"]=64` or a 1536 migration. This is an owner decision.

## Blocked or limited

| Item | Classification | Exact dependency |
|---|---|---|
| Real two-request evaluation | Blocked by external authorization | The owner-verify, authorize, independent billing-approve and GO records, made by named humans (guide, steps 1–4). Main runs it. |
| Image generation | Unavailable external resource | No per-image price is published for current GPT image models. The owner must record OWNER_VERIFIED (size, quality) ceilings from the official calculator, plus a per-image rate. |
| Multimodal image input | Unavailable external resource | The vision token multiplier for gpt-6-luna and gpt-6.2-sol is not published. The owner sets `image_input_max_units_per_image` (2,500 patches × multiplier at `detail: high`). |
| `dev.sh openai reconcile` forwarding | Technically incomplete (file owned by main) | Add `reconcile` to the `owner-verify\|authorize\|billing-approve\|go)` case in the Batch 9 `dev.sh` block. |
| Media and brain tagging | Technically incomplete (other lanes' files) | See "Routing coverage". |
| Realtime path against the live API | Blocked by external authorization | Only fake sockets were tested. The event and field names come from the SDK 3.63.0 types and the docs. |
| `websockets` dependency | Dependency proposal | It is installed (17.4) and locked only as a transitive dependency of langgraph-sdk and langsmith. Proposal: declare `websockets==17.4` directly in `apps/backend/pyproject.toml`, because the Realtime speech requirement needs it. Main or fm-7 applies this. |

## Tests

New files:

- `tests/test_fm2_realtime_speech.py` (43): real SDK `RealtimeConnection` over a scripted fake socket; HTTP MockTransport.
- `tests/test_fm2_routing_coverage.py` (36).

Intentional expected-value changes:

- `test_b8a_openai_readiness`: the real per-image rate actual cost is UNKNOWN; speech now has a recommended model.
- `test_b7a_staging_eval`: candidate read date 2026-12-21.
- `test_b91_openai_activation`: speech generic and purpose routes are AI_DOCS_READ.
- `test_openai_adapter`: legacy speech is OFF unless enabled.

## Proposed ADR text (not added to DECISIONS.md)

"ADR-proposed: The real-money reservation for token-priced requests is a strict upper bound. Input is bounded by UTF-8 bytes plus framing. Output is bounded by the provider-enforced `max_output_tokens`. Media outputs whose price is not linear in a bounded unit are refused unless a ceiling exists. Image generation requires OWNER_VERIFIED per-(size, quality) ceilings. Image input requires an OWNER_VERIFIED per-image token bound. Realtime speech requires an audio output price. A ceiling-priced request settles at its ceiling (ESTIMATED) until it is reconciled against the provider usage export."

## Rollback

`git revert` the lane commits. Every new field is optional and every new module is additive. There is no migration and no data.
