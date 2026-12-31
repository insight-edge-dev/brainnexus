# Deployment preparation: staging and production (PREPARED, NOT DEPLOYED)

Status: sandbox, pre-T00. **Production is on HOLD**: T19 staging → T47 independent gate → T50 named human GO → T51 single exact canary. Nothing here authorizes a deployment, a purchase or real spend.

## 1. Artifacts

| Artifact | Purpose |
|---|---|
| `apps/backend/Dockerfile` | Multi-stage build: locked `uv sync --frozen --no-dev`. Non-root uid 10001, `HEALTHCHECK` on `/livez`, graceful shutdown (`--timeout-graceful-shutdown 20`), proxy headers. One image serves three roles: API, migration job (`scripts/deploy_db.py`) and the watchdog. |
| `apps/frontend/Dockerfile` | Multi-stage `npm ci` and Next.js `standalone` build. Runs as non-root `node`, with a `HEALTHCHECK`. No secrets at build time. |
| `.dockerignore` (root) | An **allowlist** build context, so `.env`, `.local/`, `reference/`, keys, logs and backups can never enter an image. |
| `infra/deploy/compose.yml` | Single-host staging/production template. Profiles: `migrate`, `bundled-db`, `bundled-temporal`. |
| `infra/deploy/deploy.env.example`, `deploy.production.env.example` | The non-secret staging / production deployment variables. Image digests and file *paths* only. |
| `infra/deploy/backend.config.env.example`, `infra/deploy/secrets/*.env.example` | Non-secret backend settings (IdP, sessions, backup dir) and value-free secret-file templates (FM-7) |
| `tools/ci/deploy_check.sh` | `docker compose config` of both templates, all profiles, plus a negative check (`./dev.sh deploy check`) |
| `tools/ci/image_scan.sh` | Offline Trivy scan of local images (digest-pinned scanner, public DB only; no login, no upload) |
| `infra/watchdog/deploy.json` | Watchdog targets on the private network (`backend`, `frontend`) |
| `scripts/deploy_db.py` | Non-destructive `status`, `provision` and `migrate` for staging/production. Refuses development and test. |
| `docs/operations/VPS_DEPLOYMENT_PLAN.md` | Server sizing (T13 SV01–SV03 + external watchdog), staging/pilot vs production configurations, prices, purchase checklist, human decisions (nothing purchased) |
| `infra/deploy/proxy/Caddyfile.example`, `infra/deploy/monitoring/`, `infra/deploy/host/bootstrap.example.sh`, `infra/deploy/backup/` | TLS ingress, self-hosted monitoring overlay (validated by `./dev.sh deploy check`), host hardening and encrypted off-host backup templates. Not executed. |

**Template properties (enforced by `test_config_environment.py`):**
- **Exposure:** only the frontend is published, on `127.0.0.1` behind the reverse proxy. The `data` network (Postgres, Temporal) is `internal`.
- **Container hardening:** `read_only`, `cap_drop: ALL` and `no-new-privileges`; resource limits; `restart: unless-stopped`; bounded logs; `stop_grace_period`.
- **Secrets:** no secret appears in `environment:`. Secrets come only from `env_file` paths outside the repository.
- **Provider controls:** `BN_PROVIDER_REAL_ENABLED` is pinned to `"0"`.

**Health endpoints:**
- `/livez` checks the process only, so a database outage never triggers a restart loop.
- `/readyz` checks the DB and Temporal; it returns 503 until ready. The orchestrator routes traffic on it.
- `/healthz` remains for backwards compatibility.
- The probes are excluded from the API contract.

## 2. Reverse proxy and HTTPS

