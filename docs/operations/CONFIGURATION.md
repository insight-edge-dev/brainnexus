# Configuration and secrets (all environments)

Status: sandbox, pre-T00. Production HOLD · live publishing OFF · paid provider execution OFF · real spend cap 0.

The same code and the same container images run in every environment. Only the injected configuration differs.

## 1. One configuration layer

| Piece | Role |
|---|---|
| `apps/backend/src/brain_nexus/config/environment.py` | The only loader. It resolves `BN_ENV`, reads files (development only), applies precedence and records sources. |
| `apps/backend/src/brain_nexus/config/settings.py` | Typed settings (`Settings`, `RuntimeConfig`). Validates at startup and **fails closed**. Errors name keys, never values. |
| `python -m brain_nexus.config.check` (`./dev.sh config check`) | Verification. Reports names, sources, validity and credential *presence*. Never prints a value; makes no network call and no DB connection. |

**Precedence (highest first):**
1. Explicit runtime environment variables. These include what `./dev.sh` exports and what the platform or secret manager injects.
2. The root `.env`, in **development only**.
3. Legacy local files, in **development only**:
   - `.local/provider.env` (Batch 5);
   - `infra/compose/.env`, of which only the Postgres admin keys are read.
4. Safe, non-secret defaults (loopback development addresses).

Empty values count as unset. Values from files are exported only for names the runtime environment has not set.
A file can never switch a process to staging or production: the root `.env` may only say `BN_ENV=development`.

**Separate on purpose:**
- **Secrets** live only in the environment.
- **Provider model routing and rates** (`BN_PROVIDER_CONFIG`) and **gateway policy** (`BN_PROVIDER_GATEWAY_CONFIG`) are non-secret files.
- **Spending authorization** is a DB row (`spend_limits`) approved by an independent billing approver.
- **Approvals** are DB records.

None of these can be granted through configuration.

**The one exception:** the watchdog (T22) is an independent process with no application imports. It reads only `BN_WATCHDOG_PROBE_HOSTS` itself.

## 2. Differences between environments

| | development | staging | production |
|---|---|---|---|
| `BN_ENV` | `development` (alias `dev`, the default) | `staging` | `production` |
| Files read | root `.env`, `.local/provider.env`, `infra/compose/.env`, `.local/sandbox.env` (via `./dev.sh`) | **none** | **none** |
| Secrets come from | local git-ignored files | the platform or secret manager (env injection or `env_file` outside the repo) | same as staging |
| Defaults for addresses | loopback (`127.0.0.1`) | none: every value in §3 marked *deployed* is required | none, and **loopback is refused** |
| Database | `bn_sandbox_dev` (persistent, never reset by tests) | `BN_DB_NAME` (persistent) | `BN_DB_NAME` (persistent) |
| AuthN | static dev tokens (`BN_PROTO_DEV_TOKENS`) | **refused** (dev tokens forbidden); identity provider PENDING | **refused**; identity provider PENDING |
| Refused when set | n/a | `BN_PROTO_DEV_TOKENS`, `BN_TEST_PG_DISPOSABLE`, `BN_COMPOSE_ENV_FILE`, `BN_SANDBOX_RESET_CONFIRMED` | same, plus `BN_PROVIDER_REAL_ENABLED` other than `0` |
| Real provider calls | gateway-gated (cap 0) | gateway-gated; needs an approved staged spend limit and a named GO | HOLD |
| Live publishing | refused | refused | refused (`BN_LIVE_PUBLISHING` truthy → startup error) |

`test` is for automated tests only. It uses the disposable `bn_proto_test` and reads only the throwaway cluster file named by `BN_COMPOSE_ENV_FILE`.

## 3. Variable reference

S = secret (never logged, never returned by the API, never in an image, document or fixture). *Deployed* = required in staging and production.

### Backend (API, in-process Temporal worker, migrations)

