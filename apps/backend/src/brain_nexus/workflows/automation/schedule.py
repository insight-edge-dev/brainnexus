"""Automation schedule arithmetic (Mission 37 lane G; deterministic, pure; sandbox, pre-T00).

Kinds
* ``daily``    ``{"times": ["09:00", "18:30"]}``                      local wall-clock times in the schedule's zone
* ``weekly``   ``{"weekdays": [0, 3], "times": ["10:00"]}``           0 = Monday
* ``interval`` ``{"every_minutes": 240, "anchor": "06:00"}``           approved intervals only (``INTERVALS``)
* ``sandbox_interval`` ``{"every_seconds": 30}``                      Mission 38 test cadence only (``SANDBOX_SECONDS``):
  slots are epoch-aligned multiples of the period (identical to a Temporal interval spec). Deterministic code in the
  store refuses it in deployed environments and the row is pinned ``synthetic`` (it never becomes a production schedule).

Daylight saving (IANA zones via ``zoneinfo``): a local time that does not exist (spring-forward gap) runs at the first
valid instant after the gap; an ambiguous local time (fall-back overlap) runs **once**, at the first occurrence
(``fold=0``). Every slot is returned in UTC, so the duplicate-prevention key (schedule id + UTC slot) is unambiguous.

Missed runs (the scheduler was down past one or more slots): ``skip`` records nothing and moves to the next future
slot; ``run_once`` runs the most recent missed slot once (never a burst of catch-up runs).
"""

from __future__ import annotations

import re
from datetime import datetime, time, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
INTERVALS = (60, 120, 180, 240, 360, 480, 720, 1440)
SANDBOX_SECONDS = (30, 60)
KINDS = ("daily", "weekly", "interval", "sandbox_interval")
MAX_TIMES = 12


class ScheduleError(ValueError):
    pass


def validate_spec(kind: str, spec: dict[str, Any], tz: str) -> dict[str, Any]:
    try:
        ZoneInfo(tz)
    except Exception:  # noqa: BLE001
        raise ScheduleError("timezone is not an IANA time zone") from None
    allowed = {"daily": {"times"}, "weekly": {"weekdays", "times"}, "interval": {"every_minutes", "anchor"},
               "sandbox_interval": {"every_seconds"}}.get(kind)
    if allowed is None:
        raise ScheduleError("kind must be daily, weekly, interval or sandbox_interval")
    extra = set(spec) - allowed
    if extra:
        raise ScheduleError(f"unknown schedule fields {sorted(extra)}")
    if kind in ("daily", "weekly"):
        times = spec.get("times") or []
        if not times or len(times) > MAX_TIMES or any(not isinstance(t, str) or not HHMM.match(t) for t in times):
            raise ScheduleError(f"times must be 1..{MAX_TIMES} HH:MM values")
        out: dict[str, Any] = {"times": sorted(set(times))}
        if kind == "weekly":
            days = spec.get("weekdays") or []
            if not days or any(not isinstance(d, int) or not 0 <= d <= 6 for d in days):
                raise ScheduleError("weekdays must be 0..6 (0 = Monday)")
            out["weekdays"] = sorted(set(days))
        return out
    if kind == "sandbox_interval":
        secs = spec.get("every_seconds")
        if isinstance(secs, bool) or secs not in SANDBOX_SECONDS:
            raise ScheduleError(f"every_seconds must be one of the sandbox test cadences {list(SANDBOX_SECONDS)}")
        return {"every_seconds": secs}
    every = spec.get("every_minutes")
    if every not in INTERVALS:
        raise ScheduleError(f"every_minutes must be one of the approved intervals {list(INTERVALS)}")
    anchor = spec.get("anchor", "00:00")
    if not isinstance(anchor, str) or not HHMM.match(anchor):
        raise ScheduleError("anchor must be HH:MM")
    return {"every_minutes": every, "anchor": anchor}


def _local_to_utc(day: datetime, hhmm: str, zone: ZoneInfo) -> datetime:
    h, m = map(int, hhmm.split(":"))
    naive = datetime.combine(day.date(), time(h, m))
    local = naive.replace(tzinfo=zone, fold=0)
    utc = local.astimezone(timezone.utc)
    # A non-existent local time (DST gap) does not round-trip: move to the first valid instant after the gap.
    if utc.astimezone(zone).replace(tzinfo=None) != naive:
        probe = naive
        for _ in range(180):
            probe += timedelta(minutes=1)
            cand = probe.replace(tzinfo=zone).astimezone(timezone.utc)
            if cand.astimezone(zone).replace(tzinfo=None) == probe:
                return cand
    return utc


