# Batch D — Gates, evidence and reference test suites (5.0.2-RC4)

Read-only analysis of the frozen reference. REF = `reference/frozen_rc4/`. B = REF + `RC3_LOCKED_HANDOFF/RC2_LOCKED_HANDOFF/V501_LOCKED_BASELINE/`.
Nothing under `reference/` was modified or executed. Every ID below is quoted from the source. Where the source says nothing, the value is `PENDING`/`HELD`.

## Coverage

Depth: FULL = whole file read; FULL(parsed) = every entry processed by a read-only parser, not read by eye; PARTIAL = structure, names and summaries only (the reason is given).

| path (relative to REF) | depth | purpose |
|---|---|---|
| RC3_LOCKED_HANDOFF/RC3_CORRECTIVE_OVERLAY/requirements/RC3_CLOSURE_CONTRACT.md | FULL | The RC3 "exact closure contract — no private activation". Gives the evidence-record keys and the commercial, analytics, intelligence/release, optimization, studio/UI and distribution invariants. |
| …/requirements/RC3_OPEN_GATES.json | FULL | Release 5.0.2-RC3, state HOLD. Lists 14 blockers and 9 IR review findings (IR-01..IR-09). |
| …/requirements/TEAM_HANDOFF_MESSAGE.txt | FULL | Team instruction: RC3 is a review package and not a GO. Tells the team to reproduce the suite, challenge the IR findings and fill named H0 assignments. |
| …/requirements/TEAM_REQUIREMENTS_TREE_RC3.md | FULL | Human index: 10 decisions (Q01–Q10), 53 leaves (QA501-Qxx-yy), 52 tasks T00–T51 with owner, predecessors, deliverable, acceptance and fallback. |
| RC4_CORRECTIVE_OVERLAY/requirements/RC4_CLOSURE_ADDENDUM.md | FULL | The 7 IR10 invariants (A–G) and the actual evidence each still needs. |
| RC4_CORRECTIVE_OVERLAY/requirements/RC4_GATE_STATUS.json | FULL | Authoritative RC4 state. Gates G1–G5, the 14 original blockers, IR-01..09 history and the rc4_findings dispositions. |
| RC4_CORRECTIVE_OVERLAY/requirements/RC4_REQUIREMENTS_INDEX.md | FULL | Points to the locked RC3 tree. Restates the counts and that they are "traceability counts, not 627 completed implementation acceptances". |
| RC4_CORRECTIVE_OVERLAY/PATCH_MANIFEST_RC4.json | FULL(parsed) | Keys: `release`, `candidate_inventory` (302), `rc3_candidate_inventory` (302), `replacement_files` (2), `new_files` ({}). Both inventories were diffed programmatically. |
| RC4_CORRECTIVE_OVERLAY/independent_review/RC3_REVIEW.md | FULL | AI adversarial review of RC3. Defines findings IR10-A..G and the reproduction commands. |
| …/independent_review/RC4_INDEPENDENT_FINAL_DISPOSITION.md | FULL | "PASS — 15/15 independent offline checks; 7/7 … closed in tested scope". Explicitly a distinct AI reviewer, not a named human. |
| …/independent_review/attempt_chronology.py | FULL | Probe for IR10-G (usage must not predate the explicit attempt start). |
| …/independent_review/attempt_chronology.log | FULL | RC4 draft run: FAIL ("Hold not raised"; result METERED_SYNTHETIC_ONLY). |
| …/independent_review/attempt_chronology_final.log | FULL | Final run: 1/1 OK. |
| …/independent_review/credential_pattern_scan.py | FULL | Heuristic secret scanner. Prints categories only, never token text. |
| …/independent_review/credential_pattern_scan.log | FULL | RC3 extract: 1174 text-like files scanned. Matches are fixture emails plus one url_auth hit in test_hardening_v48.py. |
| …/independent_review/credential_pattern_scan_rc4_candidate.log | FULL | RC4 candidate: 1009 files. Same fixture-only matches. |
| …/independent_review/cross_scope.py | FULL | Probes for IR10-F: unrelated revoke sweep, and grant revocation cascade. |
| …/independent_review/cross_scope.log | FULL | Draft run: FAIL ('RECALL_REQUIRED' != 'VERIFIED'). |
| …/independent_review/cross_scope_final.log | FULL | Final run: 2/2 OK. |
| …/independent_review/probes.py | FULL | 8 probes against RC3. |
| …/independent_review/probes.log | FULL | RC3 run: 4 FAIL (IR10-A, B, C, E) and 4 ok. |
| …/independent_review/rc4_retest.py | FULL | 10 probes against the RC4 candidate (the 8 above plus persisted_generic_reset and legacy_alias_restricted). |
| …/independent_review/rc4_retest.log | FULL | First RC4 draft: 9 tests run, 1 FAIL (migrated_receipt_expiry). |
| …/independent_review/rc4_retest_interim_2.log | FULL | Second draft: 10 tests run, 1 FAIL (migrated_receipt_expiry). |
| …/independent_review/rc4_retest_final.log | FULL | Final run: 10/10 OK. |
| …/independent_review/rc4_retested_target_sha256.txt | FULL | SHA-256 of the 5 tested targets: metrics_v501.py, intelligence_v501.py, release_v501.py, api_v502.py and the demo HTML. |
| …/independent_review/rc4_candidate_retested_file_digests.txt | FULL(parsed) | 302 candidate SHA-256 lines. All match PATCH_MANIFEST_RC4 `candidate_inventory` exactly (checked programmatically). |
| …/independent_review/ui_probes.cjs | FULL | Node VM probes IR10-UI1 and IR10-UI2 (tampered localStorage hydration). |
| …/independent_review/ui_probes.log | FULL | RC3 demo: both FAIL. |
| …/independent_review/rc4_ui_retest_final.log | FULL | RC4 demo: both PASS ("safely reset to all routes OFF"). |
| …/independent_review/ui_baseline.log | FULL(ids/desc/results) | RC3 demo, 66 VM checks (D01–D10, N01–N18, U01–U33, RC3-UI01..05), all PASS. Scope is "VM deterministic handler/render-string tests only". |
| RC4_CORRECTIVE_OVERLAY/evidence/environment.txt | FULL | `v24.24.0` (node) and `Python 3.12.16`. |
| …/evidence/package_mutations.log | FULL | 15 ManifestTest cases, all OK. |
| …/evidence/test_release_integrity_rc3.py | FULL | Mutation tests for `verify_release.py` (make-manifest / verify-directory / verify-zip). |
| …/evidence/reviewer_inventory_check.log | FULL | 302 lines `…: OK`, no failures. |
| …/evidence/full_regression.log | PARTIAL | 1236-line regression transcript. Read for structure and suite totals only. |
| …/evidence/fresh_archive_regression.log | PARTIAL | 1315 lines: the same suites from a fresh archive, plus the independent probes and package mutations. Read for structure and diff only. |
| B/runtime/tests/test_contract_v45.py | PARTIAL | Read names and docstring only (size). Covers K-contract semantics (AccessContext / validate_contract / validate_request). |
| B/runtime/tests/test_core_v44.py | PARTIAL | Names and docstring only. Strict V4.4 engine and Publication44 chain. |
| B/runtime/tests/test_core_v45.py | FULL | Exact metric counts, authorization epochs, wallet quarantine. |
| B/runtime/tests/test_delivery_v47.py | FULL | 30 native profiles, delivery ledger, Scope47 applicability. |
| B/runtime/tests/test_dna.py | PARTIAL | Names and docstring only. Durable Agent DNA (lease, fence, checkpoint, outbox). |
| B/runtime/tests/test_dna_v45.py | PARTIAL | Names and docstring only. DNA red-team regression. |
| B/runtime/tests/test_execution_v45.py | FULL | T19→T47→T50→T51 signed evidence chronology (EvidenceStore). |
| B/runtime/tests/test_execution_v46.py | FULL | H0 discovery, historical archive, applicability inventory. |
| B/runtime/tests/test_growth_v46.py | PARTIAL | Names and docstring only. Growth, policy, CTA, builder, manual takeover. |
| B/runtime/tests/test_hardening_v48.py | FULL | V4.8 ControlPlane (QA01–QA21). |
| B/runtime/tests/test_heal_v45.py | PARTIAL | Names and docstring only. Self-heal and Guardian V4.5. |
| B/runtime/tests/test_intake_v44.py | FULL | Private intake, signed evidence family, contract semantics. |
| B/runtime/tests/test_ledger_guardian_v44.py | PARTIAL | Names and docstring only. Wallet corruption (DT03) and Guardian (DT10). |
| B/runtime/tests/test_metrics_ledger_v46.py | PARTIAL | Names and docstring only. Metric validity and ledger cache scope. |
| B/runtime/tests/test_parallel_v44.py | FULL | Shared DB with 10/20/30/65 parallel roles. |
| B/runtime/tests/test_preflight_v45.py | FULL | Resilience intake. |
| B/runtime/tests/test_recovery_v46.py | PARTIAL | Names and docstring only. Recovery46 and DNA46. |
| B/runtime/tests/test_runtime.py | FULL | Base engine: isolation, idempotency, lease, approval. |
| B/runtime/tests/test_self_heal_v44.py | PARTIAL | Names and docstring only. Recursive self-healing engine. |
| B/runtime/tests/test_v4.py | FULL | Guardian classification and Ledger basics. |
| B/runtime/tests/test_v41.py | FULL | 100 cross-connection races, meter lines, heartbeat. |
| B/runtime/tests/test_v42.py | FULL | 100 lease/receipt/approval races, fence, migration. |
| B/runtime/tests/test_v43.py | FULL | Integrity, null IDs, Guardian decisions, preflight, task readiness. |
| B/runtime/tests_v49/test_release_v49.py | FULL | V4.9 ControlPlane regressions (R49_*) on top of the V4.8 tests. |
| B/runtime/tests_v50/test_v50.py | FULL | Client config V5.0 and integrity/preservation. |
| B/runtime/tests_v501/test_authority_v501.py | FULL | Registry parity, H0 and query-acceptance evidence (HMAC). |
| B/runtime/tests_v501/test_integration_v501.py | FULL | `/v501/*` router and full release-through-metric journey. |
| B/runtime/tests_v501/test_intelligence_v501.py | FULL | Q02/Q05–Q09: intelligence, memory, claims, incidents. |
| B/runtime/tests_v501/test_metrics_v501.py | FULL | Baseline F10/F11 metrics, callbacks, meter, budget. **Replaced in the RC3/RC4 candidate** (hash differs). |
| B/runtime/tests_v501/test_receipt_v501.py | FULL | Client-studio receipt projection (client_config_v501). |
| B/runtime/tests_v501/test_release_v501.py | FULL | ReleaseControlPlaneV501 gates, H0, fencing, egress. |
| B/V501_FINAL_REGRESSION.log | PARTIAL | 728 lines. Read for headers, PASS lines and totals only. |
| B/V501_PRESERVED_V50_SHA256.json | PARTIAL | Dict of 230 filename→sha256 (preserved V5.0 bytes). Structure only; hashes not re-verified. |
| B/V501_RELEASE_PUBLIC_KEY.pem | FULL | 113-byte SubjectPublicKeyInfo. The `MCowBQYDK2Vw…` prefix is OID 1.3.101.112, i.e. an **Ed25519** public key for verifying the V5.0.1 release signature. No detached signature is present (PKG-05). |

