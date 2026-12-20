# B6 lane B — Central Brain intelligence task layer (sandbox, pre-T00)

Status: IMPLEMENTED + TESTED (mock/fake handle only). **live_validated = false for every task**: no real provider
call has been made. Needs independent human review before it counts toward any gate. Synthetic outputs cannot satisfy a gate.

## What
A reusable task layer that the shared engine and the capability handlers of other lanes call. It does not register
any (role, capability) pair, so executable counts do not change.

- `agents/central_brain/intelligence/base.py`: `BrainTaskSpec` (typed input, strict output schema, versioned template,
  output-unit / context / repair bounds, deterministic fallback, deterministic semantic checks), `run_brain_task(spec,
  inp, rt, registry=..., audit=...)`, `BrainProvenance`, `readiness()`.
- `intelligence/tasks.py`: 12 definitions: decomposition, agent selection and delegation (`admit_delegation`), research
  planning, opportunity discovery, topic ideation, content strategy, context-aware generation, creative direction,
  financial claim extraction (always `UNVERIFIED`, `NOT_VERIFIED_KNOWLEDGE`), compliance assistance (advisory only;
  `compliance_gate` = `compliance.content_policy` makes the decision), optimization proposals, and structured evaluation.
- `intelligence/guard.py`: the output authority guard. It strips authority-bearing fields (approval, publish, schedule,
  grant, permission, scope (tenant/brand/property/actor), budget/spend/credits, authorization, gate, decision, status,
  assign/delegate) at any depth. It strips asserting verification fields. It refuses any answer whose strings contain
  approve/publish/grant/elevate/scope-switch/spend/bypass directives or echoed injection markers. Findings record the
  path and rule id only.
- `intelligence/router.py`: `GET /sandbox/v1/brain/intelligence/tasks` is read-only readiness. Only internal
  principals can use it (`svc.principal`). It returns `model_ready`, `live_validated` (always 0),
  `real_provider_calls: 0` and `synthetic: true`.
- `model_tasks.py` (additive): `run_model_task(..., sanitize=, checks=)` and `ModelTaskResult.guard_findings`. The
  defaults are unchanged, and `ModelTaskRecord` is unchanged, so existing receipt digests stay the same.
- `prompt_assembly.py` (additive): `BRAIN_TEMPLATES` (id, version, text), registered into `TASK_INSTRUCTIONS`, plus
  `template_ref()`. A test pins the text sha per version, so a text change needs a version bump.

How a call works: user text always enters as an *untrusted evidence* item, delimited and neutralised. Approved
knowledge and registry candidates enter as trusted data that code supplies. Tenant and brand come only from the
engine's `TaskBinding`. Every provider call is `rt.handle.execute(ProviderRequest)` (lane A `BudgetedHandle.execute`).
If there is no binding, no handle, deterministic mode, a provider error, or output that is still invalid after one
repair, the deterministic fallback runs. The provenance records `model_route="deterministic"` and `synthetic=true`.

## Requirement IDs (docs/h0)
QA501-Q08-01 (source instructions cannot grant authority), QA501-Q08-02 (isolate instructions/data, structured typed
output), QA501-Q07-02 (source instruction is data, not authority), QA501-Q06-01 (typed claims with evidence, no
ungrounded claims), QA501-Q06-02 (model output is not corroboration, hence UNVERIFIED). Task: T06 Prompt execution.

## Tests
`src/brain_nexus/tests/test_b6b_brain_intelligence.py` has 57 tests: per-task mock path + fallback, repair/fallback,
bounds, evidence citation rules, field stripping + audit, instruction refusal, UNVERIFIED claims, advisory compliance,
registry-only selection + deterministic admission (including the kill switch), injection-as-data, scope immutability,
MockAdapter (synthetic) through an execute-only handle, readiness, and the endpoint. `test_cb_model_tasks.py` (35)
still passes.

## Limits / blocked
- `live_validated` stays false until an owner-verified model route (lane B / `model_routing`), an approved spend limit
  (the real cap is 0 today) and an authorized staging run exist.
- Idempotency key is `run:step:task_kind`. A handler that runs the same task kind twice in one step needs distinct
  steps (or a future `key_suffix`).
- The evaluation and accuracy heuristics in the fallbacks are deterministic approximations, not quality judgements.
- No handler calls this layer yet. Wiring into specific capabilities belongs to the lanes that own them.

## Proposed ADR text (not added to DECISIONS.md)
"ADR-proposed: Model output is a proposal. Before schema validation, a deterministic output guard strips
authority-bearing fields and refuses authority-bearing instructions. Every stripped field or refused answer is
audited. Permissions, scope, approval, spend and publication are decided only by deterministic code (registry
policy, compliance gate, approval service, gateway)."

## Rollback
Revert the lane commit(s). The layer is additive: delete `agents/central_brain/intelligence/`, the two marked lines in
`app.py`, the `BRAIN_TEMPLATES` block in `prompt_assembly.py` and the marked `sanitize`/`checks` additions in
`model_tasks.py`. No migration and no data.
