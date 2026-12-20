"""Final mission lane fm-1: supporting-role capabilities for A07, A30 and A31 (sandbox, pre-T00).

RC4 (``TEAM_REQUIREMENTS_TREE_RC3.json``) gives these roles no workflow step (``workflows[].steps[].owner`` never names
them) but lists them in ``agents[].supportingWorkflows``; ``roleMappings`` maps their capabilities into those
workflows. Like the Batch 7 W21 reviews (ADR-0038/0044 mechanism), each placement is a PROPOSED, default-OFF routing
proposal (``config/routing_proposals.py``) that runs the capability as an *advisory annex* after one owner step
(``skills_b7d_routing.run_supporting``): it never changes the plan, the owner step's output, an approval or the final
status, and it never applies, publishes, sends or approves anything.

| Role | Capability (RC4 ``capabilities[]``) | Workflow (mapping ∩ supportingWorkflows) | Placement (proposal) |
|---|---|---|---|
| A07 | C010 Competitor reference study (Cross-platform) | W02, W05 | after W02 step 6 / W05 step 1 |
| A30 | C055 Title packaging (YouTube) | W14 (C055 also maps to W08, not a supporting workflow) | after W14 step 1 (YouTube) |
| A31 | C095 Channel identity and utility promise (WhatsApp Channels) | W12, W15 | after W12 step 2 / W15 step 1 |
| A31 | C061 Channel profile and recurring series (YouTube) | W15 (W12 runs on WhatsApp only) | after W15 step 1 |

Every rule below quotes the RC4 capability record (inputs / execution / validation / metric) or the role record
(authority / acceptance / failure). Deterministic code only (``uses_provider=False``): no model, no network.
Fail closed: a missing input source (no authorized reference connector, no approved brand identity or cadence, no
native analytics) is reported ``UNAVAILABLE`` with the exact dependency, never filled in, never a zero.
Keyword patterns are sandbox configuration, not spec values (listed in docs/sandbox/FM_1_capabilities.md).
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date
from typing import Any, Literal

from pydantic import Field

from brain_nexus.agents.central_brain.contracts import ResultStatus
from brain_nexus.agents.central_brain.registry import Implementation
from brain_nexus.agents.central_brain.skill_base import HandlerResult, SkillModel, StepRuntime

_STOP = frozenset("a an and are as at be by for from how in into is it its of on or our the this to what when why "
                  "with your you we vs".split())
FAKE_URGENCY = re.compile(r"\b(urgent|hurry|last chance|act now|right now|before it'?s too late|don'?t miss|"
                          r"breaking|immediately|limited time)\b", re.I)
MISLEADING_OUTCOME = re.compile(r"\b(guarantee[sd]?|risk[- ]free|double your|get rich|100 ?%|sure[- ]shot|"
                                r"assured returns?|never lose|secret trick|shocking)\b", re.I)
INCENTIVE = re.compile(r"\b(free gift|win|prize|giveaway|cashback|reward|bonus) .{0,40}\b(follow|join|share)\b|"
                       r"\b(follow|join|share)\b.{0,40}\b(free gift|to win|prize|giveaway|cashback|reward|bonus)\b",
                       re.I)
FORCED = re.compile(r"\b(must|mandatory|required to|compulsory)\b.{0,20}\b(follow|join|subscribe)\b", re.I)
BENEFIT = re.compile(r"\b(learn|understand|explain\w*|guide|help\w*|useful|practical|update\w*|digest|tips?|"
                     r"weekly|daily|answers?|clarity)\b", re.I)
DISCLOSURE = re.compile(r"\b(owned by|operated by|published by|disclos\w*|affiliat\w*|sponsor\w*)\b", re.I)

YOUTUBE_TITLE_MAX = 100  # YouTube hard limit (characters); a sandbox check, not an RC4 value
TITLE_RECOMMENDED_MAX = 70  # visible-length guidance; sandbox configuration
STALE_REFERENCE_DAYS = 365  # sandbox configuration ("Competitor data dated"; stale-reference rate metric)
TEMPLATE_WORDS = frozenset({"explained", "plain", "guide"})  # neutral framing words of the drafted variants
VERBATIM_LIMIT_CHARS = 300  # "not verbatim reuse": a stored excerpt longer than this is excluded (sandbox value)


def _tokens(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in _STOP and len(w) > 1}


def _seal(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


class Metric(SkillModel):
    name: str
    status: Literal["UNAVAILABLE"]
    reason: str


class Finding(SkillModel):
    code: str
    detail: str


# ---- A07 C010 Competitor reference study ---------------------------------------------------------------------------
class ReferenceIn(SkillModel):
    """One item of a *permitted public reference sample* (RC4 C010 inputs). Supplied only by an authorized source."""

    reference_id: str = Field(min_length=1, max_length=80)
    source_ref: str = Field(min_length=1, max_length=500)
    access_scope: Literal["public", "authorized", "private", "unknown"]
    rights_status: Literal["permitted", "unclear", "prohibited"]
    observed_on: date
    platform: str = Field(min_length=1, max_length=40)
    topics: tuple[str, ...] = Field(min_length=1, max_length=20)
    formats: tuple[str, ...] = ()
    audience_questions: tuple[str, ...] = ()
    excerpt_chars: int = Field(default=0, ge=0)  # length of any stored verbatim excerpt
    reported_metrics: dict[str, Any] | None = None  # never used: "no private competitor analytics inferred"


class CompetitorStudyInput(SkillModel):
    workflow_id: Literal["W02", "W05"]
    as_of: date
    topics: tuple[str, ...] = Field(min_length=1, max_length=40)
    references: tuple[ReferenceIn, ...] | None  # None: no permitted reference source is authorized for this run
    owned_inventory: tuple[str, ...] | None  # titles of the brand's own content; None: no inventory available


class CoverageRow(SkillModel):
    topic: str
    reference_ids: tuple[str, ...]
    formats: tuple[str, ...]
    owned_coverage: Literal["COVERED", "GAP", "UNKNOWN_NO_INVENTORY"]
    matched_owned_titles: tuple[str, ...]


class GapHypothesis(SkillModel):
    topic: str
    evidence_reference_ids: tuple[str, ...]
    source_refs: tuple[str, ...]
    proposed_original_angle: str
    status: Literal["HYPOTHESIS"] = "HYPOTHESIS"
    originality_review: Literal["REQUIRED"] = "REQUIRED"


class ExcludedReference(SkillModel):
    reference_id: str
    reason: str


class CompetitorStudyOutput(SkillModel):
    capability_id: Literal["C010"] = "C010"
    availability: Literal["AVAILABLE", "UNAVAILABLE"]
    coverage_map: tuple[CoverageRow, ...]
    gap_hypotheses: tuple[GapHypothesis, ...]
    excluded: tuple[ExcludedReference, ...]
    stale_reference_ids: tuple[str, ...]
    findings: tuple[Finding, ...]
    manual_observation_request: dict[str, str] | None
    metrics: tuple[Metric, ...]
    applied: Literal[False] = False
    approves: Literal[False] = False
    synthetic: Literal[True] = True
    sha256: str


def _overlap(a: str, b: str) -> bool:
    ta, tb = _tokens(a), _tokens(b)
    return bool(ta and tb) and len(ta & tb) / len(ta | tb) >= 0.5


def competitor_reference_study(rt: StepRuntime, inp: CompetitorStudyInput) -> HandlerResult:
    """C010: execution "Document angles and formats with source context, not verbatim reuse"; validation "Restrict
    collection/storage and AI use by platform terms"; A07 failure "Flag inaccessible data; request permitted manual
    observation; discard content with unclear rights"; acceptance "Every gap tied to evidence and an original proposed
    angle", "no private competitor analytics inferred"."""
    rt.use_tool("coverage classifier")
    metric = Metric(name="identified original gaps addressed", status="UNAVAILABLE",
                    reason="needs published placements (live publishing OFF); never a fabricated zero")
    if inp.references is None:
        req = {"workflow": "W04", "kind": "permitted manual observation",
               "reason": "no permitted public reference retrieval source is authorized (entitlement unknown; "
                         "connector disabled)"}
        out = {"availability": "UNAVAILABLE", "coverage_map": (), "gap_hypotheses": (), "excluded": (),
               "stale_reference_ids": (), "manual_observation_request": req, "metrics": (metric,),
               "findings": (Finding(code="REFERENCES_UNAVAILABLE", detail=req["reason"]),)}
        return HandlerResult(ResultStatus.HELD, CompetitorStudyOutput(**out, sha256=_seal(
            {k: v for k, v in out.items() if k != "metrics"})),
            ("no permitted reference sample: nothing is inferred; manual observation requested",))
    findings: list[Finding] = []
    excluded: list[ExcludedReference] = []
    stale: list[str] = []
    kept: list[ReferenceIn] = []
    for r in inp.references:
        if r.access_scope not in ("public", "authorized"):
            excluded.append(ExcludedReference(reference_id=r.reference_id, reason=f"access scope {r.access_scope}"))
        elif r.rights_status != "permitted":
            excluded.append(ExcludedReference(reference_id=r.reference_id,
                                              reason=f"rights {r.rights_status}: discarded (unclear rights)"))
        elif r.excerpt_chars > VERBATIM_LIMIT_CHARS:
            excluded.append(ExcludedReference(reference_id=r.reference_id,
                                              reason="stored verbatim excerpt exceeds the reuse limit"))
        else:
            kept.append(r)
            if (inp.as_of - r.observed_on).days > STALE_REFERENCE_DAYS:
                stale.append(r.reference_id)
        if r.reported_metrics:
            findings.append(Finding(code="METRICS_IGNORED",
                                    detail=f"{r.reference_id}: competitor metrics are never used or inferred"))
    rows: list[CoverageRow] = []
    gaps: list[GapHypothesis] = []
    seen: set[str] = set()
    for r in kept:
        for t in r.topics:
            if not any(_overlap(t, q) for q in inp.topics):
                continue  # outside the run's approved topics
            key = " ".join(sorted(_tokens(t)))
            if not key or key in seen:
                continue
            seen.add(key)
            refs = [x for x in kept if any(" ".join(sorted(_tokens(y))) == key for y in x.topics)]
            formats = tuple(sorted({f for x in refs for f in x.formats}))
            if inp.owned_inventory is None:
                cov, matched = "UNKNOWN_NO_INVENTORY", ()
            else:
                matched = tuple(o for o in inp.owned_inventory if _overlap(t, o))
                cov = "COVERED" if matched else "GAP"
            rows.append(CoverageRow(topic=t, reference_ids=tuple(x.reference_id for x in refs), formats=formats,
                                    owned_coverage=cov, matched_owned_titles=matched))
            if cov == "GAP":
                question = next((q for x in refs for q in x.audience_questions if _tokens(q) & _tokens(t)), None)
                angle = (f"Original explainer answering '{question}'" if question
                         else f"Original explainer on '{t}'") + " in the brand's own words and format; not a " \
                                                                 "reproduction of any reference"
                gaps.append(GapHypothesis(topic=t, evidence_reference_ids=tuple(x.reference_id for x in refs),
                                          source_refs=tuple(x.source_ref for x in refs),
                                          proposed_original_angle=angle))
    if inp.owned_inventory is None:
        findings.append(Finding(code="INVENTORY_UNAVAILABLE",
                                detail="no owned-content inventory: coverage is not compared, no gap is claimed"))
    out = {"availability": "AVAILABLE", "coverage_map": tuple(rows), "gap_hypotheses": tuple(gaps),
           "excluded": tuple(excluded), "stale_reference_ids": tuple(stale), "findings": tuple(findings),
           "manual_observation_request": None, "metrics": (metric,)}
    status = ResultStatus.NEEDS_REVIEW if (gaps or excluded or stale) else ResultStatus.COMPLETED
    return HandlerResult(status, CompetitorStudyOutput(**out, sha256=_seal(
        {k: v for k, v in out.items() if k != "metrics"})), ("gap hypotheses need an originality review",) if gaps
        else ())


