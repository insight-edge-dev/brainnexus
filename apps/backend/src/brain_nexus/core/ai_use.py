"""May AI read this source? A person says so; until then it does not (Mission 45, TR15-01).

``permission_basis`` says why the product may hold a text. It does not say that AI may read it, so that is a question of its own with three
answers: ``allowed``, ``refused`` and ``unknown``. ``unknown`` is what everything starts with, and it counts like ``refused``.

* ``KNOWLEDGE`` / ``RESEARCH`` / ``PROMOTED`` are the one condition every reader for AI adds to its query (aliases ``i`` / ``i`` / ``c``). A new
  decision holds at once for everything that came from the source. Research belongs to one brand, so its texts are asked at their source; a text
  of the library or of a collected source carries the answer of where it came from (kept by the database, migration 0116), because a brand reads
  client-wide texts without seeing the row of their source.
* A guide of the library is what a person tells AI to do, not a source; it needs no answer.
* A client can share a text; every client then reads an anonymised copy. The copy follows the client's answer (``to_copies``): a no ends it for
  everybody, and only the client's own yes brings it back. What the platform itself refused stays refused.
* ``overview`` lists what waits for an answer, ``decide`` records one: who, when, on what ground.

Collecting for people and the figures people look at are not touched. Pieces made before a refusal are not changed by it.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.authz import Principal, is_client, property_in_scope
from brain_nexus.core.clients import CLIENT_ADMIN_ROLE, ClientError, claim, is_platform_admin, operator_tenant, require_platform_admin, row
from brain_nexus.core.taxonomy import audit_both, audit_event, tenant_reader, uuid_or_422

STATES = ("unknown", "allowed", "refused")
SENTENCE = {
    "unknown": "Nobody has recorded whether AI may read this. Until somebody does, AI does not read it.",
    "allowed": "AI may read this.",
    "refused": "AI may not read this. People can still see it.",
}
WHY_NOT = {"unknown": "nobody recorded whether AI may read it", "refused": "AI may not read it"}
CLIENT_SAID = "the client that shared it"  # who answered for a shared copy; which client it was stays unsaid
COLUMNS = "ai_use, ai_use_by, ai_use_at, ai_use_note"
VALUES = ":ai_use, :ai_use_by, :ai_use_at, :ai_use_note"

_SOURCE = "EXISTS (SELECT 1 FROM {t} p WHERE p.{k} = i.{k} AND p.tenant_id = i.tenant_id AND p.ai_use = 'allowed')"
KNOWLEDGE = "(i.purpose = 'guide' OR i.ai_use = 'allowed')"
RESEARCH = ("(CASE WHEN i.source_id IS NOT NULL THEN " + _SOURCE.format(t="research_sources", k="source_id") + " ELSE i.ai_use = 'allowed' END)")
# a note of the brand that a person took over from research stays bound to the source it came from
PROMOTED = ("NOT (c.source_kind = 'research' AND c.source_ref LIKE 'research_item:%' AND EXISTS (SELECT 1 FROM research_items i WHERE"
            " i.tenant_id = c.tenant_id AND 'research_item:' || i.item_id::text = c.source_ref AND NOT " + RESEARCH + "))")
# a signal is told to AI only when AI may read everything it was seen in
SIGNAL = ("NOT EXISTS (SELECT 1 FROM research_items i WHERE i.tenant_id = g.tenant_id AND i.brand_id = g.brand_id AND"
          " jsonb_exists(coalesce(g.source_items, '[]'::jsonb), i.item_id::text) AND NOT " + RESEARCH + ")")


def stated(p: Principal, answer: str | None, note: str | None = None) -> dict[str, Any]:
    """The four values for a new row. Without an answer it stays unknown."""
    if answer in (None, "unknown"):
        return {"ai_use": "unknown", "ai_use_by": None, "ai_use_at": None, "ai_use_note": None}
    if answer not in STATES:
        raise ClientError(422, "VALIDATION_FAILED", "say whether AI may read this: allowed or refused")
    if not p.human:
        raise ClientError(403, "HUMAN_REQUIRED", "a person says whether AI may read a source")
    return {"ai_use": answer, "ai_use_by": p.actor_id, "ai_use_at": datetime.now(timezone.utc),
            "ai_use_note": (note or "").strip()[:1000] or "said when it was added"}


# kind -> (table, id, name, further condition); the two kinds of research belong to one brand. The texts of an ended source stay in use, so its
# answer can still be changed while there are any
_IN_USE = "EXISTS (SELECT 1 FROM {t} x WHERE x.source_id = i.source_id AND x.tenant_id = i.tenant_id AND x.status = 'active')"
_SHARED = {"source": ("knowledge_sources", "source_id", "name", "(i.status <> 'revoked' OR " + _IN_USE.format(t="client_intelligence_items") + " OR "
                      + _IN_USE.format(t="shared_knowledge_items") + ")"),
           "entry": ("knowledge_entries", "entry_id", "title", "i.status NOT IN ('archived', 'deleted') AND i.purpose <> 'guide'"),
           "note": ("client_intelligence_items", "item_id", "title", "i.status = 'active' AND i.source_id IS NULL AND i.entry_id IS NULL")}
_BRAND = {"research_source": ("research_sources", "source_id", "name", "i.status <> 'revoked'"),
          "research_item": ("research_items", "item_id", "coalesce(i.title, '(no title)')", "i.revoked_at IS NULL AND i.source_id IS NULL AND"
                            " i.processing_status NOT IN ('quarantined', 'archived')")}
KINDS = (*_SHARED, *_BRAND)
MOST = 100


def _kind(kind: str, level: str) -> tuple[str, str, str, str]:
    if kind not in KINDS or (level == "shared" and kind in _BRAND):
        raise ClientError(422, "VALIDATION_FAILED", "this kind of source does not exist here")
    table, key, name, where = (_SHARED | _BRAND)[kind]
    if kind == "note" and level == "shared":
        table = "shared_knowledge_items"
    return table, key, name if "(" in name else f"i.{name}", where


def may_decide(p: Principal, level: str, tenant: str, brand: str | None) -> bool:
    """An administrator of the platform or the client; for what belongs to one brand also its editor. Never the client's own sign-in."""
    if not p.human or is_client(p):
        return False
    if is_platform_admin(p):
        return True
    if level == "shared" or p.scope.tenant_id != tenant:
        return False
    if p.scope.brand_id is None and CLIENT_ADMIN_ROLE in p.roles:
        return True
    return brand is not None and p.scope.brand_id in (None, brand) and property_in_scope(p, None) and "brand_editor" in p.roles


