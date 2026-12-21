# Home lane A: OpenAI integration and content intelligence (2026-12-21; sandbox, pre-T00)

AI-run engineering work in the sandbox. It is **not** gate evidence, and nothing here was live-validated. Production
stays on HOLD, live publishing is OFF, paid execution is OFF and the cap is 0. No OpenAI request was sent and no key
was read. Branch `home/h-a-openai`; base `00de2fe`.

## 1. Model configuration vs. official docs (AI_DOCS_READ 2026-12-21)

Read-only web fetch of public pages on 2026-12-21. The record is in
`apps/backend/config/openai_models.example.json` → `reverification_home_a`.

| Page | Read | Result |
|---|---|---|
| developers.openai.com/api/docs/guides/image-generation | yes (last ~8K chars not read) | size rules made explicit in code (§2) |
| …/api/reference/resources/images/methods/generate | yes | `n` 1..10, `response_format` unsupported, quality list |
| …/api/docs/models/gpt-image-2.6-flare | yes | token prices unchanged; no per-image price |
| …/api/docs/guides/structured-outputs | yes (partly from a fetched summary) | strict-schema limits enforced before send (§3) |
| …/api/docs/models/gpt-6-luna, …/gpt-6.2-sol | yes | ids, context, max output, efforts and prices match the config |
| pricing, deprecations, error-codes, rate-limits, embeddings, text-embedding-3-small, gpt-realtime-2.1-mini | **no** (the fetch proxy refused the host for these URLs) | carried forward from `reverification_fm2`, **PENDING_OWNER** |

Code that disagreed with the docs, and was fixed:

* The gateway accepted any `size` string for OpenAI images, and `prepare_provider_config` knows only the 3 standard
  sizes. It now applies the documented rules (§2).
* Strict-schema limits (10 levels, 5,000 properties, 1,000 enum values, root object, all properties required,
  `additionalProperties: false`) were not checked before the reservation. They are now (§3).

Still PENDING_OWNER: every model id and rate (owner re-check, then `.local/providers.json` OWNER_VERIFIED); the pages
listed as not read; a per-image cost ceiling for any size; whether "10 levels of nesting" counts scalar leaves. Here
only containers (objects and arrays) are counted.

## 2. Image size compatibility (gap G1, gateway side)

`apps/backend/src/brain_nexus/connectors/model_routing.py`:

* `openai_image_size_problem(size, *, allow_auto=True) -> str | None`: accepts `auto`, `1024x1024`, `1536x1024`,
  `1024x1536`, or custom `WxH` with both edges multiples of 16, max edge 3840, aspect 1:3..3:1, and
  655,360..8,294,400 pixels. Anything else is refused with a stable code:
  `IMAGE_SIZE_FORMAT`, `IMAGE_SIZE_NOT_MULTIPLE_OF_16`, `IMAGE_SIZE_EDGE_TOO_LARGE`, `IMAGE_SIZE_ASPECT_OUT_OF_RANGE`,
  `IMAGE_SIZE_PIXELS_OUT_OF_RANGE` or `IMAGE_SIZE_AUTO_NOT_ALLOWED`.
* `openai_image_request_problem(options)`: also checks quality (`low|medium|high|xhigh|max|auto`), `n` 1..10,
  `output_format` (`png|jpeg|webp|gif`, the four the adapter supports) and refuses `response_format`.
  `gateway_policy.request_problem` calls it for `provider_id == "openai"` IMAGE requests. The synthetic `mock`
  provider is not affected, so the existing 1080x1080 mock renders keep working.
* **Stable helper for lane C:**
  `provider_image_size_for_frame(width: int, height: int, *, provider_id="openai", allow_custom=False) -> ImageSizeChoice`.
  `ImageSizeChoice` has `frame`, `frame_aspect_ratio`, `size`, `width`, `height`, `aspect_ratio`, `exact_aspect`,
  `fit` (`exact` | `scale` | `cover_crop`), `scale` (cover factor provider→frame), `upscale`, `standard`, `source`
  and `as_dict()`. By default it returns the nearest **standard** size by aspect ratio, because only the standard
  sizes have cost ceilings:

  | Delivery frame | Provider size | Fit |
  |---|---|---|
  | 1080x1080 | 1024x1024 (1:1) | scale ×1.0547 |
  | 720x1280, 1080x1920, 1080x1350 | 1024x1536 (2:3) | cover_crop |
  | 1280x720, 1920x1080, 1200x628 | 1536x1024 (3:2) | cover_crop |

  `allow_custom=True` returns the closest docs-valid custom size instead (1080x1080 → 1088x1088, 1920x1080 →
  1920x1088, 720x1280 exact). A custom size still has no cost ceiling (`IMAGE_CEILING_UNKNOWN`).

