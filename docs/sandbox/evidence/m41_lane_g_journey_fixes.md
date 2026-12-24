# Mission 41 Lane G: fixes for the three-client journey findings

Sandbox, pre-T00. Synthetic data and mock providers only. This is operator-approved scope beyond RC4
(`docs/sandbox/PRODUCT_REQUIREMENTS_OPERATOR.md`). Finding 12 also implements RC4 R16-02 (separation of duties). The
findings themselves are recorded in `docs/sandbox/evidence/m41_three_client_journey.md` (Lane F). Nothing here is
gate evidence: every artefact is synthetic.

**Status: TESTED (sandbox), REVIEW_PENDING.** A named independent human reviewer has not signed off.

- **Branch:** `feat/M41-LG-journey-fixes`, based on `834a528`. `development/dec21-home` (lanes E and H) was merged in at `7288fb5`, as the coordinator asked. Nothing was pushed or merged elsewhere.
- **Migrations:** none were added. The schema head is the integration branch's `0045_rc4_governance` (lane H).
- **Date:** 2026-12-24.
- **Evidence:** every result below was observed in this lane. Anything not run here is marked as such.

## Summary

| Finding | Result | Labels |
|---------|--------|--------|
| 12: brief review has no separation of duties | **Fixed** | RC4 R16-02; OP-17 |
| 9: analysis and briefs untested on a suspended client | **Fixed**. They were not refused | OP-10, OP-17 |
| 13: Cloudinary owner preview through the Content Command Center | **Fixed and tested** | OP-12, OP-13 |
| 8: knowledge (and research) schedules not paused on suspension | **Fixed** | OP-10 |
| 11: `_s3_plan` hard-codes the category "forex" | **Fixed** | OP-05, OP-09 |
| 7: no API turns W16/W18 output into a Learning Center proposal | **Fixed**: a new route plus a small console action | OP-15, OP-09 |
| 10: finance-only research fixtures | **Fixed**: hand-written vocabularies for real estate and home workouts; any other category uses its own taxonomy keywords | OP-05, OP-06 |
| 3: foreign promotion ids answer 409 | **Fixed**: 404 for a foreign or unknown id; own ids unchanged | OP-17 |
| 6: approved automation content cannot reach `scheduled` | **Not changed**, by instruction. Options below | — |
| 1, 2, 4, 5 | Not in this lane's brief; unchanged | — |

## Per finding

### 12: brief review separation of duties (RC4 R16-02)

- **Cause:** `IntelligenceService.review_brief` never compared the reviewer with the person who requested the brief.
- **Fix:** `apps/backend/src/brain_nexus/sandbox/intelligence_service.py`.
  - The requester can neither review nor reject the brief: 403 `SELF_APPROVAL`, the code that knowledge promotion and automation-version approval use.
  - The check runs by actor id and by human (`core.approval_decision.human_key`), so one IdP user is caught across actor ids.
  - `generate_brief` records `generated_by_user` alongside the existing `generated_by`.
  - A brief with no recorded requester fails closed: 409 `REQUESTER_UNKNOWN`, because independence cannot be shown. Regenerating the brief records its requester.
  - A decided brief answers 409 `BRIEF_NOT_REVIEWABLE`.
  - Every refusal is audited in its own transaction (`intelligence.brief_review_refused`, envelope status `rejected`).
  - A review is audited with `requested_by` and `separation_of_duties: OK`.
  - `BriefOut.requested_by` is new, and the console's brief card shows "Requested by …".
- **Proof:** `test_m41_lg_journey_fixes.py::test_12_*` (5 tests).
  - The requester is refused for both decisions, and so is the same human under another actor id.
  - A distinct reviewer with write permission succeeds, and the review is audited.
  - Another client's reviewer is refused and learns nothing.
  - A brief without a requester fails closed.
- **Existing tests:** none encoded the defect. Every existing review used a principal other than the generator, so none was changed.

### 9: analysis and briefs of a suspended or archived client

- **Fix:** `run_analysis` and `generate_brief` now refuse a suspended or archived client exactly as collection does (403 `CLIENT_SUSPENDED` / `CLIENT_ARCHIVED`), before anything is written.
- **Proof:** `test_09_*` (2 tests).
  - Suspended and archived clients are refused, and the row counts stay unchanged.
  - The other clients are unaffected.
  - Reactivation restores the client.

