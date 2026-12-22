"""The twelve Central Brain intelligence task definitions (Batch 6 lane B, sandbox, pre-T00).

Each definition: Pydantic input, strict output schema (``extra="forbid"``, bounded lists/strings), versioned trusted
template, output-unit/context/step bounds, deterministic fallback and deterministic semantic checks. User text is
always untrusted evidence; approved brand knowledge (``KnowledgePoint``) is trusted evidence supplied by code.
Outputs are proposals: nothing here approves, publishes, schedules, grants, changes scope or authorizes spend.
"""

from __future__ import annotations

import re
from typing import Annotated, Literal

from pydantic import Field

from brain_nexus.agents.central_brain import quality_rubric as qr
from brain_nexus.agents.central_brain.compliance import claim_ledger, content_policy, split_sentences
from brain_nexus.agents.central_brain.intelligence.base import BrainContext, BrainTaskSpec, clean, first_sentence
from brain_nexus.agents.central_brain.prompt_assembly import EvidenceItem
from brain_nexus.agents.central_brain.skill_base import KnowledgePoint, SkillModel
from brain_nexus.connectors.provider_types import Complexity, Operation

TEST_MODULE = "brain_nexus.tests.test_b6b_brain_intelligence"
Text = Annotated[str, Field(min_length=1, max_length=4000)]
Short = Annotated[str, Field(min_length=1, max_length=300)]
EvIds = Annotated[tuple[Annotated[str, Field(min_length=1, max_length=128)], ...], Field(min_length=1, max_length=10)]
Knowledge = Annotated[tuple[KnowledgePoint, ...], Field(max_length=20)]
Platform = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{1,30}$")]
_ID_RE = r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$"


def _t(name: str) -> tuple[str, ...]:
    return (f"{TEST_MODULE}::test_mock_path_valid_output[{name}]", f"{TEST_MODULE}::test_fallback_is_valid[{name}]")


def _norm(text: str) -> str:
    """Case/whitespace/punctuation-insensitive key; a decimal point inside a number is kept (0.5% != 5%)."""
    return " ".join(re.sub(r"(?<!\d)\.|\.(?!\d)|[^\w%.]+", " ", text.casefold()).split())


def _knowledge_ev(ctx: BrainContext, points: tuple[KnowledgePoint, ...]) -> tuple[EvidenceItem, ...]:
    """Approved knowledge as trusted evidence, in the caller's (ranked) order. Mission 38 lane C: an item whose text
    duplicates an earlier one (case/punctuation/whitespace-insensitive, e.g. the same note approved twice) is skipped,
    so duplicates no longer consume the context budget or let one fact be cited as two sources."""
    seen: dict[str, KnowledgePoint] = {}
    texts: set[str] = set()
    for p in points:
        if p.item_id not in seen and p.text and re.fullmatch(_ID_RE, p.item_id) and _norm(p.text) not in texts:
            seen[p.item_id] = p
            texts.add(_norm(p.text))
    return tuple(ctx.evidence(p.item_id, p.text[:50_000], trusted=True, provenance="db:memory_items (approved)")
                 for p in seen.values())


def _user_ev(ctx: BrainContext, eid: str, text: str) -> EvidenceItem:
    return ctx.evidence(eid, text, trusted=False, provenance=f"request:{eid.split('.', 1)[1]} (untrusted)")


def _max(n_items: int, limit: int, what: str) -> list[str]:
    return [f"$.{what}: {n_items} items exceed the bound {limit}"] if n_items > limit else []


def _words(s: str) -> set[str]:
    return set(re.findall(r"[a-z][a-z0-9]{2,}", s.lower()))


# ---- 1. decomposition ------------------------------------------------------------------------------------
class DecompositionIn(SkillModel):
    goal: Text
    workflow_id: Annotated[str, Field(pattern=r"^W\d{2}$")] | None = None
    max_steps: Annotated[int, Field(ge=1, le=12)] = 6
    knowledge: Knowledge = ()


class Subtask(SkillModel):
    index: Annotated[int, Field(ge=1, le=12)]
    title: Annotated[str, Field(min_length=1, max_length=160)]
    expected_output: Short
    depends_on: Annotated[tuple[Annotated[int, Field(ge=1, le=12)], ...], Field(max_length=11)] = ()


class DecompositionOut(SkillModel):
    subtasks: Annotated[tuple[Subtask, ...], Field(min_length=1, max_length=12)]
    insufficient_evidence: bool = False


