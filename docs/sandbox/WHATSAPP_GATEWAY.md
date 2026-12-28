# WhatsApp experimental gateway (Mission 39, lane WA)

Status: **EXPERIMENTAL / PROPOSED** (beyond RC4; not client-approved scope). Sandbox, pre-T00. Production HOLD ·
live publishing OFF. **No live test has been executed.** Nothing in this lane has connected to WhatsApp, paired an
account, scanned a QR code, or sent a message. Every receipt this code produces is `synthetic: true`.

> **Platform terms.** Unofficial WhatsApp clients, including both engines evaluated here (Baileys and
> whatsapp-web.js), **violate WhatsApp's Terms of Service**. WhatsApp states that it may ban accounts that use them.
> Using them on a client's account is an owner and governance decision that this lane does not make. The RC4
> path, a manual admin work order executed by a human in the official app, stays the default and the fallback.

## 1. What was built

| Part | Location | Purpose |
|---|---|---|
| Gateway service (Node 24, TypeScript, type stripping) | `apps/whatsapp-gateway/` | Loopback HTTP service with a shared contract and two engines |
| Engine A: Baileys | `apps/whatsapp-gateway/src/engines/baileys.ts` | WebSocket multi-device client, sealed auth state |
| Engine B: whatsapp-web.js + Puppeteer | `apps/whatsapp-gateway/src/engines/wwebjs.ts` | Browser client; one `userDataDir` per account; browser pool |
| Fake engine (default) | `apps/whatsapp-gateway/src/engines/fake.ts` | In-memory engine for tests and the default `fake` mode |
| Backend adapter | `apps/backend/src/brain_nexus/publishing/whatsapp/adapter.py` | `PlatformAdapter` for `whatsapp`, format `channel_update` |
| Backend store | `.../publishing/whatsapp/store.py` | Accounts, fenced lease, append-only ledger, kill switches, enforcement blocks, events |
| Transports | `.../publishing/whatsapp/{transport,mock_transport,signing}.py` | Mock (default) and real HMAC-signed loopback transport (disabled) |
| Routes | `apps/backend/src/brain_nexus/sandbox/whatsapp_router.py` | `/sandbox/v1/whatsapp/...` |
| Migration | `apps/backend/migrations/versions/0035_whatsapp_gateway.py` | Five tables, forced RLS |

### 1.1 Gateway contract (both engines)
- **Lifecycle:** `init → qr_pending → connected → disconnected → revoked`. `revoked` is terminal.
- **QR:** returned only by `POST /v1/accounts/qr`, which the backend calls for a human `tenant_admin`. It has a
  60 s TTL and is never logged, audited or stored; the backend returns it with `Cache-Control: no-store`.
- **Sessions:** AES-256-GCM sealed files. The key comes from `BN_WA_SESSION_KEY`. The AAD binds tenant, account
  and file name. There is one directory per tenant and account (directory names are SHA-256 of the ids). Writes are
  atomic. Revocation deletes the directory. The data dir (`.local/whatsapp-gateway`) is gitignored.
- **Service auth:** HMAC-SHA256 over `bn-wa-v1\nMETHOD\nPATH\nts\nnonce\nsha256(body)`. The clock skew limit is
  ±30 s. A nonce is consumed only after a valid signature, and a nonce flood fails closed. Every route, health
  included, is signed. The service binds to `127.0.0.1` only. Node and Python pin the same cross-language vector.
- **Tenant isolation:** every call carries `tenant_id`. An account from another tenant is reported as not found.
- **Idempotency:** a key (`wa:{job_id}:{attempt}`) plus a content hash.
  - Same key and same hash returns the stored receipt.
  - Same key with a different hash returns `IDEMPOTENCY_CONFLICT`.
  - The same content to the same destination after a SENT returns `DUPLICATE_CONTENT`.
  - A prior AMBIGUOUS send blocks with `AMBIGUOUS_UNRESOLVED`. The only way past it is an explicit `supersedes`
    plus a `resolution` (`RECONCILED_ABSENT` or `HUMAN_CONFIRMED_ABSENT`).
  - A durable PENDING record is written before the engine call and becomes AMBIGUOUS after a restart.
- **Lease fence:** the gateway keeps a high-watermark (engine + fence) per account, set by `/v1/lease/observe`. A
  send with a lower fence gets `FENCE_STALE`; another engine at the same fence gets `FENCE_MISMATCH`.
