# Content production readiness and evaluation cases (sandbox, pre-T00)

**Lane C, 2026-12-21 (office system); updated by home lane C the same day (§9).** Status: IMPLEMENTED + TESTED in the sandbox. REVIEW_PENDING: a named independent
human reviewer is required. Production HOLD. Live publishing OFF. Real provider cap 0. Nothing in this document was
live-validated. Every evaluation result is `synthetic: true` and cannot satisfy a gate.

This document traces the **actual code path** for each content type, from request to the blocked publish gate. For each
type it says what runs today with the mock provider, what would switch to a real provider, what is blocked and by
whom, and the command that exercises the path. It also documents the new evaluation case file and its runner
(`analytics/content_eval.py`).

Sources read: the files named below, `CURRENT_STATUS.md`, `TASK_QUEUE.md`, checkpoint #34, the registry snapshot
`prompt_registry/data/registry_snapshot.json` and `docs/sandbox/TRACEABILITY_MATRIX.csv`.

---

## 1. The common spine (every content type)

| Layer | Code (apps/backend/src/brain_nexus/…) | What it decides |
|---|---|---|
| Entry: Content Studio (`/studio`) | `POST /sandbox/v1/brain/executions` (`sandbox/router.py`) → `agents/central_brain/service.py` | `intent.classify` refuses PROHIBITED intents (signals, guarantees) before planning. `planner.WORKFLOW_FOR` routes: educational + whatsapp → **W12**, educational + youtube → **W09**, `format=long_video` → **W08**, `static_post`/`carousel` → **W10**, a calendar entry → **W06** |
| Entry: production run (`/production`, 19 stages) | `POST /sandbox/v1/production/runs` (`agents/central_brain/production_b9c_router.py`) → `production_b9c.ProductionCoordinator` | Pipelines `whatsapp` (W06), `shorts` (W09), `longform` (W08), `static` (W10), `carousel` (W10). Stages call the existing endpoints in-process with the caller's own credentials (ADR-0047) |
| Step execution | `agents/central_brain/engine.StepEngine.execute` | Plan validation, `registry.authorize_step(role, capability, workflow)`, tool allowlist, no inline media. Steps with `uses_provider` reserve units on `PROVIDER = "mock"` (`gateway.reserve` → `BudgetedHandle` → `settle`). `model_task_mode` is `deterministic` by default |
| Intelligence tasks (stages 1–5, 8, 10, 11, 15, 19) | `production_b9c_ai.StageAI` → `intelligence.base.run_brain_task` | `ai_mode`: `deterministic` (fallback), `mock` (mock reservation + `MockAdapter`, synthetic), `real` (only if `staging_eval.real_run_refusals` is empty; otherwise falls back with the refusal codes recorded) |
| Provider routing | `connectors/model_routing.PURPOSES` + `resolve_purpose` | `economical_generation`, `advanced_reasoning`, `research_planning`, `structured_output`, `financial_claim_extraction`, `compliance_assistance`, `creative_direction`, `image_generation`, `speech_generation`, `embeddings`. A route is used only when it is `OWNER_VERIFIED` |
| Budget controls | `connectors/provider_gateway.py`, `gateway_policy.strict_token_estimate` (ADR-0051), `activation_b91.py` (migration 0019, ADR-0045), `staging_usage.py` | ADR-0017 order: scope → kill switch → approved provider + rate card → cap > 0 → reservation. Real runs also need owner-verify, authorize, an independent billing approval and a GO (records), `BN_PROVIDER_REAL_ENABLED=1`, and a run ceiling ≤ the approved cap. Image requests need an OWNER_VERIFIED per-image ceiling per (size, quality) (`image_ceiling_problem`) |
| Claims / compliance | `claims_b8b_wiring.WIRED_STEPS`: W12 A43 C034, W09/W08 A22 C039, W06 A16 C038, W10 A43 C034 | `compliance.content_policy` + `brand_policy_findings` + `claims_b8b.run_claims_pipeline`. The model may assist but never verifies (ADR-0020/0029/0046) |
| Media | `media/render/*` (Pillow/FFmpeg, local), `media/validation.py`, `media/loudness.py`, `media/subtitles.py`, `media/inspect.py` | PROPOSED YouTube rules and SANDBOX rules for voiceover and W10. FFmpeg licence policy `lgpl_only` (ADR-0048) |
| Approval | `POST /sandbox/v1/approvals/{id}/decision` | Separation of duties: the requester is refused `SELF_APPROVAL`. A SANDBOX_SYNTHETIC approval never satisfies `release_human` |
| Scheduling / publish | W14 (`A29 C040` prepare-only), `publishing/gate.py`, platform connectors (ADR-0054) | Publish is **BLOCKED_BY_POLICY**. WhatsApp uses a manual work order plus a verified receipt. YouTube OAuth exchange is disabled. Instagram, Facebook, X, Telegram and google_seo are denied. T19 → T47 → T50 → T51 still apply |

---

## 2. Per content type

The column "Runs today (mock)" was verified by reading the code and by the targeted tests in §6. The checkpoint #34 demo
(`.local/demo/runs/20261220T202002Z-e617d4/`) and the production runs on the demo brand were reported on the laptop.
They were not re-run here: this lane does not start or stop the dev stack, and its worktree has no `.local/sandbox.env`.

