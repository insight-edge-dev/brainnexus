# H0 Readiness Matrix: BRAIN NEXUS 5.0.2-RC4

**For:** the owner, L00 and L06. **Prepared:** 2026-12-18 (UTC ≈ 18:30) by an AI coding agent on the laptop workstation.
**Status: UNSIGNED. H0 is NOT complete and has NOT formally started** (no L00/L06 acknowledgement, B-01). Every
"verified" below means *AI-run and reproducible*. None of it is independently accepted gate evidence, and none
of it can satisfy a QA501 leaf, which needs `source: PRIVATE_ACTUAL`, a signed H0 assignment and a named
distinct verifier.

## 0. Update 2026-12-19: owner decisions applied

- **Repository stays public** (owner decision). The formal requirement for an *actual private repository*
  (T00 deliverable; `H0_PRIVATE_REPO_DISCOVERY_V501.md` step 2; H0_KICKOFF) is **not met**. It is recorded
  as an owner-accepted deviation (B-02), not as resolved. The Bible's preflight does not test visibility, so
  this gap shows only in this matrix. Mitigation:
  - identities, the private intake and private evidence live only in git-ignored `.local/h0/`, and
    `build_h0_intake.py` refuses to write a filled intake anywhere else;
  - the tracked-file secret scan passes.
- **Team = two developers + AI assistance.** The Bible's preflight run on role handles (in memory) shows the
  minimum staffing that passes the H0 phase:

  | Staffing | `check_h0` missing paths |
  |---|---|
  | 2 developers only | `independent_qa.independence`, `release_approver.independence` |
  | 2 developers + owner as release approver | `independent_qa.independence` |
  | 2 developers + independent QA | `release_approver.independence` |
  | **2 developers + 1 non-developer independent QA + owner/founder as release approver** | **none**, then only `mode` until a named human confirms the private intake |

  AI review cannot fill the QA or approver role (AGENTS.md; B-04).
- **Closing procedure:**
  1. Copy `docs/h0/intake/assignments.example.json` to `.local/h0/assignments.json` and fill it with handles.
  2. Run `py -3.12 -I tools/h0/build_h0_intake.py <V501_LOCKED_BASELINE> <TREE> .local/h0/H0_INTAKE.json .local/h0/assignments.json`.
  3. Run `py -3.12 -I <V501_LOCKED_BASELINE>/runtime/preflight.py .local/h0/H0_INTAKE.json --phase h0`.

  The pipeline was tested end to end with role handles: the result was HOLD `['mode']` only, and the test files were deleted.

## 1. What "H0" means here (authoritative sources)

H0 is the Mission 72 window **M00 "H0–2: Start and assign"** (`mission72V501.json`). It depends on **T00
Private readiness intake** and **T49 Decision closure and migration (start)**. It is not product
development. The checklist below comes from these sources:

| Source | Clause used |
|---|---|
| `executionTasks[T00]` (RC3 tree = `executionV501.json`) | deliverable, acceptance, fallback |
| `executionTasks[T49]` | deliverable ("start decision closure at H0"), acceptance |
| `teamQueryTree.leaves` | QA501-Q04-01 ACCOUNT_INVENTORY (T00), QA501-Q10-01 H0_ACTUAL (T00), QA501-Q10-04 RELEASE_INTEGRITY (T49) |
| `mission72V501.json` M00 | output and gate |
| `reference/current_handoff/H0_KICKOFF.md` | master prompt and "Private report" contents |
| `H0_PRIVATE_REPO_DISCOVERY_V501.md` | first-60-minutes steps; the structural checks `verify_v501.sh` and `preflight.py --phase h0/discovery` |

The row numbers below are only for this table. They are **not** requirement IDs.

## 2. The Bible's own structural checker (authoritative, machine-run)

`python -I runtime/preflight.py .local/h0/H0_INTAKE_DRAFT.json --phase h0|discovery` was run on an
intake **built from real repository facts** (`tools/h0/build_h0_intake.py`):

| Phase | Result | Missing paths | Of which need a human | Technical gaps |
|---|---|---|---|---|
| `h0` | HOLD (exit 2) | 14 | 14: 7 lane owners, 3 L02 sublanes, integration owner, 2 independence bindings, `mode` (becomes `private_intake` only when signed) | **0** |
| `discovery` | HOLD (exit 2) | 166 | 166: 52 task owners, 52 ETAs, 44 "mandatory task still HELD" (all gated on T00), capacity ref, reviewer ref, review time, plus the h0 items | **0** (see note) |

Passing technical fields: repository reference, a valid pinned `base_sha`, and
`realPublishing`/`commercialCheckout`/`autoRecharge = false`.

