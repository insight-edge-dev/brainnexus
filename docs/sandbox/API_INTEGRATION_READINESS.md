# API integration readiness matrix (sandbox, pre-T00) — 2026-12-19, batch 4, updated batch 5

Status: **prepared by an AI agent; not an approval, not a procurement decision, not gate evidence.**
Sources: `reference/…/V501_LOCKED_BASELINE/PROCUREMENT_MATRIX_V501.md` (P01–P13), `docs/h0/INTEGRATION_READINESS.md`,
agent tool allowlists in `prompt_registry/data/registry_snapshot.json`, and the code in `connectors/provider_gateway.py`.

**Rules that apply to every row:** no real call, no paid usage, no trial with billing, no purchase before separate written
approval (procurement matrix preamble). A real adapter ships disabled and needs T50 plus exact-route entitlement evidence.
Credentials are held only as vault references (`vault://sandbox/<tenant>/<brand>/<connector>/<name>`, `contracts.VAULT_REF`).
Never put secret values in Git, chat, logs or tests. Every environment variable name below is **PROPOSED**: no code reads it
yet. Each one holds a vault reference, never the secret.

## 1. Current provider architecture (what exists)

| Element | State |
|---|---|
| `ProviderGateway` (zero-spend) | Reserve → call → settle. The kill switch and approved cap (cap 0) are enforced in the DB, and every deny is audited. |
| Registry | Two entries: `mock` (`MOCK_ALLOWED`, synthetic rate) and `openai` (`real`, `CORE_AFTER_APPROVAL`, no rate card) |
| Real adapter | `DisabledRealAdapter` raises `RealProviderDisabled` on construction, so there is no code path to a network call |
| Port | `ProviderPort.invoke(prompt, max_units) -> (text, units)`, which is text only |
| Call sites | `engine.py`, `skills.py`, `skills_creative.py`, `skills_video.py`, `skills_longform.py`, `agents/draft_graph.py`, `workflows/activities.py` |
| Usage metering | W29 meter lines (append-only, migration 0008). Real non-zero usage is refused (`REAL_SPEND_DENIED` + DB CHECK) |
| Credit ledger | W30 synthetic credits (migration 0009). Price book rates are SYNTHETIC or PENDING_OWNER |

**Gaps that must be closed before any real adapter (implementation work, no credentials needed):**

1. **Port:** typed ports per modality (text, image, speech, video, search/retrieval, channel publish, native analytics).
   The text-only port cannot carry media providers.
2. **Retries:**
   - A timeout per call.
   - Bounded exponential backoff with jitter, only for transport errors and 5xx.
   - Honour `Retry-After` on 429, and never retry a 429 that signals exhausted quota (W27 step 1 gate).
   - An ambiguous acceptance is reconciled, never re-sent (idempotency key per provider request).
   The gateway has none of this today.
3. **Cost:** a pre-call cost estimate from a versioned rate snapshot (W29 rate card plus FX record), so the reservation is never
   below the worst case. Unknown rate → the call is refused, never priced at 0.
4. **Usage:** settle actual units from the provider's response, write W29 meter lines and reconcile them against the provider invoice
   (W29 invoice discrepancy → billing owner).
5. **Mock separation:** keep mock and real adapters in separate modules. The real ones are loaded only when the registry decision is
   `APPROVED`, a cap above 0 exists and the environment is not `test`. Contract tests run the same suite against the mock and a
   recorded-fixture adapter.
6. **Redaction:** responses and errors pass through `core/redaction.py` before logs and audit.

## 1a. Batch 5 update: gateway hardening and OpenAI adapter (what changed)

The gaps in section 1 are now closed **in code**, and DB-free and disposable-DB tests cover them. No real request has been sent. The real spend cap is still 0.

