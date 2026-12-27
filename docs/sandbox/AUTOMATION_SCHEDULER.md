# Durable automation scheduler on Temporal (Mission 38 lane A, sandbox, pre-T00)

**Status: PROPOSED beyond RC4.** Implemented and tested in the sandbox only (AI-run). Not gate evidence, not
client-approved scope; a named independent reviewer is still required. Production HOLD, live publishing OFF, paid
execution OFF. `automation_schedules.production_enabled` stays pinned false by a DB CHECK.

Code: `apps/backend/src/brain_nexus/workflows/automation/` (`temporal_schedules.py`, `runner_identity.py`,
`execution.py`, `store.py`, `schedule.py`, `definition.py`), routes in `sandbox/automation_router.py`, migration
`0024_automation_scheduler`. Tests: `test_m38_scheduler_unit.py` (pure), `test_m38_scheduler_db.py` (DB + Temporal).

## Design

- **One Temporal Schedule per DB schedule.** The id is deterministic: `bn-auto-<tenant>-<schedule uuid>`. Its action
  starts `AutomationScheduleWorkflow` on the **core** task queue (`BN_TEMPORAL_CORE_QUEUE`, default `proto-core`).
- The workflow reads its nominal slot from the workflow id Temporal assigns (`<id>-<RFC 3339 UTC>`) and runs one
  activity, `automation_fire_schedule`. Retry policy: 3 attempts, 2 s initial backoff, non-retryable `INPUT_INVALID`.
- The activity calls `AutomationStore.fire(tenant, schedule, slot)`:
  - it reuses the guards of the API tick (`_guard_and_queue`);
  - the idempotency key is the same: `sched:<schedule_id>:<UTC slot>`, UNIQUE per tenant;
  - the schedule row is locked `FOR UPDATE`, and run creation takes the per-client lock.
  As a result, a Temporal retry, a duplicate fire or a concurrent `POST /scheduler/tick` never executes a slot twice. A retried
  activity that finds its own run still `queued` (crash between creation and execution) resumes it.
- **Sync.** Create, PATCH, pause, resume and archive (of a schedule or of its automation) are applied to Temporal after
  the DB commit. `temporal_state` records the result: `synced`, `paused`, `absent`, `error` or `pending`. A Temporal
  outage never fails the API call: the row is left in `error`/`pending` for reconcile.
- `POST /scheduler/reconcile` repairs drift for one client:
  - every DB row is re-applied (a missing schedule is created, a stale one updated, a paused one paused, an archived
    one deleted);
  - every `bn-auto-<tenant>-*` Temporal schedule without a live DB row is deleted.
  Listing schedules goes through Temporal visibility, so it is eventually consistent.
- **Slots: why the Temporal spec is materialized.** `schedule.py` stays the single source of slot truth.
  Temporal calendar specs in an IANA zone skip a wall-clock time that falls in a spring-forward gap, and fire twice in a
  fall-back overlap. Our rules are different: in a gap, run at the first valid instant after it; in an overlap, run once,
  at the first occurrence. So the Temporal spec lists the next **48 slots (at most 35 days)** computed by `schedule.py`,
  each as an exact UTC calendar entry. Every Temporal fire re-materializes the window (rolling), and reconcile refreshes it.
  Tests show that the Temporal `next_action_times` equal `schedule.py`'s slots, and cover the
  America/New_York gap (02:30 → 03:00 EDT) and overlap (01:30 once).
- **Policies:**
  - `missed_policy=skip` maps to a catchup window of 15 min, the tick tolerance. A late fire is recorded as `MISSED_SLOT`.
  - `missed_policy=run_once` maps to a catchup window of 7 days. Only the most recent missed slot runs; earlier ones are
    recorded as `SUPERSEDED_BY_LATER_SLOT`.
  - `overlap_policy` maps `skip`, `buffer_one` and `cancel_other` to the Temporal `SKIP`, `BUFFER_ONE` and
    `CANCEL_OTHER` policies.
  - A fired time that is not a slot of the current spec (a stale spec after a PATCH) is recorded as `SLOT_NOT_IN_SCHEDULE`.
