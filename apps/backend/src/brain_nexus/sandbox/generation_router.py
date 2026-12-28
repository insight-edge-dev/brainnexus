"""/sandbox/v1/media/generations: real pictures, speech and presenter clips for a creative brief (Mission 44, OP-11).

* ``POST /plan``   what the brief would order, the most it can cost and every reason it cannot be ordered now. Sends
                   nothing.
* ``POST``         order it (``media.generation``): one checked piece, through the sole provider gateway, by a signed-in
                   person whose name is on the live GO. Without every activation record: 409 with the full list, never a
                   mock. The same call again returns what was already bought.
* ``GET /usage``   the requests of a brief or a production run with their cost, engine choice, execution and asset.
* ``GET /test-mode``, ``POST /test-mode/stop``: development testing (PROPOSED ADR-0072), its limits, and the stop button.
* ``GET /origins`` where stored provider media came from: by execution, or for one asset.

Internal principals only, brand scoped, publisher or brand_editor to order. Publishing stays BLOCKED.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Literal

from fastapi import APIRouter, Depends, Header, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from brain_nexus.connectors.activation_b91 import PROPOSED_BUDGET
from brain_nexus.core.authz import Principal
from brain_nexus.core.client_read import client_scope, is_reader
from brain_nexus.core.clients import ClientError, is_client_person
from brain_nexus.core.commercial.work_credits import OrderCredits, run_of_brief
from brain_nexus.core.contracts import Scope, format_utc
from brain_nexus.core.service_names import ServiceId
from brain_nexus.media import generation as gen
from brain_nexus.sandbox.provider_selection_router import TestModeOut, TestModeStop, test_mode_stop
from brain_nexus.sandbox.service import BRAND_REQUIRED, SandboxError, SandboxService
from brain_nexus.sandbox.studio_for_client import said

WRITE_ROLES = frozenset({"publisher", "brand_editor"})
BRIEF_ID = r"^bf-[0-9a-f]{16}$"
ID = r"^[A-Za-z0-9_-]{1,128}$"


class GenerationBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    brand_id: str | None = Field(default=None, max_length=128)
    brief_id: str = Field(pattern=BRIEF_ID)
    automation_id: str | None = Field(default=None, max_length=128)
    max_images: int = Field(default=6, ge=0, le=gen.MAX_IMAGES)
    max_microcredits: int = Field(ge=1, le=PROPOSED_BUDGET.max_microcredits, description="the most this piece may cost")
    confirm_spend: bool = False
    execution_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9._:-]{1,128}$",
                                     description="the workflow execution this order belongs to")
    avatar_id: str | None = Field(default=None, pattern=ID)
    presenter_voice_id: str | None = Field(default=None, pattern=ID)
    voice_ids: dict[str, str] = Field(default_factory=dict, max_length=4, description="language -> narration voice")
    retakes: dict[str, int] = Field(default_factory=dict, max_length=6,
                                    description="need id -> number of the paid replacement a person asks for")


class GenerationProblem(BaseModel):
    code: str
    detail: str
    provider_id: ServiceId | None = None
    sample_id: str | None = None


Role = Literal["artwork", "narration", "presenter", "b_roll", "motion"]


class GenerationItem(BaseModel):
    need_id: str
    role: Role
    unit_id: str | None = None
    required: bool
    provider_id: ServiceId
    status: Literal["READY", "DROPPED", "FAILED", "UNCERTAIN", "RENDERING", "NOT_SENT"]
    reason: str = ""
    model_id: ServiceId | None = None
    asset_sha256: str | None = None
    duration_ms: int | None = None
    max_microcredits: int | None = None
    replayed: bool = False
    request_key: str | None = None
    route: dict[str, Any] | None = Field(default=None, description="engine, reasons and what was passed over")


class GenerationClip(BaseModel):
    need_id: str
    role: Role
    unit_id: str | None = None
    asset_sha256: str


class GenerationSelection(BaseModel):
    artwork: str
    narration: str
    presenter: str
    presenter_audio: str


class GenerationPlannedRequest(BaseModel):
    need_id: str
    provider_id: ServiceId
    max_microcredits: int | None = None
    prepared: bool
    reason: str
    route: dict[str, Any] | None = None


class GenerationCreditLine(BaseModel):
    unit: str
    name: str
    quantity: int
    microcredits: int


class GenerationCredits(BaseModel):
    """The credits of the client this order would hold; none when it works without a subscription."""

    microcredits: int | None
    lines: list[GenerationCreditLine]
    problem: GenerationProblem | None = None


class GenerationPlanOut(BaseModel):
    brief_id: str
    ok: bool
    problems: list[GenerationProblem]
    max_microcredits: int
    requests: list[GenerationPlannedRequest]
    dropped: list[GenerationItem]
    selection: GenerationSelection
    credits: GenerationCredits | None = None
    network_calls: Literal[0] = 0


class GenerationOut(BaseModel):
    brief_id: str
    run_id: str
    status: Literal["COMPLETE", "INCOMPLETE"]
    items: list[GenerationItem]
    provider_media: dict[str, Any]
    clips: list[GenerationClip]
    max_microcredits: int
    selection: GenerationSelection
    stopped_by: str | None = None
    publish: Literal["BLOCKED"] = "BLOCKED"
    approval_effect: Literal["NONE"] = "NONE"


class GenerationUsageItem(BaseModel):
    kind: Literal["picture", "voice", "clip", "request"]
    provider_id: ServiceId
    model_id: ServiceId | None = None
    brief_id: str
    status: str
    reserved_microcredits: int | None = None
    cost_microcredits: int | None = None
    cost_status: str | None = None
    units: int | None = None
    created_at: str
    need_id: str | None = None
    role: Role | None = None
    execution_id: str | None = None
    asset_sha256: str | None = None
    route: dict[str, Any] | None = None


class GenerationProviderCost(BaseModel):
    provider_id: ServiceId
    cost_microcredits: int


class GenerationUsageOut(BaseModel):
    items: list[GenerationUsageItem]
    by_provider: list[GenerationProviderCost]
    cost_microcredits: int | None = None
    unsettled: int
    note: str
    label: str | None = Field(default=None, description="set for an internal test client: its media cannot be published")


class GenerationOrigin(BaseModel):
    request_key: str
    provider_id: ServiceId
    execution_id: str | None = None
    brief_id: str
    need_id: str
    role: Role
    route: dict[str, Any]
    asset_sha256: str | None = None
    ordered_by: str
    ordered_at: str


class GenerationOrigins(BaseModel):
    items: list[GenerationOrigin]
    label: str | None = Field(default=None, description="set for an internal test client: its media cannot be published")


def without_costs(out: dict[str, Any]) -> dict[str, Any]:
    """What was made and by which order, without what it cost: for the people of a client."""
    return {**out, "items": [{**x, "reserved_microcredits": None, "cost_microcredits": None} for x in out["items"]], "by_provider": [], "cost_microcredits": None}


def own_limit(p: Principal, s: dict[str, Any]) -> dict[str, Any]:
    """The state of the real tests as somebody signed in for a client reads it: the limit this client was given and what is left of it. The
    parts of the suppliers and the money of the whole installation are the platform's."""
    if not is_client_person(p):
        return s
    given = [x for x in s["providers"] if x["per_run_microcredits"] is not None]  # only what somebody allowed for this client
    limit = min(sum(x["limit_microcredits"] for x in given), s["total_limit_microcredits"]) if given else None
    left = min(sum(x["remaining_microcredits"] for x in given), s["total_remaining_microcredits"]) if given else None
    stopped = s["stopped"] and {**s["stopped"], "provider_id": None}
    return {**s, "providers": [], "total_limit_microcredits": limit, "total_remaining_microcredits": left, "total_spent_microcredits": None,
            "total_reserved_microcredits": None, "stopped": stopped}


