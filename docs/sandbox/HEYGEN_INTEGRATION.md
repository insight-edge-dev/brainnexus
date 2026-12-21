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
| Webhook | `connectors/heygen_webhook.py` | Hex HMAC-SHA256 of the raw body in the `signature` header, compared in constant time. Events are deduplicated by `x-heygen-event-id`. Only video ids this deployment submitted are acted on. Unsigned `callback_url` notifications are never accepted. **No HTTP route is mounted:** that needs the public HTTPS ingress (the VPS plan reserves `/webhooks/*` in the Caddy template). Polling is the primary path. |
| Tasks | `media/video_tasks.py` | Consent registry: brand, voice, use and expiry are all required; recorders marked as AI are refused. Duration bound = `ceil(chars / (8 × speed)) + 3 s`, rounded up to the billing increment (default 60 s). The clip ceiling is 300 s. |
| Studio/API | `POST /sandbox/v1/creative/video/presenter` (`media/render/presenter_video.py`) | W08/W09 presenter segment. `submit=false` prepares only. The mock returns a `mock://` synthetic reference. HeyGen without consent is HELD, and with consent but without approval it is refused by the gateway. A real answer would be ingested with provenance, rights UNKNOWN and publish BLOCKED. |
| Registry | `provider_gateway.py` | `heygen` = `SCOPE_AFTER_APPROVAL` (mirrors P06), cap 0. `staging_usage.ALLOWED_PROVIDERS` now includes `heygen`. **Owner acceptance is requested:** this line only makes a named-human authorization possible. |
| Tooling | `./dev.sh heygen …` (`scripts/heygen_tool.py`) | `readiness [--db]`, `estimate`, `prepare-config` (adds a disabled PENDING_OWNER section with a backup), `catalog avatars\|voices\|wallet`. The catalog commands are **human-only, free, real reads**. The human records reuse the guarded activation CLI: `scripts/openai_activation.py --provider heygen`. |
| Tests | `tests/test_heygen_*.py` | 45 DB-free + 5 gateway DB + 8 API cases (targeted runs green on a throwaway DB). No socket is opened. |

Not built:
- the webhook HTTP route (needs ingress);
- a Studio UI panel for the presenter endpoint (the API exists and the TypeScript types are generated);
- assembly of a HeyGen clip into the W08 FFmpeg timeline: the clip is stored as a provider asset and composited manually in the current sandbox;
- a durable webhook dedup store.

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