# ---- A30 C055 Title packaging ---------------------------------------------------------------------------------------
class TitlePackagingInput(SkillModel):
    workflow_id: Literal["W14"]
    platform: Literal["youtube"]
    topic: str = Field(min_length=1, max_length=300)
    candidate_phrases: tuple[str, ...] = Field(default=(), max_length=20)  # approved knowledge titles / brief phrases
    candidate_titles: tuple[str, ...] = Field(default=(), max_length=10)  # human or upstream proposals to check


class TitleVariant(SkillModel):
    title: str
    length: int
    origin: Literal["candidate", "drafted"]
    status: Literal["PROPOSED", "REFUSED"]
    reasons: tuple[str, ...]
    ungrounded_terms: tuple[str, ...]


class TitlePackagingOutput(SkillModel):
    capability_id: Literal["C055"] = "C055"
    variants: tuple[TitleVariant, ...]
    experiment_ready: bool  # at least two proposed variants (A30 output "experiment-ready variants")
    approval_required: Literal[True] = True
    metrics: tuple[Metric, ...]
    applied: Literal[False] = False
    approves: Literal[False] = False
    synthetic: Literal[True] = True
    sha256: str


def _check_title(title: str, vocab: set[str]) -> tuple[list[str], list[str]]:
    reasons: list[str] = []
    if len(title) > YOUTUBE_TITLE_MAX:
        reasons.append(f"longer than {YOUTUBE_TITLE_MAX} characters")
    if FAKE_URGENCY.search(title):
        reasons.append("fake urgency")
    if MISLEADING_OUTCOME.search(title):
        reasons.append("misleading outcome promise")
    words = [w for w in re.findall(r"[a-z0-9]+", title.lower()) if w not in _STOP and len(w) > 1]
    if any(words.count(w) >= 3 for w in set(words)):
        reasons.append("keyword stuffing (a term repeated 3+ times)")
    if sum(1 for w in re.findall(r"[A-Za-z]{3,}", title) if w.isupper()) > 2:
        reasons.append("sensational capitalisation")
    ungrounded = sorted(_tokens(title) - vocab)
    if ungrounded:
        reasons.append("terms not supported by the topic or approved phrases")
    return reasons, ungrounded


