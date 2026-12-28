# Mission 41 lane H: RC4 governance (owner toggles; post-launch challenge/replay; self-heal isolation)

Sandbox, pre-T00. Synthetic data, fake transports and the mock provider only. Nothing in this lane called a real
provider, platform or external service.

These are **RC4 requirements**, not operator beyond-RC4 items:

| Requirement | Key | Task | Verifier lane |
|-------------|-----|------|---------------|
| QA501-Q03-03 | OWNER_TOGGLES | T15 | L06 |
| QA501-Q07-05 | CHALLENGE_REPLAY | T18 | L06 |
| QA501-Q09-02 | SELF_HEAL_ISOLATION | T18 | L06 |

The sources are referenced by path and id only, never copied:

- the rows in `docs/h0/REQUIREMENTS_TRACEABILITY.json`;
- `TEAM_QUERY_TREE_V501.json` leaves[12], [34] and [43];
- `executionV501.json` tasks T15 and T18;
- for QA501-Q03-03, the related tickets BUILD-V4C25, BUILD-V4C26 and BUILD-V4C27. This lane does not claim those tickets.

**Status: TESTED (sandbox), REVIEW_PENDING.**

- Every result below comes from AI-run tests against a throwaway database. That evidence is synthetic and reference-only. It cannot satisfy a gate.
- It does not replace the PRIVATE_ACTUAL evidence or the named distinct verifier (lane L06) that each requirement needs (section 6).
- No independent human reviewer has signed off.

Other facts:

- Branch: `feat/M41-LH-rc4-governance`, based on `834a528`.
- Date: 2026-12-24.
- Migration: `0045_rc4_governance`, with down revision `0044_creative_production`. Lanes E and G may add their own 0045; central renumbers on merge.

## 1. Owner toggles (QA501-Q03-03, T15)

### Four states per governed scope, never conflated

`GET /sandbox/v1/owner-toggles` reports four states for each governed scope:

- the whole client;
- each brand;
- the real provider routes (`openai`, `elevenlabs`, `heygen`, `cloudinary`);
- the publishing platforms;
- each automation.

Every state is derived from the authority that already holds it; nothing is duplicated (`core/owner_toggle_service.py`):

| State | Source |
|-------|--------|
| **requested** | The newest `owner_toggle_events` row of that exact scope, plus any broader OFF it inherits. With no row it is `NOT_RECORDED` |
| **approved** | The existing independent records: provider activation records (owner verification, provider approval, billing approval), the platform scope registry, the approved automation version, and the client and brand lifecycle. A toggle is never one of them |
| **staged** | Providers: staged limits, the staging-evaluation authorization and the bounded GO. Platforms: sandbox-only delivery. Automations: armed schedules and the client's run limits |
| **live** | Computed from those records, the env flags and the kill switches. It lists every blocking code (`real_blocked_by`, `sandbox_blocked_by`). `LIVE` only when real execution would be admitted now; `SANDBOX_ONLY` when only sandbox work is admitted; `OFF` when nothing is |

Missing data reads `not reported`, never zero.

### OFF

An OFF is an explicit human action. It carries a scope, the actor, a reason, the audit event `owner_toggle.off` and an `Idempotency-Key`. In the same transaction it does the following:

- **Cancels** the scope's queued automation runs (`automation_runs.status='cancelled'`, `error_code=OWNER_TOGGLE_OFF`).
- **Pauses** its active schedules (`status_reason=OWNER_TOGGLE_OFF:<event>`). A cascade-paused schedule's cause is replaced, so lifting the cascade never resumes it.
- **Cancels** its publication jobs that have not started (PENDING, FAILED_RETRYABLE or HELD). Each gets a `publication_job_events` row and an audit row.
- **Releases** its open spend reservations that no call has used (`spend_ledger` `release` rows).
- **Records** all of this as `effects` on the event row, which is the cancellation evidence.

Work already in flight is refused at its next gate:

- the provider gateway: `reserve`, `call_reserved`, and the pre-checks and every attempt of `execute`;
- the delivery gateway (`PublishGate`); the publishing engine then holds the job as `HELD`, because the OFF can be re-evaluated;
- the start of an automation run;
- the Cloudinary governor.

Gates take the shared owner-toggle advisory lock in the transaction that marks their start. A concurrent OFF takes it exclusively. So an OFF either commits first and the gate refuses, or it sees the attempt as in flight and counts it (`in_flight_left_to_next_gate`).

OFF deletes nothing. `owner_toggle_events` is append-only, enforced by triggers and grants.

