"""Mission 40 lane PB: pure tests (no database, no Temporal server) for the Automation Studio gaps: scheduler
fairness (per-client fire lock key, bounded TENANT_BUSY retry, the fire activity's busy path), fire / run timing,
brand budget settings. Sandbox, pre-T00."""

from __future__ import annotations

import dataclasses
import inspect
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from brain_nexus.core.clients import ClientError, check_brand_settings
from brain_nexus.workflows.automation import store as ST
from brain_nexus.workflows.automation import temporal_schedules as TS

UTC = timezone.utc
SID = str(uuid.UUID(int=40))
SLOT = datetime(2026, 12, 24, 10, 0, tzinfo=UTC)


# ---- fairness helpers -----------------------------------------------------------------------------------------------
def test_fire_lock_key_is_stable_distinct_and_64_bit():
    a, b = ST.fire_lock_key("m40-a"), ST.fire_lock_key("m40-b")
    assert a == ST.fire_lock_key("m40-a") and a != b
    assert all(-(2 ** 63) <= k < 2 ** 63 for k in (a, b))


def test_tenant_busy_policy_defaults_and_bounds():
    assert ST.tenant_busy_policy({}.get) == (8, 30)
    assert ST.tenant_busy_policy({"BN_SCHEDULER_TENANT_BUSY_ATTEMPTS": "3",
                                  "BN_SCHEDULER_TENANT_BUSY_DELAY_S": "5"}.get) == (3, 5)
    assert ST.tenant_busy_policy({"BN_SCHEDULER_TENANT_BUSY_ATTEMPTS": "99",
                                  "BN_SCHEDULER_TENANT_BUSY_DELAY_S": "0"}.get) == (10, 1)
    assert ST.tenant_busy_policy({"BN_SCHEDULER_TENANT_BUSY_ATTEMPTS": "x",
                                  "BN_SCHEDULER_TENANT_BUSY_DELAY_S": ""}.get) == (8, 30)
    assert ST.tenant_busy_policy({"BN_SCHEDULER_TENANT_BUSY_ATTEMPTS": "10"}.get)[0] <= TS.FIRE_MAX_ATTEMPTS


def test_busy_retry_delay_doubles_and_is_capped():
    assert [ST.busy_retry_delay(n, 30) for n in range(1, 7)] == [30, 60, 120, 240, 300, 300]
    assert ST.busy_retry_delay(0, 2) == 2


def test_workflow_retry_policy_is_bounded_and_covers_the_busy_attempts():
    src = inspect.getsource(TS.AutomationScheduleWorkflow.run)
    assert "maximum_attempts=FIRE_MAX_ATTEMPTS" in src and "maximum_interval=timedelta(seconds=60)" in src
    assert "non_retryable_error_types=[\"INPUT_INVALID\"]" in src
    assert 1 <= ST.tenant_busy_policy({"BN_SCHEDULER_TENANT_BUSY_ATTEMPTS": "1000"}.get)[0] <= TS.FIRE_MAX_ATTEMPTS <= 10


# ---- timing ---------------------------------------------------------------------------------------------------------
def test_run_timing_reports_delay_and_duration_or_none():
    t = ST.run_timing({"scheduled_for": "2026-12-24T10:00:00.000Z", "started_at": "2026-12-24T10:04:30.000Z",
                       "finished_at": "2026-12-24T10:05:00.500Z"})
    assert t["start_delay_s"] == 270.0 and t["duration_s"] == 30.5
    manual = ST.run_timing({"scheduled_for": None, "started_at": "2026-12-24T10:04:30Z", "finished_at": None})
    assert manual["start_delay_s"] is None and manual["duration_s"] is None  # not reported, never 0
    assert ST.run_timing({})["start_delay_s"] is None


def test_fire_timing_view_measures_from_the_nominal_slot():
    v = ST.fire_timing_view(SLOT, {"activity_scheduled_at": SLOT + timedelta(seconds=3),
                                   "activity_started_at": SLOT + timedelta(minutes=7), "attempt": 2})
    assert v["queue_delay_s"] == 420.0 and v["attempt"] == 2 and v["nominal_slot"] == SLOT.isoformat()
    assert ST.fire_timing_view(SLOT, {})["queue_delay_s"] is None


# ---- brand budget -----------------------------------------------------------------------------------------------------
def test_brand_budget_setting_is_validated_and_parsed():
    assert check_brand_settings({"monthly_budget_microcredits": 5000}) == {"monthly_budget_microcredits": 5000}
    assert check_brand_settings({"monthly_budget_microcredits": " 42 "}) == {"monthly_budget_microcredits": 42}
    assert check_brand_settings({"monthly_budget_microcredits": ""}) == {"monthly_budget_microcredits": None}
    for bad in (-1, True, 1.5, "4e3", "-3", 10 ** 16, [1]):
        with pytest.raises(ClientError) as e:
            check_brand_settings({"monthly_budget_microcredits": bad})
        assert e.value.code == "VALIDATION_FAILED"
    assert ST.brand_monthly_budget({"monthly_budget_microcredits": 7}) == 7
    assert ST.brand_monthly_budget('{"monthly_budget_microcredits": 9}') == 9
    for none in (None, {}, {"monthly_budget_microcredits": "7"}, {"monthly_budget_microcredits": True}, "not json"):
        assert ST.brand_monthly_budget(none) is None


