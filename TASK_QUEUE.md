# Task Queue

The full 52-task table is in `docs/h0/TASK_ALLOCATION.csv`. Every task is NOT_STARTED, and all owners and reviewers are PENDING.

## Now (H0, humans) — consolidated in `docs/approvals/T00_APPROVAL_PACKAGE.md`
- [x] Re-enable AMD SVM (B-08), done 2026-12-18 12:25
- [ ] **URGENT (B-02):** the GitHub repo `insight-edge-dev/brainnexus` is **PUBLIC** (checked via the API on 2026-12-18). Make it private (Settings › General › Danger Zone › Change visibility), review who has access, protect `main`, then authorize the push of `integration/monorepo-sandbox` + `main`. Decide whether the already-public H0 docs and author e-mail need follow-up.
- [ ] L00 + L06 acknowledge the H0 start (UTC) — B-01
- [ ] Name lane leads, a third reviewer and the release approver + backup — B-03/B-04/B-05
- [ ] Approve a private remote — B-02
- [ ] Sign the requirement applicability proposal (confirm website OFF) — B-12
- [ ] Fill in estimates and availability — B-14
- [ ] Confirm the inner archive digest out of band — B-11
- [ ] Approve moving the Docker disk image to D: — B-19
- [ ] Decide on PROPOSED ADR-0016 (B-25), 0017 (B-26), 0018 (B-24), 0019 (B-22), 0020 (B-23) and the B-18 note
- [x] Python 3.12 installed — B-09 (WSL2/Docker were resolved on 2026-12-17 and regressed on 2026-12-18, B-08)
- [x] Decision drafts for B-18, B-22…B-26 (AI, 2026-12-18; awaiting human decision)
- [x] AI: local stack up + `verify_dev_stack.py` 11/11 PASS (2026-12-18)
- [x] Clean official regression on POSIX — B-10 (934/934, AI-run; a human witness is still needed)

## Next (H2–8, after T00 sign-off), in dependency order
1. T01 Technology lock (lockfiles, SBOM) — L00 — pack: `docs/tasks/T01_TECHNOLOGY_LOCK.md`
2. T02 Repository & bootstrap (T02 modules, CI) — L00 — pack: `docs/tasks/T02_REPOSITORY_BOOTSTRAP.md`
3. T49 Decision closure & migration — L00
4. T22 Independent watchdog (skeleton) — L01
5. T03 Agent handoff protocol — L02-A
6. T04 Canonical API contracts (K01–K24; 52 `/v501` POST ops; representation ADR, B-25) — L00 — pack: `docs/tasks/T04_CANONICAL_API_CONTRACTS.md`. **Freeze before parallel work.**
7. T05 Database & memory (RLS) / T06 Prompt execution — L02-A

## Later
Level-4+ tasks per `docs/h0/CRITICAL_PATH.md`; the synthetic WhatsApp vertical slice falls in H18–36. The IR10-A…G regression cases (spec_analysis batch D) are mandatory in the real system.

