"""Brand memory foundation (sandbox, pre-T00): typed items with provenance and append-only versions.

Builds on the same two isolation layers as ``MemoryRepository`` (``authorize_brand`` + forced RLS on
``memory_items``). Rules:

* Knowledge, guidelines, tone and audience notes are written only by a principal with the
  ``brand_editor`` role and a provenance ``source_ref``. Agent output can never become knowledge
  ("do not store unverified generated claims as established facts").
* Generated drafts are stored as ``content_history`` with status ``pending_approval`` and trust
  ``quarantined``: usable for duplicate checks, never retrieved as knowledge.
* Approval/rejection is recorded by appending a ``feedback`` item that points at the draft; nothing
  is updated in place. A new version ``supersedes`` the previous one; the latest active version wins,
  and reverting means appending the earlier content again.
* Cross-brand sharing does not exist (no grant path).
"""

from __future__ import annotations

import hashlib
import re
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import text

from brain_nexus.core.authz import AuthError, Principal, authorize_brand, require_role
from brain_nexus.core.contracts import ErrorCode
from brain_nexus.infra.db import Database
from brain_nexus.infra.models import EMBEDDING_DIM
from brain_nexus.memory import revocation, search, semantic

KNOWLEDGE_KINDS = frozenset({"knowledge", "guideline", "tone", "audience"})
AGENT_KINDS = frozenset({"content_history", "feedback"})
IN_FORCE = "(m.expires_at IS NULL OR m.expires_at > now())"  # Mission 45: past its end date an entry is history, never used


@dataclass(frozen=True)
class Facts:
    """What the person who adds an entry knows about it (Mission 45, contract K03). All optional; nothing is guessed."""

    confidence: str | None = None  # low | medium | high, always with its reason
    confidence_reason: str | None = None
    expires_at: datetime | None = None
    retention_rule: str | None = None  # until_replaced | until_end_date

    def checked(self) -> "Facts":
        if self.confidence not in (None, "low", "medium", "high"):
            raise ValueError("confidence must be low, medium or high")
        if (self.confidence is None) != (not (self.confidence_reason or "").strip()):
            raise ValueError("say how sure this is together with the reason for it")
        if self.expires_at is not None:
            if self.expires_at.tzinfo is None:
                raise ValueError("the end date needs a time zone")
            if self.expires_at <= datetime.now(self.expires_at.tzinfo):
                raise ValueError("the end date must lie in the future")
        return Facts(self.confidence, (self.confidence_reason or "").strip() or None, self.expires_at,
                     "until_end_date" if self.expires_at else "until_replaced")


def _by_relevance(rows: list[dict[str, Any]], topic: str, meaning: Any = None) -> list[tuple[dict[str, Any], float]]:
    """``rows`` with how much of ``topic`` each answers (0..1), best first; equals keep their order. ``meaning``: what
    ``memory.semantic.look`` found for the same topic, when that search is prepared and authorized."""
    out = []
    for r, m in search.ranked(rows, topic):
        near = meaning.closeness("brand_item", str(r.get("item_id")), semantic.item_text(r.get("title"), r.get("content"))) \
            if meaning is not None else None
        out.append((r, semantic.blend(m.relevance, near)))
    return sorted(out, key=lambda p: -p[1])


def rank_by_topic(rows: list[dict[str, Any]], topic: str, meaning: Any = None) -> list[dict[str, Any]]:
    """Mission 43: the items that speak about ``topic`` first, oldest first among equals, so a growing knowledge base gives
    pieces about their own topic instead of the same oldest items. Nothing is left out: a long piece still needs the others.
    Mission 44: word forms, words with one meaning (English and Hindi) and misspelt words count (``memory.search``)."""
    return [r for r, _ in _by_relevance(rows, topic, meaning)]


def about(rows: list[dict[str, Any]], topic: str, tags: tuple[str, ...] = (), meaning: Any = None,
          least: float = search.TOUCHES) -> list[dict[str, Any]]:
    """Mission 44: only the items that answer at least ``least`` of ``topic`` or share a tag with it, best first."""
    return [r for r, rel in _by_relevance(rows, topic, meaning) if rel >= least or set(r.get("tags") or []) & set(tags)]


def embed(content: str) -> str:
    """Deterministic 8-dim placeholder embedding (prototype dimension; not semantic)."""
    d = hashlib.sha256(content.encode("utf-8")).digest()
    vals = [round(b / 255.0, 6) for b in d[:EMBEDDING_DIM]]
    return "[" + ",".join(repr(v) for v in vals) + "]"


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\u0900-\u0963\u0966-\u097f ]", " ", s.lower())).strip()


def similarity(a: str, b: str) -> float:
    ta, tb = set(_norm(a).split()), set(_norm(b).split())
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


