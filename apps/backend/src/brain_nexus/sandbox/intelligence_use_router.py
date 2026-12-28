"""How stored knowledge is used, how instructions change and what is learned from people (Mission 45, addendum 13, 14, 17, 18, 21, 22).

* ``GET  /agents/knowledge``                     every agent role: what it has to know, what is stored, when it last got it
* ``GET  /executions/{id}/contexts``             the Context Passports of one run
* ``GET  /learning/insights``                    what people said about pieces, and what could be learned from it
* ``POST /learning/insights/propose``            a person turns an insight into a learning proposal (the Learning Center decides)
* ``POST /learning/insights/set-aside``          a person sets it aside, or takes it up again
* ``GET/POST /prompts/drafts``                   drafts of an instruction; each save is a new revision
* ``POST /prompts/drafts/{id}/test|send|set-aside``   test without a paid call, hand to approval, set aside
* ``GET  /prompts/specialists``                  who looks after which instruction, how much each was asked, and the answers
* ``POST /prompts/versions/{id}/specialist``     ask about one version: the fitting specialist is chosen, advice only
* ``GET  /prompts/versions/compare``             the finished pieces of each version, side by side

Internal people only: a client's own accounts never see how the agents are instructed. Rules live in
``agents.central_brain.context_views``, ``agents.central_brain.prompt_studio`` and ``memory.feedback_learning``.
"""

from __future__ import annotations

import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, Header, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from brain_nexus.agents.central_brain import prompt_specialists, supporting_requests
from brain_nexus.agents.central_brain.role_context import sha
from brain_nexus.core import role_evaluations
from brain_nexus.core.authz import AuthError, Principal, is_client
from brain_nexus.core.client_read import client_scope, for_client, is_reader
from brain_nexus.core.clients import PLATFORM_ADMIN_ROLE, ClientError, is_platform_admin
from brain_nexus.sandbox.category_router import STANDARD_ERRORS, LearningProposalOut
from brain_nexus.sandbox.prompt_router import WRITE_ROLES
from brain_nexus.sandbox.service import SandboxError, whole_brand
from brain_nexus.workflows.automation.store import AUTHOR_ROLES

Section = Literal["task_guidance", "output_format", "examples", "tone"]
Brand = Field(min_length=1, max_length=128)
Now = Literal["in_use", "withdrawn", "expired", "replaced", "unknown"]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---- agents and their knowledge -----------------------------------------------------------------------------------------------
class AgentNeed(BaseModel):
    source: str
    label: str
    stored: bool
    count: int | None = None


class AgentKnowledge(BaseModel):
    role_id: str
    name: str
    department: str
    why: str
    needs: list[AgentNeed]
    last_at: str | None = None
    times: int
    with_knowledge: int = Field(description="how many of its tasks really got at least one entry")


class AgentKnowledgeList(BaseModel):
    brand_id: str
    items: list[AgentKnowledge]


class PassportEntry(BaseModel):
    ref: str
    level: Literal["shared", "client", "brand"]
    title: str | None = Field(default=None, description="null for an entry of the shared level: it may come from elsewhere")
    node_path: str | None = None
    version: int | None = None
    freshness: str | None = None
    age_days: int | None = None
    trust: str | None = None
    why: str | None = Field(default=None, description="why the retrieval found it")
    expires_at: str | None = None
    approved: bool
    synthetic: bool
    use: Literal["named", "given", "found"] = Field(description="named: the output cites it; given: it was in the request; found: it was not used")
    now: Now
    now_text: str


class PassportOwn(BaseModel):
    title: str | None = None
    now: Now
    now_text: str


class PassportSignal(BaseModel):
    ref: str
    kind: str
    synthetic: bool
    use: str


class PassportLearning(BaseModel):
    ref: str
    version: int | None = None
    synthetic: bool


class PassportResult(BaseModel):
    topic: str
    metrics: dict[str, float]


class PassportPlan(BaseModel):
    ref: str
    kind: Literal["event", "word", "season"]
    title: str
    says: str
    source: str
    approved_by: str
    use: Literal["given", "found"]


