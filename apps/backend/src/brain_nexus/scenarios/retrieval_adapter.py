"""Stage 2/3 seam: brand knowledge retrieval evidence (Batch 7 lane H; connected to Lane F).

* :func:`search`: ``GET /sandbox/v1/memory/search`` (brand-scoped, synthetic hash embeddings).
* :func:`plan_evidence`: Lane F's retrieval provenance from the Central Brain execution view. It reads the context
  item ``memory_evidence`` (``db:memory_chunks+memory_embeddings``; chunk ids, hashes, usage
  ``claim_support | context_only``) and, for W12/W09/W08 at finalize, ``result.memory_evidence`` (claim-support ids
  cited by the draft, grounding quality, prior-content duplicates). Only human-APPROVED, non-model chunks are
  ``claim_support``. Model-origin or unapproved memory is context only. Lane F gives W06 the context item only, and
  W10 gets neither. The execution view exposes the context item's status/source/trust but not its value, so the
  per-chunk detail comes from ``result.memory_evidence`` where Lane F records it.
"""

from __future__ import annotations

from typing import Any

from brain_nexus.scenarios.api import Api, Identity

SOURCE = "lane_f_memory_evidence+memory_search_v1"
BRAIN_MEMORY_LINKED = True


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
    me = ctx.get("memory_evidence") or {}
    ev = me.get("value") or {}
    items = ev.get("items") or []
    res = (execution.get("result") or {}).get("memory_evidence") or {}
    return {"source": SOURCE, "brain_memory_linked": BRAIN_MEMORY_LINKED,
            "topic_knowledge": {"status": tk.get("status"), "refs": len(tk.get("ref_ids") or []),
                                "mem_refs": [r for r in (tk.get("ref_ids") or []) if str(r).startswith("mem:")]},
            "memory_evidence": {
                "present": bool(me), "status": me.get("status"), "trust": me.get("trust"), "origin": me.get("source"),
                "evidence_sha256": ev.get("evidence_sha256"), "kept": len(items),
                "claim_support_ids": list(ev.get("claim_support_ids") or []),
                "items": [{"chunk_id": i.get("chunk_id"), "usage": i.get("usage"), "reason": i.get("reason"),
                           "origin": (i.get("provenance") or {}).get("origin"),
                           "approval": (i.get("provenance") or {}).get("approval"),
                           "verified_financial_knowledge": i.get("verified_financial_knowledge")} for i in items],
                "quality": ev.get("quality")},
            "result_memory_evidence": {
                "present": bool(res), "claim_support_ids": res.get("claim_support_ids", []),
                "items": [{"chunk_id": i.get("chunk_id"), "usage": i.get("usage"), "origin": i.get("origin"),
                           "verification": i.get("verification"), "source_ref": i.get("source_ref"),
                           "verified_financial_knowledge": i.get("verified_financial_knowledge")}
                          for i in res.get("items", [])],
                "cited_memory_ids": res.get("cited_memory_ids", []), "quality": res.get("quality"),
                "draft_memory_state": res.get("draft_memory_state"),
                # Final mission fm-3-brain: duplicate detection (exact hash / near cosine) of objective and draft.
                "prior_content_duplicates": res.get("prior_content_duplicates") or {}}}
