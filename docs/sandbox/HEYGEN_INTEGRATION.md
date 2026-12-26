# HeyGen pilot integration (sandbox, pre-T00, 2026-12-21, office)

AI-built engineering preparation. **Not gate evidence, not live-validated, not formally accepted.** No HeyGen request has been sent, no key exists on this machine, and nothing was purchased. Production stays on HOLD and live publishing stays OFF.

> **Update 2026-12-25 (Mission 44).** Prices are now planned per second and per engine: Avatar 6 from USD 0.05, Avatar 3 from
> USD 0.01, Video 1 from USD 0.02 a second, HyperFrames from USD 0.15 a minute (starting prices from the owner's signed-in
> account, not maximums). The plan counts upper bounds until the owner confirms each price; for Avatar 6 that is USD 0.10, which
> is also the USD 6 a minute quoted below. Whether HeyGen bills seconds or started minutes is still not documented. Amounts of
> USD 3 to 6 a minute further down are history. Current plan: `docs/approvals/M44_OWNER_APPROVAL_REQUEST.md`; engines and routes:
> `docs/sandbox/PROVIDER_MEDIA_IN_PRODUCTION.md`.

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
all three; see §6. Assembly of presenter clips into the W08/W09 FFmpeg timeline and the script → presenter
orchestration were added by Mission 37 lane A3/I; see §8.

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

## 8. Presenter timeline + script → presenter orchestration (Mission 37 lane A3/I, 2026-12-22; AI-built, not gate evidence)

Sandbox only. Every run used the **mock** provider: synthetic placeholder clips, no avatar, no AI video. **No HeyGen
or OpenAI request was sent**, no key was read, nothing was spent and nothing was published. A real HeyGen clip has
never passed through this path. The real path is wired to the same gateway, but the existing consent, readiness,
approval, billing and GO gates still hold it.

### 8.1 Timeline assembly (`media/render/presenter_timeline.py`)

**Inputs:**
- the gate-validated chunks, given as `index`, `sha256` and `chars`;
- one COMPLETED `video_jobs` row per chunk.

**Planning** (`plan_timeline`) is pure. It refuses with an explicit code and never repairs an input:

| Code | Meaning |
|---|---|
| `SEGMENT_INDEX_INVALID` | the chunks are not indexed exactly 0..n-1 (n ≤ 8) |
| `SEGMENT_DUPLICATE` | an index or a job appears twice. Two identical chunk texts would share one billable render, so they are refused too (fail closed). |
| `SEGMENT_OUT_OF_ORDER` | the segments are not in strictly increasing chunk order |
| `SEGMENT_MISSING` | a chunk has no segment, or its job is not visible in this tenant/brand (RLS-scoped read) |
| `SEGMENT_UNEXPECTED` | an index the script does not have |
| `SEGMENT_HASH_MISMATCH` | the segment's chunk hash ≠ the validated chunk, or the job rendered other text (`video_jobs.script_sha256`/`script_chars` must equal the chunk) |
| `SEGMENT_NOT_COMPLETED` | the job is not COMPLETED |
| `SEGMENT_ASSET_MISSING` / `SEGMENT_ASSET_CORRUPTED` | no clip, or the stored bytes do not match their hash |
| `SEGMENT_PROVIDER_MIXED` | the segments come from different providers. A mock placeholder never joins a real clip. |
| `SEGMENT_MEDIA_INVALID` | the clip is not H.264/AAC, has no audio, is empty, or runs longer than its billed bound + 1.5 s |
| `SEGMENT_RESOLUTION_MISMATCH` | the clips differ in resolution, or do not match the workflow aspect (W08 16:9, W09 9:16) |

**Assembly** (`assemble_timeline`, local FFmpeg):
1. Each segment is normalised to the common frame and fps.
2. Each segment's duration is frame-snapped. Its audio is padded or trimmed to exactly its video length (A/V sync per segment).
3. The segments are concatenated in chunk order.
4. The joined audio is normalised with the W08 mixer's own target: `loudnorm=I=-16:TP=-1.5:LRA=11`.