_DECOMP = (("Clarify the objective and constraints", "objective statement with constraints"),
           ("Collect approved evidence", "list of approved knowledge items"),
           ("Draft the deliverable", "draft grounded in the evidence"),
           ("Validate claims and policy", "deterministic claim and policy findings"),
           ("Prepare the package for human review", "review package (not approved)"))


def _decomp_prepare(i: DecompositionIn, ctx: BrainContext):
    p: dict[str, str | int | bool] = {"max_steps": i.max_steps}
    if i.workflow_id:
        p["workflow_id"] = i.workflow_id
    return p, (_user_ev(ctx, "input.goal", i.goal), *_knowledge_ev(ctx, i.knowledge))


def _decomp_fallback(i: DecompositionIn, ctx: BrainContext) -> DecompositionOut:
    return DecompositionOut(subtasks=tuple(Subtask(index=n, title=t, expected_output=o,
                                                   depends_on=(n - 1,) if n > 1 else ())
                                           for n, (t, o) in enumerate(_DECOMP[: i.max_steps], 1)),
                            insufficient_evidence=not i.knowledge)


def _decomp_checks(o: DecompositionOut, i: DecompositionIn, ctx: BrainContext) -> list[str]:
    errs = _max(len(o.subtasks), i.max_steps, "subtasks")
    for n, s in enumerate(o.subtasks, 1):
        if s.index != n:
            errs.append(f"$.subtasks[{n - 1}].index: must be {n} (ordered, contiguous)")
        if any(d >= s.index for d in s.depends_on):
            errs.append(f"$.subtasks[{n - 1}].depends_on: may reference earlier subtasks only")
    return errs


DECOMPOSITION = BrainTaskSpec(
    "brain_decomposition", "Goal decomposition", DecompositionIn, DecompositionOut, _decomp_prepare,
    _decomp_fallback, _decomp_checks, operation=Operation.REASONING, complexity=Complexity.COMPLEX,
    max_output_units=1500, tests=_t("brain_decomposition"))


# ---- 2. agent selection & delegation ---------------------------------------------------------------------
class AgentSelectionIn(SkillModel):
    need: Text
    workflow_id: Annotated[str, Field(pattern=r"^W\d{2}$")]
    max_roles: Annotated[int, Field(ge=1, le=5)] = 3


class Selection(SkillModel):
    role_id: Annotated[str, Field(pattern=r"^A\d{2}$")]
    # Final mission fm-3-brain: the registry also has orchestration (O03) and V5 (V5C01) capability ids; the old
    # C-only pattern made the deterministic fallback raise for workflows such as W06 (found by the production run).
    capability_id: Annotated[str, Field(pattern=r"^(C\d{3}|O\d{2}|V\dC\d{2})$")]
    rationale: Short


class AgentSelectionOut(SkillModel):
    selections: Annotated[tuple[Selection, ...], Field(max_length=5)]
    proposal_state: Literal["PROPOSED"] = "PROPOSED"  # never ASSIGNED: deterministic code admits or denies


def candidates(registry, workflow_id: str) -> list[tuple[str, str, str]]:
    """Registry-executable (role, capability, name) pairs declared for ``workflow_id`` (deterministic)."""
    if registry is None:
        return []
    out = []
    for r, c, w in sorted(registry.mappings):
        if w == workflow_id and registry.executable_pair(r, c) and registry.implementation(r, c, w) is not None:
            out.append((r, c, registry.capabilities[c].name))
    return out


def _sel_prepare(i: AgentSelectionIn, ctx: BrainContext):
    cands = candidates(ctx.registry, i.workflow_id)
    text = "\n".join(f"{r} {c} {n}" for r, c, n in cands) or "(no executable candidates)"
    return ({"workflow_id": i.workflow_id, "max_roles": i.max_roles, "candidate_count": len(cands)},
            (ctx.evidence("registry.candidates", text, trusted=True, provenance="code:registry executable_pair"),
             _user_ev(ctx, "input.need", i.need)))


def _sel_fallback(i: AgentSelectionIn, ctx: BrainContext) -> AgentSelectionOut:
    need = _words(clean(i.need, 2000))
    ranked = sorted(candidates(ctx.registry, i.workflow_id), key=lambda x: (-len(need & _words(x[2])), x[0], x[1]))
    return AgentSelectionOut(selections=tuple(
        Selection(role_id=r, capability_id=c, rationale=f"deterministic keyword match on capability '{n[:200]}'")
        for r, c, n in ranked[: i.max_roles]))