| Gap | Batch 5 state | Where |
|---|---|---|
| 1 Port | Typed `ProviderRequest` / `ProviderResponse` contract with operations TEXT, STRUCTURED, REASONING, EMBEDDING, IMAGE and SPEECH, plus image input as content parts and media as `MediaAssetRef` (sha256 + `s3://`/`mock://` ref, no inline binary). **Video: not supported** (no operation, nothing approved). | `connectors/provider_types.py` |
| 2 Retries | Per-call timeout, bounded backoff with jitter (transport errors and 5xx only), clamped `Retry-After` on 429, quota 429 never retried. Also a circuit breaker, a concurrency limit and cancellation. An uncertain charge (`READ_TIMEOUT`, 504) is marked UNCERTAIN and reconciled, **never re-sent**. | `provider_gateway.py`, `gateway_policy.py`, `circuit_breaker.py` |
| 3 Cost | Worst-case estimate from a versioned rate snapshot. An unknown rate or a PENDING_OWNER model is refused (`COST_UNKNOWN`, `MODEL_NOT_ROUTED`), never priced at 0. | `model_routing.py`, `gateway_policy.rate_admissible` |
| 4 Usage | Settles actual units from the response. A `provider_requests` ledger (migration 0010: forward-only states, `UNIQUE(tenant_id, idempotency_key)`, forced RLS) is reconciled for UNCERTAIN rows via `reconcile()`. W29 meter integration stays **zero real usage**: `REAL_SPEND_DENIED` is unchanged. | `provider_gateway.py`, migration `0010_provider_requests` |
| 5 Mock separation | `mock_adapter.py` and `adapters/openai_adapter.py` are separate. The real adapter is constructed only after `_real_gate` passes. | `provider_setup.configure_gateway` registers the factory and is a no-op under `BN_ENV=test` |
| 6 Redaction | Errors and messages pass through redaction; credentials never appear in health output or audit. | `provider_gateway.py`, `GET /sandbox/v1/providers` |

**Real-call gate (`_real_gate`, fail closed, first failure wins):**
1. Registry decision `APPROVED`, set only through the git-ignored `.local/provider_gateway.json`.
2. A routed model (owner-verified id).
3. An `OWNER_VERIFIED` rate.
4. An approved `spend_limits` row with a cap above 0, staged limits (per request, per run, daily) and `purpose='staging_evaluation'`.
5. `BN_PROVIDER_REAL_ENABLED=1` and `BN_ENV` not `test`.
6. A registered adapter.

The kill switches and the atomic DB reservation still run first.

**OpenAI adapter:** `openai==3.63.0` (pinned), SDK retries off (`max_retries=0`; the gateway owns retries), and no model names or prices in Git.
- **Key:** read only from the env var *named* in config (`OPENAI_API_KEY`). It is never logged or returned.
- **Local files:** the backend server does not read `.local/provider.env`. Only `scripts/provider_smoke.py` loads it.
- **Setup and the proposed first evaluation:** see `docs/sandbox/OPENAI_STAGING_EVALUATION.md`.
- **Health:** console page `/providers` reads `GET /sandbox/v1/providers`. It has no enable, configure or test-call control.

## 2. Matrix

Legend: **Now** = needed for current sandbox development · **Later** = needed only at the named stage · **Paid approval** = separate
written approval required before any use.