Note: `B/runtime/tests/` holds **23** `.py` files, not 21 (all are listed above).

## Open gates and blockers

### RC4 gate status (RC4_GATE_STATUS.json)

Top-level fields: `"distribution": "HOLD"`, `"production": "HOLD"`, `"no_live_or_paid_activation": true`, `"public_update_executed": false`, `published_revision` 20, `published_baseline` "5.0.1".

| Gate | Status | Scope (quoted) |
|---|---|---|
| G1 | PASS_OFFLINE | "7/7 findings; 15/15 independent offline tests; separate AI reviewer, not named-human signoff" |
| G2 | PASS_REFERENCE_TRACEABILITY | "Exact complete 627-requirement registry and offline regression, not implementation acceptance" |
| G3 | HOLD | "Original public URL revision 20 V5.0.1; TLS certificate-chain error prevents source access; no bypass or publication" |
| G4 | HOLD_PUBLIC | "Local package checks passed; actual published ZIP/download hash/navigation and separately trusted digest/signature pending" |
| G5 | HOLD | "Existing URL accessible in desktop browser; new RC4 desktop/mobile/WhatsApp and physical Samsung Fold tests pending" |

`rc4_findings`: IR10-A, B, C, E, F and G are `PASS_REFERENCE`. IR10-D is `PASS_SYNTHETIC`.

### Original 14 blockers (identical in RC3_OPEN_GATES.json and RC4_GATE_STATUS.json; all `status: HOLD`)

