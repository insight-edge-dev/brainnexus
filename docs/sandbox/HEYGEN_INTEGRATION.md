# HeyGen pilot integration (sandbox, pre-T00, 2026-12-21, office)

AI-built engineering preparation. **Not gate evidence, not live-validated, not formally accepted.** No HeyGen request has been sent, no key exists on this machine, and nothing was purchased. Production stays on HOLD and live publishing stays OFF.

## 1. Authority (what RC4 actually allows)

| Source | Statement |
|---|---|
| Procurement matrix V501, row **P06 HeyGen API** | Decision **SCOPE_AFTER_APPROVAL**, owner **L04**. "Developer API prepaid usage; avatar capacity only if selected/needed." "Check API entitlement, consent, reuse, rights, output QA and clip unit economics. **No consumer subscription substitution.**" |
| Procurement measurement V501 | "Studio listed estimated $5 minimum prepaid amount, $6/min Avatar 6 1080p and $0.075/s 1080p video; verify entitled SKU/rates before pilot." Also: one API-only presenter slot is assumed in the quote, plus a candidate $29/mo if needed (unverified). |
| RC3 requirements tree | Tool tag **"HeyGen pilot"** on **A19 C052 (YouTube long-form)**. The tag on C080 (Instagram) and C090 (Facebook) does not apply: those platforms are OFF/EXCLUDED. C032 localization lists HeyGen only as a fallback. W09 Shorts (C051) has no HeyGen tag. |
| Master spec (batch F1 note) | "HeyGen: consented avatar only; asynchronous; reconcile a duplicate request before retry; hash the output." |
| Content delivery V47 | "Optional HeyGen/ElevenLabs after usage and voice rights and benchmark ... No new paid tool mandated." |

The integration therefore targets **presenter segments for W08 long-form**. A `short_presenter` use for W09 exists only as an owner-selectable option, and the consent record must name that use.

## 2. What to buy (purchase requirements)

The following comes from the official HeyGen help centre ("HeyGen API Pricing & Credits Explained", updated 2026-12-15) and developers.heygen.com, both read by an AI on 2026-12-21. **The owner re-checks it at purchase.**

- **Buy HeyGen API credits.** These are the Pay-As-You-Go API wallet on `platform.heygen.com`.
  - API access needs no subscription.
  - API credits are separate from web-plan credits. Creator ($29/mo) and Pro ($49/mo) web plans do not fund API calls. Buying one would be the "consumer subscription substitution" that P06 forbids.
  - Minimum top-up is USD 5. Credits expire 12 months after purchase and unused balance is not refunded.
  - Prices are those in force when each request is made; they cannot be locked in.
  - Failed, cancelled or refused requests are not charged.
  - Free monthly API credits ended in February 2026.
- **Enterprise** starts at USD 24,000/year with 30,000 API credits. It is not needed for the pilot.
- **The per-engine price table is only visible after sign-in** (`platform.heygen.com/pricing`). What is publicly stated:
  - 1 API credit = USD 1.
  - The `fast` service tier costs 2× the default rate. The adapter refuses `fast`.
  - Unverified figures: the RC4 measurement quoted $6/min for Avatar 6 at 1080p. A 2026 search summary quoted Avatar 6 Turbo at 1080p ≈ $3.00/min, Avatar IV photo ≈ $2.31/min and Avatar IV digital twin ≈ $4.83/min. **Use only the signed-in table.**
- **Limits on Pay-As-You-Go:**
  - 10 concurrent jobs;
  - script ≤ 5,000 characters;
  - up to 30 min per scene;
  - `POST /v3/videos` up to 10 per second.
