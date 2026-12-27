"""Mission 45 (T28, RL08): the two schedules of the Guardian on a real Temporal server. They start by themselves, a restart of the
core worker creates no second one, and what ended while no worker ran is found by the first pass after it."""

from __future__ import annotations

import asyncio
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pytest

from brain_nexus.core.guardian import checks as CH
from brain_nexus.tests.test_m45_guardian_db import c, people, two_clients  # noqa: F401
from brain_nexus.tests.test_m45_guardian_endings import approval, clean, job, now_of, sha  # noqa: F401
from brain_nexus.workflows import guardian_schedule as GS

A, B = "m45k", "m45l"
people(A, B)
QUEUE = f"proto-core-m45gt-{uuid.uuid4().hex[:10]}"


@pytest.fixture(scope="module")
def world(c):  # noqa: F811
    return two_clients(c, A, B)


async def _worker(db, during, seconds: float = 60) -> None:
    """The part of the core worker that belongs to the Guardian, until ``during`` is true."""
    from temporalio.worker import Worker

    from brain_nexus.workflows.worker import connect

    client, acts = await connect(), GS.GuardianActivities(lambda: db)
    with ThreadPoolExecutor(max_workers=2) as ex:
        async with Worker(client, task_queue=QUEUE, workflows=[GS.GuardianChecksWorkflow, GS.GuardianEndingsWorkflow]), \
                Worker(client, task_queue=f"{QUEUE}-approvals", activity_executor=ex, max_concurrent_activities=2,
                       activities=[acts.guardian_checks, acts.guardian_endings]):
            for _ in range(int(seconds * 5)):
                if during():
                    return
                await asyncio.sleep(0.2)
    raise AssertionError("the schedule did not do its work in time")


def test_both_schedules_run_by_themselves_and_go_on_after_a_restart(world, db, settings, admin_engine, monkeypatch):  # noqa: F811
    from brain_nexus.workflows.worker import connect

    ids = [f"m45gt-{n}-{uuid.uuid4().hex[:8]}" for n in ("checks", "endings")]
    monkeypatch.setattr(GS, "SCHEDULE_ID", ids[0])
    monkeypatch.setattr(GS, "ENDINGS_ID", ids[1])
    checks, begin = CH.Checks(db, settings), datetime.now(timezone.utc)

    async def ensure() -> list[str]:
        return await GS.ensure(await connect(), QUEUE)

    async def trigger_or_delete(delete: bool = False) -> None:
        client = await connect()
        for i in ids:
            h = client.get_schedule_handle(i)
            await (h.delete() if delete else h.trigger())

    def ran(last) -> bool:
        at = last()["at"]
        return bool(at and datetime.fromisoformat(at) >= begin)

    try:
        first = job(admin_engine, world, A, "PENDING", ap=approval(admin_engine, A, begin - timedelta(hours=1), sha("t1")))
        assert asyncio.run(ensure()) == ["created", "created"]
        asyncio.run(_worker(db, lambda: ran(checks.last_pass) and ran(checks.endings.last) and now_of(admin_engine, first)["state"] == "HELD"))
        # no worker runs; an approval ends meanwhile. The worker comes back and sets the same two schedules again.
        later = job(admin_engine, world, A, "PENDING", ap=approval(admin_engine, A, begin - timedelta(minutes=1), sha("t2")))
        assert now_of(admin_engine, later)["state"] == "PENDING"
        assert asyncio.run(ensure()) == ["updated", "updated"]
        asyncio.run(trigger_or_delete())
        asyncio.run(_worker(db, lambda: now_of(admin_engine, later)["state"] == "HELD"))
        assert now_of(admin_engine, later)["last_code"] == "APPROVAL_EXPIRED"
    finally:
        asyncio.run(trigger_or_delete(delete=True))