**Captions:**
- Each segment's stored SRT is shifted by that segment's offset and clamped to its window, so no cue crosses into the next segment. The SRT is the provider sidecar, or the mock's captions.
- A segment without captions gets cues derived from its chunk text. These are named `derived_from_script`.
- SRT and WebVTT sidecars are stored. Burn-in is optional (`burn_in`, default off).

**Validation before storage:**
- duration within one frame per segment;
- resolution;
- H.264 / AAC / yuv420p;
- subtitle sync per segment window (`subtitle_sync_report`);
- measured loudness (EBU R128, recorded).

An output that fails validation is **not stored** (`TIMELINE_OUTPUT_INVALID`). Without FFmpeg the status is
`RENDERER_UNAVAILABLE` and nothing is fabricated.

**Provenance:**
- The MP4 is `derived_from` every clip hash.
- A JSON manifest (`bn.presenter_timeline.v1`) records, for each segment: job id, provider and video id, chunk hash, clip sha256, caption hash and source, offset and duration.
- The output is synthetic whenever any segment is synthetic.
- Provider clips keep rights UNKNOWN, so publish stays BLOCKED.

### 8.2 Orchestration (`media/render/presenter_orchestration.py`)

1. **Hash check:**
   - each chunk text must hash to its recorded sha256 and length;
   - the chunks must be indexed 0..n-1;
   - the chunks joined with single spaces must hash to the gate's `script_sha256`. The gate chunks the normalised script at sentence and word boundaries, so the join reproduces it.
   - Optional: a caller-pinned `expected_script_sha256` must also match.
   - Refusal codes: `CHUNK_INTEGRITY`, `CHUNK_ORDER_INVALID`, `SCRIPT_HASH_MISMATCH`. All are refused before any job exists.
2. **Consent pre-flight:** for a real provider, every chunk is checked against `.local/heygen_avatars.json` before the first submission. A failure returns `CONSENT_NOT_IN_FORCE` and nothing is submitted. `submit_job` re-checks consent at every submission and again before a finished render is used.
3. **Submission:** `presenter_video.submit_job` sends through the single `ProviderGateway`. It is idempotent by the billable key (tenant, brand, provider, chunk hash, avatar, voice, settings).
   - A re-invocation returns the existing job and never reaches the gateway again.
   - The stage-14 mock clip of the same chunk is the same billable render and is reused.
   - After a fresh REFUSED or HELD outcome, no further chunk is sent in that call (`NOT_ATTEMPTED`).
4. **Partial failure recovery:**
   - COMPLETED segments are reused (`REUSED`).
   - SUBMITTED, PROCESSING and UNCERTAIN segments are completed **only by provider video id** through `video_jobs.reconcile`, using free status reads (`RECONCILE_BY_ID`). They are never re-submitted: `resubmitted_in_flight: 0`. An UNCERTAIN job without a video id goes to the billing approver as `NEEDS_HUMAN_NO_VIDEO_ID`.
   - FAILED segments (documented as not charged) get a new attempt only with `retry_failed: true` (`RETRIED`, attempt key `:r2`, consent re-checked). Without that flag the status is `FAILED_RETRY_NOT_REQUESTED`.
   - REFUSED or HELD segments that never sent anything are re-claimed with the same key.
5. **Assembly:** once every segment is COMPLETED, the segments are assembled in strict chunk order (§8.1).

`dry_run` reports the state of each segment (`next_step`) without submitting, reconciling or rendering.

### 8.3 Routes (sandbox; contracts to be regenerated by the coordinator)

