# T00 Human Approval Package: BRAIN NEXUS V5.0.2-RC4

**For:** the owner, L00 and L06, plus the people to be named below.
**Prepared by:** an AI agent on 2026-12-18. Nothing in this document is approved: every line is a request for a human decision.
**Effect of signing:** T00 starts the H0 clock. T01, T02 and T04 become eligible (see `docs/tasks/`). Production stays **HOLD**. Live publishing and paid usage stay **OFF**.

## Part A: Signatures and names (required before any implementation)
| # | Decision | Blocker | Fill in |
|---|---|---|---|
| A1 | L00 + L06 acknowledge the H0 start (UTC timestamp) | B-01 | ____ |
| A2 | Confirm github.com/insight-edge-dev/brainnexus is **private**; protect `main` (no direct push, review required) | B-02 | ____ |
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
1. **B-08 (now blocking):** the AMD SVM Mode has been disabled in UEFI since the 2026-12-18 boot. Reboot, enable it in setup, and boot again. Then the AI agent runs `docker compose … up -d --wait` and `python tools/infra/verify_dev_stack.py`.
2. **B-19:** in Docker Desktop, open Settings > Resources > Advanced, set the disk image location to `D:\DockerData`, then Apply & restart. C: has about 17 GB free.

## Part D: Two-developer parallel execution (after signing)
- **One worktree per task:** `feat/<TASK-ID>-<slug>`. One AI coding agent per worktree, and no agent edits files owned by another active task.
- **H2–8, serial on shared contracts:** Developer 1 drives T01 → T02 → T04, because these files are shared and parallel work there would conflict. Meanwhile Developer 2 prepares the T22 watchdog skeleton and T03 handoff protocol in separate module directories and does not touch `contracts/`.
- **After the T04 freeze:** the lanes split along `TEAM_ALLOCATION.csv` (Dev 1: L00/L02 core, memory, prompts; Dev 2: L01 Guardian, L03–L05). Each AI agent works in its own module directory. Changes to shared contracts go through a dedicated PR reviewed by L00.
- **AI helps** with drafting, tests and spec lookups. It does not count as the independent review and never signs.
- **Realistic objective** (from `docs/h0/CAPACITY_ASSESSMENT.md`): contracts frozen, plus one synthetic end-to-end WhatsApp vertical slice, plus Guardian/metering foundations with mocks. T19/T47/T50/T51 are reported honestly as HELD.

## Sign-off
| Role | Name | Decision | UTC timestamp | Signature ref |
|---|---|---|---|---|
| Owner | PENDING | | | |
| L00 | PENDING | | | |
| L06 | PENDING | | | |