@dataclass
class BrandMemory:
    db: Database
    ledger: revocation.TombstoneLedger | None = None  # M38 lane I: optional out-of-DB tombstone journal

    def _insert(self, p: Principal, brand_id: str, *, kind: str, title: str | None, content: str, source_ref: str,
                trusted: bool, status: str, tags: tuple[str, ...], supersedes: uuid.UUID | None = None,
                facts: Facts = Facts()) -> uuid.UUID:
        authorize_brand(p, p.scope.tenant_id, brand_id)
        if not source_ref or not source_ref.strip():
            raise ValueError("source_ref (provenance) is required")
        item_id = uuid.uuid4()
        sha = hashlib.sha256(content.encode("utf-8")).hexdigest()
        with self.db.scoped(p.scope.tenant_id, brand_id) as conn:
            if kind in KNOWLEDGE_KINDS and status == "active":
                # M38 lane I: retracted knowledge (same content hash) is not re-added, by a replay or by hand, until an
                # independent human reinstates its tombstone (``revocation.reinstate``).
                ts = revocation.active(conn, brand_id, kind="memory_item", content_sha256=sha)
                if ts:
                    raise revocation.TombstoneRefused("TOMBSTONED: this content was retracted; an independent human"
                                                      " must reinstate it first", ts[-1]["tombstone_id"])
            version = 1
            if supersedes is not None:
                prev = conn.execute(text("SELECT version, kind FROM memory_items WHERE item_id=:i AND brand_id=:b"),
                                    {"i": supersedes, "b": brand_id}).first()
                if prev is None:
                    raise AuthError(ErrorCode.NOT_FOUND, "superseded item not found in this brand")
                if prev[1] != kind and kind != "feedback":
                    raise ValueError("a new version must keep the item kind")
                version = int(prev[0]) + 1 if kind != "feedback" else 1
            conn.execute(text(
                "INSERT INTO memory_items (item_id, tenant_id, brand_id, property_id, content, embedding, trust, kind,"
                " title, source_ref, version, supersedes, status, tags, content_sha256, created_by, confidence,"
                " confidence_reason, expires_at, retention_rule)"
                " VALUES (:i, :t, :b, :p, :c, CAST(:e AS vector), :tr, :k, :ti, :s, :v, :sup, :st, :tags, :h, :by, :cf, :cr, :x, :rr)"),
                {"i": item_id, "t": p.scope.tenant_id, "b": brand_id, "p": p.scope.property_id, "c": content,
                 "e": embed(content), "tr": "trusted" if trusted else "quarantined", "k": kind, "ti": title,
                 "s": source_ref, "v": version, "sup": supersedes, "st": status, "tags": list(tags),
                 "h": sha, "by": p.actor_id, "cf": facts.confidence, "cr": facts.confidence_reason, "x": facts.expires_at,
                 "rr": facts.retention_rule})
        return item_id

    # ---- writes -----------------------------------------------------------------------------------
    def add_knowledge(self, p: Principal, brand_id: str, *, kind: str, title: str, content: str, source_ref: str,
                      tags: tuple[str, ...] = (), supersedes: uuid.UUID | None = None,
                      facts: Facts = Facts()) -> uuid.UUID:
        if kind not in KNOWLEDGE_KINDS:
            raise ValueError(f"kind must be one of {sorted(KNOWLEDGE_KINDS)}")
        require_role(p, "brand_editor")
        return self._insert(p, brand_id, kind=kind, title=title, content=content, source_ref=source_ref,
                            trusted=True, status="active", tags=tags, supersedes=supersedes, facts=facts.checked())

    def record_content(self, p: Principal, brand_id: str, *, title: str, content: str, source_ref: str,
                       tags: tuple[str, ...] = ()) -> uuid.UUID:
        """Generated draft -> content history (quarantined, pending approval). Never knowledge."""
        return self._insert(p, brand_id, kind="content_history", title=title, content=content, source_ref=source_ref,
                            trusted=False, status="pending_approval", tags=tags)

    def record_feedback(self, p: Principal, brand_id: str, *, content_item: uuid.UUID, decision: str, note: str,
                        source_ref: str) -> uuid.UUID:
        if decision not in {"approved", "rejected"}:
            raise ValueError("decision must be approved or rejected")
        return self._insert(p, brand_id, kind="feedback", title=f"feedback:{decision}", content=note or decision,
                            source_ref=source_ref, trusted=False, status=decision, tags=(decision,),
                            supersedes=content_item)

    def retract_knowledge(self, p: Principal, brand_id: str, *, item_id: uuid.UUID, reason: str,
                          source_ref: str) -> uuid.UUID | None:
        """W26: appends a same-kind version with status ``retracted`` that supersedes the item, so the
        item is never retrieved as current again. Nothing is edited or deleted. Only knowledge kinds; an
        already superseded item returns None (its latest version decides). Needs ``brand_editor`` or the
        deterministic policy finalizer (``agent`` role); agent output never adds knowledge this way."""
        if not (p.roles & {"brand_editor", "agent"}):
            raise AuthError(ErrorCode.FORBIDDEN, "retraction needs the brand_editor role or the policy finalizer")
        authorize_brand(p, p.scope.tenant_id, brand_id)
        with self.db.scoped(p.scope.tenant_id, brand_id) as conn:
            row = conn.execute(text(
                "SELECT m.kind, m.title, m.tags, m.status, m.content_sha256 FROM memory_items m WHERE m.item_id=:i"
                " AND m.brand_id=:b"
                " AND NOT EXISTS (SELECT 1 FROM memory_items n WHERE n.supersedes = m.item_id AND n.kind = m.kind)"),
                {"i": item_id, "b": brand_id}).mappings().first()
        if row is None or row["kind"] not in KNOWLEDGE_KINDS or row["status"] == "retracted":
            return None
        new = self._insert(p, brand_id, kind=row["kind"], title=row["title"], content=f"RETRACTED: {reason}"[:1000],
                           source_ref=source_ref, trusted=True, status="retracted",
                           tags=tuple(row["tags"] or ()), supersedes=item_id)
        # M38 lane I: tombstone the retracted item (id + content hash) so a restore that loses the retraction version,
        # a replayed write or a re-add of the same content never serves it again; hold derived artefacts.
        with self.db.scoped(p.scope.tenant_id, brand_id) as conn:
            by = None
            if source_ref.startswith("policy:"):  # W26 retraction: the policy run records it, it is not derived
                pid = source_ref.split(":", 1)[1]
                ex = conn.execute(text("SELECT execution_id FROM policy_versions WHERE policy_id::text = :p"),
                                  {"p": pid}).scalar()
                by = f"brain_execution:{ex}" if ex else None
            entry = revocation.record(conn, tenant_id=p.scope.tenant_id, brand_id=brand_id, kind="memory_item",
                                      subject_id=str(item_id), content_sha256=row["content_sha256"],
                                      source_event="memory.retracted", reason=reason, actor_id=p.actor_id,
                                      revoked_by_ref=by)
            revocation.sweep_conn(conn, p.scope.tenant_id, brand_id, [entry])
        revocation.publish(self.ledger, [entry])
        return new

    # ---- reads ------------------------------------------------------------------------------------
    def _rows(self, p: Principal, brand_id: str, where: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        authorize_brand(p, p.scope.tenant_id, brand_id)
        with self.db.scoped(p.scope.tenant_id, brand_id) as conn:
            rows = conn.execute(text(
                "SELECT m.item_id, m.brand_id, m.kind, m.title, m.content, m.source_ref, m.version, m.supersedes,"
                " m.status, m.tags, m.trust, m.content_sha256, m.created_at, m.confidence, m.confidence_reason, m.expires_at,"
                " m.retention_rule FROM memory_items m"
                " WHERE m.brand_id = :b AND " + where + " ORDER BY m.created_at, m.item_id"),
                {"b": brand_id, **params}).mappings().all()
        return [dict(r) for r in rows]

    def knowledge(self, p: Principal, brand_id: str, kinds: tuple[str, ...], tags: tuple[str, ...] = (),
                  limit: int = 12) -> list[dict[str, Any]]:
        """Latest active, trusted, non-superseded items of ``kinds`` that have not reached their end date; optional tag
        overlap filter. An expired newest version ends the entry: the version it replaced does not come back."""
        where = ("m.kind = ANY(:k) AND m.trust = 'trusted' AND m.status = 'active' AND NOT EXISTS"
                 " (SELECT 1 FROM memory_items n WHERE n.supersedes = m.item_id AND n.kind = m.kind)"
                 " AND " + revocation.item_not_tombstoned("m") + " AND " + IN_FORCE)  # M38 lane I
        params: dict[str, Any] = {"k": list(kinds)}
        if tags:
            where += " AND m.tags && :tags"
            params["tags"] = list(tags)
        return self._rows(p, brand_id, where, params)[:limit]

    def content_history(self, p: Principal, brand_id: str, limit: int = 50) -> list[dict[str, Any]]:
        rows = self._rows(p, brand_id, "m.kind = 'content_history'", {})
        feedback = {r["supersedes"]: r["status"] for r in self._rows(p, brand_id, "m.kind = 'feedback'", {})}
        for r in rows:
            r["review"] = feedback.get(r["item_id"], "pending")
        return rows[-limit:]

    def duplicates(self, p: Principal, brand_id: str, candidate: str, threshold: float = 0.6) -> list[dict[str, Any]]:
        out = []
        for r in self.content_history(p, brand_id):
            score = similarity(candidate, r["title"] or "") if len(candidate) < 160 else similarity(candidate,
                                                                                                    r["content"])
            if score >= threshold:
                out.append({"item_id": str(r["item_id"]), "title": r["title"], "similarity": round(score, 3),
                            "review": r["review"]})
        return out

    def versions(self, p: Principal, brand_id: str, item_id: uuid.UUID) -> list[dict[str, Any]]:
        """Version chain ending at ``item_id`` (oldest first)."""
        rows = {r["item_id"]: r for r in self._rows(p, brand_id, "m.kind <> 'feedback'", {})}
        chain = []
        cur = rows.get(item_id)
        while cur is not None:
            chain.append(cur)
            cur = rows.get(cur["supersedes"]) if cur["supersedes"] else None
        return list(reversed(chain))
