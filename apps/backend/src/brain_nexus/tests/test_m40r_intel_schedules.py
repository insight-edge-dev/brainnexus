"""Mission 40 recovery PA: scheduled research collection on REAL Temporal Schedules (sandbox, pre-T00).

Needs the throwaway Temporal + Postgres of ``./dev.sh test backend``. A worker on a unique queue runs the workflow on
the core queue and the fire activity on its own ``-scheduler`` queue (as ``worker_main`` does). No manual trigger
makes the first run: the schedule fires on its own (sandbox cadence 30 s). Pausing and revoking stop it; a stale
schedule for a source paused behind its back refuses to collect; reconcile creates what is missing and deletes this
brand's orphans only. Fixture collector only: nothing leaves the machine.
"""

from __future__ import annotations

import asyncio
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from brain_nexus.tests.conftest import T1
from brain_nexus.workflows import research_schedules as R

I = "/sandbox/v1/intelligence"
QUEUE = f"proto-core-m40rpa-{uuid.uuid4().hex[:10]}"
BS = "m40r-pa-sched"
TOK = {k: f"m40r-pa-sched-{k}-{uuid.uuid4().hex}" for k in ("pub", "editor")}
TABLE = {
    TOK["pub"]: {"actor_id": "m40r-pa-sched-pub", "roles": ["publisher"], "tenant_id": T1, "brand_id": BS},
    TOK["editor"]: {"actor_id": "m40r-pa-sched-editor", "roles": ["brand_editor"], "tenant_id": T1, "brand_id": BS,
                    "human": True},
}


def H(k: str = "pub") -> dict[str, str]:
    return {"Authorization": f"Bearer {TOK[k]}"}


@pytest.fixture(scope="module")
def client(db, settings, admin_engine):
    from brain_nexus.app import create_app
    from brain_nexus.core.authz import DevTokenAuthenticator

    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO brands VALUES (:b, :t, 'Brand M40R PA schedules (Temporal tests)') "
                       "ON CONFLICT DO NOTHING"), {"b": BS, "t": T1})
    mp = pytest.MonkeyPatch()
    mp.setenv("BN_TEMPORAL_CORE_QUEUE", QUEUE)
    mp.setenv("BN_RESEARCH_TEMPORAL_SYNC", "1")
    c = TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(TABLE)))
    yield c
    mp.undo()


@contextmanager
def _worker(db):
    from temporalio.worker import Worker

    from brain_nexus.workflows.worker import connect

    stop, ready, err = threading.Event(), threading.Event(), []

    def run():
        async def main():
            client = await connect()
            with ThreadPoolExecutor(max_workers=2, thread_name_prefix="m40r-pa-sched") as ex:
                w = Worker(client, task_queue=QUEUE, workflows=[R.ResearchCollectionScheduleWorkflow])
                f = Worker(client, task_queue=R.scheduler_queue_for(QUEUE),
                           activities=[R.ResearchSchedulerActivities(lambda: db).fire], activity_executor=ex)
                async with w, f:
                    ready.set()
                    while not stop.is_set():
                        await asyncio.sleep(0.2)
        try:
            asyncio.run(main())
        except Exception as e:  # noqa: BLE001
            err.append(e)
            ready.set()

    t = threading.Thread(target=run, daemon=True)
    t.start()
    assert ready.wait(60) and not err, err
    try:
        yield
    finally:
        stop.set()
        t.join(60)


def _temporal(coro_fn):
    from brain_nexus.workflows.worker import connect

    async def go():
        return await coro_fn(await connect())
    return asyncio.run(go())


def _schedule_runs(client, sid: str) -> list[dict]:
    r = client.get(f"{I}/collections", headers=H(), params={"brand_id": BS, "source_id": sid, "limit": 200})
    assert r.status_code == 200, r.text
    return [x for x in r.json() if x["trigger"] == "schedule"]


def _wait(pred, timeout: float = 120, step: float = 2):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        got = pred()
        if got:
            return got
        time.sleep(step)
    raise AssertionError(f"condition not met within {timeout}s")


def _source(client, **body) -> dict:
    r = client.post(f"{I}/sources", headers=H(), params={"brand_id": BS},
                    json={"source_type": "youtube_channel", "name": f"PA sched {uuid.uuid4().hex[:8]}",
                          "permission_basis": "public_api_terms", "sandbox_interval_seconds": 30, **body})
    assert r.status_code == 201, r.text
    return r.json()


