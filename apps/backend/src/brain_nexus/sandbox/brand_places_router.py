"""``/sandbox/v1/factory/places`` and ``/factory/measured`` (Mission 45, O61-O65): how many pieces of a brand are made at the same
time, measured from the stored runs, proposed by the capacity review and in force after a second person approved it."""

from __future__ import annotations

import hashlib
import json
import uuid
from typing import Annotated, Any, Callable, Literal

from fastapi import APIRouter, Header, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field

from brain_nexus.agents.central_brain.contracts import AgentFactoryParams, CapacityLimitsIn, FactoryTargetIn, WorkloadSampleIn
from brain_nexus.core import brand_places as BP
from brain_nexus.core.authz import Principal, is_client
from brain_nexus.core.clients import ClientError
from brain_nexus.core.guardian.capacity import memory_used
from brain_nexus.sandbox import models as m
from brain_nexus.sandbox.service import SandboxError, SandboxService
from brain_nexus.workflows.automation.places import limits

Hours = Literal[6, 24, 72]


def _number(v: Any) -> Any:
    """An address carries text: "24" is 24."""
    return int(v) if isinstance(v, str) and v.isdigit() else v


class PlacesEntry(BaseModel):
    places_id: str
    places: int
    places_before: int
    execution_id: str
    approval_id: str
    decided_by: str
    since: str
    ended_at: str | None
    ended_by: str | None
    end_reason: str | None


class PlacesWindow(BaseModel):
    window_start: str
    minutes: int
    workers: int
    arrivals: int
    completed: int
    failed: int
    backlog_end: int
    sla_misses: int = Field(description="work on them began more than two hours after they arrived")


class BrandPlaces(BaseModel):
    brand_id: str
    in_force: int
    client_limit: int
    current: PlacesEntry | None = Field(description="the approved number in force; null: only the limit of the client counts")
    earlier: list[PlacesEntry]
    running: int
    waiting: int
    hours: int
    windows: list[PlacesWindow]
    per_place_hour: float | None = Field(description="pieces one place makes in an hour, from how long the finished runs took")


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")
    brand_id: str = Field(min_length=1, max_length=128)


class MeasuredReviewIn(_In):
    hours: Hours = 24
    longest_wait_minutes: int = Field(ge=1, le=1440, description="how long a piece may wait before the work on it begins")
    provider_pieces_per_hour: int | None = Field(default=None, ge=1, le=100_000, description=(
        "what the accounts at the providers allow, from the contract; not known: the number is never raised"))


class PlacesEndIn(_In):
    reason: str = Field(min_length=5, max_length=500)


def add(r: APIRouter, svc: SandboxService, brand_of: Callable[[Principal, str | None], str], roles: frozenset[str],
        summary: Callable[..., dict[str, Any]]) -> None:
    def team(authorization: str | None) -> Principal:
        p = svc.principal(authorization)
        if is_client(p):
            raise SandboxError(403, "FORBIDDEN", "only people of the team see this")
        return p

    def said(fn: Callable[[], Any]) -> Any:
        try:
            return fn()
        except ClientError as e:
            raise SandboxError(e.status, e.code, e.message, details=e.details) from None

    @r.get("/places", response_model=BrandPlaces)
    def places(brand_id: str | None = None, hours: Annotated[Hours, BeforeValidator(_number)] = 24,
               authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = team(authorization)
        b = brand_of(p, brand_id)
        with svc.db.scoped(p.scope.tenant_id, b) as conn:
            return said(lambda: BP.view(conn, p.scope.tenant_id, b, hours))

    @r.post("/places/end", response_model=BrandPlaces)
    def end(body: PlacesEndIn, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = team(authorization)
        b = brand_of(p, body.brand_id)
        said(lambda: BP.end(svc.db, svc.settings, p, p.scope.tenant_id, b, body.reason))
        with svc.db.scoped(p.scope.tenant_id, b) as conn:
            return BP.view(conn, p.scope.tenant_id, b, 24)

    @r.post("/measured", status_code=202, response_model=m.AgentFactoryResult)
    def measured(body: MeasuredReviewIn, request: Request, authorization: str | None = Header(default=None)):
        """A capacity review of figures this server counted itself. Its approval takes effect in the queue."""
        p = team(authorization)
        if not (p.roles & roles):
            raise SandboxError(403, "FORBIDDEN", "the review needs the publisher or brand_editor role")
        b, t = brand_of(p, body.brand_id), p.scope.tenant_id
        key = (request.headers.get("Idempotency-Key") or "").strip()
        if not key:
            raise SandboxError(400, "IDEMPOTENCY_KEY_REQUIRED", "Idempotency-Key header is required on POST")
        h = hashlib.sha256(json.dumps(body.model_dump(mode="json"), sort_keys=True).encode()).hexdigest()
        with svc.state.key_lock(t, "factory_measured", key):
            prior = svc._check_idem(p, "factory_measured", key, h)
            if prior is not None:
                return JSONResponse(status_code=prior[0], content=prior[1])
            with svc.db.scoped(t, b) as conn:
                w, v = BP.windows(conn, t, b, body.hours), BP.view(conn, t, b, body.hours)
            used, last = memory_used(), v["current"]["since"] if v["current"] else None
            w[-1]["memory_peak_pct"] = used  # measured now; earlier windows say nothing about the memory
            params = AgentFactoryParams(
                trigger="persistent_backlog", summary=f"Counted from the stored runs of the last {body.hours} hours", target_role_id=BP.ROLE,
                samples=tuple(WorkloadSampleIn(**x) for x in w), target=FactoryTargetIn(metric="queue_age_minutes",
                                                                                      value=body.longest_wait_minutes),
                # every place may use an equal share of the memory of the server
                limits=CapacityLimitsIn(current_workers=min(64, v["in_force"]), max_workers=min(64, v["client_limit"]),
                                        account_quota_per_hour=body.provider_pieces_per_hour,
                                        memory_per_worker_pct=round(100 / limits()["places"], 2), memory_ceiling_pct=95.0,
                                        benchmark_tasks_per_worker_hour=v["per_place_hour"],
                                        last_scale_change_at=f"{last[:16]}Z" if last else None),
                measured="stored_runs")
            _, view = svc._brain_call(svc.brain.submit_agent_factory, p, b, params, key,
                                      getattr(request.state, "correlation_id", None) or str(uuid.uuid4()))
            out = summary(view)
            svc._save_idem(p, "factory_measured", key, h, 202, out)
            return JSONResponse(status_code=202, content=out)


__all__ = ["add"]
