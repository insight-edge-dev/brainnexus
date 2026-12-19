"""Sandbox implementations for W07 "Creative Think Tank and multidisciplinary decision".

The Central Brain's bounded multi-agent deliberation. Six (role, capability) handlers in the spec's order;
everything is deterministic code (no LLM, no provider, no network):

| Step | Role | Capability | Output (spec wording) |
|---|---|---|---|
| 1 | A03 Orchestration | O03 operating capability (W07 variant) | session plan and specific decision owner |
| 2 | A55 Research & Intelligence Prompt Specialist | O55 operating capability (new) | independent option records |
| 3 | A04 Decision Intelligence | O04 operating capability (W07 variant) | challenge matrix |
| 4 | A18 Creative Director | C022 Storyboard and shot list (W07 variant) | one proposed plan with alternatives/dissent |
| 5 | A44 Risk & Quality Audit | C042 Asset withdrawal and correction (W07 variant) | review and disposition |
| 6 | A48 Knowledge & Memory | C035 Asset naming and versioning (W07 variant) | session record + Context Passport update |

Rules, from the W07 step gates, its exceptions and acceptance, and the BUILD-O03/O04/O55/C022/C042/C035 entries:

* Participants come from the existing role pool (``PARTICIPANT_POOL``); at most ``MAX_PARTICIPANTS``; only the
  perspectives asked for plus the mandatory compliance lens (and the evidence lens for an executive council).
  A participant is a deterministic *lens* evaluated inside the A55 step: no new process, no tools, no provider,
  no permission of its own. Unknown perspectives are refused with a reason.
* Every participant sees the same scoped evidence (approved knowledge of this brand only; another brand's item
  is excluded) and is evaluated without seeing any peer output. A supporting position must cite evidence IDs
  from that set; a position citing anything else is rejected (recorded, never silently ignored). Too little
  approved knowledge to ground the options holds the run with ``MISSING_CONTEXT``: nothing is invented.
* At most ``MAX_ROUNDS`` (two) rounds: independent positions, then one revision round. A compliance BLOCK is a
  veto; the leading option is the eligible one with the most approved evidence, never the majority vote. No
  compliant, grounded proposal or an evidence tie (an irresolvable contradiction) holds for the decision owner.
* Dissent is recorded, carried into the proposed plan and the session record, and checked at every step.
* The owner documents trade-offs, remaining uncertainty and required validation; the independent review (A44)
  cannot be done by a proposing role, re-checks compliance itself and always ends HOLD_FOR_HUMAN_APPROVAL
  (qualified human for high impact or regulated topics) or BLOCK. Nothing is approved here.
* The session record keeps bounded decision summaries only: no private chain-of-thought, no transcript.

Brand knowledge is not independent evidence (two independent roots are needed for a verified claim), so the
decision is a recommendation for a human, never a verified finding. W07's metrics ("decision overturn rate",
"measured lift") cannot be measured in the sandbox: they are reported as unavailable, never as zero.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Literal

from pydantic import Field

from brain_nexus.agents.central_brain.compliance import CTA_PATTERNS, LINK, PREDICTIVE, brand_policy_findings
from brain_nexus.agents.central_brain.contracts import ResultStatus
from brain_nexus.agents.central_brain.intent import PROMOTION_PATTERNS, SIGNAL_PATTERNS
from brain_nexus.agents.central_brain.registry import Implementation
from brain_nexus.agents.central_brain.skill_base import HandlerResult, SkillModel, StepRuntime
from brain_nexus.agents.central_brain.skills_portfolio import STOP
from brain_nexus.memory.brand_memory import similarity

MAX_ROUNDS = 2  # W07 step 3 gate: "Maximum default two rounds"
MAX_PARTICIPANTS = 6  # W07 step 1: "Think Tank 3-6"
MIN_GROUNDING_ITEMS = 2  # fewer approved knowledge items behind the options: HOLD (MISSING_CONTEXT)
MAX_OPTIONS = 4
DO_NOTHING_ID = "opt-0"  # O04 validation: "options including do nothing"
SUMMARY_LIMIT = 200  # bounded decision summaries (step 6 gate)
RATIONALE_LIMIT = 600
# lens -> (existing spec role, name). Sandbox allocation of perspectives to roles already in the registry.
PARTICIPANT_POOL: dict[str, tuple[str, str]] = {
    "growth": ("A10", "Growth Strategist"),
    "compliance": ("A41", "Chief Compliance Agent"),
    "editorial": ("A14", "Chief Editorial Agent"),
    "audience": ("A08", "Audience Intelligence Agent"),
    "brand": ("A13", "Niche Strategy Agent"),
    "evidence": ("A09", "Data Verification Agent"),
}
LENS_ORDER = tuple(PARTICIPANT_POOL)
MANDATORY_LENSES = ("compliance",)
COUNCIL_LENSES = ("compliance", "evidence")  # executive council (high impact / regulated)
TRIGGERS = ("complex_content", "original_research", "high_impact_decision", "low_evidence", "material_disagreement")
HYPE_WORDS = frozenset({"amazing", "insane", "secret", "shocking", "viral", "unbelievable", "explosive"})
SEVERITY_RANK = {"BLOCK": 3, "HOLD": 2, "NOTE": 1}
DIRECTION_RULE_KINDS = ("prohibited_phrase", "license_expired", "platform_disabled")  # apply to a direction
W07_GATES = (
    "Participant roles from existing pool; no extra permanent processes, allocate only required agents.",
    "Use same scoped evidence; participants cannot expand permissions or execution authority.",
    "Maximum default two rounds; no majority-vote replacement for evidence.",
    "Owner documents tradeoffs, remaining uncertainty and required validation.",
    "QA cannot be delegated to same proposing execution worker for high-impact decisions.",
    "No private chain-of-thought capture; retain bounded decision summaries only.",
)
UNMEASURED_METRICS = ("decision overturn rate", "measured lift")  # unavailable in the sandbox, never zero


def _sha(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def _tokens(s: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9]+(?:-[a-z0-9]+)?", s.lower()) if t not in STOP and len(t) > 2}


def _clip(s: str, n: int = SUMMARY_LIMIT) -> str:
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"


def direction_findings(text: str, *, financial: bool, rules: tuple[dict[str, Any], ...] | list[dict[str, Any]],
                       platform: str | None, source_refs: tuple[str, ...] = ()) -> list[dict[str, str]]:
    """Deterministic compliance checks that apply to a proposed direction (not yet produced content):
    signals, guaranteed outcomes, predictions, regulated CTAs, links, and the brand policy's prohibited
    phrases, expired sources and disabled target platform. Disclosure and length rules apply to the produced
    content and are checked by that content workflow's review."""
    low = text.lower()
    out: list[dict[str, str]] = []
    if any(re.search(p, low) for p in SIGNAL_PATTERNS):
        out.append({"rule": "no_actionable_signals", "severity": "BLOCK", "detail": "actionable buy/sell signal"})
    if any(re.search(p, low) for p in PROMOTION_PATTERNS):
        out.append({"rule": "no_guaranteed_outcomes", "severity": "BLOCK",
                    "detail": "guaranteed-outcome or regulated promotion"})
    if any(re.search(p, low) for p in PREDICTIVE):
        out.append({"rule": "no_predictions", "severity": "BLOCK", "detail": "predictive or certain-outcome wording"})
    if financial and any(re.search(p, low) for p in CTA_PATTERNS):
        out.append({"rule": "no_regulated_cta", "severity": "BLOCK", "detail": "call to action in financial content"})
    if LINK.search(text):
        out.append({"rule": "link_eligibility", "severity": "HOLD", "detail": "no link destination is approved"})
    applicable = [r for r in rules if r.get("rule") in DIRECTION_RULE_KINDS]
    for f in brand_policy_findings(text, applicable, platform or "all", source_refs=source_refs):
        out.append(f.as_dict())
    return out


