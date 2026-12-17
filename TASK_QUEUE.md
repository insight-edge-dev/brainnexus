# Task Queue

The full 52-task table is in `docs/h0/TASK_ALLOCATION.csv`. Every task is NOT_STARTED, and all owners and reviewers are PENDING.

## Now (H0, humans)
- [ ] L00 + L06 acknowledge the H0 start (UTC) — B-01
- [ ] Name lane leads, a third reviewer and the release approver + backup — B-03/B-04/B-05
- [ ] Approve a private remote — B-02
- [ ] Sign the requirement applicability proposal (confirm website OFF) — B-12
- [ ] Fill in estimates and availability — B-14
- [ ] Confirm the inner archive digest out of band — B-11
- [ ] Approve moving the Docker disk image to D: — B-19
- [ ] Decide on AVG HTTPS interception for dev tooling — B-18
- [ ] Decide on the Client Studio stack (B-22), the regulated-claims reviewer (B-23) and gate signing (B-24)
- [x] WSL2 + Docker restored; Python 3.12 installed — B-08/B-09 (resolved 2026-12-17)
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

## Analysis backlog
Current-authority coverage is complete. The optional backlog is the 277 historical/overlay-history files (no authority) and deeper reads of the READ_PARTIAL items (Master Specification V501 beyond the contracts, T01/T02/T04 entries; the L01/L03–L06 prompt bodies in codingAgentsV501).
