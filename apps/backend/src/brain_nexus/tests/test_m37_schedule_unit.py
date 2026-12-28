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


# ---- Mission 45: the page after a missed time ----------------------------------------------------------------------
def _daily(next_run_at, policy="skip"):
    return {"kind": "daily", "spec": {"times": ["09:00"]}, "timezone": "UTC", "missed_policy": policy, "next_run_at": next_run_at}


def test_after_a_missed_time_the_next_one_comes_from_the_schedule_and_the_miss_is_said():
    now, due_at = datetime(2027, 1, 3, 12, tzinfo=UTC), datetime(2027, 1, 1, 9, tzinfo=UTC)
    got = S.next_start(_daily(due_at), None, now)
    assert got["next_run_at"] == datetime(2027, 1, 4, 9, tzinfo=UTC)
    assert got["missed"]["at"] == datetime(2027, 1, 3, 9, tzinfo=UTC) and got["missed"]["recorded"] is False
    assert "not made up" in got["missed"]["why"]
    once = S.next_start(_daily(due_at, "run_once"), None, now)["missed"]
    assert "made up once" in once["why"] and "not made up" not in once["why"]


def test_the_next_time_after_a_miss_keeps_the_time_zone_of_the_schedule():
    s = {"kind": "daily", "spec": {"times": ["06:57"]}, "timezone": "Asia/Kolkata", "missed_policy": "skip", "next_run_at": datetime(2026, 12, 27, 1, 27, tzinfo=UTC)}
    got = S.next_start(s, {"slot": datetime(2026, 12, 26, 1, 27, tzinfo=UTC), "outcome": "executed", "reason": None}, datetime(2026, 12, 28, 0, 55, tzinfo=UTC))
    assert got["next_run_at"] == datetime(2026, 12, 28, 1, 27, tzinfo=UTC) and got["missed"]["at"] == datetime(2026, 12, 27, 1, 27, tzinfo=UTC)


def test_a_start_that_can_still_come_or_did_come_is_not_called_missed():
    at = datetime(2027, 1, 3, 9, tzinfo=UTC)
    assert S.next_start(_daily(at), None, at + timedelta(minutes=10)) == {"next_run_at": at, "missed": None}
    ran = {"slot": at, "outcome": "executed", "reason": None}
    ahead = at + timedelta(days=1)
    assert S.next_start(_daily(ahead), ran, at + timedelta(hours=1)) == {"next_run_at": ahead, "missed": None}
    # a start of the same time is recorded, the stored next time was only not moved yet
    assert S.next_start(_daily(at), ran, at + timedelta(hours=1)) == {"next_run_at": ahead, "missed": None}


def test_a_start_that_came_too_late_is_said_with_its_record():
    at = datetime(2027, 1, 3, 9, tzinfo=UTC)
    late = {"slot": at, "outcome": "skipped", "reason": "MISSED_SLOT"}
    got = S.next_start(_daily(at + timedelta(days=1)), late, at + timedelta(hours=3))["missed"]
    assert got["at"] == at and got["recorded"] is True and "too late" not in got["why"] and "15 minutes late" in got["why"]
    # skipped for another named reason: that is no missed time
    assert S.next_start(_daily(at + timedelta(days=1)), {**late, "reason": "AUTOMATION_PAUSED"}, at)["missed"] is None


def test_a_fast_schedule_that_was_off_for_months_is_answered_quickly():
    s = {"kind": "sandbox_interval", "spec": {"every_seconds": 30}, "timezone": "UTC", "missed_policy": "skip",
         "next_run_at": datetime(2026, 1, 1, tzinfo=UTC)}
    got = S.next_start(s, None, datetime(2027, 1, 1, tzinfo=UTC))
    assert got["missed"]["at"] == datetime(2026, 12, 31, 23, 45, tzinfo=UTC)


def test_the_clock_never_shows_a_past_time_as_next():
    now = datetime(2027, 1, 3, 12, tzinfo=UTC)
    assert S.still_ahead(["2027-01-01T09:00:00.000Z", "2027-01-04T09:00:00.000Z"], now) == ["2027-01-04T09:00:00.000Z"]
    assert S.still_ahead(None, now) is None
