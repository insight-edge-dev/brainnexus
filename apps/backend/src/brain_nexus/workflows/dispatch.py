"""API -> worker dispatch (Mission 37 lane A2, I-2; sandbox, pre-T00). Temporal is the sole durable scheduler.

One code path starts every API workflow, whatever the dispatch mode:

* the workflow id is deterministic (callers derive it from tenant + operation + idempotency key, see
  ``workflow_id_for``), so a duplicate request can never start a second execution;
* ``id_conflict_policy=USE_EXISTING``: a duplicate that arrives while the first run is still open *attaches* to it;
* ``id_reuse_policy=REJECT_DUPLICATE``: once the run has closed, the id can never be reused; a duplicate attaches to
  the closed run and reads its stored result (or its stored failure) instead of executing again;
* the request fingerprint travels in the workflow memo (``bn_request_sha256``); attaching to a run whose fingerprint
  differs raises ``DispatchConflict`` (same key, different request -> 409, never a silent wrong result).

``inprocess`` mode additionally runs a throwaway worker in the API process for the duration of the call (development
and test default). ``queue`` mode starts the workflow on the configured core queue and waits up to
``dispatch_timeout_s`` for the long-lived ``worker_main --role core`` process; on timeout the workflow keeps running and
the caller gets a retryable ``DispatchTimeout`` (a retry with the same key attaches to the same run).
"""

from __future__ import annotations

import asyncio
import hashlib
import re
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager, nullcontext
from datetime import timedelta
from typing import Any

from temporalio.client import Client, WorkflowHandle
from temporalio.common import WorkflowIDConflictPolicy, WorkflowIDReusePolicy
from temporalio.exceptions import WorkflowAlreadyStartedError

MEMO_REQUEST_SHA = "bn_request_sha256"
_SAFE = re.compile(r"[^A-Za-z0-9._-]")


class DispatchError(RuntimeError):
    retryable = True


class DispatchTimeout(DispatchError):
    """No worker produced a result in time. The workflow is still open; retrying with the same key attaches."""


class DispatchConflict(DispatchError):
    """The deterministic workflow id is held by a run for a *different* request (idempotency-key reuse)."""

    retryable = False


def workflow_id_for(kind: str, tenant_id: str, idempotency_key: str, request_sha256: str | None = None) -> str:
    """Deterministic, collision-resistant workflow id. ``kind`` is a short readable prefix (e.g. ``sandbox-content``).

    Tenant is part of the hash so the same key in two tenants never collides; the readable part never contains the
    raw key (keys are client-chosen and may carry anything)."""
    if not kind or _SAFE.search(kind):
        raise ValueError("kind must be [A-Za-z0-9._-]+")
    if not tenant_id or not idempotency_key:
        raise ValueError("tenant_id and idempotency_key are required")
    material = "\x1f".join([kind, tenant_id, idempotency_key, request_sha256 or ""])
    return f"{kind}-{hashlib.sha256(material.encode('utf-8')).hexdigest()[:40]}"


def inprocess_queue_for(workflow_id: str) -> str:
    """Throwaway in-process queue, stable per workflow id (``proto-`` prefix enforced by the worker factories)."""
    return f"proto-inprocess-{hashlib.sha256(workflow_id.encode('utf-8')).hexdigest()[:32]}"


async def _memo_sha(handle: WorkflowHandle) -> str | None:
    desc = await handle.describe()
    try:
        memo = await desc.memo()
    except Exception:  # noqa: BLE001 - an undecodable memo is treated as "no fingerprint"
        return None
    v = memo.get(MEMO_REQUEST_SHA)
    return v if isinstance(v, str) else None


async def start_or_attach(client: Client, run: Any, arg: Any, *, workflow_id: str, task_queue: str,
                          request_sha256: str | None = None,
                          execution_timeout: timedelta | None = None) -> WorkflowHandle:
    """Start ``run`` under ``workflow_id`` or attach to the existing run.

    Never starts a second execution for the same id (USE_EXISTING while open; REJECT_DUPLICATE once closed)."""
    memo = {MEMO_REQUEST_SHA: request_sha256} if request_sha256 else None
    try:
        handle = await client.start_workflow(
            run, arg, id=workflow_id, task_queue=task_queue, memo=memo, execution_timeout=execution_timeout,
            id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
            id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING)
    except WorkflowAlreadyStartedError:  # closed run + REJECT_DUPLICATE: attach to the stored outcome
        handle = client.get_workflow_handle(workflow_id)
    if request_sha256 is not None:
        held = await _memo_sha(handle)
        if held is not None and held != request_sha256:
            raise DispatchConflict(f"workflow id {workflow_id} belongs to a different request")
    return handle


async def dispatch(client: Client, run: Any, arg: Any, *, workflow_id: str, task_queue: str,
                   result_type: type | None = None, request_sha256: str | None = None,
                   timeout_s: float | None = None,
                   worker: Callable[[str], AbstractAsyncContextManager[Any]] | None = None) -> Any:
    """Start-or-attach, then wait for the result.

    ``worker`` (in-process mode only) builds a worker context for ``task_queue``; it is entered before the start so the
    run can execute here. In queue mode it is ``None`` and the long-lived worker on ``task_queue`` executes the run."""
    ctx = worker(task_queue) if worker is not None else nullcontext()
    async with ctx:
        handle = await start_or_attach(client, run, arg, workflow_id=workflow_id, task_queue=task_queue,
                                          request_sha256=request_sha256)
        h = client.get_workflow_handle(workflow_id, result_type=result_type) if result_type else handle
        try:
            if timeout_s is None:
                return await h.result()
            return await asyncio.wait_for(h.result(), timeout=timeout_s)
        except asyncio.TimeoutError:
            raise DispatchTimeout(f"no worker completed {workflow_id} on {task_queue} within {timeout_s:g}s") from None


def run_dispatch(run: Any, arg: Any, *, workflow_id: str, result_type: type | None,
                 request_sha256: str | None = None,
                 inprocess_worker: Callable[[Client, str], AbstractAsyncContextManager[Any]] | None = None) -> Any:
    """Synchronous entry for the API services. Mode and queue names come from ``load_worker_config``.

    ``inprocess_worker(client, queue)`` is used only in ``inprocess`` mode. Its queue is derived from the workflow id
    (``inprocess_queue_for``), so a retry after an API crash starts a worker on the *same* queue and the open run
    resumes instead of hanging on a queue nobody polls. In ``queue`` mode the workflow goes to the core queue."""
    from brain_nexus.config.settings import load_worker_config
    from brain_nexus.workflows.worker import connect

    wc = load_worker_config()

    async def _go() -> Any:
        client = await connect()
        if wc.dispatch == "queue" or inprocess_worker is None:
            return await dispatch(client, run, arg, workflow_id=workflow_id, task_queue=wc.core_queue,
                                  result_type=result_type, request_sha256=request_sha256,
                                  timeout_s=wc.dispatch_timeout_s)
        return await dispatch(client, run, arg, workflow_id=workflow_id, task_queue=inprocess_queue_for(workflow_id),
                              result_type=result_type, request_sha256=request_sha256,
                              worker=lambda q: inprocess_worker(client, q))

    return asyncio.run(_go())
