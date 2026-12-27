"""``/sandbox/v1/platform/resellers`` (Mission 45, CA44-V4C24): who a reseller is, how the application looks for the people of its clients, and
which client belongs to it. Platform administrators only (``core.resellers``). ``GET /portal/look/preview``: the logo the caller's own client sees."""

from __future__ import annotations

from datetime import date
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Header, Path, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from brain_nexus.core.contracts import UtcTimestamp
from brain_nexus.core.resellers import Resellers, own_logo
from brain_nexus.media import artifacts, media_jobs
from brain_nexus.media.store import AssetCorrupted, AssetNotFound, MediaStoreError
from brain_nexus.sandbox.category_router import STANDARD_ERRORS
from brain_nexus.sandbox.owner_decision_router import _call
from brain_nexus.sandbox.service import SandboxError

UUID = r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
Id = Annotated[str, Path(pattern=UUID)]
Colour = Annotated[str, StringConstraints(pattern=r"^#[0-9A-Fa-f]{6}$")]
Note = Annotated[str, StringConstraints(strip_whitespace=True, min_length=10, max_length=1000)]
Tenant = Annotated[str, StringConstraints(min_length=1, max_length=128)]


class ResellerLogo(BaseModel):
    brand_id: str
    reference_id: str
    title: str
    held_because: str | None = Field(description="why it is not shown now; null: it is shown")


class ResellerLogoChoice(ResellerLogo):
    brand: str


class ResellerLook(BaseModel):
    version: int
    shown_name: str
    button_colour: str | None
    accent_colour: str | None
    logo: ResellerLogo | None
    sender_name: str | None
    sender_address: str | None = Field(description="only recorded: nothing is sent from it")
    note: str
    recorded_by: str
    recorded_at: UtcTimestamp


class ResellerClient(BaseModel):
    assignment_id: str
    tenant_id: str
    client: str
    starts_on: date
    ends_on: date | None = Field(description="the last day; null: without an end")
    state: Literal["planned", "in_force", "over", "ended"]
    note: str
    assigned_by: str
    ended_at: UtcTimestamp | None
    ended_because: str | None
    ended_by: str | None


class Reseller(BaseModel):
    reseller_id: str
    name: str
    home_tenant_id: str | None
    home: str | None = Field(description="the reseller's own client account; its brand assets hold the logo")
    note: str
    recorded_by: str
    recorded_at: UtcTimestamp
    look: ResellerLook | None
    clients: list[ResellerClient]


class ClientName(BaseModel):
    tenant_id: str
    name: str


class ResellerBoard(BaseModel):
    resellers: list[Reseller]
    clients: list[ClientName]


class ResellerLogos(BaseModel):
    logos: list[ResellerLogoChoice]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ResellerIn(_In):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]
    home_tenant_id: Tenant | None = None
    note: Note


class LogoIn(_In):
    brand_id: Annotated[str, StringConstraints(min_length=1, max_length=128)]
    reference_id: Annotated[str, StringConstraints(pattern=UUID)]


class ResellerLookIn(_In):
    shown_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=40)]
    button_colour: Colour | None = None
    accent_colour: Colour | None = None
    logo: LogoIn | None = None
    sender_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=80)] | None = None
    sender_address: Annotated[str, StringConstraints(max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")] | None = None
    expected_version: int = Field(ge=0, description="the version on the page; 0: there was none")
    note: Note


class ResellerClientIn(_In):
    tenant_id: Tenant
    starts_on: date
    ends_on: date | None = None
    note: Note


class ResellerClientEndIn(_In):
    note: Note


def build_resellers_router(svc: Any) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1", tags=["platform"], responses=STANDARD_ERRORS)
    store = Resellers(svc.db, svc.settings)
    base = "/platform/resellers"

    @r.get(base, response_model=ResellerBoard)
    def resellers(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return _call(store.view, svc.principal(authorization))

    @r.post(base, response_model=ResellerBoard, status_code=201)
    def record(body: ResellerIn, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return _call(store.record, svc.principal(authorization), **body.model_dump())

    @r.get(base + "/{reseller_id}/logos", response_model=ResellerLogos)
    def logos(reseller_id: Id, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return {"logos": _call(store.logos, svc.principal(authorization), reseller_id)}

    @r.post(base + "/{reseller_id}/looks", response_model=ResellerBoard, status_code=201)
    def look(body: ResellerLookIn, reseller_id: Id, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return _call(store.set_look, svc.principal(authorization), reseller_id, **body.model_dump())

    @r.post(base + "/{reseller_id}/clients", response_model=ResellerBoard, status_code=201)
    def assign(body: ResellerClientIn, reseller_id: Id, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return _call(store.assign, svc.principal(authorization), reseller_id, **body.model_dump())

    @r.post(base + "/{reseller_id}/clients/{assignment_id}/end", response_model=ResellerBoard)
    def end(body: ResellerClientEndIn, reseller_id: Id, assignment_id: Id, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        return _call(store.end, svc.principal(authorization), reseller_id, assignment_id, note=body.note)

    @r.get("/portal/look/preview", response_class=Response, responses={200: {"content": {"image/png": {}}}})
    def own(authorization: str | None = Header(default=None)) -> Response:
        """The caller names nothing: the logo follows from the own client, and the answer says nothing about where it comes from."""
        t, b, sha = _call(own_logo, svc.db, svc.principal(authorization, client_ok=True).scope.tenant_id)
        try:
            st = media_jobs.job_store(db=svc.db, owner_check=lambda tt, bb, s: artifacts.access_state(svc.db, tt, bb, s))
            if st is None:
                raise SandboxError(503, "MEDIA_STORE_NOT_CONFIGURED", "no place to store files is set up")
            data = st.get(t, b, sha)
        except (artifacts.AccessRefused, AssetNotFound, AssetCorrupted, MediaStoreError, ValueError):
            raise SandboxError(404, "NOT_FOUND", "there is no logo") from None
        return Response(data, media_type="image/png", headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})

    return r


__all__ = ["build_resellers_router"]