| ID | Sev | Gate class | Required closure (quoted/condensed) | Owner (as written in `reference`) | rc3ReferenceStatus / evidence |
|---|---|---|---|---|---|
| LIVE-01 | P1 | HANDOFF | "Secure source access, correct wrapper, publish same site, verify revision and downloads including mobile; no TLS bypass." | Original Site release owner | PRIVATE_OR_HANDOFF_HOLD |
| PKG-05 | P1 | HANDOFF | "Verify exact ZIP using trusted separately distributed digest; authorized signature if provenance required; verify original signed release separately." | Release owner | PRIVATE_OR_HANDOFF_HOLD |
| RL03/COM-01 | P1 | SPEC_AND_IMPLEMENTATION | "Versioned cancel/settle API and schema, immutable proof, replay/dedup, cap/wallet invariants, concurrent retry and ambiguous send negative tests." | T29–T36; meter/finance owners | REFERENCE_PASS: `test_rc3_cancel_start_and_budget`. Actual start/cancel race and provider proof pending. |
| COM-02 | P1 | SPEC_AND_IMPLEMENTATION | "Exact immutable attempt ID, provider contract rate and currency, one charge, partial/negative invoice and replay tests; real proof before spend." | T29–T36; commercial/finance owners | REFERENCE_PARTIAL: `test_rc3_negative_adjustment`, immutable attempt snapshot. Actual currency/partial invoices pending. |
| RL06/RT04/RL09 | P1 | SPEC_AND_IMPLEMENTATION | "As-of projection, stale/unknown/revoked and revision ID, explicit non-additive reconciliation; verify dashboard never treats stale values as live." | T22,T33,T34,T35,T36,T44 | REFERENCE_PASS: `test_rc3_asof`, `test_rc3_native_projection` |
| RL04/05-XR02 | P1 | SPEC_AND_IMPLEMENTATION | "Separate exact negative-only authority and lawful retained lineage; deny all new identity/positive conversion; idempotent negative replay tests." | T29,T31,T33,T34,T35,T36 | REFERENCE_PASS: `test_rc3_negative_only_after_revocation` |
| RL07 | P1 | FEATURE_HOLD | "Exact experiment, arm assignment, cohort, observation/window, sample and confounding proof plus independent approval. Fake cohort must deny." | T33,T34,T35,T36 | FEATURE_HELD: "PROMOTE denied" |
| RL08 | P1 | SPEC_AND_IMPLEMENTATION | "Expiry scheduler/reconciliation, durable correction outbox and scoped authorized delivery; restart/replay/negative cross-scope tests." | T11,T15,T19,T44,T45,T46,T47 | REFERENCE_PARTIAL: `test_rc3_expiry`, `test_rc3_release_authority_expiry_before_sweep`, `test_rc3_revocation`, `manual_recall_queue`, `final_held_receipt_queue` |
| RT01-legacy-event | P2 | SPEC_AND_IMPLEMENTATION | "All consumers bind final canonical result/T51; verify held delayed receipt never promotes, durable replay/restart." | T19,T47,T50,T51 | REFERENCE_PASS: `test_rc3_canonical_receipt` |
| COV-02 | P0 | PRIVATE_ACCEPTANCE | "Integrate exact chain, negative order/scope/hash/generation proofs, signed independent native receipt." | W11,W12,W14; existing T19/T47 | PRIVATE_OR_HANDOFF_HOLD |
| COV-03 | P0 | PRIVATE_ACCEPTANCE | "Distinct authenticated maker, peer verifier, second L06 reviewer and human approver; self-review denial." | R13-02; H0 | PRIVATE_OR_HANDOFF_HOLD |
| UI-46 | P1 | IMPLEMENTATION_ACCEPTANCE | "Criteria-specific source SHA, actual role and backend proof, desktop mobile Fold WhatsApp openability, keyboard/accessibility, screenshot and acceptance tests." | T44,T45,T46; UI owner | SYNTHETIC_ONLY: "66 VM checks; real product 46 criteria pending" |
| PRIVATE-H0 | P0 | PRIVATE_ACCEPTANCE | "H0 current rights and independent roles; actual 574 applicability/53 leaves, Next/D1/Cloudflare ingress and database, typed API/adapter, workflow/failure/recovery and exact canary acceptance; no real activation before gates." | T19 → T47 → T50 → T51; T48 expansion | PRIVATE_OR_HANDOFF_HOLD |
| LIVE-LINK-COVERAGE | P2 | HANDOFF | "Individually verify relevant original endpoints, archived hashes when authentic expected values exist; document externally controlled failure; actual device." | Original Site release owner | PRIVATE_OR_HANDOFF_HOLD |

The `reference` column holds task lists or role labels, not named people. Named owners are therefore `PENDING` (H0).

### Historical review findings IR-01..IR-09

All carry `referenceStatus: REFERENCE_CORRECTED_PENDING_INDEPENDENT_REVIEW` and `privateStatus: HOLD`.

| ID | Sev | Correction | Evidence | Private gate |
|---|---|---|---|---|
| IR-01 | P0 | Incident reset recalls the exact intent and denies a positive callback | test_rc3_incident | RL08 |
| IR-02 | P1 | Explicit rights revocation and expiry current delivery guard | test_rc3_revocation; test_rc3_release_authority_expiry_before_sweep | RL08 |
| IR-03 | P1 | Mapped work relation, exact capability and immutable attempt | test_rc3_unmapped_work | COM-02 |
| IR-04 | P1 | Cross-page and post-verification case collision quarantine | portal-commercial-rc3.test.mjs cases 9–10 | PRIVATE-H0 |
| IR-05 | P1 | Escaped evidence and validated last-good persistence | RC3-UI01/04/05 | UI-46 |
| IR-06 | P1 | Manual-only full progression and stop reauthorization | RC3-UI02/03 | UI-46 |
| IR-07 | P1 | QA harness failure or count drift exits nonzero | UI harness mutation test | UI-46 |
| IR-08 | P2 | Package-local demo instructions | demo/README.md | LIVE-01 |
| IR-09 | P1 | Acceptance-aware as-of and stale projection | test_rc3_asof | RL06/RT04/RL09 |

RC3_OPEN_GATES has `"independentReReviewPending": true`.

### Owner roles and acceptance leaves for the gate tasks (TEAM_REQUIREMENTS_TREE_RC3.md)

| Task | Owner | Leaves | Independent verifier |
|---|---|---|---|
| T19 | A44 | QA501-Q01-03, QA501-Q09-03 | L06_SECOND_INDEPENDENT_REVIEWER |
| T47 | A44 | QA501-Q01-04, QA501-Q09-05 | L06_SECOND_INDEPENDENT_REVIEWER |
| T50 | A44 | QA501-Q01-05, QA501-Q09-06 | L06_SECOND_INDEPENDENT_REVIEWER |
| T51 | A44 | QA501-Q01-06, QA501-Q09-07 | L06_SECOND_INDEPENDENT_REVIEWER |

All 53 leaves say "**Actual evidence:** pending private". Every leaf has `productionState` "PENDING_PRIVATE_EVIDENCE" (asserted in test_authority_v501).

## The seven RC4 corrected defects

All seven are **mandatory regression cases** for the real implementation. They were found by an AI reviewer (RC3_REVIEW.md) and closed in RC4 with synthetic fixtures only. Every one still needs the "remaining actual evidence" from RC4_CLOSURE_ADDENDUM.

### IR10-A (P0): a generic incident reset revived authorization

- **Defect.** "V501 generic incident_hold/reset accepted positive callback after reset even though reset result states new approval required; old verified intent/intel asset remained current and outbox empty."
- **Root cause.** A generic scope incident hold/reset only blocked new dispatch (see test_release_v501 `test_incident_blocks_already_approved`). It did not atomically move already-verified effects into correction/recall, and it did not gate positive callbacks on fresh approval. Persisted pre-RC4 reset history carried no recall obligation at all.
- **Required invariant.** "Generic scope incident hold/reset cannot reopen a previously authorized verified delivery or accept a stale positive callback; exact receipt retained, correction hold/recall obligation idempotent; migrated persisted history fails closed before reconciliation."
- **Expected state after hold + reset:**
  - reset returns `RESET_OFFLINE_NEW_APPROVAL_REQUIRED`;
  - intent goes to `CORRECTION_HOLD`;
  - the intel asset goes to `RECALL_REQUIRED`;
  - exactly one correction-queue row exists with reason `generic_scope_incident_hold` and state `RECONCILIATION_REQUIRED`;
  - a click callback raises Hold.
- **Legacy history.** Before the sweep, the intent stays `VERIFIED_SYNTHETIC_ONLY`, the queue is empty and the click is still denied. `reconcile_intel_expiry` then returns `{'state':'RECONCILED_OFFLINE','recalled':['delivery'],'external_effect':False}` and creates one queue row.
- **Proving tests.** `rc4_retest.py::independent_generic_incident_reset` and `::independent_persisted_generic_reset`. Supporting: `test_rc3_incident`.
- **Still needed.** "Scheduler, actual native recall/correction receipt and role proof."

### IR10-B (P1): a revoked reservation proof did not block attempt-start

