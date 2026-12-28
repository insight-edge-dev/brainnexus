# Laptop setup: resume BRAIN NEXUS sandbox development

> **Partly outdated (2026-12-18).** The working branch is now `development/dec21-home`, and the database revision is the one in
> `CURRENT_STATUS.md`. To move an existing environment, restore a migration package instead of running `sandbox init`:
> `docs/operations/WORKSTATION_MIGRATION_2026-12-24.md`. Everyday commands: `docs/operations/DEVELOPER_HANDOVER.md`.

Scope: **local sandbox development only** (ADR-0021, pre-T00). T00 is unsigned · Production **HOLD** · live publishing and paid usage **OFF**. Nothing here provisions servers, calls real providers or publishes anything.

Branch to work on: **`integration/monorepo-sandbox`**. `main` holds only H0 documentation; do not merge the integration branch into it.

How far this is verified:
- **Verified on the desktop (2026-12-18):** every `./dev.sh` command below, all tool versions, the checksums and the test results.
- **Not yet run on a fresh machine:** the first-time path (steps 5–8), meaning `sandbox init` on an empty cluster and the Garage bootstrap. Record the result in the checkpoint after the first laptop run.

All paths below are relative to the repository root. Nothing depends on a drive letter.

---

## 1. Required software (desktop versions that pass every test)

| Tool | Version verified | Requirement / note |
|---|---|---|
| Git | 2.56.1 (Git for Windows, includes Git Bash) | `./dev.sh` needs a POSIX shell: use Git Bash on Windows, any shell on Linux/macOS |
| GitHub CLI `gh` | any current | For authenticated clone/push and for checking repository visibility |
| WSL2 | 3.0.5 (kernel 6.18) | Windows only; Docker Desktop backend. Needs hardware virtualization (SVM/VT-x) enabled in firmware |
| Docker Desktop | Docker 29.10.2, Compose v5.8.1 | WSL2 backend. Optional: set **Settings › Resources › Advanced › Disk image location** to a non-system drive (B-19) |
| Python | **3.12.x** (pyproject pins `==3.12.*`) | 3.12.10 and 3.12.16 both work |
| uv | 0.13.17 | Creates `apps/backend/.venv` from `apps/backend/uv.lock` |
| Node.js | 26.15.0 | Reference tooling needs ≥ 22.13; npm 11.21.3 |
| curl, sha256sum | bundled with Git Bash | Used by `dev.sh` health checks and the backup checksums |

Pinned container images (pulled automatically by compose; digests in `infra/compose/compose.dev.yml`): `pgvector/pgvector:0.8.7-pg16-bookworm`, `temporalio/temporal:1.10.1`, `dxflrs/garage:v2.5.0`.

Ports used: 5432 (Postgres), 7233/8233 (Temporal gRPC/UI), 3900/3903 (Garage), **8000 (backend)**, **3100 (frontend)**, 55432 (throwaway test Postgres), 3102 (offline Playwright).

## 2. Git and GitHub authentication

```bash
gh auth login                      # GitHub.com › HTTPS › authenticate in the browser
gh auth setup-git                  # let git use gh's credentials

# Use GitHub's private noreply address for commits, not a personal mailbox
# (GitHub › Settings › Emails › "Keep my email addresses private" shows the address).
git config --global user.name  "BRAIN NEXUS developer"
git config --global user.email "<id>+<username>@users.noreply.github.com"
```

**Before cloning, confirm the repository is private:**

```bash
gh repo view insight-edge-dev/brainnexus --json visibility,isPrivate
# expected: {"isPrivate":true,"visibility":"PRIVATE"}. Do not continue if not.
```

## 3. Clone and check out the working branch

```bash
cd ~/src                                    # any folder; prefer a path without spaces
git clone https://github.com/insight-edge-dev/brainnexus.git brain-nexus
cd brain-nexus
git switch integration/monorepo-sandbox     # creates the local branch tracking origin
git log --oneline -3                        # compare with the checkpoint in docs/progress/SESSION_CHECKPOINT.md
```

`.gitattributes` keeps `*.sh` and the generated contracts LF on every OS, so no `core.autocrlf` changes are needed.

## 4. Frozen reference (separate transfer, never in Git)

`reference/`, `reference_runs/` and every `*.zip` are git-ignored. Copy the supplied archive to the repository root over a private channel (see §12), then verify it and extract it:

```bash
sha256sum "BRAIN_NEXUS_V502_RC4_Current_Team_Handoff (4).zip"
# 8dadfadb791ed904ebcc33b62d201c439f12a8060e96a7a6305cb83ecca7c4db   (18,197,431 bytes)

mkdir -p reference/current_handoff reference/frozen_rc4
python -I -c "import zipfile,sys; zipfile.ZipFile(sys.argv[1]).extractall(sys.argv[2])" \
  "BRAIN_NEXUS_V502_RC4_Current_Team_Handoff (4).zip" reference/current_handoff
(cd reference/current_handoff && sha256sum -c BRAIN_NEXUS_V502_RC4_Corrective_Engineering_Handoff_HOLD.zip.sha256)
# inner: 19ae96c8a852e582672ead56cf505a93969c8faddd726b34c589ada0ef667497  (18,167,487 bytes)
python -I -c "import zipfile,sys; zipfile.ZipFile(sys.argv[1]).extractall(sys.argv[2])" \
  reference/current_handoff/BRAIN_NEXUS_V502_RC4_Corrective_Engineering_Handoff_HOLD.zip reference/frozen_rc4
python -I reference/frozen_rc4/verify_release.py verify-directory reference/frozen_rc4
# expected: PASS 5.0.2-RC4: 490 directory files (manifest + 489 hashed)
```

Expected layout: `reference/current_handoff/` (10 files) and `reference/frozen_rc4/` (490 files: `RC3_LOCKED_HANDOFF/`, `RC4_CORRECTIVE_OVERLAY/`, `RELEASE_MANIFEST.json` sha256 `27f0cd92…900b`, `START_HERE.md`, `verify_release.py` sha256 `d8f05b21…476f`). Never edit anything under `reference/`. `reference_runs/` is regenerated by the official candidate scripts (`docs/h0/RELEASE_VERIFICATION.md`) and does not need to be transferred.

The app does **not** need `reference/` to run. You need it for spec work and the H0 tools (`tools/h0/*`).

## 5. Install dependencies from the lockfiles

```bash
./dev.sh setup                    # backend: uv sync --frozen (apps/backend/uv.lock) · frontend: npm ci (package-lock.json)
(cd apps/frontend && npx playwright install chromium)    # browser for the Playwright suites
```

## 6. Local configuration (fresh values; never copy the desktop's secrets)

```bash
cp infra/compose/.env.example infra/compose/.env
python -I -c "import secrets;print('POSTGRES_PASSWORD='+secrets.token_urlsafe(36));print('GARAGE_RPC_SECRET='+secrets.token_hex(32));print('GARAGE_ADMIN_TOKEN='+secrets.token_hex(32))"
# paste those three lines over the CHANGE_ME/zero placeholders in infra/compose/.env (keep the other keys as-is)
```

`apps/frontend/.env.local` is optional (template: `apps/frontend/.env.example`). Leave `BN_SANDBOX_API_TOKEN` empty there, because `dev.sh` passes the token to the frontend process.

The sandbox secrets (`.local/sandbox.env`: app DB password, audit HMAC key + key id, bearer token) are **generated** by `./dev.sh sandbox init` in the next step. It writes the file once and never prints the values. All of these files are git-ignored.

## 7. Start infrastructure, initialize the persistent sandbox DB

```bash
./dev.sh infra up               # compose project brain-nexus-dev; never recreates containers or deletes volumes
./dev.sh sandbox init           # creates .local/sandbox.env, roles bn_sandbox_owner/bn_sandbox_app,
                                # DB bn_sandbox_dev (marker bn:persistent), runs Alembic migrations, idempotent synthetic seed
./dev.sh sandbox status         # expect: revision 0002 (head), table counts, audit chain valid=True
```

Migrations later: `./dev.sh sandbox migrate` (`./dev.sh up` also runs it). **Never** run `./dev.sh sandbox reset` unless you mean to drop the sandbox data. It asks for typed confirmation and takes a backup first.

### Garage (S3) one-time bootstrap (only for the `verify_dev_stack.py` S3 check; the app does not use it)

```bash
C="docker compose -f infra/compose/compose.dev.yml --env-file infra/compose/.env exec -T objectstore /garage"
$C status                                     # copy the node ID from the HEALTHY NODES table
$C layout assign -z dev -c 10G <node-id>
$C layout apply --version 1
$C bucket create bn-dev-artifacts
python -I tools/infra/verify_dev_stack.py     # expect 11/11 PASS (incl. forced-RLS isolation + S3 round trip)
```

## 8. Start the backend and frontend