| Variable | S | Deployed | Meaning |
|---|---|---|---|
| `BN_ENV` | | yes | `development` \| `staging` \| `production` \| `test` |
| `BN_INSTALLED_AS` | | set by the switch | `staging` on a production server that began as staging (`infra/deploy/host/promote.example.sh`). Provider keys entered on the page and the files at the managed media store keep their first name. Gives no right. Any other combination is refused |
| `BN_PG_HOST` | | yes | PostgreSQL host (development default `127.0.0.1`) |
| `BN_PG_PORT` | | yes | PostgreSQL port (development falls back to `POSTGRES_PORT`, then 5432) |
| `BN_DB_NAME` | | yes | Application database (staging/production only; development is fixed to `bn_sandbox_dev`) |
| `BN_DB_OWNER_ROLE` | | yes | NOLOGIN owner role that owns the tables and runs DDL |
| `BN_DB_APP_ROLE` | | yes | LOGIN application role (NOSUPERUSER, NOBYPASSRLS; forced RLS) |
| `BN_PROTO_APP_PASSWORD` | S | yes | Password of the application role |
| `BN_PROTO_AUDIT_HMAC_KEY` | S | yes | Audit-chain HMAC key, hex, ≥ 32 bytes |
| `BN_PROTO_AUDIT_KEY_ID` | | yes | Audit key identifier (`dev-*` refused when deployed); rotate by introducing a new id |
| `POSTGRES_USER` | | migrations | Admin/migration login. **Only** in the migration job's environment, never in the API's. |
| `POSTGRES_PASSWORD` | S | migrations | Admin/migration password (same rule) |
| `POSTGRES_DB` | | migrations | Maintenance database of the cluster |
| `POSTGRES_PORT` | | | Legacy development port (from `infra/compose/.env`) |
| `BN_TEMPORAL_TARGET` | | yes | Temporal frontend `host:port` (development `127.0.0.1:7233`) |
| `BN_TEMPORAL_NAMESPACE` | | yes | Temporal namespace (development `brain-nexus-dev`) |
| `BN_TEMPORAL_DISPATCH` | | | API dispatch: `inprocess` (development/test default: throwaway worker inside the API per request) or `queue` (staging/production default and **required** there: the API only starts workflows on the core queue; `worker_main` processes execute them) |
| `BN_TEMPORAL_CORE_QUEUE` | | | Core task queue (default `proto-core`; must start with `proto-`, must differ from the media queue) |
| `BN_TEMPORAL_MEDIA_QUEUE` | | | Media task queue (default `proto-media`); core workflows route render activities here |
| `BN_PUBLISHER_WORKER_ENABLED` | | | `1` switches the sandbox publishing worker on (default off; the API needs it too for `queue` starts). Never enables real publishing |
| `BN_TEMPORAL_PUBLISHER_QUEUE` | | | Publisher task queue (default `proto-publisher`); must differ from core and media |
| `BN_PUBLISHER_LOOKUP_EVERY_S` | | | Publisher worker: seconds between receipt lookups of unknown outcomes (default 60, 5 to 3600) |
| `BN_GENERATION_WORKER_ENABLED` | | | `1` switches the generation worker on (default off, PROPOSED ADR-0073 and ADR-0076): the one worker with provider keys. With the same switch the API queues real runs for it. On a server it runs, and orders nothing until two people opened real content in the application (PROPOSED ADR-0078) |
| `BN_PROVIDER_KEYBOX_SECRET` | S | generation worker only | Opens the provider keys that a Super Admin entered on the page Providers (PROPOSED ADR-0085; 64 hex). The installer makes it once. Every other worker refuses to start with it |
| `BN_WEB_KEYBOX_SECRET`, `BN_PUBLISHER_KEYBOX_SECRET` | S | API only, publisher worker only | The same for the platform's own app at Google and Meta (64 hex each), in `web.env` and `publisher.env`. The first one opens the account at Cloudinary too; the generation worker opens that with its own. With the first one, `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` may stay empty for `BN_YOUTUBE_CONNECT_ENABLED=1` |
| `BN_WEB_KEYBOX_PUBLIC`, `BN_PUBLISHER_KEYBOX_PUBLIC`, `BN_PROVIDER_KEYBOX_PUBLIC` | | set by the installer | The public halves (64 hex each): the API seals with them. One absent, as on a development computer: the page says that keys cannot be entered here, and the keys of the settings file are used |
| `BN_CLIENT_SPENDING_ENABLED` | | | `1` lets approved client budgets and standing approvals count (default off, PROPOSED ADR-0076). It needs the same value in the API, the core worker and the generation worker. It approves nothing. On a server the installer sets it from the form ([guide](../../handover/REAL_CONTENT_ACTIVATION.md)) |
| `BN_CLOUDINARY_ENABLED` | | | `1` keeps finished media also at Cloudinary (default off, PROPOSED ADR-0084). Set it in the form of the server; the installer adds the overlay and gives the keys to the API and, with real content, to the generation worker. Nothing is uploaded before the Super Admin has connected it once (page "Media Storage", or `install.sh cloudinary`) |
| `BN_PROVIDER_ACCOUNTS` | | | What was read of the provider accounts (plans, voices, presenters); no secret. Development default in `.local/` |
| `BN_STUDIO_PREVIEW_CACHE` | | | Folder for previews already loaded in the Avatar & Voice Studio (development only, PROPOSED ADR-0074). Default: `.local/studio_previews`. Safe to delete; the files are loaded again on demand while reading is switched on |
| `BN_TEMPORAL_GENERATION_QUEUE` | | | Generation task queue (default `proto-generation`); must differ from the other queues |
| `BN_WORKER_GENERATION_PORT` | | | Health port of the generation worker for `./dev.sh workers` (default 8094) |
| `BN_WORKER_RESEARCH_PORT` | | | Health port of the research worker for `./dev.sh workers` (default 8095) |
| `BN_BRAIN_MAX_PARALLEL_STEPS` / `BN_BRAIN_MAX_CLIENT_STEPS` | | | Steps of one run at the same time (default 3, at most 8) / of one client (default 6, at most 64) |
| `BN_TEST_RUN_MAX_ACTIVE` / `BN_TEST_RUN_MAX_MICROCREDITS` | | | Workflow draft tests: active tests per client (default 2) and spend ceiling of one test (default 5,000,000) |
| `BN_TEMPORAL_DISPATCH_TIMEOUT_S` | | | API wait for a queue-dispatched result (default 120; 1–3600). On timeout the API answers 503 retryable; the workflow stays open and a retry with the same Idempotency-Key attaches to it |
| `BN_WORKER_MAX_ACTIVITIES` | | | Worker `max_concurrent_activities` and activity thread pool size (default 4; 1–64) |
| `BN_WORKER_MAX_WORKFLOW_TASKS` | | | Worker `max_concurrent_workflow_tasks` (default 8; 2–256) |
| `BN_WORKER_GRACEFUL_SHUTDOWN_S` | | | SIGTERM/SIGINT/SIGBREAK drain time for in-flight activities (default 30; keep below the container `stop_grace_period`) |
| `BN_WORKER_HEARTBEAT_S` / `BN_WORKER_HEARTBEAT_TIMEOUT_S` | | | Media activity heartbeat interval (default 2) and heartbeat timeout (default 30): a dead media worker is detected after the timeout and the activity retried on another worker |
| `BN_WORKER_STATUS_FILE` | | | Optional JSON status file per worker (state starting/polling/draining/stopped, pid, identity, queue, limits); also `--status-file` |
| `BN_MEDIA_SCRATCH_DIR` | | | Media worker scratch directory for `media_render_clip` output + manifests (default `<tmp>/bn-media-scratch`) |
| `BN_OBJECTSTORE_ENDPOINT` | | yes | S3-compatible endpoint `host:port` (development `127.0.0.1:3900`) |
| `BN_WATCHDOG_URL` | | yes | Watchdog status URL used by system health (development `http://127.0.0.1:8090/`) |
| `BN_WATCHDOG_STATE` | | | Watchdog SQLite state path (read-only for the API; gates W24 resume) |
| `BN_BACKUP_DIR` | | | Backup location the W27 Guardian checks. Unset = MISSING, so W27 holds (owner decision) |
| `BN_BACKUP_METRICS_DIR` | | | Folder with the records of the server's backup and restore scripts (`brain_nexus_backup.prom`, `brain_nexus_restore_drill.prom`), read by the page Backups. Unset: only `BN_BACKUP_DIR` is read; with neither the state is "not known". On a server the compose files set it and `BN_BACKUP_METRICS_HOST_DIR` names the folder on the host |
| `BN_BACKUP_AWAY_SEND` | | | `0` (default) or `1`: send encrypted copies to the destination that a person approved (`BACKUP_AWAY.md`). Without that approval nothing is sent, whatever is set here |
| `BN_BACKUP_AWAY_S3_FILE` | | | Path of a file outside the repository with the access to the approved store (`access_key_id=`, `secret_access_key=`). Only its path is a setting |
| `BN_AGE_PROGRAM` | | | Path of the program `age`, when it is not on the `PATH` |
| `BN_GUARDIAN_CHECK_MINUTES` | | | How often the core worker runs the Guardian checks (1..60, default 5). After three missed passes the pages say that the values are old |
| `BN_DESTINATION_CHECKS_ENABLED` | | | `0` (default) or `1`: open approved links every six hours. While it is off no link counts as checked, and **a post that carries a link waits** |
| `BN_ALERT_DELIVERY_ENABLED` | | | `0` (default) or `1`: send alerts to the receivers that a person switched on. The watchdog reads it from its own environment and then tells people too. Otherwise alerts are only shown in the application |
| `BN_ALERT_<NAME>` | S | per receiver | Key, chat or address of one alert receiver. The page Alert receivers holds only the name. Loaded by the API, the core worker and the watchdog. A watchdog on another computer has a file of its own |
| `BN_RESEARCH_COLLECTION` | | | `1`: approved websites are read, by the research worker alone. API and core worker only learn that it is on. `0` as shipped |
| `BN_RESEARCH_QUEUE` / `BN_RESEARCH_WORKER_ENABLED` | | | Task queue of the research worker (default `proto-research`), and its own switch. Set by `compose.research.yml` and `./dev.sh` from the value above |
| `BN_CONNECTOR_EGRESS_ENABLED` / `BN_CONNECTOR_EGRESS_CONFIG` | | | The way out to approved addresses (research worker only), and the file with the addresses of the page Knowledge Sources. Without the file none is allowed there |
| `BN_WATCH_WORKER_GENERATION` / `BN_WATCH_WORKER_PUBLISHER` | | | `1`: the Guardian says so when this worker stands still. Set by the compose files from the worker's own switch; gives no right |
| `BN_PUBLIC_ORIGIN` | | | Address of this application (`https://...`), put in front of the page named in an alert |
| `BN_MAX_RUNNING_RUNS` | | | Automation runs at work at once, for all clients (default 8) |
| `BN_RESERVED_URGENT_RUNS` | | | Of these, places that only urgent runs use (default 2) |
| `BN_HOLD_LOW_PRIORITY_MEMORY_PERCENT` | | | From this memory use on, work that can wait is not started (default 95; 0 = never) |
| `BN_SANDBOX_STATE_FILE` | | | Older sandbox process-state JSON (development). Studio requests and repeat protection are in the database since migration 0062 |
| `BN_MEDIA_STORE_DIR` | | | Local content-addressed media store for rendered/uploaded assets (development). Unset means the asset and render routes return 503; `./dev.sh backend` sets `.local/media` unless the variable is given |
| `BN_PRODUCTION_RUNS_DIR` | | | Artifacts of production runs (media, manifests). Unset means `<tmp>/brain_nexus_production`, which is not durable; `./dev.sh` sets `.local/production-runs` for the API, the core worker and the tools, and `./dev.sh sandbox backup` archives it with the media store |
| `BN_PROTO_SYNTHETIC_CAP` | | | Synthetic mock credit allowance (not money) |
| `BN_PROTO_REGULATED_PROPERTIES` | | | JSON list of regulated property slugs (ADR-0020, proposed) |
| `BN_PROTO_DEV_TOKENS` | S | refused | Development/test bearer-token table (JSON). Generated by `./dev.sh`; never in staging/production |
| `BN_LIVE_PUBLISHING` | | | Must be unset or false everywhere (Production HOLD) |
| `BN_CONFIG_FILES` | | | `0` disables the root `.env` and `.local/provider.env` (test harness and CI) |
| `BN_COMPOSE_ENV_FILE` | | refused | Path of a compose env file (throwaway test cluster, or a non-default dev file) |
| `BN_TEST_PG_DISPOSABLE` | | refused | `1` only on a throwaway test cluster (destructive test setup) |