def test_schedule_fires_on_its_own_and_pause_and_revoke_stop_it(client, db):
    with _worker(db):
        src = _source(client)
        sid = src["source_id"]
        tsid = R.temporal_schedule_id(T1, sid)
        assert src["schedule_state"] == "synced", src
        st = client.get(f"{I}/sources/{sid}/schedule", headers=H(), params={"brand_id": BS}).json()
        assert (st["desired_state"], st["recorded_state"], st["interval_seconds"], st["sandbox_cadence"]) == \
            ("active", "synced", 30, True)
        assert st["temporal"]["state"] == "present" and st["temporal"]["task_queue"] == QUEUE
        assert st["temporal"]["next_action_times"]

        fired = _wait(lambda: [x for x in _schedule_runs(client, sid) if x["status"] in ("completed", "failed")])
        run = fired[-1]
        assert run["status"] == "completed", run
        assert run["mode"] == "incremental" and run["actor_id"] == R.SYSTEM_ACTOR and run["synthetic"] is True
        assert run["idempotency_key"].startswith(f"sched:{sid}:")
        assert run["temporal_workflow_id"].startswith(tsid)
        assert run["new_count"] + run["quarantined_count"] + run["duplicate_count"] + run["rejected_count"] == \
            run["items_collected"]
        recent = client.get(f"{I}/sources/{sid}/schedule", headers=H(), params={"brand_id": BS}).json()
        assert any(a["workflow_id"] == run["temporal_workflow_id"] for a in recent["temporal"]["recent_actions"])

        # pause: Temporal schedule paused, no further run over more than one interval
        p = client.patch(f"{I}/sources/{sid}", headers=H(), params={"brand_id": BS}, json={"status": "paused"})
        assert p.status_code == 200 and p.json()["schedule_state"] == "paused", p.text
        assert client.get(f"{I}/sources/{sid}/schedule", headers=H(),
                          params={"brand_id": BS}).json()["temporal"]["state"] == "paused"
        time.sleep(5)  # a fire that had already started finishes
        n = len(_schedule_runs(client, sid))
        time.sleep(40)
        assert len(_schedule_runs(client, sid)) == n

        # resume, then revoke: the schedule is deleted and nothing fires again
        a = client.patch(f"{I}/sources/{sid}", headers=H(), params={"brand_id": BS}, json={"status": "active"})
        assert a.json()["schedule_state"] == "synced"
        rv = client.post(f"{I}/sources/{sid}/revoke", headers=H(), params={"brand_id": BS})
        assert rv.status_code == 200 and rv.json()["schedule_state"] == "absent", rv.text
        assert client.get(f"{I}/sources/{sid}/schedule", headers=H(),
                          params={"brand_id": BS}).json()["temporal"]["state"] == "absent"
        time.sleep(5)
        n = len(_schedule_runs(client, sid))
        time.sleep(35)
        assert len(_schedule_runs(client, sid)) == n


def test_a_stale_schedule_never_collects_for_a_source_paused_behind_its_back(client, db, admin_engine):
    from temporalio.client import Client

    with _worker(db):
        src = _source(client)
        sid, tsid = src["source_id"], R.temporal_schedule_id(T1, src["source_id"])
        with admin_engine.begin() as c:  # drift: the DB says paused, Temporal still says active
            c.execute(text("UPDATE research_sources SET status='paused' WHERE source_id=:s"), {"s": sid})
        before = len(_schedule_runs(client, sid))

        async def trigger_and_wait(c: Client):
            h = c.get_schedule_handle(tsid)
            seen = {a.action.workflow_id for a in (await h.describe()).info.recent_actions}
            await h.trigger()
            for _ in range(60):
                acts = [a.action.workflow_id for a in (await h.describe()).info.recent_actions
                        if a.action.workflow_id not in seen]
                if acts:
                    return await c.get_workflow_handle(acts[-1], result_type=R.ResearchFireResult).result()
                await asyncio.sleep(1)
            raise AssertionError("the triggered fire did not start")

        res = _temporal(trigger_and_wait)
        assert (res.outcome, res.reason, res.collection_id) == ("refused", "SOURCE_PAUSED", None)
        assert len(_schedule_runs(client, sid)) == before
        assert client.post(f"{I}/schedules/reconcile", headers=H(), params={"brand_id": BS}).status_code == 200
        assert client.get(f"{I}/sources/{sid}/schedule", headers=H(),
                          params={"brand_id": BS}).json()["temporal"]["state"] == "paused"  # drift repaired


def test_reconcile_creates_missing_and_deletes_only_this_brands_orphans(client):
    mp = pytest.MonkeyPatch()
    mp.setenv("BN_RESEARCH_TEMPORAL_SYNC", "0")
    try:  # registered while sync is off: no Temporal schedule yet
        missing = _source(client, sandbox_interval_seconds=60)
    finally:
        mp.undo()
    assert missing["schedule_state"] == "sync_disabled"
    orphan, foreign = str(uuid.uuid4()), str(uuid.uuid4())
    base = {"tenant_id": T1, "status": "active", "collector": "fixture", "fetch_interval_minutes": 1440,
            "sandbox_interval_seconds": None}

    async def plant(_c):
        s = R.ResearchTemporalSync(queue=QUEUE)
        await s.apply({**base, "source_id": orphan, "brand_id": BS, "status": "paused"})
        await s.apply({**base, "source_id": foreign, "brand_id": "m40r-pa-other-brand", "status": "paused"})

    _temporal(plant)
    time.sleep(2)  # schedule listing (visibility) is eventually consistent
    rep = _wait(lambda: (lambda r: r if any(x["orphan"] for x in r["items"]) else None)(
        client.post(f"{I}/schedules/reconcile", headers=H(), params={"brand_id": BS}).json()), timeout=30)
    by_id = {x["source_id"]: x for x in rep["items"]}
    assert by_id[orphan]["action"] == "deleted" and by_id[orphan]["orphan"] is True
    assert foreign not in by_id
    assert by_id[missing["source_id"]]["state"] == "synced"
    assert client.get(f"{I}/sources/{missing['source_id']}", headers=H(),
                      params={"brand_id": BS}).json()["schedule_state"] == "synced"

    async def states(_c):
        s = R.ResearchTemporalSync(queue=QUEUE)
        out = {k: (await s.describe(T1, k))["state"] for k in (orphan, foreign)}
        await s.remove(T1, foreign)  # tidy up the other brand's planted schedule
        return out

    assert _temporal(states) == {orphan: "absent", foreign: "paused"}