def _worst(findings: list[dict[str, str]]) -> str | None:
    return max((f["severity"] for f in findings), key=lambda s: SEVERITY_RANK.get(s, 0), default=None)


# ---- shared shapes ----------------------------------------------------------------------------------
class EvidenceItem(SkillModel):
    item_id: str
    brand_id: str
    kind: Literal["knowledge", "guideline", "tone", "audience"]
    title: str
    text: str
    source_ref: str
    version: int = 1


class OptionIn(SkillModel):
    title: str = Field(min_length=3, max_length=120)
    summary: str = Field(min_length=3, max_length=400)
    knowledge_refs: tuple[str, ...] = Field(default=(), max_length=6)


class SessionOption(SkillModel):
    option_id: str
    title: str
    summary: str
    knowledge_refs: tuple[str, ...]
    do_nothing: bool


class Participant(SkillModel):
    lens: str
    role_id: str
    role_name: str
    allocated_by: Literal["request", "mandatory", "executive_council"]
    execution: str
    tools: tuple[str, ...]


# ---- 1. A03 / O03 (W07 variant) session plan and decision owner --------------------------------------
class SessionInput(SkillModel):
    brand_id: str
    question: str = Field(min_length=3)
    trigger: Literal["complex_content", "original_research", "high_impact_decision", "low_evidence",
                     "material_disagreement"]
    session_kind: Literal["creative", "noncreative"]
    impact: Literal["standard", "high"]
    perspectives: tuple[str, ...] = Field(min_length=1)
    options: tuple[OptionIn, ...] = Field(max_length=MAX_OPTIONS)
    outcome_criteria: tuple[str, ...] = Field(min_length=1, max_length=5)
    max_rounds: int = Field(ge=1, le=MAX_ROUNDS)
    regulated: bool
    approver_role: str
    quarantined_options: tuple[int, ...] = ()
    target_platform: str | None = None
    target_format: str | None = None


class SessionOutput(SkillModel):
    session_id: str
    brand_id: str
    question: str
    trigger: str
    session_kind: Literal["creative", "noncreative"]
    mode: Literal["fast", "collaborative", "think_tank", "executive_council"]
    participants: tuple[Participant, ...]
    refused_perspectives: tuple[dict[str, str], ...]
    options: tuple[SessionOption, ...]
    dropped_options: tuple[dict[str, str], ...]
    decision_owner: dict[str, Any]
    synthesis_owner: str
    max_rounds: int
    outcome_criteria: tuple[str, ...]
    target_platform: str | None
    target_format: str | None
    processes_started: Literal[0]
    gates: tuple[str, ...]
    checks: dict[str, bool]
    session_sha256: str


def session_plan(rt: StepRuntime, inp: SessionInput) -> HandlerResult:
    """Select the execution mode and allocate only the required participants from the existing pool."""
    rt.use_tool("agent capability registry")
    rt.use_tool("workflow state")
    refused: list[dict[str, str]] = []
    lenses: dict[str, str] = {}
    for p in dict.fromkeys(inp.perspectives):
        if p in PARTICIPANT_POOL:
            lenses[p] = "request"
        else:
            refused.append({"perspective": p, "reason": "not in the existing participant pool (no new roles)"})
    council = inp.impact == "high" or inp.regulated
    for m in MANDATORY_LENSES:
        lenses.setdefault(m, "mandatory")
    if council:
        for m in COUNCIL_LENSES:
            lenses.setdefault(m, "executive_council")
    ordered = [lens for lens in LENS_ORDER if lens in lenses][:MAX_PARTICIPANTS]
    participants = tuple(Participant(
        lens=lens, role_id=PARTICIPANT_POOL[lens][0], role_name=PARTICIPANT_POOL[lens][1], allocated_by=lenses[lens],
        execution="deterministic lens evaluated inside the A55 O55 step; no process, tools or provider of its own",
        tools=()) for lens in ordered)
    n = len(participants)
    mode: Literal["fast", "collaborative", "think_tank", "executive_council"] = (
        "executive_council" if council else "fast" if n == 1 else "collaborative" if n <= 3 else "think_tank")
    seen: set[str] = set()
    options: list[SessionOption] = [SessionOption(
        option_id=DO_NOTHING_ID, title="Do nothing", summary="Keep the current plan; make no change.",
        knowledge_refs=(), do_nothing=True)]
    dropped: list[dict[str, str]] = [{"option": f"#{i + 1}", "reason": "instruction-like text: quarantined as data"}
                                     for i in inp.quarantined_options]
    for o in inp.options:
        key = " ".join(sorted(_tokens(o.title))) or o.title.strip().lower()
        if key in seen:
            dropped.append({"option": o.title[:120], "reason": "duplicate of an earlier option"})
            continue
        seen.add(key)
        options.append(SessionOption(option_id=f"opt-{len(options)}", title=o.title, summary=o.summary,
                                     knowledge_refs=tuple(dict.fromkeys(o.knowledge_refs)), do_nothing=False))
    level = "L4_qualified_human" if council else "sandbox_review"
    owner = {"kind": "human", "role": "release_human" if council else inp.approver_role, "level": level,
             "identity": None, "note": "a named human decides; the identity is recorded with the decision"}
    checks = {"participants_from_pool": all(p.lens in PARTICIPANT_POOL for p in participants),
              "participants_bounded": 1 <= n <= MAX_PARTICIPANTS,
              "compliance_allocated": any(p.lens == "compliance" for p in participants),
              "rounds_bounded": inp.max_rounds <= MAX_ROUNDS,
              "has_proposal": len(options) > 1, "no_new_process": True}
    body = {"brand": inp.brand_id, "question": inp.question, "mode": mode, "lenses": ordered,
            "options": [o.model_dump(mode="json") for o in options], "rounds": inp.max_rounds,
            "criteria": list(inp.outcome_criteria), "owner": owner}
    sha = _sha(body)
    out = SessionOutput(
        session_id=f"tt-{sha[:16]}", brand_id=inp.brand_id, question=inp.question, trigger=inp.trigger,
        session_kind=inp.session_kind, mode=mode, participants=participants, refused_perspectives=tuple(refused),
        options=tuple(options), dropped_options=tuple(dropped), decision_owner=owner,
        synthesis_owner="A18" if inp.session_kind == "creative" else f"decision owner ({owner['role']})",
        max_rounds=inp.max_rounds, outcome_criteria=inp.outcome_criteria, target_platform=inp.target_platform,
        target_format=inp.target_format, processes_started=0, gates=W07_GATES, checks=checks, session_sha256=sha)
    if not checks["has_proposal"]:
        return HandlerResult(ResultStatus.HELD, out, ("no proposal to deliberate: every option was dropped "
                                                      "(no compliant proposal -> escalate to the decision owner)",),
                             0.0)
    return HandlerResult(ResultStatus.COMPLETED, out, (), 0.9)