- **Kill switch:** global and per account. It is checked before every send. An unreadable state file engages the
  global kill (fail closed).
- **Signals:**
  - `ENFORCEMENT_BANNED`, `ENFORCEMENT_RESTRICTED` and `ENFORCEMENT_TOS_BLOCK` block the account for **all
    engines**.
  - `RATE_LIMITED` blocks too, but the block may expire.
  - `LOGGED_OUT` revokes the account.
  - `CONNECTION_REPLACED` stops reconnecting.
  - Nothing retries around enforcement or rate limits.
- **Audit:** the backend pulls the outbox (`GET /v1/audit/outbox?after=N`, with `boot_id`) and dedupes on
  `boot_id:seq`.
- **Destinations:** channel/newsletter (`…@newsletter`), group and community (`…@g.us`). Direct chats are never
  listed and never sent to (`REFUSED_BY_POLICY`).

### 1.2 Engine specifics
- **Baileys** (`DisconnectReason` handling):
  - 515: restart at once.
  - 401: logged out, so revoke.
  - 403: enforcement block.
  - 411 or 440: stop.
  - Anything else: bounded backoff starting at 1 s, doubling up to 30 s.
  - The auth state (creds and keys) is sealed through the session store.
- **whatsapp-web.js:**
  - `LocalAuth` with a per-account `dataPath`, headless.
  - A `BrowserPool` limit (`BN_WA_MAX_BROWSERS`, default 2), a launch timeout and a 512 MB JS heap cap.
  - Crash recovery: backoff starting at 2 s, doubling up to 60 s, at most 5 restarts, then `disconnected`.
  - `WAState` `TOS_BLOCK`, `SMB_TOS_BLOCK` or `PROXYBLOCK` means enforcement; `LOGOUT` revokes; `CONFLICT` means
    connection replaced.
  - Installed with `PUPPETEER_SKIP_DOWNLOAD` and `ignore-scripts`. **No Chromium is downloaded**; a real run needs an
    operator-installed browser (`BN_WA_CHROME_PATH`).
  - Tests use injected ports and never launch a browser.
- Both engine libraries load lazily, only in `real` mode. The test and `fake` paths never import them.

### 1.3 Backend bridge, lease and engine selection
- **Default path:** the RC4 manual admin work order (`prepare_whatsapp_manual`). `deliver` writes a
  `MANUAL_WORK_ORDER` ledger row and returns AMBIGUOUS `MANUAL_WORK_ORDER_ISSUED`. The job waits in
  `RECONCILE_REQUIRED` until a human publisher records a synthetic manual receipt
  (`POST /jobs/{job_id}/manual-receipt`). The receipt is checked for a WhatsApp URL, a plausible `observed_at`, the
  asset hash and an open work order. `reconcile` then finds it and the job becomes `PUBLISHED` (synthetic). Real
  (non-synthetic) receipts are refused with `LIVE_PUBLISHING_OFF`.
- **When the job falls back to manual:**
  - the account is in manual mode;
  - the environment is staging or production (`HARD_DISABLED_IN_<ENV>`);
  - an enforcement block is active (`ENFORCEMENT_BLOCK_ALL_ENGINES`);
  - no destination is configured;
  - the content is a poll (manual only);
  - the engine is not connected (`ENGINE_<state>`);
  - another engine holds the lease.
- **The experimental path** applies only to an account a human `tenant_admin` set to `experimental`. UNVERIFIED
  operations are allowed only on an account declared `test_account`. A send goes through these steps:
  1. acquire the DB lease (unique per account; heartbeat when the same engine holds it; `fence+1` after expiry);
  2. write REQUESTED;
  3. the gateway observes the fence;
  4. send;
  5. write SENT, FAILED, AMBIGUOUS or REFUSED.
- **Real-transport sends are refused inside the adapter** (`REAL_SEND_REQUIRES_LIVE_GATE`). The sandbox delivery
  gate records every receipt as synthetic, so a real send through it would be mislabelled.
- **After an AMBIGUOUS result:**
  - re-execution is refused (`RECONCILIATION_REQUIRED`) and an engine switch is refused (`AMBIGUOUS_SEND_UNRESOLVED`);
  - `reconcile` asks the gateway and gets one of `RECONCILED_SENT`, `RECONCILED_ABSENT` or
    `RECONCILE_UNRESOLVED_HOLD` (HOLD for a human);
  - a human `resolve(published=false)` writes `HUMAN_RESOLVED`, and the next attempt supersedes the ambiguous key
    explicitly.
