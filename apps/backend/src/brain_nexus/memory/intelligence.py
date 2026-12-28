"""Brand memory intelligence (batch 6 lane H; sandbox, pre-T00).

Semantic retrieval over ``memory_chunks`` + ``memory_embeddings`` (migration 0013), with the same two isolation
layers as ``MemoryRepository``: ``authorize_brand`` (application) and FORCE RLS ``tenant + brand`` (database).
Property isolation is applied on top: a chunk bound to a property is visible only to a principal scoped to that
property; brand-wide chunks (``property_id IS NULL``) are visible to every principal of the brand.

Invariants (tests in ``tests/test_memory_b6_*.py``):
* Untrusted input is stored ``quarantined`` and is never a retrieval candidate.
* Model output is stored ``approval_state=PENDING`` (a DB CHECK forbids a model-origin chunk starting APPROVED) and
  is labelled ``verification=UNVERIFIED`` until an independent human approves it (self-approval refused). It is never
  returned by ``verified_knowledge`` and never counts as verified financial knowledge.
* Revocation and expiry exclude a chunk from retrieval; revocation, review and ingestion are audited (K01 + HMAC).
* Proposals are rows with ``status=PROPOSED`` only; nothing here applies them.
* Synthetic embeddings are stored ``of_record=false`` (DB CHECK).
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable, Collection
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection

from brain_nexus.config.settings import Settings
from brain_nexus.core import ai_use, audit
from brain_nexus.core.authz import AuthError, Principal, authorize_brand, require_role
from brain_nexus.core.contracts import ErrorCode, EventStatus, format_utc
from brain_nexus.core.separation import is_same_person, own_accounts, verdict
from brain_nexus.infra.db import Database
from brain_nexus.memory.embeddings import (
    Embedder,
    EmbeddingRefused,
    SyntheticHashingEmbedder,
    chunk,
    normalize,
    sha256,
    vec_literal,
)
from brain_nexus.memory import revocation, search, semantic
from brain_nexus.memory.ranking import rank, verification
from brain_nexus.memory.spaces import require_usable  # Batch 7 lane F: embedding spaces

SOURCE_KINDS = frozenset({"brand_document", "content", "feedback_note", "research", "manual", "import"})
ORIGINS = frozenset({"human", "model", "system"})
DOMAINS = frozenset({"general", "brand", "audience", "performance", "financial"})
SIGNALS = frozenset({"positive", "negative", "correction", "metric"})
EDITOR_ROLE = "brand_editor"
NEAR_DUPLICATE_DISTANCE = 0.25  # cosine distance; sandbox default for the synthetic embedder

_EFFECTIVE = """
  COALESCE((SELECT r.decision FROM memory_chunk_reviews r WHERE r.chunk_id = c.chunk_id
            ORDER BY r.created_at DESC, r.review_id DESC LIMIT 1), c.approval_state)
