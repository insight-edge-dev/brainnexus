"""Mission 45 (operator-approved beyond RC4; sandbox, pre-T00): the guide of a subject area.

What a category needs besides facts: for whom it is written, its terms, what must not be said, which formats and pictures
fit, and how old knowledge may be. A guide is an entry of the library (``purpose`` guide) made from a form, so it has
versions, a way back and an archive like everything else, and a new version is used only after another person approved it;
until then the approved one stays in force.

Every brand that works in the area (or in one below it) gets the guide with every question, without a search: a brand's own
guide first, then the client's, then the shared one, the nearest area first. It is context and never a fact to quote. Two
parts act by themselves: the audience, when the brand stated none, and the restrictions, both through ``brand_voice``; and
knowledge older than the area allows is held back by ``KnowledgeComposer.compose``.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, operator_tenant, row
from brain_nexus.core.taxonomy import authorized_roots, authorized_set, brand_selected_nodes, lineage, node_index, path_label

PARTS = {"audience": "Audience", "terms": "Terms", "restrictions": "Restrictions", "strategy": "Content strategy", "formats": "Formats",
         "visual": "Pictures and style", "fresh_days": "How fresh knowledge must be"}
LISTS = ("restrictions", "formats")
MOST = 6000  # characters of guides that go with one question


# ---- form <-> text -----------------------------------------------------------------------------------------------------------
def to_text(f: dict[str, Any]) -> str:
    """The one readable text of a guide. What is empty is left out."""
    one = lambda s: re.sub(r"\s+", " ", str(s)).strip().lstrip("#").strip()  # noqa: E731
    out = []
    for key, head in PARTS.items():
        v = f.get(key)
        if not v:
            continue
        if key == "terms":
            body = "\n".join(f"- {one(t['term'].replace(':', ' '))}: {one(t['meaning'])}" for t in v)
        elif key in LISTS:
            body = "\n".join(f"- {one(x)}" for x in v if one(x))
        elif key == "fresh_days":
            body = f"Not older than {int(v)} days."
        else:
            body = "\n".join(one(x) for x in str(v).splitlines() if one(x))
        if body:
            out.append(f"# {head}\n{body}")
    return "\n\n".join(out)


def from_sections(sections: Sequence[tuple[str, str]]) -> dict[str, Any]:
    """The form again from the stored sections (their titles end with the heading)."""
    heads = {v: k for k, v in PARTS.items()}
    out: dict[str, Any] = {k: [] if k in (*LISTS, "terms") else None for k in PARTS}
    for title, body in sections:
        key = heads.get(re.sub(r" \((part )?\d+\)$", "", title.rsplit(": ", 1)[-1]))
        if key is None:
            continue
        lines = [x[2:].strip() for x in body.splitlines() if x.startswith("- ")]
        if key == "terms":
            out[key] += [{"term": a.strip(), "meaning": b.strip()} for a, _, b in (x.partition(":") for x in lines)]
        elif key in LISTS:
            out[key] += lines
        elif key == "fresh_days":
            m = re.search(r"\d+", body)
            out[key] = int(m[0]) if m else None
        else:
            out[key] = f"{out[key]}\n{body}" if out[key] else body
    return out


# ---- keeping ------------------------------------------------------------------------------------------------------------------
def _mine(conn: Connection, tenant: str, level: str, node: str | None, brand: str | None) -> dict[str, Any] | None:
    r = conn.execute(text(
        "SELECT e.entry_id, (SELECT max(version) FROM knowledge_entry_versions v WHERE v.entry_id = e.entry_id) AS newest"
        " FROM knowledge_entries e WHERE e.tenant_id=:t AND e.level=:l AND e.purpose='guide' AND e.status IN ('preparing', 'active')"
        " AND e.node_id = CAST(:n AS uuid) AND e.brand_id IS NOT DISTINCT FROM :b ORDER BY e.created_at LIMIT 1"),
        {"t": tenant, "l": level, "n": node, "b": brand}).mappings().first()
    return dict(r) if r else None


def save(lib: Any, p: Principal, level: str, tenant_id: str | None, d: dict[str, Any], *, request_key: str | None = None) -> dict[str, Any]:
    """The first version of a guide, or the next one. ``newest`` says which version the person had on the page."""
    body = to_text(d)
    if not body:
        raise ClientError(422, "VALIDATION_FAILED", "write down at least one part of the guide")
    at = lib._write(p, level, tenant_id, d.get("brand_id"))
    with lib.scope(at, write=True) as conn:
        index = node_index(conn)
        if d["node_id"] not in index:
            raise ClientError(404, "NOT_FOUND", "this subject area does not exist")
        name = path_label(index, d["node_id"])
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": f"guide:{at.level}:{at.tenant}:{d['node_id']}:{d.get('brand_id')}"})
        old = _mine(conn, at.tenant, at.level, d["node_id"], d.get("brand_id"))
    if (old["newest"] if old else None) != d.get("newest"):
        raise ClientError(409, "VERSION_CONFLICT", "somebody changed this guide in the meantime; load it again", {"newest": old and old["newest"]})
    if old:
        return lib.new_version(p, level, tenant_id, str(old["entry_id"]), {"text": body, "note": d.get("note")}, request_key=request_key)
    return lib.feed(p, level, tenant_id, {
        "text": body, "title": f"Guide: {name}"[:300], "node_id": d["node_id"], "brand_id": d.get("brand_id"), "purpose": "guide", "trust": "high",
        "permission_basis": "own_property" if level == "shared" else "client_supplied"}, request_key=request_key)


def guides(lib: Any, p: Principal, level: str, tenant_id: str | None) -> dict[str, Any]:
    """Every guide kept here: what is in force, and what waits for another person."""
    at = lib._read(p, level, tenant_id)
    out = []
    with lib.scope(at) as conn:
        rows = [dict(r) for r in conn.execute(text(
            "SELECT entry_id FROM knowledge_entries WHERE tenant_id=:t AND level=:l AND purpose='guide' AND status IN ('preparing', 'active')"
            " ORDER BY title, created_at LIMIT 500"), {"t": at.tenant, "l": at.level}).mappings()]
        index = node_index(conn)
        for r in rows:
            e = lib._show([lib._entry(conn, at, str(r["entry_id"]))], index, conn)[0]
            versions = [row(v) for v in conn.execute(text(
                "SELECT version, status, review_state, created_by, created_at, reviewed_by, reviewed_at, sections, note FROM knowledge_entry_versions"
                " WHERE entry_id=:e ORDER BY version DESC"), {"e": r["entry_id"]}).mappings()]
            texts: dict[int, list[tuple[str, str]]] = {}
            for i in conn.execute(text(f"SELECT entry_version, title, content FROM {at.table} WHERE entry_id=:e AND status <> 'revoked'"
                                       " ORDER BY entry_version, section, collected_at"), {"e": r["entry_id"]}):
                texts.setdefault(i[0], []).append((i[1], i[2]))

            def told(v: dict[str, Any] | None) -> dict[str, Any] | None:
                return v and {"version": v["version"], "created_by": v["created_by"], "created_at": v["created_at"], "reviewed_by": v["reviewed_by"],
                              "note": v["note"], "parts": from_sections(texts.get(v["version"], []))}  # noqa: B023 - used at once
            now = next((v for v in versions if v["status"] == "current" and v["review_state"] == "approved"), None)
            waits = next((v for v in versions if v["status"] in ("review", "preparing") and (not now or v["version"] > now["version"])), None)
            out.append({"entry": e, "newest": versions[0]["version"], "in_force": told(now), "waiting": told(waits)})
    return {"guides": out, "parts": PARTS, "may_change": {"all": lib._may(p, level, tenant_id, None),
                                                         "brand_id": p.scope.brand_id if p.scope.brand_id and lib._may(p, level, tenant_id, p.scope.brand_id) else None}}


# ---- using -------------------------------------------------------------------------------------------------------------------------
def in_force(db: Any, tenant: str, brand: str, *, now: datetime | None = None, agent_role: str | None = None,
             levels: Sequence[str] = ("shared", "client")) -> list[dict[str, Any]]:
    """The approved guides of a brand's subject areas, the one that counts most first. Read under the brand's own rights."""
    at = now or datetime.now(timezone.utc)
    q = ("SELECT i.item_id, i.node_id, i.title, i.content, i.source_label, i.permission_basis, i.published_at, i.collected_at, i.expires_at,"
         " i.review_state, i.reviewed_by, i.synthetic, i.embedding_synthetic, i.entry_id, i.entry_version, i.section, i.trust, i.valid_from, i.purpose{more}"
         " FROM {table} i WHERE i.tenant_id=:t AND i.status='active' AND i.purpose='guide' AND i.review_state='approved'"
         " AND (i.expires_at IS NULL OR i.expires_at > :now) AND (i.valid_from IS NULL OR i.valid_from <= :now)"
         " AND (cardinality(i.agents) = 0 OR CAST(:role AS text) IS NULL OR CAST(:role AS text) = ANY(i.agents))"
         " AND i.node_id = ANY(CAST(:nodes AS uuid[])) ORDER BY i.entry_id, i.section LIMIT 400")
    with db.scoped(tenant, brand) as conn:
        index = node_index(conn)
        allowed = authorized_set(index, authorized_roots(conn, tenant))
        near: dict[str, int] = {}  # area -> how far above the brand's own area
        for s in brand_selected_nodes(conn, index, tenant, brand):
            for above, n in enumerate(lineage(index, str(s["node_id"]))):
                if n in allowed:  # an area above that the client may not use gives no guide either
                    near[n] = min(near.get(n, 99), above)
        if not near:
            return []
        par = {"now": at, "role": agent_role, "nodes": sorted(near)}
        rows = [] if "client" not in levels else [{**row(r), "level": "client"} for r in conn.execute(text(
            q.format(more=", i.brand_id", table="client_intelligence_items")), {**par, "t": tenant}).mappings()]
    if "shared" in levels:
        with db.scoped(operator_tenant()) as conn:
            rows += [{**row(r), "level": "shared", "brand_id": None} for r in conn.execute(text(
                q.format(more="", table="shared_knowledge_items")), {**par, "t": operator_tenant()}).mappings()]
    by: dict[str, dict[str, Any]] = {}
    for r in rows:
        if r["brand_id"] not in (None, brand):
            continue  # the row policy hides it already
        nid = str(r["node_id"])
        g = by.setdefault(str(r["entry_id"]), {"entry_id": str(r["entry_id"]), "version": r["entry_version"], "node_id": nid, "node_path": path_label(index, nid),
                                               "level": r["level"], "own": r["brand_id"] == brand, "above": near[nid], "items": []})
        g["items"].append(r)
    out = sorted(by.values(), key=lambda g: (0 if g["own"] else 1 if g["level"] == "client" else 2, g["above"], g["entry_id"]))
    for g in out:
        g["parts"] = from_sections([(r["title"], r["content"]) for r in g["items"]])
    return out


def oldest_allowed(found: list[dict[str, Any]], index: dict[str, Any], node: str | None) -> int | None:
    """How many days old knowledge of ``node`` may be: the guide that counts most and names a number decides."""
    if node is None:
        return None
    up = {str(n) for n in lineage(index, node)}
    return next((g["parts"]["fresh_days"] for g in found if g["parts"]["fresh_days"] and g["node_id"] in up), None)


def for_voice(found: list[dict[str, Any]]) -> dict[str, Any]:
    """What a guide says about the wording: the audience (the first that states one) and every restriction."""
    name = lambda g: f"guide of {g['node_path']}"  # noqa: E731
    who = next(((g["parts"]["audience"].splitlines()[0][:300], name(g)) for g in found if g["parts"]["audience"]), (None, ""))
    return {"audience": who, "restrictions": [(name(g), x) for g in found for x in g["parts"]["restrictions"]][:20]}


__all__ = ["MOST", "PARTS", "for_voice", "from_sections", "guides", "in_force", "oldest_allowed", "save", "to_text"]
