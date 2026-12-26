# Mission 44: completion list (owner directive of 2026-12-25)

One mission, one list. What counts is working, integrated functions and professional real content, not the number of tests or
commits. The state of every requirement: `PRODUCT_COMPLETION_MATRIX.csv` (made by `tools/sandbox/product_matrix.py`; edit
`PRODUCT_FEATURES_M44.txt`, never the CSV). Faults: `DEFECT_REGISTER_M44.md`. `VERIFIED_WORKING` is given only by a passed
journey of the integrated build, recorded in `ACCEPTANCE_M44.json`.

Baseline: the frozen RC4 release was verified again on 2026-12-25 (`verify_release.py verify-directory`: 490 files unchanged;
candidate prepared and verified: 302 files). The complete official run, 934 of 934, is that of 2026-12-17 on Linux
(`docs/h0/RELEASE_VERIFICATION.md`); the files have not changed since.

## Order of work
1. Creative engine: shot-by-shot edit, type and composition (lane C). Real runs: OpenAI script, no stand-ins, small stage (lane A).
2. Avatar & Voice Studio pages (studio lane).
3. Remaining gaps that need nobody outside: D-09, D-11, D-12, D-14 to D-17 and D-19 are closed in code (`m44/rc4`); see the register for what the owner still has to do (embedding authorization, release key, L00 review).
4. Merge everything, back up, migrate, restart. Consolidated approval request to the owner. Small real stage.
5. Journeys A to G in the browser on the integrated build; faults into the register and fixed.
6. Full real stage within the limits. One final regression. Guides, matrix, checkpoint.

## Journeys for acceptance
| ID | Journey |
|---|---|
| A | Super Admin: sign in, create client, plan and budget, brand, channels, providers, approve settings, watch a run |
| B | Client: sign in, brand, category, competitors and sources, preferences, avatar and voice, save an automation |
| C | Schedule fires, knowledge, Central Brain, script, creative plan, assets, narration, composition, quality, storage, preview |
| D | Open content, play or inspect, quality, ask for a revision, compare versions, approve, prepare a schedule |
| E | Connector, upload preparation, approval gates, simulated or authorized publication, receipt, status |
| F | Three clients at the same time: knowledge, media, credentials, budgets apart; one suspended, the others go on |
| G | Provider outage, timeout, no credits, worker restart, duplicate request: safe recovery, true status, nothing twice |
