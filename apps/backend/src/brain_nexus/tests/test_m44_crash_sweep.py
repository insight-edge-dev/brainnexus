"""Mission 44 (D-43, D-44): the worker of a production run may stop after any database save. The run then goes on and
leaves one calendar entry and one draft. A few points in every run of the suite; every ``BN_CRASH_SWEEP``-th save on request."""

from __future__ import annotations

import os
import threading
from contextlib import contextmanager

import pytest
from temporalio import activity

from brain_nexus.infra.db import Database
from brain_nexus.tests import test_m44_production_handover as H
from brain_nexus.tests.test_m44_production_handover import Died, _get, _queued, _trace, _work, env  # noqa: F401

THINGS = ("river", "maple", "copper", "violin", "harbour", "lantern", "meadow", "saddle", "anchor", "velvet", "thimble", "orchard",
          "canyon", "pebble", "walnut", "beacon", "ribbon", "glacier", "kettle", "falcon")
PLACES = ("autumn", "winter", "summer", "monsoon", "morning", "evening", "midnight", "sunrise", "Monday", "Tuesday", "Friday", "Sunday",
          "January", "April", "August", "October", "childhood", "travel", "silence", "thunder")


@contextmanager
def stops_after(monkeypatch, n: int | None):
    """The process is gone after the n-th save: every later one fails too. Yields the number of saves seen. Saves inside
    a Temporal activity are not counted: a dead process reports nothing there, Temporal gives the step to the next worker."""
    seen, lock, real = [0], threading.Lock(), Database.scoped

    @contextmanager
    def scoped(self, *a, **kw):
        if n is not None and seen[0] >= n:
            raise Died("gone")
        with real(self, *a, **kw) as conn:
            yield conn
        if activity.in_activity():
            return
        with lock:
            seen[0] += 1
            last = n is not None and seen[0] >= n
        if last:
            raise Died("gone")

    with monkeypatch.context() as m:
        m.setattr(Database, "scoped", scoped)
        yield seen


def _topic(i: int) -> str:
    return f"The {THINGS[i % 20]} of {PLACES[(i // 20 + i) % 20]} and its way of accepting"


def test_a_run_survives_a_stop_after_any_save(env, monkeypatch):  # noqa: F811
    monkeypatch.setattr(H, "DAY", iter(range(20, 1000)))
    rid = _queued(env, monkeypatch, "m44-sweep-whole", topic=_topic(0))
    with stops_after(monkeypatch, None) as seen:
        done = _work(env, rid)
    assert done["run_status"] == "AWAITING_APPROVAL", [
        (s["key"], s["status"], s["reason"]) for s in _get(env, env["pr"].author.token, rid)["stages"] if s["status"] != "PASS"]
    total, every = seen[0], int(os.environ.get("BN_CRASH_SWEEP") or 0)
    points = range(1, total, every) if every else [max(1, total * k // 6) for k in range(1, 6)]
    bad = []
    for i, n in enumerate(points, 1):
        rid = _queued(env, monkeypatch, f"m44-sweep-{n}", topic=_topic(i))
        try:
            with stops_after(monkeypatch, n):
                _work(env, rid)
        except (Died, BaseExceptionGroup, RuntimeError):  # the web framework may wrap it; every save after it fails anyway
            pass
        for _ in range(2):
            out = _work(env, rid)
        got = _trace(env, rid)
        if out["run_status"] != "AWAITING_APPROVAL" or got != {"entries": 1, "generations": 1}:
            v = _get(env, env["pr"].author.token, rid)
            bad.append((n, out["run_status"], got, next(((s["key"], s["status"], (s["reason"] or "")[:200]) for s in v["stages"]
                                                         if s["status"] in ("FAILED", "HELD", "RUNNING")), None)))
            print("FAULT", bad[-1], flush=True)
    print(f"saves in one run: {total}; stopped at {len(list(points))} of them; faults: {len(bad)}")
    assert not bad, "\n".join(map(str, bad))
