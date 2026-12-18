# Batch E2 — Reference tests, fixtures and regression logs (5.0.2-RC4)

Read-only analysis that extends `batch_D_gates_evidence_tests.md` (test classes, T-ID mapping at file level) and `batch_C_client_growth_ui.md` (pricing/fixture structure, demo). REF = `reference/frozen_rc4/`; B = REF + `RC3_LOCKED_HANDOFF/RC2_LOCKED_HANDOFF/V501_LOCKED_BASELINE/`.
Nothing under `reference/` was edited, executed or imported. Test files were read as text; test functions were counted with `ast.parse` (parsing only, no execution). Fixtures, logs and hash lists were processed by `python -I` scripts in the session scratchpad, with paths passed as arguments.
No IDs are invented. Requirement/task IDs appear only where the source quotes them. The "Port to" column is a **suggested** home in our Bible T02 modules, not an assigned task.

## 1. Coverage of this batch

| path (relative to REF) | status | method |
|---|---|---|
| B/runtime/tests/test_contract_v45.py | READ_FULL | 163 lines read; 14 tests |
| B/runtime/tests/test_core_v44.py | READ_FULL | 199 lines; 20 tests (Core44 11, Publication44 9) |
| B/runtime/tests/test_dna.py | READ_FULL | 343 lines; 21 static tests plus 65 generated `test_role_A01..A65` (from V44 `agents`, 65 entries checked by script) |
| B/runtime/tests/test_dna_v45.py | READ_FULL | 331 lines; 13 tests |
| B/runtime/tests/test_growth_v46.py | READ_FULL | 293 lines; 25 tests |
| B/runtime/tests/test_heal_v45.py | READ_FULL | 143 lines; 11 tests |
| B/runtime/tests/test_ledger_guardian_v44.py | READ_FULL | 137 lines; 10 tests |
| B/runtime/tests/test_metrics_ledger_v46.py | READ_FULL | 146 lines; 10 tests |
| B/runtime/tests/test_recovery_v46.py | READ_FULL | 180 lines; 10 tests |
| B/runtime/tests/test_self_heal_v44.py | READ_FULL | 333 lines; 27 tests |
| B/test_execution_ledger.csv | READ_FULL | All 280 rows parsed and every `expected` text read |
| B/client_selection_full_balanced_v501.fixture.json | READ_FULL | Full tree walk (4207 nodes), arithmetic cross-checks, all distinct narrative strings read |
| B/client_selection_full_premium_v501.fixture.json | READ_FULL | Same (4395 nodes) |
| B/client_selection_mixed_v501.fixture.json | READ_FULL | Same (3265 nodes) |
| B/client_selection_v501.example.json | READ_FULL | Same (1971 nodes) |
| B/V501_FINAL_REGRESSION.log | READ_FULL | All 728 lines: 638 unittest lines parsed, every other line read |
| B/V501_PRESERVED_V50_SHA256.json | READ_FULL | All 230 hashes recomputed against B: 230 match, 0 mismatch, 0 missing |
| RC3_LOCKED_HANDOFF/RC3_CORRECTIVE_OVERLAY/requirements/verify_tree.py | READ_FULL | 56 lines read |
| RC4_CORRECTIVE_OVERLAY/demo/Synapse_OS_V502_RC4_Guarded_Synthetic_Demo.html | READ_FULL | All 76,014 chars read (CSS, markup and the whole script) |
| RC4_CORRECTIVE_OVERLAY/evidence/full_regression.log | READ_FULL | All 1236 lines: 703 unittest lines parsed, other lines read |
| RC4_CORRECTIVE_OVERLAY/evidence/fresh_archive_regression.log | READ_FULL | All 1315 lines: 731 unittest lines parsed, other lines read; node test list diffed against full run (identical) |
| RC4_CORRECTIVE_OVERLAY/independent_review/ui_baseline.log | READ_FULL | JSON parsed; 66 entries compared with the RC4 runs |

## 2. Porting checklist: reference test → invariant → real-system test

**Invariants (AGENTS.md "Must-test"):** I1 disabled platforms cannot publish · I2 cross-brand memory/scope access denied · I3 unauthorized actor denied · I4 unapproved paid call denied · I5 unapproved production action denied · I6 duplicate execution never double-publishes · I7 synthetic evidence rejected by gates · I8 failed tasks recover per contract. "—" = supporting hygiene only.
**Classes** are the batch D codes: ISO, IDEM, FENCE, REC, APPR, OFF, SYN, COST, EVID, INJ, CONC, MIG, VAL.
All reference tests use SQLite and in-process engines (`nexus.Engine`, `dna.AgentDNA`, `self_heal.Immortal`, `guardian`, `ledger.Ledger`, `growth_v46`, `contract_semantics`). Ports must target our stack: PostgreSQL 16 + forced RLS, Temporal workflows/activities, and the single delivery gateway.

### 2.1 test_contract_v45.py (`ContractV45Tests`) — request/claim validation

