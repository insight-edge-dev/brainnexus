"""Central Brain retrieval adapter over brand memory intelligence (batch 7 lane F; sandbox, pre-T00).

``BrainMemoryRetrieval.evidence(...)`` is what the Central Brain context engine calls while it assembles a run's
context (W12 WhatsApp, W09 Shorts, W08 long-form, W06 standard pipeline: every whatsapp/youtube objective). It returns
one JSON-safe *memory evidence* record, or ``None`` when the brand has no relevant memory (then the context, its
version hash and every step input stay exactly as before).

Rules (deterministic code; tests in ``tests/test_b7f_*.py``):
* Scope: ``authorize_brand`` + FORCE RLS ``tenant + brand`` + property (brand-wide or the principal's property only).
* Context-aware: the query is built from the objective's topic and keywords; candidates must carry one of the
  objective's topic tags (the same tag semantics as ``memory_items`` knowledge) *and* reach ``MIN_RELEVANCE`` after
  ranking (relevance, recency, approval, origin trust: ``ranking.rank``).
* One embedding space: the embedder's space must be registered and usable (``spaces.require_usable``) and similarity
  is computed only against embeddings of that space.
* Live only: quarantined/untrusted, revoked, expired and rejected chunks are never candidates (``intelligence._LIVE``).
* Approved knowledge only for claims: an item is ``claim_support`` only if it is human-APPROVED (``VERIFIED``), not
  model-origin, and not prior content. Everything else is ``context_only`` with a reason. Model-origin or unapproved
  items are therefore never verified financial knowledge (``verified_financial_knowledge`` is false for them).
* Provenance: every item carries chunk id, content/normalized/document SHA-256, source, origin, approval and space;
  ``evidence_sha256`` digests the ordered (chunk id, content hash, usage) list.
* Prior content: near/exact duplicates of the objective (and, at finalize, of the draft) among this brand's prior
  ``content`` chunks are flagged (advisory; a human decides).
* Feedback: per-topic learning summary (human/system feedback only) and the topic's ``PROPOSED`` optimization
  proposals (read-only; nothing is applied).
* Retrieved text is data: an optional ``screen`` callable drops instruction-like text before it can reach a prompt.
All vectors are synthetic (local hashing embedder): nothing here is evidence for a gate.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from textwrap import shorten
from typing import Any

from sqlalchemy import text

from brain_nexus.core.authz import Principal, authorize_brand
from brain_nexus.core.contracts import format_utc
from brain_nexus.infra.db import Database
from brain_nexus.memory import search, semantic
from brain_nexus.memory.embeddings import Embedder, SyntheticHashingEmbedder, normalize, sha256, vec_literal
from brain_nexus.memory.intelligence import _EFFECTIVE, _LIVE, NEAR_DUPLICATE_DISTANCE
from brain_nexus.memory.ranking import rank, verification
from brain_nexus.memory.revocation import chunk_not_tombstoned
from brain_nexus.memory.spaces import require_usable

MIN_RELEVANCE = 0.10  # sandbox default for run context (candidates are already topic-tag gated); not owner policy
MAX_ITEMS = 6
MAX_CLAIM_POINTS = 3
EVIDENCE_VERSION = "b7f.memory_evidence.v1"


def topic_slugs(topic: str, keywords: Sequence[str]) -> tuple[str, ...]:
    """Feedback topic keys an objective can match (``^[a-z][a-z0-9_]{0,63}$``)."""
    def slug(s: str) -> str:
        return re.sub(r"_+", "_", re.sub(r"[^a-z0-9]+", "_", s.lower())).strip("_")[:64]

    kws = [k for k in keywords if k]
    cands = [slug(topic), *(slug(k) for k in kws), *(slug(f"{a}_{b}") for a, b in zip(kws, kws[1:]))]
    return tuple(dict.fromkeys(c for c in cands if c and c[0].isalpha()))


def _digest(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


@dataclass
class BrainMemoryRetrieval:
    db: Database
    embedder: Embedder = field(default_factory=SyntheticHashingEmbedder)
    clock: Callable[[], datetime] = field(default=lambda: datetime.now(timezone.utc))
    min_relevance: float = MIN_RELEVANCE
    max_items: int = MAX_ITEMS
    max_claim_points: int = MAX_CLAIM_POINTS

    # ---- prior content --------------------------------------------------------------------------------------
    def similar_content(self, p: Principal, brand_id: str, candidate: str,
                        threshold: float = NEAR_DUPLICATE_DISTANCE) -> list[dict[str, Any]]:
        """Exact (normalized hash) / near (cosine distance <= threshold) duplicates of ``candidate`` among this
        brand's prior ``content`` chunks (one space; revoked excluded; quarantined drafts included: duplicate checks
        are not knowledge retrieval)."""
        authorize_brand(p, p.scope.tenant_id, brand_id)
        if not candidate.strip():
            return []
        qb = self.embedder.embed([candidate])
        qvec, nh = qb.vectors[0], sha256(normalize(candidate))
        with self.db.scoped(p.scope.tenant_id, brand_id) as conn:
            require_usable(conn, self.embedder.embedder_id, len(qvec), qb.synthetic)
            rows = conn.execute(text(
                "SELECT c.chunk_id, c.normalized_sha256, c.content_sha256, c.source_ref, c.created_at,"
                " (e.embedding <=> CAST(:q AS vector)) AS d"
                " FROM memory_chunks c JOIN memory_embeddings e ON e.chunk_id = c.chunk_id AND e.space_id = :s"
                " WHERE c.brand_id = :b AND c.source_kind = 'content'"
                " AND (c.property_id IS NULL OR c.property_id = :prop)"
                " AND NOT EXISTS (SELECT 1 FROM memory_revocations v WHERE v.chunk_id = c.chunk_id)"
                " AND " + chunk_not_tombstoned("c") +  # M38 lane I
                " ORDER BY d, c.chunk_id LIMIT 20"),
                {"q": vec_literal(qvec, len(qvec)), "s": self.embedder.embedder_id, "b": brand_id,
                 "prop": p.scope.property_id}).mappings().all()
        out = []
        for r in rows:
            exact = r["normalized_sha256"] == nh
            if exact or float(r["d"]) <= threshold:
                out.append({"chunk_id": str(r["chunk_id"]), "kind": "exact" if exact else "near",
                            "distance": round(float(r["d"]), 6), "content_sha256": r["content_sha256"],
                            "source_ref": r["source_ref"], "created_at": format_utc(r["created_at"])})
        return out

    # ---- feedback -------------------------------------------------------------------------------------------
    @staticmethod
    def _feedback(conn: Any, brand_id: str, topics: tuple[str, ...]) -> tuple[list[dict], list[dict]]:
        if not topics:
            return [], []
        learning = conn.execute(text(
            "SELECT topic, count(*) AS events, avg(score) AS mean_score,"
            " count(*) FILTER (WHERE signal = 'positive') AS positive,"
            " count(*) FILTER (WHERE signal = 'negative') AS negative, bool_or(synthetic) AS synthetic"
            " FROM memory_feedback WHERE brand_id = :b AND topic = ANY(:t) AND origin <> 'model'"
            " GROUP BY topic ORDER BY topic"), {"b": brand_id, "t": list(topics)}).mappings().all()
        props = conn.execute(text(
            "SELECT proposal_id, kind, title, status, auto_apply, synthetic, evidence->>'topic' AS topic"
            " FROM memory_proposals WHERE brand_id = :b AND evidence->>'topic' = ANY(:t)"
            " ORDER BY created_at DESC, proposal_id LIMIT 10"), {"b": brand_id, "t": list(topics)}).mappings().all()
        return ([{**dict(r), "mean_score": None if r["mean_score"] is None else round(float(r["mean_score"]), 4)}
                 for r in learning],
                [{**dict(r), "proposal_id": str(r["proposal_id"])} for r in props])

    # ---- the context record ---------------------------------------------------------------------------------
    def evidence(self, p: Principal, brand_id: str, *, topic: str, keywords: Sequence[str], tags: Sequence[str],
                 objective_text: str, financial: bool, screen: Callable[[str], bool] | None = None,
                 now: datetime | None = None) -> dict[str, Any] | None:
        authorize_brand(p, p.scope.tenant_id, brand_id)
        at = now or self.clock()
        topics = topic_slugs(topic, keywords)
        with self.db.scoped(p.scope.tenant_id, brand_id) as conn:
            has_chunks = conn.execute(text("SELECT EXISTS (SELECT 1 FROM memory_chunks WHERE brand_id = :b)"),
                                      {"b": brand_id}).scalar_one()
            learning, proposals = self._feedback(conn, brand_id, topics)
        if not has_chunks and not learning and not proposals:
            return None  # empty memory: the run's context is exactly what it was before this adapter existed
        words = [w for w in f"{topic} {' '.join(keywords)}".split() if w]
        query = " ".join(dict.fromkeys(words)).strip() or objective_text  # topic words first, then keywords
        qb = self.embedder.embed([query])
        qvec = qb.vectors[0]
        cands: list[dict[str, Any]] = []
        space = None
        near = semantic.look(self.db, None, p, brand_id, query, levels=("brand",)) if has_chunks else semantic.off("NOT_INDEXED")
        if has_chunks:
            with self.db.scoped(p.scope.tenant_id, brand_id) as conn:
                space = require_usable(conn, self.embedder.embedder_id, len(qvec), qb.synthetic)
                asked = search.Query.of(query, search.terms_in_force(conn))
                first = [*near.ids("brand_chunk"), *search.candidates(
                    conn, "memory_chunks", asked, _LIVE, {"b": brand_id, "now": at, "prop": p.scope.property_id}, alias="c")]
                cands = [dict(r) for r in conn.execute(text(
                    "SELECT * FROM (SELECT c.chunk_id, c.property_id, c.content, c.content_sha256, c.normalized_sha256,"
                    " c.document_sha256, c.chunk_index, c.source_kind, c.source_ref, c.actor_id, c.origin, c.model_id,"
                    " c.domain, c.tags, c.created_at, c.expires_at, c.synthetic, e.space_id,"
                    f" {_EFFECTIVE} AS approval, e.synthetic AS embedding_synthetic,"
                    " (e.embedding <=> CAST(:q AS vector)) AS distance"
                    " FROM memory_chunks c JOIN memory_embeddings e ON e.chunk_id = c.chunk_id AND e.space_id = :s"
                    f" WHERE {_LIVE} AND (c.tags && CAST(:tags AS text[]) OR c.chunk_id = ANY(CAST(:first AS uuid[])))) x"
                    " WHERE x.approval <> 'REJECTED' ORDER BY (x.chunk_id = ANY(CAST(:first AS uuid[]))) DESC, x.distance, x.chunk_id LIMIT :n"),
                    {"b": brand_id, "now": at, "prop": p.scope.property_id, "q": vec_literal(qvec, len(qvec)),
                     "s": self.embedder.embedder_id, "tags": list(dict.fromkeys(tags)),
                     "first": first, "n": self.max_items * 4 + len(first)}).mappings()]
            # Mission 44: what a chunk answers of the topic; one that carries none of its tags must answer enough of it
            kept = []
            for c, m in zip(cands, asked.rate(cands), strict=True):
                close = near.closeness("brand_chunk", str(c["chunk_id"]), semantic.item_text(None, c["content"]))
                rel = semantic.blend(search.relevance(m, 1.0 - float(c["distance"])), close)
                if rel >= search.GROUNDS or set(c["tags"] or ()) & set(tags):
                    kept.append({**c, "distance": 1.0 - rel})
            cands = kept
        ranked = [r for r in rank(cands, at, self.max_items * 4) if r["ranking"]["relevance"] >= self.min_relevance]
        items, screened = [], []
        for r in ranked:
            if screen is not None and screen(r["content"]):
                screened.append(str(r["chunk_id"]))
                continue
            ver = verification(r["approval"])
            if r["source_kind"] == "content":
                usage, why = "context_only", "prior content is history, not knowledge"
            elif ver != "VERIFIED":
                usage, why = "context_only", f"not human-approved ({r['approval']}): UNVERIFIED"
            elif r["origin"] == "model":
                usage, why = "context_only", "model-origin memory never supports a factual or financial claim"
            else:
                usage, why = "claim_support", "human-approved brand knowledge"
            items.append({
                "chunk_id": str(r["chunk_id"]), "content": r["content"], "content_sha256": r["content_sha256"],
                "normalized_sha256": r["normalized_sha256"], "document_sha256": r["document_sha256"],
                "chunk_index": r["chunk_index"], "space_id": r["space_id"], "score": r["score"],
                "ranking": r["ranking"], "distance": round(float(r["distance"]), 6), "domain": r["domain"],
                "tags": list(r["tags"] or ()), "verification": ver, "usage": usage, "usage_reason": why,
                "verified_financial_knowledge": r["domain"] == "financial" and usage == "claim_support",
                "provenance": {"source_kind": r["source_kind"], "source_ref": r["source_ref"],
                               "actor_id": r["actor_id"], "origin": r["origin"], "model_id": r["model_id"],
                               "approval_state": r["approval"], "created_at": format_utc(r["created_at"]),
                               "expires_at": format_utc(r["expires_at"]) if r["expires_at"] else None},
                "synthetic": bool(r["synthetic"] or r["embedding_synthetic"]),
            })
            if len(items) >= self.max_items:
                break
        claim_ids = [i["chunk_id"] for i in items if i["usage"] == "claim_support"][: self.max_claim_points]
        dups = self.similar_content(p, brand_id, objective_text) if has_chunks else []
        if not items and not dups and not learning and not proposals and not screened:
            return None  # nothing relevant: unchanged context
        kw = {k for k in keywords if k}
        covered = {k for k in kw if any(k in normalize(i["content"]).split() for i in items
                                        if i["usage"] == "claim_support")}
        quality = {
            "candidates": len(cands), "kept": len(items), "claim_support": len(claim_ids),
            "context_only": sum(1 for i in items if i["usage"] == "context_only"),
            "mean_relevance": round(sum(i["ranking"]["relevance"] for i in items) / len(items), 6) if items else None,
            "keyword_coverage": round(len(covered) / len(kw), 4) if kw else None,
            "financial_objective": financial,
            "financial_claim_support": sum(1 for i in items if i["usage"] == "claim_support") if financial else None,
            "min_relevance": self.min_relevance,
        }
        ev = {
            "version": EVIDENCE_VERSION, "query": query, "query_sha256": sha256(query),
            "space": (space.as_dict() if space else {"space_id": self.embedder.embedder_id}),
            "items": items, "claim_support_ids": claim_ids, "screened_chunk_ids": screened,
            "prior_content_duplicates": dups, "topics": list(topics), "learning": learning,
            "proposals": proposals, "quality": quality, "synthetic": True,
        }
        ev["evidence_sha256"] = _digest([(i["chunk_id"], i["content_sha256"], i["usage"]) for i in items])
        return ev


def claim_points(ev: dict[str, Any] | None) -> list[dict[str, Any]]:
    """The evidence record's claim-support items as ``topic_knowledge``-shaped entries (``item_id = mem:<chunk>``;
    ``source_ref`` names the chunk and its content hash, then the original provenance)."""
    if not ev:
        return []
    by_id = {i["chunk_id"]: i for i in ev.get("items", [])}
    out = []
    for cid in ev.get("claim_support_ids", []):
        i = by_id.get(cid)
        if i is None or i["usage"] != "claim_support":  # defensive: only approved knowledge supports claims
            continue
        out.append({"item_id": f"mem:{cid}", "kind": "knowledge", "title": shorten(i["content"], 60, placeholder=" …"),
                    "tags": i["tags"], "content": i["content"],
                    "source_ref": (f"memory_chunk:{cid}#sha256={i['content_sha256'][:16]} "
                                   f"({i['provenance']['source_ref']})")[:500],
                    "version": 1, "memory_chunk": True})
    return out


__all__ = ["BrainMemoryRetrieval", "EVIDENCE_VERSION", "MIN_RELEVANCE", "claim_points", "topic_slugs"]