- **Engine switch:** a human `tenant_admin` gives a reason (at least 10 characters). The switch is audited, raises
  the fence, and makes the gateway observe the new fence so the old holder is fenced out. It is refused when the
  account is not experimental, the engine is the same, an enforcement block is active, or an ambiguous send is
  unresolved.
- **Enforcement:** a block (from a send result or pulled from the gateway outbox) puts the job in HELD
  `ACCOUNT_ENFORCEMENT_BLOCK`. It also refuses connect and switch, and sends later jobs to the manual path. Only a
  human can clear it (`/enforcement/clear`).
- **Kill switches:** per account, per tenant (needs a tenant-wide admin), the global `kill_switches` table and the
  platform `whatsapp` switch. A job hit by one goes to HELD `ACCOUNT_KILL_SWITCH`. Account kills are also pushed to
  the gateway.
- **Takeover:** the engine's takeover fence holds automated jobs (`TAKEOVER_ACTIVE`, then `TAKEOVER_FENCED`).

### 1.3a Content package and manual release (Mission 44)
- **Content package.** Publishing tab, one WhatsApp job, "Content package": the exact text, the file, their hashes, the
  channel and numbered steps for the person who posts. The ZIP holds the same things. A package says
  `DO NOT POST. This package is for checking only.` unless a release has reached the posting step.
- **Manual release (PROPOSED ADR-0075, closed).** The only route by which a real update could be recorded:
  request → independent review → GO → place → receipt. Closed unless the server is staging or production and
  `BN_MANUAL_RELEASE_ENABLED=1`; nothing sets that today. Steps: `docs/operations/M44_LAUNCH_RUNBOOK.md`.
- **From an approved piece to a job.** Item page, "Plan for WhatsApp", or `POST /whatsapp/jobs/from-approval`: a signed-in
  publisher gets a job with exactly the approved words and the one finished file. Refused, each with a plain sentence: rehearsal
  approval, test or synthetic files, an internal test client, changed words or file, a client that is not active, a channel of
  another brand, a second job for the same piece and channel. The job waits (`WAITS_FOR_RELEASE`); it opens nothing.
- **Roles.** `release_reviewer` and `release_human` need MFA and can be given only when they are named in
  `BN_AUTH_ADMIN_ASSIGNABLE_ROLES`.

### 1.4 Migration `0035_whatsapp_gateway`
- **Local chain:** `down_revision = "0032_youtube_publishing"`, because the 0033/0034 lanes are not on this branch.
  **Central integration must re-chain it as 0032 → 0033 → (0034) → 0035** and update the revision pin test
  (`test_b8e_revision_read.py`, currently `0035_whatsapp_gateway`).
- **Tables**, all with `ENABLE` + `FORCE ROW LEVEL SECURITY`, a tenant policy, and SELECT/INSERT plus
  column-specific UPDATE grants:
  - `whatsapp_gateway_accounts`;
  - `whatsapp_engine_leases`: `UNIQUE(tenant_id, account_id)`, `fence ≥ 1`. A trigger only lets the fence grow,
    and a new engine needs a new fence;
  - `whatsapp_send_ledger`: append-only, with UPDATE, DELETE and TRUNCATE refused by trigger. Experimental rows
    need an engine and a fence;
  - `whatsapp_gateway_kill_switches`;
  - `whatsapp_gateway_events`: append-only, deduped on `(tenant_id, gateway_event_id)`.
- The RLS catalogue test (`test_b96_rls_catalog.py`) enumerates every table automatically, so it covers the new
  ones (passed).

## 2. Routes (`/sandbox/v1/whatsapp`; contracts and frontend types NOT regenerated, by instruction)

