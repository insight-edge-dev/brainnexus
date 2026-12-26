# Mission 39 lane J — RC4 technical gap closure (sandbox, pre-T00)

Engineering status of the sandbox only. Every item below was tested by AI-run tests in the throwaway test cluster; none
of it is VERIFIED, none of it is production evidence, and each item still needs a named independent reviewer (DoD).
No real provider call, paid usage or live publishing happens on any path described here. Items marked **PROPOSED**
go beyond RC4 and are not client-approved scope.

Tests: `apps/backend/src/brain_nexus/tests/test_m39_lane_j_gaps.py` (17 tests). Migration: `0036_rc4_gaps`
(down revision `0037_media_artifacts`).

## 1. Publication job start → `PublicationWorkflow`

`POST /sandbox/v1/publishing/jobs/{job_id}/start` (`publishing/engine/dispatch.py: start_publication`).

- Caller: a **human** `publisher` or `tenant_admin` of the job's client. Clients, workloads and other roles are refused
  (`403 HUMAN_REQUIRED` / `403 FORBIDDEN`). The job must be visible in the caller's tenant, brand and account scope.
- `Idempotency-Key` is required (8–200 characters). The same key and job returns the stored response. The same key
  with another job returns `409 IDEMPOTENCY_CONFLICT`. A HELD result is not stored, so the same key can be retried
  once the cause is fixed.
- Preflight runs before any workflow starts, with deterministic code only:
  1. The platform adapter must resolve. A disabled platform is refused by the registry.
  2. The adapter must declare the job's format (`422 FORMAT_NOT_SUPPORTED`).
  3. The destination account must exist (`404 DESTINATION_NOT_FOUND`) and be eligible. Otherwise the job is HELD with
     `ACCOUNT_<status>`.
  4. The job must reference an approval in scope (`APPROVAL_REQUIRED` / `APPROVAL_NOT_FOUND`).
  5. `core.approval_decision.publish_authorization` must pass (independent approval, asset hash, expiry, content
     version).
  6. The account approval rule must pass.

  Any refusal sets the job to `HELD` (event `held`, stage `dispatch_preflight`) and returns `status: HELD` with the
  reason. No workflow is started.
- Start: the workflow id is `publication:<tenant>:<job>:v<version>`.
  - `BN_TEMPORAL_DISPATCH=queue`: the workflow is started on the core queue through `workflows/dispatch.start_or_attach`
    (REJECT_DUPLICATE plus attach to the running execution), which returns `STARTED`.
  - Default in-process mode: a short-lived worker runs the workflow and returns `COMPLETED` with the outcome, or
    `PENDING_WORKER` on timeout. A `not_before` later than the wait window is refused in in-process mode
    (`409 INPROCESS_SCHEDULE_UNSUPPORTED`).
- The workflow's attempts still pass the sole publish gate (`publishing/gate.py`) as the workload principal, so the
  gate checks the approval again. Receipts are synthetic (`synthetic: true`), and `live_publishing_enabled` is always
  `false`.
- A job that is already published returns `ALREADY_PUBLISHED` and starts no workflow. Duplicate requests never upload
  twice. This is tested with the same key, a new key, `/execute` after start, and a new job for the same billable work
  (`DUPLICATE_PUBLICATION`).

Classification: implemented and tested (sandbox). Live publishing stays OFF (T47 → T50 → T51).

## 2. Account scope on the connector routes

`core.authz.account_in_scope`. A member whose membership names accounts (an OIDC team overlay, or the dev token's
`accounts` list) gets `403 ACCOUNT_SCOPE_DENIED` for every other account:

- **Publishing:** submit, get, history, execute, cancel and start; the job list is filtered.
- **YouTube:** health, analytics, OAuth start, refresh and revoke; the connection list is filtered.
- **WhatsApp:** account read and every per-account route through `social_account`; the account list is filtered.
  A scoped member may engage a tenant-wide kill switch but may not release one.

Classification: implemented and tested (sandbox).

## 3. Platform administrator cross-client management (ADR-0071, PROPOSED)

A human `platform_admin` of the operator tenant (`BN_PLATFORM_OPERATOR_TENANT`) may pass `tenant_id=` on:

- **Reads:** `GET /publishing/jobs`, `/jobs/{id}`, `/jobs/{id}/history`, `GET /youtube/connections` and
  `/youtube/accounts/{id}/health`.
