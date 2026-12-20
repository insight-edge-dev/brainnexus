# FM-5 Platform connectors (final mission lane fm-5-connectors; sandbox, pre-T00)

Production HOLD · live publishing OFF · nothing in this lane sends, publishes or calls a platform. Scope is from
`reference/current_handoff/CLIENT_SCOPE_CONFIRMATION.json` (7 WhatsApp Channels + 3 YouTube channels, planning
only; SEO/X/Instagram/Telegram OFF; Facebook EXCLUDED; website pending) and RC4 C102 ("Manual work order and receipt";
"never assume Business Messaging API is Channels API").

## What was built
| Area | Module | Notes |
|---|---|---|
| Connector descriptors + single deny point | `publishing/platforms/descriptors.py` | 8 known platforms; `require_enabled` refuses `PLATFORM_DISABLED` / `WEBSITE_SCOPE_PENDING` / `UNKNOWN_PLATFORM`. |
| Format validation | `publishing/platforms/formats.py` | YouTube limits cited (below); WhatsApp Channels limits **PENDING** (no official value found) -> `LIMIT_PENDING` warning, never a number. |
| Credential references | `publishing/platforms/credentials.py` | `vault://` names only; token/key shapes refused (value never echoed); `NoVaultResolver` -> `CREDENTIAL_MISSING`. |
| YouTube OAuth preparation | `publishing/platforms/oauth.py` | least-privilege scope list, https/loopback redirect, state (hash stored, single use, 10 min), PKCE S256; `DisabledTokenExchange` -> `OAUTH_EXCHANGE_DISABLED`; no code/token is stored. |
| Rate limits / recovery | `publishing/platforms/limits.py` | YouTube documented default quota (10,000 units/day, 100 uploads/day, PT reset); retry with backoff, unknown outcome -> RECONCILE (no blind retry), terminal -> STOP. WhatsApp manual capacity is owner-set per channel. |
| Prepared requests / adapters | `publishing/platforms/adapters.py` | `videos.insert` request body (snake_case mirror) and WhatsApp manual work order + checklist; `sent: false`; disabled adapters refuse (`LIVE_PUBLISHING_OFF`, `NO_OFFICIAL_CHANNELS_API`); `MockPlatformAdapter` tests only. |
| Store | `publishing/platforms/store.py` | channel config (versioned), OAuth state, work orders (idempotent, format-validated, kill switch, schedule-intent link), synthetic receipts (verify hash/URL/time, MATCHED / MISMATCH -> RECONCILE / FAILED -> retry policy), requeue/cancel, synthetic imports (feedback anonymized), health. |
| Analytics over imports | `analytics/platform_imports.py` | implements the `native_b8e` protocols; coverage NONE without data, SYNTHETIC with imports. |
| API | `sandbox/platforms_router.py` | `/sandbox/v1/platforms/*` (20 paths, typed `Platform*` response models, snake_case). |
| Migration | `migrations/versions/0021_platform_connectors.py` | 6 tables, forced RLS; append-only events/receipts/imports; DB pins `live_enabled=false`, `sent=false`, receipts/imports `synthetic=true`. |

## Official sources (accessed 2026-12-21)
- YouTube `videos` resource: title 100 chars, description 5000 chars, no `<`/`>`, tags 500 chars total; `publishAt` only with `private` — https://developers.google.com/youtube/v3/docs/videos
- `videos.insert`: scopes, 256 GiB, `video/*` | `application/octet-stream` — https://developers.google.com/youtube/v3/docs/videos/insert
- Shorts up to 3 minutes — https://support.google.com/youtube/answer/10059070
- Quota defaults — https://developers.google.com/youtube/v3/determine_quota_cost
- OAuth endpoints + PKCE — https://developers.google.com/identity/protocols/oauth2/native-app ; scopes — https://developers.google.com/identity/protocols/oauth2/scopes
- WhatsApp Cloud API overview lists Messaging, Calling, Groups; **no Channels publishing API documented** — https://developers.facebook.com/docs/whatsapp/cloud-api/ . WhatsApp Channels help pages (text/poll limits, admins) could not be retrieved: PENDING.

## Requirement IDs
BUILD-C102 / CA44-C102 (manual work order and receipt path, connector layer), BUILD-C063 (encoding/upload checks:
size/MIME/duration only), BUILD-C100/C103 + CA44-C054/C098 interfaces (feedback/analytics ingestion: disabled
sources + synthetic recorded imports). Disabled-platform deny proof: CA44-C080..C094, C104..C119 (connector layer).

## Limits / not done (exact dependency)
- C102 is **not engine-executable**: W12 step 5 (A29) executing would make step 6 (A32, no executable capability)
  refuse the whole plan (`NO_EXECUTABLE_AGENT`); W14 step 4 likewise needs A45/A28 W14 capabilities. Needs a
  planner/registry decision (fm-1/L00) plus A32 feedback authorization. The manual path is reachable via the API.
- Real token exchange, vault resolution, real receipts and real imports: blocked by external authorization (Google
  OAuth client + channel owner consent; vault; T47/T50/T51; native data access authorization).
- WhatsApp Channels format limits and admin capacity: PENDING verification by the channel admin / owner decision.
- Website: descriptor only (`PENDING_SCOPE`); no deploy/activation.

## Rollback
`alembic downgrade 0019_billing_approval` (drops the six 0021 tables), remove the marked import+include pair in
`app.py`, delete `publishing/platforms/`, `analytics/platform_imports.py`, `sandbox/platforms_router.py`, the two
`test_fm5_*` files, and restore `test_b8e_revision_read.py` head to `0019_billing_approval`.
