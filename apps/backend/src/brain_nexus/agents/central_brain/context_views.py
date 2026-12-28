"""What people see of the context of the agents (Mission 45, addendum parts 13, 21 and 22; PROPOSED).

``roles``: every agent role with its written list, what of it is stored for the brand today, and when it last got it.
``passports``: the Context Passports of one run, each entry with how it stands **now** (still in use, withdrawn, run out, replaced).
Titles are read under the reader's own rights; an entry of the shared level shows its place in the industry tree only.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import text

from brain_nexus.agents.central_brain import role_examples, role_needs
from brain_nexus.core.clients import ClientError, operator_tenant, row
from brain_nexus.core.contracts import format_utc
from brain_nexus.core.taxonomy import uuid_or_422
from brain_nexus.memory import revocation

NOW = {"in_use": "Still approved and in use", "withdrawn": "Withdrawn since then", "expired": "Has run out since then", "replaced": "A newer version exists",
       "unknown": "Not found any more"}


def stored(db: Any, settings: Any, tenant: str, brand: str) -> dict[str, int | bool]:
    from brain_nexus.agents.central_brain import role_context
    from brain_nexus.memory import active_learning, brand_planning
    from brain_nexus.memory.category_knowledge import authorized_roots, authorized_set, brand_selected_nodes, children_map, lineage, node_index, subtree

    one = {"t": tenant, "b": brand}
    with db.scoped(tenant, brand) as conn:
        def n(q: str, **a: Any) -> int:
            return int(conn.execute(text(q), {**one, **a}).scalar_one())

        index = node_index(conn)
        allowed = authorized_set(index, authorized_roots(conn, tenant))
        kids, nodes = children_map(index), set()
        for s in brand_selected_nodes(conn, index, tenant, brand, allowed):
            nodes |= set(lineage(index, str(s["node_id"]))) | subtree(index, str(s["node_id"]), kids)
        nodes &= set(allowed)
        granted = n("SELECT count(*) FROM brand_knowledge_grants WHERE tenant_id = :t AND brand_id = :b AND status = 'active'")
        live = "status = 'active' AND (expires_at IS NULL OR expires_at > now())"
        out: dict[str, Any] = {
            "client": n(f"SELECT count(*) FROM client_intelligence_items WHERE tenant_id = :t AND review_state = 'approved' AND {live}") if granted else 0,
            "brand": n("SELECT (SELECT count(*) FROM memory_items m WHERE m.brand_id = :b AND m.kind = 'knowledge' AND m.trust = 'trusted' AND m.status = 'active')"
                       " + (SELECT count(*) FROM memory_chunks c WHERE c.brand_id = :b AND c.trust = 'trusted' AND (c.expires_at IS NULL OR c.expires_at > now()))"),
            "market": n("SELECT (SELECT count(*) FROM competitors WHERE brand_id = :b AND status IN ('active', 'monitoring')) + (SELECT count(*) FROM trend_signals"
                        " WHERE brand_id = :b AND status = 'active' AND (expires_at IS NULL OR expires_at > now()))"),
            "rules": n("SELECT count(*) FROM policy_versions WHERE brand_id = :b"), "plans": len(brand_planning.approved(db, tenant, brand)), "voice": role_context._voice(conn, tenant, brand) is not None}
    with db.scoped(operator_tenant()) as conn:
        out["category"] = int(conn.execute(text(f"SELECT count(*) FROM shared_knowledge_items WHERE tenant_id = :t AND review_state = 'approved' AND {live} AND"
                                                " node_id = ANY(CAST(:n AS uuid[]))"), {"t": operator_tenant(), "n": sorted(nodes)}).scalar_one()) if nodes else 0
    out["learning"] = len((active_learning.active(db, tenant, brand) or {}).get("records") or [])
    out["results"] = len(active_learning.measured(db, tenant, brand)["pieces"])
    return out


def roles(db: Any, settings: Any, registry: Any, tenant: str, brand: str) -> dict[str, Any]:
    have = stored(db, settings, tenant, brand)
    with db.scoped(tenant, brand) as conn:
        last = {r["role_id"]: row(r) for r in conn.execute(text(
            "SELECT role_id, max(created_at) AS last_at, count(*) AS times, count(*) FILTER (WHERE EXISTS (SELECT 1 FROM jsonb_array_elements(body -> 'entries') e"
            " WHERE e ->> 'use' IN ('given', 'named')) OR jsonb_array_length(body -> 'own') > 0) AS with_knowledge FROM run_contexts WHERE tenant_id = :t AND"
            " brand_id = :b GROUP BY role_id"), {"t": tenant, "b": brand}).mappings()}
    items = []
    for a in registry.agents.values():
        need, seen = role_needs.of(a.id), last.get(a.id) or {}
        items.append({"role_id": a.id, "name": a.name, "department": a.department, "why": need.why,
                      "needs": [{"source": s, "label": role_needs.SOURCES[s], "stored": bool(have[s]),
                                 "count": None if isinstance(have[s], bool) else have[s]} for s in need.sources],
                      "last_at": seen.get("last_at"), "times": seen.get("times") or 0, "with_knowledge": seen.get("with_knowledge") or 0})
    return {"brand_id": brand, "items": items}


def _now(conn: Any, tenant: str, brand: str, bodies: list[dict[str, Any]]) -> dict[str, tuple[str, str | None]]:
    """``item_id -> (state, title)`` for the entries of the client and the brand."""
    ids: dict[str, set[str]] = {"client": set(), "chunk": set(), "item": set(), "learning": set()}
    for b in bodies:
        for e in b["entries"]:
            if e["level"] == "client":
                ids["client"].add(e["item_id"])
            if e["level"] == "brand":
                ids["chunk"].add(e["item_id"])
        for o in b["own"]:
            ids["chunk" if o.startswith("mem:") else "learning" if o.startswith("learning:") else "item"].add(o.removeprefix("mem:"))
    out: dict[str, tuple[str, str | None]] = {}
    for kind, q in {
        "client": "SELECT i.item_id::text, i.title, CASE WHEN i.status = 'revoked' THEN 'withdrawn' WHEN i.status <> 'active' THEN 'replaced' WHEN i.expires_at <="
                  " now() THEN 'expired' ELSE 'in_use' END FROM client_intelligence_items i WHERE i.item_id::text = ANY(:i)",
        "chunk": "SELECT c.chunk_id::text, left(c.content, 120), CASE WHEN EXISTS (SELECT 1 FROM memory_revocations v WHERE v.chunk_id = c.chunk_id) OR NOT ("
                 + revocation.chunk_not_tombstoned("c") + ") THEN 'withdrawn' WHEN c.expires_at <= now() THEN 'expired' ELSE 'in_use' END FROM memory_chunks c"
                 " WHERE c.chunk_id::text = ANY(:i)",
        "item": "SELECT m.item_id::text, m.title, CASE WHEN NOT (" + revocation.item_not_tombstoned("m") + ") OR m.status <> 'active' THEN 'withdrawn' WHEN"
                " EXISTS (SELECT 1 FROM memory_items n WHERE n.supersedes = m.item_id) THEN 'replaced' WHEN m.expires_at <= now() THEN 'expired' ELSE 'in_use' END"
                " FROM memory_items m WHERE m.item_id::text = ANY(:i)",
        "learning": "SELECT 'learning:brand:' || p.proposal_id || '\\:v' || p.version, 'Approved learning, version ' || p.version, CASE p.status WHEN 'ACTIVE' THEN 'in_use'"
                    " WHEN 'SUPERSEDED' THEN 'replaced' ELSE 'withdrawn' END FROM learning_proposals p WHERE 'learning:brand:' || p.proposal_id || '\\:v' ||"
                    " p.version = ANY(:i)"}.items():
        if ids[kind]:
            out.update({r[0]: (r[2], r[1]) for r in conn.execute(text(q), {"i": sorted(ids[kind])})})
    gone = revocation.withdrawn_items(conn, brand)
    return {k: ("withdrawn" if k in gone else s, t) for k, (s, t) in out.items()}


def _wire_time(value: str | None) -> str | None:
    """A stored passport keeps its first text (it is covered by its checksum); what is sent has the form of every other time."""
    return format_utc(datetime.fromisoformat(value)) if value else None


def _examples(body: dict[str, Any]) -> dict[str, Any] | None:
    """What the role should have been like in this run. The words are shown only while they are still those of that day."""
    seen = body.get("examples")
    if not seen:
        return None
    same = seen["sha256"] == role_examples.digest(body["role_id"])
    good, bad = role_examples.EXAMPLES[body["role_id"]]
    return {**seen, "same_wording": same, "good": good.handed if same else None, "bad": bad.handed if same else None}


def passports(db: Any, registry: Any, tenant: str, brand: str, execution_id: str) -> dict[str, Any]:
    """Of a run and of the run it delegated its writing to."""
    eid = uuid_or_422(execution_id, "execution_id")
    with db.scoped(tenant, brand) as conn:
        r = conn.execute(text("SELECT result -> 'state' -> 'run' ->> 'execution_id' FROM brain_executions WHERE execution_id = CAST(:e AS uuid) AND tenant_id = :t"
                              " AND brand_id = :b"), {"e": eid, "t": tenant, "b": brand}).first()
        if r is None:
            raise ClientError(404, "NOT_FOUND", "execution not found in this brand")
        rows = [row(x) for x in conn.execute(text(
            "SELECT context_id, execution_id, step_id, role_id, capability_id, body, body_sha256, created_at FROM run_contexts WHERE execution_id = ANY(CAST(:e AS"
            " uuid[])) ORDER BY created_at, step_id"), {"e": [x for x in (eid, r[0]) if x]}).mappings()]
        state = _now(conn, tenant, brand, [x["body"] for x in rows])
    shared = {e["item_id"] for x in rows for e in x["body"]["entries"] if e["level"] == "shared"}
    if shared:
        with db.scoped(operator_tenant()) as conn:
            state.update({i: (s, None) for i, s in conn.execute(text(
                "SELECT item_id::text, CASE WHEN status = 'revoked' THEN 'withdrawn' WHEN status <> 'active' THEN 'replaced' WHEN expires_at <= now() THEN 'expired'"
                " ELSE 'in_use' END FROM shared_knowledge_items WHERE item_id::text = ANY(:i)"), {"i": sorted(shared)})})

    def entry(e: dict[str, Any]) -> dict[str, Any]:
        s, title = state.get(e["item_id"], ("unknown", None))
        return {**{k: e.get(k) for k in ("ref", "level", "version", "freshness", "age_days", "trust", "why", "expires_at", "approved", "synthetic", "use", "node_path")},
                "expires_at": _wire_time(e.get("expires_at")), "title": title, "now": s, "now_text": NOW[s]}

    items = []
    for x in rows:
        b, a = x["body"], registry.agents.get(x["role_id"])
        learned = {g["ref"] for g in b["learning"]}  # it has its own line: not a second time among the brand's memory
        own = [state.get(o.removeprefix("mem:"), ("unknown", None)) for o in b["own"] if o not in learned]
        items.append({"context_id": str(x["context_id"]), "task": b["task"], "role_id": x["role_id"], "role_name": a.name if a else x["role_id"],
                      "read_at": _wire_time(b["fetched_at"]), "recorded_at": x["created_at"], "sha256": x["body_sha256"],
                      "entries": [entry(e) for e in b["entries"]],
                      "own": [{"title": t, "now": s, "now_text": NOW[s]} for s, t in own],
                      "missing": [role_needs.SOURCES[m] for m in b["missing"]], "market": [{**m} for m in b["market"]],
                      "market_waiting": b.get("market_waiting") or 0,
                      "voice_version": (b.get("voice") or {}).get("version"), "language_guide": (b.get("voice") or {}).get("guide"),
                      "rules_version": (b.get("rules") or {}).get("version"),
                      "learning": [{"ref": g["ref"], "version": g.get("version"), "synthetic": g["synthetic"]} for g in b["learning"]],
                      "results": [{"topic": g["topic"], "metrics": g["metrics"]} for g in b["results"]],
                      "plans": b.get("plans") or [],  # a passport from before the calendar has none
                      "instruction": b["prompt"].get("template"), "instruction_version": b["prompt"].get("release"), "prompt_sha256": b["prompt"].get("prompt_sha256"),
                      "answered_by": b["prompt"].get("answered_by"), "workflow": b["workflow"], "search": b.get("search"),
                      "examples": _examples(b),
                      "allowed_by": {"grants": len(b["access"]["grants"]), "niches": b["access"]["niches"]}})
    return {"execution_id": eid, "brand_id": brand, "items": items}


__all__ = ["NOW", "passports", "roles"]
