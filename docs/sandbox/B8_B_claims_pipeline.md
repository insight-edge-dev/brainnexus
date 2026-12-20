# B8-B — Central Brain financial claim pipeline (sandbox, pre-T00)

Status: IMPLEMENTED + TESTED (AI agent), REVIEW_PENDING. No real provider call was made; model paths are tested
with in-process scripted handles and the synthetic `MockAdapter` only. `live_validated = false`. Fixtures are
synthetic and can never satisfy a gate. A named independent human reviewer is still needed.

## What
| Piece | File |
|---|---|
| Pipeline: extraction (ledger + `brain_financial_claims`), evidence retrieval + classification (claim_support / context_only / quarantined), deterministic claim-to-source mapping (lexical + numeric), unsupported / fabricated-source / unknown-reference / contradiction detection, extra misleading-promotion + market-prediction patterns (BLOCK, financial only), compliance assistance + structured evaluation (advisory), revision proposals (never applied; re-checked by policy code; no new figures), prior-content duplicates (INFO) | `agents/central_brain/claims_b8b.py` |
| Two new versioned brain tasks `brain_claim_mapping`, `brain_revision_proposals` (cb.*, 1.0.0; not added to the 12 `BRAIN_TASKS`) | `agents/central_brain/intelligence/claims_tasks.py` |
| Wiring into W12 A43 C034, W09/W08 A22 C039, W06 A16 C038 (W11 keeps the unchanged handler); same pairs, handlers run first, findings only tighten (BLOCK → `BLOCKED`/HELD) | `agents/central_brain/claims_b8b_wiring.py` + marked block at the end of `skills.py` |
| Step inputs `claims_evidence` (topic_knowledge incl. B7-F `mem:` points + retrieval context-only items), `claims_brief` (objective text, data), `prior_content` (memory_items duplicates + memory_chunks `similar_content`); `result.claims_pipeline` + a `policy` event at AWAITING_APPROVAL | marked block at the end of `service.py` |

Authority rule (ADR-0020/0029/0040, PROPOSED): only a deterministic match to approved, human-origin evidence gives
`SUPPORTED` (still `independently_verified: false`, still held for human approval). A model `supports` never
upgrades; a model `contradicts` / predictive type only downgrades to `UNVERIFIED` + HOLD. The output guard runs on
every model answer (verification fields stripped, authority instructions refused). Labels per judgement:
`deterministic` | `mock_synthetic` | `model`; `ai_generated` is true only for a non-synthetic answer.

Model assistance in a real run needs `BN_CLAIMS_MODEL_ASSIST=1` (default OFF: the wired steps keep
`uses_provider=False`, plans byte-identical) **and** an engine in `model_task_mode="provider"` with an authorized
gateway (Lane A gates; real cap 0 today). Otherwise every task takes its deterministic fallback.

## UI contract (`steps[].output.claims_pipeline`, and `result.claims_pipeline` when AWAITING_APPROVAL)
`ClaimsPipelineReport`: `version`, `mode` (deterministic|mock_assisted|model_assisted), `ai_generated`, `synthetic`,
`live_validated=false`, `model_can_verify=false`, `requires_human_approval=true`, `decision_effect` (NONE|BLOCK),
`claims[]` {claim_id, text, claim_type, ledger_status, verdict SUPPORTED|UNVERIFIED|UNSUPPORTED|CONTRADICTED|PROHIBITED,
verdict_source=deterministic, reasons[], sources[] {evidence_id, usage, match_score, numbers_match, relation},
extracted_by, model_relation?, independently_verified=false}, `sources[]` {evidence_id, source_ref, origin, approval,
store, usage, reason, text_sha256}, `findings[]` {rule, severity, detail, source}, `compliance_advisory[]`,
`evaluation[]`, `revision_proposals[]` {proposal_id, issue_id, issue_kind, target_excerpt, proposed_text, reason,
evidence_ids, source, applied=false}, `dropped_revision_proposals[]`, `duplicates[]`, `dropped_model_claims`,
`summary` {claims, supported, unverified, unsupported, contradicted, prohibited, verified=0, blocks, holds}, `tasks[]`
(per-task source, model_route, fallback_reason, attempts, guard_findings), `report_sha256`. No new endpoint.

## Requirement mapping (mapping only; status stays NOT_STARTED/PENDING in docs/h0)
QA501-Q06-01 (typed claim ledger, no ungrounded claims), QA501-Q06-02 (model output is not corroboration),
QA501-Q06-03 (claim-level source mapping in script/caption), QA501-Q06-04 (deterministic numeric/contradiction checks,
hold for qualified human), QA501-Q08-01 / QA501-Q08-02 (structured output, instructions isolated from data). T06.

## Tests
`tests/test_b8b_claims_pipeline.py` (49, DB-free): 9 labelled fixtures (`tests/b8b_claims_fixtures.py`) × mock and
deterministic at pipeline level and through the wired W12 step; real-model labelling; contradiction-only-tightens;
guard; MockAdapter path; revision proposals; duplicates; wiring W09/W08/W06; no new pair (124); model-assist switch.
`tests/test_b8b_claims_e2e_db.py` (3, throwaway DB): W12 run exposes the report in step + result + event; repeat run
reports duplicates; W09 carries it when reached.

## Limits
- Mapping is lexical + numeric (sandbox thresholds `MATCH_MIN=0.5`, contradiction subject 0.6): not semantic; a
  paraphrase can fall to `UNVERIFIED` (safe direction). Not owner policy.
- Brand knowledge is not independent evidence (QA501-Q06-02): `SUPPORTED` ≠ verified; no independent root sources.
- Model assistance is not live-validated (no authorized run; real cap 0). W10/W11 claims steps not wired.

## Rollback
Revert the lane commits: delete `claims_b8b*.py`, `intelligence/claims_tasks.py`, the two marked blocks
(`skills.py`, `service.py`), the tests/fixtures and the one-line allowlist addition in `test_cb_skills.py`. No migration.
