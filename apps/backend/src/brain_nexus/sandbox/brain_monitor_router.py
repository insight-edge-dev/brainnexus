"""Central Brain monitor routes (Mission 43; PROPOSED beyond RC4; sandbox, pre-T00). The reads change nothing.

| Route | Purpose | Who |
|---|---|---|
| ``GET /sandbox/v1/brain-monitor/overview`` | agents registered / executable / recently active, workflows per agent | internal; a platform administrator sees every client |
| ``GET .../tasks`` | the focused tasks a person can start (``focused_tasks``) | internal |
| ``GET .../executions`` | recent executions with filters | as above; a client principal its own |
| ``GET .../executions/{id}`` | sources, knowledge, memory, routing, strategy, providers, checks, proposals | same; a client gets no routing, provider or agent detail |
| ``GET .../executions/{id}/lineage`` | Source -> ... -> Learning from stored rows | same |
| ``POST .../executions/{id}/supporting-runs`` | ask a supporting role for advice on a finished run | internal author |

Decision summaries, evidence references and reason codes only: prompts, reasoning and outputs are never returned.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Header, Query, Response
from pydantic import Field

from brain_nexus.core.service_names import ServiceId
from brain_nexus.sandbox.category_router import STANDARD_ERRORS
from brain_nexus.sandbox.intelligence_ops_router import _In, _Out, guarded, idem
from brain_nexus.sandbox.service import SandboxError

BASE = "/sandbox/v1/brain-monitor"
State = Literal["not_started", "queued", "running", "waiting_dependency", "waiting_approval", "completed", "failed",
                "retrying", "held", "skipped", "cancelled"]
PathState = Literal["EXECUTABLE", "PROPOSED_ONLY", "BLOCKED_BY_POLICY", "DISABLED_BY_SCOPE", "NO_PATH"]


class MonitorAgent(_Out):
    role_id: str
    name: str
    department: str | None
    path: PathState
    path_reason: str | None
    has_handler: bool
    on_request: bool
    recently_active: bool
    steps: int
    failed_steps: int
    last_active_at: str | None
    owns_steps_in: list[str]
    ran_in: list[str]


class StatusCount(_Out):
    status: str
    count: int


class MonitorWorkflow(_Out):
    workflow_id: str
    name: str
    path: PathState
    executable_steps: int
    steps: int
    agents: list[str]
    executions: int
    status_counts: list[StatusCount]


class MonitorCounts(_Out):
    registered: int
    with_handler: int
    executable: int
    on_request_only: int
    recently_active: int
    executions: int


class MonitorDefinitions(_Out):
    """What each number of ``counts`` means, in plain words."""

    registered: str
    with_handler: str
    executable: str
    on_request_only: str
    recently_active: str


class MonitorOverview(_Out):
    window_days: int
    since: str
    clients: int
    counts: MonitorCounts
    agents: list[MonitorAgent]
    workflows: list[MonitorWorkflow]
    definitions: MonitorDefinitions
    synthetic: Literal[True]
    note: str


class MonitorExecution(_Out):
    execution_id: str
    tenant_id: str
    brand_id: str
    kind: Literal["production_run", "workflow"]
    workflow_id: str | None
    pipeline: str | None
    status: str
    run_status: str | None
    state: State
    topic: str | None
    created_at: str
    updated_at: str


class MonitorExecutionList(_Out):
    items: list[MonitorExecution]
    more: bool
    synthetic: Literal[True]


class FamilyMember(MonitorExecution):
    relation: Literal["this", "production_run", "generation", "delegated"]


class DecisionSummary(_Out):
    summary: str
    workflow_id: str | None
    workflow_name: str | None
    topic: str | None
    topic_reason: str | None
    strategy_refs: list[str]
    reason_codes: list[str]
    approval_level: str | None
    approval_reasons: list[str]
    missing_context: list[str]


class MonitorSource(_Out):
    source_ref: str
    label: str | None
    level: Literal["shared", "client", "brand", "research"]
    kind: str | None
    permission_basis: str | None
    freshness: str | None
    synthetic: bool
    items: int


class MonitorKnowledge(_Out):
    execution_id: str
    step_id: str
    role_id: str | None
    capability_id: str | None
    usage: Literal["context", "provided", "cited"]
    purpose: str
    level: Literal["shared", "client", "brand"]
    item_ref: str
    item_id: str
    title: str | None
    node_path: str | None
    source_label: str | None
    permission_basis: str | None
    freshness: str | None
    claim_support: bool
    synthetic: bool
    score: float | None
    created_at: str


class MonitorContext(_Out):
    execution_id: str
    key: str | None
    status: str | None
    source: str | None
    trust: str | None
    records: int


class MonitorMemory(_Out):
    category: int
    brand: int
    written: list[str]


class RejectedAgent(_Out):
    role_id: str | None
    capability_id: str | None
    reason: str | None


class MonitorRouting(_Out):
    execution_id: str
    workflow_id: str | None
    step_id: str | None
    role_id: str
    role_name: str | None
    capability_id: str | None
    authorized: bool
    status: str
    attempt: int | None
    selected_because: list[str]
    rejected: list[RejectedAgent]
    restrictions: list[str]


class MonitorProvider(_Out):
    request_id: str
    provider_id: ServiceId
    operation: str
    model_id: ServiceId | None
    state: str
    attempts: int
    error_kind: str | None
    cost_microcredits: int | None
    synthetic: bool
    created_at: str


class MonitorCheck(_Out):
    id: str
    name: str | None
    status: str
    state: State
    reason: str | None


class MonitorProposal(_Out):
    kind: Literal["learning", "annex", "supporting"]
    id: str | None
    label: str
    status: str | None
    state: State
    at: str | None


class MonitorExplanation(_Out):
    execution: MonitorExecution
    family: list[FamilyMember]
    decision: DecisionSummary
    sources: list[MonitorSource]
    knowledge: list[MonitorKnowledge]
    context: list[MonitorContext]
    memory: MonitorMemory
    routing: list[MonitorRouting]
    providers: list[MonitorProvider]
    checks: list[MonitorCheck]
    proposals: list[MonitorProposal]
    costs_visible: bool
    detail_level: Literal["internal", "client"]
    withheld: list[str]
    synthetic: Literal[True]


class LineageEvidence(_Out):
    type: str
    id: str
    label: str | None
    state: State | None
    at: str | None
    synthetic: bool | None


class LineageNode(_Out):
    id: str
    label: str
    state: State | None
    recorded: bool
    count: int
    summary: str
    evidence: list[LineageEvidence]


class LineageEdge(_Out):
    source: str
    target: str
    recorded: bool


class MonitorLineage(_Out):
    execution: MonitorExecution
    root_execution_id: str
    nodes: list[LineageNode]
    edges: list[LineageEdge]
    missing: list[str]
    withheld: list[str]
    synthetic: Literal[True]


class FocusedTask(_Out):
    format: str
    workflow_id: str
    workflow_name: str
    step: int
    role_id: str
    role_name: str
    capability_id: str
    capability_name: str
    start: Literal["objective", "evidence_run", "page"]
    platforms: list[str]
    prefix: str | None
    page: str | None


class FocusedTaskList(_Out):
    items: list[FocusedTask]
    synthetic: Literal[True]


class SupportingRunIn(_In):
    brand_id: str = Field(max_length=128)
    role_id: str = Field(pattern=r"^A\d{2}$")
    capability_id: str = Field(pattern=r"^[A-Z0-9]{3,8}$")


class SupportingRunOut(_Out):
    execution_id: str
    execution_status: str
    workflow_id: str
    role_id: str
    capability_id: str
    proposal_id: str
    proposal_status: Literal["PROPOSED"]
    after_step: str
    advisory: Literal[True]
    run_status: str
    reason: str | None
    output: dict[str, Any] | None
    warnings: list[str]
    synthetic: Literal[True]


def build_brain_monitor_router(svc: Any) -> APIRouter:
    from brain_nexus.agents.central_brain.monitor import BrainMonitor

    r = APIRouter(prefix=BASE, tags=["brain-monitor"], responses=STANDARD_ERRORS)

    def monitor() -> BrainMonitor:
        return BrainMonitor(svc.db, svc.settings, svc.brain.registry)

    @r.get("/overview", response_model=MonitorOverview)
    def overview(tenant_id: str | None = Query(default=None, max_length=63),
                 brand_id: str | None = Query(default=None, max_length=128), days: int = Query(default=7, ge=1, le=90),
                 authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return guarded(monitor().overview, svc.principal(authorization), tenant_id=tenant_id, brand_id=brand_id, days=days)

    @r.get("/tasks", response_model=FocusedTaskList)
    def tasks(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        from brain_nexus.agents.central_brain.focused_tasks import focused_tasks

        svc.principal(authorization)
        return {"items": focused_tasks(svc.brain.registry)[0], "synthetic": True}

    @r.get("/executions", response_model=MonitorExecutionList)
    def executions(tenant_id: str | None = Query(default=None, max_length=63),
                   brand_id: str | None = Query(default=None, max_length=128),
                   workflow_id: str | None = Query(default=None, pattern=r"^W\d{2}$"),
                   status: str | None = Query(default=None, max_length=32),
                   role_id: str | None = Query(default=None, pattern=r"^A\d{2}$"), limit: int = Query(default=50, ge=1, le=200),
                   authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return guarded(monitor().executions, svc.principal(authorization, client_ok=True), tenant_id=tenant_id,
                       brand_id=brand_id, workflow_id=workflow_id, status=status, role_id=role_id, limit=limit)

    @r.get("/executions/{execution_id}", response_model=MonitorExplanation)
    def explain(execution_id: str, tenant_id: str | None = Query(default=None, max_length=63),
                authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return guarded(monitor().explain, svc.principal(authorization, client_ok=True), execution_id, tenant_id=tenant_id)

    @r.get("/executions/{execution_id}/lineage", response_model=MonitorLineage)
    def lineage(execution_id: str, tenant_id: str | None = Query(default=None, max_length=63),
                authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return guarded(monitor().lineage, svc.principal(authorization, client_ok=True), execution_id, tenant_id=tenant_id)

    @r.post("/executions/{execution_id}/supporting-runs", status_code=201, response_model=SupportingRunOut,
            responses={200: {"model": SupportingRunOut, "description": "the same request again (idempotent)"}})
    def supporting_run(execution_id: str, body: SupportingRunIn, response: Response,
                       idempotency_key: str | None = Header(default=None),
                       authorization: str | None = Header(default=None)):
        from brain_nexus.agents.central_brain import supporting_requests as sr

        p = svc.principal(authorization)
        key = idem(idempotency_key)
        if key is None:
            raise SandboxError(400, "IDEMPOTENCY_KEY_REQUIRED", "Idempotency-Key header is required on POST")
        out, created = guarded(sr.request, svc.brain, p, body.brand_id, execution_id, body.role_id, body.capability_id,
                               key)
        if not created:
            response.status_code = 200
        return out

    return r


__all__ = ["build_brain_monitor_router"]
