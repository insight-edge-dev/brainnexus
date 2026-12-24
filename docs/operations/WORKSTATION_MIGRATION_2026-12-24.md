# Workstation migration report (2026-12-24)

Result: **the development environment is fully restored on the new Windows workstation and does not depend on the
source laptop.** Everything stays sandbox, pre-T00: production HOLD, live publishing and paid usage OFF. Nothing was
pushed or deployed, and no real provider was called.

## 1. Restored state

| Area | Result |
|---|---|
| Migration package | 26 of 26 SHA-256 checksums OK; the package has not been modified |
| Git | 94 refs identical to the source inventory, `fsck` clean; restored at `333c1b3` on `development/dec21-home`; four worktrees recreated under `../bn-worktrees` |
| Encrypted state | Plaintext checksum equals the source record; 3,088 project files copied and compared byte for byte |
| Database | `bn_sandbox_dev` restored at `0045_rc4_governance` (now `0046_media_rights_decisions`); before any service started, all 125 table counts (39,944 rows), roles and extensions matched the source; both audit chains valid |
| Temporal | Namespace `brain-nexus-dev`, 8 open workflows, 0 schedules; every live workflow was in the source copy (section 3) |
| Object storage | Garage bucket `bn-dev-artifacts` present, 0 objects, as on the source |
| Registered media | 120 of 120 assets match their recorded SHA-256 |
| Production-run media | 93 runs, 1,088 files recovered from the source laptop's temp folder; 53 of 53 recorded files match (section 3) |
| Credentials | Every credential name in the restored `.env` is present; no encryption key was regenerated; values were never printed. **None is rotated yet** |
| Assistant session history | Archived only, in `Backups/bn-restore/state/_claude_code_history` |

## 2. Environment