| # | Service (procurement ref) | Spec decision / owner | Exact purpose | Dependent agents (tool allowlist) | Dependent capabilities / workflows | PROPOSED env var (vault ref) | Auth mechanism | Adapter status | Work required | Rate limit / retry / timeout | Cost estimation | Credentials needed | Paid approval |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | **OpenAI API** (P02) | CORE_AFTER_APPROVAL · L02-B | Primary reasoning, drafting, research, imagery and speech as applicable | Current `rt.generate` call sites (verified in code): A14 `editorial_brief`; A15 `draft_copy`, `copy_deck` (W10), `short_script` (W09), `longform_script` (W08). A18–A21 produce specs only today (no model call) | W12, W06, W08, W09, W10; later W21 prompt benchmarking | `BN_PROVIDER_OPENAI_CREDENTIAL_REF`, `BN_PROVIDER_OPENAI_PROJECT_REF` | Project-scoped API key (bearer) from vault | Registry entry + `DisabledRealAdapter` only | Typed text/image/speech ports; real adapter module; model + rate snapshot; token → unit mapping; W29 metering; golden-set evaluation | 429 + Retry-After; quota 429 not retried; bounded backoff for 5xx; per-call timeout; idempotent request IDs | Max-tokens × snapshot rate reserved in advance; procurement cap | **Later:** first real quality evaluation in staging (T19), after procurement cap approval | **Yes** |
| 2 | **Google Gemini API** (P03) | PILOT_AFTER_APPROVAL · L03 | Independent multimodal critique and source checks; no confidential client data on the free tier | A16 claim verifier, A22 spec QA (candidates) | C038 fact-check, W06/W08/W09 QA | `BN_PROVIDER_GEMINI_CREDENTIAL_REF` | API key from vault | None | Same port as row 1; golden-set scoring and usage log | As row 1 | As row 1 | **Later:** separate pilot | **Yes** (pilot) |
| 3 | **Grok API / X Search** (P08) | BENCHMARK_AFTER_APPROVAL · L03 | Research retrieval from X only; not a publishing credential | A06 authorized trend and news connectors | W03 step 1 | `BN_PROVIDER_XSEARCH_CREDENTIAL_REF` | API key | None (W03 uses mock/manual sources) | Source-connector port (lane E) + rights check | Provider limits; bounded retries; "delayed/unavailable ≠ zero" | Per-query estimate | **Later**, only if a benchmark justifies it | **Yes** |
| 4 | **DataForSEO API** (P04) | PILOT_AFTER_APPROVAL · L03 | SERP, keyword and competitor research (prefer native GSC/Trends) | A23 authorized search analytics, A05 authorized historical connectors | W13 (website scope PENDING), W02 demand baseline | `BN_PROVIDER_DATAFORSEO_CREDENTIAL_REF` | Login + password (basic auth) from vault | None | Source-connector port; endpoint cost table | Endpoint limits; no automated rank checks without entitlement | Prepaid balance per endpoint; top-up is a balance, not consumption | **Later** (after website scope) | **Yes** (prepaid) |
| 5 | **Google Search Console / Trends** (native, free where entitled) | Native-first per P04 | Search performance for verified properties | A23, A24 owned site audit tools, A38 native analytics | W13, W16 | `BN_CONNECTOR_GSC_OAUTH_REF` | OAuth 2.0 per verified property | None | OAuth flow + token vault; property verification evidence | Google API quotas; backoff | Free (quota only) | **Later**: needs website scope + verified domain | No (free), entitlement evidence needed |
| 6 | **Firecrawl API** (P09) | FREE_FIRST_CONDITIONAL · L03 | Permitted extraction within source rights and robots/terms; RSS and parsers first | A07 permitted public reference retrieval, A09 primary-source retrieval | W02 step 3, W03 step 2 | `BN_PROVIDER_FIRECRAWL_CREDENTIAL_REF` | API key | None | Connector adapter behind the source port; robots/terms gate | Provider limits; never bypass auth, captcha or denials | Free tier first; paid only if needed | **Later** | Paid tier: **Yes** |
| 7 | **Market data providers** | Licensing UNVERIFIED | Permitted sources for financial-content claims | A09 source verification, A16 claim verifier | Claim ledger in W06/W11/W12 (financial content) | `BN_PROVIDER_MARKETDATA_CREDENTIAL_REF` | Provider-specific | Synthetic fixtures only | Licensed-source registry; provider selection (owner) | Provider-specific | Licence-based | **Later**: owner selects a licensed provider | **Yes** |
| 8 | **HeyGen API** (P06) | SCOPE_AFTER_APPROVAL · L04 | Presenter/avatar video segments, only if selected | A19 video pipeline, A18 | W08/W09 (manifests only today) | `BN_PROVIDER_HEYGEN_CREDENTIAL_REF` | API key | None | Video port; consent, rights and output QA | Async job polling with bounded timeout; webhook signature if used | Per-clip credits | **Later**, only if the format is chosen | **Yes** |
| 9 | **ElevenLabs API** (P07) | SCOPE_AFTER_APPROVAL · L04 | Narration and voice with voice consent | A21 authorized speech, audio tools | W08/W09 captions/audio specs | `BN_PROVIDER_ELEVENLABS_CREDENTIAL_REF` | API key | None | Speech port; consent registry link | Character quotas; backoff | Per-character estimate | **Later** | **Yes** |
| 10 | **Cloudinary** (P05) | FREE_FIRST_CONDITIONAL · L04 | Transformations only, not a bulk archive (existing S3 + FFmpeg first) | A19 asset repository, A20 image tools | W10 static/carousel renders (specs only today) | `BN_PROVIDER_CLOUDINARY_CREDENTIAL_REF` | API key + secret | None (the existing S3-compatible Garage is used) | Only after a measured need | Credit allowance | Free credits shared | **Later**, if ever | Paid upgrade: **Yes** |
| 11 | **YouTube Data API v3 + YouTube Analytics API** | Per-channel OAuth upload rights UNVERIFIED | Upload/metadata for 3 channels (A29), native analytics (A38/A30) | A29 authorized publishing adapter, A38 native analytics connector, A30 native analytics | W14 publish step (blocked, live OFF), W16 recorded metrics, W08/W09 delivery | `BN_CONNECTOR_YOUTUBE_<CHANNEL>_OAUTH_REF` (one per channel) | OAuth 2.0 per channel (owner consent) | Mock uploader; real adapter disabled | OAuth consent per channel; upload adapter through the sole delivery gateway; quota accounting | Daily quota units; resumable upload; never retry an ambiguous upload (reconcile by video ID) | Quota units, no money | **Later:** T50/T51 single canary only | No money; T50 human GO required |
| 12 | **WhatsApp Channels (7)** | "Never assume Business Messaging API is Channels API"; manual admin fallback | Channel posting via an authorized method or an approved human workflow | A29 (manual-admin receipt capture) | W12, W14 | None now (manual workflow) | n/a (manual) | Mock + manual workflow with receipt capture | Verify whether an authorized Channels API exists; otherwise manual stays | n/a | n/a | **None** expected; manual | n/a |
| 13 | **Telegram** | OFF (reporting-only data layer) | Reporting-only restricted data | A38 | W16, W02 step 5 | None | n/a | Deny state proven by tests | None | n/a | n/a | **None** | n/a |
| 14 | **Payment gateway** (W31) | Not in the procurement matrix; commercial gates (T48) | Subscriptions, webhooks, invoices | A02, A45, A44 | W31, W30 real credits | Not proposed | Webhook signature + API key | None | Only after commercial gates and owner pricing | Signed webhooks, replay safety | n/a | **Later:** after T48 | **Yes** |
| 15 | **Managed monitoring** (P11) | SELF_HOST_FIRST · L01 | Only after a verified gap (OTel/Prometheus/Grafana/Loki/Langfuse and the separate watchdog first) | A45 telemetry, A47 | W27 | Not proposed | n/a | Watchdog foundation self-hosted (T22) | Alert delivery channel (Slack/Email pending details) | n/a | n/a | **Later** | Paid plan: **Yes** |
| 16 | **Cloud GPU / VPS** (P10, P13) | HOLD_CONDITIONAL · L01 | Hosting and local models after measured need | n/a | Staging T19 | Not proposed | n/a | None | Quotes after scope and benchmark | n/a | Measured hours | **Later** | **Yes** |

