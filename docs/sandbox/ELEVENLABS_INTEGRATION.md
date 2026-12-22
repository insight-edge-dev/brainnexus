# ElevenLabs integration and the OpenAI → ElevenLabs → HeyGen pipeline (Mission 39 lane E)

Sandbox, pre-T00. Engineering status: **IMPLEMENTED + TESTED (mock transport only)**. Live status: **NOT LIVE-VALIDATED.** The real adapter ships **DISABLED**. No ElevenLabs, HeyGen or OpenAI request was sent while this lane was built, and no money was spent.

## Authority and scope

| Item | Value |
|---|---|
| Procurement row | **P07 ElevenLabs API**: SCOPE_AFTER_APPROVAL, owner L04. "Narration and voice with voice consent" (`docs/sandbox/API_INTEGRATION_READINESS.md`, row 9) |
| RC4 position | Optional provider; disabled until approved (`docs/h0/INTEGRATION_READINESS.md`) |
| Gateway registry decision | `SCOPE_AFTER_APPROVAL`, no rate card, cap 0. Only an override in the ignored local gateway settings can change it. |
| Beyond RC4 (**PROPOSED**) | The per-brand and per-automation provider pipeline (`media/provider_pipeline.py`), the narration cache, and the HeyGen external-audio lip-sync route |

## Verified API facts (AI-read 2026-12-22, not owner-verified)

The pages below were accessed on 2026-12-22. Every fact is an AI reading of public documentation, and the owner confirms it during owner verification.

| Fact | Source |
|---|---|
| `POST https://api.elevenlabs.io/v1/text-to-speech/{voice_id}`. JSON body: `text` (required), `model_id` (default `eleven_multilingual_v2`), `voice_settings` {`stability`, `similarity_boost`, `style`, `use_speaker_boost`, `speed`}, `seed` (0..4294967295), `apply_text_normalization` (`auto`/`on`/`off`), `pronunciation_dictionary_locators` (at most 3, `{pronunciation_dictionary_id, version_id}`), `previous_*`/`next_*` stitching (at most 3 request ids). | https://elevenlabs.io/docs/api-reference/text-to-speech/convert |
| `language_code` is "not supported for multilingual_v2 models". The adapter never sends it for that model. | same |
| Query `output_format`, default `mp3_44100_128`. 192 kbps MP3 needs the Creator tier; 44.1 kHz PCM/WAV needs the Pro tier. `enable_logging=false` (zero retention) is enterprise-only and is never sent. | same |
| Documented regional base URLs: `api.us`, `api.eu.residency`, `api.in.residency`, `api.sg.residency`. | same |
| Auth header: `xi-api-key`. | https://elevenlabs.io/docs/api-reference/authentication |
| Response headers: `character-cost` and `request-id`. | https://elevenlabs.io/docs/api-reference/introduction |
| Per-request limits: `eleven_multilingual_v2` 10,000 characters; `eleven_v3` 5,000; `eleven_flash_v2_5` 40,000; `eleven_flash_v2` 30,000. | https://elevenlabs.io/docs/models |
| `hi` (Hindi) is a listed `eleven_multilingual_v2` language, and so is `en`. | same |
| Billing unit: "per 1K characters for Text to Speech". Listed API price: "$0.08 per 1K characters" for Multilingual v2. Self-serve plans "deduct credits at a plan-specific rate". | https://elevenlabs.io/pricing/api |
| Voice read: `GET /v1/voices/{voice_id}` (fields include `verified_languages`). Voice list: `GET /v2/voices`. Model list: `GET /v1/models` (`can_do_text_to_speech`, `languages[].language_id`, `maximum_text_length_per_request`, `model_rates.character_cost_multiplier`). | https://elevenlabs.io/docs/api-reference/voices/get, …/voices/search, …/models/list |
| Pronunciation dictionaries: `POST /v1/pronunciation-dictionaries/add-from-file` (`.pls`) and `…/add-from-rules` (alias/phoneme rules). | https://elevenlabs.io/docs/api-reference/pronunciation-dictionaries |