| Method + path | Body / query | Response |
|---|---|---|
| `POST /sandbox/v1/creative/video/presenter/timeline` | `{brand_id, workflow_id: W08\|W09, run_id?, chunks: [{index, sha256, chars, text?}], segments: [{index, chunk_sha256, job_id}], burn_in}` | `PresenterTimelineResult`. 409 `TIMELINE_<code>` with `details.errors` on refusal. |
| `POST /sandbox/v1/creative/video/presenter/orchestrate` | `{brand_id, workflow_id, run_id?, task_prefix, script_sha256, expected_script_sha256?, chunks: [{index, sha256, chars, text}], provider_id, avatar_id, voice_id, retry_failed, assemble, burn_in, dry_run}` | `PresenterOrchestrationResult` (`script_source: caller_chunks`) |
| `POST /sandbox/v1/production/runs/{run_id}/presenter-video` | `{provider_id, avatar_id, voice_id, expected_script_sha256?, retry_failed, assemble, burn_in}` | `PresenterOrchestrationResult` (`script_source: production_run_gate`) |
| `GET /sandbox/v1/production/runs/{run_id}/presenter-video` | `?provider_id&avatar_id&voice_id` | Same model, `dry_run: true`: status only. |

**Production route:**
- The chunks come **only** from the run's stage-14 gate record. Each is re-hashed (`CHUNK_INTEGRITY`).
- A gate that is not READY returns 409 `PRESENTER_SCRIPT_NOT_READY`.
- The call goes in-process to the media route with exactly the caller's credentials, so the same scope, write role and gateway checks apply.
- Job ids follow stage 14: `run_id = prod-<run8>`, `task_id = run-<run8>-presenter-<i>`.

Write routes need the publisher or brand_editor role, and a client principal is refused.

### 8.4 Tests (disposable test DB, mock only)

- `tests/test_m37_presenter_timeline.py`: 8 DB-free tests.
  - Every refusal code.
  - `verify_chunks`.
  - A real FFmpeg assembly that decodes every frame, with duration, resolution, codecs, per-segment cue windows, loudness, manifest and deterministic re-assembly checked.
  - Resolution, aspect and corruption refusals; a video-only clip; a clip over its bound.
  - No FFmpeg: nothing fabricated.
- `tests/test_m37_presenter_orchestration_db.py`: 10 DB-backed tests.
  - Mock end to end through the API: a decodable 640×360 MP4 whose duration equals the sum of its segments.
  - Idempotent re-invocation: no new provider request, same timeline.
  - Hash-mismatch refusals, with no job created.
  - Partial failure: only the failed segment gets a second request.
  - An uncertain segment is never re-sent.
  - Consent pre-flight, wrong use, and the real path refused by the gateway: zero non-synthetic requests.
  - Timeline route refusals and roles.
  - Production route via a run view.
  - A real W09 production run whose stage-14 clip is reused, with one presenter request in total.
- FFmpeg tests skip like the existing media tests when FFmpeg is absent.

### 8.5 Remaining gaps (honest)

- **Never exercised with a real HeyGen clip.**
  - Real 1080p/25 fps clips, the HeyGen SRT sidecar format, and the duration margin against the billed bound (1.5 s slack) are PENDING a human-run smoke test (`ACTIVATION_SMOKE_TESTS.md`).
  - The timeline does not upscale. All clips must share one resolution, and the output keeps it: the mock gives 640×360, not the 1920×1080 W08 profile.
- **Layering:**
  - The timeline is a presenter-only video. It is not yet interleaved with the W08 storyboard scene cards or B-roll.
  - The production run does not call the orchestration on its own: stage 14 still submits mock clips only. A human or operator calls `POST …/presenter-video`.
  - Nothing is persisted on the run row (no migration). Status is recomputed from `video_jobs` and the content-addressed store.
- **Assets and assembly:**
  - A reused job whose clip bytes are not in the current media store is refused with `SEGMENT_ASSET_MISSING`. It is not re-rendered, because that would be a second billable request.
  - Assembly runs synchronously in the request. A long real W08 timeline (3 × up to 300 s) should move to a Temporal activity. The worker and task queues belong to another lane.

## 9. Automatic orchestration (M38) (Mission 38 lane F, 2026-12-22; AI-built, not gate evidence)

Sandbox only, **mock provider only**. No HeyGen or OpenAI request was sent, no key was read, nothing was spent or
published. Nothing here is real HeyGen or OpenAI validation: a real clip has still never passed through this path.

### 9.1 What changed