| # | Reference test | Behaviour asserted | Class | Inv | Port to |
|---|---|---|---|---|---|
| 1 | test_exact_task_admission_and_capability | `/tasks` accepted only with a `task_tool_permission` claim (role/workflow/capability/manifest/tools) plus an authorization bound to `digest_payload(task)`. Changing workflowId, capabilityId, roleId, allowedTools, a past deadline or the input after auth → denied. No auth → denied | VAL, APPR | I3, I5 | core: task admission binds the authorization to the payload digest |
| 2 | test_current_worker_lease_and_result_outcome | `/results` needs a current LEASED lease that matches worker, fence, manifest/context/workflow version and role; createdAt must not be in the future; evidence outcome PASS; REVOKED lease → denied | FENCE, VAL | I3, I8 | workflows: an activity result is rejected on a stale fence or version |
| 3 | test_canonical_event_and_source_rights | `/events` needs an `event_permission` claim bound to actor/source/type/task/payload_ref. Future received_at or a wrong payload_ref → denied. `/observations` with restricted coverage, aiUseAllowed=false or a future publishedAt → denied | VAL, ISO | I3 | core: K01 envelope and source-rights validator |
| 4 | test_credit_operation_exact_policy_and_approval | A credit grant needs `credit_approval` APPROVED by the billing-approver role. PENDING, the wrong approver, a changed delta or an old policy_version → denied | COST, APPR | I4, I3 | core/cost: credit grant approval binding |
| 5 | test_meter_verified_arithmetic | Meter cost must equal quantity × rate (1/2) × fx (2) exactly: 101 µunits → 51 native → 102 INR (round-up implied). 50/100, rate denominator 0 or boolean fx → denied | COST, VAL | I4 | core/cost: exact integer meter arithmetic |
| 6 | test_entitlement_payment_and_nonpaid_state | Active entitlement is denied for payment states pending/failed/refunded/unknown. A trial (no payment ref) passes only with its own approval claim bound to the trial payload. Fixture has checkout_enabled=false | COST, APPR | I4 | core/cost: entitlement state machine |
| 7 | test_guardian_resolution_and_resource_lifecycle | Incident resolution needs PASS and an incident_reviewer-role reviewer; FAIL or the approver as reviewer → denied. Resource observation: expired, renewal pending or last_verified in the future → denied | REC, APPR | I8, I3 | infra: incident resolution needs an independent reviewer |
| 8 | test_metrics_explicit_view_scope_and_provenance | Scoped metric needs `metric_view_scopes`; a value changed after the claim → denied; view switched to `commercial` → denied | ISO, VAL | I2, I3 | analytics: view-scoped metric write |
| 9 | test_grant_revocation_exact_existing_binding | Revocation must bind to an existing active grant with identical fields. Unknown ref, missing resource scope or grant, or different property_ids → denied | ISO, APPR | I3 | core/authz: grant revocation |
| 10 | test_decision_and_release_proof_outcomes | T47 release evidence needs release_test PASS + rollback_verification PASS, and reviewer ≠ approver. Decision approval needs decision_review PASS | EVID, APPR | I5 | infra/release: gate evidence validator |
| 11 | test_live_publication_exact_route | `/publications` (authorized_live) needs asset_approval, release_permission (stage production) and spend_limit (>0), all bound to the same platform/account/route/release_sha/policy. Any mismatch, staging stage, zero limit or a newer active policy → denied | OFF, APPR, COST | I1, I4, I5 | publishing: delivery gateway pre-dispatch check |
| 12 | test_all_get_routes_exact_parameters | 7 GET routes accept only their exact query params; an extra param → denied | VAL | I3 | web/API: strict query schema |
| 13 | test_opportunity_observation_claim | Opportunity keyword must match the claimed payload | VAL | — | analytics: claim binding |
| 14 | test_human_go_then_distinct_production_receipt | T50 needs an approver in `human_approvers` and stage staging. T51 needs evidence_refs e+receipt+go, a production_receipt, and a human_release_go observed NOW−2d (observed_at=PAST → denied); actual_stage staging → denied. **The receipt claim uses `provider_receipt_ref='synthetic-receipt'` and passes** | EVID, APPR | I5, **I7 gap** | infra/release: T50→T51 chain. Add a negative test: a `synthetic:true` receipt can never satisfy T51 |

### 2.2 test_core_v44.py — strict engine (`Core44`) and publication chain (`Publication44`)

| # | Reference test | Behaviour asserted | Class | Inv | Port to |
|---|---|---|---|---|---|
| 15 | test_strict_legacy_task_api_denied | Strict engine denies legacy submit/lease/complete; no task row is written | MIG | I3 | core: legacy API removed / fail-closed |
| 16 | test_mode_mixing_denied | Opening a strict DB in legacy mode → Conflict | MIG | — | infra: migration guard |
| 17 | test_scoped_typed_metric | Metric read is scoped by client/brand/property. Other or missing property → UNKNOWN; other brand in portfolio → UNKNOWN; unauthorized brand → Denied; disabled metric → UNKNOWN | ISO | I2, I3 | analytics + RLS: brand/property-scoped metrics |
| 18 | test_property_and_corrupt_grant_isolation | Deleted property grant → UNKNOWN; corrupt grant expiry → Denied; portfolio empty | ISO, MIG | I3 | core/authz: corrupt grant fails closed |
| 19 | test_source_and_unsafe_metrics | Values bool/neg/float/NaN/dict/list → Conflict. Private URL/other src/dict refs → Denied. Invented metric, viewer ingest, `restricted` availability or a future ts → rejected | VAL, ISO | I3 | analytics: ingest validator |
| 20 | test_freshness_and_replay | Obs older than 1 h reads `stale`; an older or equal ts replay → Conflict | IDEM, VAL | — | analytics: freshness + monotonic ingest |
| 21 | test_legacy_notes_not_authoritative_and_deep_inputs | Legacy notes (10,000-deep JSON, embedded secrets) are never authoritative; strict read UNKNOWN; no secret in legacy output | MIG, INJ | I2 | memory: untrusted legacy input quarantined |
| 22 | test_deep_graph_and_invalid_graph | 5000-node DAG valid; missing dep, self-loop, duplicate, nested or string deps → Conflict | VAL | — | workflows: DAG validator |
| 23 | test_negative_lease_legacy_quarantine | Corrupt task rows (negative attempt, bad lease) → Conflict on lease/complete | MIG, FENCE | I8 | workflows: corrupt state fails closed |
| 24 | test_bare_approval_arbitrary_reviewer_forbidden | Approve without a review chain, or publish an unapproved item → Denied | APPR | I5, I3 | publishing: approval requires a recorded review |
| 25 | test_stage_missing_dna_denied | Staging a publication without a completed agent chain → Denied; no intent row | APPR | I5 | publishing: staging needs the verified chain |
| 26 | test_actual_w06_complete_publication | W06 chain (A03, A14, A15, A16, A18, A28, A41 + W14 A27, A42). Approve before review → Denied; owner cannot publish; changed asset → Denied; publisher gets a `MOCK-` receipt; replay returns the same receipt; 1 receipt row | APPR, IDEM | I6, I3, I7 | publishing: end-to-end W06 with synthetic receipt flagged `synthetic:true` |
| 27 | test_actual_w12_complete_publication | W12 chain (A14, A15, A28, A43 + A27, A42) → `MOCK-` receipt | APPR | I5 | publishing: W12 chain |
| 28 | test_wrong_lineage_rejected | A broken previous_output_hash → stage Denied | EVID | I5 | workflows: lineage hash chain |
| 29 | test_policy_hold_rejected | One step with decision HOLD → stage Denied | APPR | I5 | publishing: any HOLD blocks |
| 30 | test_remove_required_stage_and_cross_account_rejected | Missing task, other account or unknown property → Denied | ISO, APPR | I1, I2 | publishing: exact account/property route |
| 31 | test_current_versions_recheck_before_receipt | Policy version change after approval → publish Denied, 0 receipts | APPR, FENCE | I5 | publishing: recheck versions at dispatch time |
| 32 | test_revoked_reviewer_or_route_blocks_publish | Revoked reviewer → Denied; route registered disabled → Denied | OFF, APPR | I1, I3 | publishing: disabled route provably denies |
| 33 | test_parallel_strict_publication | 10 engines publish concurrently → 1 distinct receipt, 1 row | CONC, IDEM | I6 | publishing: concurrent dispatch, one effect |
| 34 | test_out_of_order_predicted_hash_chain_rejected | Correct predicted hashes but reverse completion order → Denied | EVID | I5 | workflows: chain uses actual commit order |

