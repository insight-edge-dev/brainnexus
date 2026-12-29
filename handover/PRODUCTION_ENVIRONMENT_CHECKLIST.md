# Production environment checklist

> **You fill in one form only: [infra/deploy/server.env.example](../infra/deploy/server.env.example).** The installer writes every value into the right file and makes
> the internal secrets ([DEPLOYMENT_HANDOVER.md](../DEPLOYMENT_HANDOVER.md), section 4). This page explains each name and shows where it ends up.

2026-12-26. For the person who fills the files on the server; installation steps: `docs/operations/M44_DEPLOY_RUNBOOK.md`; templates of every file: `infra/deploy/`. **Production is on HOLD,
real provider calls and publishing are OFF.** Names only: values go from the secret manager into the files, never into Git, chat or mail.

| Short name | File on the server | Read by |
|---|---|---|
| `deploy` | `/etc/brain-nexus/deploy.env` (append the lines of the topology templates) | Docker Compose, for all services; no secret |
| `config` | `/etc/brain-nexus/backend.config.env` | API and workers; no secret |
| `app` | `/etc/brain-nexus/secrets/app.env` | API and workers; the provider, storage and sign-in secrets are withheld from the workers |
| `migration` | `/etc/brain-nexus/secrets/migration.env` | migration job only |
| `db-server` | `/etc/brain-nexus/secrets/db-server.env` | bundled PostgreSQL |
| `temporal` | `/etc/brain-nexus/secrets/temporal.env` | bundled Temporal |
| `frontend` | `/etc/brain-nexus/secrets/frontend.env` | web application; the file must exist, its values stay empty |
| `generation`, `youtube-connect`, `publisher`, `media`, `guardian` | `/etc/brain-nexus/secrets/<name>.env` | only their optional overlays |
| `idp` | `/etc/brain-nexus/secrets/idp.env` | bundled Keycloak only (group 4) |

Secret files: mode 0600. Status: **R** required, **O** optional, **OFF** must stay off or empty.
If a value has a default, the last column names it. Commands in "Where to get it" create a new value; run them on the server, once per name and per environment.

## 1. Existing provider credentials

The owner keeps the existing keys (no rotation). None is needed to install, and none is used by production today: real provider calls are off.

| Name | Purpose | Status | File | Sensitive | Where to get it | Format | Safe placeholder | If missing |
|---|---|---|---|---|---|---|---|---|
| `OPENAI_API_KEY` | OpenAI: scripts, pictures | O | generation | yes | owner, existing | provider key | `REPLACE_ME` | no real text or image, also after the gate |
| `ELEVENLABS_API_KEY` | ElevenLabs: narration | O | generation | yes | owner, existing | provider key | `REPLACE_ME` | no real voice, also after the gate |
| `HEYGEN_API_KEY` | HeyGen: presenter clips, Video 1, HyperFrames | O | generation | yes | owner, existing | provider key | `REPLACE_ME` | no real presenter clip, also after the gate |
| `HEYGEN_WEBHOOK_SECRET` | checks the signature of HeyGen notices | O | app | yes | owner, existing | secret text from HeyGen | `REPLACE_ME` | HeyGen notices are refused; clips are polled |
| `CLOUDINARY_CLOUD_NAME`, `CLOUDINARY_API_KEY`, `CLOUDINARY_API_SECRET` | private store for finished media | O | `media.env`: the API and, with real content, the generation worker; no other program. May stay empty: entered on Guardian, Providers | yes | owner; an environment of its own for this server | cloud name, digits, secret | `demo-cloud, 000000000000000, REPLACE_ME` | the local media volume is used (group 6) |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | OAuth client that connects YouTube channels | O | youtube-connect | yes | owner, existing web client | `….apps.googleusercontent.com`, client secret | `REPLACE_ME.apps.googleusercontent.com, REPLACE_ME` | YouTube cannot be connected (group 7) |
| `YOUTUBE_API_KEY` | meant for public YouTube reads; uploads never use it | O | app | yes | owner, existing | Google API key | `REPLACE_ME` | nothing today: no server function depends on it |

**Not carried over from the development `.env`** (the file itself is never read on a server):

| Name in `.env` | Why |
|---|---|
| `BN_ENV` | development value; the deployment sets it from `BN_DEPLOY_ENV` |
| `BN_PROVIDER_REAL_ENABLED` | production refuses to start with any value but 0; compose sets 0 |
| `BN_PROVIDER_CONFIG` | path on the laptop; no such file is mounted on the server |
| `GOOGLE_REDIRECT_URI` | loopback address; needs the new https value (group 7) |
| `BN_YOUTUBE_TOKEN_KEY` | made new by the installer; the old one only when data with connected channels moves. Never in `app`, the core worker then refuses to start |
| `ELEVENLABS_VOICE_ID_EN`, `ELEVENLABS_VOICE_ID_HI`, `ELEVENLABS_MODEL_ID` | not refused, but read by the generation worker, which runs only on a development computer |

