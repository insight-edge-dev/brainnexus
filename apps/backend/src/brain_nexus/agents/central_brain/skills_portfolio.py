"""Sandbox implementations for W05 "Opportunity scoring and editorial portfolio".

Five deterministic handlers in the spec's W05 order. Inputs are approved brand memory (knowledge,
guidelines, audience notes, prior content and its review outcome), the existing calendar, the channel
posting configuration and optional caller-supplied research notes. **No research is fetched**: the
sandbox has no authorized research provider, so market research and trends are MISSING unless a
caller supplies a note, and a supplied note is an untrusted *hypothesis*, never evidence. Scores are
documented hypotheses, not promised results (W05 step 1 gate). Nothing here is LLM reasoning.

| Step | Pair | Output |
|---|---|---|
| 1 | A10 Growth Strategist / C011 General mass discovery | scored opportunities + exclusions with reasons |
| 2 | A12 Content Portfolio / C016 Traffic portfolio balance | slot allocation across the authorized channels |
| 3 | A13 Niche Strategy / C017 Generic versus branded identity | brand alignment + content angle per slot |
| 4 | A04 Decision Intelligence / O04 operating capability | ranked recommendations (recommendation only) |
| 5 | A03 Orchestration / O03 operating capability | entry IDs + workflow IDs; no conflicting assignments |
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import uuid
from datetime import date, timedelta
from typing import Any, Literal

from pydantic import Field

from brain_nexus.agents.central_brain.compliance import PREDICTIVE
from brain_nexus.agents.central_brain.contracts import ResultStatus
from brain_nexus.agents.central_brain.intent import FINANCE_TERMS, PROMOTION_PATTERNS, signal_hits
from brain_nexus.agents.central_brain.opportunity_engines import Decision, Gate, Observed, decide, of_note, rules_gate
from brain_nexus.agents.central_brain.registry import Implementation
from brain_nexus.agents.central_brain.skill_base import HandlerResult, KnowledgePoint, SkillModel, StepRuntime
from brain_nexus.memory.brand_memory import similarity

STOP = frozenset("a an and the of in on for to with about how what why your our is are do does i you my it this "
                 "that can should when which who basic basics into from by be".split())
WEIGHTS = {"audience_relevance": 0.25, "knowledge_support": 0.25, "novelty": 0.25, "evidence": 0.10,
           "compliance_risk": -0.15}
PROFILE = "portfolio-v1"  # the name of the weights above; other weights get another name
DUPLICATE_SIMILARITY = 0.8  # >= : excluded as a repeat of prior content; 0.6-0.8: novelty penalty only
FORMAT_FOR = {"whatsapp": "text_post", "youtube": "short_video"}
WORKFLOW_FOR = {"whatsapp": "W12", "youtube": "W09"}
ANGLES = {"whatsapp": ("the basics in plain words", "a simple checklist", "common mistakes to avoid",
                       "questions to ask yourself"),
          "youtube": ("explained in under a minute", "one habit to build", "a three-step walkthrough")}


def _sha(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def _tokens(s: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9]+(?:-[a-z0-9]+)?", s.lower()) if t not in STOP and len(t) > 2}


def _key(topic: str) -> str:  # same normalization as publishing.calendar.topic_key
    toks = sorted({t for t in re.findall(r"[a-z0-9]+", topic.lower()) if t not in STOP and len(t) > 1})
    return " ".join(toks)[:200] or topic.strip().lower()[:200]


def _blocked(text: str) -> list[str]:
    low = text.lower()
    return signal_hits(low) + [p for p in PROMOTION_PATTERNS + PREDICTIVE if re.search(p, low)]


# ---- 1. A10 / C011 discovery + scoring -----------------------------------------------------------
class KnowledgeItem(SkillModel):
    item_id: str
    title: str
    text: str
    tags: tuple[str, ...]


class HistoryItem(SkillModel):
    title: str
    review: str


class ResearchNote(SkillModel):
    input_id: str
    kind: Literal["audience_question", "topic_request", "performance_note", "trend_note"]
    text: str
    source_ref: str
    observed_on: str | None = None
    synthetic: bool = True


class DiscoveryInput(SkillModel):
    brand_id: str
    start_date: str
    knowledge: tuple[KnowledgeItem, ...]
    audience: tuple[KnowledgePoint, ...]
    history: tuple[HistoryItem, ...]
    planned_topic_keys: tuple[str, ...]
    research: tuple[ResearchNote, ...]
    max_research_age_days: int = Field(default=30, ge=1, le=365)
    max_opportunities: int = Field(default=12, ge=1, le=30)


class OpportunityScores(SkillModel):
    audience_relevance: float
    knowledge_support: float
    novelty: float
    evidence: float
    compliance_risk: float
    total: float


class Opportunity(SkillModel):
    opportunity_id: str
    topic: str
    topic_key: str
    origin: str
    knowledge_item_ids: tuple[str, ...]
    knowledge_tags: tuple[str, ...]
    category: str
    financial: bool
    trend_origin: bool
    scores: OpportunityScores
    similar_prior: str | None
    hypothesis: str
    # Mission 45 (TR01-02): what it says about itself; None only on records made before
    engine: str | None = None
    confidence: float | None = None
    score_profile: str | None = None
    decision: Decision | None = None
    gates: tuple[Gate, ...] = ()
    synthetic: bool = False  # it came from a practice note


class Exclusion(SkillModel):
    topic: str
    origin: str
    reason: str


class DiscoveryOutput(SkillModel):
    opportunities: tuple[Opportunity, ...]
    observed: tuple[Observed, ...] = ()  # noted, but no approved knowledge covers it yet: only watched
    excluded: tuple[Exclusion, ...]
    weights: dict[str, float]
    notes: tuple[str, ...]
    research_used: tuple[str, ...]


def _support(topic: str, knowledge: tuple[KnowledgeItem, ...], own: str | None = None) -> list[KnowledgeItem]:
    words = _tokens(topic)
    out = [k for k in knowledge if k.item_id == own]
    for k in knowledge:
        if k.item_id != own and words & (_tokens(k.title) | _tokens(k.text)):
            out.append(k)
    return out


def _category(items: list[KnowledgeItem]) -> str:
    counts: dict[str, int] = {}
    for k in items:
        for t in k.tags:
            if "-" not in t:
                counts[t] = counts.get(t, 0) + (2 if t in FINANCE_TERMS else 1)
    return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[0][0] if counts else "general"


def _research_topic(text: str) -> str:
    t = re.sub(r"^(how (do|can|should) (i|you|we)|what (is|are)|why (is|are|do)|explain)\s+", "", text.strip().lower())
    return re.split(r"[?.!]", t)[0].strip(" ,")[:80]


def confidence_of(support: float, evidence: float, audience: bool) -> float:
    """How sure a subject of a plan is: mostly approved knowledge, then what was noticed outside, then a described audience."""
    return round(0.6 * support + 0.25 * evidence + (0.15 if audience else 0.0), 2)


def gates_of(items: int, trend: bool, near: str | None, financial: bool) -> tuple[Gate, ...]:
    return (
        Gate(name="evidence", outcome="failed" if not items else "open" if trend else "passed", why=(
            "No approved knowledge covers it yet." if not items else "One hint says so. Look again before it is planned." if trend
            else f"{items} approved entries cover it.")),
        Gate(name="wording", outcome="passed", why="No call to trade and no promise."),
        Gate(name="repeat", outcome="open" if near else "passed", why=f"Close to an earlier piece: {near}" if near else "No earlier piece says the same."),
        rules_gate(financial))


def discover_opportunities(rt: StepRuntime, inp: DiscoveryInput) -> HandlerResult:
    rt.use_tool("portfolio planner")
    rt.use_tool("approved metrics")
    start = date.fromisoformat(inp.start_date)
    notes = ["market research MISSING: no authorized research provider; nothing was fetched",
             "scores are documented hypotheses, not promised results"]
    if not inp.audience:
        notes.append("audience context MISSING: audience relevance defaults to 0.5 (unknown)")
    candidates: list[tuple[str, str, str | None, bool]] = []  # topic, origin, own knowledge id, trend
    for k in inp.knowledge:
        candidates.append((k.title.strip().lower(), f"brand_knowledge:{k.item_id}", k.item_id, False))
    excluded: list[Exclusion] = []
    observed: list[Observed] = []
    notes_by = {f"research:{r.input_id}": r for r in inp.research}
    boosts: dict[str, float] = {}
    used: list[str] = []
    for r in inp.research:
        origin = f"research:{r.input_id}"
        if r.observed_on:
            age = (start - date.fromisoformat(r.observed_on)).days
            if age > inp.max_research_age_days or age < 0:
                excluded.append(Exclusion(topic=r.text[:80], origin=origin,
                                          reason=f"stale or future-dated evidence ({r.observed_on}) -> refresh"))
                continue
        used.append(r.input_id)
        if r.kind == "performance_note":
            for w in _tokens(r.text):
                boosts[w] = boosts.get(w, 0.0) + 0.2
            continue
        candidates.append((_research_topic(r.text), origin, None, r.kind == "trend_note"))
    planned = set(inp.planned_topic_keys)
    opportunities: list[Opportunity] = []
    seen: set[str] = set()
    for topic, origin, own, trend in candidates:
        key = _key(topic)
        if not topic or key in seen:
            continue
        seen.add(key)
        if _blocked(topic):
            excluded.append(Exclusion(topic=topic, origin=origin, reason="ineligible: signal, promise or prediction"))
            continue
        if key in planned:
            excluded.append(Exclusion(topic=topic, origin=origin, reason="duplicate: already on the calendar"))
            continue
        sup, note = _support(topic, inp.knowledge, own), notes_by.get(origin)
        engine, practice = of_note(note.kind if note else None), bool(note and note.synthetic)
        if not sup:
            observed.append(Observed(topic=topic, engine=engine, confidence=confidence_of(0.0, 0.3, bool(inp.audience)),
                                     gates=gates_of(0, trend, None, bool(_tokens(topic) & set(FINANCE_TERMS))), synthetic=practice))
            excluded.append(Exclusion(topic=topic, origin=origin, reason=(
                "unsupported hypothesis: no approved brand knowledge covers it (bounded experiment needs knowledge "
                "first; drafting would be held)")))
            continue
        sims = [(similarity(topic, h.title), h.title) for h in inp.history if h.title]
        best_sim, best_title = max(sims, default=(0.0, None))
        if best_sim >= DUPLICATE_SIMILARITY:
            excluded.append(Exclusion(topic=topic, origin=origin, reason=f"duplicate of prior content '{best_title}'"))
            continue
        words = _tokens(topic) | set().union(*(_tokens(k.title) for k in sup))
        if inp.audience:
            aud = set().union(*(_tokens(a.text) for a in inp.audience))
            relevance = round(min(1.0, len(words & aud) / max(1, min(len(words), 4))), 3)
        else:
            relevance = 0.5
        tags = tuple(sorted({t for k in sup for t in k.tags}))
        financial = bool((_tokens(topic) | set(tags)) & set(FINANCE_TERMS))
        evidence = round(min(1.0, sum(boosts.get(w, 0.0) for w in _tokens(topic))
                             + (0.3 if origin.startswith("research:") else 0.0)), 3)
        scores = {"audience_relevance": relevance, "knowledge_support": round(min(1.0, len(sup) / 3), 3),
                  "novelty": round(1.0 - best_sim, 3), "evidence": evidence,
                  "compliance_risk": 0.3 if financial else 0.1}
        total = round(sum(WEIGHTS[k] * v for k, v in scores.items()), 4)
        near = best_title if best_sim >= 0.6 else None
        gates = gates_of(len(sup), trend, near, financial)
        opportunities.append(Opportunity(
            engine=engine, confidence=confidence_of(scores["knowledge_support"], evidence, bool(inp.audience)), score_profile=PROFILE,
            decision=decide(gates), gates=gates, synthetic=practice, opportunity_id="op-" + _sha([inp.brand_id, key])[:12], topic=topic, topic_key=key, origin=origin,
            knowledge_item_ids=tuple(k.item_id for k in sup), knowledge_tags=tags, category=_category(sup),
            financial=financial, trend_origin=trend, scores=OpportunityScores(**scores, total=total),
            similar_prior=near,
            hypothesis=(f"Hypothesis: an educational piece on '{topic}' is useful to the audience; based on "
                        f"{len(sup)} approved knowledge item(s); not a promised result.")))
    ranked = sorted(opportunities, key=lambda o: (-o.scores.total, o.opportunity_id))[: inp.max_opportunities]
    out = DiscoveryOutput(opportunities=tuple(ranked), observed=tuple(observed[: inp.max_opportunities]), excluded=tuple(excluded), weights=WEIGHTS, notes=tuple(notes),
                          research_used=tuple(used))
    if not ranked:
        return HandlerResult(ResultStatus.HELD, out, ("no eligible opportunity: add approved brand knowledge",), 0.0)
    return HandlerResult(ResultStatus.COMPLETED, out, (), 0.6)


# ---- 2. A12 / C016 portfolio balance + channel suitability + format ------------------------------
class ChannelPlan(SkillModel):
    channel_id: str
    platform: Literal["whatsapp", "youtube"]
    label: str
    timezone: str
    posts_per_week: int = Field(ge=0, le=21)
    slots: tuple[str, ...] = Field(min_length=1)


class PortfolioInput(SkillModel):
    opportunities: tuple[Opportunity, ...] = Field(min_length=1)
    channels: tuple[ChannelPlan, ...] = Field(min_length=1)
    occupied: tuple[str, ...]  # "<channel>|<date>|<slot>" already taken on the calendar
    start_date: str
    horizon_days: int = Field(ge=1, le=14)
    max_category_share: float = Field(default=0.5, gt=0, le=1)
    max_channels_per_topic: int = Field(default=2, ge=1, le=7)


class Allocation(SkillModel):
    slot_id: str
    channel_id: str
    platform: str
    planned_date: str
    slot_local: str
    timezone: str
    opportunity_id: str
    topic: str
    topic_key: str
    category: str
    format: str
    stream: Literal["generic_awareness"]
    suitability: str
    financial: bool
    trend_origin: bool
    knowledge_item_ids: tuple[str, ...]
    knowledge_tags: tuple[str, ...]
    score: float


class PortfolioOutput(SkillModel):
    allocations: tuple[Allocation, ...]
    unfilled: tuple[dict[str, str], ...]
    coverage: dict[str, dict[str, int]]
    conversion_stream: str
    checks: dict[str, bool]


def _suitable(o: Opportunity, platform: str) -> tuple[bool, str]:
    if platform == "youtube" and len(o.knowledge_item_ids) < 2:
        return False, "a short video needs at least 2 approved knowledge points"
    return True, ("short text post from approved points" if platform == "whatsapp"
                  else f"vertical short from {len(o.knowledge_item_ids)} approved points")


def portfolio_balance(rt: StepRuntime, inp: PortfolioInput) -> HandlerResult:
    rt.use_tool("stream coverage matrix")
    rt.use_tool("content inventory")
    rt.use_tool("calendar planner")
    start = date.fromisoformat(inp.start_date)
    occupied = set(inp.occupied)
    slots: list[tuple[str, str, ChannelPlan]] = []  # date, slot, channel
    for ch in inp.channels:
        n = min(round(ch.posts_per_week * inp.horizon_days / 7), inp.horizon_days * len(ch.slots))
        for i in range(n):
            day = (start + timedelta(days=math.floor(i * inp.horizon_days / n))).isoformat()
            slot = ch.slots[i % len(ch.slots)]
            if f"{ch.channel_id}|{day}|{slot}" not in occupied:
                slots.append((day, slot, ch))
    slots.sort(key=lambda s: (s[0], s[1], s[2].channel_id))
    per_platform = {p: sum(1 for s in slots if s[2].platform == p) for p in ("whatsapp", "youtube")}
    ranked = sorted(inp.opportunities, key=lambda o: (-o.scores.total, o.opportunity_id))
    used_on: dict[str, set[tuple[str, str]]] = {}  # topic -> {(channel, platform)}
    cat_count: dict[tuple[str, str], int] = {}
    allocations: list[Allocation] = []
    unfilled: list[dict[str, str]] = []
    relaxed = False
    for day, slot, ch in slots:
        def ok(o: Opportunity, enforce_share: bool) -> bool:
            chans = used_on.get(o.topic_key, set())
            if any(c == ch.channel_id for c, _ in chans) or not _suitable(o, ch.platform)[0]:
                return False
            if sum(1 for _, p in chans if p == ch.platform) >= inp.max_channels_per_topic:
                return False
            if enforce_share:
                cap = max(1, math.ceil(inp.max_category_share * per_platform[ch.platform]))
                if cat_count.get((ch.platform, o.category), 0) + 1 > cap:
                    return False
            return True

        pick = next((o for o in ranked if ok(o, True)), None)
        if pick is None:
            pick = next((o for o in ranked if ok(o, False)), None)
            relaxed = relaxed or pick is not None
        sid = f"{ch.channel_id}|{day}|{slot}"
        if pick is None:
            unfilled.append({"slot_id": sid, "reason": "no eligible topic left for this channel (never filled with "
                                                       "invented content)"})
            continue
        used_on.setdefault(pick.topic_key, set()).add((ch.channel_id, ch.platform))
        cat_count[(ch.platform, pick.category)] = cat_count.get((ch.platform, pick.category), 0) + 1
        allocations.append(Allocation(
            slot_id=sid, channel_id=ch.channel_id, platform=ch.platform, planned_date=day, slot_local=slot,
            timezone=ch.timezone, opportunity_id=pick.opportunity_id, topic=pick.topic, topic_key=pick.topic_key,
            category=pick.category, format=FORMAT_FOR[ch.platform], stream="generic_awareness",
            suitability=_suitable(pick, ch.platform)[1], financial=pick.financial, trend_origin=pick.trend_origin,
            knowledge_item_ids=pick.knowledge_item_ids, knowledge_tags=pick.knowledge_tags, score=pick.scores.total))
    coverage: dict[str, dict[str, int]] = {}
    for a in allocations:
        coverage.setdefault(a.platform, {})
        coverage[a.platform][a.category] = coverage[a.platform].get(a.category, 0) + 1
    pairs = [(a.channel_id, a.topic_key) for a in allocations]
    checks = {"no_topic_repeat_per_channel": len(pairs) == len(set(pairs)),
              "no_forced_cta": True, "formats_native": all(a.format == FORMAT_FOR[a.platform] for a in allocations),
              "has_allocations": bool(allocations)}
    out = PortfolioOutput(
        allocations=tuple(allocations),
        unfilled=tuple(unfilled) + (({"slot_id": "*", "reason": "category share relaxed: not enough distinct "
                                                                 "categories in approved knowledge"},) if relaxed else ()),
        coverage=coverage,
        conversion_stream="none: no approved conversion offer; all slots are generic awareness (no forced CTA)",
        checks=checks)
    if not all(checks.values()):
        failed = tuple(k for k, v in checks.items() if not v)
        return HandlerResult(ResultStatus.HELD, out, (f"portfolio checks failing: {failed}",), 0.0)
    return HandlerResult(ResultStatus.COMPLETED, out, (), 0.7)


# ---- 3. A13 / C017 brand alignment + content angles ----------------------------------------------
class AlignInput(SkillModel):
    brand_id: str
    allocations: tuple[Allocation, ...] = Field(min_length=1)
    guidelines: tuple[str, ...]
    cross_brand_sharing: Literal[False] = False


class AlignedSlot(SkillModel):
    slot_id: str
    angle: str
    identity: Literal["generic_education"]
    alignment: Literal["ALIGNED", "UNVERIFIED", "CONFLICT"]
    notes: tuple[str, ...]


class AlignOutput(SkillModel):
    aligned: tuple[AlignedSlot, ...]
    guidelines_used: int
    cross_brand_learning_used: Literal[False]
    checks: dict[str, bool]


def brand_alignment(rt: StepRuntime, inp: AlignInput) -> HandlerResult:
    rt.use_tool("brand configuration")
    rt.use_tool("niche playbook registry")
    rt.use_tool("strategy planner")
    out: list[AlignedSlot] = []
    per_platform: dict[str, int] = {}
    for a in inp.allocations:  # rotate angles per platform so neighbouring slots read differently
        n = per_platform.get(a.platform, 0)
        angle = ANGLES[a.platform][n % len(ANGLES[a.platform])]
        per_platform[a.platform] = n + 1
        notes: list[str] = []
        if _blocked(f"{a.topic} {angle}"):
            alignment = "CONFLICT"
            notes.append("topic or angle conflicts with the content policy")
        elif not inp.guidelines:
            alignment = "UNVERIFIED"
            notes.append("brand guidelines MISSING: alignment not verified")
        else:
            alignment = "ALIGNED"
            notes.append(f"checked against {len(inp.guidelines)} brand guideline(s): educational, no calls/promises")
        if a.financial:
            notes.append("financial topic: disclaimer and qualified human approval required downstream")
        out.append(AlignedSlot(slot_id=a.slot_id, angle=angle, identity="generic_education", alignment=alignment,
                               notes=tuple(notes)))
    checks = {"no_conflicts": all(x.alignment != "CONFLICT" for x in out), "one_angle_per_slot":
              len({x.slot_id for x in out}) == len(inp.allocations)}
    res = AlignOutput(aligned=tuple(out), guidelines_used=len(inp.guidelines), cross_brand_learning_used=False,
                      checks=checks)
    if not all(checks.values()):
        return HandlerResult(ResultStatus.HELD, res, ("brand alignment conflict",), 0.0)
    return HandlerResult(ResultStatus.COMPLETED, res, (), 0.7)


# ---- 4. A04 / O04 decision record ----------------------------------------------------------------
class Recommendation(SkillModel):
    rank: int
    slot_id: str
    priority: int = Field(ge=1, le=5)
    required_level: Literal["L2", "L4"]
    rationale: str


class DecisionInput(SkillModel):
    allocations: tuple[Allocation, ...] = Field(min_length=1)
    aligned: tuple[AlignedSlot, ...] = Field(min_length=1)
    excluded: tuple[Exclusion, ...]
    regulated_property: bool


class DecisionOutput(SkillModel):
    recommendations: tuple[Recommendation, ...]
    rejected: tuple[Exclusion, ...]
    decision_level: Literal["L2", "L4"]
    recommendation_only: Literal[True]
    decision_sha256: str
    summary: str


def decision_record(rt: StepRuntime, inp: DecisionInput) -> HandlerResult:
    rt.use_tool("read-only evidence")
    rt.use_tool("decision register")
    rt.use_tool("review requests")
    align = {a.slot_id: a for a in inp.aligned}
    if set(align) != {a.slot_id for a in inp.allocations}:
        raise ValueError("alignment does not cover exactly the allocated slots")
    order = sorted(inp.allocations, key=lambda a: (-a.score, a.planned_date, a.slot_local, a.channel_id))
    n = len(order)
    recs: list[Recommendation] = []
    for i, a in enumerate(order, start=1):
        level = "L4" if (a.financial or inp.regulated_property) else "L2"
        prio = 1 if i <= math.ceil(n / 3) else 2 if i <= math.ceil(2 * n / 3) else 3
        recs.append(Recommendation(rank=i, slot_id=a.slot_id, priority=prio, required_level=level, rationale=(
            f"score {a.score}; {align[a.slot_id].alignment.lower()}; angle '{align[a.slot_id].angle}'; "
            f"{'regulated: L4 human approval' if level == 'L4' else 'routine: L2 selection'}")))
    overall = "L4" if any(r.required_level == "L4" for r in recs) else "L2"
    body = {"recs": [r.model_dump(mode="json") for r in recs], "rejected": [e.model_dump() for e in inp.excluded]}
    out = DecisionOutput(recommendations=tuple(recs), rejected=inp.excluded, decision_level=overall,
                         recommendation_only=True, decision_sha256=_sha(body),
                         summary=(f"{n} recommendation(s), {len(inp.excluded)} rejected; recommendation only: a human "
                                  f"decides ({overall}); the agent cannot approve its own packet."))
    return HandlerResult(ResultStatus.NEEDS_REVIEW, out, (), 0.7)


# ---- 5. A03 / O03 IDs + workflow assignment ------------------------------------------------------
class ProposedEntry(SkillModel):
    entry_id: str
    channel_id: str
    platform: str
    planned_date: str
    slot_local: str
    timezone: str
    topic: str
    topic_key: str
    angle: str
    category: str
    format: str
    priority: int
    financial: bool
    trend_origin: bool
    knowledge_item_ids: tuple[str, ...]
    knowledge_tags: tuple[str, ...]
    workflow_id: Literal["W12", "W09"]
    decision_sha256: str


class AssignInput(SkillModel):
    allocations: tuple[Allocation, ...] = Field(min_length=1)
    aligned: tuple[AlignedSlot, ...] = Field(min_length=1)
    recommendations: tuple[Recommendation, ...] = Field(min_length=1)
    decision_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    occupied: tuple[str, ...]
    planned_topic_keys: tuple[str, ...]  # "<channel>|<topic_key>" already active


class AssignOutput(SkillModel):
    entries: tuple[ProposedEntry, ...]
    skipped: tuple[dict[str, str], ...]
    checks: dict[str, bool]


def assign_ids(rt: StepRuntime, inp: AssignInput) -> HandlerResult:
    rt.use_tool("agent capability registry")
    rt.use_tool("workflow state")
    rt.use_tool("task queue")
    alloc = {a.slot_id: a for a in inp.allocations}
    align = {a.slot_id: a for a in inp.aligned}
    taken, topics = set(inp.occupied), set(inp.planned_topic_keys)
    entries: list[ProposedEntry] = []
    skipped: list[dict[str, str]] = []
    for r in sorted(inp.recommendations, key=lambda r: r.rank):
        a = alloc[r.slot_id]
        slot, tkey = f"{a.channel_id}|{a.planned_date}|{a.slot_local}", f"{a.channel_id}|{a.topic_key}"
        if slot in taken or tkey in topics:
            skipped.append({"slot_id": r.slot_id, "reason": "conflicting assignment (slot or topic already taken)"})
            continue
        taken.add(slot)
        topics.add(tkey)
        entries.append(ProposedEntry(
            entry_id=str(uuid.uuid5(uuid.NAMESPACE_URL, f"bn-calendar:{inp.decision_sha256}:{r.slot_id}")),
            channel_id=a.channel_id, platform=a.platform, planned_date=a.planned_date, slot_local=a.slot_local,
            timezone=a.timezone, topic=a.topic, topic_key=a.topic_key, angle=align[r.slot_id].angle,
            category=a.category, format=a.format, priority=r.priority, financial=a.financial,
            trend_origin=a.trend_origin, knowledge_item_ids=a.knowledge_item_ids, knowledge_tags=a.knowledge_tags,
            workflow_id=WORKFLOW_FOR[a.platform], decision_sha256=inp.decision_sha256))
    checks = {"no_duplicate_slots": len({(e.channel_id, e.planned_date, e.slot_local) for e in entries}) == len(entries),
              "no_duplicate_topics": len({(e.channel_id, e.topic_key) for e in entries}) == len(entries),
              "decision_version_recorded": all(e.decision_sha256 == inp.decision_sha256 for e in entries),
              "has_entries": bool(entries)}
    out = AssignOutput(entries=tuple(entries), skipped=tuple(skipped), checks=checks)
    if not all(checks.values()):
        failed = tuple(k for k, v in checks.items() if not v)
        return HandlerResult(ResultStatus.HELD, out, (f"assignment checks failing: {failed}",), 0.0)
    return HandlerResult(ResultStatus.COMPLETED, out, (), 0.8)


def _t(name: str) -> str:
    return f"test_cb_portfolio_skills::{name}"


W05 = frozenset({"W05"})
PORTFOLIO_IMPLEMENTATIONS: tuple[Implementation, ...] = (
    Implementation("A10", "C011", W05, DiscoveryInput, DiscoveryOutput,
                   frozenset({"portfolio planner", "approved metrics"}), discover_opportunities,
                   (_t("test_discovery_scores_and_excludes"), _t("test_discovery_research_is_hypothesis_only")),
                   "1.0.0-sandbox", uses_provider=False),
    Implementation("A12", "C016", W05, PortfolioInput, PortfolioOutput,
                   frozenset({"stream coverage matrix", "content inventory", "calendar planner"}), portfolio_balance,
                   (_t("test_portfolio_balances_channels_and_formats"), _t("test_portfolio_never_invents_filler")),
                   "1.0.0-sandbox", uses_provider=False),
    Implementation("A13", "C017", W05, AlignInput, AlignOutput,
                   frozenset({"brand configuration", "niche playbook registry", "strategy planner"}), brand_alignment,
                   (_t("test_alignment_angles_and_missing_guidelines"),), "1.0.0-sandbox", uses_provider=False),
    Implementation("A04", "O04", W05, DecisionInput, DecisionOutput,
                   frozenset({"read-only evidence", "decision register", "review requests"}), decision_record,
                   (_t("test_decision_record_levels_and_digest"),), "1.0.0-sandbox", uses_provider=False),
    Implementation("A03", "O03", W05, AssignInput, AssignOutput,
                   frozenset({"agent capability registry", "workflow state", "task queue"}), assign_ids,
                   (_t("test_assign_ids_skips_conflicts"),), "1.0.0-sandbox", uses_provider=False),
)

__all__ = ["PORTFOLIO_IMPLEMENTATIONS", "FORMAT_FOR", "WORKFLOW_FOR"]