### 13: Content Command Center media under Cloudinary

- **Cause:** `content_router._media_store` built the store without the database. Under the Cloudinary backend, the grant file (GrantGovernor) therefore governed reads, while the creative-asset routes use the live activation records (DbGovernor).
- **Fix:**
  - `sandbox/content_router.py` passes `db`, as `media_router`, `creative_lab` and `media_production` already do.
  - An owner check runs immediately before any provider read. It re-runs the registered lifecycle and pins the read to the asset whose ownership was proven.
  - An activation refusal answers 503 `CLOUDINARY_NOT_AUTHORIZED` with the missing record codes. There is no fallback.
- **Proof:** a new test in `test_m41_isolation_matrix.py`. No existing row was changed.
  - **Without records:** both surfaces answer 503 and make no provider request.
  - **With client A's human activation records:** the owner's preview is one signed download through the signature-verifying fake transport (placeholder credentials, no network), and it is hash-verified.
  - **Another client:** 404 before any provider request.
  - **Storage:** `media_storage_objects` holds the public id only: no URL, signature, expiry, key or cloud name.
  - **After revocation:** both surfaces refuse again.
  - **Red check:** against the unfixed router, the test fails at its first check.

### 8: collection schedules on suspension

- **Fix:**
  - **Desired state:** a research schedule and a client-level knowledge schedule now also derive their desired state from the owning client's status: suspended or archived means paused. Nothing is stored on the source, so the state cannot drift from the client status. Shared platform knowledge sources are not affected.
  - **Sync:** after every client lifecycle change commits, `core.schedule_sync.sync_collection_after_lifecycle` re-applies the client's schedules to Temporal. It is the same after-commit hook as the automation schedules use. It never raises, and reconcile repairs any drift.
  - **Lifecycle:** reactivation is the only way back. Archive is terminal.
  - **Defence in depth:** the fire-time refusal from Lane F stays.
- **Proof:** the new `test_m41_lg_collection_schedules.py`, on real Temporal Schedules.
  - Suspension pauses A's two schedules at once, while B's keep running.
  - Temporal's own action count for A stays constant over 40 s, and nothing is collected.
  - Reactivation resumes A.
  - Archive pauses for good: reactivation is refused, and a re-sync keeps the schedules paused.
  - Red against the unfixed code.
- **Journey test 15 changed:** see "Existing tests changed".

### 11: the production run's category comes from the record

- **Cause:** `ScenarioRunner._s3_plan` wrote every calendar entry with the category "forex".
- **Fix, in `scenarios/runner.py` (`ScenarioRunner._category`):**
  - **Resolution order:**
    1. the brand's usable niche, primary first;
    2. the client's single authorized subtree;
    3. a category explicitly declared in a demo config (`DemoRunner._category_fallback`, source `demo_config`);
    4. otherwise the run HOLDs.
  - **Hold codes:** `CATEGORY_NOT_ON_RECORD`, `CATEGORY_AMBIGUOUS` (more than one authorized subtree and no niche) and `CATEGORY_UNREADABLE` (the taxonomy read failed).
  - **No partial writes:** the category is resolved before the calendar entry is written, so a held run writes nothing.
  - **Disclaimer:** the run's own classification (`is_financial`, from the brain's intent) decides the finance disclaimer. That covers the draft check, the render footer and the production package metadata (`production_package.build_package(..., financial=...)`). Unknown is treated as financial (fail closed).
  - **Content policy:** the same classification decides the finance-only rules of the deterministic content policy: the educational disclaimer and the regulated call to action. It applies in the compliance stage (`runner._s6_compliance`, stage 10 of a production run) and in the presenter script gate (`production_b9c._presenter_gate`), through `claims_adapter.policy_findings(..., financial=...)`. The stage-10 advisory assist gets the same flag.
    - The general rules always apply: actionable signals, guaranteed outcomes, link eligibility and length.
    - The default stays financial (fail closed). The Central Brain's own policy steps already used the intent's classification.
    - **Found by the journey (run R4):** the real-estate client's production run reached approval, but its content item was `failed`. Stage 10 reported "expectation failed: no blocking content-policy finding", because the policy still demanded the finance disclaimer from non-financial content. Before lane G, that content was mislabelled forex and carried the disclaimer. The first version of the fix had missed these two re-checks.