def _place(p: Principal, level: str, tenant_id: str | None) -> str:
    if level == "shared":
        require_platform_admin(p)
        return operator_tenant()
    tenant_reader(p, tenant_id or "")
    if tenant_id == operator_tenant():
        raise ClientError(422, "VALIDATION_FAILED", "the platform operator is not a client")
    return tenant_id or ""


def _rows(conn: Connection, kind: str, level: str, tenant: str, brand: str | None, state: str) -> list[dict[str, Any]]:
    table, key, name, where = _kind(kind, level)
    of_brand = "i.brand_id" if kind in ("entry", *_BRAND) else "NULL"
    held = {"source": f"(SELECT count(*) FROM {'shared_knowledge_items' if level == 'shared' else 'client_intelligence_items'} x WHERE x.source_id ="
                      " i.source_id AND x.status = 'active')",
            "research_source": "(SELECT count(*) FROM research_items x WHERE x.source_id = i.source_id AND x.revoked_at IS NULL)"}.get(kind, "1")
    url = "i.url" if kind in ("source", *_BRAND) else "i.source_url" if kind == "entry" else "NULL"
    basis = "i.permission_basis" if kind != "research_item" else "NULL"
    by = "i.created_by" if kind != "research_item" else "NULL"
    lv = " AND i.level = :lv" if kind in ("source", "entry") else ""
    return [row(r) for r in conn.execute(text(
        f"SELECT CAST(i.{key} AS text) AS id, {name} AS name, {of_brand} AS brand_id, {url} AS url, {basis} AS permission_basis, {by} AS created_by,"
        f" i.created_at, {held} AS texts, {', '.join('i.' + c for c in COLUMNS.split(', '))} FROM {table} i WHERE i.tenant_id = :t AND i.ai_use = :s AND"
        f" {where}{lv}" + (" AND i.brand_id = :b" if kind in _BRAND else "") + f" ORDER BY i.created_at DESC, i.{key} LIMIT :n"),
        {"t": tenant, "s": state, "lv": level, "b": brand, "n": MOST}).mappings()]


