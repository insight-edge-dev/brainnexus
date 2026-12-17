# Architecture Assessment (H0)

Status: **proposal for L00 + independent review**. Bible references are to the frozen RC4 tree (V5.0.1 effective baseline). Where the master prompt's proposed stack differs from the Bible, the Bible wins unless an ADR is approved.

## 1. What the Bible fixes (T01 / T02 / P12 / master spec)

- **T01 Technology lock:** "Use existing compatible runtime first; default Python 3.12, FastAPI/Pydantic 2, PostgreSQL 16 + pgvector, durable Temporal or existing equivalent, Docker Compose, FFmpeg. Pin exact verified packages/image digests… OpenAI primary; benchmark offline; optional providers disabled." Acceptance: clean-host lockfile build, SBOM, license and vulnerability review.
- **T02 module layout:** `core, agents, prompt_registry, workflows, memory, connectors, media, publishing, analytics, web, infra, tests, config`; separate test/dev/prod, required CI checks, protected release branch.
- **P12 LangChain + LangGraph:** "Use direct SDK or LangGraph for bounded agent workflows where useful. Existing durable workflow engine/Temporal is **sole durable scheduler/state authority**; no double orchestration or competing job ownership."
- Tool catalogue: PostgreSQL/pgvector, FastAPI/Pydantic, Temporal, **Valkey optional when cache justified**, FFmpeg/FFprobe, Pillow/ImageMagick, Faster Whisper, Polars/DuckDB/Parquet, Playwright only when permitted, S3-compatible storage, OpenTelemetry/Prometheus/Grafana/Loki, Pytest, Promptfoo.
- **T13:** three servers CORE 12 GB / DATA 32 GB / MEDIA 64 GB; private mesh, TLS ingress, secret vault.
- **T05:** PostgreSQL with forced RLS, per-brand memory by default; SQLite permitted only as dev sandbox.
- Reference client studio (`client-studio-v501`) is Next.js-style app router + Drizzle SQL migrations (TypeScript), deployed target Cloudflare (`cloudflare-env.d.ts`).

## 2. Proposed stack vs Bible

| Proposed | Bible position | Recommendation |
|---|---|---|
| Python | 3.12 default | **Use 3.12** (host has 3.15 → install 3.12; pending approval) |
| FastAPI, Pydantic 2 | Required default | Adopt |
| SQLAlchemy 2 + Alembic | Not named; T05 requires migrations | Adopt (justified: migrations + RLS session vars) — ADR-0003 |
| PostgreSQL 16 + pgvector | Required | Adopt; RLS forced from day one |
| **Celery** | Not in spec; Temporal is *sole* durable scheduler | **Reject.** Competing job ownership violates P12 — ADR-0002 |
| Temporal | Required (no existing equivalent exists) | Adopt (Temporal dev server locally; self-hosted later) |
| LangGraph | Allowed for bounded agent workflows | Adopt **inside Temporal activities only**, no LangGraph checkpointer as durability — ADR-0004 |
| LangChain | Allowed | Use selectively (structured output, provider adapters); direct SDK when simpler |
| Valkey | Optional when justified | **Defer** until a measured cache need; not in Mission 72 critical path |
| S3-compatible storage | Named | Garage v2.5.0 locally (dev-only; MinIO images discontinued — ADR-0012), immutable artifact store |
| Next.js + TS + Tailwind + shadcn/ui | Not specified; reference studio is TS/Next-style | Adopt for `web` (T15/T17/T44/T45); reuse reference studio patterns |
| Playwright | "only when permitted" (scraping); fine for UI tests | Adopt for UI E2E tests only; no browser automation of WhatsApp/YouTube |
| FFmpeg | Required | Adopt |
| OpenTelemetry + Prometheus | Named | Adopt OTel SDK early; Prometheus/Grafana in staging |
| Docker Compose | Required | Adopt (blocked locally until Docker engine works) |
| Multi-provider (Gemini, Claude, HeyGen, ElevenLabs, Cloudinary) | OpenAI primary; optional providers **disabled**; Cloudinary rarely mentioned | Interface + mocks only; Cloudinary not justified for current scope |
| GitHub Actions | CI with required checks | Adopt once a private remote is approved |

## 3. LangChain / LangGraph compatibility matrix

| Concern | Use LangGraph/LangChain? | Owner of truth |
|---|---|---|
| Durable workflow state, retries, timers, schedules | **No** | Temporal |
| Multi-step LLM reasoning inside one activity (research → brief → draft → self-check) | Yes (LangGraph, in-memory, bounded steps) | Activity result persisted by Temporal |
| Structured output / schema validation | Yes (LangChain structured output) + Pydantic re-validation | Pydantic contract |
| Provider abstraction / model routing | Thin own interface; LangChain chat model adapters behind it | Provider registry + cost reservation |
| Tool calling | Only allowlisted tools per role manifest (T06) | Deterministic allowlist check before execution |
| Human-in-the-loop approval | **No** (LangGraph interrupts are not authority) | Approval service + Temporal signal |
| AuthN/AuthZ, tenant/brand scope, RLS | **No** | FastAPI deps + Postgres RLS |
| Cost reservation / idempotency / outbox | **No** | Postgres transactions (L02-B/C) |
| Publishing authorization | **No** | Sole delivery gateway + passport hash |
| RAG retrieval | Yes (retriever over pgvector), scoped by brand | Memory service enforces scope + quarantine |
| Prompt management | No LangChain hub; versioned registry in Git | `prompt_registry` (T06: "no automatic prompt promotion") |

## 4. Architecture decisions to ratify (ADR drafts in `DECISIONS.md` at repo root)

- ADR-0001 Modular monolith in one repo following T02 module names; separate processes only for API, Temporal workers, web.
- ADR-0002 Temporal as sole durable orchestrator; no Celery.
- ADR-0003 SQLAlchemy 2 + Alembic; RLS enforced via per-request `SET LOCAL` tenant/brand claims.
- ADR-0004 LangGraph confined to bounded activity-internal graphs.
- ADR-0005 Registry-driven agents: 65 role manifests + 185 capabilities loaded as data into one shared execution engine (identity, permissions and acceptance preserved per role). Not 65 services.
- ADR-0006 Mock-first providers; every adapter implements a common interface with capability check, timeout, retry cap, error normalization, usage/cost record, idempotency key; real adapters ship disabled.
- ADR-0007 WhatsApp Channels publishing defaults to **manual native admin workflow with receipt capture** until an official, entitled API path is verified.

## 5. Proposed enhancement (not in critical path)

"Development and deployment engine" inside Nexus Brain: **not present in the RC4 spec** as a task. Classified *post-Mission-72 proposal*; not scheduled. Closest existing items: T14 automated test factory, T18 self-evolution (post-launch), Guardian T20–T28.