### Production hardening (Mission 39 lane I; sandbox, pre-T00)

Checked by `./dev.sh config check` (`hardening` section; any refusal = invalid, exit 1). Names and states only.

| Variable | S | Deployed | Meaning |
|---|---|---|---|
| `BN_TEMPORAL_TLS_CA_FILE` | | production | PEM CA of the Temporal frontend certificate. Path only (secret manager writes the file, e.g. `/run/brain-nexus/temporal-tls/ca.crt`). Used by the API-side client **and** the workers (`config/temporal_tls.py`) |
| `BN_TEMPORAL_TLS_CERT_FILE` | | production | PEM client certificate of this process (one identity per service) |
| `BN_TEMPORAL_TLS_KEY_FILE` | | production | PEM private key; must not be group/world readable (POSIX). All three files or none, everywhere; production requires them; staging/production check that each file exists and holds the expected PEM block. `vault:` values are refused (no vault client: the secret manager materialises files) |
| `BN_TEMPORAL_TLS_SERVER_NAME` | | | Name verified in the frontend certificate (DNS name; no scheme/port/wildcard) |
| `BN_METRICS_ENABLED` | | | `/metrics` on the backend: default `1` in development/test, `0` in staging/production |
| `BN_METRICS_TOKEN` | S | when metrics on | Bearer token for the backend `/metrics` (≥ 32 chars; app secrets file). Staging/production refuse enabled metrics without it. Worker health ports serve `/metrics` unauthenticated on internal networks only |
| `BN_METRICS_QUEUE_DEPTH` / `BN_METRICS_MEDIA_JOBS` / `BN_METRICS_CACHE_S` | | | Collectors on/off (default on) and their cache (default 30 s, 5–600) |
| `BN_TOMBSTONE_LEDGER_PATH` | | production | Local HMAC-chained tombstone ledger outside the DB backup set (Mission 38 lane I). Production refuses its absence |
| `BN_TOMBSTONE_OFFHOST_BACKEND` | | production | Off-host ledger copy: `off` (default), `dir` (development/tests; a mount of another host in a deployment) or `s3`. Production refuses `off` |
| `BN_TOMBSTONE_OFFHOST_DIR` | | | Directory of the `dir` backend (development: `.local/tombstone-offhost`) |
| `BN_TOMBSTONE_OFFHOST_PREFIX` / `BN_TOMBSTONE_OFFHOST_EXPORT_ON_WRITE` / `BN_TOMBSTONE_OFFHOST_MIN_RECORDS` | | | Key prefix (default `tombstones`); export right after each revocation (default `1`); records a restore must find off-host (independent count, default 0) |
| `BN_TOMBSTONE_S3_ENDPOINT` | | s3 | S3-compatible endpoint (`https://`; plain http only on loopback, and never in staging/production) |
| `BN_TOMBSTONE_S3_BUCKET` / `BN_TOMBSTONE_S3_REGION` | | s3 | Bucket (enable object lock / versioning: WORM) and region |
| `BN_TOMBSTONE_S3_ACCESS_KEY_ID` | S | s3 | Write-once credential of the ledger bucket (secret manager only) |
| `BN_TOMBSTONE_S3_SECRET_ACCESS_KEY` | S | s3 | Its secret (secret manager only) |
| `BN_MEDIA_ACCESS_SIGNING_KEY` | S | yes | Signs the short-lived links to protected media (≥ 32 characters; app secrets file). Staging/production refuse its absence here, and the API answers 503 for protected media without it |
| `BN_LOG_FORMAT` / `BN_LOG_LEVEL` | | | `json` (default) or `text`; level (default `INFO`). API **and** workers (`worker_main run`, Mission 39) use the same JSON formatter and redaction |

