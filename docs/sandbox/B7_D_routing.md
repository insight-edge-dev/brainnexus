# Batch 7 lane D: remaining agents and routing (sandbox, pre-T00)

AI-run, not gate evidence. Production HOLD, live publishing OFF, paid execution OFF, real spend cap 0. Status in docs/h0 stays `NOT_STARTED` / `PENDING_PRIVATE`; independent review is still required (REVIEW_PENDING).

RC4 source used throughout: `reference/frozen_rc4/RC3_LOCKED_HANDOFF/RC3_CORRECTIVE_OVERLAY/requirements/TEAM_REQUIREMENTS_TREE_RC3.json` (the "tree"). Keys are cited as `agents[A49].supportingWorkflows` and so on.

## Result

| Measure | Before | After |
|---|---|---|
| Executable roles | 55/65 | **61/65** (+A49, A56, A57, A58, A59, A60) |
| Executable capabilities | 116/185 | **124/185** (+O49, O56, O57, O58, O59, O60, C009, C057) |

Default behaviour is unchanged. Every new route is either a format variant (C009) or a PROPOSED routing proposal that is OFF by default (`BN_ROUTING_PROPOSALS`, comma separated, in `config/routing_proposals.py`). With the variable unset, every existing plan, step output and final status is the same as before.

## Routes implemented

| Role / capability (requirement) | Route | How it is selected | RC4 citation |
|---|---|---|---|
| A49 O49 (CA44-O49), A56 O56 (CA44-O56), A57 O57 (CA44-O57), A58 O58 (CA44-O58), A59 O59 (CA44-O59), A60 O60 (CA44-O60) | Advisory review of the W21 step-2 challenger, recorded as a `routing` event after step 2. It is not a plan step. | PROPOSED `RP-W21-DOMAIN-PROMPT-REVIEW` (default OFF). A49 always runs. A56..A60 run only when the W21 target role is in their RC4 dependency list. | `agents[A49,A56..A60].supportingWorkflows` contains W21. `roleMappings` (A49,O49,W21) … (A60,O60,W21). `agents[].responsibilities/acceptance/dependencies`. `workflows[W21].steps[1]` "Challenger candidate". No step owner names these roles. |
| A08 C009 (CA44-C009) | W03 step 3 format variant of C008 | Request format `unanswered_questions`. Any other format keeps the C008 pin. | `roleMappings` (A08,C009,W03). `workflows[W03].steps[2]` owner A08. `agents[A08].inputs` "questions", `.outputs` "question bank". |
| A15 C057 (CA44-C057) | W08/W09 step 1. Returns the C058/C021 script plus a description and reference list. | PROPOSED `RP-W08-W09-DESCRIPTION-REFERENCES` (default OFF). Today's C058/C021 are now pinned explicitly. | `capabilities[C057]` (A15, YouTube). `roleMappings` (A15,C057,W08/W09). `workflows[W08/W09].steps[0]` owner A15. |

### Why proposals rather than direct routes

- **The six prompt-intelligence roles.** RC4 lists them only in `supportingWorkflows`. It gives them no step and no position. A supporting run must also not become a plan step, because `validate_plan` T03 requires every receiver to be the step owner, and that rule is kept.
- **C057.** RC4 maps both C057 and C058/C021 to the step that A15 owns, and does not choose between them.

### Prompt review rules (`skills_b7d_prompt_review.py`)

- **Determinism.** The review is deterministic and checks each criterion from `agents[].acceptance`.
- **Criterion statuses.** Each criterion is checked on the incumbent and on the challenger. The result is one of:
  - KEPT: both have it.
  - ADDED: only the challenger has it.
  - MISSING: neither has it.
  - REGRESSED: the incumbent had it and the challenger lost it.
- **Prohibited directions.** The review flags a prohibited direction only when the challenger adds it in a sentence that is not negated.
- **Outcomes:**
  - REGRESSED, a prohibited direction, or an incompatible protected section (A49 only) gives NEEDS_REVIEW / REVIEW_REQUIRED.
  - MISSING alone gives COMPLETED / PROPOSE_IMPROVEMENT, with a domain evaluation proposal.
