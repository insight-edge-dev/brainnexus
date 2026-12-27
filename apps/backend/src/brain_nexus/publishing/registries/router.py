"""Batch 7 lane E (PROTOTYPE, sandbox): consent, destination-verification and platform link-rule registries.

| Method | Path | Who |
|---|---|---|
| POST | ``/sandbox/v1/registries/{registry}/entries`` | human ``brand_editor`` / ``publisher`` (RECORD or REVOKE) |
| POST | ``/sandbox/v1/registries/{registry}/entries/{entry_id}/review`` | human ``sandbox_approver``, never the author |
| GET | ``/sandbox/v1/registries/{registry}/entries`` | any internal principal of the brand (append-only history); a platform administrator names the client |

Client principals are refused on every endpoint. POSTs need an Idempotency-Key (replay; 409 on a different body).
An entry counts (W15) only when ACTIVE: an approved, current, non-synthetic RECORD. Nothing is published.
"""

import hashlib
import json
from typing import Any, Literal

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from brain_nexus.core.authz import Principal
from brain_nexus.core.client_read import client_scope
from brain_nexus.publishing.registries.store import RegistryError, RegistryStore
from brain_nexus.publishing.registries.uses import uses
from brain_nexus.sandbox.second_person import SecondPerson
from brain_nexus.sandbox.service import BRAND_REQUIRED, SandboxError, SandboxService

RegistryName = Literal["consent", "destination", "link_rule", "callback_source", "journey", "metric", "visit_rule", "made_public", "next_step",
                       "discovery", "audience", "origin", "platform_rules", "playlist", "page_look"]


class RegistryEntryCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    brand_id: str | None = Field(default=None, min_length=1, max_length=120)
    subject_key: str = Field(min_length=1, max_length=500)
    action: Literal["RECORD", "REVOKE"] = "RECORD"
    value: dict[str, Any] = Field(default_factory=dict, max_length=12)
    note: str | None = Field(default=None, min_length=3, max_length=1000)


class RegistryReviewCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    brand_id: str | None = Field(default=None, min_length=1, max_length=120)
    decision: Literal["approve", "reject"]
    note: str | None = Field(default=None, min_length=3, max_length=1000)


