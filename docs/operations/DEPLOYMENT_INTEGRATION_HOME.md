# Deployment integration readiness (home session 2026-12-21, lane D). PREPARED, NOTHING PURCHASED OR DEPLOYED

Status: sandbox, pre-T00 · written by an AI agent (home lane D) · **Production HOLD** (T19 staging → T47 independent
gate → T50 named human GO → T51 single exact canary; T48 later) · Live publishing OFF · Paid execution OFF.

No server was bought, no SSH session, cloud API, DNS change or certificate request was made. Everything below is
templates, code and local evidence. Local or synthetic evidence is **not** T13/T19/T22/T24/T26 acceptance evidence.
Companion documents: `VPS_DEPLOYMENT_PLAN.md` (sizing, providers, prices, decisions D-0..D-12), `DEPLOYMENT.md`
(procedure, migrations, restore), `CONFIGURATION.md`, `SECURITY_VERIFICATION.md`, `PRODUCTION_ACCESS.md` (Codex
branch; merge prepared and reviewed in `CODEX_BRANCH_REVIEW_3877fb3.md`, Mission 37 lane K), `DEPLOYMENT_GAP_ANALYSIS_M37.md`.

---

## 1. What changed in this lane (summary)

| Area | Before (office, 2a81d1b/f298cf5) | Now | Still open |
|---|---|---|---|
| Worker processes (F3) | Temporal workers only inside the API process, one throwaway queue per request | `python -m brain_nexus.workflows.worker_main run --role core\|media`: long-lived workers on **explicit queues `proto-core` / `proto-media`**, deterministic role guard, `/livez`, optional mTLS | **Mission 37 A2:** I-2 implemented (dispatch switch + dedup ids, tested); I-3 *partially* (one real render activity on the media queue; production pipelines still in the API) — see §10 |
| Media isolation (A14, R07-06) | none | media worker: own container, own limits (cpu/mem/pids), bounded tmpfs scratch, **no DB credential or route, no audit key, no provider/publish credential, no egress** on a single host; SV03 host template | FFmpeg licence + render image (D-9) |
| Network segmentation | `edge` + internal `data` | + internal `db` (PostgreSQL ↔ core worker only) and internal `temporal-rpc` (workers ↔ Temporal only); the core worker shares **no** network with backend/frontend/proxy | managed DB/Temporal → egress allowlist on the host firewall (I-9) |
| Ingress | host-installed Caddy template | + optional containerized Caddy overlay: **the only published ports** (frontend loopback port removed), non-root, no capabilities | domain/ACME/CAA (D-2), Caddy digest (D-10) |
| DB security | SCRAM + checksums | + TLS overlay: `hostssl`+SCRAM only, plain TCP rejected, TLS 1.3, `max_connections 50`; core worker refuses a superuser/BYPASSRLS role at start | private CA/cert issuance (D-13), API `PGSSLMODE` (I-6) |
| Watchdog (F4, T22) | local definition only (15 s/30 s, backend+frontend) | + external watchdog host template, **60 s cadence, services core/data/media, 3 missed → SEV1, ack 5 min**; fixes the compose.yml watchdog healthcheck defect via overlay | alert channel B-13; P2 host (D-0); named owners |
| Backup/restore (T24) | nightly backup template | + restore drill template (decrypt → `restore_verify.py` per DB in throwaway containers → drill metrics) + alerts for stale drill / drill over proposed RTO | backup storage + key custody (D-6), PITR tool (D-7), a measured drill |
| Monitoring | probes for backend/frontend/watchdog | + `blackbox-workers` prober (profile `workers`), `worker-health` job, worker/restore alerts | backend `/metrics` (I-8), alert delivery (B-13) |
| Validation | `deploy_check.sh`: compose renders | + `tools/ci/topology_check.py` (static invariants P1–P9, D1) wired into `deploy_check.sh` / CI; + `tools/ci/topology_up_check.sh` (local runtime check) | — |

### Defect found and fixed (without editing `infra/deploy/compose.yml`)

