"""Mission 43 (OP-12): three independent clients on Temporal at the same time; one is suspended, the others go on.

Forex education runs on a schedule with a topic rotation. A bakery runs on a schedule and takes its topic from its own
approved knowledge. Home workouts has no automation schedule: its knowledge source is collected on a schedule and
each collection of new items starts its automation. A client request and a failing run that recovers by itself run in
the same worker. Throwaway Temporal and database, mock providers, no media worker, nothing published.
"""

from __future__ import annotations

import asyncio
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timezone

import pytest
from sqlalchemy import text

from brain_nexus.scenarios import inprocess
from brain_nexus.tests import m41ld_support as S
from brain_nexus.tests import m43_automation_support as M
from brain_nexus.tests.m43_automation_support import AU, C, ok
from brain_nexus.workflows import knowledge_schedules as KS
from brain_nexus.workflows.automation import runs as AR
from brain_nexus.workflows.automation import temporal_schedules as TS

W = M.world("m43tt", 3)
FX, BK, HW = W.clients
QUEUE = f"proto-core-m43tt-{uuid.uuid4().hex[:10]}"
SETUP = {
    FX: (S.FOREX, S.FOREX_BEGINNERS, (
        ("Risk per trade", "Risk management means deciding in advance how much of your account you are prepared to lose "
                           "on a single forex trade, and writing that limit down before you open a position."),
        ("Placing a stop-loss", "A stop-loss order closes a forex position at a pre-set level to limit a loss. Place it "
                                "where your trade idea is proven wrong, not where it feels comfortable."),
        ("Leverage in practice", "Leverage increases both potential gains and potential losses in forex trading."))),
    BK: (S.BAKING, S.SOURDOUGH, (
        ("Feed the starter", "Feed a sourdough starter with equal weights of flour and water before baking bread."),
        ("Bread dough hydration", "Hydration in sourdough baking is the weight of water divided by the flour's."),
        ("Steam for a crisp crust", "Steam early in baking keeps sourdough bread soft so the loaf can rise."),
        ("Cooling a loaf", "Cool sourdough bread on a rack for an hour so the crumb sets before slicing."))),
    HW: (S.FITNESS, S.HOME_WORKOUTS, (
        ("Warming up at home", "A short warm-up raises body temperature before a home workout session."),
        ("The bodyweight squat", "A bodyweight squat in home workouts keeps the chest up and the knees over the toes."),
        ("Rest between sessions", "Rest days let muscles recover between home workout sessions."),
        ("Progressing safely", "Progress in home workouts by adding a few repetitions each week."))),
}


@pytest.fixture(scope="module")
def c(db, settings, tmp_path_factory):
    from brain_nexus.tests.conftest import TOKEN_TABLE

    mp = pytest.MonkeyPatch()
    root = tmp_path_factory.mktemp("m43tt")
    for k, v in {"BN_PRODUCTION_RUNS_DIR": root / "runs", "BN_MEDIA_STORE_DIR": root / "media",
                 "BN_PROVIDER_CONFIG": root / "absent.json", "BN_TEMPORAL_CORE_QUEUE": QUEUE,
                 "BN_AUTOMATION_TEMPORAL_SYNC": "1", "BN_KNOWLEDGE_TEMPORAL_SYNC": "1"}.items():
        mp.setenv(k, str(v))
    with inprocess.build_client(settings, db, {**TOKEN_TABLE, **W.table}) as client:
        S.onboard(client, W)
        nodes = S.seed(client, W)
        client.nodes = {cid: M.set_up(client, W, cid, nodes, *spec)["node"] for cid, spec in SETUP.items()}
        yield client
    mp.undo()


