# Developer 2 — AI coding-agent prompts (H2–8 foundation)

Proposed lanes for Developer 2 (UNSIGNED): **L01 Guardian** (T20–T28, T22 first), **L03** (T07), **L04** (T08, T12), **L05** (T15 T16 T17 T44 T45). Developer 2 is also the **independent reviewer for Developer 1's L00/L02 tasks** (T01, T02, T04 now).

### Validation of the provisional allocation against official lanes
| Your requested item | Official lane/task | Fit |
|---|---|---|
| Frontend, dashboard, approval interfaces | L05: T15 Human decision OS, T16 wizard, T17 portal, T44/T45 views | ✅ |
| Content workflows | L04: T08 Content production SOPs, T12 Quality calibration | ✅ |
| Media pipeline | L04 (FFmpeg packaging, native profiles) | ✅ |
| WhatsApp + YouTube integration | L03: T07 Connector factory (mock-first; WhatsApp = manual admin + receipt, ADR-0007) | ✅ |
| Integration testing | **L06** is independent QA — Developer 2 may write tests, but cannot be the independent verifier of code they or Developer 1 wrote for gate tasks (B-04) | ⚠ |
| Guardian (moved from Dev 1 for balance) | L01: T20–T28 | proposal: 22 vs 17 mandatory tasks |

None of Developer 2's implementation tasks are eligible in H2–8 except **T22** (deps T00, T02). T07/T08/T15/T16 need T04 + T05 (+T42). So H2–8 for Developer 2 = review T01/T02/T04 + T22 + UI/contract preparation.

---

## Prompt D2-REVIEW · Independent review of T01 / T02 / T04
```
You are assisting Developer 2 as the independent reviewer (human sign-off remains Developer 2's).
Check out the PR branch read-only. Read AGENTS.md and the task pack docs/tasks/<TASK>.md.
For each official deliverable/acceptance sentence, state PASS / FAIL / NOT EVIDENCED with file:line or command output.
Re-run the task's verification commands yourself in a clean clone; do not trust the author's logs.
Check: no secrets, no real provider enabled, pinned versions, tests not weakened, contracts match reference fixtures.
Output a review report for docs/evidence/<TASK>/REVIEW.md. You may not mark VERIFIED; the human reviewer signs.
```

## Prompt D2-T22 · Independent watchdog and incident fanout (L01) — after T02 merged
```
Worktree ../bn-wt/T22, branch feat/T22-watchdog.
Read: AGENTS.md, executionTasks T22 in docs/h0/TASK_ALLOCATION.csv and the reference (read-only) runtime/guardian.py, runtime/self_heal.py, docs/spec_analysis/batch_B_runtime_core.md.
Implement ONLY the T22 skeleton inside src/brain_nexus/analytics or core (as agreed in ARCHITECTURE.md): heartbeat registry, stale-worker detection, incident record (K17 contract from T04), incident freeze flag, fan-out through a notification interface with MOCK sinks only (WhatsApp/Slack/email automated delivery is HELD — COMMUNICATION_STATUS.md).
Tests: missed heartbeat → incident; duplicate incident idempotent; freeze blocks publish intents; sinks never contacted for real.
Report files, commands, results, evidence in docs/evidence/T22/, rollback.
```

## Prompt D2-UI-PREP · Dashboard design prep (no task closure)
```
Read-only analysis. Read docs/spec_analysis/batch_C_client_growth_ui.md, the 46 UI criteria in TEAM_REQUIREMENTS_TREE_RC3.json (uiRegister.criteria), and the reference demo RC4_CORRECTIVE_OVERLAY/demo/*.html.
Produce docs/architecture/UI_PLAN.md: page map for Owner / Team / Client modes, which criteria each page satisfies, which T04 contracts each page consumes, approval + manual-takeover flows, WhatsApp manual-admin publish + receipt capture screen, platform toggles with OFF/EXCLUDED states shown honestly.
Do not write application code until T04 is frozen and T15 is eligible.
```

## Next for Developer 2 (not yet eligible)
T07 connector factory (mock WhatsApp manual-admin + mock YouTube uploader) · T08 content SOPs · T15 Human decision OS · T16/T17 portal · Guardian T20–T28 · synthetic WhatsApp vertical slice (H18–36).