Note: one discovery path, `commands.task_specific`, appears only because every task is HELD. An
**in-memory what-if** with the 14 tasks that have real sandbox checks
(`PREFLIGHT_command_map_whatif.json`, kept privately, see `docs/spec_analysis/README.md`) gives **0 command/cwd/artifact structure errors**.
Only `owner_ref` and `estimate_minutes`, both human inputs, remain.

Honesty rule applied: unknown human fields are `null`, never "PENDING". The reference `ident()` check
accepts "PENDING" as a real identity and would hide the gap.

## 3. Requirement-by-requirement matrix

Legend:
- **AI-VERIFIED**: done and reproduced by the AI, awaiting independent verification.
- **PARTIAL**
- **NOT IMPL.**
- **BLOCKED-TECH**: blocked by a technical dependency.
- **BLOCKED-HUMAN**: blocked by a client or human approval.

| # | Requirement (source) | State | Evidence / gap | Blocker |
|---|---|---|---|---|
| 1 | Named leads L00–L06 and L02-A/B/C (T00 D; M00) | BLOCKED-HUMAN | preflight `laneOwners.*`, `sublaneOwners.*` missing; proposal in `TEAM_ALLOCATION.csv` | B-03 |
| 2 | Distinct independent reviewer per task; second reviewer for L06 artifacts (T00 D; H0_KICKOFF) | BLOCKED-HUMAN | `independent_qa`, `taskDiscovery.independent_reviewer_ref` missing | B-04 |
| 3 | Separate release owner/approver + backup (T00 D) | BLOCKED-HUMAN | `release_approver` + independence missing | B-05 |
| 4 | Existing private repository + pinned real base SHA (T00 D; H0_KICKOFF) | **UNMET by owner decision** | Repo exists; `base_sha` pinned and accepted by preflight. Owner keeps it **public** (2026-12-19): formal deviation; private material kept in `.local/h0` | B-02 (decided deviation) |
| 5 | Three actual server specs (T00 D) | BLOCKED-HUMAN | none exist; provisioning is paid | B-06, B-16 |
| 6 | Account entitlements / ACCOUNT_INVENTORY (QA501-Q04-01) | BLOCKED-HUMAN | absent accounts stay HELD; nothing inferred from URLs | B-07 |
| 7 | Exact client-approved property/channel configuration; others OFF (T00 D; H0_KICKOFF) | PARTIAL | **Technical enforcement AI-VERIFIED**: only 7 WhatsApp + 3 YouTube in planning scope, live OFF, other platforms deny (`sandbox_tasks/T07.log` 59 passed, `T15.log` 26 passed). Written client confirmation outstanding (scope is "owner-reported verbal") | client |
| 8 | Founders/approvers and financial authority recorded (T00 D; discovery step 2) | BLOCKED-HUMAN | `privateOwnerRefs.*` null | B-03, B-16 |
| 9 | Credentials kept out of public spec and repo (T00 D) | AI-VERIFIED | `verification_20261218/credential_isolation.log`: no secret value in 906 tracked/log/build/report files; PASS 9/9 applicable, 1 N/A | B-02 (public repo) |
| 10 | Freeze enabled/disabled/deferred acceptance scope; signed 574+53 applicability (T00 D V4.6; H0_KICKOFF) | PARTIAL | unsigned proposal `REQUIREMENTS_APPLICABILITY.json` (website OFF status to confirm) | B-12 |
| 11 | 52-task map: owner, real private CI command, evidence path, capacity/ETA, blocker (QA501-Q10-01) | PARTIAL | `H0_INTAKE_DRAFT.json` (kept privately): 52 rows (44 mandatory), all HELD with reasons. 14 tasks have task-specific shell-free argv + artifact + SHA-256 (`sandbox_tasks/RUNS.json`, 14/14 exit 0). No remote CI. Owners and estimates missing | B-03, B-14, B-02 |
| 12 | No placeholder evidence (T00 D) | AI-VERIFIED | nulls instead of placeholders; every AI run carries `synthetic: true`, `gate_evidence: false`; synthetic receipts rejected by gate validators (tests) | — |
| 13 | Structural preflight run on the intake (discovery step 4) | AI-VERIFIED (result HOLD) | §2; private: `PREFLIGHT_h0.json`, `PREFLIGHT_discovery.json` | human inputs |
| 14 | Current RC4 reference commands on a fresh candidate (H0_KICKOFF; T00 `verify_v501.sh`) | PARTIAL | 934/934 exit 0 on Linux (desktop, 2026-12-17, `RELEASE_VERIFICATION.md` §4). Not repeated on the laptop (no Linux distro installed). Needs a human witness | B-10 |
| 15 | Release integrity: hashes match, no silently changed archives (QA501-Q10-04) | AI-VERIFIED | `release_integrity/laptop_reverify.log` (2026-12-18T18:23Z): outer `8dadfadb…c4db`, inner sidecar OK, `verify_release.py` PASS 490 files, manifest `27f0cd92…900b` | B-11 (out-of-band digest) |
| 16 | Watchdog failure domain validated (T00 acceptance) | PARTIAL | Sandbox foundation: separate process, own state, registration before startup, absent/stale detection, dedup, escalation, freeze, human reset (`sandbox_tasks/T22.log` 39 passed). Production needs a separate failure domain watching `core`/`data`/`media` at 60 s, which needs servers | B-06, B-13 |
| 17 | At least one authorized canary, or all HELD (T00 D) | BLOCKED-HUMAN | no verified entitlement → all HELD (correct state) | B-07 |
| 18 | Unavailable connectors held; sandbox without credentials, no live side effects (T00 acceptance + fallback) | AI-VERIFIED | publish gate denies disabled platforms, spend cap 0 denies real calls (`T07.log`, `T29.log` 23 passed); live publishing OFF in health | — |
| 19 | Capacity/schedule feasibility, `validate_h0_schedule` (discovery step 4) | BLOCKED-HUMAN | needs real per-person minutes and estimates | B-14 |
| 20 | Signed QUERY_H0_ASSIGNMENTS: 53 leaf commands, HMAC by a trusted private issuer (discovery step 5) | BLOCKED-HUMAN | draft table of all 53 leaves (HELD) in the intake; signing needs a private issuer, key and named humans | B-02, B-03, B-04, B-24 |
| 21 | T49: start decision closure; freeze defaults; record owner of missing inputs | PARTIAL | ADR-0001…0026 PROVISIONAL-DEV; decisions B-18, B-22…B-26 drafted; owners of missing inputs recorded in `BLOCKERS_REGISTER.csv` | L00 acceptance |
| 22 | L00 + L06 acknowledge real H0 start, UTC (H0_KICKOFF) | BLOCKED-HUMAN | not acknowledged | B-01 |
| 23 | Communication configuration status (H0_KICKOFF) | AI-VERIFIED (status recorded) | `COMMUNICATION_STATUS.md`; watchdog uses mock sinks only | B-13 (non-blocking) |
| 24 | L06 disposition of the H0 report (H0_KICKOFF) | BLOCKED-HUMAN | `REVIEW_STATUS.md`: NOT REVIEWED | B-04 |
| 25 | Rollback per task (H0_KICKOFF private report) | PARTIAL | sandbox rollback documented (`docs/progress/CENTRAL_BRAIN_V1.md`, T22 pack); formal per-task rollback needs owners | B-03 |

