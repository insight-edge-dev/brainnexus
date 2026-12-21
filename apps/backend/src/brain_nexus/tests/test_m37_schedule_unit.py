"""Mission 37 lane G: pure schedule arithmetic (no DB): kinds, DST gap/overlap, missed-run policies, validation."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from brain_nexus.workflows.automation import schedule as S

UTC = timezone.utc


def test_daily_slots_in_local_time():
    spec = S.validate_spec("daily", {"times": ["18:30", "09:00", "09:00"]}, "Asia/Kolkata")
    assert spec == {"times": ["09:00", "18:30"]}
    got = S.slots_between("daily", spec, "Asia/Kolkata", datetime(2027, 1, 1, tzinfo=UTC),
                          datetime(2027, 1, 2, tzinfo=UTC))
    assert got == [datetime(2027, 1, 1, 3, 30, tzinfo=UTC), datetime(2027, 1, 1, 13, 0, tzinfo=UTC)]  # IST = UTC+5:30


def test_weekly_only_on_listed_days():
    spec = S.validate_spec("weekly", {"weekdays": [0], "times": ["10:00"]}, "UTC")
    got = S.slots_between("weekly", spec, "UTC", datetime(2027, 1, 1, tzinfo=UTC), datetime(2027, 1, 15, tzinfo=UTC))
    assert [d.weekday() for d in got] == [0, 0] and all(d.hour == 10 for d in got)


def test_interval_needs_approved_value():
    with pytest.raises(S.ScheduleError):
        S.validate_spec("interval", {"every_minutes": 7}, "UTC")
    spec = S.validate_spec("interval", {"every_minutes": 240, "anchor": "06:00"}, "UTC")
    got = S.slots_between("interval", spec, "UTC", datetime(2027, 1, 1, 5, tzinfo=UTC),
                          datetime(2027, 1, 1, 15, tzinfo=UTC))
    assert [d.hour for d in got] == [6, 10, 14]


def test_dst_gap_runs_after_the_gap_and_overlap_runs_once():
    tz = "America/New_York"
    gap = S.validate_spec("daily", {"times": ["02:30"]}, tz)  # 2027-03-14 02:30 does not exist
    got = S.slots_between("daily", gap, tz, datetime(2027, 3, 14, 0, tzinfo=UTC), datetime(2027, 3, 15, 0, tzinfo=UTC))
    assert got == [datetime(2027, 3, 14, 7, 0, tzinfo=UTC)]  # 03:00 EDT
    ovl = S.validate_spec("daily", {"times": ["01:30"]}, tz)  # 2027-11-07 01:30 happens twice
    got = S.slots_between("daily", ovl, tz, datetime(2027, 11, 7, 0, tzinfo=UTC), datetime(2027, 11, 8, 0, tzinfo=UTC))
    assert got == [datetime(2027, 11, 7, 5, 30, tzinfo=UTC)]  # first occurrence (EDT), exactly once


def test_missed_policies():
    spec = S.validate_spec("daily", {"times": ["09:00"]}, "UTC")
    nxt = datetime(2027, 1, 1, 9, tzinfo=UTC)
    now = datetime(2027, 1, 4, 9, 5, tzinfo=UTC)  # three slots missed, one on time
    slot, new_next, missed = S.due("daily", spec, "UTC", last_run_at=None, next_run_at=nxt, now=now,
                                   missed_policy="skip")
    assert slot == datetime(2027, 1, 4, 9, tzinfo=UTC) and missed == 3 and new_next > now
    slot, _, missed = S.due("daily", spec, "UTC", last_run_at=None, next_run_at=nxt,
                            now=datetime(2027, 1, 4, 12, tzinfo=UTC), missed_policy="skip")
    assert slot is None and missed == 4
    slot, _, missed = S.due("daily", spec, "UTC", last_run_at=None, next_run_at=nxt,
                            now=datetime(2027, 1, 4, 12, tzinfo=UTC), missed_policy="run_once")
    assert slot == datetime(2027, 1, 4, 9, tzinfo=UTC) and missed == 3
    slot, same, _ = S.due("daily", spec, "UTC", last_run_at=None, next_run_at=nxt,
                          now=nxt - timedelta(minutes=1), missed_policy="skip")
    assert slot is None and same == nxt


@pytest.mark.parametrize("kind,spec,tz", [("daily", {"times": ["25:00"]}, "UTC"), ("daily", {"times": []}, "UTC"),
                                          ("weekly", {"weekdays": [7], "times": ["10:00"]}, "UTC"),
                                          ("daily", {"times": ["10:00"]}, "Mars/Base"),
                                          ("daily", {"times": ["10:00"], "cron": "* * * * *"}, "UTC"),
                                          ("hourly", {}, "UTC")])
def test_invalid_specs(kind, spec, tz):
    with pytest.raises(S.ScheduleError):
        S.validate_spec(kind, spec, tz)