def one_sum(p: Principal, out: dict[str, Any]) -> dict[str, Any]:
    """A plan or an order for the person of the client who confirms it: the whole amount stays, the amount of each order goes."""
    if not is_client_person(p):
        return out
    parts = {k: [{**x, "max_microcredits": None, "reason": said(x["reason"]), "route": said(x.get("route"))} for x in out[k]]
             for k in ("requests", "dropped", "items") if k in out}
    return {**out, **parts}


def build_generation_router(svc: SandboxService, *, gateway: Callable[[str, str], Any] | None = None,
                            choices: Callable[[GenerationBody], gen.Choices] | None = None) -> APIRouter:
    """``gateway`` (tenant, brand) and ``choices``: injectable in tests; the default is the configured gateway."""
    # the media page of a Super Admin asks here too: same audited, read-only client view as the rest of /media
    r = APIRouter(prefix="/sandbox/v1/media/generations", dependencies=[Depends(client_scope)])

    def scope(authorization: str | None, brand_id: str | None, *, write: bool = False) -> tuple[Principal, str]:
        p = svc.principal(authorization)
        if write and not (p.roles & WRITE_ROLES):
            raise SandboxError(403, "FORBIDDEN", "ordering real media needs the publisher or brand_editor role")
        if p.scope.brand_id is not None and brand_id not in (None, p.scope.brand_id):
            raise SandboxError(403, "SCOPE_DENIED", "brand is outside the authenticated scope")
        b = p.scope.brand_id or brand_id
        if not b:
            raise SandboxError(422, BRAND_REQUIRED, "brand_id is required for a multi-brand principal")
        with svc.db.scoped(p.scope.tenant_id, b) as conn:
            if conn.execute(text("SELECT 1 FROM brands WHERE brand_id=:b AND tenant_id=:t"),
                            {"b": b, "t": p.scope.tenant_id}).first() is None:
                raise SandboxError(404, "NOT_FOUND", "brand not found")
        return p, b

    def asked(body: GenerationBody, p: Principal, b: str, cid: str) -> tuple[Principal, dict[str, Any]]:
        op = Principal(actor_id=p.actor_id, roles=p.roles, human=p.human,
                       scope=Scope(tenant_id=p.scope.tenant_id, brand_id=b, property_id=p.scope.property_id))
        ch = choices(body) if choices is not None else gen.Choices(
            avatar_id=body.avatar_id, presenter_voice_id=body.presenter_voice_id, voices=body.voice_ids)
        return op, {"brief_id": body.brief_id, "max_images": body.max_images, "max_microcredits": body.max_microcredits,
                    "choices": ch, "automation_id": body.automation_id, "retakes": body.retakes, "correlation_id": cid,
                    "gateway": gateway(p.scope.tenant_id, b) if gateway is not None else None}

    def paying(p: Principal, b: str, body: GenerationBody) -> OrderCredits:
        """The order of a person is extra work of the piece its brief or its execution belongs to, or work of its own."""
        with svc.db.scoped(p.scope.tenant_id, b) as conn:
            run = run_of_brief(conn, p.scope.tenant_id, b, body.brief_id) or body.execution_id
        return OrderCredits(svc.db, p.scope.tenant_id, b, p.actor_id, run)

    def label(tenant: str) -> str | None:
        from brain_nexus.connectors import development_mode as dev

        with svc.db.scoped(tenant) as conn:
            return dev.LABEL if dev.is_internal(conn, tenant) else None

    def _refused(e: gen.GenerationRefused) -> SandboxError:
        status = 404 if e.code == "NOT_FOUND" else 503 if e.code.startswith(("MEDIA_STORE", "CLOUDINARY")) else 409
        return SandboxError(status, e.code, e.message, details={"problems": e.problems[:60], "network_calls": 0})

    @r.post("/plan", response_model=GenerationPlanOut)
    def plan(body: GenerationBody, request: Request, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p, b = scope(authorization, body.brand_id, write=True)
        op, ask = asked(body, p, b, getattr(request.state, "correlation_id", "missing-correlation-id"))
        try:
            _g, pl = gen.open_order(svc.db, svc.settings, op, confirm_spend=True, **ask)
        except gen.GenerationRefused as e:
            raise _refused(e) from e
        out = {"brief_id": body.brief_id, **pl.view(), "credits": paying(p, b, body).needed(pl)}
        if (why := (out["credits"] or {}).get("problem")) is not None:
            out |= {"ok": False, "problems": [*out["problems"], why]}
        return one_sum(p, out)

    @r.post("", response_model=GenerationOut)
    def order(body: GenerationBody, request: Request, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p, b = scope(authorization, body.brand_id, write=True)
        svc.require_client_executable(p.scope.tenant_id)  # suspended clients start nothing
        op, ask = asked(body, p, b, getattr(request.state, "correlation_id", "missing-correlation-id"))
        try:
            return one_sum(p, gen.order(svc.db, svc.settings, op, confirm_spend=body.confirm_spend,
                                        execution_id=body.execution_id or "", credits=paying(p, b, body), **ask))
        except ClientError as e:
            raise SandboxError(e.status, e.code, e.message, details=e.details or None) from e
        except gen.GenerationRefused as e:
            raise _refused(e) from e

    @r.get("/test-mode", response_model=TestModeOut)
    def test_mode(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """Development testing of this client: mode, limits, spent, reserved, left, and why it stopped."""
        from brain_nexus.connectors import development_mode as dev

        p = svc.principal(authorization)
        return own_limit(p, dev.status(svc.db, svc.settings, p.scope.tenant_id))

    @r.post("/test-mode/stop", response_model=TestModeOut)
    def stop_test(body: TestModeStop, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        """Any signed-in member of the client's team may stop, except somebody limited to one property. Starting again is the owner's typed decision."""
        from brain_nexus.connectors import development_mode as dev

        p = svc.principal(authorization)
        try:
            test_mode_stop(svc, p, body.reason)
        except ClientError as e:
            raise SandboxError(e.status, e.code, e.message) from None
        return own_limit(p, dev.status(svc.db, svc.settings, p.scope.tenant_id))

    @r.get("/usage", response_model=GenerationUsageOut)
    def usage(brief_id: str | None = Query(default=None, pattern=BRIEF_ID),
              production_run_id: str | None = Query(default=None, pattern=r"^[A-Za-z0-9-]{8,64}$"),
              brand_id: str | None = Query(default=None, max_length=128),
              authorization: str | None = Header(default=None)) -> dict[str, Any]:
        if (brief_id is None) == (production_run_id is None):
            raise SandboxError(422, "VALIDATION_FAILED", "give brief_id or production_run_id")
        p, b = scope(authorization, brand_id)
        t = p.scope.tenant_id
        ids = [brief_id] if brief_id else gen.briefs_of_run(svc.db, t, b, str(production_run_id))
        out = gen.usage(svc.db, t, b, ids)
        if is_client_person(p) and not is_reader(p):  # a platform administrator who looks at one client sees them
            out = without_costs(out)
        return {**out, "label": label(t), "items": [{**x, "created_at": format_utc(x["created_at"])} for x in out["items"]]}

    @r.get("/origins", response_model=GenerationOrigins)
    def origins(execution_id: str | None = Query(default=None, pattern=r"^[A-Za-z0-9._:-]{1,128}$"),
                asset_sha256: str | None = Query(default=None, pattern=r"^[0-9a-f]{64}$"),
                brand_id: str | None = Query(default=None, max_length=128),
                authorization: str | None = Header(default=None)) -> dict[str, Any]:
        if (execution_id is None) == (asset_sha256 is None):
            raise SandboxError(422, "VALIDATION_FAILED", "give execution_id or asset_sha256")
        p, b = scope(authorization, brand_id)
        rows = gen.links(svc.db, p.scope.tenant_id, b, execution_id=execution_id, asset_sha256=asset_sha256)
        return {"label": label(p.scope.tenant_id), "items": [{**x, "ordered_at": format_utc(x["ordered_at"]),
                                                               "execution_id": x["execution_id"] or None}
                          for x in rows]}

    return r


__all__ = ["build_generation_router"]