```bash
./dev.sh up        # infra (if needed) + migrate + backend :8000 + frontend :3100 (builds .next on first run). NEVER resets data
./dev.sh health    # containers, backend /healthz, frontend, BFF proxy, Temporal UI
./dev.sh status    # health + sandbox DB (revision, counts, audit chain)
./dev.sh stop      # stops only what dev.sh started; infra keeps running
```

Open http://127.0.0.1:3100 (operator console) and http://127.0.0.1:8233 (Temporal UI). Logs: `.run/backend.log`, `.run/frontend.log`.

## 9. Run the isolated tests

```bash
./dev.sh test contracts     # OpenAPI + JSON Schemas + generated TS types in sync
./dev.sh test backend       # pytest in a THROWAWAY Postgres container (:55432); never touches bn_sandbox_dev
./dev.sh test frontend      # tsc + eslint + build into .next-test + offline Playwright (:3102)
./dev.sh test integration   # connected Playwright against the running app on :3100 (adds synthetic Studio requests)
./dev.sh sandbox guard-check   # proves the 3 destructive paths are refused
python -I tools/sandbox/check_credential_isolation.py   # token/secret isolation, expect 12/12
```

Desktop baseline (AI-run, **not gate evidence**): contracts ok ×3 · backend **209 passed** · offline Playwright **40/40** · connected integration **11/11, 0 skipped** · credential isolation **12/12** · guard-check 3/3 refused · verify_dev_stack 11/11.

Backend tests must go through `./dev.sh test backend`. Running `pytest` directly is refused by fail-closed guards, because the suite drops its own database.

## 10. Contracts workflow

After a backend API change: `apps/backend/scripts/export_openapi.py` → `packages/contracts/openapi.json`, then `npm run gen:api` in `apps/frontend`. Never hand-edit the generated files. `./dev.sh test contracts` must pass.

## 11. Continue development (Central Brain V1)

Read `CURRENT_STATUS.md`, `TASK_QUEUE.md` and the latest entry of `docs/progress/SESSION_CHECKPOINT.md` first. The next task and its scope are in `TASK_QUEUE.md` (Sandbox track). Work in `apps/backend` (agents and Central Brain stay in the backend), on `integration/monorepo-sandbox` or a `feat/<slug>` branch off it.

## 12. Files that travel outside GitHub (private channel only: encrypted USB, or a private, access-controlled share; never a public upload service)

| Item | Needed? | Integrity check |
|---|---|---|
| `BRAIN_NEXUS_V502_RC4_Current_Team_Handoff (4).zip` (18,197,431 bytes) | **Yes**, for spec/reference work | sha256 `8dadfadb791ed904ebcc33b62d201c439f12a8060e96a7a6305cb83ecca7c4db`; inner ZIP `19ae96c8…7497` (checked by its `.sha256` sidecar, §4) |
| Out-of-band owner confirmation of the inner digest (B-11) | Still PENDING | none |
| Sandbox DB backup `.local/backups/<timestamp>/` (`bn_sandbox_dev.dump`, `sandbox_state.json`, `SHA256SUMS`) | **Optional.** Only to keep the desktop's synthetic demo records | `sha256sum -c SHA256SUMS` in that folder |
| `.local/sandbox.env`, `infra/compose/.env` | **No.** Generate fresh values on the laptop (§6–7) | none |
| `reference_runs/`, `.venv*`, `node_modules/`, `.next*/`, `.run/` | **No.** Regenerated | none |

**About restoring the demo DB (optional, not yet verified on a fresh machine).** The audit chain is HMAC-signed with the desktop's audit key (`key_id` per row). A dump restored on a laptop with fresh secrets loads, but `sandbox status` reports the old rows as unverifiable. There are two clean options:
1. **Recommended:** start from the synthetic seed (`./dev.sh sandbox init`). The demo data is synthetic and re-seedable.
2. **Keep the records:** restore the dump, then pin the old rows with `scripts/sandbox_db.py rotate-audit-key` (needs a human attestation file; see `apps/backend/src/brain_nexus/core/audit.py`). Transferring the desktop audit key instead is discouraged.

There is no `./dev.sh` restore command yet. Write down the exact steps the first time you restore and add them here.

## 13. Notes from the first fresh-machine run (2026-12-18, Windows laptop)