- **Limits.** The review never approves or activates anything: `approves=false`, `activation=NONE`, `synthetic=true`. An out-of-domain target is refused.
- **Runner checks.** The runner (`skills_b7d_routing.run_supporting`) applies:
  - exact `authorize_step`, which covers the mapping, the declared workflow, the policy and the kill switch;
  - the tool allowlist;
  - typed input and output with `extra=forbid`;
  - no provider;
  - a synthetic receipt.
- **Owner review needed.** The criterion and prohibited-pattern keyword lists (`CRITERIA`, `PROHIBITED`) are sandbox configuration, not spec values.
- **Domains** (RC4 `agents[].dependencies`, minus the Prompt Intelligence department):

  | Specialist | Domain roles |
  |---|---|
  | A56 | A14–A16, A18–A22 |
  | A57 | A23–A30, A42 |
  | A58 | A31–A36, A41, A46 |
  | A59 | A36–A40 |
  | A60 | A41–A48 |
  | A49 | all roles outside Prompt Intelligence |

### C009 published-content index (`skills_b7d_research.py`)

- **Interface.** The `PublishedContentIndex` protocol exposes `snapshot(tenant_id, brand_id)`, scoped to one tenant and brand. Two implementations exist:
  - `NoPublishedIndex`: the default, with coverage NONE.
  - `SyntheticPublishedIndex`: holds fixture entries only, every entry `synthetic: true`.
- **Real index.** A real index is a later implementation of the same protocol. It needs real publishing (W14 verified placements).
- **Default.** `CentralBrain.published_index` defaults to `NoPublishedIndex`.
- **How a question cluster is identified.** An admitted audience signal with the attribute `question` is a question cluster. This uses the existing `AudienceSignalIn` contract, with no new field.
- **Question statuses:**
  - ANSWERED: the index has a normalized exact match. No similarity threshold was invented.
  - UNANSWERED: the brand's index covers it and has no match. This is labelled synthetic when the index is synthetic.
  - UNKNOWN_NO_INDEX: there is no index. A question is never reported as unanswered without one.
- **Scope.** An index snapshot or entry from another tenant or brand is refused.
- **C008 gates still apply.** C008 runs first.

### C057 contract change: field diff, additive only

- **Output.** `DescribedLongScriptOutput` = `LongScriptOutput` + `description_references`, and `DescribedShortScriptOutput` = `ScriptOutput` + `description_references`. The `description_references` field holds:
  - `description` and `chapter_lines`;
  - `references[{ref, item_id, source_ref, status}]`;
  - `unresolved_item_ids` and `checks`;
  - `applied: false`, `synthetic: true` and `description_sha256`.
- **Input.** The input gains one optional field, `source_refs: dict[str,str] = {}`. The service fills it from the recorded `topic_knowledge.source_ref`.
- **Unchanged.** Existing fields and the C058/C021 outputs are unchanged, so no existing output digest changes.
- **References.** A reference is RESOLVED only when its source is recorded. Otherwise it is UNRESOLVED, with a warning.
- **Step 6.** A28 C027 still renders the publish-candidate description at step 6.

## Expected-value changes (intended)

- `test_cb_registry.py`:
  - roles 55 → 61, and the executable-role set gains A49 and A56–A60;
  - capabilities 116 → 124.
- `test_cb_api.py`: the executable role list gains A49 and A56–A60.
- `test_cb_skills.py`: the acceptance-module allowlist gains `test_cb_b7d_prompt_review`, `test_cb_b7d_research` and `test_cb_b7d_description`.
- **Plan digests and routing text.** No pinned digest changed (`WHATSAPP_PLAN_DIGEST` is unchanged). Some rejection reasons change text, which changes those plan digests; none of them is pinned in a test:
  - W08/W09 step 1 and W06/W10 YouTube plans: C057 was rejected as "has no sandbox implementation". It is now rejected as "step pin" (W08/W09) or "declared for ['W08','W09'] only" (W06/W10).
  - W03 step 3: C009 was rejected as "no sandbox implementation". It is now rejected as "step pin" unless the format selects it.