Also refused on a server, whatever their value: `BN_PROTO_DEV_TOKENS`, `BN_TEST_PG_DISPOSABLE`, `BN_COMPOSE_ENV_FILE`,
`BN_SANDBOX_RESET_CONFIRMED`. Do not copy `LANGSMITH_API_KEY` or `LANGCHAIN_API_KEY`: external tracing is refused.

## 2. New production-only secrets

| Name | Purpose | Status | File | Sensitive | Where to get it | Format | Safe placeholder | If missing |
|---|---|---|---|---|---|---|---|---|
| `BN_PROTO_APP_PASSWORD` | password of the application's own database login | R | app | yes | `openssl rand -hex 32` | 64 hex | `REPLACE_ME` | API and workers refuse to start |
| `BN_PROTO_AUDIT_HMAC_KEY` | signs the audit log | R | app | yes | `openssl rand -hex 32` | hex, at least 64 characters | `REPLACE_ME` | refuse to start |
| `BN_PROTO_AUDIT_KEY_ID` | name of that key, for later rotation | R | app | no | installer chooses | short name, not `dev-…` | `audit-2026-01` | refuse to start |
| `BN_MEDIA_ACCESS_SIGNING_KEY` | signs short-lived links to protected media | R | app | yes | `openssl rand -hex 32` | at least 32 characters | `REPLACE_ME` | configuration check refuses; no protected media opens |
| `BN_IDP_CLIENT_SECRET_VALUE` | proves the application to the sign-in provider | R for a confidential client | app | yes | sign-in provider | client secret | `REPLACE_ME` | nobody can sign in |
| `BN_METRICS_TOKEN` | protects the metrics address | R if `BN_METRICS_ENABLED=1` | app, and the file named by `BN_METRICS_TOKEN_FILE` in `monitoring.env` | yes | `openssl rand -hex 32` | at least 32 characters | `REPLACE_ME` | no metrics |
| `BN_TOMBSTONE_S3_ACCESS_KEY_ID`, `BN_TOMBSTONE_S3_SECRET_ACCESS_KEY` | writes the record of deletions to another provider | R | app | yes | storage provider; key for the ledger bucket only, no delete right | key pair | `REPLACE_ME` | configuration check refuses production |
| `BN_MEDIA_S3_ACCESS_KEY_ID`, `BN_MEDIA_S3_SECRET_ACCESS_KEY` | media in an S3-type store | O | app | yes | storage provider | key pair | `REPLACE_ME` | needed only with `BN_MEDIA_STORE_BACKEND=s3` |
| `POSTGRES_PASSWORD` | database owner, used by the database and the migration job only | R | db-server, migration (same value) | yes | `openssl rand -hex 32` | 64 hex | `REPLACE_ME` | database does not start; no migration |
| `POSTGRES_PWD` | database login of the workflow server | R | temporal | yes | `openssl rand -hex 32` | 64 hex | `REPLACE_ME` | workflow server does not start |
| `BN_PROVIDER_KEYBOX_SECRET` | opens the provider keys entered on the page Providers | R | generation | yes | installer, once | exactly 64 hex | `REPLACE_ME` | the keys entered on that page have to be entered again |
| `BN_YOUTUBE_TOKEN_KEY` | encrypts the stored YouTube grants | O | youtube-connect, publisher (same value) | yes | `openssl rand -hex 32` | exactly 64 hex | `REPLACE_ME` | no YouTube grant can be stored; losing it later means connecting every channel again |
| `BN_SANDBOX_API_TOKEN`, `BN_SANDBOX_API_PRINCIPALS`, `BN_PROTO_DEV_TOKENS` | development sign-in shortcuts | OFF | frontend | yes | nobody | empty or absent | (empty) | correct; with a value the frontend stops (exit 78) |

Backup: group 5. Monitoring names are in `infra/deploy/monitoring/monitoring.env.example`.

## 3. Domain and URLs

