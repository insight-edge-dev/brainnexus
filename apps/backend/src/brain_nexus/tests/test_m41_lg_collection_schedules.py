"""Mission 41 Lane G, finding 8: a suspended or archived client's collection schedules are paused on REAL Temporal
Schedules, and only reactivation resumes them (operator-approved beyond RC4; sandbox, pre-T00).

Needs the throwaway Temporal + Postgres of ``./dev.sh test backend``. A worker on a unique queue runs both collection
workflows (research = Intelligence Hub, knowledge = taxonomy-aware client sources) on the core queue and their fire
activities on its ``-scheduler`` queue, as ``worker_main`` does. Two synthetic clients are created through the platform
API; each gets one research source and one client knowledge source at the 30 s sandbox cadence (fixture collectors
only: nothing leaves the machine). Client A is suspended, reactivated, then archived through the platform API; client
B is the control. "Nothing fires" is measured on Temporal's own action count (no clock comparison across hosts).
"""

from __future__ import annotations

import asyncio
import secrets
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from typing import Any

import pytest
from sqlalchemy import text

from brain_nexus.sandbox.media_router import STORE_ENV
from brain_nexus.scenarios import inprocess
from brain_nexus.tests import m41ld_support as S
from brain_nexus.workflows import knowledge_schedules as KS
from brain_nexus.workflows import research_schedules as R

W = S.world("m41lgs", 2)
A, B = W.clients  # A: suspended, reactivated, archived; B: the control client
P, CL, IH = "/sandbox/v1/platform", "/sandbox/v1/clients", "/sandbox/v1/intelligence"
QUEUE = f"proto-core-m41lg-{uuid.uuid4().hex[:10]}"
ROOT = {A: S.FOREX, B: S.FITNESS}
NICHE = {A: S.FOREX_BEGINNERS, B: S.HOME_WORKOUTS}


def h(key: str) -> dict[str, str]:
    return W.h(key)


def _ok(r, code: int = 200) -> Any:
    assert r.status_code == code, f"{r.status_code} {r.text[:1500]}"
    return r.json()


@pytest.fixture(scope="module")
def c(db, settings, tmp_path_factory):
    mp = pytest.MonkeyPatch()
    root = tmp_path_factory.mktemp("m41lgs")
    for k, v in {"BN_TEMPORAL_CORE_QUEUE": QUEUE, "BN_RESEARCH_TEMPORAL_SYNC": "1", "BN_KNOWLEDGE_TEMPORAL_SYNC": "1",
                 "BN_PRODUCTION_RUNS_DIR": str(root / "runs"), STORE_ENV: str(root / "store"),
                 "BN_PROVIDER_CONFIG": str(root / "absent-provider-config.json")}.items():
        mp.setenv(k, v)
    for k in ("BN_TEMPORAL_DISPATCH", "BN_AUTOMATION_TEMPORAL_SYNC", "BN_MEDIA_STORE_BACKEND"):
        mp.delenv(k, raising=False)
    with inprocess.build_client(settings, db, W.table) as client:
        yield client
    mp.undo()


@contextmanager
def _worker(db):
    from temporalio.worker import Worker

    from brain_nexus.workflows.worker import connect

    stop, ready, err = threading.Event(), threading.Event(), []

    def run():
        async def main():
            client = await connect()
            with ThreadPoolExecutor(max_workers=4, thread_name_prefix="m41lg-sched") as ex:
                w = Worker(client, task_queue=QUEUE, workflows=[R.ResearchCollectionScheduleWorkflow,
                                                                KS.KnowledgeCollectionScheduleWorkflow])
                f = Worker(client, task_queue=R.scheduler_queue_for(QUEUE),
                           activities=[R.ResearchSchedulerActivities(lambda: db).fire,
                                       KS.KnowledgeSchedulerActivities(lambda: db).fire], activity_executor=ex)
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