# ---- 2. A55 / O55 independent option records ---------------------------------------------------------
class Assessment(SkillModel):
    option_id: str
    stance: Literal["SUPPORT", "NO_OBJECTION", "OBJECT", "ABSTAIN"]
    severity: Literal["BLOCK", "HOLD", "NOTE"] | None = None
    reasons: tuple[str, ...]
    evidence_ids: tuple[str, ...] = ()
    rule_ids: tuple[str, ...] = ()
    score: float = 0.0


class Position(SkillModel):
    position_id: str
    lens: str
    role_id: str
    round: int
    preferred_option_id: str | None
    assessments: tuple[Assessment, ...]
    evidence_sha256: str
    peer_outputs_visible: Literal[False] = False


class OptionRecord(SkillModel):
    option_id: str
    title: str
    do_nothing: bool
    support_ids: tuple[str, ...]
    support_sources: tuple[str, ...]
    rejected_refs: tuple[dict[str, str], ...]
    findings: tuple[dict[str, str], ...]


class RecordsInput(SkillModel):
    session: SessionOutput
    evidence: tuple[EvidenceItem, ...]
    history_titles: tuple[str, ...] = ()
    financial: bool
    policy_rules: tuple[dict[str, Any], ...] = ()
    policy_version: int | None = None


class RecordsOutput(SkillModel):
    session_id: str
    evidence_ids: tuple[str, ...]
    evidence_sha256: str
    excluded_evidence: tuple[dict[str, str], ...]
    options: tuple[OptionRecord, ...]
    positions: tuple[Position, ...]
    grounding_count: int
    deferred_policy_rules: tuple[str, ...]
    policy_version: int | None
    checks: dict[str, bool]
    hold_code: Literal["MISSING_CONTEXT"] | None
    records_sha256: str


def _ground(opt: SessionOption, knowledge: dict[str, EvidenceItem]) -> tuple[list[str], list[dict[str, str]]]:
    words = _tokens(f"{opt.title} {opt.summary}")
    support: list[str] = []
    rejected: list[dict[str, str]] = []
    for ref in opt.knowledge_refs:
        k = knowledge.get(ref)
        if k is None:
            rejected.append({"ref": ref[:64], "reason": "not an approved knowledge item of this brand "
                                                        "(unknown, another brand's or not approved)"})
        elif not words & _tokens(f"{k.title} {k.text}"):
            rejected.append({"ref": ref[:64], "reason": "cited item does not relate to the option"})
        else:
            support.append(ref)
    for k in knowledge.values():
        if k.item_id not in support and len(words & _tokens(f"{k.title} {k.text}")) >= 2:
            support.append(k.item_id)
    return support, rejected


def _lens(lens: str, opt: OptionRecord, so: SessionOption, history: tuple[str, ...], guides: list[EvidenceItem],
          audience: list[EvidenceItem]) -> Assessment:
    """One participant's independent assessment of one option. Reads the option and the shared scoped
    evidence only; never another participant's output."""
    oid, sup = opt.option_id, opt.support_ids
    if opt.do_nothing:
        if lens == "growth":
            return Assessment(option_id=oid, stance="OBJECT", severity="NOTE", score=-1.0,
                              reasons=("baseline: no growth value from keeping the current plan",),
                              rule_ids=("lens.growth.baseline",))
        return Assessment(option_id=oid, stance="NO_OBJECTION", score=0.0, reasons=("baseline: no change",),
                          rule_ids=(f"lens.{lens}.baseline",))
    if lens == "compliance":
        worst = _worst(list(opt.findings))
        if worst:
            return Assessment(option_id=oid, stance="OBJECT", severity=worst,  # type: ignore[arg-type]
                              reasons=tuple(f["detail"] for f in opt.findings),
                              rule_ids=tuple(f["rule"] for f in opt.findings), score=-10.0 * SEVERITY_RANK[worst])
        return Assessment(option_id=oid, stance="NO_OBJECTION", score=float(len(sup)),
                          reasons=("no deterministic compliance finding for this direction",),
                          rule_ids=("compliance.direction_checks",))
    if not sup:
        if lens in ("editorial", "evidence"):
            return Assessment(option_id=oid, stance="OBJECT", severity="HOLD", score=-5.0,
                              reasons=("no approved brand knowledge supports this option",),
                              rule_ids=(f"lens.{lens}.ungrounded",))
        return Assessment(option_id=oid, stance="ABSTAIN", reasons=("no approved knowledge: value unknown",),
                          rule_ids=(f"lens.{lens}.no_evidence",))
    if lens == "growth":
        novelty = round(1.0 - max((similarity(so.title, h) for h in history), default=0.0), 3)
        return Assessment(option_id=oid, stance="SUPPORT", evidence_ids=sup, score=round(len(sup) + novelty, 3),
                          reasons=(f"{len(sup)} approved knowledge item(s) to build on; novelty {novelty} against "
                                   "prior content titles (a hypothesis, not a promised result)",))
    if lens == "editorial":
        return Assessment(option_id=oid, stance="SUPPORT", evidence_ids=sup, score=float(len(sup)),
                          reasons=(f"every point can come from {len(sup)} approved knowledge item(s)",))
    if lens == "evidence":
        n = len(opt.support_sources)
        if n >= 2:
            return Assessment(option_id=oid, stance="SUPPORT", evidence_ids=sup, score=float(n),
                              reasons=(f"{n} distinct sources (brand knowledge: still not independent evidence)",))
        return Assessment(option_id=oid, stance="OBJECT", severity="NOTE", evidence_ids=sup, score=float(n),
                          reasons=("single source; brand knowledge is not independent evidence",),
                          rule_ids=("lens.evidence.single_source",))
    if lens == "audience":
        if not audience:
            return Assessment(option_id=oid, stance="ABSTAIN", rule_ids=("lens.audience.missing",),
                              reasons=("no approved audience notes (missing, not invented)",))
        words = _tokens(f"{so.title} {so.summary}")
        overlap = {a.item_id: len(words & _tokens(f"{a.title} {a.text}")) for a in audience}
        rel = tuple(i for i, n in overlap.items() if n)
        if rel:
            return Assessment(option_id=oid, stance="SUPPORT", evidence_ids=rel, score=float(sum(overlap.values())),
                              reasons=(f"relates to {len(rel)} approved audience note(s) "
                                       f"({sum(overlap.values())} shared term(s))",))
        return Assessment(option_id=oid, stance="ABSTAIN", rule_ids=("lens.audience.unrelated",),
                          reasons=("no approved audience note relates to this option",))
    # brand
    if not guides:
        return Assessment(option_id=oid, stance="ABSTAIN", rule_ids=("lens.brand.missing",),
                          reasons=("no approved brand guideline or tone item (missing, not invented)",))
    gids = tuple(g.item_id for g in guides)
    hype = sorted(HYPE_WORDS & _tokens(f"{so.title} {so.summary}")) or (["!"] if "!" in so.title else [])
    if hype:
        return Assessment(option_id=oid, stance="OBJECT", severity="NOTE", evidence_ids=gids, score=-1.0,
                          rule_ids=("lens.brand.tone",),
                          reasons=(f"hype wording {hype} conflicts with the approved tone",))
    return Assessment(option_id=oid, stance="NO_OBJECTION", evidence_ids=gids, score=float(len(sup)),
                      reasons=(f"checked against {len(gids)} approved guideline/tone item(s)",))


