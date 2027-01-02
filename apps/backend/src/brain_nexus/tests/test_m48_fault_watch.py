"""Mission 48, fault scenarios: work that waits, work that hangs, workers that stopped, a receiver that is down (PROPOSED, beyond RC4).

Scenario IDs: R3.1, R3.14, R3.15. The Guardian on the throwaway database with made-up values; no alert leaves this computer.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text

from brain_nexus.core.guardian import alerts as AL
from brain_nexus.core.guardian import receivers as RC
from brain_nexus.core.guardian import work_state as WS
from brain_nexus.core.guardian.receivers import Receivers
from brain_nexus.tests.test_m45_guardian_db import (  # noqa: F401 (fixture)
    OP,
    G,
    H,
    c,
    checks,
    ok,
    open_alerts,
    people,
    q,
    two_clients,
)
from brain_nexus.workflows import worker_heartbeat as WH

A, B = "m48w", "m48x"
people(A, B)


@pytest.fixture(scope="module")
def world(c):  # noqa: F811
    return two_clients(c, A, B)


@pytest.fixture
def runs(admin_engine, world):
    """Runs put into the table directly; nothing is produced."""
    def put(cid: str, status: str, minutes: float) -> str:
        rid, at = str(uuid.uuid4()), datetime.now(UTC) - timedelta(minutes=minutes)
        q(admin_engine, "INSERT INTO automation_runs (run_id, tenant_id, brand_id, automation_id, automation_version, trigger, idempotency_key, status,"
          " created_by, priority, created_at, started_at) VALUES (:r, :t, :b, :a, 1, 'manual', :k, :s, 'm48', 1, :c, :st)", r=rid, k=rid, t=cid, b=f"{cid}-one",
          a=world[cid]["automation"], s=status, c=at, st=at if status == "running" else None)
        return rid
    q(admin_engine, "UPDATE automation_runs SET status='cancelled' WHERE status IN ('queued', 'running')")
    yield put
    with admin_engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        x.execute(text("DELETE FROM automation_runs WHERE created_by='m48'"))


def test_r3_1_work_that_waits_too_long_is_one_alert_that_gets_worse_and_ends(world, runs, db, settings, admin_engine):
    waiting = lambda: [(a["severity"], a.get("seen_count", None)) for a in open_alerts(db, OP, "capacity") if a["kind"] == "capacity.waiting"]
    runs(A, "queued", 5)
    checks(db, settings).run()
    assert waiting() == []
    old = runs(B, "queued", 20)
    checks(db, settings).run()
    assert [s for s, _ in waiting()] == ["warning"]
    q(admin_engine, "UPDATE automation_runs SET created_at=now() - interval '70 minutes' WHERE run_id=:r", r=uuid.UUID(old))
    checks(db, settings).run()
    assert [s for s, _ in waiting()] == ["critical"]
    q(admin_engine, "UPDATE automation_runs SET status='cancelled' WHERE created_by='m48' AND status='queued'")
    checks(db, settings).run()
    assert waiting() == []


def test_r3_14_a_run_without_progress_is_an_alert(world, runs, db, settings):
    alerts = lambda: {a["alert_id"]: a["kind"] for t in (OP, A) for a in open_alerts(db, t)}
    checks(db, settings).run()
    before = alerts()  # what other files left behind, and what this computer itself is short of
    runs(A, "running", 60 * 9)
    checks(db, settings).run()
    new = [k for i, k in alerts().items() if i not in before and k not in ("capacity.memory_used", "capacity.disk_used", "capacity.disk_soon")]
    assert new, "a run that has been running for nine hours is not reported"


def test_r3_14_the_alert_belongs_to_the_run_of_its_client_and_ends_with_it(world, runs, db, settings, admin_engine, c):  # noqa: F811
    def stuck(t: str) -> dict:
        return {a["subject_id"]: (a["severity"], a["brand_id"]) for a in open_alerts(db, t, WS.STUCK)}

    def measured() -> tuple[float, str]:
        with db.scoped(OP) as conn:
            return tuple(conn.execute(text("SELECT value, state FROM guardian_measurements WHERE measure='stuck_work' ORDER BY seq DESC LIMIT 1")).one())

    checks(db, settings).run()
    before = measured()[0]  # the number is that of all clients, and other files of this run leave work of theirs behind
    one, two = runs(A, "running", 60 * 9), runs(A, "running", 100)
    runs(A, "running", 60)  # an hour is allowed
    runs(B, "queued", 60 * 9)  # waiting is another question
    checks(db, settings).run()
    assert stuck(A) == {one: ("critical", f"{A}-one"), two: ("warning", f"{A}-one")} and stuck(B) == {} == stuck(OP)
    assert measured() == (before + 2, "critical")
    items = {x["run_id"]: x["no_progress_since"] is not None for x in ok(c.get(f"{G}/queue", headers=H("one")))["items"] if x["tenant_id"] == A}
    assert items[one] and items[two] and sum(items.values()) == 2  # the operator's list of places says it too
    # a run whose production moves is at work, however long ago it began: a stopped run keeps the time of its first start
    q(admin_engine, "INSERT INTO brain_executions (execution_id, tenant_id, brand_id, actor_id, correlation_id, idempotency_key, request_sha256, temporal_workflow_id, spec_workflow_id, status, objective,"
      " context, plan, steps, updated_at) VALUES (gen_random_uuid(), :t, :b, 'm48', :c, :k, repeat('0', 64), 'm48-none', 'WF-M48', 'RUNNING', CAST('{\"kind\": \"production_run_b9c\"}' AS jsonb), '{}', '{}', '[]', now())",
      t=A, b=f"{A}-one", c=f"m48-{one}", k=f"production-b9c:automation:{one}")
    q(admin_engine, "UPDATE automation_runs SET status='cancelled', finished_at=now() WHERE run_id=:r", r=uuid.UUID(two))
    try:
        checks(db, settings).run()
        assert stuck(A) == {}
        # the production of a person's own order has no automation behind it
        q(admin_engine, "UPDATE brain_executions SET idempotency_key='m48-own', updated_at=now() - interval '2 hours' WHERE actor_id='m48'")
        q(admin_engine, "UPDATE automation_runs SET status='cancelled' WHERE created_by='m48'")
        checks(db, settings).run()
        assert [s for s, _ in stuck(A).values()] == ["warning"]
        q(admin_engine, """UPDATE brain_executions SET result=CAST('{"waiting_for": {"stage": "approval"}}' AS jsonb) WHERE actor_id='m48'""")
        checks(db, settings).run()
        assert stuck(A) == {}  # it waits for a person, that is no standstill
    finally:
        with admin_engine.begin() as x:
            x.execute(text("SET LOCAL session_replication_role = replica"))
            x.execute(text("DELETE FROM brain_executions WHERE actor_id='m48'"))


def test_r3_14_the_limits_are_those_of_the_work_itself():
    from pathlib import Path

    from brain_nexus.workflows.automation import runs as R

    src = Path(R.__file__).read_text(encoding="utf-8")
    assert WS.RUN_LIMIT == timedelta(hours=4) and src.count("execution_timeout=timedelta(hours=4)") == src.count("execution_timeout=") == 2
    assert WS.QUIET > timedelta(hours=1) and "start_to_close_timeout=timedelta(hours=1)" in src


def test_r3_1_a_stopped_worker_is_an_alert_until_it_is_back(world, runs, db, settings):
    probe = lambda n: WH.HeartbeatProbe(fetch=lambda: {"core": n, "scheduler": 1, "media": 1}, dispatch=lambda: "queue").read
    dead = lambda: [a["severity"] for a in open_alerts(db, OP, "capacity") if a["kind"] == "capacity.workers"]
    checks(db, settings, workers=probe(0)).run()
    assert dead() == ["critical"]
    checks(db, settings, workers=probe(1)).run()
    assert dead() == []


@pytest.mark.parametrize("role", ["publisher", "generation"])
def test_r3_1_a_stopped_publisher_or_generation_worker_is_seen(monkeypatch, role):
    assert role not in WH._queues()  # nobody switched it on, so nobody misses it
    monkeypatch.setenv(f"BN_{role.upper()}_WORKER_ENABLED", "1")
    assert role in WH._queues() and WH.summarize("queue", {"core": 1, "scheduler": 1, "media": 1, role: 0})[1] is False


def test_r3_15_the_first_receiver_is_down_and_the_second_gets_every_notice(world, db, settings, c, monkeypatch, admin_engine):  # noqa: F811
    """A receiver that fails is tried five times for one notice and then left alone; the other gets the notice once, at the first pass."""
    made = [ok(c.post(f"{G}/receivers", headers=H("one"), json={"kind": "webhook", "name": n, "secret_name": s, "min_severity": "critical"}), 201)
            for n, s in (("M48 first", "BN_ALERT_M48_FIRST"), ("M48 second", "BN_ALERT_M48_SECOND"))]
    for r in made:
        ok(c.post(f"{G}/receivers/{r['receiver_id']}", headers=H("one"), json={"version": 1, "enabled": True, "min_severity": "critical"}))
    monkeypatch.setenv(RC.ENABLED_ENV, "1")
    monkeypatch.setenv("BN_ALERT_M48_FIRST", "https://first.example.test/x")
    monkeypatch.setenv("BN_ALERT_M48_SECOND", "https://second.example.test/x")
    sent: list[str] = []

    def post(host, path, body):
        if "M48 receiver test" in body["text"]:
            sent.append(host)
        if host.startswith("first"):
            raise TimeoutError("down")
        return 200, {}

    rc = Receivers(db, settings, post=post)
    try:
        with db.scoped(A) as conn:
            AL.raise_alert(conn, A, AL.Finding("sample", "sample.kind", "m48:1", "critical", "M48 receiver test"))
        rc.deliver()
        assert sent.count("second.example.test") == 1  # the second did not wait for the first
        for _ in range(8):
            rc.deliver()
        assert (sent.count("first.example.test"), sent.count("second.example.test")) == (RC.TRIES, 1)
        rows = q(admin_engine, "SELECT result, code FROM guardian_deliveries WHERE receiver_id=:r AND alert_tenant=:t ORDER BY seq", r=uuid.UUID(made[0]["receiver_id"]), t=A)
        assert {(x["result"], x["code"]) for x in rows} == {("failed", "TimeoutError")}  # the record holds no address
    finally:
        with db.scoped(A) as conn:
            AL.settle(conn, A, "sample", [])
        q(admin_engine, "UPDATE guardian_receivers SET enabled=false WHERE name LIKE 'M48 %'")


def test_r3_15_a_receiver_that_does_not_answer_is_reported_itself(world, db, settings, c, monkeypatch, admin_engine):  # noqa: F811
    r = ok(c.post(f"{G}/receivers", headers=H("one"), json={"kind": "webhook", "name": "M48 third", "secret_name": "BN_ALERT_M48_THIRD", "min_severity": "critical"}), 201)
    ok(c.post(f"{G}/receivers/{r['receiver_id']}", headers=H("one"), json={"version": 1, "enabled": True, "min_severity": "critical"}))
    monkeypatch.setenv(RC.ENABLED_ENV, "1")
    monkeypatch.setenv("BN_ALERT_M48_THIRD", "https://third.example.test/x")
    rc = Receivers(db, settings, post=lambda *a: (500, {}))
    try:
        with db.scoped(A) as conn:
            AL.raise_alert(conn, A, AL.Finding("sample", "sample.kind", "m48:2", "critical", "M48 receiver test two"))
        for _ in range(RC.TRIES):
            rc.deliver()
        checks(db, settings).run()
        assert [a for a in open_alerts(db, OP) if "receiver" in a["kind"] or "deliver" in a["kind"]]
    finally:
        with db.scoped(A) as conn:
            AL.settle(conn, A, "sample", [])
        q(admin_engine, "UPDATE guardian_receivers SET enabled=false WHERE name LIKE 'M48 %'")