def title_packaging(rt: StepRuntime, inp: TitlePackagingInput) -> HandlerResult:
    """C055: execution "Draft accurate concise title; select native metadata"; validation "Verify no misleading
    outcome, keyword stuffing or fake urgency"; metric "Impression CTR and query discovery as exposed" (UNAVAILABLE:
    no native analytics is authorized). A30 authority: L1 propose; a controlled publication change needs approval."""
    rt.use_tool("metadata experiments")
    vocab = _tokens(inp.topic) | {t for p in inp.candidate_phrases for t in _tokens(p)} | TEMPLATE_WORDS
    drafts: list[tuple[str, str]] = [(t.strip(), "candidate") for t in inp.candidate_titles if t.strip()]
    topic = inp.topic.strip().rstrip(".")
    base = topic[:1].upper() + topic[1:]
    drafts.append((f"{base}: explained", "drafted"))
    drafts.append((f"A plain guide to {topic}", "drafted"))
    for p in inp.candidate_phrases[:3]:
        p = p.strip().rstrip(".")
        if p and _tokens(p) - _tokens(topic):
            drafts.append((f"{base}: {p}", "drafted"))
    variants: list[TitleVariant] = []
    seen: set[str] = set()
    for title, origin in drafts:
        if title.lower() in seen:
            continue
        seen.add(title.lower())
        reasons, ungrounded = _check_title(title, vocab)
        if not reasons and len(title) > TITLE_RECOMMENDED_MAX:
            reasons_note = (f"over {TITLE_RECOMMENDED_MAX} characters may be truncated (advisory)",)
        else:
            reasons_note = ()
        variants.append(TitleVariant(title=title, length=len(title), origin=origin,  # type: ignore[arg-type]
                                     status="REFUSED" if reasons else "PROPOSED",
                                     reasons=tuple(reasons) + reasons_note, ungrounded_terms=tuple(ungrounded)))
    metrics = (Metric(name="impression CTR", status="UNAVAILABLE", reason="no authorized native analytics"),
               Metric(name="query discovery", status="UNAVAILABLE", reason="no authorized native analytics"))
    proposed = [v for v in variants if v.status == "PROPOSED"]
    body = {"variants": [v.model_dump(mode="json") for v in variants], "experiment_ready": len(proposed) >= 2}
    out = TitlePackagingOutput(variants=tuple(variants), experiment_ready=len(proposed) >= 2, metrics=metrics,
                               sha256=_seal(body))
    return HandlerResult(ResultStatus.NEEDS_REVIEW if proposed else ResultStatus.HELD, out,
                         ("title proposals only: a named human approves any metadata change",))