- **Legacy tenants:** `scenarios/inprocess.py` (`seed_brand`) gives the legacy forex scenario tenants a forex client authorization.
  - It goes through `TaxonomyStore.authorize`, by a synthetic seed principal, and only if the tenant has no authorization.
  - No niche is selected, so the brain context is unchanged and the Forex scenarios keep "Category: forex.".
- **Proof:** `test_11_*` (5 tests).
  - A home-workouts brand is planned, classified and drafted as home-workouts content, with no finance frame and no finance disclaimer. Its compliance stage passes as non-financial, and no stage of the run fails. These two checks were added after run R4.
  - The pure checks cover the policy split: the default and financial content keep every rule; non-financial content drops only the finance-only rules.
  - With nothing on record, the run HOLDs before anything is written.
  - One authorization is used; two authorizations HOLD as ambiguous.
  - The resolver unit cases pass.
  - The demo fallback must be explicit.
  - The disclaimer follows the classification.
- **Forex regressions:** green, in the table below.

### 7: W16/W18 output → Learning Center proposal

- **New route:** `POST /sandbox/v1/learning/proposals/from-execution`, in `memory/learning_center.py` (`from_execution_proposal`) and `sandbox/category_router.py` (`LearningFromExecutionIn`, `extra=forbid`).
  - It creates one strategy proposal (`strategy:topic_mix`) from an independently approved (GO) W16 metric report or W18 optimization proposal of the caller's own brand.
  - The topic mix, cadence, notes and note come from the human proposer.
- **The citation (`payload.source`):** built by the server and covered by the payload hash. It holds:
  - the execution, workflow, result kind and verdict (or the W18 data status);
  - the synthetic flags and the window;
  - the approval (id, decision, approver);
  - the W18 source reports;
  - the content executions that a production run measured with this W16;
  - up to 50 of the `knowledge_references` recorded for that chain, with per-level counts and the total;
  - the method, "deterministic citation … (no model)".
  - A request cannot supply the citation: the route forbids extra fields, and a plain proposal drops a forged `payload.source`.
- **Refusals:**
  - Another client's or brand's execution, or an unknown id: 404 `NOT_FOUND`, with identical bodies. Under RLS the record is absent.
  - Another workflow: 422 `NOT_CONVERTIBLE`.
  - No usable result (HELD, insufficient evidence): 409 `NOT_CONVERTIBLE`.
  - No independent GO yet: 409 `SOURCE_NOT_APPROVED`.
  - A client portal principal or a non-proposer: 403.
- **Idempotent:** a repeat returns the existing proposal with 200. There is one proposal per execution: a check, then a re-check under a transaction-scoped advisory lock inside the inserting transaction.
- **Still a proposal:** it starts PROPOSED.
  - After the merge it also follows lane H's change control: the sandbox replay, the independent recheck and the promotion checks.
  - It records origin `human`, with no declared lineage, and its base is the ACTIVE version at creation.
  - There is no automatic application, no fine-tuning and no cross-client learning.
- **Console:** the Learning Center (`/learning`) has a "Seed from an approved analytics report" card, and each seeded proposal shows its citation summary.
- **Proof:**
  - `test_7_*` (3 tests):
    - An approved W16 gives 201, with the citation and audit checks.
    - A repeat gives 200 with the same proposal.
    - Evaluation passes. The proposer cannot approve; an independent approver approves.
    - Another brand's, another tenant-wide member's and another client's request are answered exactly like an unknown id.
    - W17 gives 422; a HELD W16 gives 409.
    - A forged citation is refused or dropped.
    - An approved W18 cites its two source reports.
  - **Journey test 14b:** the run's approved W16 cites the measured content execution and its real knowledge references; the total and the levels match the database. A repeat gives 200, and the other clients get 404.

### 10: category-aware research fixtures

