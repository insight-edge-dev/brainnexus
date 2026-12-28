"""Sandbox implementations for the first Central Brain workflow (W12 on WhatsApp).

(W09 short-video skills live in ``skills_video``, W08 long-form video in ``skills_longform``, W10
static/carousel skills in ``skills_creative``, W05 in ``skills_portfolio``, W14 in ``skills_schedule``,
W26 policy changes in ``skills_policy``, W20 context handoffs in ``skills_handoff``, W04 manual
evidence in ``skills_evidence``, W21 prompt optimization in ``skills_prompt``, W23 security isolation
and credentials in ``skills_security``, W22 Agent Factory in ``skills_factory`` and the W07 think tank in
``skills_thinktank``;
``IMPLEMENTATIONS`` below combines them.)

Four (role, capability) handlers. They are deterministic templates plus the zero-spend mock provider:
the mock returns synthetic text, so substantive content comes **only** from approved brand knowledge
retrieved by the context engine (each sentence keeps the ID of the item it came from). When that
knowledge is missing the step returns HELD instead of inventing facts. None of this is LLM
reasoning, and no output claims to be.

| Role | Capability | W12 step |
|---|---|---|
| A14 Chief Editorial Agent | C018 Master editorial brief | 1: ideas -> ranking -> selection -> brief |
| A15 Writing & Scripting Agent | C096 Daily editorial digest (WhatsApp Channels) | 2: draft (bounded LangGraph) |
| A28 Platform Adaptation Agent | C036 Platform-format adaptation | 3: bounded optimization rounds |
| A43 Content & Rights Agent | C034 Image/video provenance (every reusable asset) | 4: provenance + claims review |
"""

from __future__ import annotations

import hashlib
import re
from typing import Any, Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import Field

from brain_nexus.agents.central_brain import brand_voice, story, wording
from brain_nexus.agents.central_brain.compliance import (
    FINANCE_DISCLAIMER,
    brand_policy_findings,
    claim_ledger,
    content_policy,
    split_sentences,
)
from brain_nexus.agents.central_brain.contracts import ResultStatus
from brain_nexus.agents.central_brain.registry import Implementation
from brain_nexus.agents.central_brain.skill_base import (  # noqa: F401 - re-exported
    DraftSentence,
    HandlerResult,
    KnowledgePoint,
    SkillModel,
    StepRuntime,
)
from brain_nexus.memory.brand_memory import similarity
# Batch 5 lane C: typed model tasks for A14 C018 and A15 C096 (deterministic fallback = the previous output)
from brain_nexus.agents.central_brain.model_tasks import (  # noqa: E402
    Claim,
    ModelTask,
    ModelTaskRecord,
    evidence_from_points,
    run_model_task,
    scope_of,
)
from brain_nexus.agents.central_brain.prompt_assembly import EvidenceItem  # noqa: E402


# ---- A14 / C018 -------------------------------------------------------------------------------
class BriefInput(SkillModel):
    topic: str = Field(min_length=1)
    keywords: tuple[str, ...]
    financial: bool
    platform: str
    knowledge: tuple[KnowledgePoint, ...]
    history_titles: tuple[str, ...]
    guidelines: tuple[str, ...]
    max_ideas: int = Field(default=4, ge=2, le=6)
    voice: brand_voice.HouseVoice | None = None  # Mission 45: absent for a brand that said nothing about its content


class IdeaScore(SkillModel):
    objective_fit: float
    educational_utility: float
    channel_fit: float
    novelty: float
    compliance_risk: float
    total: float


class Idea(SkillModel):
    idea_id: str
    title: str
    angle: str
    scores: IdeaScore
    generation_ref: str


class BriefOutput(SkillModel):
    ideas: tuple[Idea, ...]
    ranking_criteria: dict[str, float]
    selected_idea_id: str
    selection_reason: str
    brief: str
    key_points: tuple[KnowledgePoint, ...]
    avoided_repetition: tuple[str, ...]
    model_task: ModelTaskRecord | None = None  # Batch 5 lane C: typed task record (mode, fallback, usage, evals)
    # Home lane A (2026-12-21): explicit brand-voice rules parsed from the brand's guideline/tone memory
    # (editorial_rules.brand_voice_from_guidelines) and the brief's deterministic completeness findings. Advisory here;
    # the downstream review gates are unchanged.
    brand_voice: dict[str, Any] | None = None
    brief_findings: tuple[dict[str, Any], ...] = ()


class BriefModelOutput(SkillModel):
    """Batch 5 lane C: structured answer of the ``editorial_brief`` task (selection stays deterministic)."""

    brief: str = Field(min_length=1, max_length=4000)
    key_claims: tuple[Claim, ...] = Field(default=(), max_length=10)


IDEA_TEMPLATES = (  # (title template, angle, educational utility, channel fit, compliance risk)
    ("{T}: the basics in plain words", "definition + why it matters", 0.90, 1.00, 0.10),
    ("A simple checklist for {T}", "actionable habits without market calls", 0.85, 1.00, 0.15),
    ("Common mistakes to avoid in {T}", "what beginners get wrong", 0.80, 0.90, 0.20),
    ("Myth vs fact: {T}", "corrects misconceptions; invites contestable claims", 0.60, 0.80, 0.50),
    ("Questions to ask yourself about {T}", "reflective self-check", 0.70, 0.85, 0.10),
    ("{T} explained with a worked example", "example-led; numbers would need sources", 0.75, 0.70, 0.45),
)
WEIGHTS = {"objective_fit": 0.30, "educational_utility": 0.25, "channel_fit": 0.15, "novelty": 0.20,
           "compliance_risk": -0.30}


def _cap(s: str) -> str:
    return s[:1].upper() + s[1:]


def _style_evidence(eid: str, texts: tuple[str, ...], provenance: str, tenant: str, brand: str | None
                    ) -> tuple[EvidenceItem, ...]:
    """Mission 38 lane C: the brand's approved voice/guidelines as ONE trusted, non-citable style item (data, in the
    approved-knowledge block; never instructions and never claim support). Empty guidelines -> no item."""
    body = "\n".join(t.strip() for t in texts if t and t.strip())[:4000]
    return (EvidenceItem(evidence_id=eid, text=body, provenance=provenance, trusted=True, tenant_id=tenant,
                         brand_id=brand),) if body else ()