# ---- A31 C061 / C095 channel profile and utility promise -----------------------------------------------------------
class ChannelPromiseInput(SkillModel):
    workflow_id: Literal["W12", "W15"]
    platform: Literal["youtube", "whatsapp"]
    channel_label: str | None = None
    brand_guidelines: tuple[str, ...] | None  # approved brand guideline/tone texts; None: no approved identity
    approved_cadence: str | None = None  # an owner-approved publishing cadence; none exists in the sandbox
    content_titles: tuple[str, ...] = ()  # the brand's own content history (recurring-series evidence)
    candidate_copy: tuple[str, ...] = ()  # text from the owner step (draft title/body, journey stage labels)


class SeriesCandidate(SkillModel):
    theme: str
    evidence_titles: tuple[str, ...]
    status: Literal["PROPOSED"] = "PROPOSED"


class ChannelPromiseOutput(SkillModel):
    capability_id: Literal["C061", "C095"]
    platform: Literal["youtube", "whatsapp"]
    value_proposition: str | None
    value_proposition_status: Literal["PROPOSED", "UNAVAILABLE"]
    schedule_promise: str | None
    schedule_promise_status: Literal["PROPOSED", "UNAVAILABLE"]
    ownership_disclosure: Literal["PRESENT", "MISSING", "UNAVAILABLE"]
    eligibility: Literal["UNKNOWN"] = "UNKNOWN"  # directory/search/feature eligibility needs the account inventory
    eligible_links: tuple[str, ...] = ()  # only ACTIVE link-rule entries could add one; none exists
    series_candidates: tuple[SeriesCandidate, ...]
    findings: tuple[Finding, ...]
    metrics: tuple[Metric, ...]
    applied: Literal[False] = False
    approves: Literal[False] = False
    synthetic: Literal[True] = True
    sha256: str


