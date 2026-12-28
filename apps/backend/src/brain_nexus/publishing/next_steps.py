"""What each piece of a brand asks its reader to do, beside what came of it (Mission 45, PROPOSED).

The purpose and the next step are the registry entry of the piece (``registries.growth.next_step``): a person wrote it, another one
approved it. The clicks and results are the counted ones of its journeys. They stand beside each other per purpose, reported and recorded
ones apart; a difference is a question, not a cause.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.infra.db import Database
from brain_nexus.publishing.registries.growth import PURPOSES, WHERE, platform_of
from brain_nexus.publishing.registries.store import RegistryStore

SHOWN = 100
HOW = ("reported", "by_hand")


def _pieces(conn: Connection, tenant: str, brand: str) -> list[dict[str, Any]]:
    from brain_nexus.core.content_passport import content_id_of

    out: dict[str, dict[str, Any]] = {}
    for r in conn.execute(text(
            "SELECT execution_id, idempotency_key, objective->>'pipeline' AS format, coalesce(result->'state'->>'title', objective->>'topic', '')"
            " AS title, result->'state'->'script'->>'closing' AS closing, result->'state'->>'approval_id' AS approval_id FROM brain_executions WHERE"
            " tenant_id=:t AND brand_id=:b AND objective->>'kind'='production_run_b9c' AND objective->>'pipeline' IS DISTINCT FROM 'article' AND NOT (objective ? 'test') AND"
            " result->'state'->>'approval_id' IS NOT NULL ORDER BY created_at DESC, execution_id LIMIT :n"), {"t": tenant, "b": brand, "n": SHOWN}).mappings():
        cid = content_id_of(conn, tenant, dict(r))
        x = out.setdefault(cid, {"content_id": cid, "title": r["title"] or "No title", "platform": platform_of(r["format"]),
                                 "format": r["format"], "says": r["closing"], "approvals": []})  # the newest version speaks
        x["approvals"].append(r["approval_id"])
    return list(out.values())


def _counted(conn: Connection, tenant: str, brand: str) -> dict[tuple[str, str], dict[str, int]]:
    """{(approval, how): clicks and results}, without practice; a result that was taken back is no result."""
    return {(r["approval_id"], r["how"]): {"clicks": r["clicks"], "results": r["results"]} for r in conn.execute(text(
        "SELECT p.approval_id::text AS approval_id, CASE WHEN e.recorded_via='person' THEN 'by_hand' ELSE 'reported' END AS how,"
        " count(*) FILTER (WHERE e.kind='click') AS clicks, count(*) FILTER (WHERE e.kind='conversion' AND NOT EXISTS (SELECT 1 FROM"
        " counted_visits x WHERE x.takes_back=e.event_id)) AS results FROM counted_visits e JOIN registry_entries j ON"
        " j.entry_id=e.journey_entry_id JOIN publication_jobs p ON p.tenant_id=e.tenant_id AND p.job_id::text=j.value->>'job_id' WHERE"
        " e.tenant_id=:t AND e.brand_id=:b AND NOT e.synthetic AND p.approval_id IS NOT NULL GROUP BY 1, 2"), {"t": tenant, "b": brand}).mappings()}


def view(db: Database, tenant: str, brand: str) -> dict[str, Any]:
    entries: dict[str, dict[str, Any]] = {}
    for e in RegistryStore(db).history(tenant, brand, "next_step", limit=500):
        if e["current"] and not e["synthetic"]:
            entries[e["subject_key"]] = e
    with db.scoped(tenant, brand) as conn:
        pieces, counted = _pieces(conn, tenant, brand), _counted(conn, tenant, brand)
    groups: dict[str, dict[str, Any]] = {}
    for x in pieces:
        got = {how: {"clicks": 0, "results": 0} for how in HOW}
        measured = False
        for a in x.pop("approvals"):
            for how in HOW:
                if (n := counted.get((a, how))):
                    measured = True
                    got[how] = {k: got[how][k] + n[k] for k in n}
        x["figures"] = [{"how": how, **got[how]} for how in HOW] if measured else None  # not measured is not zero
        e = entries.get(x["content_id"])
        x["entry"] = {"entry_id": e["entry_id"], "status": e["status"], "value": e["value"], "author_id": e["author_id"],
                      "created_at": e["created_at"]} if e and e["action"] == "RECORD" else None
        if x["entry"] and e["status"] == "ACTIVE":
            g = groups.setdefault(e["value"]["purpose"], {"purpose": e["value"]["purpose"], "label": PURPOSES[e["value"]["purpose"]], "pieces": 0,
                                                          "measured": 0, "figures": {how: {"clicks": 0, "results": 0} for how in HOW}})
            g["pieces"] += 1
            if measured:
                g["measured"] += 1
                for how in HOW:
                    g["figures"][how] = {k: g["figures"][how][k] + got[how][k] for k in ("clicks", "results")}
    return {"brand_id": brand, "pieces": pieces, "purposes": [{"key": k, "label": v} for k, v in PURPOSES.items()],
            "places": [{"key": k, "label": v} for k, v in WHERE.items()],
            "groups": [{**g, "figures": [{"how": how, **g["figures"][how]} for how in HOW]} for k in PURPOSES if (g := groups.get(k))]}


__all__ = ["view"]
