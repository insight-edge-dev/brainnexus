"""/sandbox/v1/knowledge: per-brand client knowledge base (Mission 37 lane B; sandbox, pre-T00; PROPOSED).

Thin HTTP surface over the **existing** memory services; every rule stays where it already lives:

* ``POST /documents``   a human, brand-scoped writer ingests a document into ``memory_chunks`` through
  ``MemoryIntelligence.ingest`` (chunked, hashed, provenance, embedded). Human-origin chunks start ``PENDING``, those of an editor of the brand ``APPROVED``.
* ``POST /chunks/{chunk_id}/review``  an **independent** human ``brand_editor`` approves/rejects a chunk
  (``MemoryIntelligence.review`` refuses self-review and machine reviewers). Only APPROVED chunks support claims.
* ``POST /items``       a human ``brand_editor`` adds a trusted brand knowledge item (guideline, tone, audience,
  knowledge) through ``BrandMemory.add_knowledge``.
* ``GET  ``             the brand's knowledge items and chunks with their review state (paged).

Brand isolation is the existing forced-RLS brand predicate plus ``authorize_brand``: a principal can only address its
own brand. Client principals read nothing here (internal memory). Untrusted/model input is never accepted as human.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from brain_nexus.core.authz import AuthError, why_not_property
from brain_nexus.core.client_read import client_scope, own_brand
from brain_nexus.core.clients import ClientError, row
from brain_nexus.sandbox.service import SandboxError


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DocumentIn(_In):
    brand_id: str = Field(min_length=1, max_length=128)
    title: str = Field(min_length=3, max_length=200)
    content: str = Field(min_length=20, max_length=40_000)
    source_ref: str = Field(min_length=3, max_length=300)
    domain: Literal["general", "brand", "audience", "performance", "financial"] = "brand"
    topic: str | None = Field(default=None, min_length=3, max_length=200)
    tags: list[str] = Field(default_factory=list, max_length=30)


class ReviewIn(_In):
    brand_id: str = Field(min_length=1, max_length=128)
    decision: Literal["APPROVED", "REJECTED"]
    note: str = Field(min_length=3, max_length=500)


class ItemIn(_In):
    brand_id: str = Field(min_length=1, max_length=128)
    kind: Literal["knowledge", "guideline", "tone", "audience"]
    title: str = Field(min_length=3, max_length=200)
    content: str = Field(min_length=3, max_length=4000)
    source_ref: str = Field(min_length=3, max_length=300)
    topic: str | None = Field(default=None, min_length=3, max_length=200)
    tags: list[str] = Field(default_factory=list, max_length=30)
    # Mission 45 (contract K03): what the person knows about the entry; all optional
    confidence: Literal["low", "medium", "high"] | None = None
    confidence_reason: str | None = Field(default=None, max_length=500)
    expires_at: datetime | None = None
    replaces: uuid.UUID | None = None


class WithdrawIn(_In):
    brand_id: str = Field(min_length=1, max_length=128)
    reason: str = Field(min_length=3, max_length=500)


class IngestOut(BaseModel):
    brand_id: str
    chunk_ids: list[str]
    duplicates: int
    approval_state: str


class ReviewOut(BaseModel):
    chunk_id: str
    review_id: str
    decision: str


class ItemOut(BaseModel):
    item_id: str
    brand_id: str
    kind: str


class KnowledgeOut(BaseModel):
    brand_id: str
    items: list[dict[str, Any]]
    chunks: list[dict[str, Any]]
    chunks_total: int
    pending_review: int


def _tags(topic: str | None, tags: list[str]) -> tuple[str, ...]:
    out = list(tags)
    if topic:
        from brain_nexus.scenarios.inprocess import memory_tags

        out += list(memory_tags(topic))
    return tuple(dict.fromkeys(t[:64] for t in out if t))


def build_knowledge_router(svc: Any) -> APIRouter:
    from brain_nexus.memory.brand_memory import BrandMemory, Facts
    from brain_nexus.memory.intelligence import EDITOR_ROLE, MemoryIntelligence

    # a Super Admin reads one client's brand here (GET only, audited: core/client_read.py)
    r = APIRouter(prefix="/sandbox/v1/knowledge", tags=["knowledge-base"], dependencies=[Depends(client_scope)])

    def run(fn, *a, **kw):
        try:
            return fn(*a, **kw)
        except AuthError as e:
            raise SandboxError(403, e.code.value, e.message) from None
        except ValueError as e:
            raise SandboxError(422, "VALIDATION_FAILED", str(e)[:300]) from None

    def brand_principal(authorization: str | None, brand_id: str):
        try:
            p = own_brand(svc.db, svc.principal(authorization), brand_id)  # a person of the whole client
        except ClientError as e:
            raise SandboxError(e.status, e.code, e.message) from None
        if p.scope.brand_id != brand_id:
            raise SandboxError(403, "SCOPE_DENIED", "the knowledge base needs a principal scoped to this brand")
        return p

    def own_record(p: Any, table: Literal["memory_items", "memory_chunks"], key: Any) -> None:
        """Mission 46: somebody limited to one property changes only what is known to belong to it; an unknown id is not found later."""
        if p.scope.property_id is None or key is None:
            return
        with svc.db.scoped(p.scope.tenant_id, p.scope.brand_id) as conn:
            col = "item_id" if table == "memory_items" else "chunk_id"
            r = conn.execute(text(f"SELECT property_id FROM {table} WHERE {col}=:i AND brand_id=:b"),
                             {"i": key, "b": p.scope.brand_id}).first()
        if r is not None and (why := why_not_property(p, r[0])) is not None:
            raise SandboxError(403, "SCOPE_DENIED", why)

    @r.post("/documents", status_code=201, response_model=IngestOut)
    def ingest(body: DocumentIn, authorization: str | None = Header(default=None)):
        p = brand_principal(authorization, body.brand_id)
        if not p.human:
            raise SandboxError(403, "HUMAN_REQUIRED", "document ingestion here is a human action")
        res = run(MemoryIntelligence(svc.db, svc.settings).ingest, p, body.brand_id, f"{body.title}. {body.content}",
                  source_kind="brand_document", source_ref=body.source_ref, origin="human", domain=body.domain, property_id=p.scope.property_id,
                  tags=_tags(body.topic, body.tags))
        return {"brand_id": body.brand_id, "chunk_ids": [str(c) for c in res.chunk_ids],
                "duplicates": len(res.duplicates) if hasattr(res, "duplicates") else 0,
                "approval_state": "APPROVED" if EDITOR_ROLE in p.roles else "PENDING"}  # as ``ingest`` stores it

    @r.post("/chunks/{chunk_id}/review", response_model=ReviewOut)
    def review(chunk_id: str, body: ReviewIn, authorization: str | None = Header(default=None)):
        p = brand_principal(authorization, body.brand_id)
        try:
            cid = uuid.UUID(chunk_id)
        except ValueError:
            raise SandboxError(404, "NOT_FOUND", "chunk not found") from None
        own_record(p, "memory_chunks", cid)
        rid = run(MemoryIntelligence(svc.db, svc.settings).review, p, body.brand_id, cid, body.decision, body.note)
        return {"chunk_id": chunk_id, "review_id": str(rid), "decision": body.decision}

    @r.post("/items", status_code=201, response_model=ItemOut)
    def add_item(body: ItemIn, authorization: str | None = Header(default=None)):
        p = brand_principal(authorization, body.brand_id)
        if not p.human:
            raise SandboxError(403, "HUMAN_REQUIRED", "trusted brand knowledge is added by a human editor")
        own_record(p, "memory_items", body.replaces)
        iid = run(BrandMemory(svc.db).add_knowledge, p, body.brand_id, kind=body.kind, title=body.title,
                  content=body.content, source_ref=body.source_ref, tags=_tags(body.topic, body.tags), supersedes=body.replaces,
                  facts=Facts(body.confidence, body.confidence_reason, body.expires_at))
        return {"item_id": str(iid), "brand_id": body.brand_id, "kind": body.kind}

    @r.post("/items/{item_id}/withdraw", response_model=ItemOut)
    def withdraw(item_id: uuid.UUID, body: WithdrawIn, authorization: str | None = Header(default=None)):
        """Mission 45: from this moment no new run reads the entry. It stays in the history, with the reason."""
        p = brand_principal(authorization, body.brand_id)
        if not p.human:
            raise SandboxError(403, "HUMAN_REQUIRED", "brand knowledge is withdrawn by a person")
        if "brand_editor" not in p.roles:
            raise SandboxError(403, "FORBIDDEN", "withdrawing brand knowledge needs the brand editor role")
        own_record(p, "memory_items", item_id)
        gone = run(BrandMemory(svc.db).retract_knowledge, p, body.brand_id, item_id=item_id, reason=body.reason,
                   source_ref=f"withdrawn by {p.actor_id}"[:300])
        if gone is None:
            raise SandboxError(404, "NOT_FOUND", "no entry in force with this id in this brand")
        return {"item_id": str(gone), "brand_id": body.brand_id, "kind": "withdrawn"}

    @r.get("", response_model=KnowledgeOut)
    def list_kb(brand_id: str, limit: int = 50, offset: int = 0, authorization: str | None = Header(default=None)):
        p = brand_principal(authorization, brand_id)
        lim, off = max(1, min(limit, 200)), max(0, offset)
        with svc.db.scoped(p.scope.tenant_id, brand_id) as conn:
            items = [row(x) for x in conn.execute(text(
                "SELECT m.item_id, m.kind, m.title, m.status, m.trust, m.source_ref, m.created_at, m.confidence,"
                " m.confidence_reason, m.expires_at, m.retention_rule, left(m.content, 300) AS preview, m.version, CASE"
                " WHEN m.status = 'retracted' THEN 'withdrawn' WHEN EXISTS (SELECT 1 FROM memory_items n WHERE n.supersedes ="
                " m.item_id AND n.kind = m.kind) THEN 'replaced' WHEN m.expires_at <= now() THEN 'expired' ELSE 'in_use' END"
                " AS state FROM memory_items m WHERE brand_id=:b AND kind IN ('knowledge','guideline','tone','audience') ORDER BY created_at DESC"
                " LIMIT 200"), {"b": brand_id}).mappings()]
            total = conn.execute(text("SELECT count(*) FROM memory_chunks WHERE brand_id=:b"), {"b": brand_id}).scalar()
            pending = conn.execute(text("SELECT count(*) FROM memory_chunks c WHERE brand_id=:b AND approval_state="
                                        "'PENDING' AND NOT EXISTS (SELECT 1 FROM memory_chunk_reviews r WHERE"
                                        " r.chunk_id=c.chunk_id)"), {"b": brand_id}).scalar()
            chunks = [row(x) for x in conn.execute(text(
                "SELECT c.chunk_id, c.chunk_index, left(c.content, 300) AS preview, c.source_ref, c.actor_id,"
                " c.domain, c.approval_state, c.trust, c.created_at, (SELECT r.decision FROM memory_chunk_reviews r"
                " WHERE r.chunk_id=c.chunk_id ORDER BY r.created_at DESC LIMIT 1) AS review_decision FROM"
                " memory_chunks c WHERE c.brand_id=:b ORDER BY c.created_at DESC LIMIT :l OFFSET :o"),
                {"b": brand_id, "l": lim, "o": off}).mappings()]
            MemoryIntelligence.say(conn, p, chunks)
        return {"brand_id": brand_id, "items": items, "chunks": chunks, "chunks_total": total or 0,
                "pending_review": pending or 0}

    return r
