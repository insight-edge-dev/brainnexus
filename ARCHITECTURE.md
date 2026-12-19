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

## Sandbox implementation status (2026-12-19; sandbox prototype, not the baseline)
- **Central Brain V1** (`apps/backend/src/brain_nexus/agents/central_brain`): registry snapshot (65 roles) → deterministic intent → context assembly (per-brand, untrusted text quarantined) → planner (registry routing; an implementation runs only in the workflows it declares; per-step timeouts fit a 300 s total) → Temporal `CentralBrainWorkflow` running one activity per step → finalize (approval row, brand-memory record, calendar link). 22 roles / 31 capabilities are executable: W12, W09, W05, W14 (prepare-only), W10 (specifications only), W26 (policy changes; A29 prepare-only), W20 (context handoffs: W20 variants of A48, A46, A03), W08 (long-form YouTube, specifications only: A15 C058, A19 C052 + W08 variants), W04 (manual data fallback: A09 C047, A38 C048 + W04 variants of A42, A48; API `/sandbox/v1/evidence`). `validate_plan` refuses any step whose role is not the registry owner of that workflow step (T03 unknown receiver).
- **Content calendar and scheduling preparation** (`publishing/calendar.py`, migration `0004_calendar_scheduling`): `channel_schedule_config`, `content_calendar_entries`, `schedule_intents` (`publish_state` CHECK = `NOT_PUBLISHED`), append-only `calendar_events`. RLS is forced on all four. The publishing gateway is unchanged and stays the only path to delivery; W14 never calls it (the publish step is `BLOCKED_BY_POLICY`).
- **Brand policy versions (W26)** (`core/policy.py`, migration `0005_policy_changes`): append-only `policy_versions` (hash chain per brand) and `policy_impacts`; `approvals.decision` gains `REVOKED` (+ who/why/when/policy). RLS forced on both tables. Every execution reads the current version; the planner and the review steps enforce it.
- **Context handoffs (W20, T03 alignment)** (`agents/handoff/repository.py`, migration `0006_context_handoffs`): one durable task record per handoff; `task_id` is the primary key (one ID never exists in two scopes), five-part scope stored (niche `null`), passport/envelope/record/receipt/feedback with hashes; only the single human decision may change (trigger), RLS forced. The Context Passport carries references to authorized brand memory and decisions, never the chat transcript.
- **API/console**: `/sandbox/v1/brain/*`, `/sandbox/v1/calendar/*`, `/sandbox/v1/policy/*`, `/sandbox/v1/context/*`; Next.js pages Content Studio, Content Calendar, Policy & Rights and Context Handoffs through the same-origin BFF (token server-side only).
- **T22 watchdog foundation**: a separate process on :8090 with its own SQLite state; freeze consumers not wired yet.