### ON

ON only records the request. Nothing resumes: a paused schedule stays paused until a human resumes it. Nothing becomes live: live still needs every approval and GO record, the env flags and the kill switches.

A toggle carries no cap field and cannot raise one. A body with a cap field is refused with 422.

### Who may act

- **Write:** a human tenant-wide `tenant_admin` of the client, or a platform admin who names the client.
- **Read:** the client's internal principals. A brand-scoped principal sees only its own brand.
- **Refused:** client viewers, machine principals and other clients. Cross-client access is refused by the code, and again by FORCE RLS.

### UI

The cockpit (`CockpitView`, internal view only) shows `OwnerTogglesPanel`:

- a table with separate Requested, Approved, Staged and Live columns;
- a form with a scope selector, a reason, "Turn OFF" and "Record ON request";
- the recent events with their effects;
- the rules.

Errors show their code. The panel uses only `GET` and `POST /sandbox/v1/owner-toggles`.

### Acceptance → test

The acceptance procedure is paraphrased here. The tests are in `apps/backend/src/brain_nexus/tests/test_m41lh_owner_toggles.py` unless noted otherwise.

| Acceptance step | Test | What it asserts |
|-----------------|------|-----------------|
| OFF during **scheduled** work | `test_off_during_scheduled_work_cancels_queued_work_with_recorded_evidence` | A brand OFF cancels that brand's queued run, pauses its schedule and cancels its pending publication job. The other brand's run, schedule and job are untouched. A new run, a schedule resume and an activation are refused with `OWNER_TOGGLE_OFF`. A schedule fire records `skipped SCHEDULE_PAUSED`. The same request replays idempotently (200, no second effect), and another request with that key gets 409 `IDEMPOTENCY_CONFLICT`. ON resumes nothing; a human resume then works |
| OFF during **scheduled** work (race) | `test_a_run_that_raced_the_off_is_cancelled_at_its_start_and_never_executes` | A run queued before the OFF is cancelled at its start. The executor is never called, and the audit row names the toggle event |
| OFF during **in-flight** work | `test_off_during_an_in_flight_provider_request_refuses_the_next_attempt` | The OFF happens while a mock request sits between retry attempts (fake clock). The next attempt is refused with `OWNER_TOGGLE_OFF`: exactly 1 adapter call, 0 real adapter constructions, the request `FAILED_NOT_CHARGED` and its reservation released. An unused open reservation is released by the OFF (ledger `reserve`, `release`) and can never be used. A new request is refused before any reservation |
| No unauthorized **publish** call | `test_off_refuses_delivery_at_the_publish_gate` | A control delivery goes through. After a platform OFF, the same delivery is refused (`DENY OWNER_TOGGLE_OFF`) and the counting delivery transport stays at 1 call |
| No unauthorized **paid** call (media route) | `test_cloudinary_governor_lists_the_owner_off` | A Cloudinary route OFF adds `OWNER_TOGGLE_OFF` to the governor's write and read problems, so no upload is reserved |
| **Status and cancellation evidence** | `test_off_during_scheduled_work_…` (above) | `effects` lists the cancelled runs, paused schedules, cancelled jobs and released reservations with counts. The rows keep their evidence (status and code). The audit chain holds `owner_toggle.off`, `automation.owner_toggle_off` and `publication.cancelled`. No row count decreases (nothing is deleted) |
| **Four states distinct** | `test_four_states_stay_distinct_and_on_never_makes_live` | Before any toggle, the OpenAI route is `NOT_RECORDED` / `NOT_APPROVED` / `NOT_STAGED` / `OFF`. After ON it is requested `ON`, approval still missing, live `OFF`, with `real_admitted` false. An approved automation reads `NOT_RECORDED` / `APPROVED` / `SCHEDULED` / `SANDBOX_ONLY`. WhatsApp reads `APPROVED_FOR_PLANNING` / `SANDBOX_DELIVERY_ONLY` / `SANDBOX_ONLY` with `LIVE_PUBLISHING_OFF`. Missing staged limits and canary data read `not reported` |
| **Explicit human scope**, no cap | `test_unauthorized_actors_are_refused_and_nothing_is_recorded` | A cap field is refused with 422. An unknown provider gets 422 `VALIDATION_FAILED`. Another client's automation or brand gets 404 |
| **Unauthorized actor** denied | `test_unauthorized_actors_are_refused_and_nothing_is_recorded` | Write refusals: client viewer 403 `FORBIDDEN`; brand author and approver 403 `CLIENT_ADMIN_REQUIRED`; machine principal and other client 403 `SCOPE_DENIED`; no idempotency key 400. Read refusals: viewer and machine 403, other client and other brand 403 `SCOPE_DENIED`. No event is recorded for any of them |
| **Cross-client isolation** | `test_cross_client_isolation` | Client A's OFF leaves client B with no events, B's scopes `NOT_RECORDED`, and B's runs queueing. Under FORCE RLS, B's session sees 0 of A's events and cannot insert one for A |
| Store-level invariants | `tests/test_m41lh_0045_migration.py::test_toggle_events_are_append_only_tenant_scoped_and_checked` | RLS. A cross-tenant insert fails with 42501. The app role cannot UPDATE or DELETE. The owner cannot UPDATE, DELETE or TRUNCATE (append-only triggers). CHECK, foreign-key (brand of another tenant) and unique idempotency-key violations are refused |