def _style_ids(texts: tuple[str, ...], eid: str = "brand.guidelines") -> tuple[str, ...]:
    return (eid,) if any(t and t.strip() for t in texts) else ()


def editorial_brief(rt: StepRuntime, inp: BriefInput) -> HandlerResult:
    rt.use_tool("editorial brief editor")
    rt.use_tool("claim registry")
    ideas: list[Idea] = []
    kw = set(inp.keywords)
    # Mission 44: the title templates exist in English only; a Hindi piece carries the requested topic as its title
    for i, (tmpl, angle, util, chan, risk) in enumerate(IDEA_TEMPLATES[: 1 if wording.hindi() else inp.max_ideas], start=1):
        title = _cap(wording.line(tmpl, "{T}").format(T=inp.topic))
        words = set(re.findall(r"[a-z0-9-]+", title.lower()))
        fit = round(min(1.0, len(words & kw) / max(1, min(len(kw), 4))), 3)
        novelty = round(1.0 - max((similarity(title, h) for h in inp.history_titles), default=0.0), 3)
        crisk = min(1.0, risk + (0.2 if inp.financial and risk >= 0.4 else 0.0))
        total = round(WEIGHTS["objective_fit"] * fit + WEIGHTS["educational_utility"] * util
                      + WEIGHTS["channel_fit"] * chan + WEIGHTS["novelty"] * novelty
                      + WEIGHTS["compliance_risk"] * crisk, 4)
        gen = rt.generate(f"Idea candidate {i} for {inp.platform}: {title}")
        ideas.append(Idea(idea_id=f"idea-{i}", title=title, angle=angle,
                          scores=IdeaScore(objective_fit=fit, educational_utility=util, channel_fit=chan,
                                           novelty=novelty, compliance_risk=round(crisk, 3), total=total),
                          generation_ref="mock:" + hashlib.sha256(gen.output.encode()).hexdigest()[:16]))
    ranked = sorted(ideas, key=lambda x: (-x.scores.total, x.idea_id))
    best = ranked[0]
    repeats = tuple(h for h in inp.history_titles if similarity(best.title, h) >= 0.6)
    points = inp.knowledge[:5]
    # Batch 5 lane C: the brief text is a typed model task; ranking/selection above stay deterministic.
    tenant, brand = scope_of(rt)
    task = ModelTask(
        task_kind="editorial_brief", role_id="A14", capability_id="C018", output_model=BriefModelOutput,
        purpose="structured_output",  # final mission: routing purpose (fm-2/fm-3 purpose routes)
        max_output_units=600, parameters={"platform": inp.platform[:120], "selected_idea_id": best.idea_id,
                                          "financial": inp.financial, **wording.parameters(),
                                          **brand_voice.model_parameters(inp.voice)},
        # Mission 38 lane C: owner-authorized bounded repair; the brief feeds the draft, so an answer still invalid
        # after the repairs HOLDs (never the template); financial briefs get the financial claim gate.
        on_invalid="hold", claim_gate="financial" if inp.financial else "standard",
        style_ids=_style_ids(inp.guidelines),
        evidence=evidence_from_points(points, tenant_id=tenant, brand_id=brand) + _style_evidence(
            "brand.guidelines", inp.guidelines, "db:memory_items guideline/tone (approved)", tenant, brand) + (
            EvidenceItem(evidence_id="request.selected_title", text=best.title, provenance="request:objective topic",
                         trusted=False, tenant_id=tenant, brand_id=brand),) + brand_voice.model_evidence(inp.voice, tenant, brand))
    how = brand_voice.in_words(inp.voice)
    mt = run_model_task(rt, task, fallback=lambda: BriefModelOutput(
        brief=(f"Native {inp.platform} learning note: {best.title}. Angle: {best.angle}. Use only the "
               f"{len(points)} approved brand-knowledge points{'; no market calls, prices or predictions' if inp.financial else ''}.{how}"),
        key_claims=tuple(Claim(text=p.text, evidence_ids=(p.item_id,)) for p in points)))
    out = BriefOutput(
        ideas=tuple(ideas), ranking_criteria=WEIGHTS, selected_idea_id=best.idea_id,
        selection_reason=(f"highest weighted score {best.scores.total} (fit {best.scores.objective_fit}, utility "
                          f"{best.scores.educational_utility}, novelty {best.scores.novelty}, compliance risk "
                          f"{best.scores.compliance_risk}); ties broken by idea id"),
        brief=mt.output.brief,  # type: ignore[attr-defined]
        key_points=points, avoided_repetition=repeats, model_task=mt.record(),
        **_editorial_checks(inp, best.title, points))
    if not points:
        return HandlerResult(ResultStatus.HELD, out, ("no approved brand knowledge for this topic; "
                                                      "content would require fabricated facts",), 0.0)
    return HandlerResult(ResultStatus.COMPLETED, out, (), 0.7)


def _editorial_checks(inp: BriefInput, title: str, points: tuple[KnowledgePoint, ...]) -> dict[str, Any]:
    from brain_nexus.agents.central_brain import editorial_rules as er

    voice = er.brand_voice_from_guidelines(inp.guidelines)
    # BriefInput carries no format or audience field (the step input is unchanged), so those two checks are not
    # applied here; nothing is invented for them.
    brief = {"topic": inp.topic, "platform": inp.platform, "format": None, "objective": title, "audience": None,
             "key_points": [p.model_dump() for p in points],
             "tone_source": "brand_guidelines" if inp.guidelines else None, "financial": inp.financial,
             "disclaimer_required": inp.financial, "cta": None}
    skip = {"brief.format_missing", "brief.audience_missing"}
    found = [f.as_dict() for f in er.brief_completeness(brief) if f.rule not in skip]
    return {"brand_voice": voice.as_dict(), "brief_findings": tuple(found)}