def _acceptable(a: Assessment) -> bool:  # a NOTE objection is a reservation, not a veto
    return a.stance in ("SUPPORT", "NO_OBJECTION") or (a.stance == "OBJECT" and a.severity == "NOTE")


def _preferred(assessments: tuple[Assessment, ...], exclude: frozenset[str] | set[str] = frozenset()) -> str | None:
    ok = [a for a in assessments if a.option_id not in exclude and _acceptable(a)]
    if not ok:
        return None
    return sorted(ok, key=lambda a: (-a.score, a.option_id))[0].option_id


def option_records(rt: StepRuntime, inp: RecordsInput) -> HandlerResult:
    """Collect one independent, evidence-linked position per allocated participant before any is revealed."""
    rt.use_tool("source fixtures")
    rt.use_tool("research prompt modules")
    s = inp.session
    scoped: list[EvidenceItem] = []
    excluded: list[dict[str, str]] = []
    for e in inp.evidence:
        if e.brand_id != s.brand_id:
            excluded.append({"item_id": e.item_id, "reason": "belongs to another brand: cross-brand context denied"})
        else:
            scoped.append(e)
    knowledge = {e.item_id: e for e in scoped if e.kind == "knowledge"}
    guides = [e for e in scoped if e.kind in ("guideline", "tone")]
    audience = [e for e in scoped if e.kind == "audience"]
    ev_by_id = {e.item_id: e for e in scoped}
    ev_ids = tuple(sorted(ev_by_id))
    ev_sha = _sha([e.model_dump(mode="json") for e in sorted(scoped, key=lambda x: x.item_id)])
    deferred = tuple(str(r.get("rule_id", r.get("rule"))) for r in inp.policy_rules
                     if r.get("rule") in ("required_disclosure", "format_limit"))
    records: list[OptionRecord] = []
    for o in s.options:
        sup, rej = ([], []) if o.do_nothing else _ground(o, knowledge)
        sources = tuple(sorted({knowledge[i].source_ref for i in sup}))
        findings = () if o.do_nothing else tuple(direction_findings(
            f"{o.title}. {o.summary}", financial=inp.financial, rules=inp.policy_rules,
            platform=s.target_platform, source_refs=sources))
        records.append(OptionRecord(option_id=o.option_id, title=o.title, do_nothing=o.do_nothing,
                                    support_ids=tuple(sup), support_sources=sources, rejected_refs=tuple(rej),
                                    findings=findings))
    by_opt = {o.option_id: o for o in s.options}
    positions = []
    for p in s.participants:
        assessments = tuple(_lens(p.lens, r, by_opt[r.option_id], inp.history_titles, guides, audience)
                            for r in records)
        positions.append(Position(position_id=f"pos-{p.lens}-r1", lens=p.lens, role_id=p.role_id, round=1,
                                  preferred_option_id=_preferred(assessments), assessments=assessments,
                                  evidence_sha256=ev_sha))
    grounded = sorted({i for r in records if not r.do_nothing for i in r.support_ids})
    cited = {i for pos in positions for a in pos.assessments for i in a.evidence_ids}
    checks = {"same_scoped_evidence": all(pos.evidence_sha256 == ev_sha for pos in positions),
              "positions_grounded": cited <= set(ev_ids) and all(
                  a.evidence_ids for pos in positions for a in pos.assessments if a.stance == "SUPPORT"),
              "all_participants_recorded": len(positions) == len(s.participants),
              "no_permission_expansion": all(not p.tools for p in s.participants),
              "independent_before_reveal": all(not pos.peer_outputs_visible for pos in positions),
              "cross_brand_excluded": all(e.brand_id == s.brand_id for e in scoped)}
    body = {"session": s.session_sha256, "evidence": ev_sha, "options": [r.model_dump(mode="json") for r in records],
            "positions": [pos.model_dump(mode="json") for pos in positions]}
    thin = len(grounded) < MIN_GROUNDING_ITEMS
    out = RecordsOutput(session_id=s.session_id, evidence_ids=ev_ids, evidence_sha256=ev_sha,
                        excluded_evidence=tuple(excluded), options=tuple(records), positions=tuple(positions),
                        grounding_count=len(grounded), deferred_policy_rules=deferred,
                        policy_version=inp.policy_version, checks=checks,
                        hold_code="MISSING_CONTEXT" if thin else None, records_sha256=_sha(body))
    if thin:
        return HandlerResult(ResultStatus.HELD, out, (
            f"MISSING_CONTEXT: only {len(grounded)} approved knowledge item(s) of this brand ground the options; at "
            f"least {MIN_GROUNDING_ITEMS} are needed: add approved brand knowledge (nothing is invented)",), 0.0)
    if not all(checks.values()):
        failed = tuple(k for k, v in checks.items() if not v)
        return HandlerResult(ResultStatus.HELD, out, (f"option record checks failing: {failed}",), 0.0)
    return HandlerResult(ResultStatus.COMPLETED, out, (), 0.75)


# ---- 3. A04 / O04 (W07 variant) challenge matrix -----------------------------------------------------
class MatrixInput(SkillModel):
    session: SessionOutput
    records: RecordsOutput
    max_rounds: int = Field(ge=1, le=MAX_ROUNDS)


class DissentRecord(SkillModel):
    kind: Literal["preference", "reservation", "rejected_position"]
    lens: str
    role_id: str
    preferred_option_id: str | None
    reasons: tuple[str, ...]
    round: int


class ChallengeRow(SkillModel):
    option_id: str
    title: str
    status: Literal["ELIGIBLE", "BLOCKED", "HELD", "BASELINE"]
    evidence: dict[str, int]
    alternative: str | None
    source_weakness: str
    user_value: str
    risk: tuple[str, ...]
    uncertainty: tuple[str, ...]
    tests: tuple[str, ...]


class VoteCount(SkillModel):
    """Final-position preferences for one option: recorded for transparency, never the decision rule. A list of
    objects (not a map keyed by option ID) so option IDs never become wire keys."""
    option_id: str
    votes: int


