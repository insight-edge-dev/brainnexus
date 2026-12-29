"""An ordinary piece that goes out without a person deciding about it (Mission 47, PROPOSED ADR-0083). Closed until part 4 of the amendment is in force.

The specification asks for one approval per piece. While part 4 of the amendment of the specification is in force (``routine_verdict.accepted``), a
standing authorization of a named person takes the place of that approval, for ordinary pieces only. ``consider`` writes down why nobody was asked:
the authorization, the policy of the channel, the passing AI verdict on exactly this version and the accepted decision. ``covered`` is asked by
everything that asks for the approval: the publish gate, the engine, the media status and the release. It says yes only while all of that still holds,
for exactly this file and channel. The approval itself stays PENDING: nobody is recorded as an approver, and a person can still reject the piece, which
ends it at once.

``plan_due`` (publisher worker) plans such pieces at the time of their calendar entry, inside the hours of the policy. ``waiting`` lists the
ones for WhatsApp that a person can take over and post. Without the acceptance neither touches a piece nobody approved.

A piece a person approved for publication is planned as well, with or without the acceptance (Mission 48, PROPOSED ADR-0088): the decision about it
is made, and only the typing of its job is left. Planning sends nothing. The job then waits for what every upload needs: its own review and GO,
or the acceptance together with a passing AI verdict (``live_upload.LiveUploads._permission``).
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from datetime import date, datetime, time, timedelta
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.publishing import day_limit, policy, routine_verdict
from brain_nexus.publishing.routes import ROUTES

PART = 4
AHEAD, SOON, NEWEST_DAYS = timedelta(hours=60), timedelta(minutes=5), 60
# A release can be asked for only before the planned time, and three people act one after another: the time of the calendar stays while it leaves them
# ``ENOUGH``; else they get a day (``TURN``), so that nobody has to choose a new time for a piece that was approved late.
ENOUGH, TURN = timedelta(hours=2), timedelta(hours=24)
NONE = "NOTHING_ALLOWED"
SENTENCE = {NONE: "No standing permission covers this piece on this channel.",
            "PERSON_DECIDES": "A person has to approve this piece. That falls away only after the change of the specification is accepted."}
_LOG = logging.getLogger(__name__)


def covered(conn: Connection, approval_id: Any, asset_sha256: str | None, account_id: str | None = None) -> bool:
    """Does an authorization take the place of the approval of exactly this version, on this channel, now? ``conn`` is scoped to the client."""
    if approval_id is None or asset_sha256 is None:
        return False
    r = conn.execute(text(
        "SELECT 1 FROM routine_approvals r JOIN approvals a ON a.approval_id=r.approval_id AND a.tenant_id=r.tenant_id AND a.asset_sha256=r.asset_sha256"
        " JOIN upload_authorizations g ON g.authorization_id=r.authorization_id WHERE r.approval_id=CAST(:a AS uuid) AND r.asset_sha256=:h AND"
        " (CAST(:c AS text) IS NULL OR r.account_id=:c) AND a.decision='PENDING' AND a.risk_class='standard' AND a.level NOT LIKE 'L4%'"
        " AND (a.expires_at IS NULL OR a.expires_at > now()) AND (g.expires_at IS NULL OR g.expires_at > clock_timestamp()) AND NOT EXISTS (SELECT 1"
        " FROM upload_authorization_ends e WHERE e.authorization_id=g.authorization_id) LIMIT 1"),
        {"a": str(approval_id), "h": asset_sha256, "c": account_id}).first()
    return r is not None and routine_verdict.accepted(conn, PART) is not None


def pieces(conn: Connection, g: Mapping[str, Any], *, limit: int = 50, open_jobs: bool = False, approved_only: bool = False) -> list[dict[str, Any]]:
    """Ordinary pieces of this brand and property, whose calendar entry names this platform, still open or approved, that have no job on this channel yet.
    ``open_jobs``: also those whose job was never handed over (``open_job``). ``approved_only``: without the ones nobody decided about."""
    return [dict(r) for r in conn.execute(text(
        "SELECT * FROM (SELECT DISTINCT ON (a.approval_id) a.approval_id, a.asset_sha256, a.subject_ref, a.decision, a.created_at, c.planned_date, c.slot_local, c.timezone, (SELECT j.job_id::text FROM"
        " publication_jobs j WHERE j.tenant_id=a.tenant_id AND j.account_id=:acc AND j.approval_id=a.approval_id AND j.state IN ('PENDING', 'HELD') AND j.attempts=0"
        " ORDER BY j.created_at DESC LIMIT 1) AS open_job"
        " FROM approvals a JOIN brain_executions x ON x.tenant_id=a.tenant_id AND x.brand_id=a.brand_id AND x.objective->>'kind'='production_run_b9c'"
        " AND x.result->'state'->>'approval_id'=a.approval_id::text JOIN content_calendar_entries c ON c.tenant_id=a.tenant_id AND c.platform=:pl AND"
        " c.entry_id::text = x.result->'state'->'entry'->>'entry_id' LEFT JOIN automation_runs ar ON ar.tenant_id=a.tenant_id AND"
        " x.idempotency_key = :pre || ar.run_id::text WHERE a.tenant_id=:t AND a.brand_id=:b AND a.property_id=:p AND a.risk_class='standard' AND"
        " a.level NOT LIKE 'L4%' AND a.decision IN ('PENDING', 'GO') AND (NOT :only OR a.decision='GO') AND a.created_at > now() - make_interval(days => :days) AND"
        " (CAST(:au AS uuid) IS NULL OR ar.automation_id=:au) AND NOT EXISTS (SELECT 1 FROM publication_jobs j"
        " WHERE j.tenant_id=a.tenant_id AND j.account_id=:acc AND (j.approval_id=a.approval_id OR j.asset_sha256=a.asset_sha256) AND NOT"
        " (:open AND j.state IN ('PENDING', 'HELD') AND j.attempts=0))"
        " ORDER BY a.approval_id, x.created_at DESC) y ORDER BY y.planned_date NULLS LAST, y.created_at LIMIT :n"),
        {"pre": _prefix(), "t": g["tenant_id"], "b": g["brand_id"], "p": g["property_id"], "pl": g["platform"], "au": g["automation_id"], "acc": g["account_id"],
         "days": NEWEST_DAYS, "n": limit, "open": open_jobs, "only": approved_only}).mappings()]


def _prefix() -> str:
    from brain_nexus.core.content_items import AUTOMATION_PREFIX

    return AUTOMATION_PREFIX


def basis(conn: Connection, live: Any, g: Mapping[str, Any], piece: Mapping[str, Any], now: datetime) -> tuple[Any, Any, Any] | str:
    """(acceptance, policy, verdict) this piece rests on, or the code of what is missing. An approved piece needs no acceptance."""
    a = routine_verdict.accepted(conn, PART)
    if a is None and piece["decision"] != "GO":
        return "PERSON_DECIDES"
    p = policy.newest(conn, g["tenant_id"], g["account_id"])
    if p is None or p["state"] != "active":
        return policy.MISSING if p is None else "CHANNEL_PAUSED"
    v = live.routine(conn, tenant_id=g["tenant_id"], brand_id=g["brand_id"], property_id=g["property_id"], approval_id=piece["approval_id"],
                     asset_sha256=piece["asset_sha256"], content_sha256=None, platform=g["platform"], fmt=g["format"], category_id=g["category_id"], now=now)
    if not routine_verdict.passes(v, piece["asset_sha256"], now):
        return routine_verdict.missing(v)
    return a, p, v


def consider(conn: Connection, live: Any, g: Mapping[str, Any], piece: Mapping[str, Any], now: datetime) -> str | None:
    """Write down why nobody is asked about this open piece. ``None``: it is written, or a person approved it; else the code of what is missing."""
    got = basis(conn, live, g, piece, now)
    if isinstance(got, str):
        return got
    if piece["decision"] == "GO":
        return None
    a, p, v = got
    conn.execute(text(
        "INSERT INTO routine_approvals (tenant_id, brand_id, account_id, approval_id, asset_sha256, authorization_id, policy_id, verdict_ref, amendment_seq,"
        " amendment_sha256) VALUES (:t, :b, :acc, :a, :h, :g, :p, :v, :s, :d) ON CONFLICT DO NOTHING"),
        {"t": g["tenant_id"], "b": g["brand_id"], "acc": g["account_id"], "a": piece["approval_id"], "h": piece["asset_sha256"], "g": g["authorization_id"],
         "p": p["policy_id"], "v": v.verdict_id, "s": a.decision_seq, "d": a.decision_sha256})
    return None


def when(conn: Connection, g: Mapping[str, Any], piece: Mapping[str, Any], p: Mapping[str, Any], now: datetime, *, by_people: bool = False) -> datetime:
    """The time of its calendar entry, else the next hour the policy names, on a day on which the authorization still has room.
    ``by_people``: this piece still needs its own request, review and GO."""
    zone = day_limit.zone_of(conn.execute(text("SELECT timezone FROM social_accounts WHERE tenant_id=:t AND account_id=:a"),
                                          {"t": g["tenant_id"], "a": g["account_id"]}).scalar())
    at, said = now + SOON, None
    if isinstance(piece["planned_date"], date):
        said = datetime.combine(piece["planned_date"], time.fromisoformat(piece["slot_local"]), day_limit.zone_of(piece["timezone"]))
        at = max(at, said)
    if by_people and (said is None or said < now + ENOUGH):
        at = now + TURN
    taken = dict(conn.execute(text("SELECT (not_before AT TIME ZONE :z)::date, count(*) FROM publication_jobs WHERE tenant_id=:t AND account_id=:a AND format=:f"
                                   " AND state NOT IN ('CANCELLED', 'FAILED_TERMINAL') AND not_before >= now() - interval '1 day' GROUP BY 1"),
                              {"z": zone.key, "t": g["tenant_id"], "a": g["account_id"], "f": g["format"]}).all())
    while True:
        at = policy.next_time(p, at, zone)
        local = at.astimezone(zone)
        if taken.get(local.date(), 0) < g["per_day"]:
            return at
        at = datetime.combine(local.date() + timedelta(days=1), time(0), zone)


def in_force(conn: Connection, tenant: str, account: str) -> bool:
    """Did a person give a standing permission on this channel that still counts?"""
    return conn.execute(text(
        "SELECT 1 FROM upload_authorizations g WHERE g.tenant_id=:t AND g.account_id=:a AND (g.expires_at IS NULL OR g.expires_at > clock_timestamp())"
        " AND NOT EXISTS (SELECT 1 FROM upload_authorization_ends e WHERE e.authorization_id=g.authorization_id) LIMIT 1"),
        {"t": tenant, "a": account}).first() is not None


def _plan_one(services: Any, g: Mapping[str, Any], piece: Mapping[str, Any]) -> str:
    from brain_nexus.publishing import notices
    from brain_nexus.publishing.engine.service import EngineError
    from brain_nexus.workflows.publication import machine_principal

    engine, live = services.engine, services.live
    with engine.db.scoped(g["tenant_id"], g["brand_id"]) as conn:
        if piece["decision"] != "GO" and (no := consider(conn, live, g, piece, live.clock())):
            return no
        by_people = routine_verdict.accepted(conn, PART) is None  # then nothing is sent on the permission alone
        at = when(conn, g, piece, policy.newest(conn, g["tenant_id"], g["account_id"]) or {}, live.clock(), by_people=by_people)
    if at > live.clock() + AHEAD:
        return "LATER"
    try:
        _made, job = ROUTES[g["platform"]].plan(engine, machine_principal(g["tenant_id"], g["brand_id"]), approval_id=str(piece["approval_id"]), g=g, at=at,
                                   key=f"routine:{g['authorization_id']}:{piece['approval_id']}:{piece['asset_sha256'][:16]}")
        with engine.db.scoped(g["tenant_id"], g["brand_id"]) as conn:
            if by_people:  # somebody has to ask for the release
                notices.planned(conn, engine._job(conn, g["tenant_id"], str(job["job_id"])))
        return "PLANNED"
    except EngineError as e:
        if piece["decision"] == "GO":  # somebody approved it and waits for it
            with engine.db.scoped(g["tenant_id"], g["brand_id"]) as conn:
                notices.not_planned(conn, g["tenant_id"], piece["approval_id"], g["platform"], e.message)
        return e.code


def plan_due(services: Any) -> dict[str, int]:
    """One pass over every authorization in force on a platform this program sends to. Returns how many pieces ended how."""
    live, out = services.live, {}
    if live is None or not live.sends_any():
        return out
    with services.engine.db.engine.begin() as conn:
        found = conn.execute(text("SELECT * FROM standing_authorizations_open(500)")).all()
    for tenant, brand, gid in found:
        try:
            with services.engine.db.scoped(tenant, brand) as conn:
                free = routine_verdict.accepted(conn, PART) is not None
                g = dict(conn.execute(text("SELECT * FROM upload_authorizations WHERE authorization_id=:g"), {"g": gid}).mappings().one())
                if not live.sends(g["platform"]) or (p := policy.newest(conn, tenant, g["account_id"])) is None or p["state"] != "active":
                    continue
                todo = pieces(conn, g, approved_only=not free)
            for x in todo:
                code = _plan_one(services, g, x)
                out[code] = out.get(code, 0) + 1
        except Exception as e:  # noqa: BLE001 - one client's piece never stops the others
            _LOG.warning("routine planning", extra={"event": "routine_planning", "code": type(e).__name__})
            out["ERROR"] = out.get("ERROR", 0) + 1
    return out


def subject(piece: Mapping[str, Any]) -> str:
    """The title of the piece for a list."""
    return str(piece["subject_ref"] or "").split(":", 2)[-1].strip() or "Piece without a title"


__all__ = ["NONE", "PART", "SENTENCE", "basis", "consider", "covered", "in_force", "pieces", "plan_due", "subject", "when"]