# ---- A15 / C096 -------------------------------------------------------------------------------
class DraftInput(SkillModel):
    title: str
    topic: str
    key_points: tuple[KnowledgePoint, ...] = Field(min_length=1)
    tone: tuple[str, ...]
    platform: str
    max_graph_steps: int = Field(default=4, ge=2, le=6)
    voice: brand_voice.HouseVoice | None = None  # Mission 45: absent for a brand that said nothing about its content


class DraftOutput(SkillModel):
    title: str
    body: str
    sentences: tuple[DraftSentence, ...]
    cta: None = None
    opening: str = ""  # Mission 45 (C020): the first line of this piece, made for it
    generation_refs: tuple[str, ...]
    graph_steps: int
    model_task: ModelTaskRecord | None = None  # Batch 5 lane C


class DraftModelOutput(SkillModel):
    """Batch 5 lane C: structured answer of the ``draft_copy`` task. Every point cites approved evidence."""

    intro: str = Field(min_length=1, max_length=2000)
    points: tuple[Claim, ...] = Field(min_length=1, max_length=10)
    closing: str = Field(min_length=1, max_length=2000)


def _opening_checks(o: Any) -> list[str]:
    """The rules for the opening of a script hold for this one too; an answer that breaks one is sent back once."""
    return [f"$.intro: {x}" for x in story.problems(o.intro, (o.closing, *(p.text for p in o.points)))]


class _DraftState(TypedDict):
    outline: list[str]
    body: str
    refs: list[str]
    steps: int


def draft_copy(rt: StepRuntime, inp: DraftInput) -> HandlerResult:
    """Bounded LangGraph (outline -> compose) inside the activity; no checkpointer (ADR-0004)."""
    rt.use_tool("draft authoring")
    rt.use_tool("claim references")
    rt.use_tool("native format templates")
    # Batch 5 lane C: the copy is a typed model task; the fallback is the previous deterministic template.
    tenant, brand = scope_of(rt)
    task = ModelTask(
        task_kind="draft_copy", role_id="A15", capability_id="C096", output_model=DraftModelOutput,
        purpose="structured_output",  # final mission: routing purpose (fm-2/fm-3 purpose routes)
        max_output_units=800, parameters={"platform": inp.platform[:120], "points": len(inp.key_points),
                                          **wording.parameters(), **brand_voice.model_parameters(inp.voice)},
        on_invalid="hold", claim_gate="standard",  # Mission 38 lane C: the copy feeds adaptation/review
        style_ids=_style_ids(inp.tone, "brand.tone"),
        evidence=evidence_from_points(inp.key_points, tenant_id=tenant, brand_id=brand) + _style_evidence(
            "brand.tone", inp.tone, "db:memory_items tone (approved)", tenant, brand) + tuple(
            EvidenceItem(evidence_id=eid, text=txt, provenance=prov, trusted=False, tenant_id=tenant, brand_id=brand)
            for eid, txt, prov in (("request.title", inp.title, "step:A14 selected idea title"),
                                   ("request.topic", inp.topic, "request:objective topic")) if txt)
        + brand_voice.model_evidence(inp.voice, tenant, brand))
    told = story.in_order([story.Point(p.item_id, story.name_of(p.text), p.text) for p in inp.key_points])
    back = story.ending(told)
    mt = run_model_task(rt, task, checks=_opening_checks, fallback=lambda: DraftModelOutput(
        intro=wording.line(brand_voice.say(inp.voice, "note_intro", f"A short learning note on {inp.topic}.", inp.topic), inp.topic),
        points=tuple(Claim(text=p.text, evidence_ids=(p.key,)) for p in told),
        closing=" ".join(x for x in (wording.line(
            brand_voice.say(inp.voice, "note_closing", "Save this note and review it before your next session."),
            wording.closing(inp.topic)), back) if x)))
    copy: DraftModelOutput = mt.output  # type: ignore[assignment]
    intro, closing = copy.intro, copy.closing
    # Mission 45 (C020/C021): the model writes the opening itself; without it the opening is made from the points
    first = story.opening(told, inp.title) if mt.fallback_used else ""
    if first and story.problems(first, (inp.title, intro, closing, *(p.text for p in copy.points))):
        first = ""  # a name that may not stand in an opening: the piece begins with its introduction

    def outline(state: _DraftState) -> dict:
        r = rt.generate(f"Outline for: {inp.title}")
        return {"outline": [p.item_id for p in inp.key_points], "steps": state["steps"] + 1,
                "refs": state["refs"] + ["mock:" + hashlib.sha256(r.output.encode()).hexdigest()[:16]]}

    def compose(state: _DraftState) -> dict:
        r = rt.generate(f"Compose: {inp.title}")
        bullets = "\n".join(f"• {p.text}" for p in copy.points)
        parts = [f"*{inp.title}*", *([first] if first else []), intro, bullets, closing]
        if wording.hindi():  # no Hindi line for it: the topic is not said twice
            parts = [x for x in parts if x.lower() != inp.title.lower()]
        body = "\n\n".join(parts)
        return {"body": body, "steps": state["steps"] + 1,
                "refs": state["refs"] + ["mock:" + hashlib.sha256(r.output.encode()).hexdigest()[:16]]}

    g = StateGraph(_DraftState)
    g.add_node("outline", outline)
    g.add_node("compose", compose)
    g.add_edge(START, "outline")
    g.add_edge("outline", "compose")
    g.add_edge("compose", END)
    state = g.compile().invoke({"outline": [], "body": "", "refs": [], "steps": 0},
                               config={"recursion_limit": inp.max_graph_steps})
    sentences = [DraftSentence(text=inp.title, support=("template:title",)),
                 *([DraftSentence(text=first, support=("template:opening",))] if first else []),
                 DraftSentence(text=intro, support=("template:intro",) + (() if mt.fallback_used
                                                                         else ("model_generated",)))]
    sentences += [DraftSentence(text=p.text, support=p.evidence_ids) for p in copy.points]
    ends = [(closing, "template:closing")]
    if mt.fallback_used and back:  # a line of its own, so that the adaptation can leave it out when the text is too long
        ends = [(closing.removesuffix(back).rstrip(), "template:closing"), (back, "template:ending")]
    sentences += [DraftSentence(text=text, support=(kind,) + (() if mt.fallback_used else ("model_generated",)))
                  for text, kind in ends if text]
    out = DraftOutput(title=inp.title, body=state["body"], sentences=tuple(sentences), opening=first or intro,
                      generation_refs=tuple(state["refs"]), graph_steps=state["steps"], model_task=mt.record())
    return HandlerResult(ResultStatus.DRAFT, out, (), 0.6)


