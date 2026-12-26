# YouTube integration and universal publishing engine (Mission 39, lane YT)

Status: **sandbox, pre-T00, AI-run, not gate evidence.** Live uploads are **OFF**. Every delivery in this
repository goes to a mock Google transport and produces a receipt marked `"synthetic": true`. No real
`publish_records` row and no real Google call exist. The universal engine and the multi-channel connection model are
labelled **PROPOSED** wherever they go beyond the RC4 requirements. Production remains **HOLD**
(T19 → T47 → T50 → T51).

## 1. What exists

| Area | Code | Behaviour |
|---|---|---|
| Universal engine | `apps/backend/src/brain_nexus/publishing/engine/` | Destination registry (`AdapterRegistry`; disabled platforms are refused before any adapter lookup). Declared capabilities, format/schedule/policy/budget checks, approval verification and idempotency, plus a billable key (asset sha256 + channel + content version) that blocks duplicate uploads. Manual-takeover fence (`core/takeover.py`), retry with backoff, and reconciliation before any retry of an AMBIGUOUS outcome. Also an audit history (`publication_job_events`, append-only) and an analytics ingestion hook. |
| Sole gateway | `publishing/gate.py` | Extended, not bypassed: the engine passes a per-job sandbox delivery to `PublishGate.publish(..., delivery=)`. The gate refuses any sandbox receipt that is not `synthetic: true` (`NON_SYNTHETIC_SANDBOX_RECEIPT`). That check runs after a delivery, so (Mission 42) `YouTubeAdapter.deliver` itself refuses any non-synthetic transport first (`REAL_SEND_REQUIRES_LIVE_GATE`): no asset read, token refresh, quota use or request. If an adapter ever reports a delivery the gate refused, the job becomes `RECONCILE_REQUIRED` and keeps the platform reference; it is never closed as unsent or retried. Live mode still returns DENY. |
| OAuth + connections | `publishing/youtube/connections.py`, `vault.py`, `google_api.py` | CSRF state (only its SHA-256 is stored, single use, 600 s TTL, bound to actor, brand, account and redirect URI). Exact-match redirect allowlist, PKCE S256, and least-privilege scopes. Code exchange, refresh and revoke all go through the transport. Tokens are stored AES-256-GCM encrypted per tenant (`platform_token_vault`, AAD = tenant + ref + kind) and referenced by `vault://bn/<tenant>/youtube/<kind>/<id>`. Tokens are never returned or logged. Also: channel discovery (`channels.list mine=true`), ownership and reconnect-same-channel checks, one connection per physical channel platform-wide, health, revoke (provider revoke, vault destroyed, schedules paused) and audit. |
| Transport | `publishing/youtube/transport.py`, `mock_transport.py` | `RealGoogleTransport` (stdlib urllib, https + Google host allowlist) is constructed only when `BN_YOUTUBE_REAL_TRANSPORT=1` **and** `BN_PROVIDER_REAL_ENABLED=1`, outside `BN_ENV=test` and outside pytest. Otherwise the process uses `MockGoogleTransport`. |
| Upload | `publishing/youtube/upload.py`, `adapter.py` | Resumable protocol: session init, chunk PUT in multiples of 256 KiB, `308` + `Range`, status query, resume after interruption, 404 = session expired. Thumbnail via `thumbnails.set`. Processing poll and receipt verification (`videos.list`, channel match). An ambiguous final chunk → `AMBIGUOUS` → reconcile first (by video id, or by a session status query). |
| Quota | `publishing/youtube/quota.py`, table `youtube_quota_ledger` | Append-only ledger. The project-wide daily total is read through the SECURITY DEFINER function `youtube_quota_project_usage` (numbers only, no cross-tenant rows). An advisory lock per day serialises reservations. |
| Analytics | `publishing/youtube/analytics.py` | Analytics API reports and Reporting API `channel_reach_basic_a1` (job create/list/download), both mocked. Missing values stay `null` ("not reported"), never 0. Comparisons and **PROPOSALS** only (`applied: false`, `requires_human_approval: true`). W16 observations are exported for synthetic snapshots. |
| Workflow | `workflows/publication.py` | `PublicationWorkflow` on the publisher queue (`proto-publisher`, Mission 44; see "Publishing worker"): a durable sleep until `not_before`, then attempts, a reconcile loop and retry sleeps. Activities: `publication_attempt`, `publication_reconcile`. |
| Migration | `0032_youtube_publishing` (down_revision `0031_manual_takeover`) | 8 tables, all with forced RLS. `live_enabled` is pinned false by a CHECK. |