`watchdog` in `infra/deploy/compose.yml` runs the backend image and declares no healthcheck, so it inherits the
image's `HEALTHCHECK` (`http://127.0.0.1:8000/livez`). The watchdog serves on `:8090`, so the container would be
reported **unhealthy forever**. `topology/compose.workers.yml` overrides it with a `:8090/` check and also pins
`BN_PROVIDER_REAL_ENABLED=0` there. The proper fix belongs in `compose.yml` (owned by the Codex branch; I-1).

## 2. Topology (role → process → queue → networks)

```
 Internet ──443/80──> proxy (Caddy, non-root, only published ports)        [edge]
                         │
                         ▼
                  frontend :3000 ───────> backend API :8000 ──────────────┐ [edge] + [data]
                                            (in-process workers today)    │
 watchdog (local, :8090, mock sinks)  [edge]                              │
                                                                          ▼
 worker-core  (proto-core:  ContentTask + CentralBrain)  [db] [temporal-rpc]   postgres [data] [db]
 worker-media (proto-media: MediaProbe; render later)    [temporal-rpc]        temporal [data] [temporal-rpc]
   no DB, no secrets, no egress                                             (data, db, temporal-rpc: internal)

 SV03 MEDIA host:     worker-media only, Temporal over the mesh with mTLS, health on the mesh address
 P2 watchdog host:    external watchdog: core = public HTTPS, data = SV02 node-exporter, media = SV03 /livez
```

| Service | Image | Networks | Published | Holds | Limits (default) |
|---|---|---|---|---|---|
| proxy | caddy@digest (D-10) | edge | **80, 443** | ACME state dir | 0.5 cpu / 256 MiB |
| frontend | frontend@digest | edge | none with proxy overlay; `127.0.0.1:3000` without | frontend secrets file | 1 cpu / 1 GiB |
| backend | backend@digest | edge, data | none | app secrets file | 2 cpu / 2 GiB |
| worker-core | backend@digest | db, temporal-rpc | none | app secrets file (never migration) | 2 cpu / 2 GiB |
| worker-media | backend@digest (render image later) | temporal-rpc | none | **nothing** | 2 cpu / 2 GiB / 256 pids; SV03: 6 cpu / 16 GiB / 512 pids |
| watchdog | backend@digest | edge | none | state volume | 0.5 cpu / 256 MiB |
| postgres (bundled-db) | pgvector@digest | data, db | none | DB server secrets | 2 cpu / 4 GiB |
| temporal (bundled-temporal) | temporalio/server@digest (D-8) | data, temporal-rpc | none | persistence secrets | 1 cpu / 2 GiB (overlay) |
| migrate (job) | backend@digest | data | none | migration (admin) secrets, read-only backup dir | — |

Scaling notes (INFERRED; tune only after the R07-06 load test): API replicas need a sticky-free session store (sessions
are DB-backed, so horizontal API scaling is possible) and a shared object store; `worker-core` scales by replicas on
the same queue (Temporal distributes tasks); the media worker scales by `BN_WORKER_MEDIA_MAX_ACTIVITIES` first, then a
second replica (A7: two render workers of 4–6 threads, one transcription job). PostgreSQL `max_connections 50` with
pools of 5+5 per process (`infra/db.py`): API + core worker + Temporal stay well below it; re-check before adding
replicas.

## 3. Ready now (files)

