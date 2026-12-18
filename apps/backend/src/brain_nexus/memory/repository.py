"""Per-brand memory repository (PROTOTYPE).

Two independent layers deny cross-brand access:
  1. application: ``authorize_brand`` (exact tenant + brand from the authenticated principal)
  2. database: FORCE RLS policy ``tenant_id = app.tenant_id AND brand_id = app.brand_id``;
     the transaction claim is set from the principal, never from caller input.
Cross-brand sharing is disabled (no grant mechanism exists). Untrusted input is stored as
``quarantined`` and excluded from retrieval.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import text

from brain_nexus.core.authz import Principal, authorize_brand
from brain_nexus.infra.db import Database
from brain_nexus.infra.models import EMBEDDING_DIM


def _vec(v: list[float]) -> str:
    if len(v) != EMBEDDING_DIM:
        raise ValueError(f"embedding must have {EMBEDDING_DIM} dims")
    return "[" + ",".join(repr(float(x)) for x in v) + "]"


@dataclass
class MemoryRepository:
    db: Database

    def put(self, p: Principal, brand_id: str, content: str, embedding: list[float], trusted: bool) -> uuid.UUID:
        authorize_brand(p, p.scope.tenant_id, brand_id)
        item_id = uuid.uuid4()
        with self.db.scoped(p.scope.tenant_id, p.scope.brand_id) as conn:
            conn.execute(
                text(
                    "INSERT INTO memory_items (item_id, tenant_id, brand_id, property_id, content, embedding, trust)"
                    " VALUES (:i, :t, :b, :p, :c, CAST(:e AS vector), :tr)"
                ),
                {"i": item_id, "t": p.scope.tenant_id, "b": brand_id, "p": p.scope.property_id, "c": content,
                 "e": _vec(embedding), "tr": "trusted" if trusted else "quarantined"},
            )
        return item_id

    def search(self, p: Principal, brand_id: str, query: list[float], k: int = 5) -> list[dict]:
        authorize_brand(p, p.scope.tenant_id, brand_id)
        with self.db.scoped(p.scope.tenant_id, p.scope.brand_id) as conn:
            rows = conn.execute(
                text(
                    "SELECT item_id, brand_id, content, embedding <-> CAST(:q AS vector) AS distance"
                    " FROM memory_items WHERE brand_id = :b AND trust = 'trusted'"
                    " ORDER BY distance LIMIT :k"
                ),
                {"q": _vec(query), "b": brand_id, "k": k},
            ).mappings().all()
        return [dict(r) for r in rows]