### Routes (`/sandbox/v1`, development bearer tokens; client principals refused)

See the table in `apps/backend/src/brain_nexus/sandbox/publishing_router.py`. Publishing: `GET /publishing/capabilities`;
`POST|GET /publishing/jobs`; `GET /publishing/jobs/{job_id}` and `/history`;
`POST /publishing/jobs/{job_id}/execute|reconcile|resolve|cancel`. YouTube: `GET /youtube/readiness|quota|connections`;
`POST /youtube/accounts/{account_id}/oauth/start`; `POST /youtube/oauth/callback`; `POST /youtube/oauth/mock-consent`;
`GET /youtube/accounts/{account_id}/health`; `POST /youtube/accounts/{account_id}/refresh|revoke`;
`POST /youtube/accounts/{account_id}/analytics/ingest|reach`;
`GET /youtube/accounts/{account_id}/analytics/snapshots|compare|proposals|w16-observations`.

## 2. Redirect URI

The redirect URI is the page that receives Google's `code` and `state` and posts them to
`POST /sandbox/v1/youtube/oauth/callback`. It must be registered **exactly** (scheme, host, port, path) on the Google
OAuth *Web application* client and set as `GOOGLE_REDIRECT_URI`. The backend allows only exact matches against
`GOOGLE_REDIRECT_URI` plus the optional `BN_YOUTUBE_REDIRECT_URIS`.

| Use | URI | Notes |
|---|---|---|
| Local development (frontend on port 3100) | `http://127.0.0.1:3100/oauth/youtube/callback` | Google allows `http` only for loopback addresses. This is also the built-in mock-only fallback when no URI is configured. |
| Staging / production | `https://<your-host>/oauth/youtube/callback` | HTTPS required. Choose the host at T19. **PENDING** |

The page `/oauth/youtube/callback` receives Google's answer and posts it to the backend. In the sandbox, where no Google
client exists, `POST /youtube/oauth/mock-consent` plays Google's part (mock transport only).

## 3. Google Cloud Console steps (owner)

Project: the value you put in `GOOGLE_PROJECT_ID`. The owner reported `brain-nexus-production`; on this machine it is
currently **not configured**, so readiness reports `NOT_READY` with the reasons listed below.

1. **APIs & Services → Library**: confirm that *YouTube Data API v3*, *YouTube Analytics API* and *YouTube
   Reporting API* are enabled. The owner reported them enabled; this has not been verified here.
2. **OAuth consent screen**:
   - User type *External*.
   - App name, support email and developer contact.
   - Authorised domain of the staging/production host.
   - Add the scopes `.../auth/youtube.upload`, `.../auth/youtube.readonly` and `.../auth/yt-analytics.readonly`.
     These are the only scopes the backend requests. `youtube`, `youtubepartner` and the monetary/partner scopes are
     refused by `publishing/platforms/oauth.py`.
   - Only if caption files are to be uploaded: also add `.../auth/youtube.force-ssl` and reconnect the channel. It is
     never requested by default. Without it the video is still delivered and the receipt says
     `captions: NOT_SET:SCOPE_NOT_GRANTED`.
   - While the app is in *Testing*, add every Google account that owns a channel to connect as a **test user**.
