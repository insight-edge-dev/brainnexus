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


# ---- the rules of a document --------------------------------------------------------------------------------------------------
_HEADS = (("restrictions", r"restrict|do not|don'?t|avoid|forbidden|not allowed|prohibited"), ("terms", r"terms?\b|glossary|vocabulary|शब्द"),
          ("audience", r"audience|readers|target group|who we (write|speak)|customers|दर्शक|पाठक"),
          ("visual", r"visual|picture|image|photo|colou?r|typography|design|look and feel|चित्र"), ("formats", r"formats?\b|content types?"),
          ("strategy", r"strategy|goals?\b|purpose|content pillars?|what we (publish|teach)|रणनीति"))
_FORBID = re.compile(r"\b(never|avoid(s|ing)?|do(es)? not|don'?t|must not|may not|cannot|should not|not allowed|forbidden|prohibited|no (claims?|promises?|guarantee\w*))\b"
                     r"|^no\s|कभी न|न करें|नहीं कर|मत |से बचें", re.I)
_FRESH = re.compile(r"\b(?:not older than|no older than|at most|within the last)\s+(\d{1,4})\s+days?\b", re.I)
_LINES = (("audience", r"\b(audience|readers?|target group|we (write|speak) (for|to)|aimed at|meant for)\b|दर्शक|पाठकों"),
          ("visual", r"\b(visual\w*|pictures?|images?|photos?|colou?rs?|fonts?|logo|lighting|backgrounds?|illustrations?)\b|चित्र|रंग"),
          ("formats", r"\b(carousels?|reels?|shorts?|infographics?|stories|short videos?|long videos?|articles?|posts?)\b|वीडियो"),
          ("strategy", r"\b(educat\w*|teach\w*|explain\w*|inform\w*|goals?|aims?|content (is|should|must|uses)|we publish|tone|language|hindi|english)\b|शिक्षा|हिंदी|हिन्दी"))
_ROOM = {"audience": 1500, "strategy": 3000, "visual": 3000}
_MANY = {"restrictions": 40, "formats": 30, "terms": 80}


def _pieces(body: str) -> list[str]:
    """The single statements of a text: its lines, and the sentences of a line."""
    out = []
    for line in body.splitlines():
        line = re.sub(r"^\s*(?:[-*•–]|\d{1,2}[.)])\s+", "", line).strip().lstrip("#").strip()
        out += [x.strip() for x in re.split(r"(?<=[.!?।])\s+", line) if len(x.strip()) > 2]
    return out


def propose(sections: Sequence[tuple[str, str]]) -> dict[str, Any]:
    """(heading, text) of every section. Which statements of a document belong into which part of a guide, by fixed rules and in the document's own words.
    Nothing is added and nothing is decided: a person reads the form, and a second one approves it. ``left_out`` counts what
    fits no part or is too long for it."""
    parts: dict[str, Any] = {k: [] for k in PARTS}
    parts["fresh_days"] = None
    taken = left = 0
    for title, body in sections:
        under = next((k for k, pat in _HEADS if title and re.search(pat, title.lower())), None)
        for x in dict.fromkeys(_pieces(body)):
            m = _FRESH.search(x)
            term = re.fullmatch(r"([^:]{1,120}):\s*(.{2,600})", x)
            key = "restrictions" if _FORBID.search(x) else "fresh_days" if m and 1 <= int(m[1]) <= 3650 else under \
                or next((k for k, pat in _LINES if re.search(pat, x, re.I)), None)
            if key == "fresh_days" and m:
                parts[key] = min(parts[key] or 3650, int(m[1]))
            elif key == "terms" and term:
                if len(parts[key]) >= _MANY[key]:
                    key = None
                elif term[1].strip().lower() not in {t["term"].lower() for t in parts[key]}:
                    parts[key].append({"term": term[1].strip(), "meaning": term[2].strip()})
            elif key in LISTS and 3 <= len(x) <= 300 and len(parts[key]) < _MANY[key]:
                parts[key] += [x] if x not in parts[key] else []
            elif key in _ROOM and len("\n".join([*parts[key], x])) <= _ROOM[key]:
                parts[key] += [x] if x not in parts[key] else []
            else:
                key = None
            taken, left = taken + (key is not None), left + (key is None)
    return {"parts": {**parts, **{k: "\n".join(parts[k]) or None for k in _ROOM}}, "taken": taken, "left_out": left}


