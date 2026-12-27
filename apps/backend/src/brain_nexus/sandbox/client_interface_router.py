"""Keys for a client's other systems, and the addresses those systems read (Mission 45, T43, V4C24, first part).

``/sandbox/v1/my-data/keys``  the client's administrator makes a key and withdraws it; the key itself is in one answer only
``/interface/v1``             what a key opens: read only, one client, with a limit per minute; refused while it is switched off

The models of ``/interface/v1`` are a promise to systems nobody here controls: within version 1 a field is added, never changed or removed.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Header, Query
from pydantic import BaseModel, ConfigDict, Field

from brain_nexus.core.clients import ClientError
from brain_nexus.core.commercial.client_interface import ADDRESS, MAX_DAYS, MAX_PER_MINUTE, PAGE, ClientInterface
from brain_nexus.sandbox.category_router import STANDARD_ERRORS
from brain_nexus.sandbox.owner_decision_router import _call
from brain_nexus.sandbox.service import SandboxError

Auth = Header(default=None)


class InterfaceKeyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=3, max_length=80, description="the system that gets the key")
    brand_id: str | None = Field(default=None, max_length=128, description="null: every brand of the client")
    per_minute: int = Field(default=60, ge=1, le=MAX_PER_MINUTE)
    days: int = Field(default=90, ge=1, le=MAX_DAYS)


class InterfaceKey(BaseModel):
    key_id: str
    name: str
    brand_id: str | None
    brand_name: str | None
    per_minute: int
    state: Literal["works", "ended", "withdrawn"]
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


def build_client_interface_router(svc: Any) -> APIRouter:
    r = APIRouter(tags=["client-interface"], responses=STANDARD_ERRORS)
    keys = ClientInterface(svc.db, svc.settings)

    def who(authorization: str | None) -> Any:
        return svc.principal(authorization, client_ok=True)

    def enter(authorization: str | None) -> dict[str, Any]:
        try:
            return keys.enter(authorization)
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
        return _call(keys.pieces, enter(authorization), since=changed_since, cursor=cursor, limit=limit)

    return r


__all__ = ["build_client_interface_router"]