3. **Credentials → Create credentials → OAuth client ID → Web application**:
   - Add the redirect URI(s) from section 2 under *Authorised redirect URIs*.
   - Put the client id in `GOOGLE_CLIENT_ID` and the secret in `GOOGLE_CLIENT_SECRET`, in the git-ignored `.env`,
     using an editor. Never put them on a command line or in chat.
4. **Credentials → API key**: restrict it to *YouTube Data API v3* (and an application restriction) and set
   `YOUTUBE_API_KEY`. Uploads never use it. They always use OAuth.
5. **Token-vault key**: generate 64 hex characters locally (`python -c "import secrets; print(secrets.token_hex(32))"`)
   and set `BN_YOUTUBE_TOKEN_KEY`. Losing it forces every channel to reconnect. Rotation means changing
   `BN_YOUTUBE_TOKEN_KEY_ID` and then reconnecting.
6. **Verification**: `youtube.upload` and `yt-analytics.readonly` are sensitive scopes. Publishing outside *Testing*
   needs Google's app verification. Per the Data API revision history (entry dated 2026-11-02), uploads from
   unverified API projects are **no longer** restricted to private visibility. This reverses the 2020-07-28 rule.
   The same entry notes that a missing privacy status now defaults to public. The backend always sends an explicit
   `privacyStatus`. Google's API compliance audit / quota extension is needed for more than the default quota.
7. **Check presence (no values printed)**: `./dev.sh config check` or `GET /sandbox/v1/youtube/readiness`. Readiness
   `READY_FOR_SANDBOX` means configuration is present. It does **not** authorise any live upload.

Live uploads additionally need `BN_YOUTUBE_REAL_TRANSPORT=1`, `BN_PROVIDER_REAL_ENABLED=1` and gate live mode. Gate
live mode is permanently DENY in this codebase until T47/T50/T51: an independent gate, a named human GO and one
exact canary.

## 4. Verified against official documentation (accessed 2026-12-22)

| Item | Source |
|---|---|
| `videos.insert` scopes (`youtube.upload` among them), max file 256 GB, MIME `video/*` or `application/octet-stream` | https://developers.google.com/youtube/v3/docs/videos/insert |
| `snippet.title/description/tags/categoryId/defaultLanguage`, `status.privacyStatus`, `status.publishAt` (only with private), `status.selfDeclaredMadeForKids`, `status.containsSyntheticMedia` (realistic altered/synthetic content disclosure; set on insert/update), `status.uploadStatus` values `uploaded/processed/failed/rejected/deleted`, `processingDetails.processingStatus` values `processing/succeeded/failed/terminated` | https://developers.google.com/youtube/v3/docs/videos and https://developers.google.com/youtube/v3/revision_history (2024-10-30 entry, `containsSyntheticMedia`) |
| Resumable protocol: `uploadType=resumable`, `X-Upload-Content-Length`, `X-Upload-Content-Type`, session URI in `Location`, chunks in multiples of 256 KB, `308 Resume Incomplete` + `Range`, status query `Content-Range: bytes */TOTAL`, retry on 500/502/503/504, 404 = session expired | https://developers.google.com/youtube/v3/guides/using_resumable_upload_protocol |
| `thumbnails.set` (`videoId`, image media upload) | https://developers.google.com/youtube/v3/docs/thumbnails/set |
| `channels.list` with `mine=true` | https://developers.google.com/youtube/v3/docs/channels/list |
| Quota: default 10,000 units/day. `videos.insert` has its own bucket (1 unit per call, 100/day default, 100/min per project). `videos.list` 1, `channels.list` 1, `videos.update` 50, `thumbnails.set` 50 | https://developers.google.com/youtube/v3/determine_quota_cost and the revision history entries dated 2025-12-04 and 2026-06-01 |
| Token endpoint `https://oauth2.googleapis.com/token`. Response fields `access_token`, `expires_in`, `refresh_token`, `refresh_token_expires_in`, `scope` (space-delimited; granular consent may grant fewer). Revoke `https://oauth2.googleapis.com/revoke`. `invalid_grant` for expired or revoked grants | https://developers.google.com/identity/protocols/oauth2/web-server |
| PKCE S256 (`code_challenge`, `code_challenge_method=S256`, `code_verifier`) | https://developers.google.com/identity/protocols/oauth2/native-app |
| Analytics metrics `views, estimatedMinutesWatched, averageViewDuration, subscribersGained, subscribersLost, likes, comments, shares`; no impressions/CTR metric | https://developers.google.com/youtube/analytics/metrics |
| Reporting API `channel_reach_basic_a1` (`video_thumbnail_impressions`, `video_thumbnail_impressions_ctr`) and `channel_basic_a3` | https://developers.google.com/youtube/reporting/v1/reports/channel_reports |

