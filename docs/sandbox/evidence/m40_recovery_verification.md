# Mission 40 recovery: verification evidence (sandbox, pre-T00)

Date: 2026-12-23. Base: `development/dec21-home` @ `2d74922`. AI-run sandbox evidence. This is not gate evidence:
it does not satisfy T00, T19, T47, T50 or T51, and no independent human review has happened (**PENDING**). Every
result below is synthetic/sandbox. No provider was called, nothing was published or scraped, and no money was spent.
Logs are in `.run/m40r/` (git-ignored, local). Every run used the throwaway Postgres + Temporal of
`./dev.sh test backend`, on distinct CI ports.

## 1. Environment recovery

| Check | Result |
|---|---|
| Docker / disk / memory | Docker 29.4.1 (8 GB, 8 CPU); C: 51.7 GB free; RAM 15.8 GB (2.3–5.9 GB free during runs) |
| Persistent DB `bn_sandbox_dev` | revision `0039_competitor_sources_rls` = head (single head). audit_log 13,625 rows, chain `valid=True`; approvals 384; brain_executions 995. Not reset, not migrated in this recovery. |
| Backup `.local/backups/20261223T135452Z` | `sha256sum -c` OK (dump + state file) |
| Stack | `./dev.sh idp up`, then `BN_TEMPORAL_DISPATCH=queue ./dev.sh up`: backend, system health, frontend, BFF, Temporal UI, watchdog, core worker (:8091) and media worker (:8092) all OK. Services detached with `nohup`, PID files in `.run/`. |
| WhatsApp gateway | had no start command. Added `./dev.sh wa up|status|stop` (fake engines only, loopback). Signed `/v1/health`: OK, both engines `synthetic: true`. Unsigned request: 401. No secret name in its log. |
| 0039 on the live DB | read-only catalog check: ENABLE+FORCE RLS on `competitors`, `research_sources`, `competitor_sources`; both composite FKs present; 0 links in the table |

## 2. Defects

### A. Three-client E2E: intermittent in the full suite

