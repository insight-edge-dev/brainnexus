# FM-3 — Central Brain as one orchestration system (final mission lane fm-3-brain; sandbox, pre-T00)

Status: IMPLEMENTED + TESTED (AI agent, mock mode and injected fakes only), REVIEW_PENDING (named independent human
reviewer required). `live_validated = false`: no real provider call was made. Production HOLD, live publishing OFF,
real cap 0. Nothing here publishes, spends, approves or presents synthetic output as AI output.

## What changed
| Area | Change | Where |
|---|---|---|
| Mock answers (known issue) | The generic `MockAdapter` answer (smallest schema instance) failed every brain task, so `mock` mode silently fell back to deterministic output. `SyntheticAnswerHandle` replaces only a *synthetic* answer of provider `mock` carrying the adapter's own `mock-req-` reference by the task's schema-valid synthetic template; it then goes through the real guard → pydantic → evidence-provenance → semantic-check → repair path. Real (non-synthetic) answers, other providers and scripted test answers are never touched. `BrainProvenance.answer_source` = `deterministic_fallback` \| `mock_synthetic_template` \| `mock_adapter` \| `provider`. Opt-out: `run_brain_task(..., mock_answers=False)`. | `intelligence/mock_answers.py`, `intelligence/base.py` |
| Defect | `Selection.capability_id` accepted only `C\d{3}`; the registry also has `O\d{2}` and `V\dC\d{2}` ids, so the deterministic agent-selection fallback **raised** for W06. Pattern widened (validation is still the registry candidate check). | `intelligence/tasks.py` |
| Production run tasks | Stage 1 runs research planning, stage 5 goal decomposition + agent selection (multi-agent coordination) with the proposal admitted only by `admit_delegation` (= `CentralRegistry.authorize_step`), stage 19 optimization proposals from the recorded W16 metrics (never applied). All advisory, recorded under `provenance.advisory_tasks`; the executed plan stays the deterministic registry plan (`coordination.plan_changed_by_model = false`). | `production_b9c.py`, `production_b9c_ai.py` (`PRODUCTION_TASKS` + `AUX_TASKS`; the real gate checks routes for all of them) |
| Provenance end to end | Every stage provenance has `origin`: `real_provider` \| `mock_provider` \| `deterministic` \| `human_approved_knowledge` (stage 7) \| `human_decision` (stage 16) \| `recorded_observations` (stage 18); task stages add `answer_source` and `knowledge_basis` (human-APPROVED item ids supplied by code). | `production_b9c*.py` |
| Duplicate detection | Stage 7 evidence `duplicate_detection` (objective/draft prior-content duplicates from the B7-F finalize summary; INFO only). | `production_b9c.py`, `scenarios/retrieval_adapter.py` |
| "What the AI is doing" | `ProductionRunOut.activity` (typed `ProductionRunActivity`, snake_case, lists instead of keyed maps): `phase`, `headline`, `current_stage`, `active_component`, `active_task_kind`, `active_roles[]` (plan steps: step/role/capability/status), `workflow_id`, `workflow_execution_id`, `latest_output` (summary, provenance kind, origin, ai_generated), `required_action` (independent approval with endpoint + SELF_APPROVAL rule, or recorded observations), `holds[]`, `budget` (mock reserved/used units, mock/real requests, real spent, ceiling, `real_spend_authorized=false`), `status_counts[]`, `origin_counts[]`, `ai_generated_stages`, `model_authority` (constant `false` for approve/publish/spend/scope + guard finding count), `ai_mode`, `recovery_endpoint`. `ProductionRunSummary.status_counts[]` added next to the old `counts` map. | `production_b9c.py` |
| Bounded recovery (W24) | `POST /sandbox/v1/production/runs/{run_id}/recovery` (ProductionRecoveryRequest {trigger, requested_action assess\|resume\|rollback, note?} → 202 ProductionRecoveryOut {run_id, subject_execution_id, recovery: RecoveryEventResult, decided_by_this_run=false}). Requester only, `Idempotency-Key` required, only for a FAILED/HELD run with a generation execution; it calls the EXISTING `/sandbox/v1/recovery/events` with the caller's credentials (role check, recovery-claim uniqueness, classification, human approval all there) and records a `handoff` event + `brain.production.recovery` audit. Nothing is retried or published. | `production_b9c.py`, `production_b9c_router.py` |