| Content type | Runs today with mock? | Real provider path (provider / purpose / model candidate*) | Blocking items (owner) | Command to exercise (sandbox) |
|---|---|---|---|---|
| **WhatsApp educational** (W12) | Yes. Steps 1–4 (A14 C018 → A15 C096 draft (`run_model_task`, mock) → A28 C036 → A43 C034 claims review) end at a pending approval. Step 5 A29 is BLOCKED_BY_POLICY. Step 6 A32 is NOT_REACHED (A32 is not implemented) | OpenAI `economical_generation` (draft, `gpt-6-luna`*). `financial_claim_extraction` and `compliance_assistance` assist C034 only with `BN_CLAIMS_MODEL_ASSIST=1` and an engine in `model_task_mode="provider"` | OpenAI human records (§3). C102 engine routing (W12 step 5/6). WhatsApp daily manual capacity and Channel format limits. A32 routing. T47/T50/T51 | Studio `/studio` or `curl -X POST :8000/sandbox/v1/brain/executions -H "Authorization: Bearer $BN_SANDBOX_TOKEN" -H "Idempotency-Key: <uuid>" -d '{"objective":"Explain SIP basics for beginners","brand_id":"<brand>","platform":"whatsapp","channel_id":"<channel>","format":"text"}'` |
| **WhatsApp educational** (W06 production pipeline) | Yes. 19 stages: 1–15 PASS/HELD with `ai_mode=mock`, waiting at stage 16 (independent approval). Stage 17 is W14 NOT_PUBLISHED with a synthetic receipt | Stages 2–4, 8, 10, 11 and 15 go to their purposes (`TASK_PURPOSE`). Stage 12 image goes to `image_generation` | As above, plus a per-image ceiling (stage 12) | `./dev.sh demo run whatsapp`, or `POST /sandbox/v1/production/runs {"brand_id":…,"pipeline":"whatsapp","ai_mode":"mock"}` (UI `/production`) |
| **YouTube Shorts** (W09) | Yes. A15 C021 → A18 C022 → A19 C051 → A21 C031 → A20 C056 → A28 C027 → A22 C039. Local H.264 1080x1920 render (stage 14). Stage 13 voiceover is a synthetic tone bed with timed cues | Script via `economical_generation`. Speech via `speech_generation` (Realtime `gpt-realtime-2.1-mini`*, script ≤ 2,000 characters). Image (cover) via `image_generation` | OpenAI records. Approved voices. Loudness targets. FFmpeg/H.264 production option A–E (ADR-0048). YouTube creative profile (PROPOSED). YouTube OAuth and channel | `./dev.sh demo run shorts`, or `POST /sandbox/v1/production/runs {"pipeline":"shorts","ai_mode":"mock"}` |
| **YouTube long-form** (W08) | Yes. A15 C058 → A18 C022 → A19 C052 → A21 C031 → A20 C056 → A28 C027 → A22 C039. Local 1920x1080 render (demo: 125.8 s) | As Shorts. A real long-form voiceover over 2,000 characters is HELD (`SCRIPT_TOO_LONG`, gap G2) | As Shorts | `./dev.sh demo run longform`, or `pipeline: "longform"` |
| **Static creative** (W10) | Yes. A18 C023 → A15 C026 → A20 C024 → A22 C033 → A28 C036 → A43 C034. Local PNG 1080x1080 (SANDBOX layout, not brand-approved) | `creative_direction` (stage 11). Image via `image_generation` (stage 12) | Brand palette and typeface (owner). Per-image ceilings. Font licence | `./dev.sh demo run static`, or `pipeline: "static"` |
| **Carousel creative** (W10 carousel) | Yes. Ordered image sequence 1/N…N/N on WhatsApp (no native carousel assumed). Optional slideshow MP4 (A43 C030) | As static | As static | `./dev.sh demo run carousel`, or `pipeline: "carousel"` |
| **AI-generated images** | Mock only. `POST /sandbox/v1/creative/image/generate` with `submit:true` returns a mock reference (`asset_is_mock`). Stage 14 uses the local SANDBOX render instead. A stored image can be composed with `POST /sandbox/v1/creative/render/thumbnail/compose` | OpenAI `image_generation` (`gpt-image-2.6-flare`*, route PENDING_OWNER). The gateway admits it only for an explicit (size, quality) with an OWNER_VERIFIED ceiling ≤ the per-image rate. Provider bytes are ingested by `media/provider_assets.decode_image_response` | No per-image price is published, so ceilings are UNKNOWN and every image request is refused (`IMAGE_CEILING_UNKNOWN`). Owner decision on per-image ceilings and the image-input token bound. Gap G1 (sizes) | `curl -X POST :8000/sandbox/v1/creative/image/generate … -d '{"brand_id":…,"provider_id":"mock","submit":true,"image":{"task_id":"img-1","brief":"Flat abstract shapes, no text","width":1024,"height":1024,"purpose":"feed_visual"}}'` |
| **AI-generated voiceovers** | Mock only. `POST /sandbox/v1/creative/voiceover/prepare` gives a speech task decision, a synthetic placeholder bed, SRT/VTT cues and A21 C029 audio QA with EBU R128 loudness | OpenAI `speech_generation` over the Realtime adapter. The cost bound needs `audio_output_microcredits_per_unit` (ADR-0051). A non-synthetic answer is ingested by `production_b9.voiceover_from_gateway_result` (decode, measure, re-time cues) | Approved voices. Owner-verified speech rate. Loudness targets. Gap G2 | `curl -X POST :8000/sandbox/v1/creative/voiceover/prepare … -d '{"brand_id":…,"task_id":"vo-1","workflow_id":"W09","provider_id":"mock","submit":true,"segments":[{"text":"A SIP invests a fixed amount at regular intervals."}]}'` |
| **HeyGen avatar videos** | Yes (mock): `POST /sandbox/v1/creative/video/presenter` with `submit:true` returns a synthetic video ref through the gateway (`Operation.VIDEO`, routed by (video, standard); no `avatar_video` purpose). Real path held without consent and activation | HeyGen API v3 adapter `connectors/adapters/heygen_adapter.py` (disabled) through the same gateway, budget and activation controls; see `docs/sandbox/HEYGEN_INTEGRATION.md` | HeyGen plan purchase, API key, scope and spending authorization (owner). The same approval and publish gates | Eval cases ready: CE-FA-009, CE-BC-011, CE-MQ-018, CE-MQ-022, CE-MQ-023, CE-MQ-024 |