### PENDING_OWNER (not verified, so not relied on)

- **Error codes.** The error page (https://elevenlabs.io/docs/api-reference/errors) returned HTTP 403 to automated fetches. The adapter classifies errors by HTTP status class only. It treats the `detail.status` values `quota_exceeded`, `too_many_concurrent_requests` and `system_busy` as tolerated aliases, not as facts.
- **Idempotency.** No idempotency mechanism is documented. As a result, a read timeout, a 5xx after send, or an unreadable 200 body is an **UNCERTAIN** charge. The gateway records it, never re-sends it, and the billing approver reconciles it. Only a connection that never reached the provider is retried.
- **Rate.** The owner's plan rate is pending. The $0.08/1K figure is AI_DOCS_READ and never admissible. `prepare-config` writes the rate as PENDING_OWNER, so the gateway refuses with COST_UNKNOWN.
- **Credits per character and the model multiplier** are plan-specific. The settle path uses the provider-reported `character-cost` header. When the header is absent, the cost is ESTIMATED: the reserved amount is kept, never 0.
- **`voice_settings` numeric ranges** are not documented on the pages read. The adapter applies a **local conservative bound**: 0..1 for stability, similarity_boost and style; 0.7..1.2 for speed. This bound is not a provider fact.
- **`eleven_v4` limit.** The sources conflict (100,000 on the models page, 10,000 in the pricing FAQ), so the model is omitted.
- **Pronunciation dictionaries.** Using one is supported: the owner records dictionary ids as `providers.elevenlabs.pronunciation_locators`, at most 3. Creating one is **not implemented** (PENDING).
- **Voice availability and model compatibility for the two configured voices** have not been checked against the live API (see the owner steps below).

## What was built

| Component | File |
|---|---|
| Adapter (disabled) with TTS body/query builder, audio validation (container sniff; WAV header parse), duration estimate, character accounting, error decision table, health, and free voice/model reads | `apps/backend/src/brain_nexus/connectors/adapters/elevenlabs_adapter.py` |
| Gateway registration: registry `elevenlabs` (P07), factory registered only when the local config routes it, staging allow-list | `connectors/provider_gateway.py`, `connectors/provider_setup.py`, `connectors/staging_usage.py` |
| Voice consent registry, voice selection, segmentation, billable key, narration cache, FFmpeg probe, `run_narration` | `apps/backend/src/brain_nexus/media/voice_tasks.py` |
| Voiceover render path (`/sandbox/v1/creative/voiceover/prepare`, `provider_id: "elevenlabs"`) | `media/render/production.py::_elevenlabs_voiceover` |
| Provider pipeline selection (automation > brand > default) | `apps/backend/src/brain_nexus/media/provider_pipeline.py` |
| Production stage 13 uses the selected narration provider (real mode only; mock runs stay mock) | `agents/central_brain/production_b9c.py::s_voiceover` |
| HeyGen external-audio route (`audio_asset_id`, upload inside the adapter call) | `connectors/adapters/heygen_adapter.py`, `media/video_tasks.py`, `connectors/gateway_policy.py` |
| Tooling | `apps/backend/scripts/elevenlabs_tool.py`, `./dev.sh elevenlabs …` |
| Templates | `apps/backend/config/elevenlabs_voices.example.json`, `apps/backend/config/provider_pipelines.example.json`, `.env.example` |

### Request flow (deterministic, first failure wins)

1. **Voice selection.** The order is: explicit voice, then the automation or brand override, then the language default. The defaults are EN `cBTYF7NiJbR8Bvmdeuse` and HI `CN3wrf4wja2qO5yPhs0E`, overridable with `ELEVENLABS_VOICE_ID_EN` and `ELEVENLABS_VOICE_ID_HI`. The model is `ELEVENLABS_MODEL_ID` (default `eleven_multilingual_v2`). If no voice is found, the task is HELD (`VOICE_PENDING_OWNER`).
2. **Language check.** The language must be verified for the model. Otherwise the task is HELD (`LANGUAGE_UNVERIFIED`).
3. **Voice consent.** The voice, brand, language and use must be covered by a consent that is unexpired, not revoked, and recorded by a named human. This is checked on every submission and again before a cached reuse. Otherwise the task is HELD (`VOICE_CONSENT_*`).
4. **Segmentation.** The script is split at or below `min(documented model limit, max_chars_per_request)`. The default limit is 5,000 characters.
5. **Billable key.** The key is a hash over tenant, brand, provider, text, voice, model and settings, where settings include the output format, voice settings, pronunciation locators and variant. It is not keyed on the task id.
6. **Cache.** On a hit, the stored brand asset is reused. No request and no reservation are made. A hit counts only while the consent is in force and the asset is not EXPIRED, RESTRICTED or synthetic.
7. **Gateway.** The gateway applies, in order: scope, kill switch, idempotency, approval, route, owner-verified per-character rate, staged limits, activation records, the circuit breaker, and then the **budget reservation before the call**.
8. **Response handling.** The audio must match the requested container (MP3 or WAV); WAV must have a readable header and a non-zero duration. Otherwise the result is RESPONSE_INVALID with charge CONFIRMED, which makes it UNCERTAIN. The settle cost comes from the provider-reported `character-cost` (KNOWN).
9. **Storage.** The audio is stored with provider provenance (rights UNKNOWN, so publication is BLOCKED) and indexed in the cache. The existing ingest decodes it with FFmpeg, measures it, re-times the cues, concatenates the segments and mixes it over a SYNTHETIC bed.

## HeyGen external-audio finding (explicit)

**Documented: yes.** HeyGen v3 `POST /v3/videos` with `type: "avatar"` accepts `audio_url` or `audio_asset_id` "of an uploaded audio file", and both are "Mutually exclusive with script". HeyGen lip-syncs the avatar to the supplied audio: "a HeyGen avatar or an image speaks your script or audio with lip-sync". The audio-to-video guide says the video length "follows your audio", the asset is "MP3 or WAV, max 32 MB", and up to 30 minutes of audio can be rendered per request.

Upload: `POST /v3/assets` (multipart `file`; types include mp3 and wav). The upload reference says 50 MB, which conflicts with the guide's 32 MB; the lower bound is enforced.

Sources (accessed 2026-12-22):
- https://developers.heygen.com/reference/create-video
- https://developers.heygen.com/docs/audio-to-video.md
- https://developers.heygen.com/reference/upload-asset
- https://developers.heygen.com/docs/endpoint-version-comparison.md (v1/v2 sunset 2026-10-31; v3 is the supported API)

Implemented (**mock only**):
- `AvatarVideoTask` has optional `audio_sha256` and `audio_duration_ms` fields.
- `prepare_avatar_video` requires an avatar consent covering the brand and use (the HeyGen voice list does not apply in this mode). It also requires an ElevenLabs `VoiceConsent` with use `presenter_audio`.
- The duration bound is the measured audio length plus padding, rounded up to the billing increment.
- Inside the gateway call, the adapter re-hashes the narration from its `audio_source`, uploads it, and sends `audio_asset_id` with no `script` or `voice_id`. A voice `speed` setting is refused in this mode because it applies to HeyGen TTS only.

**PENDING_OWNER:**
- Billing for audio-driven videos is not documented: `POST /v3/videos` "can't be estimated yet". The same per-second bound and reconciliation apply.
- Whether an asset upload is billed is not documented.

The non-lip-sync alternative, `presenter_audio: "assembly"` (independent narration plus FFmpeg assembly over presenter or scene visuals through the existing `render_voiced_video`), stays available and **never claims lip-sync**.

**Gap.** The automatic presenter pipeline in production runs (`presenter_pipeline_b`, Mission 38) still requests HeyGen with a HeyGen voice. Wiring it to hand over the stored ElevenLabs narration when `presenter_audio == "external_audio_lipsync"` is not done in this lane. Stage 13 records the selection (`provider_pipeline`, `lip_sync`) in its evidence.

## Readiness and activation

```bash
./dev.sh elevenlabs readiness            # NOT READY today (exit 2): reasons + ordered owner steps; zero network
./dev.sh elevenlabs estimate --chars 12000 --language hi --usd-per-1k 0.08   # segments, duration, cost bound
./dev.sh elevenlabs prepare-config       # adds a DISABLED, PENDING_OWNER section/route/rate (backup kept)
```

Current state on this machine: `ELEVENLABS_API_KEY` is **ABSENT**. This was checked by name only: `grep -c '^ELEVENLABS_API_KEY=.' .env` returned 0. Readiness is NOT READY. Missing: CREDENTIAL_ABSENT, PURCHASE_PENDING, VOICE_CONSENT_MISSING, VOICE_CHECK_PENDING, ROUTE_PENDING_OWNER, RATE_PENDING_OWNER, OWNER_VERIFICATION_PENDING, REAL_EXECUTION_DISABLED, and the activation records.

### Owner / operator steps (in order; the AI never runs any of them)

1. Choose an ElevenLabs plan with API access and create an API key. Put `ELEVENLABS_API_KEY` in the root `.env` with an editor.
2. `./dev.sh elevenlabs prepare-config`
3. **Voice availability and model compatibility.** In a human terminal, run `./dev.sh elevenlabs voice-check --language en` and then `--language hi`. These are free reads (`GET /v1/models`, then `GET /v1/voices/{id}` for each configured voice), and they are real network calls. The check confirms that each voice exists, that `eleven_multilingual_v2` can do TTS and lists `en` and `hi`, and that `maximum_text_length_per_request` is at least the documented limit. A passing check is recorded in `.local/elevenlabs_voice_check.json`.
4. Record the voice consent for each voice, brand, language and use in `.local/elevenlabs_voices.json`, using the template. Use a named human; `provider_library` applies to premade voices.
5. In `.local/providers.json`, edit the elevenlabs speech route `model_id` (`eleven_multilingual_v2`) and the per-character rate from **your plan**, as USD per character × 1e6. Set both to source `OWNER_VERIFIED`. Confirm the plan tier before choosing a tier-gated output format.
6. `./dev.sh elevenlabs owner-verify …`, then `authorize … --models eleven_multilingual_v2`, then `billing-approve …` (independent approver), then `go … --max-requests 1`.
7. Set `BN_PROVIDER_REAL_ENABLED=1` for the single run only, then unset it. Reconcile any UNCERTAIN request with `./dev.sh elevenlabs reconcile …`.

## Tests (mock transport; zero network)

- `src/brain_nexus/tests/test_m39_elevenlabs_adapter.py` (DB-free)
- `src/brain_nexus/tests/test_m39_elevenlabs_gateway_db.py` (disposable DB)

They cover the following:
- the budget is reserved before the call
- an uncertain result is held and not re-sent
- a missing, revoked, expired, wrong-brand, wrong-language, wrong-use or AI-recorded consent is refused
- a disabled real adapter, a closed real gate, or the flag being off is refused
- a duplicate narration is reused, both by gateway replay and through the cache
- Hindi vs English voice selection and the brand override
- character accounting and the per-request limit
- format validation rejects bad audio
- the circuit breaker opens
- the HeyGen audio body and upload
- the external-audio consent and duration bound
- the end-to-end voiceover render (FFmpeg decode, concatenation, cache reuse)

## Rollback

Revert the lane E commits. No migration was added: the voice consent registry, the narration cache index and the pipeline registry are git-ignored JSON under `.local/`. To stop all use immediately: `./dev.sh elevenlabs kill --reason …`, or delete `.local/elevenlabs_voices.json`, which makes every request HELD.