def _count(conn: Connection, kind: str, level: str, tenant: str, brand: str | None) -> dict[str, int]:
    table, _, _, where = _kind(kind, level)
    lv = " AND i.level = :lv" if kind in ("source", "entry") else ""
    return {r[0]: int(r[1]) for r in conn.execute(text(
        f"SELECT i.ai_use, count(*) FROM {table} i WHERE i.tenant_id = :t AND {where}{lv}" + (" AND i.brand_id = :b" if kind in _BRAND else "")
        + " GROUP BY i.ai_use"), {"t": tenant, "lv": level, "b": brand})}


def overview(db: Any, p: Principal, level: str, tenant_id: str | None, *, state: str = "unknown") -> dict[str, Any]:
    """What has this answer (at most ``MOST`` of a kind, the newest first), and how many have which."""
    tenant = _place(p, level, tenant_id)
    if state not in STATES:
        raise ClientError(422, "VALIDATION_FAILED", "state must be unknown, allowed or refused")
    counts, found = dict.fromkeys(STATES, 0), []

    def take(conn: Connection, kinds: Iterable[str], brand: str | None) -> None:
        for k in kinds:
            for s, n in _count(conn, k, level, tenant, brand).items():
                counts[s] += n
            for r in _rows(conn, k, level, tenant, brand, state):
                found.append({"kind": k, **r, "texts": int(r["texts"]), "sentence": SENTENCE[state], "may_decide": may_decide(p, level, tenant, r["brand_id"])})

    with db.scoped(tenant, p.scope.brand_id if level == "client" and p.scope.tenant_id == tenant else None) as conn:
        if level == "shared":
            claim(conn, tenant, platform=True)
        take(conn, _SHARED, None)
        if level == "client":
            for b in [x[0] for x in conn.execute(text("SELECT brand_id FROM brands WHERE tenant_id = :t ORDER BY brand_id"), {"t": tenant})]:
                if p.scope.brand_id in (None, b) or is_platform_admin(p):
                    claim(conn, tenant, b)
                    take(conn, _BRAND, b)
    return {"level": level, "tenant_id": tenant, "state": state, "sentence": SENTENCE[state], "counts": counts, "items": found,
            "not_shown": max(0, counts[state] - len(found))}


def copies_of(conn: Connection, tenant: str, key: str, ref: Any) -> list[str]:
    """The shared copies made from texts of this client. ``key``: the column of the text that ``ref`` names (its item, entry or source)."""
    if key not in ("item_id", "entry_id", "source_id"):
        raise ValueError(key)
    return [str(x) for x in conn.execute(text(
        f"SELECT p.shared_item_id FROM knowledge_promotions p JOIN client_intelligence_items i ON i.item_id = p.client_item_id AND i.tenant_id ="
        f" p.tenant_id WHERE p.tenant_id = :t AND p.status = 'approved' AND i.{key} = CAST(:r AS uuid)"), {"t": tenant, "r": str(ref)}).scalars()]