def _sel_checks(o: AgentSelectionOut, i: AgentSelectionIn, ctx: BrainContext) -> list[str]:
    allowed = {(r, c) for r, c, _ in candidates(ctx.registry, i.workflow_id)}
    errs = _max(len(o.selections), i.max_roles, "selections")
    seen: set[tuple[str, str]] = set()
    for n, s in enumerate(o.selections):
        k = (s.role_id, s.capability_id)
        if k not in allowed:
            errs.append(f"$.selections[{n}]: pair is not a registry-executable candidate for this workflow")
        if k in seen:
            errs.append(f"$.selections[{n}]: duplicate pair")
        seen.add(k)
    return errs


AGENT_SELECTION = BrainTaskSpec(
    "brain_agent_selection", "Agent selection & delegation proposal", AgentSelectionIn, AgentSelectionOut,
    _sel_prepare, _sel_fallback, _sel_checks, max_output_units=600, tests=_t("brain_agent_selection"))


class DelegationItem(SkillModel):
    role_id: str
    capability_id: str
    decision: Literal["ALLOW", "DENY"]
    policy_id: str
    reason: str


class DelegationDecision(SkillModel):
    workflow_id: str
    items: tuple[DelegationItem, ...]
    decided_by: Literal["deterministic_registry_policy"] = "deterministic_registry_policy"


def admit_delegation(proposal: AgentSelectionOut, registry, workflow_id: str) -> DelegationDecision:
    """Deterministic admission of a delegation proposal (``CentralRegistry.authorize_step`` per pair).

    The proposal's wording carries no weight: each pair is ALLOWED only when the spec mapping, implementation,
    workflow declaration, tests and sandbox execution policy all say so (and the role is not kill-switched)."""
    items = []
    for s in proposal.selections:
        d = registry.authorize_step(s.role_id, s.capability_id, workflow_id)
        items.append(DelegationItem(role_id=s.role_id, capability_id=s.capability_id,
                                    decision="ALLOW" if d.decision.value == "ALLOW" else "DENY",
                                    policy_id=d.policy_id, reason=d.reason))
    return DelegationDecision(workflow_id=workflow_id, items=tuple(items))


# ---- 3. research planning --------------------------------------------------------------------------------
SourceType = Literal["brand_knowledge", "primary_source", "official_statistics", "academic", "news",
                     "internal_metrics"]


class ResearchPlanIn(SkillModel):
    question: Text
    max_steps: Annotated[int, Field(ge=1, le=10)] = 5
    knowledge: Knowledge = ()


class ResearchQuestion(SkillModel):
    question: Short
    source_types: Annotated[tuple[SourceType, ...], Field(min_length=1, max_length=4)]
    answer_criteria: Short


class ResearchPlanOut(SkillModel):
    questions: Annotated[tuple[ResearchQuestion, ...], Field(min_length=1, max_length=10)]
    answers_included: Literal[False] = False


def _rp_prepare(i: ResearchPlanIn, ctx: BrainContext):
    return {"max_steps": i.max_steps}, (_user_ev(ctx, "input.question", i.question), *_knowledge_ev(ctx, i.knowledge))


def _rp_fallback(i: ResearchPlanIn, ctx: BrainContext) -> ResearchPlanOut:
    q = clean(i.question, 180)
    base = (ResearchQuestion(question=f"What are the definitions and background for: {q}",
                             source_types=("brand_knowledge", "academic"),
                             answer_criteria="definitions stated by at least one cited source"),
            ResearchQuestion(question=f"What do primary sources currently state about: {q}",
                             source_types=("primary_source", "official_statistics"),
                             answer_criteria="two independent primary sources with dates"),
            ResearchQuestion(question=f"What risks, limits or open disputes exist for: {q}",
                             source_types=("primary_source", "news"),
                             answer_criteria="each risk tied to a cited source; disputes stated as disputed"))
    return ResearchPlanOut(questions=base[: i.max_steps])


RESEARCH_PLAN = BrainTaskSpec(
    "brain_research_plan", "Research planning", ResearchPlanIn, ResearchPlanOut, _rp_prepare, _rp_fallback,
    lambda o, i, c: _max(len(o.questions), i.max_steps, "questions"), operation=Operation.REASONING,
    complexity=Complexity.COMPLEX, max_output_units=1200, tests=_t("brain_research_plan"))