Python 3.12.10 with uv 0.14.0 · Node 24.11.0 and npm 11.6.1 for this project (the machine's default stays Node 22) ·
Docker 29.10.2 · PostgreSQL 16.16 with pgvector 0.8.7 · Temporal CLI 1.10.1 (server 1.32.2) · Garage 2.5.0 ·
Playwright 1.66.1 with Chromium 1260 · Git 2.56.1. All packages come from the unchanged lockfiles.

Gitleaks, Trivy, `psql` and the Temporal CLI are not on the Windows PATH. The project uses its own secret scanner and
the tools inside the containers; only image scans and SBOMs need Trivy.

## 3. Differences from the source, explained

- **Temporal shows fewer workflows than the 137 in the manifest**, so `verify_restore.sh` reports one FAIL. The server
  deletes closed workflows after 24 hours. The full history is kept in the migration package.
- **The 8 open workflows are test leftovers** from 2026-12-19. Their queues no longer exist, no database row refers to
  them, and they stayed inert with the workers running. Closing them is an owner decision.
- **Production-run media was not in the package.** The application wrote it to the Windows temp folder. It was copied
  from the source laptop, verified, and moved to `.local/production-runs`. `./dev.sh` now uses that folder, and
  `./dev.sh sandbox backup` archives it together with the media store.
- **Windows long paths are off on this machine** (`LongPathsEnabled=0`). Paths of 260 or more characters fail; this
  caused 11 of the 15 backend failures first seen here. The test runner now uses a short folder. See section 6.

## 4. Services

| Service | Address |
|---|---|
| Console | http://127.0.0.1:3100 |
| Backend API and documentation | http://127.0.0.1:8000 and http://127.0.0.1:8000/docs |
| Temporal UI | http://127.0.0.1:8233 |
| Watchdog | http://127.0.0.1:8090 |
| Core and media workers (health) | http://127.0.0.1:8091/readyz and http://127.0.0.1:8092/readyz |
| Development identity provider | http://127.0.0.1:8189 |
| WhatsApp gateway (fake engines) | 127.0.0.1:47811 |

Sign in at http://127.0.0.1:3100/session. "Sign in to the Super Admin workspace" and `dev-platform-admin` open the
Super Admin portal; `dev-client-viewer` opens the read-only client portal. The development provider has no passwords.

**Start** (Git Bash, with Docker Desktop running):

```bash
cd ~/Desktop/Development/Projects/brainnexus
export PATH="$(cygpath -u "$LOCALAPPDATA")/Programs/node-v24.11.0-win-x64:$PATH"
export BN_PROVIDER_REAL_ENABLED=0 BN_YOUTUBE_REAL_TRANSPORT=0 BN_MEDIA_STORE_BACKEND=local BN_TEMPORAL_DISPATCH=queue
./dev.sh infra up && ./dev.sh idp up && ./dev.sh up > .run/up.txt 2>&1 && ./dev.sh wa up; ./dev.sh health
```

**Stop:** `./dev.sh workers stop all`, `./dev.sh stop`, `./dev.sh infra stop`. **Back up:** `./dev.sh sandbox backup`.

## 5. Final test results

The first complete run was at `c7884ec`: every suite passed except one backend test (4,396 of 4,397). That failure
is fixed (last row below). Mission 42 was then merged and tested again:

| Suite | First run, `c7884ec` | After Mission 42 |
|---|---|---|
| Backend | 4,396 passed, 1 failed (91 min) | 4,426 passed, 0 failed (`0111629`, all 259 files, two parallel groups: 94 and 59 min) |
| Frontend | 660 passed | 692 passed |
| Live integration | 122 passed | 122 passed |
| WhatsApp gateway | 41 passed | 41 passed |
| Self-test, security scan, contracts, migrations | passed | security, contracts and migrations passed |

After the merge, 59 console pages opened for each of three identities (operator, Super Admin, client viewer) with no
connection or script error.

The four failures of the source laptop's regression and the failures found here:

| Failure | Cause | Resolution |
|---|---|---|
| Provider readiness API test | The test pinned a count from a committed file that depends on the machine that generated it | The test now uses its own input. A real defect was fixed too: OpenAI pricing read READY without owner verification |
| Learning Center proposal | The test predated the `corrects_proposal_id` field that lane H added | Exact expectation updated; the correction path now has a test |
| Automation Studio "draft v2" | Saving reloaded the editor and discarded its own confirmation | Product fixed; the failing test is unchanged |
| Client portal access denied | The portal guard removed the page together with the backend's refusal | Product fixed; the failing test is unchanged |
| 3 skipped integration tests | Four pages said "No brand in scope" while still loading | Product fixed, with tests |
| 1 integration failure | Production-run media missing from the package | Media recovered |
| 11 backend tests | Windows path limit (4 directly, 7 after one failed media job) | Short test folder |
| 4 more backend tests | Failed only in the split run of 18:01 that was stopped; cause not established | Passed in the complete run; not reproduced |
| Activation records test (first complete run) | An approval's expiry was set by the PC clock and checked by the database clock | Product fixed (`b7cd378`): one clock decides |

## 6. Remaining security and activation items

- **Owner: rotate the exposed credentials** ([checklist](CREDENTIAL_ROTATION_2026-12-24.md)). The four tables that would hold data encrypted with
  `BN_YOUTUBE_TOKEN_KEY` were still empty on 2026-12-24.
- **Owner: enable Windows long paths** (administrator PowerShell, then restart the services):
  `New-ItemProperty -Path HKLM:\SYSTEM\CurrentControlSet\Control\FileSystem -Name LongPathsEnabled -Value 1 -PropertyType DWORD -Force`.
  Without it, media with very long client, brand or file names could fail to save.
- **Owner: delete the plaintext copies** in `Backups/bn-restore/state` (old `.env`, `BN API KEYS.txt`, `env.txt`,
  database dumps) once satisfied with this restore. Keep the encrypted package.
- **Backups are on the same disk as the data.** Copy `.local/backups` to the external SSD regularly.
- **YouTube and Cloudinary switches are fixed in Mission 42:** the YouTube adapter refuses a real transport before anything is
  sent, and Cloudinary obeys the master switch and the emergency stop. Keep both real switches at 0.
- Activation, governance and deployment blockers: `docs/sandbox/M41_CLOSURE.md`, sections D and F.

## 7. Next development tasks

See `TASK_QUEUE.md`, section "Mission 42".
