"""Execution history and visual execution graphs (Mission 43, operator-approved, beyond RC4; sandbox, pre-T00).

| Method + path | What | Who |
|---|---|---|
| ``GET /sandbox/v1/executions`` | searchable history of automation, production and Central Brain runs | brand scope; clients: own automation/production runs |
| ``GET /sandbox/v1/executions/{kind}/{id}/graph`` | nodes, edges, states and the timeline to replay | as above |
| ``GET /sandbox/v1/executions/{kind}/{id}/nodes/{node}`` | the inspector of one step | as above; clients get the plain part only |

| ``POST /sandbox/v1/executions/workflow/{id}/continue`` | goes on with a run whose program stopped (D-19) | client team, platform administrator |
| ``POST /sandbox/v1/executions/workflow/{id}/end`` | ends an unfinished run, with a reason | as above |
| ``POST /sandbox/v1/executions/production/{id}/provider-choice`` | wait for a provider that is away, or go on with another approved engine (M45, T23); orders nothing | as above |

The reads are polled by the pages while a run moves (``revision`` changes only when something changed). States come from
stored rows, never from a guess; see ``workflows/execution_graph.py``.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Header, Query
from pydantic import BaseModel, Field

from brain_nexus.core.clients import ClientError
from brain_nexus.core.contracts import AnswerTimestamp
from brain_nexus.core.service_names import EngineRef, ServiceId, Told, engine_of
from brain_nexus.media.media_status import MediaStatus
from brain_nexus.sandbox.client_spending_router import PaidPiece
from brain_nexus.sandbox.media_views import StepRequest
from brain_nexus.sandbox.service import SandboxError
from brain_nexus.workflows.executions import Executions

Kind = Literal["automation", "production", "workflow"]
State = Literal["not_started", "queued", "running", "waiting_dependency", "waiting_approval", "completed", "failed",
                "retrying", "held", "skipped", "cancelled"]
Origin = Literal["simulated", "real_provider"]


class RunLink(BaseModel):
    kind: Kind
    id: str


class Unfinished(BaseModel):
    """What the reader can do with a Central Brain run that has not ended (Mission 44, D-19)."""
    can_end: bool
    can_continue: bool
    text: str


class EndRunIn(BaseModel):
    reason: str = Field(min_length=3, max_length=300)


class RunDecisionOut(BaseModel):
    id: str
    result: Literal["continued", "ended"]
    status: str
    scheduler: str
    approval_id: str | None


class HeldPart(BaseModel):
    part: str
    unit_id: str | None
    provider_id: ServiceId | None
    because: Literal["unavailable", "not_ordered"] = Field(description="the provider did not answer, or the part was not ordered any more")


class KeptPart(BaseModel):
    part: str
    count: int


class EngineCheck(BaseModel):
    check: Literal["engine", "right", "account", "price", "money", "words"]
    ok: bool
    detail: Told


class OtherEngine(BaseModel):
    engine: EngineRef
    label: Told
    provider_id: ServiceId


class ProviderDecision(BaseModel):
    choice: Literal["wait", "other_engine"]
    engine: EngineRef | None
    by: str
    at: AnswerTimestamp
    checks: list[EngineCheck] = Field(description="what was checked for the other engine when it was chosen")


class ProviderHoldOut(BaseModel):
    """A real piece that stopped because a provider did not answer (Mission 45, T23)."""
    provider_id: ServiceId
    provider: Told
    code: str
    since: AnswerTimestamp
    answered_since: AnswerTimestamp | None = Field(description="the provider answered another order of this client after that")
    held: list[HeldPart]
    kept: list[KeptPart] = Field(description="made and stored; a new try does not pay for it again")
    others: list[OtherEngine] = Field(description="other engines that can make the part; each is checked when it is chosen")
    may_decide: bool
    decision: ProviderDecision | None
    piece: PaidPiece | None = Field(description="after a decision: the body of a new paid start")


class ProviderChoiceIn(BaseModel):
    choice: Literal["wait", "other_engine"]
    engine: str | None = Field(default=None, pattern=r"^[a-z0-9_]{1,40}$")


class ExecutionRow(BaseModel):
    kind: Kind
    id: str
    brand_id: str
    title: str
    workflow: str | None
    automation_id: str | None
    trigger: str | None
    state: State
    stored_status: str | None
    error_code: str | None
    attempt: int
    created_at: str
    updated_at: str
    duration_ms: int | None
    stalled: bool = False  # open, and nothing was stored for 15 minutes
    correlation_id: str | None
    test_run: bool
    parent: RunLink | None
    origin: Origin
    published_externally: bool


class StateCount(BaseModel):
    state: State
    count: int


class ExecutionPage(BaseModel):
    items: list[ExecutionRow]
    next_cursor: str | None
    counts: list[StateCount]


class GraphPosition(BaseModel):
    x: float
    y: float


class GraphNode(BaseModel):
    id: str
    label: str
    kind: str
    state: State
    sub: str | None
    group: str | None
    started_at: str | None
    finished_at: str | None
    duration_ms: int | None
    reason: str | None
    position: GraphPosition | None
    child: RunLink | None
    assets: int
    origin: Literal["real", "simulated", "none"]  # Mission 44: who made the result, at a glance
    preview_sha256: str | None = None                       # the first picture of this step, in the content item
    made_with: str | None = None                            # operators only, like the two below
    cost_microcredits: int | None = None
    attempts: int | None = None


class GraphEdge(BaseModel):
    source: str
    target: str
    state: Literal["idle", "active", "taken"]


class TimelineEntry(BaseModel):
    at: str
    node: str
    state: State
    text: str | None


class ProviderTotal(BaseModel):
    provider: str
    requests: int
    cost_microcredits: int | None


class RunTotals(BaseModel):
    """Requests and recorded spend of the run. ``None`` is "not reported"; it is never shown as zero."""
    provider_requests: int
    real_requests: int
    cost_microcredits: int | None
    reserved_microcredits: int | None
    without_cost: int
    by_provider: list[ProviderTotal]


class ExecutionHead(BaseModel):
    kind: Kind
    id: str
    tenant_id: str
    brand_id: str
    title: str
    workflow: str | None
    state: State
    error_code: str | None
    created_at: str
    updated_at: str
    attempt: int
    correlation_id: str | None
    started_by: str | None
    parent: RunLink | None
    content_id: str | None
    automation_id: str | None
    production_run_id: str | None = None
    test_run: bool = False  # Mission 44
    client_view: bool
    unfinished: Unfinished | None = None
    provider_hold: ProviderHoldOut | None = None  # Mission 45; never in the client's own view


class StepAsset(BaseModel):
    sha256: str
    mime_type: str | None
    role: str | None
    synthetic: bool
    media_status: MediaStatus | None = None
    in_content: bool = True  # else a working file: read through the media library


class RunFile(StepAsset):
    node: str  # the step that made it


class ExecutionGraphOut(ExecutionHead):
    nodes: list[GraphNode]
    edges: list[GraphEdge]
    timeline: list[TimelineEntry]
    current: list[str]
    next: list[str]
    moving: bool
    stalled: bool
    origin: Origin
    revision: str
    duration_ms: int | None
    files: list[RunFile]
    totals: RunTotals | None  # operators only
    costs_visible: bool       # amounts are for the platform and the client's owner, as on the content page
    media_status: MediaStatus | None  # the strictest true answer for the files of this run


class Fact(BaseModel):
    name: str
    value: str


class Check(BaseModel):
    name: str
    ok: bool


class StageOfStep(BaseModel):
    id: str
    label: str
    state: State
    reason: str | None
    started_at: str | None
    finished_at: str | None


class StepApproval(BaseModel):
    approval_id: str
    decision: str | None
    note: str | None
    approver: str | None
    revoked: bool


class StepAgent(BaseModel):
    role_id: str | None
    role: str | None
    capability_id: str | None
    capability: str | None


class ProviderUse(BaseModel):
    provider: str
    model: str | None
    real: bool


class StepProvider(BaseModel):
    mode: Literal["real", "simulated", "none"]
    uses: list[ProviderUse] = []


class StepCost(BaseModel):
    provider_requests: int
    real_requests: int
    used_units: float | None
    reserved_units: float | None
    actual_microcredits: int | None
    estimated_bound_microcredits: int | None
    basis: str | None


class StepSource(BaseModel):
    key: str | None
    status: str | None
    source: str | None
    trust: str | None
    references: list[str]


class RejectedRoute(BaseModel):
    role_id: str | None
    capability_id: str | None
    reason: str | None


class StepDecision(BaseModel):
    selected_because: list[str]
    restrictions: list[str]
    rejected: list[RejectedRoute]


class NodeInspector(GraphNode):
    """One step. ``media`` files are opened through the content detail (private, authorised per request)."""
    purpose: str | None
    facts: list[Fact]
    checks: list[Check]
    media: list[StepAsset]
    stages: list[StageOfStep]
    approval: StepApproval | None
    content_id: str | None
    history: list[TimelineEntry]
    # operator information: never filled for a client
    component: str | None = None
    inputs: list[str] | None = None
    outputs: list[str] | None = None
    agents: list[StepAgent] | None = None
    provider: StepProvider | None = None
    requests: list[StepRequest] | None = None
    cost: StepCost | None = None
    error_code: str | None = None
    recovery: str | None = None
    sources: list[StepSource] | None = None
    decision: StepDecision | None = None
    evidence_ids: list[str] | None = None
    tools: list[str] | None = None
    gate: str | None = None
    confidence: float | str | None = None


def build_executions_router(svc: Any) -> APIRouter:
    from brain_nexus.agents.central_brain.service import default_registry
    from brain_nexus.sandbox.multiclient_router import STANDARD_ERRORS

    store = Executions(svc.db, svc.settings, default_registry())
    r = APIRouter(prefix="/sandbox/v1/executions", tags=["executions"], responses=STANDARD_ERRORS)

    def call(fn, *a, **kw):
        try:
            return fn(*a, **kw)
        except ClientError as e:
            raise SandboxError(e.status, e.code, e.message, details=e.details) from None

    @r.get("", response_model=ExecutionPage)
    def history(tenant_id: str | None = None, brand_id: str | None = Query(default=None, max_length=80),
                kind: Kind | None = None, state: State | None = None,
                workflow: str | None = Query(default=None, max_length=80),
                role_id: str | None = Query(default=None, max_length=80),
                automation_id: str | None = Query(default=None, max_length=64),
                since: datetime | None = None, until: datetime | None = None,
                q: str | None = Query(default=None, max_length=120), include_children: bool = False,
                cursor: str | None = Query(default=None, max_length=300), limit: int = Query(default=50, ge=1, le=100),
                authorization: str | None = Header(default=None)):
        return call(store.history, svc.principal(authorization, client_ok=True), tenant_id, brand_id=brand_id, kind=kind,
                    state=state, workflow=workflow, role_id=role_id, automation_id=automation_id, since=since,
                    until=until, q=q, include_children=include_children, cursor=cursor, limit=limit)

    @r.get("/{kind}/{run_id}/graph", response_model=ExecutionGraphOut)
    def graph(kind: Kind, run_id: str, tenant_id: str | None = None, view: Literal["workflow", "steps"] = "workflow",
              authorization: str | None = Header(default=None)):
        """``view`` matters for an automation run: ``workflow`` = the published steps, ``steps`` = every production
        stage, agent and render job (operators only; a client always gets the workflow)."""
        return call(store.graph, svc.principal(authorization, client_ok=True), tenant_id, kind, run_id, view)

    @r.get("/{kind}/{run_id}/nodes/{node_id}", response_model=NodeInspector)
    def node(kind: Kind, run_id: str, node_id: str, tenant_id: str | None = None,
             view: Literal["workflow", "steps"] = "workflow", authorization: str | None = Header(default=None)):
        return call(store.node, svc.principal(authorization, client_ok=True), tenant_id, kind, run_id, node_id, view)

    def recovery():
        from brain_nexus.agents.central_brain.run_recovery import RunRecovery

        return RunRecovery(svc.brain)

    @r.post("/workflow/{run_id}/continue", response_model=RunDecisionOut)
    def continue_run(run_id: str, tenant_id: str | None = None, authorization: str | None = Header(default=None)):
        return call(recovery().resume, svc.principal(authorization), tenant_id, run_id)

    @r.post("/workflow/{run_id}/end", response_model=RunDecisionOut)
    def end_run(run_id: str, body: EndRunIn, tenant_id: str | None = None, authorization: str | None = Header(default=None)):
        return call(recovery().end, svc.principal(authorization), tenant_id, run_id, body.reason)

    @r.post("/production/{run_id}/provider-choice", response_model=ProviderHoldOut)
    def provider_choice(run_id: str, body: ProviderChoiceIn, tenant_id: str | None = None,
                        authorization: str | None = Header(default=None)):
        from brain_nexus.media.provider_hold import ProviderHold
        from brain_nexus.media.provider_routing import ENGINES

        return call(ProviderHold(svc).decide, svc.principal(authorization), tenant_id, run_id, body.choice, engine_of(body.engine, (e.key for e in ENGINES)))

    return r
