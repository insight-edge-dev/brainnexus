# Deployment gaps: what stops the server from working on day one

2026-12-26, based on `41a6b0b`. AI review by reading and light checks. Nothing was built, started or deployed. **Production stays HOLD**
(T19, T47, T50, T51). This page claims no readiness. Every proposed change is **PROPOSED** and needs a developer and a human review.

**Update 2026-12-26 (branch `feat/M44-deploy-gaps`, human review pending).** The steps to install are in
[M44_DEPLOY_RUNBOOK.md](M44_DEPLOY_RUNBOOK.md). The tables below keep the original finding.

| Gap | State now |
|---|---|
| A1, A2, A3, A4, A6, A7, A9, B1 | Closed in code and templates (commits `f25fb02`, `956c188`) |
| A5 | **Built (M47), off.** `BN_CLOUDINARY_ENABLED` in the form; `topology/compose.cloudinary.yml`. Only the API uploads, so only it (and the generation worker, when that is on) gets the keys; core and media worker get neither keys nor a way out (rule P14) |
| A8 | Closed for one server: Temporal 1.32.4 (proposed, T13), its two setup jobs, health check, database pools and client certificates; `host/internal_certs.example.sh` makes the certificates |
| A10 | Prepared: `.github/workflows/release-images.yml` builds the three images, rehearses the installation with exactly them, and publishes the signed release that a server fetches by itself (PROPOSED ADR-0082, `handover/RELEASES.md`); off until the owner sets a variable. Never run on `main` |
| B3, B4 | Restore test accepts the Temporal databases; `age`, `rclone` and the volumes are in the backup. Never run against real storage |
| B5 | Closed: six CI jobs |
| B2 | Closed in code: target `media` of `apps/backend/Dockerfile`, for `worker-media` only. FFmpeg is built from the signed 9.0.3 source without GPL parts and encodes with OpenH264. **The licence decision D-9 (H.264 patent fees included) is still the owner's**, before the image leaves this project. Proof: `tools/ci/media_image_check.sh`. Rest: the API process itself has no FFmpeg, so it stores new provider speech without decoding or measuring it, and `/render/renderer` there says "unavailable" |
| B10 | Prepared, off: webhook and e-mail receivers in `alertmanager.yml.example`. The owner chooses the channel (B-13). The watchdog still has test receivers only |
| B6 to B9, B11 | Open |

New faults found by starting the images: the backend image did not build with the current Docker (a folder copied onto the link
`/lib`); 50 database connections were too few for the bundled Temporal, so the API never became ready (now 150, and smaller Temporal
pools); Temporal 1.32 needs a settings file that its image does not contain. All three are fixed.

**Answer first (original text):** the templates are valid, but the installation would not work if you bought the server today. `./dev.sh deploy check`
passes because it checks the shape of the files, not whether the services can do their job together. Fix group A before T19 starts.

How it was checked: **[R]** read in the code. **[S]** also reproduced on this computer without network or containers.

`B/` = `apps/backend/src/brain_nexus/`, `D/` = `infra/deploy/`.

## 1. What works as it is

- `./dev.sh deploy check` passed today: staging and production files, 10 service combinations, monitoring, rollback and backup dry runs.
- The API starts with staging settings when the sign-in addresses are written out in full (84 routes) **[S]**. Without a sign-in provider it refuses.
- Only the HTTPS proxy is open to the internet. Containers are read-only, not root, limited in memory and processors.
- Migrations only go forward and demand a fresh, checked backup. Real providers and live publishing are off in every template.
- Rollback to earlier approved images is prepared and never touches the database.

## 2. Gaps, most important first

### A. Must be fixed before a staging server can work