- **Defect.** "Revoked reservation proof did not block a later unstarted attempt-start." The RC3 run returned `ATTEMPT_STARTED_OFFLINE`.
- **Root cause.** At start, only the existence of a start proof was checked. The original pinned reservation proof and the immutable snapshot were not re-validated.
- **Required invariant.** "Before an explicit attempt starts, its exact pinned reservation authorization and immutable scope/config snapshot must still be valid. Revocation must deny start; no new provider send."
- **Proving test.** `probes.py` / `rc4_retest.py::independent_reservation_authority_revoked`: invalidate `b['proof_ref']`, then `attempt-start` must raise Hold.
- **Still needed.** "Concurrent real adapter and provider proof."

### IR10-C (P1): numeric aliases created duplicate native series

- **Defect.** "Native series IDs differ between mathematically identical 950/990 vs 950.0/990.0 timestamps; both accepted revision 1 and reported two rows."
- **Root cause.** The series identity was a digest over the raw JSON values, so int and float spellings of the same number hashed differently.
- **Required invariant.** "Numeric equivalent native time-window boundaries share the same canonical series; only increasing revision accepted. Legacy noncanonical persisted aliases restricted/null and cannot be rebound until reviewed migration."
- **Proving tests** (`rc4_retest.py`):
  - `independent_native_number_series`:
    - binding the alias series at rev 1 fails with Hold;
    - the normalized series at rev 1 fails with Hold;
    - the normalized series at rev 2 returns `NATIVE_REVISION_BOUND_OFFLINE`;
    - the projection returns exactly 1 row (value 6, revision 2).
  - `independent_legacy_alias_restricted`:
    - a persisted alias row projects `availability:'restricted'`, `value: None`;
    - rebinding raises Hold.
  - `independent_revoked_native_revision`: a revoked revision proof projects `restricted`.
- **Still needed.** "Live native API revisions and migration plan."

### IR10-D (P2, synthetic UI): tampered browser state hydrated

- **Defect.** Local stored state accepted an orphan `Completed` status at a pre-final step. It also accepted bogus accepted creator/date/generation without matching output.
- **Required invariant.** "Synthetic UI hydration requires a contiguous step sequence, accepted lineage with distinct actors/maker/generation and time, valid final completion. Tampered state fails safe, routes OFF."
- **Proving tests.** `ui_probes.cjs` IR10-UI1 and IR10-UI2. The final log shows "Saved demo data was invalid and safely reset to all routes OFF. Held".
- **Still needed.** "Full authenticated 46-criterion UI, real layout/accessibility/device."
- **Real-system analogue.** Server-side state must never be hydrated from client-supplied workflow or lineage state.

### IR10-E (P1): migration ignored retained receipt expiry

- **Defect.** "In migration simulation preserving prior V501 receipt but lacking RC3-only release dependency pins, expired receipt authority still allows positive click before sweep."
- **Root cause.** Authorization for the positive callback depended on the supplementary table `v502_release_dependencies`. When rows were missing (the migration case), the expiry check was skipped instead of failing closed.
- **Required invariant.** "Legacy retained receipt expiry remains authoritative even without supplementary pins. Exact current route/config proof and final canonical positive event are necessary."
- **Proving test.** `rc4_retest.py::independent_migrated_receipt_expiry`:
  - the receipt proof expires at 1005;
  - `DELETE FROM v502_release_dependencies` is run;
  - the clock is set to 1006;
  - the receipt is still present (count 1);
  - a click raises Hold.
  - This test failed in both the first draft and interim run 2, and passed only in the final run.
- **Still needed.** "Actual migration and final native receipt."

### IR10-F (P2): an unrelated local revoke mutated a foreign scope

- **Defect.** "S-scoped unrelated proof invalidate mutates already-expired B-scope independent asset from VERIFIED to RECALL_REQUIRED."
- **Root cause.** The revoke/invalidate sweep in scope S also swept expired assets in other scopes. A local reviewer was effectively acting cross-scope.
- **Required invariant.** "Local mutation may cascade only to a previously valid foreign dependency affected by that same mutation. Unrelated already-invalid foreign scope cannot be mutated by a local reviewer; appropriate scoped reconciliation still operates."
- **Proving tests** (`cross_scope.py`):
  - `probe_unrelated_revoke_sweep`: B stays `VERIFIED` after the S invalidate. The B reviewer's own `reconcile_intel_expiry` then moves it to `RECALL_REQUIRED`.
  - `probe_grant_revocation_cascades`: a causal grant-dependent B asset moves to `RECALL_REQUIRED`, and the independent B asset stays `VERIFIED`.
- **Still needed.** "Multi-tenant durable adapter and human isolation audit."

### IR10-G (P2): billing occurrence predated the explicit start

- **Defect.** "Reconciled usage at t1005 accepted although explicit first attempt start t1010, reservation t1000." The draft returned `METERED_SYNTHETIC_ONLY`.
- **Required invariant.** "Billing occurrence must not precede explicit V502_ATTEMPT_STARTED timestamp; legacy legitimate reconciliation without explicit send history remains possible only under historical evidence, without new provider send." Also: do not use the implicit accepted-meter timestamp as the explicit start.
- **Proving tests.**
  - `attempt_chronology.py::probe_usage_cannot_predate_explicit_start` must raise Hold.
  - Counter-case `independent_meter_after_incident`: a historical synthetic meter with no explicit start is still permitted (`METERED_SYNTHETIC_ONLY`).
- **Still needed.** "Actual invoice/settlement and native meter evidence."

### Code location of the fixes

PATCH_MANIFEST_RC4 `replacement_files` contains only:
- `runtime/intelligence_v501.py`: `d9b3e258…` → `a1132de3…`
- `runtime/metrics_v501.py`: `6c097254…` → `352f0183…`

There are no `new_files`. `release_v501.py` (`05432a45…`) and `api_v502.py` (`e14fd9c2…`) are tested targets but are unchanged since RC3. The IR10-A and IR10-E fixes therefore live in mixin overrides, not in the release control plane file.

## Test catalogue

### Suite totals

- **RC4 run** (full_regression.log): 431 inherited (tests/), 40 v49, 33 v50, 134 v501, 11 GenericCTA, 14 IntelRecall (RL08), 15 ReleaseSecurityRegression (RT01/02/05/06), 7 RecoveryTests (RL01/02/04/05/07/09), 14 `test_rc3_*`, 2 (unnamed), 4 Challenge — 705 Python tests in total.
- **Node and other checks in the same run:** client-studio node suites of 22 and 10, "101 cross-language canonical full estimates", 66 UI VM checks, and the tree verifier "PASS exact requirement tree".
- **Fresh-archive run** adds: rc4_retest 10, cross_scope 2, chronology 1, package mutations 15, and three directory/candidate PASS lines.
- **V501 baseline** (V501_FINAL_REGRESSION.log): 431, 40, 33, 134 and node 22, all OK.
- The RC3 regression suites (`test_rc3_*`, IntelRecall and the others) are **outside this batch**. They live in `RC3_CORRECTIVE_OVERLAY/regression_tests`.

### Per-file behaviour classes

Classes: ISO = isolation/scope, IDEM = idempotency/replay, FENCE = lease/fence/takeover, REC = recovery/restart/unknown, APPR = approvals/role separation, OFF = disabled routes/feature isolation, SYN = synthetic-evidence rejection, COST = cost reservation/meter, EVID = signed evidence/chronology, INJ = injection/SSRF/parser, CONC = concurrency races, MIG = legacy/migration fail-closed, VAL = strict schema/type validation.