## Sandbox track (pre-T00, ADR-0021; not task completion)
- [x] Backend foundation prototype (proto/backend-foundation, 169/169) · [x] Frontend prototype (proto/frontend-foundation, 39/39)
- [x] Execution packs T03, T05, T06, T22, T42 (`docs/tasks/`) with Dev 1/Dev 2 prompts
- [ ] Dev 1: generate OpenAPI from the backend prototype → typed frontend client; T03 handoff prototype (Temporal-durable, ADR-0026)
- [x] Dev 2: T22 watchdog **foundation** as a separate process (ADR-0024): `analytics/watchdog`, `./dev.sh watchdog`, 39 tests (incl. parametrized cases) with an out-of-process outage drill (2026-12-18, `08ccb10`). Frontend runs against the live backend (connected 12/12).
- [ ] Fold the C-16…C-24 hardening items into ADR-0016 before the T04 freeze (L00)
- [x] Single-root sandbox monorepo in `D:/BRAIN NEXUS` with persistent `bn_sandbox_dev` and isolated test DBs (2026-12-18, checkpoint #12)
- [x] Laptop handoff pack: `docs/setup/LAPTOP_SETUP.md`, secret audit of all branches (no credentials found), `.gitignore` hardened (2026-12-18, checkpoint #14). Push is blocked until the repo is private.
- [x] **Central Brain V1** in `apps/backend` (sandbox, 2026-12-18: `1eaa397`, `f8238a1`, `c2d11f6`; notes in `docs/progress/CENTRAL_BRAIN_V1.md`). Original scope: The scope comes from the spec's shared-runtime definition (`docs/spec_analysis/batch_F1_master_specification.md` §"shared runtime"): one engine that (1) loads a role manifest by ID/version from registry data, (2) deterministically validates tenant/brand/task/tool scope and the context passport, (3) acquires a bounded worker lease, (4) runs the configured tool or the zero-spend mock model through the provider gateway, (5) validates the result schema, (6) attaches a synthetic evidence receipt, and (7) routes to independent review (approval queue). It runs as a Temporal activity, with LangGraph only inside the activity. Required tests: cross-brand denial, unauthorized tool denial, unapproved paid call denial, schema-invalid result rejected, duplicate idempotency key never double-executes, synthetic evidence cannot satisfy a gate. Start: `./dev.sh up`; test: `./dev.sh test backend`.
- [ ] Next (sandbox): wire `analytics.watchdog.freeze.check` into the approval decision and publish gate (coordinate with the publishing owner, T22 pack); expose watchdog incidents read-only in the console health page
- [ ] HUMAN: run a live outage drill of the dev watchdog (stop the backend > 30 s, then `./dev.sh watchdog ack|reset ID --actor "<your name>"`); the reset needs a named human, so the AI did not do it
- [x] Second executable workflow: **W09 YouTube Shorts** (7 real handlers, 23 new tests; specs/manifests only, nothing rendered; 2026-12-19)
- [x] **W05 opportunity scoring + content calendar + W14 scheduling preparation** (sandbox, 2026-12-19): 8 new executable pairs (A10 C011, A12 C016, A13 C017, A04 O04, A03 O03, A27 O27, A42 C037, A29 C040 prepare-only), migration 0004, `/sandbox/v1/calendar/*`, Content Calendar page; publish stays blocked; backend 382 passed, connected 15/15
- [ ] **NEXT (sandbox, start 2026-12-20): W10 static images and carousel specifications** for the authorized WhatsApp channels (and YouTube community/thumbnail where the registry maps it). Specs and manifests only: no image generation, no provider call. Reuse the W09 creative chain (C022 storyboard, C023 visual identity, C024 graphics, C025 thumbnail selection, C026 captions, C027 metadata per `docs/h0/TICKET_MAPPING.csv`); take the exact W10 step order and roles from the registry snapshot at task start. Done = handlers + unit/integration tests + calendar format `static_post`/`carousel` + Studio/calendar wiring + docs.
- [ ] Then: **W26 compliance, policy and rights change management** (policy versioning, rights records, re-check of drafts/approvals on a policy change)
- [ ] Then: **W20 unified memory retrieval + T03 `AgentHandoff` alignment** (context passport, handoff contract)
- [ ] Then: remaining agents/workflows in the spec dependency order (`docs/h0/DEPENDENCY_GRAPH.json`, `TICKET_MAPPING.csv`); then advanced Central Brain capabilities (LLM steps only behind the mock gateway; no paid calls)
- [ ] HUMAN: GitHub publication blocked (spec-derived registry snapshot + H0 docs in 12 local commits); decide private repo/remote **or** approve the snapshot-as-local-file refactor + doc split (see `CURRENT_STATUS.md`)
- [ ] HUMAN: decide the 25 pending sandbox approvals on `bn_sandbox_dev` (incl. "Content portfolio 2026-12-18 (18 items)")
- [ ] HUMAN (later): authorize removal of `D:/BN-worktrees/*` and of the legacy `bn_proto_test` DB/roles once the single root is accepted

## Analysis backlog
Current-authority coverage is complete. The optional backlog is the 277 historical/overlay-history files (no authority) and deeper reads of the READ_PARTIAL items (Master Specification V501 beyond the contracts, T01/T02/T04 entries; the L01/L03–L06 prompt bodies in codingAgentsV501).