- **API version:** v1/v2 ended on 2026-10-31. The adapter uses v3 only. On 2027-01-01 the default engine changes from Avatar IV to Avatar 6; the adapter always sends an explicit engine.
- **Pilot budget suggestion (the owner decides):**
  - Top up USD 20–50.
  - The independent billing approver caps the staging evaluation at **one clip**. Example: a 900-character script bounds at 120 s, about 64 s typical. At $3–6/min the worst case is $6–12 per clip.
  - `./dev.sh heygen estimate --chars N --usd-per-minute X --clips K` gives the bound for any plan.

**Avatar choice and consent:**
- A **stock/studio avatar** is a provider-licensed look: record it with `subject: stock`.
- A **digital twin** of a real person, such as the founder or a presenter, needs that person's signed consent. HeyGen also runs its own consent process for twins.
- Either way the consent goes into `.local/heygen_avatars.json`, recorded by a named human. The code cannot grant consent.

## 3. What was built

| Piece | File | Behaviour |
|---|---|---|
| Gateway operation | `connectors/provider_types.py` `Operation.VIDEO` | Per-second pricing (`RateSnapshot.unit="second"`). Needs no migration because `provider_requests.operation` is text. |
| Policy | `connectors/gateway_policy.py`, `usage_cost_b8a.py`, `model_routing.py` | The request must be one script (≤ 5,000 chars) plus `avatar_id`, `voice_id` and a bounded `max_duration_s`. Cost is bounded as bound × rate. A real per-second cost settles at the reserved bound (ESTIMATED) until reconciled; HeyGen reports no per-request charge. |
| Adapter | `connectors/adapters/heygen_adapter.py` | Ships **disabled** and is reached only through the gateway. Flow: `POST /v3/videos` with `Idempotency-Key` = gateway key (HeyGen replays repeats for 24 h), a bounded poll of `GET /v3/videos/{id}`, then a download from allow-listed https hosts only, with an MP4 check and hashing. |
| Charge classification | same | Failed render: not charged. Anything uncertain after submission keeps the video id and stays `UNCERTAIN`; it is never re-sent. This covers timeouts, cancellation, download failure and a render longer than the bound. `retrieve_video` completes it later without spending. |
| Webhook | `connectors/heygen_webhook.py`, `sandbox/webhooks_router.py` (home lane B) | Hex HMAC-SHA256 of the raw body in the `signature` header, compared in constant time. Events are deduplicated by `x-heygen-event-id` in a durable, tenant-scoped table (§6). Only video ids this deployment submitted are acted on. Unsigned `callback_url` notifications are never accepted. The sandbox route is mounted; a **public** endpoint still needs the HTTPS ingress (the VPS plan reserves `/webhooks/*` in the Caddy template) and a human registering it. Polling / reconciliation by id stays the primary path. |
| Tasks | `media/video_tasks.py` | Consent registry: brand, voice, use and expiry are all required; recorders marked as AI are refused. Duration bound = `ceil(chars / (8 × speed)) + 3 s`, rounded up to the billing increment (default 60 s). The clip ceiling is 300 s. |
| Studio/API | `POST /sandbox/v1/creative/video/presenter` (`media/render/presenter_video.py`) | W08/W09 presenter segment. `submit=false` prepares only. The mock returns a `mock://` synthetic reference. HeyGen without consent is HELD, and with consent but without approval it is refused by the gateway. A real answer would be ingested with provenance, rights UNKNOWN and publish BLOCKED. |
| Registry | `provider_gateway.py` | `heygen` = `SCOPE_AFTER_APPROVAL` (mirrors P06), cap 0. `staging_usage.ALLOWED_PROVIDERS` now includes `heygen`. **Owner acceptance is requested:** this line only makes a named-human authorization possible. |
| Tooling | `./dev.sh heygen …` (`scripts/heygen_tool.py`) | `readiness [--db]`, `estimate`, `prepare-config` (adds a disabled PENDING_OWNER section with a backup), `catalog avatars\|voices\|wallet`. The catalog commands are **human-only, free, real reads**. The human records reuse the guarded activation CLI: `scripts/openai_activation.py --provider heygen`. |
| Tests | `tests/test_heygen_*.py` | 45 DB-free + 5 gateway DB + 8 API cases (targeted runs green on a throwaway DB). No socket is opened. |