## 2. Post-launch challenge/replay (QA501-Q07-05) and self-heal isolation (QA501-Q09-02), T18

### The one change-control path

The path extends Lane D's Learning Center (`memory/learning_center.py`, my edits are marked "Mission 41 lane H") with `memory/change_control.py`. It covers every post-launch mutation or recovery proposal: retrieval weighting, strategy, prompt template, memory-seeded proposals, and bounded self-heal repairs.

1. **Proposal.** The proposal records `base_proposal_id` (the ACTIVE version it was made against), `origin` (human, memory or self_heal), `lineage` (its declared inputs, at most 20 typed UUID references) and, if it is a correction, `corrects_proposal_id`.
2. **Sandbox replay** (`evaluate`). It runs Lane D's synthetic benchmark and the stale and lineage checks, and writes no live state.
   - **Enforced** by the transaction's own write counters on the live-state tables (`learning_proposals`, `memory_items`, `client_intelligence_items`), from `pg_stat_xact_user_tables`. Those count only this transaction, never another session.
   - If the replay wrote anything, it refuses with 409 `REPLAY_NOT_ISOLATED` and keeps nothing.
   - **Recorded** with a digest of the live state before and after: ACTIVE versions, memory trust and intelligence review state.
   - If the digest moved while the replay wrote nothing, another session changed the live state. That is recorded as `concurrent_change` and never blamed on the replay; the recheck and the promotion check again.
   - Without the counters (`track_counts` off), the strict digest comparison decides, failing closed.
   - The result `evaluation.replay` is bound by `replay_sha256`.
3. **Independent recheck** (`approve`).
   - It needs a distinct human approver. These are refused: the proposer, the same human under another actor id, the human who triggered a self-heal, any `system:` actor, a machine, and a client.
   - It re-runs the stale and lineage checks.
   - It writes the `recheck` record: verifier, independent-of, the bound `replay_sha256`, the checks and the lineage verdicts.
   - The database also enforces it. Approval needs a recheck record; the verifier is never the proposer; a `system:` actor never approves.
4. **Promotion** (`activate`).
   - It is atomic, under a per-target advisory lock taken before any row lock, with an audit row.
   - It refuses with 409 `RECHECK_MISMATCH` unless the recheck is bound to this replay.
   - It holds the proposal instead if the base is stale at promotion, or if an input lost its trust after the recheck (the lineage checks run again).
5. **Rollback** restores the exact prior version, byte-identical payload and digest.

**HELD (stale or poisoned).**

- A proposal is held when its base is no longer the ACTIVE version (`STALE_BASE`) or when its lineage contains untrusted input (`POISONED_LINEAGE`, `LINEAGE_UNRESOLVED`). Untrusted input means:
  - a quarantined memory item;
  - a collected client intelligence item that no human has reviewed;
  - another HELD proposal;
  - a reference that does not resolve in scope.
- The check runs at the replay, the recheck or the promotion.
- The hold is persisted (200 with status HELD) with stage, reasons, verdicts and `trust_rewritten: false`.
- HELD is final: the code and the guard trigger both enforce it.
- It is corrected only by a **new** proposal whose `corrects_proposal_id` references it. Same kind and target, else 409 `CORRECTION_INVALID`. The held row is never rewritten.
- Nothing rewrites a trust setting: a quarantined item stays quarantined, and an unreviewed item stays unreviewed.

**Self-heal** (`POST /sandbox/v1/learning/health-check`, deterministic, proposer roles only):