| # | Gap and evidence | Proposed change |
|---|---|---|
| A1 | **Nobody can sign in for the first time.** The first administrator can only be made on the server (`B/core/identity_admin.py:43-45`). The only script for it is for development (`apps/backend/scripts/dev_identity_seed.py:1-6`) **[R]** | New `scripts/deploy_identity.py bootstrap-admin --issuer --subject --actor`: staging/production only, one human `platform_admin` in the operator tenant, refuses if one exists, writes an audit record. Run it with the `migrate` service |
| A2 | **Scheduled automations fail.** The core worker builds the whole app at its first scheduled run (`B/workflows/automation/temporal_schedules.py:417-424`). With `BN_OIDC_DISCOVERY=true`, as the template suggests (`D/backend.config.env.example:13`), this asks the sign-in provider over the internet. The worker has no internet (`D/topology/compose.workers.yml:64,113-120`). Result: `DISCOVERY_FAILED` **[S]** | Template: `BN_OIDC_DISCOVERY=false` plus `BN_OIDC_AUTHORIZATION_ENDPOINT`, `_TOKEN_ENDPOINT`, `_JWKS_URI`, `_END_SESSION_ENDPOINT`. Better in code: the worker's app skips discovery, it never signs anyone in |
| A3 | **The core worker refuses to start with the required secrets.** Production demands the off-host ledger (`B/config/hardening.py:98-99`); its keys belong in `app.env` (`D/secrets/app.env.example:15-16`); the worker loads that file and refuses these names (`B/workflows/worker_main.py:109-112,199-200`). The same happens with `OPENAI_API_KEY`, and with the media keys unless `BN_MEDIA_ARTIFACT_STORE_SCOPE=media-artifacts` is set, which no template mentions **[S]** | New `D/secrets/ledger.env.example` (`BN_LEDGER_SECRETS_FILE`), loaded by `backend` and `migrate` only. Remove the ledger and OpenAI names from `app.env.example`. Add the scope setting to `backend.config.env.example`. Add a filled-in secrets case to `tools/ci/topology_check.py` |
| A4 | **Media has no place to live.** No template sets `BN_MEDIA_STORE_DIR`, `BN_PRODUCTION_RUNS_DIR` or any Cloudinary name. The media worker gets no store at all (`compose.workers.yml:76-87`) and refuses every job (`B/workflows/media_activities.py:342-344`). Run files go to `/tmp` (`B/agents/central_brain/production_b9c.py:98-100`), 64 MB, separate per container and lost at restart; the API could not show what the worker made (`dev.sh:805` shares the folder) **[R]** | Two named volumes: `media` for backend, worker-core and worker-media; `production-runs` for backend and worker-core. Set both names. Create both folders for user 10001 in `apps/backend/Dockerfile:39`. This is enough for staging. Cloudinary: see A5 |
| A5 | **Cloudinary, the approved main store (OP-12), is missing from the templates.** The code needs `BN_MEDIA_STORE_BACKEND`, `BN_MEDIA_CLOUDINARY_CONFIG`, `BN_MEDIA_CLOUDINARY_INDEX_DIR` and three `CLOUDINARY_*` secrets (`B/media/cloudinary_store.py:106-110`). The workers have no route to it, nor to S3 | Add the names, mount the settings file read-only, put the keys in a separate `media.env`. Add a `media-egress` network for the workers, limited by the host firewall, and change rule P3 of `topology_check.py` on purpose, after review. Until then use the volume of A4 |
| A6 | **Opening protected media fails.** `BN_MEDIA_ACCESS_SIGNING_KEY` is required on a server (`B/media/artifacts.py:66-67`, answer 503) and is in no template **[R]** | Add it to `app.env.example` (at least 32 characters) and to `config/check.py` and `REQUIRED_WHEN_DEPLOYED` |
| A7 | **The core worker cannot reach the database with the example values.** `BN_PG_SSLMODE=verify-full` (`D/topology/topology.env.example:23`) needs a CA file. The comment says it is "mounted below" (`compose.workers.yml:54`); nothing is mounted. Without `compose.db-tls.yml` the bundled database has no TLS at all **[R]** | Move `BN_PG_SSLMODE` and a CA mount with `PGSSLROOTCERT` (backend, migrate, workers) into the TLS overlay. Without it: `prefer` for the bundled database on one staging host |
| A8 | **Temporal cannot be started from the repository.** There is only an image placeholder: no step makes its two databases, their tables or the namespace. With the database TLS overlay plain connections are rejected (`D/topology/pg_hba.conf.example:8-12`), and `secrets/temporal.env.example` has no TLS setting. Production also needs certificates on the Temporal server; no template (known as I-5) | After the choice of version: a one-time `temporal-setup` job (schema and namespace), TLS settings, server certificate template, health check |
| A9 | **The migration cannot read its backup.** The backup is written for root only (`D/backup/backup.example.sh:22,84-92`), but the migration runs as user 10001 without extra rights (`Dockerfile:54`, `D/compose.yml:26,69`) **[R]** | The script copies the application dump to `premigrate/CURRENT`, owned by 10001, mode 0500/0400. Say the same for the Temporal client keys: owner 10001, mode 0400 |
| A10 | **There is no way to get the images onto the server.** CI builds and discards them (`.github/workflows/ci.yml:160,168-169`); the plan says "write down the two digests" (`DEPLOYMENT_READINESS.md:70`). The templates need a digest from a registry | Private registry (for example GHCR), a release job that pushes after all checks, and an image name with registry address in `deploy*.env.example` |