def slots_between(kind: str, spec: dict[str, Any], tz: str, start: datetime, end: datetime) -> list[datetime]:
    """Every slot in (start, end], UTC, ascending, de-duplicated."""
    zone = ZoneInfo(tz)
    if end <= start:
        return []
    out: set[datetime] = set()
    if kind == "sandbox_interval":
        step = int(spec["every_seconds"])
        epoch = datetime(1970, 1, 1, tzinfo=timezone.utc)
        k = int((start - epoch).total_seconds()) // step + 1
        s = epoch + timedelta(seconds=k * step)
        while s <= end:
            if s > start:
                out.add(s)
            s += timedelta(seconds=step)
        return sorted(out)
    if kind in ("daily", "weekly"):
        day = start.astimezone(zone) - timedelta(days=1)
        last = end.astimezone(zone) + timedelta(days=1)
        while day.date() <= last.date():
            if kind == "daily" or day.weekday() in spec["weekdays"]:
                for t in spec["times"]:
                    s = _local_to_utc(day, t, zone)
                    if start < s <= end:
                        out.add(s)
            day += timedelta(days=1)
    else:
        every = timedelta(minutes=spec["every_minutes"])
        day = start.astimezone(zone)
        base = _local_to_utc(day, spec["anchor"], zone) - timedelta(days=1)
        s = base + every * max(0, int((start - base) / every))
        while s <= end:
            if s > start:
                out.add(s)
            s += every
    return sorted(out)


def next_slot(kind: str, spec: dict[str, Any], tz: str, after: datetime) -> datetime:
    for days in (2, 8, 32):
        got = slots_between(kind, spec, tz, after, after + timedelta(days=days))
        if got:
            return got[0]
    raise ScheduleError("no slot within 32 days")


def due(kind: str, spec: dict[str, Any], tz: str, *, last_run_at: datetime | None, next_run_at: datetime | None,
        now: datetime, missed_policy: str) -> tuple[datetime | None, datetime, int]:
    """Return ``(slot_to_run_or_None, new_next_run_at, missed_count)`` for one scheduler tick at ``now``."""
    if next_run_at is None:
        return None, next_slot(kind, spec, tz, now), 0
    if next_run_at > now:
        return None, next_run_at, 0
    past = slots_between(kind, spec, tz, (last_run_at or next_run_at - timedelta(seconds=1)), now)
    past = [s for s in past if s >= next_run_at] or [next_run_at]
    nxt = next_slot(kind, spec, tz, now)
    if missed_policy == "run_once":
        return past[-1], nxt, len(past) - 1
    # skip: only a slot within the tick tolerance counts as "on time"; older ones are skipped
    on_time = [s for s in past if now - s <= ON_TIME]
    if on_time:
        return on_time[-1], nxt, len(past) - 1
    return None, nxt, len(past)


ON_TIME = timedelta(minutes=15)


# ---- Mission 45: what the page says after a missed time ------------------------------------------------------------
def next_start(s: Any, last: Any | None, now: datetime) -> dict[str, Any]:
    """``next_run_at`` and ``missed`` of one active schedule as they are true at ``now``; nothing is written.

    The stored ``next_run_at`` moves only when a start is handled. If nothing ran at that time (computer or scheduler
    off) it stays in the past, so the real next time is worked out from the schedule. ``last`` is the newest recorded
    automatic start (``slot``, ``outcome``, ``reason``). ``missed`` is None or ``{at, recorded, why}``."""
    kind, spec, tz, stored = s["kind"], s["spec"], s["timezone"], s["next_run_at"]
    once, lost = s["missed_policy"] == "run_once", None
    if stored is not None and stored < now - ON_TIME:
        end = now - ON_TIME
        for days in (2, 8, 32):  # the newest time that passed; a long pause of a fast schedule is not listed in full
            got = slots_between(kind, spec, tz, max(stored - timedelta(seconds=1), end - timedelta(days=days)), end)
            if got:
                lost = got[-1]
                break
        stored = next_slot(kind, spec, tz, now)
    if lost is not None and (last is None or last["slot"] < lost):
        return {"next_run_at": stored, "missed": {"at": lost, "recorded": False, "why": (
            "Nothing was started and there is no record of a try, so the scheduler or the computer was most likely off. "
            + ("It is made up once, as soon as the scheduler works again." if once else
               "It is not made up: this schedule leaves out a start that is more than 15 minutes late."))}}
    if last is not None and last["outcome"] == "skipped" and last["reason"] == "MISSED_SLOT":
        return {"next_run_at": stored, "missed": {"at": last["slot"], "recorded": True, "why": (
            "The start came more than 15 minutes late and was left out. It is not made up: that was the rule of this"
            " schedule at that time.")}}
    return {"next_run_at": stored, "missed": None}


def still_ahead(times: list[str] | None, now: datetime) -> list[str] | None:
    """The clock's times without those that can no longer start on time."""
    if times is None:
        return None
    return [t for t in times if datetime.fromisoformat(str(t).replace("Z", "+00:00")) >= now - ON_TIME]
