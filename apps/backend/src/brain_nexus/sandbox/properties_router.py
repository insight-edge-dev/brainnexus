"""Properties of a brand, the launch of a client, access per brand and property, and downloads (Mission 45; tasks T16, T17, T42).

| Route (under ``/sandbox/v1/clients/{tenant_id}``) | Who |
|---|---|
| ``GET  /launch``, ``/properties``, ``/properties/{id}``, ``/properties/{id}/dry-run`` | everybody of the client, for the brands and properties open to them |
| ``POST /brands/{brand_id}/properties``, ``PATCH /properties/{id}``, ``PUT …/switches``, ``POST …/switches/decision``, ``PUT …/routes``, ``POST …/routes/{id}/evidence``, ``POST …/status`` | a human administrator of the client or of the platform; activation, switching on again and evidence: another one than the person who asked |
| ``POST /properties/{id}/destinations``, ``POST …/destinations/{id}/decision`` | proposed by an administrator, editor or publisher; decided by another person |
| ``GET/PUT /team/{actor_id}/access``, ``POST …/access/{grant_id}/withdraw`` | an administrator, never for themselves (reading: also the person) |
| ``GET  /brands/{brand_id}/basics`` | everybody of the client, for the brands open to them |
| ``GET  /export`` | everybody of the client except a person who may only look |

Nothing here starts work, publishes, connects an account or calls a provider.
"""

from __future__ import annotations

import uuid
from datetime import date
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Header, Response
from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict, Field

from brain_nexus.core.access_grants import AccessStore
from brain_nexus.core.brand_basics import BrandBasics
from brain_nexus.core.client_export import ClientExport
from brain_nexus.core.clients import ClientError
from brain_nexus.core.properties import PropertyStore
from brain_nexus.sandbox.multiclient_router import STANDARD_ERRORS
from brain_nexus.sandbox.second_person import SecondPerson
from brain_nexus.sandbox.service import SandboxError

Function = Literal["research", "content", "publishing", "analytics", "seo", "website", "cta"]
Kind = Literal["branded", "generic", "adjacent"]
Presence = Literal["website", "social_only", "independent_media"]
Status = Literal["draft", "requested", "active", "paused", "archived"]
AccessRole = Literal["viewer", "analyst", "approver", "editor", "publisher", "full"]
Purpose = Literal["website", "article", "contact_form", "community", "shop", "booking", "other"]
Action = Literal["publish", "read_analytics", "reply"]
Mode = Literal["off", "manual", "automatic"]
Language = Annotated[str, Field(pattern=r"^[a-z]{2,3}(-[A-Za-z]{4})?(-[A-Z]{2})?$")]
Region = Annotated[str, Field(pattern=r"^([A-Z]{2}(-[A-Z0-9]{1,3})?|worldwide)$")]
Id = Annotated[str, Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_.:-]+$")]
Reason = Field(min_length=3, max_length=500)


def _day(v: str) -> str:
    return date.fromisoformat(v).isoformat()


Day = Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}$"), AfterValidator(_day)]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class PropertyIdentity(_In):
    description: str | None = Field(default=None, max_length=1000)
    audience: str | None = Field(default=None, max_length=500)
    tone: str | None = Field(default=None, max_length=300)
    niche: str | None = Field(default=None, max_length=200)
    disclosure: str | None = Field(default=None, max_length=500)


class PropertyGoal(_In):
    metric: str = Field(min_length=2, max_length=120)
    target: float = Field(ge=0, le=10**12)
    unit: str = Field(min_length=1, max_length=40)
    days: int = Field(ge=7, le=730)
    owner: Id | None = None  # the member of the team who answers for it
    due_on: Day | None = None


class PropertyRights(_In):
    basis: Literal["owned", "licensed", "mixed", "unknown"] = "unknown"
    holder: str | None = Field(default=None, max_length=200)
    reference: str | None = Field(default=None, max_length=300)
    note: str | None = Field(default=None, max_length=500)