# ---- A28 / C036 -------------------------------------------------------------------------------
class AdaptInput(SkillModel):
    body: str
    sentences: tuple[DraftSentence, ...]
    platform: str
    format_limit_chars: int = Field(ge=200, le=5000)
    financial: bool
    max_rounds: int = Field(ge=0, le=3)


class AdaptRound(SkillModel):
    round: int
    changes: tuple[str, ...]
    length: int


class AdaptOutput(SkillModel):
    payload: str
    payload_sha256: str
    rounds: tuple[AdaptRound, ...]
    checks: dict[str, bool]
    dropped_points: tuple[str, ...]
    sentences: tuple[DraftSentence, ...]


def _checks(payload: str, limit: int, financial: bool) -> dict[str, bool]:
    return {"length_ok": len(payload) <= limit, "disclaimer_ok": (not financial) or FINANCE_DISCLAIMER in payload,
            "structure_ok": payload.startswith("*") and "\n\n" in payload, "no_links": "http" not in payload}


def adapt_for_channel(rt: StepRuntime, inp: AdaptInput) -> HandlerResult:
    """Bounded optimization: at most ``max_rounds`` deterministic rounds; stops when all checks pass."""
    rt.use_tool("native-format templates")
    rt.use_tool("metadata validator")
    payload = re.sub(r"[ \t]+", " ", inp.body).strip()
    sentences = list(inp.sentences)
    rounds: list[AdaptRound] = []
    dropped: list[str] = []
    for n in range(1, inp.max_rounds + 1):
        checks = _checks(payload, inp.format_limit_chars, inp.financial)
        if all(checks.values()):
            break
        changes: list[str] = []
        if not checks["disclaimer_ok"]:
            payload = f"{payload}\n\n_{FINANCE_DISCLAIMER}_"
            sentences.append(DraftSentence(text=FINANCE_DISCLAIMER, support=("policy.adr0020_financial_content",)))
            changes.append("appended educational disclaimer (ADR-0020)")
        if len(payload) > inp.format_limit_chars:
            bullets = [s for s in sentences if s.support and not s.support[0].startswith(("policy.", "template:"))]
            while len(payload) > inp.format_limit_chars and len(bullets) > 2:
                last = bullets.pop()
                payload = payload.replace(f"\n• {last.text}", "")
                sentences.remove(last)
                dropped.append(last.support[0])
                changes.append(f"dropped point {last.support[0]} to fit {inp.format_limit_chars} chars")
            # Mission 45: the lines that only tell the story carry no fact; they go before the piece is held for its length
            for kind, line in (("template:ending", " {}"), ("template:opening", "{}\n\n")):
                extra = next((s for s in sentences if s.support[:1] == (kind,)), None)
                if len(payload) > inp.format_limit_chars and extra is not None and line.format(extra.text) in payload:
                    payload = payload.replace(line.format(extra.text), "", 1)
                    sentences.remove(extra)
                    changes.append(f"left out the {kind.split(':')[1]} line to fit {inp.format_limit_chars} chars")
        if not changes:
            changes.append("no automatic fix available")
        rounds.append(AdaptRound(round=n, changes=tuple(changes), length=len(payload)))
    checks = _checks(payload, inp.format_limit_chars, inp.financial)
    out = AdaptOutput(payload=payload, payload_sha256=hashlib.sha256(payload.encode("utf-8")).hexdigest(),
                      rounds=tuple(rounds), checks=checks, dropped_points=tuple(dropped), sentences=tuple(sentences))
    if not all(checks.values()):
        failed = tuple(k for k, v in checks.items() if not v)
        return HandlerResult(ResultStatus.HELD, out, (f"checks still failing after {len(rounds)} rounds: {failed}",),
                             0.0)
    return HandlerResult(ResultStatus.COMPLETED, out, (), 0.8)


# ---- A43 / C034 -------------------------------------------------------------------------------
class ReviewInput(SkillModel):
    payload: str
    payload_sha256: str
    sentences: tuple[DraftSentence, ...]
    financial: bool
    regulated: bool
    format_limit_chars: int
    author_role: str
    reviewer_role: str
    source_refs: dict[str, str]  # knowledge item id -> provenance source_ref
    platform: str = ""
    policy_rules: tuple[dict[str, Any], ...] = ()  # brand's current versioned policy (W26)


class ReviewOutput(SkillModel):
    decision: Literal["HOLD_FOR_HUMAN_APPROVAL", "BLOCKED"]
    asset_sha256: str
    claims: tuple[dict[str, Any], ...]
    findings: tuple[dict[str, str], ...]
    provenance: dict[str, Any]
    requires_qualified_human: bool
    summary: str