Not built by the office (2026-12-21): the webhook route, a Studio panel, a durable dedup store. Home lane B added
all three; see §6. Still not built: assembly of a HeyGen clip into the W08 FFmpeg timeline (the clip is stored as a
provider asset and composited manually in the sandbox).

## 4. Activation sequence (after purchase)

Each human step is run by the named person in an interactive terminal. AI sessions are refused.

| # | Who | Action |
|---|---|---|
| 0 | operator | `./dev.sh heygen prepare-config` (done 2026-12-21 on the office machine) |
| 1 | owner | Buy API credits (§2). Create an API key on platform.heygen.com. Add `HEYGEN_API_KEY=` to the root `.env` with an editor. Set the auto-reload amount low or turn it off. |
| 2 | owner | `./dev.sh heygen catalog avatars` and `catalog voices`. These are free reads. Choose one avatar and one voice. |
| 3 | owner | Record consent in `.local/heygen_avatars.json`. The template is `apps/backend/config/heygen_avatars.example.json`. |
| 4 | owner | Edit `.local/providers.json`: set `providers.heygen.engine_resolutions` to one engine at one resolution (for example `heygen-avatar-6-turbo` at `1080p`). Set the heygen video route `model_id` to that engine with source `OWNER_VERIFIED`, and its rate to `unit: second`, `output_microcredits_per_unit` = USD per second × 1,000,000, source `OWNER_VERIFIED`. Confirm `download_host_suffixes` against the host in the first real `video_url`, and `billing_increment_s` if HeyGen bills per second. |
| 5 | owner | `./dev.sh heygen owner-verify --name … --actor-id … --evidence-ref …` |
| 6 | owner | `./dev.sh heygen authorize … --models heygen-avatar-6-turbo` |
| 7 | independent billing approver | `./dev.sh heygen billing-approve … --max-microcredits <bound × rate> --per-request … --per-run … --daily … --operator-id … --operator-name …` |
| 8 | owner, not the operator | `./dev.sh heygen go … --operator-id … --max-requests 1 --max-microcredits <bound × rate>` |
| 9 | operator | `./dev.sh heygen readiness --db`. It must show READY except for the flag. Then set `BN_PROVIDER_REAL_ENABLED=1` for one `POST /sandbox/v1/creative/video/presenter` with `provider_id: heygen`, `submit: true`, and unset the flag afterwards. |
| 10 | billing approver | `./dev.sh heygen reconcile … --request-key … --actual-microcredits N`, with N taken from the HeyGen wallet/usage. |
| 11 | owner | Rotate the key if it was exposed anywhere. `./dev.sh heygen revoke --what ALL --reason …` ends everything. |

Stop at any time: `./dev.sh heygen kill --reason …` or `./dev.sh heygen revoke --what ALL --reason …`.

## 5. Rollback

- Revoke ALL.
- Remove the `heygen` section, route and rates from `.local/providers.json`, or restore its `.bak-*` copy.
- Delete `HEYGEN_API_KEY` from the root `.env`.
- Code rollback: revert commit `17b2134`. `Operation.VIDEO` rows, if any exist, are plain text and harmless.

## 6. Home lane B (2026-12-21, home laptop; AI-built, not gate evidence)

No HeyGen key exists on this laptop and **no HeyGen request was sent**. Everything below runs on mocks and scripted
in-process transports.

### 6.1 Contract re-verification (official docs, read-only, AI-read 2026-12-21)

Pages read: `developers.heygen.com/reference/create-video`, `/reference/get-video`, `/reference/delete-video`,
`/docs/webhooks`, `/docs/webhook-events`, `/docs/error-codes`, `/docs/usage-limits`.

