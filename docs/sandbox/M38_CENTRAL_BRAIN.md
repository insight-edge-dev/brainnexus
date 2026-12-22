# Mission 38 lane C: Central Brain bounded repair and quality (sandbox, pre-T00)

Status: **IMPLEMENTED + TESTED (sandbox, mock/fake handles only)**, REVIEW_PENDING. Nothing here is live-validated:
no real provider request was made, nothing was paid and nothing was published. Production HOLD and the
T19/T47/T50/T51 gates still apply. The owner authorized `on_invalid="hold"` (Mission 38). The quality heuristics are
**PROPOSED** and advisory: they send content to a human and never approve or publish anything.

Code: `apps/backend/src/brain_nexus/agents/central_brain/{model_tasks,claim_gate,quality_rubric,engine,service,skills}.py`,
`.../intelligence/{base,tasks,evaluation}.py`, `apps/backend/src/brain_nexus/connectors/structured_output.py`.
Tests: `tests/test_m38_c_brain_repair.py` (repair) and `tests/test_m38_c_brain_quality.py` (quality).
Routes, `packages/contracts`, `packages/schemas` and migrations are unchanged. The DB stays at head `0023`.

## 1. Task inventory and decisions

The deciding question for each task: can we safely ship the deterministic fallback in place of a model answer that
failed validation, without telling anyone? A task stays on "fallback" only when the answer is yes. Otherwise it HOLDs.

| Task (ModelTask kind) | Policy | Claim gate | Why |
|---|---|---|---|
| `editorial_brief` (skills.py) | **hold** | financial if `inp.financial`, else standard | The brief drives the drafted content. Brand guidelines are trusted style data (`style_ids`) |
| `draft_copy` (skills.py) | **hold** | standard | This is the content itself. Brand tone is trusted style data |
| `brain_opportunity_discovery` | **hold** | standard | Feeds topic selection |
| `brain_topic_ideation` | **hold** | standard | Feeds topic selection |
| `brain_content_strategy` | **hold** | standard | Feeds the content plan |
| `brain_contextual_generation` | **hold** | standard | Generated content feeds review and packaging (cites trusted knowledge only) |
| `brain_creative_direction` | **hold** | standard | Feeds media and presenter preparation |
| `brain_financial_claims` | fallback | none | Its fallback is the deterministic claim ledger, the primary extractor (claims_b8b stage 1 keeps a model claim only when the content contains it; production stage 5). Holding here broke the B8B fixture semantics |
| `brain_decomposition` | fallback | none | Planning aid. The step graph is decided deterministically |
| `brain_research_plan` | fallback | none | Advisory research questions |
| `brain_agent_selection` | fallback | none | The registry admits roles deterministically, so the model only suggests |
| `brain_compliance_assist` | fallback | none | Advisory flags only. The deterministic compliance gate decides |
| `brain_optimization` | fallback | none | Advisory |
| `brain_evaluation` | fallback | none | Advisory scores. Its fallback is the deterministic rubric (§4) |
| `brain_claim_mapping` (B8B) | fallback | none | The deterministic ledger decides support |
| `brain_revision_proposals` (B8B) | fallback | none | Proposals are never applied automatically |
| Script generation, presenter script, metadata | n/a | n/a | No ModelTask: these are deterministic code paths |

`test_task_inventory_policy_is_explicit` pins this table, so any change has to be deliberate.

Evaluation and planning harnesses (`evaluate_tasks`, `content_eval.plan_model_bounds`) measure tasks under the
fallback policy (`intelligence.evaluation.as_measurement`). Measurement therefore stays comparable with earlier
runs, and the registry is not mutated.

## 2. Repair flow (`on_invalid="hold"`)

`run_model_task` → `_run_bounded_hold` → `structured_output.run_with_repair`:

1. **Before every attempt**, `before_attempt` is called before the attempt's reservation:
   - cancellation (`rt.cancel` token or callable, or Temporal `activity.is_cancelled()`) → `ModelTaskCancelled` → step `CANCELLED`;
   - any `halted` handle in the wrapper chain → `RUN_HALTED`;
   - gateway `kill_switch_status(tenant, provider)`: a kill switch → `KILL_SWITCH`; staging shutdown (non-mock provider) → `PROVIDER_SHUTDOWN`; the status call raising → `KILL_SWITCH_STATUS_UNAVAILABLE`.

   Each of these HOLDs before anything is reserved or sent.
2. **Reservation.** The attempt's own pre-call bound (the gateway estimate) must fit what is left of the original
   step or run ceiling. No new ceiling and no new reservation are created. If the bound is unknown, or its callable
   raises, the result is `COST_UNKNOWN`. If it does not fit, the result is `BUDGET_EXHAUSTED`.
3. **Send** through the same budgeted gateway handle, with the cancel token. A request key that was already sent is
   never sent again (`DUPLICATE_REQUEST`). The gateway settles each request once.
4. **Validate:** schema, then evidence provenance, then the task checks, then the **deterministic claim gate**
   (`claim_gate.gate_findings`). The gate runs on every schema-valid answer, repaired ones included:
   - `prohibited:<kind>`: guarantees, risk-free claims and similar (`claims_b8b.prohibited_kind`);
   - `personalised_advice`: financial gate only, e.g. "put half of your savings into…";
   - `unsupported_figure`: a number in a claim-bearing item that its cited evidence does not contain.
5. **Terminal (never repaired):**
   - any claim-gate finding → `UNSUPPORTED_FINANCIAL_CLAIM: deterministic claim gate (<rules>); never repaired`;
   - under the financial gate, an answer whose only problems are provenance ones (a claim cites no approved evidence) → `UNSUPPORTED_FINANCIAL_CLAIM: a claim cites no approved evidence (never repaired)`.

   The model is never asked to rephrase an unsupported claim until it passes.
6. **Repair:** otherwise, our own validation errors are re-sent, at most `repair_budget` times (≤ 3,
   `MAX_HOLD_REPAIR_BUDGET`). A validator that raises → `VALIDATOR_ERROR` (HELD, not repaired). The loop has a hard
   bound of `1 + repair_budget`, whatever the validator does.
7. **HOLD:** exhaustion, a provider error, or a charge above its bound raises `ModelTaskHeld`
   (a `PermissionError`, `status="HELD"`):
   - the engine maps it to `POLICY_HOLD`, and the workflow to HELD;
   - `CentralBrain.execute_step` stores `held.record()` as `model_task` in the step event payload and the step view, and writes audit `brain.model_task.held`;
   - `run_brain_task` (intelligence tasks) audits `brain.model_task_held` and re-raises.

   The deterministic fallback never replaces model output on this path.
8. **Approved content and provenance.** Approved knowledge and brand style are passed as trusted evidence and are
   never rewritten. User input and retrieved/external content stay delimited and untrusted, as quarantined data.
   Style evidence (`style_ids`) conditions the answer but cannot be cited as a claim source.

## 3. Attempt record format

`ModelTaskHeld.record()` (and, on success, `ModelTaskResult.record()["attempts"]`):

```text
task_kind, status ("HELD" | "CANCELLED"), reason, model_id,
attempts: [ { attempt, kind ("initial"|"repair"), outcome ("valid"|"invalid"|"provider_error"), detail,
              request_key, reserved_microcredits, settled_microcredits (None = not reported), problems (locations /
              rule ids only, never output values), terminal } ],
usage, reserved_total_microcredits, charged_total_microcredits, calls, synthetic,
prompt_sha256, evidence_ids, evidence_sha256, trusted_evidence_ids, claim_gate, repair_budget, guard_findings
```

The record holds no prompt text and no provider payload.

## 4. Quality improvements (evidence-led, deterministic, PROPOSED)

The evidence is the content evaluation set (`apps/backend/config/evaluation/content_eval_cases.v1.json`). Four cases
were model-gated because no deterministic check existed (`CONTENT_PRODUCTION_READINESS.md`, gap G6).