- **Sandbox test cadence:** `kind=sandbox_interval`, `{"every_seconds": 30|60}`.
  - It maps to a Temporal interval spec. Both are epoch-aligned, so the slots are identical.
  - It is refused in staging and production (`SANDBOX_CADENCE_REFUSED`), both at creation and at fire time.
  - The row is pinned `synthetic=true` by CHECK.
  - It cannot be PATCHed into a real schedule or the reverse.
  - It is not one of the approved intervals (60–1440 min, unchanged).

## Worker-side identity (`runner_identity.py`)

A scheduled run has no HTTP caller. The production pipeline calls every stage endpoint in-process with the caller's
credentials, and each stage re-checks authN, roles, scope, idempotency and gates.

- `runner_principal(tenant, brand, schedule)`:
  - non-human;
  - scope is exactly (tenant, brand), with no property;
  - roles `automation_runner`, `brand_editor` and `publisher`, the same set as the Mission 37 brand runner identity.
    It never holds `tenant_admin`, `platform_admin`, an approver role or a client role.
  - Tenant and brand come from the schedule row read **under that tenant's forced RLS**. A schedule id of another
    client therefore resolves to nothing, and no principal is built (`SCHEDULE_NOT_FOUND`).
- `runner_session(principal)` holds the principal and a fresh 256-bit credential in a process-local `ContextVar`.
  `SandboxService.principal` asks `workload_principal()` first (one-line hook). It returns the principal only when the
  call runs **inside that context** and the credential matches (constant-time comparison). Sessions are revoked on exit,
  expire, never nest, and refuse human, tenant-wide or widened principals.
- **Not obtainable over HTTP:**
  - uvicorn serves each request in a fresh context, where the variable is unset;
  - the credential exists only in memory for one execution, and is never logged, stored, returned or sent;
  - the worker's own app instance is built with `RefuseBearerAuthenticator` and is never served.
  Tests show that even the live credential sent as an HTTP request is refused with 401, and that a forged `bnwl.` token
  is refused with 401.
- Run rows show `created_by = automation-runner:<brand>`. Audit events carry the same actor.

## Enforcement at fire time (recorded in `automation_schedule_fires`, with a reason code and an explanation)

| Condition | Result |
|---|---|
| Client is suspended, archived or onboarding | `skipped` with reason `CLIENT_SUSPENDED`, `CLIENT_ARCHIVED` or `CLIENT_ONBOARDING`. Unrelated clients are not affected (tested). |
| Account is disabled, archived or suspended | `skipped` with reason `ACCOUNT_NOT_ELIGIBLE` (or `VALIDATION_FAILED` when the approved definition names it) |
| Brand is paused | `skipped` with reason `BRAND_NOT_ACTIVE` |
| Automation is paused, or has no approved version | `skipped` with reason `AUTOMATION_NOT_ACTIVE` or `APPROVAL_REQUIRED` |
| Account budget, client spend limit, automation monthly limit or runs/day | `skipped` with reason `ACCOUNT_BUDGET_EXCEEDED`, `CLIENT_SPEND_LIMIT_EXCEEDED`, `AUTOMATION_MONTHLY_BUDGET_EXCEEDED` or `AUTOMATION_DAILY_RUN_LIMIT` |
| Concurrency cap | the run stays `queued` (`CONCURRENCY_LIMIT`). The next fire of the brand takes up to 3 queued runs, oldest first. |
| Schedule is paused or archived | `skipped` with reason `SCHEDULE_PAUSED` or `SCHEDULE_ARCHIVED` |
| `production_enabled` | always false (DB CHECK, plus a defence-in-depth refusal) |

**Escalation:**
- `BN_AUTOMATION_MAX_CONSECUTIVE_FAILURES` sets the threshold: default 3, allowed range 1..20.
- After that many consecutive **failed** scheduled runs, in the same transaction:
  - the schedule is paused with `status_reason=ESCALATED_CONSECUTIVE_FAILURES`;
  - the fire is marked `escalated`;
  - the audit event `automation.schedule_escalated` is written;
  - the `store.ESCALATION_HOOKS` callables run.
