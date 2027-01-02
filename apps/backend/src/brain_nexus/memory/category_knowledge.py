"""Mission 41 Lane D (operator-approved beyond RC4; OP-08, OP-17): three knowledge levels and ONE deterministic,
authorization-first composer (sandbox, pre-T00). Migration ``0043_category_intelligence``.

Levels
* ``shared``  shared industry knowledge (``shared_knowledge_items``, owned by the platform operator tenant, attached to
  taxonomy nodes). It enters only from a platform-curated source with a permission basis, or through a promotion that
  carries the client admin's recorded consent AND an independent platform reviewer's approval (the reviewer is never
  the proposer or the consenting admin; self-approval is refused here and by a CHECK). Client identifiers are stripped
  before a promotion is even stored; the shared row never names the contributing client. Nothing is promoted
  automatically.
* ``client``  private client intelligence (``client_intelligence_items``, tenant-scoped). A brand reads it only
  through an explicit, audited grant by the client admin (``brand_knowledge_grants``; default none), enforced by the
  table's RLS policy for every brand-scoped transaction.
* ``brand``   brand memory: the existing ``memory.intelligence.MemoryIntelligence`` (semantics unchanged, per-brand,
  cross-brand disabled).

Composer (``KnowledgeComposer.compose``): authorization FIRST, ranking second.
 1. ``brand_principal`` + the brand's own RLS scope: authorized taxonomy set (client authorizations), the brand's usable
    niche selections, its grants.
 2. shared: the operator tenant's items whose node lies in (selected niches' lineage + subtrees) INTERSECTED with the
    authorized set; ordered by pgvector cosine distance.
 3. client: the brand-scoped query (RLS returns only granted items); ordered by pgvector distance.
 4. brand: ``MemoryIntelligence.search`` (unchanged).
 5. one deterministic score per item: ``relevance * w_rel + freshness * w_fresh + w_level``; weights are data (code
    defaults, or the brand's / platform's ACTIVE Learning Center version). Instruction-like text is dropped (quarantine).
Every result carries provenance: level, taxonomy node, source, permission basis, access basis, freshness, synthetic.
Embeddings are the deterministic synthetic sandbox space (``synthetic-hash-v1``): no provider is ever called.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from brain_nexus.config.settings import Settings
from brain_nexus.core import ai_use
from brain_nexus.core.authz import Principal, is_client
from brain_nexus.core.clients import (ClientError, claim, is_platform_admin, operator_tenant, require_client_admin,
                                      require_platform_admin, row)
from brain_nexus.core.contracts import format_utc
from brain_nexus.core.redaction import secret_kinds
from brain_nexus.core.separation import SELF_APPROVAL, is_same_person, signed_in
from brain_nexus.core.taxonomy import (LABEL, audit_both, audit_event, authorized_roots, authorized_set,
                                       brand_principal, brand_selected_nodes, children_map, decorate, lineage,
                                       node_index, path_label, subtree, tenant_reader, uuid_or_422)
from brain_nexus.infra.db import Database
from brain_nexus.memory import enrichment, revocation, search, semantic, subject_guides, withdrawals
from brain_nexus.memory.embeddings import SyntheticHashingEmbedder, vec_literal
from brain_nexus.memory.ranking import MIN_RELEVANCE

COMPOSER_VERSION = "m44-composer-v2"
LEVELS = ("shared", "client", "brand")
PERMISSION_BASES = ("own_property", "public_api_terms", "licensed", "client_supplied", "open_license")
DEFAULT_WEIGHTS: dict[str, float] = {"relevance": 0.6, "freshness": 0.2, "level_brand": 0.2, "level_client": 0.15,
                                     "level_shared": 0.1}
WEIGHT_KEYS = tuple(DEFAULT_WEIGHTS)
FRESH_DAYS, AGING_DAYS = 30, 90
FRESHNESS_SCORE = {"fresh": 1.0, "aging": 0.5, "stale": 0.1, "unknown": 0.3}
APPROVED_FIRST = 0.05  # between two items that answer equally well, the one a person approved comes first
SNIPPET = 1200
SHARED_PROMOTION_LABEL = "Client contribution (anonymised, consented, independently reviewed)"
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_URL = re.compile(r"\bhttps?://\S+|\bwww\.\S+", re.I)
_PHONE = re.compile(r"(?<![\w])\+?\d[\d\s().-]{7,}\d")
_HANDLE = re.compile(r"(?<![\w@])@[A-Za-z0-9_]{2,30}\b")


# ---- pure helpers ---------------------------------------------------------------------------------------------------
def freshness(ts: datetime | None, now: datetime) -> str:
    if ts is None:
        return "unknown"
    age = (now - ts).total_seconds() / 86400
    return "fresh" if age <= FRESH_DAYS else ("aging" if age <= AGING_DAYS else "stale")


def check_weights(w: Any) -> dict[str, float]:
    """A complete weight set: every key, each a number in [0, 1], relevance > 0."""
    if not isinstance(w, dict) or set(w) != set(WEIGHT_KEYS):
        raise ValueError("weights must name exactly: " + ", ".join(WEIGHT_KEYS))
    out = {}
    for k in WEIGHT_KEYS:
        v = w[k]
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0.0 <= float(v) <= 1.0:
            raise ValueError(f"weight {k} must be a number between 0 and 1")
        out[k] = round(float(v), 6)
    if out["relevance"] <= 0:
        raise ValueError("relevance weight must be greater than 0")
    return out


def score(level: str, relevance: float, fresh: str, weights: dict[str, float]) -> float:
    return round(weights["relevance"] * max(0.0, min(1.0, relevance))
                 + weights["freshness"] * FRESHNESS_SCORE.get(fresh, 0.3)
                 + weights[f"level_{level}"], 6)


def rank(items: list[dict[str, Any]], weights: dict[str, float], k: int) -> list[dict[str, Any]]:
    order = {lv: i for i, lv in enumerate(LEVELS)}
    for it in items:
        it["score"] = round(score(it["level"], it["relevance"], it["provenance"]["freshness"], weights)
                            + (APPROVED_FIRST if it.get("claim_support") else 0.0), 6)
    items.sort(key=lambda it: (-it["score"], order[it["level"]], it["item_ref"]))
    return items[:k]


def strip_identifiers(text_in: str, names: list[str]) -> tuple[str, list[dict[str, Any]]]:
    """Remove e-mail addresses, URLs, phone numbers, @handles and the client's own names/ids. Returns the counts per
    kind (never the removed values)."""
    counts: dict[str, int] = {}
    out = text_in
    for kind, pat in (("email", _EMAIL), ("url", _URL), ("phone", _PHONE), ("handle", _HANDLE)):
        out, n = pat.subn(f"[{kind} removed]", out)
        if n:
            counts[kind] = counts.get(kind, 0) + n
    for name in sorted({n.strip() for n in names if n and len(n.strip()) >= 3}, key=len, reverse=True):
        out, n = re.subn(re.escape(name), "[client name removed]", out, flags=re.I)
        if n:
            counts["client_name"] = counts.get("client_name", 0) + n
    return out, [{"kind": k, "count": v} for k, v in sorted(counts.items())]


def _instruction_like(s: str) -> bool:
    from brain_nexus.sandbox.intelligence_collect import instruction_like_text

    return instruction_like_text(s)


def _refuse_secrets(*texts: str | None) -> None:
    kinds = sorted({k for t in texts if t for k in secret_kinds(t)})
    if kinds:
        raise ClientError(422, "SECRET_REFUSED", "the text looks like it contains a credential; it was not stored",
                          {"kinds": kinds})


def _sha(s: str) -> str:
    return hashlib.sha256(re.sub(r"\s+", " ", s.strip().lower()).encode("utf-8")).hexdigest()


def _human(p: Principal) -> None:
    if not p.human or is_client(p):
        raise ClientError(403, "HUMAN_REQUIRED", "a human internal principal is required")


def _ts(v: Any) -> datetime | None:
    if v is None or isinstance(v, datetime):
        return v
    return datetime.fromisoformat(str(v).replace("Z", "+00:00"))


def _not_of_the_library(conn: Connection, table: str, iid: str) -> None:
    """Mission 45: a section of a library entry is decided with its whole entry, never alone."""
    if conn.execute(text(f"SELECT entry_id FROM {table} WHERE item_id=:i"), {"i": iid}).scalar() is not None:
        raise ClientError(409, "DECIDE_IN_THE_LIBRARY", "this text belongs to an entry of the library; decide about the entry there")


def _not_open(conn: Connection, tenant_id: str, pid: str, message: str) -> ClientError:
    """The refusal after a consent / withdraw UPDATE matched nothing (Mission 41 Lane G, finding 3).

    An id that names none of this client's promotions (unknown, or another client's: the client's own RLS scope never
    sees that row) is absent, 404 ``NOT_FOUND``, the same answer for both, so it is no existence oracle. The client's
    own promotion in another state keeps the state machine's 409 ``INVALID_STATE`` (transitions unchanged)."""
    own = conn.execute(text("SELECT 1 FROM knowledge_promotions WHERE promotion_id=:p AND tenant_id=:t"),
                       {"p": pid, "t": tenant_id}).first()
    if own is None:
        return ClientError(404, "NOT_FOUND", "promotion not found")
    return ClientError(409, "INVALID_STATE", message)