### 2.3 test_dna.py — durable Agent DNA (lease, fence, checkpoint, outbox)

| # | Reference test | Behaviour asserted | Class | Inv | Port to |
|---|---|---|---|---|---|
| 35 | TestEveryRole.test_role_A01 … test_role_A65 (65 generated) | Per role, 20 numbered invariants: unknown role/obsolete manifest denied; no scale without approved backlog; unsynced worker cannot lease; cross-scope and wrong-secret auth denied; corrupted/stale ack denied; scale needs independent reviewer auth; replica inherits the exact context; worker ceiling; unauthorized workflow denied; idempotent submit (payload change denied); exclusive lease; wrong worker cannot commit; expiry takeover gets the last checkpoint; old fence rejected; idempotent complete (altered denied); new memory invalidates snapshot; cross-scope read denied; revocation mid-lease blocks writes; proofs survive reopen and are scope-bound | FENCE, ISO, IDEM, APPR | I2, I3, I6, I8 | agents/workflows: one parametrized suite over all 65 registry roles |
| 36 | test_expired_lease_boundaries_and_dead_letter | ttl=1: fences 1..3 expire; 4th lease denied; row DEAD_LETTER, attempt 3 | FENCE, REC | I8 | workflows: retry bound → dead letter |
| 37 | test_scale_disabled_default | propose_scale denied when auto-scale is disabled | APPR | — | agents: scale-out off by default |
| 38 | test_expired_proposal_and_reviewer_revoke | Proposal expires after 600 s; a revoked reviewer cannot approve | APPR | I3 | agents: scale approval |
| 39 | test_drain_finishes_existing_lease_only | DRAINING: no new lease, current lease completes → RETIRED | REC | I8 | workflows: graceful drain |
| 40 | test_version_rollout_holds_inflight_write_and_stale_completed_proof | Version update blocks in-flight complete; old proof no longer asserted | FENCE | I8 | workflows: version pin per activity |
| 41 | test_scope_hold_denies_hydration_and_evidence | hold_scope → hydrate and assert_completed denied | REC | I3 | core: scope hold |
| 42 | test_checkpoint_corruption_fails_closed | Tampered checkpoint → lease denied, state stays QUEUED | MIG | I8 | workflows: checkpoint integrity |
| 43 | test_outbox_tamper_and_transaction_rollback | Outbox insert failure rolls back completion (LEASED, cursor 0); later outbox tamper → assert denied | IDEM, EVID | I6, I8 | infra: transactional outbox |
| 44 | test_lease_renewal_and_stale_heartbeat | Context stale after 121 s → lease denied until refresh; renew extends expiry | FENCE | I8 | workflows: heartbeat/renew |
| 45 | test_dna_30_independent_connections_single_winner | 30 connections race one task → exactly 1 lease | CONC | I6 | workflows: single winner (Temporal + DB) |
| 46 | test_submitting_deep_untrusted_payload_rejected | 100-deep nested payload rejected | INJ | — | core: payload depth limit |
| 47 | test_history_corruption_denies_new_worker_hydration | Tampered memory row → hydrate denied | MIG, ISO | I2 | memory: hash-chained history |
| 48 | test_payload_scope_smuggling_rejected | Payload fields client/role/scope → denied | ISO, INJ | I2 | core: scope never taken from payload |
| 49 | test_batch_proofs_and_checkpoint_tamper | Batch proof read; checkpoint tamper → assert denied | EVID | — | workflows: proof integrity |
| 50 | test_stale_checkpoint_version_drift_requires_independent_reset | Version drift + expiry → lease denied; reset needs reviewer token; history keeps old checkpoint + RESET row | REC, APPR | I8 | workflows: reviewed checkpoint reset |
| 51 | test_same_version_stale_memory_invalidates_checkpoint | New memory ("rights revoked") after checkpoint → lease denied | REC | I8 | memory → workflows invalidation |
| 52 | test_context_cursor_outbox_coordinated_tamper_denied | Coordinated cursor + outbox tamper → denied | EVID | — | infra: outbox integrity |
| 53 | test_ordered_batch_uses_actual_commit_chronology | `require_order` checks real commit order | EVID | — | workflows: chronology |
| 54 | test_wrong_owner_cannot_reopen_or_write | Wrong owner token → submit/open denied | APPR | I3 | core: control-plane credential |
| 55 | test_scale_down_after_drain | scale_down denied until drained; later provisioning denied | REC | — | agents: scale-down |
| 56 | test_tenant_brand_property_niche_and_role_independently_isolated | Any one of 5 scope fields wrong → hydrate denied | ISO | I2 | memory + RLS: 5-part scope |

### 2.4 test_dna_v45.py (`DNA45Tests`)

| # | Reference test | Behaviour asserted | Class | Inv | Port to |
|---|---|---|---|---|---|
| 57 | test_all_capability_workflow_grants_and_global_task_identity | Registry: 65 roles, 185 capabilities, exactly 504 allowed (role, capability, workflow) pairs; invalid workflow denied; task ID globally unique across scopes; missing/foreign capabilityId denied | VAL, ISO | I3 | agents: registry grant matrix (504) |
| 58 | test_default_current_canonical_is_strict | Default registry is strict, digest equal (has a skip path; all logs show `ok`) | VAL | — | agents: strict registry load |
| 59 | test_actual_strict_w06_w12_publication | W06/W12 through capability grants → `MOCK-` receipt, 1 row each | APPR, IDEM | I6 | publishing: chain via registry grants |
| 60 | test_manifest_tamper_rejected | Adding W999 to the effective capabilities file → open fails | MIG | I3 | agents: signed/hashed registry |
| 61 | test_four_concurrent_same_role_sizes | n = 2/10/30/64 workers; excess provision denied; parallel renew/checkpoint/complete; every proof retry_attempt 1 | CONC | I6 | agents: same-role concurrency |
| 62 | test_checkpoint_takeover_after_other_completion | Takeover keeps checkpoint, fence+1; old worker denied | FENCE | I8 | workflows: takeover |
| 63 | test_control_epoch_prevents_policy_revert_resurrection | Memory "access revoked" → renew/complete/old proof denied; policy p2→p1 revert does not resurrect; later read flags historical_version | FENCE, REC | I8, I3 | core: monotonic control epoch |
| 64 | test_retired_idempotency_and_reviewed_resume | Draining worker completes idempotently; revoked → denied; hold blocks complete; resume needs reviewer; new fence > old | REC, APPR | I8, I3 | workflows: reviewed resume |
| 65 | test_reviewed_dead_letter_requeue_monotonic_fence | 3 expiries → "dead letter"; reviewed requeue; fence continues at 4; fence 3 denied; 4 checkpoint rows kept | REC, FENCE | I8 | workflows: DLQ requeue |
| 66 | test_bounded_memory_and_reviewed_snapshot_without_history_loss | 6×100 KB OK, +70 KB → "material context" error; reviewed compaction; paged history 1..8 intact | REC | — | memory: bounded context + reviewed compaction |
| 67 | test_routine_window_does_not_revoke_old_proof | 135 tasks; window ≤128; task-0 proof still valid | REC | — | memory: window vs proofs |
| 68 | test_invalid_inputs_are_controlled_failures | Non-ASCII hash, lone surrogates, list role → controlled error | VAL, INJ | — | core: input validation |
| 69 | test_legacy_schema_explicit_hold | Legacy table → "audited migration" error | MIG | — | infra: Alembic guard |

