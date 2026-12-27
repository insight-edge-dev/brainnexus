"""Keys for a client's other systems, the addresses those systems use, and signed messages to them (Mission 45, T43, V4C24).

``/sandbox/v1/my-data/keys``  the client's administrator makes a key and withdraws it; the key itself is in one answer only
``/interface/v1``             what a key opens: one client, with a limit per minute; refused while it is switched off. It reads, and a key that
                              may can ask for a piece of content; nothing here approves, publishes or costs anything
``/sandbox/v1/my-data/messages``              addresses that hear of a change: the client's administrator asks for one and stops it
``/sandbox/v1/platform/commercial/messages``  a named person of the operator allows or refuses an address

The models of ``/interface/v1`` are a promise to systems nobody here controls: within version 1 a field is added, never changed or removed.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Header, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from brain_nexus.core.clients import ClientError
from brain_nexus.core.commercial.client_interface import ADDRESS, MAX_DAYS, MAX_PER_MINUTE, PAGE, ClientInterface
from brain_nexus.core.commercial.client_messages import ClientMessages
from brain_nexus.publishing.engine.factory import services_of
from brain_nexus.sandbox.category_router import STANDARD_ERRORS
from brain_nexus.sandbox.owner_decision_router import _call
from brain_nexus.sandbox.service import SandboxError

Auth = Header(default=None)
May = Literal["pieces", "results", "calendar", "ask"]
Format = Literal["whatsapp", "shorts", "longform", "static", "carousel"]


class InterfaceKeyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=3, max_length=80, description="the system that gets the key")
    brand_id: str | None = Field(default=None, max_length=128, description="null: every brand of the client")
    per_minute: int = Field(default=60, ge=1, le=MAX_PER_MINUTE)
    days: int = Field(default=90, ge=1, le=MAX_DAYS)
    may: list[May] = Field(default=["pieces"], min_length=1, max_length=4, description="what the key opens; it never changes afterwards")


class InterfaceKeyDay(BaseModel):
    day: str
    asked: int
    refused: int = Field(description="of these: refused because the key asked too often")


class InterfaceKey(BaseModel):
    key_id: str
    name: str
    brand_id: str | None
    brand_name: str | None
    per_minute: int
    may: list[May]
    state: Literal["works", "ended", "withdrawn", "maker_left"] = Field(description="maker_left: the person who made it is no administrator any more")
    ends_soon: bool
    used: list[InterfaceKeyDay] = Field(description="the last 30 days, days without a request left out")
    created_by: str
    created_at: str
    expires_at: str
    last_used_at: str | None
    revoked_at: str | None


class InterfaceBrand(BaseModel):
    brand_id: str
    name: str


class InterfaceMost(BaseModel):
    keys: int
    per_minute: int
    days: int


class InterfaceKeys(BaseModel):
    on: bool = Field(description="false: the operator has not switched it on; no key can be made and none opens anything")
    address: str
    items: list[InterfaceKey]
    brands: list[InterfaceBrand]
    most: InterfaceMost


class InterfaceKeyMade(InterfaceKeys):
    key: str = Field(description="shown once; only its hash is stored")


class InterfaceAbout(BaseModel):
    schema_version: Literal["1"]
    client_id: str
    brand_id: str | None = Field(description="null: the key reads every brand of the client")
    key_name: str
    expires_at: str
    per_minute: int
    left_in_this_minute: int
    reads: list[str]
    may_ask_for_content: bool


class InterfacePiece(BaseModel):
    piece_id: str
    brand_id: str
    platform: str | None
    format: str | None
    title: str
    language: str | None
    status: str
    archived: bool
    approved_for_publication: bool
    test_material: bool = Field(description="made with test material, not for publication")
    created_at: str
    updated_at: str
    scheduled_at: str | None


class InterfacePieces(BaseModel):
    schema_version: Literal["1"]
    items: list[InterfacePiece]
    more: bool = Field(description="ask again at once with next_cursor")
    complete: bool = Field(description="false: some changes are still being worked in; they come with a later request")
    next_cursor: str | None = Field(description="keep it: the next request with it brings what changed since")


class InterfaceResult(BaseModel):
    publication_id: str
    brand_id: str
    platform: str
    format: str
    title: str
    published_at: str
    period_start: str
    period_end: str
    state: Literal["measured", "running", "not_fetched", "private", "withdrawn", "no_figures"] = Field(description="no_figures: this platform gives none here")
    practice: bool = Field(description="a practice publication: it reached nobody")
    metrics: dict[str, float | None] = Field(description="null: not known, which is not zero")
    visits: int | None = Field(description="counted visits of the days; null: none were counted")
    results: int | None


class InterfaceResults(BaseModel):
    schema_version: Literal["1"]
    days: Literal[7, 30]
    items: list[InterfaceResult]
    complete: bool = Field(description="false: only the newest 500 are here")


class InterfacePlanned(BaseModel):
    entry_id: str
    brand_id: str
    platform: str
    planned_date: str
    slot_local: str
    timezone: str
    topic: str | None
    format: str | None
    status: str


class InterfaceScheduled(BaseModel):
    piece_id: str
    brand_id: str
    platform: str | None
    format: str | None
    title: str
    status: str
    scheduled_at: str


class InterfaceCalendar(BaseModel):
    model_config = ConfigDict(populate_by_name=True)
    schema_version: Literal["1"]
    from_: str = Field(alias="from")
    to: str
    planned: list[InterfacePlanned]
    scheduled: list[InterfaceScheduled]
    complete: bool


class InterfaceWishIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    brand_id: str | None = Field(default=None, min_length=1, max_length=128, description="may be left out when the key belongs to one brand")
    topic: str = Field(min_length=3, max_length=200)
    details: str | None = Field(default=None, min_length=1, max_length=4000)
    format: Format
    wanted_by: date | None = None
    language: str | None = Field(default=None, pattern=r"^[a-z]{2,3}(-[A-Za-z0-9]{2,8})?$")


class InterfaceWish(BaseModel):
    schema_version: Literal["1"]
    request_id: str
    brand_id: str
    topic: str
    format: Format
    state: Literal["waiting", "accepted", "declined", "withdrawn"] = Field(description="accepted: a person started it; that is no approval of the piece")
    reason: str | None
    piece_id: str | None
    asked_at: str
    decided_at: str | None


class MessageAddressIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=3, max_length=80, description="the system that gets the messages")
    address: str = Field(min_length=12, max_length=500, description="https, a name, no port, no question mark")
    brand_id: str | None = Field(default=None, max_length=128, description="null: every brand of the client")


class MessageAddress(BaseModel):
    target_id: str
    name: str
    address: str
    brand_id: str | None
    brand_name: str | None
    state: Literal["asked", "allowed", "refused", "stopped"]
    asked_by: str
    asked_at: str
    decided_person: str | None
    decided_reason: str | None
    decided_at: str | None
    stopped_at: str | None
    last_sent_at: str | None
    sent: int = Field(description="received in the last 30 days")
    given_up: int = Field(description="given up in the last 30 days")
    tries: int = Field(description="of the message that waits now")
    problem: str | None
    next_at: str | None


class MessageAddresses(BaseModel):
    on: bool = Field(description="false: the operator has not switched messages on; nothing is sent")
    items: list[MessageAddress]
    brands: list[InterfaceBrand]
    most: int


class SigningKey(BaseModel):
    target_id: str
    key: str


class ClientMessageAddress(MessageAddress):
    tenant_id: str
    client_name: str


class ClientMessageAddresses(BaseModel):
    on: bool
    items: list[ClientMessageAddress]


class MessageDecisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    outcome: Literal["allow", "refuse", "stop"]
    person_name: str = Field(min_length=3, max_length=120)
    reason: str = Field(min_length=5, max_length=500)


def build_client_interface_router(svc: Any) -> APIRouter:
    r = APIRouter(tags=["client-interface"], responses=STANDARD_ERRORS)
    keys, messages = ClientInterface(svc.db, svc.settings), ClientMessages(svc.db, svc.settings)
    mine, desk = "/sandbox/v1/my-data/messages", "/sandbox/v1/platform/commercial/messages"

    def who(authorization: str | None) -> Any:
        return svc.principal(authorization, client_ok=True)

    def enter(authorization: str | None, need: str | None = None) -> dict[str, Any]:
        try:
            return keys.enter(authorization, need)
        except ClientError as e:
            raise SandboxError(e.status, e.code, e.message, retryable=e.status == 429, details=e.details) from None

    @r.get("/sandbox/v1/my-data/keys", response_model=InterfaceKeys)
    def interface_keys(authorization: str | None = Auth) -> Any:
        return _call(keys.mine, who(authorization))

    @r.post("/sandbox/v1/my-data/keys", response_model=InterfaceKeyMade, status_code=201)
    def make_interface_key(body: InterfaceKeyIn, authorization: str | None = Auth) -> Any:
        return _call(keys.make, who(authorization), body.model_dump())

    @r.post("/sandbox/v1/my-data/keys/{key_id}/withdraw", response_model=InterfaceKeys)
    def withdraw_interface_key(key_id: str, authorization: str | None = Auth) -> Any:
        return _call(keys.withdraw, who(authorization), key_id)

    @r.get(f"{ADDRESS}/about", response_model=InterfaceAbout)
    def interface_about(authorization: str | None = Auth) -> Any:
        return keys.about(enter(authorization))

    @r.get(f"{ADDRESS}/pieces", response_model=InterfacePieces)
    def interface_pieces(changed_since: datetime | None = Query(default=None), cursor: str | None = Query(default=None, max_length=400),
                         limit: int = Query(default=50, ge=1, le=PAGE), authorization: str | None = Auth) -> Any:
        return _call(keys.pieces, enter(authorization, "pieces"), since=changed_since, cursor=cursor, limit=limit)

    @r.get(f"{ADDRESS}/results", response_model=InterfaceResults)
    def interface_results(request: Request, days: Literal["7", "30"] = "30", authorization: str | None = Auth) -> Any:
        return _call(keys.results, enter(authorization, "results"), services_of(request.app, svc.db, svc.settings).youtube_analytics, int(days))

    @r.get(f"{ADDRESS}/calendar", response_model=InterfaceCalendar)
    def interface_calendar(from_: Annotated[date, Query(alias="from")], to: date, authorization: str | None = Auth) -> Any:
        return _call(keys.calendar, enter(authorization, "calendar"), from_, to)

    @r.post(f"{ADDRESS}/content-requests", response_model=InterfaceWish, status_code=201, responses={200: {"description": "asked for before", "model": InterfaceWish}})
    def interface_ask(body: InterfaceWishIn, response: Response, idempotency_key: str | None = Header(default=None), authorization: str | None = Auth) -> Any:
        b = body.model_dump()
        made, wish = _call(keys.ask, enter(authorization, "ask"), {**b, "fmt": b.pop("format")}, idempotency_key)
        response.status_code = 201 if made else 200
        return wish

    @r.get(f"{ADDRESS}/content-requests/{{request_id}}", response_model=InterfaceWish)
    def interface_wish(request_id: str, authorization: str | None = Auth) -> Any:
        return _call(keys.wish, enter(authorization, "ask"), request_id)

    @r.get(mine, response_model=MessageAddresses)
    def message_addresses(authorization: str | None = Auth) -> Any:
        return _call(messages.mine, who(authorization))

    @r.post(mine, response_model=MessageAddresses, status_code=201)
    def ask_for_message_address(body: MessageAddressIn, authorization: str | None = Auth) -> Any:
        return _call(messages.ask, who(authorization), body.model_dump())

    @r.post(mine + "/{target_id}/stop", response_model=MessageAddresses)
    def stop_message_address(target_id: str, authorization: str | None = Auth) -> Any:
        return _call(messages.stop, who(authorization), target_id)

    @r.post(mine + "/{target_id}/signing-key", response_model=SigningKey)
    def show_signing_key(target_id: str, response: Response, authorization: str | None = Auth) -> Any:
        response.headers["Cache-Control"] = "no-store"
        return _call(messages.key, who(authorization), target_id)

    @r.get(desk, response_model=ClientMessageAddresses)
    def client_message_addresses(authorization: str | None = Auth) -> Any:
        return _call(messages.all, svc.principal(authorization))

    @r.post(desk + "/{tenant_id}/{target_id}", response_model=ClientMessageAddresses)
    def decide_message_address(tenant_id: str, target_id: str, body: MessageDecisionIn, authorization: str | None = Auth) -> Any:
        return _call(messages.decide, svc.principal(authorization), tenant_id, target_id, body.model_dump())

    return r


__all__ = ["build_client_interface_router"]