Provider credentials are reported as present/absent with their real-execution state ("present-or-disabled": a provider
whose real execution is enabled must have its credential; production refuses real execution while on HOLD):
`OPENAI_API_KEY`, `HEYGEN_API_KEY`, `ELEVENLABS_API_KEY`, `GOOGLE_CLIENT_ID` + `GOOGLE_CLIENT_SECRET` (YouTube).

### Provider gateway and OpenAI

| Variable | S | Deployed | Meaning |
|---|---|---|---|
| `OPENAI_API_KEY` | S | when approved | OpenAI key. Read only by the adapter, at construction, after every gateway gate passes. |
| `HEYGEN_API_KEY` | S | when approved | HeyGen API key (P06 SCOPE_AFTER_APPROVAL). Read only by the HeyGen adapter by reference (`SecretRef`), after every gateway gate passes; the human-only free catalog reads also use it. Never sent to the frontend. |
| `HEYGEN_WEBHOOK_SECRET` | S | when a public HTTPS ingress exists | HeyGen webhook signing secret (HMAC-SHA256 of the raw body). Read only by the webhook verifier. |
| `BN_CALLBACK_KEY_<NAME>` | S | API only | Key of one reporting source (a website or shop that reports clicks and results; PROPOSED, Mission 45), at least 32 characters. The page records only its name. Absent means every report of that source is refused. Every worker refuses to start with one, so never put it into `app.env` or `backend.config.env`. The proxy publishes no webhook path today. |
| `GOOGLE_CLIENT_ID` | S | when approved | Google OAuth Web client id (YouTube). Read on demand by the YouTube connection store; never returned by any route. See `docs/sandbox/YOUTUBE_INTEGRATION.md`. |
| `GOOGLE_CLIENT_SECRET` | S | when approved | Google OAuth Web client secret. Read only for the token exchange/refresh. Absent means YouTube readiness `NOT_READY`. |
| `YOUTUBE_API_KEY` | S | when approved | YouTube Data API key (public read calls only). Presence is reported by readiness; uploads always use OAuth. |
| `BN_IDP_PEOPLE_URL` | | | Set by `compose.idp.yml` for the API alone: the inner https address on which it makes and changes the accounts of people at the sign-in service (ADR-0086, PROPOSED). Without it accounts are made elsewhere and the pages say so |
| `BN_IDP_PEOPLE_SECRET` | S | with the address | Secret of the API's own account at the sign-in service (32 or more characters; file `BN_IDP_PEOPLE_SECRETS_FILE`, the same value in `idp.env`). Refused when missing or short. No worker gets it |
| `BN_YOUTUBE_TOKEN_KEY` | S | when approved | 64 hex characters (32-byte AES-256-GCM key) encrypting stored refresh/access tokens (`platform_token_vault`). Refused in worker env, except in the publisher worker. |
| `BN_YOUTUBE_TOKEN_KEY_ID` | | | Identifier stored with each ciphertext (key rotation). |
| `GOOGLE_PROJECT_ID` | | | Google Cloud project id (non-secret; readiness and audit). |
| `GOOGLE_REDIRECT_URI` | | | OAuth redirect URI registered on the Web client; always allowlisted, exact match. |
| `BN_YOUTUBE_REDIRECT_URIS` | | | Additional allowlisted redirect URIs, comma-separated, exact match. |
| `BN_YOUTUBE_REAL_TRANSPORT` | | | `0` (default). `1` permits the real Google transport only together with `BN_PROVIDER_REAL_ENABLED=1`, outside tests. Live publishing stays HELD by the gate regardless. |
| `BN_YOUTUBE_CONNECT_ENABLED` | | API only | `0` (default). `1` lets a person connect a real YouTube channel, in staging and production only (PROPOSED). The API can then reach four Google addresses: exchange, renew and end a grant, and ask which channel it belongs to. Publishing, reading results and paid providers stay off. Set by `compose.youtube-connect.yml`; every worker refuses to start with it. |
| `BN_YOUTUBE_PUBLISH_ENABLED` | | API, publisher worker | `0` (default). `1` lets the publisher worker upload to YouTube what people released for exactly this server, channel and video, and read the figures of connected channels; staging and production only (PROPOSED ADR-0083). It opens nothing by itself: the signed build, T19, T47, the private trial, a GO or a standing permission are asked before every upload. The API only shows what is missing. Set by `compose.youtube-publish.yml`; every other worker refuses to start with it. See `handover/PUBLISHING_ACTIVATION_GUIDE.md`. |
| `BN_TELEGRAM_CONNECT_ENABLED` | | API only | `0` (default). `1` lets a person connect a Telegram channel through a bot, in staging and production only (PROPOSED). The platform stays closed until a Super Admin opens it. Set by `compose.youtube-connect.yml`. |
| `BN_TELEGRAM_PUBLISH_ENABLED` | | API, publisher worker | `0` (default). `1` lets the publisher worker post to a connected Telegram channel what people released for exactly that channel (PROPOSED). Needs the connect switch, and the firewall of the upload program opened for `telegram`. The gates are those of YouTube. Set by `compose.youtube-publish.yml`; every other worker refuses to start with it. |
| `BN_FACEBOOK_CONNECT_ENABLED` | | API only | `0` (default). The same for a Facebook Page. Needs `BN_FACEBOOK_REDIRECT_URIS` and an app at Meta. |
| `BN_FACEBOOK_PUBLISH_ENABLED` | | API, publisher worker | `0` (default). The same for posts and videos on a connected Facebook Page. Needs the connect switch, the firewall opened for `facebook`, and the permissions that Meta grants after its App Review. |
| `BN_FACEBOOK_REDIRECT_URIS` | | API only | Return addresses for the sign-in at Facebook, comma-separated, exact match; on a server `https://<host>/oauth/facebook/callback`. |
| `META_APP_ID` | | | App ID of the app at Meta. Normally entered in the application (Guardian, Providers), not here. |
| `META_APP_SECRET` | yes | | App secret of the same app. Normally entered in the application, where it is kept encrypted; a value here comes from the secret store. |
| `BN_PUBLISHER_SEND_EVERY_S` | | | How often the publisher worker looks for videos whose time has come (default 30 seconds, at least 5). Only with the switch above. |
| `BN_PUBLISHER_FIGURES_EVERY_S` | | | How often it reads the figures of connected channels (default 21600 seconds, at least 600). Only with the switch above. |
| `BN_YOUTUBE_UPLOAD_CHUNK_BYTES` | | | Resumable upload chunk size, a multiple of 262144 (default 8388608). |
| `BN_YOUTUBE_DAILY_UNITS` | | | Project-wide daily Data API unit budget enforced locally (default 10000). |
| `BN_YOUTUBE_DAILY_UPLOADS` | | | Project-wide daily `videos.insert` budget enforced locally (default 100). |
| `ELEVENLABS_API_KEY` | S | when approved | ElevenLabs API key (P07 SCOPE_AFTER_APPROVAL). Read only by the ElevenLabs adapter by reference (`SecretRef`), after every gateway gate passes. Its presence never enables paid execution. The Avatar & Voice Studio also reads the free lists with it (voices, models, credits, public Voice Library), only in development and only while a Super Admin has switched reading on (PROPOSED ADR-0074). Before paid speech somebody has to read the account once (`./dev.sh activate-benchmark --read-accounts` or the studio): without a known credit balance every real speech order is refused. See `docs/sandbox/ELEVENLABS_INTEGRATION.md`. |
| `ELEVENLABS_VOICE_ID_EN` | N | optional | English narration voice id (non-secret). No default. Start value only: a preference set in the Avatar & Voice Studio wins, no edit of `.env` is needed to change a voice. Every voice still needs a recorded voice consent. |
| `ELEVENLABS_VOICE_ID_HI` | N | optional | Hindi narration voice id (non-secret). No default. Start value only, as above. Without a voice for the language, a real piece with speech is not made. |
| `ELEVENLABS_MODEL_ID` | N | optional | TTS model id. Default `eleven_multilingual_v2` (10,000-character documented request limit; `en` and `hi` listed). Start value only: the model is a preference in the studio (named or automatic). |
| `BN_PROVIDER_REAL_ENABLED` | | | `0` (default). Production refuses anything else, except in the generation worker (PROPOSED ADR-0076, ADR-0078). Changing it alone never spends. |
| `BN_PROVIDER_CONFIG` | | | Model routes and owner-verified rates, non-secret JSON (default `.local/providers.json`; template `apps/backend/config/providers.example.json`) |
| `BN_PROVIDER_GATEWAY_CONFIG` | | | Gateway policy and registry-decision overrides, non-secret JSON (default `.local/provider_gateway.json`) |