def from_entry(lib: Any, p: Principal, level: str, tenant_id: str | None, entry_id: str) -> dict[str, Any]:
    """The proposal for the text of an entry that is in use. It stores nothing."""
    e = lib.entry(p, level, tenant_id, entry_id)
    if e["purpose"] != "facts" or e["state"] != "in_use":
        raise ClientError(409, "NOT_IN_USE", "only a text that is in use can become a guide", {"state": e["state"], "purpose": e["purpose"]})
    got = propose([(s["title"].removeprefix(e["title"]), s["content"]) for s in e["sections"] if s["status"] == "active" and not s["quarantine_reason"]])
    return {"entry_id": e["entry_id"], "version": e["shown_version"], "title": e["title"], "node_id": e["node_id"], "brand_id": e["brand_id"], **got}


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
        "permission_basis": "own_property" if level == "shared" else "client_supplied", "note": d.get("note")}, request_key=request_key)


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
def areas(index: dict[str, dict[str, Any]], allowed: dict[str, str], selected: list[dict[str, Any]]) -> dict[str, int]:
    """The areas a brand's guides may come from: area -> how far above the brand's own area it lies."""
    near: dict[str, int] = {}
    for s in selected:
        for above, n in enumerate(lineage(index, str(s["node_id"]))):
            if n in allowed:  # an area above that the client may not use gives no guide either
                near[n] = min(near.get(n, 99), above)
    return near


def stored(conn: Connection, level: str, tenant: str, near: dict[str, int], at: datetime, agent_role: str | None) -> list[dict[str, Any]]:
    """The approved guide texts of ``level`` in these areas. The transaction must hold the claim of ``tenant`` (and of the brand)."""
    if not near:
        return []
    more, table = (", i.brand_id", "client_intelligence_items") if level == "client" else ("", "shared_knowledge_items")
    q = ("SELECT i.item_id, i.node_id, i.title, i.content, i.source_label, i.permission_basis, i.published_at, i.collected_at, i.expires_at,"
         " i.review_state, i.reviewed_by, i.synthetic, i.embedding_synthetic, i.entry_id, i.entry_version, i.section, i.trust, i.valid_from, i.purpose"
         f"{more} FROM {table} i WHERE i.tenant_id=:t AND i.status='active' AND i.purpose='guide' AND i.review_state='approved'"
         " AND (i.expires_at IS NULL OR i.expires_at > :now) AND (i.valid_from IS NULL OR i.valid_from <= :now)"
         " AND (cardinality(i.agents) = 0 OR CAST(:role AS text) IS NULL OR CAST(:role AS text) = ANY(i.agents))"
         " AND i.node_id = ANY(CAST(:nodes AS uuid[])) ORDER BY i.entry_id, i.section LIMIT 400")
    return [{"brand_id": None, **row(r), "level": level} for r in conn.execute(text(q), {"now": at, "role": agent_role, "nodes": sorted(near), "t": tenant}).mappings()]


def in_force(db: Any, tenant: str, brand: str) -> list[dict[str, Any]]:
    """The approved guides of a brand's subject areas, the one that counts most first. Read under the brand's own rights."""
    at = datetime.now(timezone.utc)
    with db.scoped(tenant, brand) as conn:
        index = node_index(conn)
        allowed = authorized_set(index, authorized_roots(conn, tenant))
        near = areas(index, allowed, brand_selected_nodes(conn, index, tenant, brand, allowed))
        rows = stored(conn, "client", tenant, near, at, None)
    if near:
        with db.scoped(operator_tenant()) as conn:
            rows += stored(conn, "shared", operator_tenant(), near, at, None)
    return in_order(rows, index, near, brand)


def in_order(rows: list[dict[str, Any]], index: dict[str, dict[str, Any]], near: dict[str, int], brand: str) -> list[dict[str, Any]]:
    """The texts put together to whole guides, the one that counts most first."""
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
    return {"audience": who, "restrictions": [(name(g), x if _FORBID.search(x) else f"Avoid: {x}") for g in found for x in g["parts"]["restrictions"]][:20]}


__all__ = ["MOST", "PARTS", "for_voice", "from_entry", "from_sections", "guides", "in_force", "oldest_allowed", "propose", "save", "to_text"]