### 2.5 test_growth_v46.py — growth, CTA, builder, manual takeover

| # | Reference test | Behaviour asserted | Class | Inv | Port to |
|---|---|---|---|---|---|
| 70 | test_policy_state_family | Policy state unknown/conflict/expired/revoked → Hold | OFF | I1 | publishing: platform policy gate |
| 71 | test_entitlement_scope_and_time | Other scope, not entitled, expired, verified in the future, automation off, bad limit, window 0, interval −1 → Hold | OFF, VAL | I1, I4 | publishing: cadence admission |
| 72 | test_approval_binding_and_independence | Approval for another scope or changed revision, reviewer = actor, expired, old policy, not granted → Hold | APPR | I3, I5 | publishing: approval binding |
| 73 | test_disabled_config_preserves_independent_research | Mode `off` keeps research permitted, admit → Hold; other scope → Hold; re-enable without a fresh ref → Hold | OFF | I1 | config: OFF platform still allows research |
| 74 | test_reenable_version_requires_fresh_ref | Re-enable needs fresh_activation_ref (version→3); the old expected_version → Hold | OFF | I1 | config: re-enable needs fresh approval |
| 75 | test_manual_native_and_automation_mismatch | Manual config + automatic → Hold; non-automatic → `ADMITTED_OFFLINE`; native_manual=false → Hold | OFF | I1 | publishing: manual-only mode |
| 76 | test_unknown_receipt_is_hold_and_duplicate_conflict | After one admission, the next admit → Hold until an independent verified receipt for the exact revision. Then min-interval (2 s Hold, 8 s OK with a new fingerprint; same fingerprint Hold) and window limit (15 s Hold, 68 s OK) | IDEM, REC | I6 | publishing: unknown outcome → HOLD, no blind retry |
| 77 | test_32_same_intent_candidates_have_one_admission | 32 threads → 1 admission | CONC | I6 | publishing: one admission per intent |
| 78 | test_scope_isolation | Another tenant admits independently | ISO | I2 | publishing: per-scope cadence |
| 79 | test_identity_rejects_false_affiliation_transactions | Identity packet: transactional, unreviewed affiliation, unchecked name conflict, missing refs/scope → Hold | VAL | — | web: identity packet |
| 80 | test_visibility_observation_never_universal | Rank only `found_in_sample` with a position; universal, scraping, non-int position or no timestamp → Hold | VAL | — | analytics: observed rank |
| 81 | test_native_missing_metrics | unavailable/unknown/not_supported → value None (0 rejected); observed needs supported + source; neg/bool/NaN/inf → Hold | VAL | — | analytics: no zero-fill |
| 82 | test_packaging_first_frame_no_fake_tests | native_ab_test, promise mismatch, no first-frame review, non-original, bogus revision, draft → Hold | VAL | — | media: packaging gate |
| 83 | test_content_dependency_and_semantic_links | Topological deps; cycle/unknown/foreign-scope/duplicate → Hold | VAL, ISO | I2 | workflows: content graph |
| 84 | test_cta_optional_and_scope_bound | No destination → None. A destination needs scope, niche, enabled, healthy, approval, not expired, disclosed, non-commercial (or rel=sponsored), https, no userinfo; URL mismatch → Hold | OFF, VAL | I1 | publishing: CTA gate |
| 85 | test_cta_disabled_without_implicit_fallback | Disabled config + destination → Hold; without → None | OFF | I1 | publishing: no CTA fallback |
| 86 | test_seo_standalone_content_and_index_distinctions | Doorway/cloaked/redirect/rank guarantee/indexing API/indexed without evidence/http canonical → Hold | VAL | — | web (SEO is OFF in our scope) |
| 87 | test_video_index_not_inferred_from_page | Video index needs its own evidence | VAL | — | web |
| 88 | test_builder_request_idempotency_and_unknown | Builder submit → UNKNOWN; replay identical; different payload/intent → Hold; receipt needs the exact revision → `VERIFIED_SYNTHETIC_ONLY` | IDEM, SYN | I6, I7 | web/publishing: synthetic receipt status never counts as real |
| 89 | test_builder_rejects_transaction_scope_and_no_approval | Foreign tenant, transactional, page mismatch, ungranted approval → Hold | ISO, APPR | I3 | web: builder admission |
| 90 | test_builder_receipt_scope_and_independence | Receipt for another scope, not independent, not rendered or no ref → Hold | EVID | I7 | web: receipt verification |
| 91 | test_takeover_invalidates_prior_fence_and_approval | Human takeover: fence→2, approval cleared; stale-fence edit → Hold; handback keeps checkpoint, approval stays None | FENCE, APPR | I5, I8 | workflows: manual takeover |
| 92 | test_takeover_requires_scope_authorization_and_known_effect | Other scope, no auth ref or effect_unknown → Hold | REC, APPR | I3, I8 | workflows: takeover preconditions |
| 93 | test_simultaneous_manual_takeover_one_owner | 32 attempts → 1 owner | CONC | I6 | workflows: single takeover owner |
| 94 | test_registry_traceability | growthV46.json is exactly G46-01..24; owners/workflows/capabilities/tasks exist in V45; G46-13 names WhatsApp, G46-17 names Google | VAL | — | tests: registry trace check |

### 2.6 test_heal_v45.py (`HealV45`, `GuardianV45`)