- It checks the ACTIVE version's integrity: the stored digest and payload validation. The composer (`active_weights`) also refuses a stored version that fails its integrity check, and falls back to the code defaults with a labelled source.
- On a fault it opens **one** bounded repair PROPOSAL per faulty base:
  - the payload is the earlier known-good version (or the code defaults), never new content;
  - the proposer is `system:self-heal`, with no human identity;
  - the lineage records the fault and the known-good source; the trigger user is stored as a SHA-256 only;
  - `auto_apply` and `fine_tuning` are false.
- It never patches live state, authority, permissions or caps. The same own-write counters enforce this on the live-state tables and the authority tables (`tenants`, `brands`, `client_entitlements`, `spend_accounts`, `provider_activation_records`, `kill_switches`, `owner_toggle_events`).
  - The one allowed write is the PROPOSED repair row; its audit row goes to `audit_log`.
  - Anything else gets 409 `SELF_HEAL_NOT_ISOLATED`, and nothing is kept, not even the repair row.
  - The response reports `own_writes`, the live-state and authority digests, `concurrent_change` and `live_patch_applied: false`.
- The incident reads `REPAIR_PROPOSED` until an independent human recheck and promotion, and `CLOSED` only then.

### UI

The Learning Center (`LearningCenterView`) has a new "Change control" column (`ChangeControlCell`). It shows:

- origin, base and correction;
- HELD reasons;
- replay: whether it wrote live state, and any concurrent change by another session, named as such;
- recheck;
- lineage verdicts;
- the next step.

The view also adds:

- an optional "Corrects a HELD proposal" selector when proposing;
- a `HealthCheckCard` that runs the health check and shows the incident, problems, repair and isolation (own writes, digests, concurrent change);
- `HELD` with the "bad" tone (it was already final in `proposalActions`).

### Acceptance → test

The tests are in `apps/backend/src/brain_nexus/tests/test_m41lh_change_control.py` unless noted otherwise.