Before M38, stage 14 of a `shorts`/`longform` production run submitted mock clips, and the timeline was assembled only
when an operator called `POST /production/runs/{id}/presenter-video`. Now stage 14 runs the whole presenter pipeline
itself (`agents/central_brain/production_b9c_presenter.py`, called by `presenter_pipeline_b` in `production_b9c.py`).
A scheduled automation that starts a production run (lane A) needs no operator call until the independent approval.

### 9.2 Stage diagram (inside run stage 14)

```
approved knowledge -> Central Brain stages 1-13 (script by the mock provider)
  -> 14 video composition
       1 script_gate        presenter_script_gate: structured validation, claim checks, policy, review,
                            chunking; chunks re-hashed (verify_chunks)        REFUSED -> HELD PRESENTER_SCRIPT_REFUSED
       2 consent            mock: NOT_APPLICABLE; real: every chunk          -> HELD PRESENTER_CONSENT_NOT_IN_FORCE
       3 cost_reservation   per segment, all-or-nothing, within the run ceiling
                                                                             -> HELD PRESENTER_COST_UNKNOWN /
                                                                                PRESENTER_NO_RUN_CEILING /
                                                                                PRESENTER_BUDGET_EXCEEDED
       4 submission         POST /creative/video/presenter per chunk (billable-key idempotent; consent re-checked)
                                                                             -> HELD PRESENTER_SUBMISSION_REFUSED/HELD
       5 polling            POST /creative/video/presenter/orchestrate (assemble off): reconcile by id, stale-claim
                            recovery, bounded new attempts after a DEFINITE failure
                                                                             -> WAITING PRESENTER_SEGMENTS_IN_FLIGHT
                                                                             -> HELD PRESENTER_SEGMENT_UNCERTAIN /
                                                                                PRESENTER_RETRY_EXHAUSTED
       6 asset_retrieval    clip + captions stored, duration within the chunk's bound
       7 timeline_assembly  presenter_timeline.plan_timeline   } through the orchestrate route (assemble on),
       8 media_render       presenter_timeline.assemble_timeline } so the media lane can move them to a worker
       9 quality_checks     segment + total duration, resolution/aspect, audio sync, subtitle sync, loudness,
                            provenance                                       -> HELD PRESENTER_QC_FAILED
      10 package            presenter video, SRT, WebVTT, manifest added to the package; provenance recorded
  -> 15 evaluation -> 16 independent approval (AWAITING_APPROVAL; nothing is decided by the run)
```

### 9.3 State (run record)

`brain_executions.result.state.presenter_pipeline` (no migration). It is saved after each reservation, submission
round and poll, and at the end of each pass. Fields:

- `version`, `workflow_id`, `provider_id`, `avatar_id`, `voice_id`
- `status` (`PENDING`, `WAITING`, `HELD`, `READY_FOR_APPROVAL`), `code`, `reason`, `passes`, `polls`
- `stages[]`: the ten sub-stages, each with status, reason and timestamps
- `script_sha256`, `chunks[]`
- `segments[]`: job id, state, attempt, clip/captions/thumbnail hashes, duration, bound, failure code, next step
- `reservations[]`: index, attempt, bound, cost bound, billable key, status (`RESERVED`, `CONSUMED`, `RELEASED`, `HELD_UNCERTAIN`)
- `ceiling`, `submissions[]` (last 30), `last_reconciliation`
- `timeline`: video, manifest, SRT and VTT hashes, segments hash, duration, frame
- `qc`, `provenance`: script hash, chunk hashes, clip hashes, caption hashes, job ids, timeline video/manifest/segments
  hashes

Stage 14's evidence carries the same view as `presenter_pipeline`, so `ProductionRunOut` exposes it with no schema
change. The legacy `presenter_segment` keeps its shape: `script_gate`, `validated_chunks`, `clips`, `status`.

**Read-only route (new):** `GET /sandbox/v1/production/runs/{run_id}/presenter-pipeline` → `PresenterPipelineOut`.
It is scope-checked (404 outside the scope). It needs a contract regeneration by the coordinator.