| Name | Purpose | Status | File | Sensitive | Where to get it | Format | Safe placeholder | If missing |
|---|---|---|---|---|---|---|---|---|
| `BN_DEPLOY_ENV` | which rules apply | R | deploy | no | installer | `production` | `production` | compose stops |
| `BN_PUBLIC_HOST` | public name of the application | R | deploy | no | owner | `console.example.com`, no `https://` | `console.example.com` | no certificate, no site |
| `BN_ACME_EMAIL` | contact for the certificate | R | deploy | no | owner | e-mail address | `ops@example.com` | proxy does not start |
| `BN_INGRESS_BIND_ADDR` | address on which the proxy listens | O | deploy | no | installer | server address | `0.0.0.0` | `0.0.0.0` |
| `BN_CADDY_IMAGE` | image of the proxy | R | deploy | no | approved release | `name@sha256:…` | `caddy@sha256:REPLACE_WITH_DIGEST` | proxy does not start |
| `BN_CADDYFILE`, `BN_CADDY_DATA_DIR`, `BN_CADDY_CONFIG_DIR`, `BN_CADDY_LOG_DIR` | proxy rules and its folders | R | deploy | no | template paths | absolute paths | `/etc/brain-nexus/proxy/Caddyfile` | proxy does not start |
| `BN_FRONTEND_HOST_PORT` | local port of the web application | O | deploy | no | template | port | `3000` | `3000` |
| `BN_FRONTEND_IMAGE`, `BN_BACKEND_IMAGE` | the two application images | R | deploy | no | release workflow | `registry/name@sha256:…` | `ghcr.io/owner/brain-nexus-backend@sha256:REPLACE_WITH_DIGEST` | compose stops |
| `BN_AUTH_ALLOWED_ORIGINS` | pages that may send signed-in changes | O | config | no | from the domain | `["https://<host>"]` | `["https://console.example.com"]` | taken from `BN_OIDC_REDIRECT_ALLOWLIST` |
| `BN_BACKEND_CONFIG_FILE`, `BN_APP_SECRETS_FILE`, `BN_WEB_SECRETS_FILE`, `BN_MIGRATION_SECRETS_FILE`, `BN_FRONTEND_SECRETS_FILE`, `BN_DB_SERVER_SECRETS_FILE`, `BN_TEMPORAL_SECRETS_FILE` | where compose finds the files | R | deploy | no | template | paths of the files above | `/etc/brain-nexus/secrets/app.env` | compose stops |

Addresses to register elsewhere (`<host>` = `BN_PUBLIC_HOST`):

| Where | Address |
|---|---|
| Sign-in provider, callback | `https://<host>/auth/callback` |
| Google OAuth web client, redirect | `https://<host>/oauth/youtube/callback` |
| HeyGen webhook | none today: the backend has `/sandbox/v1/webhooks/heygen/{tenant_id}`, but the proxy publishes no webhook path. Clips are polled |
| OpenAI, ElevenLabs, Cloudinary | none; the code has no callback for them |

## 4. Authentication

| Name | Purpose | Status | File | Sensitive | Where to get it | Format | Safe placeholder | If missing |
|---|---|---|---|---|---|---|---|---|
| `BN_OIDC_ISSUER` | the sign-in provider | R | config | no | sign-in provider | https address, exactly as in its tokens | `https://auth.example.com/realms/REPLACE_ME` | nobody can sign in |
| `BN_OIDC_CLIENT_ID` | the application's id there | R | config | no | sign-in provider | text | `brain-nexus` | configuration refused |
| `BN_OIDC_API_AUDIENCE` | accepts access tokens for this API | O | config | no | sign-in provider | text | `brain-nexus-api` | access tokens are refused; browser sign-in works with the client ID |
| `BN_OIDC_DISCOVERY` | reads the provider's addresses at start | R, or the next row | config | no | installer | `true` for a provider elsewhere; **`false` with Keycloak on the same server**, or the start never finishes | `false` | configuration refused unless the addresses are given |
| `BN_OIDC_AUTHORIZATION_ENDPOINT`, `BN_OIDC_TOKEN_ENDPOINT`, `BN_OIDC_JWKS_URI`, `BN_OIDC_END_SESSION_ENDPOINT` | the same addresses by hand | O | config | no | sign-in provider | https, on the issuer's own host | `https://auth.example.com/REPLACE_ME` | discovery is used |
| `BN_OIDC_REDIRECT_ALLOWLIST` | where the provider may send people back | R | config | no | from the domain | `["https://<host>/auth/callback"]` | `["https://console.example.com/auth/callback"]` | configuration refused |
| `BN_OIDC_POST_LOGOUT_REDIRECT_ALLOWLIST` | where people land after signing out | O | config | no | from the domain | JSON list of https addresses | `["https://console.example.com/"]` | no return after provider sign-out |
| `BN_OIDC_CLIENT_SECRET_REF` | names the variable that holds the client secret | R for a confidential client | config | no | installer | the name `BN_IDP_CLIENT_SECRET_VALUE` | `BN_IDP_CLIENT_SECRET_VALUE` | nobody can sign in |
| `BN_OIDC_SCOPES` | what is asked from the provider. **Leave it out with the bundled Keycloak**: it sends the e-mail address always and refuses unknown scopes | R for e-mail invitations with another provider | config | no | installer | `["openid","email"]` | `["openid","email"]` | only `openid`: an e-mail invitation cannot be matched |
| `BN_OIDC_ALLOWED_ALGS` | accepted token signatures | O | config | no | sign-in provider | JSON list | `["RS256"]` | `["RS256"]` |
| `BN_OIDC_ROLE_CLAIM` | field with a person's groups | R | config | no | sign-in provider | claim name, e.g. `groups` | `groups` | configuration refused |
| `BN_OIDC_ROLE_MAP`, `BN_OIDC_CLIENT_ROLE_MAP` | gives roles by group | O | config | no | owner decides the groups | JSON: group → list of roles | `{}` | roles come only from the application |
| `BN_OIDC_MFA_AMR_VALUES`, `BN_OIDC_MFA_ACR_VALUES` | how the provider reports two-step sign-in | O | config | no | sign-in provider | JSON lists | `["mfa"]` | `["mfa"]` and none; a provider that reports two-step sign-in differently locks out every privileged person |
| `BN_OIDC_MFA_PRIVILEGED_ROLES` | roles that need two-step sign-in | O | config | no | installer | JSON list; can only add roles | (leave out) | built-in list applies |
| `BN_AUTH_SESSION_IDLE_S`, `BN_AUTH_SESSION_ABSOLUTE_S` | ends a session after inactivity, or in any case | O | config | no | owner | seconds | `900, 28800` | `900`, `28800` |
| `BN_AUTH_ADMIN_ASSIGNABLE_ROLES` | roles that an administrator may give | O | config | no | owner | JSON list | (leave out) | administrators cannot give `financial_reviewer`, `release_reviewer` or `release_human` on `/admin`. A Super Admin gives the two release roles on the team page of a client without it |
| `BN_PLATFORM_OPERATOR_TENANT` | the operator's own client | O | config | no | leave out | client id | (leave out) | `platform-operator` |

