"""From approved research to subjects for content (Mission 48; PROPOSED ADR-0089). Fixed rules make the list; no model is asked.

Every idea rests on approved statements that AI may read, names them, and becomes a subject of the topic queue only when a person chooses it. There another
person approves it. A number of years is counted from what was read; nothing here predicts anything."""

from __future__ import annotations

import calendar
from collections import defaultdict
from datetime import timedelta
from typing import Any

from sqlalchemy import text

from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, row
from brain_nexus.intelligence.overview import IN_FORCE
from brain_nexus.intelligence.profiles import Research, need_use

NEW_DAYS, AHEAD_DAYS, MOST = 120, 45, 60
ACTION = "client.research."


def _short(s: str, n: int = 190) -> str:
    s = " ".join(s.split()).rstrip(".")
    return s if len(s) <= n else s[:n].rsplit(" ", 1)[0] + " …"


class Ideas(Research):
    def _rows(self, conn: Any) -> list[dict[str, Any]]:
        from datetime import datetime, timezone

        from brain_nexus.memory.category_knowledge import _LIVE

        return [row(r) for r in conn.execute(text(
            "SELECT f.fact_id, CAST(f.item_id AS text) AS item_id, f.kind, f.statement, f.subject, f.topics, f.event_from, f.event_to, f.event_confidence, d.published_at, d.url, s.name AS source,"
            f" s.category FROM ci_facts f JOIN ci_documents d USING (document_id) JOIN ci_sources s ON s.source_id=f.source_id JOIN client_intelligence_items i ON i.item_id=f.item_id WHERE {IN_FORCE}"
            f" AND {_LIVE} AND i.review_state='approved' AND i.trust <> 'low' AND i.ai_use='allowed' ORDER BY f.event_from DESC NULLS LAST, f.fact_id LIMIT 5000"),
            {"t": conn.execute(text("SELECT current_setting('app.tenant_id')")).scalar(), "now": datetime.now(timezone.utc)}).mappings()]

    def listing(self, p: Principal, tenant: str, brand: str) -> dict[str, Any]:
        """Ideas with their reason. One that is planned, made or in the queue already says so."""
        from brain_nexus.workflows.automation.topic_queue import There

        self.reader(p, tenant, brand)
        with self.scope(tenant, brand) as conn:
            s = self.need_profile(conn)["settings"]
            on = "suggest_topics" in s.uses
            out = self._make(self._rows(conn), s) if on else []
            there = There(conn, tenant, brand)
            for x in out:
                q = there.queued("en", None)
                x["known"] = ("in_the_queue" if q.same_as(x["subject"]) else "refused" if there.queued("en", None, True).same_as(x["subject"]) else
                              "planned" if there.planned(None).same_as(x["subject"]) else None)
        return {"ideas": out, "audience": s.audience, "closed_because": None if on else "suggesting subjects is switched off in the profile", "may_change": self.may_write(p, tenant, brand)}

    def _make(self, rows: list[dict[str, Any]], s: Any) -> list[dict[str, Any]]:
        today = self.clock().date()
        out: list[dict[str, Any]] = []

        def add(kind: str, subject: str, reason: str, facts: list[dict[str, Any]], use_by: Any = None) -> None:
            key = f"{kind}:{facts[0]['fact_id']}" if kind == "new" else f"{kind}:{subject.lower()}"
            if len(out) < MOST and all(x["subject"].lower() != subject.lower() for x in out):
                out.append({"key": key[:260], "kind": kind, "subject": subject, "reason": reason, "use_by": use_by.isoformat() if use_by else None,
                            "statements": [{"fact_id": f["fact_id"], "item_id": f["item_id"], "statement": f["statement"], "url": f["url"], "source": f["source"],
                                            "event_from": f["event_from"]} for f in facts[:10]]})

        for f in rows:  # what happened a short time ago
            if f["event_from"] and (today - timedelta(days=NEW_DAYS)).isoformat() <= f["event_from"] <= today.isoformat() and f["event_confidence"] in ("stated", "derived"):
                add("new", _short(f["statement"]), f"It happened on {f['event_from']} and was read at {f['source']}.", [f], today + timedelta(days=30))
        months: dict[tuple[str, int], list[dict[str, Any]]] = defaultdict(list)
        lines: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
        for f in rows:
            if f["event_from"] and f["event_confidence"] in ("stated", "derived"):
                months[(f["kind"], int(f["event_from"][5:7]))].append(f)
                if f["subject"]:
                    lines[(f["subject"], f["kind"])].append(f)
        for (kind, month), fs in sorted(months.items()):  # what came back in this month in more than one year
            years = sorted({f["event_from"][:4] for f in fs})
            next_day = today.replace(year=today.year + (month < today.month), month=month, day=1)
            if len(years) >= 2 and ((next_day - today).days <= AHEAD_DAYS or month == today.month):
                name = calendar.month_name[month]
                add("season", f"{name} over the years: {', '.join(years[-5:])}" + (f" at {fs[0]['subject']}" if fs[0]["subject"] else ""),
                    f"Something of the kind \"{kind}\" was read for {name} in {len(years)} different years. That is a count, no forecast.", fs)
        for (who, kind), fs in sorted(lines.items(), key=lambda x: -len(x[1])):  # one story over years
            years = sorted({f["event_from"][:4] for f in fs})
            if len(years) >= 3:
                add("story", f"{who} from {years[0]} to {years[-1]}: what changed", f"{len(fs)} approved statements of the kind \"{kind}\" about {who} cover {len(years)} years.", fs)
        for topic in s.topics:
            if fs := [f for f in rows if topic in (f["topics"] or [])]:
                add("topic", f"{topic[:1].upper()}{topic[1:]}: what the record shows", f"{len(fs)} approved {'statement names' if len(fs) == 1 else 'statements name'} this subject of the profile.", fs)
        return out

    def take(self, p: Principal, tenant: str, brand: str, keys: list[str]) -> dict[str, Any]:
        """The chosen ideas go to the topic queue. They wait there for another person; nothing is made or planned here."""
        from brain_nexus.workflows.automation.topic_queue import propose

        self.writer(p, tenant, brand)
        chosen = list(dict.fromkeys(keys))
        if not 1 <= len(chosen) <= 50:
            raise ClientError(422, "VALIDATION_FAILED", "choose between 1 and 50 ideas")
        got = self.listing(p, tenant, brand)
        have = {x["key"]: x for x in got["ideas"]}
        if got["closed_because"]:
            raise ClientError(409, "USE_OFF", got["closed_because"])
        if gone := [k for k in chosen if k not in have]:
            raise ClientError(409, "IDEA_GONE", f"{len(gone)} of the chosen ideas rest on something that is no longer approved; read the list again")
        subjects = [{"subject": x["subject"], "reason": x["reason"], "use_by": x["use_by"], "detail": {"from": "company_research", "audience": got["audience"], "kind": x["kind"], "fact_ids": [f["fact_id"] for f in x["statements"]]},
                     "references": [{"ref": f"kn:client:{f['item_id']}", "title": f["source"], "says": f["statement"]} for f in x["statements"]]} for x in (have[k] for k in chosen)]
        with self.scope(tenant, brand) as conn:
            got = propose(conn, tenant, brand, subjects, "intelligence", asked_by=p.actor_id, settings=self.settings)
            self.audit(conn, p, tenant, brand, "ideas_taken", brand, {"chosen": len(chosen), "added": [x["topic_id"] for x in got["added"]], "refused": len(got["refused"])})
        return {"added": got["added"], "refused": [{"subject": x["subject"], "why": x["why"], "code": x["code"]} for x in got["refused"]]}