## Blocked (not implemented): missing dependency

| Role / capability | Missing dependency |
|---|---|
| A07 C010 Competitor reference study | A07 owns no step (`agents[A07].workflowReferences` is empty; supportingWorkflows W02/W05). It needs a permitted public reference retrieval connector (disabled; entitlement unknown) and the owned-content inventory, which is the same real published-content index as above. No permitted reference source exists in the sandbox. |
| A30 C055 / C100 / C110 | No step (supportingWorkflows W14/W18). The spec needs native metrics, publication receipts and search observations ("If no native data, mark unavailable"). No publication or native analytics exist (live publishing OFF). C100 is WhatsApp discovery and C110 is Telegram (Telegram disabled). |
| A31 C061 / C086 / C092 / C095 / C104 | No step (supportingWorkflows W12/W15). Native performance and an approved editorial cadence are needed. C086, C092 and C104 are Instagram, Facebook and Telegram, which are disabled. W15 belongs to Lane E. |
| A32 C012 / C054 / C084 / C091 / C098 / C107 / C116 | W12 step 6 is after A29 step 5, which is blocked while publishing is OFF, so it is NOT_REACHED. An authorized feedback-ingestion connector is needed. Five of the seven capabilities target disabled or unsupported platforms. |
| A57/A58/A59/A60 outside W21, and A56 for W07–W10 | The mapped roleMappings were not declared, because no RC4 step position is given there. That needs an owner routing decision (same proposal pattern). |
| A16 C019 | Unchanged B6 decision: the C038 report already carries the claim ledger, and a step routes one capability. |
| Instagram/Facebook/X/Telegram capabilities (C080–C093, C097, C102–C119 …) | Platforms are disabled. No connector or activation was added. |
| W11/W13 SEO (A24/A25 C069–C075, A23 C076), W15 (A33/A34/A35/A36 C059/C060/C101/C111/C120/C123/C124/C129), A38 C062/C088/C094/C103/C119 | Lane E owns W13/W15. For the rest, W11 steps 4/5 and W16–W19 are already pinned to existing outputs. The analytics diagnostics need native platform data. Left for an owner routing decision. |
| A19 C053 live stream | Needs live-streaming entitlement and a stream-key vault reference (B6_D). |
| A29 C102/C108, A39 C128 | Live publishing OFF; website scope PENDING. |

## Owner decisions (PENDING_OWNER)

1. Accept, change or reject `RP-W21-DOMAIN-PROMPT-REVIEW`: its placement after W21 step 2 and the dependency-list domain rule. Review the `CRITERIA`/`PROHIBITED` keyword lists.
2. Accept, change or reject `RP-W08-W09-DESCRIPTION-REFERENCES`.
3. Choose the real published-content index source once publishing exists.

**Proposed ADR text:** "A role that RC4 lists only in `supportingWorkflows` never becomes a plan step. It may run as an advisory annex to one owner step under a named routing proposal. The proposal is OFF by default, authorized per (role, capability, workflow), and recorded as a `routing` event. It cannot change the plan, the step output, the approval or the final status."

## Rollback

- **Runtime:** unset `BN_ROUTING_PROPOSALS`. This restores today's behaviour. C009 is reachable only through the `unanswered_questions` format.
- **Code:** revert the lane commits, or delete the lane D files and blocks listed below, then restore the expected values listed above.
  - Files: `config/routing_proposals.py`, `skills_b7d_*.py`, `tests/test_cb_b7d_*.py`.
  - Blocks: the `# Batch 7 lane D` blocks at the end of `planner.py`, `skills.py` and `service.py`.
- **No migration, no schema change, no new endpoint, no API contract change and no nav entry.** Supporting results reuse event kind `routing` and existing response models.