| Item | Docs say | Adapter before | Now |
|---|---|---|---|
| `resolution` | `720p`/`1080p`/`4k`, default 720p; 4k only for Avatar III digital twins / studio avatars | 4k allowed for any engine | 4k refused unless `avatar_iii` |
| Caption sidecar | `caption: {"file_format": "srt"}`; sidecar via `subtitle_url`; `style` burns in | not requested, not retrieved | opt-in `request_captions` (default off, PENDING_OWNER cost); `subtitle_url` + `thumbnail_url` retrieved by id, host-checked, type-checked, hashed |
| Consent/expiry codes | `avatar_consent_required`, `avatar_expired`, `voice_expired` (400) | generic invalid request | classified, charge NONE, message names consent |
| Policy codes | `content_policy_violation` (400), `content_policy_blocked` (451), `avatar_not_usable` (400) | two undocumented names | documented codes added (old names kept as tolerated aliases) |
| Quota/plan codes | `insufficient_credit`, `usage_limit_reached`, `subscription_required`, `trial_limit_exceeded`, `plan_upgrade_required` (402), `quota_exceeded` (429), `workspace_payment_required` (403) | partial | all → QUOTA_EXHAUSTED |
| `503 render_not_started` | "nothing charged" | POSSIBLE after submit | charge NONE |
| Idempotency-Key | 1–255 `[A-Za-z0-9_\-:.]`, 24 h replay (even if the body differs slightly), 409 `request_in_progress` | matches | unchanged |
| Limits | 5,000 chars; 30 min/scene; PAYG 10 concurrent; `POST /v3/videos` 10/s; `GET /v3/videos/{id}` 500/min + 600/min/IP; 429 + `Retry-After` | matches | unchanged |
| Cancel | no cancel endpoint; `DELETE /v3/videos/{id}` deletes a video, in-progress/refund behaviour undocumented | n/a | never called; cancel = local request + reconcile |
| Webhook | `signature` = hex HMAC-SHA256(raw body); `x-heygen-event-id`; retries on timeout/5xx/429/408 (5 in ~35 s); 2xx within 5 s; **no timestamp** | library only | route + durable dedup (§6.3) |

**PENDING_OWNER (cannot be confirmed from public docs):** the per-engine price table (signed-in page); whether
`caption` adds cost; `2k` for Avatar 6 (only mentioned in the service-tier text); presigned URL lifetime; the exact
download/thumbnail host names (`download_host_suffixes`); `voice_settings.engine_settings` shape ("always include"
is stated without a schema); the `avatar_video.fail` payload fields; whether `DELETE` stops an in-progress render or
refunds; whether a webhook timestamp/replay window will be added; billing granularity (`billing_increment_s`).

### 6.2 Durable jobs, idempotency, consent, reconciliation (ADR-0059, PROPOSED)

- Migration **`0022_video_jobs`** (reversible; forced RLS on all three tables; round trip validated):
  `video_jobs`, `video_job_events` (append-only), `video_webhook_events` (append-only). `rights_status` is pinned
  `UNKNOWN` and `publish_status` `BLOCKED` by CHECK.
- `media/video_jobs.py`: the state machine (`TRANSITIONS`), gateway-outcome mapping, status mapping, cancel,
  reconcile-by-id. `media/render/presenter_video.py`: the job-backed submission used by Studio and W08.
- **Duplicate billable prevention:** key = (tenant, brand, provider, script SHA-256, avatar, voice, settings
  incl. `variant`). A second identical request returns the first job without a gateway call; under 8 parallel
  identical calls exactly one gateway submission happens (tested). A re-take must name a new `variant`.
- **Retries:** only after FAILED (documented not charged) with `retry: true` → attempt key `…:r2`; consent is
  re-checked. REFUSED or HELD jobs that never sent anything are re-claimed with the same key.
- **Consent:** checked at every submission path and again when the render finishes; expiry mid-flight → HELD
  (`MIDFLIGHT_AVATAR_CONSENT_EXPIRED`), the render is recorded but never used, and that job can never be re-sent.