| Requirement | Acceptance step | Test | What it asserts |
|-------------|-----------------|------|-----------------|
| QA501-Q07-05 | Replay a **stale** proposal; prove hold, correction lineage, no live rewrite | `test_a_stale_proposal_is_held_with_lineage_and_the_live_state_is_untouched` | A proposal made against v1, replayed after v2 went live, is HELD at the replay. The hold records `STALE_BASE` with base and current, and `trust_rewritten` false. The test reads the live state itself, independently of the product, and it is byte-identical before and after; the composer still returns v2. Evaluate, approve, activate and reject are all refused afterwards. A correction referencing it is promoted, with the held proposal's verdict trusted, and the held row stays unchanged. A non-HELD, unknown or other-target correction gets 409, 404 or 409. Stale at the recheck (base rolled back between replay and approval) holds at stage `recheck` with no recheck record. Stale at promotion holds at stage `promotion` |
| QA501-Q07-05 | Replay a **poisoned** proposal; prove hold, no trust rewrite | `test_a_poisoned_proposal_is_held_and_trust_is_never_rewritten` | These are HELD: lineage with a quarantined memory item, an unreviewed collected intelligence item, another client's item (`LINEAGE_UNRESOLVED`), and a proposal built on a HELD one. The live state is byte-identical. The quarantined item is still `quarantined` and the collected item still `active`/`unreviewed`. A correction with trusted input is promoted; a correction that carries the poisoned input again is HELD again. Malformed lineage gets 422. The app role cannot reopen a HELD row (23514) |
| QA501-Q07-05 | Replay **without authorization** | `test_unauthorized_actors_are_refused_and_another_client_is_never_affected` | A client viewer gets 403 `FORBIDDEN`. Another client gets 403 `SCOPE_DENIED`, or 404 in its own scope. Another brand gets 403 `SCOPE_DENIED` |
| QA501-Q09-02 | **Fault injection** | `test_self_heal_repair_stays_isolated_until_an_independent_recheck_and_rollback_restores` | The ACTIVE v2 payload is corrupted (a trigger-bypassing test write). The composer falls back to the defaults with the integrity label. The health check reports `INTEGRITY_MISMATCH` and `PAYLOAD_INVALID` and opens one repair (v3 = the v1 payload, `system:self-heal`, no human user, no auto-apply, no fine-tuning). A second check reuses it |
| QA501-Q09-02 | **Proposed patch isolation** | same test | The isolation flags are true and no live patch is applied. The live state equals the injected state through the replay and the approval (approved is not live). The authority digest (tenant, brands, entitlements, spend, activation, toggles, kill switches, app-role grants) is identical at the end. The other client is untouched |
| QA501-Q09-02 | **Rejected self-approval** | same test, and `test_self_approval_of_a_repair_is_refused_by_human_identity_too` | Refused: the triggering human 403 `SELF_APPROVAL`, a machine 403 `HUMAN_REQUIRED`, a viewer 403 `FORBIDDEN`, an editor 403 `APPROVER_REQUIRED`, and a DB-level system approver 23514. Activation before approval gets 409. The same human under another actor id is refused (`SELF_APPROVAL`); its user id never appears in clear |
| QA501-Q09-02 | Independent recheck → promotion → **verified closure** | same test | The recheck verifier is a distinct human and is bound to the replay digest. `independent_of` names the system proposer and the trigger. Promotion supersedes v2 and the composer serves the repair. The incident is `CLOSED` only after the recheck and promotion. The audit sequence is proposed (system) → evaluated → approved → activated |
| QA501-Q09-02 | **Restore** and rollback | same test | The fault injection is restored byte-exactly (payload and digest). Rollback restores v2 exactly and the composer serves v2 again. The incident is `HEALTHY` and the authority is unchanged |
| QA501-Q07-05 | The replay **writes no live state** (fault injected into the replay) | `test_the_replay_guard_refuses_its_own_live_write_and_never_blames_another_session` | A memory item committed by another session while the replay runs gives `EVALUATED`, `writes_live_state` false, `own_writes` `{}` and `concurrent_change` true. A memory item inserted by the replay's own transaction gives 409 `REPLAY_NOT_ISOLATED` with `own_writes` `memory_items: inserted 1`. Nothing is kept: the item is absent, the proposal row is unchanged and still PROPOSED, and the live state is byte-identical |
| QA501-Q07-05 | Poisoned **after** the recheck | `test_an_input_that_loses_its_trust_after_the_recheck_holds_the_promotion` | An input quarantined between the approval and the promotion holds the promotion (stage `promotion`, `POISONED_LINEAGE`). The live state is byte-identical and the item stays quarantined |
| QA501-Q09-02 | The repair **cannot modify authority or caps** (fault injected into the repair path) | `test_the_self_heal_guard_refuses_an_authority_write_and_keeps_nothing` | A repair path that creates a spend account (a cap) gives 409 `SELF_HEAL_NOT_ISOLATED` with `own_writes.spend_accounts` inserted 1. Nothing is kept: no cap and no repair row, and authority and live state are identical. The unpatched check then proposes the repair, with its only own write being one `learning_proposals` insert |
| both | Store-level invariants | `tests/test_m41lh_0045_migration.py` (3 tests) | HELD is final. `hold` and `recheck` are written only by their transitions. An approval needs a recheck. The verifier is never the proposer. There is no system approver. Self-heal rows have a system proposer and no human identity. RLS scoping |

## 3. Migration `0045_rc4_governance`

The migration adds the following:

- **`owner_toggle_events`.** One append-only request per row. It has ENABLE + FORCE RLS with the tenant predicate, `SELECT`/`INSERT` (plus sequence `USAGE`) only for the app role, the `forbid_mutation` UPDATE/DELETE/TRUNCATE triggers, the 0043 brand-of-tenant guard, CHECKs on scope, key, reason and idempotency key, and `UNIQUE (tenant_id, idempotency_key)`.
- **New columns on `learning_proposals`:** `base_proposal_id`, `corrects_proposal_id`, `origin`, `lineage`, `hold`, `held_by`, `held_at` and `recheck`.
- **Status:** HELD joins the status set.
- **New CHECKs:**
  - a hold needs HELD;
  - a self-heal row has a `system:` proposer and no user;
  - no `system:` approver (NOT VALID, so existing rows stay unchecked);
  - the recheck verifier is not the proposer.
- **Guard additions:** the new identity columns are immutable; HELD is reachable only from PROPOSED, EVALUATED or APPROVED and is final; `hold` is written only by the transition to HELD; `recheck` is written only, and always, by EVALUATED → APPROVED.

The downgrade is refused (`RC4_GOVERNANCE_ROWS_PRESENT`) while any toggle event, HELD or self-heal proposal, or correction exists; nothing is deleted. Otherwise it restores 0044 exactly. `SCHEMA_REVISION` is now `0045_rc4_governance`, and every tip test still uses `TIP = SCHEMA_REVISION`.

## 4. API