@contextmanager
def core_worker(c):
    """The workflows and scheduler activities the core role registers for automations and knowledge collection."""
    from temporalio.worker import Worker

    from brain_nexus.workflows.worker import connect

    svc = c.app.state.sandbox
    sched = TS.AutomationSchedulerActivities(lambda: TS.SchedulerHost(svc=svc, app=c.app))
    ev, kn = AR.AutomationRunActivities(sched), KS.KnowledgeSchedulerActivities(lambda: svc.db)
    stop, ready, failed = threading.Event(), threading.Event(), []

    async def main():
        client = await connect()
        with ThreadPoolExecutor(max_workers=6) as ex:
            async with Worker(client, task_queue=QUEUE, workflows=[
                    TS.AutomationScheduleWorkflow, KS.KnowledgeCollectionScheduleWorkflow, AR.AutomationRunWorkflow]), \
                    Worker(client, task_queue=TS.scheduler_queue_for(QUEUE), activity_executor=ex,
                           activities=[sched.fire, kn.fire, ev.execute, ev.queue_event, ev.continue_decided],
                           max_concurrent_activities=6), \
                    Worker(client, task_queue=QUEUE + TS.APPROVALS_QUEUE_SUFFIX, activity_executor=ex,
                           activities=[ev.continue_decided], max_concurrent_activities=2):
                ready.set()
                while not stop.is_set():
                    await asyncio.sleep(0.2)

    def run():
        try:
            asyncio.run(main())
        except Exception as e:  # noqa: BLE001
            failed.append(e)
            ready.set()

    t = threading.Thread(target=run, daemon=True)
    t.start()
    assert ready.wait(60) and not failed, failed
    try:
        yield
    finally:
        stop.set()
        t.join(90)


def wait_for(what: str, probe, timeout: float = 300):
    end, last = time.monotonic() + timeout, None
    while time.monotonic() < end:
        last = probe()
        if last:
            return last
        time.sleep(2)
    raise AssertionError(f"{what}: not within {timeout:.0f}s")


def finished(c, cid, aid, since: str = "") -> list[dict]:
    """Runs created after ``since`` whose production really reached the independent approval."""
    return [r for r in M.runs(c, W, cid, aid) if r["created_at"] > since and r["status"] == "awaiting_approval"]


def iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def test_three_clients_run_together_and_one_suspension_stops_only_that_client(c, admin_engine, monkeypatch):
    before = _totals(admin_engine)
    fx = M.automation(c, W, FX, "whatsapp_educational", name="Forex daily", topic_rotation=[
        "Position sizing basics", "Stop-loss discipline", "Leverage explained simply", "Reading a currency pair"])
    bk = M.automation(c, W, BK, "whatsapp_educational", name="Bakery daily", topic_source="knowledge")
    hw = M.automation(c, W, HW, "whatsapp_educational", name="Workouts from research", event="research_opportunity",
                      topic_rotation=["Warm-up routine", "Bodyweight squat form", "Rest day habits", "Weekly progress",
                                      "Morning mobility", "Core basics", "Stretching after training", "Home gym space"])
    every = {"kind": "sandbox_interval", "spec": {"every_seconds": 30}, "timezone": "UTC"}
    scheds = {cid: ok(c.post(f"{AU}/{aid}/schedules", headers=W.h(f"{cid}-one:editor"), json=every), 201)
              for cid, aid in ((FX, fx), (BK, bk))}
    assert {s["temporal_state"] for s in scheds.values()} == {"synced"}
    sources = [_source(c, "one")]
    with core_worker(c):
        try:
            _journey(c, admin_engine, fx, bk, hw, sources)
        finally:
            for cid, s in scheds.items():
                TS._run(lambda x, cid=cid, s=s: x.remove(cid, s["schedule_id"]))
            for sid in sources:
                KS._run(lambda x, sid=sid: x.remove(HW, sid), KS.KnowledgeTemporalSync())
    assert _totals(admin_engine) == before  # no real provider request, no publication


def _source(c, name: str) -> str:
    """A fixture source collected every 30 s; its first collection of the day finds new synthetic items."""
    return ok(c.post(f"{C}/{HW}/knowledge-sources", headers=W.h(f"{HW}:admin1"), json={"ai_use": "allowed",
        "node_id": c.nodes[HW], "name": f"Workout research {name} (synthetic fixture)", "collector": "fixture",
        "permission_basis": "own_property", "rate_limit_per_minute": 60, "sandbox_interval_seconds": 30}),
        201)["source_id"]