- **Timeouts:** a render not finished within the bounded wait becomes SUBMITTED (video id known); an outcome
  without a video id stays UNCERTAIN and is listed `NEEDS_HUMAN_NO_VIDEO_ID`. `POST /sandbox/v1/creative/video/
  presenter/jobs/reconcile` completes jobs by id with free status reads only when real execution is enabled and the
  heygen section is enabled; otherwise `SKIPPED_PROVIDER_READS_DISABLED`. It never re-submits (`resubmitted: 0`).
  Cost reconciliation stays with the billing approver (`./dev.sh heygen reconcile`).
- **Cancel:** before any send → CANCELLED; after submission → `cancel_requested_at` only (the provider may still
  render and bill); reconciliation then moves the job to CANCELLED without using the asset.
- **Mock end to end:** the mock answer is turned into a locally rendered SYNTHETIC placeholder clip (solid frame +
  tone, FFmpeg) + thumbnail + SRT captions, stored with `synthetic: true` provenance. Without FFmpeg the job is
  UNCERTAIN `RENDERER_UNAVAILABLE` (nothing fabricated).
- **W08:** stage 14 of a `longform` production run calls `presenter_segment_b` (mock only) and records
  `presenter_segment` evidence; a problem there never changes the stage verdict.
- **Routes:** `GET …/video/presenter/readiness`, `GET …/video/presenter/jobs`, `GET …/video/presenter/jobs/{id}`,
  `POST …/video/presenter/jobs/{id}/cancel`, `POST …/video/presenter/jobs/reconcile`; `POST …/video/presenter`
  gains `retry`, `run_id` and returns `job`, `duplicate`, `cost_bound_microcredits`, `rate_source`, `cost_note`.
- **UI:** `apps/frontend/src/components/views/PresenterVideoPanel.tsx` in Content Studio: readiness/consent state,
  blockers, provider choice, preview (stored hash only), thumbnail, download, captions, status, failure/hold reason,
  cost bound (unknown stays unknown), cancel. Offline demo mode shows no panel.

### 6.3 Webhook route (ADR-0060, PROPOSED)

`POST /sandbox/v1/webhooks/heygen/{tenant_id}`. Secret: the env var NAMED by `providers.heygen.webhook_secret_env`
(default `HEYGEN_WEBHOOK_SECRET`); the value comes from the endpoint registration response and goes into the root
`.env` by hand. Outcomes: 413 too large, 404 unknown tenant, 503 secret not configured, 401 bad/missing signature,
400 missing event id / bad body (all audited `provider.webhook.rejected`); 200 `ACCEPTED` (reconcile signal),
`DUPLICATE` (stored event id: no-op), `IGNORED_EVENT`, `UNKNOWN_VIDEO` (stored + audited, nothing acted on).
Public exposure needs the VPS ingress + a human `POST /v3/webhooks/endpoints` registration (not done).

### 6.4 Smallest real smoke test (PREPARED, NOT EXECUTED)

`./dev.sh heygen smoke-plan --brand <brand> --avatar <avatar_id> --voice <voice_id> [--usd-per-minute X] [--write]`
prints (zero network) one clip with the shortest script (72 characters → bound 60 s at the default whole-minute
increment), its worst-case cost from the configured owner-verified rate (or a planning rate you pass), the readiness
gaps, and the exact commands:

```
./dev.sh sandbox backup
./dev.sh heygen readiness --db                        # READY except BN_PROVIDER_REAL_ENABLED
./dev.sh heygen smoke-plan --brand <brand> --avatar <avatar_id> --voice <voice_id> --write
./dev.sh heygen billing-approve ... --max-microcredits <bound x rate> --per-request <bound x rate> ...   # billing approver
./dev.sh heygen go ... --max-requests 1 --max-microcredits <bound x rate>                               # owner
BN_PROVIDER_REAL_ENABLED=1 ./dev.sh up                                                                  # operator
curl -sS -X POST http://127.0.0.1:8000/sandbox/v1/creative/video/presenter \
  -H "Authorization: Bearer $BN_SANDBOX_TOKEN" -H 'Content-Type: application/json' \
  --data @.local/heygen_smoke_request.json
./dev.sh stop && ./dev.sh up                                                                            # flag unset
curl -sS 'http://127.0.0.1:8000/sandbox/v1/creative/video/presenter/jobs?brand_id=<brand>' -H "Authorization: Bearer $BN_SANDBOX_TOKEN"
./dev.sh heygen reconcile ... --request-key <media:video:...> --actual-microcredits <from the HeyGen wallet>
```

Example bound: 60 s × $6/min (the unverified RC4 quote) = **$6.00 worst case for the one clip**; at the unverified
$3/min Avatar 6 Turbo figure, $3.00. Only the signed-in price table counts. The AI never runs these steps.

### 6.5 Rollback (lane B)

`alembic downgrade 0021_platform_connectors` drops the three tables (no other table touched), then revert the lane B
commits. Webhook rows and job rows are sandbox data only.

## 7. Activation readiness with the owner's HeyGen key (home lane B, 2026-12-21; AI-built, not gate evidence)

The owner now has a HeyGen API key. **That does not authorize paid execution.** The AI sessions sent no HeyGen
request of any kind, including the free catalog and wallet reads, and never read the key. Every real step below is
run by a named human. The key goes into the root `.env` as `HEYGEN_API_KEY=` (the integrator added the empty field on
`development/dec21-home`), edited in a text editor and never echoed.

### 7.1 Docs verification (official public docs, read-only, AI-read 2026-12-21)

Pages read: `developers.heygen.com/reference/list-avatar-looks`, `/reference/list-voices`, `/docs/usage-limits`, and
`help.heygen.com/en/articles/10060327-heygen-api-pricing-explained` (page states "Last Updated: December 15, 2026"). The
§6.1 pages still apply.

| Item | Docs say (2026-12-21) | Code |
|---|---|---|
| Avatar catalog | `GET /v3/avatars/looks`. Filters: `avatar_type` (studio_avatar / digital_twin / photo_avatar), `ownership` (public / private), `group_id`. `limit` is 1–50 (default 20) and pagination uses `token` / `has_more` / `next_token`. A look `id` is the `avatar_id` for `POST /v3/videos`. Item fields: `supported_api_engines`, `default_voice_id`, `preferred_orientation` (portrait / landscape / square) and `status` (private only: processing / completed / failed / pending_consent). | `HeyGenClient.list_avatar_looks` matches. The cache keeps id, name, type, gender, default voice, engines, orientation and status. Preview URLs are dropped because they expire. |
| Voice catalog | `GET /v3/models/audio/voices`. `type` is private (default) or public. `limit` is 1–100 (a public page returns at most 50). `language`, `locale`, `gender`, `age`, `tags` and `query` filter public voices only. Fields: `voice_id`, `mode` (professional / instant), `name`, `language`, `gender`, `status` (PENDING / ACTIVE / FAILED), `locale`. | `list_voices` matches. `preview_audio_url` is not cached because the docs say it expires. |
| Engines | `avatar_v`, `avatar_iv`, `avatar_iii`, `heygen-avatar-6`, `heygen-avatar-6-turbo` | `ENGINES` matches. The adapter always sends an explicit engine. |
| Resolutions | Default 720p for avatar videos. Width and height are 128–4,096 px. Aspect ratios 16:9 (default), 9:16, 4:5, 5:4, 1:1, `auto`. 25 fps for avatar videos. 4k only for Avatar III twins and studio avatars (§6.1). | 4k is refused unless `avatar_iii`. W08 uses 16:9 and W09 uses 9:16. |
| Durations | Script ≤ 5,000 characters. 30 min per scene. Avatar videos are single-scene, so 30 min is also the whole-video maximum. Audio input ≤ 600 s. | The script cap is 5,000. The sandbox clip ceiling is 300 s (owner may lower). Longer scripts are chunked (§7.4), never truncated. |
| Pay-As-You-Go limits | 10 concurrent workflows with no burst. Reads 300/min. `POST /v3/videos` 10/s. Status polling 500/min plus 600/min per IP. | Bounded polling. Reconciliation is by id. |
| Pricing (public) | USD top-up from a $5 minimum. API credits expire 12 months after purchase. "Failed, cancelled or refused requests are not charged; any amount taken is returned automatically." Completed generations are charged for their length. Enterprise starts at $24,000/yr (30,000 credits, 20 concurrent, burst at 1.5×). Free monthly API credits ended in February 2026. | The rate stays PENDING_OWNER, so the gateway refuses `COST_UNKNOWN`. |

