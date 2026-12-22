# Deployment gap analysis: CORE / DATA / MEDIA / watchdog (Mission 37 lane K, 2026-12-22)

Status: sandbox, pre-T00 · AI analysis · Production **HOLD** · nothing purchased, provisioned or deployed. Baseline:
`VPS_DEPLOYMENT_PLAN.md` (target topology, decisions D-0..D-12) and `DEPLOYMENT_INTEGRATION_HOME.md` (lane D state,
I-1..I-11, D-13..D-15), on `development/dec21-home` @ dcd3840 plus the Codex merge (`CODEX_BRANCH_REVIEW_3877fb3.md`).

Legend: **DONE** = template/code exists and is statically validated (`./dev.sh deploy check`), **not** proven on a
host · **PARTIAL** = some pieces exist, named gaps remain · **MISSING** = nothing usable yet. No row is production
evidence; T19 → T47 → T50 → T51 apply to all.

| # | Area | Status | Exists (files) | Gap / next step (owner) |
|---|---|---|---|---|
| 1 | Private networking | PARTIAL | Docker internal networks `data`, `db`, `temporal-rpc` (`infra/deploy/compose.yml`, `topology/compose.workers.yml`); topology_check P1–P4; `host/bootstrap.example.sh` installs `wireguard-tools` and opens 51820/udp for peers; monitoring binds `BN_MESH_BIND_ADDR` only | No WireGuard peer/interface config template or key-custody procedure; provider VPC not chosen (D-3, P1/P2). Managed DB/Temporal egress allowlist (I-9). |
| 2 | Worker processes | PARTIAL | `workflows/worker_main.py` (`--role core|media`, guard, `/livez`, mTLS loader); `topology/compose.workers.yml`, `compose.media-host.yml` | API still runs in-process workers (I-2 dispatch switch) — owned by the worker lane, not touched here. SV02 ingestion/analytics workers do not exist. |
| 3 | Temporal task queues | PARTIAL | `proto-core` (ContentTask + CentralBrain), `proto-media` (MediaProbe) | Render/transcode activities not on `proto-media` (I-3, D-9); no `ingest` queue for SV02; API client mTLS (I-4); server mTLS + image + healthcheck (I-5, D-8). |
| 4 | Reverse proxy | DONE (template) | `proxy/Caddyfile.example` (host Caddy), `topology/compose.proxy.yml` (container, only published ports) | Choose mode (D-14); Caddy digest (D-10); `wget` healthcheck on the chosen digest (I-10). |
| 5 | HTTPS readiness | PARTIAL | ACME automatic certs, HTTP→HTTPS, HSTS `max-age=300`, webhook path 404 (Caddyfile); cert-expiry alert rule; T13 frontend Origin check (Codex merge) | No domain/DNS/CAA/ACME contact (D-2); HSTS ramp-up after verification; T26 external expiry check; HeyGen webhook receiver + secret pending public ingress. |
| 6 | Object storage | PARTIAL | `media/s3_store.py` (SigV4, https-only, sha256-verified, tenant/brand-scoped keys); backup mirror in `backup/backup.example.sh`; **this lane:** S3 selection shapes in `backend.config.env.example` | No provider/bucket (D-11); key names not yet in a secrets template (worker guard interaction, I-3); read-only backend container needs s3 (or a mounted root) for media. |
| 7 | DB access controls | PARTIAL | forced RLS (migrations + catalog test), owner/app roles (`deploy_db.py provision`), SCRAM + checksums, `topology/compose.db-tls.yml` + `pg_hba.conf.example` (hostssl only, TLS 1.3), core worker refuses superuser/BYPASSRLS, migration creds only in `migrate` | API `PGSSLMODE=verify-full` (I-6); private CA (D-13); DBA review of provision (D-7); TLS never started with real certs. |
| 8 | Secrets | PARTIAL | file-based env outside repo (`secrets/*.env.example`, names only), topology_check P6, `tools/ci/secret_scan.py`, provider keys by vault ref (ADR-0054); deployed frontend ignores dev tokens (Codex merge) | Secret manager (D-5); rotation procedure; K-S1 (image-level fail-closed `BN_ENV`). |
| 9 | Monitoring / alerting | PARTIAL | `monitoring/compose.monitoring.yml` + Prometheus/Alertmanager/blackbox/Alloy configs, alert rules (RAM, disk, readiness, backup age, cert, workers, restore drill) | Alertmanager receiver `null` until B-13 (D-4) — alerts are **not delivered**; no backend `/metrics` (I-8); monitoring image digests (D-10). |
| 10 | Backup / restore | PARTIAL | `backup/backup.example.sh` (+ timer), `backup/restore_drill.example.sh`, `scripts/restore_verify.py`, pre-migration backup enforced by `deploy_db.py migrate` | Backup storage + `age` key custody (D-6); PITR/WAL tool (D-7); no measured drill → RPO/RTO remain proposals; W27 receipt by a named human. |
| 11 | Resource limits | PARTIAL | cpu+memory on backend, frontend, watchdog, postgres (compose.yml); workers, Temporal (compose.workers.yml); media pids 256/512; topology_check P5 | Base `compose.yml`: no limits for the one-shot `migrate` job and no `pids` limits on backend/frontend/watchdog. **Not changed** here to avoid colliding with Lane A1's compose.yml edit; proposed follow-up: `migrate` `{cpus: "1.0", memory: 1g}`, `pids: 512` on backend, `256` on frontend/watchdog, then re-run `./dev.sh deploy check` and `test_fm7_security`. Limits are unmeasured (R07-06 load test). |
| 12 | Healthchecks | PARTIAL | backend `/readyz`, frontend (image HEALTHCHECK), postgres `pg_isready`, workers `/livez`, proxy, watchdog `:8090/` via overlay | Watchdog healthcheck in base compose.yml (**Lane A1**); Temporal server healthcheck (I-5/D-8, documented exception). |
| 13 | Rollback | PARTIAL → template added | `DEPLOYMENT.md` §4 (digest redeploy, schema rule); `production.yml` locked; **this lane:** `infra/deploy/release/rollback.example.sh` + `releases.tsv.example` | Release ledger writer (CI/release step, after T47 design); rehearsal on staging; image digests retained (keep last three) in the registry (registry choice pending). |
| 14 | Disaster recovery | PARTIAL | external watchdog at P2 (`topology/compose.watchdog-host.yml`), off-host encrypted backups at P2, monthly full isolated restore described (VPS plan §8.2), rollback/exit (VPS plan §14) | No DR runbook with a timed host-loss sequence (proposed below); no HA (A6: three servers are not HA); RTO 2 h unmeasured. |
| 15 | Scaling | PARTIAL | scaling notes (DEPLOYMENT_INTEGRATION_HOME §2: DB-backed sessions allow API replicas; `worker-core` replicas on one queue; `BN_WORKER_MEDIA_MAX_ACTIVITIES`); `max_connections 50` with 5+5 pools | No load test (R07-06); no replica templates; per-tenant/brand quota and noisy-neighbour controls for multi-client load not specified in deployment; connection budget must be rechecked before adding replicas. |

