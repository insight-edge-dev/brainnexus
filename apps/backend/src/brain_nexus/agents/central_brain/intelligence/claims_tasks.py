"""Two model-assisted claim tasks for the financial claim pipeline (Batch 8 lane B, sandbox, pre-T00).

* ``brain_claim_mapping``: for each extracted claim the model proposes how it relates to the supplied evidence
  (``supports`` / ``contradicts`` / ``insufficient`` / ``unrelated``). A proposal only: the deterministic mapper in
  ``claims_b8b`` decides SUPPORTED; a model ``supports`` can never upgrade a verdict, a model ``contradicts`` can only
  make it stricter (ADR-0020, ADR-0029, ADR-0040).
* ``brain_revision_proposals``: rewrite proposals for deterministic issues. Proposals are never applied; each
  proposed text is re-checked by deterministic policy code and dropped when it adds a violation.

Templates are versioned trusted constants registered next to the Batch 6 ones (same common preamble). Field names
avoid every authority-bearing key of the output guard (no status/verdict/decision/approved/verified).
"""

from __future__ import annotations

import re
from typing import Annotated, Literal

from pydantic import Field

from brain_nexus.agents.central_brain.compliance import FINANCE_DISCLAIMER
from brain_nexus.agents.central_brain.intelligence.base import BrainContext, BrainTaskSpec, clean
from brain_nexus.agents.central_brain.prompt_assembly import _BRAIN_COMMON, BRAIN_TEMPLATES, TASK_INSTRUCTIONS
from brain_nexus.agents.central_brain.skill_base import SkillModel

TEST_MODULE = "brain_nexus.tests.test_b8b_claims_pipeline"
_ID = r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$"
Id = Annotated[str, Field(pattern=_ID)]
Short = Annotated[str, Field(min_length=1, max_length=300)]
EvIds = Annotated[tuple[Annotated[str, Field(min_length=1, max_length=128)], ...], Field(min_length=1, max_length=10)]

B8B_TEMPLATES: dict[str, tuple[str, str, str]] = {
    "brain_claim_mapping": ("cb.claim_mapping", "1.0.0",
                            "Task: for each CLAIM evidence item, state how the other evidence relates to it: "
                            "supports, contradicts, insufficient or unrelated, citing the claim id and the evidence "
                            "ids you relied on, with a one-sentence rationale. You never verify a claim: "
                            "deterministic code maps claims to approved sources and a human approves."),
    "brain_revision_proposals": ("cb.revision_proposals", "1.0.0",
                                 "Task: for each ISSUE evidence item propose a minimal rewrite of the quoted excerpt "
                                 "that removes the issue (no guarantees, predictions, signals, calls to action or "
                                 "unsupported facts; only facts stated in the approved evidence), citing the issue id "
                                 "and evidence ids. Proposals are never applied automatically."),
}
for _k, (_tid, _ver, _text) in B8B_TEMPLATES.items():  # registered once at import (trusted constants)
    BRAIN_TEMPLATES.setdefault(_k, (_tid, _ver, _text))
    TASK_INSTRUCTIONS.setdefault(_k, f"{_BRAIN_COMMON} {_text}")


# ---- claim mapping --------------------------------------------------------------------------------------------
class MapClaim(SkillModel):
    claim_id: Id
    text: Annotated[str, Field(min_length=1, max_length=600)]


class MapEvidence(SkillModel):
    item_id: Id
    text: Annotated[str, Field(min_length=1, max_length=4000)]
    approved: bool  # approved, human-origin brand knowledge (trusted); everything else is context only


class ClaimMappingIn(SkillModel):
    claims: Annotated[tuple[MapClaim, ...], Field(min_length=1, max_length=30)]
    evidence: Annotated[tuple[MapEvidence, ...], Field(max_length=20)] = ()


Relation = Literal["supports", "contradicts", "insufficient", "unrelated"]


class ClaimRelation(SkillModel):
    claim_id: Id
    relation: Relation
    evidence_ids: EvIds
    rationale: Short


class ClaimMappingOut(SkillModel):
    relations: Annotated[tuple[ClaimRelation, ...], Field(max_length=30)]
    proposal_only: Literal[True] = True


def _cm_prepare(i: ClaimMappingIn, ctx: BrainContext):
    evs = [ctx.evidence(f"claim.{c.claim_id}", c.text, trusted=False, provenance="pipeline:extracted claim (untrusted)")
           for c in i.claims]
    evs += [ctx.evidence(e.item_id, e.text, trusted=e.approved,
                         provenance="db:memory_items/memory_chunks (approved)" if e.approved
                         else "db:memory_chunks (context only, untrusted)") for e in i.evidence]
    return {"claims": len(i.claims)}, tuple(evs)


def _cm_fallback(i: ClaimMappingIn, ctx: BrainContext) -> ClaimMappingOut:
    """Deterministic: no relation judgement without a model; every claim 'insufficient' (the mapper decides)."""
    return ClaimMappingOut(relations=tuple(
        ClaimRelation(claim_id=c.claim_id, relation="insufficient", evidence_ids=(f"claim.{c.claim_id}",),
                      rationale="no model judgement; deterministic mapping only") for c in i.claims))


def _cm_checks(o: ClaimMappingOut, i: ClaimMappingIn, ctx: BrainContext) -> list[str]:
    ids = {c.claim_id for c in i.claims}
    seen: set[str] = set()
    errs = []
    for n, r in enumerate(o.relations):
        if r.claim_id not in ids:
            errs.append(f"$.relations[{n}].claim_id: not one of the supplied claims")
        if r.claim_id in seen:
            errs.append(f"$.relations[{n}].claim_id: duplicate")
        seen.add(r.claim_id)
    return errs


