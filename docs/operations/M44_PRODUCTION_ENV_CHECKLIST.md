# Production environment checklist (M44)

2026-12-26. For the person who fills the files on the server; the steps are in `M44_DEPLOY_RUNBOOK.md`. **Production is on HOLD,
real provider calls and publishing are OFF.** Names only: values go from the secret manager into the files, never into Git, chat or mail.

| Short name | File on the server | Holds |
|---|---|---|
| `deploy` | `/etc/brain-nexus/deploy.env` (with the topology lines appended) | addresses, images, paths; no secret |
| `config` | `/etc/brain-nexus/backend.config.env` | backend settings; no secret |
| `app` | `/etc/brain-nexus/secrets/app.env` | API secrets |
| `migration`, `db-server` | `/etc/brain-nexus/secrets/migration.env`, `db-server.env` | database owner |
| `temporal` | `/etc/brain-nexus/secrets/temporal.env` | workflow server database login |
| `frontend` | `/etc/brain-nexus/secrets/frontend.env` | must exist; stays empty |
| `publisher`, `media` | `/etc/brain-nexus/secrets/publisher.env`, `media.env` | only with their optional overlays |

Secret files: mode 0600. Status: **R** required, **O** optional, **OFF** must stay off or empty.
If a value has a default, the last column names it. Commands in "Who / how" create a new value; run them on the server, once per name and per environment.

## 1. Existing provider credentials

The owner keeps the existing keys (no rotation). None is needed to install, and none is used by production today: real provider calls are off.

| Name | File | Status | Who / how | Shape | If missing |
|---|---|---|---|---|---|
| `OPENAI_API_KEY` | app | O | owner, existing | provider key | no real text or image, also after the gate |
| `ELEVENLABS_API_KEY` | app | O | owner, existing | provider key | no real voice, also after the gate |
| `HEYGEN_API_KEY` | app | O | owner, existing | provider key | no real presenter clip, also after the gate |
| `HEYGEN_WEBHOOK_SECRET` | app | O | owner, existing | secret text from HeyGen | HeyGen notices are refused; clips are polled |
| `CLOUDINARY_CLOUD_NAME`, `CLOUDINARY_API_KEY`, `CLOUDINARY_API_SECRET` | app; with `compose.media-egress.yml` in `media` instead, never both | O | owner; an environment of its own for this server | cloud name, digits, secret | the local media volume is used (group 6) |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | app | O | owner, existing web client | `….apps.googleusercontent.com`, client secret | YouTube cannot be connected (group 7) |
| `YOUTUBE_API_KEY` | app | O | owner, existing | Google API key | nothing today: no server function depends on it |

**Not carried over from the development `.env`** (the file itself is never read on a server):

| Name in `.env` | Why |
|---|---|
| `BN_ENV` | development value; the deployment sets it from `BN_DEPLOY_ENV` |
| `BN_PROVIDER_REAL_ENABLED` | production refuses to start with any value but 0; compose sets 0 |
| `BN_PROVIDER_CONFIG` | path on the laptop; no such file is mounted on the server |
| `GOOGLE_REDIRECT_URI` | loopback address; needs the new https value (group 7) |
| `BN_YOUTUBE_TOKEN_KEY` | make a new one for production; never in `app`, the core worker then refuses to start |
| `ELEVENLABS_VOICE_ID_EN`, `ELEVENLABS_VOICE_ID_HI`, `ELEVENLABS_MODEL_ID` | not refused, but read by the generation worker, which runs only on a development computer |

Also refused on a server, whatever their value: `BN_PROTO_DEV_TOKENS`, `BN_TEST_PG_DISPOSABLE`, `BN_COMPOSE_ENV_FILE`,
`BN_SANDBOX_RESET_CONFIRMED`. Do not copy `LANGSMITH_API_KEY` or `LANGCHAIN_API_KEY`: external tracing is refused.

## 2. New production-only secrets