| Path | What | Verified how |
|---|---|---|
| `apps/backend/src/brain_nexus/workflows/worker_main.py` | worker process per role, role guard, `/livez`, mTLS from files | 62 tests (§7) incl. real Temporal + throwaway DB |
| `apps/backend/src/brain_nexus/workflows/media_worker.py` | `MediaProbeWorkflow` (renderer status only; synthetic; publish BLOCKED) | tests + local runtime check |
| `infra/deploy/topology/compose.workers.yml` | worker-core, worker-media, `db`/`temporal-rpc` networks, Temporal limits, watchdog healthcheck fix | `topology_check.py` |
| `infra/deploy/topology/compose.workers-mtls.yml` | production worker identities (per-worker client cert dirs) | `topology_check.py` (production) |
| `infra/deploy/topology/compose.proxy.yml` | containerized Caddy; frontend port reset | `topology_check.py` |
| `infra/deploy/topology/compose.db-tls.yml`, `pg_hba.conf.example` | PostgreSQL TLS + hostssl/SCRAM only | rendered; server start with real certs NOT tested |
| `infra/deploy/topology/compose.media-host.yml`, `media-host.env.example` | SV03 project | `topology_check.py` (staging + production) |
| `infra/deploy/topology/compose.watchdog-host.yml`, `watchdog-host.env.example`, `watchdog.external.json.example` | external watchdog (T22) | template loads through the watchdog's own validator (test) |
| `infra/deploy/topology/topology.env.example`, `topology.production.env.example` | non-secret overlay variables | path rule (outside the repo) checked |
| `infra/deploy/backup/restore_drill.example.sh` | weekly sample restore drill (dry-run default) | dry-run logic only; not executed against real backups |
| `infra/deploy/monitoring/*` | `blackbox-workers`, `worker-health` job, restore-drill + worker alerts | `deploy_check.sh` renders the overlay with `--profile workers` |
| `tools/ci/topology_check.py` | static invariants (below) | negative tests for every invariant |
| `tools/ci/topology_up_check.sh`, `topology/compose.local-validate.yml` | local runtime check under a throwaway project | run 2026-12-21 (§7) |

Invariants enforced by `topology_check.py` on every rendered combination (staging, production; app host with and
without proxy + DB TLS; media host; watchdog host): **P1** only the proxy publishes a non-loopback port (host-role
projects: mesh address or loopback only) · **P2** DATA services publish nothing and are only on internal networks ·
**P3** the media worker shares no network with postgres/backend/frontend/proxy/watchdog/migrate, is only on internal
networks on the app host, has no env_file, passes the media guard · **P4** the core worker shares no network with
backend/frontend/proxy, never loads the migration secrets, passes the core guard · **P5** healthcheck, cpu+memory
limits, no-new-privileges, cap_drop ALL, no cap_add/privileged, read-only rootfs, non-root · **P6** no inline value for
a secret-like variable; template file paths outside the repository · **P7** `BN_PROVIDER_REAL_ENABLED=0` for every
backend-image service; digest-pinned images · **P8** no Docker socket in app projects · **P9** production cross-host
workers carry mTLS · **D1** Dockerfiles: digest-pinned bases, final-stage non-root `USER`, `HEALTHCHECK`, package
managers removed. Documented exceptions (7): postgres (read_only, cap_drop, non_root: official entrypoint drops to
uid 999), temporal (healthcheck, read_only, cap_drop, non_root: **PENDING D-8**, depend on the chosen server image).

## 4. Integration requirements (need code or branches outside this lane)

