# Mission 38 closure and reconciliation (2026-12-22, sandbox, pre-T00)

AI-run on the home laptop. This is not gate evidence: nothing here is live-validated or formally accepted, and every
lane needs a named independent human reviewer. Beyond-RC4 items are **PROPOSED**. Branch `development/dec21-home`
(local only, not pushed, not merged).

## 1. Agents, worktrees and branches

All 14 agent worktrees under `.claude/worktrees/` were checked. For each one:

- **Working tree:** clean, no untracked files apart from a `node_modules` junction.
- **Commits:** the HEAD is an ancestor of the integrated branch.
- **Branches:** `git branch --no-merged HEAD` is empty, so every local branch is merged.

| Lane | Worktree (agent id) | Final lane commit | In HEAD | Agent state |
|---|---|---|---|---|
| A, Temporal scheduling | `agent-af1ab73a…` | `565b89e` | yes (`0d4ce56`) | finished, handed back |
| B, media workers | `agent-a314f43d…` | `8d89641` | yes (`0653b2e`, `f83cdb5`) | finished |
| C, bounded repair + Central Brain | `agent-a8a22100…` | `4d8d1b4` | yes (`ca21a1d`) | finished |
| D, Studio + dashboards (frontend) | `agent-a7880d0a…` | `4158aba` | yes (`39b9836`) | finished |
| E, multi-client maturity | `agent-a93e5bd3…` | `94c80cd` | yes (`d94dfd1`) | finished |
| F, provider orchestration | `agent-a3c95c98…` | `c6df654` (merge of dec21-home into the lane) | yes (`aefdbfc` + `eb9e2f3`) | finished. See §2. |
| G, RC4 audit | `agent-a3a80005…` | `819a9ac` | yes (`4e8762f`) | finished |
| H, infra/devex | `agent-a253f767…` | `2c5898f` | yes (`cea5a98`) | finished |
| I, egress + revocation | `agent-a2321458…` | `6a7b356` | yes (`903b3f3`) | finished |

The remaining five worktrees (`agent-a3115a87…`, `agent-a3d5f1ba…`, `agent-aa666c69…`, `agent-acb617d7…`,
`agent-afd96b75…`) are Mission 37 lanes. All five are merged and clean.

The worktrees are kept, not removed. Two of them hold a `node_modules` **junction into the main checkout** (H and D).
Never run `git worktree remove` on such a worktree: see §4.

## 2. Lane F, and the "waiting" background task

**Lane F.**
- The lane F agent handed back at 10:58 UTC; its worktree is clean at `c6df654`, which is in HEAD.
- Its worktree lock names pid 13768, the Claude Code session process itself (the harness lock), not a lane process.
- The agent map showed it "waiting" only because of a background command it had started, described below.
- Once that command was stopped, the agent reported finished.
- **Lane F is fully integrated.** Implementation `0865c86`/`7701ce8`/`eb9e2f3`, merge `aefdbfc`. Its
  presenter-pipeline route and tests are in HEAD, and its contracts were regenerated in `ca05d9f`.

**"Wait for M38 test file result".**
- This was a Bash loop the lane F agent started at 09:34 UTC:
  `until grep -qE 'passed|failed|error' laneF_m38.log && ! pgrep -f laneF_m38; do sleep 10; done`.
- It could never end, for two reasons:
  - with pytest `-q` the log only contains dots (`16 … [100%]`), never the word "passed";
  - `pgrep` does not exist in Git Bash.
- No pytest process was alive, and the log result (16/16) had already been captured in lane F's hand-back.
- It was **stale** and was stopped (msys pid 13603).

**Orphan media worker.**
- `worker_main run --role media --health-port 0` (Windows pids 28228/10152) had been spawned at 15:43 local by an
  earlier three-client e2e run.
- It was retrying a connection to `127.0.0.1:57273`, a throwaway Temporal container that no longer existed.
- Its pytest temp directory was gone. It was **stale** and was stopped.

## 3. Lanes against the Mission 38 acceptance criteria

