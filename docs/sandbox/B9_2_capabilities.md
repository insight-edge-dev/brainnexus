# Batch 9 lane 2: remaining capabilities, claims integration, semantic matching, google_seo isolation (sandbox, pre-T00)

Status: **IMPLEMENTED + TESTED** (AI agent), REVIEW_PENDING: a named independent reviewer is required. Nothing is
published, sent, fetched, billed or approved; no provider is called (deterministic paths only). Remaining items with
the six-way classification: `REMAINING_REQUIREMENTS.md` / `.csv`.

## Counts

| Measure | Before (B8) | After |
|---|---|---|
| Executable roles | 61/65 | 61/65 (A07, A30, A31, A32: blocked by external authorization, see matrix) |
| Executable capabilities | 135/185 | **137/185** (+A16 C019, +A33 C101) |

## New executable pairs (format variants; default plans keep their pins)

| WF step | Pair | Request format | RC4 basis |
|---|---|---|---|
| W11.3 | A16 C019 Source claim ledger | article `format: claim_ledger` | `roleMappings` (A16, C019, W11); W11 step 3 owner A16; `capabilities[C019]` |
| W15.1 | A33 C101 Cross-platform invite and sharing (WhatsApp) | `W15Input.variant: whatsapp_invite` (+ `invites`) | (A33, C101, W15); W15 step 1 owner A33; `capabilities[C101]` |

- **C019** (`skills_b9b_claims.py`): the unchanged C038 factual QA, then the claims pipeline, then one ledger row per
  material claim: references (evidence id, source ref, relation, method), dates (claim vs source), caveats (source
  caveats the claim must keep), approved wording (mapped approved source sentence). HOLD (return to the draft owner)
  for any claim that is not `SUPPORTED`, states a date the source does not, or drops a source caveat; a pipeline BLOCK
  blocks. Metric: `mapped_coverage` (mapping, not verification), corrections `UNAVAILABLE`. B6 routing decision kept:
  W11 step 3 is pinned to C038 by default (C019 would otherwise win on the lower id); W06 keeps C038 (its format slot
  is the YouTube script format; the wired C038 already records the ledger there).
- **C101** (`skills_b9b_journey.py` + marked blocks in `b6f_params.py`, `b6f_pipeline.py`): fail-closed, never sends
  or posts. READY only with (a) a post approval read by deterministic code from `approvals` in the requester's tenant
  and brand (GO, named human approver who is neither the author nor the requester, `PRIVATE_ACTUAL`, non-synthetic,
  unexpired, exact post hash), (b) an https `whatsapp.com/channel/` link with an ACTIVE destination registry entry,
  (c) an enabled origin platform (YouTube/WhatsApp) with an ACTIVE link-rule entry allowing links. Refused: forced join,
  direct messages, incentives (fabricated benefit), deceptive/prohibited financial wording, a promise that does not
  state the declared daily-digest/update benefit, Instagram/Facebook/X/Telegram origins. UTM not applied (step 5 under
  an ACTIVE consent entry). Arrivals/followers `UNAVAILABLE`, never zero. Journey rows keep the C043 gates, so W15
  steps 2-7 run unchanged.

## Claims: W10/W11 wiring and semantic matching (QA501-Q06-01..04, QA501-Q08-01/02 mapping only)

- `claims_b8b_wiring.py`: W10 step 6 A43 C034 (caption + slide copy) and W11 step 3 A16 C038 now run the claims
  pipeline (same pairs; findings only tighten; `+b8b` versions; `uses_provider` follows `BN_CLAIMS_MODEL_ASSIST`,
  default OFF). `WIRED_STEPS` gains (W10, A43, C034), (W11, A16, C038), (W11, A16, C019), so the existing service hook
  supplies `claims_evidence`/`claims_brief`/`prior_content` and copies the report to `result.claims_pipeline`.
- `claims_b8b_semantic.py`: deterministic, dependency-free. Lemmas (irregular table + conservative stemmer), direction
  synonym groups (rise/fall), fixed abbreviations (RBI, SEBI, GDP, CPI), typed quantities (`%`/per cent/pct, bps ->
  %, INR/USD with lakh/crore/million, `x`/times, years/months/days, calendar years, month names), sentence-level
  negation. Never weaker than the lexical rule: higher threshold (0.6 vs 0.5) and >= 3 concepts+values; every claim
  value must appear with the same unit; negation mismatch, direction conflict or unit conflict refuses a match and
  overrides a lexical match; a lexical contradiction is never relaxed; same-subject direction/negation/value conflicts
  are contradictions. An embedding space is consulted only when registered `VERIFIED` and non-synthetic, and only to
  confirm (none exists; real embeddings disabled). `SourceLink` gains optional `method` and `semantic_score`.
- Fixtures (synthetic): 4 paraphrase-support pairs, 6 false-match refusals (direction, negation, value, month, unit,
  lakh vs crore); pipeline: paraphrase SUPPORTED only from approved human-origin evidence.