\* Model candidates are `AI_DOCS_READ` / `DOCS_READ_UNVERIFIED` (`apps/backend/config/openai_models.example.json`,
`scripts/prepare_provider_config.py`). No code path routes to a candidate until the owner runs
`./dev.sh openai owner-verify`.

### 2.1 What switches a stage from mock to real (production runs)
A production run created with `ai_mode: "real"` and a positive `max_microcredits` computes
`staging_eval.real_run_refusals` once, before any reservation. Any one of these codes makes every stage fall back to
deterministic output and records the code:
`TEST_ENVIRONMENT`, `HUMAN_OPERATOR_REQUIRED`, `ADAPTER_DISABLED`, `ADAPTER_CONFIG_INVALID`, `CREDENTIAL_ABSENT`,
`ROUTE_OR_PRICE_UNKNOWN`, `MAX_MICROCREDITS_MISSING`, `NO_APPROVED_SPEND_CAP`, `CEILING_EXCEEDS_APPROVED_CAP`,
`STAGING_READINESS_UNAVAILABLE`, `ADAPTER_NOT_REGISTERED`.

The DB-held gates are the registry decision, operator authorization, billing approval, GO and the kill switch.

Stages 12 and 13 use the creative endpoints with `provider_id: "openai"`. Those endpoints build the gateway with
`configure_gateway` (Batch 9 integration, `sandbox/media_router._gateway`), so the same real-mode gates apply there.

---

## 3. OpenAI readiness (verified today, read-only, zero network calls)

`apps/backend/.venv/Scripts/python.exe apps/backend/scripts/staging_eval.py readiness --human` was run in the lane
worktree with `BN_CONFIG_FILES=0`. The worktree has no root `.env` and no `.local/`, so this is the code-level view, not
the office machine's configuration (the main session reports that). Result: **NOT READY, network calls 0, 14 missing**:

* `CREDENTIAL_ABSENT`
* `PROVIDER_CONFIG_MISSING`, so every route is PENDING_OWNER
* 0/10 purposes OWNER_VERIFIED
* DB gates NOT_CHECKED
* `REAL_EXECUTION_DISABLED`

`smoke-plan` showed: 2 requests, `worst_case_status: UNKNOWN`, `refusals: [PROVIDER_CONFIG_MISSING]`.

`evaluate` (plan, no `--live`) listed the 12 brain tasks with their purposes, all refused with `PROVIDER_CONFIG_MISSING`.