The gateway also requires all of the following. None of them is configuration:
- the registry decision `APPROVED`;
- an independently approved `spend_limits` row with staged limits and `purpose='staging_evaluation'`;
- the W29 staged-usage mode;
- a named human GO.

### RC4 gap closure (Mission 39 lane J; sandbox, pre-T00)

Details: `docs/sandbox/RC4_GAPS_M39.md`.

| Variable | Secret | Required | Meaning |
|---|---|---|---|
| `BN_INVITE_CLIENT_STARTS_PER_WINDOW` | | | Client-wide limit on invitation accept/start calls per 15-minute window, 5-1000 (default 60). Over the limit the start is refused with 429 `INVITE_START_RATE_LIMITED`; refused starts are not recorded. |
| `BN_SCHEDULE_RECONCILE_TENANTS` | | | Comma list of client ids that every Temporal Schedule drift reconcile pass covers, in addition to the clients discovered from `bn-auto-*` schedule ids (default empty). Invalid ids are ignored. |
| `BN_PLATFORM_OPERATOR_TENANT` | | | The operator tenant whose human `platform_admin` members may use the audited cross-client publishing reads and safety actions (default `platform-operator`; existing variable, also used by client administration). |

### WhatsApp experimental gateway (Mission 39 lane WA; EXPERIMENTAL / PROPOSED)