## google_seo disposition (decision)

Requirement text: `docs/h0/REQUIREMENTS_APPLICABILITY.json` "rule": *"Disabled/excluded routes are NOT removed: they
require approved isolation evidence (deny-state proof)"*; scope basis *"SEO/X/IG/Telegram OFF"*;
`TICKET_MAPPING.csv` google_seo rows `PROPOSED_DISABLED_ISOLATION_PROOF_REQUIRED`. Decision: **add the isolation
proof** (the rule asks for proof, not removal; gating W13/W11 off would remove routes and break the W11 article
chain whose steps 4/5 are Google / Search capabilities). Tests (`test_b9b_capabilities`): all 16 google_seo
implementations declare no provider use and their modules import no network/provider module; the default W13 plan and
all 7 W13 variants run with sockets refused, on caller data only (no `submitted/fetched/deployed: true`, nothing
published or inserted), scope from the context (request rows cannot carry tenant/brand); the publish gate denies
`google_seo` (and website/IG/FB/X/Telegram) with `PLATFORM_DISABLED` before any database access. Classification:
**Pending formal acceptance** (the evidence must be approved by L00 + an independent reviewer). If the owner reads
OFF as "do not run analysis", roll back the B6/B8 SEO blocks (see B8-E rollback).

## Not implemented (exact dependency)

A07 C010, A30 C055/C100, A31 C061/C095: no RC4 step for the role (owner/L00 routing decision) + data entitlement.
A32 C012/C054/C098: W12 step 6 not reachable (publication confirmation, T50/T51) + authorized feedback ingestion; not
built as another unreachable handler. C097/C099: authorized news/trend connector; publication records. C102/C053: live
publishing/stream entitlement. Website (5): scope pending. Instagram/Facebook/X/Telegram (31): disabled by scope.

## Unreachable handlers (audit, no change)

A route sweep (every workflow step x planning label x known format) finds these implemented triples that no plan
selects: (1) A15 C057 W08/W09 and A49/A56-A60 O49-O60 W21: reached through the routing proposals (opt-in / sandbox
default ON), by design; (2) the Batch 6 lane D media handlers A19 C028, A20 C025, A21 C029/C032, A22 C063 (W08/W09)
and A43 C030 (W10/W26): **no runtime entry point at all** (neither the planner nor `sandbox/media_router` calls them;
only tests do). Their inputs are render/probe/licence records (loudness, encoding probe, human translations, music
licence) that the plan step builders do not have, so a format variant would run on empty input. Connecting them
needs the media pipeline (Lane 4: `media/**`, `media_router`) to supply those records: technical handoff, not done
here (file ownership).

## Other fix

`b6f_pipeline.ADR_IDS` now covers ADR-0001..0044 (marked block): base 4c9027e added ADR-0041..0044 to DECISIONS.md, so
`test_b7e_w25::test_pinned_task_and_adr_ids_match_the_sources` failed on base (reproduced) and W34 would have
reported them as orphans.

## Expected-value changes (intended)

- `test_cb_registry.py`: executable capabilities 135 -> 137 (role set unchanged).
- `test_cb_skills.py`: acceptance-module allowlist + `test_b9b_claims`, `test_b9b_capabilities`.
- `test_b8b_claims_pipeline.py`: W11 C038 is now wired (handler name, model-assist on/off); pair count 135 -> 137.
- `test_cb_w06_youtube.py` `WHATSAPP_PLAN_DIGEST`: only the W06 step-4 rejection text of A16 C019 changed ("has no
  sandbox implementation" -> "declared for ['W11'] only, not W06"), verified by a field diff (regulated False/True).

## Contract changes (for regen; not committed)

`B6FParams.w15.variant` gains `whatsapp_invite`; `W15Input.invites[]` (`InviteIn`). `SourceLink.method`,
`SourceLink.semantic_score` (optional) in `claims_pipeline` reports; C019 step output adds `claim_ledger`,
`ledger_summary`, `ledger_sha256`. No new endpoint, no nav entry, no migration.

## Rollback

Revert the lane commits, or delete `claims_b8b_semantic.py`, `skills_b9b_claims.py`, `skills_b9b_journey.py`, the
`Batch 9 lane 2` blocks in `skills.py`, `planner.py`, `b6f_pipeline.py`, `b6f_params.py`, `claims_b8b.py`,
`claims_b8b_wiring.py`, the two test modules, and restore the expected values above. Semantic matching alone:
`PipelineInput.semantic=False` restores the B8-B lexical rule.

## Proposed ADR text (not added)

"Claim-to-source mapping may use deterministic semantic normalization (lemmas, fixed synonym groups, typed
quantities) only where it is never weaker than the lexical rule; a model or an embedding never creates support, and
an embedding space may only confirm a mapping when a named human has verified that space."