**A, scheduling (§3): met in the sandbox, with gaps.**
- *Met:*
  - Temporal Schedules per schedule; timezones/DST; pause/resume; versioned schedules; missed-run policy (catch-up
    window); overlap policy; `sched:{id}:{slot}` dedup.
  - Suspension and account-eligibility guards; per-client concurrency and budget; fire history; escalation hook.
  - Runs without the frontend; integrated with the Studio; synthetic schedules fire automatically; production
    schedules DB-pinned disabled.
  - Central fix: a dedicated `-scheduler` queue, so blocking fires cannot starve their own pipeline (deadlock found in
    integration).
- *Gaps:* no mTLS on the API-side Temporal client; no periodic reconcile job; "without the laptop" needs a deployed
  host (not deployed, by rule).

**B, media workers (§4): met in the sandbox, with gaps.**
- *Met:* durable `MediaJobWorkflow` on `proto-media`; heartbeat; cancellation; limits; idempotency; staged atomic
  commit; cleanup; tenant-scoped artifacts. The kill test shows no corruption and no added provider request.
- *Gaps:* no S3 for workers; RUNNING status updated lazily; stage-level progress only; no separate media image.

**C, bounded repair (§5): met.**
- *Met:* `on_invalid="hold"`, ≤3 attempts within the original ceiling, every attempt recorded, HOLD on exhaustion,
  claims never repaired away, approved content never altered, no loops, cancellation respected. Plus a deterministic
  rubric and knowledge dedup.
- *Gaps:* `MAX_BRAIN_REPAIRS` stays 1 (decision); the lexical rules are PROPOSED.

**D, Studio UI (§6): met, now verified live in part.**
- *Met:* constrained builder (closed node catalogue, mandatory controls, no arbitrary code); all calls through the BFF.
- *Verification:* tests ran against fixture backends shaped by the generated contract. At closure, `/automations` and
  `/workspace` load from the real backend in the connected suite, and the platform pages show the backend's
  refusal (see §4).
- *Gaps:* no live end-to-end Studio *edit/save* run in the connected suite.

**E, multi-client (§7): partial.**
- *Met:* lifecycle; team roster; notifications; audit; media library; analytics; brand policies; account suspension;
  no SQL/code per client; no payments.
- *Gaps:* `dual_independent` approval not enforced; no invitation flow; cascade-paused schedules not auto-resumed;
  media `run_id` null.

**F, orchestration (§8): met, mock only.**
- *Met:* the full chain approved knowledge → script → validation → claims → presenter prep → HeyGen jobs → polling →
  retrieval → timeline (media workers) → render → QC → approval queue. No billable request; credentials untouched.
- *Gaps:* no real provider run (owner records); low-resolution mock clips; about 7.5 s blocking poll per pass.

**G, RC4 audit (§9): met.**
- *Met:* 627 requirements classified; counts in `RC4_REQUIREMENTS_STATUS_M38.md`; mock never counted as complete.
- *Gaps:* the Build Bible narrative chapters were not re-read. The affected rows are marked as aggregates (reported,
  not invented).

**H, infra/devex (§10): partial.**
- *Met:* IdP env autoload; `dev.sh workers`/`worktree`/`selftest`; Windows `uv`; dev/prod separation; K-S4/K-S6;
  rollback refusals; synthetic restore drill; JSON logs; worker readiness monitoring; scans.
- *Gaps:* no `/metrics`; workers not on JSON logs; no SBOM; Codex deployment branch still needs human review.
- *Closure finding:* `dev.sh up` served stale frontend builds (§4).

**I, egress/revocation (RC4 gaps from G): met, with one gap.**
- *Met:* deny-by-default fetcher (SSRF/rebinding-safe); sandboxed parser (quarantine only); tombstones across
  replay/restore/re-ingest; derived-artefact holds.
- *Gaps:* no off-host tombstone ledger (QA501-Q07-03 partial).

## 4. Closure findings and corrections

**1. The connected stack served a stale frontend build.**
- `./dev.sh up` built the frontend only when `.next/BUILD_ID` was missing. The build it served dated from
  2026-12-21 01:44, before Mission 37.
- The Mission 37 and 38 pages (`/automations`, `/platform`, `/workspace`) returned 404 there. The previously reported
  **"integration 95/0" had been run against that stale build** and did not exercise those pages.
- *Fix (`a435ef0`):* `up` now stamps the build with the frontend/packages source revision (committed tree +
  uncommitted digest) and rebuilds when it differs.
