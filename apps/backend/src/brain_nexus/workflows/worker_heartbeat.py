"""Worker heartbeat as Temporal sees it (Mission 40 recovery, 2026-12-23; sandbox, pre-T00).

System health reported the constant ``"sandbox-in-api"`` even when the API dispatches to separate core, scheduler and
media worker processes (``BN_TEMPORAL_DISPATCH=queue``), so a stopped worker never showed on the dashboard. This
probe reads Temporal's own poller list for the three queues and reports how many distinct workers polled each one
recently. Missing data is "not reported", never a zero: when Temporal cannot be asked, the value says so; an empty
poller list that Temporal did return is a measured zero.

Bounded cost: one probe (every RPC under one deadline) at most every ``CACHE_S`` seconds per API process; dashboard
polling reads the cached value. ``/readyz`` never triggers it.
"""

from __future__ import annotations

import asyncio
import os
import threading
import time
from collections.abc import Callable
from typing import Any

ROLES = ("core", "scheduler", "media")
# Mission 48 (B-21, PROPOSED): workers that exist only where a person switched them on. The core worker learns of it by a value without any
# right (topology/compose.generation.yml, compose.publisher.yml, compose.research.yml). Switched on and not there is a fault; off is none.
SWITCHED = {"generation": ("BN_WATCH_WORKER_GENERATION", "BN_GENERATION_WORKER_ENABLED"), "publisher": ("BN_WATCH_WORKER_PUBLISHER", "BN_PUBLISHER_WORKER_ENABLED"),
            "research": ("BN_RESEARCH_COLLECTION", "BN_RESEARCH_WORKER_ENABLED")}
RECENT_S = 70.0  # a long poll lasts up to 60 s, so a live worker re-polls within this window
CACHE_S = 15.0
TIMEOUT_S = 2.0
IN_API = "sandbox-in-api"  # BN_TEMPORAL_DISPATCH=inprocess: the API process itself hosts the workers (accurate there)
NOT_REPORTED = "not reported (Temporal poller list unavailable)"


def summarize(dispatch: str, counts: dict[str, int] | None) -> tuple[str, bool | None]:
    """Pure. Returns (display value, all worker queues have a live poller); None = unknown (not reported)."""
    if dispatch != "queue":
        return IN_API, True
    if counts is None:
        return NOT_REPORTED, None
    roles = [*ROLES, *(r for r in counts if r not in ROLES)]
    parts = " ".join(f"{r}={int(counts.get(r, 0))}" for r in roles)
    missing = [r for r in roles if int(counts.get(r, 0)) <= 0]
    if missing:
        return f"queue workers: {parts} (no live poller: {', '.join(missing)})", False
    return f"queue workers: {parts}", True


async def live_pollers(client: Any, namespace: str, queues: dict[str, str], *, recent_s: float = RECENT_S,
                       now: float | None = None) -> dict[str, int]:
    """Distinct worker identities that polled each queue (workflow or activity tasks) within ``recent_s``."""
    from temporalio.api.enums.v1 import TaskQueueType
    from temporalio.api.taskqueue.v1 import TaskQueue
    from temporalio.api.workflowservice.v1 import DescribeTaskQueueRequest

    t = time.time() if now is None else now
    out: dict[str, int] = {}
    for role, q in queues.items():
        ids: set[str] = set()
        for tqt in (TaskQueueType.TASK_QUEUE_TYPE_WORKFLOW, TaskQueueType.TASK_QUEUE_TYPE_ACTIVITY):
            resp = await client.workflow_service.describe_task_queue(DescribeTaskQueueRequest(
                namespace=namespace, task_queue=TaskQueue(name=q), task_queue_type=tqt))
            for p in resp.pollers:
                seen = p.last_access_time.ToSeconds()
                if seen and t - seen <= recent_s:
                    ids.add(p.identity or f"unnamed-{tqt}-{len(ids)}")
        out[role] = len(ids)
    return out


def _queues() -> dict[str, str]:
    from brain_nexus.config.settings import load_worker_config
    from brain_nexus.workflows.automation.temporal_schedules import scheduler_queue_for

    wc = load_worker_config(for_api=False)
    more = {"generation": wc.generation_queue, "publisher": wc.publisher_queue, "research": (os.environ.get("BN_RESEARCH_QUEUE") or "proto-research").strip()}
    return {"core": wc.core_queue, "scheduler": scheduler_queue_for(wc.core_queue), "media": wc.media_queue,
            **{r: q for r, q in more.items() if any((os.environ.get(k) or "0").strip() == "1" for k in SWITCHED[r])}}