class PassportAccess(BaseModel):
    grants: int
    niches: list[str]


class PassportExamples(BaseModel):
    sha256: str
    use: Literal["given", "rules", "withheld"] = Field(description="given: a model read them; rules: the step works by written rules; withheld: a person said one is not right")
    same_wording: bool
    good: str | None = Field(description="what was handed over in the good example; null when the wording changed since")
    bad: str | None


class PassportGuide(BaseModel):
    name: str
    version: str


class ContextPassport(BaseModel):
    context_id: str
    task: str
    role_id: str
    role_name: str
    read_at: str
    recorded_at: str
    sha256: str
    entries: list[PassportEntry]
    own: list[PassportOwn]
    missing: list[str]
    market: list[PassportSignal]
    market_waiting: int = Field(default=0, description="sources of market research left out because nobody has said whether AI may read them")
    voice_version: str | None = None
    language_guide: PassportGuide | None = Field(default=None, description="the guide for the language and region that this step read")
    rules_version: int | None = None
    learning: list[PassportLearning]
    results: list[PassportResult]
    plans: list[PassportPlan] = Field(default=[], description="approved events, seasons and search words that fit the subject of the task")
    instruction: str | None = None
    instruction_version: str | None = Field(default=None, description="the approved version that was added to the fixed rules; null: the rules alone")
    prompt_sha256: str | None = None
    answered_by: str | None = None
    workflow: str
    search: str | None = None
    allowed_by: PassportAccess
    examples: PassportExamples | None = Field(default=None, description="the good and the bad example of the role; null in a record from before")


class ContextPassportList(BaseModel):
    execution_id: str
    brand_id: str
    items: list[ContextPassport]
    may_evaluate: bool = Field(default=False, description="this person may say how a role worked in the run")


# ---- learning from people --------------------------------------------------------------------------------------------------------
class FeedbackObservation(BaseModel):
    id: str
    kind: Literal["change_request", "rejection", "approval_note", "correction", "wish", "example"]
    piece: str
    version: int | None = None
    said: str
    practice: bool
    at: str


class InsightEvidence(BaseModel):
    id: str
    kind: str
    piece: str
    version: int | None = None
    at: str
    practice: bool


class InsightSetAside(BaseModel):
    reason: str
    by: str
    at: str


class LearningInsight(BaseModel):
    key: str
    part: str
    part_label: str
    text: str
    pieces: int
    people: int
    practice: bool
    certainty: Literal["little", "several"]
    certainty_text: str
    state: Literal["open", "proposed", "set_aside"]
    evidence: list[InsightEvidence]
    proposal_id: str | None = None
    proposal_status: str | None = None
    set_aside: InsightSetAside | None = None


class NotUsable(BaseModel):
    id: str
    source: str
    text: str
    why: str


class LearningInsightList(BaseModel):
    tenant_id: str
    brand_id: str
    observations: list[FeedbackObservation]
    observations_total: int
    insights: list[LearningInsight]
    not_usable: list[NotUsable]


class _Insight(_In):
    tenant_id: str | None = Field(default=None, max_length=63)
    brand_id: str = Brand
    insight_key: str = Field(pattern=r"^[0-9a-f]{64}$")


class InsightProposeIn(_Insight):
    text: str | None = Field(default=None, min_length=5, max_length=300, description="the guidance in your own words; empty: as it was said")
    rationale: str | None = Field(default=None, max_length=1500)


class InsightDecisionIn(_Insight):
    decision: Literal["set_aside", "taken_up_again"] = "set_aside"
    reason: str = Field(min_length=3, max_length=500)


# ---- prompt studio ------------------------------------------------------------------------------------------------------------------
class PromptCheck(BaseModel):
    case_id: str
    category: str
    split: str
    critical: bool
    what: str
    before: bool
    after: bool


class PromptTestEntry(BaseModel):
    ref: str
    level: str
    title: str | None = None


class PromptTestModel(BaseModel):
    task_kind: str
    model_id: str | None = None