def review_provenance_and_claims(rt: StepRuntime, inp: ReviewInput) -> HandlerResult:
    rt.use_tool("content review")
    rt.use_tool("disclosure checks")
    rt.use_tool("rights and license registry")
    if inp.author_role == inp.reviewer_role:
        raise PermissionError("creator cannot review its own output (R16-02)")
    if hashlib.sha256(inp.payload.encode("utf-8")).hexdigest() != inp.payload_sha256:
        raise ValueError("payload does not match the hash under review")
    support = {s.text: s.support for s in inp.sentences}
    claims = claim_ledger(inp.payload.replace("*", "").replace("_", ""),
                          {k.strip("*_• "): v for k, v in support.items()})
    findings = content_policy(inp.payload, financial=inp.financial, max_chars=inp.format_limit_chars)
    findings += brand_policy_findings(inp.payload, inp.policy_rules, inp.platform,
                                      source_refs=tuple(sorted(set(inp.source_refs.values()))))
    for c in claims:
        if c.status == "PROHIBITED":
            findings.append(type(findings[0])("claim_prohibited", "BLOCK", c.statement[:80]))
        elif c.status == "UNSUPPORTED":
            findings.append(type(findings[0])("claim_unsupported", "HOLD", c.statement[:80]))
    blocked = any(f.severity == "BLOCK" for f in findings)
    refs = sorted({r for c in claims for r in c.support})
    provenance = {
        "asset_sha256": inp.payload_sha256, "origin": "generated in sandbox by mock provider + approved templates",
        "ai_disclosure": "AI-assisted synthetic sandbox draft", "third_party_media": [],
        "source_refs": [{"item_id": r, "source_ref": inp.source_refs.get(r, "unknown")} for r in refs],
        "independent_evidence": "none: brand knowledge is not independent evidence (QA501-Q06-02)",
    }
    material = [c for c in claims if c.status != "NO_MATERIAL_CLAIM"]
    summary = (f"{len(material)} material claims typed; all backed only by brand knowledge, none independently "
               f"verified. {'BLOCKED by policy.' if blocked else 'Held for human approval of the exact hash.'}")
    out = ReviewOutput(decision="BLOCKED" if blocked else "HOLD_FOR_HUMAN_APPROVAL", asset_sha256=inp.payload_sha256,
                       claims=tuple(c.as_dict() for c in claims), findings=tuple(f.as_dict() for f in findings),
                       provenance=provenance, requires_qualified_human=inp.regulated or inp.financial,
                       summary=summary)
    if blocked:
        return HandlerResult(ResultStatus.HELD, out, tuple(f.detail for f in findings if f.severity == "BLOCK"), 0.9)
    return HandlerResult(ResultStatus.NEEDS_REVIEW, out, (), 0.8)


def _t(name: str) -> str:
    return f"test_cb_skills::{name}"


W12_IMPLEMENTATIONS: tuple[Implementation, ...] = (
    Implementation("A14", "C018", frozenset({"W12"}), BriefInput, BriefOutput,
                   frozenset({"editorial brief editor", "claim registry"}), editorial_brief,
                   (_t("test_brief_ranks_and_selects"), _t("test_brief_holds_without_knowledge")), "1.0.0-sandbox"),
    Implementation("A15", "C096", frozenset({"W12"}), DraftInput, DraftOutput,
                   frozenset({"draft authoring", "claim references", "native format templates"}), draft_copy,
                   (_t("test_draft_uses_only_knowledge"),), "1.0.0-sandbox",
                   platforms=frozenset({"WhatsApp Channels"})),
    Implementation("A28", "C036", frozenset({"W12"}), AdaptInput, AdaptOutput,
                   frozenset({"native-format templates", "metadata validator"}), adapt_for_channel,
                   (_t("test_adapt_bounded_rounds"), _t("test_adapt_holds_when_unfixable")), "1.0.0-sandbox",
                   uses_provider=False),
    Implementation("A43", "C034", frozenset({"W12"}), ReviewInput, ReviewOutput,
                   frozenset({"content review", "disclosure checks", "rights and license registry"}),
                   review_provenance_and_claims,
                   (_t("test_review_holds_for_human"), _t("test_review_blocks_signals"),
                    _t("test_review_rejects_self_review")), "1.0.0-sandbox", uses_provider=False),
)
from brain_nexus.agents.central_brain.skills_cockpit import COCKPIT_IMPLEMENTATIONS  # noqa: E402
from brain_nexus.agents.central_brain.skills_article import ARTICLE_IMPLEMENTATIONS  # noqa: E402
from brain_nexus.agents.central_brain.skills_creative import CREATIVE_IMPLEMENTATIONS  # noqa: E402
from brain_nexus.agents.central_brain.skills_evidence import EVIDENCE_IMPLEMENTATIONS  # noqa: E402
from brain_nexus.agents.central_brain.skills_factcheck import FACTCHECK_IMPLEMENTATIONS  # noqa: E402
from brain_nexus.agents.central_brain.skills_factory import FACTORY_IMPLEMENTATIONS  # noqa: E402
from brain_nexus.agents.central_brain.skills_handoff import HANDOFF_IMPLEMENTATIONS  # noqa: E402
from brain_nexus.agents.central_brain.skills_longform import LONGFORM_IMPLEMENTATIONS  # noqa: E402
from brain_nexus.agents.central_brain.skills_policy import POLICY_IMPLEMENTATIONS  # noqa: E402
from brain_nexus.agents.central_brain.skills_portfolio import PORTFOLIO_IMPLEMENTATIONS  # noqa: E402
from brain_nexus.agents.central_brain.skills_prompt import PROMPT_IMPLEMENTATIONS  # noqa: E402
from brain_nexus.agents.central_brain.skills_recovery import RECOVERY_IMPLEMENTATIONS  # noqa: E402
from brain_nexus.agents.central_brain.skills_security import SECURITY_IMPLEMENTATIONS  # noqa: E402
from brain_nexus.agents.central_brain.skills_standard import STANDARD_IMPLEMENTATIONS, w06_variants  # noqa: E402
from brain_nexus.agents.central_brain.skills_schedule import SCHEDULE_IMPLEMENTATIONS  # noqa: E402
from brain_nexus.agents.central_brain.skills_thinktank import THINKTANK_IMPLEMENTATIONS  # noqa: E402
from brain_nexus.agents.central_brain.skills_onboarding import ONBOARDING_IMPLEMENTATIONS  # noqa: E402
from brain_nexus.agents.central_brain.skills_video import VIDEO_IMPLEMENTATIONS  # noqa: E402

IMPLEMENTATIONS: tuple[Implementation, ...] = (W12_IMPLEMENTATIONS + VIDEO_IMPLEMENTATIONS + PORTFOLIO_IMPLEMENTATIONS
                                               + SCHEDULE_IMPLEMENTATIONS + CREATIVE_IMPLEMENTATIONS
                                               + POLICY_IMPLEMENTATIONS + HANDOFF_IMPLEMENTATIONS
                                               + LONGFORM_IMPLEMENTATIONS + EVIDENCE_IMPLEMENTATIONS
                                               + PROMPT_IMPLEMENTATIONS + SECURITY_IMPLEMENTATIONS
                                               + FACTORY_IMPLEMENTATIONS + THINKTANK_IMPLEMENTATIONS
                                               + FACTCHECK_IMPLEMENTATIONS + COCKPIT_IMPLEMENTATIONS
                                               + ARTICLE_IMPLEMENTATIONS)