- **Fix:** `sandbox/intelligence_collect.py`.
  - **Vocabularies:** a `Vocabulary` is the synthetic topic set of one category: its topics, hooks, disclaimer, YouTube channel tag and metric series.
    - Three are hand-written: personal finance (the original, unchanged), real estate and home workouts. One of them is chosen by taxonomy slug, from the niche up.
    - Any other category (for example sourdough baking, running, or a category added later) gets a vocabulary built from its own names and keywords on record, nearest node first, at most 8 topics. This is `taxonomy_vocabulary`, with the key `taxonomy_keywords` and topic slugs `kw_<keyword>`. It is the approach of lane D's knowledge fixture. Its texts say they are synthetic notes and state no domain fact, figure or source.
  - **The choice (`choose_vocabulary`, pure; `fixture_vocabulary` reads the record for it):** the brand's niche, else the client's single authorized subtree, else several subtrees that share one hand-written vocabulary. With no category on record, the personal-finance vocabulary stays, labelled `default_no_category_on_record`.
  - **Refusals, never a guess:**
    - Several authorized subtrees that need different vocabularies, with no niche: `FIXTURE_CATEGORY_AMBIGUOUS`.
    - A category whose names and keywords give no usable topic: `FIXTURE_CATEGORY_UNSUPPORTED`.
    - Neither refusal counts towards the five-failure error escalation.
  - **Manual import:** labelled with the same vocabulary's topics; its own tags are kept.
  - **Recording:** the normalizer labels topics only from the run's vocabulary and records `extracted_data.topic_vocabulary`. The run's `detail.topic_vocabulary` records the key, the basis, the node and the path.
  - **Real collectors:** they stay disabled (`COLLECTOR_DISABLED`).
- **Design corrected after the merge:** the first version (`1ac2d0d`) refused every category without a hand-written vocabulary (`FIXTURE_CATEGORY_UNSUPPORTED`).
  - Run R2 showed the cost. Lane F's matrix test `test_a_suspended_clients_collection_fires_are_refused_while_other_clients_collect` failed, because its suspended client is a sourdough-baking client: after reactivation, its research fire answered `failed` instead of `collected`.
  - That refusal was a regression for every category outside the three, whose research could then only be imported by hand.
  - The correction is in product code: such a category now collects from its own taxonomy keywords. The matrix test was not changed. Lane G's own `test_10_*` tests were revised to the corrected behaviour.
- **Offline checks (no DB):**
  - **First version against the pre-lane module:** personal finance was byte-identical over 3503 items, apart from the new `topic_vocabulary` key. Real estate and home workouts gave 3480 and 3468 items; every item had at least one topic. Only the adversarial fixture line was quarantined (101 and 76 items), and only the malformed fixture items were rejected (125 and 120).
  - **Corrected version against `7288fb5`:** for personal finance, real estate, home workouts and the no-argument default, the fixture payloads and their normalization are identical (3648 normalized items compared). `topics_in` and `topic_label` agree.
  - **Sourdough baking from its keywords:** six source families over 30 days. Every live item has at least one topic of its own vocabulary, with no finance tag and no finance disclaimer.
- **Proof:** `test_10_*` (3 tests).
  - **Pure checks:**
    - each hand-written vocabulary, and the taxonomy vocabulary of the seed's sourdough lineage, across six source families;
    - every choice case: the niche, a single subtree, nothing on record, two subtrees under one vocabulary, three ambiguous pairs and an unusable category;
    - the collector guard.
  - **Hand-written vocabularies:** a real-estate brand and a home-workouts brand each collect category-correct synthetic items and trends. There are no finance topics, tags or disclaimer. An rss collector is refused with `COLLECTOR_DISABLED`.
  - **Taxonomy keywords:** a sourdough brand collects synthetic items and trends from its own keywords, with no finance topic, tag or disclaimer. Its manual import is labelled with the same topics. A brand without a niche, whose client has authorized categories that need different vocabularies, is refused with `FIXTURE_CATEGORY_AMBIGUOUS`, and nothing is stored.

### 3: promotion consent / withdraw on a foreign id

- **Fix:** `memory/category_knowledge.py` (`_not_open`). When the unchanged consent or withdraw UPDATE matches nothing:
  - an id that names none of the caller's promotions answers 404 `NOT_FOUND`. That covers another client's id, which the caller's RLS scope never sees, and an unknown id; both get the same answer.
  - the caller's own promotion in another state keeps 409 `INVALID_STATE`, with the same message.
  - The state machine is unchanged.
