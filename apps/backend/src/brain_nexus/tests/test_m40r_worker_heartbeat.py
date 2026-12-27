"""Mission 40 recovery: system health reports a MEASURED worker heartbeat, not a constant (sandbox, pre-T00).

Before, ``worker_heartbeat`` was always ``"sandbox-in-api"``, even with ``BN_TEMPORAL_DISPATCH=queue`` and every worker
stopped. Now it is Temporal's own poller list for the core, scheduler and media queues. Missing data is "not
reported", never zero. The real-Temporal test uses the throwaway Temporal of ``./dev.sh test backend`` and unique
queue names, so nothing crosses into other tests.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from temporalio import activity

from brain_nexus.app import create_app
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.workflows import worker_heartbeat as wh


@activity.defn(name="m40r_heartbeat_noop")
def _noop() -> str:
    return "ok"


@pytest.fixture
def client(db, settings):
    token = uuid.uuid4().hex + uuid.uuid4().hex  # a platform administrator reads the parts (Mission 45)
    return TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator({token: {
        "actor_id": "actor-m40r-platform", "roles": ["platform_admin"], "tenant_id": "platform-operator", "brand_id": None,
        "human": True}})), headers={"Authorization": f"Bearer {token}"})


def test_summary_names_each_worker_queue_and_never_invents_a_zero():
    assert wh.summarize("inprocess", None) == (wh.IN_API, True)
    assert wh.summarize("queue", None) == (wh.NOT_REPORTED, None)
    assert wh.summarize("queue", {"core": 1, "scheduler": 1, "media": 2}) == (
        "queue workers: core=1 scheduler=1 media=2", True)
    value, alive = wh.summarize("queue", {"core": 1, "scheduler": 0, "media": 0})
    assert alive is False and value.endswith("(no live poller: scheduler, media)")


def test_probe_is_cached_bounded_and_reports_a_failure_as_not_reported():
    calls: list[float] = []
    now = [100.0]

    def fetch() -> dict[str, int]:
        calls.append(now[0])
        if len(calls) == 2:
            raise TimeoutError("temporal unreachable")
        return {"core": 1, "scheduler": 1, "media": 1}

    p = wh.HeartbeatProbe(fetch=fetch, dispatch=lambda: "queue", clock=lambda: now[0], cache_s=15)
    assert p.read()[1] is True and len(calls) == 1
    now[0] += 5
    assert p.read()[1] is True and len(calls) == 1  # dashboard polling reads the cache: no RPC
    now[0] += 11
    assert p.read() == (wh.NOT_REPORTED, None) and len(calls) == 2  # stale: one re-probe; failure is not a zero
    now[0] += 1
    assert p.read() == (wh.NOT_REPORTED, None) and len(calls) == 2  # the failure is cached too (bounded RPCs)
    inproc = wh.HeartbeatProbe(fetch=lambda: pytest.fail("no RPC when the API hosts the workers"),
                               dispatch=lambda: "inprocess")
    assert inproc.read() == (wh.IN_API, True)
    broken = wh.HeartbeatProbe(fetch=lambda: pytest.fail("unreachable"), dispatch=lambda: (_ for _ in ()).throw(
        ValueError("BN_TEMPORAL_DISPATCH invalid")))
    assert broken.read() == (wh.NOT_REPORTED, None)


def test_system_health_shows_a_stopped_worker_and_readyz_never_waits_on_the_probe(client, monkeypatch):
    svc = client.app.state.sandbox
    monkeypatch.setenv("BN_TEMPORAL_DISPATCH", "inprocess")
    assert client.get("/sandbox/v1/system/health").json()["worker_heartbeat"] == wh.IN_API

    calls: list[int] = []

    def fetch() -> dict[str, int]:
        calls.append(1)
        return {"core": 1, "scheduler": 1, "media": 0}

    svc._worker_probe = wh.HeartbeatProbe(fetch=fetch, dispatch=lambda: "queue")
    client.get("/readyz")
    assert calls == []  # readiness is database + Temporal only
    body = client.get("/sandbox/v1/system/health").json()
    assert calls == [1]
    assert body["status"] == "degraded"
    assert body["worker_heartbeat"] == "queue workers: core=1 scheduler=1 media=0 (no live poller: media)"


def test_live_pollers_measure_a_real_worker_on_the_throwaway_temporal(monkeypatch):
    from temporalio.worker import Worker

    from brain_nexus.workflows.worker import connect

    core = f"proto-core-m40r-hb-{uuid.uuid4().hex[:12]}"
    media = f"proto-media-m40r-hb-{uuid.uuid4().hex[:12]}"  # nobody polls it
    monkeypatch.setenv("BN_TEMPORAL_DISPATCH", "queue")
    monkeypatch.setenv("BN_TEMPORAL_CORE_QUEUE", core)
    monkeypatch.setenv("BN_TEMPORAL_MEDIA_QUEUE", media)

    async def go() -> tuple[dict[str, int], tuple[str, bool | None]]:
        client = await connect()
        with ThreadPoolExecutor(2) as ex:
            async with Worker(client, task_queue=core, activities=[_noop], activity_executor=ex):
                counts: dict[str, int] = {}
                deadline = time.monotonic() + 30
                while time.monotonic() < deadline:
                    counts = await wh.live_pollers(client, client.namespace, {"core": core, "media": media})
                    if counts["core"] >= 1:
                        break
                    await asyncio.sleep(0.5)
                # the production path from inside a running loop (helper thread, no nested event loop)
                summary = wh.HeartbeatProbe(cache_s=0).read()
        return counts, summary

    counts, (value, alive) = asyncio.run(go())
    assert counts == {"core": 1, "media": 0}
    assert alive is False
    assert value == "queue workers: core=1 scheduler=0 media=0 (no live poller: scheduler, media)"