def test_new_codes_are_explained():
    for code in ("BRAND_BUDGET_EXCEEDED", "TENANT_BUSY_RETRY", "DEFERRED_TENANT_BUSY"):
        assert ST.EXPLAIN[code]


# ---- the fire activity's busy path (ActivityEnvironment; fake store) --------------------------------------------------
class _FakeStore:
    free = True
    calls: list = []

    def __init__(self, db, settings):
        pass

    @contextmanager
    def tenant_fire_lock(self, tid):
        _FakeStore.calls.append(("lock", tid))
        yield _FakeStore.free

    def record_tenant_busy(self, tid, sid, slot, **kw):
        _FakeStore.calls.append(("busy", kw))
        return {"outcome": "skipped" if kw["final"] else "queued", "slot": slot.isoformat(),
                "reason": "DEFERRED_TENANT_BUSY" if kw["final"] else "TENANT_BUSY_RETRY", "attempt": kw["attempt"],
                "max_attempts": kw["max_attempts"]}

    def fire(self, tid, sid, slot, **kw):
        _FakeStore.calls.append(("fire", kw))
        return {"outcome": "executed", "slot": slot.isoformat(), "reason": None, "run_id": "r1",
                "run_status": "awaiting_approval", "timing": {"queue_delay_s": 1.0}}


def _run_activity(monkeypatch, attempt: int, free: bool):
    from temporalio.testing import ActivityEnvironment

    monkeypatch.setattr(ST, "AutomationStore", _FakeStore)
    _FakeStore.free, _FakeStore.calls = free, []
    acts = TS.AutomationSchedulerActivities(lambda: TS.SchedulerHost(svc=SimpleNamespace(db=None, settings=None),
                                                                     app=None))
    env = ActivityEnvironment()
    env.info = dataclasses.replace(env.info, attempt=attempt, scheduled_time=SLOT + timedelta(seconds=1),
                                   started_time=SLOT + timedelta(seconds=40))
    req = TS.ScheduleFireRequest(tenant_id="m40-unit", schedule_id=SID, slot=SLOT.isoformat(), workflow_id="wf-1")
    return env.run(acts.fire, req)


def test_busy_fire_raises_retryable_tenant_busy_with_its_own_delay(monkeypatch):
    from temporalio.exceptions import ApplicationError

    monkeypatch.delenv("BN_SCHEDULER_TENANT_BUSY_ATTEMPTS", raising=False)
    monkeypatch.delenv("BN_SCHEDULER_TENANT_BUSY_DELAY_S", raising=False)
    with pytest.raises(ApplicationError) as e:
        _run_activity(monkeypatch, attempt=2, free=False)
    assert e.value.type == TS.TENANT_BUSY and not e.value.non_retryable
    assert e.value.next_retry_delay == timedelta(seconds=60)
    kind, kw = _FakeStore.calls[-1]
    assert kind == "busy" and kw["final"] is False and kw["attempt"] == 2 and kw["max_attempts"] == 8
    assert not any(k == "fire" for k, _ in _FakeStore.calls)  # the slot is freed: nothing executes


def test_busy_fire_gives_up_as_recorded_deferral_never_silently(monkeypatch):
    monkeypatch.setenv("BN_SCHEDULER_TENANT_BUSY_ATTEMPTS", "3")
    out = _run_activity(monkeypatch, attempt=3, free=False)
    assert out.outcome == "skipped" and out.reason == "DEFERRED_TENANT_BUSY" and out.run_id is None
    assert out.detail["attempt"] == 3 and out.detail["max_attempts"] == 3
    assert _FakeStore.calls[-1][1]["final"] is True


def test_free_fire_runs_with_timing_and_the_first_attempt_as_lateness_reference(monkeypatch):
    out = _run_activity(monkeypatch, attempt=1, free=True)
    kw = _FakeStore.calls[-1][1]
    assert out.outcome == "executed" and kw["lateness_ref"] is None and kw["timing"]["attempt"] == 1
    assert out.detail["timing"] == {"queue_delay_s": 1.0}
    _run_activity(monkeypatch, attempt=4, free=True)
    kw = _FakeStore.calls[-1][1]
    assert kw["lateness_ref"] == SLOT + timedelta(seconds=1)  # retries never count against the slot's lateness
    assert kw["timing"]["activity_started_at"] == SLOT + timedelta(seconds=40)


def test_stored_instants_leave_in_the_wire_format():
    """Found live (Mission 44): a scheduled run's page refused "+00:00" instants kept in the fire's detail."""
    stored = {"timing": ST.fire_timing_view(SLOT, {"activity_started_at": SLOT + timedelta(seconds=2)}),
              "history": [{"at": "2026-12-25T20:57:00.917739+00:00", "reason": "not 2026-12-25T20:57:00+00:00 alone"}], "n": 1}
    got = ST.wire_times(stored)
    assert got["timing"]["activity_started_at"].endswith("Z") and got["timing"]["activity_scheduled_at"] is None
    assert got["history"] == [{"at": "2026-12-25T20:57:00.917Z", "reason": "not 2026-12-25T20:57:00+00:00 alone"}]
    assert got["n"] == 1
