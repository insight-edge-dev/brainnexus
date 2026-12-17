# Architecture (target — pending L00 ratification)

```
web (Next.js/TS)  ──HTTP──►  api (FastAPI)  ──►  PostgreSQL 16 + pgvector (RLS forced)
                                  │                 ▲
                                  ▼                 │
                        Temporal (sole durable    workers (Temporal activities)
                        scheduler/state)  ───────►  ├─ agents engine (65 role manifests, registry-driven)
                                                    │    └─ LangGraph bounded graphs (LLM steps only)
                                                    ├─ connectors (mock-first; real adapters OFF)
                                                    ├─ media (FFmpeg)
                                                    └─ publishing (sole delivery gateway + outbox)
S3-compatible artifact store (immutable) · OpenTelemetry → Prometheus/Grafana
```

## Modules (Bible T02)
`core` (identity, scope, policy, K01 envelope, idempotency) · `agents` (role/capability registry + execution engine) · `prompt_registry` (versioned prompts, no auto-promotion) · `workflows` (Temporal definitions for W01–W34) · `memory` (per-brand scoped, quarantine, provenance) · `connectors` (provider interface + mocks) · `media` · `publishing` (gateway, passports, receipts) · `analytics` (metering, metrics) · `web` · `infra` · `tests` · `config` (brands/properties/routes as data).

## Deterministic control plane (never delegated to an LLM)
Auth/scope → policy & approval → cost reservation (reserve-before-use) → idempotent execution → validation → publish authorization → audit/evidence.

## Memory categories (mapping to Bible contracts PENDING full read of dnaV44/immuneV44)
Working (Temporal state) · factual/experiential/strategic (Postgres + pgvector, evidence refs) · procedural (Git-versioned registry) · media (S3). Cross-brand sharing disabled by default.

Assessment and stack comparison: `docs/h0/ARCHITECTURE_ASSESSMENT.md`. Decisions: `DECISIONS.md`.