The first Super Admin is created once with `scripts/deploy_identity.py bootstrap-admin` (runbook), not with a setting or a password.

**Only with the bundled Keycloak** (`infra/deploy/topology/compose.idp.yml`; templates `topology/idp.env.example`, `secrets/idp.env.example`).
The templates are the authority if a name differs. Steps: [SUPER_ADMIN_SETUP.md](SUPER_ADMIN_SETUP.md).

| Name | Purpose | Status | File | Sensitive | Where to get it | Format | Safe placeholder | If missing |
|---|---|---|---|---|---|---|---|---|
| `BN_AUTH_HOST` | public name of the sign-in provider | R | deploy | no | owner, DNS | host name | `auth.example.com` | compose stops |
| `BN_IDP_CADDYFILE`, `BN_IDP_SECRETS_FILE` | proxy rules and secrets file of Keycloak | R | deploy | no | template | paths | `/etc/brain-nexus/secrets/idp.env` | compose stops |
| `BN_IDP_ADMIN_PORT`, `BN_IDP_MEMORY` | local administration port, size | O | deploy | no | template | port, size | (leave out) | `18080`, `1g` |
| `KC_DB_PASSWORD` | Keycloak's database login | R | idp | yes | `openssl rand -hex 32` | 64 hex | `REPLACE_ME` | Keycloak does not start |
| `KC_BOOTSTRAP_ADMIN_CLIENT_SECRET` | administration of Keycloak on the server | R | idp | yes | `openssl rand -hex 32` | 64 hex | `REPLACE_ME` | no person can be created |
| `BN_IDP_CLIENT_SECRET_VALUE` | same value as in `app` | R | idp | yes | `openssl rand -hex 32` | 64 hex | `REPLACE_ME` | nobody can sign in |
| `BN_IDP_SMTP_HOST`, `BN_IDP_SMTP_PORT`, `BN_IDP_SMTP_FROM` | e-mail for invitations and password recovery | O | deploy | no | e-mail service | host, port, address | `smtp.example.com`, `587`, `no-reply@example.com` | no e-mail is sent; an operator resets passwords on the server |
| `BN_IDP_SMTP_STARTTLS`, `BN_IDP_SMTP_AUTH` | encryption and login at the e-mail service | O | deploy | no | e-mail service | `true` or `false` | `true` | `true` |
| `BN_IDP_SMTP_USER`, `BN_IDP_SMTP_PASSWORD` | account at the e-mail service | R with an SMTP host | idp | yes | e-mail service | text | `REPLACE_ME` | e-mail is refused by the service |

## 5. Database