| Method | Path | Who |
|---|---|---|
| GET | `/readiness` | brand member (no client viewer) |
| GET | `/accounts` · `/accounts/{id}` | brand member |
| PUT | `/accounts/{id}/settings` | human `tenant_admin` (mode, engine, test_account, destination, reason) |
| POST | `/accounts/{id}/connect` | human `tenant_admin` |
| POST | `/accounts/{id}/qr` | human `tenant_admin`; `no-store`; payload never persisted |
| GET | `/accounts/{id}/status` · `/capabilities` · `/destinations` · `/lease` | brand member (status pulls gateway events) |
| POST | `/accounts/{id}/lease/switch` · `/lease/release` | human `tenant_admin` + reason |
| POST | `/accounts/{id}/revoke` | human `tenant_admin` + reason (releases the lease; mode becomes manual) |
| POST | `/accounts/{id}/enforcement/clear` | human `tenant_admin` + reason |
| GET | `/accounts/{id}/ledger` · `/events` | brand member |
| POST | `/kill-switch` | human `tenant_admin` (tenant scope needs a tenant-wide admin) |
| POST | `/jobs/{job_id}/manual-receipt` | human publisher; synthetic receipts only |
| GET | `/jobs/{job_id}/package` · `/package/download` | brand member; the content package for the person who posts |
| GET · POST | `/jobs/{job_id}/release` | brand member reads; human `publisher` asks for a release |
| POST | `/releases/{id}/review` | human `release_reviewer` |
| POST | `/releases/{id}/go` | human `release_human` |
| POST | `/releases/{id}/place` · `/receipt` · `/not-placed` | human `publisher` |
| POST | `/releases/{id}/revoke` | any human with one of these three roles, before the work order is opened |

Gateway (loopback, HMAC): `GET /v1/health`; `POST /v1/accounts/{connect,qr,status,capabilities,destinations,
disconnect,revoke}`; `POST /v1/lease/observe`; `POST /v1/kill`; `POST /v1/enforcement/clear`; `POST /v1/send`;
`POST /v1/reconcile`; `GET /v1/audit/outbox`.

Configuration variables are listed in `docs/operations/CONFIGURATION.md` (section "WhatsApp experimental gateway")
and in `.env.example`, with empty secret placeholders.

## 3. Platform-terms findings (accessed 2026-12-22)

| Source | Finding |
|---|---|
| WhatsApp Terms of Service, https://www.whatsapp.com/legal/terms-of-service (Effective Jan 4, 2021) | Acceptable use prohibits "bulk messaging, auto-messaging, auto-dialing", reverse engineering, and accessing the services in unauthorized ways or by automated means. |
| "About unofficial WhatsApp apps", https://faq.whatsapp.com/1217634902127718 | Linking an account to an unofficial app violates the Terms; WhatsApp may temporarily or permanently ban the account. |
| WhatsApp Business Messaging Policy, https://business.whatsapp.com/policy (served at https://whatsappbusiness.com/policy/; last updated Sept 23, 2026) | The official business path needs opt-in, approved templates outside the service window, and the official Business Platform. |
| WhatsApp Channels Guidelines, https://www.whatsapp.com/legal/channels-guidelines (last updated Feb 16, 2024) | Content and conduct rules for channel admins. Any channel post, official or not, falls under them. |
| Baileys README disclaimer, https://github.com/WhiskeySockets/Baileys | Not affiliated with WhatsApp. Warns against bulk or automated messaging and spam. Use at your own risk. |
| whatsapp-web.js README, https://github.com/wwebjs/whatsapp-web.js | "WhatsApp does not allow bots or unofficial clients on their platform, so this shouldn't be considered totally safe"; there is no guarantee against being blocked. |

**Conclusion:** both engines are unofficial clients and violate WhatsApp's Terms. The compliant route to automated
WhatsApp publishing is the official WhatsApp Business Platform (Cloud API), which is not procured. This lane does
not choose it; Whapi and WAHA were explicitly excluded. This code ships disabled. It bypasses no rate limit or
enforcement, sends nothing to direct chats, and treats every enforcement signal as a block across all engines.

## 4. Dependencies (exact pins; `apps/whatsapp-gateway/package-lock.json`, 241 packages)

| Package | Version | License | Reason for the pin |
|---|---|---|---|
| `baileys` | 7.3.0 | MIT | Engine A (WhiskeySockets; published 2026-12-22; `node>=20`). The current release at evaluation time; its typings are the evidence for the capability matrix. |
| `whatsapp-web.js` | 1.34.8 | Apache-2.0 | Engine B (published 2026-11-12). The current release; it pins `puppeteer` 24.38.0. |
| `puppeteer` (transitive) | 24.38.0 | Apache-2.0 | Pulled in by whatsapp-web.js. Installed with `PUPPETEER_SKIP_DOWNLOAD=1` and `ignore-scripts=true`; no browser downloaded. |
| `typescript` (dev) | 5.9.3 | Apache-2.0 | `tsc --noEmit` type check only (runtime uses Node 24 type stripping). |
| `@types/node` (dev) | 24.19.5 | MIT | Node 24 typings for the type check. |

