# Decisions (ADR log)

Status key: PROPOSED (awaiting L00 + reviewer) · ACCEPTED · REJECTED · SUPERSEDED.

| ID | Decision | Status | Basis / impact |
|---|---|---|---|
| ADR-0001 | Modular monolith, single repo, Bible T02 module names; separate processes only for api, workers, web | PROPOSED | T02; fewer moving parts for 2 developers |
| ADR-0002 | Temporal is the sole durable orchestrator; **no Celery** | PROPOSED | T01 + P12 ("sole durable scheduler… no double orchestration") |
| ADR-0003 | SQLAlchemy 2 + Alembic; RLS via per-transaction `SET LOCAL` claims; reversible migrations | PROPOSED | T05 forced RLS, migration + restore |
| ADR-0004 | LangGraph only as bounded, in-memory graphs inside Temporal activities; no LangGraph checkpointer as durability; LangChain for structured output/adapters where simpler than SDK | PROPOSED | P12 |
| ADR-0005 | Agents = registry data run by one shared engine (role identity, allowlist, acceptance preserved per role) | PROPOSED | T06 "load 65 versioned role manifests" |
| ADR-0006 | Mock-first provider interface (capability check, timeout, retry cap, error normalization, usage/cost, idempotency); real adapters disabled | PROPOSED | T01 "optional providers disabled"; no spend |
| ADR-0007 | WhatsApp Channels publishing = manual native admin workflow + receipt capture until an official entitled API is verified; no browser automation | PROPOSED | Spec: "Never assume Business Messaging API is Channels API" |
| ADR-0008 | Python 3.12 for application code (host has 3.15) | PROPOSED | T01 default |
| ADR-0009 | Valkey deferred until a measured cache need | PROPOSED | Spec: "Valkey optional when cache justified" |
| ADR-0010 | ~~MinIO as local S3-compatible store~~ | SUPERSEDED by ADR-0012 | MinIO community images no longer published on Docker Hub (checked 2026-12-17) |
| ADR-0011 | Frozen reference extracted read-only under `reference/` and git-ignored; H0 views generated from the verified tree | ACCEPTED (H0 tooling) | Never modify frozen baseline |
| ADR-0012 | Garage v2.5.0 as **dev-only** S3-compatible store (AGPL-3.0, not distributed); staging choice deferred to T13 | PROPOSED | Spec: "S3-compatible storage"; B-20 |
| ADR-0013 | Local Temporal = official `temporalio/temporal` CLI dev server (bundled UI, SQLite file); staging = `temporalio/server` + PostgreSQL | PROPOSED | Fewer containers for 2 developers; not a staging substitute |
| ADR-0014 | All container images and packages pinned by digest/hash; prefer releases ≥14 days old | PROPOSED | T01 "Pin exact verified packages/image digests"; B-18 TLS interception |
| ADR-0015 | Official reference verification runs on WSL2 Ubuntu with official nodejs.org Node 22 LTS + ffmpeg; Windows replay is diagnostic only | ACCEPTED (H0 tooling) | Linux run 934/934; distro nodejs lacks TS stripping |
| ADR-0016 | Canonical contract representation: RFC 3339 UTC time, snake_case, one `Scope`/`Route` shape, `generation` ≥1 (`expected_generation` ≥0 on configure), legacy 24 ops (openapi.json 4.3.0: 17 POST + 7 GET) kept as parity baseline; boundary adapters for epoch/camelCase | PROPOSED | B-25; `docs/decisions/ADR-0016-…md`, `docs/spec_analysis/B25_contract_conflicts.csv`; needed before T04 freeze |
| ADR-0017 | Zero-spend enforcement: one provider gateway; deterministic order scope → kill switch → approved provider + rate card → cap > 0 → reserve credits; cap 0 denies every real call; mocks are `synthetic: true` | PROPOSED | B-26; K24 requires cap > 0 for production, so T51 cannot pass while cap = 0 |
| ADR-0018 | Signing: keep reference HMAC for internal evidence integrity; add Ed25519 detached signatures for H0, gate claims (T19/T47/T50/T51), spend approvals, release artifacts; keys via vault refs | PROPOSED | B-24 |
| ADR-0019 | Client Studio stays a separate owner-operated product; BRAIN NEXUS imports exported receipts via a T17 Python/PostgreSQL importer (`UNIQUE(tenant_id, receipt_id)`), imported config lands as draft, all OFF | PROPOSED | B-22; no new Cloudflare/paid infra |
| ADR-0020 | Regulated financial content: AI claim classifier may only raise risk; publish gateway requires named release_human approval of exact asset hash; generic-trading + tradomo regulated; daily buy/sell signal feature HOLD | PROPOSED | B-23; jurisdiction-specific compliance needs qualified human |