| Method and path | Operation | Notes |
|-----------------|-----------|-------|
| `GET /sandbox/v1/owner-toggles` | `owner_toggles_status` | The four states per scope, the last 50 events, env flags and rules. Optional `tenant_id` (platform admin) and `brand_id` |
| `POST /sandbox/v1/owner-toggles` | `owner_toggles_set` | Needs `Idempotency-Key`. 201 when created, 200 on an idempotent replay. Body: `scope_kind`, `scope_key`, `brand_id`, `requested`, `reason`, `tenant_id`. There is no cap field (extra fields are refused) |
| `POST /sandbox/v1/learning/health-check` | `learning_health_check` | The self-heal detector. It opens at most one bounded repair PROPOSAL per faulty base |
| `POST /sandbox/v1/learning/proposals` (existing) | | New optional `lineage` and `corrects_proposal_id` |
| `…/proposals/{id}/evaluate`, `approve`, `activate`, `rollback`, `reject` (existing) | | Responses add the change-control fields; a HELD outcome returns 200 with status HELD |

The contracts were regenerated, not hand-edited: `packages/contracts/openapi.json` and `apps/frontend/src/contracts/generated.ts`. Central regenerates them again after the merge.

## 5. Test runs in this lane

Every backend run used `BN_CI_PG_PORT=55791 BN_CI_TEMPORAL_PORT=57591 ./dev.sh test backend …` with a throwaway Postgres and Temporal. They ran one at a time, each after a free-RAM check (≥ 2.5 GB). The logs are in `.run/m41-lh/`, which git ignores.

Test paths below are relative to `src/brain_nexus/tests/`.

| # | What | Files | Result |
|---|------|-------|--------|
| 1 | Lane H toggles, first run | `test_m41lh_owner_toggles.py` | 8 errors (33.85 s). The 0045 migration failed: constraint name `learning_proposals_recheck_check` already existed. Fixed by renaming it to `learning_proposals_recheck_verifier_check` |
| 2 | Lane H toggles | same | 1 failed, 7 passed (17.03 s). The test expected `CLIENT_ADMIN_REQUIRED` for a client viewer, but the router refuses client principals first with 403 `FORBIDDEN`. The new test's own expectation was corrected (no product change) |
| 3 | Lane H toggles | same | **8 passed** (14.64 s) |
| 4 | Lane H, all three files | `test_m41lh_0045_migration.py`, `test_m41lh_change_control.py`, `test_m41lh_owner_toggles.py` | **17 passed** (14.07 s); rerun 17 passed (13.42 s) |
| 5 | Migration tip tests | `test_b8e_revision_read.py`, `test_m40r_migration_0039.py`, `test_m40r_migration_0040.py`, `test_m41_lb_0041_migration.py`, `test_m41_migration_0042.py`, `test_m41ld_migration_0043.py`, `test_m41_lc_0044_migration.py`, `test_m41lh_0045_migration.py` | **30 passed** (29.87 s) |
| 6 | Learning Center (Lane D) | `test_m41ld_learning.py` | **8 passed** (20.63 s) |
| 7 | Lane D knowledge and Central Brain references | `test_m41ld_knowledge.py`, `test_m41ld_brain_refs.py` | **12 passed** (38.40 s) |
| 8 | Gateway, activation, staging usage, first run | the 9 files of row 9, with `test_provider_gateway.py` given first on the command line | 1 failed, 192 passed (70.44 s). `test_gateway_db.py::test_daily_budget` got `CAP_EXCEEDED`: see the note below |
| 9 | Gateway, activation, staging usage, in suite (alphabetical) order | `test_b91_activation_db.py`, `test_b91_openai_activation.py`, `test_gateway_db.py`, `test_gateway_hardening.py`, `test_heygen_gateway_db.py`, `test_home_b_activation.py`, `test_m39_elevenlabs_gateway_db.py`, `test_provider_gateway.py`, `test_staging_usage_db.py` | **193 passed** (21.91 s) |
| 10 | Automation (PB) and scheduler | `test_m38_scheduler_db.py`, `test_m38_scheduler_unit.py`, `test_m40_pb_automation_db.py`, `test_m40_pb_automation_unit.py` | **58 passed** (74.69 s) |
| 11 | Publishing gate, engine, approvals | `test_fm5_platforms_unit.py`, `test_m38i_revocation.py`, `test_m39_approvals.py`, `test_m39_e2e_scenarios.py`, `test_m39_lane_j_gaps.py`, `test_publishing.py` | **164 passed** (276.82 s) |
| 12 | Publishing registry and platform users | `test_article_api.py`, `test_b7e_registries.py`, `test_b9b_capabilities.py`, `test_cb_schedule_skills.py`, `test_m39_media_production.py`, `test_m39_wa_api.py`, `test_m39_wa_unit.py`, `test_m39_yt_api.py`, `test_m39_yt_unit.py` | **165 passed** (145.54 s) |
| 13 | Staging eval, RLS catalog, cockpit, prompt and factory, security skills | `test_b7a_staging_eval.py`, `test_b7a_staging_eval_db.py`, `test_b96_rls_catalog.py`, `test_cb_b7d_prompt_review.py`, `test_cb_cockpit_skills.py`, `test_cb_factory_skills.py`, `test_cb_prompt_skills.py`, `test_cb_security_skills.py`, `test_cockpit_api.py`, `test_factory_api.py`, `test_fm7_security.py` | **163 passed** (56.50 s) |
| 14 | After adding the own-write isolation guards and the promotion lineage check: Lane H and the Learning Center | `test_m41ld_learning.py` and the three Lane H files (now 8 change-control tests) | **28 passed** (49.91 s) |
| 15 | Bounded repair, security, isolation matrix, Cloudinary, Lane D, RLS | `test_m37_a1_bounded_repair.py`, `test_m38_c_brain_repair.py`, `test_m38_security_hardening.py`, `test_m41_isolation_matrix.py`, `test_m41_lb_cloudinary_db.py`, `test_m41_lb_cloudinary_store.py`, `test_m41_lb_cloudinary_tool.py`, `test_m41_lc_repair.py`, `test_m41ld_acquisition.py`, `test_m41ld_brain_refs.py`, `test_m41ld_knowledge.py`, `test_m41ld_taxonomy.py`, `test_prompt_api.py`, `test_rls.py`, `test_security_api.py` | **329 passed** (181.79 s) |
| 16 | Migration chain validation | `./dev.sh test migrations` (single head; upgrade, downgrade to base, upgrade) | **ok**: single head `0045_rc4_governance`; the upgrade → downgrade to base → upgrade round trip passed |
| 17 | Three-client journey: real core worker, media worker process, Temporal; includes the Learning Center flow in test_14 | `test_m41_e2e_three_client_journey.py` | **16 passed**, 1 warning (551.90 s). The warning is a pydantic `UnsupportedFieldAttributeWarning` (alias `authorization`) raised during test_09. It was not investigated; no lane H code defines that alias |

