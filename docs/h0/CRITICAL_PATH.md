# Critical Path (H0)

Generated from `DEPENDENCY_GRAPH.json` (registry DAG, 52 nodes, acyclic). **Unit-weighted** (task count) because no real task estimates exist yet; recompute with minutes once L00 records estimates (`runtime/preflight_v48.py::validate_h0_schedule` is the Bible's own checker for this).

## Longest dependency chain to production canary (12 tasks)

`T00 → T02 → T04 → T05 → T42 → T07 → T08 → T12 → T19 → T47 → T50 → T51`

Readiness intake → repo/bootstrap → API contracts → database & memory → tenant isolation → connector factory → content SOPs → quality calibration → staging evidence → Guardian & meter gate → human GO → canary.

## Fan-in hotspots

- **T47** (Mission 72 Guardian + meter gate) depends on 23 tasks: T19, T20–T37, T42, T44, T45, T49. Every L01 Guardian and L02-B/C commercial task is on the path to production.
- **T19** depends on T08, T11–T17, T24, T42.
- **T05** (Postgres schema + memory) has 30 direct dependents → freeze its contract first.

## Earliest parallel start (dependency level)

| Level | Tasks |
|---|---|
| 0 | T00 |
| 1 | T01 T02 T49 |
| 2 | T03 T04 T22 |
| 3 | T05 T06 |
| 4 | T09 T13 T14 T15 T29 T30 T42 |
| 5 | T07 T10 T31 T32 T34 |
| 6 | T08 T11 T16 T33 T35 T37 |
| 7 | T12 T17 T20 T21 T23–T28 T36 |
| 8 | T18 T19 T38–T41 T43–T46 |
| 9–12 | T47 → T50 → T51 → T48 |

Level 4 is the first wide parallel point (7 tasks across L01, L02-A/B, L05, L06) — this is where two developers + parallel AI worktrees pay off, **after** T04 contracts and T05 schema are frozen.

## Hard external gates on the path (not engineering-time)

T19 needs real staging infrastructure (T13: 3 servers) · T47 needs independent L06 verifier · T50 needs named human release approver · T51 needs verified native entitlement for the exact route. None of these exists today → the path stops at **T19 HELD** regardless of coding speed.
