"""How many pieces of a format may go out on one day of a channel (Mission 45, PROPOSED). The publish gate asks here.

The setting is in ``channel_format_settings`` (``publishing.format_settings``). A place is taken by a piece that went out, by a send
whose result is not known, and by a work order a person holds. Practice has its own places: it never uses up a real one.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import Connection, text

from brain_nexus.core.contracts import PublishMode, PublishRequest

DAY_FULL = "DAILY_LIMIT_REACHED"


def zone_of(name: str | None) -> ZoneInfo:
    try:
        return ZoneInfo(name or "UTC")
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


def current(conn: Connection, tenant: str, brand: str, account: str | None = None) -> dict[tuple[str, str], dict[str, Any]]:
    """The newest setting of every channel and format of a brand: {(account, format): row}."""
    before = conn.execute(text("SELECT current_setting('app.brand_id', true)")).scalar() or ""
    conn.execute(text("SELECT set_config('app.brand_id', :b, true)"), {"b": brand})
    rows = conn.execute(text(
        "SELECT DISTINCT ON (account_id, format) account_id, format, version, level, weekly_target, per_day, reason, changed_by,"
        " created_at FROM channel_format_settings WHERE tenant_id=:t AND brand_id=:b AND (CAST(:a AS text) IS NULL OR account_id=:a)"
        " ORDER BY account_id, format, version DESC"), {"t": tenant, "b": brand, "a": account}).mappings().all()
    conn.execute(text("SELECT set_config('app.brand_id', :b, true)"), {"b": before})
    return {(r["account_id"], r["format"]): dict(r) for r in rows}


# when a published piece went out: the time a person saw it, else the time of its receipt here
WENT_OUT = ("CASE WHEN j.receipt ? 'release_id' AND j.receipt ? 'observed_at' THEN CAST(j.receipt->>'observed_at' AS timestamptz)"
             " ELSE (SELECT min(e.created_at) FROM publication_job_events e WHERE e.tenant_id=j.tenant_id AND e.job_id=j.job_id AND"
             " e.state='PUBLISHED') END")


def _sent(conn: Connection, tenant: str, account: str, fmt: str, start: datetime, end: datetime, practice: bool) -> int:
    """Pieces of the format that went out, or may have gone out, in this time."""
    a = {"t": tenant, "a": account, "f": fmt, "s": start, "e": end, "p": practice}
    done = conn.execute(text(
        f"SELECT count(*) FROM (SELECT {WENT_OUT} AS at FROM publication_jobs j WHERE j.tenant_id=:t AND j.account_id=:a AND j.format=:f"
        " AND j.state='PUBLISHED' AND j.synthetic=:p) x WHERE x.at >= :s AND x.at < :e"), a).scalar_one()
    if practice:  # reserved by the gate and not settled yet, or never answered
        return done + conn.execute(text(
            "SELECT count(*) FROM publication_jobs j JOIN publish_records r ON r.tenant_id=j.tenant_id AND r.idempotency_key=j.gate_key AND"
            " r.decision='ALLOW' WHERE j.tenant_id=:t AND j.account_id=:a AND j.format=:f AND j.state IN ('DELIVERING','RECONCILE_REQUIRED')"
            " AND r.created_at >= :s AND r.created_at < :e"), a).scalar_one()
    return done + conn.execute(text(  # a person holds the work order and may have posted it already
        "SELECT count(*) FROM manual_releases m JOIN publication_jobs j ON j.tenant_id=m.tenant_id AND j.job_id=m.job_id WHERE m.tenant_id=:t"
        " AND j.account_id=:a AND j.format=:f AND j.state <> 'PUBLISHED' AND m.state='PLACED' AND m.updated_at >= :s AND m.updated_at < :e"),
        a).scalar_one()


def day_full(conn: Connection, req: PublishRequest) -> bool:
    """Asked by the gate inside its own transaction. Two sends of one channel and format are decided one after the other."""
    s, r = req.route.scope, req.route
    got = current(conn, s.tenant_id, s.brand_id or "", r.account_id).get((r.account_id, r.format))
    if got is None or got["per_day"] is None:
        return False
    conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('day:' || :t || ':' || :a || ':' || :f))"),
                 {"t": s.tenant_id, "a": r.account_id, "f": r.format})
    if conn.execute(text("SELECT 1 FROM publish_records WHERE tenant_id=:t AND idempotency_key=:k AND decision='ALLOW'"),
                    {"t": s.tenant_id, "k": req.idempotency_key}).first():
        return False  # it has its place already
    zone = zone_of(conn.execute(text("SELECT timezone FROM social_accounts WHERE tenant_id=:t AND account_id=:a"),
                                {"t": s.tenant_id, "a": r.account_id}).scalar())
    start, end = bounds(conn.execute(text("SELECT clock_timestamp()")).scalar_one().astimezone(zone).date(), zone)
    return _sent(conn, s.tenant_id, r.account_id, r.format, start, end, req.mode is PublishMode.sandbox) >= got["per_day"]


def bounds(day: date, zone: ZoneInfo) -> tuple[datetime, datetime]:
    """The first instant of a day of the channel, and of the next one."""
    return tuple(datetime(d.year, d.month, d.day, tzinfo=zone).astimezone(timezone.utc) for d in (day, day + timedelta(days=1)))  # type: ignore[return-value]


__all__ = ["DAY_FULL", "WENT_OUT", "bounds", "current", "day_full", "zone_of"]