**Counts (25 checklist items):**

| State | Count | Items |
|---|---|---|
| AI-VERIFIED | 6 | #9, #12, #13, #15, #18, #23 |
| PARTIAL | 7 | #7, #10, #11, #14, #16, #21, #25 |
| UNMET by owner decision (formal deviation) | 1 | #4 |
| BLOCKED-HUMAN | 11 | #1, #2, #3, #5, #6, #8, #17, #19, #20, #22, #24 |
| BLOCKED-TECH | 0 | — |
| NOT IMPL. | 0 | — |
| Independently accepted | **0** | — |

Every PARTIAL item is partial **only** because of a human, client or approval input; its technical half
is done. No technical H0 item remains open that the sandbox scope can close.

The Bible gives no percentage formula, so none is reported. The authoritative measure is preflight:
**h0 phase 14 missing (all human), discovery 166 missing (all human), 0 technical**.

## 4. Verification run on 2026-12-18 (AI-run; laptop)

| Check | Previous (desktop/laptop baseline, checkpoint #15) | Current | Log |
|---|---|---|---|
| Backend (`./dev.sh test backend`, throwaway Postgres) | 209 passed | **321 passed** | `verification_20261218/backend_full.log` |
| Contracts (OpenAPI + JSON Schemas + TS) | ok×3 | ok×3 | `contracts.log` |
| Frontend tsc + eslint + build + offline Playwright | 40/40 | 40/40 | `sandbox_tasks/T44.log` |
| Connected integration (live stack) | 11/11 | **12/12** (adds the Central Brain Studio path) | `sandbox_tasks/T45.log` |
| Dev stack verifier | 11/11 | 11/11 | `infra/04_verify_dev_stack.json` |
| Credential isolation | 9/10 (1 false FAIL: absent legacy DB) | **PASS 9/9 applicable, 1 N/A** (absence verified via `pg_database`; never counted as PASS) | `credential_isolation.log` |
| Guard-check (destructive paths) | 3/3 refused | 3/3 refused | `guard_check.log` |
| `bn_sandbox_dev` | rev 0002 | rev `0003_central_brain` (head), audit chain valid (97 rows) | `sandbox_db_status.log` |
| Health | 5/6 (watchdog not built) | **6/6** | `health.log` |
| Release integrity | PASS 490 (laptop setup) | PASS 490 (re-run with evidence) | `release_integrity/laptop_reverify.log` |

Task-specific sandbox checks (`sandbox_tasks/RUNS.json`, each with argv, UTC start/end, exit code, log
SHA-256, git head `d5f8ed5`): T02, T03 21, T04 ok, T05 19, T06 46, T07 59, T08 6, T11 5, T15 26, T22 39,
T29 23, T42 26, T44 40, T45 12. **14/14 exit 0.**

## 5. Development on 2026-12-18 that supports H0 (sandbox, pre-T00; formal task status unchanged)

| Commit | What |
|---|---|
| `046288a` | Laptop baseline reproduced (Milestone 0) |
| `1eaa397` | Central Brain V1 core: pinned 65/185/34/504 registry, context, deterministic planner, engine, Temporal workflow |
| `f8238a1` | Central Brain API + opt-in Content Studio engine; seed knowledge pack |
| `08ccb10` | T22 watchdog foundation (separate process); cancel-during-planning race fixed |
| `c2d11f6` | Brand memory repeat-content flag for the human reviewer |
| `d03219f` | Checkpoint #16 docs |
| `d5f8ed5` | H0 tooling: task-specific check runner; `dev.sh test backend <pytest args>` |
| this commit | H0 intake draft + preflight results + evidence + this matrix + client report |

Agents: 65 registered; 4 implemented, tested and executable (A14, A15, A28, A43; workflow W12). The routing
is deterministic, not LLM reasoning.

## 6. Security and safety state (verified by AI on 2026-12-18)

Production HOLD · live publishing OFF (health) · paid usage OFF · spend cap ₹0 (real calls denied in tests) ·
synthetic data only · approvals required, and nothing is auto-approved (Central Brain stops at
`AWAITING_APPROVAL`) · forced RLS tenant isolation (`T42.log`) · HMAC audit chain valid · no secrets in
tracked files · nothing pushed (repo visibility public, B-02) · `main` not touched by the AI.

## 7. Exact remaining steps to formal H0 clearance

1. **Owner:** repository stays public (decided 2026-12-19; formal deviation recorded, B-02). Pushing still needs an explicit go-ahead each time; nothing confidential is ever committed.
2. **Owner + developers:** fill `.local/h0/assignments.json`. The two developers cover the maker lanes.
   Add **one non-developer independent QA** and the **owner/founder as release approver** (minimum per §0).
   A second L06 reviewer and an approver backup are needed later (T19/T50), not for the H0-phase check.
3. **Each developer:** available minutes for the next 72 h and estimates for the 44 mandatory tasks (B-14).
4. **L00 + reviewer + owner:** sign `REQUIREMENTS_APPLICABILITY.json` (574+53) and confirm website OFF (B-12).
5. **Owner (release channel):** confirm inner digest `19ae96c8…7497` out of band (B-11).
6. **L06 + a human:** witness or repeat the RC4 regression on Linux (B-10).
7. **L00 + L06:** acknowledge the H0 start with a UTC timestamp (B-01) and sign T00 (`docs/approvals/T00_APPROVAL_PACKAGE.md`).
8. **AI, once 1–7 exist (≈1–2 h engineering):** fill the intake from the named inputs and set
   `mode: private_intake`. Move the 14 sandbox-checked tasks to `READY_IMPLEMENTATION` with their
   commands, rerun `preflight.py --phase h0` and `--phase discovery` and `validate_h0_schedule`, and
   regenerate this matrix. The HMAC-signed QUERY_H0_ASSIGNMENTS object must be issued by the trusted
   private issuer, never by the AI.
9. Client items (do not block H0 start; they block live/canary): written channel-scope confirmation, account
   entitlements per route (B-07), server decision (B-06), spend decision (B-16), qualified reviewer for
   regulated finance content (B-23).

Regenerate: `py -3.12 -I tools/h0/build_h0_intake.py <V501_LOCKED_BASELINE> <TEAM_REQUIREMENTS_TREE_RC3.json> .local/h0/H0_INTAKE_DRAFT.json`
then `py -3.12 -I <V501_LOCKED_BASELINE>/runtime/preflight.py .local/h0/H0_INTAKE_DRAFT.json --phase h0`.
