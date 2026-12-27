"""An estimate of the next four weeks from the results that were counted (Mission 45, C124; the numbers below are PROPOSED).

It is made only from own counted results, for each kind of figure by itself (reported, recorded by hand, practice), and it is never one of them:
it always comes with its period, its range and the assumption it rests on. Below the minimum it says "too few", without a number.

The rule: the last eight full weeks, one number of results for each. The next four weeks are expected to bring four times their average. The range
is where nine of ten such periods would fall if the weeks go on to differ as much as these eight did. It says nothing about why, or which piece.

What came is compared later without storing the estimate: events are never changed, so the same rule is applied to what was stored four weeks ago.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from datetime import datetime, time, timedelta, timezone
from statistics import fmean, variance
from typing import Any

from sqlalchemy import Connection, text

WEEKS, AHEAD = 8, 4
FEWEST = 10  # results in the eight weeks
IN_WEEKS = 4  # of the eight weeks that had one: a single busy week is no basis
NINE_OF_TEN = 1.895  # two-sided, for a spread that was itself measured on eight weeks
HOWS = ("reported", "by_hand", "practice")
ASSUMPTION = "The next four weeks go like the last eight: about as many new pieces, the same pages and the same way of counting."


def rule(weeks: Iterable[int], measured_all: bool) -> dict[str, Any]:
    """``weeks``: the results of each of the eight weeks, oldest first."""
    xs = list(weeks)
    base = {"results": sum(xs), "value": None, "low": None, "high": None}
    if not measured_all:
        return {**base, "state": "too_short"}
    if sum(xs) < FEWEST or sum(1 for x in xs if x) < IN_WEEKS:
        return {**base, "state": "too_few"}
    mean = fmean(xs)
    spread = NINE_OF_TEN * math.sqrt(max(variance(xs), mean) * AHEAD * (1 + AHEAD / WEEKS))  # never narrower than chance alone
    return {**base, "state": "estimated", "value": round(AHEAD * mean), "low": max(0, math.floor(AHEAD * mean - spread)), "high": math.ceil(AHEAD * mean + spread)}


def _counted(conn: Connection, tenant: str, brand: str, start: datetime, end: datetime, known: datetime) -> dict[str, dict[int, int]]:
    """Results of [start, end) by kind of figure and week, as they were stored at ``known``: a taking-back that came later is not in it yet."""
    out: dict[str, dict[int, int]] = {}
    for how, week, n in conn.execute(text(
            "SELECT CASE WHEN e.synthetic THEN 'practice' WHEN e.recorded_via='person' THEN 'by_hand' ELSE 'reported' END,"
            " floor(extract(epoch FROM e.occurred_at - :s) / 604800)::int, count(*) FROM counted_visits e WHERE e.tenant_id=:t AND e.brand_id=:b AND"
            " e.kind='conversion' AND e.occurred_at >= :s AND e.occurred_at < :e AND e.created_at <= :k AND NOT EXISTS (SELECT 1 FROM counted_visits r"
            " WHERE r.takes_back=e.event_id AND r.created_at <= :k) GROUP BY 1, 2"), {"t": tenant, "b": brand, "s": start, "e": end, "k": known}):
        out.setdefault(how, {})[week] = n
    return out


def _made(conn: Connection, tenant: str, brand: str, day: datetime, known: datetime, first: Mapping[str, datetime]) -> dict[str, dict[str, Any]]:
    start = day - timedelta(weeks=WEEKS)
    got = _counted(conn, tenant, brand, start, day, known)
    return {how: rule([got.get(how, {}).get(i, 0) for i in range(WEEKS)], how in first and first[how] < start + timedelta(weeks=1)) for how in HOWS}


def view(conn: Connection, tenant: str, brand: str, now: datetime) -> list[dict[str, Any]]:
    """One entry for each kind of figure that has ever counted something."""
    first = {how: at for how, at in conn.execute(text(
        "SELECT CASE WHEN synthetic THEN 'practice' WHEN recorded_via='person' THEN 'by_hand' ELSE 'reported' END, min(occurred_at) FROM counted_visits"
        " WHERE tenant_id=:t AND brand_id=:b GROUP BY 1"), {"t": tenant, "b": brand})}
    today = datetime.combine(now.astimezone(timezone.utc).date(), time.min, timezone.utc)  # today is not over: it is no part of the basis
    ago = today - timedelta(weeks=AHEAD)
    made, then = _made(conn, tenant, brand, today, now, first), _made(conn, tenant, brand, ago, ago, first)
    came = _counted(conn, tenant, brand, ago, today, now)
    out = []
    for how in HOWS:
        if how not in first:
            continue
        x, y, n = made[how], then[how], sum(came.get(how, {}).values())
        out.append({"how": how, **x, "start": _day(today), "end": _day(today + timedelta(weeks=AHEAD) - timedelta(days=1)),
                    "from_start": _day(today - timedelta(weeks=WEEKS)), "from_end": _day(today - timedelta(days=1)), "assumption": ASSUMPTION, "text": _text(x),
                    "before": {"start": _day(ago), "end": _day(today - timedelta(days=1)), "value": y["value"], "low": y["low"], "high": y["high"],
                               "came": n, "inside": y["low"] <= n <= y["high"]} if y["state"] == "estimated" else None})
    return out


def _day(at: datetime) -> str:
    return at.date().isoformat()


def _text(x: Mapping[str, Any]) -> str:
    if x["state"] == "too_short":
        return f"No estimate: it takes {WEEKS} full weeks of counting."
    if x["state"] == "too_few":
        return f"Too few results for an estimate: {x['results']} in {WEEKS} weeks. It takes at least {FEWEST}, spread over at least {IN_WEEKS} of them."
    return f"About {x['value']} results, probably between {x['low']} and {x['high']}. In the last {WEEKS} weeks there were {x['results']}."


__all__ = ["AHEAD", "ASSUMPTION", "FEWEST", "IN_WEEKS", "WEEKS", "rule", "view"]