**Note on row 8.** `test_provider_gateway.py::test_synthetic_cap_exceeded_denied` creates tenant-b's mock spend account with a cap of 1. When it runs before `test_gateway_db.py::test_daily_budget` in the same throwaway database, the later test sees that cap, because the spend account is created on first use and the first writer wins (`_lock_account`, `ON CONFLICT DO NOTHING`).

- I had passed the files on the command line in that non-suite order. In the suite's order (row 9) all 193 pass.
- This is an existing ordering dependency between two test files, not a product change. Neither test, nor `_lock_account`, was changed.

**Other checks:**

- `./dev.sh test contracts`: ok, after each regeneration (2 runs).
- `./dev.sh test security`: secret scan ok (0 findings), with this lane's files staged.

**Frontend** (from `apps/frontend`):

- `npm run typecheck`: exit 0, 3 runs.
- `eslint` on the changed files: exit 0.
- The Node-only unit specs `e2e/m41-ld-units.spec.ts` and `e2e/m41-lh-units.spec.ts`, through a scratch Playwright config that starts no server: 30 passed, then 31 passed after the isolation-text helpers were added.
- The full Playwright suites (offline, connected and integration) were **not run** here: they need a production build and the central connected stack.

**Not run in this lane:**

- the full backend suite (prohibited);
- any connected or live run.

## 6. Still needed after T00 (PRIVATE_ACTUAL), named verifier L06

Each of the three requirements needs PRIVATE_ACTUAL evidence (`official_evidence_state` PENDING_PRIVATE_EVIDENCE). This lane cannot produce any of it:

- a signed H0 assignment and the exact scope;
- the release SHA;
- the test command argv;
- artifact paths with SHA-256;
- the UTC observation time;
- a **named distinct verifier from lane L06**.

The evidence still needed after T00:

- **QA501-Q03-03:**
  - an owner OFF of a real, staged provider route and of a real platform route, recorded during scheduled work and during an in-flight request, on the real staging stack;
  - proof from the provider's and platform's own records (usage and billing pages, delivery logs) that no paid or publish call happened after the OFF;
  - the status and cancellation evidence exported with its digests.