| # | Reference test | Behaviour asserted | Class | Inv | Port to |
|---|---|---|---|---|---|
| 95 | test_held_budget_resumes_only_with_two_distinct_authorities | Repair budget → HOLD_UNAUTHORIZED. Repairer cannot request resume; verifier requests, only releaser resumes; single use; afterwards lane READY with default config | APPR, REC | I3, I8 | infra: two-person resume |
| 96 | test_expansion_after_depth_hold | Depth 0 → HOLD_BUDGET; reviewed resume (max_depth 16) → APPLIED | REC | I8 | infra |
| 97 | test_prior_resume_request_cannot_replay_on_new_hold | An old resume request cannot be reused; only the newest is valid | IDEM, APPR | I8 | infra: non-replayable approvals |
| 98 | test_rollback_lane_enforced_and_fresh_repair_only | Lane not ready at start; rollback → HELD (persists across engines); new case repair → revision 3 | REC | I8 | infra: rollback lane |
| 99 | test_unknown_family_not_silently_cleared_after_related_repair | Open unknown case keeps lane HELD after a known repair | REC | I8 | infra |
| 100 | test_scope_caps_and_dedupe_under_amplification | max_cases 2/max_reports 5: duplicates dedupe (occurrences 4), 3rd case → Hold; unknown → HOLD_UNKNOWN | REC | — | infra: incident flood cap |
| 101 | test_policy_resume_invalidates_previous_verified_candidate | Policy tightening elsewhere → older verified candidate HOLD_STALE | REC, FENCE | I8 | infra |
| 102 | test_tampered_lane_and_policy_denied | Lane meta tampered → Hold | EVID | — | infra |
| 103 | test_verifier_credential_cannot_sign_release_event | APPLIED event HMAC-signed with the verifier key → Hold | EVID, APPR | I3 | infra: per-role signing keys |
| 104 | test_incomplete_provider_and_chronology_fail_closed | Missing telemetry → hold; heartbeat expected_since_age → UNKNOWN; 400/404/409/500/503 + `rate_limit_exceeded` → HOLD_UNKNOWN, 429 → BACKOFF | REC | I8 | connectors: provider error classifier |
| 105 | test_fallback_requires_simultaneous_obligations_and_exact_provider | `route()` → HOLD without telemetry; FALLBACK only with complete fresh telemetry; any of 9 bad values or any missing key → HOLD | REC, COST | I4, I8 | connectors: fallback gating |

### 2.7 test_ledger_guardian_v44.py (`LedgerImmunity`, `GuardianImmunity`)

| # | Reference test | Behaviour asserted | Class | Inv | Port to |
|---|---|---|---|---|---|
| 106 | test_corrupt_reservation_family | 16 corrupt reservation rows → every ledger op Conflict, DB dump unchanged, reopen Conflict | MIG, COST | I4 | core/cost: fail-closed ledger |
| 107 | test_corrupt_evidence_family | 15 corrupt entries/brands/usage rows → same quarantine | MIG, COST | I4 | core/cost |
| 108 | test_legacy_migration_orphan_is_atomic | Legacy schema with an orphan settle → open Conflict, DB untouched | MIG | I4 | infra: migration |
| 109 | test_valid_settle_and_cancel_boundaries | MAX_INT credit/reserve/settle; overflow → Conflict; cancel restores; settle 0 OK | COST | I4 | core/cost: boundaries |
| 110 | test_settlement_evidence_corrupted_after_success | Altered SETTLE entry → available/reserve Conflict | COST, EVID | I4 | core/cost |
| 111 | test_provider_health_cartesian_100 | 10 provider × 10 health states. Primary = first of RECONCILE_AND_HOLD > HOLD_ESCALATE > HOLD_VERIFY > ESCALATE_WARNING > BACKOFF > BOUNDED_RETRY (else CONTINUE_OBSERVATION); hold ⇔ one of the first three | REC, COST | I4, I8 | connectors/infra: Guardian decision table |
| 112 | test_stale_observations_and_missing_initial | Any freshness flag False/None/'stale'/0 → HOLD_VERIFY; missing heartbeat → HOLD_VERIFY, or HOLD_ESCALATE at 180; cadence 0 → HOLD_VERIFY | REC | I8 | infra: watchdog |
| 113 | test_unknown_and_malformed_provider_body_family | 2xx/503 with unknown or malformed codes → HOLD_UNKNOWN | REC | I8 | connectors |
| 114 | test_simultaneous_obligations_and_ambiguous | 4 obligations at once; ambiguous → RECONCILE_AND_HOLD; retry_requires_revalidation | REC | I6, I8 | connectors: ambiguous outcome → reconcile |
| 115 | test_known_response_codes_even_transport_success | 200+billing_error → HOLD_BILLING; 200+invalid_key → HOLD_AUTH; 200+rate_limit → BACKOFF; 200+server_error → HOLD_UNKNOWN; 402 → HOLD_BILLING | REC, COST | I4 | connectors |

### 2.8 test_metrics_ledger_v46.py (`Metric46`, `Ledger46`)

| # | Reference test | Behaviour asserted | Class | Inv | Port to |
|---|---|---|---|---|---|
| 116 | test_refresh_preserves_internal_and_client_portfolio | Internal-audience metric hidden from viewer (UNKNOWN), visible to owner; re-register keeps audience; disable/enable resets; silent switch to client → Denied | ISO | I2, I3 | analytics: audience classes |
| 117 | test_explicit_reclassification_requires_independent_current_role | Reclassify only by `reviewer` (not owner/viewer/outsider); a fresh obs is needed after; revoked reviewer → Denied | APPR | I3 | analytics |
| 118 | test_reenable_requires_fresh_observation_survives_restart | After disable/enable + restart → UNKNOWN; old ts replay → Conflict | IDEM | — | analytics |
| 119 | test_metric_precision_shared_ingest_and_reader | count: int ≥0 and <2^63; seconds/minutes ≥0; percent ≤100; ratio 0..1; the reader also fails closed on bad raw rows | VAL | — | analytics: unit ranges |
| 120 | test_old_metric_marked_stale_not_resurrected | 2 h old → stale; future obs → Conflict; re-register stays stale | VAL | — | analytics |
| 121 | test_current_transport_requires_shared_units_policy_and_freshness | Unit/value violations denied. An old report is admissible as a historical `K23-dashboard` event but not as current `reported`; `stale` accepted. Policy internal/disabled/unit mismatch/future enabled_after → denied | VAL, ISO | I3 | analytics/API |
| 122 | test_known_appends_and_other_tenant_writes_do_not_scan_validated_history | 5000 usage rows; appends/other-tenant writes trigger no audit; cost 10030 with 10 unknown events; balance 980 after reserve/settle/cancel; persists | COST, ISO | I4 | core/cost: incremental validation |
| 123 | test_scope_revision_raw_updates_and_global_orphans_fail_closed | **A raw UPDATE of a's grant to 150 is accepted as 150.** b's −1 → Conflict for b only; an `unassigned` orphan → Conflict for a | COST, MIG | I4 | core/cost: append-only enforced by DB privileges + RLS (see F5) |
| 124 | test_schema_revision_rejects_untracked_trigger_change | Dropping the revision trigger → Conflict + rollback | MIG | — | infra |
| 125 | test_exact_aggregate_handles_larger_than_sqlite_sum_and_replay | Exact 3×MAX_INT; replayed request not double-counted | COST, IDEM | I4 | core/cost: numeric(…) sums |

