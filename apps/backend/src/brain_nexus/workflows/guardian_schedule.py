"""The Temporal schedules of the Guardian checks and of ended approvals and rights (Mission 45; sandbox, pre-T00).

``bn-guardian-checks`` starts one short workflow every few minutes; its one activity runs on the queue of
what follows a decision, so a full server still says that it is full. A pass that
still runs is not started twice. ``bn-guardian-endings`` does the same every minute for approvals and rights that ended; after an
outage its next pass finds everything that ended meanwhile; the same pass brings open corrections up to date. The core worker creates or corrects the schedule when it starts (``ensure``).

Module-level imports are stdlib + temporalio only: the workflow sandbox re-imports this module.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import timedelta
from typing import Any

from temporalio import activity, workflow
from temporalio.common import RetryPolicy

WORKFLOW_NAME, ACTIVITY_NAME, SCHEDULE_ID = "GuardianChecksWorkflow", "guardian_checks", "bn-guardian-checks"
ENDINGS_WORKFLOW, ENDINGS_ACTIVITY, ENDINGS_ID = "GuardianEndingsWorkflow", "guardian_endings", "bn-guardian-endings"


@workflow.defn(name=WORKFLOW_NAME)
class GuardianChecksWorkflow:
    @workflow.run
    async def run(self) -> dict[str, Any]:
        return await workflow.execute_activity(
            ACTIVITY_NAME, task_queue=f"{workflow.info().task_queue}-approvals", start_to_close_timeout=timedelta(minutes=15),
            heartbeat_timeout=timedelta(seconds=60), retry_policy=RetryPolicy(maximum_attempts=2))


@workflow.defn(name=ENDINGS_WORKFLOW)
class GuardianEndingsWorkflow:
    @workflow.run
    async def run(self) -> dict[str, Any]:
        return await workflow.execute_activity(
            ENDINGS_ACTIVITY, task_queue=f"{workflow.info().task_queue}-approvals", start_to_close_timeout=timedelta(minutes=10),
            heartbeat_timeout=timedelta(seconds=60), retry_policy=RetryPolicy(maximum_attempts=2))


class GuardianActivities:
    def __init__(self, db: Callable[[], Any]):
        self._db, self._checks = db, None
        self._day: Any = None  # the day whose plans are kept

    def _run(self, part: Callable[[Any], Callable[[], dict[str, Any]]]) -> dict[str, Any]:
        from brain_nexus.config.settings import load_settings
        from brain_nexus.core.guardian.checks import Checks
        from brain_nexus.workflows.media_activities import _heartbeat_while

        if self._checks is None:
            self._checks = Checks(self._db(), load_settings())
        return _heartbeat_while(part(self._checks), 5.0, {})

    @activity.defn(name=ACTIVITY_NAME)
    def guardian_checks(self) -> dict[str, Any]:
        return self._run(lambda c: c.run)

    @activity.defn(name=ENDINGS_ACTIVITY)
    def guardian_endings(self) -> dict[str, Any]:
        return self._run(lambda c: lambda: {**c.endings.run(), "corrections": self._corrections(), "daily_plans": self._daily_plans()})

    def _daily_plans(self) -> dict[str, int]:
        """The first pass of a day keeps what is to be done, for every brand. A brand that failed is tried again by the next pass."""
        from datetime import datetime, timezone

        from brain_nexus.config.settings import load_settings
        from brain_nexus.core.plan_records import PlanRecords

        day = datetime.now(timezone.utc).date()
        if self._day == day:
            return {}
        try:
            done = PlanRecords(self._db(), load_settings()).keep_all(day)
        except Exception:  # noqa: BLE001 - the ends of approvals and rights never wait for a list
            logging.getLogger("brain_nexus.plans").exception("daily plans not kept", extra={"event": "daily_plans_failed"})
            return {"failed": 1}
        if not done["failed"]:
            self._day = day
        return done

    def _corrections(self) -> dict[str, int]:
        """What happened to the posts of an open correction since the last pass, also after an outage. A brand that fails is an alert."""
        from brain_nexus.config.settings import load_settings
        from brain_nexus.core.corrections import Corrections
        from brain_nexus.core.guardian import alerts
        from brain_nexus.core.clients import operator_tenant

        db = self._db()
        done, op = Corrections(db, load_settings()).run(), operator_tenant()
        with db.scoped(op) as conn:
            alerts.settle(conn, op, "correction_sweep", [alerts.Finding(
                "correction_sweep", "correction.sweep_failed", "correction:sweep", "critical", "Open corrections are not followed",
                f"{done['failed']} of {done['brands']} brands failed. Nothing of the piece is sent while its correction is open.",
                "Look at the log of the core worker.", "/platform/guardian")] if done["failed"] else [], how="the pass runs again")
        return done


def build_schedule(core_queue: str, every_minutes: int, name: str = WORKFLOW_NAME, schedule_id: str = SCHEDULE_ID) -> Any:
    from temporalio.client import (Schedule, ScheduleActionStartWorkflow, ScheduleIntervalSpec, ScheduleOverlapPolicy, SchedulePolicy,
                                   ScheduleSpec, ScheduleState)

    return Schedule(action=ScheduleActionStartWorkflow(name, id=schedule_id, task_queue=core_queue,
                                                       execution_timeout=timedelta(minutes=40)),
                    spec=ScheduleSpec(intervals=[ScheduleIntervalSpec(every=timedelta(minutes=every_minutes))]),
                    policy=SchedulePolicy(overlap=ScheduleOverlapPolicy.SKIP, catchup_window=timedelta(minutes=5)),
                    state=ScheduleState(note=f"{name} every {every_minutes} min"))


async def ensure(client: Any, core_queue: str) -> list[str]:
    """Create or correct both schedules. A failure never stops the worker: the pages then say that the checks do not run."""
    from temporalio.client import ScheduleAlreadyRunningError, ScheduleUpdate

    from brain_nexus.core.guardian.checks import every_minutes

    done = []
    for name, sid, every in ((WORKFLOW_NAME, SCHEDULE_ID, every_minutes()), (ENDINGS_WORKFLOW, ENDINGS_ID, 1)):
        sched = build_schedule(core_queue, every, name, sid)
        try:
            try:
                await client.create_schedule(sid, sched, trigger_immediately=True)
                done.append("created")
            except ScheduleAlreadyRunningError:
                await client.get_schedule_handle(sid).update(lambda _i, s=sched: ScheduleUpdate(schedule=s))
                done.append("updated")
        except Exception:  # noqa: BLE001
            logging.getLogger("brain_nexus.guardian").exception("guardian schedule not set", extra={"event": "guardian_schedule_failed"})
            done.append("failed")
    return done


__all__ = ["ACTIVITY_NAME", "ENDINGS_ID", "GuardianActivities", "GuardianChecksWorkflow", "GuardianEndingsWorkflow", "SCHEDULE_ID", "WORKFLOW_NAME", "build_schedule", "ensure"]