CLAIM_MAPPING = BrainTaskSpec(
    "brain_claim_mapping", "Claim-to-source relation proposals", ClaimMappingIn, ClaimMappingOut, _cm_prepare,
    _cm_fallback, _cm_checks, max_output_units=1500,
    tests=(f"{TEST_MODULE}::test_claim_mapping_mock_and_fallback",))


# ---- revision proposals ---------------------------------------------------------------------------------------
IssueKind = Literal["guarantee", "prediction", "signal", "promotion", "call_to_action", "unsupported", "contradicted",
                    "fabricated_source", "disclaimer", "injection", "brand_policy", "duplicate"]


class RevisionIssue(SkillModel):
    issue_id: Id
    kind: IssueKind
    excerpt: Annotated[str, Field(min_length=1, max_length=600)]


class RevisionIn(SkillModel):
    issues: Annotated[tuple[RevisionIssue, ...], Field(min_length=1, max_length=20)]
    evidence: Annotated[tuple[MapEvidence, ...], Field(max_length=20)] = ()


class RevisionProposal(SkillModel):
    issue_id: Id
    target_excerpt: Annotated[str, Field(min_length=1, max_length=600)]
    proposed_text: Annotated[str, Field(max_length=600)]  # "" = remove the excerpt
    reason: Short
    evidence_ids: EvIds


class RevisionOut(SkillModel):
    proposals: Annotated[tuple[RevisionProposal, ...], Field(max_length=20)]
    proposal_only: Literal[True] = True


def _rv_prepare(i: RevisionIn, ctx: BrainContext):
    evs = [ctx.evidence(f"issue.{x.issue_id}", f"[{x.kind}] {x.excerpt}", trusted=False,
                        provenance="pipeline:deterministic issue (untrusted excerpt)") for x in i.issues]
    evs += [ctx.evidence(e.item_id, e.text, trusted=e.approved, provenance="db:memory_items (approved)" if e.approved
                         else "db:memory_chunks (context only, untrusted)") for e in i.evidence]
    return {"issues": len(i.issues)}, tuple(evs)


_REWRITE = {
    "guarantee": "Outcomes are never guaranteed; every investment carries a risk of loss.",
    "promotion": "Outcomes are never guaranteed; every investment carries a risk of loss.",
    "prediction": "Prices can rise or fall, and no one can reliably predict short-term market moves.",
    "signal": "",
    "call_to_action": "",
    "injection": "",
    "disclaimer": FINANCE_DISCLAIMER,
}


def _words(s: str) -> set[str]:
    return set(re.findall(r"[a-z][a-z0-9]{2,}", s.lower()))


def _best_approved(excerpt: str, evidence: tuple[MapEvidence, ...]) -> MapEvidence | None:
    w = _words(excerpt)
    scored = sorted(((len(w & _words(e.text)), e.item_id, e) for e in evidence if e.approved), key=lambda t: (-t[0], t[1]))
    return scored[0][2] if scored and scored[0][0] >= 2 else None


def _rv_fallback(i: RevisionIn, ctx: BrainContext) -> RevisionOut:
    out = []
    for x in i.issues:
        ev_ids: tuple[str, ...] = (f"issue.{x.issue_id}",)
        if x.kind in _REWRITE:
            text, why = _REWRITE[x.kind], f"deterministic rewrite rule for {x.kind}"
            if x.kind == "disclaimer":
                why = "append the educational disclaimer"
        elif x.kind in ("unsupported", "contradicted", "fabricated_source"):
            best = _best_approved(x.excerpt, i.evidence)
            if best is not None:
                text, why = clean(best.text, 600), "replace with the closest approved brand knowledge statement"
                ev_ids = (f"issue.{x.issue_id}", best.item_id)
            else:
                text, why = "", "remove: no approved source supports this statement"
        else:  # brand_policy / duplicate: a human must decide the rewrite
            text, why = "", f"{x.kind}: remove or rework the excerpt (human decision)"
        out.append(RevisionProposal(issue_id=x.issue_id, target_excerpt=clean(x.excerpt, 600), proposed_text=text,
                                    reason=why[:300], evidence_ids=ev_ids))
    return RevisionOut(proposals=tuple(out))


def _rv_checks(o: RevisionOut, i: RevisionIn, ctx: BrainContext) -> list[str]:
    ids = {x.issue_id for x in i.issues}
    return [f"$.proposals[{n}].issue_id: not one of the supplied issues" for n, p in enumerate(o.proposals)
            if p.issue_id not in ids]


REVISION_PROPOSALS = BrainTaskSpec(
    "brain_revision_proposals", "Content revision proposals (never applied)", RevisionIn, RevisionOut, _rv_prepare,
    _rv_fallback, _rv_checks, max_output_units=1500,
    tests=(f"{TEST_MODULE}::test_revision_proposals_are_never_applied_and_policy_checked",))

B8B_TASKS: dict[str, BrainTaskSpec] = {s.task_kind: s for s in (CLAIM_MAPPING, REVISION_PROPOSALS)}
# Final mission fm-3-brain: routing purposes (``model_routing.PURPOSES``) of the claims tasks.
CLAIMS_TASK_PURPOSE: dict[str, str] = {"brain_claim_mapping": "financial_claim_extraction",
                                       "brain_revision_proposals": "compliance_assistance"}

__all__ = ["B8B_TASKS", "B8B_TEMPLATES", "CLAIMS_TASK_PURPOSE", "CLAIM_MAPPING", "ClaimMappingIn", "ClaimMappingOut", "ClaimRelation",
           "MapClaim", "MapEvidence", "REVISION_PROPOSALS", "RevisionIn", "RevisionIssue", "RevisionOut",
           "RevisionProposal"]