- After the commit, the paused state is synced to Temporal.
- Skips do not count as failures.
- Resuming the schedule resets the counter.
- No notification module exists in this lane. The hook list is where lane E's notification writer attaches; today it
  is empty, and the audit event is the record.

## API (all under `/sandbox/v1/automations`; contract regeneration is central)

New in `sandbox/automation_router.py`:

| Method and path | Request | Response |
|---|---|---|
| `GET /{automation_id}/versions/{version}` | — | the version row plus `definition` (version diff) |
| `GET /runs/{run_id}` | — | `{run, status, production_run_id, stages[{stage, index, name, status running\|succeeded\|completed\|skipped\|awaiting_approval\|held\|failed, production_status, started_at, finished_at, error_code, explanation}], progress{production_run_id, run_status, stages[], counts, waiting_for}, failure{error_code, explanation, message}\|null, controls{retry{allowed, attempt, max_attempts, attempts_left, reason, endpoint}, cancel{allowed, endpoint}}, fire\|null, synthetic: true, published: false}`. Client viewers get stage status only. |
| `GET /schedules/{schedule_id}` | — | `{schedule (DB row), temporal{temporal_schedule_id, state present\|paused\|absent\|unknown\|sync_disabled, next_action_times[], recent_actions[], running_actions[], overlap_policy, catchup_window_s, task_queue, num_actions, missed_catchup_window, overlap_skipped, note}, fires[≤10], in_sync, synthetic}` |
| `PATCH /schedules/{schedule_id}` | `{expected_version, kind?, spec?, timezone?, account_id?, missed_policy?, overlap_policy?}` | the schedule row (version +1, re-synced). A stale version returns 409 `VERSION_CONFLICT`. |
| `GET /schedules/{schedule_id}/fires?limit&offset` | — | `{items[{fire_id, slot, source temporal\|api_tick\|manual, outcome executed\|queued\|duplicate\|skipped\|failed, reason, explanation, run_id, run_status, workflow_id, attempts, escalated, …}], total, limit, offset}` |
| `POST /schedules/{schedule_id}/trigger` | header `Idempotency-Key` | `RunOut`: 202 when created, 200 on a replay. Uses the existing manual run path (human author, brand-scoped principal). |
| `POST /scheduler/reconcile?tenant_id` | — | `{tenant_id, created, updated, deleted, absent, errors[], items[]}`. Requires a human `tenant_admin` or the client's runner. Returns 503 `TEMPORAL_UNAVAILABLE` when Temporal cannot be reached. |

Changed:
- `POST /{automation_id}/schedules` (`ScheduleIn`) accepts `kind: "sandbox_interval"` and
  `overlap_policy: skip|buffer_one|cancel_other`. `ScheduleOut` gains `overlap_policy`, `synthetic`,
  `consecutive_failures`, `status_reason`, `temporal_state`, `temporal_synced_at` and `temporal_error` (extra fields).
- `GET /runs` gains the `automation_id` filter.

Automation Studio settings (`definition.AutomationSettings`, closed fields):
- `content_instructions`: at most 2000 characters. It is quarantined as untrusted input: digest, injection flags,
  `executed: false`. It is never placed in a prompt or used to change a control.
- `language`, `audience`.
- `creative_profile_id`: validated against the known creative profiles and format. PROPOSED profiles never satisfy the
  W06 gate.
- `provider_preferences`: `{script: mock|openai, presenter: mock|heygen}`. The preference is always compiled to
  `mock` while paid execution is OFF (requested vs effective vs held, plus the `REAL_PROVIDER_HELD` warning).
- `monthly_budget_microcredits` (next to the per-run `budget_microcredits`), and optional
  `budget_limits.max_runs_per_day`. Both are enforced at run creation.
- `approval_requirements`: `{stages ⊆ [content, compliance, final] with content required, min_approvers 1..3}`.
  Lowering it below the mandatory level gives `APPROVAL_BELOW_MANDATORY` or a schema error.