@dataclass
class KnowledgeStore:
    db: Database
    settings: Settings
    embedder: SyntheticHashingEmbedder = field(default_factory=SyntheticHashingEmbedder)
    clock: Any = field(default=lambda: datetime.now(timezone.utc))

    def _vec(self, s: str) -> tuple[str, int]:
        b = self.embedder.embed([s])
        v = b.vectors[0]
        return vec_literal(v, len(v)), len(v)

    # ---- grants (client admin; per brand; default none) -----------------------------------------------------
    def list_grants(self, p: Principal, tenant_id: str, brand_id: str) -> dict[str, Any]:
        tenant_reader(p, tenant_id)
        if not is_platform_admin(p):
            brand_principal(p, tenant_id, brand_id)
        with self.db.scoped(tenant_id) as conn:
            index = node_index(conn)
            rows = [row(r) for r in conn.execute(text(
                "SELECT grant_id, brand_id, node_id, status, granted_by, granted_at, reason, revoked_by, revoked_at,"
                " revoke_reason FROM brand_knowledge_grants WHERE tenant_id=:t AND brand_id=:b"
                " ORDER BY granted_at DESC LIMIT 200"), {"t": tenant_id, "b": brand_id}).mappings()]
        for r in rows:
            r["node_path"] = path_label(index, str(r["node_id"])) if r["node_id"] else None
            r["scope"] = "node_subtree" if r["node_id"] else "all_client_intelligence"
        return {"tenant_id": tenant_id, "brand_id": brand_id, "grants": rows,
                "default": "none (a brand reads no client-level intelligence without an explicit grant)"}

    def grant(self, p: Principal, tenant_id: str, brand_id: str, body: dict[str, Any]) -> dict[str, Any]:
        require_client_admin(p, tenant_id)
        node = uuid_or_422(body["node_id"], "node_id") if body.get("node_id") else None
        reason = (body.get("reason") or "").strip()
        if not 3 <= len(reason) <= 500:
            raise ClientError(422, "VALIDATION_FAILED", "a reason (3-500 characters) is required")
        with self.db.scoped(tenant_id) as conn:
            if conn.execute(text("SELECT 1 FROM brands WHERE brand_id=:b AND tenant_id=:t"),
                            {"b": brand_id, "t": tenant_id}).first() is None:
                raise ClientError(404, "NOT_FOUND", "brand not found")
            if node is not None:
                index = node_index(conn)
                if node not in authorized_set(index, authorized_roots(conn, tenant_id)):
                    raise ClientError(403, "NICHE_NOT_AUTHORIZED", "the node is not inside this client's authorized "
                                      "taxonomy")
            have = conn.execute(text(
                "SELECT grant_id FROM brand_knowledge_grants WHERE tenant_id=:t AND brand_id=:b AND status='active'"
                " AND node_id IS NOT DISTINCT FROM CAST(:n AS uuid)"), {"t": tenant_id, "b": brand_id, "n": node}).first()
            if have is not None:
                return {"grant_id": str(have[0]), "created": False, "brand_id": brand_id, "node_id": node}
            gid = str(conn.execute(text(
                "INSERT INTO brand_knowledge_grants (tenant_id, brand_id, node_id, granted_by, reason)"
                " VALUES (:t, :b, :n, :a, :r) RETURNING grant_id"),
                {"t": tenant_id, "b": brand_id, "n": node, "a": p.actor_id, "r": reason}).scalar_one())
            audit_both(conn, self.settings, p, tenant_id, "client.knowledge.grant_created", gid,
                       {"grant_id": gid, "brand_id": brand_id, "node_id": node, "reason": reason}, brand=None)
        return {"grant_id": gid, "created": True, "brand_id": brand_id, "node_id": node}

    def revoke_grant(self, p: Principal, tenant_id: str, brand_id: str, grant_id: str,
                     body: dict[str, Any]) -> dict[str, Any]:
        require_client_admin(p, tenant_id)
        gid = uuid_or_422(grant_id, "grant_id")
        reason = (body.get("reason") or "").strip()
        if len(reason) < 3:
            raise ClientError(422, "VALIDATION_FAILED", "a reason (3-500 characters) is required")
        with self.db.scoped(tenant_id) as conn:
            r = conn.execute(text(
                "UPDATE brand_knowledge_grants SET status='revoked', revoked_by=:a, revoked_at=now(), revoke_reason=:r"
                " WHERE grant_id=:g AND tenant_id=:t AND brand_id=:b AND status='active' RETURNING grant_id"),
                {"a": p.actor_id, "r": reason, "g": gid, "t": tenant_id, "b": brand_id}).first()
            if r is None:
                raise ClientError(404, "NOT_FOUND", "no active grant with this id for this brand")
            audit_both(conn, self.settings, p, tenant_id, "client.knowledge.grant_revoked", gid,
                       {"grant_id": gid, "brand_id": brand_id, "reason": reason})
            entries, held = withdrawals.hold_grant(conn, self.settings, tenant=tenant_id, brand=brand_id, grant_id=gid,
                                                   actor_id=p.actor_id, reason=reason)
        withdrawals.publish(self.settings, entries)
        return {"grant_id": gid, "status": "revoked", "brand_id": brand_id, "held": held}

    # ---- private client intelligence ------------------------------------------------------------------------
    def add_client_item(self, p: Principal, tenant_id: str, body: dict[str, Any]) -> dict[str, Any]:
        require_client_admin(p, tenant_id)
        _human(p)
        title, content = body["title"].strip(), body["content"].strip()
        _refuse_secrets(title, content, body.get("source_label"), body.get("external_ref"))
        node = uuid_or_422(body["node_id"], "node_id") if body.get("node_id") else None
        basis = body.get("permission_basis") or "client_supplied"
        if basis not in PERMISSION_BASES:
            raise ClientError(422, "VALIDATION_FAILED", "permission_basis must be one of " + ", ".join(PERMISSION_BASES))
        said = ai_use.stated(p, body.get("ai_use"), body.get("ai_use_note"))
        quarantined = _instruction_like(f"{title}\n{content}")
        v, dim = self._vec(f"{title}\n{content}")
        with self.db.scoped(tenant_id) as conn:
            if node is not None:
                index = node_index(conn)
                if node not in authorized_set(index, authorized_roots(conn, tenant_id)):
                    raise ClientError(403, "NICHE_NOT_AUTHORIZED", "the node is not inside this client's authorized "
                                      "taxonomy")
            try:
                with conn.begin_nested():
                    iid = str(conn.execute(text(
                        "INSERT INTO client_intelligence_items (tenant_id, node_id, title, content, content_sha256,"
                        " origin, source_label, permission_basis, external_ref, published_at, expires_at, status,"
                        " quarantine_reason, synthetic, created_by, embedding, space_id, dim, embedding_synthetic,"
                        f" {ai_use.COLUMNS})"
                        " VALUES (:t, :n, :ti, :c, :h, 'human', :sl, :pb, :er, :pub, :exp, :st, :qr, :syn, :a,"
                        f" CAST(:v AS vector), :sp, :dim, true, {ai_use.VALUES}) RETURNING item_id"),
                        {**said, "t": tenant_id, "n": node, "ti": title, "c": content, "h": _sha(f"{title}\n{content}"),
                         "sl": (body.get("source_label") or "client team").strip()[:200], "pb": basis,
                         "er": body.get("external_ref"), "pub": _ts(body.get("published_at")),
                         "exp": _ts(body.get("expires_at")), "st": "quarantined" if quarantined else "active",
                         "qr": "instruction-like text" if quarantined else None,
                         "syn": bool(body.get("synthetic", False)), "a": p.actor_id, "v": v,
                         "sp": self.embedder.embedder_id, "dim": dim}).scalar_one())
            except IntegrityError:
                raise ClientError(409, "DUPLICATE", "the same intelligence already exists for this node") from None
            enrichment.apply(conn, level="client", tenant=tenant_id, item_id=iid, node_id=node, title=title,
                             content=content, synthetic=bool(body.get("synthetic", False)), embedder=self.embedder,
                             dedupe=not quarantined)
            audit_both(conn, self.settings, p, tenant_id, "client.knowledge.item_added", iid,
                       {"item_id": iid, "node_id": node, "quarantined": quarantined}, niche=node)
        return {"item_id": iid, "status": "quarantined" if quarantined else "active", "review_state": "unreviewed",
                "node_id": node}

    def review_client_item(self, p: Principal, tenant_id: str, item_id: str, body: dict[str, Any]) -> dict[str, Any]:
        require_client_admin(p, tenant_id)
        _human(p)
        iid = uuid_or_422(item_id, "item_id")
        decision = body["decision"]
        with self.db.scoped(tenant_id) as conn:
            cur = conn.execute(text("SELECT created_by, review_state, status FROM client_intelligence_items"
                                    " WHERE item_id=:i AND tenant_id=:t FOR UPDATE"),
                               {"i": iid, "t": tenant_id}).mappings().first()
            if cur is None:
                raise ClientError(404, "NOT_FOUND", "client intelligence item not found")
            if is_same_person(conn, tenant_id, p, cur["created_by"]):
                raise ClientError(403, SELF_APPROVAL, "the author of an item cannot review it")
            if cur["review_state"] != "unreviewed" or cur["status"] != "active":
                raise ClientError(409, "INVALID_STATE", f"item is {cur['status']} / {cur['review_state']}")
            _not_of_the_library(conn, "client_intelligence_items", iid)
            conn.execute(text("UPDATE client_intelligence_items SET review_state=:d, reviewed_by=:a, reviewed_at=now()"
                              " WHERE item_id=:i"), {"d": "approved" if decision == "approve" else "rejected",
                                                     "a": p.actor_id, "i": iid})
            audit_both(conn, self.settings, p, tenant_id, "client.knowledge.item_reviewed", iid,
                       {"item_id": iid, "decision": decision, "note": body.get("note")})
        return {"item_id": iid, "review_state": "approved" if decision == "approve" else "rejected"}

    def revoke_client_item(self, p: Principal, tenant_id: str, item_id: str, body: dict[str, Any]) -> dict[str, Any]:
        require_client_admin(p, tenant_id)
        iid = uuid_or_422(item_id, "item_id")
        reason = (body.get("reason") or "").strip()[:500] or "no reason given"
        with self.db.scoped(tenant_id) as conn:
            _not_of_the_library(conn, "client_intelligence_items", iid)
            r = conn.execute(text("UPDATE client_intelligence_items SET status='revoked', revoked_by=:a, revoked_at=now(), revoke_reason=:r WHERE item_id=:i AND"
                                  " tenant_id=:t AND status <> 'revoked' RETURNING item_id"),
                             {"i": iid, "t": tenant_id, "a": p.actor_id, "r": reason}).first()
            if r is None:
                raise ClientError(404, "NOT_FOUND", "no live client intelligence item with this id")
            audit_both(conn, self.settings, p, tenant_id, "client.knowledge.item_revoked", iid,
                       {"item_id": iid, "reason": reason})
            entries, held = withdrawals.hold_item(conn, self.settings, level="client", item_id=iid, tenant=tenant_id,
                                                  actor_id=p.actor_id, reason=reason)
            entries += withdrawals.take_back_copies(conn, self.settings, tenant=tenant_id, item_ids=[iid])
        withdrawals.publish(self.settings, entries)
        return {"item_id": iid, "status": "revoked", "held": held}

    def list_client_items(self, p: Principal, tenant_id: str, brand_id: str | None = None,
                          limit: int = 100) -> dict[str, Any]:
        """Tenant-wide members see the client's intelligence; a brand view (``brand_id``) shows exactly what that
        brand may read: the brand-scoped RLS returns only granted items."""
        tenant_reader(p, tenant_id)
        if brand_id is None and p.scope.brand_id is not None:
            brand_id = p.scope.brand_id
        if brand_id is not None and not is_platform_admin(p):
            brand_principal(p, tenant_id, brand_id)
        with self.db.scoped(tenant_id, brand_id) as conn:
            index = node_index(conn)
            rows = [row(r) for r in conn.execute(text(
                "SELECT item_id, node_id, title, left(content, 600) AS content, origin, source_id, source_label,"
                " permission_basis, external_ref, published_at, collected_at, expires_at, review_state, reviewed_by,"
                " reviewed_at, status, quarantine_reason, synthetic, created_by, created_at, revoked_by, revoked_at, revoke_reason"
                " FROM client_intelligence_items WHERE tenant_id=:t" + (" AND entry_id IS NULL" if brand_id is None else "") +
                " ORDER BY created_at DESC LIMIT :l"),
                {"t": tenant_id, "l": max(1, min(limit, 500))}).mappings()]
        for r in rows:
            r["node_path"] = path_label(index, str(r["node_id"])) if r["node_id"] and str(r["node_id"]) in index \
                else None
        return {"tenant_id": tenant_id, "brand_id": brand_id, "items": rows,
                "visibility": "brand grant (RLS)" if brand_id else "tenant-wide"}

    # ---- shared industry knowledge (platform) ---------------------------------------------------------------
    def add_shared_item(self, p: Principal, body: dict[str, Any]) -> dict[str, Any]:
        """A platform admin enters one item from a platform-curated MANUAL source (the source carries the
        permission basis and compliance metadata). Collected items arrive through the acquisition engine."""
        require_platform_admin(p)
        sid = uuid_or_422(body["source_id"], "source_id")
        title, content = body["title"].strip(), body["content"].strip()
        _refuse_secrets(title, content, body.get("external_ref"))
        quarantined = _instruction_like(f"{title}\n{content}")
        v, dim = self._vec(f"{title}\n{content}")
        op = operator_tenant()
        with self.db.scoped(op) as conn:
            claim(conn, op, platform=True)
            src = conn.execute(text("SELECT source_id, node_id, name, permission_basis, collector, status, level"
                                    " FROM knowledge_sources WHERE source_id=:s AND tenant_id=:t"),
                               {"s": sid, "t": op}).mappings().first()
            if src is None or src["level"] != "shared":
                raise ClientError(404, "NOT_FOUND", "platform knowledge source not found")
            if src["status"] != "active" or src["collector"] != "manual":
                raise ClientError(409, "SOURCE_NOT_MANUAL", "manual entry needs an active manual platform source")
            index = node_index(conn)
            node = uuid_or_422(body["node_id"], "node_id") if body.get("node_id") else str(src["node_id"])
            if node not in subtree(index, str(src["node_id"])) or decorate(index, node)["effective_status"] != "active":
                raise ClientError(422, "VALIDATION_FAILED", "node must be the source's node or below it, and active")
            try:
                with conn.begin_nested():
                    iid = str(conn.execute(text(
                        "INSERT INTO shared_knowledge_items (tenant_id, node_id, title, content, content_sha256,"
                        " source_kind, source_id, source_label, permission_basis, external_ref, published_at,"
                        " expires_at, status, quarantine_reason, synthetic, created_by, embedding, space_id, dim,"
                        " embedding_synthetic) VALUES (:t, :n, :ti, :c, :h, 'curated_source', :s, :sl, :pb, :er, :pub,"
                        " :exp, :st, :qr, :syn, :a, CAST(:v AS vector), :sp, :dim, true) RETURNING item_id"),
                        {"t": op, "n": node, "ti": title, "c": content, "h": _sha(f"{title}\n{content}"), "s": sid,
                         "sl": src["name"][:200], "pb": src["permission_basis"], "er": body.get("external_ref"),
                         "pub": _ts(body.get("published_at")), "exp": _ts(body.get("expires_at")),
                         "st": "quarantined" if quarantined else "active",
                         "qr": "instruction-like text" if quarantined else None,
                         "syn": bool(body.get("synthetic", False)), "a": p.actor_id, "v": v,
                         "sp": self.embedder.embedder_id, "dim": dim}).scalar_one())
            except IntegrityError:
                raise ClientError(409, "DUPLICATE", "the same shared knowledge already exists for this node") from None
            enrichment.apply(conn, level="shared", tenant=op, item_id=iid, node_id=node, title=title, content=content,
                             synthetic=bool(body.get("synthetic", False)), embedder=self.embedder, index=index,
                             dedupe=not quarantined)
            audit_event(conn, self.settings, tenant=op, actor=p.actor_id, event_type="platform.knowledge.shared_added",
                        ref=iid, detail={"item_id": iid, "node_id": node, "source_id": sid,
                                         "quarantined": quarantined}, niche=node)
        return {"item_id": iid, "status": "quarantined" if quarantined else "active", "review_state": "unreviewed",
                "node_id": node}

    def review_shared_item(self, p: Principal, item_id: str, body: dict[str, Any]) -> dict[str, Any]:
        require_platform_admin(p)
        iid = uuid_or_422(item_id, "item_id")
        op = operator_tenant()
        decision = body["decision"]
        with self.db.scoped(op) as conn:
            claim(conn, op, platform=True)
            cur = conn.execute(text("SELECT created_by, review_state, status, source_kind FROM shared_knowledge_items"
                                    " WHERE item_id=:i AND tenant_id=:t FOR UPDATE"),
                               {"i": iid, "t": op}).mappings().first()
            if cur is None:
                raise ClientError(404, "NOT_FOUND", "shared knowledge item not found")
            if is_same_person(conn, op, p, cur["created_by"]):
                raise ClientError(403, SELF_APPROVAL, "the platform admin who added an item cannot review it")
            if cur["review_state"] != "unreviewed" or cur["status"] != "active":
                raise ClientError(409, "INVALID_STATE", f"item is {cur['status']} / {cur['review_state']}")
            _not_of_the_library(conn, "shared_knowledge_items", iid)
            conn.execute(text("UPDATE shared_knowledge_items SET review_state=:d, reviewed_by=:a, reviewed_at=now()"
                              " WHERE item_id=:i"), {"d": "approved" if decision == "approve" else "rejected",
                                                     "a": p.actor_id, "i": iid})
            audit_event(conn, self.settings, tenant=op, actor=p.actor_id,
                        event_type="platform.knowledge.shared_reviewed", ref=iid,
                        detail={"item_id": iid, "decision": decision, "note": body.get("note")})
        return {"item_id": iid, "review_state": "approved" if decision == "approve" else "rejected"}

    def revoke_shared_item(self, p: Principal, item_id: str, body: dict[str, Any]) -> dict[str, Any]:
        require_platform_admin(p)
        iid = uuid_or_422(item_id, "item_id")
        op = operator_tenant()
        reason = (body.get("reason") or "").strip()[:500] or "no reason given"
        with self.db.scoped(op) as conn:
            claim(conn, op, platform=True)
            _not_of_the_library(conn, "shared_knowledge_items", iid)
            r = conn.execute(text("UPDATE shared_knowledge_items SET status='revoked', revoked_by=:a, revoked_at=now(), revoke_reason=:r WHERE item_id=:i AND"
                                  " tenant_id=:t AND status <> 'revoked' RETURNING item_id"),
                             {"i": iid, "t": op, "a": p.actor_id, "r": reason}).first()
            if r is None:
                raise ClientError(404, "NOT_FOUND", "no live shared knowledge item with this id")
            audit_event(conn, self.settings, tenant=op, actor=p.actor_id,
                        event_type="platform.knowledge.shared_revoked", ref=iid,
                        detail={"item_id": iid, "reason": reason})
            entries, held = withdrawals.hold_item(conn, self.settings, level="shared", item_id=iid, tenant=op,
                                                  actor_id=p.actor_id, reason=reason)
        withdrawals.publish(self.settings, entries)
        return {"item_id": iid, "status": "revoked", "held": held}

    def list_shared(self, p: Principal, *, tenant_id: str | None = None, node_id: str | None = None,
                    limit: int = 100) -> dict[str, Any]:
        """Platform admin: every shared item (or one node's subtree). A client member: only items of nodes inside
        its client's authorized taxonomy (computed under the client's own RLS first)."""
        op = operator_tenant()
        node = uuid_or_422(node_id, "node_id") if node_id else None
        if is_platform_admin(p) and tenant_id in (None, op):
            allowed = None
        else:
            tid = tenant_id or p.scope.tenant_id
            tenant_reader(p, tid)
            with self.db.scoped(tid) as conn:
                index = node_index(conn)
                allowed = set(authorized_set(index, authorized_roots(conn, tid)))
        with self.db.scoped(op) as conn:
            index = node_index(conn)
            nodes = subtree(index, node) if node else None
            if allowed is not None:
                nodes = (nodes & allowed) if nodes is not None else allowed
            rows = [] if nodes is not None and not nodes else [row(r) for r in conn.execute(text(
                "SELECT item_id, node_id, title, left(content, 600) AS content, source_kind, source_label,"
                " permission_basis, external_ref, published_at, collected_at, expires_at, review_state, status,"
                " synthetic, created_at, revoked_by, revoked_at, revoke_reason FROM shared_knowledge_items WHERE tenant_id=:t"
                + (" AND entry_id IS NULL" if allowed is None else " AND (valid_from IS NULL OR valid_from <= now())")
                + (" AND node_id = ANY(CAST(:nodes AS uuid[]))" if nodes is not None else "")
                + (" AND status = 'active'" if allowed is not None else "")
                + " ORDER BY created_at DESC LIMIT :l"),
                {"t": op, "nodes": sorted(nodes or ()), "l": max(1, min(limit, 500))}).mappings()]
        for r in rows:
            r["node_path"] = path_label(index, str(r["node_id"])) if str(r["node_id"]) in index else None
        return {"items": rows, "scope": "platform" if allowed is None else "authorized_taxonomy", "label": LABEL}

    # ---- promotions: client item -> shared knowledge ----------------------------------------------------------
    def _client_names(self, conn: Connection, tenant_id: str) -> list[str]:
        t = conn.execute(text("SELECT tenant_id, name, display_name FROM tenants WHERE tenant_id=:t"),
                         {"t": tenant_id}).mappings().first() or {}
        names = [tenant_id, t.get("name") or "", t.get("display_name") or ""]
        for b in conn.execute(text("SELECT brand_id, name FROM brands WHERE tenant_id=:t"), {"t": tenant_id}):
            names += [b[0], b[1] or ""]
        return names

    def _own_admin(self, p: Principal, tenant_id: str) -> None:
        """Proposal and consent are the client's own acts: a platform admin can never give them on its behalf."""
        if is_platform_admin(p):
            raise ClientError(403, "CLIENT_ADMIN_REQUIRED", "only the client's own admin may propose or consent")
        require_client_admin(p, tenant_id)
        _human(p)

    def propose_promotion(self, p: Principal, tenant_id: str, body: dict[str, Any]) -> dict[str, Any]:
        self._own_admin(p, tenant_id)
        iid = uuid_or_422(body["client_item_id"], "client_item_id")
        node = uuid_or_422(body["node_id"], "node_id")
        with self.db.scoped(tenant_id) as conn:
            item = conn.execute(text("SELECT title, content, status, review_state FROM client_intelligence_items"
                                     " WHERE item_id=:i AND tenant_id=:t"), {"i": iid, "t": tenant_id}
                                ).mappings().first()
            if item is None:
                raise ClientError(404, "NOT_FOUND", "client intelligence item not found")
            if item["status"] != "active" or item["review_state"] != "approved":
                raise ClientError(409, "NOT_PROMOTABLE", "only active, independently approved client items can be "
                                  "proposed for sharing")
            index = node_index(conn)
            if node not in authorized_set(index, authorized_roots(conn, tenant_id)):
                raise ClientError(403, "NICHE_NOT_AUTHORIZED", "the target node is not inside this client's "
                                  "authorized taxonomy")
            names = self._client_names(conn, tenant_id)
            title, s1 = strip_identifiers(item["title"], names)
            content, s2 = strip_identifiers(item["content"], names)
            _refuse_secrets(title, content)
            merged: dict[str, int] = {}
            for s in s1 + s2:
                merged[s["kind"]] = merged.get(s["kind"], 0) + s["count"]
            stripped = [{"kind": k, "count": v} for k, v in sorted(merged.items())]
            try:
                with conn.begin_nested():
                    pid = str(conn.execute(text(
                        "INSERT INTO knowledge_promotions (tenant_id, client_item_id, node_id, title, content,"
                        " content_sha256, stripped, proposed_by, proposed_by_user) VALUES (:t, :i, :n, :ti, :c, :h,"
                        " CAST(:s AS jsonb), :a, :u) RETURNING promotion_id"),
                        {"t": tenant_id, "i": iid, "n": node, "ti": title, "c": content,
                         "h": _sha(f"{title}\n{content}"), "s": json.dumps(stripped), "a": p.actor_id,
                         "u": p.user_id}).scalar_one())
            except IntegrityError:
                shared = ai_use.copies_of(conn, tenant_id, "item_id", iid)
                claim(conn, operator_tenant())
                live = conn.execute(text("SELECT status = 'active' FROM shared_knowledge_items WHERE item_id = ANY(CAST(:i AS uuid[]))"), {"i": shared}).scalar()
                if live is None:
                    raise ClientError(409, "ALREADY_PROPOSED", "this item already has an open promotion") from None
                if live:
                    raise ClientError(409, "ALREADY_SHARED", "an anonymised copy of this text is already shared with every client") from None
                raise ClientError(409, "SHARED_BEFORE", "this text was shared before and its shared copy was taken back; the same text cannot be offered a second "
                                  "time. To share it again, add it as a new text in new words, have it approved, and propose that one") from None
            audit_both(conn, self.settings, p, tenant_id, "client.knowledge.promotion_proposed", pid,
                       {"promotion_id": pid, "client_item_id": iid, "node_id": node, "stripped": stripped},
                       niche=node)
        return {"promotion_id": pid, "status": "proposed", "title": title, "content": content, "stripped": stripped,
                "next": "client admin records consent; then an independent platform reviewer decides"}

    def consent_promotion(self, p: Principal, tenant_id: str, promotion_id: str,
                          body: dict[str, Any]) -> dict[str, Any]:
        self._own_admin(p, tenant_id)
        pid = uuid_or_422(promotion_id, "promotion_id")
        statement = (body.get("statement") or "").strip()
        if not 10 <= len(statement) <= 500:
            raise ClientError(422, "VALIDATION_FAILED", "a consent statement (10-500 characters) is required")
        with self.db.scoped(tenant_id) as conn:
            r = conn.execute(text(
                "UPDATE knowledge_promotions SET status='consented', consent_by=:a, consent_by_user=:u,"
                " consent_at=now(), consent_statement=:s WHERE promotion_id=:p AND tenant_id=:t AND status='proposed'"
                " RETURNING promotion_id"), {"a": p.actor_id, "u": p.user_id, "s": statement, "p": pid,
                                             "t": tenant_id}).first()
            if r is None:
                raise _not_open(conn, tenant_id, pid, "no proposed promotion with this id")
            audit_both(conn, self.settings, p, tenant_id, "client.knowledge.promotion_consented", pid,
                       {"promotion_id": pid})
        return {"promotion_id": pid, "status": "consented"}

    def withdraw_promotion(self, p: Principal, tenant_id: str, promotion_id: str) -> dict[str, Any]:
        self._own_admin(p, tenant_id)
        pid = uuid_or_422(promotion_id, "promotion_id")
        with self.db.scoped(tenant_id) as conn:
            r = conn.execute(text("UPDATE knowledge_promotions SET status='withdrawn' WHERE promotion_id=:p AND"
                                  " tenant_id=:t AND status IN ('proposed', 'consented') RETURNING promotion_id"),
                             {"p": pid, "t": tenant_id}).first()
            if r is None:
                raise _not_open(conn, tenant_id, pid, "no open promotion with this id")
            audit_both(conn, self.settings, p, tenant_id, "client.knowledge.promotion_withdrawn", pid,
                       {"promotion_id": pid})
        return {"promotion_id": pid, "status": "withdrawn"}

    def list_promotions(self, p: Principal, tenant_id: str) -> dict[str, Any]:
        tenant_reader(p, tenant_id)
        with self.db.scoped(tenant_id) as conn:
            index = node_index(conn)
            rows = [row(r) for r in conn.execute(text(
                "SELECT promotion_id, client_item_id, node_id, title, left(content, 600) AS content, stripped, status,"
                " proposed_by, proposed_at, consent_by, consent_at, reviewer_id, reviewed_at, review_note,"
                " shared_item_id FROM knowledge_promotions WHERE tenant_id=:t ORDER BY proposed_at DESC LIMIT 200"),
                {"t": tenant_id}).mappings()]
        for r in rows:
            r["node_path"] = path_label(index, str(r["node_id"])) if str(r["node_id"]) in index else None
        return {"tenant_id": tenant_id, "promotions": rows}

    def review_queue(self, p: Principal) -> dict[str, Any]:
        """Consented promotions of every client (platform reviewer). Each client is read in its own RLS scope."""
        require_platform_admin(p)
        from brain_nexus.core.clients import ClientStore

        clients = [t for t in ClientStore(self.db, self.settings).tenant_ids() if t != operator_tenant()]
        with self.db.scoped(operator_tenant()) as conn:
            audit_event(conn, self.settings, tenant=operator_tenant(), actor=p.actor_id,
                        event_type="platform.knowledge.promotions_viewed", ref=operator_tenant(),
                        detail={"clients": len(clients)})
        out = []
        for t in clients:
            with self.db.scoped(t) as conn:
                index = node_index(conn)
                for r in conn.execute(text(
                        "SELECT promotion_id, tenant_id, node_id, title, content, stripped, status, proposed_by,"
                        " proposed_at, consent_by, consent_at, consent_statement FROM knowledge_promotions"
                        " WHERE tenant_id=:t AND status IN ('proposed', 'consented') ORDER BY proposed_at"),
                        {"t": t}).mappings():
                    d = row(r)
                    d["node_path"] = path_label(index, str(d["node_id"])) if str(d["node_id"]) in index else None
                    d["reviewable"] = d["status"] == "consented"
                    out.append(d)
        return {"promotions": out, "label": LABEL}

    def review_promotion(self, p: Principal, tenant_id: str, promotion_id: str, body: dict[str, Any]) -> dict[str, Any]:
        require_platform_admin(p)
        _human(p)
        pid = uuid_or_422(promotion_id, "promotion_id")
        decision = body["decision"]
        op = operator_tenant()
        p = signed_in(self.db, p)
        with self.db.scoped(tenant_id) as conn:
            claim(conn, tenant_id, platform=True)
            pr = conn.execute(text("SELECT * FROM knowledge_promotions WHERE promotion_id=:p AND tenant_id=:t"
                                   " FOR UPDATE"), {"p": pid, "t": tenant_id}).mappings().first()
            if pr is None:
                raise ClientError(404, "NOT_FOUND", "promotion not found")
            if (is_same_person(conn, tenant_id, p, pr["proposed_by"], pr["consent_by"])
                    or (p.user_id is not None and p.user_id in (pr["proposed_by_user"], pr["consent_by_user"]))):
                raise ClientError(403, SELF_APPROVAL, "the proposer or consenting admin cannot review the promotion")
            if pr["status"] == "proposed":
                raise ClientError(409, "CONSENT_REQUIRED", "the client admin has not recorded consent")
            if pr["status"] != "consented":
                raise ClientError(409, "INVALID_STATE", f"promotion is {pr['status']}")
            shared_id = None
            if decision == "approve":
                # locked: a withdrawal or a no that comes now waits, and then finds the copy that is made here
                own = conn.execute(text(f"SELECT i.synthetic, {ai_use.KNOWLEDGE}, i.status = 'active' AND i.review_state = 'approved' FROM"
                                        " client_intelligence_items i WHERE i.item_id=:i FOR UPDATE"), {"i": pr["client_item_id"]}).first()
                if own is None or not own[2]:
                    raise ClientError(409, "NOT_PROMOTABLE", "the client no longer uses this text; it cannot be shared")
                if not own[1]:
                    raise ClientError(409, "AI_USE_NOT_ALLOWED", "nobody at the client recorded that AI may read this; first that, then the "
                                      "platform may use it")
                syn, said = own[0], ai_use.stated(p, "allowed", "the client allowed it and agreed to share it")
                v, dim = self._vec(f"{pr['title']}\n{pr['content']}")
                claim(conn, op, platform=True)
                index = node_index(conn)
                if decorate(index, str(pr["node_id"]))["effective_status"] != "active":
                    raise ClientError(409, "NODE_RETIRED", "the target node was retired")
                try:
                    with conn.begin_nested():
                        shared_id = str(conn.execute(text(
                            "INSERT INTO shared_knowledge_items (tenant_id, node_id, title, content, content_sha256,"
                            " source_kind, promotion_id, source_label, permission_basis, review_state, reviewed_by,"
                            " reviewed_at, synthetic, created_by, embedding, space_id, dim, embedding_synthetic,"
                            f" {ai_use.COLUMNS})"
                            " VALUES (:t, :n, :ti, :c, :h, 'promotion', :p, :sl, 'client_supplied', 'approved', :a,"
                            f" now(), :syn, :a, CAST(:v AS vector), :sp, :dim, true, {ai_use.VALUES}) RETURNING item_id"),
                            {**said, "t": op, "n": pr["node_id"], "ti": pr["title"], "c": pr["content"],
                             "h": pr["content_sha256"], "p": pid, "sl": SHARED_PROMOTION_LABEL, "a": p.actor_id,
                             "syn": bool(syn), "v": v, "sp": self.embedder.embedder_id, "dim": dim}).scalar_one())
                except IntegrityError:
                    raise ClientError(409, "ALREADY_SHARED", "identical shared knowledge already exists for this "
                                      "node") from None
                enrichment.apply(conn, level="shared", tenant=op, item_id=shared_id, node_id=str(pr["node_id"]),
                                 title=pr["title"], content=pr["content"], synthetic=bool(syn),
                                 embedder=self.embedder, index=index)
                claim(conn, tenant_id, platform=True)
            conn.execute(text(
                "UPDATE knowledge_promotions SET status=:s, reviewer_id=:a, reviewer_user=:u, reviewed_at=now(),"
                " review_note=:n, shared_item_id=:sh WHERE promotion_id=:p"),
                {"s": "approved" if decision == "approve" else "rejected", "a": p.actor_id, "u": p.user_id,
                 "n": body.get("note"), "sh": shared_id, "p": pid})
            audit_both(conn, self.settings, p, tenant_id, "client.knowledge.promotion_" +
                       ("approved" if decision == "approve" else "rejected"), pid,
                       {"promotion_id": pid, "shared_item_id": shared_id}, niche=str(pr["node_id"]))
        return {"promotion_id": pid, "status": "approved" if decision == "approve" else "rejected",
                "shared_item_id": shared_id}


