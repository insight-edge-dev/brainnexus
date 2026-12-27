# T00 Human Approval Package: BRAIN NEXUS V5.0.2-RC4

**For:** the owner, L00 and L06, plus the people to be named below.
**Prepared by:** an AI agent on 2026-12-18. Nothing in this document is approved: every line is a request for a human decision.
**Effect of signing:** T00 starts the H0 clock. T01, T02 and T04 become eligible (task packs: kept privately, `docs/spec_analysis/README.md`). Production stays **HOLD**. Live publishing and paid usage stay **OFF**.

## Part A: Signatures and names (required before any implementation)
| # | Decision | Blocker | Fill in |
|---|---|---|---|
| A1 | L00 + L06 acknowledge the H0 start (UTC timestamp) | B-01 | ____ |
| A2 | ~~Make the repository private~~ **Owner decided 2026-12-19: stays public.** The formal private-repo requirement is unmet (recorded deviation). Still decide: protect `main` | B-02 | public (decided) |
| A3 | Name the lane leads (L00–L06, L02-A/B/C) | B-03 | ____ |
| A4 | Name a third independent reviewer for the L06 artifacts | B-04 | ____ |
| A5 | Name the release approver and a backup | B-05 | ____ |
| A6 | Confirm the inner archive digest out of band | B-11 | ____ |
| A7 | Sign the requirement applicability (574 + 53); confirm website/website-builder status | B-12 | ____ |
| A8 | Give the available hours per developer for the next 72 h (capacity is recalculated from this) | B-14 | ____ |
| A9 | A human witnesses or repeats the 934/934 Linux regression (AI-run so far) | B-10 | ____ |

## Part B: Architecture decisions (PROPOSED ADRs, in `docs/decisions/`)
Choose **Accept**, **Reject** or **Amend** for each. ADR-0016 must be decided before T04 freezes.
| ADR | Recommendation in one line | Decision |
|---|---|---|
| ADR-0001…0009, 0012–0014 | Stack ADRs from H0 (modular monolith, Temporal sole scheduler, LangGraph inside activities only, mock-first providers, Garage dev-only…) | ____ |
| ADR-0016 (B-25) | RFC 3339 UTC, snake_case, a single Scope/Route shape, generation ≥1; the legacy 24 operations become a parity baseline, not live routes | ____ |
| ADR-0017 (B-26) | Deterministic zero-spend gateway; cap 0 denies all real calls; set the credit unit and INR rates later | ____ |
| ADR-0018 (B-24) | HMAC for internal integrity plus Ed25519 signatures for gate and release artifacts | ____ |
| ADR-0019 (B-22) | Client Studio stays separate; import receipts only (T17) | ____ |
| ADR-0020 (B-23) | Generic-trading and tradomo are regulated: a named release_human approves each exact asset; signals stay on HOLD | ____ |
| B-18 note | Do installs from WSL with hash-pinned locks; the AVG exclusion is the owner's choice | ____ |

**ADR-0017 consequence to note:** reference K24 requires an approved spend cap above 0 for production, so the T51 canary cannot pass while the cap is 0. Approving a cap is a separate decision and is not requested here.

## Part C: Workstation actions (physical or admin access)
1. **B-08:** resolved 2026-12-18 (SVM re-enabled; stack verified 11/11). If a BIOS reset turns SVM off again, re-enable it.
2. **B-19:** in Docker Desktop, open Settings > Resources > Advanced, set the disk image location to `D:\DockerData`, then Apply & restart. C: has about 17 GB free.

## Part D: Two-developer parallel execution (after signing)
- **One worktree per task:** `feat/<TASK-ID>-<slug>`. One AI coding agent per worktree, and no agent edits files owned by another active task.
- **H2–8, serial on shared contracts:** Developer 1 drives T01 → T02 → T04, because these files are shared and parallel work there would conflict. Meanwhile Developer 2 prepares the T22 watchdog skeleton and T03 handoff protocol in separate module directories and does not touch `contracts/`.
- **After the T04 freeze:** the lanes split along `TEAM_ALLOCATION.csv` (Dev 1: L00/L02 core, memory, prompts; Dev 2: L01 Guardian, L03–L05). Each AI agent works in its own module directory. Changes to shared contracts go through a dedicated PR reviewed by L00.
- **AI helps** with drafting, tests and spec lookups. It does not count as the independent review and never signs.
- **Realistic objective** (from `docs/h0/CAPACITY_ASSESSMENT.md`): contracts frozen, plus one synthetic end-to-end WhatsApp vertical slice, plus Guardian/metering foundations with mocks. T19/T47/T50/T51 are reported honestly as HELD.

## Part E0: Minimum people (machine-checked 2026-12-19)
Two developers alone cannot pass the H0 check: the independent QA and the release approver must be people who
do not build. Minimum: **2 developers + 1 independent QA (not a developer) + owner/founder as release approver.**
Put handles in `.local/h0/assignments.json` (template `docs/h0/intake/assignments.example.json`), never in Git.

## Part E: Intake fields to supply (machine-checked, added 2026-12-18)
The Bible's own checker (`runtime/preflight.py --phase h0`) was run on the AI-built intake draft
`H0_INTAKE_DRAFT.json` (kept privately, `docs/spec_analysis/README.md`). It reports **14 missing paths, all human inputs, 0 technical gaps**.
Supply references only (names or role handles), never credentials:

| Intake path | Who to name | Blocker |
|---|---|---|
| `repository.integration_owner_ref` | L00 integration owner | B-03 |
| `laneOwners.infra_guardian` / `core_security_ledger` / `data_api` / `content_media` / `dashboard_client` | L01 / L02 / L03 / L04 / L05 leads | B-03 |
| `sublaneOwners.L02-A` / `L02-B` / `L02-C` | sublane owners | B-03 |
| `laneOwners.independent_qa` (must differ from every maker) | L06 independent QA | B-04 |
| `laneOwners.release_approver` (must differ from QA and makers) + backup | release approver | B-05 |
| `privateOwnerRefs.infra / billing / primaryOnCall / backupOnCall / founder` | owners | B-03, B-16 |
| per task: `owner_ref`, `estimate_minutes`, `eta`; `capacity_evidence_ref`; `reviewed_at` | lane owners + each developer | B-03, B-14 |

The discovery phase adds 166 paths of the same kinds. Full list: `PREFLIGHT_discovery.json` (private). Status matrix: `docs/h0/H0_READINESS_MATRIX.md`.

## Sign-off
| Role | Name | Decision | UTC timestamp | Signature ref |
|---|---|---|---|---|
| Owner | PENDING | | | |
| L00 | PENDING | | | |
| L06 | PENDING | | | |