### 9.4 Recovery

Every pass re-evaluates every sub-stage. Re-running is safe for these reasons:

- **Resume / re-run:** the billable key returns the existing job, so the gateway is never reached again. Tested:
  0 extra `provider_requests` after a simulated crash before stages 14-16 were recorded.
- **Definite failure:** a segment that is FAILED because the provider or gateway reported a failure (documented
  as not charged) gets a new attempt key (`:r2`, `:r3`), with a new reservation. The limit is `MAX_ATTEMPTS = 3`.
  After that the segment is HELD with `PRESENTER_RETRY_EXHAUSTED`. A FAILED segment whose render was produced and
  then refused (`INGEST_REFUSED`, `MIDFLIGHT_*`, `ASSET_READER_MISSING`) is never retried automatically:
  `PRESENTER_SEGMENT_REJECTED_NEEDS_HUMAN`.
- **In-flight segments:** SUBMITTED, PROCESSING and UNCERTAIN segments with a provider video id are reconciled by id
  only, using free status reads. They are never re-submitted.
  - The poll is bounded: `BN_PRESENTER_POLL_ATTEMPTS` (default 4), with backoff from `BN_PRESENTER_POLL_BASE_S`
    (0.5 s) capped at `BN_PRESENTER_POLL_CAP_S` (4 s).
  - If a segment is still rendering after the poll, stage 14 is WAITING. The run status stays RUNNING, with activity
    phase `running` and no human action.
  - `POST …/advance`, or a queue-mode activity calling `run_pipeline` with the same state, resumes it.
- **Uncertain without a video id:** HELD with `PRESENTER_SEGMENT_UNCERTAIN`. It is never re-sent, and the billing
  approver reconciles it.
- **Crash between the gateway call and the job record:** this leaves a PREPARED claim.
  - Once the claim is older than `BN_PRESENTER_CLAIM_LEASE_S` (300 s), `presenter_orchestration.recover_stale_claim`
    reads the gateway ledger (`provider_requests`) by the idempotency key:
    - no row: nothing was sent; the job goes to REFUSED and is re-claimed with the same key;
    - SUCCEEDED: the gateway replays the stored response (`DUPLICATE_SUCCEEDED`: no provider call, no new row) and
      the job completes;
    - UNCERTAIN: the job goes to UNCERTAIN;
    - FAILED: the job goes to FAILED;
    - PENDING or SENT: the job is left in flight.
  - Tested: 1 provider request in total.
- **Concurrent double advance:** the in-process run lock returns 409 `RUN_BUSY`. Across processes, the
  `ON CONFLICT DO NOTHING` job claim allows only one submission. Tested with the run lock bypassed: one job, one
  request.
- **Real provider:** an `ai_mode=real` run asks for `heygen` with the first owner-consented avatar for the brand and
  use.
  - No consent: HELD at `consent` before any job (`PRESENTER_CONSENT_NOT_IN_FORCE`).
  - Consent but no verified rate: HELD at `cost_reservation` (`PRESENTER_COST_UNKNOWN`).
  - A forced test bound: the gateway refuses (paid execution OFF, no approvals, no GO) and the result is
    `PRESENTER_SUBMISSION_REFUSED`.
  - Every case: 0 non-mock `provider_requests` rows and no socket.
- **Suspended client:** the orchestrate route refuses (Mission 37 guard), so the pipeline is HELD.

A HELD presenter makes stage 14 HELD and the package incomplete. The `presenter_*` items are required, and the
`quality_checks` pipeline stage shows HELD. The approval of the generated text payload stays pending. The run can
only finish `COMPLETED_WITH_HOLDS`, and nothing is published.

### 9.5 Limits (honest)

- Mock clips only: synthetic 640×360 (16:9) or 360×640 (9:16) placeholders, at most 30 s each. QC records
  "below the delivery profile" as a warning for synthetic clips. A real clip must meet the 1920×1080 / 1080×1920
  profile.
