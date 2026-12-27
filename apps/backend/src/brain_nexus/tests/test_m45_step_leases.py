"""Mission 45, T03: who holds a step of a run, who lost it, and that only the holder's result ends the lease."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from brain_nexus.core.contracts import format_utc
from brain_nexus.core.step_leases import lease
from brain_nexus.workflows import execution_graph as eg

T0 = datetime(2026, 12, 27, 9, 0, tzinfo=timezone.utc)


def ev(kind: str, attempt: int, at: int = 0, worker: str = "w1", **more) -> dict:
    return {"kind": f"step{kind}", "step_id": "s1", "created_at": T0 + timedelta(seconds=at),
            "payload": {"attempt": attempt, "worker_id": worker, "at": format_utc(T0 + timedelta(seconds=at)), **more}}


def of(*events, status="RUNNING", after=30):
    return lease(events, timeout_s=60, run_status=status, now=T0 + timedelta(seconds=after))


TAKE, BEGIN, END = "_leased", "_started", ""


@pytest.mark.parametrize("events,status,after,state,lost", [
    ([], "RUNNING", 30, "free", []),
    ([ev(TAKE, 1)], "RUNNING", 30, "held", []),
    ([ev(TAKE, 1), ev(BEGIN, 1, 1)], "RUNNING", 30, "held", []),
    ([ev(TAKE, 1), ev(BEGIN, 1, 1)], "RUNNING", 62, "expired", []),
    ([ev(TAKE, 1), ev(BEGIN, 1, 1), ev(END, 1, 5)], "RUNNING", 999, "ended", []),
    ([ev(TAKE, 1), ev(BEGIN, 1, 1), ev(TAKE, 2, 70, "w2")], "RUNNING", 80, "held", ["w1"]),
    ([ev(TAKE, 1), ev(TAKE, 2, 70, "w2")], "RUNNING", 80, "held", ["w1"]),  # it died before it began
    ([ev(TAKE, 1), ev(TAKE, 1, 5, "w2")], "RUNNING", 30, "held", []),  # no free slot: given back
    ([ev(TAKE, 1), ev(TAKE, 2, 70, "w2"), ev(TAKE, 1, 75)], "RUNNING", 80, "held", ["w1"]),
    ([ev(TAKE, 1), ev(BEGIN, 1, 1), ev(END, 1, 5), ev(TAKE, 2, 9, "w2")], "RUNNING", 30, "held", []),  # failed, then again
    ([ev(TAKE, 1), ev(BEGIN, 1, 1)], "FAILED", 999, "lost", ["w1"]),
    ([ev(TAKE, 1), ev(BEGIN, 1, 1)], "CANCELLED", 999, "released", []),
    ([ev(BEGIN, 1), ev(BEGIN, 2, 70, "w2")], "RUNNING", 80, "held", ["w1"]),  # rows of before leases were kept
])
def test_the_state_of_a_lease(events, status, after, state, lost):
    x = of(*events, status=status, after=after)
    assert (x.state, [y["worker_id"] for y in x.lost]) == (state, lost)


def test_the_late_result_of_a_lost_worker_does_not_end_the_lease_of_the_next():
    rows = [ev(TAKE, 1), ev(BEGIN, 1, 1), ev(TAKE, 2, 70, "w2"), ev(BEGIN, 2, 71, "w2"), ev(END, 1, 75)]
    x = of(*rows, after=80)
    assert x.state == "held" and x.worker_id == "w2" and x.until == T0 + timedelta(seconds=131)
    assert of(*rows, ev(END, 2, 90, "w2"), after=95).state == "ended"
    assert of(*rows[:3], ev(BEGIN, 1, 72), after=80).attempt == 2  # nor does it start again under the old number


def test_the_page_says_in_words_that_a_worker_was_lost():
    now = datetime.now(timezone.utc)
    row = {"status": "RUNNING", "created_at": now, "updated_at": now, "steps": [], "plan": {"steps": [
        {"step_id": "s1", "role_id": "A15", "capability_id": "C026", "disposition": "EXECUTE", "action": "Write", "depends_on": [], "timeout_s": 600}]}}
    rows = [ev(TAKE, 1), ev(BEGIN, 1, 1)]
    waits = eg.brain_graph(row, events=rows).by_id()["s1"]
    assert "waits for another one" in str(waits.detail["facts"])
    at = {"attempt": 2, "worker_id": "w2", "at": format_utc(now)}
    again = eg.brain_graph(row, events=[*rows, {**ev(TAKE, 2), "payload": at}, {**ev(BEGIN, 2), "payload": at}]).by_id()["s1"]
    assert again.state == "retrying" and "attempt 1" in str(again.detail["facts"]) and "stopped without a result" in str(again.detail["facts"])
    assert "took over after" in str(again.detail["facts"])
    assert "w1" not in str(again.detail["facts"])  # the name of a machine is not for the page