- **Proof:** `test_3_*`.
  - B's admin gets the same 404 for A's id and for a random id, on both routes. So does an unknown id in A's own scope.
  - A's path stays 403 for B.
  - Nothing of A's promotion changed, and nothing was audited for the refusals.
  - A's own consent works once, then answers 409. Withdraw works, then answers 409 on both routes.
  - The audit holds exactly proposed → consented → withdrawn.
- **Isolation matrix:** the two rows for this case now expect 404 and keep their oracle check.

### 6: not changed (options for the owner)

Approved automation content cannot reach `scheduled`. After a GO, only the requester may advance a production run, and for automation runs the requester is the automation runner. The options:

1. **Let the independent approver advance the run.** The approver, or a human tenant_admin of the brand, could advance it after its GO. This is the smallest change, but it widens who may act on the run, and the separation of duties for the publish-adjacent step must be re-argued.
2. **Add a deterministic system step after GO.** The run continues automatically under the runner identity, recorded as a system step. No human acts after their decision. It needs a Temporal-driven continuation, so that no request thread waits on it.
3. **Keep it requester-only and document it.** Automation content then stops at "approved", and a human requests scheduling separately.

This is a decision for the owner or L00.

## Merge with `development/dec21-home` (lanes E and H)

As the coordinator asked, `development/dec21-home` (`902c2c0`, which includes `4a02fd1`) was merged in, not rebased. The merge commit is `7288fb5`.

Conflicts were resolved keeping both behaviours:

- **`memory/learning_center.py`:** the merge keeps lane H's change control and lane G's `from_execution_proposal`.
  - `_create` runs lane G's one-proposal-per-execution check first, then lane H's correction lineage and insert.
  - The creation audit carries both lanes' details.
- **`sandbox/category_router.py`:** both models are kept, and the module's route table lists both routes.
- **Contract files:** not hand-merged. The integration side was taken and both files were regenerated. They differ from the integration branch by lane G's additions only.
- **No conflict:** `LearningCenterView.tsx` and `category-intel.ts` merged cleanly.

The post-merge failures came from lane G's own changes, not from the merge:

- **Run R2:** lane G's first finding 10 design. The failing drill was already in lane G's base (lane F, `f443faa`), but the matrix had not been re-run after the finding 10 edit, before the merge. It was corrected in product code (`1f5d041`, see finding 10).
- **Run R4:** the journey's first run with lane G's changes found the finding 11 content-policy gap and a mistake in lane G's own edit of journey test 15. Both were fixed (see finding 11 and "Existing tests changed").

## API changes (contract regenerated, not hand-edited)

- `POST /sandbox/v1/learning/proposals/from-execution`: **new**. It answers 201, or 200 for an idempotent repeat; refusals are 403, 404, 409 and 422.
- `POST /sandbox/v1/intelligence/briefs/{brief_id}/review`: now documents 409 (`BRIEF_NOT_REVIEWABLE`, `REQUESTER_UNKNOWN`) and 403 `SELF_APPROVAL`.
- `BriefOut.requested_by`: a new optional field.
- `POST /sandbox/v1/clients/{tenant_id}/promotions/{promotion_id}/consent|withdraw`: 404 for a foreign or unknown id. 404 was already documented, so the schema did not change.
- The research collection run's `detail.topic_vocabulary`: it sits inside the existing free-form `detail`, so the schema did not change.

The contract was regenerated with `apps/backend/.venv/Scripts/python.exe apps/backend/scripts/export_openapi.py` and `npm run gen:api` (in `apps/frontend`, no `npm install`).

## Existing tests changed and why (no assertion weakened)