class History(Research):
    def listing(self, p: Principal, tenant: str, brand: str, *, limit: int = 100, offset: int = 0) -> dict[str, Any]:
        """Who changed what in the research of this brand, from the audit trail that nobody can change."""
        self.reader(p, tenant, brand)
        w = "tenant_id=:t AND event->'envelope'->>'brand_id' = :b AND starts_with(event->'envelope'->>'event_type', :a)"
        par = {"t": tenant, "b": brand, "a": ACTION, "n": limit, "o": offset}
        with self.scope(tenant, brand) as conn:
            total = conn.execute(text(f"SELECT count(*) FROM audit_log WHERE {w}"), par).scalar_one()
            rows = [row(r) for r in conn.execute(text(
                "SELECT chain_index AS seq, event->'envelope'->>'event_type' AS action, event->'envelope'->>'actor_id' AS actor_id, event->'detail' AS detail, created_at FROM audit_log"
                f" WHERE {w} ORDER BY chain_index DESC LIMIT :n OFFSET :o"), par).mappings()]
        for r in rows:
            r["action"], r["by_program"], r["detail"] = r["action"].removeprefix(ACTION), str(r["actor_id"]).startswith("system:"), r["detail"] or {}
        return {"changes": rows, "total": total}


__all__ = ["History", "Ideas"]
