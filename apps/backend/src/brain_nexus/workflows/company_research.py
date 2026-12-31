"""The passes of the company research (Mission 48; PROPOSED ADR-0089, beyond RC4; pre-T00).

Temporal starts ``CompanyResearchPassWorkflow`` every minute on the queue of the research worker. A pass plans what is due (daily, weekly
and monthly looks, an opened budget, ended texts), then reads the waiting parts side by side, a few per client, until nothing waits or its time
is over. A pass that still runs is not started twice. The state that people see is in the database (``intelligence.jobs``): a worker that
stops in the middle loses the page it was reading and nothing else.

Module-level imports are stdlib + temporalio only: the workflow sandbox re-imports this module.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from datetime import timedelta
from typing import Any

from temporalio import activity, workflow
from temporalio.common import RetryPolicy

WORKFLOW_NAME, SCHEDULE_ID = "CompanyResearchPassWorkflow", "bn-company-research"
DUE, WAITING, BATCH = "company_research_due", "company_research_waiting", "company_research_batch"
PASS = timedelta(minutes=20)      # after this a pass takes nothing new; the next one goes on
MAX_BATCHES = 300                 # of one pass: the history of the workflow stays small
AT_ONCE = 4


@workflow.defn(name=WORKFLOW_NAME)
class CompanyResearchPassWorkflow:
    @workflow.run
    async def run(self, at_once: int = AT_ONCE) -> dict[str, Any]:
        quick = {"start_to_close_timeout": timedelta(minutes=2), "retry_policy": RetryPolicy(maximum_attempts=3)}
        out: dict[str, Any] = {"due": await workflow.execute_activity(DUE, **quick), "parts": 0, "failed": 0}
        end, open_, seen = workflow.now() + PASS, {}, 0
        while True:
            if workflow.now() < end and seen < MAX_BATCHES and len(open_) < at_once:
                for tenant, brand, batch in await workflow.execute_activity(WAITING, at_once * 3, **quick):
                    if batch not in open_ and len(open_) < at_once and seen < MAX_BATCHES:
                        seen += 1
                        open_[batch] = asyncio.create_task(self._batch(tenant, brand, batch))
            if not open_:
                break
            await workflow.wait_condition(lambda: any(t.done() for t in open_.values()))
            for b in [b for b, t in open_.items() if t.done()]:
                out["parts" if open_.pop(b).result() else "failed"] += 1
        out["finish"] = await workflow.execute_activity(DUE, **quick)
        return out

    async def _batch(self, tenant: str, brand: str, batch: str) -> bool:
        from temporalio.exceptions import ActivityError

        try:
            await workflow.execute_activity(BATCH, args=[tenant, brand, batch], start_to_close_timeout=timedelta(minutes=30), heartbeat_timeout=timedelta(seconds=90),
                                            retry_policy=RetryPolicy(maximum_attempts=2))
            return True
        except ActivityError:  # its lease ends and the part waits again: never the end of the pass
            return False


class CompanyResearchActivities:
    def __init__(self, db: Callable[[], Any], *, egress: Any = None, isolation: str = "subprocess", sleep: Callable[[float], None] | None = None):
        self._db, self._kw = db, {"egress": egress, "isolation": isolation, **({"sleep": sleep} if sleep else {})}  # the keywords: tests
        self._reader: Any = None

    def reader(self) -> Any:
        """One for the process: it remembers the rules of a site and when it was asked last."""
        from brain_nexus.config.settings import load_settings
        from brain_nexus.intelligence.reader import Reader

        if self._reader is None:
            self._reader = Reader(self._db(), load_settings(), **self._kw)
        return self._reader

    @activity.defn(name=DUE)
    def due(self) -> dict[str, int]:
        return self.reader().due()

    @activity.defn(name=WAITING)
    def waiting(self, limit: int) -> list[list[str]]:
        return [list(w) for w in self.reader().waiting(limit)]

    @activity.defn(name=BATCH)
    def batch(self, tenant: str, brand: str, batch: str) -> dict[str, Any]:
        from brain_nexus.workflows.media_activities import _heartbeat_while

        return _heartbeat_while(lambda: self.reader().work(tenant, brand, batch), 10.0, {"batch": batch})


def build_schedule(queue: str, at_once: int = AT_ONCE) -> Any:
    from temporalio.client import (Schedule, ScheduleActionStartWorkflow, ScheduleIntervalSpec, ScheduleOverlapPolicy, SchedulePolicy,
                                   ScheduleSpec, ScheduleState)

    return Schedule(action=ScheduleActionStartWorkflow(WORKFLOW_NAME, at_once, id=SCHEDULE_ID, task_queue=queue, execution_timeout=timedelta(minutes=90)),
                    spec=ScheduleSpec(intervals=[ScheduleIntervalSpec(every=timedelta(minutes=1))]),
                    policy=SchedulePolicy(overlap=ScheduleOverlapPolicy.SKIP, catchup_window=timedelta(minutes=5)), state=ScheduleState(note="company research, every minute"))


async def ensure(client: Any, queue: str, at_once: int = AT_ONCE) -> str:
    """Create or correct the schedule. A failure never stops the worker: the page then says that the research does not run."""
    from temporalio.client import ScheduleAlreadyRunningError, ScheduleUpdate

    sched = build_schedule(queue, at_once)
    try:
        try:
            await client.create_schedule(SCHEDULE_ID, sched, trigger_immediately=True)
            return "created"
        except ScheduleAlreadyRunningError:
            await client.get_schedule_handle(SCHEDULE_ID).update(lambda _i: ScheduleUpdate(schedule=sched))
            return "updated"
    except Exception:  # noqa: BLE001
        logging.getLogger("brain_nexus.research").exception("research schedule not set", extra={"event": "research_schedule_failed"})
        return "failed"


__all__ = ["BATCH", "CompanyResearchActivities", "CompanyResearchPassWorkflow", "DUE", "SCHEDULE_ID", "WAITING", "WORKFLOW_NAME", "build_schedule", "ensure"]