class RegistryReviewView(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["APPROVED", "REJECTED"]
    reviewer_id: str
    reviewed_at: str


class RegistryUses(BaseModel):
    """What the current entry of a page, a consent or a source is used by."""
    model_config = ConfigDict(extra="forbid")
    published: int
    waiting: int
    journeys: int
    sources: int


class RegistryEntryView(SecondPerson):
    model_config = ConfigDict(extra="forbid")
    entry_id: str
    registry: RegistryName
    subject_key: str
    action: Literal["RECORD", "REVOKE"]
    value: dict[str, Any]
    note: str | None = None
    author_id: str
    author_role: str
    synthetic: bool
    entry_sha256: str
    created_at: str
    review: RegistryReviewView | None = None
    current: bool | None = None
    status: Literal["ACTIVE", "PENDING_REVIEW", "REJECTED", "REVOCATION", "SUPERSEDED", "SYNTHETIC_NOT_COUNTED"]
    published: Literal[False] = False
    used_by: RegistryUses | None = None


class RegistryEntryList(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[RegistryEntryView]
    next_cursor: str | None = None


def build_registry_router(svc: SandboxService) -> APIRouter:
    r = APIRouter(prefix="/sandbox/v1/registries", dependencies=[Depends(client_scope)])  # a Super Admin reads one brand of a client
    store = RegistryStore(svc.db)

    def brand_of(p: Principal, brand_id: str | None) -> str:
        if p.scope.brand_id is not None and brand_id not in (None, p.scope.brand_id):
            raise SandboxError(403, "SCOPE_DENIED", "brand is outside the authenticated scope")
        b = p.scope.brand_id or brand_id
        if not b:
            raise SandboxError(422, BRAND_REQUIRED, "brand_id is required for a multi-brand principal")
        with svc.db.scoped(p.scope.tenant_id, b) as conn:
            if conn.execute(text("SELECT 1 FROM brands WHERE brand_id=:b AND tenant_id=:t"),
                            {"b": b, "t": p.scope.tenant_id}).first() is None:
                raise SandboxError(404, "NOT_FOUND", "brand not found")
        return b

    def view(v: dict[str, Any] | None, b: str, p: Principal) -> dict[str, Any]:
        if v is None:
            raise SandboxError(404, "NOT_FOUND", "registry entry not found")
        rows = store.history(p.scope.tenant_id, b, v["registry"], v["subject_key"], limit=500)
        cur = next((x for x in rows if x["entry_id"] == v["entry_id"]), None)
        shown = cur or {**v, "status": "PENDING_REVIEW"}
        store.say(p, p.scope.tenant_id, b, [shown])
        return RegistryEntryView.model_validate(shown).model_dump(mode="json")

    def idem(p: Principal, request: Request, op: str, body: BaseModel, fn):
        key = request.headers.get("Idempotency-Key")
        if not key or not key.strip():
            raise SandboxError(400, "IDEMPOTENCY_KEY_REQUIRED", "Idempotency-Key header is required on POST")
        h = hashlib.sha256(json.dumps({"op": op, "path": request.url.path, "body": body.model_dump(mode="json")},
                                      sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        with svc.state.key_lock(p.scope.tenant_id, op, key):
            prior = svc._check_idem(p, op, key, h)
            if prior is not None:
                return JSONResponse(status_code=prior[0], content=prior[1])
            try:
                result = fn()
            except RegistryError as e:
                raise SandboxError(e.status, e.code, e.message) from None
            svc._save_idem(p, op, key, h, 201, result)
            return JSONResponse(status_code=201, content=result)

    @r.post("/{registry}/entries", status_code=201, response_model=RegistryEntryView)
    def create(registry: RegistryName, body: RegistryEntryCreate, request: Request,
               authorization: str | None = Header(default=None)):
        p = svc.principal(authorization)  # client principals refused
        b = brand_of(p, body.brand_id)

        def run() -> dict[str, Any]:
            if body.action == "REVOKE":
                e = store.revoke(p, b, registry, body.subject_key, body.note)
            else:
                e = store.record(p, b, registry, body.subject_key, body.value, body.note)
            return view(e, b, p)

        return idem(p, request, f"registry_{registry}_entry", body, run)

    @r.post("/{registry}/entries/{entry_id}/review", status_code=201, response_model=RegistryEntryView)
    def review(registry: RegistryName, entry_id: str, body: RegistryReviewCreate, request: Request,
               authorization: str | None = Header(default=None)):
        p = svc.principal(authorization)
        b = brand_of(p, body.brand_id)

        def run() -> dict[str, Any]:
            cur = store.entry(p.scope.tenant_id, b, entry_id)
            if cur is None or cur["registry"] != registry:
                raise RegistryError(404, "NOT_FOUND", "registry entry not found")
            e = store.review(p, b, entry_id, "APPROVED" if body.decision == "approve" else "REJECTED", body.note)
            return view(e, b, p)

        return idem(p, request, f"registry_{registry}_review", body, run)

    @r.get("/{registry}/entries", response_model=RegistryEntryList, dependencies=[Depends(client_scope)])
    def entries(registry: RegistryName, brand_id: str | None = None, subject_key: str | None = None,
                limit: int = 100, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p = svc.principal(authorization)
        b = brand_of(p, brand_id)
        rows = store.history(p.scope.tenant_id, b, registry, subject_key, limit=limit)
        store.say(p, p.scope.tenant_id, b, rows)
        with svc.db.scoped(p.scope.tenant_id, b) as conn:
            used = uses(conn, p.scope.tenant_id, b, registry, [x["subject_key"] for x in rows if x["current"]])
        return {"items": [RegistryEntryView.model_validate({**x, "used_by": used.get(x["subject_key"]) if x["current"] else None})
                          .model_dump(mode="json") for x in rows],
                "next_cursor": None}

    return r


__all__ = ["build_registry_router", "RegistryEntryView", "RegistryEntryList"]