**PENDING_OWNER (only visible after sign-in, or not published):**
- the per-engine price table: `www.heygen.com/api-pricing` redirects to the signed-in `app.heygen.com/developers/api?modal=pricing`, and the help article omits the table;
- billing granularity (per second or per minute);
- the caption cost;
- whether an API key can be scoped (no key-permission granularity is documented; treat the key as full-workspace);
- the exact download hosts;
- whether `DELETE` stops or refunds an in-progress render.

### 7.2 Catalog: human-run read, cached locally, served read-only

- `./dev.sh heygen catalog avatars|voices|wallet [--public] [--no-cache]` is **HUMAN ONLY**: an interactive terminal with no AI/CI marker (`human_guard`). These are free, read-only API calls.
  - Response shapes are validated by `media/presenter_catalog.py`: unknown fields, bad ids, duplicates, control characters and a negative or boolean balance are refused with `CATALOG_SHAPE_INVALID`, and nothing is cached.
  - Valid responses are written atomically to the git-ignored `.local/heygen_catalog.json` (schema `bn.heygen_catalog.v1`, `synthetic: false`).
- `./dev.sh heygen catalog-show` is an offline summary (zero network).
- `GET /sandbox/v1/creative/video/presenter/catalog?brand_id=&source=heygen|mock&use=long_form_intro|short_presenter` serves the cache read-only and never fetches. States:
  - `CACHED`;
  - `UNAVAILABLE` (no cache);
  - `INVALID` (a rejected cache file);
  - `MOCK` (the labelled synthetic mock catalog: the mock avatar and voice only).
- Every avatar carries its consent state for that brand and use: IN_FORCE, MISSING, EXPIRED, BRAND_NOT_COVERED, USE_NOT_COVERED or RECORDER_INVALID.
  - `selectable` is true only when IN_FORCE, and only the consent's approved voices are offered.
  - Content Studio shows a non-selectable avatar as **blocked** with the reason, and the submit button stays disabled.
  - The backend re-checks consent on every submission anyway.

### 7.3 Content Studio (`PresenterVideoPanel.tsx`)

- **Format selection:** W08 long-form (16:9, `long_form_intro`) or W09 Shorts (9:16, `short_presenter`).
- **Provider, avatar and voice:** chosen from the catalog. The mock provider uses the MOCK catalog; HeyGen uses the cached catalog.
- **Consent state:** blocked selections are visible and cannot be submitted.
- **"Estimate cost":** calls `POST .../presenter/estimate` before submission. It shows per-clip and per-video cost, the chunk count, the spend-limit state and any blockers. Nothing is sent.
- **Job status:** progress/state, failure or hold reason, preview, MP4 and SRT download, thumbnail, cancel, and the cost bound.
- **Connected mode only:** everything shown is backend data, and the offline demo has no panel.

### 7.4 OpenAI script → HeyGen presenter (W08 + W09)

`media/presenter_script.py::presenter_script_gate` decides deterministically whether the script stage's output may
become a presenter video.