`.npmrc`: `ignore-scripts=true`, `save-exact=true`, `engine-strict=true`, `fund=false`.

**`npm audit` (2026-12-23):** 17 transitive findings (0 critical, 12 high, 5 moderate), **all reached through
`whatsapp-web.js`**:
- `puppeteer`, `@puppeteer/browsers`, `extract-zip` (symlink path traversal), `proxy-agent`, `pac-proxy-agent`,
  `get-uri` and `basic-ftp` (DoS);
- `chromium-bidi` and `zod` (memory exhaustion);
- `unzipper` (Zip Slip);
- `archiver`, `archiver-utils`, `zip-stream`, `glob` and `minimatch` (DoS / matching).

Baileys has none. The vulnerable code paths are mostly browser download and session ZIP backup
(`RemoteAuth`/archiver), which this code does not use: there is no browser download, it uses `LocalAuth`, and the
service is loopback only. **`npm audit fix --force` was not run** because it would change pinned majors.

**Mission 43 (2026-12-25):** `unzipper` is overridden to 0.12.5, which has the fix. Four advisories remain, none with a
reachable code path; each has a written reason and an expiry date in `tools/ci/reviewed_advisories.json`. CI fails on
any other high or critical finding and when a review expires (`tools/ci/audit_gate.py`). Engine B stays blocked outside
the sandbox until upstream ships fixes.

## 5. Capability matrix (nothing is SUPPORTED; generated copy: `.../publishing/whatsapp/capability_matrix.json`)

Status reflects evidence, not the existence of a method. Every UNVERIFIED cell stays UNVERIFIED until the
live-test procedure below is authorized and executed. A drift test keeps the Node and Python copies identical.

| Engine | Destination | discover | send_text | send_media | lookup (reconcile) | Evidence |
|---|---|---|---|---|---|---|
| baileys | channel | UNSUPPORTED | UNVERIFIED | UNVERIFIED | UNVERIFIED | 7.3.0 `lib/Socket/index.d.ts`: `newsletterMetadata`, `newsletterFetchMessages`, no list method; baileys.wiki/features/newsletters |
| baileys | group | UNVERIFIED | UNVERIFIED | UNVERIFIED | UNSUPPORTED | baileys.wiki/features/groups (`groupFetchAllParticipating`); messaging/sending-messages; no message lookup |
| baileys | community | UNVERIFIED | UNVERIFIED | UNVERIFIED | UNSUPPORTED | baileys.wiki/features/communities (announce group, `communityFetchAllParticipating`) |
| baileys | direct | UNSUPPORTED | UNSUPPORTED | UNSUPPORTED | UNSUPPORTED | Refused by policy (ToS: no auto-messaging) |
| wwebjs | channel | UNVERIFIED | UNVERIFIED | UNVERIFIED | UNVERIFIED | 1.34.8 README (Channels supported); docs.wwebjs.dev `Client.getChannels`, `Channel.sendMessage` / `fetchMessages` |
| wwebjs | group | UNVERIFIED | UNVERIFIED | UNVERIFIED | UNVERIFIED | README (Groups supported); `Client.getChats`, `sendMessage` |
| wwebjs | community | UNSUPPORTED | UNSUPPORTED | UNSUPPORTED | UNSUPPORTED | README: Communities "planned" (not available) |
| wwebjs | direct | UNSUPPORTED | UNSUPPORTED | UNSUPPORTED | UNSUPPORTED | Refused by policy |

Every cell also cites the unofficial-apps FAQ. The admin requirement for channel posting is not documented by
either library (open question).

## 6. Security notes
- No secret value is read by tests or printed. Readiness reports only whether a secret is present. Secrets are read
  on demand (`BN_WA_GATEWAY_SECRET`, `BN_WA_SESSION_KEY`).
- QR payloads are never logged, audited or stored (a test scans the ledger, events, audit and accounts tables).
- Experimental engines are hard-disabled in staging and production in both the backend (`check_deployment`,
  `experimental_allowed`) and the gateway (`config.ts` refuses to start). The real transport also needs
  `BN_WHATSAPP_GATEWAY_ENABLED=1` and `BN_PROVIDER_REAL_ENABLED=1`, and is refused under test.
- The gateway is loopback only, every route is signed, the replay window is ±30 s, and the body limit is 24 MiB.
- `publish_records` never gains a non-synthetic row (asserted by the tests).
- `secret_scan.py`: 0 findings.