# Mission 43: the closest passage of an item decides its distance (an item without chunks keeps its own vector), and a
# near duplicate is left out while its original can be given in its place: found under the same conditions (``where``, so also
# readable for AI and for this agent), and not less reviewed.
_BEST = ("least(i.embedding <=> CAST(:q AS vector), coalesce(c.distance, 2)) AS distance, c.seq AS chunk_seq,"
         " c.content AS chunk_content")
_CHUNK = ("LEFT JOIN LATERAL (SELECT k.seq, k.content, k.embedding <=> CAST(:q AS vector) AS distance"
          " FROM knowledge_chunks k WHERE k.level = '{level}' AND k.item_id = i.item_id AND k.tenant_id = i.tenant_id"
          " AND k.space_id = :sp AND k.dim = :dim ORDER BY distance, k.seq LIMIT 1) c ON true")
_FIRST = "(i.item_id = ANY(CAST(:first AS uuid[]))) DESC"  # found by words or meaning; the nearest vectors fill up
_ITEM = re.compile(r"\bi\.")


def _not_duplicate(table: str, where: str) -> str:
    return (f" AND NOT EXISTS (SELECT 1 FROM {table} o WHERE o.item_id = i.semantic_duplicate_of AND {_ITEM.sub('o.', where)}"
            " AND (o.review_state = 'approved' OR i.review_state <> 'approved'))")