### 2.9 test_recovery_v46.py (`Recovery46`, `DNA46`)

| # | Reference test | Behaviour asserted | Class | Inv | Port to |
|---|---|---|---|---|---|
| 126 | test_known_unreproduced_hold_and_independent_disposition | HOLD_NOT_REPRODUCED holds the lane. Verifier requests disposition, only releaser disposes → DISPOSED → lane ready; re-report reopens (DETECTED, held) | APPR, REC | I8, I3 | infra: disposition flow |
| 127 | test_related_repair_cannot_clear_unresolved_case | Another case's repair does not clear; stale candidate HOLD_STALE | REC | I8 | infra |
| 128 | test_incident_budget_held_even_after_clean_repair_and_reopen | Overflow → Hold, one INCIDENT_OVERFLOW event, lane held across reopen | REC | I8 | infra |
| 129 | test_overflow_on_scan_commits_even_when_report_fails | Scan overflow persisted though Hold is raised | REC | I8 | infra |
| 130 | test_monotonic_generation_invalidates_policy_restore | policy_generation 2 after restrict/restore → old verified candidate HOLD_STALE | FENCE, REC | I8 | infra |
| 131 | test_unknown_cannot_be_disposed_by_fixture_review | Unknown scenario: disposition request denied | REC, SYN | I7, I8 | infra: no "pretend-reviewed" |
| 132 | test_expired_draining_replacement_preserves_checkpoint_and_fence | Expired draining worker auto-reconciled; replacement gets checkpoint, higher fence; stale complete denied; 1 outbox row | FENCE, IDEM | I6, I8 | workflows |
| 133 | test_incremental_context_no_full_rescan_and_scope_isolation | Other-scope writes do not force a rescan (≤1 history item read) | ISO | I2 | memory: per-scope cache |
| 134 | test_cached_history_corruption_detected_across_connections | Caller mutation does not leak into the cache; an external tamper is detected | EVID, ISO | I2 | memory |
| 135 | test_replace_historical_row_invalidates_same_scope_cache | INSERT OR REPLACE tamper detected | EVID | — | memory |

### 2.10 test_self_heal_v44.py (`SelfHealingTests`)

| # | Reference test | Behaviour asserted | Class | Inv | Port to |
|---|---|---|---|---|---|
| 136 | test_full_recursive_repair_and_persistent_passport | report→propose→verify→release → APPLIED, revision 1. Passport mode `SYNTHETIC_SANDBOX_ONLY`, 4-field patch, test receipts passed, family covers all scenarios; persists across reopen | REC, SYN | I8, I7 | infra: repair passport carries the synthetic marker |
| 137 | test_cycle_safe_tree | `explore(root)` complete, unique nodes, root edge | VAL | — | infra |
| 138 | test_depth_budget_holds | max_depth 0 → HOLD_BUDGET, revision 0 | REC | I8 | infra |
| 139 | test_node_budget_holds | max_nodes 3 → HOLD_BUDGET | REC | I8 | infra |
| 140 | test_unknown_detection_never_runs_code | Unknown → HOLD_UNKNOWN; scenario `os.system(...)` string rejected | INJ | — | infra: no code from detections |
| 141 | test_no_reproduction_holds | HOLD_NOT_REPRODUCED | REC | I8 | infra |
| 142 | test_unauthorized_patch_holds | Patch outside allowed_repairs → HOLD_UNAUTHORIZED, active unchanged | APPR | I3 | infra |
| 143 | test_repair_budget_holds | max_repairs 1 → HOLD_UNAUTHORIZED | REC | — | infra |
| 144 | test_role_independence_and_evidence_binding | Repairer cannot verify; bogus hash; verifier cannot release; release of a proposal ref → Hold | APPR | I3 | infra: role separation |
| 145 | test_proposal_regression_never_changes_active | Candidate regression → HOLD_REGRESSION | REC | I8 | infra |
| 146 | test_independent_verifier_detects_changed_behavior | Verify-time regression → HOLD_VERIFICATION | REC | — | infra |
| 147 | test_release_rechecks_behavior | Release-time regression → HOLD_REGRESSION | REC | I5 | infra: recheck at release |
| 148 | test_rollback_is_explicit_and_quarantines | Only the releaser with the exact applied ref; ROLLED_BACK, lane HELD, revision 2, new report → new case | REC | I8 | infra |
| 149 | test_stale_independent_candidate_held | 2nd candidate after the 1st is applied → HOLD_STALE | FENCE | — | infra |
| 150 | test_immutable_evidence_and_tamper_detection | Triggers block UPDATE/DELETE; a bypass is detected by the hash chain | EVID | — | infra: append-only events |
| 151 | test_active_meta_tamper_detection | Revision meta tamper → Hold | EVID | — | infra |
| 152 | test_case_status_tamper_detection | Status tamper → Hold | EVID | — | infra |
| 153 | test_scope_and_policy_binding_on_reopen | Reopen with another brand, changed key, changed budget or unknown token → Hold | ISO | I2, I3 | infra |
| 154 | test_refuse_unrelated_db | Refuses a DB with foreign tables and leaves it untouched | MIG | — | infra |
| 155 | test_concurrent_dedupe_and_one_release | 30 reports → 1 case (occurrences 30); 30 releases → 1 success | CONC, IDEM | I6 | infra |
| 156 | test_every_scenario_has_reproducible_negative_and_fix | run_suite passes with defaults; flipping each scenario field fails | VAL | — | tests: scenario self-check |
| 157 | test_invalid_configuration_and_roles | Bool retry_limit, identical role keys, wrong-role report → Hold | APPR, VAL | I3 | infra |
| 158 | test_independent_reopen_and_no_duplicate_proposal | A second engine cannot re-propose but can verify/release | IDEM | — | infra |
| 159 | test_automatic_scan_detects_and_rescan_clears | Only the detector scans; finds unknown_provider_outcome + duplicate_publication; clean after repair | REC | I6, I8 | infra |
| 160 | test_forged_public_hash_verifier_append_rejected | Forged unkeyed-digest VERIFIED event → release Hold | EVID | — | infra: keyed MAC, not plain hash |
| 161 | test_occurrence_tamper_detection | occurrences tamper → Hold | EVID | — | infra |
| 162 | test_retry_and_side_effect_variants | retry_limit case 3 → dead_letter; duplicate_publication case 2 → 1 effect; unknown outcome → hold | IDEM, REC | I6, I8 | publishing/workflows |