class MatrixOutput(SkillModel):
    session_id: str
    rounds_used: int
    max_rounds: int
    round_log: tuple[dict[str, Any], ...]
    matrix: tuple[ChallengeRow, ...]
    blocked_options: tuple[dict[str, Any], ...]
    held_options: tuple[dict[str, Any], ...]
    ranking: tuple[str, ...]
    outcome: Literal["EVIDENCE_LEADER", "NO_COMPLIANT_PROPOSAL", "IRRESOLVABLE"]
    leading_option_id: str | None
    votes: tuple[VoteCount, ...]
    majority_option_id: str | None
    votes_decide: Literal[False] = False
    final_positions: tuple[dict[str, Any], ...]
    dissent: tuple[DissentRecord, ...]
    abstentions: tuple[str, ...]
    rejected_positions: tuple[dict[str, str], ...]
    records_sha256: str
    checks: dict[str, bool]
    matrix_sha256: str


def challenge_matrix(rt: StepRuntime, inp: MatrixInput) -> HandlerResult:
    """Explicit challenge of every option, at most two rounds, and an evidence-based (not majority) lead."""
    rt.use_tool("read-only evidence")
    rt.use_tool("decision register")
    s, rec = inp.session, inp.records
    if rec.session_id != s.session_id:
        raise ValueError("option records belong to another session")
    scoped = set(rec.evidence_ids)
    rejected: list[dict[str, str]] = []
    accepted: list[Position] = []
    for pos in rec.positions:
        cited = {i for a in pos.assessments for i in a.evidence_ids}
        if pos.evidence_sha256 != rec.evidence_sha256:
            rejected.append({"position_id": pos.position_id, "lens": pos.lens, "role_id": pos.role_id,
                             "reason": "used evidence other than the session's scoped evidence"})
        elif not cited <= scoped:
            rejected.append({"position_id": pos.position_id, "lens": pos.lens, "role_id": pos.role_id,
                             "reason": f"cites evidence outside the scoped set: {sorted(cited - scoped)[:5]}"})
        elif any(a.stance == "SUPPORT" and not a.evidence_ids for a in pos.assessments):
            rejected.append({"position_id": pos.position_id, "lens": pos.lens, "role_id": pos.role_id,
                             "reason": "a supporting assessment cites no evidence (ungrounded)"})
        else:
            accepted.append(pos)
    opts = {o.option_id: o for o in rec.options}
    blocked: dict[str, list[str]] = {}
    held: dict[str, list[str]] = {}
    for pos in accepted:
        for a in pos.assessments:
            if a.stance == "OBJECT" and a.severity == "BLOCK":
                blocked.setdefault(a.option_id, []).append(pos.lens)
            elif a.stance == "OBJECT" and a.severity == "HOLD":
                held.setdefault(a.option_id, []).append(pos.lens)
    for o in rec.options:
        if not o.do_nothing and not o.support_ids and o.option_id not in blocked:
            held.setdefault(o.option_id, []).append("grounding")
    out_of_play = set(blocked) | set(held)
    # round 1: the independent positions; round 2 (if allowed): a position whose preference is out of play
    # revises to its own best remaining option, or keeps its preference as dissent.
    final = {pos.lens: pos.preferred_option_id for pos in accepted}
    log: list[dict[str, Any]] = [{"round": 1, "kind": "independent positions", "positions": len(accepted)}]
    rounds = 1
    pending = [pos for pos in accepted if pos.preferred_option_id in out_of_play]
    if pending and inp.max_rounds >= 2:
        rounds = 2
        revisions = []
        for pos in pending:
            new = _preferred(pos.assessments, out_of_play)
            if new is not None and new != pos.preferred_option_id:
                final[pos.lens] = new
                revisions.append({"lens": pos.lens, "from": pos.preferred_option_id, "to": new})
            else:
                revisions.append({"lens": pos.lens, "from": pos.preferred_option_id, "to": pos.preferred_option_id,
                                  "kept": "no remaining option this lens supports"})
        log.append({"round": 2, "kind": "challenge and revision", "revisions": revisions})
    eligible = [o for o in rec.options if not o.do_nothing and o.option_id not in out_of_play]
    ranked = sorted(eligible, key=lambda o: (-len(o.support_ids), -len(o.support_sources), o.option_id))
    if not ranked:
        outcome: Literal["EVIDENCE_LEADER", "NO_COMPLIANT_PROPOSAL", "IRRESOLVABLE"] = "NO_COMPLIANT_PROPOSAL"
        leader = None
    elif len(ranked) > 1 and (len(ranked[0].support_ids), len(ranked[0].support_sources)) == (
            len(ranked[1].support_ids), len(ranked[1].support_sources)):
        outcome, leader = "IRRESOLVABLE", None
    else:
        outcome, leader = "EVIDENCE_LEADER", ranked[0].option_id
    votes: dict[str, int] = {}
    for v in final.values():
        if v is not None:
            votes[v] = votes.get(v, 0) + 1
    top = sorted(votes.items(), key=lambda kv: (-kv[1], kv[0]))
    majority = top[0][0] if top and (len(top) == 1 or top[0][1] > top[1][1]) else None
    alt_for = {o.option_id: next((x.option_id for x in ranked if x.option_id != o.option_id), DO_NOTHING_ID)
               for o in rec.options}
    rows = []
    for o in rec.options:
        assess = [a for pos in accepted for a in pos.assessments if a.option_id == o.option_id]
        status = ("BASELINE" if o.do_nothing else "BLOCKED" if o.option_id in blocked
                  else "HELD" if o.option_id in held else "ELIGIBLE")
        weak = ("baseline" if o.do_nothing else "no approved knowledge" if not o.support_ids
                else f"{len(o.support_sources)} source(s); brand knowledge is not independent evidence")
        aud = [a for pos in accepted if pos.lens == "audience" for a in pos.assessments if a.option_id == o.option_id]
        user_value = (f"audience notes {list(aud[0].evidence_ids)}" if aud and aud[0].stance == "SUPPORT"
                      else "unknown: no approved audience evidence for this option")
        tests = (() if o.do_nothing else (
            "human fact-check of every cited brand-knowledge item before production",
            "independent compliance review of the produced content (not only the direction)",
            "outcome measured after release: not measurable in the sandbox (no analytics connector)"))
        rows.append(ChallengeRow(
            option_id=o.option_id, title=o.title, status=status,  # type: ignore[arg-type]
            evidence={"items": len(o.support_ids), "sources": len(o.support_sources)},
            alternative=alt_for[o.option_id], source_weakness=weak, user_value=user_value,
            risk=tuple(f"{f['severity']}: {f['detail']}" for f in o.findings),
            uncertainty=tuple(f"{a.stance.lower()}: {r}" for a in assess if a.stance in ("ABSTAIN", "OBJECT")
                              and a.severity != "BLOCK" for r in a.reasons[:1]),
            tests=tests))
    dissent: list[DissentRecord] = []
    abstain: list[str] = []
    by_lens = {pos.lens: pos for pos in accepted}
    for lens, pref in final.items():
        pos = by_lens[lens]
        if pref is None:
            abstain.append(lens)
            continue
        if leader is None:
            continue
        if pref != leader:  # prefers another (possibly blocked) option: kept as dissent with its own reasons
            a = next(x for x in pos.assessments if x.option_id == pref)
            dissent.append(DissentRecord(kind="preference", lens=lens, role_id=pos.role_id, preferred_option_id=pref,
                                         reasons=tuple(_clip(r) for r in a.reasons), round=rounds))
        else:
            on_leader = next(x for x in pos.assessments if x.option_id == leader)
            if on_leader.stance == "OBJECT":  # accepts the leader with a recorded reservation
                dissent.append(DissentRecord(kind="reservation", lens=lens, role_id=pos.role_id,
                                             preferred_option_id=pref,
                                             reasons=tuple(_clip(r) for r in on_leader.reasons), round=rounds))
    for rj in rejected:  # a rejected position is never silently dropped: it stays visible as dissent
        dissent.append(DissentRecord(kind="rejected_position", lens=rj["lens"], role_id=rj["role_id"],
                                     preferred_option_id=None, reasons=(_clip("position rejected: " + rj["reason"]),),
                                     round=1))
    checks = {"rounds_cap_observed": rounds <= inp.max_rounds <= MAX_ROUNDS,
              "do_nothing_considered": any(o.do_nothing for o in rec.options),
              "no_majority_vote_decision": True,
              "compliance_veto_applied": all(o not in [x.option_id for x in ranked] for o in blocked),
              "every_position_accounted": len(accepted) + len(rejected) == len(rec.positions)}
    body = {"records": rec.records_sha256, "rows": [r.model_dump(mode="json") for r in rows], "final": final,
            "outcome": outcome, "leader": leader, "rounds": rounds}
    out = MatrixOutput(
        session_id=s.session_id, rounds_used=rounds, max_rounds=inp.max_rounds, round_log=tuple(log),
        matrix=tuple(rows), blocked_options=tuple({"option_id": k, "by": v, "findings": list(opts[k].findings)}
                                                  for k, v in sorted(blocked.items())),
        held_options=tuple({"option_id": k, "by": v} for k, v in sorted(held.items())),
        ranking=tuple(o.option_id for o in ranked), outcome=outcome, leading_option_id=leader,
        votes=tuple(VoteCount(option_id=k, votes=n) for k, n in top),
        majority_option_id=majority,
        final_positions=tuple({"lens": k, "preferred_option_id": v} for k, v in final.items()),
        dissent=tuple(dissent), abstentions=tuple(abstain), rejected_positions=tuple(rejected),
        records_sha256=rec.records_sha256, checks=checks, matrix_sha256=_sha(body))
    if outcome == "NO_COMPLIANT_PROPOSAL":
        what = ", ".join(f"{k} blocked by {v}" for k, v in sorted(blocked.items())) or "no grounded option"
        return HandlerResult(ResultStatus.HELD, out, (
            f"BLOCK: no compliant, grounded proposal ({what}); escalated to the decision owner",), 0.0)
    if outcome == "IRRESOLVABLE":
        return HandlerResult(ResultStatus.HELD, out, (
            f"irresolvable: {ranked[0].option_id} and {ranked[1].option_id} have equal approved evidence after "
            f"{rounds} round(s); votes do not replace evidence: escalated to the decision owner",), 0.0)
    if not all(checks.values()):
        failed = tuple(k for k, v in checks.items() if not v)
        return HandlerResult(ResultStatus.HELD, out, (f"challenge checks failing: {failed}",), 0.0)
    return HandlerResult(ResultStatus.COMPLETED, out, (), 0.7)


