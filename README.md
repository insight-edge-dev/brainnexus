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
| `./dev.sh setup` | Install backend `.venv` (uv, locked) and frontend `node_modules` (npm ci) |
| `./dev.sh infra up \| stop \| status \| config` | Local Postgres/Temporal/Garage (never deletes volumes) |
| `./dev.sh sandbox --yes` | Backend :8000 + frontend :3100 with a fresh in-memory dev token. **Resets and reseeds** the synthetic `bn_proto_test` DB |
| `./dev.sh backend` / `./dev.sh frontend` | Start one app with `BN_SANDBOX_*` values from an existing session |
| `./dev.sh watchdog` | Reports that T22 is not implemented |
| `./dev.sh test contracts` | OpenAPI + JSON Schema + generated TS types are in sync |
| `./dev.sh test backend` | pytest against a **throwaway** Postgres container (the suite drops its DB) |
| `./dev.sh test frontend` | tsc, eslint, production build, offline Playwright |
| `./dev.sh test integration` | Connected Playwright tests against the running app on :3100 |
| `./dev.sh health` | Infra containers, backend, frontend BFF, Temporal UI |
| `./dev.sh stop` | Stop only processes started by `dev.sh` (PID files in `.run/`) |

URLs: frontend http://127.0.0.1:3100 · backend http://127.0.0.1:8000 (docs `/docs`) · Temporal UI http://127.0.0.1:8233

## Rules

No real provider calls, paid usage, live publishing or production deployment. No secrets in Git. Never edit
`reference/`. See `AGENTS.md` for the full rules and the production gate.
