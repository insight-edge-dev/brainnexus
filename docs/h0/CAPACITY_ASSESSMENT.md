# Capacity Assessment (H0)

**Status: PENDING actual inputs.** The registry contains no task durations, and no developer availability has been supplied. Nothing below is a commitment; numbers marked ASSUMPTION are placeholders for the team to overwrite.

## Required inputs (owner: each developer → L00)
1. Actual available hours per developer across the 72-hour window (sleep, other duties).
2. Per-task estimate in minutes (TASK_ALLOCATION.csv `estimate_minutes`), including review, test and integration time.
3. Named third reviewer availability for L06 gates.

## Workload shape (from registry — verified)
- 44 mandatory tasks, 185 tickets, 627 requirements, 53 query leaves needing task-specific evidence.
- Lane load (mandatory tasks): L00 5 · L01 11 · L02-A 6 · L02-B 5 · L02-C 4 · L03 1 · L04 2 · L05 5 · L06 5.
- Proposed split (TEAM_ALLOCATION.csv): Developer 1 = L00, L02-A/B/C, T11, T13 → **22 tasks**; Developer 2 = L01 Guardian T20–T28, L03, L04, L05 → **17 tasks**; L06 = 5 tasks needing a third person.

## Indicative scenario (ASSUMPTION — replace with real data)
- 2 developers × ~10 productive h/day × 3 days ≈ **60 developer-hours**.
- At a deliberately optimistic AI-assisted average of 3 h/task including tests + cross-review, 39 non-L06 mandatory tasks ≈ 117 h → **~2× the available capacity**.
- Many tasks are large on their own (e.g. T05 full RLS schema + restore drill, T13 three-server infra, T06 65-role prompt execution engine, T17 multi-brand portal).

## Conclusion
- A complete 44-task Mission 72 within 72 hours by two people is **not supported by the evidence**. The Bible itself states "No guarantee of 72-hour production" and "No deadline override".
- Independent of coding speed, T19+ are blocked by external gates (staging servers, third reviewer, release approver, entitlements).
- **Realistic Mission 72 objective:** H0 complete → contracts frozen (T01–T05, T42) → one synthetic end-to-end WhatsApp vertical slice through the shared architecture → Guardian/metering foundations with mocks → honest HELD report for T19/T47/T50/T51.
- Recompute with `runtime/preflight_v48.py::validate_h0_schedule(private_intake, available_minutes)` once real minutes exist.