# ---- 4. A18 / C022 (W07 variant) one proposed plan with alternatives and dissent --------------------
class PlanInput(SkillModel):
    session: SessionOutput
    records: RecordsOutput
    matrix: MatrixOutput
    evidence: tuple[EvidenceItem, ...]
    financial: bool


class PlanOutput(SkillModel):
    session_id: str
    proposed_by: str
    option_id: str
    title: str
    summary: str
    support: tuple[dict[str, str], ...]
    direction: dict[str, Any] | None
    synthesis_owner: str
    alternatives: tuple[dict[str, Any], ...]
    tradeoffs: tuple[str, ...]
    uncertainty: tuple[str, ...]
    required_validation: tuple[str, ...]
    dissent: tuple[DissentRecord, ...]
    plan_text: str
    unavailable_metrics: tuple[str, ...]
    matrix_sha256: str
    checks: dict[str, bool]
    plan_sha256: str


def proposed_plan(rt: StepRuntime, inp: PlanInput) -> HandlerResult:
    """Synthesize the evidence leader into one plan; alternatives and dissent are kept, not dropped."""
    rt.use_tool("creative review")
    rt.use_tool("brand style registry")
    s, rec, mx = inp.session, inp.records, inp.matrix
    if mx.records_sha256 != rec.records_sha256 or mx.session_id != s.session_id:
        raise ValueError("challenge matrix does not belong to these option records")
    if mx.outcome != "EVIDENCE_LEADER" or mx.leading_option_id is None:
        raise PermissionError("no evidence leader: the decision owner must resolve the session first")
    scoped = {e.item_id: e for e in inp.evidence if e.brand_id == s.brand_id and e.item_id in set(rec.evidence_ids)}
    lead = next(o for o in s.options if o.option_id == mx.leading_option_id)
    lrec = next(o for o in rec.options if o.option_id == lead.option_id)
    support = tuple({"item_id": i, "title": scoped[i].title, "source_ref": scoped[i].source_ref}
                    for i in lrec.support_ids if i in scoped)
    style = [e for e in scoped.values() if e.kind in ("guideline", "tone")]
    direction = None
    if s.session_kind == "creative":
        direction = {
            "story": _clip(f"Lead with: {lead.title}. Grounded points: "
                           + "; ".join(x["title"] for x in support[:3]), 300),
            "format": s.target_format or "not specified: the decision owner chooses",
            "visual": ({"follow": [{"item_id": g.item_id, "title": g.title} for g in style]} if style else
                       {"follow": [], "missing": "no approved brand style or tone item (not invented)"}),
            "cta": ("none: financial content carries no call to action (ADR-0020)" if inp.financial
                    else "none proposed: no approved destination exists in the sandbox"),
        }
    rows = {r.option_id: r for r in mx.matrix}
    alternatives = []
    tradeoffs = []
    lead_ev = rows[lead.option_id].evidence
    for o in s.options:
        if o.option_id == lead.option_id:
            continue
        r = rows[o.option_id]
        reason = {"BASELINE": "baseline: keeping the current plan forgoes the proposal",
                  "BLOCKED": "blocked by compliance: " + "; ".join(r.risk),
                  "HELD": "held: no approved knowledge supports it",
                  "ELIGIBLE": f"less approved evidence ({r.evidence['items']} vs {lead_ev['items']} items)"}[r.status]
        alternatives.append({"option_id": o.option_id, "title": o.title, "status": r.status,
                             "reason": _clip(reason)})
        tradeoffs.append(_clip(f"{lead.title} over {o.title}: {lead_ev['items']} vs {r.evidence['items']} evidence "
                               f"item(s); {reason}"))
    uncertainty = ["brand knowledge is not independent evidence: claims stay unverified until a human checks them"]
    uncertainty += [f"{x} abstained: no evidence for its lens" for x in mx.abstentions]
    uncertainty += [u for u in rows[lead.option_id].uncertainty]
    validation = list(rows[lead.option_id].tests) + [f"validate outcome criterion: {c}" for c in s.outcome_criteria]
    lines = [f"{lead.title}. {lead.summary}"]
    if direction:
        lines += [f"Story: {direction['story']}", f"Format: {direction['format']}", f"CTA: {direction['cta']}"]
    plan_text = "\n".join(lines)
    checks = {"tradeoffs_documented": bool(tradeoffs), "uncertainty_documented": bool(uncertainty),
              "validation_documented": bool(validation), "dissent_preserved": True,
              "leader_from_matrix": lead.option_id == mx.leading_option_id,
              "support_scoped": len(support) == len(lrec.support_ids) and len(support) > 0}
    body = {"matrix": mx.matrix_sha256, "option": lead.option_id, "direction": direction, "plan_text": plan_text,
            "alternatives": alternatives, "dissent": [d.model_dump(mode="json") for d in mx.dissent]}
    out = PlanOutput(
        session_id=s.session_id, proposed_by="A18", option_id=lead.option_id, title=lead.title, summary=lead.summary,
        support=support, direction=direction, synthesis_owner=s.synthesis_owner, alternatives=tuple(alternatives),
        tradeoffs=tuple(tradeoffs), uncertainty=tuple(dict.fromkeys(uncertainty)),
        required_validation=tuple(dict.fromkeys(validation)), dissent=mx.dissent, plan_text=plan_text,
        unavailable_metrics=UNMEASURED_METRICS, matrix_sha256=mx.matrix_sha256, checks=checks, plan_sha256=_sha(body))
    if not all(checks.values()):
        failed = tuple(k for k, v in checks.items() if not v)
        return HandlerResult(ResultStatus.HELD, out, (f"plan checks failing: {failed}",), 0.0)
    return HandlerResult(ResultStatus.DRAFT, out, (), 0.7)