| Name | File | Status | Who / how | Shape | If missing |
|---|---|---|---|---|---|
| `BN_PROTO_APP_PASSWORD` | app | R | `openssl rand -hex 32` | 64 hex | API and workers refuse to start |
| `BN_PROTO_AUDIT_HMAC_KEY` | app | R | `openssl rand -hex 32` | hex, at least 64 characters | refuse to start |
| `BN_PROTO_AUDIT_KEY_ID` | app | R | installer chooses | short name, not `dev-…` | refuse to start |
| `BN_MEDIA_ACCESS_SIGNING_KEY` | app | R | `openssl rand -hex 32` | at least 32 characters | configuration check refuses; no protected media opens |
| `BN_IDP_CLIENT_SECRET_VALUE` | app | R for a confidential client | sign-in provider | client secret | nobody can sign in |
| `BN_METRICS_TOKEN` | app, and the file named by `BN_METRICS_TOKEN_FILE` in `monitoring.env` | R if `BN_METRICS_ENABLED=1` | `openssl rand -hex 32` | at least 32 characters | no metrics |
| `BN_TOMBSTONE_S3_ACCESS_KEY_ID`, `BN_TOMBSTONE_S3_SECRET_ACCESS_KEY` | app | R | storage provider; key for the ledger bucket only, no delete right | key pair | configuration check refuses production |
| `BN_MEDIA_S3_ACCESS_KEY_ID`, `BN_MEDIA_S3_SECRET_ACCESS_KEY` | app | O | storage provider | key pair | needed only with `BN_MEDIA_STORE_BACKEND=s3` |
| `POSTGRES_PASSWORD` | db-server, migration (same value) | R | `openssl rand -hex 32` | 64 hex | database does not start; no migration |
| `POSTGRES_PWD` | temporal | R | `openssl rand -hex 32` | 64 hex | workflow server does not start |
| `BN_YOUTUBE_TOKEN_KEY` | publisher | O | `openssl rand -hex 32` | exactly 64 hex | no YouTube grant can be stored; losing it later means connecting every channel again |
| `BN_SANDBOX_API_TOKEN`, `BN_SANDBOX_API_PRINCIPALS`, `BN_PROTO_DEV_TOKENS` | frontend | OFF | nobody | empty or absent | correct; with a value the frontend stops (exit 78) |

Backup keys are files, not settings: `backup.env`, `rclone.conf` and the public `age1…` recipient (names in `infra/deploy/backup/backup.env.example`).
Monitoring names are in `infra/deploy/monitoring/monitoring.env.example`.

## 3. Domain and URLs

| Name | File | Status | Who / how | Shape | If missing |
|---|---|---|---|---|---|
| `BN_DEPLOY_ENV` | deploy | R | installer | `production` | compose stops |
| `BN_PUBLIC_HOST` | deploy | R | owner | `console.example.com`, no `https://` | no certificate, no site |
| `BN_ACME_EMAIL` | deploy | R | owner | e-mail address | proxy does not start |
| `BN_INGRESS_BIND_ADDR` | deploy | O | installer | server address | `0.0.0.0` |
| `BN_CADDY_IMAGE` | deploy | R | approved release | `name@sha256:…` | proxy does not start |
| `BN_CADDYFILE`, `BN_CADDY_DATA_DIR`, `BN_CADDY_CONFIG_DIR`, `BN_CADDY_LOG_DIR` | deploy | R | template paths | absolute paths | proxy does not start |
| `BN_FRONTEND_HOST_PORT` | deploy | O | template | port | `3000` |
| `BN_FRONTEND_IMAGE`, `BN_BACKEND_IMAGE` | deploy | R | release workflow | `registry/name@sha256:…` | compose stops |
| `BN_AUTH_ALLOWED_ORIGINS` | config | O | from the domain | `["https://<host>"]` | taken from `BN_OIDC_REDIRECT_ALLOWLIST` |
| `BN_BACKEND_CONFIG_FILE`, `BN_APP_SECRETS_FILE`, `BN_MIGRATION_SECRETS_FILE`, `BN_FRONTEND_SECRETS_FILE`, `BN_DB_SERVER_SECRETS_FILE`, `BN_TEMPORAL_SECRETS_FILE` | deploy | R | template | paths of the files above | compose stops |

Addresses to register elsewhere (`<host>` = `BN_PUBLIC_HOST`):

| Where | Address |
|---|---|
| Sign-in provider, callback | `https://<host>/auth/callback` |
| Google OAuth web client, redirect | `https://<host>/oauth/youtube/callback` |
| HeyGen webhook | none today: the backend has `/sandbox/v1/webhooks/heygen/{tenant_id}`, but the proxy publishes no webhook path. Clips are polled |
| OpenAI, ElevenLabs, Cloudinary | none; the code has no callback for them |

## 4. Authentication