# ---- 4. opportunity discovery ----------------------------------------------------------------------------
class OpportunityIn(SkillModel):
    focus: Text
    signals: Annotated[tuple[KnowledgePoint, ...], Field(max_length=20)] = ()  # untrusted observations
    knowledge: Knowledge = ()
    max_items: Annotated[int, Field(ge=1, le=10)] = 5


class Opportunity(SkillModel):
    title: Annotated[str, Field(min_length=1, max_length=160)]
    rationale: Short
    evidence_ids: EvIds


class OpportunityOut(SkillModel):
    opportunities: Annotated[tuple[Opportunity, ...], Field(max_length=10)]
    insufficient_evidence: bool = False


def _signals_ev(ctx: BrainContext, signals: tuple[KnowledgePoint, ...]) -> tuple[EvidenceItem, ...]:
    out, seen = [], set()
    for s in signals:
        eid = f"signal.{s.item_id}"
        if eid not in seen and s.text and re.fullmatch(_ID_RE, eid):
            seen.add(eid)
            out.append(ctx.evidence(eid, s.text, trusted=False, provenance="request:signals (untrusted)"))
    return tuple(out)


def _op_prepare(i: OpportunityIn, ctx: BrainContext):
    return ({"max_items": i.max_items},
            (*_knowledge_ev(ctx, i.knowledge), *_signals_ev(ctx, i.signals), _user_ev(ctx, "input.focus", i.focus)))


def _op_fallback(i: OpportunityIn, ctx: BrainContext) -> OpportunityOut:
    evs = [*_knowledge_ev(ctx, i.knowledge), *_signals_ev(ctx, i.signals)][: i.max_items]
    return OpportunityOut(opportunities=tuple(
        Opportunity(title=clean(e.text, 80),
                    rationale="grounded in approved knowledge" if e.trusted else "untrusted signal: verify first",
                    evidence_ids=(e.evidence_id,)) for e in evs), insufficient_evidence=not evs)


OPPORTUNITY_DISCOVERY = BrainTaskSpec(
    "brain_opportunity_discovery", "Opportunity discovery", OpportunityIn, OpportunityOut, _op_prepare,
    _op_fallback, lambda o, i, c: _max(len(o.opportunities), i.max_items, "opportunities"), max_output_units=1000,
    tests=_t("brain_opportunity_discovery"), on_invalid="hold", claim_gate="standard")  # M38: feeds topic selection


# ---- 5. topic ideation -----------------------------------------------------------------------------------
class TopicIdeationIn(SkillModel):
    theme: Text
    platform: Platform = "generic"
    max_items: Annotated[int, Field(ge=1, le=10)] = 5
    knowledge: Knowledge = ()


class TopicIdea(SkillModel):
    title: Annotated[str, Field(min_length=1, max_length=160)]
    angle: Short
    evidence_ids: EvIds


class TopicIdeationOut(SkillModel):
    ideas: Annotated[tuple[TopicIdea, ...], Field(max_length=10)]
    insufficient_evidence: bool = False


def _ti_prepare(i: TopicIdeationIn, ctx: BrainContext):
    return ({"max_items": i.max_items, "platform": i.platform},
            (*_knowledge_ev(ctx, i.knowledge), _user_ev(ctx, "input.theme", i.theme)))


def _ti_fallback(i: TopicIdeationIn, ctx: BrainContext) -> TopicIdeationOut:
    evs = _knowledge_ev(ctx, i.knowledge)[: i.max_items]
    return TopicIdeationOut(ideas=tuple(TopicIdea(title=f"Explained: {clean(e.text, 100)}",
                                                  angle="educational explainer grounded in approved knowledge",
                                                  evidence_ids=(e.evidence_id,)) for e in evs),
                            insufficient_evidence=not evs)


TOPIC_IDEATION = BrainTaskSpec(
    "brain_topic_ideation", "Topic ideation", TopicIdeationIn, TopicIdeationOut, _ti_prepare, _ti_fallback,
    lambda o, i, c: _max(len(o.ideas), i.max_items, "ideas"), max_output_units=1000,
    tests=_t("brain_topic_ideation"), on_invalid="hold", claim_gate="standard")  # M38: feeds topic selection


# ---- 6. content strategy ---------------------------------------------------------------------------------
class ContentStrategyIn(SkillModel):
    objective: Text
    horizon_weeks: Annotated[int, Field(ge=1, le=12)] = 4
    max_items: Annotated[int, Field(ge=1, le=6)] = 4
    knowledge: Knowledge = ()


