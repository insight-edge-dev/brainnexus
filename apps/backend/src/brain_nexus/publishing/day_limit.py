"""How many pieces of a format may go out on one day of a channel (Mission 45, PROPOSED). The publish gate asks here.

The setting is in ``channel_format_settings`` (``publishing.format_settings``). A place is taken by a piece that went out, by a send
whose result is not known, and by a work order a person holds. Practice has its own places: it never uses up a real one.

The same place keeps the shortest gap between two posts of a channel, for posts of every format, and its quiet hours, in which nothing
is posted. Both are what a person saved in the content calendar; a calendar channel is found through the entries the pieces of this account were made for.

A way out that is registered as automatic needs all of this to be known (``unknown``): without a limit a person set, or without a look at
the audience that still counts, nothing goes out there by itself. A person can still release a piece by hand.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import Connection, text

from brain_nexus.core.contracts import PublishMode, PublishRequest
from brain_nexus.publishing import urgent

DAY_FULL = "DAILY_LIMIT_REACHED"
TOO_SOON = "SHORTEST_GAP_NOT_REACHED"
QUIET = "QUIET_HOURS"
NO_LIMIT = "LIMITS_UNKNOWN"
AUDIENCE = "AUDIENCE_UNKNOWN"
SENTENCE = {NO_LIMIT: "nobody has set how much may go out on this channel, so nothing goes out there by itself",
            AUDIENCE: "nobody has said lately that the audience of this channel is not tired of posts, so nothing goes out there by itself",
            DAY_FULL: "the day limit of this format on the channel is reached; it can go on another day",
            TOO_SOON: "the last post on this channel is too recent; the shortest gap set in the calendar is not over yet",
            urgent.FIRST: "an urgent post of this channel is approved and goes first; this one can go after it",
            QUIET: "the channel has its quiet hours now; it can go when they are over"}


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


def _own(req: PublishRequest) -> str:
    """The job a send belongs to: an upload of the application is written down before the gate decides, and never stands in its own way."""
    kind, _, ref = req.idempotency_key.partition(":")
    return ref.partition(":")[0] if kind == "pub" else ""


def _sent(conn: Connection, tenant: str, account: str, fmt: str, start: datetime, end: datetime, practice: bool, own: str = "") -> int:
    """Pieces of the format that went out, or may have gone out, in this time."""
    a = {"t": tenant, "a": account, "f": fmt, "s": start, "e": end, "p": practice, "own": own}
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
        " AND j.account_id=:a AND j.format=:f AND j.state <> 'PUBLISHED' AND m.state='PLACED' AND m.way='by_hand' AND m.updated_at >= :s AND m.updated_at < :e"),
        a).scalar_one() + conn.execute(text(  # Mission 47: the application is uploading it, or does not know yet what became of it
        "SELECT count(*) FROM application_uploads u JOIN publication_jobs j ON j.tenant_id=u.tenant_id AND j.job_id=u.job_id WHERE u.tenant_id=:t"
        " AND j.account_id=:a AND j.format=:f AND u.state='SENDING' AND u.job_id::text <> :own AND u.created_at >= :s AND u.created_at < :e"),
        a).scalar_one()


def _placed(conn: Connection, req: PublishRequest) -> bool:
    """This send was allowed before: it has its place already."""
    return conn.execute(text("SELECT 1 FROM publish_records WHERE tenant_id=:t AND idempotency_key=:k AND decision='ALLOW'"),
                        {"t": req.route.scope.tenant_id, "k": req.idempotency_key}).first() is not None


def posting_times(conn: Connection, tenant: str, brand: str, account: str, platform: str, approval: Any = None) -> dict[str, Any] | None:
    """What a person saved in the calendar for the channel this account posts to: the channel of this piece's own entry, else of the
    newest piece of the account that has one. ``None``: nothing is saved, so nothing is kept."""
    before = conn.execute(text("SELECT current_setting('app.brand_id', true)")).scalar() or ""
    conn.execute(text("SELECT set_config('app.brand_id', :b, true)"), {"b": brand})
    a = {"t": tenant, "b": brand, "a": account, "p": platform, "ap": str(approval) if approval else None}
    row = conn.execute(text(
        "SELECT c.* FROM channel_schedule_config c JOIN (SELECT CAST(:a AS text) AS channel_id, 0 AS far, now() AS at UNION ALL"
        " SELECT e.channel_id, CASE WHEN j.approval_id::text = :ap THEN 1 ELSE 2 END, j.created_at FROM publication_jobs j"
        " JOIN content_calendar_entries e ON e.tenant_id=j.tenant_id AND e.brand_id=j.brand_id AND e.platform=j.platform"
        " AND (e.approval_id=j.approval_id OR EXISTS (SELECT 1 FROM brain_executions x WHERE x.tenant_id=j.tenant_id AND x.brand_id=j.brand_id"
        " AND x.objective->>'kind'='production_run_b9c' AND x.result->'state'->>'approval_id'=j.approval_id::text"
        " AND x.result->'state'->'entry'->>'entry_id'=e.entry_id::text))"
        " WHERE j.tenant_id=:t AND j.brand_id=:b AND j.account_id=:a) k ON k.channel_id=c.channel_id"
        " WHERE c.tenant_id=:t AND c.brand_id=:b AND c.platform=:p ORDER BY k.far, k.at DESC LIMIT 1"), a).mappings().first()
    conn.execute(text("SELECT set_config('app.brand_id', :b, true)"), {"b": before})
    return dict(row) if row else None


def _last_out(conn: Connection, tenant: str, account: str, practice: bool, own: str = "") -> datetime | None:
    """When the newest piece of the account went out, or may have gone out."""
    a = {"t": tenant, "a": account, "p": practice, "own": own}
    held = ("SELECT max(r.created_at) FROM publication_jobs j JOIN publish_records r ON r.tenant_id=j.tenant_id AND r.idempotency_key=j.gate_key"
            " AND r.decision='ALLOW' WHERE j.tenant_id=:t AND j.account_id=:a AND j.state IN ('DELIVERING','RECONCILE_REQUIRED') AND j.synthetic"
            if practice else
            "SELECT max(at) FROM (SELECT m.updated_at AS at FROM manual_releases m JOIN publication_jobs j ON j.tenant_id=m.tenant_id AND j.job_id=m.job_id"
            " WHERE m.tenant_id=:t AND j.account_id=:a AND j.state <> 'PUBLISHED' AND m.state='PLACED' AND m.way='by_hand' UNION ALL SELECT u.created_at"
            " FROM application_uploads u WHERE u.tenant_id=:t AND u.account_id=:a AND u.state='SENDING' AND u.job_id::text <> :own) x")
    return conn.execute(text(f"SELECT greatest((SELECT max({WENT_OUT}) FROM publication_jobs j WHERE j.tenant_id=:t AND j.account_id=:a"
                             f" AND j.state='PUBLISHED' AND j.synthetic=:p), ({held}))"), a).scalar()


def too_soon(conn: Connection, req: PublishRequest) -> bool:
    """The shortest gap of the channel is not over. Asked under the same rules as the day limit."""
    s, r = req.route.scope, req.route
    got = posting_times(conn, s.tenant_id, s.brand_id or "", r.account_id, r.platform, req.approval_id)
    if got is None or not got["min_gap_minutes"]:
        return False
    conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('gap:' || :t || ':' || :a))"), {"t": s.tenant_id, "a": r.account_id})
    if _placed(conn, req):
        return False
    last = _last_out(conn, s.tenant_id, r.account_id, req.mode is PublishMode.sandbox, _own(req))
    now = conn.execute(text("SELECT clock_timestamp()")).scalar_one()
    return last is not None and now - last < timedelta(minutes=got["min_gap_minutes"])


def in_quiet(clock: str, start: str | None, end: str | None) -> bool:
    """Is this time of day (HH:MM) in the quiet hours? The first minute is, the last is not; they may go over midnight."""
    if not start or not end:
        return False
    return start <= clock < end if start < end else clock >= start or clock < end


def quiet(conn: Connection, req: PublishRequest) -> bool:
    """The channel has its quiet hours now, on its own clock."""
    s, r = req.route.scope, req.route
    got = posting_times(conn, s.tenant_id, s.brand_id or "", r.account_id, r.platform, req.approval_id)
    if got is None or not got.get("quiet_from") or _placed(conn, req):
        return False
    now = conn.execute(text("SELECT clock_timestamp()")).scalar_one().astimezone(zone_of(got["timezone"]))
    return in_quiet(now.strftime("%H:%M"), got["quiet_from"], got["quiet_to"])


def audience_until(conn: Connection, tenant: str, brand: str, account: str) -> dict[str, Any] | None:
    """The newest word of a person about the audience of this account, when another person approved it and it was not taken back."""
    before = conn.execute(text("SELECT current_setting('app.brand_id', true)")).scalar() or ""
    conn.execute(text("SELECT set_config('app.brand_id', :b, true)"), {"b": brand})
    r = conn.execute(text(
        "SELECT e.action, e.value, r.decision, CAST(e.value->>'until' AS date) >= current_date AS counts FROM registry_entries e LEFT JOIN"
        " registry_reviews r ON r.entry_id=e.entry_id WHERE e.tenant_id=:t AND e.brand_id=:b AND e.registry='audience' AND e.subject_key=:a AND"
        " NOT e.synthetic ORDER BY e.created_at DESC, e.entry_id DESC LIMIT 1"), {"t": tenant, "b": brand, "a": account}).mappings().first()
    conn.execute(text("SELECT set_config('app.brand_id', :b, true)"), {"b": before})
    return dict(r["value"]) if r and r["action"] == "RECORD" and r["decision"] == "APPROVED" and r["counts"] else None


def automatic_formats(conn: Connection, tenant: str, account: str) -> list[str]:
    """The formats of an account that are registered to go out by themselves."""
    return list(conn.execute(text("SELECT DISTINCT format FROM property_routes WHERE tenant_id=:t AND account_id=:a AND action='publish' AND"
                                  " mode='automatic' ORDER BY format"), {"t": tenant, "a": account}).scalars())


def missing(conn: Connection, tenant: str, brand: str, account: str, platform: str, fmt: str, approval: Any = None) -> list[str]:
    """What is not known about the limits of a channel: TIMES (gap and quiet hours), DAY (most on one day), AUDIENCE."""
    day = current(conn, tenant, brand, account).get((account, fmt))
    return [*(["TIMES"] if posting_times(conn, tenant, brand, account, platform, approval) is None else []),
            *(["DAY"] if day is None or day["per_day"] is None else []),
            *(["AUDIENCE"] if audience_until(conn, tenant, brand, account) is None else [])]


def unknown(conn: Connection, req: PublishRequest) -> str | None:
    """Why nothing goes out here by itself: asked for every send of the system itself on a way out registered as automatic."""
    s, r = req.route.scope, req.route
    if r.format not in automatic_formats(conn, s.tenant_id, r.account_id):
        return None  # not automatic: the registered way out itself says no
    gone = missing(conn, s.tenant_id, s.brand_id or "", r.account_id, r.platform, r.format, req.approval_id)
    return None if not gone else AUDIENCE if gone == ["AUDIENCE"] else NO_LIMIT


def behind(conn: Connection, req: PublishRequest) -> bool:
    """An urgent post of the channel goes first (C097). One that waits only for the end of the quiet hours or of the gap still counts."""
    s, r = req.route.scope, req.route
    if _placed(conn, req):
        return False
    got = posting_times(conn, s.tenant_id, s.brand_id or "", r.account_id, r.platform, req.approval_id)
    return urgent.first(conn, s.tenant_id, r.account_id, req.approval_id, req.mode is PublishMode.sandbox,
                        int((got or {}).get("min_gap_minutes") or 0), (QUIET, TOO_SOON))


def not_now(conn: Connection, req: PublishRequest) -> str | None:
    """Why this send has to wait, or ``None``. Always in this order, so that two sends never wait for each other."""
    if quiet(conn, req):
        return QUIET
    if behind(conn, req):
        return urgent.FIRST
    return DAY_FULL if day_full(conn, req) else TOO_SOON if too_soon(conn, req) else None


def day_full(conn: Connection, req: PublishRequest) -> bool:
    """Asked by the gate inside its own transaction. Two sends of one channel and format are decided one after the other."""
    s, r = req.route.scope, req.route
    got = current(conn, s.tenant_id, s.brand_id or "", r.account_id).get((r.account_id, r.format))
    if got is None or got["per_day"] is None:
        return False
    conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('day:' || :t || ':' || :a || ':' || :f))"),
                 {"t": s.tenant_id, "a": r.account_id, "f": r.format})
    if _placed(conn, req):
        return False
    zone = zone_of(conn.execute(text("SELECT timezone FROM social_accounts WHERE tenant_id=:t AND account_id=:a"),
                                {"t": s.tenant_id, "a": r.account_id}).scalar())
    start, end = bounds(conn.execute(text("SELECT clock_timestamp()")).scalar_one().astimezone(zone).date(), zone)
    return _sent(conn, s.tenant_id, r.account_id, r.format, start, end, req.mode is PublishMode.sandbox, _own(req)) >= got["per_day"]


def bounds(day: date, zone: ZoneInfo) -> tuple[datetime, datetime]:
    """The first instant of a day of the channel, and of the next one."""
    return tuple(datetime(d.year, d.month, d.day, tzinfo=zone).astimezone(timezone.utc) for d in (day, day + timedelta(days=1)))  # type: ignore[return-value]


__all__ = ["AUDIENCE", "DAY_FULL", "NO_LIMIT", "QUIET", "SENTENCE", "TOO_SOON", "WENT_OUT", "audience_until", "automatic_formats", "bounds", "current", "day_full", "in_quiet",
           "missing", "not_now", "posting_times", "quiet", "too_soon", "unknown", "zone_of"]