def _temporal(fn):
    from brain_nexus.workflows.worker import connect

    async def go():
        return await fn(await connect())
    return asyncio.run(go())


def _describe(tsid: str) -> dict[str, Any]:
    async def go(cl):
        d = await cl.get_schedule_handle(tsid).describe()
        return {"paused": d.schedule.state.paused, "num_actions": d.info.num_actions,
                "running": len(d.info.running_actions)}
    return _temporal(go)


def _delete(tsids: list[str]) -> None:
    async def go(cl):
        for tsid in tsids:
            try:
                await cl.get_schedule_handle(tsid).delete()
            except Exception:  # noqa: BLE001 - already gone
                pass
    _temporal(go)


def _wait(pred, what: str, timeout: float = 150, step: float = 2):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        got = pred()
        if got:
            return got
        time.sleep(step)
    raise AssertionError(f"{what}: not met within {timeout}s")


def _status(c, tenant: str, to: str, reason: str) -> dict:
    cur = _ok(c.get(f"{CL}/{tenant}", headers=h("padmin1")))
    return _ok(c.post(f"{P}/clients/{tenant}/status", headers=h("padmin1"),
                      json={"status": to, "reason": reason, "expected_version": cur["version"]}))


def _runs(admin_engine, tenant: str) -> dict[str, int]:
    with admin_engine.connect() as conn:
        return {"research": conn.execute(text("SELECT count(*) FROM research_collections WHERE tenant_id=:t AND "
                                              "trigger='schedule'"), {"t": tenant}).scalar_one(),
                "knowledge": conn.execute(text("SELECT count(*) FROM knowledge_collection_runs WHERE tenant_id=:t AND "
                                               "trigger='schedule'"), {"t": tenant}).scalar_one()}


@pytest.fixture(scope="module")
def world(c):
    nodes = S.seed(c, W)
    S.onboard(c, W)
    X: dict[str, Any] = {}
    for t in W.clients:
        b = f"{t}-one"
        _ok(c.post(f"{P}/clients/{t}/taxonomy", headers=h("padmin1"),
                   json={"node_id": nodes[ROOT[t]]["node_id"], "reason": "Lane G schedule drill subscription"}), 201)
        rs = _ok(c.post(f"{IH}/sources", headers=h(f"{b}:editor"), params={"brand_id": b}, json={"ai_use": "allowed",
            "source_type": "youtube_channel", "name": f"LG research feed {secrets.token_hex(3)}",
            "permission_basis": "public_api_terms", "sandbox_interval_seconds": 30}), 201)
        ks = _ok(c.post(f"{CL}/{t}/knowledge-sources", headers=h(f"{t}:admin1"), json={"ai_use": "allowed",
            "node_id": nodes[NICHE[t]]["node_id"], "name": f"LG knowledge feed {secrets.token_hex(3)}",
            "permission_basis": "client_supplied", "backfill_days": 1, "sandbox_interval_seconds": 30}), 201)
        assert rs["schedule_state"] == "synced" and ks["schedule_state"] == "synced", (rs, ks)
        X[t] = {"brand": b, "rs": rs["source_id"], "ks": ks["source_id"],
                "tsids": {"research": R.temporal_schedule_id(t, rs["source_id"]),
                          "knowledge": KS.temporal_schedule_id(t, ks["source_id"])}}
    yield X
    _delete([x for t in W.clients for x in X[t]["tsids"].values()])


def _states(c, X: dict, t: str) -> dict[str, tuple]:
    """(desired, recorded) of both sources as the API reports them, plus the Temporal paused flag."""
    x = X[t]
    rs = _ok(c.get(f"{IH}/sources/{x['rs']}/schedule", headers=h(f"{x['brand']}:editor"),
                   params={"brand_id": x["brand"]}))
    ks = _ok(c.get(f"{CL}/{t}/knowledge-sources/{x['ks']}/schedule", headers=h(f"{t}:admin1")))
    return {"research": (rs["desired_state"], rs["recorded_state"], _describe(x["tsids"]["research"])["paused"]),
            "knowledge": (ks["desired_state"], ks["recorded_state"], _describe(x["tsids"]["knowledge"])["paused"])}