# Mission 45: what an entry of the library carries. ``FILTERS`` holds one condition per filter a caller may set.
TRUST = ("low", "normal", "high")
_ENTRY = "i.entry_id, i.entry_version, i.section, i.agents, i.trust, i.valid_from, i.purpose"
_LIVE = ("i.tenant_id=:t AND i.status='active' AND i.purpose <> 'guide' AND (i.expires_at IS NULL OR i.expires_at > :now)"
         " AND (i.valid_from IS NULL OR i.valid_from <= :now)")
FILTERS = {"ai_use": ai_use.KNOWLEDGE,  # always on: without a recorded permission AI does not read it (TR15-01)
           "review": "i.review_state = 'approved'",  # always on when something is made from the answer (T06/T08, R1.13)
           "agent": "(cardinality(i.agents) = 0 OR CAST(:role AS text) = ANY(i.agents))",
           "trust": "i.trust = ANY(CAST(:trusts AS text[]))",
           "age": "coalesce(i.published_at, i.collected_at) >= CAST(:oldest AS timestamptz)",
           "category": "(i.node_id IS NULL OR i.node_id = ANY(CAST(:near AS uuid[])))"}


# ---- the composer ----------------------------------------------------------------------------------------------------
@dataclass
class KnowledgeComposer:
    db: Database
    settings: Settings
    embedder: SyntheticHashingEmbedder = field(default_factory=SyntheticHashingEmbedder)
    clock: Any = field(default=lambda: datetime.now(timezone.utc))

    def compose(self, p: Principal, tenant_id: str, brand_id: str, query: str, *, k: int = 8,
                levels: tuple[str, ...] = LEVELS, agent_role: str | None = None, node_id: str | None = None,
                min_trust: str | None = None, max_age_days: int | None = None, approved_only: bool = False) -> dict[str, Any]:
        """``agent_role`` / ``node_id`` / ``min_trust`` / ``max_age_days`` narrow what may come back (Mission 45);
        ``left_out`` counts what matched the words of the question and was held back by each of them.
        ``approved_only``: what content is made from (Mission 48): only what another person approved. Pages show the rest, marked."""
        if not 1 <= k <= 30:
            raise ClientError(422, "VALIDATION_FAILED", "k must be 1..30")
        if min_trust is not None and min_trust not in TRUST:
            raise ClientError(422, "VALIDATION_FAILED", "min_trust must be low, normal or high")
        if max_age_days is not None and not 1 <= max_age_days <= 36500:
            raise ClientError(422, "VALIDATION_FAILED", "max_age_days must be 1..36500")
        node_id = uuid_or_422(node_id, "node_id") if node_id else None
        bad = [lv for lv in levels if lv not in LEVELS]
        if bad or not levels:
            raise ClientError(422, "VALIDATION_FAILED", "levels must be a non-empty subset of shared, client, brand")
        query = (query or "").strip()[:4000]
        if not query:
            raise ClientError(422, "VALIDATION_FAILED", "query is required")
        bp = brand_principal(p, tenant_id, brand_id)
        now = self.clock()
        qv = self.embedder.embed([query]).vectors[0]
        q, dim = vec_literal(qv, len(qv)), len(qv)
        per = max(k, 8)
        live = _LIVE
        trusts = list(TRUST[TRUST.index(min_trust):]) if min_trust else list(TRUST)
        oldest = now - timedelta(days=max_age_days) if max_age_days else None
        asked_for = [n for n, on in (("ai_use", True), ("review", approved_only), ("agent", agent_role), ("trust", min_trust), ("age", max_age_days),
                                     ("category", node_id)) if on]
        narrow = "".join(f" AND {FILTERS[n]}" for n in asked_for)
        given: dict[str, Any] = {"role": agent_role, "trusts": trusts, "oldest": oldest}
        left_out = dict.fromkeys(("ai_use", *(("review",) if approved_only else ()), "agent", "trust", "age", "category"), 0)

        def held_back(conn: Connection, table: str, ids: list[str], tenant: str) -> None:
            if not ids:
                return
            counts = conn.execute(text("SELECT " + ", ".join(f"count(*) FILTER (WHERE NOT {FILTERS[n]})" for n in asked_for)
                                       + f" FROM {table} i WHERE i.tenant_id=:t AND i.item_id = ANY(CAST(:ids AS uuid[]))"),
                                  {**given, "t": tenant, "ids": ids}).one()
            for n, c in zip(asked_for, counts, strict=True):
                left_out[n] += int(c)

        meaning = semantic.look(self.db, self.settings, bp, brand_id, query, levels=levels)
        # 1. authorization first: everything below is read under the client's own (tenant, brand) RLS claim
        with self.db.scoped(tenant_id, brand_id) as conn:
            if conn.execute(text("SELECT 1 FROM brands WHERE brand_id=:b AND tenant_id=:t"),
                            {"b": brand_id, "t": tenant_id}).first() is None:
                raise ClientError(404, "NOT_FOUND", "brand not found")
            index = node_index(conn)
            if node_id is not None:
                if node_id not in index:
                    raise ClientError(404, "NOT_FOUND", "category not found")
                given["near"] = sorted(set(lineage(index, node_id)) | subtree(index, node_id))
            allowed = authorized_set(index, authorized_roots(conn, tenant_id))
            selected = brand_selected_nodes(conn, index, tenant_id, brand_id, allowed)
            guide_areas = subject_guides.areas(index, allowed, selected)
            guide_rows = subject_guides.stored(conn, "client", tenant_id, guide_areas, now, agent_role) if "client" in levels else []
            grants = [row(r) for r in conn.execute(text(
                "SELECT grant_id, node_id FROM brand_knowledge_grants WHERE tenant_id=:t AND brand_id=:b"
                " AND status='active'"), {"t": tenant_id, "b": brand_id}).mappings()]
            withdrawn = revocation.withdrawn_items(conn, brand_id)
            grants = [g for g in grants if str(g["grant_id"]) not in withdrawn]
            asked = search.Query.of(query, search.terms_in_force(conn))
            # without a grant the row policy still shows what was fed for this brand alone
            first = [] if "client" not in levels else [*meaning.ids("client"), *search.candidates(
                conn, "client_intelligence_items", asked, live, {"t": tenant_id, "now": now})]
            held_back(conn, "client_intelligence_items", first, tenant_id)
            client_rows = [] if "client" not in levels else [row(r) for r in conn.execute(text(
                "SELECT i.item_id, i.node_id, i.title, i.content, i.origin, i.source_label, i.permission_basis,"
                " i.published_at, i.collected_at, i.expires_at, i.review_state, i.synthetic, i.embedding_synthetic,"
                f" i.topics, i.brand_id, {_ENTRY}, {_BEST} FROM client_intelligence_items i {_CHUNK.format(level='client')}"
                f" WHERE {live}{narrow} AND i.space_id=:sp AND i.dim=:dim"
                f"{_not_duplicate('client_intelligence_items', live + narrow)} ORDER BY {_FIRST}, distance, i.item_id LIMIT :n"),
                {**given, "first": first, "q": q, "t": tenant_id, "sp": self.embedder.embedder_id, "dim": dim, "now": now,
                 "n": per + len(first)}).mappings()]
        kids = children_map(index)
        scope_nodes: set[str] = set()
        for s in selected:
            sid = str(s["node_id"])
            scope_nodes |= set(lineage(index, sid)) | subtree(index, sid, kids)
        scope_nodes &= set(allowed)
        # 2. shared: the operator tenant's items, ONLY for the authorized + selected node set
        shared_rows: list[dict[str, Any]] = []
        if "shared" in levels:  # an entry without a category is for the whole platform
            with self.db.scoped(operator_tenant()) as conn:
                nodes = {"t": operator_tenant(), "now": now, "nodes": sorted(scope_nodes)}
                mine = " AND (i.node_id IS NULL OR i.node_id = ANY(CAST(:nodes AS uuid[])))"
                first = [*meaning.ids("shared"), *search.candidates(conn, "shared_knowledge_items", asked, live + mine, nodes)]
                held_back(conn, "shared_knowledge_items", first, operator_tenant())
                shared_rows = [row(r) for r in conn.execute(text(
                    "SELECT i.item_id, i.node_id, i.title, i.content, i.source_kind, i.source_label,"
                    " i.permission_basis, i.published_at, i.collected_at, i.expires_at, i.review_state, i.synthetic,"
                    f" i.embedding_synthetic, i.topics, {_ENTRY}, {_BEST} FROM shared_knowledge_items i"
                    f" {_CHUNK.format(level='shared')}"
                    f" WHERE {live}{mine}{narrow} AND i.space_id=:sp AND i.dim=:dim"
                    f"{_not_duplicate('shared_knowledge_items', live + mine + narrow)} ORDER BY {_FIRST}, distance, i.item_id LIMIT :n"),
                    {**given, "first": first, "q": q, "t": operator_tenant(), "nodes": sorted(scope_nodes), "sp": self.embedder.embedder_id,
                     "dim": dim, "now": now, "n": per + len(first)}).mappings()]
                guide_rows += subject_guides.stored(conn, "shared", operator_tenant(), guide_areas, now, agent_role)
        # 3. brand memory (unchanged semantics)
        brand_items: list[dict[str, Any]] = []
        if "brand" in levels:
            from brain_nexus.memory.intelligence import MemoryIntelligence

            brand_items = MemoryIntelligence(self.db, self.settings).search(bp, brand_id, query, k=min(per, 50),
                                                                              meaning=meaning)
        guides = subject_guides.in_order(guide_rows, index, guide_areas, brand_id)

        def usable(x: dict[str, Any]) -> bool:
            """Not taken back, and not older than the guide of its subject area allows."""
            if str(x["item_id"]) in withdrawn:
                return False
            days = subject_guides.oldest_allowed(guides, index, str(x["node_id"]) if x["node_id"] else None)
            at = _ts(x["published_at"]) or _ts(x["collected_at"])
            if days and at and at < now - timedelta(days=days):
                left_out["age"] += 1
                return False
            return True

        shared_rows = [x for x in shared_rows if usable(x)]
        client_rows = [x for x in client_rows if usable(x)]
        items: list[dict[str, Any]] = []
        quarantined: list[str] = []
        for r in shared_rows:
            nid = str(r["node_id"]) if r["node_id"] else None
            ref = f"kn:shared:{r['item_id']}"
            if _instruction_like(f"{r['title']}\n{r['content']}"):
                quarantined.append(ref)
                continue
            fresh = freshness(_ts(r["published_at"]) or _ts(r["collected_at"]), now)
            items.append(self._item(ref, str(r["item_id"]), "shared", r, 1.0 - float(r["distance"]), fresh,
                                    node=nid, node_path=path_label(index, nid) if nid else None, source_kind=r["source_kind"],
                                    access=f"client_authorization:{allowed[nid]}" if nid else "platform_wide",
                                    claim_support=r["review_state"] == "approved" and r["trust"] != "low" and r["purpose"] == "facts"))
        for r in client_rows:
            nid = str(r["node_id"]) if r["node_id"] else None
            if nid is not None and (nid not in index or decorate(index, nid)["effective_status"] != "active"):
                continue
            ref = f"kn:client:{r['item_id']}"
            if _instruction_like(f"{r['title']}\n{r['content']}"):
                quarantined.append(ref)
                continue
            own = r["brand_id"] == brand_id
            grant = None if own else next((g for g in grants if g["node_id"] is None or (
                nid is not None and str(g["node_id"]) in lineage(index, nid))), None)
            if not own and (grant is None or r["brand_id"] is not None):  # RLS already filtered; keep the code-side check as a second layer
                continue
            fresh = freshness(_ts(r["published_at"]) or _ts(r["collected_at"]), now)
            items.append(self._item(ref, str(r["item_id"]), "client", r, 1.0 - float(r["distance"]), fresh,
                                    node=nid, node_path=path_label(index, nid) if nid else None,
                                    source_kind=r["origin"], access="brand_only" if own else f"brand_grant:{grant['grant_id']}",
                                    claim_support=r["review_state"] == "approved" and r["trust"] != "low" and r["purpose"] == "facts"))
        for b in brand_items:
            ref = f"mem:{b['chunk_id']}"
            prov = b.get("provenance") or {}
            fresh = freshness(_ts(prov.get("created_at")), now)
            verified = b.get("verification") == "VERIFIED"
            no = [n for n, bad in (("trust", ("high" if verified else "normal") not in trusts),
                                   ("age", oldest is not None and (_ts(prov.get("created_at")) or now) < oldest)) if bad]
            if no:
                left_out[no[0]] += 1
                continue
            items.append({
                "entry_id": None, "version": None, "section": None, "trust": "high" if verified else "normal",
                "brand_only": True, "valid_from": None,
                "item_ref": ref, "item_id": b["chunk_id"], "level": "brand", "title": None,
                "content": str(b["content"])[:SNIPPET], "relevance": max(0.0, 1.0 - float(b["distance"])),
                "distance": float(b["distance"]), "whole": str(b["content"]), "near": b.get("near"),
                "claim_support": b.get("verification") == "VERIFIED",
                "provenance": {"level": "brand", "node_id": None, "node_path": None,
                               "source_label": prov.get("source_ref"), "source_kind": prov.get("source_kind"),
                               "permission_basis": "brand_owned", "access_basis": "brand_scope",
                               "freshness": fresh, "published_at": None, "collected_at": prov.get("created_at"),
                               "expires_at": prov.get("expires_at"), "review_state": prov.get("approval_state"),
                               "synthetic": bool(b.get("synthetic"))},
                "synthetic": bool(b.get("synthetic"))})
        from brain_nexus.memory.learning_guard import serving_weights

        # Mission 43: the live version, or the candidate for the share of queries a human-started canary covers
        weights, weights_source = serving_weights(self.db, tenant_id, brand_id, query)
        # what each item answers of the question, by its words and (when prepared and authorized) by its meaning
        for it, m in zip(items, asked.rate(items, content="whole"), strict=True):
            near = meaning.closeness(it["level"], it["item_id"], semantic.item_text(it["title"], it["whole"])) \
                if it["level"] != "brand" else it.pop("near")
            if it["level"] != "brand" or m.relevance > 0:
                it["relevance"] = semantic.blend(search.relevance(m, it["relevance"]), near)
            it["found_by"] = list(m.words)
            it["meaning"] = near is not None
            it["distance"] = 1.0 - it["relevance"]
            whole = it.pop("whole")
            if len(whole) > SNIPPET:
                it["content"] = search.best_passage(asked, whole, SNIPPET)
        # the nearest of all entries can still have nothing to do with the question: what neither a word nor the meaning
        # found is no answer and no material for a piece (the brand's own notes passed the same limit in their search)
        related = [it for it in items if it["found_by"] or it["level"] == "brand" or (it["meaning"] and it["relevance"] > MIN_RELEVANCE)]
        left_out["unrelated"] = len(items) - len(related)
        ranked = [*rank(related, weights, k), *self._guides(guides, withdrawn, quarantined)]
        for it in ranked:
            it["usage"] = "claim_support" if it["claim_support"] else "context_only"
            it["relevance"] = round(it["relevance"], 6)
            it["distance"] = round(it["distance"], 6) if it["distance"] is not None else None
        return {
            "tenant_id": tenant_id, "brand_id": brand_id, "composer_version": COMPOSER_VERSION,
            "query_sha256": hashlib.sha256(query.encode("utf-8")).hexdigest(), "levels": list(levels),
            "niches": [{"node_id": str(s["node_id"]), "path_label": path_label(index, str(s["node_id"])),
                        "is_primary": bool(s["is_primary"])} for s in selected],
            "grants": [{"grant_id": str(g["grant_id"]), "node_id": str(g["node_id"]) if g["node_id"] else None}
                       for g in grants],
            "candidates": {"shared": len(shared_rows) if "shared" in levels else None,
                           "client": len(client_rows) if "client" in levels else None,
                           "brand": len(brand_items) if "brand" in levels else None},
            "items": ranked, "left_out": left_out, "quarantined": quarantined, "weights": weights, "weights_source": weights_source,
            "embedding_space": self.embedder.embedder_id, "synthetic_embeddings": True, "label": LABEL,
            "search": {"mode": semantic.MODE if meaning.used else search.MODE, "code": meaning.code, "reason": meaning.reason,
                       "space_id": meaning.space_id, "test_vectors": meaning.synthetic}}

    def _guides(self, guides: list[dict[str, Any]], withdrawn: Any, quarantined: list[str]) -> list[dict[str, Any]]:
        """The guides of the brand's subject areas go along with every question, within their own size limit."""
        out: list[dict[str, Any]] = []
        room = subject_guides.MOST
        for g in guides:
            for r in g["items"]:
                ref = f"kn:{g['level']}:{r['item_id']}"
                if str(r["item_id"]) in withdrawn or len(r["content"]) > room:
                    continue
                if _instruction_like(f"{r['title']}\n{r['content']}"):
                    quarantined.append(ref)
                    continue
                room -= len(r["content"])
                it = self._item(ref, str(r["item_id"]), g["level"], {**r, "distance": 1.0}, 0.0, "fresh", node=g["node_id"], node_path=g["node_path"],
                                source_kind="guide", access="brand_only" if g["own"] else "subject_area", claim_support=False)
                it["content"] = it.pop("whole")
                out.append({**it, "always": True, "score": 0.0, "found_by": [], "meaning": False})
        return out

    @staticmethod
    def _item(ref: str, iid: str, level: str, r: dict[str, Any], relevance: float, fresh: str, *, node: str | None,
              node_path: str | None, source_kind: str, access: str, claim_support: bool) -> dict[str, Any]:
        syn = bool(r["synthetic"] or r["embedding_synthetic"])
        body = str(r["content"])  # a long item is quoted at the passage that answers the question (``compose``)
        return {"item_ref": ref, "item_id": iid, "level": level, "title": r["title"],
                "content": body[:SNIPPET], "whole": body, "relevance": max(0.0, relevance), "chunk_seq": r.get("chunk_seq"),
                "topics": list(r.get("topics") or []), "entry_id": str(r["entry_id"]) if r["entry_id"] else None,
                "version": r["entry_version"], "section": r["section"], "trust": r["trust"], "purpose": r["purpose"],
                "brand_only": r.get("brand_id") is not None, "valid_from": r["valid_from"],
                "distance": float(r["distance"]), "claim_support": claim_support,
                "provenance": {"level": level, "node_id": node, "node_path": node_path,
                               "source_label": r["source_label"], "source_kind": source_kind,
                               "permission_basis": r["permission_basis"], "access_basis": access,
                               "freshness": fresh, "published_at": r["published_at"],
                               "collected_at": r["collected_at"], "expires_at": r["expires_at"],
                               "review_state": r["review_state"], "synthetic": bool(r["synthetic"])},
                "synthetic": syn}


