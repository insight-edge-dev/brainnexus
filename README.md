# BRAIN NEXUS

AI content automation platform. Release reference **5.0.2-RC4** (frozen engineering reference) · Engineering **GO** ·
Production **HOLD** · Live publishing / paid usage **OFF**.

> This branch (`integration/monorepo-sandbox`) consolidates the pre-T00 sandbox prototypes into one root (ADR-0021,
> sandbox only). It is **not** the formal baseline and not evidence for any task or gate. Read `AGENTS.md`,
> `CURRENT_STATUS.md` and `TASK_QUEUE.md` first.

## Layout

```
apps/
  backend/        FastAPI sandbox API (/sandbox/v1, /v501/tasks), forced-RLS Postgres, Temporal workflows,
                  LangGraph draft graph, zero-spend provider gateway, publish gate. Agents/Central Brain live here.
  frontend/       Next.js operator console (BFF proxy, Connected Sandbox / Offline Demo modes, Playwright tests)
packages/
  contracts/      openapi.json: the single authoritative API contract (exported by the backend, consumed by the frontend)
  schemas/        JSON Schemas for K01 envelope, scope, route, ack/error, ... + VERSION
infra/compose/    local dev stack: PostgreSQL 16 + pgvector, Temporal, Garage (S3). Secrets in git-ignored .env
docs/             H0 pack, spec analysis, decisions, task packs, progress checkpoints
tools/            H0 generators and infra verifier
reference/        frozen RC4 reference (git-ignored; re-extract from the digest-verified ZIP; never edit)
dev.sh            root development commands
brain-nexus.code-workspace   single-root VS Code workspace
```

Not created on purpose: `apps/watchdog` (T22 has no code yet; `proto/watchdog` holds no watchdog commits) and
`packages/api-client` (the typed client has a single consumer, `apps/frontend/src/lib/sandbox-client.ts`).

## Commands (Git Bash / WSL)

| Command | What it does |
|---|---|
| `./dev.sh up` | **Normal start.** Infra if needed (never recreated), migrate (idempotent), backend :8000, frontend :3100, health. **Never resets data** |
| `./dev.sh stop` | Stop the backend/frontend started by `dev.sh` (infra keeps running) |
| `./dev.sh health` / `./dev.sh status` | Services; `status` adds DB revision, per-table counts/digests and audit-chain verification |
| `./dev.sh infra up \| stop \| status \| config` | Local Postgres/Temporal/Garage, compose project `brain-nexus-dev` (never deletes volumes) |
| `./dev.sh backend` / `./dev.sh frontend` / `./dev.sh build` | Start one app (secrets from `.local/sandbox.env`) / build the frontend into `.next` |
| `./dev.sh sandbox init` | First-time setup: local secrets, roles, `bn_sandbox_dev`, migrations, idempotent seed (non-destructive) |
| `./dev.sh sandbox migrate \| status \| backup \| guard-check` | Migrate / inspect / `pg_dump` to `.local/backups/` / prove destructive test setup is refused |
| `./dev.sh sandbox reset` | **Destructive.** Interactive: type `bn_sandbox_dev`; backend must be stopped; backup taken first |
| `./dev.sh setup` | Install backend `.venv` (uv, locked) and frontend `node_modules` (npm ci) |
| `./dev.sh test contracts` | OpenAPI + JSON Schema + generated TS types are in sync |
| `./dev.sh test backend` | pytest against a **throwaway** Postgres container (refused anywhere else) |
| `./dev.sh test frontend` | tsc, eslint, production build into `.next-test`, offline Playwright (:3102) |
| `./dev.sh test integration` | Connected Playwright tests against the running app on :3100 (adds synthetic Studio requests) |
| `./dev.sh watchdog` | T22 watchdog foundation: start / status / ack / reset (monitoring only) |
| `./dev.sh test security` / `./dev.sh test migrations` | Secret and ignore-rule scan / migration round trip on a throwaway Postgres |
| `./dev.sh config check` | Validate the resolved configuration; names, sources and credential presence only (never a value) |
| `./dev.sh deploy check [--build]` | Validate the staging/production template `infra/deploy/compose.yml` (optionally build images; never pushes or deploys) |

PowerShell: `.\dev.ps1 <command>` runs the same script through Git Bash. Configuration (root `.env`, environments,
secrets): `docs/operations/CONFIGURATION.md`. **Installing on a server: `DEPLOYMENT_HANDOVER.md`.** Background: `docs/operations/DEPLOYMENT.md`. Handover and
CI: `docs/operations/DEVELOPER_HANDOVER.md`.

On Windows, don't pipe `up`/`backend`/`frontend` into another command (`| tee`, `| grep`): the started servers
inherit the pipe handle, so the pipeline waits until they stop. Redirect to a file instead.

### Databases and local files
| | Persistent sandbox | Automated tests |
|---|---|---|
| Database | `bn_sandbox_dev` (dev cluster, marked `bn:persistent`) | `bn_proto_test` in a throwaway container (:55432) |
| Roles | `bn_sandbox_owner` (NOLOGIN), `bn_sandbox_app` | `bn_proto_owner`, `bn_proto_app` (that container only) |
| Selected by | `BN_ENV=dev` | `BN_ENV=test` |
| Destructive ops | only `./dev.sh sandbox reset` (typed confirmation + backup) | allowed only with `BN_TEST_PG_DISPOSABLE=1` on a cluster with no persistent DB |

Git-ignored, project-local: `infra/compose/.env` (infra admin), `.local/sandbox.env` (app-role password, audit
HMAC key + key id, dev bearer token; generated once), `.local/data/sandbox_state.json` (Studio requests, drafts,
receipts, workflow records, idempotency), `.local/backups/`. The legacy `bn_proto_test` on the dev cluster is kept
untouched as the rollback source (see `docs/progress/MONOREPO_MIGRATION.md`).

URLs: frontend http://127.0.0.1:3100 · backend http://127.0.0.1:8000 (docs `/docs`) · Temporal UI http://127.0.0.1:8233

## Rules

No real provider calls, paid usage, live publishing or production deployment. No secrets in Git. Never edit
`reference/`. See `AGENTS.md` for the full rules and the production gate.