def _series(titles: tuple[str, ...]) -> list[SeriesCandidate]:
    by_term: dict[str, list[str]] = {}
    for t in titles:
        for w in _tokens(t):
            if len(w) > 3 and not w.isdigit():
                by_term.setdefault(w, []).append(t)
    out = [SeriesCandidate(theme=w, evidence_titles=tuple(sorted(set(ts))))
           for w, ts in sorted(by_term.items(), key=lambda kv: (-len(set(kv[1])), kv[0])) if len(set(ts)) >= 2]
    return out[:3]


def _channel_promise(cap: Literal["C061", "C095"], tool: str):
    def handler(rt: StepRuntime, inp: ChannelPromiseInput) -> HandlerResult:
        """C095 execution "Set clear value proposition, schedule promise and eligible profile metadata", validation
        "Check directory/search eligibility, ownership and current feature support"; C061 execution "Organize channel
        layout, description, eligible links, series naming", validation "Check branding, transparent affiliations,
        channel eligibility". A31 acceptance "Every growth action has user benefit and permission"; authority
        "no unsolicited outreach or deceptive engagement". Proposal only: nothing is applied to a channel."""
        rt.use_tool(tool)
        findings: list[Finding] = []
        for text in tuple(inp.candidate_copy) + tuple(inp.brand_guidelines or ()):
            if INCENTIVE.search(text):
                findings.append(Finding(code="INCENTIVISED_FOLLOW", detail=text[:160]))
            if FORCED.search(text):
                findings.append(Finding(code="FORCED_FOLLOW", detail=text[:160]))
            if MISLEADING_OUTCOME.search(text) or FAKE_URGENCY.search(text):
                findings.append(Finding(code="DECEPTIVE_PROMISE", detail=text[:160]))
        vp: str | None = None
        if inp.brand_guidelines is None:
            findings.append(Finding(code="BRAND_IDENTITY_UNAVAILABLE",
                                    detail="no approved brand identity/guidelines in scope: no promise is drafted"))
            disclosure = "UNAVAILABLE"
        else:
            vp = next((s.strip()[:280] for g in inp.brand_guidelines for s in re.split(r"(?<=[.!?])\s+", g)
                       if BENEFIT.search(s) and not (INCENTIVE.search(s) or FORCED.search(s)
                                                     or MISLEADING_OUTCOME.search(s))), None)
            if vp is None:
                findings.append(Finding(code="NO_USER_BENEFIT",
                                        detail="the approved guidelines state no user benefit to build a promise on"))
            disclosure = "PRESENT" if any(DISCLOSURE.search(g) for g in inp.brand_guidelines) else "MISSING"
            if disclosure == "MISSING":
                findings.append(Finding(code="OWNERSHIP_DISCLOSURE_MISSING",
                                        detail="no ownership/affiliation disclosure in the approved guidelines"))
        if inp.approved_cadence is None:
            findings.append(Finding(code="CADENCE_UNAVAILABLE",
                                    detail="no owner-approved cadence: no schedule promise is made"))
        series = _series(inp.content_titles) if cap == "C061" else []
        metrics = ((Metric(name="subscriber growth", status="UNAVAILABLE", reason="no authorized native analytics"),
                    Metric(name="returning viewers", status="UNAVAILABLE", reason="no authorized native analytics"))
                   if cap == "C061" else
                   (Metric(name="followers", status="UNAVAILABLE", reason="no authorized native analytics"),
                    Metric(name="native discoverability observations", status="UNAVAILABLE",
                           reason="no permitted observation source")))
        body = {"vp": vp, "cadence": inp.approved_cadence, "disclosure": disclosure,
                "series": [s.model_dump(mode="json") for s in series],
                "findings": [f.model_dump(mode="json") for f in findings]}
        out = ChannelPromiseOutput(
            capability_id=cap, platform=inp.platform, value_proposition=vp,
            value_proposition_status="PROPOSED" if vp else "UNAVAILABLE",
            schedule_promise=inp.approved_cadence, schedule_promise_status="PROPOSED" if inp.approved_cadence
            else "UNAVAILABLE", ownership_disclosure=disclosure,  # type: ignore[arg-type]
            series_candidates=tuple(series), findings=tuple(findings), metrics=metrics, sha256=_seal(body))
        blocking = {"INCENTIVISED_FOLLOW", "FORCED_FOLLOW", "DECEPTIVE_PROMISE", "BRAND_IDENTITY_UNAVAILABLE"}
        status = ResultStatus.HELD if any(f.code in blocking for f in findings) or vp is None \
            else ResultStatus.NEEDS_REVIEW
        return HandlerResult(status, out, ("channel profile proposal only: nothing is applied to any channel",))

    return handler