| File | What changed | Why |
|------|--------------|-----|
| `test_m41_e2e_three_client_journey.py` | **Test 15:** it asserted that the suspended client's Temporal Schedule kept firing. It now asserts that the schedule is paused at once and that Temporal's own action count is unchanged after 35 s. The "nothing collected" checks (API and DB) and the "other clients keep collecting" check are unchanged. The helper `_temporal_recent_actions` was replaced by `_temporal_schedule_state`. **New test 14b**. The first version of the test 15 edit read the suspended client's source id before the loop over the other clients, which reuses the same variable. Its "nothing collected" check then asked for another client's source and got a correct 404 (run R4). The source id is now read again after the loop, as lane F had it | The old assertion was the finding 8 defect's behaviour; the new check is stronger. Test 14b covers finding 7 |
| `test_m41_isolation_matrix.py` | The rows `promotions/consent-other-id` and `promotions/withdraw-other-id` now expect 404 `NOT_FOUND` instead of 409 `INVALID_STATE`; their oracle check is kept. The docstring and comment are updated. The finding 13 test was added | Finding 3 is that behaviour. The oracle check still proves that the owner's id is answered exactly like an id that names nothing |
| `test_m37_knowledge.py` (`c` fixture), `test_m38_scheduler_db.py` (`world`), `test_m38_e2e_three_clients.py` (`world`) | Setup only: each world records the forex category through the platform taxonomy API (`tests/m41lg_support.authorize_category`). No assertion changed | These worlds' production runs relied on the hard-coded "forex". Without the category on record they now HOLD with `CATEGORY_NOT_ON_RECORD`, which is the fix working. This was observed: 3 failures before the setup was added |

## Commands and observed results

Every backend command ran from the worktree root, one at a time, on the lane's ports. Before each launch, at least 2.5 GB of free RAM was confirmed:

```
BN_CI_PG_PORT=55781 BN_CI_TEMPORAL_PORT=57581 ./dev.sh test backend src/brain_nexus/tests/<files>
```

Logs are in `.run/m41-lg/` (git-ignored).

Before the merge (lane G code only):

| Run | Files | Observed |
|-----|-------|----------|
| t1 | `test_m41_lg_journey_fixes.py` (findings 12, 9) | 4 failed, 3 passed. A test helper listed briefs with `limit=200`, above the API maximum of 100. The helper was fixed |
| t2 | same | **7 passed** |
| t3 | `test_m40r_intel_analysis.py test_m40_intelligence_hub.py` | **41 passed** |
| t4 | `test_m41_isolation_matrix.py`, with the finding 13 test | 1 failed, 114 passed. The new test's leak check matched `media_assets.expires_at`, which is the retention date; the check was narrowed to URL material |
| t5 | `test_m41_isolation_matrix.py -k cloudinary_owner_preview` | **1 passed** |
| t6 | same, against the unfixed router (red check) | 1 failed, as expected: 503 `MEDIA_STORE_NOT_CONFIGURED` from the grant-file governor |
| t7 | `test_m41_content_api.py test_m41_lb_cloudinary_db.py` | **21 passed** |
| t8 | `test_m41_lg_collection_schedules.py` | **1 passed** (128.53 s) |
| t9 | same, against the unfixed code (red check) | 1 failed, as expected: the schedules were still active after the suspension |
| t10 | `test_m40r_intel_schedules.py test_m40r_intel_collect.py test_m41ld_acquisition.py` | **79 passed** |
| t11 | `test_m38_client_maturity.py test_m40_pb_automation_db.py test_m37_multiclient.py`, before finding 11 | **42 passed** |
| t12 | `test_m41_lg_journey_fixes.py test_m37_knowledge.py test_m38_scheduler_db.py`, with finding 11 but before the world setup | 3 failed, 21 passed (63.63 s). The failures were the expected `CATEGORY_NOT_ON_RECORD` holds in the two worlds that relied on the hard-coded forex |
| t13 | `test_m37_knowledge.py test_m38_scheduler_db.py test_m37_multiclient.py test_m38_client_maturity.py` | **47 passed** (91.31 s) |
| t14 | `test_b7h_scenarios.py test_b8f_demo.py test_b9c_production_runs.py test_fm3_production_db.py test_home_c_production_api.py test_home_c_package.py test_home_c_demo_packages.py test_m41_content_api.py test_m41_portal_access.py` | **140 passed** (803.95 s) |
| t15 | `test_m38_manual_takeover.py test_m39_approvals.py test_m39_onboarding.py test_m40_pb_automation_db.py test_m41_migration_0042.py test_fm2_routing_coverage.py test_home_b_pipeline_db.py test_m37_presenter_orchestration_db.py test_m38_presenter_pipeline_db.py test_m39_e2e_scenarios.py test_m39_media_production.py` | **159 passed** (2187.77 s). It started before the finding 7 and 10 edits |

After the merge (`7288fb5`), with the finding 10 correction (`1f5d041`) and the finding 11 content-policy fix:

| Run | Files | Observed |
|-----|-------|----------|
| R1 | `test_m41_lg_journey_fixes.py`, on the merge | **19 passed** (48.94 s) |
| R2 | `test_m41lh_change_control.py test_m41ld_learning.py test_m41ld_knowledge.py test_m41_isolation_matrix.py`, on the merge | 1 failed, 137 passed (38.31 s). The failure was lane F's suspended-client drill `test_a_suspended_clients_collection_fires_are_refused_while_other_clients_collect`: after reactivation, the sourdough client's research fire answered `failed`. Cause: lane G's first finding 10 design. Corrected in product code (`1f5d041`); the test is unchanged |
| R2b | `test_m41_lg_journey_fixes.py test_m41_isolation_matrix.py`, with the finding 10 correction | **134 passed** (65.82 s) |
| R3 | `test_m40r_intel_collect.py test_m40r_intel_analysis.py test_m40_intelligence_hub.py test_m40r_intel_schedules.py test_m41_lg_collection_schedules.py test_m41ld_acquisition.py test_m41lh_change_control.py test_m41ld_learning.py test_m41ld_knowledge.py` | **144 passed** (322.38 s) |
| R4 | `test_m41_e2e_three_client_journey.py`, its first run with lane G's changes | 8 failed, 9 passed (314.05 s). Two causes. (1) Tests 09 and 10: the real-estate client's content items were `failed` at stage 10, the finding 11 content-policy gap (see finding 11); tests 11 to 14b then failed on their missing prerequisites. (2) Test 15: lane G's own edit read the wrong source id (see "Existing tests changed"). Both were fixed; no assertion was weakened |
| R5 | `test_m38_e2e_three_clients.py` (the world-setup change) | **1 passed** (710.93 s) |
| R6 | `test_m41_content_api.py test_m41_lb_cloudinary_db.py test_m37_knowledge.py test_m38_scheduler_db.py test_m37_multiclient.py test_m38_client_maturity.py test_m40_pb_automation_db.py`, on the merged code | **75 passed** (150.87 s) |
| R7 | `test_b7h_scenarios.py test_b8f_demo.py test_b9c_production_runs.py test_fm3_production_db.py test_home_c_production_api.py test_home_c_package.py test_home_c_demo_packages.py test_m41_portal_access.py` | **126 passed** (627.71 s). It started 10 s before the content-policy fix was saved, so which version its imports loaded is not certain. Its forex runs behave the same under both |
| R8 | `test_m41_lg_journey_fixes.py test_m41_e2e_three_client_journey.py`, with both fixes | R8_RESULT |

Other checks:

| Command | Observed |
|---------|----------|
| `./dev.sh test contracts`, before and after the merge, and after the finding 10 correction | ok, ok, ok (exit 0) |
| `python -m compileall apps/backend/src/brain_nexus`, after the merge | exit 0 |
| `python -m py_compile` on every file changed after the merge | exit 0 |
| Offline comparison of the fixture collector and normalizer against `7288fb5` (finding 10; no DB, no network) | Identical for the hand-written vocabularies and the default: 3648 normalized items |
| `npm run typecheck` (`apps/frontend`), before and after the merge | exit 0 |
| `npx eslint` on the changed frontend files and the new spec, before and after the merge | exit 0 |
| Node-only unit specs, through a git-ignored Playwright config with no web server (`apps/frontend/.run/`) | Before the merge, `m41-lg` + `m41-ld`: **28 passed**. After the merge, `m41-lg` + `m41-ld` + `m41-lh` + `m41-le`: **45 passed** (4 + 24 + 7 + 10) |
| Browser Playwright specs | **Not run.** They need a production build and two servers. The new card makes no request on load, and the brief card's new line has its own test id |
| `./dev.sh test security`, with the files staged | `secret scan: ok (0 finding(s))` before each commit |
| r8 (`test_m41_lg_journey_fixes.py` + `test_m41_e2e_three_client_journey.py`), first run at the 2026-12-24 laptop checkpoint | Stopped after 28 passes (not a result) |
| r8 rerun after the checkpoint (`.run/m41-lg/r8b_lg_module_journey.log`) | **1 failed, 35 passed**: `test_14b` hit a 500. `from_execution_proposal` passed a plain SQLAlchemy `Row` to `row()`, which needs a mapping (`.mappings()` was missing; introduced in `1ac2d0d`). Fixed in the product code; no test changed |
| r8 after the fix (`.run/m41-lg/r8c_after_mappings_fix.log`) | **36 passed, 0 failed** (6:30) |