def _journey(c, admin_engine, fx, bk, hw, sources) -> None:
    first = {cid: wait_for(f"first run of {cid}", lambda cid=cid, aid=aid: finished(c, cid, aid))[-1]
             for cid, aid in ((FX, fx), (BK, bk), (HW, hw))}
    assert [first[x]["trigger"] for x in (FX, BK, HW)] == ["schedule", "schedule", "event"]
    assert first[HW]["detail"]["plan"]["event_context"]["event"] == "research_opportunity"
    run = lambda cid, r: ok(c.get(f"/sandbox/v1/production/runs/{r['detail']['result']['run_id']}",  # noqa: E731
                                  headers=W.h(f"{cid}-one:editor")))
    v = run(BK, first[BK])
    assert v["topic_source"] == "knowledge" and v["topic"] in {t for t, _ in SETUP[BK][2]}

    # suspend the forex client while all three are live
    M.set_client(c, W, FX, "suspended")
    mark = iso()
    sources.append(_source(c, "two"))  # new research for the workouts client, collected on its own schedule
    later = {cid: wait_for(f"a run of {cid} after the suspension", lambda cid=cid, aid=aid: finished(c, cid, aid, mark))
             for cid, aid in ((BK, bk), (HW, hw))}
    assert all(later.values())
    with admin_engine.connect() as conn:
        n = conn.execute(text("SELECT count(*) FROM automation_runs WHERE tenant_id=:t AND created_at > CAST(:m AS"
                              " timestamptz)"), {"t": FX, "m": mark}).scalar_one()
    assert n == 0  # nothing new was started for the suspended client
    topics = [run(BK, r)["topic"] for r in finished(c, BK, bk)]
    assert len(set(topics)) == len(topics) >= 2, topics  # each later run chose another stored topic

    # a client's request runs on its own Temporal workflow, on exactly the requested topic
    rq = M.automation(c, W, BK, "whatsapp_educational", name="Requests", event="content_request")
    rid = M.request(c, W, f"{BK}-one:editor", f"{BK}-one", rq, "Freezing baked bread", "rq-1")
    asked = wait_for("the requested run", lambda: finished(c, BK, rq))[0]
    assert asked["run_id"] == rid
    assert run(BK, asked)["topic"] == "Freezing baked bread"

    # an independent approver says yes: the run goes on by itself, up to the prepared (never published) schedule
    w = asked["detail"]["result"]["waiting_for"]
    ok(c.post(f"/sandbox/v1/approvals/{w['approval_id']}/decision", headers=W.h(f"{BK}-one:approver", idem=True),
              json={"decision": "approve", "asset_hash": w["asset_hash"], "note": "fine"}))
    done = lambda: [r for r in M.runs(c, W, BK, rq) if r["status"] == "succeeded"]  # noqa: E731
    assert wait_for("the approved run to continue", done, 120)[0]["run_id"] == rid
    assert {s["key"]: s["status"] for s in run(BK, asked)["stages"]}["scheduling"] == "PASS"


def test_a_failed_run_waits_and_recovers_on_temporal(c, monkeypatch):
    """The wait is a Temporal timer and the second attempt a new run; the client's other runs are untouched."""
    from brain_nexus.workflows.automation import execution as X

    seen = []

    @contextmanager
    def flaky(svc, app, principal, correlation_id=None):
        def ex(p, plan, row):
            seen.append(row["attempt"])
            return {"run_status": "FAILED", "error_code": "PROVIDER_TIMEOUT"} if row["attempt"] == 1 else \
                {"run_status": "AWAITING_APPROVAL", "run_id": "synthetic"}
        yield ex

    monkeypatch.setattr(X, "runner_executor", flaky)
    aid = M.automation(c, W, HW, "whatsapp_educational", name="Recovers", event="content_request",
                       failure_policy={"max_attempts": 2, "backoff_seconds": 5})
    with core_worker(c):
        M.request(c, W, f"{HW}-one:editor", f"{HW}-one", aid, "Plank hold basics", "rq-2")
        wait_for("the second attempt", lambda: finished(c, HW, aid), 120)
    got = sorted((r["attempt"], r["status"], r["detail"]["plan"]["topic_hint"]) for r in M.runs(c, W, HW, aid))
    assert got == [(1, "failed", "Plank hold basics"), (2, "awaiting_approval", "Plank hold basics")] and seen == [1, 2]


def _totals(admin_engine) -> tuple[int, int]:
    with admin_engine.connect() as conn:
        return tuple(conn.execute(text(q)).scalar_one() for q in (
            "SELECT count(*) FROM provider_requests WHERE provider_id <> 'mock'", "SELECT count(*) FROM publish_records"))