IMPLEMENTATIONS = IMPLEMENTATIONS + ONBOARDING_IMPLEMENTATIONS  # W01 universe and brand onboarding
IMPLEMENTATIONS = IMPLEMENTATIONS + RECOVERY_IMPLEMENTATIONS  # W24 (skills_recovery)
from brain_nexus.agents.central_brain.skills_usage import USAGE_IMPLEMENTATIONS  # noqa: E402
IMPLEMENTATIONS = IMPLEMENTATIONS + USAGE_IMPLEMENTATIONS  # W29 (skills_usage)
from brain_nexus.agents.central_brain.skills_credit import CREDIT_IMPLEMENTATIONS  # noqa: E402

IMPLEMENTATIONS = IMPLEMENTATIONS + CREDIT_IMPLEMENTATIONS  # W30 (skills_credit; synthetic test credits only)
IMPLEMENTATIONS += STANDARD_IMPLEMENTATIONS + w06_variants(W12_IMPLEMENTATIONS + CREATIVE_IMPLEMENTATIONS)  # W06
from brain_nexus.agents.central_brain.skills_analytics import W16_IMPLEMENTATIONS  # noqa: E402
IMPLEMENTATIONS = IMPLEMENTATIONS + W16_IMPLEMENTATIONS  # W16 metrics collection (skills_analytics)
from brain_nexus.agents.central_brain.skills_attribution import W17_IMPLEMENTATIONS  # noqa: E402
from brain_nexus.agents.central_brain.skills_optimization import W18_IMPLEMENTATIONS  # noqa: E402
IMPLEMENTATIONS = IMPLEMENTATIONS + W17_IMPLEMENTATIONS + W18_IMPLEMENTATIONS  # W17 attribution, W18 optimization
# Batch 4 lane E: W02 historical backfill and W03 live signal monitoring (skills_research)
from brain_nexus.agents.central_brain.skills_research import W02_IMPLEMENTATIONS, W03_IMPLEMENTATIONS  # noqa: E402
IMPLEMENTATIONS = IMPLEMENTATIONS + W02_IMPLEMENTATIONS + W03_IMPLEMENTATIONS
# Batch 5 lane E: W27 Guardian & business continuity and W28 asset & provider lifecycle (skills_guardian)
from brain_nexus.agents.central_brain.skills_guardian import W27_IMPLEMENTATIONS, W28_IMPLEMENTATIONS  # noqa: E402
IMPLEMENTATIONS = IMPLEMENTATIONS + W27_IMPLEMENTATIONS + W28_IMPLEMENTATIONS
SANDBOX_EXECUTION_POLICY: frozenset[tuple[str, str]] = frozenset(
    (i.role_id, i.capability_id) for i in IMPLEMENTATIONS)

__all__ = ["IMPLEMENTATIONS", "SANDBOX_EXECUTION_POLICY", "HandlerResult", "split_sentences"]
# Batch 4 lane D: W06 on YouTube -- W06 variants of the W09/W08 A15 C021, A15 C058 and A28 C027 handlers (unchanged),
# scoped to YouTube by the planner (PLATFORM_SCOPED_VARIANTS). No new (role, capability) pair.
from brain_nexus.agents.central_brain.w06_youtube import w06_youtube_variants  # noqa: E402

IMPLEMENTATIONS = IMPLEMENTATIONS + w06_youtube_variants(VIDEO_IMPLEMENTATIONS + LONGFORM_IMPLEMENTATIONS)
# Batch 6 lane C: research format variants (skills_b6c_research): A05 C003/C004 at W02 step 6, A06 C006 at W03 step 1
# and A11 C007 at W03 step 4. Same typed input/output as the default step capability; routed only for their format.
from brain_nexus.agents.central_brain.skills_b6c_research import B6C_RESEARCH_IMPLEMENTATIONS  # noqa: E402

IMPLEMENTATIONS = IMPLEMENTATIONS + B6C_RESEARCH_IMPLEMENTATIONS
SANDBOX_EXECUTION_POLICY = SANDBOX_EXECUTION_POLICY | frozenset(
    (i.role_id, i.capability_id) for i in B6C_RESEARCH_IMPLEMENTATIONS)
# Batch 6 lane C: editorial format variants (skills_b6c_editorial): A15 C020 opening hook at W12 step 2 (whatsapp),
# built from the W12 A15 C096 draft handler and models above; routed only for format "opening_hook".
from brain_nexus.agents.central_brain.skills_b6c_editorial import editorial_implementations  # noqa: E402

B6C_EDITORIAL_IMPLEMENTATIONS = editorial_implementations(DraftInput, DraftOutput, draft_copy)
IMPLEMENTATIONS = IMPLEMENTATIONS + B6C_EDITORIAL_IMPLEMENTATIONS
SANDBOX_EXECUTION_POLICY = SANDBOX_EXECUTION_POLICY | frozenset(
    (i.role_id, i.capability_id) for i in B6C_EDITORIAL_IMPLEMENTATIONS)
# Batch 6 lane C: A17 C078 glossary page brief (W11 step 1 format variant of C014, platform article only)
from brain_nexus.agents.central_brain.skills_b6c_editorial import B6C_GLOSSARY_IMPLEMENTATIONS  # noqa: E402

IMPLEMENTATIONS = IMPLEMENTATIONS + B6C_GLOSSARY_IMPLEMENTATIONS
SANDBOX_EXECUTION_POLICY = SANDBOX_EXECUTION_POLICY | frozenset(
    (i.role_id, i.capability_id) for i in B6C_GLOSSARY_IMPLEMENTATIONS)