class PropertyFields(_In):
    kind: Kind | None = None
    presence: Presence | None = None
    identity: PropertyIdentity | None = None
    languages: list[Language] | None = Field(default=None, max_length=20)
    regions: list[Region] | None = Field(default=None, max_length=50)
    goals: list[PropertyGoal] | None = Field(default=None, max_length=12)
    approvers: list[Id] | None = Field(default=None, max_length=20)
    rights: PropertyRights | None = None
    regulated: bool | None = None


class PropertyIn(PropertyFields):
    name: str = Field(min_length=2, max_length=120)
    copy_from: Id | None = None


class PropertyPatch(PropertyFields):
    expected_version: int = Field(ge=0)
    name: str | None = Field(default=None, min_length=2, max_length=120)


class SwitchesIn(_In):
    expected_version: int = Field(ge=0)
    switches: dict[Function, bool] = Field(min_length=1)
    reason: str = Reason


class SwitchDecisionIn(_In):
    expected_version: int = Field(ge=0)
    decision: Literal["confirm", "return"]
    reason: str = Reason


class PropertyStep(_In):
    expected_version: int = Field(ge=0)
    step: Literal["request", "activate", "return", "pause", "archive"]
    reason: str = Reason
    confirms_who_runs_it: bool = Field(default=False, description="activate: this person read the words that could not be compared and confirms them")


class DestinationIn(_In):
    url: str = Field(min_length=11, max_length=990, pattern=r"^https://\S+$")
    label: str = Field(min_length=1, max_length=120)
    purpose: Purpose


class DestinationDecision(_In):
    expected_version: int = Field(ge=0)
    decision: Literal["approve", "refuse", "withdraw"]
    note: str | None = Field(default=None, max_length=500)


class PropertyRouteIn(_In):
    platform: str = Field(min_length=1, max_length=40)
    account_id: Id
    format: str = Field(min_length=1, max_length=60)
    action: Action
    mode: Mode = "off"
    expected_version: int | None = Field(default=None, ge=0)


class RouteEvidenceIn(_In):
    expected_version: int = Field(ge=0)
    step: Literal["declare", "verify", "reset"]
    reference: str | None = Field(default=None, min_length=3, max_length=300)


class DestinationOut(SecondPerson):
    destination_id: str
    url: str
    label: str
    purpose: Purpose
    state: Literal["proposed", "approved", "refused", "withdrawn"]
    proposed_by: str
    proposed_at: str
    decided_by: str | None
    decided_at: str | None
    note: str | None
    version: int
    covers: str = Field(description="what an approval of this address holds for, in words")


class PropertyRoute(SecondPerson):
    route_id: str
    platform: str
    account_id: str | None
    account_name: str | None
    account_status: str | None
    account_connected: bool
    format: str
    action: Action
    mode: Mode
    evidence_state: Literal["none", "declared", "verified"]
    evidence_ref: str | None
    evidence_by: str | None
    evidence_at: str | None
    created_by: str
    updated_by: str
    updated_at: str
    version: int


class PropertyEvent(BaseModel):
    event: str
    actor_id: str
    version: int
    detail: dict[str, Any]
    created_at: str


class PropertyMay(BaseModel):
    edit: bool
    request: bool
    activate: bool
    confirm_switches: bool
    propose_destination: bool
    decide_destination: bool


class SwitchRequest(BaseModel):
    functions: list[Function]
    reason: str
    asked_by: str
    asked_at: str


class PropertyRow(BaseModel):
    property_id: str
    brand_id: str
    brand_name: str | None
    slug: str
    name: str
    kind: Kind
    status: Status
    risk_class: str
    presence: Presence
    identity: PropertyIdentity
    languages: list[str]
    regions: list[str]
    goals: list[PropertyGoal]
    approvers: list[str]
    rights: PropertyRights
    switches: dict[Function, bool]
    carried_over: bool
    version: int
    created_by: str | None
    created_at: str
    updated_by: str | None
    updated_at: str
    requested_by: str | None
    requested_at: str | None
    activated_by: str | None
    activated_at: str | None