class PromptTest(BaseModel):
    topic: str
    task: str
    rules: str
    before: str
    after: str
    added: list[str]
    knowledge: list[PromptTestEntry]
    missing: list[str]
    market_waiting: int = Field(default=0, description="sources of market research left out because nobody has said whether AI may read them")
    checks: list[PromptCheck]
    passed: bool
    changes_something: bool
    model_asked: Literal[False]
    limits: str
    active_version: str
    models: list[PromptTestModel] = Field(default=[], description="the model each task would ask at the time of the test; none was asked")


class PromptDraft(BaseModel):
    draft_id: str
    revision: int
    role_id: str
    capability_id: str
    used_for: list[str]
    sections: dict[Section, list[str]]
    reason: str
    based_on: str
    origin: dict[str, Any]
    saved_by: str
    saved_at: str
    state: Literal["draft", "tested", "sent", "set_aside"]
    test: PromptTest | None = None
    execution_id: str | None = None
    approval_id: str | None = None


class PromptDraftList(BaseModel):
    brand_id: str
    items: list[PromptDraft]


class PromptBrandIn(_In):
    brand_id: str = Brand
    tenant_id: str | None = Field(default=None, max_length=63, description="administrators of the platform name the client here")


class PromptSpecialist(BaseModel):
    role_id: str
    name: str
    looks_after: list[str] = Field(description="empty for the chief architect, who looks after everything without a specialist")
    asked_30_days: int
    asked_total: int
    last_asked_at: str | None


class SpecialistAdvice(BaseModel):
    execution_id: str
    specialist: str
    chosen_because: str
    result: Literal["fine", "could_be_better", "problem", "no_answer"]
    problems: list[str]
    missing: list[str]
    good: list[str]
    asked_by: str | None
    asked_at: str


class PromptSpecialists(BaseModel):
    """They answer inside the request, with fixed rules and without a model: nobody waits in a queue and nothing is started."""

    brand_id: str
    specialists: list[PromptSpecialist]
    advice: list[SpecialistAdvice]
    available: bool
    can_ask: bool


class PromptDraftIn(PromptBrandIn):
    role_id: str = Field(pattern=r"^A\d{2}$")
    capability_id: str = Field(min_length=2, max_length=16)
    sections: dict[Section, list[str]]
    reason: str = Field(min_length=5, max_length=1000)
    draft_id: uuid.UUID | None = None
    revision: int | None = Field(default=None, ge=1)


class PromptTestIn(PromptBrandIn):
    topic: str = Field(min_length=3, max_length=200)


class PromptAsideIn(PromptBrandIn):
    reason: str = Field(min_length=3, max_length=500)


class PromptPiece(BaseModel):
    execution_id: str
    topic: str | None = None
    at: str
    practice: bool


class PromptVersionUse(BaseModel):
    version_id: str | None = Field(default=None, description="null: the fixed rules alone")
    runs: int
    written_by_model: int
    pieces: list[PromptPiece]


class PromptComparison(BaseModel):
    brand_id: str
    items: list[PromptVersionUse]


class PromptVersionTest(BaseModel):
    execution_id: str
    version_id: str
    test: PromptTest


# ---- a version on trial with a share of the pieces ----------------------------------------------------------------------------------
class PromptTrialGroup(BaseModel):
    version_id: str | None = Field(default=None, description="null: no piece yet")
    pieces: int
    practice: int
    mixed: int = Field(description="the version changed on the way (stopped or taken back): not counted")
    decided: int = Field(description="real pieces a person decided about")
    as_written: int = Field(description="of these: approved without a change")


class PromptTrialResult(BaseModel):
    state: Literal["collecting", "better", "no_difference", "worse"]
    text: str
    needed: int
    low: float | None = None
    high: float | None = None
    may_be_proposed: bool


class PromptTrialPiece(BaseModel):
    execution_id: str
    arm: Literal["new", "before"]
    version_id: str
    model_id: str | None = None
    topic: str | None = None
    at: str
    practice: bool
    mixed: bool
    decision: Literal["open", "approved", "refused", "changed", "taken_back"]


class PromptTrialEvent(BaseModel):
    kind: Literal["held", "resumed", "stopped", "proposed", "accepted", "declined"]
    note: str
    by: str
    at: str


