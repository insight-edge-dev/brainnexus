> **Superseded.** The restore is complete: see [WORKSTATION_MIGRATION_2026-12-24.md](WORKSTATION_MIGRATION_2026-12-24.md).
> This file is the checkpoint of 18:20 IST, kept as a record.

# Workstation migration: resume checkpoint (2026-12-24, 18:20 IST)

Safe stop before the laptop was moved. Everything is stopped. Nothing was pushed, deployed, published or deleted, and
no real provider was called. **Mission 41 is not complete: the final regression has not passed.**

## 1. Where things are

| Item | Value |
|---|---|
| Repository | `Desktop/Development/Projects/brainnexus`, branch `development/dec21-home` |
| Commits made on this workstation | `cf905a7` (four regression fixes), `78540e1` (loading state, stale confirmations), then this checkpoint's docs commit (`git log -1`) |
| Worktrees | `Projects/bn-worktrees/`: `b9-5-frontend` (**do not merge** `1942bd5`), `m41-journey-fixes`, `m39-e2e-scenarios`, `m39-lane-j-rc4-gaps`; all clean, the last three already merged |
| Database | `bn_sandbox_dev` at `0045_rc4_governance`, 125 tables; audit log 14,847 rows, both chains valid |
| Latest backup | `.local/backups/20261224T124617Z` (sha256 OK). The first backup after the restore, before any service ran, is `20261224T115816Z` |
| Temporal / Garage copies | `Desktop/Development/Backups/bn-checkpoint-20261224T1246Z` (Temporal SQLite integrity `ok`) |
| Docker volumes | `brain-nexus-dev_pgdata`, `_temporaldata`, `_garagemeta`, `_garagedata`: kept |
| Decrypted migration state | `Desktop/Development/Backups/bn-restore/state` (plaintext secrets; owner's Windows account and SYSTEM only) |
| Migration package | `Desktop/Development/Migration/BN_MIGRATION_20261224/package`: unmodified |
| Regression evidence | `.run/restore-regression/` (`partial/` holds the stopped backend shards) |

## 2. Restoration completed (do not repeat)

- Package: 26 checksums OK. Git: 94 refs identical, `fsck` clean. State archive: plaintext checksum matches the source.
- 3,088 state files copied and compared byte for byte; `.env`, `.local` and `.run` closed to other local accounts.
- Database: 125 table counts, roles, extensions and revision identical to the source before any service started.
- Temporal: 132 workflows were live after the first start, all present in the source copy. `verify_restore.sh` expects
  137 and reports FAIL: the server's 24-hour retention removed four closed runs. This is not a restore error, and the
  number keeps falling. The full history is in `bn-restore/state/BN_MIGRATION_20261224/staging/volumes`.
- The 8 open `CentralBrainWorkflow` runs are leftovers from 2026-12-19: dead task queues, no matching database rows.
  They stayed inert with both workers running. Leave them alone.
- Media: 120 of 120 registered assets match their SHA-256. All 59 console pages opened for the three identities used.
- Dependencies: backend on Python 3.12.10; Node 24.11.0 in `%LOCALAPPDATA%/Programs/node-v24.11.0-win-x64` (the
  default Node stays 22); Playwright Chromium 1260.

## 3. Missing: production-run media left on the source laptop

Production runs write media to `%TEMP%/brain_nexus_production` (`BN_PRODUCTION_RUNS_DIR` is unset), and the migration
package copied only `.local`. **53 records, 52 distinct files, 17 runs (2026-12-20 and 2026-12-21).**
`docs/operations/MIGRATION_MISSING_MEDIA_2026-12-24.csv` lists each run, file, SHA-256 and expected path.

- Source: `%TEMP%\brain_nexus_production` on the source laptop. Do not run Disk Cleanup or Storage Sense there.
- Copy it to the external SSD in a new folder, then to `Desktop\Development\Migration\brain_nexus_production` here.
- Expected location of each file: `<runs dir>/<run_id>/<pipeline>/artifacts/media/<file>`.
- Check each file against the CSV before restoring it. If the source folder is gone, the files are unrecoverable.
- Runs made here after the restore are copied to `.local/production-runs-from-temp`.

## 4. Test status (not all passing)

Run at `cf905a7`; `78540e1` has only had typecheck, lint and its 6 targeted browser tests.

| Suite | Result |
|---|---|
| Self-test, security (0 findings), contracts, migrations, config check, deploy check | passed |
| WhatsApp gateway | 41 passed |
| Frontend | 656 passed at `cf905a7`; **not rerun at `78540e1`** |
| Live integration | **118 passed, 1 failed, 3 skipped**; not rerun since |
| Backend (3 parallel shards, stopped by the operator) | **1,766 of 4,397 run: 1,751 passed, 15 failed; 2,631 not run** |

**Integration failure:** `content-center.spec.ts:88` expects HTTP 206 and gets 404 `NOT_STORED`: section 3's missing media.
**Integration skips:** `m41-three-client-journey.spec.ts:178`, `:208`, `:242`. The pages showed "No brand in scope" while
loading. Fixed in `78540e1`; the live tests have not confirmed it yet.

**Backend failures: OPEN, cause unknown.** Ten had been reported when the stop was requested; five more appeared before
the shards ended. The tracebacks were lost, because pytest prints them only at the end and the background shards
ignored Ctrl+C. Names come from matching result positions to the collected order. Unproven possibilities: the shards
interfering with each other or with the running stack, timing under load, or a real problem on this machine.

- `test_m41_e2e_three_client_journey.py`: `test_09`, `10`, `11`, `12`, `13`, `14`, `14b` (09 is the media-worker render;
  the later steps may only follow from it)
- `test_m41_lb_cloudinary_db.py`: `test_media_worker_uploads_under_a_db_issued_grant_and_the_core_registers_them`,
  `test_media_api_registers_streams_and_refuses_by_database_state`
- `test_cb_execution.py`: `test_memory_write_policy_and_versions`, `test_context_scoped_provenanced_and_missing_marked`
- `test_m39_onboarding.py`: `test_member_lifecycle_revokes_sessions_and_memberships`
- `test_m41_isolation_matrix.py`: `test_media_cloudinary_another_clients_hash_is_refused_before_any_provider_request`,
  `test_media_cloudinary_owner_preview_is_governed_by_the_live_activation_records`
- `test_m39_yt_api.py`: `test_publication_workflow_waits_and_reconciles_on_temporal`

**The four failures of the source regression** are fixed in `cf905a7`. Each passed afterwards: provider readiness
(20 targeted backend tests), Learning Center (frontend suite), "draft v2" and the client portal refusal (live, 4 repeats).

## 5. Resume

Start Docker Desktop and wait until it is running. Keep the source laptop's stack off. Then, in Git Bash:

```bash
cd ~/Desktop/Development/Projects/brainnexus
export PATH="$(cygpath -u "$LOCALAPPDATA")/Programs/node-v24.11.0-win-x64:$PATH"
export BN_PROVIDER_REAL_ENABLED=0 BN_YOUTUBE_REAL_TRANSPORT=0 BN_WHATSAPP_GATEWAY_ENABLED=0
export BN_CONNECTOR_EGRESS_ENABLED=0 BN_MEDIA_STORE_BACKEND=local BN_TEMPORAL_DISPATCH=queue
git status --short && git log --oneline -3     # expect a clean tree
docker volume ls                               # expect the four brain-nexus-dev_* volumes; if not, STOP
./dev.sh infra up
./dev.sh sandbox status | grep audit           # both chains valid=True
```

Diagnose the backend failures **before** starting the services, one file at a time, so nothing else competes:

```bash
mkdir -p .run/resume
T=src/brain_nexus/tests
for f in test_m41_isolation_matrix test_m41_lb_cloudinary_db test_cb_execution test_m39_onboarding test_m39_yt_api test_m41_e2e_three_client_journey; do
  ./dev.sh test backend $T/$f.py > .run/resume/$f.txt 2>&1; echo "$f exit=$?"
done
```

Start the application (it rebuilds the frontend, because the sources changed):

```bash
./dev.sh idp up
./dev.sh up > .run/resume/up.txt 2>&1          # migrate (no-op), watchdog, workers, backend, frontend
./dev.sh wa up
./dev.sh health
```

| URL | What |
|---|---|
| http://127.0.0.1:3100 | Console. `/session` signs in as Super Admin (`dev-platform-admin`) or a client viewer; no password (dev provider) |
| http://127.0.0.1:8000/docs | API documentation |
| http://127.0.0.1:8233 | Temporal UI |

Stop again with `./dev.sh workers stop all`, `./dev.sh stop`, `./dev.sh infra stop`.
**Never run** `./dev.sh sandbox reset`, `./dev.sh sandbox init`, `docker compose down -v` or any Docker prune.

## 6. Next tasks, in order

1. Find the cause of the 15 backend failures (section 5). If a file passes alone, find what the shards shared.
2. Recover the missing media (section 3) and verify it against the CSV.
3. Move production-run media out of temp storage: set `BN_PRODUCTION_RUNS_DIR` under `.local` in `dev.sh` for the
   backend and the core worker, with a self-test. Do not edit `dev.sh` while a `./dev.sh` command is running.
4. Run one complete regression on the final commit: every suite in sequence, the backend unsharded unless task 1 shows
   that sharding is safe (it took 86 minutes on the source laptop).
5. Write the final handover report and update `CURRENT_STATUS.md` with the results.
6. Follow-ups: the same lost confirmation in `PlatformPlansView.tsx` and `PlatformsOps.tsx`; refuse a real YouTube
   transport in sandbox mode before delivery (never set `BN_YOUTUBE_REAL_TRANSPORT=1` until then); correct the
   outdated setup steps in `LAPTOP_SETUP.md`, `DEVELOPMENT_GUIDE.md` and `DEVELOPER_HANDOVER.md`.

## 7. Waiting on the owner

- Copy the missing media from the source laptop (section 3).
- Rotate the exposed credentials: `CREDENTIAL_ROTATION_2026-12-24.md`. None has been rotated.
- Provider decisions D1-D7: `docs/sandbox/M41_REAL_BENCHMARK_APPROVAL_CHECKLIST.md`. No activation record exists.
- Name the independent reviewer, release approver and billing approver; sign T00.
- Confirm the GitHub repository's visibility: `TASK_QUEUE.md` asks for private, the T00 package records public.
