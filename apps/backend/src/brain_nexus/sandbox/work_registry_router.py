"""``GET /sandbox/v1/work-registry``: workflows, agents, abilities and tools with their state and dependencies, and
``/work-registry/engines``: what each engine really delivered for one brand (Mission 45).
``/work-registry/examples``: a good and a bad example of every role, and the judgement of a person about them (TR08-04).

Internal people only. A Super Admin names the client whose use of each part is counted. Read only: nothing is switched on here.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field

from brain_nexus.core import role_changes
from brain_nexus.core.access_scope import READING
from brain_nexus.core.audit import AuditUnavailable
from brain_nexus.core.authz import AuthError, is_client
from brain_nexus.core.client_read import client_scope, for_client, is_reader, is_whole_client
from brain_nexus.core.clients import ClientError, is_platform_admin, sees_supplier_costs
from brain_nexus.core.service_names import ServiceId
from brain_nexus.sandbox.category_router import STANDARD_ERRORS
from brain_nexus.sandbox.service import SandboxError

State = Literal["works", "proposal", "stopped", "out_of_scope", "not_built"]


class _Part(BaseModel):
    id: str
    name: str
    state: State
    state_text: str
    runs: int
    last_at: str | None = None


class WorkStep(BaseModel):
    place: int
    agent_id: str
    agent: str
    result: str
    condition: str
    state: State
    state_text: str


class WorkFlow(_Part):
    starts_when: str
    when_it_fails: str
    steps_that_work: int
    steps: list[WorkStep]


class WorkAgent(_Part):
    department: str
    may_decide: str
    tools: list[str]
    waits_for: list[str]
    waited_for_by: list[str]
    abilities: list[str]
    workflows: list[str]
    mission: str
    gets: list[str]
    gives: list[str]
    in_charge: str
    tests: int
    group: Literal["approved", "added"]
    own_steps_in: list[str]
    advises_in: list[str]
    used_text: str


class PartFigures(BaseModel):
    """The figures the application reads on one platform for this part, or the reason why there is none."""
    platform: str | None = Field(description="null: not a part of a piece")
    names: list[str]
    gap: str | None


class ContentFormat(BaseModel):
    key: str
    platform: str
    name: str


class WorkAbility(_Part):
    platform: str
    department: str
    agent_id: str
    agent: str
    priority: str
    workflows: list[str]
    tools: list[str]
    versions: list[str]
    tests: int
    asks_a_model: bool
    formats: list[str] = Field(description="the formats this ability is a part of; empty: work inside the application")
    figures: list[PartFigures]
    checked_by: list[str] = Field(description="checking roles that wait for the results of its owner; empty: only people check")


class WorkTool(BaseModel):
    name: str
    agents: list[str]
    used_by: list[str]


class ToolRefusal(BaseModel):
    execution_id: str
    workflow_id: str | None = None
    message: str | None = None
    at: str


class WorkRegistry(BaseModel):
    brand_id: str
    version: str
    workflows: list[WorkFlow]
    agents: list[WorkAgent]
    abilities: list[WorkAbility]
    formats: list[ContentFormat]
    tools: list[WorkTool]
    refused_tools: list[ToolRefusal]


class EngineLine(BaseModel):
    provider_id: ServiceId
    model_id: ServiceId | None = None
    operation: str
    practice: bool
    orders: int
    delivered: int
    failed: int
    unclear: int
    usual_ms: int | None = None
    charged_microcredits: int | None = None
    charged_per_order_microcredits: int | None = None
    pieces: int
    reviewed: int
    approved: int
    sent_back: int
    rejected: int
    comparable: bool
    note: str
    first_at: str
    last_at: str


class _Change(BaseModel):
    id: str
    setting: Literal["narration", "speech_model", "pictures", "broll"]
    from_value: str
    to_value: str
    saving_pct: int = Field(description="how much less one order (of a moving scene: one second) cost, in percent")


class EngineOption(_Change):
    """A cheaper engine for work the brand may choose the engine of, by real orders and the decisions of people."""
    state: Literal["ready", "not_open", "fewer_approved", "tried_and_worse"]
    per: Literal["order", "second"] = Field(description="what the two charges below are for")
    charged_before_microcredits: int | None = Field(description="null: what a supplier charges is not told to a client")
    charged_after_microcredits: int | None
    approved_before_pct: int
    approved_after_pct: int
    reviewed_before: int
    reviewed_after: int
    usual_before_ms: int | None = Field(description="the usual time from the order to the file")
    usual_after_ms: int | None


class TakenBack(BaseModel):
    by: str
    reason: str
    at: str


class SinceChange(BaseModel):
    """What people decided about the pieces ordered after the change, beside the engine used before."""
    state: Literal["not_enough_runs", "as_good", "fewer_approved"]
    reviewed: int
    approved_pct: int | None
    reviewed_before: int
    approved_before_pct: int | None


class EngineChange(_Change):
    execution_id: str
    applied: bool
    why: str
    own_before: str | None = None
    at: str
    taken_back: TakenBack | None = None
    can_go_back: bool = Field(description="this change is the last one and still in force")
    since: SinceChange | None = Field(default=None, description="only for the change that is in force")


class EngineResults(BaseModel):
    brand_id: str
    enough: int
    lines: list[EngineLine]
    options: list[EngineOption]
    changes: list[EngineChange]


class EngineBackIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    brand_id: str = Field(min_length=1, max_length=128)
    execution_id: str = Field(pattern=r"^[0-9a-f-]{36}$")
    reason: str = Field(min_length=5, max_length=500)


class ResourceTotal(BaseModel):
    """Null: nothing was measured. It never stands for zero."""
    steps: int
    measured: int
    not_measured: int
    cpu_ms: float | None = Field(description="time the processor worked on the measured steps")
    most_cpu_ms: float | None = Field(description="the most one step used")
    memory_mb: float | None = Field(description="the most the whole worker held when a measured step ended; an upper limit, not a share")


class RoleResources(ResourceTotal):
    id: str
    name: str


class ClientResources(ResourceTotal):
    brands: int = Field(description="brands with a step in this period")


class ResourceUse(BaseModel):
    brand_id: str
    hours: int
    roles: list[RoleResources]
    without_role: ResourceTotal
    brand: ResourceTotal
    client: ClientResources | None = Field(description="null: the reader does not see every brand of the client")
    resting: list[str] = Field(description="roles without a step in this period")


Verdict = Literal["fits", "with_changes", "does_not_fit"]


class RoleExample(BaseModel):
    """Invented; what it says about the role is shown by the named test."""
    asked: str
    handed: str
    why: str
    test: str | None = Field(description="the automatic test that shows it; null: no test shows it yet")


class RoleJudgement(BaseModel):
    """What a person said. Null: only the platform sees it."""
    judgement_id: str | None
    verdict: Verdict
    verdict_text: str
    good_is_right: bool
    bad_is_wrong: bool
    finding: str | None
    person_name: str | None
    evidence_ref: str | None = Field(description="where the person's own words are kept")
    recorded_by: str | None
    recorded_at: str
    replaces: str | None
    same_wording: bool = Field(description="false: the examples changed since; it no longer counts")


class RoleEvaluation(BaseModel):
    """What somebody of the team said about the work of a role. Feedback, not the judgement of an independent person."""
    scope: Literal["brand", "client", "platform"]
    outcome: Literal["like_good", "like_bad", "unclear"]
    outcome_text: str
    note: str
    execution_id: str | None
    practice: bool
    given_by: str | None
    given_at: str
    same_wording: bool


class RoleExamples(BaseModel):
    role_id: str
    example_sha256: str
    good: RoleExample
    bad: RoleExample
    judgement: RoleJudgement | None = Field(description="null: nobody judged this role yet")
    earlier: list[RoleJudgement]
    evaluations: list[RoleEvaluation] = Field(description="newest first, at most 20")
    like_good: int
    like_bad: int


class VerdictChoice(BaseModel):
    key: Verdict
    label: str


class RoleExampleList(BaseModel):
    note: str
    roles: list[RoleExamples]
    judged: int = Field(description="roles with a judgement about the present wording")
    may_record: bool
    may_evaluate: list[Literal["brand", "client", "platform"]] = Field(description="for whom this person may say something")
    verdicts: list[VerdictChoice]
    effect: Literal["NONE"] = "NONE"


class RoleJudgementIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    example_sha256: str = Field(pattern=r"^[0-9a-f]{64}$", description="the wording the person read")
    good_is_right: bool
    bad_is_wrong: bool
    verdict: Verdict
    finding: str = Field(min_length=10, max_length=2000)
    person_name: str = Field(min_length=3, max_length=120, description="who judged")
    evidence_ref: str = Field(min_length=5, max_length=300, description="where the person's own words are kept")
    independent: bool = Field(description="the person made neither the role nor its examples")
    replaces: str | None = Field(default=None, pattern=r"^[0-9a-f-]{36}$", description="the judgement shown on the page")


class RoleEvaluationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    brand_id: str = Field(min_length=1, max_length=128, description="the brand the person works in; the scope says for whom it is meant")
    scope: Literal["brand", "client", "platform"]
    example_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    outcome: Literal["like_good", "like_bad", "unclear"]
    note: str = Field(min_length=5, max_length=1000)
    execution_id: str | None = Field(default=None, pattern=r"^[0-9a-f-]{36}$", description="only for a brand: the run it is about")


def without_charges(v: dict[str, Any]) -> dict[str, Any]:
    """What the engines delivered, for a client: how much less a cheaper one takes stays in percent, no amount of a supplier. The name of a
    model says who makes it, so the models of one service are only numbered."""
    seen: dict[str, list[str]] = {}
    lines = []
    for x in v["lines"]:
        mine = seen.setdefault(x["provider_id"], [])
        if x["model_id"] and x["model_id"] not in mine:
            mine.append(x["model_id"])
        lines.append({**x, "charged_microcredits": None, "charged_per_order_microcredits": None,
                      "model_id": f"Model {mine.index(x['model_id']) + 1}" if x["model_id"] else None})
    return {**v, "lines": lines,
            "options": [{**x, "charged_before_microcredits": None, "charged_after_microcredits": None} for x in v["options"]]}


def build_work_registry_router(svc: Any) -> APIRouter:
    from brain_nexus.agents.central_brain import work_registry
    from brain_nexus.core import engine_change, engine_results, resource_use, role_evaluations, role_judgements

    r = APIRouter(prefix="/sandbox/v1", tags=["intelligence"], responses=STANDARD_ERRORS)

    def scoped(authorization: str | None, brand_id: str) -> str:
        """The client whose brand is read; refuses clients and other brands."""
        try:
            p = for_client(svc.db, svc.principal(authorization), None, brand_id)
            if is_client(p):
                raise SandboxError(403, "FORBIDDEN", "only the team of the platform sees how the agents work")
            if p.scope.brand_id != brand_id:
                raise SandboxError(403, "SCOPE_DENIED", "brand is outside the authenticated scope")
            return p.scope.tenant_id
        except ClientError as e:
            raise SandboxError(e.status, e.code, e.message, details=e.details) from None
        except AuthError as e:
            raise SandboxError({"NOT_FOUND": 404}.get(e.code.value, 403), e.code.value, e.message) from None

    @r.get("/work-registry", response_model=WorkRegistry, dependencies=[Depends(client_scope)])
    def registry(brand_id: str, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        tenant = scoped(authorization, brand_id)
        role_changes.apply(svc.db, svc.brain.registry)
        return work_registry.view(svc.db, svc.brain.registry, tenant, brand_id)

    @r.get("/work-registry/engines", response_model=EngineResults, dependencies=[Depends(client_scope)])
    def engines(brand_id: str, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """What each engine delivered, how long it took, what it charged and what people decided about its pieces."""
        return engine_view(scoped(authorization, brand_id), brand_id, svc.principal(authorization))

    def engine_view(tenant: str, brand: str, p: Any) -> dict[str, Any]:
        with svc.db.scoped(tenant, brand) as conn:
            out = {**engine_results.view(svc.db, tenant, brand), **engine_change.view(conn, tenant, brand)}
        return out if sees_supplier_costs(p) else without_charges(out)

    @r.post("/work-registry/engines/back", response_model=EngineResults)
    def engine_back(body: EngineBackIn, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """The brand goes back to the engine it had before an approved change. For an administrator of the client, with a reason."""
        tenant = scoped(authorization, body.brand_id)
        try:
            engine_change.back(svc.db, svc.settings, svc.brain.store, svc.principal(authorization), tenant, body.brand_id, body.execution_id, body.reason.strip())
        except ClientError as e:
            raise SandboxError(e.status, e.code, e.message, details=e.details) from None
        return engine_view(tenant, body.brand_id, svc.principal(authorization))

    @r.get("/work-registry/resources", response_model=ResourceUse, dependencies=[Depends(client_scope)])
    def resources(brand_id: str, hours: Annotated[Literal[24, 168, 720], BeforeValidator(int)] = 24,
                  authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """Processor and memory each role really used for the brand; the total of the client for people who see all of it."""
        tenant, p = scoped(authorization, brand_id), svc.principal(authorization)
        return resource_use.view(svc.db, {a.id: a.name for a in svc.brain.registry.agents.values()}, tenant, brand_id, hours,
                                 whole_client=is_platform_admin(p) or is_reader(p) or (is_whole_client(p) and READING.get() is None))

    @r.get("/work-registry/examples", response_model=RoleExampleList, dependencies=[Depends(client_scope)])
    def examples(brand_id: str, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """The same for every client: the roles belong to the platform. The brand only shows that the reader is of the team."""
        return role_judgements.view(svc.db, svc.principal(authorization), scoped(authorization, brand_id), brand_id)

    @r.post("/work-registry/examples/{role_id}/evaluation", response_model=RoleExampleList, status_code=201)
    def evaluate(role_id: str, body: RoleEvaluationIn, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """Feedback about the work of a role, for a brand, a client or the platform. It changes no role and no piece by itself."""
        p, asked = svc.principal(authorization), body.model_dump(exclude={"brand_id"})
        platform = body.scope == "platform"
        tenant = None if platform else scoped(authorization, body.brand_id)
        try:
            role_evaluations.record(svc.db, svc.settings, p, tenant, body.brand_id, role_id, **asked)
        except ClientError as e:
            raise SandboxError(e.status, e.code, e.message, details=e.details) from None
        except AuditUnavailable:
            raise SandboxError(503, "AUDIT_UNAVAILABLE", "the audit chain is unavailable; nothing was recorded", retryable=True) from None
        return role_judgements.view(svc.db, p, tenant, None if platform else body.brand_id)

    @r.post("/work-registry/examples/{role_id}/judgement", response_model=RoleExampleList, status_code=201)
    def judge(role_id: str, body: RoleJudgementIn, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """A platform administrator records what a named person said about a role. It switches nothing on."""
        p = svc.principal(authorization)
        try:
            role_judgements.record(svc.db, svc.settings, p, role_id, **body.model_dump())
        except ClientError as e:
            raise SandboxError(e.status, e.code, e.message, details=e.details) from None
        except AuditUnavailable:
            raise SandboxError(503, "AUDIT_UNAVAILABLE", "the audit chain is unavailable; nothing was recorded", retryable=True) from None
        return role_judgements.view(svc.db, p)

    return r


__all__ = ["build_work_registry_router"]
