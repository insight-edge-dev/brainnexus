"""Stored measurements (Mission 45, T28): the newest value of each, and what an old one may still say."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.clients import row

KEEP_DAYS = 90


def store(conn: Connection, tenant: str, measure: str, subject: str, value: float | None, unit: str, state: str, source: str,
          at: datetime | None = None, **detail: Any) -> None:
    """``value`` None means nobody could read it: stored as unknown, whatever the caller thinks."""
    conn.execute(text(
        "INSERT INTO guardian_measurements (tenant_id, measure, subject, value, unit, state, detail, source, measured_at)"
        " VALUES (:t, :m, :s, :v, :u, :st, CAST(:d AS jsonb), :src, coalesce(:at, clock_timestamp()))"),
        {"t": tenant, "m": measure, "s": subject[:200], "v": value, "u": unit, "st": "unknown" if value is None else state,
         "d": json.dumps(detail, default=str), "src": source[:120], "at": at})


def latest(conn: Connection, tenant: str, measures: list[str] | None = None, *, fresh_s: float,
           now: datetime | None = None) -> list[dict[str, Any]]:
    """The newest row of each measure and subject. ``old``: measured too long ago, so its state is unknown now."""
    at = now or datetime.now(timezone.utc)
    out = []
    for r in conn.execute(text(
            "SELECT DISTINCT ON (measure, subject) measure, subject, value, unit, state, detail, source, measured_at"
            " FROM guardian_measurements WHERE tenant_id=:t AND (CAST(:m AS text[]) IS NULL OR measure = ANY(:m)) AND"
            " measured_at > :at - interval '30 days' ORDER BY measure, subject, measured_at DESC, seq DESC"),
            {"t": tenant, "m": measures, "at": at}).mappings():
        old = at - r["measured_at"] > timedelta(seconds=fresh_s)
        out.append({**row(r), "old": old, "state": "unknown" if old else r["state"]})
    return out


def history(conn: Connection, tenant: str, measure: str, subject: str, hours: float, now: datetime | None = None
            ) -> list[tuple[datetime, float]]:
    at = now or datetime.now(timezone.utc)
    return [(r[0], float(r[1])) for r in conn.execute(text(
        "SELECT measured_at, value FROM guardian_measurements WHERE tenant_id=:t AND measure=:m AND subject=:s AND value IS NOT"
        " NULL AND measured_at > :f AND measured_at <= :at ORDER BY measured_at LIMIT 20000"),
        {"t": tenant, "m": measure, "s": subject, "f": at - timedelta(hours=hours), "at": at})]


def prune(conn: Connection, tenant: str) -> None:
    conn.execute(text(f"DELETE FROM guardian_measurements WHERE tenant_id=:t AND measured_at < now() - interval '{KEEP_DAYS} days'"),
                 {"t": tenant})


__all__ = ["history", "latest", "prune", "store"]
