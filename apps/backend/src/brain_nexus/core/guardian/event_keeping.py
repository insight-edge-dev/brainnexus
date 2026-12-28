"""How long the events of finished work are kept (Mission 45, T05 and PLAN-06; sandbox, pre-T00). Migration 0119.

A platform administrator records a duration and who decided it. Nothing recorded, or "without end", keeps everything: this module names
no duration of its own. The database decides from when a record counts and what may go (``event_keeping_clear``): the technical trail of
work that ended before the limit; a run that still waits for a person has not ended (0122). Results, decisions, approvals, costs, orders
and the audit trail stay, and a client with a legal hold or an incident that is not closed loses nothing (the hold is checked by the
database, the incident here). The checks of the Guardian clear once a day, and go on in the next pass while something is left.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, ClientStore, claim, operator_tenant, require_platform_admin
from brain_nexus.core.guardian import measure as ME
from brain_nexus.core.redaction import redact

MEASURE, SOURCE = "event_keeping", "daily clearing of old events"
PART, ROUNDS = 200, 5  # pieces of work in one transaction, transactions for a client in one pass
WITHOUT_END = "No duration is recorded: the events are kept without end."
_KEPT = ("SELECT count(*) AS n, min(created_at) AS oldest FROM (SELECT created_at FROM brain_execution_events WHERE tenant_id=:t UNION ALL"
         " SELECT created_at FROM media_job_events WHERE tenant_id=:t UNION ALL SELECT created_at FROM video_job_events WHERE tenant_id=:t) e")


def in_force(last: Any, at: datetime) -> int | None:
    """Pure: the days that count now. ``last``: the newest record; until it counts, the rule before it does."""
    if last is None:
        return None
    return last["days"] if last["effective_from"] <= at else last["before_days"]


def _records(conn: Connection) -> list[dict[str, Any]]:
    return [dict(r) for r in conn.execute(text("SELECT * FROM event_keeping WHERE tenant_id=:t ORDER BY seq DESC LIMIT 20"),
                                          {"t": operator_tenant()}).mappings()]


class EventKeeping:
    def __init__(self, db: Any, settings: Any):
        self.db, self.store = db, ClientStore(db, settings)

    def read(self, now: datetime | None = None) -> dict[str, Any]:
        at, op = now or datetime.now(timezone.utc), operator_tenant()
        with self.db.scoped(op) as conn:
            rows = _records(conn)
            last = next(iter(ME.latest(conn, op, [MEASURE], fresh_s=1e9, now=at)), None)
        events, oldest = 0, None
        for t in self.store.tenant_ids():
            with self.db.scoped(t) as conn:
                r = conn.execute(text(_KEPT), {"t": t}).one()
            events, oldest = events + r.n, min((x for x in (oldest, r.oldest) if x is not None), default=None)
        newest = rows[0] if rows else None
        waits = newest is not None and newest["effective_from"] > at
        return {"version": newest["seq"] if newest else 0, "days": in_force(newest, at),
                "next": {"days": newest["days"], "from_at": newest["effective_from"]} if waits and newest else None,
                "events": events, "oldest_at": oldest, "last_text": last["detail"].get("text") if last else None,
                "last_at": last["measured_at"] if last else None,
                "history": [{k: r[k] for k in ("days", "effective_from", "person_name", "reason", "recorded_by", "recorded_at")} for r in rows]}

    def record(self, p: Principal, *, version: int, days: int | None, person_name: str, reason: str) -> dict[str, Any]:
        require_platform_admin(p)
        if any(redact(t) != t for t in (person_name, reason)):
            raise ClientError(422, "SECRET_REFUSED", "the text looks like it contains a key or a password")
        self.store.ensure_operator()
        op = operator_tenant()
        with self.db.scoped(op) as conn:
            claim(conn, op, platform=True)
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('event_keeping'))"))
            rows = _records(conn)
            if (rows[0]["seq"] if rows else 0) != version:
                raise ClientError(409, "VERSION_CONFLICT", "the duration changed since you opened this page; look again")
            if (rows[0]["days"] if rows else None) == days:
                raise ClientError(409, "NOTHING_CHANGED", "this duration is recorded already")
            conn.execute(text("INSERT INTO event_keeping (tenant_id, days, effective_from, person_name, reason, recorded_by) VALUES"
                              " (:t, :d, now(), :n, :r, :by)"),  # the database sets from when it counts
                         {"t": op, "d": days, "n": person_name.strip(), "r": reason.strip(), "by": p.actor_id[:200]})
            new = _records(conn)[0]
            self.store._audit(conn, op, p.actor_id, "guardian.event_keeping_recorded", "event_keeping",
                              {"days": days, "days_before": new["before_days"], "effective_from": new["effective_from"].isoformat()})
        return self.read()

    def _incidents(self, tenants: list[str]) -> set[str]:
        """The clients an incident that is not closed concerns: their old events may be what explains it. One of the whole platform, of a
        channel or of a provider concerns everybody."""
        said = text("SELECT EXISTS (SELECT 1 FROM guardian_incidents WHERE tenant_id=:t AND state <> 'closed')")
        out = set()
        for t in dict.fromkeys([operator_tenant(), *tenants]):
            with self.db.scoped(t) as conn:
                if conn.execute(said, {"t": t}).scalar_one():
                    out.add(t)
        return set(tenants) if operator_tenant() in out else out

    def clear(self, tenants: list[str], now: datetime | None = None) -> int:
        """Once a day; again in the next pass while something is left or a table was in use."""
        at, op = now or datetime.now(timezone.utc), operator_tenant()
        today = at.astimezone(timezone.utc).date().isoformat()
        with self.db.scoped(op) as conn:
            rows = _records(conn)
            last = next(iter(ME.latest(conn, op, [MEASURE], fresh_s=1e9, now=at)), None)
        seq = rows[0]["seq"] if rows else 0
        was = (last or {}).get("detail") or {}
        if last is not None and was.get("day") == today and was.get("record") == seq and not was.get("more"):
            self._say(op, float(last["value"] or 0), at, was)
            return 0
        same = was.get("day") == today and was.get("record") == seq
        gone, held, more, state = 0, [], False, "without_end"
        looked_at, days = self._incidents(tenants), in_force(rows[0] if rows else None, datetime.now(timezone.utc))
        for t in tenants:
            if t in looked_at:
                if days is not None:
                    held.append(t)
                    state = "kept"
                continue
            for _ in range(ROUNDS):
                with self.db.scoped(t) as conn:
                    r = conn.execute(text("SELECT event_keeping_clear(:n)"), {"n": PART}).scalar_one()
                    if r["events"]:
                        self.store._audit(conn, t, "guardian", "guardian.events_cleared", "event_keeping",
                                          {k: r[k] for k in ("days", "before", "work", "events")})
                gone += r["events"]
                if r["state"] == "legal_hold":
                    held.append(t)
                if r["state"] in ("busy", "without_end") or not r["more"]:
                    break
            more = more or bool(r["more"])
            state = r["state"] if state == "without_end" else state
        total = gone + (int((last or {}).get("value") or 0) if same else 0)
        words = WITHOUT_END if state == "without_end" else f"{total or 'No'} old event(s) removed today."
        words += f" {len(held)} client(s) with a legal hold or an open incident: nothing removed there." if held else ""
        words += " More is left; the next check goes on." if more else ""
        self._say(op, float(total), at, {"day": today, "record": seq, "more": more, "held": len(held), "text": words})
        return gone

    def _say(self, op: str, value: float, at: datetime, detail: dict[str, Any]) -> None:
        with self.db.scoped(op) as conn:
            ME.store(conn, op, MEASURE, "all", value, "events", "ok", SOURCE, at, **detail)


__all__ = ["EventKeeping", "MEASURE", "in_force"]