async def oldest_waiting(client: Any, namespace: str, queues: dict[str, str]) -> dict[str, float | None]:
    """Seconds that the oldest order has been waiting in each queue for a worker; None: Temporal did not say."""
    from temporalio.api.enums.v1 import TaskQueueType
    from temporalio.api.taskqueue.v1 import TaskQueue
    from temporalio.api.workflowservice.v1 import DescribeTaskQueueRequest

    out: dict[str, float | None] = {}
    for role, q in queues.items():
        ages: list[float] = []
        for tqt in (TaskQueueType.TASK_QUEUE_TYPE_WORKFLOW, TaskQueueType.TASK_QUEUE_TYPE_ACTIVITY):
            resp = await client.workflow_service.describe_task_queue(DescribeTaskQueueRequest(
                namespace=namespace, task_queue=TaskQueue(name=q), task_queue_type=tqt, report_stats=True))
            if resp.HasField("stats"):
                ages.append(resp.stats.approximate_backlog_age.ToTimedelta().total_seconds() if resp.stats.approximate_backlog_count else 0.0)
        out[role] = max(ages) if len(ages) == 2 else None
    return out


def queue_ages() -> dict[str, float | None] | None:
    """For the check of the Guardian, once per pass. None: this process does the work itself, or Temporal could not be asked."""
    try:
        return _ask(oldest_waiting) if _dispatch_mode() == "queue" else None
    except Exception:  # noqa: BLE001 - not reported, never zero
        return None


def _fetch_from_temporal() -> dict[str, int]:
    return _ask(live_pollers)


def _ask(what: Callable[[Any, str, dict[str, str]], Any]) -> Any:
    from brain_nexus.workflows.worker import connect

    queues = _queues()

    async def go() -> Any:
        client = await connect()
        return await what(client, client.namespace, queues)

    def run() -> Any:
        return asyncio.run(asyncio.wait_for(go(), TIMEOUT_S))

    try:
        asyncio.get_running_loop()
    except RuntimeError:  # the usual case: a sync route in the threadpool, no loop in this thread
        return run()
    box: dict[str, Any] = {}  # called from a running loop: probe on a helper thread, never nest event loops

    def worker() -> None:
        try:
            box["v"] = run()
        except BaseException as e:  # noqa: BLE001 - surfaced to the caller below
            box["e"] = e

    th = threading.Thread(target=worker, name="bn-worker-heartbeat", daemon=True)
    th.start()
    th.join(TIMEOUT_S + 1.0)
    if "v" in box:
        return box["v"]
    raise box.get("e") or TimeoutError("worker heartbeat probe timed out")


def _dispatch_mode() -> str:
    from brain_nexus.config.settings import load_worker_config

    return load_worker_config(for_api=False).dispatch


class HeartbeatProbe:
    """Caches the summary for ``cache_s``; one probe at a time; never raises (failure = not reported)."""

    def __init__(self, *, fetch: Callable[[], dict[str, int]] | None = None,
                 dispatch: Callable[[], str] | None = None, clock: Callable[[], float] = time.monotonic,
                 cache_s: float = CACHE_S):
        self._fetch = fetch or _fetch_from_temporal
        self._dispatch = dispatch or _dispatch_mode
        self._clock, self._cache_s = clock, cache_s
        self._lock = threading.Lock()
        self._cached: tuple[float, str, tuple[str, bool | None]] | None = None

    def read(self) -> tuple[str, bool | None]:
        try:
            mode = self._dispatch()
        except Exception:  # noqa: BLE001 - invalid worker settings: nothing to report
            return NOT_REPORTED, None
        if mode != "queue":
            return summarize(mode, None)
        with self._lock:
            now = self._clock()
            if self._cached is not None and self._cached[1] == mode and now - self._cached[0] < self._cache_s:
                return self._cached[2]
            try:
                counts: dict[str, int] | None = self._fetch()
            except Exception:  # noqa: BLE001 - Temporal down / TLS refused / timeout: not reported, never zero
                counts = None
            out = summarize(mode, counts)
            self._cached = (now, mode, out)
            return out