## 3. Structured output validation and bounded repair

`apps/backend/src/brain_nexus/connectors/structured_output.py`:

* `validate_output(raw, schema)` returns problem classes `EMPTY`, `TOO_LARGE`, `MALFORMED_JSON`, `TRUNCATED`,
  `NOT_OBJECT`, `EXTRA_FIELD`, `MISSING_FIELD`, `WRONG_TYPE`, `ENUM`, `RANGE`, `LENGTH`, `PATTERN` or `OTHER`. Each
  problem carries a JSON pointer and a rule, never a value. The only local repairs are the ones that cannot change
  meaning: strip a BOM, whitespace and one code fence. Truncated JSON is never closed, extra fields are never
  dropped and types are never coerced.
* `run_with_repair(schema, call, *, max_repairs=1 (≤ 3), per_attempt_bound, budget_microcredits)`: one ask plus at
  most `max_repairs` re-asks with our own deterministic repair text (the previous output is never echoed back). Every
  attempt reserves its own pre-call bound before it is sent. An unknown bound or budget, a budget too small for the
  next attempt, or a settled cost above the bound all stop HELD before the next call. After the last repair it stops
  HELD `OUTPUT_INVALID_AFTER_REPAIRS`. Provider errors are never repaired: UNCERTAIN gives HELD `PROVIDER_UNCERTAIN`
  (reconcile; the bound stays charged), anything else gives HELD `PROVIDER_FAILED`.
* `attempts_bound(request, rate, max_repairs=n)` = (1 + n) × the gateway's strict bound.
* `gateway_policy.openai_structured_schema_problem(schema)`: refuses OpenAI STRUCTURED/REASONING schemas outside the
  strict-mode rules before anything is reserved.
* **Not wired** into `model_tasks.run_model_task`. That loop already bounds repairs (≤ 2) under the step reservation,
  but it falls back deterministically instead of holding. Switching it to HELD changes every Central Brain step and
  needs an owner decision (§8).

## 4. Editorial planning and brand consistency

`apps/backend/src/brain_nexus/agents/central_brain/editorial_rules.py`:

* `brief_completeness(brief)` checks topic, platform, format, objective, audience, knowledge points with evidence
  ids and the tone source. For financial content it also requires the disclaimer and refuses a CTA.