| File | Classes | Key behaviours | T-IDs |
|---|---|---|---|
| test_runtime.py | ISO, IDEM, FENCE, APPR | Multi-brand subset, cross-tenant/direct-brand deny, revocation, missing metric → `{"availability":"unavailable","value":None}`, default-deny new brand, idempotent submit/conflict, viewer write deny, DAG cycle, retry bound (lease at 0/121/242 then `dead_letter` at 363), exclusive lease, self-approval deny, changed asset/no approval/revoked approver deny mock publish | T03, T05, T10, T15, T17, T42 |
| test_v4.py | COST, REC | Guardian `classify`: 429 insufficient_quota→HOLD_BILLING, slow_down→BACKOFF, unknown 429→HOLD_UNKNOWN, 401→HOLD_AUTH, ambiguous 503→RECONCILE_NO_RETRY. Runway/expiry/heartbeat severities, unknown/stale balance → UNKNOWN, fallback gating. Ledger: idempotent credit, reserve/over-reserve, 2-thread reserve, settle once, over-settle conflict, cancel, cross-client/brand deny, usage dedup/unknown/conflict, price version locked | T20, T21, T22, T23, T29, T35, T36 |
| test_v41.py | CONC, COST, MIG | 100 independent-connection reserve races (exactly one winner), meter-line dedup per (request, meter_line, attempt, account), legacy usage migration, initial heartbeat states (UNKNOWN/AWAITING_INITIAL/DEGRADED/P0), rollback on conflict | T22, T29, T35 |
| test_v42.py | CONC, FENCE, MIG | 100 atomic lease races, 100 approval/publish races (identical result, exactly 100 receipts), stale fence completion denied, changed approval conflict, same task ID across brands, reservation migration preserves balance, Guardian malformed → UNKNOWN | T03, T10, T35 |
| test_v43.py | VAL, MIG, APPR | Null/blank IDs rejected, legacy null wallet holds, NaN/inf/negative lease times, non-JSON payload, bad approval expiry, blank/self reviewer, legacy invalid approval, cross-brand note quarantine, unsafe metric fields stripped, Guardian worst/unknown/ambiguous, preflight intake (placeholder, owner overlap, watchdog failure domain must differ), T47 BLOCKED, unverified dependency conflict | T00, T21, T22, T35, T42, T49 |
| test_parallel_v44.py | ISO, CONC, IDEM | 10/20/30/65 roles on a shared DB with the same task ID across scopes; cross-scope hydrate denied; idempotent complete; one outbox row each | T03, T09 |
| test_preflight_v45.py | EVID | Resilience evidence refs required; each missing dependency holds; edition check | T00, T24 |
| test_core_v45.py | ISO, MIG | Exact ints > 2^53, client cannot see supplier_cost (UNKNOWN), 2^63 overflow conflict, route revision requires new review, grant reinstatement does not restore approval, unrelated brand epoch isolated, wallet local quarantine, validated aggregate cache | T05, T15, T31, T35, T37 |
| test_core_v44.py (partial) | ISO, APPR, VAL, CONC | Strict legacy task API denied, mode mixing, scoped typed metric, corrupt grant isolation, replay, bare approval/arbitrary reviewer forbidden, W06/W12 full publication chain, wrong lineage, policy hold, cross-account, recheck before receipt, revoked reviewer/route, out-of-order hash chain | T04, T05, T08, T15, T17 |
| test_contract_v45.py (partial) | VAL, EVID, APPR | Exact task admission/capability, current worker lease and result, canonical event, credit policy approval, meter arithmetic, entitlement/payment, grant revocation binding, release proof outcomes, live publication exact route, GET exact params, human GO then distinct production receipt | T04, T29, T34, T38, T39, T50, T51 |
| test_intake_v44.py | EVID, VAL, ISO | Provider failure tree → `providerResources.eligible_canary`, manual mode, capacity/watchdog, rate/scope uniqueness, `mode='production'` rejected. EvidenceStore field family (task/stage/sha/scope/owner/reviewer/time/status/path/sha256), tamper, artifact digest reuse, shared ref across tasks. Contract families: approval, K21-entitlement, K19-usage, K23-dashboard, K22-client-grant, API scope, `/publications` needs typed claims, K24-release | T00, T04, T19, T47 |
| test_execution_v45.py | EVID, APPR | 44 launch-required tasks, signed records, T19/T47/T50 must be `staging` and T51 `production`, **strict** chronology (delta 0 and −1 fail), candidate/authorization match, receipt after T50 and before expiry, no self/non-human approval, gate_claim required, one manifest per task, live intake binding | T19, T47, T50, T51 |
| test_execution_v46.py | EVID, OFF | H0 phase cannot verify release gates (`RELEASE_GATE_NOT_IN_H0`), discovery map negatives, blocker metadata. Archive gives `HISTORICAL_COMPLETION_NOT_CURRENT_PERMISSION`. Applicability: 465 acceptances, 65 roles, 24 growth; core/active cannot be DISABLED or DEFERRED; full certification has no role waiver | T00, T19, T47, T49 |
| test_delivery_v47.py | OFF, IDEM, REC, VAL, APPR | 30 native profiles with real bytes (ffmpeg fixture), fake video with valid hash rejected, traversal, all 7 QA gates, self-review, WhatsApp manual only, approval mode bound, X trend auto-block, switch OFF before/after send (`VERIFIED_BUT_HELD_CONFIG_CHANGE`), restart UNKNOWN blocks new intent, absence needs independent reviewer and fresh intent, cross platform/intent/account/scope approval reuse denied, thread PARTIAL, receipt replay, website canonical/render hash, correction preserves receipt, policy rotation, UNKNOWN account hold spans formats. Scope47: active route capability cannot be disabled | T07, T08, T11, T12, T16, T19, T47 |
| test_hardening_v48.py | VAL, ISO, INJ, CONC, COST | CAS corruption, brief hash, account alias, cadence/unknown, CTA OFF + revoked rights, recall role, legacy path, exact canary scope (1 route), stale source, upload scan + persisted takeover/handback, metric semantics, conversion dedup/reversal, PROMOTE underpowered denied, unsafe URLs, 16-route API parity, all 30 profiles to receipt, concurrent dispatch single writer, unknown cost null (not 0), archive ≠ live authority, DNA replacement fence, 504 role triggers | T04, T07, T08, T11, T15, T29, T33, T44 |
| test_release_v49.py | VAL, CONC, FENCE | Legacy control plane rejected, cadence > window boundary, independent limit, revoked/expired final reviewer, reviewer revoked during send → `VERIFIED_HELD`, malformed nested matrix ({}, [], NaN, inf, True) leaves no rows, unknown legacy gateways, upload stale revision atomic, expired manual handback | T04, T11, T15, T26 |
| test_v50.py | OFF, VAL, IDEM | 7 properties/10 channels, no activation (`newSpendCapInr` 0), planning volumes 840/180/24, OFF no targets, replay idempotent/conflict, injected activation/cap rejected, original bytes preserved (V50_PRESERVED_V49_SHA256), gate order string, procurement all held | T16, T45, T49 |
| test_authority_v501.py | EVID, SYN, APPR | Registry parity (52 tasks, 44 launch, 185 tickets, 11 lanes, 627 = 574 + 53). H0 rejects self-review, human-as-maker, wrong lane, missing task, `source: SYNTHETIC`. Manifest rejects missing, duplicate, wrong owner/reviewer/command, future, stale, synthetic, wrong phase, wrong h0, traversal, reused artifact, outcome ISOLATED. Bad signature, symlink, reused digest. ISOLATED only for postlaunch leaves. `production_authorized` is always False | T00, T01, T14, T19, T47, T49 |
| test_release_v501.py | APPR, FENCE, CONC, INJ, REC | T19→T47→T50 order, GO only by H0 human (not reviewer/creator/other human/publisher), H0 no self-review, H0 revocation/reassignment, takeover fences automatic (intent HELD), manual exact holder, expired lease, wrong publisher, new policy generation, packet replay for new intent, typed proof strictness (1≠True), incident blocks approved and reset does not resurrect, receipt after incident/takeover/revoke/lease expiry → `VERIFIED_HELD` (one receipt), SSRF numeric URL forms, egress private IP/rebinding/redirect, legacy approve fails closed, parallel takeover vs dispatch atomic, gate artifact not reused across roles, emergency hold survives human revocation | T04, T11, T15, T19, T47, T50, T51 |
| test_integration_v501.py | VAL, APPR, REC | API approve rejects missing fence / float / int-as-bool / token smuggling. Dispatch needs intel attestation + DAILY and WEEKLY challenge. Receipt `VERIFIED_SYNTHETIC_ONLY`. Observation account/bool/extra-field negatives. Wrong intel asset no dispatch. Failed challenge after GO stops. Incident during send → `VERIFIED_HELD`. Router rejects legacy/unknown/trailing slash/NaN. 52 `/v501/` paths reject unexpected field | T04, T14, T19, T51 |
| test_intelligence_v501.py | ISO, INJ, APPR, REC | Q02 cross-scope memory needs an explicit public grant; revoked grant/issuer fails. Q05 benchmark returns `new_spend_authorized:False`; degradations deny. Q06 needs 2 independent roots (no same root/publisher/normalized alias/duplicate text), quotes must match, deterministic arithmetic, regulated claims need a distinct qualified human token. Q07 quarantine, revocation cascades (`RECALL_REQUIRED`), parent revoke, expiry, control history ≠ research. Q08 parser strips script/hidden, injection text not promotable, binary/oversize reject, tool allowlist (shell/publish/purchase denied), strict types. Q09 release needs exact attestation + heartbeat (600 s), challenge FAIL freezes, incident needs retest + separate human reset + new asset approval, H0 maker/QA bound, incident freezes leases/staging in scope only | T03, T05, T06, T07, T12, T14, T18, T22, T42, T46 |
| test_metrics_v501.py (baseline) | COST, VAL, ISO | Unavailable value is null (never 0), unregistered account/capability, rank needs context, forecast must be `estimated`, generation change, analytics OFF denies enroll, callback lineage (click before conversion, other callback principal denied, reversal exact), unknown/estimated/reconciled meter (integer micropaisa, 3/2 rate → 45 reserved), takeover blocks reserve, forged work/rate fields, two-connection budget contention (exactly one OK) | T22, T29, T30, T33, T35, T36, T44 |
| test_receipt_v501.py | VAL, OFF, IDEM, CONC | Projection always OFF (live/paid/publish False, cap 0). Defaults 7/10/42 and INR 212000 monthly. Size/depth/duplicate keys/NaN/UUID case/variant/strict UTC ms timestamp/version drift/forged quote/line item/bool-int/injected authority/unknown fields. Replay idempotent, conflict atomic, UUID case duplicate denied, tenant isolation, 100 random safety cases, procurement held | T16, T17, T34, T45 |
| test_dna.py / test_dna_v45.py (partial) | FENCE, CONC, ISO, MIG | Lease boundaries/dead letter, scale disabled default, drain, version rollout holds in-flight write, checkpoint/outbox/history tamper fail closed, 30-connection single winner, payload scope smuggling, 5-part scope isolation, policy-revert resurrection, reviewed dead-letter requeue monotonic fence, legacy schema explicit hold | T03, T06, T10, T11 |
| test_growth_v46.py (partial) | OFF, APPR, CONC, IDEM | Entitlement/approval binding, disabled config keeps research, re-enable needs fresh ref, unknown receipt HOLD, 32 same-intent candidates → 1 admission, CTA optional/disabled with no implicit fallback, builder idempotency, takeover invalidates prior fence, simultaneous takeover gives one owner | T08, T15, T16, T26 |
| test_heal_v45.py / test_self_heal_v44.py / test_recovery_v46.py (partial) | REC, APPR | Repair only in sandbox, two distinct authorities to resume, rollback lane, unknown family not cleared by a related repair, verifier credential cannot sign release, no code run on unknown detection, tamper detection, monotonic generation invalidates restore, overflow scan commits | T11, T14, T18, T24 |
| test_ledger_guardian_v44.py / test_metrics_ledger_v46.py (partial) | COST, MIG, REC | Corrupt reservation/evidence families, atomic orphan migration, settle/cancel boundaries, provider health cartesian 100, malformed provider body, stale metric not resurrected, exact aggregate above SQLite SUM | T20, T21, T28, T35, T36 |