"""
_LIVE = ("c.brand_id = :b AND c.trust = 'trusted'"
         " AND NOT EXISTS (SELECT 1 FROM memory_revocations v WHERE v.chunk_id = c.chunk_id)"
         " AND " + revocation.chunk_not_tombstoned("c") +  # M38 lane I: restored / re-ingested copies stay revoked
         " AND (c.expires_at IS NULL OR c.expires_at > :now)"
         " AND (c.property_id IS NULL OR c.property_id = :prop)"
         f" AND {ai_use.PROMOTED}")


@dataclass
class IngestResult:
    chunk_ids: list[uuid.UUID]
    duplicates: list[dict[str, Any]]
    jobs: list[dict[str, Any]]
    tombstoned: list[dict[str, Any]] = field(default_factory=list)  # M38 lane I: refused (revoked content hash)


@dataclass
class MemoryIntelligence:
    db: Database
    settings: Settings
    embedder: Embedder = field(default_factory=SyntheticHashingEmbedder)
    clock: Callable[[], datetime] = field(default=lambda: datetime.now(timezone.utc))

    # ---- helpers ------------------------------------------------------------------------------------------------
    def _audit(self, conn: Connection, p: Principal, event_type: str, ref: str, detail: dict,
               status: EventStatus = EventStatus.accepted) -> None:
        s = p.scope
        env = audit.audit_envelope(tenant_id=s.tenant_id, brand_id=s.brand_id, property_id=s.property_id,
                                   actor_id=p.actor_id, event_type=event_type, task_id="n/a", correlation_id=ref,
                                   idempotency_key=f"{event_type}:{ref}", payload_ref=f"memory:{ref}", status=status)
        audit.append(conn, self.settings.audit_hmac_key, self.settings.audit_key_id, env, detail)

    @staticmethod
    def _property(p: Principal, property_id: str | None) -> str | None:
        if property_id is not None and property_id != p.scope.property_id:
            raise AuthError(ErrorCode.FORBIDDEN, "cross-property memory access denied")
        return property_id

    # ---- ingestion ----------------------------------------------------------------------------------------------
    def ingest(self, p: Principal, brand_id: str, content: str, *, source_kind: str, source_ref: str, origin: str,
               domain: str = "general", trusted: bool = True, model_id: str | None = None,
               property_id: str | None = None, ttl_s: int | None = None, tags: tuple[str, ...] = (),
               synthetic: bool = True, require_review: bool = False) -> IngestResult:
        """Chunk, normalize, hash, store with provenance, then embed (one job per chunk).

        ``require_review`` (Mission 40 recovery PA: research promoted by a person): the chunk starts ``PENDING``
        whoever ingests it, so it needs an independent human review (self-approval stays refused)."""
        authorize_brand(p, p.scope.tenant_id, brand_id)
        prop = self._property(p, property_id)
        if source_kind not in SOURCE_KINDS or origin not in ORIGINS or domain not in DOMAINS:
            raise ValueError("invalid source_kind, origin or domain")
        if not source_ref or not source_ref.strip():
            raise ValueError("source_ref (provenance) is required")
        if ttl_s is not None and ttl_s <= 0:
            raise ValueError("ttl_s must be positive")
        if origin == "model" and not model_id:
            raise ValueError("model-origin memory must name the producing model_id (provenance)")
        if origin == "human" and not p.human:
            raise AuthError(ErrorCode.FORBIDDEN, "human-origin memory needs an authenticated human principal")
        if origin == "model" or require_review:
            approval = "PENDING"
        elif origin == "human":
            approval = "APPROVED" if EDITOR_ROLE in p.roles else "PENDING"
        else:
            approval = "NOT_REQUIRED"
        trust = "trusted" if trusted else "quarantined"
        pieces = chunk(content)
        if not pieces:
            raise ValueError("content is empty")
        doc_hash = sha256(content)
        expires = self.clock() + timedelta(seconds=ttl_s) if ttl_s else None
        chunk_ids: list[uuid.UUID] = []
        dups: list[dict[str, Any]] = []
        tomb: list[dict[str, Any]] = []
        new: list[tuple[uuid.UUID, uuid.UUID, str]] = []
        with self.db.scoped(p.scope.tenant_id, brand_id) as conn:
            if prop is not None and conn.execute(text(
                    "SELECT 1 FROM properties WHERE property_id=:p AND brand_id=:b"),
                    {"p": prop, "b": brand_id}).first() is None:
                raise AuthError(ErrorCode.FORBIDDEN, "property does not belong to this brand")
            for i, piece in enumerate(pieces):
                nh = sha256(normalize(piece))
                # M38 lane I: re-ingesting revoked content (same normalized hash, e.g. a replayed import) stays
                # revoked until an independent human reinstates the tombstone; nothing is stored for it.
                ts = revocation.active(conn, brand_id, kind="memory_chunk", content_sha256=nh)
                if ts:
                    tomb.append({"chunk_index": i, "tombstone_id": ts[-1]["tombstone_id"], "reason": "TOMBSTONED"})
                    continue
                prior = conn.execute(text(
                    "SELECT c.chunk_id FROM memory_chunks c WHERE c.brand_id=:b AND c.normalized_sha256=:h"
                    " AND NOT EXISTS (SELECT 1 FROM memory_revocations v WHERE v.chunk_id = c.chunk_id)"
                    " ORDER BY c.created_at LIMIT 1"), {"b": brand_id, "h": nh}).scalar_one_or_none()
                if prior is not None:
                    dups.append({"chunk_index": i, "duplicate_of": str(prior), "kind": "exact"})
                    continue
                cid, jid = uuid.uuid4(), uuid.uuid4()
                conn.execute(text(
                    "INSERT INTO memory_chunks (chunk_id, tenant_id, brand_id, property_id, document_sha256,"
                    " chunk_index, content, content_sha256, normalized_sha256, source_kind, source_ref, actor_id,"
                    " origin, model_id, approval_state, trust, domain, tags, expires_at, synthetic) VALUES"
                    " (:c, :t, :b, :p, :d, :i, :x, :h, :nh, :sk, :sr, :a, :o, :m, :ap, :tr, :dm, :tg, :ex, :sy)"),
                    {"c": cid, "t": p.scope.tenant_id, "b": brand_id, "p": prop, "d": doc_hash, "i": i,
                     "x": piece, "h": sha256(piece), "nh": nh, "sk": source_kind, "sr": source_ref,
                     "a": p.actor_id, "o": origin, "m": model_id, "ap": approval, "tr": trust, "dm": domain,
                     "tg": list(tags), "ex": expires, "sy": synthetic})
                conn.execute(text(
                    "INSERT INTO memory_embedding_jobs (job_id, tenant_id, brand_id, chunk_id, embedder_id, state,"
                    " synthetic) VALUES (:j, :t, :b, :c, :e, 'PENDING', true)"),
                    {"j": jid, "t": p.scope.tenant_id, "b": brand_id, "c": cid, "e": self.embedder.embedder_id})
                chunk_ids.append(cid)
                new.append((cid, jid, piece))
            self._audit(conn, p, "memory.ingested", doc_hash[:32],
                        {"chunks": len(chunk_ids), "exact_duplicates": len(dups), "tombstoned": len(tomb),
                         "origin": origin,
                         "domain": domain, "trust": trust, "approval_state": approval, "synthetic": synthetic})
        jobs = self._embed(p, brand_id, new) if new else []
        return IngestResult(chunk_ids, dups, jobs, tomb)

    def _embed(self, p: Principal, brand_id: str, new: list[tuple[uuid.UUID, uuid.UUID, str]]) -> list[dict]:
        try:
            batch = self.embedder.embed([t for _, _, t in new])
            state, reason = "SUCCEEDED", None
        except EmbeddingRefused as e:
            batch, state, reason = None, "REFUSED", e.reason
        except Exception as e:  # noqa: BLE001 - recorded, never swallowed silently
            batch, state, reason = None, "FAILED", type(e).__name__
        with self.db.scoped(p.scope.tenant_id, brand_id) as conn:
            if batch is not None:  # Batch 7 lane F: the vectors' space must be registered and usable
                try:
                    require_usable(conn, batch.embedder_id, len(batch.vectors[0]), batch.synthetic)
                except EmbeddingRefused as e:
                    batch, state, reason = None, "REFUSED", e.reason
            for n, (cid, jid, _) in enumerate(new):
                if batch is not None:
                    conn.execute(text(
                        "INSERT INTO memory_embeddings (embedding_id, tenant_id, brand_id, chunk_id, job_id,"
                        " embedder_id, space_id, dim, embedding, synthetic, of_record) VALUES (:e, :t, :b, :c, :j,"
                        " :m, :m, :d, CAST(:v AS vector), :s, false)"),
                        {"e": uuid.uuid4(), "t": p.scope.tenant_id, "b": brand_id, "c": cid, "j": jid,
                         "m": batch.embedder_id, "d": len(batch.vectors[n]),
                         "v": vec_literal(batch.vectors[n], len(batch.vectors[n])), "s": batch.synthetic})
                conn.execute(text("UPDATE memory_embedding_jobs SET state=:s, reason=:r WHERE job_id=:j"),
                             {"s": state, "r": reason, "j": jid})
        return [{"job_id": str(j), "chunk_id": str(c), "state": state, "reason": reason} for c, j, _ in new]

    def jobs(self, p: Principal, brand_id: str) -> list[dict[str, Any]]:
        authorize_brand(p, p.scope.tenant_id, brand_id)
        with self.db.scoped(p.scope.tenant_id, brand_id) as conn:
            return [dict(r) for r in conn.execute(text(
                "SELECT job_id, chunk_id, embedder_id, state, reason, synthetic FROM memory_embedding_jobs"
                " WHERE brand_id=:b ORDER BY created_at, job_id"), {"b": brand_id}).mappings()]

    # ---- review / revocation ------------------------------------------------------------------------------------
    @staticmethod
    def _why_not(p: Principal, author: str, own: Collection[str], *, waits: bool = True) -> str | None:
        """Why this person may not check a piece of this author, or nothing: asked by the check and by the list."""
        if not p.human or EDITOR_ROLE not in p.roles:
            return "ROLE"
        return "OWN_WORK" if author in own else None if waits else "NOT_OPEN"

    @classmethod
    def say(cls, conn: Connection, p: Principal, chunks: list[dict[str, Any]]) -> None:
        """Adds to each shown piece whether this person may check it (``may_decide``, ``why_not``)."""
        waits = {id(c): c["approval_state"] == "PENDING" and c["review_decision"] is None for c in chunks}
        own = own_accounts(conn, p.scope.tenant_id, p, {c["actor_id"] for c in chunks if cls._why_not(p, c["actor_id"], (), waits=waits[id(c)]) is None})
        for c in chunks:
            c.update(verdict(cls._why_not(p, c["actor_id"], own, waits=waits[id(c)])))

    def review(self, p: Principal, brand_id: str, chunk_id: uuid.UUID, decision: str, note: str = "") -> uuid.UUID:
        """Independent human approval/rejection (append-only). Self-approval and non-human reviewers refused."""
        with self.db.scoped(p.scope.tenant_id, brand_id) as conn:
            return self.review_in(conn, p, brand_id, chunk_id, decision, note)

    def review_in(self, conn: Connection, p: Principal, brand_id: str, chunk_id: uuid.UUID, decision: str, note: str = "") -> uuid.UUID:
        """``review`` inside the caller's (tenant and brand scoped) transaction."""
        authorize_brand(p, p.scope.tenant_id, brand_id)
        require_role(p, EDITOR_ROLE)
        if not p.human:
            raise AuthError(ErrorCode.FORBIDDEN, "memory review needs a human reviewer")
        if decision not in {"APPROVED", "REJECTED"}:
            raise ValueError("decision must be APPROVED or REJECTED")
        rid = uuid.uuid4()
        row = conn.execute(text("SELECT actor_id FROM memory_chunks WHERE chunk_id=:c AND brand_id=:b"),
                           {"c": chunk_id, "b": brand_id}).first()
        if row is None:
            raise AuthError(ErrorCode.NOT_FOUND, "memory chunk not found in this brand")
        if self._why_not(p, row[0], (row[0],) if is_same_person(conn, p.scope.tenant_id, p, row[0]) else ()) == "OWN_WORK":
            raise AuthError(ErrorCode.FORBIDDEN, "SELF_APPROVAL: the author cannot review their own memory")
        conn.execute(text(
            "INSERT INTO memory_chunk_reviews (review_id, tenant_id, brand_id, chunk_id, decision, reviewer_id,"
            " reviewer_human, note) VALUES (:r, :t, :b, :c, :d, :a, true, :n)"),
            {"r": rid, "t": p.scope.tenant_id, "b": brand_id, "c": chunk_id, "d": decision, "a": p.actor_id,
             "n": note or None})
        self._audit(conn, p, "memory.reviewed", str(chunk_id), {"decision": decision})
        return rid

    def revoke(self, p: Principal, brand_id: str, chunk_id: uuid.UUID, reason: str) -> bool:
        """Excludes the chunk from every retrieval path from now on. Audited. Idempotent (False if already)."""
        with self.db.scoped(p.scope.tenant_id, brand_id) as conn:
            done, entries = self.revoke_in(conn, p, brand_id, chunk_id, reason)
        revocation.publish(revocation.TombstoneLedger.from_settings(self.settings), entries)
        return done

    def revoke_in(self, conn: Connection, p: Principal, brand_id: str, chunk_id: uuid.UUID,
                  reason: str) -> tuple[bool, list[dict[str, Any]]]:
        """``revoke`` inside the caller's (tenant and brand scoped) transaction; the caller publishes the ledger entries."""
        authorize_brand(p, p.scope.tenant_id, brand_id)
        require_role(p, EDITOR_ROLE)
        if not reason or not reason.strip():
            raise ValueError("revocation reason is required")
        if conn.execute(text("SELECT 1 FROM memory_chunks WHERE chunk_id=:c AND brand_id=:b"),
                        {"c": chunk_id, "b": brand_id}).first() is None:
            raise AuthError(ErrorCode.NOT_FOUND, "memory chunk not found in this brand")
        done = conn.execute(text(
            "INSERT INTO memory_revocations (revocation_id, tenant_id, brand_id, chunk_id, reason, actor_id)"
            " VALUES (:r, :t, :b, :c, :why, :a) ON CONFLICT (chunk_id) DO NOTHING RETURNING revocation_id"),
            {"r": uuid.uuid4(), "t": p.scope.tenant_id, "b": brand_id, "c": chunk_id, "why": reason[:500],
             "a": p.actor_id}).first() is not None
        entries, held = [], []
        if done:  # M38 lane I: tombstone (survives restore/replay/re-ingest) + hold derived artefacts
            nh = conn.execute(text("SELECT normalized_sha256 FROM memory_chunks WHERE chunk_id=:c"),
                              {"c": chunk_id}).scalar_one()
            entries.append(revocation.record(
                conn, tenant_id=p.scope.tenant_id, brand_id=brand_id, kind="memory_chunk", subject_id=str(chunk_id),
                content_sha256=nh, source_event="memory.revoked", reason=reason, actor_id=p.actor_id))
            held = revocation.sweep_conn(conn, p.scope.tenant_id, brand_id, entries)
        self._audit(conn, p, "memory.revoked", str(chunk_id),
                    {"reason": reason[:200], "new": done, "holds": len(held),
                     "tombstone_id": entries[0]["tombstone_id"] if entries else None},
                    EventStatus.accepted if done else EventStatus.duplicate)
        return done, entries

    # ---- retrieval ----------------------------------------------------------------------------------------------
    def _candidates(self, conn: Connection, p: Principal, brand_id: str, qvec: list[float], limit: int,
                    now: datetime, domain: str | None, synthetic: bool = True, first: list[str] | None = None
                    ) -> list[dict[str, Any]]:
        require_usable(conn, self.embedder.embedder_id, len(qvec), synthetic)  # Batch 7 lane F: one space only
        where = _LIVE
        params: dict[str, Any] = {"b": brand_id, "now": now, "prop": p.scope.property_id, "q": vec_literal(qvec, len(qvec)),
                                  "m": self.embedder.embedder_id, "n": limit + len(first or []), "first": first or []}
        if domain is not None:
            where += " AND c.domain = :dm"
            params["dm"] = domain
        rows = conn.execute(text(
            "SELECT * FROM (SELECT c.chunk_id, c.brand_id, c.property_id, c.content, c.source_kind, c.source_ref,"
            " c.actor_id, c.origin, c.model_id, c.domain, c.tags, c.trust, c.created_at, c.expires_at, c.synthetic,"
            f" {_EFFECTIVE} AS approval, e.synthetic AS embedding_synthetic, e.embedder_id,"
            " (e.embedding <=> CAST(:q AS vector)) AS distance"
            " FROM memory_chunks c JOIN memory_embeddings e ON e.chunk_id = c.chunk_id AND e.embedder_id = :m"
            f" WHERE {where}) s WHERE s.approval <> 'REJECTED'"
            " ORDER BY (s.chunk_id = ANY(CAST(:first AS uuid[]))) DESC, s.distance, s.chunk_id LIMIT :n"),
            params).mappings().all()
        return [dict(r) for r in rows]

    @staticmethod
    def _present(r: dict[str, Any]) -> dict[str, Any]:
        ver = verification(r["approval"])
        return {
            "chunk_id": str(r["chunk_id"]), "content": r["content"], "score": r["score"], "ranking": r["ranking"],
            "distance": round(float(r["distance"]), 6), "near": r.get("near"), "domain": r["domain"], "tags": list(r["tags"] or ()),
            "property_id": r["property_id"], "verification": ver,
            "verified_financial_knowledge": r["domain"] == "financial" and ver == "VERIFIED",
            "provenance": {"source_kind": r["source_kind"], "source_ref": r["source_ref"], "actor_id": r["actor_id"],
                           "created_at": format_utc(r["created_at"]), "approval_state": r["approval"],
                           "origin": r["origin"], "model_id": r["model_id"],
                           "expires_at": format_utc(r["expires_at"]) if r["expires_at"] else None},
            "synthetic": bool(r["synthetic"] or r["embedding_synthetic"]),
        }

    def search(self, p: Principal, brand_id: str, query: str, k: int = 5, *, domain: str | None = None,
               verified_only: bool = False, now: datetime | None = None, meaning: Any = None) -> list[dict[str, Any]]:
        """Query -> ranked items (tenant + brand + property scoped). Every item carries provenance and
        ``verification``; unapproved model output is always ``UNVERIFIED``."""
        authorize_brand(p, p.scope.tenant_id, brand_id)
        if not 1 <= k <= 50:
            raise ValueError("k must be 1..50")
        at = now or self.clock()
        qb = self.embedder.embed([query])
        qvec = qb.vectors[0]
        meaning = meaning or semantic.look(self.db, self.settings, p, brand_id, query, levels=("brand",))
        with self.db.scoped(p.scope.tenant_id, brand_id) as conn:
            asked = search.Query.of(query, search.terms_in_force(conn))
            first = [*meaning.ids("brand_chunk"), *search.candidates(
                conn, "memory_chunks", asked, _LIVE, {"b": brand_id, "now": at, "prop": p.scope.property_id}, alias="c")]
            cands = self._candidates(conn, p, brand_id, qvec, k * 4, at, domain, qb.synthetic, first)
        # Mission 44: the distance is what an item leaves unanswered, by its words and, when possible, by its meaning
        for c, m in zip(cands, asked.rate(cands), strict=True):
            c["near"] = meaning.closeness("brand_chunk", str(c["chunk_id"]), semantic.item_text(None, c["content"]))
            c["distance"] = 1.0 - semantic.blend(search.relevance(m, 1.0 - float(c["distance"])), c["near"])
        if verified_only:
            cands = [c for c in cands if verification(c["approval"]) == "VERIFIED"]
        return [self._present(r) for r in rank(cands, at, k)]

    def verified_knowledge(self, p: Principal, brand_id: str, query: str, k: int = 5, *,
                           domain: str | None = None) -> list[dict[str, Any]]:
        """Only human-approved items. Unapproved model output never appears here."""
        return self.search(p, brand_id, query, k, domain=domain, verified_only=True)

    # ---- similarity / duplicates --------------------------------------------------------------------------------
    def duplicates(self, p: Principal, brand_id: str, candidate: str,
                   threshold: float = NEAR_DUPLICATE_DISTANCE) -> dict[str, list[dict[str, Any]]]:
        """Exact (normalized-content hash) and near (cosine distance <= threshold) duplicates in this brand.
        Quarantined content is included (duplicate checks are not knowledge retrieval); revoked is not."""
        authorize_brand(p, p.scope.tenant_id, brand_id)
        nh = sha256(normalize(candidate))
        qb = self.embedder.embed([candidate])
        qvec = qb.vectors[0]
        with self.db.scoped(p.scope.tenant_id, brand_id) as conn:
            require_usable(conn, self.embedder.embedder_id, len(qvec), qb.synthetic)  # Batch 7 lane F
            rows = conn.execute(text(
                "SELECT c.chunk_id, c.normalized_sha256, c.source_ref, (e.embedding <=> CAST(:q AS vector)) AS d"
                " FROM memory_chunks c JOIN memory_embeddings e ON e.chunk_id = c.chunk_id AND e.embedder_id = :m"
                " WHERE c.brand_id = :b AND (c.property_id IS NULL OR c.property_id = :prop)"
                " AND NOT EXISTS (SELECT 1 FROM memory_revocations v WHERE v.chunk_id = c.chunk_id)"
                " AND " + revocation.chunk_not_tombstoned("c") +
                " ORDER BY d, c.chunk_id LIMIT 50"),
                {"q": vec_literal(qvec, len(qvec)), "m": self.embedder.embedder_id, "b": brand_id,
                 "prop": p.scope.property_id}).mappings().all()
        exact = [{"chunk_id": str(r["chunk_id"]), "source_ref": r["source_ref"]} for r in rows
                 if r["normalized_sha256"] == nh]
        near = [{"chunk_id": str(r["chunk_id"]), "source_ref": r["source_ref"], "distance": round(float(r["d"]), 6)}
                for r in rows if r["normalized_sha256"] != nh and float(r["d"]) <= threshold]
        return {"exact": exact, "near": near}

    # ---- feedback / learning ------------------------------------------------------------------------------------
    def record_feedback(self, p: Principal, brand_id: str, *, subject_ref: str, signal: str,
                        score: float | None = None, topic: str | None = None, note: str | None = None,
                        chunk_id: uuid.UUID | None = None, origin: str = "human", synthetic: bool = True) -> uuid.UUID:
        authorize_brand(p, p.scope.tenant_id, brand_id)
        if signal not in SIGNALS or origin not in ORIGINS:
            raise ValueError("invalid signal or origin")
        if origin == "human" and not p.human:
            raise AuthError(ErrorCode.FORBIDDEN, "human feedback needs an authenticated human principal")
        fid = uuid.uuid4()
        with self.db.scoped(p.scope.tenant_id, brand_id) as conn:
            conn.execute(text(
                "INSERT INTO memory_feedback (feedback_id, tenant_id, brand_id, property_id, subject_ref, chunk_id,"
                " signal, score, topic, note, actor_id, origin, synthetic) VALUES (:f, :t, :b, :p, :s, :c, :g, :sc,"
                " :tp, :n, :a, :o, :sy)"),
                {"f": fid, "t": p.scope.tenant_id, "b": brand_id, "p": p.scope.property_id, "s": subject_ref,
                 "c": chunk_id, "g": signal, "sc": score, "tp": topic, "n": note, "a": p.actor_id, "o": origin,
                 "sy": synthetic})
        return fid

    def feedback(self, p: Principal, brand_id: str, *, topic: str | None = None,
                 limit: int = 100) -> list[dict[str, Any]]:
        authorize_brand(p, p.scope.tenant_id, brand_id)
        where, params = "brand_id = :b", {"b": brand_id, "n": max(1, min(limit, 500))}
        if topic is not None:
            where += " AND topic = :tp"
            params["tp"] = topic
        with self.db.scoped(p.scope.tenant_id, brand_id) as conn:
            rows = conn.execute(text(
                "SELECT feedback_id, subject_ref, chunk_id, signal, score, topic, note, actor_id, origin, synthetic,"
                f" created_at FROM memory_feedback WHERE {where} ORDER BY created_at DESC, feedback_id LIMIT :n"),
                params).mappings().all()
        return [dict(r) for r in rows]

    def learning_summary(self, p: Principal, brand_id: str) -> list[dict[str, Any]]:
        """Per-topic history from human/system feedback (model-origin feedback is not learned from)."""
        authorize_brand(p, p.scope.tenant_id, brand_id)
        with self.db.scoped(p.scope.tenant_id, brand_id) as conn:
            rows = conn.execute(text(
                "SELECT topic, count(*) AS events, avg(score) AS mean_score,"
                " count(*) FILTER (WHERE signal = 'positive') AS positive,"
                " count(*) FILTER (WHERE signal = 'negative') AS negative, bool_or(synthetic) AS synthetic"
                " FROM memory_feedback WHERE brand_id = :b AND topic IS NOT NULL AND origin <> 'model'"
                " GROUP BY topic ORDER BY topic"), {"b": brand_id}).mappings().all()
        return [{**dict(r), "mean_score": None if r["mean_score"] is None else round(float(r["mean_score"]), 4)}
                for r in rows]

    # ---- optimization proposals (never applied) -----------------------------------------------------------------
    def derive_proposals(self, p: Principal, brand_id: str, *, min_events: int = 3,
                         stale_days: int = 180) -> list[dict[str, Any]]:
        """Derive proposals from memory and feedback, store them as ``PROPOSED`` and return them. Nothing is applied:
        no knowledge, prompt, plan or policy changes here; a human decides elsewhere."""
        authorize_brand(p, p.scope.tenant_id, brand_id)
        now = self.clock()
        props: list[tuple[str, str, str, dict[str, Any], bool]] = []
        for t in self.learning_summary(p, brand_id):
            if t["events"] < min_events or t["mean_score"] is None:
                continue
            ev = {"topic": t["topic"], "events": t["events"], "mean_score": t["mean_score"]}
            if t["mean_score"] >= 0.5:
                props.append(("reinforce_topic", f"Reinforce topic '{t['topic']}'",
                              "Feedback on this topic is consistently positive.", ev, bool(t["synthetic"])))
            elif t["mean_score"] <= -0.5:
                props.append(("avoid_topic", f"Review or avoid topic '{t['topic']}'",
                              "Feedback on this topic is consistently negative.", ev, bool(t["synthetic"])))
        with self.db.scoped(p.scope.tenant_id, brand_id) as conn:
            stale = conn.execute(text(
                "SELECT c.chunk_id, bool_or(c.synthetic) OVER () AS s FROM memory_chunks c WHERE " + _LIVE
                + " AND c.created_at < :old ORDER BY c.created_at LIMIT 20"),
                {"b": brand_id, "now": now, "prop": p.scope.property_id,
                 "old": now - timedelta(days=stale_days)}).all()
            if stale:
                props.append(("review_stale_knowledge", f"Review {len(stale)} memory item(s) older than {stale_days}"
                              " days", "Old knowledge may be outdated; a human should confirm or revoke it.",
                              {"chunk_ids": [str(r[0]) for r in stale]}, bool(stale[0][1])))
            for kind, title, why, ev, syn in props:
                conn.execute(text(
                    "INSERT INTO memory_proposals (proposal_id, tenant_id, brand_id, kind, title, rationale, evidence,"
                    " generated_by, synthetic) VALUES (:i, :t, :b, :k, :ti, :r, CAST(:e AS jsonb), :g, :s)"),
                    {"i": uuid.uuid4(), "t": p.scope.tenant_id, "b": brand_id, "k": kind, "ti": title, "r": why,
                     "e": json.dumps(ev), "g": "memory.derive_proposals.v1", "s": syn})
        return [{"kind": k, "title": t, "rationale": r, "evidence": e, "status": "PROPOSED", "auto_apply": False,
                 "synthetic": s} for k, t, r, e, s in props]

    def proposals(self, p: Principal, brand_id: str, limit: int = 50) -> list[dict[str, Any]]:
        authorize_brand(p, p.scope.tenant_id, brand_id)
        with self.db.scoped(p.scope.tenant_id, brand_id) as conn:
            rows = conn.execute(text(
                "SELECT proposal_id, kind, title, rationale, evidence, status, auto_apply, generated_by, synthetic,"
                " created_at FROM memory_proposals WHERE brand_id=:b ORDER BY created_at DESC, proposal_id LIMIT :n"),
                {"b": brand_id, "n": max(1, min(limit, 200))}).mappings().all()
        return [dict(r) for r in rows]
