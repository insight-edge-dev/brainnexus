# VPS deployment plan: staging/pilot and production sizing (PREPARED, NOTHING PURCHASED OR DEPLOYED)

Status: sandbox, pre-T00 · prepared 2026-12-21 by an AI agent (lane V) · **Production HOLD** (T19 staging → T47
independent gate → T50 named human GO → T51 single exact canary; T48 later) · Live/paid OFF.

Nothing here buys a server, opens an account, authorizes spend or a deployment. Under the RC4 baseline every server
purchase is a **separate written human authorization** (PROCUREMENT_MATRIX_V501 P13 `HOLD_CONDITIONAL`, "No purchase
now"; QA501-Q05-03 "paid servers/GPU held pending measured bottleneck and separate human authorization"). This
document gives the owner what they need to make that decision. Prices were read from the providers' official public
pricing pages on 2026-12-21; anything not read there is marked **UNVERIFIED**. Statements derived by the author rather than
quoted from a source are marked **INFERRED**.

Companion documents: `docs/operations/DEPLOYMENT.md` (deploy procedure, migrations, restore),
`docs/operations/CONFIGURATION.md` (variables, secrets), `docs/operations/SECURITY_VERIFICATION.md` (images, CVEs).
Templates added with this plan: §12.

---

## 1. Decision summary (for the owner)

1. **The authoritative production topology is three servers, plus an independent watchdog in a separate failure
   domain, plus external object storage and off-host backups.** One VPS does **not** satisfy it (§2). The reference
   H0 validator explicitly rejects anything other than exactly three servers meeting the SV01–SV03 minima.
2. **Measured load today is far below the SV02/SV03 minima** (§3). The app is a modular monolith whose API, in-process
   Temporal workers and media rendering currently run in a single backend process. Production servers bought today would sit
   idle until T19 → T47 → T50 complete, and the reference says to measure before buying (P13, R07-06, Q05).
3. **Recommendation for a purchase today: only configuration (a), the minimum staging/pilot set** (§9.1): one
   CORE-class host (≥4 vCPU / ≥12 GB / ≥250 GB, so it can later serve as staging or as SV01), one micro watchdog host
   at a **different provider**, one S3-compatible bucket in-region, one off-host backup bucket at the other provider.
   About **USD 100–168 / INR 9,237–15,517 per month** before tax (§10).
4. **Buy configuration (b), the recommended production set** (§9.2), only when T19 staging evidence is near
   complete and a load test (R07-06, TR19-01) has been run on (a). Estimated **USD 768–1,240 / INR 70,937–114,533 per month**
   before tax, including a retained separate staging host.
5. Region: India (DigitalOcean Bangalore BLR1 or AWS Lightsail Mumbai). Hetzner Singapore is the non-India alternative.
   Whether client data must stay in India is an owner/legal decision (DPDP; §11, D-3).

---

## 2. Authoritative requirements (with sources)

Precedence per `AGENTS.md`. Paths are relative to `reference/`. Nothing under `reference/` was modified.

| # | Requirement (quoted or closely paraphrased) | Source |
|---|---|---|
| A1 | Scope: 7 WhatsApp channels (840 updates/month, 168 motion/video) + 3 YouTube channels (180 Shorts + 24 long-form/month); other platforms OFF. Planning targets, not delivery commitments. | `current_handoff/CLIENT_SCOPE_CONFIRMATION.md` |
| A2 | Exact production sequence T19 → T47 → T50 → T51, T48 later. | same; `TEAM_REQUIREMENTS_TREE_RC3.json` `criticalGateOrder` |
| A3 | **T13 Infrastructure deployment** (P0, L01, owner A45, deps T01 T02 T05): "Three servers: CORE 12GB, DATA 32GB, MEDIA 64GB. Private mesh, least privilege, TLS ingress, service identity, secret vault, pinned images, checkpoints, health probes. Docker sandbox starter only; validate hardware and rollback before deploying production." Acceptance: "Load and restore drill, CPU/RAM/disk budget, network denial, no exposed database, verified secret injection" + QA501-Q05-03. Fallback: "No production publish if critical infrastructure is unverified." | RC3 tree `executionTasks[T13]` |
| A4 | **Q05 decision**: "No GPU reservation or new server now. Start on verified existing 12 GB resource only for lightweight development; heavy inference/media separate. Cloud GPU is conditional after a measured bottleneck, written cap and separate purchase approval." | RC3 tree `teamDecisions` Q05 |
| A5 | **QA501-Q05-03** RESOURCE_INVENTORY (T13): "Existing authorized resource inventory; paid servers/GPU held pending measured bottleneck and separate human authorization." | RC3 tree `teamQueryTree.leaves` |
| A6 | **Part 19 "Three-server topology"**: "CORE current 12 GB target 4–8 vCPU/250 GB NVMe; DATA 32 GB/8 vCPU/1 TB; MEDIA 64 GB/16 vCPU/1 TB; Ubuntu 24.04 LTS target. Total 108 GB RAM, 28–32 vCPU, 2.25 TB+ storage proposed." "Concurrency": "CORE no heavy render/local LLM; DATA 2 ingestion workers, 1 batch, 1 local model; MEDIA 2 CPU render workers and 1 transcript." "Recovery": "Proposed RPO 15 min with continuous WAL archive and RTO 2h subject to restoration test; three servers are not HA." | `…/V501_LOCKED_BASELINE/BRAIN_NEXUS_Master_Specification_V501.json` chapters[18] (Part 19); requirements **R19-01** (validate server resources, no heavy operation on core), **R19-02** (restore backup, reconcile receipts), **R19-03** (scoped services and monitoring) |
| A7 | `servers[]` **SV01 NEXUS CORE**: 12 GB, "4 vCPU minimum; target 8", "250 GB NVMe minimum", "Ubuntu 24.04 LTS or existing supported equivalent"; services PostgreSQL + pgvector, FastAPI API, Temporal, Valkey optional, web/SSE; limits "Reserve at least 2 GB OS and 2 GB emergency headroom; target database 3 GB, runtime/API 2 GB, orchestration 2 GB, cache/telemetry 1 GB"; "Initial DB max connections 50; pool at 10–20; alert RAM >80% sustained, disk >75%; no large local model or media render here"; "External durable object storage". **SV02 NEXUS DATA**: 32 GB, 8 vCPU, 1 TB NVMe, Ubuntu 24.04 LTS (collectors, Polars/DuckDB, queue workers, OCR/embeddings, optional llama.cpp). **SV03 NEXUS MEDIA** (P1): 64 GB, 16 vCPU, 1 TB NVMe, Ubuntu 24.04 LTS, GPU optional "cloud-first on Mission 72" (FFmpeg/FFprobe, Pillow, OCR, Faster Whisper; "2 CPU render workers, each max 4–6 threads; one transcription job"). | Master Specification V501 `servers[]` |
| A8 | Reference H0 validator: `CAPACITY_MIN={'SV01':(4,12,250),'SV02':(8,32,1000),'SV03':(16,64,1000)}` (vCPU, GB RAM, GB disk); `servers.exact_three`; each server needs `actualOS`, unique `privateEndpointRef`, unique `backupRef`, `failureDomainRef`, `capacityEvidenceRef`; **a server's `failureDomainRef` must differ from the watchdog's**; watchdog `cadenceSeconds == 60`, `expectedServices ⊇ {core, data, media}`, fresh `notificationVerifiedAt`. | `…/V501_LOCKED_BASELINE/runtime/preflight.py` lines 10–11, 140–160 |
| A9 | **T22 / R21-03** watchdog: "External failure domain probes CORE/DATA/MEDIA and alert delivery. 60s heartbeat, 2 missed degraded, 3 P0; group incidents, suppress cascades; team ack P0 5m/P1 15m, escalate to backup owner then founder". Acceptance: "Total primary outage still detected by independent watchdog". | RC3 tree T22; Master Spec Part 21 |
| A10 | **T24 / R21-05** backup: "Proposed RPO 15m/RTO 2h only after measured drill; nightly checks, weekly sample restore, monthly full isolated restore". Acceptance: "Recover from host loss without duplicate external effects". Part 19: "Offsite encrypted object storage/backups, restore drill and ledger reconciliation." **R11-04**: tested backups/restore, kill switch, incident owner. | RC3 tree T24; Master Spec Parts 11, 19 |
| A11 | **T26** TLS, DNS and endpoint availability: automated certificate renewal, external DNS/HTTPS checks, "no direct public database". | RC3 tree T26 |
| A12 | **T28** capacity: "RAM>80% sustained, disk>75%, capacity forecasts, worker heartbeat, zero-volume anomaly … measure actual baseline before tuning." | RC3 tree T28 |
| A13 | **T19** staging is distinct from production: "Stage is staging, not production; no live action or native production receipt"; production receipts are not valid staging evidence. | RC3 tree T19 |
| A14 | **R07-06** (P0): "Benchmark 12 GB prototype and isolate render workloads"; "12 GB RAM is prototype capacity only with external authorized inference and bounded concurrency … Isolate heavy video rendering from control plane." | Master Spec Part 7 |
| A15 | **P10** Cloud GPU `HOLD_CONDITIONAL` ("no GPU provision now"); **P11** Managed monitoring `SELF_HOST_FIRST` ("Use OTel, Prometheus, Grafana, Loki, Langfuse and separate watchdog … verify alert delivery, independent heartbeat and restore"); **P13** Dedicated VPS `HOLD_CONDITIONAL` ("production reference SV01/SV02/SV03 from V4.9 only. No purchase now. Quote and measured CPU/RAM/IO/storage/egress capacity after final scope. Keep separation"). | `…/V501_LOCKED_BASELINE/PROCUREMENT_MATRIX_V501.md` |
| A16 | T25 digital asset and renewal inventory: "Inventory every host, domain, SSL … storage, backup and notification dependency … no unsanctioned purchases." | Master Spec Part 22 |

Project decisions in force (all PROVISIONAL-DEV or PROPOSED, not formally accepted): ADR-0012 (Garage is dev-only,
AGPL-3.0; staging store deferred to T13), ADR-0024 (watchdog is its own process in a separate failure domain; mock
sinks until B-13), ADR-0027 (one image for all environments; staging/production fail closed), ADR-0049/0055 (digest
pins, backup-before-migrate, restore drill, post-restore session revocation). Blocker **B-06**
(`docs/h0/BLOCKERS_REGISTER.csv`): "No staging/production infrastructure (Bible T13 …)".

### 2.1 Findings that affect the purchase

- **F1. Single VPS ≠ production.** A1–A8 require three servers plus an external watchdog failure domain. A single host
  can only be a staging/pilot environment, and it must say so.
- **F2. Purchase needs its own authorization.** A4/A5/A15 say no server purchase without a separate human authorization
  backed by measurement. The owner can give that authorization. This document does not give it.
- **F3. The application cannot yet use three servers** (INFERRED from the code at commit 2680c77). The backend runs the
  Temporal workers in-process (`workflows/worker.py`, `workflows/central_brain.py` build workers; there is no standalone
  worker entrypoint). Media rendering runs in the backend. The production image contains **no FFmpeg**, because the
  licence decision is pending (DEPLOYMENT.md §7 item 7; ADR-0048). Most SV02 DATA services (collectors, DuckDB analytics,
  local inference) are not implemented. Before SV02/SV03 have real work, engineering must add a worker entrypoint with
  separate task queues (render, ingestion), decide FFmpeg licensing and build a render image. That work is T13 scope.
- **F4. Watchdog template vs reference validator.** `infra/watchdog/deploy.json` probes `backend-api` (15 s) and
  `frontend-web` (30 s) on the same host. The reference validator expects `cadenceSeconds == 60`, expected services
  `core`, `data`, `media` and a failure domain different from every server (A8, A9). The production watchdog needs a new
  definition (new state volume; registered definitions are immutable) on the external host. This document does not change it.

- **Update (home lane D, 2026-12-21).** F3: a standalone worker entrypoint with explicit queues `proto-core` /
  `proto-media` and an isolated media worker template now exist; the API does not dispatch to them yet and render
  activities are not on the media queue (integration items I-2, I-3). F4: an external watchdog definition with
  60 s cadence and services core/data/media is templated. See `docs/operations/DEPLOYMENT_INTEGRATION_HOME.md`.

---

## 3. Measured resource use (office host, 2026-12-21; AI-run, not capacity evidence)

All figures are **idle sandbox** values on a Windows/WSL2 dev host (24 logical CPUs). There is **no load test** yet
(R07-06 and TR19-01 are still to be done), so these numbers show the order of magnitude only.

| Component | Measurement | How |
|---|---|---|
| PostgreSQL 16 + pgvector (dev) | 63.8 MiB RSS; data dir **87 MB** (all DBs, of which `pg_wal` 33 MB; largest DB 16 MB) | `docker stats --no-stream`; `docker exec … du -sh /var/lib/postgresql/data` |
| Temporal (dev server image `temporalio/temporal:1.10.1`, SQLite) | 167.2 MiB RSS (1 GiB limit); volume 77.7 MB | `docker stats`; `docker system df -v` |
| Garage object store (dev) | 25.2 MiB RSS | `docker stats` |
| Backend (uvicorn + in-process workers) | ~174 MiB working set | `tasklist` PID from `.run/backend.pid` |
| Frontend (Next.js) | ~95 MiB working set | `.run/frontend.pid` |
| Watchdog | ~35 MiB working set | `.run/watchdog.pid` |
| **Total idle** | **≈ 0.56 GiB** | sum |
| Dev images | pgvector 647 MB, temporal 180 MB, garage 97 MB (the production backend/frontend images were built on the laptop, not here) | `docker images` |
| Synthetic media render, full demonstration set (33 files: Shorts 9:16 17.2 s, long-form 16:9 1080p **72 s**, carousel slideshow, statics, thumbnails, voiceover) | **25 s wall** for the whole set (FFmpeg `-threads 1` deterministic, libx264 `veryfast` CRF 23); output 53 MB including the content-addressed store copy | `apps/backend/scripts/render_samples.py --out <scratch>` (synthetic only, nothing published) |
| Rendered sizes (synthetic flat graphics) | long-form 72 s MP4 **2.05 MB** (≈ 228 kbit/s) + WAV 13.8 MB; Shorts 17.2 s MP4 0.59 MB + WAV 3.3 MB; previews 0.18–0.70 MB; statics 30–110 KB | file sizes in the scratch output |
| Earlier laptop figure | "A full 1920x1080 72 s W08 render takes about 25 s" | `docs/sandbox/B8_C_media.md` |

Profiles in code: Shorts 1080×1920, 30 fps, ≤ 60 s (`skills_video.SHORTS_PROFILE`); long-form 1920×1080, 30 fps,
61–1800 s (`skills_longform.LONGFORM_PROFILE`); media retention default 90 days in the sandbox, production
`PENDING_OWNER` (`media/lifecycle.py`).

### 3.1 Workload projection for the client scope (INFERRED)

The assumptions are labelled; replace them with measurements after the first real pilot.

| Item | Assumption | Monthly volume |
|---|---|---|
| Shorts | 180 × 45 s average | 8,100 s |
| Long-form | 24 × 10 min average (profile allows up to 30 min) | 14,400 s |
| WhatsApp motion | 168 × 30 s | 5,040 s |
| **Video output** | | **27,540 s ≈ 7.7 h/month** |
| Statics/carousels/thumbnails | ~672 WA statics + 204 thumbnails + carousel slides ≈ 1,000–1,500 images | 0.1–0.5 GB |

**Render CPU.** Synthetic slide-style content measured about 0.35 CPU-s per output second (25 s for 72 s). Real footage
with overlays, at an assumed 1–2 CPU-s per output second, with 2× re-renders, comes to ≈ 15–31 CPU-hours a month, about
1 CPU-hour a day. Delivery transcodes (`-threads 4`) add little. **A 4-vCPU host can absorb today's render load.** SV03's
16 vCPU/64 GB covers spec'd but unimplemented workloads (Faster Whisper transcription, OCR, parallel render workers).
Provider-generated media (HeyGen avatar video, OpenAI image/speech) is rendered at the provider and only ingested here.

**Storage growth.**

| Component | Low (measured synthetic bitrates) | High (assumed 4 Mbit/s 1080p real footage) |
|---|---|---|
| Delivery video | ~0.9 GB | ~13.8 GB |
| WAV/voice intermediates (48 kHz stereo 16-bit = 192 KB/s) | ~5.3 GB | ~5.3 GB |
| Previews, posters, statics | ~0.5 GB | ~4 GB |
| Provider masters (HeyGen/AI images/speech; depends on the HeyGen scope) | 0 | up to ~15 GB |
| Re-render/variant factor | ×2 | ×2 (masters ×1) |
| **Per month** | **≈ 14 GB** | **≈ 60 GB** |
| **After 12 months**, 90-day retention for intermediates, published masters kept | ≈ 60 GB | ≈ 350 GB |
| After 12 months, everything kept | ≈ 170 GB | ≈ 720 GB |

The database is small. The dev cluster is 87 MB after four days of sandbox runs. INFERRED first-year production DB:
< 10 GB, plus a WAL archive of 20–50 GB retained for point-in-time recovery. The Temporal persistence DB is of the same order.

Network egress (INFERRED): uploads to YouTube are ≈ 5–20 GB/month, plus operator downloads and previews. That is far
below the 1–8 TB included with every plan priced below.

---

## 4. Server roles and topology

```
                        Internet (HTTPS 443 only)
                                  |
                      DNS A/AAAA: console.<domain>
                                  |
  +-------------------------------+--------------------------------------------+   provider P1, region India
  | SV01 CORE  (Caddy :443 → frontend 127.0.0.1:3000)                          |
  |   frontend · backend API (+Temporal workers today) · PostgreSQL 16+pgvector |
  |   Temporal server (PostgreSQL persistence) · watchdog-local (T22 local)     |
  +-----------------------+-----------------------------+----------------------+
          private VPC / WireGuard mesh (no public DB, no public worker)
  +-----------------------+---+                 +-------+----------------------+
  | SV02 DATA                 |                 | SV03 MEDIA                   |
  | ingestion/analytics workers|                | render workers (FFmpeg), OCR,|
  | Prometheus/Grafana/Loki   |                 | transcription; scratch disk  |
  +---------------------------+                 +------------------------------+
          |  S3 API (TLS)                                  |
  +-------+-----------------------------------------------+-------+
  | Object storage (managed S3-compatible, same region as P1)      |  artifacts, media
  +----------------------------------------------------------------+
  ================== separate failure domain: provider P2 ==================
  | WATCHDOG host (T22): probes CORE/DATA/MEDIA every 60 s over the mesh +  |
  | public HTTPS; independent alert path (B-13 pending)                     |
  | Off-host BACKUP bucket: encrypted pg_dump + WAL archive + media mirror  |
  ==========================================================================
  STAGING (T19): separate host(s), separate DB, separate buckets, separate secrets, same image digests
```

| Role | What runs there | Why there |
|---|---|---|
| **SV01 CORE** | Caddy (TLS ingress), frontend, backend API, PostgreSQL 16 + pgvector, Temporal server, local watchdog process | A7: SV01 services list. Today's monolith also runs Temporal workers here (F3); render must move off CORE before production (A7 "no … media render here", R19-01). |
| **SV02 DATA** | Ingestion/collector workers, analytics batch, optional local model; the self-hosted monitoring stack (Prometheus, Alertmanager, Grafana, Loki) | A7. Monitoring placed here (INFERRED) keeps it off CORE and inside the private mesh. The external watchdog covers the case where SV02 itself fails. |
| **SV03 MEDIA** | Render workers (FFmpeg/FFprobe, Pillow), OCR, transcription; scratch disk | A7, A14 (isolate render from the control plane). |
| **Watchdog (external)** | `brain_nexus.analytics.watchdog` + probes; alert fan-out | A8/A9: separate failure domain. **Different provider from SV01–SV03** (INFERRED: the strongest practical meaning of "external failure domain"). |
| **Object storage** | Media and artifacts (`BN_OBJECTSTORE_ENDPOINT`) | A7 "External durable object storage"; ADR-0012 (Garage is dev-only). |
| **Backup bucket** | Encrypted DB dumps, WAL archive, object-store mirror | A10 "Offsite encrypted". Placed at provider P2 so that losing P1 does not lose the backups. |
| **Staging** | Same images and compose template with `BN_DEPLOY_ENV=staging` | A13: staging is distinct; T19 evidence must not come from production. |

---

## 5. Per-server sizing

| Server | Reference minimum (A7/A8) | Recommended | Measured/INFERRED need today | Disk layout |
|---|---|---|---|---|
| SV01 CORE | 4 vCPU, 12 GB, 250 GB NVMe | **4 vCPU / 16 GB / ≥ 250 GB** (8 vCPU when render moves off and load test shows CPU pressure) | idle < 1 GiB; budget per A7 2+2 GB reserve, DB 3 GB, API 2 GB, Temporal 2 GB, telemetry 1 GB = 12 GB | OS 50 GB · PostgreSQL data 100 GB · WAL/backup staging 50 GB · Docker 50 GB |
| SV02 DATA | 8 vCPU, 32 GB, 1 TB | **8 vCPU / 32 GB / 1 TB** | monitoring ≈ 2–4 GB (INFERRED); collectors not implemented | Prometheus TSDB 50 GB (30-day retention) · Loki 100 GB · datasets the rest |
| SV03 MEDIA | 16 vCPU, 64 GB, 1 TB | **16 vCPU / 64 GB / 1 TB** | ≈ 1 CPU-hour of render a day (§3.1); RAM per FFmpeg job ~0.3–1 GB (INFERRED) | scratch 500 GB · cache 300 GB · Docker 100 GB |
| Watchdog | none stated; A8 needs a different failure domain | **1–2 vCPU / 1–2 GB / 25–40 GB** | watchdog ≈ 35 MiB | OS + SQLite state |
| Staging | none stated | **4 vCPU / 16 GB / ≥ 250 GB** single host (all-in-one) | < 1 GiB idle | as SV01, plus bundled DB and Temporal |

**About SV02/SV03.** The measurements in §3 do not justify 32 GB and 64 GB today. The reference H0 validator (A8)
still refuses smaller servers. Downsizing would need a documented deviation accepted by L00, L06 and the owner. AI
cannot grant that deviation, and it is not proposed as the default.

**Operating system: Ubuntu Server 24.04 LTS (pin it).** Reasons:
- **The spec names it.** A6/A7 say "Ubuntu 24.04 LTS target" and "Ubuntu 24.04 LTS" for SV02/SV03.
- **Long support.** Standard security support runs into 2029 (INFERRED from Canonical's 5-year LTS policy; verify the
  exact end date at purchase).
- **Platform support.** Docker Engine's official apt repository supports this release, and every provider below offers
  it as a stock image.
- **26.04 LTS exists** (the dev WSL host runs 26.04.1). Moving to it needs an L00 decision under T01, because SV02/SV03
  name 24.04 explicitly.

Use the provider's stock image, then apply `infra/deploy/host/bootstrap.example.sh`.

---

## 6. Network, firewall and private networking

| Flow | Port | Allowed from | Notes |
|---|---|---|---|
| HTTPS console + future webhooks | 443/tcp | Internet → SV01 only | Caddy; HTTP 80/tcp open **only** for the ACME HTTP-01 challenge and the redirect |
| SSH | 22/tcp | admin IP allow-list (`ADMIN_CIDR`) or WireGuard only | keys only, no root, no passwords (`bootstrap.example.sh`) |
| WireGuard mesh | 51820/udp | peer hosts only | Encrypts private traffic between providers. Within one provider, also use its VPC. |
| PostgreSQL | 5432/tcp | **never public.** On SV01 in the `data` (internal) Docker network; other hosts reach it via mesh/VPC only | A11 "no direct public database" |
| Temporal frontend | 7233/tcp | SV01 local + SV02/SV03 workers via mesh/VPC | gRPC; mTLS when workers leave SV01 (T13) |
| Object storage | 443/tcp outbound | all app hosts → provider S3 endpoint | access keys scoped per bucket |
| Monitoring | 9100 (node), 9101 (cAdvisor), 9115 (app prober), 9187 (postgres-exporter), 3100 (Loki push); 9090 Prometheus and 3001 Grafana on loopback only | mesh addresses only | bound to `BN_MESH_BIND_ADDR`, never 0.0.0.0 |
| Watchdog probes | 443 public + mesh | watchdog host → all servers | probes `/livez` and `/readyz` (readiness reaches DB and Temporal) |

Docker publishes ports past ufw's INPUT chain. This is why `infra/deploy/compose.yml` publishes only
`127.0.0.1:3000` and the monitoring overlay binds only to the mesh address. Use the provider's cloud firewall as a
second layer with the same rules.

---

## 7. Data services

### 7.1 Database: self-hosted PostgreSQL 16 + pgvector on SV01 (recommended) vs managed

- **Recommendation: self-host on SV01** as A7 specifies. Use the digest-pinned
  `pgvector/pgvector:0.8.7-pg16-bookworm` from the `bundled-db` profile of `infra/deploy/compose.yml`, with data checksums
  and SCRAM.
  - **Forced RLS.** It is set by the migrations and verified by the RLS catalog test (ADR-0049). It works the same on
    any PostgreSQL 16.
  - **Owner/app roles.** The provisioning model (`BN_DB_OWNER_ROLE`/`BN_DB_APP_ROLE`, `deploy_db.py provision`)
    assumes the privileges of a superuser-capable admin. That fits self-hosting.
  - **Point-in-time recovery.** Continuous WAL archiving to the off-host bucket (WAL-G or pgBackRest; tool choice
    under T01, INFERRED) with `archive_timeout ≤ 300 s` meets the proposed RPO 15 min (A10).
- **Managed alternative.** DigitalOcean Managed PostgreSQL, single node: 2 vCPU/4 GiB USD 60.90/month, 4 vCPU/8 GiB
  USD 122.10/month (pricing page, 2026-12-21). A standby node (HA) is priced separately and was not shown. Neither pgvector
  support nor PITR retention is stated on that page: **UNVERIFIED**, check the provider docs. If chosen:
  - a **DBA review** of `deploy_db.py provision` under managed (non-superuser) roles is mandatory (DEPLOYMENT.md §7
    item 4);
  - Temporal needs its own databases there too.
- **Recovery targets.** RPO 15 min / RTO 2 h are **proposals** that only become targets after a measured restore drill
  (A10). Three servers are not HA (A6).

### 7.2 Temporal (T13 decision)

- **Recommended: self-hosted Temporal server on SV01, PostgreSQL persistence** in separate databases (`temporal`,
  `temporal_visibility`) on the same PostgreSQL instance.
  - **Why.** It keeps Temporal "the sole durable scheduler/state authority" (AGENTS.md) inside the backup and RLS
    perimeter. It adds no third-party data processor.
  - **Image.** The dev image `temporalio/temporal:1.10.1` is the single-binary dev server (SQLite). Production uses
    the `temporalio/server` image with a digest pin chosen under T01/T13 (`BN_TEMPORAL_SERVER_IMAGE` in the deploy
    template). Schema setup uses `temporal-sql-tool`.
- **Alternative: Temporal Cloud.** The pricing page (2026-12-21) says it "starts at $0/mo", is pay-as-you-go on
  actions and storage, and gives $5 usage + $5 support credits a month after the first 90 days. The page does not
  list regions, so an India region is **UNVERIFIED**. It would be a new paid vendor (P02-style approval) and a data
  processor for workflow payloads.
- **Worker placement.** Workers are in the API process today (F3). Before production, separate them with task queues
  `render` → SV03 and `ingest` → SV02, connected over mTLS (T13 engineering, not done).

### 7.3 Object storage

- **Garage stays dev-only.** It is AGPL-3.0 and not distributed (ADR-0012, B-20). It is not proposed for
  staging/production until the T01 licence review.
- **Recommended: the managed S3-compatible service in the same region as SV01–SV03.**
  - **DigitalOcean Spaces:** USD 5/month base with 250 GiB storage and 1 TiB outbound transfer; overage USD 0.02/GiB
    storage and 0.01/GiB transfer (pricing page, 2026-12-21). BLR1 availability: **UNVERIFIED**, check the control panel.
  - **Lightsail object storage:** USD 3 (100 GB, 250 GB transfer) or USD 5 (250 GB, 500 GB transfer); Mumbai overage
    USD 0.025/GB storage and 0.1093/GB transfer (pricing page, 2026-12-21).
- **Settings for both.** Use per-environment buckets (staging ≠ production), private ACL, versioning, and
  least-privilege keys held in the secret manager (vault refs).
- **Backend support.** An S3 backend is selectable by configuration (ADR-0042).

### 7.4 Watchdog isolation (T22)

- **Where it runs.** On a micro host at **provider P2** (different provider and network from SV01–SV03), so a total
  P1 outage is still detected (A9).
- **What it probes.** Over the mesh, and over public HTTPS for the ingress: `core`, `data`, `media` services, cadence
  60 s, 2 missed → degraded, 3 → P0 (A8/A9). New definition and state volume (F4).
- **Notification.** It needs a real channel. **B-13 is pending**: mock sinks only until the owner chooses one, so T22
  acceptance ("prove independent notification receipt") cannot pass yet.
- **Local watchdog on SV01.** The existing compose `watchdog` service can stay as a local process watchdog. It does not
  replace the external one.

---

## 8. Ingress, backup, monitoring, secrets

### 8.1 Reverse proxy, HTTPS, domain, webhooks

- **Reverse proxy: Caddy on SV01.** Template: `infra/deploy/proxy/Caddyfile.example`. Settings:
  - automatic ACME certificates, renewal included (T26);
  - HSTS (start with `max-age=300`, raise to 1 year after verification, add `preload` only by owner decision);
  - HTTP → HTTPS redirect;
  - request size limit, and upstream timeouts above the app's 30 s.
  nginx + certbot is an equivalent alternative.
- **Domain/DNS (owner decision D-2).** `console.<domain>` A/AAAA → SV01. Also add:
  - a CAA record restricting issuance to the chosen CA;
  - a low TTL during cut-over;
  - external expiry/health checks (T26).
- **Webhook ingress (future HeyGen callbacks).** Reserved path `https://console.<domain>/webhooks/heygen/`. In the
  template it **returns 404** until three things exist: the receiver in the connectors lane (signature verification,
  idempotency, replay window), provider authorization, and a T50-scoped approval. Whether it goes to the frontend BFF or
  to a separately published backend route is a connectors-lane decision. The template does not expose the backend.

### 8.2 Backup and recovery

The template is `infra/deploy/backup/backup.example.sh`, run by `brain-nexus-backup.timer.example`. Defaults to
`BN_BACKUP_DRY_RUN=1` (the script refuses to run otherwise until an operator sets it to 0).

1. **Nightly logical backup**, written in the exact layout that `deploy_db.py migrate --backup-dir` and
   `scripts/restore_verify.py --backup` accept: one `pg_dump -Fc` + `SHA256SUMS` per directory. The app DB and each
   Temporal DB go in separate directories.
2. **Encryption.** Each run is encrypted with `age` to an owner-held public key (private key offline, never on the
   servers). Then it is copied off-host to the provider-P2 bucket with `rclone`, and checksums are verified after upload.
3. **Object-store mirror.** The primary bucket is mirrored to the P2 bucket (`rclone sync` with `--backup-dir`, so
   deletions are kept), plus provider-side versioning.
4. **Continuous WAL archive** for RPO ≤ 15 min (A10). Configured with the PITR tool chosen under T01 (D-7); template
   comment only.
5. **Pre-migration backup** stays mandatory and enforced (`deploy_db.py migrate`, ADR-0049).
6. **Drills (A10).**
   - **Nightly:** checksum and freshness, exported as the Prometheus metric
     `brain_nexus_backup_last_success_timestamp_seconds`; an alert fires after 26 h.
   - **Weekly:** sample restore with `restore_verify.py`.
   - **Monthly:** full isolated restore into a new host, timed against RTO 2 h. Record a W27 restore receipt.
   - **After any real restore:** run `deploy_db.py post-restore --confirm-restored`.
7. **Retention: owner decision (D-6).** Suggested starting point (INFERRED): 7 daily, 4 weekly, 6 monthly; 14 days of WAL.

### 8.3 Monitoring and alerting (P11 self-host first)

- **Template:** `infra/deploy/monitoring/` (compose overlay + configs).
  - **On every host:** node-exporter, cAdvisor and Grafana Alloy for logs.
  - **On SV02 (or on the single staging host):** Prometheus, Alertmanager, Grafana, Loki and blackbox-exporter (public HTTPS probe).
  - **On the application host (SV01 or staging):** a `blackbox-app` prober on the app's edge network, so `/readyz` is probed by service name while the backend stays unpublished.
- **Alert rules shipped** (T28/A7 thresholds):
  - RAM > 80 % for 15 min; disk > 75 %;
  - `/readyz` probe failing; target down;
  - backup older than 26 h; certificate expiring in < 14 days.
- **Alertmanager receiver is `null` until B-13.** Alerts are visible in Grafana and Alertmanager but are **not
  delivered**. That is not acceptable for production (A9/A15 "verify alert delivery").
- **Gaps (INFERRED):** the backend exposes no Prometheus `/metrics` and has no OTel instrumentation yet; probes and
  container metrics only. Langfuse (named in P11) would be self-hosted later. LangSmith/LangChain tracing stays refused
  (ADR-0055).

### 8.4 Secrets

- **Where secrets live.** Only in env files written by the secret manager, outside the repository, mode 0600
  (`infra/deploy/secrets/*.env.example` names only). The non-secret config file holds the rest.
- **Choosing the manager (D-5).** Candidates: a self-hosted vault, the provider's secret store, or sops+age for files
  (INFERRED options).
- **Rules.** No secret in images, Git, compose `environment:`, logs or prompts. Provider keys are vault references
  (ADR-0054). Monitoring credentials (Grafana admin, postgres-exporter DSN) follow the same pattern
  (`BN_GRAFANA_SECRETS_FILE`, `BN_PG_EXPORTER_SECRETS_FILE`).

---

## 9. The two configurations

### 9.1 (a) Minimum viable staging/pilot. Recommended purchase if the owner buys today.

| Item | Spec | Purpose |
|---|---|---|
| 1 × all-in-one host, provider P1 (India) | 4 vCPU / 16 GB / ≥ 250 GB SSD, Ubuntu 24.04 LTS | staging/pilot: Caddy, frontend, backend, bundled PostgreSQL, bundled Temporal, local watchdog, monitoring overlay with tight limits |
| 1 × watchdog micro host, provider P2 | 1–2 vCPU / 1 GB | external T22 watchdog + uptime probes (separate failure domain) |
| 1 × S3 bucket, provider P1 region | 250 GB tier | staging media/artifacts |
| 1 × backup bucket, provider P2 | 100–250 GB tier | encrypted off-host dumps, WAL, media mirror |

**What (a) does NOT satisfy (it must never be presented as production):**
- **T13 / A3 / A6 / A7 / A8:** not three servers. CORE, DATA and MEDIA share one host, so the H0 validator fails
  `servers.exact_three` and the SV02/SV03 minima.
- **R19-01 / A7 "no … media render here" / R07-06:** render runs on the same host as the control plane and the DB.
- **A6/A10 RPO 15 min:** only with WAL archiving configured. Without it, the nightly dump gives an RPO of up to 24 h.
  The RTO 2 h is unmeasured.
- **A9/T22:** notification receipt can't be proven until B-13 is resolved (mock sinks).
- **T19 → T47 → T50 → T51:** none is met by buying hardware. Staging evidence also needs the IdP (D-1), signed H0,
  named independent reviewers (B-03/B-04) and route entitlements (B-07).
- **Separation:** once production exists, this host stays staging and must not double as production (A13).

### 9.2 (b) Recommended production. Buy after T19 is near complete and (a) has been load-tested.

| Item | Spec | Purpose |
|---|---|---|
| SV01 CORE, P1 | ≥ 4 vCPU (target 8) / 16 GB / ≥ 250 GB NVMe | ingress, frontend, API, PostgreSQL 16 + pgvector, Temporal server |
| SV02 DATA, P1 | 8 vCPU / 32 GB / ≥ 1 TB | ingestion/analytics workers, monitoring stack |
| SV03 MEDIA, P1 | 16 vCPU / 64 GB / ≥ 1 TB | render/OCR/transcription workers |
| Watchdog, P2 | 1–2 vCPU / 1–2 GB | external T22 watchdog (production definition: core/data/media, 60 s) |
| Object storage, P1 region | 250 GB tier + overage | production media/artifacts (separate bucket from staging) |
| Backup bucket, P2 | 250 GB tier + overage | encrypted dumps, WAL archive, media mirror |
| Staging host (keep (a)) | 4 vCPU / 16 GB / 250 GB | T19 staging, separate DB, buckets and secrets |

(b) is designed to pass the reference validator's server checks (A8): it meets the SV01–SV03 minima, has three unique
private endpoints and three unique backup refs, and puts the watchdog in a different failure domain. It is **not HA** (A6).
HA (a PostgreSQL replica, a second CORE) would be a later, measured decision.

---

## 10. Prices (official pricing pages read 2026-12-21; excludes GST/taxes; FX from RBI reference rates)

**FX:** USD/INR **92.3659**, EUR/INR **99.2022**: RBI reference rate for 18-Dec-2026, read via
https://www.msei.in/markets/Currency/Historical-Data/RBIReferenceRateArchives.aspx on 2026-12-21.
Taxes are not included. GST treatment of imported cloud services, card FX markup and provider-specific INR billing are
**UNVERIFIED** and must be confirmed at purchase (PROCUREMENT_MEASUREMENT_V501 step 2).

Sources (all read 2026-12-21):
- DO-D: https://www.digitalocean.com/pricing/droplets
- DO-V: https://www.digitalocean.com/pricing/volumes
- DO-S: https://www.digitalocean.com/pricing/spaces-object-storage
- DO-DB: https://www.digitalocean.com/pricing/managed-databases
- LS: https://aws.amazon.com/lightsail/pricing/
- HZ-GP: https://www.hetzner.com/cloud/general-purpose/
- HZ-RP: https://www.hetzner.com/cloud/regular-performance/
- HZ-LB: https://www.hetzner.com/cloud/load-balancer/
- T: https://temporal.io/pricing

Notes on the sources:
- **DigitalOcean.** The droplet page lists one price for all regions and mentions the Bangalore datacenter. Whether
  each size is available in BLR1 is **UNVERIFIED** (check the control panel).
- **Lightsail.** The page states no regional price difference for instances. Mumbai gets "half the data transfer
  allowances". Whether General Purpose bundles are burstable (baseline CPU with credits) is **UNVERIFIED**: the AWS doc
  page did not render. Verify this before using Lightsail for SV03 sustained rendering.
- **Hetzner.** The Singapore (SIN) prices below are from the plan pages. Volume and backup prices were not on the pages
  read, so they are **UNVERIFIED**. The Regular Performance page showed "currently unavailable" on its create buttons.
- **OVHcloud Mumbai.** The price page did not render its tables, so it is not priced (**UNVERIFIED**). Contabo was not checked.

### 10.1 Configuration (a): minimum staging/pilot

| Option | Line items (USD/month) | Total USD | Total INR |
|---|---|---|---|
| **A: DigitalOcean BLR1 primary, Lightsail Mumbai for watchdog/backup** | General Purpose 4 vCPU/16 GB/50 GiB **126.00** (DO-D) + Volume 250 GiB **25.00** (DO-V; USD 0.10/GiB implied by 100 GiB = USD 10) + Spaces **5.00** (DO-S) + Lightsail 1 GB/2 vCPU/40 GB watchdog **7.00** (LS) + Lightsail bucket 250 GB **5.00** (LS) | **168.00** | **₹15,517** |
| **B: Lightsail Mumbai primary, DigitalOcean BLR1 for watchdog/backup** | General Purpose 16 GB/4 vCPU/320 GB **84.00** (LS) + Lightsail bucket 250 GB **5.00** (LS) + DO Basic 1 vCPU/1 GB/25 GiB watchdog **6.00** (DO-D) + Spaces **5.00** (DO-S) | **100.00** | **₹9,237** |
| C: Hetzner Singapore (not India) | CCX23 4 dedicated vCPU/16 GB/160 GB **€108.99** (HZ-GP SIN) + Volume ≥ 90 GB (**UNVERIFIED**) + watchdog/backup elsewhere | ≈ USD 117 + volume | ₹10,812 + volume |

Option B is the cheapest. Its CPU model is unverified (burstable?), and the single host also renders.
Option A has dedicated vCPUs (DigitalOcean labels General Purpose as dedicated; INFERRED from the product family). It
keeps the object store in the same region as the compute.

### 10.2 Configuration (b): recommended production (plus retained staging)

| Line | DigitalOcean BLR1 (P1) | Lightsail Mumbai (P1) | Hetzner SIN (non-India) |
|---|---|---|---|
| SV01 CORE | GP 4 vCPU/16 GB/50 GiB 126.00 + 200 GiB vol 20.00 = **146.00**¹ | GP 16 GB/4 vCPU/320 GB **84.00** | CCX23 4/16/160 GB **€108.99** + ≥ 90 GB vol (UNVERIFIED) |
| SV02 DATA | GP 8 vCPU/32 GB/100 GiB 252.00 + 900 GiB vol 90.00 = **342.00** | GP 32 GB/8 vCPU/640 GB 164.00 + 360 GB block 36.00 (USD 0.10/GB) = **200.00** | CCX33 8/32/240 GB **€174.99** + ≥ 760 GB vol (UNVERIFIED) |
| SV03 MEDIA | GP 16 vCPU/64 GB/200 GiB 504.00 + 800 GiB vol 80.00 = **584.00** | GP 64 GB/16 vCPU/1280 GB **384.00** | CCX43 16/64/360 GB **€341.49** + ≥ 640 GB vol (UNVERIFIED) |
| Staging (config (a) host) | **151.00** (126 + 250 GiB vol 25) | **84.00** | CCX23 **€108.99** |
| Watchdog (at P2) | Lightsail 1 GB **7.00** | DO Basic 1 GB **6.00** | P2 micro host (e.g. DO 6.00 / LS 7.00) |
| Object storage (P1) | Spaces **5.00** (+0.02/GiB over 250 GiB) | Lightsail bucket 250 GB **5.00** (+0.025/GB) | Hetzner Object Storage (UNVERIFIED) |
| Backup bucket (P2) | Lightsail bucket 250 GB **5.00** | Spaces **5.00** | DO Spaces 5.00 / LS 5.00 |
| **Total, production only (SV01–03 + watchdog + 2 buckets)** | **USD 1,089 = ₹100,586** | **USD 684 = ₹63,178** | **€625.47 (≈ ₹62,048 ≈ USD 672) + volumes + USD ~16** |
| **Total including staging** | **USD 1,240 = ₹114,533** | **USD 768 = ₹70,937** | **€734.46 (≈ ₹72,860 ≈ USD 789) + volumes + USD ~16** |

¹ The DigitalOcean SV01 volume is 200 GiB, giving 50 + 200 = 250 GiB, the exact SV01 floor. The staging host uses a
250 GiB volume (300 GiB total) for bundled DB, WAL and scratch.

**Growth (INFERRED, §3.1).** Object storage at the high estimate reaches ≈ 350–720 GB after 12 months:
- DigitalOcean Spaces overage: +USD 2–9/month;
- Lightsail overage (USD 0.025/GB in Mumbai): +USD 2.5–12/month.

Backups grow similarly on the P2 bucket. Egress stays within the included allowances.

**Optional additions (not in totals):**
- DigitalOcean Droplet backups at 20 % (weekly) or 30 % (daily) of the droplet price (DO-D). They do not cover attached
  volumes, so the logical and WAL backups in §8.2 stay mandatory.
- Lightsail snapshots at USD 0.05/GB-month (LS).
- A load balancer: Lightsail USD 18/month (LS) or Hetzner LB11 €7.49 (HZ-LB). It is not needed without HA.
- Managed PostgreSQL instead of self-hosted (§7.1): DigitalOcean 4 vCPU/8 GiB USD 122.10, single node.

**Reference comparison.** PROCUREMENT_MEASUREMENT_V501 keeps "server estimate" as a separate line from the
tool/provider allocations (B-16 notes ~INR 144k/month tools). These infrastructure figures are **in addition to** provider
usage (OpenAI, HeyGen …), which stays at cap 0 until approved.

---

## 11. Purchase checklist (owner action; nothing below has been done)

**Before paying** (each item is an owner action or decision):
1. **Written server authorization.** Approve the purchase in writing (provider, SKUs, monthly cap in INR, term).
   This is the "separate human authorization" of QA501-Q05-03/P13. Record it in the private H0 inventory.
2. **Region and residency (D-3).** Choose India (BLR1/Mumbai) vs Singapore, and confirm whether client data must stay in India.
3. **Provider roles.** Pick P1 (compute) and P2 (watchdog + backups). They must be different providers.
4. **Account and access.** Create the provider accounts under the organisation, not a personal login, with MFA on the
   billing owner. Use a separate API token per environment, stored only in the secret manager.

**SKUs: configuration (a), Option A:**
- DigitalOcean BLR1:
  - Droplet **General Purpose 4 vCPU / 16 GB** (USD 126), image **Ubuntu 24.04 (LTS) x64**, VPC on, IPv6 on;
  - Volume **250 GiB** (USD 25);
  - Spaces bucket (USD 5), **private**, versioning on;
  - Cloud Firewall: 443/80 public, 22 from admin CIDR only.
- AWS Lightsail Mumbai (ap-south-1):
  - Linux instance **1 GB / 2 vCPU / 40 GB** (USD 7), **Ubuntu 24.04 LTS**, for the watchdog;
  - bucket **250 GB** (USD 5), for backups.

**SKUs: configuration (a), Option B:**
- Lightsail Mumbai:
  - **16 GB / 4 vCPU / 320 GB** (USD 84), Ubuntu 24.04 LTS;
  - bucket **250 GB** (USD 5).
- DigitalOcean BLR1:
  - Basic **1 vCPU / 1 GB** (USD 6) watchdog;
  - Spaces (USD 5) for backups.

**SKUs: configuration (b), later:** as §10.2, with one column chosen.

**After purchase, before any deployment** (still gated: T19 needs authorization):
1. Run `bootstrap.example.sh` (reviewed copy) per host.
2. Set up the WireGuard mesh.
3. Validate the compose templates.
4. Record actual specs, `privateEndpointRef`, `backupRef`, `failureDomainRef` and `capacityEvidenceRef` in the
   **private** H0 intake (never in Git).

## 12. Templates prepared in this change (not executed)

| Path | What |
|---|---|
| `infra/deploy/proxy/Caddyfile.example` | TLS ingress → `127.0.0.1:3000`, HSTS, redirect, limits, timeouts, reserved webhook path (404) |
| `infra/deploy/monitoring/compose.monitoring.yml` | Monitoring overlay. Agents on every host; `--profile server` adds Prometheus/Alertmanager/Grafana/Loki/blackbox; `--profile app-local` adds the app-network prober; `--profile postgres` adds postgres-exporter. Images are required digest-pinned variables (no defaults). |
| `infra/deploy/monitoring/monitoring.env.example` | Non-secret variables (image digests, mesh bind address, config dir, secret file paths) |
| `infra/deploy/monitoring/{prometheus,alert-rules,alertmanager,blackbox}.yml.example`, `config.alloy.example` | Scrape/probe config, the T28 thresholds, a null receiver (B-13), log shipping |
| `infra/deploy/host/bootstrap.example.sh` | Ubuntu 24.04 hardening + pinned Docker install. Refuses to run without an explicit confirmation variable and filled-in placeholders. |
| `infra/deploy/backup/backup.example.sh`, `backup.env.example`, `brain-nexus-backup.{service,timer}.example` | Nightly `pg_dump -Fc` + SHA256SUMS (the layout `deploy_db.py`/`restore_verify.py` accept), `age` encryption, `rclone` off-host copy, object-store mirror, freshness metric. Dry-run by default. |

`./dev.sh deploy check` also validates the monitoring overlay with placeholder files. Nothing is pulled or started.

Home lane D (2026-12-21) added `infra/deploy/topology/` (role-separated workers, proxy container, DB TLS, SV03 media
host, external watchdog host), `infra/deploy/backup/restore_drill.example.sh` and `tools/ci/topology_check.py`;
inventory and integration order in `docs/operations/DEPLOYMENT_INTEGRATION_HOME.md`.

## 13. Human decisions and blockers

| ID | Decision / blocker | Owner | Blocks |
|---|---|---|---|
| D-0 | Written server purchase authorization with INR cap (QA501-Q05-03, P13) | Owner | any purchase |
| D-1 | **Identity provider** for staging/production (ADR-0032/0036; the API refuses to start without one) | Owner + L00 | staging start, T19 |
| D-2 | **Domain**, DNS provider, the `console.` hostname, CAA, and the ACME contact e-mail | Owner | TLS, T26 |
| D-3 | **Region / data residency** (India vs Singapore) | Owner (legal) | provider choice |
| D-4 | **B-13 alert channel** (e-mail/Slack/WhatsApp/SMS) and on-call owner + backup (A9: ack P0 5 min / P1 15 min) | Owner + L01 | T22 acceptance, production |
| D-5 | **Secret manager** | L00/L01 | staging start |
| D-6 | **Backup storage provider, retention, `age` key custody** (who holds the offline private key) | Owner + L01 | T24 |
| D-7 | **PITR tool** (WAL-G vs pgBackRest), and managed vs self-hosted PostgreSQL (§7.1) with **DBA review** of `deploy_db.py provision` | L01 + DBA | RPO 15 min, T05/T13 |
| D-8 | **T13 Temporal topology** (self-host vs Cloud; persistence; mTLS; worker task queues; separate worker entrypoint, F3) | L00/L01 | production |
| D-9 | **FFmpeg/H.264 production licence** (ADR-0048/0053; options in `docs/sandbox/B8_C_ffmpeg_licensing.md`) and a render image for SV03 | Owner | real rendering on servers |
| D-10 | **T01 image lock**: digests for Temporal server, monitoring images, Caddy; residual CVEs / `orjson` (SECURITY_VERIFICATION.md) | L00 | staging |
| D-11 | Object storage choice (ADR-0012 staging decision, Garage licence review) | L00 | staging |
| D-12 | SV02/SV03 downsizing deviation (only if wanted; L00 + L06 + owner; §5) | Owner + L00 + L06 | cost |
| Gates | **T00** signed H0 (B-01, B-21), named owners/reviewers (B-03/B-04/B-05), **T19 → T47 → T50 → T51** | Humans | production |

## 14. Rollback / exit

All infrastructure here is rented monthly or hourly (no term commitment is assumed; verify at purchase). To back out:
1. Stop the compose project. Volumes are named `brain-nexus-<env>-*` and are never removed by any template.
2. Take and verify a final encrypted backup (§8.2) and download it.
3. Destroy the servers in the provider console (an owner action).
4. Revoke the provider tokens and bucket keys.
5. Remove the DNS records.

Nothing in the repository depends on a purchased resource.