# ---- Central Brain adapter -----------------------------------------------------------------------------------------
@dataclass
class CategoryKnowledgeAdapter:
    """What ``ContextEngine.assemble`` asks for: shared + client knowledge for a brand (brand memory already arrives
    through the B7-F ``memory_evidence`` adapter). ``None`` when the brand has no usable niche and no grant, so such a
    brand's context stays exactly as before."""

    db: Database
    settings: Settings
    k: int = 6

    def context_value(self, p: Principal, brand_id: str, *, topic: str | None, keywords: tuple[str, ...] | list[str],
                      objective_text: str, agent_role: str | None = None) -> dict[str, Any] | None:
        # Mission 44: the topic asks; the words of the whole order would only thin the question out
        query = " ".join(x for x in [topic or "", " ".join(keywords or ())] if x) or (objective_text or "")[:1000]
        if not query.strip():
            return None
        with self.db.scoped(p.scope.tenant_id, brand_id) as conn:  # cheap gate: most brands opt in to nothing
            has = conn.execute(text(
                "SELECT EXISTS (SELECT 1 FROM brand_niche_selections WHERE tenant_id=:t AND brand_id=:b AND"
                " status='active') OR EXISTS (SELECT 1 FROM brand_knowledge_grants WHERE tenant_id=:t AND"
                " brand_id=:b AND status='active') OR EXISTS (SELECT 1 FROM client_intelligence_items WHERE tenant_id=:t"
                " AND brand_id=:b AND status='active')"), {"t": p.scope.tenant_id, "b": brand_id}).scalar()
        if not has:  # knowledge for the whole platform reaches every brand
            with self.db.scoped(operator_tenant()) as conn:
                has = conn.execute(text("SELECT EXISTS (SELECT 1 FROM shared_knowledge_items WHERE tenant_id=:t AND node_id IS NULL"
                                        " AND status='active')"), {"t": operator_tenant()}).scalar()
        if not has:
            return None
        from brain_nexus.memory.find import find_knowledge

        out = find_knowledge(self.db, self.settings, p, p.scope.tenant_id, brand_id, query, k=self.k,
                             levels=("shared", "client"), agent_role=agent_role, approved_only=True)
        if not out["niches"] and not out["grants"] and not out["items"]:
            return None
        return {"composer_version": out["composer_version"], "query_sha256": out["query_sha256"],
                "niches": out["niches"], "grant_count": len(out["grants"]),
                "items": [{"item_id": it["item_ref"], "item_ref": it["item_ref"], "level": it["level"],
                           "title": it["title"], "content": it["content"], "score": it["score"],
                           "distance": it["distance"], "usage": it["usage"], "found_by": it["found_by"], "provenance": it["provenance"],
                           "entry_id": it["entry_id"], "version": it["version"], "trust": it["trust"], "why": it["why"],
                           "synthetic": it["synthetic"]} for it in out["items"]],
                "screened_ids": out["quarantined"], "weights_source": out["weights_source"],
                "synthetic_embeddings": True, "search": out["search"]}


__all__ = ["COMPOSER_VERSION", "CategoryKnowledgeAdapter", "DEFAULT_WEIGHTS", "KnowledgeComposer", "KnowledgeStore",
           "LEVELS", "check_weights", "freshness", "rank", "score", "strip_identifiers"]
