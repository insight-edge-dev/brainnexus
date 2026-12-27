"""At which times of the day the readers of a channel come (Mission 45, PROPOSED; C040), and what a plan makes of it.

The only stored figures with a time of the day are the visits of approved journeys (view ``counted_visits``): a reader opened the link of a
published piece. Only what the website itself reported counts here, never practice and never a time a person typed in. The clock is the one
of the channel.

* Too few visits, days or pieces: the answer says what is missing and names no time.
* An hour stands out when clearly more readers came in it than in an average hour, on several days and not for one piece alone. Hours that
  follow each other are one time. If none stands out, that is the answer.
* The figures of the channel itself are used; if they are too few, those of all channels of the brand on the same platform, and it says so.
* Readers can only come when there is something to open. A time at which nothing was ever out cannot show, so this is a hint, not a proof.

``into_plans`` puts the times into a proposed plan. A time that a person saved for the channel is never replaced: among the saved ones those
at which readers come are taken first. Only where nobody saved any do the readers' times stand in for the usual ones. A person still
approves the plan.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from datetime import datetime, timedelta, timezone
from math import ceil
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.infra.db import Database
from brain_nexus.publishing.day_limit import in_quiet, zone_of

WINDOW_DAYS = 90
MIN_VISITS, MIN_DAYS, MIN_PIECES = 60, 14, 3  # provisional: people may set others
HOUR_VISITS, HOUR_DAYS, HOUR_PIECES, TIMES_THE_AVERAGE, ONE_PIECE = 10, 5, 2, 2, 0.75  # one piece alone never makes a time
MOST = 3

Visit = tuple[datetime, str]  # when the reader came, and the publication it came from


def _hm(hour: int) -> str:
    return f"{hour % 24:02d}:00"


def _windows(hours: list[int]) -> list[list[int]]:
    """Hours that follow each other are one time, also over midnight."""
    out: list[list[int]] = []
    for h in sorted(hours):
        if out and out[-1][-1] == h - 1:
            out[-1].append(h)
        else:
            out.append([h])
    if len(out) > 1 and out[0][0] == 0 and out[-1][-1] == 23:
        out[0] = out.pop() + out[0]
    return out


def look(visits: Iterable[Visit], zone_name: str) -> dict[str, Any]:
    """What these visits say about the times of a day. Pure: the same visits give the same answer."""
    zone = zone_of(zone_name)
    local = [(at.astimezone(zone), job) for at, job in visits]
    days, pieces = {at.date() for at, _ in local}, {job for _, job in local}
    got = {"visits": len(local), "days": len(days), "pieces": len(pieces), "times": []}
    missing = [f"{need} {what} (there {'is' if have == 1 else 'are'} {have})" for need, what, have in (
        (MIN_VISITS, "visits", len(local)), (MIN_DAYS, "days with visits", len(days)), (MIN_PIECES, "published pieces with visits", len(pieces)))
        if have < need]
    if missing:
        return {**got, "state": "too_few", "text": "Too few figures to say when readers come. It takes at least " + ", ".join(missing) + "."}
    by: dict[int, list[tuple[datetime, str]]] = {}
    for at, job in local:
        by.setdefault(at.hour, []).append((at, job))
    busy = [h for h, v in by.items() if len(v) >= max(HOUR_VISITS, TIMES_THE_AVERAGE * len(local) / 24)
            and len({at.date() for at, _ in v}) >= HOUR_DAYS and len(of := Counter(job for _, job in v)) >= HOUR_PIECES
            and max(of.values()) <= ONE_PIECE * len(v)]
    times = [{"start": _hm(w[0]), "end": _hm(w[-1] + 1), "visits": sum(len(by[h]) for h in w), "hours": len(w)} for w in _windows(busy)]
    best = sorted(sorted(times, key=lambda x: (-x["visits"], x["start"]))[:MOST], key=lambda x: x["start"])
    if not best:
        return {**got, "state": "none", "text": f"Readers came at all hours: in {len(local)} visits no time of the day stands out."}
    said = ", ".join(f"{t['start']} to {t['end']} ({t['visits']})" for t in best)
    return {**got, "state": "known", "times": best,
            "text": f"Most readers came at these times: {said}, of {len(local)} visits on {len(days)} days. A time at which nothing was out cannot show here."}


def _visits(conn: Connection, tenant: str, brand: str, since: datetime) -> list[dict[str, Any]]:
    """The first click of each visit, with the platform and the calendar channel of the piece it came from."""
    rows = [dict(r) for r in conn.execute(text(
        "SELECT min(e.occurred_at) AS at, e.job_id::text AS job, j.platform, j.account_id FROM counted_visits e JOIN publication_jobs j ON"
        " j.tenant_id=e.tenant_id AND j.job_id=e.job_id WHERE e.tenant_id=:t AND e.brand_id=:b AND e.kind='click' AND e.recorded_via='callback'"
        " AND NOT e.synthetic AND e.occurred_at >= :s GROUP BY e.visit, e.job_id, j.platform, j.account_id"),
        {"t": tenant, "b": brand, "s": since}).mappings()]
    jobs = sorted({r["job"] for r in rows})
    channel = {r.job: r.channel_id for r in conn.execute(text(
        "SELECT DISTINCT ON (j.job_id) j.job_id::text AS job, e.channel_id FROM publication_jobs j JOIN content_calendar_entries e ON"
        " e.tenant_id=j.tenant_id AND e.brand_id=j.brand_id AND e.platform=j.platform AND (e.approval_id=j.approval_id OR EXISTS (SELECT 1 FROM"
        " brain_executions x WHERE x.tenant_id=j.tenant_id AND x.brand_id=j.brand_id AND x.objective->>'kind'='production_run_b9c' AND"
        " x.result->'state'->>'approval_id'=j.approval_id::text AND x.result->'state'->'entry'->>'entry_id'=e.entry_id::text)) WHERE"
        " j.tenant_id=:t AND j.brand_id=:b AND j.job_id = ANY(CAST(:j AS uuid[])) ORDER BY j.job_id, e.created_at DESC"),
        {"t": tenant, "b": brand, "j": jobs})} if jobs else {}
    return [{**r, "channel_id": channel.get(r["job"], r["account_id"])} for r in rows]


def slots_for(config: dict[str, Any], found: dict[str, Any]) -> tuple[list[str], str]:
    """The posting times a plan uses for this channel, and why."""
    saved, own = list(config["slots"]), config["source"] == "configured"
    if found["state"] != "known":
        return saved, ("The times saved for this channel are used. " if own else "Nobody has saved times for this channel, so the usual ones are used. ") + found["text"]
    a_day = max(1, ceil(config["posts_per_week"] / 7))

    def hours(t: dict[str, Any]) -> list[str]:
        return [_hm(int(t["start"][:2]) + i) for i in range(t["hours"])]

    if own:
        busy = {h[:2] for t in found["times"] for h in hours(t)}
        first = [s for s in saved if s[:2] in busy]
        if not first:
            return saved, "The times saved for this channel are used; none of them is a time at which most readers come. " + found["text"]
        rest = [s for s in saved if s not in first]
        return sorted((first + rest)[:max(a_day, len(first))]), "Of the times saved for this channel those are used at which readers come. " + found["text"]
    free = [next((h for h in hours(t) if not in_quiet(h, config["quiet_from"], config["quiet_to"])), None) for t in found["times"]]
    times = [h for h in free if h]
    if not times:
        return saved, "Readers come in the quiet hours of the channel, so the usual times are used. " + found["text"]
    more = [s for s in saved if s[:2] not in {h[:2] for h in times}]
    return sorted((times + more)[:max(a_day, len(times))]), "Nobody has saved times for this channel; the plan uses those at which readers come. " + found["text"]


def of_channels(db: Database, tenant: str, brand: str, configs: list[dict[str, Any]], now: datetime | None = None) -> list[dict[str, Any]]:
    """One answer per channel of the calendar, in the order of ``configs``."""
    since = (now or datetime.now(timezone.utc)) - timedelta(days=WINDOW_DAYS)
    with db.scoped(tenant, brand) as conn:
        rows = _visits(conn, tenant, brand, since)
    out = []
    for c in configs:
        here = look(((r["at"], r["job"]) for r in rows if r["channel_id"] == c["channel_id"]), c["timezone"])
        basis = "channel"
        if here["state"] == "too_few":
            wide = look(((r["at"], r["job"]) for r in rows if r["platform"] == c["platform"]), c["timezone"])
            if wide["state"] != "too_few" or wide["visits"] > here["visits"]:
                here, basis = {**wide, "text": wide["text"] + " This is counted over all channels of the brand on this platform."}, "platform"
        slots, why = slots_for(c, here)
        out.append({"channel_id": c["channel_id"], "platform": c["platform"], "timezone": c["timezone"], "basis": basis, "since_days": WINDOW_DAYS,
                    **here, "plan_slots": slots, "plan_text": why})
    return out


def into_plans(db: Database, tenant: str, brand: str, configs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{**c, "slots": t["plan_slots"], "times_text": t["plan_text"]} for c, t in zip(configs, of_channels(db, tenant, brand, configs), strict=True)]


__all__ = ["MIN_DAYS", "MIN_PIECES", "MIN_VISITS", "WINDOW_DAYS", "into_plans", "look", "of_channels", "slots_for"]