| Name | File | Status | Who / how | Shape | If missing |
|---|---|---|---|---|---|
| `BN_OIDC_ISSUER` | config | R | sign-in provider | https address, exactly as in its tokens | nobody can sign in |
| `BN_OIDC_CLIENT_ID` | config | R | sign-in provider | text | configuration refused |
| `BN_OIDC_API_AUDIENCE` | config | O | sign-in provider | text | access tokens are refused; browser sign-in works with the client ID |
| `BN_OIDC_DISCOVERY` | config | R, or the next row | installer | `true` | configuration refused unless the addresses are given |
| `BN_OIDC_AUTHORIZATION_ENDPOINT`, `BN_OIDC_TOKEN_ENDPOINT`, `BN_OIDC_JWKS_URI`, `BN_OIDC_END_SESSION_ENDPOINT` | config | O | sign-in provider | https, on the issuer's own host | discovery is used |
| `BN_OIDC_REDIRECT_ALLOWLIST` | config | R | from the domain | `["https://<host>/auth/callback"]` | configuration refused |
| `BN_OIDC_POST_LOGOUT_REDIRECT_ALLOWLIST` | config | O | from the domain | JSON list of https addresses | no return after provider sign-out |
| `BN_OIDC_CLIENT_SECRET_REF` | config | R for a confidential client | installer | the name `BN_IDP_CLIENT_SECRET_VALUE` | nobody can sign in |
| `BN_OIDC_SCOPES` | config | R for e-mail invitations | installer | `["openid","email"]` | only `openid`: an e-mail invitation cannot be matched |
| `BN_OIDC_ALLOWED_ALGS` | config | O | sign-in provider | JSON list | `["RS256"]` |
| `BN_OIDC_ROLE_CLAIM` | config | R | sign-in provider | claim name, e.g. `groups` | configuration refused |
| `BN_OIDC_ROLE_MAP`, `BN_OIDC_CLIENT_ROLE_MAP` | config | O | owner decides the groups | JSON: group → list of roles | roles come only from the application |
| `BN_OIDC_MFA_AMR_VALUES`, `BN_OIDC_MFA_ACR_VALUES` | config | O | sign-in provider | JSON lists | `["mfa"]` and none; a provider that reports two-step sign-in differently locks out every privileged person |
| `BN_OIDC_MFA_PRIVILEGED_ROLES` | config | O | installer | JSON list; can only add roles | built-in list applies |
| `BN_AUTH_SESSION_IDLE_S`, `BN_AUTH_SESSION_ABSOLUTE_S` | config | O | owner | seconds | `900`, `28800` |
| `BN_AUTH_ADMIN_ASSIGNABLE_ROLES` | config | O | owner | JSON list | administrators cannot give `financial_reviewer`, `release_reviewer` or `release_human` |
| `BN_PLATFORM_OPERATOR_TENANT` | config | O | leave out | client id | `platform-operator` |

The first Super Admin is created once with `scripts/deploy_identity.py bootstrap-admin` (runbook), not with a setting or a password.

## 5. Database

| Name | File | Status | Who / how | Shape | If missing |
|---|---|---|---|---|---|
| `BN_PG_HOST` | deploy | R | template, or managed database | `postgres`; no loopback | compose stops |
| `BN_PG_PORT` | deploy | O | template | port | `5432` |
| `BN_DB_NAME`, `BN_DB_OWNER_ROLE`, `BN_DB_APP_ROLE` | deploy | R | template | lower-case names; two different roles | compose stops |
| `POSTGRES_USER`, `POSTGRES_DB` | db-server, migration | R | same as `BN_DB_OWNER_ROLE`, `BN_DB_NAME` | names | database or migration fails |
| `BN_PG_SSLMODE`, `BN_PG_CA_FILE`, `BN_PG_SSLROOTCERT` | deploy | R, all three | `infra/deploy/host/internal_certs.example.sh`, or the CA of a managed database | `verify-full`, two paths | the database server is not verified, the connection may be unencrypted |
| `BN_PG_TLS_DIR` | deploy | R with the bundled database | same script | path | compose stops |
| `BN_PG_MAX_CONNECTIONS` | deploy | O | template | number | `150` |
| `BN_PREMIGRATE_BACKUP_DIR` | deploy | R | installer | path of a fresh, checked dump | compose stops; without a dump the migration refuses |
| `BN_MIGRATION_LOCK_TIMEOUT` | deploy | O | template | time | `5s` |
| `BN_TOMBSTONE_OFFHOST_BACKEND` | config | R | installer | `s3` | configuration check refuses production |
| `BN_TOMBSTONE_S3_ENDPOINT`, `BN_TOMBSTONE_S3_BUCKET` | config | R | storage provider | https address, name | configuration check refuses |
| `BN_TOMBSTONE_S3_REGION` | config | O | storage provider | region | default of the code; wrong for many providers |
| `BN_TOMBSTONE_OFFHOST_PREFIX`, `BN_TOMBSTONE_OFFHOST_MIN_RECORDS` | config | O | leave out | folder name, number | built-in values |
| `BN_BACKUP_DIR` | config | OFF today | leave out | path inside the container | compose mounts no such folder; the backup check inside the application (W27) stays on hold, the server backup works without it |