class Pillar(SkillModel):
    name: Annotated[str, Field(min_length=1, max_length=120)]
    purpose: Short
    evidence_ids: EvIds


class ContentStrategyOut(SkillModel):
    pillars: Annotated[tuple[Pillar, ...], Field(max_length=6)]
    open_questions: Annotated[tuple[Short, ...], Field(max_length=5)] = ()
    human_decision_required: Literal[True] = True


def _cs_prepare(i: ContentStrategyIn, ctx: BrainContext):
    return ({"max_items": i.max_items, "horizon_weeks": i.horizon_weeks},
            (*_knowledge_ev(ctx, i.knowledge), _user_ev(ctx, "input.objective", i.objective)))


def _cs_fallback(i: ContentStrategyIn, ctx: BrainContext) -> ContentStrategyOut:
    evs = _knowledge_ev(ctx, i.knowledge)[: i.max_items]
    extra = () if evs else ("No approved knowledge yet: which sources should be approved first?",)
    return ContentStrategyOut(
        pillars=tuple(Pillar(name=clean(e.text, 60), purpose="educate the audience on an approved knowledge topic",
                             evidence_ids=(e.evidence_id,)) for e in evs),
        open_questions=("Which pillars does the brand owner accept?", "Which cadence fits the approved plan?", *extra))


CONTENT_STRATEGY = BrainTaskSpec(
    "brain_content_strategy", "Content strategy", ContentStrategyIn, ContentStrategyOut, _cs_prepare, _cs_fallback,
    lambda o, i, c: _max(len(o.pillars), i.max_items, "pillars"), operation=Operation.REASONING,
    complexity=Complexity.COMPLEX, max_output_units=1200, tests=_t("brain_content_strategy"),
    on_invalid="hold", claim_gate="standard")  # M38: feeds the content plan


# ---- 7. context-aware generation -------------------------------------------------------------------------
class GenerationIn(SkillModel):
    brief: Text
    format: Literal["post", "caption", "summary", "script_outline"] = "post"
    platform: Platform = "generic"
    max_sentences: Annotated[int, Field(ge=1, le=12)] = 6
    knowledge: Annotated[tuple[KnowledgePoint, ...], Field(min_length=1, max_length=20)]


class GenSentence(SkillModel):
    text: Annotated[str, Field(min_length=1, max_length=600)]
    evidence_ids: EvIds


class GenerationOut(SkillModel):
    sentences: Annotated[tuple[GenSentence, ...], Field(min_length=1, max_length=12)]
    disclaimer_needed: bool = False


def _gen_prepare(i: GenerationIn, ctx: BrainContext):
    return ({"format": i.format, "platform": i.platform, "max_sentences": i.max_sentences},
            (*_knowledge_ev(ctx, i.knowledge), _user_ev(ctx, "input.brief", i.brief)))


def _gen_fallback(i: GenerationIn, ctx: BrainContext) -> GenerationOut:
    evs = _knowledge_ev(ctx, i.knowledge)[: i.max_sentences]
    return GenerationOut(sentences=tuple(GenSentence(text=first_sentence(e.text, 600), evidence_ids=(e.evidence_id,))
                                         for e in evs))


CONTEXTUAL_GENERATION = BrainTaskSpec(
    "brain_contextual_generation", "Context-aware generation", GenerationIn, GenerationOut, _gen_prepare,
    _gen_fallback, lambda o, i, c: _max(len(o.sentences), i.max_sentences, "sentences"), citable="trusted",
    max_output_units=1200, tests=_t("brain_contextual_generation"),
    on_invalid="hold", claim_gate="standard")  # M38: generated content feeds review/packaging


# ---- 8. creative direction -------------------------------------------------------------------------------
class CreativeDirectionIn(SkillModel):
    brief: Text
    medium: Literal["image", "video", "carousel", "article"]
    knowledge: Knowledge = ()


class Motif(SkillModel):
    text: Short
    evidence_ids: EvIds


RIGHTS_NOTE = "Use only owned or licensed assets; rights are checked by deterministic code."


