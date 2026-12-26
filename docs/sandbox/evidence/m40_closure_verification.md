# Mission 40 — Closure verification (corrections)

Date: 2026-12-23 · Branch `development/dec21-home` · base checkpoint `988e095` · Sandbox, pre-T00, AI-run.
Independent human review: **PENDING** (not performed). Nothing here is production evidence.

This file corrects claims made in the M40 S1-S13 evidence (`988e095`). Where an earlier document disagrees, this file wins.

## 1. Background task "Clear Next.js cache and rebuild full stack"

It was a `./dev.sh up` that **completed successfully** (exit 0). The shell stayed open only because its output was
piped into `tail`, and the nohup-started services held that pipe open. It was neither stalled nor building. It ended
cleanly when the stack was stopped. No healthy service was force-killed.

## 2. Withdrawn or corrected claims

| Earlier claim | Correction |
|---|---|
| S1: "8 services running" | 6 were running. The dev IdP was **not** running, and the Temporal workers were **not** running (in-process dispatch, `worker_heartbeat: sandbox-in-api`). The served frontend build was older than `55d1c5d`. |
| S11: "API failures expected in CI-only mode, no regressions" | **False.** The 343 failures and 173 errors were a regression from the M40 rate limiter (below). The throwaway-DB runner is the same runner M39 used for 3451/0. |
| Dashboard `RATE_LIMITED` "validates the rate limiter" | It was the same bug, hitting the real dashboard. |
| Phase C figures (1,217 / 134) | No source exists for them. They are withdrawn. The real RC4 classification is in §6. |
| "All 8 must-test invariants passing" | That was an M39 result, not re-run in M40. The invariant tests were inside the broken M40 run. See §4 for the status after the fixes. |
| Rate limiting listed as a *resolved* security gap | It was broken until this verification. It is now fixed but in-process and single-replica, with independent review pending. |

## 3. Regression discrepancy (3451 vs 3062)

The test collection was the same size each time, so the **whole backend suite was executed** on every run:

| Run | Collected | Passed | Failed | Errors | Skipped |
|---|---|---|---|---|---|
| M39 | 3451 | 3451 | 0 | 0 | 0 |
| M40 S11 (`55d1c5d`) | 3578 (3451 + 127 new M40) | 3062 | 343 | 173 | 0 |
| Closure, rate-limit fix only | 3584 (+6 net rate-limit tests) | 3576 | 8 | 0 | 0 |

**Root cause.** The M40 middleware keyed every request by client IP under the "unauthenticated" group (burst 10):
`request.state.principal` is never set, because authentication runs in route dependencies. The limiter was also a
module global, shared by every app instance and test, so tests received HTTP 429 (for example `assert 429 == 401`).

**Fix** (`core/rate_limit.py`, `app.py`):
- One limiter per app instance.
- Requests are keyed by a SHA-256 of the presented credential (Bearer token or session cookie), and by IP only when no credential is presented.
- Health paths are exempt.
- Configuration comes from `BN_RATE_LIMIT_ENABLED` / `BN_RATE_LIMIT_SCALE`.
- The string-grep test was replaced with real middleware tests.

**The 8 remaining failures, and what fixed them:**
- `test_b8e_revision_read` (1): pinned migration head. Updated to `0039`.
- `test_b96_rls_catalog` (2) and `test_b96_restore_verify` (1): **real security gap.** `competitor_sources` had no `tenant_id` and no FORCE RLS. Fixed by migration `0039_competitor_sources_rls` (tenant/brand columns backfilled, fail-closed on cross-brand links, composite FKs, ENABLE+FORCE RLS, brand policy). The service also no longer links a competitor outside the caller's brand: it returns 404 and writes nothing.
- `test_home_c_demo_packages` (3): **real M40 renderer defect.** Every M40 Pillow layout failed its own contrast check, because contrast was measured against an unused palette colour and any generated background auto-failed. Contrast is now measured on the **actual pixels** behind each text block (worst colour) for backgrounds the renderer drew itself. Third-party images remain unverified (never auto-OK), and the threshold is unchanged. This measurement exposes two real layout defects, which stay failing on purpose:
  - `split_accent` thumbnails: contrast 1.0.
  - `gradient_brand` static body/footer: 3.84 / 2.93 against the 4.5 needed.
