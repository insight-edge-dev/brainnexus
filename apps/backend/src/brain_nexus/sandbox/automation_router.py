"""Mission 38 lane A: durable automation scheduler + Automation Studio run detail API (sandbox, pre-T00; PROPOSED).

Mounted next to ``multiclient_router`` under the same prefix ``/sandbox/v1/automations``:

| Method + path | What | Who |
|---|---|---|
| ``GET /{automation_id}/versions/{version}`` | one version row + full ``definition`` (Studio version diff) | brand scope |
| ``GET /{automation_id}/budget`` | budget preflight: every limit one more run must fit (Mission 40 PB) | brand scope |
| ``GET /{automation_id}/compare?base=&other=`` | nodes, connections and settings that differ (Mission 43) | brand scope |
| ``POST /{automation_id}/versions/{version}/restore`` | an old version as a new draft; history is kept | human author |
| ``POST /{automation_id}/versions/{version}/test-run`` | sandbox test of exactly this version, drafts included (mock) | human author, brand-scoped |
| ``POST /test-definition`` | sandbox test of a definition that is not saved or published (Mission 44; mock) | human author, brand-scoped |
| ``GET /runs/{run_id}`` | run + stage-level production progress, failure explanation, retry/cancel controls | brand scope (client viewers: stage status only) |
| ``GET /schedules/{schedule_id}`` | DB state + Temporal state (present/paused/absent, next action times, recent actions) + recent fires | brand scope |
| ``PATCH /schedules/{schedule_id}`` | versioned update (``expected_version``), re-synced to Temporal | human author |
| ``GET /schedules/{schedule_id}/fires`` | fire history: slot, source, outcome, reason, run | brand scope |
| ``POST /schedules/{schedule_id}/trigger`` | run now (manual run path; ``Idempotency-Key``) | human author, brand-scoped |
| ``POST /scheduler/reconcile`` | repair DB <-> Temporal drift for the caller's client | human tenant_admin or the runner |

Nothing here publishes, spends or calls a real provider. The scheduler's own executions run in the core worker under
the in-process ``automation_runner`` workload identity, which no HTTP request can obtain (``runner_identity``).
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Header, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator

from brain_nexus.core.clients import ClientError
from brain_nexus.sandbox.service import SandboxError
from brain_nexus.workflows.automation.store import AutomationStore


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Out(BaseModel):
    model_config = ConfigDict(extra="allow")


class SchedulePatch(_In):
    expected_version: int = Field(ge=0)
    kind: Literal["daily", "weekly", "interval", "sandbox_interval"] | None = None
    spec: dict[str, Any] | None = None
    timezone: str | None = Field(default=None, min_length=1, max_length=64)
    account_id: str | None = Field(default=None, max_length=64)
    missed_policy: Literal["skip", "run_once"] | None = None
    overlap_policy: Literal["skip", "buffer_one", "cancel_other"] | None = None


class DraftTestIn(_In):
    """Mission 44: what to test: the definition in the editor, or a saved version of any state."""
    brand_id: str = Field(min_length=1, max_length=128)
    definition: dict[str, Any] | None = None
    automation_id: str | None = Field(default=None, max_length=64)  # with ``definition``: finds a sub-workflow loop
    version: int | None = Field(default=None, ge=1)
    topic: str | None = Field(default=None, min_length=3, max_length=200)

    @model_validator(mode="after")
    def _one(self) -> "DraftTestIn":
        if (self.definition is None) == (self.version is None) or (self.version and not self.automation_id):
            raise ValueError("give either definition, or automation_id with version")
        return self


class DraftTestOut(BaseModel):
    """The test is a production run: follow it with ``GET /sandbox/v1/production/runs/{run_id}`` or in the executions."""
    model_config = ConfigDict(extra="forbid")

    run_id: str
    run_status: str
    trigger: Literal["test"]
    test_run: Literal[True]
    brand_id: str
    pipeline: str
    topic: str
    language: str | None
    definition_sha256: str
    automation_id: str | None
    version: int | None
    routing: dict[str, Any] | None
    ceiling_microcredits: int
    warnings: list[dict[str, Any]]
    providers: Literal["mock"]
    scheduled: Literal[False]
    published: Literal[False]
    synthetic: Literal[True]


class RunDetailOut(_Out):
    run: dict[str, Any]
    status: str
    production_run_id: str | None
    stages: list[dict[str, Any]]
    progress: dict[str, Any]
    failure: dict[str, Any] | None
    controls: dict[str, Any]
    fire: dict[str, Any] | None
    timing: dict[str, Any] | None = None  # Mission 40 PB: start delay vs the nominal slot, duration (None = not reported)
    synthetic: bool  # false: made with real AI under a standing approval (Mission 45)
    published: Literal[False]


class BudgetCheckOut(BaseModel):
    """One limit that bounds one more run (Mission 40 PB): reserved = month-to-date reserved ceilings."""
    scope: Literal["account", "automation", "automation_runs_per_day", "brand", "client_credits", "client"]
    ref: str | None
    code: str
    limit: int
    reserved: int
    ceiling: int
    remaining: int
    fits: bool


class BudgetOut(_Out):
    """Budget preflight (Mission 40 PB): read-only, nothing is reserved; the execution guard runs the same checks."""
    automation_id: str
    version: int | None
    basis: Literal["approved", "test"]
    ceiling_microcredits: int | None
    checks: list[BudgetCheckOut]
    fits: bool | None
    refusal_code: str | None
    reservation: str
    synthetic: Literal[True]


class ScheduleStateOut(_Out):
    schedule: dict[str, Any]
    temporal: dict[str, Any]
    fires: list[dict[str, Any]]
    in_sync: bool
    synthetic: Literal[True]


class FireList(BaseModel):
    items: list[dict[str, Any]]
    total: int
    limit: int
    offset: int


class ReconcileOut(_Out):
    tenant_id: str
    created: int
    updated: int
    deleted: int
    absent: int
    errors: list[dict[str, Any]]
    items: list[dict[str, Any]]


class NodeChange(BaseModel):
    field: str
    kind: Literal["added", "removed", "changed"]
    model_config = ConfigDict(extra="allow")  # "from" / "to": the two values


class VersionCompareOut(_Out):
    automation_id: str
    from_version: int
    to_version: int
    from_state: str
    to_state: str
    identical: bool
    nodes: dict[str, list[dict[str, Any]]]
    edges: dict[str, list[dict[str, str]]]
    settings: list[NodeChange]
    layout_changed: list[str]


class RestoreIn(_In):
    expected_latest_version: int = Field(ge=1)


class TakeoverIn(BaseModel):
    model_config = {"extra": "forbid"}
    reason: str = Field(min_length=1, max_length=500)


class ReleaseIn(BaseModel):
    model_config = {"extra": "forbid"}
    expected_fence: int = Field(ge=0)


class TakeoverOut(BaseModel):
    tenant_id: str
    brand_id: str
    fence: int
    active: bool
    taken_by: str | None = None
    reason: str | None = None
    taken_at: str | None = None
    released_by: str | None = None
    released_at: str | None = None
    version: int
    runs_held: list[str] | None = None
    approvals_revoked: list[str] | None = None


class RunTakenOver(BaseModel):
    run_id: str
    status: str
    approval_withdrawn: bool
    message: str


def build_automation_router(svc: Any) -> APIRouter:
    autos = AutomationStore(svc.db, svc.settings)
    from brain_nexus.core.clients import target_tenant
    from brain_nexus.core.takeover import TakeoverStore

    takeovers = TakeoverStore(svc.db, autos._audit)
    r = APIRouter(prefix="/sandbox/v1/automations", tags=["automation-studio"])

    def call(fn, *a, **kw):
        try:
            return fn(*a, **kw)
        except ClientError as e:
            raise SandboxError(e.status, e.code, e.message, details=e.details) from None

    def executor_for(request: Request):
        from brain_nexus.agents.central_brain.production_b9c_dispatch import forwarded_headers
        from brain_nexus.workflows.automation.execution import make_production_executor

        return make_production_executor(svc, request.app, forwarded_headers(request.headers),
                                        getattr(request.state, "correlation_id", None))

    @r.post("/test-definition", status_code=202, response_model=DraftTestOut)
    def test_definition(body: DraftTestIn, request: Request, tenant_id: str | None = None,
                        authorization: str | None = Header(default=None)):
        """One test run with mock providers: validated like a real run, never scheduled, approved or published."""
        from brain_nexus.agents.central_brain.production_b9c import ProductionCoordinator
        from brain_nexus.agents.central_brain.production_b9c_dispatch import forwarded_headers
        from brain_nexus.workflows.automation import draft_test

        key = (request.headers.get("Idempotency-Key") or "").strip()
        if not key or len(key) > 120:
            raise SandboxError(400, "IDEMPOTENCY_KEY_REQUIRED", "Idempotency-Key header is required on POST")
        co = ProductionCoordinator(svc, request.app, forwarded_headers(request.headers))
        created, out = call(draft_test.start, autos, co, svc.principal(authorization), tenant_id, body.model_dump(), key,
                            getattr(request.state, "correlation_id", None) or key)
        return JSONResponse(status_code=202 if created else 200,
                            content=DraftTestOut.model_validate(out).model_dump(mode="json"))

    @r.get("/runs/{run_id}", response_model=RunDetailOut)
    def run_detail(run_id: str, tenant_id: str | None = None, authorization: str | None = Header(default=None)):
        return call(autos.run_detail, svc.principal(authorization, client_ok=True), tenant_id, run_id)

    @r.get("/{automation_id}/budget", response_model=BudgetOut)
    def budget(automation_id: str, tenant_id: str | None = None, account_id: str | None = None,
               authorization: str | None = Header(default=None)):
        """Mission 40 PB: would one more run be admitted by every budget (account, automation, brand, client)?"""
        return call(autos.budget, svc.principal(authorization, client_ok=True), tenant_id, automation_id,
                    account_id=account_id)

    @r.get("/{automation_id}/versions/{version}")
    def get_version(automation_id: str, version: int, tenant_id: str | None = None,
                    authorization: str | None = Header(default=None)):
        return call(autos.version, svc.principal(authorization, client_ok=True), tenant_id, automation_id, version)

    # ---- Mission 43: compare, restore, test ----
    @r.get("/{automation_id}/compare", response_model=VersionCompareOut)
    def compare_versions(automation_id: str, base: int, other: int, tenant_id: str | None = None,
                         authorization: str | None = Header(default=None)):
        return call(autos.compare_versions, svc.principal(authorization, client_ok=True), tenant_id, automation_id, base,
                    other)

    @r.post("/{automation_id}/versions/{version}/restore", status_code=201)
    def restore_version(automation_id: str, version: int, body: RestoreIn, tenant_id: str | None = None,
                        authorization: str | None = Header(default=None)):
        from brain_nexus.sandbox.multiclient_router import AutomationOut

        out = call(autos.restore_version, svc.principal(authorization), tenant_id, automation_id, version,
                   body.expected_latest_version)
        return JSONResponse(status_code=201, content=AutomationOut.model_validate(out).model_dump(mode="json"))

    @r.post("/{automation_id}/versions/{version}/test-run", status_code=202)
    def test_version(automation_id: str, version: int, request: Request, tenant_id: str | None = None,
                     authorization: str | None = Header(default=None)):
        key = request.headers.get("Idempotency-Key")
        if not key or not key.strip() or len(key) > 150:
            raise SandboxError(400, "IDEMPOTENCY_KEY_REQUIRED", "Idempotency-Key header is required on POST")
        run, created = call(autos.test_version, svc.principal(authorization), tenant_id, automation_id, version,
                            key.strip(), executor_for(request))
        from brain_nexus.sandbox.multiclient_router import RunOut

        return JSONResponse(status_code=202 if created else 200,
                            content=RunOut.model_validate(run).model_dump(mode="json"))

    @r.get("/schedules/{schedule_id}", response_model=ScheduleStateOut)
    def schedule_state(schedule_id: str, tenant_id: str | None = None,
                       authorization: str | None = Header(default=None)):
        return call(autos.schedule_state, svc.principal(authorization, client_ok=True), tenant_id, schedule_id)

    @r.patch("/schedules/{schedule_id}")
    def patch_schedule(schedule_id: str, body: SchedulePatch, tenant_id: str | None = None,
                       authorization: str | None = Header(default=None)):
        return call(autos.patch_schedule, svc.principal(authorization), tenant_id, schedule_id,
                    body.model_dump(exclude_none=True) | {"expected_version": body.expected_version})

    @r.get("/schedules/{schedule_id}/fires", response_model=FireList)
    def fires(schedule_id: str, tenant_id: str | None = None, limit: int = 50, offset: int = 0,
              authorization: str | None = Header(default=None)):
        return call(autos.fires, svc.principal(authorization, client_ok=True), tenant_id, schedule_id, limit=limit,
                    offset=offset)

    @r.post("/schedules/{schedule_id}/trigger", status_code=202)
    def trigger(schedule_id: str, request: Request, tenant_id: str | None = None,
                authorization: str | None = Header(default=None)):
        key = request.headers.get("Idempotency-Key")
        if not key or not key.strip() or len(key) > 150:
            raise SandboxError(400, "IDEMPOTENCY_KEY_REQUIRED", "Idempotency-Key header is required on POST")
        run, created = call(autos.trigger_schedule, svc.principal(authorization), tenant_id, schedule_id,
                            key.strip(), executor_for(request))
        from brain_nexus.sandbox.multiclient_router import RunOut

        return JSONResponse(status_code=202 if created else 200,
                            content=RunOut.model_validate(run).model_dump(mode="json"))

    # ---- Mission 38 central: manual takeover fence (QA501-Q01-02, G46-11; PROPOSED) --------------------------
    @r.get("/takeovers/{brand_id}", response_model=TakeoverOut)
    def takeover_state(brand_id: str, tenant_id: str | None = None, authorization: str | None = Header(default=None)):
        p = svc.principal(authorization, client_ok=True)
        return call(lambda: takeovers.get(p, target_tenant(p, tenant_id), brand_id))

    @r.post("/takeovers/{brand_id}/take", response_model=TakeoverOut)
    def take_over(brand_id: str, body: TakeoverIn, tenant_id: str | None = None,
                  authorization: str | None = Header(default=None)):
        p = svc.principal(authorization)
        return call(lambda: takeovers.take(p, target_tenant(p, tenant_id), brand_id, body.reason))

    @r.post("/runs/{run_id}/take-over", response_model=RunTakenOver)
    def take_run_over(run_id: str, body: TakeoverIn, tenant_id: str | None = None,
                      authorization: str | None = Header(default=None)):
        """One run is carried on by a person; the automation and its other runs go on (Mission 45)."""
        p = svc.principal(authorization)

        def take():
            autos.own_run(p, tenant_id, run_id)
            return takeovers.take_run(p, target_tenant(p, tenant_id), run_id, body.reason)

        return call(take)

    @r.post("/takeovers/{brand_id}/release", response_model=TakeoverOut)
    def hand_back(brand_id: str, body: ReleaseIn, tenant_id: str | None = None,
                  authorization: str | None = Header(default=None)):
        p = svc.principal(authorization)
        return call(lambda: takeovers.release(p, target_tenant(p, tenant_id), brand_id, body.expected_fence))

    @r.post("/scheduler/reconcile", response_model=ReconcileOut)
    def reconcile(tenant_id: str | None = None, authorization: str | None = Header(default=None)):
        return call(autos.reconcile, svc.principal(authorization), tenant_id)

    return r


__all__ = ["build_automation_router"]