## 6. Media storage

| Name | File | Status | Who / how | Shape | If missing |
|---|---|---|---|---|---|
| `BN_OBJECTSTORE_ENDPOINT` | deploy | R | storage provider | `host:443`; no loopback | compose stops |
| `BN_MEDIA_ARTIFACT_STORE_SCOPE` | config | only with `s3` or `cloudinary` | template | `media-artifacts` | workers refuse to start with the store keys |
| `BN_MEDIA_STORE_BACKEND` | config | OFF today | leave out | absent; later `s3` or `cloudinary` | correct: the local volume shared by API and workers. The workers have no route to an outside store |
| `BN_MEDIA_S3_ENDPOINT`, `BN_MEDIA_S3_BUCKET`, `BN_MEDIA_S3_REGION`, `BN_MEDIA_S3_PREFIX` | config | only with `s3` | storage provider | https address, names | the s3 store is refused |
| `BN_MEDIA_CLOUDINARY_CONFIG`, `BN_MEDIA_CLOUDINARY_INDEX_DIR` | config | OFF today | template | paths inside the container | correct: production cannot use Cloudinary while real calls are off |
| `BN_MEDIA_CLOUDINARY_CONFIG_FILE` | deploy | OFF today | owner verification step | path of the settings file | as above |
| `BN_MEDIA_SECRETS_FILE` | deploy | OFF today | installer | path of `media.env` | needed only with `compose.media-egress.yml`, which needs a named security review |

## 7. YouTube OAuth

| Name | File | Status | Who / how | Shape | If missing |
|---|---|---|---|---|---|
| `GOOGLE_PROJECT_ID` | config | O | Google Cloud console | project id | shown as not configured |
| `GOOGLE_REDIRECT_URI` | config | O | from the domain | exactly `https://<host>/oauth/youtube/callback`, same in the Google client | connecting is refused |
| `BN_YOUTUBE_REDIRECT_URIS` | config | O | leave out | more allowed addresses, comma-separated | only `GOOGLE_REDIRECT_URI` is allowed |
| `BN_YOUTUBE_TOKEN_KEY_ID` | config | O | installer | short name | `yt-token-k1` |
| `BN_YOUTUBE_DAILY_UNITS`, `BN_YOUTUBE_DAILY_UPLOADS` | config | O | quota page of the project | numbers | `10000`, `100` |
| `BN_YOUTUBE_REAL_TRANSPORT` | config | OFF | nobody | `0` or absent | correct; `1` changes nothing while real calls are off |
| `BN_PUBLISHER_SECRETS_FILE` | deploy | O | template | path of `publisher.env` | `/etc/brain-nexus/secrets/publisher.env` |

Credentials: groups 1 and 2. **No channel can be connected on production today**, and no file yet gives the token key to the API alone.

## 8. Workers