class PromptTrial(BaseModel):
    trial_id: str
    execution_id: str
    role_id: str
    capability_id: str
    used_for: list[str]
    version_id: str
    share: int
    reason: str
    started_by: str
    started_at: str
    state: Literal["running", "held", "stopped", "proposed", "accepted", "declined"]
    new: PromptTrialGroup
    before: PromptTrialGroup
    result: PromptTrialResult
    pieces: list[PromptTrialPiece]
    events: list[PromptTrialEvent]
    can_stop: bool
    can_resume: bool
    can_propose: bool
    can_decide: bool


class PromptTrialList(BaseModel):
    brand_id: str
    items: list[PromptTrial]


class PromptTrialIn(PromptBrandIn):
    execution_id: uuid.UUID
    share: int = Field(ge=5, le=50, description="percent of the new pieces of this brand that get the version")
    reason: str = Field(min_length=5, max_length=500)


class PromptTrialNoteIn(PromptBrandIn):
    note: str = Field(min_length=3, max_length=500)


class PromptTrialDecisionIn(PromptTrialNoteIn):
    accept: bool


def build_intelligence_use_router(svc: Any) -> APIRouter:
    from brain_nexus.agents.central_brain.prompt_trials import PromptTrials
    from brain_nexus.agents.central_brain import context_views
    from brain_nexus.agents.central_brain.contracts import PromptOptimizationParams
    from brain_nexus.agents.central_brain.prompt_studio import PromptStudio
    from brain_nexus.memory.feedback_learning import FeedbackLearning
    from brain_nexus.memory.learning_center import LearningCenter
    from brain_nexus.sandbox.prompt_router import prompt_summary

    r = APIRouter(prefix="/sandbox/v1", tags=["intelligence"], responses=STANDARD_ERRORS)
    registry = svc.brain.registry
    studio, feedback = PromptStudio(svc.db, svc.settings, registry), FeedbackLearning(LearningCenter(svc.db, svc.settings))
    reads = [Depends(client_scope)]  # a Super Admin reads one client's brand (GET only, recorded)

    def call(fn: Any, *a: Any, **kw: Any) -> Any:
        try:
            return fn(*a, **kw)
        except ClientError as e:
            raise SandboxError(e.status, e.code, e.message, details=e.details) from None
        except AuthError as e:
            raise SandboxError({"NOT_FOUND": 404}.get(e.code.value, 403), e.code.value, e.message) from None

    def of_brand(authorization: str | None, brand_id: str, *, write: bool = False, tenant_id: str | None = None) -> Principal:
        who = svc.principal(authorization)
        p = call(for_client, svc.db, who, tenant_id, brand_id)
        if is_client(p):
            raise SandboxError(403, "FORBIDDEN", "only the team of the platform sees how the agents work")
        if p.scope.brand_id != brand_id:
            raise SandboxError(403, "SCOPE_DENIED", "brand is outside the authenticated scope")
        if write:
            whole_brand(who)  # Mission 46: an instruction holds for the whole brand
        if write and not (p.human and (p.roles & WRITE_ROLES or is_platform_admin(who))):
            raise SandboxError(403, "FORBIDDEN", "changing an instruction needs an editor, a publisher or an administrator of the platform")
        return p

    @r.get("/agents/knowledge", response_model=AgentKnowledgeList, dependencies=reads)
    def agents(brand_id: str, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = of_brand(authorization, brand_id)
        return call(context_views.roles, svc.db, svc.settings, registry, p.scope.tenant_id, brand_id)

    @r.get("/executions/{execution_id}/contexts", response_model=ContextPassportList, dependencies=reads)
    def contexts(execution_id: str, brand_id: str, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = of_brand(authorization, brand_id)
        got = call(context_views.passports, svc.db, registry, p.scope.tenant_id, brand_id, execution_id)
        return {**got, "may_evaluate": "brand" in role_evaluations.scopes(svc.principal(authorization))}

    @r.get("/learning/insights", response_model=LearningInsightList)
    def insights(brand_id: str, tenant_id: str | None = None, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return call(feedback.view, svc.principal(authorization), brand_id=brand_id, tenant_id=tenant_id)

    @r.post("/learning/insights/propose", response_model=LearningProposalOut, status_code=201)
    def propose(body: InsightProposeIn, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return call(feedback.propose, svc.principal(authorization), body.model_dump())

    @r.post("/learning/insights/set-aside", response_model=LearningInsightList)
    def aside(body: InsightDecisionIn, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return call(feedback.set_aside, svc.principal(authorization), body.model_dump())

    @r.get("/prompts/drafts", response_model=PromptDraftList, dependencies=reads)
    def drafts(brand_id: str, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = of_brand(authorization, brand_id)
        return {"brand_id": brand_id, "items": call(studio.drafts, p.scope.tenant_id, brand_id)}

    @r.post("/prompts/drafts", response_model=PromptDraft, status_code=201)
    def save(body: PromptDraftIn, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = of_brand(authorization, body.brand_id, write=True, tenant_id=body.tenant_id)
        return call(studio.save, p, p.scope.tenant_id, body.brand_id, role_id=body.role_id, capability_id=body.capability_id, sections=body.sections,
                    reason=body.reason, draft_id=str(body.draft_id) if body.draft_id else None, revision=body.revision)

    @r.post("/prompts/drafts/{draft_id}/test", response_model=PromptDraft)
    def test(draft_id: str, body: PromptTestIn, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = of_brand(authorization, body.brand_id, write=True, tenant_id=body.tenant_id)
        return call(studio.test, p, p.scope.tenant_id, body.brand_id, draft_id, body.topic)

    @r.post("/prompts/drafts/{draft_id}/send", response_model=PromptDraft)
    def send(draft_id: str, body: PromptBrandIn, request: Request, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """Hands the tested draft to the release workflow. The same draft sent twice is the same release (one key per content)."""
        p = of_brand(authorization, body.brand_id, write=True, tenant_id=body.tenant_id)
        asked = call(studio.request, p.scope.tenant_id, body.brand_id, draft_id)
        _, view = svc._brain_call(svc.brain.submit_prompt_optimization, p, body.brand_id, PromptOptimizationParams(**asked),
                                  f"prompt-draft:{draft_id}:{sha(asked)[:16]}",
                                  getattr(request.state, "correlation_id", "prompt-studio"))
        out = prompt_summary(view)
        if out["status"] != "AWAITING_APPROVAL":
            if out["recommendation"] == "RETEST":  # the rule of the evaluation stays as it is: nothing is added to get past it
                raise SandboxError(409, "TOO_LITTLE_EVIDENCE", "The written checks show too small a difference to tell it from chance, so this was not sent."
                                                               " Put it together with other changes of this instruction, or show its effect in a planned comparison first.")
            raise SandboxError(409, "NOT_READY_FOR_APPROVAL", f"The release was held: {out.get('failure_message') or out['recommendation'] or out['status']}")
        return call(studio.sent, p, p.scope.tenant_id, body.brand_id, draft_id, out)

    @r.post("/prompts/drafts/{draft_id}/set-aside", response_model=PromptDraft)
    def drop(draft_id: str, body: PromptAsideIn, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = of_brand(authorization, body.brand_id, write=True, tenant_id=body.tenant_id)
        return call(studio.set_aside, p, p.scope.tenant_id, body.brand_id, draft_id, body.reason)

    def platform_admin(p: Principal) -> bool:
        """Also when ``for_client`` has put them into the scope of one brand: the role exists in the platform's own organization only."""
        return p.human and PLATFORM_ADMIN_ROLE in p.roles

    def specialists_of(p: Principal, brand_id: str) -> dict[str, Any]:
        return {"brand_id": brand_id, **prompt_specialists.view(svc.brain, p.scope.tenant_id, brand_id),
                "can_ask": supporting_requests.available() and bool(p.human and (p.roles & AUTHOR_ROLES or is_reader(p) or platform_admin(p)))}

    @r.get("/prompts/specialists", response_model=PromptSpecialists, dependencies=reads)
    def specialists(brand_id: str, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """The shared specialists for instructions, how much each was asked, and their answers about the versions of this brand."""
        return specialists_of(of_brand(authorization, brand_id), brand_id)

    @r.post("/prompts/versions/{execution_id}/specialist", response_model=PromptSpecialists, status_code=201,
            responses={200: {"model": PromptSpecialists, "description": "this version was asked about before"}})
    def specialist(execution_id: str, body: PromptBrandIn, response: Response, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """Ask about one version. Who answers is chosen by its agent and by how much each specialist was asked; the answer is advice only."""
        p = of_brand(authorization, body.brand_id, write=True, tenant_id=body.tenant_id)
        _, created = call(prompt_specialists.ask, svc.brain, p, body.brand_id, execution_id, f"specialist:{execution_id}",
                          platform=is_platform_admin(svc.principal(authorization)))
        if not created:
            response.status_code = 200
        return specialists_of(p, body.brand_id)

    @r.get("/prompts/versions/compare", response_model=PromptComparison, dependencies=reads)
    def compare(brand_id: str, role_id: str, capability_id: str, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = of_brand(authorization, brand_id)
        return {"brand_id": brand_id, "items": call(studio.compare, p.scope.tenant_id, brand_id, role_id, capability_id)}

    @r.post("/prompts/versions/{execution_id}/test", response_model=PromptVersionTest)
    def test_version(execution_id: str, body: PromptTestIn, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """Test a version that exists with the model of now (needed after the model of a task changed). No model is asked."""
        p = of_brand(authorization, body.brand_id, write=True, tenant_id=body.tenant_id)
        return call(studio.test_version, p, p.scope.tenant_id, body.brand_id, execution_id, body.topic)

    trials = PromptTrials(svc.db, svc.settings, registry)

    @r.get("/prompts/trials", response_model=PromptTrialList, dependencies=reads)
    def list_trials(brand_id: str, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = of_brand(authorization, brand_id)
        return {"brand_id": brand_id, "items": call(trials.list, p, p.scope.tenant_id, brand_id)}

    @r.post("/prompts/trials", response_model=PromptTrial, status_code=201)
    def start_trial(body: PromptTrialIn, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = of_brand(authorization, body.brand_id, write=True, tenant_id=body.tenant_id)
        return call(trials.start, p, p.scope.tenant_id, body.brand_id, str(body.execution_id), body.share, body.reason)

    @r.post("/prompts/trials/{trial_id}/stop", response_model=PromptTrial)
    def stop_trial(trial_id: str, body: PromptTrialNoteIn, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = of_brand(authorization, body.brand_id, write=True, tenant_id=body.tenant_id)
        return call(trials.stop, p, p.scope.tenant_id, body.brand_id, trial_id, body.note)

    @r.post("/prompts/trials/{trial_id}/resume", response_model=PromptTrial)
    def resume_trial(trial_id: str, body: PromptTrialNoteIn, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """A person lets a trial go on that the system held because the new version was clearly worse."""
        p = of_brand(authorization, body.brand_id, write=True, tenant_id=body.tenant_id)
        return call(trials.resume, p, p.scope.tenant_id, body.brand_id, trial_id, body.note)

    @r.post("/prompts/trials/{trial_id}/propose", response_model=PromptTrial)
    def propose_trial(trial_id: str, body: PromptTrialNoteIn, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = of_brand(authorization, body.brand_id, write=True, tenant_id=body.tenant_id)
        return call(trials.propose, p, p.scope.tenant_id, body.brand_id, trial_id, body.note)

    @r.post("/prompts/trials/{trial_id}/decision", response_model=PromptTrial)
    def decide_trial(trial_id: str, body: PromptTrialDecisionIn, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """Another person than the one who proposed it. Only an accepted version is used for all pieces."""
        p = of_brand(authorization, body.brand_id, tenant_id=body.tenant_id)
        if not p.human:
            raise SandboxError(403, "FORBIDDEN", "only a person decides about a proposal")
        return call(trials.decide, p, p.scope.tenant_id, body.brand_id, trial_id, body.accept, body.note)

    return r


__all__ = ["build_intelligence_use_router"]