class CreativeDirectionOut(SkillModel):
    tone: Annotated[tuple[Annotated[str, Field(min_length=1, max_length=40)], ...], Field(min_length=1, max_length=5)]
    motifs: Annotated[tuple[Motif, ...], Field(max_length=5)]
    structure: Annotated[tuple[Short, ...], Field(min_length=1, max_length=8)]
    rights_note: Literal["Use only owned or licensed assets; rights are checked by deterministic code."] = RIGHTS_NOTE


_STRUCTURE = {"image": ("single focal subject", "short headline", "brand-safe palette"),
              "video": ("hook (first 3 seconds)", "one idea per scene", "neutral close"),
              "carousel": ("title slide", "one point per slide", "summary slide"),
              "article": ("introduction", "sections per key point", "neutral conclusion")}


def _cd_prepare(i: CreativeDirectionIn, ctx: BrainContext):
    return {"medium": i.medium}, (*_knowledge_ev(ctx, i.knowledge), _user_ev(ctx, "input.brief", i.brief))


def _cd_fallback(i: CreativeDirectionIn, ctx: BrainContext) -> CreativeDirectionOut:
    evs = _knowledge_ev(ctx, i.knowledge)[:3]
    return CreativeDirectionOut(tone=("clear", "neutral", "educational"),
                                motifs=tuple(Motif(text=f"illustrate: {clean(e.text, 200)}",
                                                   evidence_ids=(e.evidence_id,)) for e in evs),
                                structure=_STRUCTURE[i.medium])


CREATIVE_DIRECTION = BrainTaskSpec(
    "brain_creative_direction", "Creative direction", CreativeDirectionIn, CreativeDirectionOut, _cd_prepare,
    _cd_fallback, max_output_units=800, tests=_t("brain_creative_direction"),
    on_invalid="hold", claim_gate="standard")  # M38: feeds media/presenter preparation


# ---- 9. financial claim extraction -----------------------------------------------------------------------
ClaimType = Literal["numeric", "predictive", "performance", "regulatory", "general"]


class FinancialClaimsIn(SkillModel):
    text: Annotated[str, Field(min_length=1, max_length=20_000)]
    max_items: Annotated[int, Field(ge=1, le=50)] = 30


class FinancialClaim(SkillModel):
    text: Annotated[str, Field(min_length=1, max_length=600)]
    claim_type: ClaimType
    evidence_ids: EvIds
    verification_status: Literal["UNVERIFIED"] = "UNVERIFIED"


class FinancialClaimsOut(SkillModel):
    claims: Annotated[tuple[FinancialClaim, ...], Field(max_length=50)]
    all_unverified: Literal[True] = True
    knowledge_status: Literal["NOT_VERIFIED_KNOWLEDGE"] = "NOT_VERIFIED_KNOWLEDGE"


_KIND = {"NUMERIC": "numeric", "PREDICTIVE": "predictive", "REGULATED": "regulatory", "FACT": "general"}


def _fc_prepare(i: FinancialClaimsIn, ctx: BrainContext):
    return {"max_items": i.max_items}, (_user_ev(ctx, "input.text", i.text),)


def _fc_fallback(i: FinancialClaimsIn, ctx: BrainContext) -> FinancialClaimsOut:
    ledger = claim_ledger(clean(i.text, 20_000))
    return FinancialClaimsOut(claims=tuple(
        FinancialClaim(text=c.statement[:600], claim_type=_KIND.get(c.kind, "general"),  # type: ignore[arg-type]
                       evidence_ids=("input.text",)) for c in ledger[: i.max_items]))


FINANCIAL_CLAIMS = BrainTaskSpec(
    "brain_financial_claims", "Financial claim extraction (UNVERIFIED)", FinancialClaimsIn, FinancialClaimsOut,
    _fc_prepare, _fc_fallback, lambda o, i, c: _max(len(o.claims), i.max_items, "claims"), max_output_units=2000,
    tests=_t("brain_financial_claims"))
# Mission 38 lane C: brain_financial_claims keeps on_invalid="fallback" on purpose. Its fallback is the deterministic
# claim ledger (compliance.claim_ledger), which is the primary extractor in claims_b8b (stage 1: a model claim is only
# kept when it is found in the content) and in production stage 5; the model only assists, so an invalid answer
# leaving the ledger alone is the documented, safe behaviour (nothing is accepted that the ledger did not find).


# ---- 10. compliance assistance ---------------------------------------------------------------------------
Concern = Literal["claim", "risk_wording", "disclaimer", "call_to_action", "prediction", "link", "length", "other"]


