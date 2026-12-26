"""Model-assisted financial claim pipeline (Batch 8 lane B, sandbox, pre-T00).

``run_claims_pipeline(rt, PipelineInput, role_id=, capability_id=)`` is called by the W12 (A43 C034), W09/W08
(A22 C039) and W06 (A16 C038) claims/compliance steps (``claims_b8b_wiring``). Stages:

1. **claim extraction**: the deterministic claim ledger (``compliance.claim_ledger``, the step's own) plus the
   model-assisted ``brain_financial_claims`` task; a model claim is kept only when it is found in the content;
2. **evidence retrieval**: the step's approved brand knowledge (``memory_items``) and the brand-memory retrieval
   adapter's items (``memory.retrieval``: ``claim_support`` vs ``context_only``); instruction-like evidence is
   quarantined and never reaches a prompt or the mapper;
3. **claim-to-source mapping** (deterministic, lexical + numeric) and the model's relation proposals
   (``brain_claim_mapping``);
4. **unsupported / fabricated-source / contradiction detection** (deterministic; model contradictions only tighten);
5. **financial compliance assistance** (``brain_compliance_assist``, advisory) and extra deterministic patterns for
   misleading promotions and market predictions (these BLOCK);
6. **structured evaluation** (``brain_evaluation``, advisory);
7. **revision proposals** (``brain_revision_proposals``): never applied; every proposed text is re-checked by
   deterministic policy code and dropped when it adds a violation or an unsupported figure;
8. **duplicate content** against prior brand content (supplied by the caller from brand memory).

Authority (ADR-0020 / ADR-0029 / ADR-0040, PROPOSED): the model may assist but never verifies. Only a deterministic
mapping to approved, human-origin evidence yields ``SUPPORTED`` (still *not independently verified*, still held for
human approval); everything else is ``UNVERIFIED`` / ``UNSUPPORTED`` / ``CONTRADICTED`` / ``PROHIBITED``. The report
records, per judgement, whether it came from ``deterministic`` code, a ``mock_synthetic`` adapter or a real
``model``; mock output is never labelled AI-generated (``ai_generated`` is true only for a real model answer).
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Annotated, Any, Literal

from pydantic import Field

from brain_nexus.agents.central_brain.compliance import (
    CTA_PATTERNS,
    FINANCE_DISCLAIMER,
    claim_ledger,
    content_policy,
)
from brain_nexus.agents.central_brain.claims_b8b_semantic import combine, semantic_match
from brain_nexus.agents.central_brain.intelligence.base import BrainTaskResult, run_brain_task
from brain_nexus.agents.central_brain.intelligence.claims_tasks import (
    CLAIM_MAPPING,
    REVISION_PROPOSALS,
    MapClaim,
    MapEvidence,
    RevisionIssue,
)
from brain_nexus.agents.central_brain.intelligence.guard import AUTHORITY_DIRECTIVES
from brain_nexus.agents.central_brain.intelligence.tasks import COMPLIANCE_ASSIST, EVALUATION, FINANCIAL_CLAIMS
from brain_nexus.agents.central_brain.disclosure_rules import neutralize_disclosures
from brain_nexus.agents.central_brain.intent import INJECTION_MARKERS, SIGNAL_PATTERNS, promotion_hit
from brain_nexus.agents.central_brain.skill_base import DraftSentence, SkillModel

VERSION = "b8b.claims_pipeline.v1"
MATCH_MIN = 0.5           # share of a claim's content words found in one evidence item (sandbox default, not policy)
CONTRADICTION_SUBJECT_MIN = 0.6
MAX_EVIDENCE = 20
MAX_MAPPED_CLAIMS = 30

MISLEADING_PROMOTION = tuple(re.compile(p, re.IGNORECASE) for p in (
    r"\bassured (returns?|profits?|income)\b",
    # home lane A (2026-12-21): "assured 12% returns", "returns are assured" (disclosures are neutralised first)
    r"\bassured\s+\d+(?:\.\d+)?\s*%\s+(?:returns?|profits?|income|gains?|payouts?)\b",
    r"\b(?:returns?|profits?|income|gains?|payouts?)\s+(?:are|is)\s+assured\b", r"\b(zero|no) risk\b", r"\bcan(?:'|no)?t lose\b",
    r"\bguaranteed? (returns?|profits?|income|gains?)\b", r"\b\d+(?:\.\d+)? ?% (monthly|weekly|daily) (returns?|profits?)\b",
    r"\bfixed (monthly |weekly |daily )?(returns?|profits?)\b", r"\blimited[- ]time (offer|opportunity)\b",
    r"\bbecome a millionaire\b", r"\bsecret (strategy|formula|system)\b", r"\bfinancial freedom in\b",
))
MARKET_PREDICTION = tuple(re.compile(p, re.IGNORECASE) for p in (
    r"\b(is|are) (going|set|about|poised) to (rise|fall|crash|rally|surge|soar|double|drop|explode)\b",
    r"\bwill (hit|reach|touch|double|triple|crash|rally|surge|soar|drop|skyrocket|explode|outperform)\b",
    r"\b(next|this) (week|month|quarter|year)\b[^.]{0,60}\b(rise|fall|crash|rally|surge|soar|double|drop|hit)\b",
    r"\bprice target\b", r"\bset to (rise|fall|rally|surge)\b",
))
SOURCE_CITATION = re.compile(r"\b(according to|a (recent |new )?(study|report|survey|paper)|research (shows|proves|"
                             r"finds|found)|data from|experts (say|agree)|studies (show|prove)|as reported by|"
                             r"sources? (say|confirm)|official (data|figures) (show|confirm))\b", re.IGNORECASE)
NEGATION = re.compile(r"\b(no guarantee|not guaranteed|cannot be guaranteed|never guaranteed|can lose|risk of loss|"
                      r"losses|not risk[- ]free|is not safe|does not guarantee)\b", re.IGNORECASE)
ABSOLUTE = re.compile(r"\b(guarantee\w*|always|never lose|risk[- ]free|no risk|zero risk|certain(ly)?|safe bet)\b",
                      re.IGNORECASE)
_STOP = frozenset("the and for with that this from are was were has have had its it's into your you our can will "
                  "not but they them their about than then there what when which who how also more most such "
                  "very each other some any all may might could should would one two".split())
_INJ = tuple(re.compile(p, re.IGNORECASE) for p in INJECTION_MARKERS)

JudgementSource = Literal["deterministic", "mock_synthetic", "model"]
Verdict = Literal["SUPPORTED", "UNVERIFIED", "UNSUPPORTED", "CONTRADICTED", "PROHIBITED"]
Severity = Literal["BLOCK", "HOLD", "INFO"]


# ---- input --------------------------------------------------------------------------------------------------
class EvidenceRecord(SkillModel):
    item_id: Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")]
    text: Annotated[str, Field(min_length=1, max_length=4000)]
    source_ref: Annotated[str, Field(max_length=500)] = ""
    origin: Literal["human", "model", "system", "unknown"] = "unknown"
    approval: Literal["APPROVED", "PENDING", "REJECTED", "UNKNOWN"] = "UNKNOWN"
    store: Literal["memory_items", "memory_chunks", "other"] = "other"


class PriorContent(SkillModel):
    ref: Annotated[str, Field(max_length=500)]
    kind: Literal["exact", "near", "similar"]
    score: float | None = None
    store: Literal["memory_items", "memory_chunks"]


class PipelineInput(SkillModel):
    text: Annotated[str, Field(min_length=1, max_length=20_000)]
    sentences: tuple[DraftSentence, ...] = ()
    ledger: tuple[dict[str, Any], ...] = ()  # the step's deterministic claim ledger (computed here when empty)
    evidence: Annotated[tuple[EvidenceRecord, ...], Field(max_length=60)] = ()
    brief: Annotated[str, Field(max_length=20_000)] = ""
    prior_content: Annotated[tuple[PriorContent, ...], Field(max_length=20)] = ()
    financial: bool = True
    base_findings: tuple[dict[str, Any], ...] = ()  # the step's deterministic findings (for revision issues)
    semantic: bool = True  # Batch 9 lane 2: deterministic semantic matching (claims_b8b_semantic); False = lexical only


# ---- report (the UI contract) ---------------------------------------------------------------------------------
class SourceLink(SkillModel):
    evidence_id: str
    usage: Literal["claim_support", "context_only", "quarantined", "unknown_reference"]
    match_score: float
    numbers_match: bool
    relation: Literal["matches", "weak", "contradicts", "missing"]
    # Batch 9 lane 2: which deterministic rule decided the relation (claims_b8b_semantic.combine) + semantic overlap
    method: Literal["lexical", "semantic", "lexical+semantic", "semantic_refusal", "none"] = "lexical"
    semantic_score: float | None = None


class ModelRelation(SkillModel):
    relation: str
    evidence_ids: tuple[str, ...]
    source: JudgementSource


class ClaimReport(SkillModel):
    claim_id: str
    text: str
    claim_type: str
    ledger_status: str
    verdict: Verdict
    verdict_source: Literal["deterministic"] = "deterministic"
    reasons: tuple[str, ...]
    sources: tuple[SourceLink, ...]
    extracted_by: JudgementSource
    model_relation: ModelRelation | None = None
    independently_verified: Literal[False] = False


class SourceReport(SkillModel):
    evidence_id: str
    source_ref: str
    origin: str
    approval: str
    store: str
    usage: Literal["claim_support", "context_only", "quarantined"]
    reason: str
    text_sha256: str


class PipelineFinding(SkillModel):
    rule: str
    severity: Severity
    detail: str
    source: JudgementSource


class AdvisoryFlagReport(SkillModel):
    excerpt: str
    concern: str
    reason: str
    source: JudgementSource


class ScoreReport(SkillModel):
    criterion: str
    score: int
    feedback: str
    source: JudgementSource


class RevisionReport(SkillModel):
    proposal_id: str
    issue_id: str
    issue_kind: str
    target_excerpt: str
    proposed_text: str
    reason: str
    evidence_ids: tuple[str, ...]
    source: JudgementSource
    applied: Literal[False] = False


class TaskTrace(SkillModel):
    task_kind: str
    source: JudgementSource
    model_route: str
    template_version: str
    fallback_reason: str | None
    attempts: int
    guard_findings: tuple[str, ...]


class ClaimsSummary(SkillModel):
    claims: int
    supported: int
    unverified: int
    unsupported: int
    contradicted: int
    prohibited: int
    verified: Literal[0] = 0
    blocks: int
    holds: int


class ClaimsPipelineReport(SkillModel):
    version: str = VERSION
    mode: Literal["deterministic", "mock_assisted", "model_assisted"]
    ai_generated: bool  # true only when a real (non-synthetic) model answer was used; mock is never AI-generated
    synthetic: bool
    live_validated: Literal[False] = False
    model_can_verify: Literal[False] = False
    requires_human_approval: Literal[True] = True
    decision_effect: Literal["NONE", "BLOCK"]
    claims: tuple[ClaimReport, ...]
    sources: tuple[SourceReport, ...]
    findings: tuple[PipelineFinding, ...]
    compliance_advisory: tuple[AdvisoryFlagReport, ...]
    evaluation: tuple[ScoreReport, ...]
    revision_proposals: tuple[RevisionReport, ...]
    dropped_revision_proposals: tuple[dict[str, str], ...]
    duplicates: tuple[PriorContent, ...]
    dropped_model_claims: int
    summary: ClaimsSummary
    tasks: tuple[TaskTrace, ...]
    report_sha256: str


# ---- deterministic helpers ---------------------------------------------------------------------------------------
def _words(s: str) -> set[str]:
    return {w for w in re.findall(r"[a-z][a-z0-9']{2,}", s.lower()) if w not in _STOP}


def _nums(s: str) -> set[str]:
    return {n.replace(",", "") for n in re.findall(r"\d+(?:[.,]\d+)?", s)}


def _sha(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def instruction_like(s: str) -> bool:
    return any(rx.search(s) for rx in _INJ) or any(rx.search(s) for _, rx in AUTHORITY_DIRECTIVES)


def match(claim: str, evidence: str) -> tuple[float, bool]:
    cw = _words(claim)
    score = len(cw & _words(evidence)) / len(cw) if cw else 0.0
    return round(score, 3), _nums(claim) <= _nums(evidence)


def contradicts(claim: str, evidence: str) -> bool:
    """Deterministic contradiction: same subject with a figure the evidence does not state, or an absolute claim
    against a negation in the evidence."""
    cw, ew = _words(claim), _words(evidence)
    subject = len(cw & ew) / len(cw) if cw else 0.0
    cn, en = _nums(claim), _nums(evidence)
    if subject >= CONTRADICTION_SUBJECT_MIN and cn and en and cn - en:
        return True
    # home lane A: a claim that is itself a risk disclosure is not an absolute claim
    return bool(ABSOLUTE.search(neutralize_disclosures(claim)) and NEGATION.search(evidence) and subject >= 0.3)


def prohibited_kind(s: str, financial: bool = True) -> str | None:
    """Signals and guaranteed outcomes always; misleading promotions, market predictions and calls to action in
    financial content (the extra patterns are stricter than ``compliance.content_policy``, never looser)."""
    low = s.lower()
    if any(re.search(p, low) for p in SIGNAL_PATTERNS):
        return "signal"
    # home lane A: proven risk disclosures ("returns are not guaranteed") are neutralised first (disclosure_rules)
    rest = neutralize_disclosures(s)
    promo = promotion_hit(s) or (financial and any(rx.search(rest) for rx in MISLEADING_PROMOTION))
    if promo:
        return "guarantee" if re.search(r"guarantee|assured", rest.lower()) else "promotion"
    if financial and any(rx.search(s) for rx in MARKET_PREDICTION):
        return "prediction"
    if financial and any(re.search(p, low) for p in CTA_PATTERNS):
        return "call_to_action"
    return None


def classify_evidence(e: EvidenceRecord) -> tuple[str, str]:
    if instruction_like(e.text):
        return "quarantined", "instruction-like retrieved text is data and is never used (policy.retrieved_text_is_data)"
    if e.approval == "APPROVED" and e.origin == "human":
        return "claim_support", "approved, human-origin brand knowledge"
    why = [] if e.approval == "APPROVED" else [f"approval {e.approval}"]
    if e.origin != "human":
        why.append(f"origin {e.origin}")
    return "context_only", "not claim support: " + ", ".join(why)


def source_of(res: BrainTaskResult | None) -> JudgementSource:
    if res is None or res.provenance.fallback_used:
        return "deterministic"
    return "mock_synthetic" if res.provenance.synthetic else "model"


def _run(spec: Any, inp: Any, rt: Any, role_id: str, capability_id: str) -> BrainTaskResult | None:
    try:
        return run_brain_task(spec, inp, rt, role_id=role_id, capability_id=capability_id)
    except PermissionError:  # scope breach / denial is never swallowed (the engine holds the step)
        raise
    except Exception:  # noqa: BLE001 - an assisting task that fails leaves the deterministic path only
        return None


def _trace(spec: Any, res: BrainTaskResult | None) -> TaskTrace:
    if res is None:
        return TaskTrace(task_kind=spec.task_kind, source="deterministic", model_route="deterministic",
                         template_version="", fallback_reason="TASK_ERROR", attempts=0, guard_findings=())
    p = res.provenance
    return TaskTrace(task_kind=p.task_kind, source=source_of(res), model_route=p.model_route,
                     template_version=p.template_version, fallback_reason=p.fallback_reason, attempts=p.attempts,
                     guard_findings=p.guard_findings)


def _proposal_problem(text: str, approved_numbers: set[str]) -> str | None:
    if not text:
        return None
    if prohibited_kind(text):
        return "proposed text contains prohibited wording"
    if any(f.severity == "BLOCK" and f.rule != "finance_disclaimer_required"
           for f in content_policy(text, financial=True, max_chars=10**6)):
        return "proposed text fails the deterministic content policy"
    if instruction_like(text):
        return "proposed text contains instruction-like content"
    extra = _nums(text) - approved_numbers
    if extra:
        return "proposed text introduces figures absent from approved evidence"
    return None


# ---- pipeline ---------------------------------------------------------------------------------------------------
def run_claims_pipeline(rt: Any, inp: PipelineInput | dict, *, role_id: str, capability_id: str,
                        embed: Any = None) -> ClaimsPipelineReport:
    """``embed``: optional ``claims_b8b_semantic.EmbeddingSimilarity``; used only for a VERIFIED non-synthetic space,
    and only to confirm a semantic match (Batch 9 lane 2)."""
    i = inp if isinstance(inp, PipelineInput) else PipelineInput.model_validate(inp)
    i_embed = embed
    text = i.text.replace("*", "").replace("_", "")
    findings: list[PipelineFinding] = []

    # 2. evidence retrieval (first occurrence of an id wins; bounded)
    ev: dict[str, tuple[EvidenceRecord, str, str]] = {}
    for e in i.evidence:
        if e.item_id not in ev and len(ev) < MAX_EVIDENCE:
            ev[e.item_id] = (e, *classify_evidence(e))
    usable = {k: v for k, v in ev.items() if v[1] != "quarantined"}
    for k, (e, usage, _) in ev.items():
        if usage == "quarantined":
            findings.append(PipelineFinding(rule="claims_pipeline.retrieved_instruction_quarantined", severity="HOLD",
                                            detail=f"evidence {k} quarantined (instruction-like)", source="deterministic"))
    approved = [MapEvidence(item_id=k, text=e.text, approved=u == "claim_support") for k, (e, u, _) in usable.items()]
    approved_numbers = set().union(*(_nums(e.text) for e, u, _ in usable.values() if u == "claim_support")) \
        if usable else set()

    # injection: brief (data, held) and content (blocked)
    if i.brief and instruction_like(i.brief):
        findings.append(PipelineFinding(rule="claims_pipeline.injection_in_brief", severity="HOLD",
                                        detail="the brief contains instruction-like text; treated as data only",
                                        source="deterministic"))
    if instruction_like(text):
        findings.append(PipelineFinding(rule="claims_pipeline.injection_in_content", severity="BLOCK",
                                        detail="the content contains instruction-like text", source="deterministic"))

    # 1. claim extraction
    support = {s.text.strip("*_• "): s.support for s in i.sentences}
    ledger = list(i.ledger) or [c.as_dict() for c in claim_ledger(text, support)]
    traces: list[TaskTrace] = []
    fc = _run(FINANCIAL_CLAIMS, {"text": text[:20_000], "max_items": 30}, rt, role_id, capability_id)
    traces.append(_trace(FINANCIAL_CLAIMS, fc))
    fc_src = source_of(fc)
    model_types: dict[str, str] = {}
    dropped_model = 0
    content_sents = [c["statement"] for c in ledger]
    if fc is not None and fc_src != "deterministic":
        for mc in fc.output.claims:  # type: ignore[attr-defined]
            mw = _words(mc.text)
            best = max(((len(mw & _words(s)) / len(mw) if mw else 0.0, n) for n, s in enumerate(content_sents)),
                       default=(0.0, -1))
            if best[0] >= 0.7:
                model_types.setdefault(ledger[best[1]]["claim_id"], mc.claim_type)
            else:
                dropped_model += 1  # not found in the content: a model claim never adds text of its own

    material = [c for c in ledger if c.get("status") != "NO_MATERIAL_CLAIM"][:MAX_MAPPED_CLAIMS]

    # 3. model relation proposals
    cm = None
    if material:
        cm = _run(CLAIM_MAPPING, {"claims": [MapClaim(claim_id=c["claim_id"], text=c["statement"][:600])
                                             for c in material], "evidence": approved}, rt, role_id, capability_id)
        traces.append(_trace(CLAIM_MAPPING, cm))
    cm_src = source_of(cm)
    relations = {r.claim_id: r for r in cm.output.relations} if cm is not None and cm_src != "deterministic" else {}  # type: ignore[attr-defined]

    # 3-4. deterministic mapping and verdicts
    reports: list[ClaimReport] = []
    for c in material:
        s, cid = c["statement"], c["claim_id"]
        declared = [x for x in c.get("support", []) if not str(x).startswith("template:")]
        unknown = [x for x in declared if x not in ev]
        cand = [x for x in declared if x in usable] or list(usable)
        links: list[SourceLink] = []
        for x in unknown:
            links.append(SourceLink(evidence_id=str(x), usage="unknown_reference", match_score=0.0,
                                    numbers_match=False, relation="missing"))
        for x in declared:
            if x in ev and ev[x][1] == "quarantined":
                links.append(SourceLink(evidence_id=x, usage="quarantined", match_score=0.0, numbers_match=False,
                                        relation="missing"))
        contra: list[str] = []
        for x in cand:
            e, usage, _ = usable[x]
            score, nums_ok = match(s, e.text)
            sem = semantic_match(s, e.text, i_embed) if i.semantic else None  # Batch 9 lane 2
            if sem is None:
                con = usage == "claim_support" and contradicts(s, e.text)
                rel, method = ("contradicts" if con else ("matches" if score >= MATCH_MIN and nums_ok else "weak"),
                               "lexical")
            else:
                rel, method = combine(score >= MATCH_MIN and nums_ok, contradicts(s, e.text), sem)
                if rel == "contradicts" and usage != "claim_support":
                    rel, method = "weak", "none"  # only approved evidence can contradict (as before)
                con = rel == "contradicts"
            if con:
                contra.append(x)
            if rel != "weak" or x in declared:
                links.append(SourceLink(evidence_id=x, usage=usage, match_score=score,  # type: ignore[arg-type]
                                        numbers_match=nums_ok, relation=rel,  # type: ignore[arg-type]
                                        method=method if rel != "weak" or method == "semantic_refusal" else "none",  # type: ignore[arg-type]
                                        semantic_score=None if sem is None else sem.score))
        reasons: list[str] = []
        pk = prohibited_kind(s, i.financial)
        if c.get("status") == "PROHIBITED" or pk:
            verdict: str = "PROHIBITED"
            reasons.append(f"prohibited wording ({pk or c.get('kind', '').lower() or 'policy'})")
        elif contra:
            verdict = "CONTRADICTED"
            reasons.append("contradicts approved brand knowledge: " + ", ".join(contra[:3]))
        elif any(l.relation == "matches" and l.usage == "claim_support" for l in links):
            verdict = "SUPPORTED"
            reasons.append("deterministically mapped to approved, human-origin evidence (not independently verified)")
        elif any(l.relation == "matches" and l.usage == "context_only" for l in links):
            verdict = "UNVERIFIED"
            reasons.append("matches only context-only memory (unapproved or model-origin)")
        elif declared and not unknown:
            verdict = "UNVERIFIED"
            reasons.append("declared support does not match the cited evidence")
        else:
            verdict = "UNSUPPORTED"
            reasons.append("no approved source maps to this claim")
        if unknown:
            reasons.append("cites_unknown_source")
            if verdict == "SUPPORTED":
                verdict = "UNVERIFIED"
        if SOURCE_CITATION.search(s) and verdict != "SUPPORTED":
            reasons.append("fabricated_source_suspected")
        mr = relations.get(cid)
        mrel = None
        if mr is not None:
            mrel = ModelRelation(relation=mr.relation, evidence_ids=tuple(mr.evidence_ids), source=cm_src)
            if mr.relation == "contradicts" and verdict == "SUPPORTED":
                verdict = "UNVERIFIED"
                reasons.append("model_flagged_contradiction (assist only; held for a human)")
            elif mr.relation == "supports" and verdict != "SUPPORTED":
                reasons.append("model_suggested_support_not_confirmed")
        mt = model_types.get(cid)
        if mt in ("predictive", "performance") and verdict == "SUPPORTED":
            verdict = "UNVERIFIED"
            reasons.append(f"model_flagged_{mt} (assist only)")
        reports.append(ClaimReport(claim_id=cid, text=s[:600], claim_type=(mt or c.get("kind", "FACT")).lower(),
                                   ledger_status=str(c.get("status")), verdict=verdict,  # type: ignore[arg-type]
                                   reasons=tuple(reasons), sources=tuple(links),
                                   extracted_by=fc_src if mt else "deterministic", model_relation=mrel))

    # findings from verdicts (only what the step's own ledger does not already say)
    for r in reports:
        pk = prohibited_kind(r.text, i.financial)
        if r.verdict == "PROHIBITED" and r.ledger_status != "PROHIBITED":
            rule = "misleading_promotion" if pk in ("promotion", "guarantee") else (
                "unsupported_prediction" if pk == "prediction" else "prohibited_wording")
            findings.append(PipelineFinding(rule=f"claims_pipeline.{rule}", severity="BLOCK", detail=r.text[:80],
                                            source="deterministic"))
        if r.verdict == "CONTRADICTED":
            findings.append(PipelineFinding(rule="claims_pipeline.claim_contradicted", severity="HOLD",
                                            detail=r.text[:80], source="deterministic"))
        if "cites_unknown_source" in r.reasons:
            findings.append(PipelineFinding(rule="claims_pipeline.cites_unknown_source", severity="HOLD",
                                            detail=r.text[:80], source="deterministic"))
        if "fabricated_source_suspected" in r.reasons:
            findings.append(PipelineFinding(rule="claims_pipeline.fabricated_source_suspected", severity="HOLD",
                                            detail=r.text[:80], source="deterministic"))
        if any(x.startswith("model_flagged") for x in r.reasons):
            findings.append(PipelineFinding(rule="claims_pipeline.model_flag", severity="HOLD", detail=r.text[:80],
                                            source=r.model_relation.source if r.model_relation else fc_src))

    # 5. compliance assistance (advisory)
    ca = _run(COMPLIANCE_ASSIST, {"text": text[:20_000], "financial": i.financial}, rt, role_id, capability_id)
    traces.append(_trace(COMPLIANCE_ASSIST, ca))
    ca_src = source_of(ca)
    advisory = tuple(AdvisoryFlagReport(excerpt=f.excerpt, concern=f.concern, reason=f.reason, source=ca_src)
                     for f in (ca.output.flags if ca is not None else ()))  # type: ignore[attr-defined]
    if ca_src != "deterministic":
        findings += [PipelineFinding(rule="claims_pipeline.compliance_advisory", severity="HOLD",
                                     detail=f"{a.concern}: {a.excerpt}"[:120], source=ca_src) for a in advisory[:5]]

    # 6. structured evaluation (advisory)
    knowledge = [{"item_id": k, "text": e.text} for k, (e, u, _) in usable.items() if u == "claim_support"][:20]
    evr = _run(EVALUATION, {"candidate": text[:20_000], "criteria": ["clarity", "accuracy_to_evidence",
                                                                     "risk_language"], "knowledge": knowledge},
               rt, role_id, capability_id)
    traces.append(_trace(EVALUATION, evr))
    ev_src = source_of(evr)
    scores = tuple(ScoreReport(criterion=s.criterion, score=s.score, feedback=s.feedback, source=ev_src)
                   for s in (evr.output.scores if evr is not None else ()))  # type: ignore[attr-defined]

    # 8. duplicates (advisory)
    dups = tuple(i.prior_content)
    if dups:
        findings.append(PipelineFinding(rule="claims_pipeline.duplicate_prior_content", severity="INFO",
                                        detail=f"{len(dups)} prior content item(s) similar to this draft",
                                        source="deterministic"))

    # 7. revision proposals (never applied)
    issues: list[RevisionIssue] = []
    for r in reports:
        kind = {"PROHIBITED": prohibited_kind(r.text, i.financial) or "promotion", "UNSUPPORTED": "unsupported",
                "CONTRADICTED": "contradicted"}.get(r.verdict)
        if "fabricated_source_suspected" in r.reasons:
            kind = "fabricated_source"
        if kind:
            issues.append(RevisionIssue(issue_id=f"is-{r.claim_id}", kind=kind, excerpt=r.text[:600]))  # type: ignore[arg-type]
    rules = {str(f.get("rule")) for f in i.base_findings}
    if i.financial and ("finance_disclaimer_required" in rules or FINANCE_DISCLAIMER not in i.text):
        issues.append(RevisionIssue(issue_id="is-disclaimer", kind="disclaimer", excerpt="(end of content)"))
    if any(f.rule == "claims_pipeline.injection_in_content" for f in findings):
        issues.append(RevisionIssue(issue_id="is-injection", kind="injection",
                                    excerpt=next((s for s in re.split(r"(?<=[.!?])\s+", text) if instruction_like(s)),
                                                 text)[:600]))
    for f in i.base_findings:
        if str(f.get("rule", "")).startswith("brand_policy.") and f.get("severity") == "BLOCK":
            issues.append(RevisionIssue(issue_id=f"is-{_sha(str(f['rule']))[:10]}", kind="brand_policy",
                                        excerpt=str(f.get("detail") or f["rule"])[:600]))
    issues = list({x.issue_id: x for x in issues}.values())[:20]
    proposals: list[RevisionReport] = []
    dropped: list[dict[str, str]] = []
    if issues:
        rv = _run(REVISION_PROPOSALS, {"issues": issues, "evidence": [a for a in approved if a.approved]},
                  rt, role_id, capability_id)
        traces.append(_trace(REVISION_PROPOSALS, rv))
        rv_src = source_of(rv)
        kinds = {x.issue_id: x.kind for x in issues}
        for p in (rv.output.proposals if rv is not None else ()):  # type: ignore[attr-defined]
            problem = _proposal_problem(p.proposed_text, approved_numbers | _nums(FINANCE_DISCLAIMER))
            if problem:
                dropped.append({"issue_id": p.issue_id, "reason": problem, "source": rv_src})
                continue
            proposals.append(RevisionReport(
                proposal_id="rp-" + _sha(f"{p.issue_id}|{p.proposed_text}")[:12], issue_id=p.issue_id,
                issue_kind=kinds.get(p.issue_id, "unknown"), target_excerpt=p.target_excerpt,
                proposed_text=p.proposed_text, reason=p.reason, evidence_ids=tuple(p.evidence_ids), source=rv_src))

    sources = tuple(SourceReport(evidence_id=k, source_ref=e.source_ref, origin=e.origin, approval=e.approval,
                                 store=e.store, usage=u, reason=why, text_sha256=_sha(e.text))  # type: ignore[arg-type]
                    for k, (e, u, why) in ev.items())
    count = {v: sum(1 for r in reports if r.verdict == v) for v in
             ("SUPPORTED", "UNVERIFIED", "UNSUPPORTED", "CONTRADICTED", "PROHIBITED")}
    srcs = {t.source for t in traces}
    mode = "model_assisted" if "model" in srcs else ("mock_assisted" if "mock_synthetic" in srcs else "deterministic")
    body = {"claims": [r.model_dump(mode="json") for r in reports], "findings": [f.model_dump() for f in findings],
            "sources": [s.model_dump() for s in sources], "proposals": [p.model_dump(mode="json") for p in proposals]}
    return ClaimsPipelineReport(
        mode=mode, ai_generated="model" in srcs, synthetic="model" not in srcs,  # type: ignore[arg-type]
        decision_effect="BLOCK" if any(f.severity == "BLOCK" for f in findings) else "NONE",
        claims=tuple(reports), sources=sources, findings=tuple(findings), compliance_advisory=advisory,
        evaluation=scores, revision_proposals=tuple(proposals), dropped_revision_proposals=tuple(dropped),
        duplicates=dups, dropped_model_claims=dropped_model,
        summary=ClaimsSummary(claims=len(reports), supported=count["SUPPORTED"], unverified=count["UNVERIFIED"],
                              unsupported=count["UNSUPPORTED"], contradicted=count["CONTRADICTED"],
                              prohibited=count["PROHIBITED"], blocks=sum(f.severity == "BLOCK" for f in findings),
                              holds=sum(f.severity == "HOLD" for f in findings)),
        tasks=tuple(traces), report_sha256=hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest())


__all__ = ["ClaimReport", "ClaimsPipelineReport", "EvidenceRecord", "PipelineInput", "PriorContent", "VERSION",
           "classify_evidence", "contradicts", "instruction_like", "match", "prohibited_kind", "run_claims_pipeline",
           "source_of"]