## 5. PENDING (not verified; do not rely on it)

- Refresh-token lifetime for apps in *Testing* status. A 7-day expiry is commonly reported, but it was not verified
  here. The code handles `invalid_grant` → `needs_reauth` whatever the cause.
- No Shorts-specific `videos.insert` field is documented. Shorts vs long-form is decided by the existing format limits
  (`short_video` ≤180 s in `publishing/platforms/formats.py`, citing Google Help answer 10059070). Google classifies the video itself.
- Quotas for the Analytics API and the Reporting API are not counted in the ledger.
- Whether `thumbnails.set` and Reporting API job creation accept exactly the requested scope set was not
  re-verified; it is exercised only against the mock.
- The OAuth consent configuration, test users, redirect URI registration, API enablement and channel ownership on
  the real project are all owner-side and unverified.

## 6. Security notes

- No token, authorization code, PKCE verifier, client secret or upload-session URI appears in any response, log,
  audit envelope or test fixture. `TokenSet.__repr__` hides the tokens.
- The core and media workers refuse `*_KEY/_SECRET/_TOKEN` variables. Only the publisher worker may hold the vault key.
- Duplicate protection works in three layers: the engine idempotency key, the billable key (unique per tenant), and
  the gate's sticky ALLOW per gate key. An AMBIGUOUS final chunk is never retried before reconciliation.
- Mission 43: after delivery the video's visibility is read back. A video that is more visible than approved, before
  its time, goes to reconciliation (`PRIVACY_MORE_OPEN_THAN_APPROVED`) and is never reported as delivered.
- Mission 43: thumbnail (50 MB) and caption (100 MB) limits are checked before the video upload starts; a failed
  thumbnail or caption never causes a second video upload.
- Disabled platforms (instagram, facebook, telegram, x, website) are denied by the registry and the gate; this is
  tested per platform.

## 7. Known gaps

- After a real connection the account stays pending until a person confirms the channel. Nothing real has been connected
  or uploaded yet: the real transport is tested against a local HTTP server only (`tests/test_m44_youtube_wire.py`).
- The state of the Google consent screen, its test users and the registered redirect URI is unknown until the owner
  reads it in the Google console.
- Mission 39 lane J: `POST /sandbox/v1/publishing/jobs/{job_id}/start` (human `publisher`/`tenant_admin`,
  Idempotency-Key) runs a preflight (destination, adapter capability, approval decision) and then starts
  `PublicationWorkflow` on the publisher queue (`BN_TEMPORAL_DISPATCH=queue`) or on a short-lived in-process worker
  (default). Without an independent approval the job is HELD and no workflow starts. `/execute` still runs one attempt
  synchronously. See `docs/sandbox/RC4_GAPS_M39.md`.
- An enabled platform without an adapter returns `NO_ADAPTER`. WhatsApp has one: `docs/sandbox/WHATSAPP_GATEWAY.md`.

**What the real transport does on the wire (Mission 44).** It never follows a redirect, because the request carries the
account's token. A broken answer counts as an unknown outcome, so the job waits for reconciliation and is never sent
twice. `uploadLimitExceeded` stops the job as a used-up quota. A file made with AI, or made in a development test, cannot
be submitted with the declaration "contains synthetic media: no" (`SYNTHETIC_MEDIA_NOT_DECLARED`).