- **TLS:** terminate it at a reverse proxy (Caddy, nginx or the platform's load balancer) in front of `127.0.0.1:${BN_FRONTEND_HOST_PORT}`.
- **Browser access:** the browser only ever talks to the frontend. The BFF calls the backend on the private network (`BN_SANDBOX_API_BASE=http://backend:8000`, with `BN_SANDBOX_API_ALLOWED_HOSTS=backend`).
- **Backend headers:** the backend runs with `--no-proxy-headers`: only its rate limit reads a forwarded address, and only from trusted peers. It is never published.
- **The visitor's address (Mission 45):** signed-out visitors are limited one by one, not all together. The proxy writes the address it sees into `X-Forwarded-For` and replaces what the visitor wrote there (`proxy/Caddyfile.example`; another proxy must do the same). The frontend passes on only that last entry (`BN_TRUST_PROXY_CLIENT_ADDRESS=1`), and the backend takes it only from the `edge` network (`BN_RATE_LIMIT_TRUSTED_PROXIES` = `BN_EDGE_SUBNET`). Never let anything but the proxy reach the frontend's port while this is on.
- **Proxy settings:** HSTS, HTTP→HTTPS redirect, request size limits and timeouts above the app's 30 s.

The certificate, domain and proxy choice are owner decisions (website scope pending).

## 3. Staging setup (when T19 is authorized)

1. **Prerequisites:**
   - an identity provider for staging (see blockers);
   - managed PostgreSQL 16 with pgvector, or `--profile bundled-db`;
   - the Temporal topology (T13);
   - an S3-compatible endpoint;
   - a secret manager.
2. **Build:** CI builds the images from a reviewed commit. Record the image **digests**.
3. **Variables:** write `/etc/brain-nexus/deploy.env` from `infra/deploy/deploy.env.example`, with digests and addresses.
4. **Secret files:** the secret manager writes the env files named there, mode 0600, outside the repository. Names are in CONFIGURATION.md §3.
   - `app.env`: `BN_PROTO_APP_PASSWORD`, `BN_PROTO_AUDIT_HMAC_KEY`, `BN_PROTO_AUDIT_KEY_ID`, `BN_MEDIA_ACCESS_SIGNING_KEY`, and later `OPENAI_API_KEY`.
   - `migration.env`: `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB` (migration job only).
   - `frontend.env`: no secret (keep `BN_SANDBOX_API_TOKEN` empty: the production image refuses a development token, K-S1).
5. **Validate:**
   ```bash
   docker compose -f infra/deploy/compose.yml --env-file /etc/brain-nexus/deploy.env config --quiet
   ```
6. **Database:**
   ```bash
   docker compose ... run --rm migrate python scripts/deploy_db.py provision
   ```
   Then **back up** (§5), and then run:
   ```bash
   docker compose ... --profile migrate run --rm migrate
   ```
   `backup.example.sh` puts a copy the migration job can read at `<backup root>/premigrate/CURRENT`.
7. **Bundled Temporal only** (once; tried locally with the proposed version 1.32.4, T13). A database administrator makes the role and its two databases first (`secrets/temporal.env.example`). Then:
   ```bash
   docker compose ... run --rm temporal-schema
   docker compose ... --profile bundled-temporal up -d temporal
   docker compose ... run --rm temporal-namespace     # needs BN_TEMPORAL_RETENTION
   ```
8. **Start:**
   ```bash
   docker compose ... up -d --wait
   ```
   Check `/readyz` through the proxy and the watchdog status.
9. **First administrator** (works once per server; the person's exact `sub` comes from the identity provider, and `BN_OIDC_ROLE_MAP` must map one of their groups to `platform_admin`):
   ```bash
   docker compose ... run --rm --no-deps backend python scripts/deploy_identity.py bootstrap-admin \
     --issuer <BN_OIDC_ISSUER> --subject <sub> --actor <actor id> --confirm-first-admin
   ```
   It writes one audited membership and no session. The person still signs in at the provider, with two steps.
10. **Second administrator** (Mission 45, PROPOSED): `deploy_identity.py request-admin`, then the first one confirms at `/admin`. Lost administrators, and ending
    every session of one from the server: `handover/SUPER_ADMIN_SETUP.md`, section 5.

Staging and production use the **same images**. Only `deploy.env` and the secret files differ.

## 4. Migration strategy and rollback

- **Validation:** migrations are forward-only, transactional and validated in CI on a disposable DB: one head, then upgrade → downgrade to base → upgrade (`./dev.sh test migrations`).
- **Order:** back up → `deploy_db.py status` → `migrate` → `status` → start the new images.
- **Compatibility:** new code must tolerate the previous schema during the rollout (expand/contract). Destructive schema changes need a separate, approved two-step migration.
- **Application rollback:** redeploy the previous image **digests** (keep the last three). Compatible schema changes need no DB step.
- **Schema rollback:** `alembic downgrade <revision>` only when the downgrade is lossless and approved. Otherwise **restore the pre-migration backup** (§5). Never improvise a downgrade on production data.

## 5. Backup and recovery

| Environment | Backup | Restore |
|---|---|---|
| development | `./dev.sh sandbox backup`: `pg_dump -Fc` plus state file, SHA256SUMS verified, `.local/backups/<UTC>/` | `pg_restore` into a **new** database, verify, then switch. `./dev.sh sandbox reset` only on explicit owner request. |
| staging/production | Managed PostgreSQL point-in-time recovery, plus a logical `pg_dump -Fc` before every migration. Store it encrypted, off-host, with retention per policy. | Restore into a new instance, run `deploy_db.py status`, `deploy_db.py audit-verify` and **`deploy_db.py post-restore --confirm-restored`** (revokes every session still active in the restored copy, so a revoked session or membership can never come back, FM-7; holds what may have gone out since the backup, see "After a restore" below), then repoint `BN_PG_HOST` and restart. Re-apply any kill switch engaged and any provider key revoked after the backup was taken (provider revocation is at the provider, not in the DB). |

**Restore drill (B9-6):** `python scripts/restore_verify.py --backup DIR [--expect-status status.json] [--json]`
(dev: `--latest`). It verifies checksums, restores into a NEW throwaway `--network none` container (never an existing
database), reports row counts/digests, revision, FORCE RLS and every audit chain (HMAC when `BN_PROTO_AUDIT_HMAC_KEY`
and `BN_PROTO_AUDIT_KEY_ID` are in the operator's environment, otherwise linkage only), compares with the status
captured at backup time, and removes the container. Exit 0 = verified. Both backup scripts write that status
(`expected_status.json`: rows and digest of every table, revision, last hash of every audit chain) in the same database
snapshot as the dump (`infra/deploy/backup/consistent_dump.sh`), so a busy database is no false alarm. A backup without
it is restored and checked, and the result says that nothing was compared.

Before relying on backups:
- run a restore drill and record a W27 restore receipt;
- set `BN_BACKUP_DIR` (an owner decision), so the Guardian can see backup freshness.

Volumes are named `brain-nexus-<env>-*` and are never removed by any command here.

**Tombstone ledger off-host copy (Mission 39 lane I, QA501-Q07-03; PREPARED).**

*Local ledger.*
- Revocation tombstones are also written to a local HMAC-chained ledger, `BN_TOMBSTONE_LEDGER_PATH`.
- In `infra/deploy/compose.yml` the ledger sits on its own `brain-nexus-<env>-tombstones` volume. Backend and migrate mount it; it is never part of the DB backup set.

*Off-host copy.*
- Every ledger write is exported to an off-host copy: an append-only, write-once S3-compatible bucket (`BN_TOMBSTONE_OFFHOST_BACKEND=s3`), or a mounted remote directory (`dir`).
- Off-host layout: segments plus HMAC-signed heads that carry segment digests (`memory/revocation_offhost.py`).
- Bucket requirements:
  - an https endpoint;
  - a key scoped to the bucket/prefix, with no DeleteObject;
  - **Object Lock (compliance mode) and versioning are recommended**. Bucket-side retention is an owner/provider decision and is not configured by code.

*Checks.*
- Verify the copy: `python scripts/tombstone_ledger.py verify [--min-records N]`.
- Re-export: `python scripts/tombstone_ledger.py export`.

*After a host loss.*
- Run `python scripts/tombstone_ledger.py restore-local` to rebuild the local file from the off-host copy. It refuses to overwrite an existing file.

*Encrypted copies away from the computer: `BACKUP_AWAY.md` (who decides what, the steps, the return). On a server the job of
`infra/deploy/backup/` refuses to send until the person, day, region and time of keeping are filled in.*

*After a restore: nothing goes out twice (Mission 45, migration 0112).*
A backup does not know what was published or paid after it was made. `deploy_db.py post-restore --confirm-restored` therefore holds, in the same transaction that ends the restored sessions:
- every publication that is not closed (it becomes `RECONCILE_REQUIRED` with the reason `RESTORED`) and every account, because a post made after the backup is in no list;
- every paid run that has not ended, and all orders with money of each client that can place any. An order that had not left yet counts as sent: its key is never used again, and its outcome is asked for;
- messages to a client's own system that waited are given up; the next one is about what changes from now on.

The publishing gate and the provider gateway check this right before something leaves. A worker, a schedule or a Temporal workflow that still runs cannot get past it.
- **Order of work:** restore into a new database, `deploy_db.py migrate`, `deploy_db.py post-restore --confirm-restored`, then start the application and the workers.
- **If somebody forgets the command:** the copy itself knows that it is one (`restore_state()`), and both checks refuse with `RESTORE_NOT_CHECKED`. This does **not** work for a backup made before migration 0112: `migrate` marks that copy as new. Run `post-restore` before anything else starts.
- **Another server timeline** (recovery to a point in time, change to a standby) counts as a restore as well: run the command after it.
- **A copy of the whole disk** leaves no trace in the database. Run the command with `--again`. Without `--again`, a second call for the same restore changes nothing.
- **Release:** a publisher compares posts and accounts (Workspace, Publishing), a billing approver of the client compares orders (Spending). Each entry is released, or marked as done already, with a name and a sentence on what was compared. The person who started a paid run does not decide about it.
- **Limit:** the comparison itself is the work of a person. The system does not read the lists of the platforms or the providers for what was made after the backup.
- Local database: `./dev.sh sandbox restore` does all of this by itself, also for a backup from before 0112. By hand: `./dev.sh sandbox-db hold-restored [--again]`.

*After a restore: tombstones.*
- `deploy_db.py post-restore --confirm-restored` also verifies the off-host copy strictly:
  - every record must be covered by a signed head;
  - its chain must match the local chain;
  - with `BN_TOMBSTONE_OFFHOST_MIN_RECORDS`, at least that many records must be present.
- It then re-applies the off-host tombstones and requires every one of them to be present under forced RLS.
- If anything fails it exits 2. Do not route traffic to that copy.
- `restore_verify.py --tombstone-offhost` gives the same check on a throwaway copy.
- The local drill is `tools/ci/restore_drill_local.py`. It is synthetic and covers this path.

*Production config.*
- `./dev.sh config check` refuses production without the local ledger, without an off-host backend, or with an incomplete or plain-http S3 configuration.

**Temporal mTLS and metrics (Mission 39 lane I).**
- **mTLS.** In production the backend and both workers get their own client identities from `infra/deploy/topology/compose.workers-mtls.yml`. The backend refuses to start in production without them. Topology rule P10 checks it.
- **Metrics.** `/metrics` is off by default in staging/production. Enable it with `BN_METRICS_ENABLED=1` plus `BN_METRICS_TOKEN` (app secrets file), and scrape it with the monitoring `metrics-agent` profile.
- Details and the manual mTLS procedure: `docs/operations/MONITORING.md`.

## 6. Graceful shutdown

- **Backend:** uvicorn drains in-flight requests for up to 20 s; the compose grace period is 30 s.
- **Workers:** Temporal workflows are durable, and a shielded `cb_finalize` survives cancellation.
- **Watchdog:** exits on SIGTERM.
- **Frontend:** the Node server stops on SIGTERM.
- **Postgres:** gets 60 s.

## 7. Remaining infrastructure blockers (not done in this batch)

1. **Identity provider for staging and production.** Static dev tokens are refused outside development and test, so the API refuses to start there until an authenticator is specified and implemented. This is deliberate and fail-closed.
2. **T01 image lock review.** Base-image digests (Dockerfile defaults) and CI action SHAs are pinned (B9-6); FM-7 moved the backend to Debian 13 slim and scans locally with Trivy (`tools/ci/image_scan.sh`, no account). The lock and the residual unfixed OS findings need review (`SECURITY_VERIFICATION.md`).
3. **Temporal production topology** (T13), and an object-storage provider plus the Garage licence review (T01).
4. **First-time database provisioning on managed PostgreSQL.** This needs a DBA review of roles, forced RLS and grants. `deploy_db.py provision` mirrors the sandbox bootstrap.
5. **Alerting channel for the watchdog** (B-13: Telegram and a webhook are built and off; the owner chooses who is told, MONITORING.md section 9); **backup storage and retention** policy; the reverse proxy, domain and certificate.
6. Container images were built, started read-only and scanned locally in FM-7 (non-root, healthchecks, no secret files, fail-closed start, `/livez` 200 and `/readyz` 503 without dependencies). `orjson` is not installed since 2026-12-28 (`SECURITY_VERIFICATION.md`).
7. **FFmpeg licensing** for any media rendering in images (dev uses GPLv3 `imageio-ffmpeg`; not in the production image). The media image (target `media` of `apps/backend/Dockerfile`, Mission 44) builds FFmpeg from source without GPL or nonfree parts and encodes H.264 with OpenH264, so that the media worker can render. Which codecs the product uses and the patent/licence position stay an **owner decision** (D-9, T01 licence review), to be taken before that image is distributed.
8. **Formal gates:** T19 staging authorization, T47 independent gate, T50 named human GO, T51 single canary.
