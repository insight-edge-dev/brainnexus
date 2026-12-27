"""Mission 45: the universe with 200 clients (throwaway database, everything made up): nobody is missing, the figures of each client are
its own, and the time of the route is measured. The time is written into the report of the run; the bound only catches a collapse."""

from __future__ import annotations

import json
import time
import uuid
import warnings
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import event, text

from brain_nexus.tests.test_m45_guardian_db import H, c, ok  # noqa: F401
from brain_nexus.tests.test_m45_command_overview import RUN

N, PIECES, URL = 200, 5, "/sandbox/v1/universe"
IDS = [f"m45un-{i:03d}" for i in range(N)]


@pytest.fixture(scope="module")
def many(admin_engine):
    now = datetime.now(timezone.utc)

    def run(i: int, k: int) -> dict:
        e = uuid.uuid4()
        return {"e": e, "t": IDS[i], "b": f"{IDS[i]}-b", "k": f"m45un-{e}", "h": "0" * 64, "w": f"m45un-{e}", "st": "FAILED" if k < i % 3 else "RUNNING",
                "o": json.dumps({"kind": "production_run_b9c", "pipeline": "static", "topic": f"Topic {k}"}),
                "r": json.dumps({"run_status": "RUNNING", "stages": [], "state": {}}), "at": now - timedelta(minutes=10 + k)}

    with admin_engine.begin() as x:
        x.execute(text("INSERT INTO tenants (tenant_id, name) VALUES (:t, :n)"), [{"t": t, "n": f"Client {t}"} for t in IDS])
        x.execute(text("INSERT INTO brands (brand_id, tenant_id, name) VALUES (:b, :t, 'Brand')"), [{"b": f"{t}-b", "t": t} for t in IDS])
        x.execute(RUN, [run(i, k) for i in range(N) for k in range(PIECES)])
    yield
    with admin_engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        for t in ("content_index", "content_index_dirty", "brain_executions", "brands", "tenants"):
            x.execute(text(f"DELETE FROM {t} WHERE tenant_id = ANY(:i)"), {"i": IDS})


def test_two_hundred_clients_are_all_there_and_how_long_it_takes(c, many, db):  # noqa: F811
    asked = [0]
    count = lambda *_: asked.__setitem__(0, asked[0] + 1)  # noqa: E731
    event.listen(db.engine, "before_cursor_execute", count)
    took, statements = [], []
    try:
        for _ in range(4):
            asked[0], at = 0, time.perf_counter()
            r = ok(c.get(URL, headers=H("one"), params={"days": 7}))
            took.append(time.perf_counter() - at)
            statements.append(asked[0])
    finally:
        event.remove(db.engine, "before_cursor_execute", count)
    parts = {x["id"]: x for x in r["parts"]}
    assert set(IDS) <= set(parts) and r["total"] == len(r["parts"]) and r["truncated"] is False
    assert all((parts[t]["made"], parts[t]["stuck"], parts[t]["running"]) == (PIECES, i % 3, PIECES - i % 3) for i, t in enumerate(IDS))
    one = ok(c.get(URL, headers=H("one"), params={"days": 7, "tenant_id": IDS[7]}))
    assert [x["id"] for x in one["parts"]] == [f"{IDS[7]}-b"]
    warnings.warn(f"UNIVERSE {r['total']} clients: first {took[0]:.2f} s ({statements[0]} statements), then {min(took[1:]):.2f} to"
                  f" {max(took[1:]):.2f} s ({statements[-1]} statements), answer {len(json.dumps(r)) // 1024} KB", stacklevel=1)
    assert min(took[1:]) < 10