# Batch 6 lane F: W31-W33 commercial (sandbox calculations, PENDING_OWNER inputs) and W34 certification preparation
# (skills_b6f_commercial). New (role, capability) pairs, so the sandbox execution policy is recomputed.
from brain_nexus.agents.central_brain.skills_b6f_commercial import B6F_COMMERCIAL_IMPLEMENTATIONS  # noqa: E402

IMPLEMENTATIONS = IMPLEMENTATIONS + B6F_COMMERCIAL_IMPLEMENTATIONS
SANDBOX_EXECUTION_POLICY = frozenset((i.role_id, i.capability_id) for i in IMPLEMENTATIONS)
# Batch 6 lane F: W13 organic SEO diagnostics and W15 audience journey & CTA (skills_b6f_journey; analysis and
# preparation only, website scope HOLD, W15 step 6 prepare-only). Adds W13/W15 variants of A41 O41, A29 C040 and
# A38 C127 (same pairs) and new pairs, so the sandbox execution policy is recomputed.
from brain_nexus.agents.central_brain.skills_b6f_journey import B6F_JOURNEY_IMPLEMENTATIONS  # noqa: E402

IMPLEMENTATIONS = IMPLEMENTATIONS + B6F_JOURNEY_IMPLEMENTATIONS
SANDBOX_EXECUTION_POLICY = frozenset((i.role_id, i.capability_id) for i in IMPLEMENTATIONS)
# Batch 6 lane D: creative and multimedia capabilities (skills_media_b6): A19 C028, A20 C025, A21 C029 / C032,
# A22 C063 (W08/W09[/W10]) and A43 C030 (W10/W26). Existing step routes are kept by the lane D pins in planner.py.
from brain_nexus.agents.central_brain.skills_media_b6 import MEDIA_B6_IMPLEMENTATIONS  # noqa: E402

IMPLEMENTATIONS = IMPLEMENTATIONS + MEDIA_B6_IMPLEMENTATIONS
SANDBOX_EXECUTION_POLICY = SANDBOX_EXECUTION_POLICY | frozenset(
    (i.role_id, i.capability_id) for i in MEDIA_B6_IMPLEMENTATIONS)
# Batch 7 lane D: Prompt Intelligence supporting reviews (skills_b7d_prompt_review): A49 O49 and A56..A60 O56..O60,
# declared for W21 only (roleMappings); they own no step and run only through the PROPOSED, default-OFF routing
# proposal RP-W21-DOMAIN-PROMPT-REVIEW (config/routing_proposals.py), never as plan steps.
from brain_nexus.agents.central_brain.skills_b7d_prompt_review import B7D_PROMPT_REVIEW_IMPLEMENTATIONS  # noqa: E402

IMPLEMENTATIONS = IMPLEMENTATIONS + B7D_PROMPT_REVIEW_IMPLEMENTATIONS
SANDBOX_EXECUTION_POLICY = SANDBOX_EXECUTION_POLICY | frozenset(
    (i.role_id, i.capability_id) for i in B7D_PROMPT_REVIEW_IMPLEMENTATIONS)
# Batch 7 lane D: A08 C009 unanswered-question mining (skills_b7d_research; W03 step 3 format variant of C008).
from brain_nexus.agents.central_brain.skills_b7d_research import B7D_RESEARCH_IMPLEMENTATIONS  # noqa: E402

IMPLEMENTATIONS = IMPLEMENTATIONS + B7D_RESEARCH_IMPLEMENTATIONS
SANDBOX_EXECUTION_POLICY = SANDBOX_EXECUTION_POLICY | frozenset(
    (i.role_id, i.capability_id) for i in B7D_RESEARCH_IMPLEMENTATIONS)
# Batch 7 lane D: A15 C057 description and references (skills_b7d_description; W08/W09 step 1, opt-in proposal).
from brain_nexus.agents.central_brain.skills_b7d_description import B7D_DESCRIPTION_IMPLEMENTATIONS  # noqa: E402

IMPLEMENTATIONS = IMPLEMENTATIONS + B7D_DESCRIPTION_IMPLEMENTATIONS
SANDBOX_EXECUTION_POLICY = SANDBOX_EXECUTION_POLICY | frozenset(
    (i.role_id, i.capability_id) for i in B7D_DESCRIPTION_IMPLEMENTATIONS)
# Batch 7 lane E: W25 launch gate & production readiness (skills_b7e_w25; preparation only: steps 1-5 assessments,
# step 6 a go/no-go REQUEST (T50 GO absent), step 7 canary plan BLOCKED (T51)). W25 variants of existing pairs.
from brain_nexus.agents.central_brain.skills_b7e_w25 import B7E_W25_IMPLEMENTATIONS  # noqa: E402

IMPLEMENTATIONS = IMPLEMENTATIONS + B7E_W25_IMPLEMENTATIONS
SANDBOX_EXECUTION_POLICY = SANDBOX_EXECUTION_POLICY | frozenset(
    (i.role_id, i.capability_id) for i in B7E_W25_IMPLEMENTATIONS)
# Batch 8 lane B: the model-assisted financial claim pipeline (claims_b8b) runs inside the existing claims/compliance
# steps W12 A43 C034, W09/W08 A22 C039 and W06 A16 C038 (claims_b8b_wiring: same pairs and handlers, findings can
# only tighten a decision; W11 keeps the unchanged A16 C038). No new (role, capability) pair.
from brain_nexus.agents.central_brain.claims_b8b_wiring import wire_claims_pipeline  # noqa: E402

IMPLEMENTATIONS = wire_claims_pipeline(IMPLEMENTATIONS)
# end Batch 8 lane B

# Batch 8 lane E: W13 SEO format variants (skills_b8e_seo: A23 C076, A24 C069 C071 C074, A25 C072 C073 C075) and W15
# journey format variants on YouTube/WhatsApp (skills_b8e_journey: A33 C059, A35 C060, A38 C062 C103). New pairs.
from brain_nexus.agents.central_brain.skills_b8e_journey import B8E_JOURNEY_IMPLEMENTATIONS  # noqa: E402
from brain_nexus.agents.central_brain.skills_b8e_seo import B8E_SEO_IMPLEMENTATIONS  # noqa: E402