## 7. Tests
- Node (`cd apps/whatsapp-gateway && npm test`): 41 tests, `tsc --noEmit` clean. They cover HMAC and replay, kill
  switch, tenant isolation, session encryption and revocation, capabilities, idempotency, receipts, simulated
  browser crash recovery, lease fence, the restart-mid-send ambiguity, and drift against the backend matrix.
- Python, run one file at a time with
  `BN_CI_PG_PORT=55561 BN_CI_TEMPORAL_PORT=57561 ./dev.sh test backend src/brain_nexus/tests/<file>`:
  - `test_m39_wa_unit.py` (8);
  - `test_m39_wa_api.py` (16): manual default and receipt, authz, QR never stored, idempotent send, ambiguous →
    HOLD → reconcile with no switch meanwhile, human resolve and supersede, switch fence and FENCE_STALE,
    enforcement across all engines plus the outbox, kill switch, takeover, lease uniqueness and monotonic trigger,
    append-only ledger, cross-tenant 404 and RLS, production hard-disable, revoke.

## 8. Live test procedure (NOT executed; awaiting owner authorization) <a id="live-test-procedure"></a>

Preconditions (all required; none of them has been met):
1. Written owner authorization naming the person who runs the test. It must acknowledge that unofficial clients
   violate WhatsApp's Terms and that the test number may be banned.
2. A **dedicated test phone number and WhatsApp account** owned by the project and used for nothing else. Never a
   client account and never a production account.
3. A **dedicated test channel**, created by that test account, with no followers other than project staff. No
   groups or communities with third parties.
4. A development machine (never staging or production). `BN_ENV=development`. Secrets set in `.env` only.

Procedure:
1. Generate the secrets locally into `.env` (never commit or print them):
   - `BN_WA_GATEWAY_SECRET`, at least 32 random characters;
   - `BN_WA_SESSION_KEY`, 64 hex characters.
2. Baileys only first: set `BN_WA_ENGINE_MODE=real`, `BN_WA_ENGINES=baileys`, `BN_WHATSAPP_GATEWAY_ENABLED=1` and
   `BN_PROVIDER_REAL_ENABLED=1` for the gateway process only. Start it with
   `cd apps/whatsapp-gateway && npm start`. Confirm it listens on 127.0.0.1 only.
3. In the sandbox UI or API, as a human `tenant_admin`:
   - set the WhatsApp social account to `experimental`, engine `baileys`, `test_account=true`, and the test
     channel's `…@newsletter` id;
   - call `connect`, then `qr`;
   - scan the QR with the test phone within 60 s.
4. Check that `status` is `connected`, that `destinations` lists the test channel, and that `capabilities` still
   shows UNVERIFIED.
5. Send one text update. It is refused (`REAL_SEND_REQUIRES_LIVE_GATE`) until a live delivery gate exists that
   records non-synthetic receipts and passes T47/T50. Building that gate is a separate, governed task. Only then:
   - send one text update and one image;
   - check each by eye on the test phone;
   - run `reconcile` and compare the message id.
6. Record evidence per operation, with the timestamp, engine version, destination type and observed result. Only
   then may a cell move from UNVERIFIED to SUPPORTED, and only for that engine, version and destination type.
7. Repeat steps 2 to 6 for whatsapp-web.js with an operator-installed Chromium (`BN_WA_CHROME_PATH`) and a separate
   test account or a fresh pairing.
8. Revoke: call `/revoke`, confirm that the session directory is deleted, and unlink the device from the phone.
9. Stop: if any enforcement, rate-limit or warning screen appears, stop at once, do not retry, and record it.

## 9. Known gaps
- The Chromium profile directory of whatsapp-web.js (`LocalAuth`) is **not sealed** at rest; only Baileys auth
  files are sealed. Revoke deletes it.
- Baileys signal-key writes are atomic per file but not across files. A crash mid-update may need a re-pair.
- No compile-time compatibility check against the libraries' own typings: the engines use narrow ports. A library
  upgrade needs a manual review of the ports.
- Gateway events without an account (global kill, boot) carry no tenant scope and are not imported into tenant
  tables.
- Real-transport engine sends are refused until a live, non-synthetic delivery gate exists.
- `packages/contracts/openapi.json` and the frontend types are not regenerated (central owner). There is no UI.
- Four reviewed npm advisories (transitive through whatsapp-web.js) have no usable fix yet; see section 4.
- Channel posting permission (admin or owner) has not been verified for either library.
