"""Worker factory (PROTOTYPE). Task queues must be prefixed ``proto-``."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from temporalio.client import Client
from temporalio.worker import Worker

from brain_nexus.config.settings import TASK_QUEUE_PREFIX, load_runtime_config
from brain_nexus.workflows.activities import ContentActivities
from brain_nexus.workflows.content_task import ContentTaskWorkflow


class WorkflowServerUnreachable(RuntimeError):
    """Temporal did not answer. The client library itself raises a bare ``RuntimeError`` for that, which names nothing."""


async def connect() -> Client:
    """The API-side Temporal client (queue dispatch, Schedules, media jobs, distributed renders).

    Mission 39 lane I: the same mTLS settings as the workers (``config.temporal_tls``): all three files or none,
    required in production, files checked in staging/production; a partial configuration fails closed."""
    import os

    from brain_nexus.config.temporal_tls import client_tls

    rc = load_runtime_config()  # BN_TEMPORAL_TARGET / BN_TEMPORAL_NAMESPACE via the central settings layer
    tls = client_tls(os.environ, rc.env)  # a wrong setting is its own error, not a server that does not answer
    try:
        return await Client.connect(rc.temporal_target, namespace=rc.temporal_namespace, tls=tls)
    except RuntimeError as e:
        raise WorkflowServerUnreachable(str(e)) from e


def build_worker(client: Client, task_queue: str, acts: ContentActivities, executor: ThreadPoolExecutor) -> Worker:
    if not task_queue.startswith(TASK_QUEUE_PREFIX):
        raise ValueError(f"task queue must start with {TASK_QUEUE_PREFIX!r}")
    return Worker(
        client,
        task_queue=task_queue,
        workflows=[ContentTaskWorkflow],
        activities=[acts.reserve_spend, acts.generate_draft, acts.request_approval],
        activity_executor=executor,
    )
