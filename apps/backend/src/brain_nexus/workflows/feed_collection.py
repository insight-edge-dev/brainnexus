"""One collection of an approved feed, carried out by the research worker (Mission 48, B-16; PROPOSED ADR-0089; pre-T00).

The API and the core worker have no way out to the internet, and they keep none. When collection is switched on (``BN_RESEARCH_COLLECTION=1``)
they hand a collection to the queue of the research worker, the one program that may ask a website. What may be read is decided there, again,
by the same code: this module moves the call and nothing else. A person's request keeps the name of that person, so that nobody
approves what they collected themselves.

Module-level imports are stdlib + temporalio only: the workflow sandbox re-imports this module.
"""

from __future__ import annotations

import asyncio
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from temporalio import activity, workflow
from temporalio.common import RetryPolicy

WORKFLOW_NAME, ACTIVITY_NAME = "FeedCollectionWorkflow", "feed_collect"
KINDS = ("knowledge", "knowledge_scheduled", "research", "research_scheduled")
WAIT_S = 60.0  # the page waits this long for the answer; the collection goes on after it


@dataclass
class FeedOrder:
    kind: str
    args: dict[str, Any] = field(default_factory=dict)


@dataclass
class FeedAnswer:
    run: dict[str, Any] | None = None
    refused: dict[str, Any] | None = None  # {"status", "code", "message"}: nothing was attempted


@workflow.defn(name=WORKFLOW_NAME)
class FeedCollectionWorkflow:
    @workflow.run
    async def run(self, order: FeedOrder) -> FeedAnswer:
        return await workflow.execute_activity(
            ACTIVITY_NAME, order, result_type=FeedAnswer, start_to_close_timeout=timedelta(minutes=10),
            retry_policy=RetryPolicy(initial_interval=timedelta(seconds=2), backoff_coefficient=2.0, maximum_attempts=3,
                                     non_retryable_error_types=["INPUT_INVALID"]))


class FeedActivities:
    def __init__(self, db: Callable[[], Any], egress: Any = None):
        self._db, self._egress = db, egress  # egress: tests only; None is the configured way out

    @activity.defn(name=ACTIVITY_NAME)
    def feed_collect(self, order: FeedOrder) -> FeedAnswer:
        from dataclasses import asdict

        from temporalio.exceptions import ApplicationError

        from brain_nexus.config.settings import load_settings
        from brain_nexus.core.clients import ClientError
        from brain_nexus.sandbox.intelligence_collect import CollectionRefused, CollectionRunner

        a = dict(order.args)
        if order.kind not in KINDS:
            raise ApplicationError(f"unknown kind of collection {order.kind[:40]!r}", type="INPUT_INVALID", non_retryable=True)
        try:
            if order.kind == "knowledge_scheduled":
                from brain_nexus.workflows.knowledge_schedules import KnowledgeFireRequest, KnowledgeSchedulerActivities

                return FeedAnswer(run=asdict(KnowledgeSchedulerActivities(self._db).fire(KnowledgeFireRequest(**a))))
            if order.kind == "research_scheduled":
                from brain_nexus.workflows.research_schedules import ResearchFireRequest, ResearchSchedulerActivities

                return FeedAnswer(run=asdict(ResearchSchedulerActivities(self._db).fire(ResearchFireRequest(**a))))
            if order.kind == "knowledge":
                from brain_nexus.sandbox.knowledge_acquisition import KnowledgeAcquisition

                level, tenant, source = a.pop("level"), a.pop("tenant_id"), a.pop("source_id")
                return FeedAnswer(run=KnowledgeAcquisition(self._db(), load_settings(), egress=self._egress).run(None, level, tenant, source, **a))
            return FeedAnswer(run=CollectionRunner(self._db(), egress=self._egress).run(**a))
        except (ClientError, CollectionRefused) as e:
            return FeedAnswer(refused={"status": e.status, "code": e.code, "message": e.message})


class HandOverFailed(RuntimeError):
    """The research worker did not take or finish it in time. Nothing is invented: the list of collections shows what happened."""


def hand_over(kind: str, args: dict[str, Any], *, key: str | None = None, wait_s: float = WAIT_S) -> FeedAnswer:
    """From the API: give it to the research worker and wait a while for the answer. The same key is the same collection."""
    from temporalio.common import WorkflowIDReusePolicy
    from temporalio.exceptions import WorkflowAlreadyStartedError

    from brain_nexus.config.settings import load_worker_config
    from brain_nexus.workflows.worker import connect

    wid = "bn-feed-" + (uuid.uuid5(uuid.NAMESPACE_URL, f"{kind}:{args.get('tenant_id')}:{args.get('source_id')}:{key}") if key else uuid.uuid4()).hex

    async def go() -> FeedAnswer:
        client = await asyncio.wait_for(connect(), 5)
        try:
            h = await client.start_workflow(WORKFLOW_NAME, FeedOrder(kind, args), id=wid, task_queue=load_worker_config(for_api=False).research_queue,
                                            execution_timeout=timedelta(minutes=40), id_reuse_policy=WorkflowIDReusePolicy.ALLOW_DUPLICATE, result_type=FeedAnswer)
        except WorkflowAlreadyStartedError:
            h = client.get_workflow_handle(wid, result_type=FeedAnswer)
        return await asyncio.wait_for(h.result(), wait_s)

    box: dict[str, Any] = {}

    def run() -> None:  # a thread of its own: this may be called where a loop runs already
        try:
            box["v"] = asyncio.run(go())
        except Exception as e:  # noqa: BLE001 - said below by its type
            box["e"] = e

    th = threading.Thread(target=run, name="bn-feed-hand-over", daemon=True)
    th.start()
    th.join(wait_s + 10)
    if "v" in box:
        return box["v"]
    raise HandOverFailed(type(box.get("e") or TimeoutError()).__name__)


__all__ = ["ACTIVITY_NAME", "FeedActivities", "FeedAnswer", "FeedCollectionWorkflow", "FeedOrder", "HandOverFailed", "WORKFLOW_NAME", "hand_over"]
