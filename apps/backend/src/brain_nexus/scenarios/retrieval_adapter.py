"""Stage 2 seam: brand knowledge retrieval evidence (Batch 7 lane H).

**Integration point for Lane F** (Central Brain <-> memory retrieval). Today: ``GET /sandbox/v1/memory/search``
(brand-scoped, synthetic hash embeddings) plus, once a plan exists, the Central Brain context's ``topic_knowledge``
references (``db:memory_items``). ``brain_memory_linked`` stays False until Lane F's retrieval provenance is merged;
main then replaces :func:`plan_evidence` with Lane F's retrieval record (same return shape).
"""

from __future__ import annotations

from typing import Any

from brain_nexus.scenarios.api import Api, Identity

SOURCE = "memory_search_v1+brain_context_refs"  # Lane F at integration
BRAIN_MEMORY_LINKED = False


def search(api: Api, who: Identity, *, brand_id: str, query: str, k: int = 5) -> dict[str, Any]:
    st, body = api.get("/sandbox/v1/memory/search", who, {"q": query[:200], "k": k, "brand_id": brand_id})
    api.ok(st, body, 200)
    items = body.get("items") or []
    return {"source": SOURCE, "query": query, "hits": len(items), "real_embeddings": body.get("real_embeddings"),
            "embedder_id": body.get("embedder_id"),
            "items": [{"source_ref": (i.get("provenance") or {}).get("source_ref"), "score": i.get("score")}
                      for i in items], "synthetic": True}


def plan_evidence(execution: dict[str, Any]) -> dict[str, Any]:
    ctx = {i["key"]: i for i in (execution.get("context") or {}).get("items", [])}
    tk = ctx.get("topic_knowledge") or {}
    return {"source": SOURCE, "brain_memory_linked": BRAIN_MEMORY_LINKED, "status": tk.get("status"),
            "trust": tk.get("trust"), "knowledge_refs": list(tk.get("ref_ids") or []),
            "origin": tk.get("source")}