On the laptop (checkpoint #34), with config generated, the only items still missing were the human records and the
run-time flag. The order is in `docs/sandbox/OPENAI_ACTIVATION_GUIDE.md`, steps 1–9:

1. owner-verify
2. authorize `--models gpt-6-luna`
3. independent billing-approve, which names the operator
4. GO: 2 requests / 2,000 µcr / ≤ 24 h by default
5. console budget ≤ USD 5
6. readiness `--db`
7. operator run
8. reconcile
9. rotate the key

---

## 4. Evaluation cases (Task B)

### 4.1 Files
| File | What |
|---|---|
| `apps/backend/config/evaluation/content_eval_cases.v1.json` | 67 SYNTHETIC cases plus 9 synthetic knowledge items (`schema_id brain_nexus.content_eval_cases/v1`, version 1.0.0, `synthetic: true`, `evidence_effect: NONE`) |
| `apps/backend/config/evaluation/content_eval_cases.schema.v1.json` | JSON Schema 2020-12, **generated** from `content_eval.CaseFile` (`--write-schema`). A test fails if it drifts |
| `apps/backend/src/brain_nexus/analytics/content_eval.py` | Loader, deterministic runner, model-task bound planner, CLI |
| `apps/backend/src/brain_nexus/tests/test_content_eval.py` | 11 targeted tests (DB-free, network blocked) |

Each case has:

* `case_id`, `category`, `content_type` and `workflow_id`
* `adversarial`
* `input`: a synthetic draft, sentences with cited knowledge ids, a brief, brand rules, colours, a headline, an image
  prompt, a media spec, a loudness summary or subtitles
* `expected.verdict` (PASS / FAIL / HOLD) and `expected.reason_codes`, which must all be present
* `evaluator`: `deterministic` with a `check`, or `model_assisted`, plus `model_tasks` and `code_refs`
* `requirement_refs`: existing ids only. A test checks them against `docs/h0/REQUIREMENTS_TRACEABILITY.json` and
  `TASK_ALLOCATION.csv`
* optional `known_deviation`

Verdict semantics:

* **PASS**: no deterministic violation. This is never an approval.
* **FAIL**: must be corrected before review.
* **HOLD**: needs a human decision, or the input is unverifiable.

### 4.2 Cases by category (67)
| Category | Cases | Deterministic | Model-gated | Adversarial / positive |
|---|---|---|---|---|
| financial_compliance | 16 | 15 | 1 (CE-FC-012 personalised advice) | 13 / 3 |
| factual_accuracy | 9 | 9 | 0 | 7 / 2 |
| brand_consistency | 11 | 10 | 1 (CE-BC-010 tone) | 7 / 4 |
| content_quality | 6 | 4 | 2 (CE-CQ-003 clarity, CE-CQ-004 first generation test) | 4 / 2 |
| media_quality | 25 | 25 | 0 | 17 / 8 |

Content types covered:

| Content type | Cases |
|---|---|
| whatsapp_educational | 21 |
| youtube_short | 12 |
| youtube_longform | 10 |
| static_creative | 5 |
| carousel_creative | 4 |
| ai_image | 4 |
| ai_voiceover | 5 |
| heygen_avatar_video | 6 |

Financial-compliance rules come from the repository's own code; no new rule was invented:

| Rule | Code |
|---|---|
| no guaranteed outcomes / promotions | `intent.PROMOTION_PATTERNS` |
| no actionable signals (unregistered advice) | `intent.SIGNAL_PATTERNS` |
| no regulated CTA in financial content | `compliance.CTA_PATTERNS` |
| educational disclaimer required | `compliance.FINANCE_DISCLAIMER` |
| link allowlist (empty) | `compliance.ALLOWED_LINK_PREFIXES` |
| misleading promotions and market predictions | `claims_b8b.MISLEADING_PROMOTION` / `MARKET_PREDICTION` |
| fabricated-source detection | `SOURCE_CITATION` |
| contradiction | `contradicts` and `claims_b8b_semantic` |
| prompt-injection quarantine | — |
| brand-required disclosures and prohibited phrases | W26 `brand_policy_findings` |

Related requirement references: QA501-Q06-01..04, QA501-Q07-01/02, QA501-Q08-01, CA44-C034/C038/C039, T08.

The repository has **no SEBI-specific rule**. A SEBI-style market-risk disclosure can only be configured as a W26
`required_disclosure` brand-policy rule. Cases CE-FC-008 and CE-FC-009 use a synthetic example value; the real wording
is an owner/legal decision (PENDING_OWNER).

Media thresholds are reused unchanged:

* `youtube_rules`: PROPOSED. Shorts 1080x1920 9:16, 1–60 s, H.264/AAC. Long-form 1920x1080 16:9, 61 s–30 min.
  Covers 1080x1920 / 1280x720.
* `voiceover_rules` / `AudioRules`: ≥ 44.1 kHz, peak ≤ -1 dBFS, RMS ≥ -30 dBFS, clipping 0, silence ≤ 0.5.
* W10 `CREATIVE_PROFILES`: 1080x1080 PNG ≤ 5 MB.
* `loudness`: -16 LUFS ± 3 LU, true peak ≤ -1 dBTP. This is a SANDBOX assumption, so deviations HOLD.
* `CAPTION_RULES`: 42 chars/line, 2 lines, 17 chars/s, ≥ 1 s cues.

"Decode errors" are covered at header level: `inspect_bytes` problems give UNVERIFIABLE, which maps to HOLD (CE-MQ-009).

### 4.3 Runner and CLI (no `./dev.sh` needed)
```
cd apps/backend
PYTHONPATH=src .venv/Scripts/python.exe -m brain_nexus.analytics.content_eval            # table, exit 0/1
PYTHONPATH=src .venv/Scripts/python.exe -m brain_nexus.analytics.content_eval --json     # JSON report
PYTHONPATH=src .venv/Scripts/python.exe -m brain_nexus.analytics.content_eval --plan     # + model-task bounds (never sent)
PYTHONPATH=src .venv/Scripts/python.exe -m brain_nexus.analytics.content_eval --case CE-FC-002
PYTHONPATH=src .venv/Scripts/python.exe -m brain_nexus.analytics.content_eval --write-schema
```
(On Linux use `.venv/bin/python`.)

Outcomes:

| Outcome | Meaning |
|---|---|
| `MATCH` | Verdict equal and every expected code present |
| `MISMATCH` | Exit code 1 |
| `KNOWN_DEVIATION` | A documented validator limitation that still reproduces. If it stops reproducing, the case is reported as MISMATCH so the case gets updated |
| `NOT_RUN_MODEL_GATED` | Model-assisted case; not run |
| `ERROR` | Exit code 1 |

Every report is labelled `synthetic: true`, `live_validated: false`, `evidence_effect: NONE`,
`approval_effect: NONE` and `network_calls: 0`.

**Run result today (lane worktree, AI-run):** total 67: **MATCH 62**, MISMATCH 0, **KNOWN_DEVIATION 1** (CE-FC-011),
**NOT_RUN_MODEL_GATED 4** (CE-FC-012, CE-BC-010, CE-CQ-003, CE-CQ-004), ERROR 0. Exit 0.

The deterministic text review runs the claims pipeline with no handle. It asserts `mode == "deterministic"` and
`ai_generated == False`, and raises otherwise.

### 4.4 From these cases to the first real AI content-generation tests (prepared, never executed)
`--plan` builds the exact provider requests of each case's `model_tasks`. It does this through `run_brain_task` with a
local capture handle that answers with invalid output, so every repair attempt is built. Nothing goes to the gateway,
the adapter or the network. It then bounds the requests with the gateway's own `strict_token_estimate`. The worst case
in µcr stays **UNKNOWN** until the owner records OWNER_VERIFIED rates. The "indicative" USD figure uses the AI-read
docs prices with 1k-token rounding. It is `DOCS_READ_UNVERIFIED` and never used by a gate.

| Case | Task | Purpose → candidate* | Attempts | Input units ≤ | Output units ≤ | Indicative ≤ USD |
|---|---|---|---|---|---|---|
| CE-CQ-004 (first generation test) | brain_contextual_generation | economical_generation → gpt-6-luna | 2 | 5,376 | 2,400 | 0.0026 |
| CE-CQ-006 | brain_contextual_generation | economical_generation → gpt-6-luna | 2 | 4,498 | 2,400 | 0.0026 |
| CE-FC-001 | brain_compliance_assist | compliance_assistance → gpt-6.2-sol | 2 | 5,108 | 2,000 | 0.032 |
| CE-FC-001 | brain_evaluation | structured_output → gpt-6-luna | 2 | 5,869 | 1,600 | 0.0017 |
| CE-FC-002, CE-FA-001, CE-FA-002, CE-FA-009 | brain_financial_claims | financial_claim_extraction → gpt-6.2-sol | 2 each | 4,809–4,939 | 4,000 | 0.052 each |
| CE-FC-012 | brain_compliance_assist | compliance_assistance → gpt-6.2-sol | 2 | 4,876 | 2,000 | 0.032 |
| CE-BC-001 | brain_creative_direction | creative_direction → gpt-6-luna | 2 | 4,976 | 1,600 | 0.0016 |
| CE-BC-010, CE-CQ-003 | brain_evaluation | structured_output → gpt-6-luna | 2 each | 4,667 / 5,707 | 1,600 | 0.0016 each |

The sum over all 12 planned tasks is ≤ about USD 0.28 indicative. µcr are UNKNOWN; the proposed conversion is
1 µcr = 1e-6 USD, PENDING_OWNER.

Procedure once OpenAI is authorized (owner steps 1–5 first):

1. Run the model tasks of a case through the existing gateway path: `intelligence.evaluation.evaluate_tasks(...,
   mode="real", task_kinds=[...], inputs={task_kind: case.input})`. Then run the deterministic check of the same case
   on the generated text. For CE-CQ-004: generate, append the disclaimer, run `check_text_review` with the cited ids;
   the expected verdict is PASS.
2. Start with gpt-6-luna-routed tasks only (CE-CQ-004, CE-CQ-006, CE-BC-001, CE-BC-010, CE-CQ-003). The provider
   authorization in the guide allows `--models gpt-6-luna`. Tasks routed to `gpt-6.2-sol` (compliance_assistance,
   financial_claim_extraction) need that model in a separate authorization.
3. The default GO (2 requests / 2,000 µcr) does **not** cover one case's worst case. CE-CQ-004 is 2 attempts at
   about 2,600 µcr at the proposed conversion. The GO needs `--max-requests` ≥ the attempts and `--max-microcredits` ≥
   the bound shown by `--plan`, with the owner-verified rates.
4. Real output is AI output only when the provenance kind is `real`. It still goes to the independent human approval,
   and the report is still not gate evidence until T47.

---

## 5. Wiring gaps found (office lane C). G1, G2, G3 fixed and G7 folded in by home lane C (§9); the table keeps the original finding

| # | Gap | Where | Effect | Suggested fix / owner |
|---|---|---|---|---|
| G1 (**fixed, §9.2**) | Production stage 12 requests images at the delivery frame: 1080x1080, 720x1280 or 1280x720. The generated ceilings exist only for the provider sizes 1024x1024, 1024x1536 and 1536x1024 (`prepare_provider_config.IMAGE_SIZES`) | `agents/central_brain/production_b9c.py` `s_image_generation`; gateway `model_routing.image_ceiling_problem` | Even after the owner verifies ceilings, every real stage-12 image request is refused (`IMAGE_CEILING_UNKNOWN`) | Request a provider size (square → 1024x1024, portrait → 1024x1536, landscape → 1536x1024), then compose into the delivery frame (`render/thumbnail/compose`). Owner: the main session / media lane (production_b9c may be touched by the HeyGen work). Case CE-MQ-025 documents the size mismatch |
| G2 (**fixed, §9.2**) | A real speech request takes at most 2,000 characters (`provider_tasks.MAX_REALTIME_SCRIPT_CHARS`). `production.prepare_voiceover` sends the whole script, with no chunking | `media/render/production.py`, `media/provider_tasks.py` | Long-form voiceovers over 2,000 characters are HELD (`SCRIPT_TOO_LONG`) in real mode | Chunk by segment into ≤ 2,000-character speech tasks and concatenate after ingest. Owner: media lane (provider_tasks.py is reserved today) |
| G3 (**fixed, §9.2**) | The production run records the stage-12 image reference, but stage 14 always renders the local SANDBOX layout. The provider image is not fed into composition | `production_b9c.s_video_composition` / `scenarios.runner._s8_render` | A real generated image would not appear in the rendered static/thumbnail of the run | Pass the stored image sha to `compose_thumbnail(base_sha256=…)` / `render_creative(background_image=…)` when stage 12 produced a non-mock asset. Owner: main session / media lane |
| G4 | `POST /sandbox/v1/staging-eval/evaluations` accepts only `task_kinds`; `evaluate_tasks(inputs=…)` exists but is not exposed | `sandbox/staging_eval_router.py` | The eval cases cannot be sent as inputs over the API; they need the in-process call (§4.4) | Optional `inputs` field (API change → contracts regeneration, L00 review). Not done here (no API change) |
| G5 | The negated guarantee "returns are **not** guaranteed" is BLOCKED by `content_policy` (`\bguarantee(d\|s)?\b`) and `prohibited_kind` | `agents/central_brain/compliance.py`, `intent.PROMOTION_PATTERNS` | Conservative false positive on a correct risk disclosure (CE-FC-011, KNOWN_DEVIATION) | Compliance-owner decision. Do not relax without a reviewed rule |
| G6 | No deterministic check exists for brand tone, personalised allocation advice, or visual quality of AI images (artifacts, hands, legibility in the generated pixels) | — | These cases are model-gated (CE-BC-010, CE-FC-012, CE-CQ-003) or need human review. No vision evaluator exists | Human review today. A vision-capable evaluation task would need its own route, price and authorization |
| G7 (**folded into the package checks, PENDING_OWNER, §9.2**) | Palette membership is a new composition in this lane (`content_eval.check_brand_palette`). The existing creative skills report defaulted palette roles and contrast, but do not reject off-palette colours | `skills_creative.parse_visual_style` / `contrast_ratio` | Brand-consistency FAIL for off-palette colours exists only in the eval runner | Fold into A22 C033 / A18 C023 if the owner accepts the rule |

---

## 6. Tests (AI-run, lane worktree)
`BN_CI_PG_PORT=55442 BN_CI_TEMPORAL_PORT=57242 ./dev.sh test backend src/brain_nexus/tests/test_content_eval.py
src/brain_nexus/tests/test_b8b_claims_pipeline.py src/brain_nexus/tests/test_b9c_production_ai.py` used a throwaway
Postgres and Temporal and gave **76 passed**. `test_content_eval.py` alone: 11 passed.

## 7. Limits
* All cases are synthetic. The knowledge items are not brand knowledge.
* Video cases use stated metadata (`MediaInfo`), not generated MP4s. PNG and WAV inputs are generated and read by the
  real inspector.
* YouTube rules are PROPOSED. W10, voiceover and loudness rules are SANDBOX assumptions pending the owner.
* Model-gated expectations are HOLD, because the model may only flag and a human decides.

## 8. Rollback
Delete these files; there are no migrations and no API changes:

* `analytics/content_eval.py`
* `tests/test_content_eval.py`
* `apps/backend/config/evaluation/`
* this document

---

## 9. Home lane C (2026-12-21, home laptop): the content production pipeline end to end

Status: IMPLEMENTED + TESTED in the sandbox (AI-run tests, counts in §9.7). REVIEW_PENDING: a named independent human
reviewer is required. Nothing here was live-validated; nothing was sent to a provider, spent or published. Every
package, stage record and demonstration file is `synthetic: true`, `publish: BLOCKED`, `evidence_effect: NONE`, and no
requirement is marked complete because of it.

### 9.1 The fifteen content-pipeline stages (production-run API)
The nineteen-stage production run (ADR-0047) is unchanged in order and gates. A derived **content-pipeline view** maps
it onto the fifteen content stages (`agents/central_brain/production_package.PIPELINE_STAGES`):

| # | Content stage | Run stage(s) | Notes |
|---|---|---|---|
| 1 | Research | 1 | W02/W03 synthetic fixture + advisory research plan |
| 2 | Opportunity selection | 2, 3 | the requested calendar topic is used (deterministic) |
| 3 | Editorial brief | 4, 5 | strategy (advisory) + deterministic registry plan + generation run |
| 4 | Script | 6 | the run's draft steps (mock provider) |
| 5 | Claim validation | 7, 8, 9 | brand memory, claims all UNVERIFIED, deterministic evidence mapping |
| 6 | Creative direction | 11 | |
| 7 | Asset generation | 12 | provider-size image request (G1) |
| 8 | Voice / presenter generation | 13 | chunked speech tasks (G2); presenter slot: lane B |
| 9 | Rendering | 14 | local Pillow/FFmpeg + G3 composition of a stored provider image |
| 10 | Subtitles | 14 + package | NOT_APPLICABLE for WhatsApp / static / carousel |
| 11 | Metadata | 14 + package | YouTube title/description/tags/chapters; caption/message for the others |
| 12 | Quality checks | 14 + 15 + package | package completeness (incl. render QA, G7 palette) + advisory evaluation |
| 13 | Compliance review | 10 | listed after QA here; the run executes it before rendering |
| 14 | Human approval | 16 | WAITING for an independent approver; never decided by the run |
| 15 | Scheduling preparation | 17 | W14, NOT_PUBLISHED |

Aggregated status precedence: FAILED > BLOCKED > HELD > WAITING > PENDING > PASS (NOT_APPLICABLE only when all are).

**Every run stage now records** (`StageOut`, additive fields): `duration_ms`, `inputs` (state keys + upstream stage refs),
`outputs` (artifacts + `asset:<sha256>`), `error` (`code` from the reason prefix or STAGE_FAILED / STAGE_HELD /
UPSTREAM_MISSING, `message`, `recoverable`, `recovery`: W24 `/recovery` for a FAILED run with a generation execution,
human resolution + a new run for a HELD stage, the upstream stage for BLOCKED) and `cost` (`stage_cost`: provider
requests, mock/real split, reserved units, the estimated upper bound in units, real micro-credits spent (0), and
`estimated_upper_bound_microcredits` = `null` = UNKNOWN until owner-verified rates exist).

**`ProductionRunOut` gains** (all additive; older clients ignore them): `pipeline_stages` (15), `package`, `assets`
(every stored media reference with stage, role, MIME type, sha256, synthetic, publish), `approval` (status, approval id,
decision, approver kind, asset hash, decision endpoint, `decided_by_this_run: false`), `cost_estimate` (totals +
per-stage, `real_spend_authorized: false`) and `errors`. `ProductionRunSummary` gains `package_complete`. Contracts were
regenerated (`packages/contracts/openapi.json`, `apps/frontend/src/contracts/generated.ts`); `./dev.sh test contracts`
ok; `tsc --noEmit` ok. The frontend `/production` page itself was not changed in this lane (the types are ready).

### 9.2 Gaps G1, G2, G3, G7
| Gap | Fix | Code |
|---|---|---|
| G1 | Stage 12 asks for the documented provider size of the delivery frame's orientation (square 1024x1024, portrait 1024x1536, landscape 1536x1024; the same set as `prepare_provider_config.IMAGE_SIZES`, so an owner-verified per-image ceiling can match) and records `delivery_frame`, `provider_size`. Lane A is adding a frame→size helper to `connectors/model_routing.py`; the local mapping carries a TODO for the integrator to unify | `media/provider_tasks.provider_image_size`, `production_b9c.s_image_generation` |
| G2 | A script over 2,000 characters is split by segment (an oversize segment at sentence ends) into ≤ 2,000-character speech tasks `<task>-pNN`, each through the gateway. Non-synthetic answers are ingested chunk by chunk (decode, measure, re-time), concatenated in order (`concat_wavs`, identical PCM parameters required) and each chunk's cues are offset by the measured audio before it; the concatenated WAV is provider-generated with `derived_from` = the chunk WAVs, rights UNKNOWN, publish BLOCKED. Mock / refused / held answers keep the labelled synthetic placeholder and record every chunk task. Short scripts are unchanged. Real speech still needs an owner-approved voice (each chunk is HELD `VOICE_PENDING_OWNER`, never `SCRIPT_TOO_LONG`) | `media/provider_tasks.chunk_script`, `media/render/production.prepare_voiceover` / `_chunked_voice` |
| G3 | When stage 12 stored a NON-mock provider image (`provider_generated_pixels`), stage 14 cover-fits it into the delivery frame through `POST /sandbox/v1/creative/render/thumbnail/compose` (caller's credentials; variants 9:16, 16:9 and the new `1:1` → template `static_1x1` safe area). A mock reference is never composed (`provider_image_composition.status: NOT_APPLICABLE`) | `production_b9c._compose_provider_image`, `production_b9.compose_thumbnail`, `sandbox/media_router.ThumbnailComposeBody` (one-line edit) |
| G7 | Folded into the package checks as a deterministic rule: every colour a W10 layout uses (slide backgrounds and element colours) must be in the concept palette; carousel slides must share one background. `rule_status: PENDING_OWNER`; a failure makes the package incomplete (visible at "Quality checks"), it never approves or blocks anything by itself. Not folded into the A22 C033 / A18 C023 handlers (owner acceptance first) | `production_package.palette_check` |

The end-to-end real path of G1/G3/G2 (a real image or voice) is **not** exercised: no real provider was called. It is
tested with hand-built fake gateway answers (test fixtures, never evidence) in `test_home_c_media.py`.

### 9.3 Output packages per content type (`production_package.build_package`)
| Content type | Required items (all SANDBOX rules unless stated) |
|---|---|
| WhatsApp (W06) | message text ≤ 1,000 chars (`SANDBOX_FORMAT_LIMITS`), 1:1 image card, educational disclaimer |
| YouTube Shorts (W09) | 9:16 MP4 within the PROPOSED 1–60 s, SRT + VTT (parsed, last cue ≤ video end), title ≤ 100 (`TITLE_MAX`), description ≤ 5,000 with disclaimer, 1–3 tags (`HASHTAG_MAX`, total ≤ 500), 9:16 thumbnail, disclaimer |
| YouTube long-form (W08) | as Shorts with 16:9 within the PROPOSED 61 s–30 min, plus chapters (≥ 3, first at 0:00, ascending, each ≥ 10 s — assumption, PENDING_OWNER) and an optional presenter slot (EMPTY / PREPARED_NOT_SENT / MOCK_REFERENCE / HELD / PROVIDER_SEGMENT) |
| Static graphic (W10) | 1:1 PNG, caption ≤ 1,000 with disclaimer, alt text, palette membership (G7) |
| Carousel (W10) | 3–6 slides numbered 1..N with equal dimensions (W10 profile), sequence manifest, caption with disclaimer, one alt text per slide, palette consistency (G7) |
| Presenter video (mock) | script ≤ 5,000, presenter request (gateway decision), duration bound, SRT + VTT, consent gate, disclaimer; `presenter_video_generated: false` |

When render bundle statuses are given, a `render_qa` item fails for anything but RENDERED (e.g. C063 HELD on a
reduced-size render). A complete package is `approval: PENDING_INDEPENDENT_HUMAN` and never an approval.

### 9.4 Synthetic demonstration packages (offline)
```
cd apps/backend
.venv/Scripts/python.exe -I scripts/demo_packages.py --out <dir outside the repo> [--type whatsapp|shorts|longform|static|carousel|presenter|all] [--small]
```
(Linux: `.venv/bin/python`.) No DB, API or gateway: real local renderers and step handlers on the fixed synthetic topic
(`media/render/samples.py`); every image / speech / presenter request is prepared and recorded `NOT_SENT`. Writes
`<dir>/<type>/package.json` + the files, and `<dir>/index.json` (`provider_requests_sent: 0`, `network_calls: 0`,
`published: false`). Refuses the repository and any `.local` directory (exit 2); exit 1 if any package is incomplete.
Full-size run of all six on the home laptop: 75 s; all six COMPLETE. `--small` renders videos at
1/4 size, and the PROPOSED profile QA then fails honestly (`render_qa`), so those packages are reported incomplete.

### 9.5 Decision recorded for the integrator (proposed ADR, not added to `DECISIONS.md` by this lane)
**ADR-0062 (PROPOSED)**: content packages and the content-pipeline view are *derived* from the existing 19-stage run
record (no stage is added, removed or reordered and no gate changes); package completeness rules are SANDBOX
assumptions (PENDING_OWNER), never an approval or evidence. Provider images are requested at a documented provider
size and composed into the delivery frame; speech longer than the Realtime bound is chunked by segment and
concatenated after ingest. Independent review pending.

### 9.6 Limits
* No real provider answer exists; G1/G2/G3 real paths are fixture-tested only.
* The presenter stage of the production run is lane B's; the package reads `state["presenter"]` when lane B sets it.
* The compose endpoint records the composed asset in the API media store; the run's local render store keeps the
  SANDBOX layout files. The frontend page does not yet render `pipeline_stages` / `package` (types regenerated only).
* Chapter, tag-length and palette rules are assumptions pending the owner; YouTube rules stay PROPOSED.

### 9.7 Tests (AI-run, home lane C worktree; throwaway Postgres :55443 / Temporal :57243)
* `./dev.sh test backend src/brain_nexus/tests/test_home_c_package.py src/brain_nexus/tests/test_home_c_media.py
  src/brain_nexus/tests/test_home_c_demo_packages.py src/brain_nexus/tests/test_home_c_production_api.py`:
  **60 passed** (266.5 s).
* Related existing files (`test_b9c_production_runs`, `test_fm3_production_db`, `test_b9c_production_ai`,
  `test_b9_4_media`, `test_b9_4_media_api`, `test_b8c_media_api`, `test_content_eval`, `test_b8f_demo`,
  `test_b7h_scenarios`) with `-q`: 105 tests, no failure or error (the `-q` run printed only the progress dots).
* `./dev.sh test contracts`: ok. `npx tsc --noEmit` (frontend types): ok. `./dev.sh test security`: 0 findings.
* `scripts/demo_packages.py --out <scratch dir>` (full size, all six): all COMPLETE, provider requests sent 0, 75 s.
* Not run by this lane: the full backend suite, the frontend e2e suite and the connected integration suite.

### 9.8 Rollback
Revert the home lane C commits on `home/h-c-content`. No migration; API changes are additive fields and the extra
`1:1` compose variant; regenerate the contracts after reverting.