- **Port 5432 already taken** (e.g. a native PostgreSQL Windows service): set `POSTGRES_PORT=15432` (any free port) in `infra/compose/.env`. `dev.sh`, the backend settings and the tools all read it. Do not stop someone else's database service.
- **Garage commands in Git Bash**: prefix with `MSYS_NO_PATHCONV=1`, otherwise `/garage` is rewritten to `C:/Program Files/Git/garage` and the exec fails.
- **Archive names** may lack the ` (4)` suffix; trust the sha256, not the filename.
- **Credential isolation on a fresh cluster** reports 9/10: the legacy `bn_proto_test` DB from the desktop does not exist, so "denied on bn_proto_test" fails with "database does not exist". Expected; not a leak.
- **`uv`**: `py -3.12 -m pip install --user uv==0.13.17`, then add `%APPDATA%/Python/Python312/Scripts` to `PATH` for `./dev.sh setup`.
- Node 24.11 passed every frontend suite (desktop used 26.15).

## 14. Synchronize newer work and apply migration 0004 without resetting your database

Migration `0004_calendar_scheduling` only **adds** four tables and widens one status check. It drops nothing and keeps your existing data.

1. Get the code. As of 2026-12-19 the newest commits (`f0bd4dd`, `a0b6734`, `4925b29` and the end-of-day docs commit) are **not on GitHub**: the repository is public and those commits contain spec-derived material (see `CURRENT_STATUS.md`, Git line). Until the owner provides a private remote, they travel as a git bundle over a private channel (same rules as §12):
   ```bash
   # on the machine that has the work
   git bundle create .local/handover/brainnexus-integration-<date>.bundle integration/monorepo-sandbox
   git bundle verify .local/handover/brainnexus-integration-<date>.bundle
   # on the receiving machine (inside the existing clone; nothing is overwritten)
   git bundle verify /path/to/brainnexus-integration-<date>.bundle
   git fetch /path/to/brainnexus-integration-<date>.bundle integration/monorepo-sandbox:refs/remotes/bundle/integration
   git log --oneline -5 bundle/integration
   git switch integration/monorepo-sandbox && git merge --ff-only bundle/integration   # stop if not fast-forward; ask
   ```
   Once a private remote exists, use `git fetch` + `git merge --ff-only` instead.
2. Install the lockfile dependencies again (they did not change for 0004, but this is cheap): `./dev.sh setup`.
3. Back up first, then migrate (both are non-destructive):
   ```bash
   ./dev.sh sandbox backup          # writes .local/backups/<UTC timestamp>/
   ./dev.sh sandbox migrate         # -> revision 0004_calendar_scheduling
   ./dev.sh status                  # expect: revision 0004 (head 0004), audit valid=True, publish_records 0
   ```
   Never run `./dev.sh sandbox reset` for this. `./dev.sh up` also runs `migrate` and never resets data.
4. Restart only the apps: `./dev.sh stop` then `./dev.sh up`, or restart just the backend and frontend (`./dev.sh build` first for the frontend).
5. Verify: `./dev.sh test backend` (throwaway DB, expect 382 passed), `./dev.sh test contracts` (ok×3), `./dev.sh test frontend` (40/40), `./dev.sh test integration` (15/15, needs the running apps). Open http://127.0.0.1:3100/calendar.

### 14a. Migration 0005 (W26 policy changes, 2026-12-19 day 2)

`0005_policy_changes` is also additive: two new append-only tables (`policy_versions`, `policy_impacts`), four nullable columns on `approvals` (`revoked_by`, `revoked_reason`, `revoked_at`, `revoked_by_policy`) and a wider `approvals.decision` check (adds `REVOKED`). It drops nothing. Same procedure: `./dev.sh sandbox backup`, then `./dev.sh sandbox migrate` (→ `0005_policy_changes`), then `./dev.sh status` (expect revision 0005, head 0005, audit valid, publish_records 0). From a database still at 0003, one `migrate` applies 0004 and 0005 in order. The backend needs 0005: without it every Central Brain run fails while reading the brand policy, so migrate before restarting the backend. Test counts after W10/W26/W20 are not yet verified (the suites have not run since; see `docs/progress/SESSION_CHECKPOINT.md`).

### 14b. Migration 0006 (W20 context handoffs, 2026-12-19 day 2)

`0006_context_handoffs` is additive: one new table (`context_handoffs`, forced RLS, a guard trigger that allows only the single human decision `PENDING_ACCEPTANCE` → `ACCEPTED`/`REJECTED`) and one trigger function. It drops nothing and changes no existing table. Same procedure: `./dev.sh sandbox backup`, `./dev.sh sandbox migrate` (→ `0006_context_handoffs`; from 0003 one run applies 0004, 0005 and 0006 in order), then `./dev.sh status` (expect revision 0006 = head, audit valid, publish_records 0). Migrate before restarting the backend: the Context Handoffs page and W20 runs need the table (other workflows do not read it).
