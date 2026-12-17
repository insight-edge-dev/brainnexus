# Mission 72 Execution Plan (two developers + AI agents)

Windows verified against `MISSION_72_EXECUTION_V501.md` and `mission72V501.json`. The clock has **not started** (B-01).

| Window | Official lead / exit evidence | Dev 1 (L00, L02-A/B/C, T11, T13) | Dev 2 (L01 Guardian, L03, L04, L05) |
|---|---|---|---|
| H0–2 | L00+L06: named owners, capacity, blockers, actual commands; 0 spend | Review & sign H0 report; repo + remote decision | Review allocation; environment fixes (WSL2/Docker, Py 3.12) |
| H2–8 | Freeze contracts/scope/auth/mocks/identity/test harness/watchdog; contract + negative tests | T01 lock + lockfiles, T02 repo skeleton + CI, **T04 contracts (K01–K24, OpenAPI)**, T03 handoff protocol | T22 watchdog skeleton, T14 test-harness scaffolding (authoring only; L06 verifies), mock provider interface, T49 decision migration support |
| H8–18 | Scoped memory + quarantine, outbox, fences, reservations/meter, Agent DNA, recovery; no billed call | **T05 schema + RLS**, T42 tenant isolation, T06 prompt execution engine (registry-driven 65 roles), T09/T10, T29/T30 meter | T11 recovery (with Dev 1), T20/T21/T23 Guardian on mocks, T15 decision OS UI shell |
| H18–36 | Source/claim ledger, packaging, policy, manual takeover, UI, mock publish/receipt; synthetic E2E | T31–T37 cost DNA, wallet, settlement (mock), T13 compose staging definition | **T07 connector factory (mocks)**, **T08 content SOPs**, T12 quality, T16/T17 portal, T44/T45 views, T24–T28 Guardian; **synthetic WhatsApp vertical slice** |
| H36–42 | L00/L06 integrate, independent CI, rollback; T19/T47 prerequisites or HOLD | Integration, rollback docs | Integration tests; evidence collection |
| H42–54 | Human GO (T50) + exact canary (T51) **only if** all gates verified | **HELD** — expected (B-04..B-07) | **HELD** |
| H54–72 | Verify first result / final handoff | Honest handoff: LIVE/DRAFT/HELD per task | same |

## Parallel AI-agent rules
- One AI session per lane/sublane in its own Git worktree (`wt/<task-id>`); only after T04/T05 contracts are frozen.
- No two sessions edit the same module; shared contracts (`packages/contracts`) change only via L00-reviewed PR.
- Each session receives only its lane prompt from `AI_CODING_AGENT_PROMPTS_V501.md` + `CLAUDE.md`, not whole histories.

## First end-to-end milestone (synthetic WhatsApp market update)
Request → brand/channel scope check → Brain intake → workflow select (registry) → synthetic research → ideation → mock generation (LangGraph inside a Temporal activity) → financial-claim + brand-policy validation → approval request → synthetic publish via sole gateway → receipt labelled `SYNTHETIC` → audit event (K01 envelope) → dashboard status. Exercises T04/T05/T06/T07/T08/T15 contracts; does not close any task by itself.