- Shorts take one presenter clip. Long-form takes `BN_PRESENTER_MAX_SEGMENTS` clips (default 3, at most 8).
  `BN_PRESENTER_MAX_CLIP_S` (default 300) sets the chunk size. Only the format maximum applies to a W08 presenter
  timeline, because it is the long-form intro segment.
- The timeline is presenter-only. It is not interleaved with the W08 scene cards.
- The in-process poll blocks the request for up to about 7.5 s by default. In queue mode the activity should call
  `run_pipeline` with its own `PresenterOps`; the media worker dispatch of `assemble_timeline` belongs to lane B. A
  render status other than RENDERED, FAILED or RENDERER_UNAVAILABLE is treated as in progress (WAITING).
- There is no mock status reader. `presenter_orchestration.STATUS_READERS` is an injection point, used by the tests
  and available to a worker. A real reader exists only for HeyGen, with real execution enabled.
- The run-level reservation is a deterministic pre-check on top of the gateway's own per-request reservation. It is
  not a ledger entry.

### 9.6 Provider readiness (unchanged; nothing activated)

OpenAI and HeyGen are both NOT READY. Before a human-run real smoke test, the following must exist (see
`ACTIVATION_SMOKE_TESTS.md`):

- owner-recorded avatar consent naming the use;
- a verified per-second rate;
- provider approval, independent billing approval, a named-human GO and a positive cap;
- `BN_PROVIDER_REAL_ENABLED=1`;
- an enabled `heygen` config section for status reads.

Then a single `ai_mode=real` W09 run, with a positive `max_microcredits`, would exercise this path end to end.

### 9.7 Integration hooks (after the lane B/C/H/I merge)

- **Lane B (media workers):** the chain renders only through `presenter_timeline.assemble_timeline`, reached through
  the orchestrate route.
  - With `BN_TEMPORAL_DISPATCH=queue`, lane B's entry point runs it as a durable `presenter_timeline` media job
    (`MediaJobWorkflow` → `media_job_execute` on the media queue).
  - With `inprocess`, it stays local. That local path is what the tests without workers use.
  - If no worker takes the job, the route answers 5xx. The pipeline then goes WAITING (`PRESENTER_ASSEMBLY_UNAVAILABLE`)
    and retries on the next pass, never re-submitting a clip.
  - Lane F adds no second dispatch path.
- **Lane C (structured tasks):** in the production stage loop, `ModelTaskHeld` makes the stage HELD with reason
  `MODEL_TASK_HELD: <reason>` and evidence `model_task` = `e.record()`. `ModelTaskCancelled` makes it HELD with
  `MODEL_TASK_CANCELLED`. Before this, both were recorded as FAILED (`STAGE_ERROR`).
- **Lane I (revocation):**
  - `presenter_consent_revoked` is checked before presenter preparation (consent sub-stage) and before every
    submission → `PRESENTER_CONSENT_REVOKED`. A read error counts as revoked.
  - `assert_reusable` is checked in two places:
    - for the run's generation execution (`brain_execution`) when a run resumes: every remaining stage that needs it
      HOLDs with `DERIVED_ARTIFACT_HELD`;
    - for every presenter clip and caption asset (`media_asset`) before the timeline reuses it:
      `PRESENTER_ASSET_HELD`.
  - Approved knowledge is already filtered by lane I in `brand_memory` (`item_not_tombstoned`).

## Mission 39 lane E: external narration (ElevenLabs) and lip-sync

The v3 create-video reference **documents** `audio_url` / `audio_asset_id` for `type: "avatar"`. Each is "Mutually exclusive with script", and HeyGen lip-syncs the avatar to the supplied audio. Asset upload is `POST /v3/assets` (MP3/WAV). Sources were AI-read on 2026-12-22 and are listed in `docs/sandbox/ELEVENLABS_INTEGRATION.md`.

The route is implemented **mock only**: `AvatarVideoTask.audio_sha256`, with the upload done inside the adapter call and the duration bound taken from the measured audio. Billing for audio-driven renders and for uploads is not documented (PENDING_OWNER). The `assembly` alternative (narration + FFmpeg, no lip-sync) remains available.