### B. Must be fixed before T19 can be accepted

| # | Gap and evidence | Proposed change |
|---|---|---|
| B1 | **Two picture modules crash in the server image.** They count folders upwards that do not exist there: `B/media/creative/fonts.py:28`, `B/media/render/compositor/renderer.py:14` (`IndexError`) **[S]**. The CI step that imports every module (`ci.yml:182-194`) should therefore fail | Use `REPO_ROOT` from `B/config/environment.py:41`. Keep the Latin font inside the backend, as the Hindi font is; today it is taken from the frontend's `node_modules` |
| B2 | **The server cannot render video or designed pictures.** The image has no FFmpeg, Node or Chromium (`pyproject.toml`, dev group; `Dockerfile:41-54`). FFmpeg waits for the licence decision (D-9); the browser part is in no plan | Separate render image for `worker-media` (`BN_MEDIA_WORKER_IMAGE` exists). Add `BN_FFMPEG_PATH` and `BN_MEDIA_H264_ENCODERS` to the templates |
| B3 | **The restore test always fails with the example settings.** It checks the two Temporal databases for a table only the application has (`D/backup/backup.env.example:19`, `scripts/restore_verify.py:126`). It also needs Python packages that the server does not have (`B/core/audit.py:17`), and two required names are missing from the example; `deploy_check.sh:140` adds them itself, which hides this **[R]** | `restore_verify.py --kind temporal` (restore and count only). Run it from a prepared environment. Add `BN_RESTORE_DRILL_ROOT` and `BN_RESTORE_DRILL_REPO` to the example |
| B4 | **The nightly backup would not run.** `age` and `rclone` are not installed (`D/host/bootstrap.example.sh:46`). `ProtectHome=true` hides the usual place of the rclone settings. The media volume of A4 and Cloudinary files are not in the backup | Install both, pinned. `Environment=RCLONE_CONFIG=/etc/brain-nexus/rclone.conf` in the service file. Back up both volumes. Decide how Cloudinary originals are copied |
| B5 | **The release gate can never pass.** It wants exactly 5 CI jobs (`.github/workflows/production.yml:38`); CI has 6 since the WhatsApp gateway job (`ci.yml:114`). `PRODUCTION_ACCESS.md` also says five **[R]** | Add the job name and use 6 |
| B6 | **A managed database is not reachable** by the migration and the core worker: only internal networks (`compose.yml:76,197-200`, `compose.workers.yml:64`), although the production example expects one (`deploy.production.env.example:14`). The off-host check after a restore has the same problem | Overlay `compose.managed-data.yml` with a non-internal network for these two, plus host firewall rules |
| B7 | **Some sign-in providers do not fit.** Token and key addresses must be on the provider's own main address (`B/core/oidc.py:269,277`) **[S]**. Google uses other hosts, so it cannot be used directly. The provider must also report two-step sign-in (`amr`) | Choose one that fits, for example Keycloak or Auth0, and test it first. A code change only if the owner insists on Google |
| B8 | **Settings missing from the examples:** `BN_OIDC_SCOPES` (default only `openid`, `oidc.py:331`; an invitation by e-mail needs `email`, `B/core/invitations.py:389`), `BN_AUTH_ADMIN_ASSIGNABLE_ROLES` (otherwise no financial or release reviewer can be named), `BN_MANUAL_RELEASE_ENABLED`, `BN_RELEASE_MANIFEST`, `BN_RELEASE_SIGNERS` (the signer list is not in the image), `BN_SANDBOX_STATE_FILE` | Add them, commented, to `backend.config.env.example`; the manual release stays 0. A CI check compares names read by the code with the templates |
| B9 | **Studio requests and repeat protection of the older API routes are kept in memory** (`B/sandbox/service.py:145-170`): lost at a restart of the API | Short term: file on a volume, one API process only. Then: move to the database |
| B10 | **No alert reaches anyone** (known, B-13): `alertmanager.yml.example` and `infra/watchdog/deploy.json` have only test receivers. The local watcher does not look at the workers | One real receiver after the owner's choice. Prometheus covers the workers if the profiles `workers` and `metrics-agent` are on |
| B11 | **W27 always holds:** `BN_BACKUP_DIR` needs a mount (`backend.config.env.example:59-60`), `compose.yml` has none | Read-only mount of the backup folder in `backend` and `worker-core` |

