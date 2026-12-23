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

## 3. Final regression (working tree)

PENDING: filled in from `.run/m40r/` when each run ends. Nothing is claimed before then.

## 4. RC4 (Section 6): why M40 moved zero requirements

- The classifier (`tools/sandbox/rc4_requirements_m38.py`) is a curated table: statuses come from the M37 audit plus per-ID rules with evidence paths.
- M40's features (Intelligence Hub, Output Lab, compositor, creative system) are PROPOSED beyond RC4 and were never mapped to requirement IDs, so no row could move.
- The 149 partial requirements are derived: each inherits "partial" from 34 partial capabilities, or from workflows with no runtime entry.

New audit (`tools/sandbox/rc4_partials_m40r.py`, output `docs/sandbox/RC4_PARTIALS_AUDIT_M40R.csv`, one row per
partial requirement and per blocking triple):
- **67 of 73 blocking triples are "placed":** the RC4 workflow has a step owned by the triple's role and the handler exists, but it is not declared or routed for that workflow. That is engineering work.
- **6 are "unplaced":** no step reaches the role. They need an owner/L00 decision, which is not fabricated.
- **Requirements:** 100 placed-only, 8 unplaced-only, 2 mixed, 39 linked through roles/workflows.
- **Caveat:** most placed triples have a different typed contract from the capability the step runs today. Each needs an adapter or a format variant plus a plan-step test before it is declared. This is the next implementation lane.