def to_copies(conn: Connection, tenant: str, key: str, ref: Any, answer: str) -> None:
    """The client's answer about a text holds for its shared copy. Leaves the claim of the platform; the caller sets its own again."""
    if ids := copies_of(conn, tenant, key, ref):
        claim(conn, operator_tenant(), platform=True)
        conn.execute(text("UPDATE shared_knowledge_items SET ai_use = :a, ai_use_by = :by, ai_use_at = now(), ai_use_note = NULL WHERE item_id = ANY(CAST(:i"
                          " AS uuid[])) AND " + ("ai_use = 'refused' AND ai_use_by = :by" if answer == "allowed" else "ai_use = 'allowed'")),
                     {"a": answer, "by": CLIENT_SAID, "i": ids})


def decide(db: Any, settings: Any, p: Principal, level: str, tenant_id: str | None, items: Sequence[dict[str, Any]], answer: str, note: str) -> dict[str, Any]:
    """One answer for one or more sources, all or none. ``note``: on what the person relied (a contract, the terms, the owner's word)."""
    tenant = _place(p, level, tenant_id)
    note = (note or "").strip()
    if answer not in ("allowed", "refused"):
        raise ClientError(422, "VALIDATION_FAILED", "say whether AI may read this: allowed or refused")
    if not 3 <= len(note) <= 1000:
        raise ClientError(422, "VALIDATION_FAILED", "say what this rests on (3 to 1000 characters)")
    if not 1 <= len(items) <= MOST:
        raise ClientError(422, "VALIDATION_FAILED", f"choose 1 to {MOST} sources")
    if not p.human:
        raise ClientError(403, "HUMAN_REQUIRED", "a person says whether AI may read a source")
    said = stated(p, answer, note)
    with db.scoped(tenant) as conn:
        for it in items:
            kind, iid = str(it.get("kind")), uuid_or_422(it.get("id"), "id")
            table, key, _, where = _kind(kind, level)
            brand = str(it.get("brand_id") or "") if kind in _BRAND else None
            if kind in _BRAND and not brand:
                raise ClientError(422, "VALIDATION_FAILED", "research belongs to a brand: name it")
            claim(conn, tenant, brand, platform=level == "shared")
            got = conn.execute(text(f"SELECT i.ai_use, {'i.brand_id' if kind in ('entry', *_BRAND) else 'NULL'}, i.ai_use_by FROM {table} i WHERE i.{key} = :i AND"
                                    f" i.tenant_id = :t AND {where} FOR UPDATE"), {"i": iid, "t": tenant}).first()
            if got is None or (brand and got[1] != brand):
                raise ClientError(404, "NOT_FOUND", "this source does not exist any more", {"id": iid})
            if not may_decide(p, level, tenant, got[1]):
                raise ClientError(403, "FORBIDDEN", "an administrator says whether AI may read this; for one brand also its editor")
            if level == "shared" and answer == "allowed" and got[0] == "refused" and got[2] == CLIENT_SAID:
                raise ClientError(409, "CLIENT_REFUSED", "the client that shared this text said that AI may not read it; only that client can allow it again")
            conn.execute(text(f"UPDATE {table} SET ai_use = :ai_use, ai_use_by = :ai_use_by, ai_use_at = :ai_use_at, ai_use_note = :ai_use_note"
                              f" WHERE {key} = :i AND tenant_id = :t"), {**said, "i": iid, "t": tenant})
            if level == "client" and kind in _SHARED:
                to_copies(conn, tenant, key, iid, answer)
            detail = {"kind": kind, "id": iid, "from": got[0], "to": answer, "rests_on": note}
            if level == "shared":
                audit_event(conn, settings, tenant=tenant, actor=p.actor_id, event_type="platform.knowledge.ai_use_decided", ref=iid, detail=detail)
            else:
                audit_both(conn, settings, p, tenant, "client.knowledge.ai_use_decided", iid, detail, brand=got[1])
    return {"decided": len(items), "ai_use": answer, "sentence": SENTENCE[answer]}


__all__ = ["CLIENT_SAID", "COLUMNS", "KINDS", "KNOWLEDGE", "MOST", "PROMOTED", "RESEARCH", "SENTENCE", "SIGNAL", "STATES", "VALUES", "WHY_NOT", "copies_of",
           "decide", "may_decide", "overview", "stated", "to_copies"]