* `brand_voice_from_guidelines(guidelines)` uses an explicit directive grammar over guideline/tone memory:
  `Prefer "X" over "Y"`, `Use "X", not "Y"`, `Avoid: …`, `Never say "…"`, `Always include "…"`, `Short sentences`,
  `No hype`, `No promises`, `No emojis`, `No exclamation marks`. Each rule keeps its source guideline. Prose with no
  directive is listed as `unparsed`, never guessed. The synthetic seed tone ("Short sentences. No hype and no
  promises.") gives three rules.
* `check_copy(text, voice, channel, title=, financial=)`: banned phrase BLOCK; term preference HOLD with a
  suggestion; required term, sentence length > 20 words, hype or promise vocabulary, emoji and `!` HOLD;
  per-channel length BLOCK; title, lines, bullets, hashtags and links HOLD; financial disclaimer or CTA BLOCK.
* `CHANNEL_FORMATS` covers `whatsapp_educational` (1000 chars, the existing sandbox limit), `youtube_short`,
  `youtube_longform` and `static_creative`. These are SANDBOX values pending the owner.
* `skills.editorial_brief` (A14/C018) now also returns `brand_voice` and advisory `brief_findings`. Ranking,
  selection, the HELD rule and the review gates are unchanged. `check_copy` is not yet called by `adapt_for_channel`
  or the A43 review (§8).

## 5. Financial claims: negation-aware disclosure rule (CE-FC-011, gap G5)

`apps/backend/src/brain_nexus/agents/central_brain/disclosure_rules.py`. Rule `disclosure.negated_guarantee.v1`,
status **PENDING_COMPLIANCE_OWNER_REVIEW**.

* Only explicit disclosure constructions are neutralised before the existing promotion patterns run, for example
  "returns are not guaranteed", "cannot be guaranteed", "past performance does not guarantee / is not a guarantee
  of", "there is no guarantee", "no investment is risk-free", "nobody can guarantee", "nothing is guaranteed".
  Each negation must apply directly to the guarantee word, within its own clause.
* A disclosure is disqualified by an exception clause ("except", "other than", "apart from", "besides") or by a
  double negation in front of it ("it is not true that", "myth that").
* These stay BLOCKED, and are tested: "guaranteed returns", "returns are guaranteed", "assured 12% returns",
  "returns are assured", "risk-free returns", "not only guaranteed but…", "not just guaranteed", "no risk,
  guaranteed", "not guaranteed, they are guaranteed", "we do not guarantee anything except 12% returns".
  "Assured N% returns" and "returns are assured" were added to `claims_b8b.MISLEADING_PROMOTION`, which is stricter
  than before.
* Used by `intent.classify`, `compliance.content_policy` / `claim_ledger`, `claims_b8b.prohibited_kind` and
  `claims_b8b.contradicts`. Other modules that read `PROMOTION_PATTERNS` directly (creative, video, portfolio, think
  tank, calendar) are unchanged, so they stay stricter.
* CE-FC-011: the runner now gives **MATCH**, so its `known_deviation` was removed. Runner result: MATCH 63, MISMATCH
  0, KNOWN_DEVIATION 0, NOT_RUN_MODEL_GATED 4, ERROR 0 (67 total).

## 6. Evaluation workflows

* `POST /sandbox/v1/staging-eval/evaluations` takes an optional `inputs` object (task_kind → input object; ≤ 12
  entries, ≤ 32 KiB, ≤ 8 levels). Each key must be a selected task, or a known task when `task_kinds` is omitted.
  Each value must validate against that task's input model. This closes gap G4. Contracts were regenerated.
* New `POST /sandbox/v1/staging-eval/modality-evaluations` (mock only, Idempotency-Key, internal principals). It runs
  text, image, embedding and speech end to end through the gateway with the synthetic provider and checks the
  results deterministically (`analytics/content_eval_modalities.py`). CLI without DB or network:
  `PYTHONPATH=src .venv/Scripts/python.exe -m brain_nexus.analytics.content_eval_modalities` → PASS 4/4.

## 7. Provider errors and cost bounds

* `connectors/adapters/openai_errors.py` is the decision table, with dispositions RETRY / NO_RETRY / UNCERTAIN. 400,
  404, 409, 413, 422 and other 4xx are NO_RETRY. 401/403 are AUTHENTICATION. A 429 is RETRY with Retry-After, or
  QUOTA_EXHAUSTED for billing codes. 500/502/503 are RETRY; 504 and 408 are UNCERTAIN. Connect, pool and refused
  connections are RETRY. Read or write timeouts, and a reset or protocol error after send, are UNCERTAIN and never
  re-sent. `openai_adapter.classify_sdk_error` uses this table.
* `gateway_policy.backoff_delay`: the wait is max(jitter, Retry-After). A Retry-After above `retry_after_cap_s` now
  stops the request (released, not charged) instead of retrying early at the cap.
* `gateway_policy.strict_token_estimate`: input is priced at max(input, cache-write, cached) rate, plus 1k-token
  per-bucket rounding headroom (+2 input units; +1 output unit for speech). A property test over 400 random usage
  splits shows that the settled cost (`usage_cost_b8a.actual_cost`) never exceeds the pre-call bound. The old bound
  could be exceeded: for example 860 µcr settled against a 700 µcr bound. Effect: the two-request smoke worst case
  goes from 1,200 to **1,750 µcr** (still within the 2,000 µcr GO), and the speech bound from 102,000 to 122,400 µcr.

## 8. Open items and owner decisions

* Compliance owner: review `disclosure.negated_guarantee.v1` (it is a relaxation of a BLOCK rule).
* Owner: model ids and rates OWNER_VERIFIED; image ceilings; the 7 pages that were not re-read.
* Decision needed: switch `model_tasks` from deterministic fallback to HELD after repairs, using
  `structured_output.run_with_repair`.
* Decision needed: enforce `editorial_rules.check_copy` in `adapt_for_channel` / A43 review. Enforcing it changes
  HOLD outcomes in existing workflows.
* Lane C: call `provider_image_size_for_frame` in production stage 12 and compose with `fit`.

## 9. Rollback

Revert the lane commits. There is no migration. The API change is additive (one optional field, one new endpoint);
regenerate the contracts after reverting.