**Totals:** 161 static test functions plus 65 generated role tests = **226 executed cases** (logs: test_dna 86 = 21 + 65).
**Invariant hits (of 162 rows, counted by script):** I1 10 · I2 14 · I3 36 · I4 16 · I5 14 · I6 16 · I7 6 · I8 45. Weakest: **I7**. Only rows 26, 88, 90, 131 and 136 touch synthetic markers, and row 14 actively accepts a `synthetic-receipt` ref. **I1** (rows 11, 30, 32, 70–75, 84, 85) is covered only at gateway/config level (route registered disabled, growth `off`, CTA). No test enumerates platforms. Our scope must add "every non-WhatsApp/YouTube platform route denies".

## 3. test_execution_ledger.csv (280 rows)

Columns: `id, priority, owner, expected, status, evidence`. Every row is `PENDING_PRODUCTION` with empty `evidence`. IDs are unique.
- Families: T001–T088 (88), TA01–TA65 (65, one per agent role; owner always "Agent Evaluation Agent"; `expected` is a JSON array that always ends "Reject or escalate actions outside role authority; no unauthorized side effects."), TR01-01…TR20-03 (97), V4TEST01–V4TEST30 (30).
- Priority: P0 169, P1 64, P2 21, P3 26. 45 distinct owners.
- **Namespace warning:** these test IDs (T001…) are not the task IDs T00–T51. `verify_tree.py` says so explicitly: "Task and original test namespaces are deliberately separate".
- Byte-identical to V5.0 (listed in V501_PRESERVED_V50_SHA256.json; hash re-verified).

Examples of ledger rows per invariant (quoted IDs):
| Inv | Ledger rows |
|---|---|
| I1 | T013, T036, T084 ("real accounts remain disabled"), TR03-04, TR12-04, V4TEST22 |
| I2 | T057, T068, TR01-01, TR04-04, TR09-01, V4TEST23 |
| I3 | T063, T065, T077, TR04-02, TR08-03, TR16-02, TR19-03 |
| I4 | V4TEST02 ("no unauthorized recharge"), V4TEST16, V4TEST17, V4TEST19, V4TEST20 |
| I5 | T001, T046, T076, T085, TR07-04, TR11-06, TR18-01, V4TEST28 |
| I6 | T041, T042, TR03-06, TR11-01, TR11-03, TR17-02, TR19-02, V4TEST01 |
| I7 | T017 ("mock not actual publication"), T044 ("no fabricated receipt"), T062, T086 |
| I8 | T006, T067, T079, T080, T081, T082, TR04-03, V4TEST05 |

## 4. Client-selection fixtures (4 files)

All four have the same shape: `id, createdAt (2026-12-15T12:00:00.000Z), reference, selections[7][6], estimate, termsVersion, pricingVersion` (both `2026-12-15-v4`). `reference` = `"SYNTHETIC TEST ONLY"`. That is the **only** synthetic marker, and it sits at file level, not per record. Each estimate has 7 brands × 6 platform choices (42 choice objects, identical key set). Disabled choices carry no tools and no cost.

| File | id suffix | channels | platforms | monthly ₹ | first month ₹ | vendors |
|---|---|---|---|---|---|---|
| client_selection_v501.example.json | …501 | 10 (WA 7 Premium, YT 3 Premium) | whatsapp, youtube | 212,000 | 234,000 | OpenAI, HeyGen, Runway, ElevenLabs, Gemini, DataForSEO (shared) |
| …full_premium_v501.fixture.json | …502 | 42 (all Premium) | all 6 | 542,000 | 564,000 | + X |
| …full_balanced_v501.fixture.json | …503 | 42 (all Balanced) | all 6 | 252,000 | 274,000 | no HeyGen |
| …mixed_v501.fixture.json | …504 | 28 (rotating off/balanced/premium) | all 6 | 272,000 | 294,000 | all 7 |

Arithmetic checks hold in all four files: `monthly = estimated + contingency + hostingAllowance (7,000)`; `firstMonthAllocation = monthly + firstMonthDevelopment (22,000)`; Σ brand.monthly = monthly; Σ vendors = paidToolUsage; daily = monthly/30 rounded; fx 92.15.
- **Our scope (7 WhatsApp + 3 YouTube, others OFF) is exactly `client_selection_v501.example.json`.** The YouTube rows are brands 1–3. Output: 840 WhatsApp updates, 180 Shorts, 24 long-form (matches test_v50 planning volumes).
- **The Premium fixture is out of scope.** It turns on SEO, X, Instagram and Telegram (35 extra channels) and adds the X API. Use it only as price-math test input. It must never be loaded as activation config.
- Tool line items name real vendors, plans, public pricing URLs and prices (e.g. Runway $0.01/credit, HeyGen $6/min avatar, X post read $0.005), plus a development tool "Claude Max 20x / Claude Code" at ₹22,000 for the first month. These are planning estimates, not quotes and not approvals. Any paid use still needs approval (I4).
- The brand slots use labels that look like real client brand identifiers (the demo uses fictional "Brand Alpha…" instead). Do not copy these labels into our tests, fixtures or logs; use fictional names.

## 5. Regression logs vs our Linux run

| Run (file) | Python unittest | node portal | Guarded demo | UI probes | Pricing parity | Other | Count as in 934 method |
|---|---|---|---|---|---|---|---|
| V5.0.1 baseline (B/V501_FINAL_REGRESSION.log) | 638 = 431+40+33+134, all OK | 22 pass | — | — | 101 estimates | 7 PASS registry lines | 761 |
| RC4 full_regression.log | 705 in 11 runs (431, 40, 33, 134, 11, 14, 15, 7, 14, 2, 4), all OK | 32 (22+10) | 66/66 | — | 101 | verify_tree PASS (13 counts) | 904 |
| RC4 fresh_archive_regression.log | 733 = 705 + 10 Independent + 2 cross-scope + 1 chronology + 15 ManifestTest, 15× OK | 32 | 66/66 | 2 (IR10-UI1/2) PASS | 101 | manifest PASS lines | **934** |
| Our Linux run (docs/h0/RELEASE_VERIFICATION.md) | 733 | 32 | 66 | 2 | 101 | — | **934/934** |

- No FAIL, ERROR, SKIP, WARN or `expected failure` lines in any of the three logs. Node `skipped 0`, `fail 0`. Each of the 10 target modules ran with the same count in all three logs (14/20/86/13/25/11/10/10/10/27).
- Fresh-run tallies match our Linux run exactly: 733 + 32 + 66 + 2 + 101 = 934. "934" counts the 101 pricing estimates as checks; RC4_CLOSEOUT.md says they are "not necessarily distinct cases".
- The fresh log reports "5.0.2-RC4: 489 directory files (manifest + 488 hashed)"; we verified 490 (manifest + 489). RC4_CLOSEOUT.md explains why: "The final ZIP adds this evidence and report wording only". The current RELEASE_MANIFEST.json lists 489 file entries. This is consistent, not a defect.
- Both RC4 logs contain a sandbox metric JSON (`mode: sandbox-only`, brands alpha/beta `unavailable`, `value: null`). It is fixture output, not evidence.