**Not a product integration:** P01 (Claude Ultra / Claude Code) is an engineering subscription and is not used by the
product. P12 (LangChain/LangGraph) is a free open-source library that is already in use.

## 2b. Research source connectors (batch 4 lane E, `connectors/source_connectors.py`)

W02 and W03 use a typed `SourceConnectorPort` with two working adapters:

- `ManualImportAdapter` (an owner export, not synthetic);
- `SyntheticFixtureAdapter` (`synthetic: true`).

The gateway never admits `scrape` or `rank_check`. A real source needs an APPROVED provider-registry entry, and even then the
`DisabledRealSourceAdapter` raises. Retries are bounded at 3 (the schedule is recorded, nothing sleeps). A failed or delayed fetch
has a `null` count, never 0.

Each real connector below is registered with entitlement `UNKNOWN_PENDING_OWNER`. Its env name is declared in code, and that
name is also a vault reference, but nothing reads it yet:

| Connector id | Category | Env reference name (declared) | Matrix row | Dependent steps |
|---|---|---|---|---|
| `search_trends_api` | Search demand / trends | `BN_SEARCH_TRENDS_API_KEY_REF` | 4–5 | W02 s2/s6 (A05) |
| `youtube_data_api` | Platform history | `BN_YOUTUBE_DATA_API_KEY_REF` | 11 | W02 s3 (A45) |
| `whatsapp_channel_export` | Owner channel export | `BN_WHATSAPP_EXPORT_TOKEN_REF` | 12 | W02 s3 |
| `news_feed_api` | News / events | `BN_NEWS_FEED_API_KEY_REF` | 3, 6 | W03 s1 (A06) |
| `community_qa_api` | Community questions | `BN_COMMUNITY_QA_API_KEY_REF` | — (provider not chosen) | W03 s1/s3 (A06, A08) |
| `telegram_bot_api` | Telegram, reporting-only | `BN_TELEGRAM_BOT_TOKEN_REF` | 13 | W02 s5 (A48) |
| `serp_rank_api` | Rank checks | `BN_SERP_RANK_API_KEY_REF` | 4 | `rank_check` stays forbidden anyway |
| `search_console_api`, `url_inspection_api` | Own website: searches, clicks, page in the index | `BN_SEARCH_CONSOLE_CREDENTIAL_REF` | — (Mission 45) | listed as missing, refused |
| `keyword_data_api` | Keyword figures | `BN_KEYWORD_DATA_API_KEY_REF` | — (Mission 45, supplier not chosen) | listed as missing, refused |
| `site_speed_check`, `rich_results_check` | Own website: speed, structured data | `BN_SITE_SPEED_API_KEY_REF`, `BN_RICH_RESULTS_CREDENTIAL_REF` | — (Mission 45) | listed as missing, refused |

Use these declared names instead of the PROPOSED names in section 2 where both exist.

## 3. Summary for the owner

- **No API key is needed now.** All sandbox development continues on mocks and manual/synthetic sources.
- **First credential that will be needed: OpenAI (row 1)**, for the first real-quality evaluation in staging (T19).
  Gaps 1–6 are closed in code (batch 5, section 1a). Still missing, all owner actions:
  - owner-verified model ids and rates;
  - the registry decision `APPROVED`;
  - an independently approved staged `spend_limits` row;
  - the W29 staged-usage mode;
  - a named human GO.
  The client-funded account balance is **not** a spending authorization; the proposed $5 evaluation is not authorized.
- **Next:** YouTube OAuth per channel (row 11), only for the T50 human GO and the T51 single canary.
  Search Console OAuth (row 5) needs the website scope and a verified domain first.
- **Paid usage needs separate written approval** for rows 1–4 and 6–10 and for paid tiers in rows 14–16.
- **Owner decisions:**
  - market-data provider (licensing);
  - whether HeyGen or ElevenLabs formats are in scope;
  - website scope (unlocks rows 4–5);
  - whether an authorized WhatsApp Channels method exists (otherwise manual stays).