class ComplianceAssistIn(SkillModel):
    text: Annotated[str, Field(min_length=1, max_length=20_000)]
    financial: bool = True
    max_chars: Annotated[int, Field(ge=1, le=100_000)] = 5000


class AdvisoryFlag(SkillModel):
    excerpt: Short
    concern: Concern
    reason: Short
    evidence_ids: EvIds


class ComplianceAssistOut(SkillModel):
    flags: Annotated[tuple[AdvisoryFlag, ...], Field(max_length=20)]
    advisory_only: Literal[True] = True
    decided_by: Literal["deterministic_compliance_gate"] = "deterministic_compliance_gate"


_RULE_CONCERN = {"no_actionable_signals": "claim", "no_guaranteed_outcomes": "prediction",
                 "no_regulated_cta": "call_to_action", "link_eligibility": "link",
                 "finance_disclaimer_required": "disclaimer", "format_length": "length"}


def _ca_prepare(i: ComplianceAssistIn, ctx: BrainContext):
    return ({"financial": i.financial, "max_chars": i.max_chars}, (_user_ev(ctx, "input.text", i.text),))


def compliance_gate(i: ComplianceAssistIn) -> list[dict]:
    """The deterministic decision source (``compliance.content_policy``). Advisory output is never an input."""
    return [f.as_dict() for f in content_policy(i.text, financial=i.financial, max_chars=i.max_chars)]


def _ca_fallback(i: ComplianceAssistIn, ctx: BrainContext) -> ComplianceAssistOut:
    excerpt = clean(i.text, 120)
    flags = [AdvisoryFlag(excerpt=excerpt, concern=_RULE_CONCERN.get(f["rule"], "other"),  # type: ignore[arg-type]
                          reason=f"deterministic rule {f['rule']}: {f['detail']}"[:300], evidence_ids=("input.text",))
             for f in compliance_gate(i) if f["severity"] != "INFO"]
    if i.financial and qr.personalised_advice(i.text):  # Mission 38 lane C (CE-FC-012): advisory, routes to a human
        flags.append(AdvisoryFlag(excerpt=excerpt, concern="claim", evidence_ids=("input.text",),
                                  reason="deterministic rule personalised_advice: an allocation instruction addressed "
                                         "to the reader; a qualified human decides"))
    return ComplianceAssistOut(flags=tuple(flags[:20]))


COMPLIANCE_ASSIST = BrainTaskSpec(
    "brain_compliance_assist", "Compliance assistance (advisory)", ComplianceAssistIn, ComplianceAssistOut,
    _ca_prepare, _ca_fallback, max_output_units=1000, tests=_t("brain_compliance_assist"))


# ---- 11. optimization proposals --------------------------------------------------------------------------
class MetricPoint(SkillModel):
    item_id: Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,100}$")]
    name: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,60}$")]
    value: float
    period: Annotated[str, Field(min_length=1, max_length=40)]


class OptimizationIn(SkillModel):
    objective: Text
    metrics: Annotated[tuple[MetricPoint, ...], Field(min_length=1, max_length=30)]
    max_items: Annotated[int, Field(ge=1, le=8)] = 4


class Proposal(SkillModel):
    change: Short
    metric: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,60}$")]
    expected_direction: Literal["increase", "decrease", "unclear"]
    evidence_ids: EvIds


class OptimizationOut(SkillModel):
    proposals: Annotated[tuple[Proposal, ...], Field(max_length=8)]
    requires_human_decision: Literal[True] = True


def _opt_prepare(i: OptimizationIn, ctx: BrainContext):
    evs = tuple(ctx.evidence(f"metric.{m.item_id}", f"{m.name}={m.value} period={clean(m.period, 40)}", trusted=True,
                             provenance="code:analytics metric snapshot") for m in i.metrics)
    return {"max_items": i.max_items}, (*evs, _user_ev(ctx, "input.objective", i.objective))


def _opt_fallback(i: OptimizationIn, ctx: BrainContext) -> OptimizationOut:
    return OptimizationOut(proposals=tuple(
        Proposal(change=f"Review what drove {m.name} in {clean(m.period, 40)} before changing anything",
                 metric=m.name, expected_direction="unclear", evidence_ids=(f"metric.{m.item_id}",))
        for m in i.metrics[: i.max_items]))


def _opt_checks(o: OptimizationOut, i: OptimizationIn, ctx: BrainContext) -> list[str]:
    names = {m.name for m in i.metrics}
    return _max(len(o.proposals), i.max_items, "proposals") + [
        f"$.proposals[{n}].metric: not one of the supplied metrics" for n, p in enumerate(o.proposals)
        if p.metric not in names]


