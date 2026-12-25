"""/sandbox/v1/memory: read-only brand memory intelligence views (batch 6 lane H; sandbox).

GET ``/search`` (ranked items with provenance + verification), ``/feedback``, ``/learning``, ``/proposals``,
``/jobs``. The brand is always the authenticated principal's brand (a different ``brand_id`` is refused). Nothing is
written, embedded by a provider or applied: the query is embedded by the local SYNTHETIC hashing embedder; real
embedding requests are DISABLED. Client principals are refused (internal memory records).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, Header, Query
from pydantic import BaseModel, ConfigDict

from brain_nexus.core.authz import AuthError, Principal
from brain_nexus.core.client_read import client_scope, is_whole_client, own_brand
from brain_nexus.core.clients import ClientError
from brain_nexus.core.contracts import format_utc
from brain_nexus.memory.embeddings import REAL_EMBEDDINGS_ENABLED
from brain_nexus.memory.intelligence import DOMAINS, MemoryIntelligence
from brain_nexus.sandbox.service import BRAND_REQUIRED, SandboxError, SandboxService


class MemoryList(BaseModel):
    model_config = ConfigDict(extra="forbid")

    brand_id: str
    items: list[dict[str, Any]]
    real_embeddings: Literal["DISABLED", "ENABLED"]
    embedder_id: str
    synthetic: bool


def _wire(v: Any) -> Any:
    if isinstance(v, datetime):
        return format_utc(v)
    if isinstance(v, uuid.UUID):
        return str(v)
    if isinstance(v, dict):
        return {k: _wire(x) for k, x in v.items()}
    if isinstance(v, list | tuple):
        return [_wire(x) for x in v]
    return v


def build_memory_router(svc: SandboxService) -> APIRouter:
    # a Super Admin reads one client's brand here (GET only, audited: core/client_read.py)
    r = APIRouter(prefix="/sandbox/v1/memory", dependencies=[Depends(client_scope)])
    mi = MemoryIntelligence(svc.db, svc.settings)

    def scope(authorization: str | None, brand_id: str | None) -> tuple[Principal, str]:
        p = svc.principal(authorization)  # client principals refused
        try:
            p = own_brand(svc.db, p, brand_id)  # a person of the whole client, in the brand the page names
        except ClientError as e:
            raise SandboxError(e.status, e.code, e.message) from None
        if is_whole_client(p):
            raise SandboxError(422, BRAND_REQUIRED, "brand_id is required for a multi-brand principal")
        if p.scope.brand_id is None:
            raise SandboxError(403, "FORBIDDEN", "memory views need a brand-scoped principal")
        if brand_id not in (None, p.scope.brand_id):
            raise SandboxError(403, "FORBIDDEN", "cross-brand memory access denied")
        return p, p.scope.brand_id

    def out(brand: str, items: list[dict[str, Any]]) -> dict[str, Any]:
        return {"brand_id": brand, "items": _wire(items),
                "real_embeddings": "ENABLED" if REAL_EMBEDDINGS_ENABLED else "DISABLED",
                "embedder_id": mi.embedder.embedder_id, "synthetic": True}

    def guarded(fn):
        try:
            return fn()
        except AuthError as e:
            raise SandboxError(403, e.code.value, e.message) from e
        except ValueError as e:
            raise SandboxError(422, "VALIDATION_FAILED", str(e)) from e

    @r.get("/search", response_model=MemoryList)
    def search(q: str = Query(min_length=1, max_length=500), k: int = Query(5, ge=1, le=50),
               domain: str | None = None, verified_only: bool = False, brand_id: str | None = None,
               authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p, b = scope(authorization, brand_id)
        if domain is not None and domain not in DOMAINS:
            raise SandboxError(422, "VALIDATION_FAILED", "unknown memory domain")
        return out(b, guarded(lambda: mi.search(p, b, q, k, domain=domain, verified_only=verified_only)))

    @r.get("/feedback", response_model=MemoryList)
    def feedback(topic: str | None = None, brand_id: str | None = None,
                 authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p, b = scope(authorization, brand_id)
        return out(b, guarded(lambda: mi.feedback(p, b, topic=topic)))

    @r.get("/learning", response_model=MemoryList)
    def learning(brand_id: str | None = None, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p, b = scope(authorization, brand_id)
        return out(b, guarded(lambda: mi.learning_summary(p, b)))

    @r.get("/proposals", response_model=MemoryList)
    def proposals(brand_id: str | None = None, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p, b = scope(authorization, brand_id)
        return out(b, guarded(lambda: mi.proposals(p, b)))

    @r.get("/jobs", response_model=MemoryList)
    def jobs(brand_id: str | None = None, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p, b = scope(authorization, brand_id)
        return out(b, guarded(lambda: mi.jobs(p, b)))

    return r


__all__ = ["build_memory_router", "MemoryList"]