- `account_ids` (existing).
- `topic_rotation`: up to 20 unique topics, each 3..200 characters. Run *n* of the automation (test runs excluded)
  takes topic *n mod len*. Without a rotation, the topic is fixed. The calendar allows **one active entry per topic per
  channel**, so every fixed-topic run after the first is held with `TOPIC_ALREADY_PLANNED` until the earlier entry is
  resolved. This was found while testing the scheduler.

These keys match the frontend lane D Studio shapes. The legacy `creative_profile` string is still accepted.

In the compiled plan, `pipeline_inputs` lists what the production run consumes (pipeline, mock, topic, budget), and
`context_only` lists what it does not consume yet (language, audience, profile, instructions).

## Fire activities run on their own queue (central integration fix)

The fire activity blocks while the run it started executes. In the first integration the fire activity shared the
core worker's activity slots (`BN_WORKER_MAX_ACTIVITIES`, default 4) with the pipeline it waits for. With four schedules
firing together every slot was held by a waiting fire, and the run's `CentralBrainWorkflow` activities stayed
`SCHEDULED`: a deadlock, seen as `DispatchTimeout` at the research stage of the three-client test.

The fix:
- `AutomationScheduleWorkflow` now sends the fire activity to `<core queue>-scheduler`
  (`temporal_schedules.scheduler_queue_for`).
- `worker_main` role `core` starts two workers:
  - the core worker, without `sched.fire`;
  - a scheduler worker on that queue, with its own thread pool and `max_concurrent_activities` =
    `BN_WORKER_MAX_SCHEDULER_FIRES` (default 2, bounded 1..64), identity `core-scheduler:<pid>@<host>`.
- A fire can therefore never starve the activities of the run it waits for.

Tests:
- `test_m38_scheduler_unit.py::test_fire_activity_runs_on_its_own_scheduler_queue_and_slot_pool`;
- the three-client acceptance test `test_m38_e2e_three_clients.py`.

## Manual takeover fence (central, migration 0031; QA501-Q01-02, G46-11; PROPOSED)

A human can take a brand over from automation, and nothing automated acts on the brand meanwhile. The fence is per
brand (`brand_takeovers`, forced RLS, rows never deleted, the fence never decreases).

**Routes:**
- `GET /sandbox/v1/automations/takeovers/{brand_id}`
- `POST …/{brand_id}/take` with `{reason}`
- `POST …/{brand_id}/release` with `{expected_fence}`

Only human, non-client principals with `tenant_admin`, `brand_editor` or `publisher` can take or release.

**Take** increments the fence. It revokes the PENDING approvals of the brand's queued or awaiting automated runs and
holds those runs with `TAKEOVER_FENCED`.

**While a takeover is active:**
- fires are skipped with `TAKEOVER_ACTIVE`;
- new runs are refused;
- a run whose stored `takeover_fence` is stale is held at start and at finish;
- an approval decision on such a run is refused with `APPROVAL_FENCED`.

**Hand-back (release)** keeps the fence. Runs created before the takeover therefore stay void. Take and release
serialize on the fence row.

Tests: `test_m38_manual_takeover.py` (races, stale workers, human-only, cross-client 404/403).

## Running it locally

The schedules fire only if a **core worker** polls the core queue (and its scheduler queue). `./dev.sh up` does not start
one. Use `./dev.sh workers start core` (lane H), or `BN_TEMPORAL_DISPATCH=queue ./dev.sh up`. The API's in-process
dispatch mode does not cover schedule-started workflows. You can also start it manually as in
`docs/sandbox/M37_A2_DISTRIBUTED_WORKERS.md`:

```bash
cd apps/backend && PYTHONPATH=src .venv/Scripts/python.exe -m brain_nexus.workflows.worker_main check --role core
cd apps/backend && PYTHONPATH=src .venv/Scripts/python.exe -m brain_nexus.workflows.worker_main run --role core \
  --health-port 8091 --status-file ../../.run/worker-core.status.json
```