### Consolidated must-have negative and adversarial cases for the real system

Each case comes from at least one reference test or invariant above.

1. **Scope.**
   - Cross-tenant, cross-brand, cross-property and guessed-ID reads and writes are denied across DB, vector index, cache, export and SSE.
   - Subset grants are enforced, new brands are default-deny, and revocation takes effect immediately.
   - The same task ID in another scope is rejected; scope is checked on every read.
2. **Authority source.** Hostile input or model output can never grant authority (tools: shell, publish, purchase, secrets). The tool allowlist and argument schemas are strict, and nested or smuggled fields are rejected.
3. **Approvals.**
   - Self-review is denied (maker ≠ reviewer ≠ human).
   - Blank, expired, revoked or relabelled reviewers are denied.
   - An approval for asset/route/account/platform/intent/generation X never authorizes Y.
   - A policy or generation rotation needs a fresh approval.
   - Grant reinstatement does not restore an old approval.
4. **Gate order and timing.**
   - T19 → T47 → T50 → T51 must run in strict order with strictly increasing timestamps (a delta of 0 fails).
   - T19/T47/T50 evidence is staging only; T51 is production only.
   - The T50 GO must come from a named H0 human, not an agent, reviewer, maker or other human.
   - The T51 receipt must fall after T50 and before T50 expiry.
   - An expired GO cannot be reused.
   - One manifest per task; no artifact digest reused across tasks or roles (T19 vs T47).
5. **Synthetic evidence.**
   - `source: SYNTHETIC`, simulation-only or historical-archive evidence never satisfies a gate.
   - `production_authorized` stays False on any fixture.
   - An archive is `HISTORICAL_COMPLETION_NOT_CURRENT_PERMISSION`.
6. **Evidence integrity.** Tampered records, bad HMAC/signature, wrong release SHA or scope shape (e.g. `generation: True`), future or stale `observed_at`, path traversal, symlinks, modified artifact bytes and reviewer artifact = maker artifact all fail closed.
7. **Fencing.**
   - A stale fence/lease cannot complete or dispatch.
   - Manual takeover increments the fence and moves the automated intent to HELD.
   - A takeover/dispatch race is atomic.
   - Handback needs an observed checkpoint hash, a distinct worker and an unexpired fence.
   - Expired leases are recovered, not resumed.
8. **Effects after send** (incident, takeover, revoke, lease expiry, config OFF): the receipt is retained as `VERIFIED_HELD` or `VERIFIED_BUT_HELD_CONFIG_CHANGE`, with exactly one receipt row and no resend.
9. **Uncertain sends.**
   - An UNKNOWN or ambiguous send (timeout, 503 ambiguous) holds the whole account across formats and survives restart.
   - No blind retry; absence needs independent confirmation plus a fresh intent.
   - Partial (thread) receipts are replay-safe.
