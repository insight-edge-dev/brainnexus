# Task Queue

Full 52-task table: `docs/h0/TASK_ALLOCATION.csv`. All tasks NOT_STARTED; owners/reviewers PENDING.

## Now (H0 — humans)
- [ ] L00 + L06 acknowledge H0 start (UTC) — B-01
- [ ] Name lane leads + third reviewer + release approver/backup — B-03/B-04/B-05
- [ ] Approve private remote — B-02
- [ ] Sign requirement applicability proposal (confirm website OFF) — B-12
- [ ] Fill estimates + availability — B-14
- [ ] Install WSL2 + fix Docker; install Python 3.12 — B-08/B-09

## Next (H2–8, after sign-off) — dependency order
1. T01 Technology lock (lockfiles, SBOM) — L00
2. T02 Repository & bootstrap (T02 modules, CI) — L00
3. T49 Decision closure & migration — L00
4. T22 Independent watchdog (skeleton) — L01
5. T03 Agent handoff protocol — L02-A
6. T04 Canonical API contracts (K01–K24, OpenAPI V501) — L00  ← freeze before parallel work
7. T05 Database & memory (RLS) / T06 Prompt execution — L02-A

## Later
Level-4+ tasks per `docs/h0/CRITICAL_PATH.md`; synthetic WhatsApp vertical slice in H18–36.

## Analysis backlog
189 current-authority reference files not yet read line-by-line (`docs/h0/SPEC_COVERAGE.json`). Priority: MASTER_PRD_V501.md, contracts/openapi-v501.json, dnaV44.json, immuneV44.json, CONTENT_DELIVERY_V47.md, nativeDeliveryProfilesV47.json, RC4 requirements index/addendum, RC3_CLOSURE_CONTRACT.md.
