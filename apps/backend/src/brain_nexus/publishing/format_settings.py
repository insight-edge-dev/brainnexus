"""Targets and limits per channel and format (Mission 45, PROPOSED; C040).

A person says how important a format is on a channel, how many pieces a week are wanted and how many may go out on one day of the
channel. The day limit is enforced by the publish gate, for the stand-in and for a release by hand; practice never uses up a real
place. A target is only compared with what happened: nothing is made or sent because of it.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import Connection, text

from brain_nexus.core.authz import NOT_YOUR_PROPERTY, Principal, account_in_scope, property_in_scope
from brain_nexus.core.contracts import format_utc
from brain_nexus.publishing.day_limit import WENT_OUT, bounds, current, zone_of
from brain_nexus.publishing.engine.service import CLOSED, EngineError, PublishingEngine

LEVELS = ("main", "regular", "occasional")
RANGE = 62
ROLES = frozenset({"tenant_admin", "publisher"})


class FormatSettings:
    def __init__(self, engine: PublishingEngine):
        self.engine, self.db = engine, engine.db

    def _accounts(self, conn: Connection, p: Principal, brand: str | None, account: str | None = None) -> list[dict[str, Any]]:
        rows = conn.execute(text(
            "SELECT account_id, brand_id, property_id, platform, display_name, timezone FROM social_accounts WHERE tenant_id=:t AND status <> 'archived'"
            " AND (CAST(:b AS text) IS NULL OR brand_id=:b) AND (CAST(:a AS text) IS NULL OR account_id=:a) ORDER BY platform, display_name,"
            " account_id"), {"t": p.scope.tenant_id, "b": p.scope.brand_id or brand, "a": account}).mappings().all()
        return [dict(r) for r in rows if account_in_scope(p, r["account_id"])]

    def view(self, p: Principal, brand: str, start: date, end: date) -> dict[str, Any]:
        """Every channel and format of the brand with its setting, and what is planned and went out on the days asked for."""
        self.engine._internal(p)
        if not start <= end <= start + timedelta(days=RANGE):
            raise EngineError(422, "VALIDATION_FAILED", f"choose a first and a last day, at most {RANGE} days apart")
        formats = {c["platform"]: c["formats"] for c in self.engine.capabilities()}
        out = []
        with self.db.scoped(p.scope.tenant_id, p.scope.brand_id or brand) as conn:
            found = current(conn, p.scope.tenant_id, p.scope.brand_id or brand)
            for a in self._accounts(conn, p, brand):
                zone = zone_of(a["timezone"])
                days = self._days(conn, p.scope.tenant_id, a["account_id"], zone, bounds(start, zone)[0], bounds(end, zone)[1])
                for fmt in formats.get(a["platform"], ()):
                    s = found.get((a["account_id"], fmt), {})
                    cap = s.get("per_day")
                    rows = [{"day": d, **n, "full": cap is not None and n["published"] + n["released"] >= cap,
                             "over": cap is not None and n["published"] + n["released"] + n["planned"] > cap}
                            for (f, d), n in sorted(days.items()) if f == fmt]
                    out.append({
                        "account_id": a["account_id"], "account_name": a["display_name"], "platform": a["platform"], "format": fmt,
                        "timezone": zone.key, "level": s.get("level"), "weekly_target": s.get("weekly_target"), "per_day": cap,
                        "version": s.get("version", 0), "reason": s.get("reason"), "changed_by": s.get("changed_by"),
                        "changed_at": format_utc(s["created_at"]) if s else None, "days": rows,
                        "published": sum(x["published"] for x in rows), "planned": sum(x["planned"] + x["released"] for x in rows)})
        return {"start": start.isoformat(), "end": end.isoformat(), "items": out}

    @staticmethod
    def _days(conn: Connection, tenant: str, account: str, zone: ZoneInfo, start: datetime, end: datetime) -> dict[tuple[str, str], dict[str, int]]:
        """Real pieces only: practice is no publication and no plan."""
        rows = conn.execute(text(
            f"SELECT j.format, CASE WHEN j.state='PUBLISHED' THEN 'published' WHEN m.state='PLACED' THEN 'released' ELSE 'planned' END AS what,"
            f" CASE WHEN j.state='PUBLISHED' THEN {WENT_OUT} WHEN m.state='PLACED' THEN m.updated_at ELSE j.not_before END AS at"
            " FROM publication_jobs j LEFT JOIN approvals a ON a.tenant_id=j.tenant_id AND a.approval_id=j.approval_id"
            " LEFT JOIN LATERAL (SELECT state, updated_at FROM manual_releases r WHERE r.tenant_id=j.tenant_id AND r.job_id=j.job_id"
            "  ORDER BY r.created_at DESC LIMIT 1) m ON true"
            " WHERE j.tenant_id=:t AND j.account_id=:a AND CASE WHEN j.state='PUBLISHED' THEN NOT j.synthetic ELSE NOT (j.state = ANY(:c))"
            "  AND a.approver_kind='HUMAN_PUBLICATION' END"), {"t": tenant, "a": account, "c": list(CLOSED)}).all()
        out: dict[tuple[str, str], dict[str, int]] = {}
        for fmt, what, at in rows:
            if at is not None and start <= at < end:
                day = out.setdefault((fmt, at.astimezone(zone).date().isoformat()), {"published": 0, "released": 0, "planned": 0})
                day[what] += 1
        return out

    def save(self, p: Principal, account_id: str, fmt: str, *, level: str, weekly_target: int | None, per_day: int | None, reason: str,
             expected_version: int) -> int:
        self.engine._internal(p)
        if not p.human or not p.roles & ROLES:
            raise EngineError(403, "FORBIDDEN", "a person who administers the client or publishes sets targets and limits")
        with self.db.scoped(p.scope.tenant_id) as conn:
            got = self._accounts(conn, p, None, account_id)
        if not got:
            raise EngineError(404, "NOT_FOUND", "channel not found")
        a = got[0]
        if not property_in_scope(p, a["property_id"]):
            raise EngineError(403, "SCOPE_DENIED", NOT_YOUR_PROPERTY)
        if fmt not in {c["platform"]: c["formats"] for c in self.engine.capabilities()}.get(a["platform"], ()):
            raise EngineError(422, "FORMAT_NOT_SUPPORTED", "this channel has no such format")
        with self.db.scoped(p.scope.tenant_id, a["brand_id"]) as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('day:' || :t || ':' || :a || ':' || :f))"),
                         {"t": p.scope.tenant_id, "a": account_id, "f": fmt})
            old = current(conn, p.scope.tenant_id, a["brand_id"], account_id).get((account_id, fmt), {})
            if old.get("version", 0) != expected_version:
                raise EngineError(409, "VERSION_CONFLICT", "somebody changed this meanwhile; reload and look at it again")
            conn.execute(text(
                "INSERT INTO channel_format_settings (tenant_id, brand_id, account_id, format, version, level, weekly_target, per_day, reason,"
                " changed_by) VALUES (:t, :b, :a, :f, :v, :l, :w, :d, :r, :u)"),
                {"t": p.scope.tenant_id, "b": a["brand_id"], "a": account_id, "f": fmt, "v": expected_version + 1, "l": level, "w": weekly_target,
                 "d": per_day, "r": reason.strip(), "u": p.actor_id})
            self.engine._audit(conn, p.scope.tenant_id, a["brand_id"], p.actor_id, "publication.format_settings", str(uuid.uuid4()),
                               {"account_id": account_id, "format": fmt, "version": expected_version + 1, "level": level,
                                "weekly_target": weekly_target, "per_day": per_day, "before": {k: old.get(k) for k in ("level", "weekly_target", "per_day")}})
        return expected_version + 1


__all__ = ["LEVELS", "FormatSettings"]
