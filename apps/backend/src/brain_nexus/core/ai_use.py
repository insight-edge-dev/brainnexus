"""May AI read this source? A person says so; until then it does not (Mission 45, TR15-01).

``permission_basis`` says why the product may hold a text. It does not say that AI may read it, so that is a question of its own with three
answers: ``allowed``, ``refused`` and ``unknown``. ``unknown`` is what everything starts with, and it counts like ``refused``.

* ``KNOWLEDGE`` / ``RESEARCH`` / ``PROMOTED`` are the one condition every reader for AI adds to its query (aliases ``i`` / ``i`` / ``c``). They
  look at the source itself, so a new decision holds at once for everything collected from it. A source the caller cannot see is not allowed.
* A guide of the library is what a person tells AI to do, not a source; it needs no answer.
* ``overview`` lists what waits for an answer, ``decide`` records one: who, when, on what ground.

Collecting for people and the figures people look at are not touched. Pieces made before a refusal are not changed by it.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.authz import Principal, is_client
from brain_nexus.core.clients import CLIENT_ADMIN_ROLE, ClientError, claim, is_platform_admin, operator_tenant, require_platform_admin, row
from brain_nexus.core.taxonomy import audit_both, audit_event, tenant_reader, uuid_or_422

STATES = ("unknown", "allowed", "refused")
SENTENCE = {
    "unknown": "Nobody has recorded whether AI may read this. Until somebody does, AI does not read it.",
    "allowed": "AI may read this.",
    "refused": "AI may not read this. People can still see it.",
}
WHY_NOT = {"unknown": "nobody recorded whether AI may read it", "refused": "AI may not read it"}
COLUMNS = "ai_use, ai_use_by, ai_use_at, ai_use_note"
VALUES = ":ai_use, :ai_use_by, :ai_use_at, :ai_use_note"

_SOURCE = "EXISTS (SELECT 1 FROM {t} p WHERE p.{k} = i.{k} AND p.tenant_id = i.tenant_id AND p.ai_use = 'allowed')"
KNOWLEDGE = ("(i.purpose = 'guide' OR CASE WHEN i.source_id IS NOT NULL THEN " + _SOURCE.format(t="knowledge_sources", k="source_id")
             + " WHEN i.entry_id IS NOT NULL THEN " + _SOURCE.format(t="knowledge_entries", k="entry_id") + " ELSE i.ai_use = 'allowed' END)")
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


# kind -> (table, id, name, further condition); the two kinds of research belong to one brand
_SHARED = {"source": ("knowledge_sources", "source_id", "name", "i.status <> 'revoked'"),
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
    return brand is not None and p.scope.brand_id in (None, brand) and "brand_editor" in p.roles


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
            got = conn.execute(text(f"SELECT i.ai_use, {'i.brand_id' if kind in ('entry', *_BRAND) else 'NULL'} FROM {table} i WHERE i.{key} = :i AND"
                                    f" i.tenant_id = :t AND {where} FOR UPDATE"), {"i": iid, "t": tenant}).first()
            if got is None or (brand and got[1] != brand):
                raise ClientError(404, "NOT_FOUND", "this source does not exist any more", {"id": iid})
            if not may_decide(p, level, tenant, got[1]):
                raise ClientError(403, "FORBIDDEN", "an administrator says whether AI may read this; for one brand also its editor")
            conn.execute(text(f"UPDATE {table} SET ai_use = :ai_use, ai_use_by = :ai_use_by, ai_use_at = :ai_use_at, ai_use_note = :ai_use_note"
                              f" WHERE {key} = :i AND tenant_id = :t"), {**said, "i": iid, "t": tenant})
            detail = {"kind": kind, "id": iid, "from": got[0], "to": answer, "rests_on": note}
            if level == "shared":
                audit_event(conn, settings, tenant=tenant, actor=p.actor_id, event_type="platform.knowledge.ai_use_decided", ref=iid, detail=detail)
            else:
                audit_both(conn, settings, p, tenant, "client.knowledge.ai_use_decided", iid, detail, brand=got[1])
    return {"decided": len(items), "ai_use": answer, "sentence": SENTENCE[answer]}


__all__ = ["COLUMNS", "KINDS", "KNOWLEDGE", "MOST", "PROMOTED", "RESEARCH", "SENTENCE", "SIGNAL", "STATES", "VALUES", "WHY_NOT", "decide", "may_decide",
           "overview", "stated"]
