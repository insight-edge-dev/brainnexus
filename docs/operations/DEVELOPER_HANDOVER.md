# Developer handover: local setup, commands, CI

Status: sandbox, pre-T00. Read `AGENTS.md`, `CURRENT_STATUS.md` and `TASK_QUEUE.md` first. Configuration is described in `CONFIGURATION.md` and deployment in `DEPLOYMENT.md`.

## 1. Supported shells

| Shell | How |
|---|---|
| Git Bash (Windows) | `./dev.sh <command>` |
| Linux / macOS bash | `./dev.sh <command>` |
| Windows PowerShell | `.\dev.ps1 <command>`, which forwards to `dev.sh` through Git for Windows' `bash.exe` (same logic) |

Prerequisites:
- Docker (Desktop) and Git;
- Python 3.12 with `uv` (see `uv.lock`);
- Node 24 with npm, first on `PATH` (the WhatsApp gateway refuses older versions).
- Windows: enable long paths (`LongPathsEnabled=1`, administrator). Without it, files with very long names can fail to save.

## 2. First-time setup (development)

Only for a new, empty environment. On a machine that already has a `bn_sandbox_dev` database, never run `sandbox init`.

```bash
./dev.sh setup                                   # backend .venv (uv sync --frozen) + frontend npm ci
cp infra/compose/.env.example infra/compose/.env # local container passwords: edit CHANGE_ME values
cp .env.example .env                             # provider credentials and local overrides (git-ignored)
./dev.sh infra up                                # Postgres+pgvector, Temporal dev server, Garage (volumes kept)
./dev.sh sandbox init                            # once: local secrets, roles, bn_sandbox_dev, migrations, seed
./dev.sh config check                            # validate configuration; never prints a value
```

## 3. Everyday commands

| Task | Command |
|---|---|
| Start everything (never resets data) | `./dev.sh up` |
| Stop the app processes (infra keeps running) | `./dev.sh stop`; infra: `./dev.sh infra stop` |
| Health | `./dev.sh health`; with DB status: `./dev.sh status` |
| Back up the database | `./dev.sh sandbox backup` (verified dump in `.local/backups/<UTC>/`) |
| Migrate the database | `./dev.sh sandbox backup && ./dev.sh sandbox migrate` |
| Rebuild the frontend | `./dev.sh build` (then `./dev.sh stop && ./dev.sh up`) |
| Backend tests (throwaway Postgres + throwaway Temporal; never the dev stack) | `./dev.sh test backend` (ports `BN_CI_PG_PORT`, `BN_CI_TEMPORAL_PORT`) |
| Migration validation | `./dev.sh test migrations` |
| Contracts | `./dev.sh test contracts`; regenerate: `apps/backend/scripts/export_openapi.py`, `export_schemas.py`, then `node scripts/gen_api.mjs` in `apps/frontend` |
| Frontend (typecheck, lint, build, offline e2e) | `./dev.sh test frontend` |
| Connected integration (running stack) | `./dev.sh test integration` |
| Secret and ignore-rule scan | `./dev.sh test security` |
| Provider configuration check (no request) | `./dev.sh config check`, and `provider_smoke.py --dry-run` |
| Deployment preparation | `./dev.sh deploy check` (template validation); `./dev.sh deploy check --build` (local images, no push) |

**Never run:**
- `./dev.sh sandbox reset` without the owner's explicit request;
- pytest against the dev stack (the harness refuses);
- any `--live` provider command without the approvals in `docs/sandbox/OPENAI_STAGING_EVALUATION.md`.

## 4. Continuous integration (`.github/workflows/ci.yml`)

| Job | Checks |
|---|---|
| security | `tools/ci/secret_scan.py`: credential-shaped strings, tracked env files, ignore rules, allowlist build context, `NEXT_PUBLIC_*` names |
| backend | Disposable Postgres service and Temporal dev server; migration round trip; full pytest |
| frontend | Contracts current; `tsc`; `eslint`; build; offline Playwright |
| dependencies | `npm audit --omit=dev --audit-level=high`; `pip-audit` of the locked Python set (version in `ci.yml`; the repository variable `BN_PIP_AUDIT_VERSION` may name another) |
| containers | `./dev.sh deploy check`; builds both images (no push); checks non-root and no env files in the images; backend fails closed without config |

- **No deploy job.** CI never uses a persistent development, staging or production database, and needs no secrets.
- **Not in CI:** connected integration tests, which need the full local stack (`./dev.sh test integration`).
- **Synthetic fixtures:** the scanner allow-lists synthetic test fixtures by fingerprint in `tools/ci/secret_scan_allowlist.txt`. Each entry carries a reason and needs review.

## 5. Where things live

| What | Where |
|---|---|
| Backend app and agents | `apps/backend/src/brain_nexus` |
| Settings layer | `apps/backend/src/brain_nexus/config/` |
| Frontend | `apps/frontend` |
| API contract (generated, never hand-edited) | `packages/contracts/openapi.json` |
| Local infra | `infra/compose/compose.dev.yml` |
| Deployment template | `infra/deploy/` |
| Watchdog configs | `infra/watchdog/` |
| Local secrets and state (git-ignored) | `.env`, `.local/`, `infra/compose/.env` |