| ID | Requirement | Owner (role) | Depends on | Status |
|---|---|---|---|---|
| I-1 | Merge Codex `origin/infra/production-deployment` (3877fb3: frontend `BN_ENV` in compose.yml, deployed-mode access guards, locked production workflow). No file overlap with this lane; the overlays apply on top unchanged. Then move the watchdog healthcheck fix (§1) into compose.yml and drop it from the overlay. | Codex / L01 | **MERGED locally in M37 (`dfb5b69`; textually clean, deploy check OK, 341 frontend e2e passed; review `CODEX_BRANCH_REVIEW_3877fb3.md`); REVIEW_PENDING (named human)** |
| I-2 | **Dispatch switch** `BN_TEMPORAL_DISPATCH=inprocess\|queue` (default `inprocess`): in `queue` mode `CentralBrain.run` (`agents/central_brain/service.py`) and `SandboxService._run_workflow` (`sandbox/service.py`) start workflows on `proto-core` and wait for the result instead of building an in-process worker. Staging/production default `queue`. Tests: same workflow ids → no double execution (Temporal id reuse policy), worker down → request times out with a retryable error, never a duplicate reservation. | backend (Central Brain lane) | I-1 optional | **IMPLEMENTED + TESTED locally (M37 A2, §10); REVIEW_PENDING** |
| I-3 | Move media render/transcode/inspect activities onto `proto-media` (one-step ExecutionPlans per ADR-0053 stay in the API; the heavy FFmpeg call becomes the activity). Media worker then needs **write access to a media-only object-store prefix**: add a scoped credential name (e.g. `BN_MEDIA_S3_*`) to an explicit allowlist in the guard (reviewed change; `AWS_*_SECRET*` stays refused). | media lane | D-9, D-11 | **PARTIAL (M37 A2, §10):** queue routing, heartbeat, idempotent retry and the role guard exist and are tested with one real render activity (`media_render_clip`); the W08/W09/presenter pipelines still render in the API; output stays on the media host (no object-store credential, D-11) |
| I-4 | API Temporal client mTLS: `workflows/worker.connect()` has no TLS; reuse `worker_main.tls_config()` so the API and the workers share one loader. | backend | D-8 |
| I-5 | Temporal **server** mTLS + image + healthcheck (closes the 4 temporal exceptions in `topology_check.py`). | L01 | D-8, D-10, D-13 |
| I-6 | API DB TLS: put `PGSSLMODE=verify-full` + `PGSSLROOTCERT` in `backend.config.env` (libpq honours them; no code change expected) and mount the CA into backend/migrate; verify on staging that psycopg negotiates TLS (`pg_stat_ssl`). | L01 | D-13, compose.yml edit (Codex branch) |
| I-7 | Local watchdog definition (`infra/watchdog/deploy.json`, outside this lane) still probes only backend/frontend: add `worker-core`/`worker-media` `/livez` (the watchdog must join `temporal-rpc` or use the blackbox job). | T22 lane | — |
| I-8 | Backend Prometheus `/metrics` (request latency, Temporal task latency, reservation denials). Not present; probes and container metrics only. | backend | — |
| I-9 | Managed PostgreSQL or Temporal Cloud: internal networks cannot reach them. Use a non-internal network for the API/workers plus a host/provider firewall egress allowlist (Docker cannot filter egress per destination). | L01 | D-7, D-8 |
| I-10 | Caddy container healthcheck uses `wget` (present in the official Alpine-based image; **verify** with the chosen digest). | L01 | D-10 |
| I-11 | CI: `!reset` in `compose.proxy.yml` needs Docker Compose ≥ 2.24 on the runner (local: v5.1.3). | L00 | — |

## 5. Human decisions required (nothing here can be decided by an AI agent)

All of `VPS_DEPLOYMENT_PLAN.md` §13 still apply: **D-0** purchase authorization with an INR cap · **D-1** identity
provider · **D-2** domain, DNS, `console.` host, CAA, ACME contact · **D-3** region/data residency · **D-4** B-13 alert
channel and on-call owner/backup · **D-5** secret manager · **D-6** backup storage, retention, `age` key custody ·
**D-7** PITR tool, managed vs self-hosted DB + DBA review · **D-8** Temporal topology/image/mTLS · **D-9** FFmpeg/H.264
licence + render image · **D-10** T01 image lock (Caddy, Temporal server, monitoring images) · **D-11** object storage ·
**D-12** SV02/SV03 downsizing deviation. New in this lane:

| ID | Decision | Owner |
|---|---|---|
| D-13 | **Private CA** for internal TLS (PostgreSQL server cert, Temporal frontend + per-worker client certs): who operates it, key custody, rotation period, revocation. | L00/L01 + owner |
| D-14 | **Ingress mode**: host-installed Caddy (office template) or the containerized overlay (`compose.proxy.yml`). Both use the same Caddyfile. | L01 |
| D-15 | Whether a single staging host runs the media worker locally (`compose.workers.yml`) or staging also gets a small media host (closer to production). | Owner + L01 |
| Gates | **T00** signed H0, named owners/reviewers (B-03/B-04/B-05), **independent human review** of this lane, **T19 → T47 → T50 → T51** | Humans |

## 6. Exact integration order

1. Independent human review of this lane and of Codex 3877fb3 (no self-review).
2. Merge 3877fb3 (I-1); re-run `./dev.sh deploy check` (includes `topology_check.py`). Move the watchdog healthcheck
   fix into compose.yml.
3. ~~Implement I-2 (dispatch switch, default `inprocess`) with tests~~ (done locally, M37 A2, §10; needs human review);
   then I-4 (API mTLS loader). Run
   `./dev.sh test backend` and `tools/ci/topology_up_check.sh <image>` locally.
