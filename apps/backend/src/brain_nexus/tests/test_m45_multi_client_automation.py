"""Mission 45: four independent clients automated on one Temporal server at the same time.

The worker stops in the middle of a run and another one takes over; one client is suspended; a person takes a brand of
another client over and hands it back. The clients that nothing happened to go on, every run is carried out once, and no
run ever carries the settings of another client. The production itself is replaced by a recorder (its content is shown by
``test_m45_multi_client_content.py``), so this file needs few minutes. Throwaway Temporal and database, nothing published.
"""

from __future__ import annotations

import asyncio
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

import pytest
from sqlalchemy import text

from brain_nexus.core.clients import ClientError
from brain_nexus.scenarios import inprocess
from brain_nexus.tests import m41ld_support as S
from brain_nexus.tests import m43_automation_support as M
from brain_nexus.tests.m43_automation_support import AU, ok
from brain_nexus.workflows.automation import execution as X
from brain_nexus.workflows.automation import runs as AR
from brain_nexus.workflows.automation import temporal_schedules as TS

W = M.world("m45mc", 4)
STOPS, SUSPENDED, TAKEN, CALM = W.clients
QUEUE = f"proto-core-m45mc-{uuid.uuid4().hex[:10]}"
WISH = {STOPS: "Mention the savings diary.", SUSPENDED: "Mention the bread knife.", TAKEN: "Mention the yoga mat.", CALM: "Mention the bus pass."}
FORM = {STOPS: "whatsapp_educational", SUSPENDED: "whatsapp_educational", TAKEN: "youtube_short", CALM: "whatsapp_educational"}


class Recorder:
    """Stands in for the production. ``hold``: the next run of this client waits here until its worker is gone."""

    def __init__(self) -> None:
        self.done: list[tuple[str, str, str]] = []  # client, run, topic
        self.calls: list[tuple[str, str]] = []
        self.wrong: list[str] = []
        self.hold: str | None = None
        self.inside, self.gone = threading.Event(), threading.Event()

    @contextmanager
    def __call__(self, svc, app, principal, correlation_id=None):
        def ex(p, plan, row):
            cid, rid = row["tenant_id"], str(row["run_id"])
            said = (plan["context_only"]["content_instructions"] or {}).get("text") or ""
            if p.scope.tenant_id != cid or p.scope.brand_id != f"{cid}-one" or any(w in said for c, w in WISH.items() if c != cid) or WISH[cid] not in said:
                self.wrong.append(rid)
            self.calls.append((cid, rid))
            if self.hold == cid:
                self.hold = None
                self.inside.set()
                assert self.gone.wait(120)
                raise X.RunBusy("the worker stopped in the middle of the run")  # nothing of this attempt is stored
            self.done.append((cid, rid, plan["topic_hint"]))
            return {"run_status": "AWAITING_APPROVAL", "run_id": f"synthetic-{rid[:8]}"}
        yield ex


@pytest.fixture(scope="module")
def c(db, settings, tmp_path_factory):
    from brain_nexus.tests.conftest import TOKEN_TABLE

    mp, root = pytest.MonkeyPatch(), tmp_path_factory.mktemp("m45mc")
    for k, v in {"BN_PRODUCTION_RUNS_DIR": root / "runs", "BN_MEDIA_STORE_DIR": root / "media", "BN_PROVIDER_CONFIG": root / "absent.json",
                 "BN_TEMPORAL_CORE_QUEUE": QUEUE, "BN_AUTOMATION_TEMPORAL_SYNC": "1"}.items():
        mp.setenv(k, str(v))
    with inprocess.build_client(settings, db, {**TOKEN_TABLE, **W.table}) as client:
        S.onboard(client, W)
        client.rec = Recorder()
        mp.setattr(X, "runner_executor", client.rec)
        client.autos = {cid: M.automation(client, W, cid, FORM[cid], name=f"Requests of {cid}", event="content_request", content_instructions=WISH[cid])
                        for cid in W.clients}
        yield client
    mp.undo()


class Worker:
    """The core worker's automation part in a thread; ``stop`` ends it like a restart of the machine's service."""

    def __init__(self, c) -> None:
        self.c, self.halt, self.ready, self.failed = c, threading.Event(), threading.Event(), []
        self.t = threading.Thread(target=self._run, daemon=True)
        self.t.start()
        assert self.ready.wait(90) and not self.failed, self.failed

    def _run(self) -> None:
        from temporalio.worker import Worker as T

        from brain_nexus.workflows.worker import connect

        svc = self.c.app.state.sandbox
        sched = TS.AutomationSchedulerActivities(lambda: TS.SchedulerHost(svc=svc, app=self.c.app))
        act = AR.AutomationRunActivities(sched)

        async def main() -> None:
            client = await connect()
            with ThreadPoolExecutor(max_workers=6) as ex:
                async with T(client, task_queue=QUEUE, workflows=[AR.AutomationRunWorkflow]), \
                        T(client, task_queue=TS.scheduler_queue_for(QUEUE), activity_executor=ex, max_concurrent_activities=6,
                          activities=[sched.fire, act.execute, act.queue_event, act.continue_decided]):
                    self.ready.set()
                    while not self.halt.is_set():
                        await asyncio.sleep(0.1)

        try:
            asyncio.run(main())
        except Exception as e:  # noqa: BLE001
            self.failed.append(e)
            self.ready.set()

    def stop(self) -> None:
        self.halt.set()

    def ended(self) -> None:
        self.t.join(90)
        assert not self.t.is_alive()