- **QA501-Q07-05:**
  - a replay of a stale proposal and a poisoned one against the real post-launch prompt and strategy versions, showing the hold, the correction lineage and an unchanged live version and trust state;
  - a recheck by a named L06 verifier.
- **QA501-Q09-02:**
  - a fault injection on the staging stack;
  - a rejected self-approval;
  - an isolated repair proposal;
  - an independent recheck and closure by a named L06 verifier;
  - a restore, with artifact digests.
- **T18 as a whole** also asks for parts this lane did not build (section 7): shadow comparison of candidates on held-out data, permissions, load and conversions; a canary; drift alarms.

## 7. Limitations

- **Sandbox only.** Real routes are never exercised. The "live" state is computed, but no real execution exists to switch off: real execution stays disabled, and the env flags are false in the tests.
- **In-flight coverage is at the gate level.** The provider gateway (fake clock between attempts), the delivery gateway (counting transport), run start and the Cloudinary governor are each tested directly. A full Temporal worker pipeline interrupted by an OFF mid-run was not exercised here. A running run is refused at its next provider or delivery gate, but how that run ends (its failure code) was not asserted.
- **Gates not yet checking a toggle:** only the paths listed in section 1 consult the toggle. Any other spend path that does not go through the provider gateway, the delivery gateway, the automation store or the Cloudinary governor would not see an OFF. None is known, but this lane did not audit every worker path.
- **Platform toggles** stop delivery through `PublishGate` and the publishing engine. Platform-specific adapters that bypass `PublishGate` were not audited; by architecture there is one delivery gateway.
- **Collected-item poisoning** is covered on real rows, but the collected item was inserted by admin SQL in the test fixture, not by a real collection run.
- **The replay benchmark** is Lane D's fixed synthetic benchmark. It is not a held-out production corpus, and it has no load, permission or conversion comparison.
- **Self-heal scope:** it detects integrity faults of the ACTIVE learning version (digest mismatch, invalid payload) and proposes the earlier known-good version. It does not cover other fault classes, such as worker crashes (Mission 38 lane C bounded repair) or provider outages.
- **T18** also asks for parts that are not built here: a canary, drift alarms, and shadow comparison on held-out data, load and conversions.
- **The own-write isolation guards** read `pg_stat_xact_user_tables`, which needs `track_counts` on (the PostgreSQL default). Without it, they fall back to the strict digest comparison: fail closed, but a concurrent unrelated change then refuses a replay with a retryable 409.
- **The guards watch named tables only:** the live-state tables and the authority tables listed in section 2. A write to any other table would not be caught by them; the replay and repair code paths write none.
- **Performance:** an OFF finds unused reservations with a JSON lookup on `audit_log` (`provider.invoked`). Its cost on a large audit log was not measured.
- **The 0045 downgrade** is refused while governance rows exist. Rolling the schema back in an environment with history needs an owner decision (section 8).

## 8. Decisions needed (owner / L00)

- **Classification.** Central reclassifies from this evidence. This lane proposes:
  - QA501-Q03-03 and QA501-Q07-05 are implemented and tested in sandbox, synthetic, not live-validated, and stay PENDING_PRIVATE_EVIDENCE;
  - QA501-Q09-02 is the same;
  - T18 stays **partial** (canary, drift alarms and shadow load/conversion comparison are missing).
- **H0 assignment:** an owner and the named independent L06 verifier for all three (currently `PENDING_L00_H0_ASSIGNMENT`).
- **Who may toggle:** this lane allows a client's tenant-wide `tenant_admin` and the platform admin. Should a client be allowed to switch off a platform-wide provider route for itself only (current behaviour), or should some routes be platform-admin only?
- **Downgrade policy:** whether toggle and governance history may ever be exported and dropped. Today the downgrade refuses and deletes nothing.
- **Migration renumbering:** lanes E and G may also add 0045 (central).
- **Follow-up for central (not done here):** add `owner_toggle_events` to the Lane F isolation matrix (`test_m41_isolation_matrix.py` `DB_ROWS`). This lane did not edit that existing test. The catalog-wide RLS test (`test_b96_rls_catalog.py`) already covers the new table, and it passed.

## Rollback

1. Revert the lane's commit.
2. If the schema was already upgraded and holds no governance rows, run `alembic downgrade 0044_creative_production`. With governance rows present, the downgrade refuses by design; see the downgrade policy decision above.
3. Regenerate the contracts (`export_openapi.py`, then `npm run gen:api`).
