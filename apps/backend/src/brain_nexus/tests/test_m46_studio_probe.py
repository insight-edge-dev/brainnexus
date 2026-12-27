"""TEMPORARY: where the time of one studio draft goes. Removed before the merge."""
import cProfile
import pstats
import threading
import time
import io

import pytest
from sqlalchemy import event

from brain_nexus.agents.central_brain.service import CentralBrain
from brain_nexus.sandbox.api_state import ApiState
from brain_nexus.tests.test_cb_api import B2, CH2, H2, OBJ, P_B2, _idem, client  # noqa: F401
from brain_nexus.workflows import dispatch, worker


def test_where_the_time_goes(client, db, monkeypatch):  # noqa: F811
    log, t0, asked, prof = [], [0.0], [0, 0.0], {}
    began = threading.local()

    def before(*_a):
        began.t = time.perf_counter()

    def after(*_a):
        asked[0] += 1
        asked[1] += time.perf_counter() - began.t

    event.listen(db.engine, "before_cursor_execute", before)
    event.listen(db.engine, "after_cursor_execute", after)

    def timed(owner, name, label=None, profile=False):
        was = getattr(owner, name)

        def f(*a, **k):
            s, q, d = time.perf_counter(), asked[0], asked[1]
            pr = cProfile.Profile() if profile and name not in prof else None
            try:
                return pr.runcall(was, *a, **k) if pr else was(*a, **k)
            finally:
                if pr:
                    prof[name] = pr
                e = time.perf_counter()
                log.append(f"{s - t0[0]:7.3f} +{e - s:6.3f}s queries {asked[0] - q:4d} in {asked[1] - d:6.3f}s {label or name}")

        monkeypatch.setattr(owner, name, f)

    for n in ("prepare", "execute_step", "finalize", "lease_step", "view"):
        timed(CentralBrain, n)
    timed(ApiState, "put")
    timed(dispatch, "run_dispatch")
    was_connect = worker.connect

    async def connect(*a, **k):
        s = time.perf_counter()
        r = await was_connect(*a, **k)
        log.append(f"{s - t0[0]:7.3f} +{time.perf_counter() - s:6.3f}s connect")
        return r

    monkeypatch.setattr(worker, "connect", connect)
    body = {"brand_id": B2, "property_id": P_B2, "platform": "whatsapp", "channel_id": CH2, "brief": "Topic: Forex risk management\n\n" + OBJ,
            "format": "text", "engine": "central_brain"}
    for turn in range(3):
        if turn == 2:
            timed(CentralBrain, "prepare", "prepare (profiled)", True)
            timed(CentralBrain, "execute_step", "execute_step (profiled)", True)
        t0[0], q = time.perf_counter(), asked[0]
        r = client.post("/sandbox/v1/content-requests", headers={**H2, **_idem()}, json=body)
        log.append(f"==== turn {turn}: {time.perf_counter() - t0[0]:.3f}s, {asked[0] - q} queries, {r.status_code}")
    out = io.StringIO()
    for name, pr in prof.items():
        out.write(f"\n#### {name}\n")
        pstats.Stats(pr, stream=out).sort_stats("cumulative").print_stats(45)
    print("\n".join(log), out.getvalue())
    pytest.fail("measured")
