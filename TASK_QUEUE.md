# Task Queue

The full 52-task table is in `docs/h0/TASK_ALLOCATION.csv`. Every task is NOT_STARTED, and all owners and reviewers are PENDING.

## Now (H0, humans) — consolidated in `docs/approvals/T00_APPROVAL_PACKAGE.md`
- [ ] **Re-enable AMD SVM in UEFI (B-08 reopened 2026-12-18), which blocks all local infrastructure**
- [ ] Confirm the GitHub remote is private and protect `main` (B-02)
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
- [ ] AI: once SVM is enabled, run compose up + `tools/infra/verify_dev_stack.py`; commit the evidence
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