- **Baseline full run at `2d74922`** (worktree, ports 55641/57441): the E2E (test #2511 of 3589) **passed** inside the full suite.
- **Working tree** (all recovery fixes): it passed again, 306 s, while the baseline full suite ran in parallel (CPU and Temporal contention).
- **Measured timeline of the passing run** (Temporal visibility): every schedule's first fire completed in 13–108 s, against the test's 600 s budget, so there is more than 5× headroom.
- **Ruled out, with evidence:**
  - Postgres connection exhaustion: 15/100 connections in use mid-suite.
  - Environment leakage: the fire path reads its settings at call time, and no test mutates them outside monkeypatch.
  - The contrast defect: automation renders use the classic layout, whose check was unchanged by D.
  - The `_PROCESS_LOCAL` flag: set only by the media worker's own main.
  - Rate limiting: at `2d74922`, every runner session had its own credential bucket.
- **Not available:** the failing M40 3576/8 run's output was not retained anywhere (no log, no task output). The retained 600 s timeouts are M38 development failures from 2026-12-22, a different, since-fixed defect.
- **Residual design risk, documented and not hidden:**
  - The scheduler worker runs at most `BN_WORKER_MAX_SCHEDULER_FIRES` = 2 fires at a time.
  - A fire blocks for its whole run, and the fire activity has no schedule-to-start timeout, so five 30 s schedules queue behind two slots.
  - Under heavy host contention (for example parallel lanes on one laptop), queueing can approach the budget.
  - This is a fairness/capacity property: one client's slow runs delay other clients' fires on the same worker. It is recorded for the multi-client automation work (Section 8).
- **Fixed now:** the E2E leaked its 5 Temporal Schedules (they kept firing every 30 s) and up to 7 Running workflows into the shared throwaway Temporal for the rest of the suite. Teardown now deletes and terminates them, pass or fail (observed: `schedules_deleted: 5, workflows_terminated: 5`).
- **Status:** not reproduced, cause of the M40 failure not proven. The classification stays honest: **not root-caused**. The leak is fixed and the capacity risk is documented.

### B. Rate limiter

The M40 limiter gave every presented credential its own bucket before authentication. Rotating forged tokens
therefore bypassed it, and every forged token added state. The rewrite (`core/rate_limit.py`):
- Only a **verified** credential earns its own bucket. Verification comes from an authentication path, or from a session the server issued.
- Everything else is charged to the peer bucket (IPv4, IPv6 /64) **and** to one process-wide ceiling.
- A 401 un-verifies the credential.
- State is bounded: LRU buckets and verified set, idle sweep, TTL.
- `X-Forwarded-For` is used only from trusted proxies.
- The process-local scope is reported and documented: N replicas allow N× the rate, so a deployment needs an edge or shared store.

**Follow-up regression found and fixed in this recovery:**
- The production pipeline calls endpoints in-process (`AsgiClient`), and those calls went through the middleware.
- Under the rewrite, scheduled-run calls (runner workload sessions, never marked verified) would all have shared one peer bucket. In-process calls also charged one network request N times.
- **Fix:** `AsgiClient` marks its ASGI scope with `bn.internal_call`. An HTTP server builds its own scope, so a network client cannot set that key; a header of the same name changes nothing. The middleware skips those calls, and a live runner session now counts as verified.

Tests: `test_m40r_rate_limit_hardening.py` (22) + `test_m40_rate_limit.py`. They cover:
- forged rotation, a no-state flood, the global ceiling and bounded tables;
- TTL, idle sweep, tenant independence and 401 un-verification;
- issued sessions, revoked/rotated sessions and dashboard polling at defaults;
- concurrency (16 threads admit exactly the burst), IPv6 /64, XFF trust and process-local scope;
- in-process fan-out never charged, marker unforgeable, runner session verified.

Result: 77/77 in the working-tree run (with `test_m38_scheduler_unit.py` and the E2E). The exit code was 2 only
because `dev.sh` was edited while that run's `./dev.sh` process was executing (see the resume doc).

### C. Migration 0039

- **Root cause:** migrations run as the owner role, and FORCE RLS binds the owner. With no tenant set:
  - the backfill read no `competitors` rows (on any DB holding links, the upgrade then failed at SET NOT NULL);
  - the cross-brand guard could never fire;
  - PostgreSQL's validation scan of the new composite FKs saw every link as orphaned.
- **Fix (migration file only):** as in 0027, FORCE is lifted on the two referenced tables for the data steps (backfill, guard, FK validation) inside the migration's single transaction, then restored. An extra guard refuses links the backfill could not scope.
- **Live DB:** applied with 0 links, so its data steps were no-ops and its schema equals the corrected migration's result. No change needed (verified read-only).
- **Proof:** `test_m40r_migration_0039.py` plus `test_m40_intelligence_api.py`: **9/9**. Covered:
  - downgrade to 0038 with real rows, upgrade, and the backfill checked;
  - a pre-existing cross-brand link makes the upgrade fail closed, with the revision unchanged and FORCE never left lifted;
  - after the round trip: FORCE RLS on all three tables, both composite FKs, no NULL scope;
  - the app role sees and writes only its own brand's links;
  - composite keys refuse mixed scope even for the owner;
  - the API refuses linking outside the caller's brand or tenant (404, nothing written) and refuses brand claims outside the principal.

### D. Creative contrast (split_accent thumbnails, gradient_brand body text)

These were fixed in the design, with the threshold (WCAG 4.5 / 3.0) unchanged:
- **split_accent:** the thumbnail headline box sits wholly inside the colour band. The split edge never crosses a text box.
- **gradient_brand:** an explicit, recorded legibility tone darkens the brand colours (at most 30%), only as far as the text needs.
- **Light brand colours:** they switch to dark text instead of being darkened.
- **Decorations:** they never sit under text.

Every adjustment is reported in the render's checks. Bad palettes still fail (white→black stress gradient:
2.0–2.6), and third-party images stay unverified. Tests: `test_b7c_render.py` (all layouts × formats measured on
real pixels). The render/media targeted run: **198/0**.

### E. Credentials

- **Live check against the running stack** (no value printed): the 3 rotated tokens return 200. Random, one-character near-miss and missing tokens return 401. The BFF context returns 200.
- **Authenticator:** a constant-time exact digest match over the current table only. The services started after the token file's last write.
- **Old values:** not re-tested. They exist only in the earlier agent transcript, which was deliberately not read.
- **Sessions:** revoked and rotated sessions are rejected (tests above, plus the auth suites: 227/0).

### Also fixed

- **System health `worker_heartbeat`** was the constant `"sandbox-in-api"`, even in queue mode with every worker stopped. It is now Temporal's own poller list for the core, scheduler and media queues, cached for 15 s and with RPCs bounded. If the probe fails the value is "not reported", never zero. Status is degraded when a worker queue has no live poller. `/readyz` never waits on the probe. `test_m40r_worker_heartbeat.py` measures a real worker on the throwaway Temporal: **49/0** together with the sandbox API and distributed-worker suites.
- **WhatsApp gateway** `npm test`: a fixed 20 ms sleep raced the async revoke (a recursive delete under the parallel suite on Windows). The test now waits with a bound and also asserts that sends are refused the moment `LOGGED_OUT` arrives. **41/41, three runs in a row**, typecheck clean.
- **Recorded, not fixed (latent):** `runtime_paths.entry_points()` mutates `os.environ` process-wide during its sweep. Only a test calls it today. It must never be put on a request path.

## 3. Final regression