IMPLEMENTATIONS = IMPLEMENTATIONS + B8E_SEO_IMPLEMENTATIONS + B8E_JOURNEY_IMPLEMENTATIONS
SANDBOX_EXECUTION_POLICY = SANDBOX_EXECUTION_POLICY | frozenset(
    (i.role_id, i.capability_id) for i in B8E_SEO_IMPLEMENTATIONS + B8E_JOURNEY_IMPLEMENTATIONS)

# Batch 9 lane 2: new pairs A16 C019 (W11 step 3 format ``claim_ledger``, skills_b9b_claims) and A33 C101 (W15 step 1
# format ``whatsapp_invite``, skills_b9b_journey; prepare-only, fail-closed). The W10 A43 C034 and W11 A16 C038 claims
# wiring lives in claims_b8b_wiring (same pairs).
from brain_nexus.agents.central_brain.skills_b9b_claims import B9B_CLAIMS_IMPLEMENTATIONS  # noqa: E402
from brain_nexus.agents.central_brain.skills_b9b_journey import B9B_JOURNEY_IMPLEMENTATIONS  # noqa: E402

IMPLEMENTATIONS = IMPLEMENTATIONS + B9B_CLAIMS_IMPLEMENTATIONS + B9B_JOURNEY_IMPLEMENTATIONS
SANDBOX_EXECUTION_POLICY = SANDBOX_EXECUTION_POLICY | frozenset(
    (i.role_id, i.capability_id) for i in B9B_CLAIMS_IMPLEMENTATIONS + B9B_JOURNEY_IMPLEMENTATIONS)
# end Batch 9 lane 2

# Final mission fm-1-capabilities: supporting-role capabilities A07 C010 (W02/W05), A30 C055 (W14), A31 C061 (W15) and
# C095 (W12/W15) (skills_fm1_supporting). They own no step: they run only through the PROPOSED, opt-in routing
# proposals RP-W05/W02-COMPETITOR-REFERENCES, RP-W14-TITLE-PACKAGING, RP-W12-CHANNEL-PROMISE, RP-W15-CHANNEL-PROFILE.
from brain_nexus.agents.central_brain.skills_fm1_supporting import FM1_SUPPORTING_IMPLEMENTATIONS  # noqa: E402

IMPLEMENTATIONS = IMPLEMENTATIONS + FM1_SUPPORTING_IMPLEMENTATIONS
SANDBOX_EXECUTION_POLICY = SANDBOX_EXECUTION_POLICY | frozenset(
    (i.role_id, i.capability_id) for i in FM1_SUPPORTING_IMPLEMENTATIONS)
# end Final mission fm-1-capabilities

# Mission 40 recovery S6B: W15/W17 format variants of existing pairs (skills_m40r_journey: A35 C044 at W15 step 3,
# A36 C125 / C126 at W15 step 5, A36 C122 at W17 step 1). Supersets of the pinned defaults; no new pair.
from brain_nexus.agents.central_brain.skills_m40r_journey import S6B_JOURNEY_IMPLEMENTATIONS  # noqa: E402

IMPLEMENTATIONS = IMPLEMENTATIONS + S6B_JOURNEY_IMPLEMENTATIONS
SANDBOX_EXECUTION_POLICY = SANDBOX_EXECUTION_POLICY | frozenset(
    (i.role_id, i.capability_id) for i in S6B_JOURNEY_IMPLEMENTATIONS)
# end Mission 40 recovery S6B

# Mission 40 recovery S6A: RC4 creative placements (skills_m40r_creative). Format variants of W08/W09/W10 steps
# (A18 C023 W08/W09, A20 C024 W08/W09, A22 C033 W08/W09 on the claims-wired C039 inspection, A19 C051 W08, A18 C022
# W10, A20 C056 W10, A22 C039 W10) and two media runs (A22 C063 W10, A43 C030 W12). No new (role, capability) pair:
# the execution policy and the 141 implemented capabilities are unchanged; only declared workflows grow.
from brain_nexus.agents.central_brain.skills_m40r_creative import s6a_implementations  # noqa: E402

S6A_CREATIVE_IMPLEMENTATIONS = s6a_implementations(IMPLEMENTATIONS)
IMPLEMENTATIONS = IMPLEMENTATIONS + S6A_CREATIVE_IMPLEMENTATIONS
SANDBOX_EXECUTION_POLICY = SANDBOX_EXECUTION_POLICY | frozenset(
    (i.role_id, i.capability_id) for i in S6A_CREATIVE_IMPLEMENTATIONS)
# end S6A

# Mission 41 S7: the remaining RC4 A28 / A38 placements (skills_m41_s7): A28 C036 at W08/W09 step 6, A28 C027 at W10
# step 5 / W11 step 6 / W12 step 3, A38 C048 at W13 step 6 / W17 step 3, A38 C127 at W16 step 3 / W18 step 1, A38 C062
# and C103 at W04 step 3, each a format variant of its step's default. No new (role, capability) pair: the execution
# policy and the 141 implemented capabilities are unchanged; only declared workflows grow.
from brain_nexus.agents.central_brain.skills_m41_s7 import s7_implementations  # noqa: E402

S7_IMPLEMENTATIONS = s7_implementations(AdaptInput, AdaptOutput, adapt_for_channel)
if not {(i.role_id, i.capability_id) for i in S7_IMPLEMENTATIONS} <= SANDBOX_EXECUTION_POLICY:  # never widen
    raise RuntimeError("S7 placements must reuse authorized pairs only")
IMPLEMENTATIONS = IMPLEMENTATIONS + S7_IMPLEMENTATIONS
# end Mission 41 S7

# Mission 45: A39 C128 (W18): the comparison of two calls to action by results on the client's own page
# (skills_m45_action_test). It runs from the comparison itself (memory.experiments), not as a step of the default plan.
from brain_nexus.agents.central_brain.skills_m45_action_test import M45_ACTION_TEST  # noqa: E402

IMPLEMENTATIONS = IMPLEMENTATIONS + M45_ACTION_TEST
SANDBOX_EXECUTION_POLICY = SANDBOX_EXECUTION_POLICY | frozenset((i.role_id, i.capability_id) for i in M45_ACTION_TEST)