Unofficial WhatsApp clients violate WhatsApp's Terms. The default and fallback path is the RC4 manual admin work
order. The gateway is refused in staging and production (backend and gateway both). Details and the (not executed)
live test procedure: `docs/sandbox/WHATSAPP_GATEWAY.md`.

| Variable | Secret | Required | Meaning |
|---|---|---|---|
| `BN_WA_GATEWAY_SECRET` | S | gateway only | Shared HMAC-SHA256 service secret (at least 32 characters) for backend → gateway calls. Read on demand; never logged or returned. |
| `BN_WA_SESSION_KEY` | S | gateway only | 64 hex characters (AES-256-GCM key) sealing every stored WhatsApp session file. Gateway process only. |
| `BN_MANUAL_RELEASE_ENABLED` | | | `0` (default). `1` opens the release by hand of single WhatsApp updates and private YouTube uploads, in staging and production only (PROPOSED ADR-0075). Do not set it before a named independent reviewer has accepted the ADR. |
| `BN_WHATSAPP_GATEWAY_ENABLED` | | | `0` (default). `1` permits the real gateway transport and real engines only together with `BN_PROVIDER_REAL_ENABLED=1`, outside tests, in development/sandbox. |
| `BN_WA_GATEWAY_URL` | | | Gateway base URL; loopback hosts only (default `http://127.0.0.1:47811`). |
| `BN_WA_GATEWAY_PORT` | | | Gateway listen port on 127.0.0.1 (default 47811). |
| `BN_WA_LEASE_TTL_S` | | | Publishing lease TTL in seconds, 30-3600 (default 120). |
| `BN_WA_ENGINE_MODE` | | | Gateway engines: `fake` (default, in-memory) or `real` (requires both flags above). |
| `BN_WA_ENGINES` | | | Comma list of enabled engines (default `baileys,wwebjs`). |
| `BN_WA_DATA_DIR` | | | Gateway data directory for sealed sessions and state (default `.local/whatsapp-gateway`, gitignored). |
| `BN_WA_MAX_BROWSERS` | | | whatsapp-web.js concurrent browsers, 1-8 (default 2). |
| `BN_WA_CHROME_PATH` | | | Operator-installed Chromium/Chrome for whatsapp-web.js; the install never downloads a browser. |

