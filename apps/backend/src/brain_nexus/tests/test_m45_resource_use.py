"""Mission 45, TR07-01: processor and memory per role and client are measured with the step; what was not measured is said."""

from __future__ import annotations

import json
import sys

from sqlalchemy import text

from brain_nexus.core import resource_use
from brain_nexus.tests import test_m44_learning_effect as L

W = L.bakeries("m45ru")
ONE, TWO = W.clients
c = L.c
URL = "/sandbox/v1/work-registry/resources"


def test_only_the_work_of_the_processor_counts():
    import time

    m = resource_use.Meter()
    time.sleep(0.05)
    waited = m.read()["cpu_ms"]
    sum(i * i for i in range(2_000_000))
    worked = m.read()
    assert waited < 40 and worked["cpu_ms"] > waited  # waiting is no work
    assert (worked["memory_mb"] or 0) > 10 if sys.platform == "linux" else worked["memory_mb"] is None


def test_nothing_measured_is_not_zero():
    t = resource_use._sum([{"steps": 3, "measured": 0, "cpu_ms": None, "most_cpu_ms": None, "memory_mb": None}])
    assert t == {"steps": 3, "measured": 0, "not_measured": 3, "cpu_ms": None, "most_cpu_ms": None, "memory_mb": None}


def test_each_step_of_a_run_is_measured_and_only_who_sees_the_client_gets_its_total(c, db):
    get = lambda who, code=200, **q: _ok(c.get(URL, headers=who, params={"brand_id": f"{ONE}-one", **q}), code)  # noqa: E731
    run = L.A.ok(c.post("/sandbox/v1/production/runs", headers=W.h(f"{ONE}-one:editor", idem=True), json={
        "brand_id": f"{ONE}-one", "property_id": f"{ONE}-prop", "pipeline": "whatsapp", "topic": "Rye bread"}), 202)
    eid = L.stage(run, "agent_delegation")["evidence"]["execution_id"]
    with db.scoped(ONE, f"{ONE}-one") as conn:
        uses = [u for (u,) in conn.execute(text("SELECT payload -> 'use' FROM brain_execution_events WHERE execution_id = CAST(:e AS uuid)"
                                               " AND kind = 'step'"), {"e": eid})]
        steps = conn.execute(text("SELECT steps FROM brain_executions WHERE execution_id = CAST(:e AS uuid)"), {"e": eid}).scalar()
    assert uses and all(u["cpu_ms"] >= 0 and set(u) == {"cpu_ms", "memory_mb"} for u in uses)
    assert "cpu_ms" not in json.dumps(steps)  # the result of a step says the same on every computer
    d = get(W.h(f"{ONE}-one:editor"))
    assert d["roles"] and all(r["measured"] == r["steps"] and r["cpu_ms"] is not None for r in d["roles"])
    assert d["without_role"]["steps"] and d["without_role"]["cpu_ms"] is None  # a stage of the production is no role
    assert d["brand"]["steps"] == sum(r["steps"] for r in d["roles"]) + d["without_role"]["steps"] and len(d["resting"]) == 65 - len(d["roles"])
    assert d["client"] is None  # works for one brand
    whole = get(W.h(f"{ONE}:admin1"))
    assert whole["client"]["brands"] == 1 and whole["client"]["steps"] == whole["brand"]["steps"]
    assert get(W.h(f"{ONE}:admin1"), hours="168")["hours"] == 168
    get(W.h(f"{ONE}:admin1"), 422, hours="5")
    admin = get(W.h("padmin1"), tenant_id=ONE)
    assert admin["client"] == whole["client"] and admin["brand"] == whole["brand"]
    get(W.h(f"{TWO}-one:editor"), 403)  # another client learns nothing


def _ok(r, code):
    assert r.status_code == code, r.text
    return r.json()