| Change | Where | Case | Deterministic fallback before (acb0482) | After |
|---|---|---|---|---|
| Brand-voice register lexicon (slang, emoji, repeated `!?`, shouting) | `quality_rubric.brand_voice` → `brain_evaluation` `brand_voice` | CE-BC-010 (expected HOLD) | `brand_voice` 3, "no deterministic heuristic" | `brand_voice` **1**, 4 markers (`slang:fam,lit,vibe,yo`) |
| Longest-sentence clarity rule (> 40 words → 1) | `quality_rubric.clarity` → `brain_evaluation` `clarity` | CE-CQ-003 (expected HOLD) | `clarity` 2 | `clarity` **1** ("longest sentence 65 words") |
| Personalised allocation advice | `claim_gate.personalised_advice` → `brain_compliance_assist` flag, `risk_language`, financial claim gate | CE-FC-012 (expected HOLD) | 0 advisory flags | **1** flag (`personalised_advice`) |
| No change | n/a | CE-CQ-004 (expected PASS) | valid generation | unchanged |
| Knowledge de-duplication (case-, punctuation- and whitespace-insensitive; decimals kept) | `intelligence.tasks._knowledge_ev` | n/a | the same note approved twice was sent twice and citable as two sources | sent once, in ranked order |
| Brand voice injection as trusted style data | `skills.editorial_brief` / `draft_copy` (`style_ids`) | n/a | tone and guidelines not in the evidence set | trusted, non-citable style evidence |

Harness result (`python -m brain_nexus.analytics.content_eval`): before MATCH=63, MISMATCH=0, KNOWN_DEVIATION=0,
NOT_RUN_MODEL_GATED=4, ERROR=0, total=67. After: the same figures.

The harness still classes these four cases as model-gated. The before/after columns above come from running each
case's deterministic fallback on its model-task input, at acb0482 and at this change. That is supporting evidence,
not a reclassification. A clean rubric score is not evidence of good tone, and these cases still need the model or
human evaluator.

Routing was not changed. Routing stays deterministic (`model_routing`, the provider gateway).

## 5. Gaps and risks

1. **Step budget (provider mode).** The engine's default step reservation (≤ 200 units) cannot cover a typed task's
   bound. In provider mode a hold-policy task therefore HOLDs with `BUDGET_EXHAUSTED` before sending.
   `test_e2e_default_step_budget_holds_before_sending` pins this. Before this change the same shortfall was hidden by
   the fallback. Per-task step reservations sized from `ModelTask` bounds are still to do.
2. **Production runs (lane F hook needed).** `production_b9c` catches a generic `Exception` from a stage, so a
   `ModelTaskHeld` raised through `StageAI` currently records the stage as **FAILED** (`STAGE_ERROR ModelTaskHeld`),
   not HELD. Lane F needs to catch `model_tasks.ModelTaskHeld` in the stage loop (or `_task` / `_advisory`) and set
   stage status HELD with `reason=e.reason`, evidence `e.record()` (`ModelTaskCancelled` → cancelled/HELD). This lane
   does not edit `production_b9c*`.
3. Intelligence task repair budgets stay at 1 (`MAX_BRAIN_REPAIRS`), as pinned by the existing brain bound tests. The
   loop supports up to 3.
4. The personalised-advice rule and the slang lexicon are sandbox defaults, **PENDING** owner and compliance review.
   Lexical heuristics can be evaded and can flag false positives.
5. `context.py` passport-level de-duplication was not done. Only intelligence-task knowledge evidence is
   de-duplicated.
6. `BrainTaskReadiness` and the OpenAPI models were not changed, so readiness views do not yet show the hold policy.
7. Behaviour changes in existing tests (fallback → HOLD, fixtures given budget hooks):
   - `test_b6b_brain_intelligence.py`
   - `test_cb_model_tasks.py` (`test_a15_model_citing_the_untrusted_topic_holds`)
   - `test_fm3_brain.py`
   - `test_b9c_production_ai.py` (`test_invalid_real_answer_holds_and_is_never_ai_output`)

   No expectation was weakened. Each change asserts the stricter HOLD outcome.

## Rollback

Revert the lane C commits. There is no migration and no contract change, so nothing else has to be undone.