### External tracing (refused; FM-7)

| Variable | S | Meaning |
|---|---|---|
| `LANGSMITH_TRACING`, `LANGSMITH_TRACING_V2`, `LANGCHAIN_TRACING_V2`, `LANGCHAIN_TRACING` | | Must be unset or false in **every** environment: a truthy value stops startup (`config.settings.refuse_external_tracing`). Tracing would send prompts/state to an external service. The deploy compose pins them to `false`. |
| `LANGSMITH_API_KEY`, `LANGCHAIN_API_KEY` | S | Must not be present at all (startup refuses; the name is reported, never the value). |

### Deployment templates (staging and production; FM-7)

Ordinary configuration needs no source change. Everything is injected from files outside the repository:

| Template (committed, no values) | Real file (outside the repo) | Holds |
|---|---|---|
| `infra/deploy/deploy.env.example` / `deploy.production.env.example` | `/etc/brain-nexus/deploy.env` | Compose variables: image digests, addresses, file paths |
| `infra/deploy/backend.config.env.example` | `BN_BACKEND_CONFIG_FILE` | Non-secret backend settings: `BN_OIDC_*`, `BN_AUTH_*`, `BN_BACKUP_DIR`, `BN_PROTO_REGULATED_PROPERTIES` |
| `infra/deploy/secrets/app.env.example` | `BN_APP_SECRETS_FILE` | `BN_PROTO_APP_PASSWORD`, `BN_PROTO_AUDIT_HMAC_KEY`, `BN_PROTO_AUDIT_KEY_ID`, `BN_MEDIA_ACCESS_SIGNING_KEY`, the OIDC client secret named by `BN_OIDC_CLIENT_SECRET_REF`, the off-host ledger and media store keys, after the gate the provider keys (list: `handover/PRODUCTION_ENVIRONMENT_CHECKLIST.md`). The workers load it too, but `compose.workers.yml` withholds the ledger, Cloudinary, provider and sign-in secrets from them |
| `infra/deploy/secrets/web.env.example` | `BN_WEB_SECRETS_FILE` | `BN_WEB_KEYBOX_SECRET`: the API alone |
| `infra/deploy/secrets/migration.env.example` | `BN_MIGRATION_SECRETS_FILE` | `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB` (migration job only) |
| `infra/deploy/secrets/frontend.env.example` | `BN_FRONTEND_SECRETS_FILE` | none today (`BN_SANDBOX_API_TOKEN` must stay empty: refused by the production image, K-S1) |
| `infra/deploy/secrets/db-server.env.example`, `temporal.env.example` | bundled profiles only | server bootstrap / persistence settings |