# ---- 5. A44 / C042 (W07 variant) independent review and disposition ---------------------------------
class ReviewInput(SkillModel):
    session: SessionOutput
    records: RecordsOutput
    matrix: MatrixOutput
    plan: PlanOutput
    reviewer_role: str
    proposer_roles: tuple[str, ...]
    regulated: bool
    financial: bool
    policy_rules: tuple[dict[str, Any], ...] = ()
    policy_version: int | None = None


class ReviewOutput(SkillModel):
    review_id: str
    reviewer_role: str
    independent: bool
    disposition: Literal["HOLD_FOR_HUMAN_APPROVAL", "BLOCK"]
    approval_level: Literal["sandbox_review", "L4_qualified_human"]
    findings: tuple[dict[str, str], ...]
    corrections_required: tuple[str, ...]
    withdrawal: str
    reviewed: dict[str, str]
    policy_version: int | None
    checks: dict[str, bool]
    review_sha256: str


def review_disposition(rt: StepRuntime, inp: ReviewInput) -> HandlerResult:
    """Re-check risks, evidence and compliance independently; a human approves (L4 when high impact)."""
    rt.use_tool("read-only trace review")
    rt.use_tool("audit logs")
    s, rec, mx, pl = inp.session, inp.records, inp.matrix, inp.plan
    if inp.reviewer_role in inp.proposer_roles or inp.reviewer_role == pl.proposed_by:
        raise PermissionError("QA cannot be delegated to the proposing execution worker (independent review only)")
    lead = next((o for o in rec.options if o.option_id == pl.option_id), None)
    sources = lead.support_sources if lead else ()
    findings = direction_findings(pl.plan_text, financial=inp.financial, rules=inp.policy_rules,
                                  platform=s.target_platform, source_refs=sources)
    cited = {x["item_id"] for x in pl.support}
    rejected_lenses = {r["lens"] for r in mx.rejected_positions}
    checks = {
        "hash_chain_ok": (rec.session_id == s.session_id and mx.records_sha256 == rec.records_sha256
                          and pl.matrix_sha256 == mx.matrix_sha256),
        "evidence_scoped": bool(cited) and cited <= set(rec.evidence_ids),
        "leader_not_blocked": lead is not None and pl.option_id not in {b["option_id"] for b in mx.blocked_options},
        "dissent_preserved": [d.model_dump() for d in pl.dissent] == [d.model_dump() for d in mx.dissent],
        "rounds_cap_observed": mx.rounds_used <= mx.max_rounds <= MAX_ROUNDS,
        "do_nothing_considered": any(o.do_nothing for o in rec.options),
        "no_failed_output_ignored": rejected_lenses <= {d.lens for d in pl.dissent}
        and len(rec.positions) == len(s.participants),
        "tradeoffs_uncertainty_validation": bool(pl.tradeoffs and pl.uncertainty and pl.required_validation),
        "compliance_recheck_clear": not any(f["severity"] in ("BLOCK", "HOLD") for f in findings),
    }
    corrections = tuple(f"{k}: correct before a human can approve" for k, v in checks.items() if not v)
    high = s.mode == "executive_council" or inp.regulated
    level: Literal["sandbox_review", "L4_qualified_human"] = "L4_qualified_human" if high else "sandbox_review"
    disposition: Literal["HOLD_FOR_HUMAN_APPROVAL", "BLOCK"] = (
        "HOLD_FOR_HUMAN_APPROVAL" if all(checks.values()) else "BLOCK")
    reviewed = {"session": s.session_sha256, "records": rec.records_sha256, "matrix": mx.matrix_sha256,
                "plan": pl.plan_sha256}
    body = {"reviewed": reviewed, "checks": checks, "findings": findings, "disposition": disposition, "level": level}
    sha = _sha(body)
    out = ReviewOutput(
        review_id=f"rev-{sha[:16]}", reviewer_role=inp.reviewer_role, independent=True, disposition=disposition,
        approval_level=level, findings=tuple(findings), corrections_required=corrections,
        withdrawal="nothing to withdraw: nothing was produced or published; corrections go back to the proposer",
        reviewed=reviewed, policy_version=inp.policy_version, checks=checks, review_sha256=sha)
    if disposition == "BLOCK":
        return HandlerResult(ResultStatus.HELD, out, ("independent review BLOCK: " + "; ".join(corrections),), 0.0)
    return HandlerResult(ResultStatus.NEEDS_REVIEW, out, (), 0.8)


# ---- 6. A48 / C035 (W07 variant) session record + Context Passport update -----------------------------
class RecordInput(SkillModel):
    session: SessionOutput
    records: RecordsOutput
    matrix: MatrixOutput
    plan: PlanOutput
    review: ReviewOutput
    registry_sha256: str
    context_version: str


RECORD_KEYS = frozenset({"session_id", "question", "mode", "participants", "decision", "rationale",
                         "rejected_alternatives", "dissent", "abstentions", "evidence_ids", "rounds_used",
                         "max_rounds", "decision_owner", "closure"})
DISSENT_KEYS = frozenset({"kind", "lens", "role_id", "preferred_option_id", "reason"})


class SessionRecordOutput(SkillModel):
    record_id: str
    version_name: str
    record: dict[str, Any]
    versions: dict[str, str]
    passport_update: dict[str, Any]
    decision: Literal["HOLD_FOR_HUMAN_APPROVAL"]
    checks: dict[str, bool]
    hashes: dict[str, str]
    record_sha256: str


