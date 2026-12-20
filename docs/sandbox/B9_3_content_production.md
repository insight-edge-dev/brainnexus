# B9-3: Central Brain content-production runs (sandbox, pre-T00)

**Status:** IMPLEMENTED + TESTED (lane, mock mode + fake real handle), REVIEW_PENDING (named independent human
reviewer required). live_validated = false: no real provider call was made. Production HOLD, live publishing OFF,
real cap 0. Nothing here publishes, spends, approves, or presents synthetic output as AI output.

## What
The Central Brain now coordinates a complete content-production run itself (before: an external runner drove the
14 demo stages over the API).

* `agents/central_brain/production_b9c.py`: `ProductionCoordinator`, 19 stages: 1 research (W02/W03) · 2 opportunity
  discovery · 3 topic selection · 4 content strategy · 5 agent delegation (deterministic registry plan + the
  W06/W09/W08/W10 generation run) · 6 script/copy · 7 brand memory retrieval · 8 claim extraction · 9 evidence matching
  (the run's `claims_b8b` report) · 10 compliance assistance · 11 creative direction · 12 image generation (gateway
  image task) · 13 voiceover (gateway speech task; video pipelines only) · 14 video composition / local rendering ·
  15 content evaluation · 16 independent approval · 17 W14 scheduling preparation · 18 W16 performance analysis ·
  19 W18 optimization proposal. Pipelines: `whatsapp` W06, `shorts` W09, `longform` W08, `static` W10, `carousel` W10.
* Stage status: PENDING / PASS / HELD / BLOCKED / FAILED / WAITING / NOT_APPLICABLE, with reason, evidence, artifact
  names, media references (sha256 + MIME) and **provenance** `deterministic | mock | real` (`real` carries provider,
  model and the provider request ref; `ai_generated` is true only for `real`).
* Waiting points: stage 16 waits for an INDEPENDENT approver deciding through the existing
  `POST /sandbox/v1/approvals/{id}/decision` (the run never decides; the requester is refused `SELF_APPROVAL` there);
  stage 18 waits for recorded observations (`advance` with `observations`, the `synthetic` flag preserved), then for
  the W16 report's independent decision. Stage 19 W18 is HELD on synthetic-only evidence.
* Durability: the run is a row of the Central Brain execution projection (`brain_executions`, forced RLS) with
  `objective.kind = production_run_b9c`; every stage appends a `step` event (append-only) + HMAC-chained audit
  (`brain.production.stage`); each downstream workflow keeps its own Temporal-backed execution. Status RUNNING while
  open; terminal PREPARED (W14 prepared, not published) / HELD / FAILED. Idempotent (`Idempotency-Key`, same key +
  different body => 409). `advance` resumes from the first unfinished stage; one in-process lock per run (`RUN_BUSY`).
* `production_b9c_dispatch.py`: stages call the EXISTING endpoints in-process through the app's own ASGI stack with
  exactly the caller's credential headers (Authorization, or Cookie + Origin), so every authN/authZ, scope, role,
  idempotency and gate check applies unchanged. No HTTP client dependency, no network, no minted token.
* `production_b9c_ai.py`: `StageAI` runs stages 2, 3, 4, 8, 10, 11, 15 through `intelligence.run_brain_task`:
  mock = `ProviderGateway.reserve` on `mock` + `BudgetedHandle` + settle; real = only if `ai_mode=real`, a positive
  `max_microcredits` AND `staging_eval.real_run_refusals` is empty, then `RunExecuteHandle` (per-request gateway
  reservation, ADR-0017 order, staged limits) + owner-verified purpose route. Any refusal => deterministic fallback,
  refusal codes recorded, zero requests. Image/speech (stages 12/13) go through the existing creative endpoints with
  `submit=true` (mock reference; real refused at the gateway => HELD with the local SANDBOX render used).
* `production_b9c_router.py` + one marked include in `app.py`.

## UI contract (`/sandbox/v1/production`, typed response models)
`GET /stages` (ProductionStageModel) · `POST /runs` (ProductionRunCreate: brand_id, property_id?, pipeline, topic?,
planned_date?, slot_local?, ai_mode mock|deterministic|real, max_microcredits?) -> 202/200 ProductionRunOut ·
`GET /runs` (ProductionRunList) · `GET /runs/{id}` · `POST /runs/{id}/advance` (ProductionAdvance{observations[]}).
ProductionRunOut: run_id, status, run_status (RUNNING, AWAITING_APPROVAL, AWAITING_EVIDENCE, AWAITING_REVIEW,
COMPLETED, COMPLETED_WITH_HOLDS, REJECTED, FAILED), waiting_for {stage, approval_id?}, ai {requested_mode,
effective_mode, real_gate_refusals[]}, stages[19] {index,key,name,status,reason,provenance,evidence,artifacts,media[]},
invariants {publishing, spending}, published=false, real_spend_authorized=false, synthetic=true. Media previews:
existing `GET /sandbox/v1/creative/assets/{sha}/preview|download`.

## Requirements / references
R16-02 (separation of duties), ADR-0017 (gateway order, zero cap), ADR-0020/0029/0040 (model assists, never verifies),
QA501-Q06-01/02, QA501-Q07-02, QA501-Q08-01/02, T06. Workflows chained: W02, W03, W06, W08, W09, W10, W14, W16, W18.

## Tests
* `tests/test_b9c_production_ai.py` (DB-free, 13): fake real handle -> `real` provenance (model, request ref, run
  ceiling, spent); invalid real answer -> deterministic, never AI output; no ceiling / default gates in tests -> refused
  before any handle; refused mock reservation; deterministic mode never reserves.
* `tests/test_b9c_production_runs.py` (DB-backed): five pipelines end to end in mock mode (approval independent,
  W14 NOT_PUBLISHED, W16 decided independently, W18 HELD), honest provenance, idempotency/conflict, scope (other brand
  404/403, unauthenticated 401), requester-only advance, real-mode fail-closed, DB: no publish record, no non-mock
  provider request, only synthetic mock reservations.

## Limits / blocked
* The coordinator itself runs request-scoped (synchronous, like `brain.submit`); its durable state is the execution
  projection, not a Temporal workflow of its own. A crash mid-run leaves completed stages recorded; `advance` resumes.
* Real image/speech: the creative endpoints build a gateway without the OpenAI factory, so a real image/speech request
  is refused there even when the text gates pass (Lane 1/4 wiring). Real text needs: owner-verified routes + prices,
  APPROVED cap, staging authorization, independent billing approval, named human operator (external).
* Research inputs are synthetic fixture records (no authorized research connector); W16 needs recorded observations
  that cannot exist while publishing is OFF; W18 stays HELD.
* `./dev.sh demo run` is unchanged (it still drives the 14-stage client flow and its approver role); the backend run
  reuses the runner's stage code, so there is no duplicated logic. Switching the demo to the backend run is optional.

## Proposed ADR text (not added to DECISIONS.md)
"ADR-proposed: The Central Brain coordinates a production run by calling the existing endpoints in-process with the
caller's own credentials. It holds no privilege of its own, never decides an approval, and records per-stage
provenance (deterministic | mock | real); only a real provider answer behind every real gate is AI output."

## Rollback
Delete `agents/central_brain/production_b9c*.py`, the two tests, this doc and the marked 3 lines in `app.py`.
No migration. Production-run rows are synthetic `brain_executions` rows with `objective.kind = production_run_b9c`.