| Name | File | Status | Who / how | Shape | If missing |
|---|---|---|---|---|---|
| `BN_MEDIA_WORKER_IMAGE` | deploy | R | release workflow | `registry/name@sha256:…` | compose stops |
| `BN_TEMPORAL_TARGET`, `BN_TEMPORAL_NAMESPACE` | deploy | R | template | `temporal:7233`, name; no loopback | compose stops |
| `BN_TEMPORAL_SERVER_IMAGE`, `BN_TEMPORAL_ADMIN_TOOLS_IMAGE` | deploy | R with the bundled server | approved release | `name@sha256:…`, same version | compose stops |
| `BN_TEMPORAL_RETENTION` | deploy | R once, for the namespace | owner | hours, e.g. `720h` | the namespace is not created |
| `BN_TEMPORAL_HISTORY_SHARDS` | deploy | O | leave out | number; **can never change after the first start** | `512` |
| `BN_TEMPORAL_CPUS`, `BN_TEMPORAL_MEMORY` | deploy | O | leave out | number, size | `1.0`, `2g` |
| `DB`, `DB_PORT`, `POSTGRES_USER`, `POSTGRES_SEEDS` | temporal | R | template | `postgres12`, port, a login of its own, host | workflow server does not start |
| `BN_TEMPORAL_TLS_SERVER_NAME`, `BN_TEMPORAL_SERVER_TLS_DIR`, `BN_BACKEND_TLS_DIR`, `BN_WORKER_CORE_TLS_DIR`, `BN_WORKER_MEDIA_TLS_DIR` | deploy | R with `compose.workers-mtls.yml` | `host/internal_certs.example.sh` | name, paths | compose stops |
| `BN_WORKER_CORE_CPUS`, `BN_WORKER_CORE_MEMORY`, `BN_WORKER_CORE_MAX_ACTIVITIES` | deploy | O | template | number, size, number | `2.0`, `2g`, `4` |
| `BN_WORKER_MEDIA_CPUS`, `BN_WORKER_MEDIA_MEMORY`, `BN_WORKER_MEDIA_MAX_ACTIVITIES`, `BN_MEDIA_SCRATCH_SIZE` | deploy | O | template | number, size, number, size | `2.0`, `4g`, `1`, `1536m`; less memory ends renders |
| `BN_GENERATION_WORKER_ENABLED` | none | OFF | nobody | absent | correct: this worker refuses every server |
| `BN_METRICS_ENABLED` | config | O | installer | `1` with `BN_METRICS_TOKEN` | no metrics for monitoring |
| `BN_METRICS_QUEUE_DEPTH`, `BN_METRICS_MEDIA_JOBS`, `BN_METRICS_CACHE_S` | config | O | leave out | switches, seconds | built-in values |

## 9. Spending limits

Real limits are records in the database (provider approval, amount, end date, named people), **not settings**. No setting opens spending.

| Name | File | Status | Who / how | Shape | If missing |
|---|---|---|---|---|---|
| `BN_PROVIDER_REAL_ENABLED` | none; compose sets it | OFF | nobody | `0` | correct; anything else stops production |
| `BN_PROVIDER_CONFIG`, `BN_PROVIDER_GATEWAY_CONFIG` | none | OFF | nobody | absent | correct: no provider is configured |
| `BN_PROTO_SYNTHETIC_CAP` | config | O | leave out | number of practice credits, not money | `1000000` |
| `BN_BRAIN_MAX_PARALLEL_STEPS`, `BN_BRAIN_MAX_CLIENT_STEPS` | config | O | leave out | numbers | `3`, `6` steps at a time |

## 10. Publishing controls

| Name | File | Status | Who / how | Shape | If missing |
|---|---|---|---|---|---|
| `BN_LIVE_PUBLISHING` | none | OFF | nobody | absent | correct; any "on" value stops the start |
| `BN_PUBLISHER_WORKER_ENABLED` | deploy | OFF | template | `0` | correct |
| `BN_WORKER_PUBLISHER_CPUS`, `BN_WORKER_PUBLISHER_MEMORY`, `BN_WORKER_PUBLISHER_MAX_ACTIVITIES`, `BN_WORKER_PUBLISHER_TLS_DIR`, `BN_WORKER_PUBLISHER_TLS_CA_FILE`, `BN_WORKER_PUBLISHER_TLS_CERT_FILE`, `BN_WORKER_PUBLISHER_TLS_KEY_FILE` | deploy | O | template | sizes, paths | not used while that worker is off |
| `BN_MANUAL_RELEASE_ENABLED` | config | OFF until a named independent reviewer has accepted ADR-0075 | owner | `0`, later `1`; every single post still needs its reviewer (T47), its GO (T50) and the person who posts (T51) | no WhatsApp update can be released |
| `BN_APPROVAL_SIGNOFF_TTL_HOURS` | config | O | owner | hours | built-in limit |
| `BN_PROTO_REGULATED_PROPERTIES` | config | O | owner | JSON list of property names that need financial sign-off | built-in list applies |
| `BN_WHATSAPP_GATEWAY_ENABLED` | none | OFF | nobody | absent | correct: the unofficial gateway is refused on every server |

WhatsApp Channels need no password, key or connection: a channel administrator posts by hand and records the receipt.