def wait_for(what: str, probe, timeout: float = 150):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if got := probe():
            return got
        time.sleep(0.5)
    raise AssertionError(f"{what}: not within {timeout:.0f} s")


def ask(c, cid: str, topic: str, key: str) -> str:
    return M.request(c, W, f"{cid}-one:editor", f"{cid}-one", c.autos[cid], topic, key)


def status(c, cid: str, rid: str) -> tuple[str, str | None]:
    r = next(r for r in M.runs(c, W, cid, c.autos[cid]) if r["run_id"] == rid)
    return r["status"], r["error_code"]


def takeover(c, cid: str, what: str, body: dict) -> dict:
    return ok(c.post(f"{AU}/takeovers/{cid}-one/{what}", headers=W.h(f"{cid}:admin1"), json=body))


def test_four_clients_a_restart_a_suspension_and_a_takeover(c, admin_engine):
    before = _outside(admin_engine)
    rec = c.rec
    rec.hold = STOPS
    first = Worker(c)
    one = {cid: ask(c, cid, f"First subject of client {n}", "k1") for n, cid in enumerate(W.clients)}
    assert ask(c, CALM, "First subject of client 3", "k1") == one[CALM]  # the same request twice is one run
    assert rec.inside.wait(120)
    wait_for("the others while one hangs", lambda: {x for x, _, _ in rec.done} == {SUSPENDED, TAKEN, CALM})
    first.stop()  # the worker goes away in the middle of the first client's run
    rec.gone.set()
    first.ended()
    assert status(c, STOPS, one[STOPS])[0] == "running" and (STOPS, one[STOPS]) not in {(a, b) for a, b, _ in rec.done}

    # nobody works now: each client asks again, then one is suspended and a person takes over the brand of another
    two = {cid: ask(c, cid, f"Second subject of client {n}", "k2") for n, cid in enumerate(W.clients)}
    M.set_client(c, W, SUSPENDED, "suspended")
    took = takeover(c, TAKEN, "take", {"reason": "a person writes this week"})
    assert took["active"] and set(took["runs_held"]) == {one[TAKEN], two[TAKEN]}
    for cid in (SUSPENDED, TAKEN):
        with pytest.raises(ClientError):
            ask(c, cid, "Nothing new may start", "k3")

    second = Worker(c)
    try:
        wait_for("the interrupted and the waiting runs", lambda: {one[STOPS], two[STOPS], two[CALM]} <= {r for _, r, _ in rec.done})
        assert rec.calls.count((STOPS, one[STOPS])) == 2  # begun, interrupted, carried out by the second worker
        assert status(c, STOPS, one[STOPS])[0] == status(c, STOPS, two[STOPS])[0] == status(c, CALM, two[CALM])[0] == "awaiting_approval"
        assert status(c, TAKEN, two[TAKEN]) == ("held", "TAKEOVER_FENCED")
        assert two[SUSPENDED] not in {r for _, r in rec.calls}

        # handed back: old runs stay void, a new request runs again; the suspended client still stands still
        takeover(c, TAKEN, "release", {"expected_fence": took["fence"]})
        fresh = ask(c, TAKEN, "Third subject after the hand-back", "k4")
        wait_for("the run after the hand-back", lambda: fresh in {r for _, r, _ in rec.done})
        assert two[TAKEN] not in {r for _, r in rec.calls} and two[SUSPENDED] not in {r for _, r in rec.calls}
    finally:
        second.stop()
        second.ended()
    assert rec.wrong == []  # no run ever carried another client's scope or settings
    assert len(rec.done) == len({r for _, r, _ in rec.done})  # each run was carried out once
    with admin_engine.connect() as conn:
        n = conn.execute(text("SELECT count(*) FROM audit_log WHERE tenant_id = :t AND event::text LIKE '%automation.run_resumed%'"), {"t": STOPS}).scalar_one()
    assert n == 1 and _outside(admin_engine) == before


def test_no_client_sees_the_runs_or_the_automation_of_another(c):
    for cid in W.clients:
        for other in W.clients:
            if other != cid:
                assert c.get(f"{AU}/{c.autos[other]}", headers=W.h(f"{cid}-one:editor")).status_code in (403, 404)
                seen = c.get(f"{AU}/runs", headers=W.h(f"{cid}-one:editor"), params={"automation_id": c.autos[other]})
                assert seen.status_code in (403, 404) or seen.json()["items"] == []


def _outside(admin_engine) -> tuple[int, int]:
    with admin_engine.connect() as conn:
        return tuple(conn.execute(text(q)).scalar_one() for q in (
            "SELECT count(*) FROM provider_requests WHERE provider_id <> 'mock'", "SELECT count(*) FROM publish_records"))