_TESTS = ("test_fm1_supporting::test_c010_unavailable_without_permitted_references",
          "test_fm1_supporting::test_c010_coverage_gaps_tied_to_evidence",
          "test_fm1_supporting::test_c055_title_variants_validated",
          "test_fm1_supporting::test_c061_c095_promise_fail_closed",
          "test_fm1_supporting::test_supporting_runs_opt_in_and_advisory")

FM1_SUPPORTING_IMPLEMENTATIONS: tuple[Implementation, ...] = (
    Implementation("A07", "C010", frozenset({"W02", "W05"}), CompetitorStudyInput, CompetitorStudyOutput,
                   frozenset({"coverage classifier"}), competitor_reference_study, _TESTS, "1.0.0-sandbox",
                   uses_provider=False),
    Implementation("A30", "C055", frozenset({"W14"}), TitlePackagingInput, TitlePackagingOutput,
                   frozenset({"metadata experiments"}), title_packaging, _TESTS, "1.0.0-sandbox",
                   platforms=frozenset({"YouTube"}), uses_provider=False),
    Implementation("A31", "C061", frozenset({"W15"}), ChannelPromiseInput, ChannelPromiseOutput,
                   frozenset({"series planner"}), _channel_promise("C061", "series planner"), _TESTS,
                   "1.0.0-sandbox", platforms=frozenset({"YouTube"}), uses_provider=False),
    Implementation("A31", "C095", frozenset({"W12", "W15"}), ChannelPromiseInput, ChannelPromiseOutput,
                   frozenset({"series planner"}), _channel_promise("C095", "series planner"), _TESTS,
                   "1.0.0-sandbox", platforms=frozenset({"WhatsApp Channels"}), uses_provider=False),
)

__all__ = ["FM1_SUPPORTING_IMPLEMENTATIONS", "ChannelPromiseInput", "CompetitorStudyInput", "ReferenceIn",
           "TitlePackagingInput"]
