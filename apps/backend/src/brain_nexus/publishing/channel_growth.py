"""How the channels of a brand develop (Mission 45, PROPOSED; C101, C103, G46-02, G46-15).

* The figures a person entered for a channel (W16) and another person approved, one point per period. What nobody entered is unknown,
  never zero. A figure of one region is a line of its own: it is never added to another one and never stands for the channel. The difference of two follower counts is given only when both are known, and says nothing about its cause.
* The pieces that invite to follow a channel, with the clicks counted for them. Who came from where stays unknown.
* What is still missing before a channel may post by itself (``publishing.day_limit``).

Nothing is fetched from a platform and nothing is posted.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.infra.db import Database
from brain_nexus.publishing import day_limit, next_steps, platform_rules
from brain_nexus.publishing.registries.store import RegistryStore

MAX_RUNS = 200
STANDS = frozenset({"followers", "subscribers"})  # how many there are at the end of a period; the others count what happened in it
# what WhatsApp can show to a person who looks after a channel; some of it only for some channels
WANTED = {"whatsapp": ("followers", "new_followers", "unfollows", "reach", "views", "reactions", "forwards", "poll_votes")}


def _facts(conn: Connection, tenant: str, brand: str) -> list[dict[str, Any]]:
    """The figures of approved reports, the newest report first and in it the newest version of a figure first."""
    rows = conn.execute(text(
        "SELECT e.execution_id, e.result->'facts' AS facts FROM brain_executions e JOIN approvals a ON a.tenant_id=e.tenant_id AND a.brand_id=e.brand_id"
        " AND a.approval_id=e.approval_id AND a.decision='GO' WHERE e.tenant_id=:t AND e.brand_id=:b AND e.objective->'analytics'->>'workflow'='W16'"
        " ORDER BY e.created_at DESC, e.execution_id LIMIT :n"), {"t": tenant, "b": brand, "n": MAX_RUNS}).mappings().all()
    return [{**f, "run_id": str(r["execution_id"])} for r in rows for f in reversed(r["facts"] or [])]


def series(facts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One line per channel, figure, kind and length of period. Practice and real figures never share a line."""
    out: dict[tuple[Any, ...], dict[str, Any]] = {}
    seen: set[tuple[Any, ...]] = set()
    for f in facts:
        days = round(f["window_days"])
        line = (f["channel_id"], f["metric"], f["measure_class"], f["unit"], bool(f["synthetic"]), f.get("region"), None if f["metric"] in STANDS else days)
        point = (*line, f["window_start_at"], f["window_end_at"])
        if point in seen:
            continue  # a newer report or a correction speaks for this period
        seen.add(point)
        s = out.setdefault(line, {"channel_id": f["channel_id"], "platform": f["platform"], "metric": f["metric"], "kind": f["measure_class"], "unit": f["unit"],
                                  "practice": bool(f["synthetic"]), "region": f.get("region"), "days": line[-1], "stands": f["metric"] in STANDS, "points": []})
        s["points"].append({"start_at": f["window_start_at"], "end_at": f["window_end_at"], "value": f["value"],
                            "reason": f["missing_reason"], "run_id": f["run_id"]})
    for s in out.values():
        s["points"].sort(key=lambda x: (x["end_at"], x["start_at"]))
        last = [x["value"] for x in s["points"][-2:]]
        s["change"] = last[1] - last[0] if s["stands"] and len(last) == 2 and None not in last else None
    return sorted(out.values(), key=lambda s: (s["channel_id"], s["practice"], s["metric"], s["region"] or "", s["days"] or 0))


def _accounts(conn: Connection, tenant: str, brand: str, looks: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for a in conn.execute(text("SELECT account_id, platform, display_name FROM social_accounts WHERE tenant_id=:t AND brand_id=:b AND status <> 'archived'"
                               " ORDER BY platform, display_name, account_id"), {"t": tenant, "b": brand}).mappings().all():
        e = looks.get(a["account_id"])
        out.append({"account_id": a["account_id"], "platform": a["platform"], "name": a["display_name"],
                    "last_day": (day_limit.audience_until(conn, tenant, brand, a["account_id"]) or {}).get("until"),
                    "audience": {k: e[k] for k in ("entry_id", "status", "value", "author_id", "created_at")} if e and e["action"] == "RECORD" else None,
                    "withdrawn": {"by": e["author_id"], "at": e["created_at"], "note": e["note"]} if e and e["action"] == "REVOKE" else None,
                    "rules": platform_rules.SENTENCE.get(platform_rules.refusal(conn, tenant, brand, a["platform"]) or ""),
                    "automatic": [{"format": f, "missing": day_limit.missing(conn, tenant, brand, a["account_id"], a["platform"], f)}
                                  for f in day_limit.automatic_formats(conn, tenant, a["account_id"])]})
    return out


def view(db: Database, tenant: str, brand: str, channels: list[dict[str, Any]]) -> dict[str, Any]:
    looks: dict[str, dict[str, Any]] = {}
    for e in RegistryStore(db).history(tenant, brand, "audience", limit=500):
        if e["current"] and not e["synthetic"]:
            looks[e["subject_key"]] = e
    with db.scoped(tenant, brand) as conn:
        lines, accounts = series(_facts(conn, tenant, brand)), _accounts(conn, tenant, brand, looks)
    known = {(s["channel_id"], s["metric"]) for s in lines if not s["practice"] and s["region"] is None and any(x["value"] is not None for x in s["points"])}
    asked = [x for x in next_steps.view(db, tenant, brand)["pieces"] if x["entry"] and x["entry"]["value"]["purpose"] == "follow"]
    return {"brand_id": brand, "accounts": accounts,
            "channels": [{"channel_id": c["channel_id"], "platform": c["platform"], "label": c.get("label"),
                          "unknown": [m for m in WANTED.get(c["platform"], ()) if (c["channel_id"], m) not in known],
                          "series": [s for s in lines if s["channel_id"] == c["channel_id"]]} for c in channels if c["platform"] in ("whatsapp", "youtube")],
            "invitations": [{"content_id": x["content_id"], "title": x["title"], "platform": x["platform"], "status": x["entry"]["status"],
                             **{k: x["entry"]["value"][k] for k in ("account_id", "words", "destination")}, "figures": x["figures"]} for x in asked]}


__all__ = ["STANDS", "WANTED", "series", "view"]