4. Owner decisions D-0, D-2, D-3, D-5, D-10, D-13, D-14 (needed before any staging host exists).
5. Staging host (configuration (a) of the plan): `bootstrap.example.sh` → secret files from the secret manager →
   `deploy_db.py provision` (DBA review) → pre-migration backup → `migrate` → `up -d --wait` with
   `compose.yml + topology/compose.workers.yml [+ compose.proxy.yml] [+ compose.db-tls.yml]`, `BN_TEMPORAL_DISPATCH=queue`.
6. Monitoring overlay with `--profile server --profile app-local --profile workers`; B-13 channel (D-4).
7. External watchdog host at provider P2 (`compose.watchdog-host.yml`), new state volume; prove notification receipt
   (T22 acceptance) once B-13 exists.
8. First nightly backup (D-6) and **a measured restore drill** (`restore_drill.example.sh`), W27 receipt by a named human.
9. I-3 + D-9 (render on the media queue), then SV03 host (`compose.media-host.yml`, mTLS, I-5) only when the R07-06
   load test on staging shows the need (P13: no purchase before measurement).
10. T19 staging evidence → T47 independent gate → T50 named human GO → T51 single exact canary. No step above
    authorizes production.

## 7. Evidence from this session (local, AI-run; not acceptance evidence)

- `bash tools/ci/deploy_check.sh`: both deploy templates valid (all profiles) and refuse a missing variable;
  monitoring overlay valid (profiles server, app-local, postgres, workers) and refuses a missing mesh address;
  `topology: OK (7 combinations, Dockerfiles checked, 7 documented exceptions)`.
- `BN_CI_PG_PORT=55444 BN_CI_TEMPORAL_PORT=57244 ./dev.sh test backend src/brain_nexus/tests/test_home_d_topology.py`:
  **62 passed** (guard, CLI exit codes, health endpoint, validator positive + 19 negative mutations, media host rules,
  Dockerfile checks, overlay shape, external watchdog template, media worker serves only `proto-media`, core worker runs
  ContentTaskWorkflow on `proto-core` to APPROVAL_PENDING (synthetic), superuser DB role refused, app role accepted).
- Related existing suites (`test_b96_deploy_safety`, `test_watchdog`, `test_watchdog_state`, `test_workflow`) together
  with the new file: **133 passed**.
- Backend image built locally from this branch (`docker build -f apps/backend/Dockerfile`, cached base layers; no push).
- `tools/ci/topology_up_check.sh brain-nexus-backend:<local tag>` under throwaway project `bn-topo-validate-<random>`:
  media worker uid 10001, read-only rootfs, `cap_drop [ALL]`, healthy, only on an internal network, guard clean;
  probe result `{"core_on_media_queue": "NOT_SERVED", "media_probe": {"publish": "BLOCKED", "renderer_status":
  "RENDERER_UNAVAILABLE", "role": "media", "synthetic": true}, "postgres_from_rpc_network": "UNREACHABLE"}`; project
  removed; `brain-nexus-dev` untouched (still `running(3)`).
- Trivy (`tools/ci/image_scan.sh`) of the locally built backend image: exit 0, 0 fixable HIGH/CRITICAL (§7.1).
- Not run: frontend image rebuild (frontend unchanged by this lane), PostgreSQL TLS start with real certificates,
  Temporal mTLS, Caddy with a real domain, any staging/production host, any external request.

### 7.1 Image scan

`tools/ci/image_scan.sh brain-nexus-backend:<local tag>` (Trivy 0.77.0 digest-pinned, offline image tar, public DB),
exit 0: Debian 13.8 OS packages **202 findings (HIGH 51, MEDIUM 72, LOW 68, UNKNOWN 11), fixable 0**; Python packages
0 findings; temporalio Cargo locks 0 findings. Same profile as the office FM-7 scan (no Debian fix available for the
remainder; acceptance of residual CVEs is the owner decision recorded in SECURITY_VERIFICATION.md). Not a release scan:
the release image must be built and scanned by CI from the reviewed commit.