The core worker needs the sandbox DB settings and refuses provider or publish credentials (see the A2 note). The API
syncs schedules to Temporal when `BN_AUTOMATION_TEMPORAL_SYNC` is on: on by default, off by default under `BN_ENV=test`.
After starting the worker on an existing database, call `POST /sandbox/v1/automations/scheduler/reconcile` once per
client to create the Temporal schedules of rows that were created before the sync existed.

Error codes: missing run `RUN_NOT_FOUND`, missing or foreign schedule `SCHEDULE_NOT_FOUND`, Temporal down
`TEMPORAL_UNAVAILABLE`, plus `RETRY_EXHAUSTED`, `APPROVAL_BELOW_MANDATORY` and `VERSION_CONFLICT`. Timestamps are UTC
with milliseconds (`…000Z`), including the Temporal times in the state endpoint.

## Limitations (honest)

- The Temporal client used by API-side sync is `workflows.worker.connect()` (target and namespace, **no mTLS**).
  Deployed environments will need the worker's TLS configuration wired in before any staging use.
- The core worker builds a full in-process copy of the FastAPI app for execution (`build_worker_host`). In staging or
  production this needs the auth runtime configuration, which has not been exercised here.
- Fire history covers Temporal, the API tick and manual triggers. Temporal-side overlap skips
  (`overlap_skipped` in the state endpoint) do not create a DB fire row, because no workflow starts.
- The rolling window refreshes on each Temporal fire and on reconcile. A schedule whose fires all fail before the
  refresh step still holds up to 48 future slots. There is no periodic reconcile job yet: it could itself be a Temporal
  Schedule. Proposed.
- `interval` slot anchoring depends on the query's local day (existing Mission 37 behaviour). Across a DST change this
  can shift interval slots by an hour for intervals that do not divide one hour; the materialized window follows
  `schedule.py` exactly.
- Recurring content needs a `topic_rotation`. A fixed topic holds after the first run (calendar policy, see above). A
  rotation also repeats after `len` runs. Proposed: an opportunity-driven topic choice per run. It is not built.
- The escalation notification is a hook. Lane E registers it in both the API and the core worker, and it writes in-app
  notifications (`schedule escalation`). There is still no email or chat delivery.

## Places, priority and what waits (Mission 45)

- `workflows/automation/places.py` decides before a run starts whether it gets a place. Every waiting run is asked in the
  order of its priority: 0 urgent, 1 next (a person waits for it), 2 on schedule (default), 3 can wait.
- `BN_MAX_RUNNING_RUNS` places in all (default 8), of which `BN_RESERVED_URGENT_RUNS` (default 2) are for urgent runs only. The
  limit of the client's plan still holds. When places are scarce, a client without one goes before a client that has some.
- From `BN_HOLD_LOW_PRIORITY_MEMORY_PERCENT` of the memory on, work that can wait is not started.
- A run that waits says why (page Queue). The Guardian checks start a run again whose own workflow gave up waiting.
- **Approvals never wait for a place.** What follows a decision of a person runs on its own task queue,
  `<core queue>-approvals`, served by the core worker with three places of its own. The two passes of the Guardian run there too, so a
  full server can still say that it is full.

## Approvals and rights that end (Mission 45)

- Every pass also reads the decided records of access keys (page Security): a key that ends within 14 days, one that ended, one that is
  due for renewal, and a possible leak that waits for a decision each raise an alert. A renewal counts when a second person approved it.
- Every pass of the Guardian also looks at the imports of knowledge: one that nobody has worked on for 30 minutes warns as critical,
  because the core worker then stands still; one that failed for good warns its own client until it was tried again and arrived.
- The schedule `bn-guardian-endings` runs every minute. A post that has not started waits when its approval ended or when the
  right to a file in it ended. A pass that did not run is made up for by the next one; doing it twice changes nothing.
- The gate asks the same two questions right before a post is sent, so a stopped schedule lets nothing through.
- A post that is public already is never changed here. It stands on the page Ended rights until one person reports what was
  done on the platform and another person confirms it.