| Name | Purpose | Status | File | Sensitive | Where to get it | Format | Safe placeholder | If missing |
|---|---|---|---|---|---|---|---|---|
| `BN_PG_HOST` | database address | R | deploy | no | template, or managed database | `postgres`; no loopback | `postgres` | compose stops |
| `BN_PG_PORT` | database port | O | deploy | no | template | port | `5432` | `5432` |
| `BN_DB_NAME`, `BN_DB_OWNER_ROLE`, `BN_DB_APP_ROLE` | database and its two logins | R | deploy | no | template | lower-case names; two different roles | `brain_nexus_production, brain_nexus_owner, brain_nexus_app` | compose stops |
| `POSTGRES_USER`, `POSTGRES_DB` | administrator of the database server and its maintenance database | R | db-server, migration | no | installer | **not** `BN_DB_OWNER_ROLE` and not `BN_DB_NAME`: `deploy_db.py provision` makes both, and the owner of the tables has no login | `brain_nexus_admin, postgres` | database or migration fails; with the names of the application it never gets its rights |
| `BN_PG_SSLMODE`, `BN_PG_CA_FILE`, `BN_PG_SSLROOTCERT` | encrypted, checked database connection | R, all three | deploy | no | `infra/deploy/host/internal_certs.example.sh`, or the CA of a managed database | `verify-full`, two paths | `verify-full, /etc/brain-nexus/pg-tls/ca.crt, /run/brain-nexus/pg-ca/ca.crt` | the database server is not verified, the connection may be unencrypted |
| `BN_PG_TLS_DIR` | certificates of the bundled database | R with the bundled database | deploy | no | same script | path | `/etc/brain-nexus/pg-tls` | compose stops |
| `BN_PG_MAX_CONNECTIONS` | connection limit of the database | O | deploy | no | template | number | `150` | `150` |
| `BN_PREMIGRATE_BACKUP_DIR` | proof of a backup before each migration | R | deploy | no | installer | path of a fresh, checked dump | `/var/backups/brain-nexus/premigrate/CURRENT` | compose stops; without a dump the migration refuses |
| `BN_MIGRATION_LOCK_TIMEOUT` | a migration gives up instead of blocking | O | deploy | no | template | time | `5s` | `5s` |
| `BN_TOMBSTONE_OFFHOST_BACKEND` | keeps the record of deletions off the server | R | config | no | installer | `s3` | `s3` | configuration check refuses production |
| `BN_TOMBSTONE_S3_ENDPOINT`, `BN_TOMBSTONE_S3_BUCKET` | where that record goes | R | config | no | storage provider | https address, name | `https://s3.example.com, REPLACE_ME` | configuration check refuses |
| `BN_TOMBSTONE_S3_REGION` | region of that bucket | O | config | no | storage provider | region | `eu-central-1` | default of the code; wrong for many providers |
| `BN_TOMBSTONE_OFFHOST_PREFIX`, `BN_TOMBSTONE_OFFHOST_MIN_RECORDS` | folder and self-check of that record | O | config | no | leave out | folder name, number | (leave out) | built-in values |
| `BN_BACKUP_DIR` | backup check inside the application | OFF today | config | no | leave out | path inside the container | (leave out) | compose mounts no such folder; the backup check inside the application (W27) stays on hold, the server backup works without it |

**Backup** (`/etc/brain-nexus/backup.env`, template `infra/deploy/backup/backup.env.example`; read by the backup script, not by the application).

| Name | Purpose | Status | Sensitive | Where to get it | Format | Safe placeholder | If missing |
|---|---|---|---|---|---|---|---|
| `BN_BACKUP_DRY_RUN` | `1` only shows the steps | R | no | owner approves storage first | `1`, then `0` | `1` | see the template |
| `BN_BACKUP_ROOT`, `BN_BACKUP_LOCAL_KEEP_DAYS` | local copies | R, O | no | template | path, days | `/var/backups/brain-nexus`, `3` | script stops without the path |
| `BN_BACKUP_PG_MODE`, `BN_BACKUP_PG_CONTAINER` | how the database is read | R | no | template | `bundled`, container name | `bundled` | script stops |
| `BN_BACKUP_PG_ENV_FILE`, `BN_BACKUP_PG_CLIENT_IMAGE`, `BN_BACKUP_PG_NETWORK` | managed database only | R with `remote` | the file: yes | database provider | path, image, network | (leave out) | script stops |
| `BN_BACKUP_DATABASES` | which databases | R | no | template; `keycloak` too with the bundled Keycloak | names, application first | `"brain_nexus_production temporal temporal_visibility keycloak"` | script stops |
| `BN_BACKUP_VOLUMES` | client media and production runs | R | no | template | Docker volume names | see the template | those files are not saved |
| `BN_BACKUP_AGE_RECIPIENTS_FILE` | public keys that encrypt the backup | R | no; the private half is, and stays off the server | `age-keygen` on another computer | path of a file with `age1…` | `/etc/brain-nexus/backup-recipients.txt` | script stops |
| `BN_BACKUP_RCLONE_REMOTE` | copy at another provider; its key is in `rclone.conf` | R | `rclone.conf`: yes | storage provider | `remote:bucket` | `offsite:brain-nexus-backups` | script stops |
| `BN_BACKUP_OBJECTSTORE_SOURCE`, `BN_BACKUP_OBJECTSTORE_TARGET` | mirror of an outside media store | O | no | storage provider | `remote:bucket` | (leave out) | no mirror |
| `BN_NODE_TEXTFILE_DIR` | reports the result to monitoring | R | no | template | path | `/var/lib/node_exporter/textfile` | script stops |