## What this lane added (validated with `./dev.sh deploy check`)

- `infra/deploy/release/rollback.example.sh`: application rollback to a **previously approved** release from a ledger
  outside the repo. Dry-run default (no docker call). Refuses: non-digest image references, unknown or duplicated
  release ids, ledger lines without an approval reference, overlays outside the application-host set, production
  without `BN_ROLLBACK_APPROVAL_REF`, live mode without `BN_ROLLBACK_CONFIRM=rollback-<env>-<release_id>`, and a DB
  schema revision different from the target's (that is a restore, not a rollback). Never runs `down`, `-v`, the
  `migrate` profile or a downgrade; reads only `BN_DEPLOY_ENV` from the env file (never sources it).
- `infra/deploy/release/releases.tsv.example`: ledger format with all-zero placeholder digests (no real release).
- `tools/ci/deploy_check.sh`: `bash -n` + dry-run acceptance + six refusal cases for the template.
- `infra/deploy/backend.config.env.example`: commented S3 media store shapes (no values shipped; keys stay in secrets).

Live mode was **not** executed (no host exists); only the dry run and the refusals were exercised.

## Proposed DR runbook outline (PROPOSED; owner/L01 acceptance needed; not executed)

1. Detect: external watchdog (P2) 3 missed → SEV1; on-call (D-4) acknowledges in 5 min.
2. Freeze: keep live publishing OFF (already OFF); engage kill switches; close ingress (Caddy maintenance).
3. Decide: host recoverable → restart/rollback (`rollback.example.sh`); host lost → rebuild.
4. Rebuild: new host from the same provider image → `bootstrap.example.sh` → secret files from the secret manager →
   newest verified archive from P2 (`restore_drill.example.sh` flow, but into the new instance) → `deploy_db.py
   status`, `audit-verify`, `post-restore --confirm-restored` → start the last approved digests from the ledger.
5. Verify before reopening ingress: `/readyz`, sign-in, role denial, brand isolation, approvals, worker health,
   publishing disabled (PRODUCTION_ACCESS.md list). A named human records the timed result (RTO evidence) as W27.
6. Afterwards: re-apply provider-key revocations made after the backup; post-incident review.

## Mission 38 lane H updates (2026-12-22; template/tooling only, nothing deployed)
- #11 Resource limits: `migrate` `{cpus 1.0, memory 1g, pids 256}`; `pids` 512 backend / 256 frontend / 128 watchdog
  in `compose.yml` (deploy check + topology P5 OK). Still unmeasured (R07-06).
- #9 Monitoring: `worker-ready` probes (`/readyz` = polling) with `BrainNexusWorkerNotPolling`,
  `BrainNexusTaskQueueWithoutWorker`, `BrainNexusWorkerReadinessMetricMissing`, `BrainNexusWatchdogDown`; Alloy parses
  the backend's JSON log lines (labels `level`, `event` only). Rules YAML-parsed only: no promtool (no pinned
  Prometheus image chosen, D-10). Alerts still not delivered (receiver `null`, D-4). Backend `/metrics` still missing (I-8).
- #10 Backup/restore: synthetic local drill on throwaway containers passed (`RESTORE_DRILL_M38_LOCAL.md`); templates
  read env files literally. Off-host storage, `age` custody, PITR and a measured RTO remain open.
- #13 Rollback: placeholder ledgers/approvals refused, ledger-bound recovery evidence (K-S6 partial), 17 refusal
  cases in `deploy_check.sh`. Release-ledger writer and staging rehearsal remain open.
- #8 Secrets: K-S1 done (central); `secrets/frontend.env.example` documents that no frontend secret is needed.
- New: K-S4 compose-time `BN_DEPLOY_ENV` allowlist; LF line endings enforced for deploy files.