- The connected suite now also covers `/automations` and `/workspace`, and checks the live backend refusal on
  `/platform*`.
- *Re-run on a fresh build:* **100 passed / 0 failed.**

**2. A 403 was shown as a connection error.**
- Platform pages for a non-platform-admin principal said "Connection error … Start the backend, then retry", although
  the backend had answered `PLATFORM_ADMIN_REQUIRED`.
- *Fix:* `ConnectionError` now renders a 403 as **Not permitted**, with the backend code and correlation id and no
  Retry button. The fixture test was updated to assert this.
- *Result:* frontend 441/0.

**3. `git worktree remove` deleted files through a junction.**
- Removing `central-takeover` failed with "Invalid argument", after git had recursed through its
  `apps/frontend/node_modules` junction. It deleted `.bin`, `.package-lock.json` and part of `@next` inside the
  **main checkout's** `node_modules`.
- The earlier report said the main `node_modules` was intact; that was wrong. The check had counted entries without
  dot-directories.
- *Restored* with `npm ci` from the unchanged lockfile. The integration run had finished before the deletion.
- *The leftover directory:*
  - all 481 files were byte-identical to the merged branch;
  - the junction was unlinked with `rmdir`, which removes the link and not its target;
  - the directory was then deleted.
- *Rule recorded in `CLAUDE.md`:* unlink a worktree's `node_modules` junction (`cmd //c rmdir <path>`) before
  `git worktree remove`.

**4. The integrated-tree image scan matches the lane H figures.**
- Backend: 51 HIGH, 0 fixable. Frontend: 0 HIGH.
- A distroless backend candidate reaches 10 HIGH but is **not adopted**, because the watchdog `sh -c` entrypoints need
  a reviewed change first. Details: `docs/operations/SECURITY_VERIFICATION.md`.

## 5. Final evidence

| Suite | Result | Code |
|---|---|---|
| Backend (`./dev.sh test backend`) | **3204 passed / 0 failed / 0 skipped**, exit 0 | `ca05d9f`. Later commits change docs, tools, `dev.sh` and frontend only. |
| Frontend (`./dev.sh test frontend`) | **441 passed / 0 failed** | `a435ef0` (after the `ConnectionError` change) |
| Integration (`./dev.sh test integration`) | **100 passed / 0 failed** | fresh build of `a435ef0`; dev IdP; core + media workers polling |
| Three-client e2e + media workers + scheduler DB, re-run verbose (`-v -rA`) | **30 passed / 0 failed** in 4 min 52 s. Includes `test_three_clients_run_scheduled_automations_on_temporal_and_media_workers`, `test_killed_media_worker_mid_presenter_timeline_recovers_without_provider_spend` and `test_temporal_schedules_fire_automatically_for_two_clients_and_skip_a_suspended_one`. | `a435ef0` (throwaway Postgres :55474 / Temporal :57274) |

The backend count was taken from the run log by counting result characters: 3204 `.`, and no `F`, `E`, `s` or `x`.

Persistent DB after all closure runs:
- `bn_sandbox_dev` at `0031_manual_takeover`; audit chain valid (12,022 rows);
- provider_requests 475, **all synthetic, charge NONE**;
- publish_records 0; spend_limits 0; automations 0.

No throwaway test containers remain. The only processes still running are the dev stack (IdP, watchdog, backend,
frontend) and the two dev workers on :8091 and :8092.

## 6. Closure verdict

- **Agent work:** none unresolved. All nine lanes are finished, merged and clean.
- **Stale processes:** stopped (one lane F wait loop, one orphan test media worker).
- **Corrections:** recorded in §4 and fixed.
- **Mission 38 is closed technically.** The remaining items are recorded gaps in `TASK_QUEUE.md` and human decisions
  and reviews; none of them is unintegrated work.

**Images at the final commit.**
- Frontend: after `a435ef0` (the `ConnectionError` change), the frontend image was rebuilt as
  `brain-nexus-frontend:1ce0e7f`. Auth check OK; Trivy 41 findings (0 HIGH/CRITICAL), 0 fixable; same as `eee6fef`.
- Backend: `apps/backend`, `infra` and `packages` are unchanged since `eee6fef`, so `brain-nexus-backend:eee6fef` is
  the final backend image.