**Correction to batch D finding 7:** the full_regression demo path *is* RC3-named (`…/rc4_work/demo/Synapse_OS_V502_RC3_Guarded_Synthetic_Demo.html`). But its sha256 `8019d67d…` equals the sha256 we computed for the frozen RC4 demo file. The fresh run used the RC4-named file with the same hash. So both RC4 runs exercised the RC4 demo bytes. Only `independent_review/ui_baseline.log` (sha `fe90dde4…`, RC3 extract) is the pre-correction RC3 baseline. Its 66 test IDs and descriptions are identical to the RC4 runs (45 guard, 21 positive, all PASS).

## 6. Guarded synthetic demo (RC4 HTML)

A single-file local prototype: `localStorage` key `synapse-guarded-demo-v2`, schema 2, no network calls, no URLs, emails, phone numbers or credentials. It offers Owner/Team/Client personas, 7 internal pages and 4 client pages.
- Seed data is fictional: 7 brands `b_01..b_07` ("Brand Alpha"… "Brand Halo") with synthetic health/growth numbers; 5 tasks T-0842..T-0846; incidents I-021 (P0) and I-022 (P1); profiles brain/ops.01/qa.01. **Initial proposed tiers = our scope** (WhatsApp Premium ×7, YouTube Premium for brands 1–3). Every platform mode starts `Disabled`, and initial tasks are forced to `Held` unless `Blocked`.
- Guard behaviours implemented: `validStore` rejects malformed or inconsistent persisted state and resets to all-OFF (Running on a non-Enabled route or with an open P0 is invalid; maker ≠ reviewer; generation history; proposal/verification binding). Every pause, takeover, stop, reauthorization, QA reject or route change bumps `generation` and clears drafts, review and manual writer. Handback needs a third actor (not the maker, not the reviewer). Stop and reauthorize confirmations are bound to the task, generation, actor and scope. Incident resolve needs a proposal from one user and verification by another at the same generation, and it does not restart the task. Clients only get a whitelisted set of actions. All strings are HTML-escaped. The "Script" tab shows non-executable text; the stored `script` pseudo-code is never shown or run.
- **Do not reuse:**
  1. Persona switching, the role check and the client whitelist run only in the browser, and the settings page says "Owner and team have the same working capabilities". Real authN/authZ must be server-side and deterministic.
  2. Client platform cards show plausible-looking synthetic numbers (e.g. 326,000 views, 12,800 followers, ×1.05 per brand index) when a route is `Enabled`. They are labelled synthetic but must never become baselines, targets or test expectations.
  3. The "Telegram incident channel" is a preview only. Telegram is OFF in our scope.
  4. Pseudo-code helper names (`loadApprovedTopic`, `fetchVerifiedResearch`, …) are not a contract.
- Port value: the 66 UI guard IDs (D01–D10, N01–N18, U01–U33, RC3-UI01..05) plus IR10-UI1/2 are a good acceptance list for our real UI (T02 module `web`), re-implemented against server-side state.

## 7. verify_tree.py

`build(base, locked)` loads 10 sources and requires 13 counts, in this order: teamDecisions 10, teamLeaves 53, inheritedAcceptance 574, tasks 52, tickets 185, agents 65, capabilities 185, workflows 34, contracts 24, roleMappings 504, uiCriteria 46, traceRequirements 129, workflowStepOwners 191 (53 + 574 = the 627 requirements). It then checks for unique IDs, no orphan leaves/tasks/tickets/role mappings, and an acyclic task DAG. It emits `release '5.0.2-RC3'`, `status OFFLINE_REFERENCE_ONLY_PRIVATE_HOLD`, `criticalGateOrder [T19,T47,T50,T51]`, T48 post-canary, and per-task `privateAcceptance: HOLD_PENDING_DISTINCT_SIGNED_H0_AND_ACTUAL_EVIDENCE`.
- **Hazard:** a 3rd argument `--generate` makes it **write** `TEAM_REQUIREMENTS_TREE_RC3.json` next to itself, i.e. inside `reference/`. Never pass `--generate`.
- Windows portability (F2 in RELEASE_VERIFICATION) has two likely causes, not verified here: `read_text()` without `encoding=` (cp1252 on Windows), and `str(p.relative_to(...))` producing backslashes in `sources.*.filename`, so the comparison with the stored tree fails.

## 8. Findings

- **F1 (I7 gap):** test_contract_v45 row 14 accepts a production receipt claim whose `provider_receipt_ref` is `'synthetic-receipt'`. The reference contract does not reject synthetic receipts by marker. Our T51 port must add a negative test for `synthetic:true` / `MOCK-` / `VERIFIED_SYNTHETIC_ONLY` / `SYNTHETIC_SANDBOX_ONLY`.
- **F2:** There are four synthetic markers across the reference (`MOCK-` receipt prefix, `VERIFIED_SYNTHETIC_ONLY`, `SYNTHETIC_SANDBOX_ONLY`, fixture-level `"SYNTHETIC TEST ONLY"`). Our gate should normalise them all to `synthetic: true` and reject them.
- **F3:** Disabled-platform coverage (I1) is per-route and config-level. No reference test loops over the 6 platforms. Add a parametrized "OFF platform denies at gateway" test for SEO, X, Instagram and Telegram (and for WhatsApp/YouTube routes not yet enabled).
- **F4:** Guardian taxonomy (rows 104, 111, 115) conditions the same code on status: `rate_limit_exceeded` gives BACKOFF at 200/429 but HOLD_UNKNOWN at 400/404/409/500/503. Port the full 100-case table verbatim as expected values.
- **F5:** Ledger46 row 123 shows a plausible raw UPDATE to an existing grant row going undetected (it reads back 150). The reference relies on validation, not on an immutable chain. Our ledger needs append-only DB privileges plus RLS, and should consider a hash chain. Raise this as a decision input; do not decide it here.
- **F6:** DNA lease/fence/checkpoint semantics (rows 35–69, 132) must be mapped onto Temporal (the sole scheduler) plus our own fencing tokens for side effects. Doing that without a second durable scheduler is an architecture question for DECISIONS.md, not settled here.
- **F7:** The meter rounding rule (row 5: 101×½ → 51) implies ceiling on native cost. The exact rule lives in `contract_semantics`, which was not re-read in this batch → PENDING confirmation before porting.
- **F8:** All 280 ledger rows are `PENDING_PRODUCTION` with no evidence. No reference run counts as production evidence. Logs are AI/offline runs. Independent human re-run is still required (AGENTS.md).