### C. Known and deliberate, or small

- Real AI orders do not work on a server: real providers are off and that worker runs in development only (`worker_main.py:192-193`). Needs its own decision and change.
- Upload limits differ: 64 MB in the app (`apps/frontend/src/lib/media-tools.ts:70`), 50 MB in the proxy (`Caddyfile.example:44`). Use 70 MB. Corrected on 2026-12-28: 70 MB on the address that stores a media file, 50 MB elsewhere.
- All visitors who are not signed in share one rate limit, because the frontend does not pass on their address. Acceptable for a pilot.
- `DEPLOYMENT_READINESS.md:75-78` is incomplete: no start of the database before step 6, no profiles, no certificate overlay for production,
  no first administrator, and the watcher checks only backend and frontend. Section 3 replaces it.

## 3. Order for going live (possible only after group A)

1. Developer: fix A1 to A10 and B1, B5; a second person reviews; CI is green on the reviewed commit.
2. Owner: section 4. Then harden the server (`bootstrap.example.sh`) and point the domain at it.
3. CI pushes both images; write their digests in the release list.
4. Put the reviewed release in `/srv/brain-nexus/release-<id>`. Write `deploy.env` (with the topology values) and `backend.config.env`; the secret manager writes the secret files, mode 0600.
5. Define the command once: `compose.yml` + `compose.workers.yml` + `compose.proxy.yml` (+ `compose.db-tls.yml`; production also `compose.workers-mtls.yml`), profiles `bundled-db` and `bundled-temporal` if used. Run it with `config --quiet`.
6. Run `python -m brain_nexus.config.check` in the backend image, and `worker_main check --role core` and `--role media`. All three must be clean.
7. Start only the database. `deploy_db.py provision`, back up, `migrate`, `status`.
8. Set up and start Temporal. Then `up -d --wait` for the rest.
9. Make the first administrator (A1), sign in with two steps, create one test client, check that a second client cannot see it.
10. Run one automation on its schedule and open one picture. This proves A2 to A6.
11. Start monitoring; send a test alert; the named person confirms it.
12. Run the backup, restore it into a new database, note the time. Rehearse one rollback.
13. T19 on staging, then T47, then T50. Production repeats steps 2 to 12 with the **same digests**. T51 is one single post. Nothing here replaces a signature.

## 4. What only the owner can supply

1. Written approval to buy, with a monthly limit; server, region and a second provider for backups and the outside watcher.
2. Domain, DNS access and a contact address for the certificate.
3. The sign-in provider (see B7) and who the first administrator is.
4. Secret manager, private image registry and who may push to it.
5. Cloudinary plan and an environment of its own for the server; backup storage; the person who keeps the private backup key offline.
6. Alert channel, person on duty and a substitute.
7. Temporal: own server or cloud. Who runs the internal certificates.
8. FFmpeg and H.264 licence position, with legal advice.
9. The named people for T19, T47 and T50.

**Not verified:** the images were not built, so B1 in the real image is a simulation of its folder layout. Nothing was tried on Linux, with a
real sign-in provider, real certificates, Temporal server, Cloudinary or a registry. What B7 says about Google, Keycloak and Auth0 is general knowledge.