## Limitations

- **Everything is synthetic:** mock providers, fixture collectors, the Cloudinary fake transport, synthetic observations and synthetic approvers. Nothing here is evidence for a gate.
- **Finding 11, persistent data:** a brand with no niche, whose client has no authorized taxonomy, now HOLDs its production runs with `CATEGORY_NOT_ON_RECORD`. That lasts until the Super Admin authorizes a category or the client selects a niche.
  - The persistent sandbox (`bn_sandbox_dev`) was not touched or inspected here, so which of its brands would hold is not known.
  - `run_scenarios.py --allow-persistent-sandbox` authorizes forex for a scenario tenant only if that tenant has no authorization.
- **Finding 11, classification:**
  - Finance is decided by the Central Brain's deterministic intent rules. They treat "market" and "markets" as finance terms, a pre-existing limitation.
  - The media-jobs API's `content_package` job is an explicit request that carries no classification. It still builds its package with `financial: True`, the fail-closed default. Production runs build their package in-process with the run's classification.
  - `claims_b8b._proposal_problem` still vets proposed replacement text with the financial rules, apart from the disclaimer rule. This is pre-existing and stricter, and it was not changed.
  - The creative lab's copy and QC checks (`media/creative/brief.py`, `media/creative/qc.py`) also still check with the financial rules, after appending the finance disclaimer. Pre-existing, stricter, unchanged.
  - The scenario runner's negative probe (`runner.py`, the injected guaranteed-return claim) keeps the default, financial.
- **Finding 10:**
  - Only three vocabularies are hand-written. Other categories get topics from their taxonomy keywords, which are only as good as the keywords on record and carry no domain facts, by design. More hand-written vocabularies are PROPOSED.
  - A keyword topic's label comes from its slug, so punctuation is lost: "Food & Beverage" is labelled "Food beverage".
  - Forex brands get the personal-finance vocabulary. A forex-specific vocabulary is PROPOSED.
  - The items API's `topics_in` default stays personal finance.
- **Finding 7:**
  - A repeat for the same execution returns the existing proposal, even with a different mix, and even when that proposal was HELD by lane H's change control. A held one is corrected through the plain create route with `corrects_proposal_id`, which carries no server-built citation.
  - Lane H's lineage kinds do not include executions. The citation therefore lives in `payload.source`, and the replay does not re-check the cited knowledge items' trust. That is a possible follow-up (PROPOSED).
  - A platform admin may seed within a client's brand, consistent with the from-memory route.
  - No agent consumes ACTIVE strategy versions yet (unchanged).
- **Tests that accept holds:** `test_m37_multiclient` and `test_m38_client_maturity` accept HELD production runs. Their runs now hold with `CATEGORY_NOT_ON_RECORD`, and both passed.
- **Not re-run after the merge:** the t15 set (`test_m38_manual_takeover.py` … `test_m39_media_production.py`, 2187.77 s) ran before the merge, before the finding 7 and 10 edits, and before the finding 11 content-policy fix. Its runs are forex runs, classified financial, for which the policy fix changes nothing. Every other pre-merge set was re-run after the merge (R1 to R8).
- **Review:** independent human review is still required (Definition of Done).

## Rollback

Revert the lane G commits on `feat/M41-LG-journey-fixes`. To undo the integration as well, revert the merge commit `7288fb5` with `-m 1`. There is no migration and no data change, so the previous behaviour returns exactly.

Per finding:

- **12:** `review_brief` and `_brief`.
- **9:** `_require_active_client` in `run_analysis` and `generate_brief`.
- **13:** `_media_store(db=..., owner_check=...)`.
- **8:** the status-derived desired state and `sync_collection_after_lifecycle`.
- **11:** `runner._category`, `seed_category` and the `financial` parameters, together with the test-world setup.
- **7:** the route and `from_execution_proposal`. Existing proposals keep `payload.source`, which is data only.
- **10:** the vocabularies. Existing items keep `topic_vocabulary`, which is data only.
- **3:** `_not_open` and the two matrix rows.

The regenerated `packages/contracts/openapi.json` and `generated.ts` are reverted with the code.