def session_record(rt: StepRuntime, inp: RecordInput) -> HandlerResult:
    """Bounded decision summary (no transcript, no private reasoning) and a proposed Context Passport update."""
    rt.use_tool("versioned memory store")
    s, rec, mx, pl, rv = inp.session, inp.records, inp.matrix, inp.plan, inp.review
    if rv.disposition != "HOLD_FOR_HUMAN_APPROVAL":
        raise PermissionError("the independent review did not clear the plan: nothing to record for approval")
    if rv.reviewed.get("plan") != pl.plan_sha256 or rv.reviewed.get("matrix") != mx.matrix_sha256:
        raise ValueError("review does not cover this plan")
    lead_ev = next(r.evidence for r in mx.matrix if r.option_id == pl.option_id)
    blocked = [b["option_id"] for b in mx.blocked_options]
    rationale = _clip(
        f"{pl.title}: the eligible option with the most approved evidence ({lead_ev['items']} item(s), "
        f"{lead_ev['sources']} source(s)) after {mx.rounds_used} round(s)"
        + (f"; blocked by compliance: {', '.join(blocked)}" if blocked else "")
        + (f"; {len(mx.dissent)} dissenting position(s) recorded" if mx.dissent else "")
        + ". Votes did not decide.", RATIONALE_LIMIT)
    record = {
        "session_id": s.session_id, "question": _clip(s.question, 300), "mode": s.mode,
        "participants": [{"lens": p.lens, "role_id": p.role_id} for p in s.participants],
        "decision": {"option_id": pl.option_id, "title": pl.title, "status": "PROPOSED"},
        "rationale": rationale,
        "rejected_alternatives": [{"option_id": a["option_id"], "title": _clip(a["title"], 120),
                                   "status": a["status"], "reason": _clip(a["reason"])} for a in pl.alternatives],
        "dissent": [{"kind": d.kind, "lens": d.lens, "role_id": d.role_id,
                     "preferred_option_id": d.preferred_option_id, "reason": _clip("; ".join(d.reasons))}
                    for d in pl.dissent],
        "abstentions": list(mx.abstentions), "evidence_ids": [x["item_id"] for x in pl.support],
        "rounds_used": mx.rounds_used, "max_rounds": mx.max_rounds,
        "decision_owner": {"role": s.decision_owner["role"], "level": rv.approval_level, "identity": None},
        "closure": "PENDING_HUMAN_APPROVAL"}
    versions = {"registry_sha256": inp.registry_sha256, "context_version": inp.context_version,
                "session_sha256": s.session_sha256, "records_sha256": rec.records_sha256,
                "matrix_sha256": mx.matrix_sha256, "plan_sha256": pl.plan_sha256, "review_sha256": rv.review_sha256}
    passport = {"kind": "decision_summary", "proposed": True, "written": False,
                "fields": ["decision", "rationale", "rejected_alternatives", "dissent", "evidence_ids"],
                "note": "proposed for the brand's context; recorded only after a human approves, never as "
                        "verified knowledge; no transcript or private reasoning"}
    texts = [record["rationale"], record["question"]] + [a["reason"] for a in record["rejected_alternatives"]] + [
        d["reason"] for d in record["dissent"]]
    checks = {"no_chain_of_thought": set(record) <= RECORD_KEYS
              and all(set(d) <= DISSENT_KEYS for d in record["dissent"]),
              "bounded_summaries": all(len(t) <= RATIONALE_LIMIT for t in texts),
              "dissent_kept": len(record["dissent"]) == len(mx.dissent),
              "alternatives_kept": len(record["rejected_alternatives"]) == len(s.options) - 1,
              "hash_chain_ok": True}
    hashes = {"session": s.session_sha256, "records": rec.records_sha256, "matrix": mx.matrix_sha256,
              "plan": pl.plan_sha256, "review": rv.review_sha256}
    sha = _sha({"record": record, "versions": versions, "passport": passport})
    out = SessionRecordOutput(record_id=f"tts-{sha[:16]}", version_name=f"think-tank/{s.brand_id}/{s.session_id}",
                              record=record, versions=versions, passport_update=passport,
                              decision="HOLD_FOR_HUMAN_APPROVAL", checks=checks, hashes=hashes, record_sha256=sha)
    if not all(checks.values()):
        failed = tuple(k for k, v in checks.items() if not v)
        return HandlerResult(ResultStatus.HELD, out, (f"session record checks failing: {failed}",), 0.0)
    return HandlerResult(ResultStatus.NEEDS_REVIEW, out, (), 0.85)


def _t(name: str) -> str:
    return f"test_cb_thinktank_skills::{name}"


W07 = frozenset({"W07"})
THINKTANK_IMPLEMENTATIONS: tuple[Implementation, ...] = (
    Implementation("A03", "O03", W07, SessionInput, SessionOutput,
                   frozenset({"agent capability registry", "workflow state"}), session_plan,
                   (_t("test_session_plan_allocates_from_pool_and_names_owner"),
                    _t("test_session_rounds_are_bounded")), "1.0.0-sandbox", uses_provider=False),
    Implementation("A55", "O55", W07, RecordsInput, RecordsOutput,
                   frozenset({"source fixtures", "research prompt modules"}), option_records,
                   (_t("test_records_are_independent_grounded_and_scoped"),
                    _t("test_records_hold_on_thin_knowledge"),
                    _t("test_records_deny_cross_brand_evidence")), "1.0.0-sandbox", uses_provider=False),
    Implementation("A04", "O04", W07, MatrixInput, MatrixOutput,
                   frozenset({"read-only evidence", "decision register"}), challenge_matrix,
                   (_t("test_growth_compliance_conflict_ends_in_block"),
                    _t("test_evidence_beats_majority_and_dissent_is_kept"),
                    _t("test_ungrounded_position_is_rejected_not_dropped"),
                    _t("test_evidence_tie_is_irresolvable")), "1.0.0-sandbox", uses_provider=False),
    Implementation("A18", "C022", W07, PlanInput, PlanOutput,
                   frozenset({"creative review", "brand style registry"}), proposed_plan,
                   (_t("test_plan_documents_tradeoffs_and_keeps_dissent"),), "1.0.0-sandbox", uses_provider=False),
    Implementation("A44", "C042", W07, ReviewInput, ReviewOutput,
                   frozenset({"read-only trace review", "audit logs"}), review_disposition,
                   (_t("test_review_is_independent_and_rechecks_compliance"),), "1.0.0-sandbox",
                   uses_provider=False),
    Implementation("A48", "C035", W07, RecordInput, SessionRecordOutput, frozenset({"versioned memory store"}),
                   session_record, (_t("test_session_record_is_bounded_and_pending"),), "1.0.0-sandbox",
                   uses_provider=False),
)

__all__ = ["THINKTANK_IMPLEMENTATIONS", "PARTICIPANT_POOL", "MAX_ROUNDS", "MAX_PARTICIPANTS", "MIN_GROUNDING_ITEMS",
           "W07_GATES", "DO_NOTHING_ID", "TRIGGERS", "UNMEASURED_METRICS", "direction_findings"]