10. **Incidents.**
    - An open incident freezes leases, staging and dispatch for that exact scope only.
    - Reset needs an independent retest, a separate named human and a new asset approval.
    - Reset never revives verified delivery or positive callbacks (IR10-A).
    - An emergency hold still works after the human approver is revoked.
11. **Cost reservation.**
    - Reserve before any adapter call; concurrent reservations cannot exceed the cap (≥100 cross-process races).
    - Duplicate reserve is idempotent.
    - Cross-tenant reserve and forged work/rate/fence/asset/account fields are denied.
    - Takeover blocks new reservations.
    - A revoked reservation proof blocks start (IR10-B).
    - Usage cannot predate the explicit start (IR10-G).
    - Unknown cost is null, never 0.
    - Integer micropaisa only; no floats; no negative debit; settle once.
    - Cancel needs never-sent proof; a started/ambiguous attempt stays reserved.
    - Negative adjustments are append-only with a distinct ID.
12. **Guardian classification.**
    - 429 quota → HOLD_BILLING (no retry).
    - Rate limit → BACKOFF honoring Retry-After.
    - 401 → HOLD_AUTH.
    - Malformed or unknown → HOLD_UNKNOWN.
    - Stale or unknown balance is never green.
    - Fallback only with all obligations fresh.
13. **Metrics.**
    - Unavailable ≠ 0.
    - Forecast must be labelled estimated.
    - Rank needs context.
    - Ratio fields must match numerator and denominator.
    - Overlapping series are never summed.
    - Numeric-alias series are canonicalized and only increasing revisions accepted (IR10-C).
    - A revoked revision or proof projects `restricted/null`.
    - Stale values project stale/null, never live.
    - The dashboard uses the projection, not the history.
14. **Attribution.**
    - Conversion before click is denied.
    - Duplicate provider events are denied.
    - Another callback principal or an unapproved destination is denied.
    - Reversal must target the exact conversion.
    - After revocation, only negative corrections are allowed.
    - PROMOTE is hard-denied without a measured cohort.
15. **Disabled platforms.**
    - Config OFF blocks admit and begin_send.
    - A disabled feature must be isolated with signed DISABLED_VERIFIED evidence.
    - An active route's required capability or test cannot be disabled or deferred.
    - WhatsApp stays manual only (`authorized_automation` rejected).
    - Unknown formats are rejected.
16. **Ingress and validation.**
    - Duplicate JSON keys, NaN/inf, bool-as-int, UUID case variants, malformed UTC, unknown fields, oversize/depth bombs, legacy or unknown routes and trailing slashes are all rejected.
    - Projections of client receipts are always OFF.
17. **Untrusted content (SSRF/parser).**
    - Reject numeric/hex/octal IPs, private/loopback/link-local/IPv4-mapped addresses, DNS rebinding, redirects to unapproved hosts, http, userinfo, `.local`/`.internal`.
    - Strip script and hidden HTML; reject binary or oversize input.
18. **Migration and legacy state.**
    - Legacy or corrupt rows (null wallet, corrupt lease, invalid approval expiry, missing supplementary pins, noncanonical aliases, persisted generic reset) fail closed until reviewed reconciliation (IR10-C, IR10-E, IR10-A).
19. **Cross-scope sweeps.** Local revoke cascades only to causally dependent foreign grants and never touches unrelated foreign state (IR10-F).
20. **Hydration.** Client state never hydrates server workflow, lineage or completion (IR10-D).

## Evidence rules

### Local reference (current repository level)

- Only offline synthetic fixtures are allowed. Outputs carry `*_SYNTHETIC_ONLY`, `*_OFFLINE` or `simulation_only` markers.
- Per RC4_CLOSURE_ADDENDUM: "No operational entitlement, financial activation or production approval conferred by these tests."
- G1 and G2 are the highest attainable states: `PASS_OFFLINE` and `PASS_REFERENCE_TRACEABILITY`.
- An AI reviewer's disposition is "not independent named-human release approval or production certification".

### Evidence record keys (RC3 closure contract, every applicable leaf)

> "release SHA-256, requirement ID, task ID, exact tenant / brand / property / platform / account / format / action / asset / generation (where applicable), UTC observed-at, actual implementation commit, executable argv, test output path and SHA-256, named accountable maker, named independent reviewer, named human approver for reserved decisions, outcome PASS / FAIL / HOLD / independently approved isolated scope."

- The independent reviewer must not be the maker/worker or self-attest.
- When A44 is accountable, a **second distinct L06 reviewer** is required.
- An identical principal or a stale H0 must deny.
- "Preserve failure artifacts; no retrospective fake successes."

### Private stage evidence (EvidenceStore, as exercised by the execution tests)

- **Record fields:** `task_id`, `stage`, `release_sha`, `tenant_id`, `brand_id`, `property_id`, `owner_ref` (must be in owners_by_task), `reviewer_ref` (in the reviewers list, ≠ owner), `observed_at` (not future, not stale, strictly after every dependency), `status: PASS`, `artifact_path` (inside the root, no traversal or symlink), `sha256` (recomputed from the bytes, never reused across tasks), and `signature`.
- **Signature:** HMAC-SHA256 over the canonical JSON excluding `signature` (`execution_readiness.signature`), compared in constant time.
- **Gate claims, typed per gate:**

| Gate | `kind` | Required fields |
|---|---|---|
| T19 | `staging_readiness` | asset_hash, platform |
| T47 | `staging_gate` | asset_hash, platform, rollback_ref |
| T50 | `human_release_approval` | asset_hash, platform, rollback_ref, approval_ref, spend_limit_ref, approver_ref (a listed human, not the task owner), expires_at, decision GO |
| T51 | `canary_receipt` | asset_hash, platform, rollback_ref, approval_ref, spend_limit_ref, receipt_at, receipt_ref |

- T51 stage is `production`; every other gate is `staging`.
- V4.7 adds route binding to the claims: delivery_route_id, platform, account_ref, format, asset_hash, intent_id, policy_version, config_generation. Accounts are checked against `allowed_accounts`.
- Live intake: edition ≥ the current version, `mode: private_intake`; providerResources READY in exact scope; approvedSpendLimits in scope and unexpired; release_approver and independent_qa must match the supplied humans and reviewers.

### Query-acceptance evidence (V5.0.1, `query_acceptance_v501`)

- **H0 record:** `kind: QUERY_H0_ASSIGNMENTS`, `source: PRIVATE_ACTUAL`, release_sha, a scope with tenant/brand/property/account/route/generation (int)/policy_revision, observed_at, expires_at, release_human_ref, and task_assignments {lane, owner_ref, reviewer_ref} for all 52 tasks.
- **H0 constraints:** reviewer ≠ owner, the human is not a maker, and lane = the effective lane.
- **leaf_commands:** {argv, cwd, disposition PASS|ISOLATED, rationale}.
- **Manifest:** `kind: QUERY_ACCEPTANCE_MANIFEST` with `phase` ∈ BEFORE_T47, BEFORE_T50, BEFORE_T51, CANARY_COMPLETE or FULL, and `h0_sha256`.
- **Manifest rows:** separate maker and reviewer artifacts with distinct paths and digests; argv and outcome must match H0.
- ISOLATED is allowed only for postlaunch (non-launchRequired) leaves.
- Everything is HMAC-signed, and the validator always returns `production_authorized: False`.

### Applicability / scope evidence (`release_scope.validate_applicability`)