class PropertyItem(PropertyRow):
    approved_destinations: int
    open_destinations: int
    working_routes: int


class PropertyList(BaseModel):
    items: list[PropertyItem]
    total: int


class NamedPerson(BaseModel):
    actor_id: str
    name: str


class PropertyOut(PropertyRow, SecondPerson):
    destinations: list[DestinationOut]
    routes: list[PropertyRoute]
    history: list[PropertyEvent]
    switch_request: SwitchRequest | None
    people: list[NamedPerson] = Field(default=[], description="the people this answer mentions; somebody outside the team is missing")
    may: PropertyMay


class PropertyCheck(BaseModel):
    key: str
    label: str
    ok: bool
    detail: str


class DryRunFunction(BaseModel):
    function: Function
    label: str
    wanted: bool
    would_run: bool
    result: str


class DryRunRoute(BaseModel):
    route_id: str
    platform: str
    account: str | None
    format: str
    action: Action
    mode: Mode
    result: str


class PropertyDryRun(BaseModel):
    property_id: str
    version: int
    status: Status
    ready: bool
    checks: list[PropertyCheck]
    functions: list[DryRunFunction]
    routes: list[DryRunRoute]
    client_active: bool
    changed_anything: Literal[False]
    to_confirm: str | None = Field(default=None, description="words about who runs it that nobody could compare; who activates confirms them")


class BrandPoint(BaseModel):
    key: Literal["audience", "voice", "niche", "pillars", "look", "strategy", "approval", "workflows", "schedule", "logo", "presenter"]
    label: str
    state: Literal["set", "standard", "open"]  # standard: nothing chosen, the detail says what applies
    detail: str


class BrandBasicsOut(BaseModel):
    brand_id: str
    name: str
    items: list[BrandPoint]
    ready: int


class LaunchBrand(BaseModel):
    brand_id: str
    name: str
    status: str


class LaunchProperty(SecondPerson):
    property_id: str
    brand_id: str
    brand_name: str | None
    name: str
    kind: Kind
    status: Status
    version: int
    requested_by: str | None
    missing: list[str]
    from_form: str | None = None  # the approved brand form (its run) this property was made from


class ClientLaunch(BaseModel):
    tenant_id: str
    client_name: str
    client_status: str
    brands: list[LaunchBrand]
    max_brands: int | None
    properties: list[LaunchProperty]
    may_edit: bool


class PlaceFormat(BaseModel):
    key: str
    label: str
    possible: bool  # something here can send it, and the platform is on
    sent: bool
    goes_out_as: list[str]


class PlacePlatform(BaseModel):
    platform: str
    label: str
    kind: Literal["posting", "search"]
    on: bool
    planned: int
    why_off: str | None
    formats: list[PlaceFormat]


class PlaceProperty(BaseModel):
    property_id: str
    brand_id: str
    brand_name: str
    name: str
    kind: str
    status: Status


class PlaceWay(BaseModel):
    account_id: str | None
    account_name: str | None
    format: str
    mode: Mode
    evidence_state: Literal["none", "declared", "verified"]


class PlaceCell(BaseModel):
    property_id: str
    platform: str
    accounts: int
    state: Literal["PLATFORM_OFF", "NO_ACCOUNT", "OFF", "MANUAL", "AUTOMATIC"]
    ways: list[PlaceWay]


class PlaceMap(BaseModel):
    """Every property on every platform (QA501-Q03-04). A place that is off stays listed."""

    tenant_id: str
    properties: list[PlaceProperty]
    platforms: list[PlacePlatform]
    cells: list[PlaceCell]


class AccessGrantIn(_In):
    brand_id: Id
    property_id: Id | None = None
    role: AccessRole
    expires_at: AwareDatetime | None = None


class MemberAccessIn(_In):
    expected_version: int = Field(ge=0)
    grants: list[AccessGrantIn] = Field(max_length=100)
    include_new_brands: bool = False
    include_role: AccessRole | None = None
    access_expires_at: AwareDatetime | None = None
    reason: str = Reason


class AccessWithdrawIn(_In):
    reason: str = Reason