| Run | Code | Result | Log |
|---|---|---|---|
| Baseline full backend (worktree `m40r-baseline`, ports 55641/57441) | `2d74922` (pre-recovery) | **3589 passed, 0 failed**, exit 0, 4194 s (1:09:54). The three-client E2E passed inside the suite. Docker volumes before/after: 15 total / 9 dangling → 15 / 9 (no leak). | `.run/m40r/backend-baseline-2d74922.log` |
| Final full backend (worktree `m40r-final`, ports 55641/57441) | `d6aa6c0` (recovery commit) | **3626 passed, 0 failed**, exit 0, 3843 s (1:04:03). Volumes 15/9 → 15/9 (no leak). | `.run/m40r/backend-final-d6aa6c0.log` |
| Migrations (`./dev.sh test migrations`) | `d6aa6c0` | ok: single head `0039_competitor_sources_rls`; upgrade → downgrade base → upgrade round trip | `.run/m40r/final-migrations.log` |
| Deploy check (`./dev.sh deploy check`) | `d6aa6c0` | ok: topology (8 combinations), rollback template (17 refusals), recovery-evidence self-test, backup templates | `.run/m40r/final-deploy-check.log` |
| Contracts (`./dev.sh test contracts`) | `d6aa6c0` | **FAIL: `packages/contracts/openapi.json` stale.** The cause predates the recovery: the contract was last regenerated in Mission 39 (`f391a3c`). Mission 40 added 10 Intelligence Hub paths and 7 schemas and changed 39 paths without regenerating. The recovery changed no API schema. Fixed by the central regeneration after the lane merges. | `.run/m40r/final-contracts.log` |

Frontend tests were not run on `d6aa6c0`: the recovery changed no frontend code. They run in the integrated
regression after the lane merges, together with connected integration on a restarted stack.

## 4. RC4 (Section 6): why M40 moved zero requirements

- The classifier (`tools/sandbox/rc4_requirements_m38.py`) is a curated table: statuses come from the M37 audit plus per-ID rules with evidence paths.
- M40's features (Intelligence Hub, Output Lab, compositor, creative system) are PROPOSED beyond RC4 and were never mapped to requirement IDs, so no row could move.
- The 149 partial requirements are derived: each inherits "partial" from 34 partial capabilities, or from workflows with no runtime entry.

New audit (`tools/sandbox/rc4_partials_m40r.py`, output `docs/sandbox/RC4_PARTIALS_AUDIT_M40R.csv`: 222 rows, one
per partial requirement and one per blocking triple). A capability is partial when some of its (role, capability,
workflow) triples are not executable; there are 34 such capabilities and 73 blocking triples:

| Triple verdict | Count | Meaning | Who can move it |
|---|---|---|---|
| `placed` | 50 | The RC4 workflow has a step owned by the triple's role, before the first publication step (A29). The handler exists but is not declared or routed for that workflow. | Engineering (this lane) |
| `placed-post-publication` | 17 | The role's only steps are at or after the first A29 publication step (W06 7, W14 4, W12 2, W15 2, W24 1, W26 1). Running them needs a real publication. | Gated by T47 → T50 → T51. A handler here would only run on synthetic publications, so none is written. |
| `unplaced` | 6 | No step of the workflow reaches the role: A11/C007/W05, A11/C007/W18, A08/C008/W05, A08/C009/W05, A11/C015/W05, A33/C059/W08. | Owner/L00 routing or out-of-scope decision (not fabricated) |

The 50 placed triples by workflow: W08 5, W09 5, W10 5, W18 5, W04 4, W13 4, W16 4, W17 4, W15 3, W19 3, W06 2,
W12 2, W07 1, W11 1, W14 1, W26 1.

The 149 partial requirements by verdict: 48 placed-only, 29 placed + post-publication, 23 post-publication-only,
8 unplaced-only, 2 mixed with unplaced, 39 with no capability link (they inherit "partial" through roles or workflows).

**The 44 non-executable capabilities** (none counted as partial) were reviewed one by one: 31 are disabled by scope
(Instagram, Facebook, Telegram, X), 11 are governance-blocked (C012 is A32's W12 step 6, after publication; C097,
C098, C099, C100, C102, C120, C123, C124, C128 and C129 are website scope), and 2 are externally blocked (C053, C054).
The classifications are correct. Handlers for them would be meaningless, so none is written. A32 stays
governance-only.

**Caveat:** most placed triples have a typed contract different from the capability the step runs today (for example
W08 step 5 runs C024 `DesignInput → DesignOutput`, while C056 is `CoverInput → CoverOutput`). Each needs an input
builder or format variant plus a plan-step test before it is declared. This is the next implementation lane.

**Correction owed:** `CURRENT_STATUS.md` says the 34 partial capabilities "remain externally blocked" and that the 44
non-executable capabilities are "all blocked externally". Both are inaccurate (see above) and are corrected with this
recovery's status update.