- `test_m38_e2e_three_clients` (1): passes when run alone after the fixes (in the 111-test targeted run). Probably order- or load-dependent. Not root-caused.

**Results after all fixes:**

| Suite | Result |
|---|---|
| Targeted backend, throwaway DB (10 files: every file that failed, plus intelligence API/hub, rate limit, render, media) | **111 passed, 0 failed** |
| New pure render test | 3 passed |
| Final full backend run after all fixes | **NOT COMPLETED.** The operator stopped it at about 8%. Re-run `./dev.sh test backend` before claiming a full green suite. |
| Frontend unit (before the 0039 / renderer fixes, which are backend-only) | 498 passed, 0 failed. A later re-run was stopped by the operator at test 391 with no failures. |
| Connected integration (`./dev.sh test integration`, before 0039) | First run 98 passed, 8 failed: the wire contract rejected signal IDs as JSON keys (`audience.by_signal`). After a narrow opaque rule: **106 passed**. Not re-run after 0039. |
| WhatsApp gateway (`test_m39_wa_api.py`, `test_m39_wa_unit.py`) and E2E scenarios (`test_m39_e2e_scenarios.py`) | In the full backend suite. None was among the 8 failures of the 3576/8 run. Not re-run separately after the final fixes. |

Intelligence API timestamps were Python isoformat with microseconds, which the frontend wire validator rejects. They
are now emitted as ms + `Z` (`_wire`). The page renders with validation enforced; it is not bypassed.

## 4. Must-test invariants

These are covered by backend tests in the 3576/8 run, and none of the 8 failures was an invariant test: disabled
platforms cannot publish, cross-brand denied, unauthorized actor denied, unapproved paid call denied, unapproved
production action denied, no double publish, synthetic evidence rejected, recovery per contract. The invariants are
therefore **not re-verified on a completed full run after the final fixes**.

## 5. Credential exposure

- The three development tokens in `.local/sandbox.env` (git-ignored) were **rotated**. Each old token returns 401 and each new one returns 200, and the BFF `/api/sandbox/context` returns 200.
- **Tracked files:** the only Bearer-shaped values are fake test fixtures. The token-shaped hits in `docs/h0` logs are long unittest method names.
- **Git history (added lines, all commits):** only test fixtures for `BN_SANDBOX_API_TOKEN`. No real token.
- **M40 evidence text:** clean. The Intelligence Hub screenshot was inspected visually and is clean. The cockpit screenshot (1020×15595) is too dense to verify visually, but tokens never reach the browser by design (the BFF adds Bearer server-side).
- **Residual:** the old values remain in the local agent transcript, outside the repository. They are revoked. This is **not** a claim of zero exposure.

## 6. RC4 classification (627 requirements; M40 moved none)

Classifier: `tools/sandbox/rc4_requirements_m38.py`, regenerated with identical content.

| Class | Count |
|---|---|
| Implemented + tested (sandbox) | 272 |
| Partial | 149 |
| Not live-validated | 33 |
| Disabled by scope | 69 |
| Externally blocked | 13 |
| Governance-blocked | 91 |

Traceability (registry unchanged since M39 `f7e9c9e`):
- Roles: 64/65 executable (A32 is governance-only).
- Capabilities: 141/185 executable. At capability level: 108 implemented+tested, 6 not live-validated, 13 blocked by external authorization, 31 disabled by scope, 27 pending formal acceptance.
- Workflows: 26/34 implemented+tested; 8 blocked by external authorization.

## 7. Database and services

- Backups: `.local/backups/20261223T123419Z` and `.local/backups/20261223T135452Z`.
- `bn_sandbox_dev` migrated from `0038` to **`0039_competitor_sources_rls`**. Data preserved: audit_log 13,625, approvals 384, brain_executions 995. `competitor_sources` has 0 rows (before and after) and RLS enabled+forced. No reset.
- After a restart (stop → idp up → up): all checks OK (backend, system health, frontend, BFF, Temporal UI, watchdog); IdP OIDC configured. Workers were not started.
- After the operator stopped the final test runs, Docker Desktop was found **not running** (cause not determined by the agent). The stack (Postgres, Temporal, object store, backend, frontend, watchdog, IdP) is therefore down. No test containers, tails or stray shells of the agent remain. Restart with Docker Desktop, then `./dev.sh idp up` and `./dev.sh up`.