## 6. Media storage

| Name | Purpose | Status | File | Sensitive | Where to get it | Format | Safe placeholder | If missing |
|---|---|---|---|---|---|---|---|---|
| `BN_OBJECTSTORE_ENDPOINT` | store shown in the readiness check | R | deploy | no | storage provider | `host:443`; no loopback | `objectstore.example.com:443` | compose stops |
| `BN_MEDIA_ARTIFACT_STORE_SCOPE` | says that the store key is for media only | only with `s3` or `cloudinary` | config | no | template | `media-artifacts` | `media-artifacts` | workers refuse to start with the store keys |
| `BN_MEDIA_STORE_BACKEND` | which media store is used | OFF today | config | no | leave out | absent; later `s3` or `cloudinary` | (leave out) | correct: the local volume shared by API and workers. The workers have no route to an outside store |
| `BN_MEDIA_S3_ENDPOINT`, `BN_MEDIA_S3_BUCKET`, `BN_MEDIA_S3_REGION`, `BN_MEDIA_S3_PREFIX` | S3-type media store | only with `s3` | config | no | storage provider | https address, names | `https://s3.example.com, REPLACE_ME` | the s3 store is refused |
| `BN_CLOUDINARY_ENABLED` | finished media is also kept at Cloudinary | O | form | no | owner | `1`; the three keys in the form, or entered by a Super Admin on Guardian, Providers | `0` | then the Super Admin connects it once on the page "Media Storage" (limits). `BN_MEDIA_CLOUDINARY_CONFIG` belongs to a development computer only |
| `BN_MEDIA_SECRETS_FILE` | the file with the Cloudinary keys | O | deploy | no | installer | path of `media.env` | (leave out) | written by `install.sh files` when the switch is `1` |

## 7. YouTube OAuth

| Name | Purpose | Status | File | Sensitive | Where to get it | Format | Safe placeholder | If missing |
|---|---|---|---|---|---|---|---|---|
| `GOOGLE_PROJECT_ID` | Google Cloud project | O | config | no | Google Cloud console | project id | `my-project-id` | shown as not configured |
| `GOOGLE_REDIRECT_URI` | page to which Google returns | O | config | no | from the domain | exactly `https://<host>/oauth/youtube/callback`, same in the Google client | `https://console.example.com/oauth/youtube/callback` | connecting is refused |
| `BN_YOUTUBE_REDIRECT_URIS` | further allowed return pages | O | config | no | leave out | more allowed addresses, comma-separated | (leave out) | only `GOOGLE_REDIRECT_URI` is allowed |
| `BN_WEB_KEYBOX_SECRET`, `BN_PUBLISHER_KEYBOX_SECRET` | open what a Super Admin entered on Guardian, Providers: the platform's own app at Google and Meta, the account at Cloudinary | R | web, publisher | yes | installer, once | exactly 64 hex each | `REPLACE_ME` | these have to be entered again |
| `BN_PROVIDER_KEYBOX_PUBLIC`, `BN_WEB_KEYBOX_PUBLIC`, `BN_PUBLISHER_KEYBOX_PUBLIC` | the public halves: the web backend seals with them | R | config | no | installer | 64 hex each | made by the installer | keys cannot be entered in the application |
| `BN_YOUTUBE_TOKEN_KEY_ID` | name of the grant key | O | config | no | installer | short name | `yt-token-k1` | `yt-token-k1` |
| `BN_YOUTUBE_DAILY_UNITS`, `BN_YOUTUBE_DAILY_UPLOADS` | daily quota of the Google project | O | config | no | quota page of the project | numbers | `10000, 100` | `10000`, `100` |
| `BN_YOUTUBE_REAL_TRANSPORT` | real calls to Google | OFF | config | no | nobody | `0` or absent | `0` | correct; `1` changes nothing while real calls are off |
| `BN_YOUTUBE_CONNECT_ENABLED` | a person may connect a real channel | OFF | deploy | no | named security review first | `0` or `1`, only with `compose.youtube-connect.yml` | `0` | connecting is refused; publishing stays off with `1` too |
| `BN_YOUTUBE_CONNECT_SECRETS_FILE` | where the API finds the Google client and the grant key | O | deploy | no | template | path of `youtube-connect.env` | `/etc/brain-nexus/secrets/youtube-connect.env` | the overlay does not start |
| `BN_PUBLISHER_SECRETS_FILE` | where the publisher finds its key | O | deploy | no | template | path of `publisher.env` | `/etc/brain-nexus/secrets/publisher.env` | `/etc/brain-nexus/secrets/publisher.env` |