- **Authority-removing actions:** `POST /publishing/jobs/{id}/cancel` and `POST /youtube/accounts/{id}/revoke`.

How each request runs:

1. The tenant is checked to exist (`404` otherwise).
2. The access is audited first in both chains, the operator chain and the client chain
   (`platform.publishing_access`, with the action and the reference).
3. The request then runs as a derived principal scoped to that client. That principal holds `platform_admin` plus at
   most the one role the action needs, with no brand and no account narrowing.
4. It runs under the client's own RLS claim. There is no bypass, no definer function and no change to forced RLS.

What stays refused across tenants:

- Submit, execute, start, resolve, reconcile, OAuth, refresh and analytics do not accept `tenant_id`, so they always
  act in the caller's own tenant.
- A non-platform principal that names another client gets `403 SCOPE_DENIED`.

Classification: implemented and tested (sandbox), PROPOSED (ADR-0071 is not approved).

## 4. Lane H leftovers

- **Client-wide accept/start limit.** `InvitationStore.record_start`: at most `BN_INVITE_CLIENT_STARTS_PER_WINDOW`
  (default 60, range 5–1000) starts per client per 15 minutes, otherwise `429 INVITE_START_RATE_LIMITED`.
  - Refused starts are not recorded, so they never use up the per-subject refusal budget.
  - An unknown client records nothing.
  - On purpose there is no client-wide *refusal* limit: anyone could use one to lock legitimate invitees out.
- **Sign-off session.** `approval_signoffs.session_id` is now written: the cookie session's opaque handle, at most 64
  characters, or `NULL` for bearer and dev tokens. It is never the token.
- **Idempotency-Key on invitation create.** Migration 0036 adds `client_invitations.idempotency_key` and
  `request_sha256`, with a unique index per client and a trigger that keeps them immutable. A replay returns `200`
  with `replayed: true` and `token: null`, so the token is shown only once. A different request with the same key
  returns `409 IDEMPOTENCY_CONFLICT`.
- **Timestamps.** `GET /approvals/{id}/signoffs` returns `history[].signed_at`/`expires_at` and
  `requirement.signers[].signed_at` in the repository's ms-Z UTC format (`core.contracts.format_utc`).
- **Response models.** The sign-off, team event, lifecycle, revision and accept/start responses now have Pydantic
  response models. The contract is regenerated centrally, not by this lane.

Classification: implemented and tested (sandbox).

## 5. Schedules

- **Auto-resume after a cascade** (`core/schedule_resume.py`).
  - Cascade pauses now record their cause in `status_reason`: `CASCADE:ACCOUNT_<STATUS>`, `CASCADE:BRAND_<STATUS>`
    or `CASCADE:YOUTUBE_REVOKED`.
  - When a cause clears (an account returns to an eligible status, a brand returns to `active`, or a YouTube channel
    reconnects), `resume_cleared` resumes only the cascade-paused schedules whose blockers have all cleared: client
    active, brand active, account eligible, and YouTube connected when relevant.
  - Human pauses and escalation pauses are never lifted.
  - Each resume is audited (`automation.schedule_auto_resumed`), and the Temporal Schedule is synced after commit.
- **Drift reconcile** (`workflows/automation/schedule_reconcile.py`, PROPOSED).
  - Detection is read-only. It reports `missing`, `pause_mismatch`, `definition_stale`, `should_be_absent` and
    `orphan`.
  - Repair runs through the existing per-client `temporal_schedules.reconcile`, is recorded on the rows and audited
    (`automation.scheduler_drift_reconciled`, actor `system:schedule-reconciler`).
  - Bounds: 200 clients and 2000 rows per pass.
  - Clients covered: those named in `BN_SCHEDULE_RECONCILE_TENANTS` or `--tenant`, plus those discovered from
    `bn-auto-<client>-<uuid>` schedule ids. The database is never enumerated across tenants.
  - Entry points:
    - the core-queue activity `automation_schedule_reconcile` in `ScheduleReconcileWorkflow` (registered on the core
      worker);
    - `apps/backend/scripts/schedule_reconcile.py run [--tenant T] [--dry-run] [--no-discover]`;
    - `install --every-minutes N` / `uninstall` for the Temporal Schedule `bn-schedule-reconcile` (local Temporal
      only; nothing is deployed).

Classification:

| Item | Classification | Evidence |
|---|---|---|
| Auto-resume | implemented and tested (sandbox) | |
| Drift reconcile | implemented and tested, PROPOSED | detection and repair orchestration have unit tests with a fake Temporal; the repair function itself is covered by the existing scheduler DB tests; the installed periodic schedule has not been exercised on a long-running cluster |

## 6. Automations

- **`automation_id` filter on the run list.** It already existed (`GET /sandbox/v1/automations/runs?automation_id=`)
  and is tested in `test_m38_scheduler_db.py` and `test_m38_e2e_three_clients.py`. No change was needed.
- **Narration settings (PROPOSED).** `AutomationSettings.narration` takes a `provider`
  (`mock` | `elevenlabs` | `openai` | `none`) and `voices` (EN/HI → provider voice id). Validation issues:
  `NARRATION_LANGUAGE_UNSUPPORTED`, `NARRATION_VOICE_INVALID`, `PROVIDER_NOT_AUTHORIZED` and
  `NARRATION_VOICE_WITHOUT_PROVIDER`.
  - The compiled plan records the requested provider and an effective provider that is always `mock` (or `none`):
    `paid_execution: false`, with the real provider listed under `held`.
  - At run creation the voice-consent registry is checked for ElevenLabs voices, and the result (`IN_FORCE` or the
    reason code) is recorded in the plan.
  - The language and voice are passed to the production run's voiceover stage (`agents/central_brain/production_b9c.py`).
  - The mandatory content approval is unchanged.

## 7. QA query leaves with "0/0 related capabilities"

These 13 leaves have no related BUILD ticket, so the matrix row showed `0/0`. Their technical evidence lives in the QL
table of `tools/sandbox/rc4_requirements_m38.py`. `tools/h0/build_traceability.py` now reads that table for
requirement rows with no related ticket and fills in the implementation, tests and technical status. The row's
classification (Pending formal acceptance) does not change. The matrix was not regenerated by this lane.

| Leaf | Technical status | What remains |
|---|---|---|
| QA501-Q01-05 | governance-blocked | T50 named human GO |
| QA501-Q03-02 | implemented and tested | independent review |
| QA501-Q05-01 | externally blocked | held-out benchmark needs real model runs (OpenAI authorization chain) |
| QA501-Q05-02 | externally blocked | measured throughput needs owner-approved servers (T00 → T19) |
| QA501-Q06-04 | not live-validated | model assistance needs the OpenAI authorization chain |
| QA501-Q06-05 | governance-blocked | named independent human reviewer |
| QA501-Q07-04 | implemented and tested (**changed by lane J**) | independent observed results (L06 second reviewer) |
| QA501-Q07-05 | partial | sandbox-only recheck path for mutation proposals not shown end to end |
| QA501-Q08-04 | implemented and tested (**changed by lane J**) | independent red team (L06 second reviewer) |
| QA501-Q09-01 | governance-blocked | A44 challenger with a named independent reviewer |
| QA501-Q09-02 | partial | bounded repair is opt-in and unused; isolation from live authority not shown end to end |
| QA501-Q09-06 | governance-blocked | T50 |
| QA501-Q10-02 | implemented and tested | independent review |

The Q07-04 and Q08-04 changes rest on an AI-run matrix that covers:

- an HTML document, an XML feed, tool-output JSON and uploaded text, each carrying an injection or poisoning payload;
- each is parsed by the bounded parser, flagged, and stored `quarantined`;
- none is ever returned by brand memory search;
- cross-brand search is denied outright;
- PDF, Word and octet-stream inputs are refused before parsing (`CONTENT_TYPE_REFUSED`, fail closed). There is no PDF
  parser.

## Security notes

- No new secret or variable holds a credential.
- `session_id` stores an opaque handle, never a token.
- An invitation replay never reveals the token again.
- Platform-administrator access is audited before it acts, runs under the client's RLS claim, and cannot submit,
  execute or authorize anything.
- The reconciler never reads across tenants in the database.
- Narration settings can never enable paid execution.

## Rollback

1. Revert the lane commits.
2. Run `alembic downgrade 0037_media_artifacts`. The downgrade refuses while `started` invitation attempts exist;
   delete them deliberately first.
3. If the periodic reconcile was installed, run `scripts/schedule_reconcile.py uninstall`.

Cascade causes already written to `status_reason` are plain text and are harmless after a rollback.
