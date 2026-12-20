# FM-1: capabilities, runtime paths and traceability (final mission; sandbox, pre-T00)

Status: IMPLEMENTED + TESTED (AI agent), REVIEW_PENDING (a named independent reviewer is required). No provider,
platform or network call; nothing applied, published, sent or approved.

## What

1. **Supporting-role capabilities** (`agents/central_brain/skills_fm1_supporting.py`; deterministic,
   `uses_provider=False`, fail-closed). Placement = RC4 `agents[].supportingWorkflows` ∩ `roleMappings`:

   | Pair | Placement (proposal) | RC4 rules implemented | Without external data |
   |---|---|---|---|
   | A07 C010 Competitor reference study | W05 after step 1 (`RP-W05-COMPETITOR-REFERENCES`); W02 after step 6 (`RP-W02-COMPETITOR-REFERENCES`) | public/authorized access only; unclear rights discarded; verbatim excerpt > 300 chars excluded; competitor metrics never used; stale (> 365 d) flagged; every gap tied to evidence refs + an original angle (originality review REQUIRED) | context `market_research` MISSING (no authorized source) → HELD, `UNAVAILABLE`, W04 manual-observation request |
   | A30 C055 Title packaging | W14 after step 1, YouTube channel only (`RP-W14-TITLE-PACKAGING`) | ≤ 100 chars; no fake urgency, misleading outcome, keyword stuffing, sensational caps; terms grounded in topic/approved phrases; experiment-ready = ≥ 2 proposed | CTR / query discovery `UNAVAILABLE` |
   | A31 C095 Channel identity and utility promise | W12 after step 2 (`RP-W12-CHANNEL-PROMISE`); W15 after step 1 (`RP-W15-CHANNEL-PROFILE`) | promise only from an approved guideline sentence with a user benefit; no incentivised/forced follow or deceptive promise; ownership disclosure checked; eligibility `UNKNOWN`; no links without ACTIVE link rules | no approved brand identity → HELD; no approved cadence → no schedule promise |
   | A31 C061 Channel profile and recurring series | W15 after step 1, YouTube channel in scope | as C095 + series candidates only from ≥ 2 own content titles sharing a theme | subscriber/returning metrics `UNAVAILABLE` |

   Mechanism = the Batch 7 W21 supporting annex (ADR-0038/0044): `run_supporting` applies `authorize_step`, the role
   tool allowlist, typed I/O, no provider, a synthetic receipt; the result is a `routing` event only (plan, step
   output, approval and status unchanged). The proposals are PROPOSED and **opt-in** (`BN_ROUTING_PROPOSALS`). They are
   not in `SANDBOX_DEFAULT_ON` and are ignored in staging and production. Keyword patterns (`FAKE_URGENCY`,
   `MISLEADING_OUTCOME`, `INCENTIVE`, `FORCED`, `BENEFIT`, `DISCLOSURE`) and the 100/70/300/365 limits are sandbox
   configuration, not spec values.
2. **Runtime-path sweep** (`agents/central_brain/runtime_paths.py`, `tests/test_fm1_runtime_paths.py`). Every
   implemented triple must have a plan step, format variant, routing proposal or typed endpoint (`TYPED_ENDPOINTS`).
   On this branch: 207 reachable triples (plan step 177, format variant 22, routing proposal 14). The 13 media triples
   (6 pairs) have no runtime path here. Lane fm-4 (de67995) adds typed `/sandbox/v1/creative` endpoints through the
   StepEngine. `FM4_MEDIA_ENDPOINTS` registers them once `media/render/capability_runtime` exists, and then only
   **A20 C025 W10** is unreached (Technically incomplete: valid one-step plan, but no endpoint feeds it). The test
   asserts the exact expected set for each state. Decision: `counts()` is not changed (the routing was fixed by fm-4).
   Deny proofs added: the 31 disabled-platform capabilities never route or authorize, and A32 / W12 step 6 is
   unreachable.
3. **Traceability** (`tools/h0/build_traceability.py` generates `TRACEABILITY_MATRIX.csv|md` and
   `REMAINING_REQUIREMENTS.csv`). 1217 rows: 504 triples, 185 capabilities, 65 roles, 34 workflows, 52 tasks and 377
   other inherited requirements, with IDs only from `docs/h0`. Run
   `apps/backend/.venv/Scripts/python.exe tools/h0/build_traceability.py` (no DB). Regenerate after integration.

## Requirement IDs

BUILD-C010/C055/C061/C095 (CA44-C010, CA44-C055, CA44-C061, CA44-C095; TA07, T030/TA30, TA31), roles A07/A30/A31,
W02/W05/W12/W14/W15. Isolation deny proof for the disabled-platform tickets (`PROPOSED_DISABLED|EXCLUDED_ISOLATION_PROOF_REQUIRED`).

## Not done (exact dependency): see `REMAINING_REQUIREMENTS.md`

A32 C012/C054/C098 (publication T50/T51 + feedback ingestion), A06 C097 (placement decision + news connector),
A17 C099, A30 C100 (placement decision), A19 C053 (live entitlement), A29 C102 (live publishing; fm-5 work orders only),
website (5, scope pending), 31 disabled-platform capabilities. The A07/A30/A31 annexes need owner/L00 acceptance
before anything is switched on by default.

## Rollback

Revert the FM-1 commits, or delete `skills_fm1_supporting.py`, `runtime_paths.py`, the two `test_fm1_*` modules and
`tools/h0/build_traceability.py`. Then remove the `Final mission fm-1-capabilities` blocks in `skills.py`,
`skills_b7d_routing.py` and `config/routing_proposals.py`, and restore the expected values: roles 64 → 61 and
capabilities 141 → 137 in `test_cb_registry`, `test_b9b_capabilities` and `test_b8b_claims_pipeline`, plus the
`test_cb_skills` allowlist. Runtime-only rollback: keep the fm-1 ids out of `BN_ROUTING_PROPOSALS` (the default).

## Proposed ADR text (not added)

"Supporting roles named only in RC4 `agents[].supportingWorkflows` (A07, A30, A31) may run their mapped capability as
an advisory, deterministic annex after one owner step of that workflow, recorded as a routing event; the annex never
changes a plan, output, approval or status, needs no provider, and stays opt-in until the owner accepts each placement."