Refusal reasons:
- `SCRIPT_UNVALIDATED`: no claims report, the report was computed on other text, or the content policy did not run;
- `SCRIPT_BLOCKED`: a PROHIBITED or CONTRADICTED claim, or a BLOCK policy finding;
- `SCRIPT_UNREVIEWED`: the review did not hold for human approval;
- `SCRIPT_TOO_LONG`: more chunks than the clip limit (W09: 1, W08: 3).

Chunks are at most min(5,000, the clip ceiling in characters) = 2,376 characters at the default 300 s ceiling and 60 s
increment. Chunks split at sentence boundaries. UNVERIFIED and UNSUPPORTED claims do not block a render; they are
counted, and the run's human approval decides. That is ADR-0061 (PROPOSED).

The production hook (`production_b9c.presenter_segment_b`, stage 14, longform and shorts):
1. Uses the run's own claims report only if it covers every material sentence of exactly this script. Otherwise it re-runs the deterministic claims pipeline on the script.
2. Applies the gate.
3. Submits each chunk as a durable **mock** job.
4. Records per-clip QA (video, captions, thumbnail, publish BLOCKED, rights UNKNOWN) and the cost estimate.

A production run never selects HeyGen by itself.

Finding (real, from the test run on 2026-12-21):
- With the default seeded topic, the W08 long-form script contains the section heading "Placing a stop-loss.". The deterministic re-check marks it CONTRADICTED against approved brand knowledge.
- The run's own step report (15 SUPPORTED) does not cover every material sentence of the full script.
- The W08 presenter is therefore **REFUSED** before any job exists. W09 Shorts passes and completes.
- This is reported to the claims and production owners rather than loosened here. It is either a false positive of the semantic contradiction check on a heading, or a coverage gap in the run's claim validation.
- `test_w08_hook_submits_a_validated_script_as_a_16x9_presenter_job` proves the W08 path with a passing script.

### 7.5 Spending controls and emergency shutdown

- **Cost before submission:** `POST /sandbox/v1/creative/video/presenter/estimate` gives per clip (`bound × rate`), per video (sum of clips) and `usd_per_video_bound`. It also compares against the approved per-request, per-run and daily limits: `BUDGET_REQUEST_EXCEEDED`, `BUDGET_RUN_EXCEEDED`, `BUDGET_DAILY_EXCEEDED`, `NO_APPROVED_SPEND_CAP` or `COST_UNKNOWN`.
- **Cost in every response:** each submission response carries `cost_estimate` (one call = one clip).
- **Enforcement:** the gateway (ADR-0017 order) still enforces cap, per-request, per-run (`run_id`), daily, kill switch, activation records and the GO budget.
- **Emergency shutdown:**
  - `./dev.sh heygen kill --reason "<reason>"`: tenant staging shutdown; resuming needs an authorizer.
  - `./dev.sh heygen revoke --what ALL --reason "<reason>"`.
  - Unset `BN_PROVIDER_REAL_ENABLED`, or set it to 0.
  - `BN_STAGING_EVAL_SHUTDOWN=1`: process-wide shutdown of every real request.
  - A `kill_switches` row (`provider`/`heygen`, `enabled=false`) refuses even mock requests for that provider.
  - Then rotate the key in the HeyGen dashboard and delete `HEYGEN_API_KEY` from `.env`.
- **Tested in mock:**
  - `test_kill_switch_refuses_the_presenter_submission_before_anything_runs`: job REFUSED `KILL_SWITCH`, nothing rendered.
  - `test_staging_shutdown_refuses_a_consented_heygen_request`: REFUSED, no provider request row.

### 7.6 Smoke tests

The minimal HeyGen smoke test, the OpenAI smoke test and the combined end-to-end test are written in
`docs/sandbox/ACTIVATION_SMOKE_TESTS.md`. They cover environment variables, commands, cost per test and per video,
permissions, remaining configuration and shutdown. None was executed.