- Signed document with: edition, scope, release_sha, inventory_sha256, reviewer_ref ≠ author_ref, certification `FIRST_CANARY` | `FULL_CERTIFICATION`, `auto_expansion_enabled: false`, `automatic_live_patches_enabled: false`.
- Row counts: 465 acceptances, 65 roles (with worker_identity_ref and memory_evidence_ref), 24 growth, 20 delivery.
- Each row is either `ENABLED_VERIFIED` with an artifact sha256, or `DISABLED_VERIFIED` + isolated + approval_ref. DEFERRED is not allowed for active requirements.

### Production canary (T51)

- One exact canary through the sole publication gateway, after T50.
- The actual native receipt is independently verified, with the receipt timestamp strictly after T50 and inside the approval window.
- "Canonical receipt consumers must rely on exact final V502_CANONICAL_RECEIPT state and T51 only, never legacy provisional event or HTTP success."
- Pending, partial or held receipts cannot authorize promotion, a positive CTA, expansion or live dashboard success.
- T48 comes only after the verified canary.

### Release package

- `verify_release.py verify-zip --trusted-sha256 <outer>` must reject tampered, missing, injected or duplicate entries, case-fold collisions (file and dir), file/dir conflicts, traversal, ZIP symlinks, duplicate keys in RELEASE_MANIFEST.json and a wrong outer hash.
- Directory verification rejects tampering, injection and symlinks.
- The outer digest must come from a separately trusted channel; "no self-attestation as signature".
- **Ed25519 public key.** B/V501_RELEASE_PUBLIC_KEY.pem verifies the original V5.0.1 signed release. The detached signature is absent (PKG-05), and the RC3/RC4 candidates are unsigned.

### Artifact digests

- PATCH_MANIFEST_RC4: 302-file candidate inventory and 2 replacements.
- `rc4_retested_target_sha256.txt` gives the 5 tested targets, and `reviewer_inventory_check.log` shows all 302 OK.
- Fresh archive: "5.0.2-RC4: 489 directory files (manifest + 488 hashed)" and "5.0.2-RC3: 446 …".
- B/V501_PRESERVED_V50_SHA256.json: 230 preserved V5.0 file hashes. The analogous `V50_PRESERVED_V49_SHA256.json` is enforced by `test_v50::test_original_bytes`.

### Secret scanning

- The heuristic scan (`credential_pattern_scan.py`) is "not comprehensive secret or legal disclosure certification".
- The final public ZIP must itself be re-hashed and re-scanned.

## Conflicts / ambiguities

1. **The run did not use the baseline tests.** The RC4 candidate differs from B for `runtime/client_config_v501.py`, `intelligence_v501.py`, `metrics_v501.py`, `release_v501.py` and `runtime/tests_v501/test_metrics_v501.py` (hash comparison against PATCH_MANIFEST `candidate_inventory`). The B copy of `test_metrics_v501.py` read here is therefore **not** the one executed in the RC4 run. The RC3 replacements and `test_rc3_*` suites live outside this batch.
2. **The manifest and the tested targets do not line up.** PATCH_MANIFEST_RC4 lists only `intelligence_v501.py` and `metrics_v501.py` as RC4 replacements. The tested targets also include `release_v501.py` and `api_v502.py`, unchanged since RC3. Fixes for the incident/receipt findings (IR10-A, IR10-E) are therefore implemented via the mixin classes, not in the release control plane module. Reimplementers should not look for them in `release_v501.py`.
3. **"15/15" is ambiguous.** In G1 it means rc4_retest 10 + cross_scope 2 + chronology 1 + UI 2. The package-mutation suite is also exactly 15 tests, which is a separate thing. Do not conflate them.
4. **IR-01..IR-09 independent review status is unresolved.** RC4 still marks them `REFERENCE_CORRECTED_PENDING_INDEPENDENT_REVIEW` and `"independentReReviewPending": true` (RC3). The RC3 review reproduced only the IR10 set, plus 4 RC3 confirmations (outbox revocation, typed API, native revision revoke, meter under incident). Treat IR-01..09 as not independently re-reviewed.
5. **"Signed" is ambiguous.** Reference evidence uses a symmetric HMAC-SHA256 key (`signed_digest`, `signature`), with test keys such as `b"local-test-fixture-key-do-not-use-production!"`. Release provenance uses an Ed25519 public key. The spec does not say whether production gate evidence (T19/T47/T50/T51 claims, H0) must be asymmetric or non-repudiable. Decision needed (PENDING); HMAC alone cannot distinguish the signer among key holders, which matters for COV-03.
6. **Reviewers are AI only.** Both RC3_REVIEW and the RC4 final disposition were performed by "distinct AI reviewer/agent". COV-03 (distinct named humans) and the AGENTS.md rule "AI review never replaces the required independent human review" mean no item is VERIFIED.
7. **The demo filename was not changed for RC4.** RC4 still tests `Synapse_OS_V502_RC3_Guarded_Synthetic_Demo.html`. Its hash in RC4 is `8019d67d…`; in the RC3 baseline it is `fe90dde4…`. The 66-check baseline ran on the RC3 demo, not the RC4 demo. The disposition says "Existing RC3 66-check synthetic demo baseline passed before correction".
8. **The final ZIP itself was not tested.** "Final independent retest executed on RC4 candidate source and corrected demo, not final assembled ZIP." G4 is consequently HOLD_PUBLIC.
9. **Log and script differ.** `cross_scope.log` prints "unrelated S revoke mutates expired B asset", but the current `cross_scope.py` prints "…must not mutate…". The script was edited after the first run; only `*_final.log` corresponds to the current scripts. Likewise, `rc4_retest.log` cites assertion line 70 while the current file has it at line 83.
10. **Architecture differs from the reference.** The reference uses SQLite (`BEGIN IMMEDIATE`) with integer fake clocks (t=1000) and in-process "scheduler" calls (`reconcile_intel_expiry`). The project mandates PostgreSQL 16 with forced RLS and Temporal as the sole scheduler. RL08 requires a scheduler "at least every minute or tighter approved SLA" with a durable cursor and heartbeat. Reference tests encode behaviour, not storage or scheduling mechanics; Temporal workflow tests must reproduce them.
11. **Currency units differ in wording.** The RC3 contract says "integer micropaisa (synthetic fixture only)". T30 says "integer minor/subminor units", and the contract also requires "FX numerator/denominator" and "original currency ISO 4217" for real invoices. The reference supports only "synthetic INR single settlement + negative credit". Partial and multicurrency invoicing is unimplemented (COM-02 REFERENCE_PARTIAL).
12. **Stack named in PRIVATE-H0.** PRIVATE-H0 names "Next/D1/Cloudflare ingress and database" for the client studio. The architecture rules name FastAPI and PostgreSQL. Client-studio (Next/D1) versus core stack scope must be resolved (PENDING).
13. **Counts.** The tree holds 627 acceptance items = 574 inherited + 53 leaves. RC4_REQUIREMENTS_INDEX: "traceability counts, not 627 completed implementation acceptances". Do not report any of the 627 as complete.
14. **Gate-order wording.** `test_v50` asserts the literal string "T19 staging readiness → T47 independent staging → T50 authorized human GO → T51" in START_HERE_V50.md. AGENTS.md uses different wording for the same order. No conflict in substance.
15. **Clock tolerance.** Chronology checks are strict: equal timestamps fail (`delta 0`). Real implementations must define the clock source and resolution. The reference fixtures assume a monotonic, precise clock; this is a design decision (PENDING).
