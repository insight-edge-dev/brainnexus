"""The daily look for unusual figures (Mission 45, QA501-Q09-04). Once a day, for the day that has just ended (UTC): how many
runs, stopped runs, orders to providers, dollars, posts and refused requests did each client have, and is one of them far from
that client's own last four weeks?

The rule is one a person can check: unusual is a figure above every one of the days before it, at least three times the usual
one and clearly more; or nothing at all where nearly every day had something. "Usual" is the middle value of the days before.
Everything is counted from the records themselves, so a day on which the checks did not run is looked at later. A client with
less than two weeks of days is "not judged", which is said and is not "fine". An unusual figure is a question, not a fault.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from statistics import median
from typing import Any

from sqlalchemy import text

from brain_nexus.core.clients import operator_tenant
from brain_nexus.core.guardian import alerts as AL
from brain_nexus.core.guardian import measure as ME

SOURCE, LOOK, PREFIX = "unusual", "unusual_look", "day_"
BEFORE, ENOUGH, CATCH_UP = 28, 14, 7  # days
_DAY = "(({c} AT TIME ZONE 'UTC')::date)"
_COUNT = "SELECT " + _DAY + " AS d, count(*)::float AS n FROM {t} WHERE tenant_id = :t AND {w} AND {c} >= :f AND {c} < :u GROUP BY 1"


def _count(table: str, where: str = "true", column: str = "created_at") -> str:
    return _COUNT.format(t=table, w=where, c=column)


# name: (what it is, unit, the least difference worth a question, the days with their figures)
FIGURES: dict[str, tuple[str, str, float, str]] = {
    "runs": ("runs", "runs", 5, _count("automation_runs")),
    "stopped": ("runs that failed", "runs", 3, _count("automation_runs", "status = 'failed'")),
    "orders": ("orders to providers", "orders", 10, _count("provider_requests", "NOT synthetic")),
    # this provider counts in credits, not in dollars
    "spent": ("dollars for orders", "dollars", 1, _count("provider_requests", "NOT synthetic AND provider_id <> 'elevenlabs'")
              .replace("count(*)::float", "coalesce(sum(cost_microcredits), 0)::float / 1000000")),
    "posts": ("posts", "posts", 3, _count("publication_jobs", "NOT synthetic AND receipt IS NOT NULL"))}
REFUSED = ("SELECT " + _DAY.format(c="quarter") + " AS d, sum(refused)::float AS n FROM access_refusals WHERE tenant_id = :op AND"
           " (aimed_client = :t OR person_tenant = :t) AND quarter >= :f AND quarter < :u GROUP BY 1")
NAMES = {**{k: v[:3] for k, v in FIGURES.items()}, "refused": ("refused requests", "requests", 10)}


def judge(before: list[float], value: float, least: float) -> tuple[str, float | None]:
    """Pure. ("unknown" | "ok" | "high" | "low", the usual figure)."""
    if len(before) < ENOUGH:
        return "unknown", None
    usual = float(median(before))
    if value > max(before) and value >= 3 * usual and value - usual >= least:
        return "high", usual
    if value == 0 and usual >= least and sum(1 for x in before if x == 0) <= len(before) * 0.1:
        return "low", usual
    return "ok", usual


def _start(d: date) -> datetime:
    return datetime(d.year, d.month, d.day, tzinfo=timezone.utc)


def figures(db: Any, tenant: str, day: date) -> dict[str, tuple[list[float], float]]:
    """For each figure the days before (only those on which the client existed) and the day itself."""
    op, a = operator_tenant(), {"t": tenant, "f": _start(day - timedelta(days=BEFORE)), "u": _start(day + timedelta(days=1))}
    with db.scoped(tenant) as conn:
        since = conn.execute(text("SELECT (created_at AT TIME ZONE 'UTC')::date FROM tenants WHERE tenant_id = :t"), {"t": tenant}).scalar()
        rows = {k: {r.d: float(r.n) for r in conn.execute(text(v[3]), a)} for k, v in FIGURES.items()}
    with db.scoped(op) as conn:
        rows["refused"] = {r.d: float(r.n) for r in conn.execute(text(REFUSED), {**a, "op": op})}
    days = [day - timedelta(days=n) for n in range(BEFORE, 0, -1)]
    days = [d for d in days if since is not None and d > since]  # the first day was not a whole one
    return {k: ([v.get(d, 0.0) for d in days], v.get(day, 0.0)) for k, v in rows.items()}


def _said(v: float) -> str:
    return f"{v:,.2f}".rstrip("0").rstrip(".") if v % 1 else f"{v:,.0f}"


def look(db: Any, tenants: list[str], day: date) -> tuple[list[AL.Finding], int, int]:
    """One day: every figure is kept, the unusual ones are named. (found, judged, not judged)."""
    op, when = operator_tenant(), f"{day.day} {day:%B}"
    found, judged, new = [], 0, 0
    for t in tenants:
        got = figures(db, t, day)
        with db.scoped(op) as conn:
            for k, (before, value) in got.items():
                what, unit, least = NAMES[k]
                result, usual = judge(before, value, least)
                judged, new = judged + (result != "unknown"), new + (result == "unknown")
                ME.store(conn, op, PREFIX + k, t, value, unit, {"high": "warning", "low": "warning"}.get(result, result), "records of the application",
                         day=day.isoformat(), usual=usual, highest=max(before) if before else None, days_before=len(before), result=result)
                if result in ("high", "low"):
                    found.append(AL.Finding(
                        SOURCE, "unusual.figure", f"unusual:{t}:{k}", "warning", f"Unusual on {when}: {what} of {t}",
                        f"{_said(value)} on this day, {_said(usual or 0)} is usual; the {len(before)} days before had {_said(min(before))} to {_said(max(before))}.",
                        "Look whether somebody planned this. If not, stop what causes it." if result == "high" else
                        "Look whether something stands still that should run.", f"/clients/{t}", "client", t))
    return found, judged, new


def check(db: Any, tenants: list[str], now: datetime | None = None) -> int:
    """The look itself happens once a day; every pass says when the last one was."""
    at, op = now or datetime.now(timezone.utc), operator_tenant()
    yesterday = at.astimezone(timezone.utc).date() - timedelta(days=1)
    with db.scoped(op) as conn:
        last = next(iter(ME.latest(conn, op, [LOOK], fresh_s=1e9, now=at)), None)
    detail = (last or {}).get("detail") or {}
    seen = date.fromisoformat(detail["day"]) if detail.get("day") else None
    if last is not None and seen is not None and seen >= yesterday:
        with db.scoped(op) as conn:
            ME.store(conn, op, LOOK, "all", last["value"], "figures", "warning" if last["value"] else "ok", "daily look at the figures", at, **detail)
        return int(last["value"] or 0)
    first = yesterday if seen is None else max(seen + timedelta(days=1), yesterday - timedelta(days=CATCH_UP - 1))
    skipped = 0 if seen is None else (first - seen).days - 1
    found: dict[str, AL.Finding] = {}
    judged = new = 0
    for n in range((yesterday - first).days + 1):
        f, judged, new = look(db, tenants, first + timedelta(days=n))
        found |= {x.fingerprint: x for x in f}  # a day that was caught up may have been unusual as well
    words = f"{yesterday.day} {yesterday:%B}: {len(found) or 'none'} of {judged} figures unusual."
    words += f" {new} not judged: these clients have less than {ENOUGH} days." if new else ""
    words += f" {skipped} earlier day(s) were not looked at." if skipped else ""
    with db.scoped(op) as conn:
        ME.store(conn, op, LOOK, "all", float(len(found)), "figures", "warning" if found else "ok", "daily look at the figures", at,
                 day=yesterday.isoformat(), judged=judged, not_judged=new, skipped=skipped, text=words)
        AL.settle(conn, op, SOURCE, found.values(), how="the next day was a usual one")
    return len(found)


__all__ = ["CATCH_UP", "FIGURES", "LOOK", "PREFIX", "check", "figures", "judge", "look"]