RUNNING = ("active", "synced", False)
PAUSED = ("paused", "paused", True)


def _actions(X: dict, t: str) -> dict[str, int]:
    return {k: _describe(v)["num_actions"] for k, v in X[t]["tsids"].items()}


def test_08_suspension_and_archive_pause_a_clients_collection_schedules_and_only_reactivation_resumes_them(
        c, world, db, admin_engine):
    X = world
    with _worker(db):
        # both clients' four schedules fire on their own (no manual trigger)
        for t in W.clients:
            _wait(lambda: all(n >= 1 for n in _actions(X, t).values()), f"{t}: first scheduled fires")
            assert _states(c, X, t) == {"research": RUNNING, "knowledge": RUNNING}
        _wait(lambda: all(n >= 1 for n in _runs(admin_engine, A).values()), "A collected on schedule")

        # 1. suspension pauses A's schedules at once; B's keep running
        _status(c, A, "suspended", "Mission 41 LG finding 8 drill")
        assert _states(c, X, A) == {"research": PAUSED, "knowledge": PAUSED}
        assert _states(c, X, B) == {"research": RUNNING, "knowledge": RUNNING}
        time.sleep(3)  # a fire that had already started before the pause settles (it is refused anyway)
        a0, a_runs0, b0 = _actions(X, A), _runs(admin_engine, A), _actions(X, B)
        time.sleep(40)  # more than one 30 s interval
        assert _actions(X, A) == a0, (a0, _actions(X, A))  # nothing fired for the suspended client
        assert _runs(admin_engine, A) == a_runs0  # and nothing was collected
        _wait(lambda: all(_actions(X, B)[k] > b0[k] for k in b0), "B kept firing while A was suspended", 90)

        # 2. reactivation (the only way back) resumes them, and they fire again
        _status(c, A, "active", "Mission 41 LG finding 8 drill: reactivated")
        assert _states(c, X, A) == {"research": RUNNING, "knowledge": RUNNING}
        a1 = _actions(X, A)
        _wait(lambda: all(_actions(X, A)[k] > a1[k] for k in a1), "A fires again after reactivation")
        _wait(lambda: all(_runs(admin_engine, A)[k] > a_runs0[k] for k in a_runs0), "A collects again")

        # 3. archive pauses them for good: archived never becomes active again, and a re-sync keeps them paused
        _status(c, A, "suspended", "Mission 41 LG finding 8 drill: before archive")
        _status(c, A, "archived", "Mission 41 LG finding 8 drill: archived")
        for k, tsid in X[A]["tsids"].items():
            assert _describe(tsid)["paused"] is True, k
        cur = _ok(c.get(f"{CL}/{A}", headers=h("padmin1")))
        r = c.post(f"{P}/clients/{A}/status", headers=h("padmin1"),
                   json={"status": "active", "reason": "try to resume an archived client",
                         "expected_version": cur["version"]})
        assert r.status_code == 409 and r.json()["error_code"] == "INVALID_TRANSITION", r.text
        R.ResearchSchedules(db).sync(A, X[A]["brand"], [X[A]["rs"]])  # what any later source change would do
        KS.KnowledgeSchedules(db).sync(A, [X[A]["ks"]])
        for k, tsid in X[A]["tsids"].items():
            assert _describe(tsid)["paused"] is True, k
        a2 = _actions(X, A)
        b2 = _actions(X, B)
        time.sleep(35)
        assert _actions(X, A) == a2, (a2, _actions(X, A))
        _wait(lambda: all(_actions(X, B)[k] > b2[k] for k in b2), "B still fires after A's archive", 90)
        assert _states(c, X, B) == {"research": RUNNING, "knowledge": RUNNING}