The compose `environment:` block always wins over these files (addresses, `BN_PROVIDER_REAL_ENABLED=0`, tracing off).
Staging/production also refuse an MFA policy (`BN_OIDC_MFA_PRIVILEGED_ROLES`) that drops any default privileged role
(`account_owner`, `approver`, `billing_approver`, `sandbox_approver`, `tenant_admin`); the list may only grow.
Validate both templates: `./dev.sh deploy check` (= `tools/ci/deploy_check.sh`).

### Watchdog (independent process)

| Variable | S | Meaning |
|---|---|---|
| `BN_WATCHDOG_PROBE_HOSTS` | | Comma list of internal host names the watchdog may probe besides loopback (deployment: `backend,frontend`) |
| `BN_WATCHDOG_PORT` | | Local status port used by `./dev.sh` (default 8090). The container uses `--host 0.0.0.0 --port 8090` on the private network. |

### Frontend (Next.js; server-side unless `NEXT_PUBLIC_`)

| Variable | S | Meaning |
|---|---|---|
| `BN_SANDBOX_API_BASE` | | Backend base URL for the BFF (loopback, or an allow-listed internal host) |
| `BN_SANDBOX_API_ALLOWED_HOSTS` | | Comma list of internal backend host names the BFF may call (deployment: `backend`) |
| `BN_TRUST_PROXY_CLIENT_ADDRESS` | | `1` only where nothing but the TLS proxy reaches this server (deployment): the last `X-Forwarded-For` entry is passed to the backend's rate limit. Default: nothing is passed on |
| `BN_SANDBOX_API_TOKEN` | S | Backend bearer token. **Server-only**, never `NEXT_PUBLIC_*`, never sent to the browser. |
| `BN_API_MODE` | | `connected-sandbox` or offline mock |
| `NEXT_PUBLIC_BN_API_MODE` | | Public mode flag (inlined into the bundle; never a secret) |
| `NEXT_PUBLIC_BN_API_BASE` | | Public base for `live-local` mode (loopback only; never a secret) |
| `BN_PROTO_NAMED_APPROVER` | | Named human approver display (PENDING H0) |
| `BN_NEXT_DIST_DIR` | | Alternative build directory (tests build into `.next-test`) |
| `BN_NEXT_OUTPUT` | | `standalone` in container builds only |

**Rule:** a `NEXT_PUBLIC_*` name must never contain KEY, TOKEN, SECRET, PASSWORD, PRIVATE or CREDENTIAL. `tools/ci/secret_scan.py` enforces this.

### Local development only (`./dev.sh`)

| Variable | S | Meaning |
|---|---|---|
| `BN_BACKEND_PORT` | | Backend port (default 8000) |
| `BN_FRONTEND_PORT` | | Frontend port (default 3100) |
| `BN_CI_PG_PORT` | | Port of the throwaway test Postgres (default 55432) |
| `BN_CI_TEMPORAL_PORT` | | Port of the throwaway test Temporal (default 57233) |
| `BN_SANDBOX_APP_PASSWORD`, `BN_SANDBOX_AUDIT_KEY`, `BN_SANDBOX_AUDIT_KEY_ID`, `BN_SANDBOX_TOKEN`, `BN_SANDBOX_APPROVER_TOKEN` | S | Generated once into `.local/sandbox.env` by `./dev.sh sandbox init`. `./dev.sh` maps them to the `BN_PROTO_*` names at runtime. Never printed. |

## 4. Secure API key setup (development)

```bash
cp .env.example .env                      # once; .env is git-ignored
git check-ignore -v .env                  # must report .gitignore:.env
```

1. Open `.env` **in an editor** and paste the key after `OPENAI_API_KEY=`. Do not use `echo`, `export` or `set` with the key (shell history). Do not `cat` the file, do not paste the key into chat, and never commit it.
2. Keep `BN_PROVIDER_REAL_ENABLED=0`.
3. Verify presence without printing the key and without any API request:

   ```bash
   ./dev.sh config check                     # "provider": {"credential": "present", "credential_source": "runtime"|"root .env", ...}
   apps/backend/.venv/Scripts/python.exe apps/backend/scripts/provider_smoke.py --dry-run   # network_calls: 0
   ```

4. **Rotation:** replace the value in `.env` (development) or in the secret manager (staging/production) and restart the process. No code change is needed. Revoke the old key at the provider.
5. **Migration:** an existing `.local/provider.env` keeps working as a lower-precedence legacy source. Move the key into the root `.env`, then delete the old file yourself. Tooling never overwrites or prints an existing credential.

**Staging and production:** inject `OPENAI_API_KEY` from the secret manager into the backend's `env_file` (`BN_APP_SECRETS_FILE`), never into the frontend. The value stays unused until every gateway gate passes.