Credentials: groups 1 and 2. **No channel can be connected on production today**: the switch `BN_YOUTUBE_CONNECT_ENABLED` is off. `youtube-connect.env` gives the token key to the API alone.

## 8. Workers

| Name | Purpose | Status | File | Sensitive | Where to get it | Format | Safe placeholder | If missing |
|---|---|---|---|---|---|---|---|---|
| `BN_MEDIA_WORKER_IMAGE` | image of the rendering worker | R | deploy | no | release workflow | `registry/name@sha256:…` | `ghcr.io/owner/brain-nexus-media@sha256:REPLACE_WITH_DIGEST` | compose stops |
| `BN_TEMPORAL_TARGET`, `BN_TEMPORAL_NAMESPACE` | the workflow server | R | deploy | no | template | `temporal:7233`, name; no loopback | `temporal:7233, brain-nexus-production` | compose stops |
| `BN_TEMPORAL_SERVER_IMAGE`, `BN_TEMPORAL_ADMIN_TOOLS_IMAGE` | images of the workflow server | R with the bundled server | deploy | no | approved release | `name@sha256:…`, same version | keep the lines of the template | compose stops |
| `BN_TEMPORAL_RETENTION` | how long finished workflows stay readable | R once, for the namespace | deploy | no | owner | hours, e.g. `720h` | `720h` | the namespace is not created |
| `BN_TEMPORAL_HISTORY_SHARDS` | internal layout of the workflow server | O | deploy | no | leave out | number; **can never change after the first start** | (leave out) | `512` |
| `BN_TEMPORAL_CPUS`, `BN_TEMPORAL_MEMORY` | size of the workflow server | O | deploy | no | leave out | number, size | (leave out) | `1.0`, `2g` |
| `DB`, `DB_PORT`, `POSTGRES_USER`, `POSTGRES_SEEDS` | connects the workflow server to the database | R | temporal | no | template | `postgres12`, port, a login of its own, host | `postgres12, 5432, temporal, postgres` | workflow server does not start |
| `BN_TEMPORAL_TLS_SERVER_NAME`, `BN_TEMPORAL_SERVER_TLS_DIR`, `BN_BACKEND_TLS_DIR`, `BN_WORKER_CORE_TLS_DIR`, `BN_WORKER_MEDIA_TLS_DIR` | certificates between the services | R with `compose.workers-mtls.yml` | deploy | no | `host/internal_certs.example.sh` | name, paths | name and folders made by the script | compose stops |
| `BN_WORKER_CORE_CPUS`, `BN_WORKER_CORE_MEMORY`, `BN_WORKER_CORE_MAX_ACTIVITIES` | size of the core worker | O | deploy | no | template | number, size, number | `2.0, 2g, 4` | `2.0`, `2g`, `4` |
| `BN_WORKER_MEDIA_CPUS`, `BN_WORKER_MEDIA_MEMORY`, `BN_WORKER_MEDIA_MAX_ACTIVITIES`, `BN_MEDIA_SCRATCH_SIZE` | size of the rendering worker | O | deploy | no | template | number, size, number, size | `2.0, 4g, 1, 1536m` | `2.0`, `4g`, `1`, `1536m`; less memory ends renders |
| `BN_GENERATION_WORKER_ENABLED`, `BN_GENERATION_REAL_ENABLED`, `BN_CLIENT_SPENDING_ENABLED`, `BN_GENERATION_SECRETS_FILE` | worker for real AI content (`compose.generation.yml`) | OFF | none | the secrets file: yes | the installer, from the form ([guide](REAL_CONTENT_ACTIVATION.md)) | absent | (leave out) | correct while real content is not wanted. With the switches on, nothing is ordered until two people opened it in the application |
| `BN_METRICS_ENABLED` | metrics for monitoring | O | config | no | installer | `1` with `BN_METRICS_TOKEN` | `1` | no metrics for monitoring |
| `BN_METRICS_QUEUE_DEPTH`, `BN_METRICS_MEDIA_JOBS`, `BN_METRICS_CACHE_S` | which metrics are read, how often | O | config | no | leave out | switches, seconds | (leave out) | built-in values |

## 9. Spending limits

Real limits are records in the database (provider approval, amount, end date, named people), **not settings**. No setting opens spending.