## 8. Decisions made without explicit guidance (PROPOSED; owner/L00 acceptance and independent review pending)

| ADR | Decision | Status |
|---|---|---|
| ADR-0065 | Temporal workers run as separate processes per role (`worker_main --role core\|media`) on fixed, prefixed task queues (`proto-core`, `proto-media`). A deterministic role guard refuses to start a worker holding anything its role must not hold (names only reported): publish/provider credentials in any worker; DB admin/migration credentials in core; any DB or audit setting in media; paid enablement or live publishing anywhere; production without Temporal mTLS. The core worker refuses a superuser/BYPASSRLS DB role at start. The API keeps in-process workers until a dispatch switch is reviewed. | PROPOSED |
| ADR-0066 | Deployment network segmentation: only the proxy publishes ports (frontend loopback otherwise); PostgreSQL, Temporal and both workers are only on internal networks (`data`, `db`, `temporal-rpc`); the core worker shares no network with the API/frontend/proxy; the media worker shares none with PostgreSQL. `tools/ci/topology_check.py` enforces this and the container hardening (non-root, read-only, no capabilities, limits, healthchecks, digest pins, secrets by file) in CI, with explicit reasoned exceptions only. | PROPOSED |
| ADR-0067 | Operations templates: an external watchdog definition (60 s, core/data/media, 3 missed → SEV1, ack 5 min) for a separate failure domain; a weekly restore drill that decrypts an off-host archive and runs `restore_verify.py` per database with freshness/duration metrics; an optional non-root, capability-free Caddy container (namespaced `ip_unprivileged_port_start` sysctl instead of NET_BIND_SERVICE); PostgreSQL `hostssl`+SCRAM only with TLS 1.3. | PROPOSED |

These ADRs are recorded here; adding them to `DECISIONS.md` is left to the integrator (shared file).

## 9. Rollback

Everything is additive. To back out: drop the overlay files from the `docker compose -f …` command line (the base
`infra/deploy/compose.yml` behaves exactly as before), remove `topology_check.py` from `deploy_check.sh`, and stop the
worker containers (`docker compose … stop worker-core worker-media`); no data, volume or schema is created by this lane
(the external watchdog host and monitoring overlay create only their own named volumes, never removed by templates).
The worker module is not imported by the API; deleting it changes no API behaviour.

## 10. Mission 37 lane A2 update: distributed worker execution (I-2 implemented, I-3 partial; sandbox, pre-T00)

Written by an AI agent (Mission 37 lane A2). Local evidence only (throwaway Temporal/Postgres of
`./dev.sh test backend`); not T13/T19 acceptance evidence. **REVIEW_PENDING** (independent human review required).
Short operator note: `docs/sandbox/M37_A2_DISTRIBUTED_WORKERS.md`.

**I-2 — implemented.** `workflows/dispatch.py` is the single start path for `SandboxService._run_workflow` and
`CentralBrain.run`:

- `BN_TEMPORAL_DISPATCH=inprocess|queue` (settings layer `load_worker_config`). Development/test default `inprocess`;
  staging/production default `queue`, and the API **refuses** `inprocess` there. In `queue` mode the API starts the
  workflow on `BN_TEMPORAL_CORE_QUEUE` (default `proto-core`) and waits up to `BN_TEMPORAL_DISPATCH_TIMEOUT_S`; no
  worker is built in the API. A deployment that sets `queue` (or is staging/production) **must** run
  `worker_main --role core` (`topology/compose.workers.yml`), otherwise every workflow request returns 503 retryable.
- Deterministic workflow ids: content requests `sandbox-content-<sha256(tenant, op, Idempotency-Key)[:40]>` (was a
  random UUID; the request id is now derived from it); Central Brain keeps `central-brain-<execution_id>`, already one
  execution per (tenant, key) by the store's unique constraint.
- Dedup policy: `id_conflict_policy=USE_EXISTING` (a duplicate while the run is open attaches to it) +
  `id_reuse_policy=REJECT_DUPLICATE` (after close the id is never reused; a duplicate reads the stored result or failure).
  The request fingerprint is stored in the workflow memo; attaching with a different fingerprint is a 409
  `IDEMPOTENCY_CONFLICT`, never a silent wrong result.