## 8. Rollback

Downgrade the migration (`alembic downgrade 0031_manual_takeover`; back up first with `./dev.sh sandbox backup`).
Then revert the lane commits. The gate change is backward compatible: `delivery=None` keeps the old behaviour.

## Publishing worker (Mission 44; beyond RC4; sandbox only, off by default)

`worker_main --role publisher` serves `proto-publisher` (`BN_TEMPORAL_PUBLISHER_QUEUE`) and runs only
`PublicationWorkflow` with `publication_attempt` and `publication_reconcile`.

- **Off by default.** It refuses to start without `BN_PUBLISHER_WORKER_ENABLED=1`. The API needs the same setting: in
  queue mode a start otherwise answers 409 `PUBLISHER_WORKER_DISABLED` and changes nothing.
- **Vault key.** It is the only worker that may hold `BN_YOUTUBE_TOKEN_KEY` (the existing key). The API process also
  holds it, for the OAuth connection flow and for in-process development runs.
- **No open transaction during a send.** Claim the attempt, commit; decide and reserve at the gate
  (`DELIVERY_RESERVED`), commit; send; record.
- **Checked again right before sending**, before the session is opened and before every chunk: live flag, kill switch,
  owner toggle, regulated and independent approval, the approval of this exact file hash, takeover, account status, the
  bound channel (`publication_jobs.destination_ref`) and that the job is still this attempt's. Before the upload the
  channel is also confirmed with Google. A refusal leaves no video and holds the job (`DENIED` for a disabled platform).
- **Killed at any point.** The session address is stored before the first byte. A later attempt continues that session,
  which can only ever produce one video. The session is marked `UNCERTAIN` before the last chunk leaves; if it cannot be
  queried afterwards, the outcome stays unknown and nothing is uploaded again until a person decides.
- **Receipt lookup.** Every 60 s (`BN_PUBLISHER_LOOKUP_EVERY_S`) the worker asks the platform about attempts that stopped
  without a result (15 minutes without a sign of life) and about undecided ones (every 15 minutes, 24 times). It never
  uploads.
- **Real publishing does not exist.** The gate has no live mode, an adapter with a real transport is refused before the
  first request, and the worker refuses `BN_LIVE_PUBLISHING`, `BN_PROVIDER_REAL_ENABLED` and
  `BN_YOUTUBE_REAL_TRANSPORT`.

Start it: `BN_PUBLISHER_WORKER_ENABLED=1 BN_YOUTUBE_TOKEN_KEY=... ./dev.sh workers start publisher` (the key comes from
your shell only; `./dev.sh workers start all` never starts this worker). Deployment template:
`infra/deploy/topology/compose.publisher.yml`.

## From an approved piece to a YouTube job (Mission 44; PROPOSED, beyond RC4; publishing stays OFF)

- **Make the job:** `POST /sandbox/v1/publishing/jobs` by a signed-in publisher, with the approval, its hash as `asset_sha256`,
  the format and, as `content`, only the decisions: made for kids, altered or synthetic content, optionally visibility, time,
  category, `thumbnail_sha256`, `captions_sha256`. No title: words and files come from the approved piece
  (`publishing/youtube/from_approved.py`). The job then waits (`WAITS_FOR_RELEASE`); the mock never uses it.
- **Proof:** the job's hash is the hash of the approval (script and finished video); the video is `media_sha256`. The engine
  compares words and files when the job is made and before each request. Cover and captions are **not part of that hash**: they
  must be files of an approved run, stored before the decision, cleared for YouTube and no test material.
- **Cover of a Short:** set only after `processingStatus` is `succeeded`. Until then the job shows `VIDEO_PROCESSING` and is not
  published; the workflow asks again for about four hours, a person can use "Reconcile".
- **Facts:** length, size, type and picture size are read from the stored file; typed values are dropped. A wide or longer
  file is refused as a Short.
- **Rollback:** revert the commit; no migration, no contract change. Jobs made from a piece must be cancelled first.