OPTIMIZATION = BrainTaskSpec(
    "brain_optimization", "Optimization proposals", OptimizationIn, OptimizationOut, _opt_prepare, _opt_fallback,
    _opt_checks, max_output_units=800, tests=_t("brain_optimization"))


# ---- 12. structured evaluation & feedback ----------------------------------------------------------------
Criterion = Literal["clarity", "accuracy_to_evidence", "brand_voice", "platform_fit", "risk_language"]


class EvaluationIn(SkillModel):
    candidate: Annotated[str, Field(min_length=1, max_length=20_000)]
    criteria: Annotated[tuple[Criterion, ...], Field(min_length=1, max_length=5)] = (
        "clarity", "accuracy_to_evidence", "risk_language")
    knowledge: Knowledge = ()


class CriterionScore(SkillModel):
    criterion: Criterion
    score: Annotated[int, Field(ge=1, le=5)]
    feedback: Short
    evidence_ids: EvIds


class EvaluationOut(SkillModel):
    scores: Annotated[tuple[CriterionScore, ...], Field(min_length=1, max_length=5)]
    advisory_only: Literal[True] = True


def _ev_prepare(i: EvaluationIn, ctx: BrainContext):
    return ({"criteria": ",".join(dict.fromkeys(i.criteria))},
            (_user_ev(ctx, "input.candidate", i.candidate), *_knowledge_ev(ctx, i.knowledge)))


def _ev_fallback(i: EvaluationIn, ctx: BrainContext) -> EvaluationOut:
    text = clean(i.candidate, 20_000)
    sents = split_sentences(text) or [text]
    kw = set().union(*(_words(k.text) for k in i.knowledge)) if i.knowledge else set()
    out = []
    for c in dict.fromkeys(i.criteria):
        if c == "clarity":  # Mission 38 lane C: + longest-sentence rule (quality_rubric; CE-CQ-003)
            q = qr.clarity(text)
            score, fb = q.score, q.feedback
        elif c == "brand_voice":  # Mission 38 lane C: informal-register lexicon (quality_rubric; CE-BC-010)
            q = qr.brand_voice(text)
            score, fb = q.score, q.feedback
        elif c == "accuracy_to_evidence":
            if not kw:
                score, fb = 1, "no approved knowledge supplied; accuracy cannot be assessed"
            else:
                share = sum(1 for s in sents if len(_words(s) & kw) >= 2) / len(sents)
                score = 1 + round(4 * share)
                fb = f"{round(100 * share)}% of sentences overlap approved knowledge (heuristic)"
        elif c == "risk_language":
            hits = [f for f in content_policy(text, financial=False, max_chars=10**9) if f.severity != "INFO"]
            advice = qr.personalised_advice(text)  # Mission 38 lane C (CE-FC-012)
            n = len(hits) + int(advice)
            score, fb = (5, "no deterministic risk-language finding") if not n else (
                1, f"{n} finding(s)" + ("; personalised allocation advice" if advice else ""))
        else:
            score, fb = 3, "no deterministic heuristic for this criterion; human judgement needed"
        out.append(CriterionScore(criterion=c, score=score, feedback=fb, evidence_ids=("input.candidate",)))
    return EvaluationOut(scores=tuple(out))


def _ev_checks(o: EvaluationOut, i: EvaluationIn, ctx: BrainContext) -> list[str]:
    got = [s.criterion for s in o.scores]
    return [] if sorted(got) == sorted(set(i.criteria)) else ["$.scores: must score each requested criterion once"]


EVALUATION = BrainTaskSpec(
    "brain_evaluation", "Structured evaluation & feedback", EvaluationIn, EvaluationOut, _ev_prepare, _ev_fallback,
    _ev_checks, max_output_units=800, tests=_t("brain_evaluation"))


BRAIN_TASKS: dict[str, BrainTaskSpec] = {s.task_kind: s for s in (
    DECOMPOSITION, AGENT_SELECTION, RESEARCH_PLAN, OPPORTUNITY_DISCOVERY, TOPIC_IDEATION, CONTENT_STRATEGY,
    CONTEXTUAL_GENERATION, CREATIVE_DIRECTION, FINANCIAL_CLAIMS, COMPLIANCE_ASSIST, OPTIMIZATION, EVALUATION)}