- Worker down: the API answers `503 WORKFLOW_UNAVAILABLE retryable=true`; the run stays open; the retry with the same key
  attaches to it once a core worker polls (tested: one execution, one spend reservation).
- In-process mode uses a queue derived from the workflow id (`proto-inprocess-<hash>`), so a retry after an API crash
  resumes the open run instead of waiting on a queue nobody polls.

**I-3 — partial (honest scope).** New `DistributedRenderWorkflow` (core queue) runs `core_plan_render` (core) →
`media_render_clip` (**`task_queue` = media queue**, heartbeat every `BN_WORKER_HEARTBEAT_S`, `heartbeat_timeout`
`BN_WORKER_HEARTBEAT_TIMEOUT_S`, retry ≤ 5) → `core_accept_render` (core). `media_render_clip` is a real FFmpeg render of
a short synthetic clip (sandbox GPL build, D-9), idempotent per `render_key` (atomic output + manifest under
`BN_MEDIA_SCRATCH_DIR`; a retry reuses a valid manifest). Not done: moving the W08/W09/presenter/audio pipelines (they
still render inside the API), an object-store credential for the media worker (D-11), and an API route to start
`DistributedRenderWorkflow` (needs a contract change; entry point today is `workflows.distributed.start_distributed_render`).

**Worker runtime (`worker_main`).** Registration guard `check_registration`: a core worker refuses any media activity
or workflow and a media worker refuses any core one (and both refuse unlisted names) → exit 3 before connecting.
Bounded concurrency (`max_concurrent_activities`, `max_concurrent_workflow_tasks`, thread pool = activity limit),
identity `<role>:<pid>@<host>` (visible in Temporal history), `/livez`+`/readyz` (unchanged: 200 only while polling),
new `/status` and optional `--status-file`/`BN_WORKER_STATUS_FILE` (starting → polling → draining → stopped). Graceful
shutdown on SIGTERM/SIGINT (+ SIGBREAK on Windows): stop polling, give in-flight activities
`BN_WORKER_GRACEFUL_SHUTDOWN_S` (default 30 s; the compose `stop_grace_period` is 60 s core / 120 s media host), then
cancel; exit 0.

**Tests** (`src/brain_nexus/tests/test_m37_a2_distributed_workers.py`, 19): settings fail-closed; id determinism;
registration guard both directions; status endpoint/file; concurrent duplicate dispatch → one execution and one
reservation, closed-run attach, fingerprint conflict; API in `queue` mode → 503 retryable without a worker, then the
retry runs on the real core worker factory (history shows the core queue and `core:<pid>` identity), 409 on body change;
**distributed topology** with the media worker as a separate OS process (history: `media_render_clip` on the media
queue started by `media:<pid>`, core activities by `core:<pid>`); **crash recovery** (hard-kill the media worker after
the render is durable, restart another one: the activity resumes after the heartbeat timeout on the new worker, reuses
the output, exactly one render in the ledger, one workflow execution); **graceful shutdown** (signal during an
activity: state `draining`, the activity finishes on the same worker, exit 0, state `stopped`).

**Results (2026-12-22, Windows host, AI-run, local only):**
`BN_CI_PG_PORT=55452 BN_CI_TEMPORAL_PORT=57252 ./dev.sh test backend src/brain_nexus/tests/test_m37_a2_distributed_workers.py`
→ 19 passed (41.7 s, no skips: the sandbox FFmpeg wheel was available); full
`BN_CI_PG_PORT=55452 BN_CI_TEMPORAL_PORT=57252 ./dev.sh test backend` → **2858 passed** in 3962.6 s (1:06:02; host shared
with three other test sessions). The graceful-shutdown test used `CTRL_BREAK_EVENT`; the POSIX `SIGTERM` path is not yet
exercised on a Linux host.

**Rollback:** set `BN_TEMPORAL_DISPATCH=inprocess` (development) — behaviour equals the previous in-process path except
the deterministic content workflow id; revert the A2 commits to restore random ids. No schema, migration or contract
change.