| Name | Purpose | Status | File | Sensitive | Where to get it | Format | Safe placeholder | If missing |
|---|---|---|---|---|---|---|---|---|
| `BN_PROVIDER_REAL_ENABLED` | main switch for real provider calls | OFF | none; compose sets it | no | nobody | `0` | `0` | correct; anything else stops production |
| `BN_PROVIDER_CONFIG`, `BN_PROVIDER_GATEWAY_CONFIG` | models, prices and approvals of providers | OFF | none | no | nobody | absent | (leave out) | correct: no provider is configured |
| `BN_PROTO_SYNTHETIC_CAP` | limit of practice credits | O | config | no | leave out | number of practice credits, not money | (leave out) | `1000000` |
| `BN_BRAIN_MAX_PARALLEL_STEPS`, `BN_BRAIN_MAX_CLIENT_STEPS` | parallel work per run and per client | O | config | no | leave out | numbers | (leave out) | `3`, `6` steps at a time |

## 10. Publishing controls

| Name | Purpose | Status | File | Sensitive | Where to get it | Format | Safe placeholder | If missing |
|---|---|---|---|---|---|---|---|---|
| `BN_LIVE_PUBLISHING` | automatic real publishing | OFF | none | no | nobody | absent | (leave out) | correct; any "on" value stops the start |
| `BN_PUBLISHER_WORKER_ENABLED` | worker for automatic publishing | OFF | deploy | no | template | `0` | `0` | correct |
| `BN_WORKER_PUBLISHER_CPUS`, `BN_WORKER_PUBLISHER_MEMORY`, `BN_WORKER_PUBLISHER_MAX_ACTIVITIES`, `BN_WORKER_PUBLISHER_TLS_DIR`, `BN_WORKER_PUBLISHER_TLS_CA_FILE`, `BN_WORKER_PUBLISHER_TLS_CERT_FILE`, `BN_WORKER_PUBLISHER_TLS_KEY_FILE` | size and certificates of that worker | O | deploy | no | template | sizes, paths | (leave out) | not used while that worker is off |
| `BN_MANUAL_RELEASE_ENABLED` | release of one WhatsApp post by hand | OFF until a named independent reviewer has accepted ADR-0075 | config | no | owner | `0`, later `1`; every single post still needs its reviewer (T47), its GO (T50) and the person who posts (T51) | `0` | no WhatsApp update can be released |
| `BN_APPROVAL_SIGNOFF_TTL_HOURS` | how long a sign-off stays valid | O | config | no | owner | hours | (leave out) | built-in limit |
| `BN_PROTO_REGULATED_PROPERTIES` | brands that need financial sign-off | O | config | no | owner | JSON list of property names that need financial sign-off | (leave out) | built-in list applies |
| `BN_WHATSAPP_GATEWAY_ENABLED` | unofficial WhatsApp gateway (experimental) | OFF | none | no | nobody | absent | (leave out) | correct: the unofficial gateway is refused on every server |

WhatsApp Channels need no password, key or connection: a channel administrator posts by hand and records the receipt.

## Credentials to hand over securely

Send these through a password manager or type them on the server. Never by chat, e-mail or Git. The receiving agent needs the names, not the values.

| Name | Purpose | How to get it |
|---|---|---|
| `OPENAI_API_KEY`, `ELEVENLABS_API_KEY`, `HEYGEN_API_KEY` | content generation; not needed for the installation | owner's existing keys; they stay as they are |
| `HEYGEN_WEBHOOK_SECRET` | notices of HeyGen; not used on a server today | owner's existing value |
| `CLOUDINARY_CLOUD_NAME`, `CLOUDINARY_API_KEY`, `CLOUDINARY_API_SECRET` | private second place for approved media, with `BN_CLOUDINARY_ENABLED=1` | Cloudinary console, API keys |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `YOUTUBE_API_KEY` | YouTube | Google Cloud console, Credentials |
| `BN_IDP_CLIENT_SECRET_VALUE` | sign-in | outside provider: its console. Bundled Keycloak: made on the server |
| `BN_IDP_SMTP_USER`, `BN_IDP_SMTP_PASSWORD` | e-mail for invitations and recovery | e-mail service |
| `BN_TOMBSTONE_S3_ACCESS_KEY_ID`, `BN_TOMBSTONE_S3_SECRET_ACCESS_KEY` | record of deletions | storage provider; key for one bucket, no delete right, object lock on |
| `rclone.conf` | off-host backup | storage provider; key for the backup bucket only |
| Registry token | the server downloads the images | GitHub, token that can only read packages |
| SSH access | installation | the installer's public key; the private key never leaves its owner |

Everything made with `openssl rand -hex 32` is created on the server and handed to nobody, except one sealed copy for the owner.
The private `age` key stays offline with a named person: without it no backup can be opened.