## Capability → runtime path (verified in code)
Goal interpretation `intent.classify/normalize` (every brain submit, incl. the production generation run) · task
decomposition + agent selection + multi-agent coordination: production stage 5 (above) and the deterministic planner ·
research planning stage 1 · opportunity discovery 2 · topic prioritization 3 (calendar policy decides) · brand strategy 4
· content planning: calendar + W06/W08/W09/W10 generation run (stage 5/6) · creative direction 11 · knowledge + memory
retrieval, semantic similarity: stage 7 + B7-F context item (`memory/retrieval.py`) · duplicate detection: finalize
(service.py B7-F block) + claims pipeline + stage 7 summary · evidence-based claim matching: `claims_b8b` (run steps,
stage 9) · financial compliance assistance 10 · content evaluation 15 · feedback analysis: W16 stage 18 (recorded
observations) · optimization proposals: W18 + stage 19 task · prompt optimization W21 `/sandbox/v1/prompts/optimizations`
(prompt_pipeline) · Agent Factory W22 `/sandbox/v1/factory/proposals` (factory_pipeline) · bounded recovery W24
`/sandbox/v1/recovery/events` + the new production recovery endpoint. All model tasks go through `StageAI` /
`run_brain_task` → execute handle (mock reservation + `BudgetedHandle`, or `RunExecuteHandle` behind every real gate).

## Requirement mapping (mapping only)
QA501-Q08-01/02, QA501-Q07-02 (output guard, instructions as data), QA501-Q06-01/02 (claims UNVERIFIED, model is not
corroboration), R16-02 (separation of duties), ADR-0017/0020/0029/0040 (proposed). Task T06.

## Tests
`tests/test_fm3_brain.py` (DB-free, 37): all 12 tasks + claims pipeline pass the mock path without fallback; opt-out
restores the old fallback; real/scripted/other-provider answers never substituted; StageAI mock mode for every task
(reservation + settle, `kind=mock`); model output cannot approve/publish/spend/change scope (fields stripped and
audited; directives refused → deterministic, never AI output); forged A29/C040 selection denied by registry policy;
activity (waiting, running, finished, budget, origins, wire rules); metric points. `tests/test_fm3_production_db.py`
(DB-backed): whatsapp mock run (validated mock stages, advisory tasks, admission, activity), recovery refusals and
the W24 hand-off after an independent rejection, real mode fail-closed visible in activity.
Expected-value change: `test_b9c_production_ai::test_deterministic_mode_never_reserves` gains inputs for the three new
stage tasks.

## Limits / not done
* Mock answers are the deterministic template routed through the provider path: they prove parsing/validation, not
  model quality. Real answers need the external gates (owner-verified routes + prices, APPROVED cap, staging
  authorization, billing approval, named human operator).
* `activity.budget` covers the production stages' own tasks; the generation run's step reservations stay on its
  execution. Brain execution responses (`/sandbox/v1/brain/executions/*`, service.py) do not get an activity block
  (shared file; not changed).
* W21/W22 are reachable through their own endpoints; the production run does not auto-trigger them (each needs a
  named human decision and would create an execution on the caller's behalf).

## Rollback
Revert the lane commits: delete `intelligence/mock_answers.py`, the two test files and this doc; revert the hunks in
`intelligence/base.py`, `intelligence/tasks.py`, `production_b9c*.py`, `scenarios/retrieval_adapter.py`,
`test_b9c_production_ai.py`. No migration, no data.

## Purpose routing (request from fm-2-ai)
Every brain-task provider request now carries `options["purpose"]` (`ModelTask.purpose`, set by `run_brain_task` from
`evaluation.TASK_PURPOSE` + `claims_tasks.CLAIMS_TASK_PURPOSE`: claim mapping → `financial_claim_extraction`, revision
proposals → `compliance_assistance`). The gateway resolver (`provider_setup.configure_gateway` →
`model_routing.resolve_purpose`) uses the OWNER_VERIFIED purpose route and strips the option before any adapter;
without one, generic (operation, complexity) routing applies. The StageAI router keeps the request's purpose.
Legacy `skills.py` tasks (brief/draft) have no purpose (generic routing; shared file not changed).