class AccessGrant(BaseModel):
    grant_id: str
    brand_id: str
    brand_name: str
    property_id: str | None
    role: AccessRole
    source: Literal["person", "new_brand"]
    expires_at: str | None
    created_by: str
    created_at: str
    revoked_at: str | None
    revoked_by: str | None
    revoked_reason: str | None
    state: Literal["active", "ended", "withdrawn"]


class OnlyProperty(BaseModel):
    brand_id: str
    property_id: str
    name: str


class MemberAccess(BaseModel):
    actor_id: str
    display_name: str
    roles: list[str]
    brand_id: str | None
    status: str
    version: int
    access_mode: Literal["all", "selected"]
    whole_client: bool
    include_new_brands: bool
    include_role: AccessRole | None
    access_expires_at: str | None
    ended: bool
    possible_roles: list[AccessRole]
    grants: list[AccessGrant]
    only_property: OnlyProperty | None = Field(description="the account itself is limited to this property; no grant goes beyond it")


def build_properties_router(svc: Any) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1/clients/{tenant_id}", tags=["properties"], responses=STANDARD_ERRORS)
    basics = BrandBasics(svc.db, svc.settings)
    props, access, export = (PropertyStore(svc.db, svc.settings), AccessStore(svc.db, svc.settings),
                             ClientExport(svc.db, svc.settings))

    def call(fn: Any, *a: Any, **kw: Any) -> Any:
        try:
            return fn(*a, **kw)
        except ClientError as e:
            raise SandboxError(e.status, e.code, e.message, details=e.details) from None

    # ---- launch and properties ---------------------------------------------------------------------------------------
    @r.get("/launch", response_model=ClientLaunch)
    def launch(tenant_id: str, authorization: str | None = Header(default=None)):
        return call(props.launch, svc.principal(authorization, client_ok=True), tenant_id)

    @r.get("/brands/{brand_id}/basics", response_model=BrandBasicsOut)
    def brand_basics(tenant_id: str, brand_id: str, authorization: str | None = Header(default=None)):
        """What is stored about the brand itself, and what applies where nothing was chosen. Reads only."""
        return call(basics.get, svc.principal(authorization, client_ok=True), tenant_id, brand_id)

    @r.get("/places", response_model=PlaceMap)
    def places(tenant_id: str, brand_id: str | None = None, authorization: str | None = Header(default=None)):
        """The whole map of places: each property on each platform. Reads only."""
        return call(props.places, svc.principal(authorization, client_ok=True), tenant_id, brand_id)

    @r.get("/properties", response_model=PropertyList)
    def list_properties(tenant_id: str, brand_id: str | None = None, authorization: str | None = Header(default=None)):
        items = call(props.list, svc.principal(authorization, client_ok=True), tenant_id, brand_id)
        return {"items": items, "total": len(items)}

    @r.post("/brands/{brand_id}/properties", status_code=201, response_model=PropertyOut)
    def create_property(tenant_id: str, brand_id: str, body: PropertyIn, authorization: str | None = Header(default=None)):
        return call(props.create, svc.principal(authorization), tenant_id, brand_id, body.model_dump(exclude_none=True))

    @r.get("/properties/{property_id}", response_model=PropertyOut)
    def get_property(tenant_id: str, property_id: str, authorization: str | None = Header(default=None)):
        return call(props.get, svc.principal(authorization, client_ok=True), tenant_id, property_id)

    @r.patch("/properties/{property_id}", response_model=PropertyOut)
    def update_property(tenant_id: str, property_id: str, body: PropertyPatch, authorization: str | None = Header(default=None)):
        return call(props.update, svc.principal(authorization), tenant_id, property_id, body.model_dump(exclude_none=True))

    @r.put("/properties/{property_id}/switches", response_model=PropertyOut)
    def set_switches(tenant_id: str, property_id: str, body: SwitchesIn, authorization: str | None = Header(default=None)):
        return call(props.switch, svc.principal(authorization), tenant_id, property_id, body.model_dump())

    @r.post("/properties/{property_id}/switches/decision", response_model=PropertyOut)
    def decide_switches(tenant_id: str, property_id: str, body: SwitchDecisionIn, authorization: str | None = Header(default=None)):
        """Another administrator confirms or returns the request to switch functions of an active property on."""
        return call(props.decide_switches, svc.principal(authorization), tenant_id, property_id, body.model_dump())

    @r.get("/properties/{property_id}/dry-run", response_model=PropertyDryRun)
    def dry_run(tenant_id: str, property_id: str, authorization: str | None = Header(default=None)):
        """What activation would do. Changes nothing and starts nothing."""
        return call(props.dry_run, svc.principal(authorization, client_ok=True), tenant_id, property_id)

    @r.post("/properties/{property_id}/status", response_model=PropertyOut)
    def move(tenant_id: str, property_id: str, body: PropertyStep, authorization: str | None = Header(default=None)):
        return call(props.move, svc.principal(authorization), tenant_id, property_id, body.model_dump())

    @r.post("/properties/{property_id}/destinations", status_code=201, response_model=PropertyOut)
    def propose(tenant_id: str, property_id: str, body: DestinationIn, authorization: str | None = Header(default=None)):
        return call(props.propose_destination, svc.principal(authorization), tenant_id, property_id, body.model_dump())

    @r.post("/properties/{property_id}/destinations/{destination_id}/decision", response_model=PropertyOut)
    def decide(tenant_id: str, property_id: str, destination_id: uuid.UUID, body: DestinationDecision,
               authorization: str | None = Header(default=None)):
        return call(props.decide_destination, svc.principal(authorization), tenant_id, property_id, destination_id, body.model_dump())

    @r.put("/properties/{property_id}/routes", response_model=PropertyOut)
    def set_route(tenant_id: str, property_id: str, body: PropertyRouteIn, authorization: str | None = Header(default=None)):
        return call(props.set_route, svc.principal(authorization), tenant_id, property_id, body.model_dump())

    @r.post("/properties/{property_id}/routes/{route_id}/evidence", response_model=PropertyOut)
    def evidence(tenant_id: str, property_id: str, route_id: uuid.UUID, body: RouteEvidenceIn,
                 authorization: str | None = Header(default=None)):
        return call(props.route_evidence, svc.principal(authorization), tenant_id, property_id, route_id, body.model_dump())

    # ---- access of a person ------------------------------------------------------------------------------------------
    @r.get("/team/{actor_id}/access", response_model=MemberAccess)
    def get_access(tenant_id: str, actor_id: str, authorization: str | None = Header(default=None)):
        return call(access.get, svc.principal(authorization, client_ok=True), tenant_id, actor_id)

    @r.put("/team/{actor_id}/access", response_model=MemberAccess)
    def set_access(tenant_id: str, actor_id: str, body: MemberAccessIn, authorization: str | None = Header(default=None)):
        return call(access.set, svc.principal(authorization), tenant_id, actor_id, body.model_dump())

    @r.post("/team/{actor_id}/access/{grant_id}/withdraw", response_model=MemberAccess)
    def withdraw(tenant_id: str, actor_id: str, grant_id: uuid.UUID, body: AccessWithdrawIn,
                 authorization: str | None = Header(default=None)):
        return call(access.withdraw, svc.principal(authorization), tenant_id, actor_id, grant_id, body.reason)

    # ---- downloads ---------------------------------------------------------------------------------------------------
    @r.get("/export", response_class=Response, responses={200: {"content": {"text/csv": {}}}})
    def download(tenant_id: str, what: Literal["content", "figures", "properties"], brand_id: str | None = None,
                 month: str | None = None, authorization: str | None = Header(default=None)):
        """A CSV file with the brands open to the person. ``content`` and ``figures`` cover one month."""
        name, data = call(export.csv, svc.principal(authorization, client_ok=True), tenant_id, what, brand_id=brand_id, month=month)
        return Response(content=data, media_type="text/csv; charset=utf-8", headers={
            "Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff"})

    return r


__all__ = ["build_properties_router"]
