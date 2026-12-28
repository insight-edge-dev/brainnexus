"""PublicationWorkflow: durable scheduling, retry and reconciliation of one publishing-engine job
(Mission 39 lane YT; sandbox, pre-T00). Temporal is the sole durable scheduler; the engine (``publishing.engine``)
decides everything else deterministically and every delivery still passes the sole gateway (``publishing.gate``).

Runs on the **publisher** queue (Mission 44; before: core), served by ``worker_main --role publisher``: the only worker
that may hold the token vault key and none of the others' work. Off by default (``BN_PUBLISHER_WORKER_ENABLED``).

Loop (bounded by ``max_rounds``):
  * sleep until ``not_before`` (durable timer), then ``publication_attempt``
  * ``FAILED_RETRYABLE`` -> durable sleep until ``next_attempt_at`` -> attempt again
  * ``RECONCILE_REQUIRED`` -> ``publication_reconcile`` (provider lookup, never a blind retry); still unresolved
    after ``reconcile_tries`` -> the workflow ends and a human resolves it
  * ``VIDEO_PROCESSING`` (Mission 44): the video exists and YouTube is not finished with it. The workflow waits and asks
    again (``processing_tries``, about 4 hours at most); the lookup then sets the cover of a Short and closes the job
  * a worker that dies stops heartbeating: the workflow does not start a second upload. It waits until the attempt is
    stale (``stale_wait_s``) and then asks the platform (``publication_reconcile``)
  * a date, or the time of a next try, that passed while no worker ran (more than ``LATE``) is not made up: the job is
    ``HELD`` (``DATE_PASSED``) until a person chooses a new time or starts it again
  * ``PUBLISHED`` / ``HELD`` / ``DENIED`` / ``FAILED_TERMINAL`` / ``CANCELLED`` -> end

Activities run as the machine principal ``system:publication-worker`` (role ``publisher``, brand scope): takeover
fences therefore always apply. Credentials: the token-encryption key must be present in the process that executes the
activity (``CREDENTIALS_NOT_IN_WORKER`` otherwise; non-retryable, job untouched). The core and media workers refuse to
start with it. In ``inprocess`` mode (development / test) the API process runs the workflow.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from temporalio import activity, workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError, ApplicationError

PUBLICATION_ACTIVITY_NAMES = frozenset({"publication_attempt", "publication_reconcile"})
HEARTBEAT_S, HEARTBEAT_TIMEOUT_S = 10.0, 60.0
LOOKUP = ("RECONCILE_REQUIRED", "DELIVERING")  # the outcome is not known (yet): look it up, never send again
PROCESSING = "VIDEO_PROCESSING"  # publishing.youtube.adapter.PROCESSING
MAX_PROCESSING_WAIT_S = 600.0
LATE = timedelta(minutes=15)  # as a missed run of an automation (``automation.temporal_schedules.SKIP_CATCHUP``)
DATE_PASSED = "DATE_PASSED"
FINAL = frozenset({"PUBLISHED", "HELD", "DENIED", "FAILED_TERMINAL", "CANCELLED"})


@dataclass
class PublicationInput:
    tenant_id: str
    brand_id: str
    job_id: str
    not_before: str | None = None  # ISO 8601 UTC
    max_rounds: int = 6
    reconcile_tries: int = 3
    reconcile_backoff_s: float = 60.0
    stale_wait_s: float = 960.0  # longer than the engine's STALE_DELIVERY
    processing_wait_s: float = 60.0
    processing_tries: int = 30


@dataclass
class PublicationStep:
    tenant_id: str
    brand_id: str
    job_id: str
    started_at: str | None = None  # when a person started it; a time before that is one this person has seen pass


@dataclass
class PublicationStepResult:
    state: str
    code: str | None
    next_attempt_at: str | None
    platform_ref: str | None


def _parse(ts: str | None) -> datetime | None:
    return datetime.fromisoformat(ts.replace("Z", "+00:00")) if ts else None


@workflow.defn(name="PublicationWorkflow")
class PublicationWorkflow:
    @workflow.run
    async def run(self, inp: PublicationInput) -> dict[str, Any]:
        opts: dict[str, Any] = {"start_to_close_timeout": timedelta(hours=6),  # a long video on a slow line
                                "heartbeat_timeout": timedelta(seconds=HEARTBEAT_TIMEOUT_S),
                                "retry_policy": RetryPolicy(maximum_attempts=1)}  # the engine owns retries
        nb = _parse(inp.not_before)
        # not ``start_time``: that is the first moment a worker had it
        step = PublicationStep(inp.tenant_id, inp.brand_id, inp.job_id, started_at=workflow.info().workflow_start_time.isoformat())
        if nb is not None and nb > workflow.now():
            await workflow.sleep((nb - workflow.now()).total_seconds())
        history: list[dict[str, Any]] = []
        res: PublicationStepResult | None = None
        for _ in range(max(1, inp.max_rounds)):
            res = await self._step("publication_attempt", step, opts)
            history.append({"step": "attempt", "state": res.state, "code": res.code})
            tries = waits = 0
            while res.state in LOOKUP and tries < inp.reconcile_tries:
                if res.code == PROCESSING and waits < inp.processing_tries:
                    waits += 1
                    await workflow.sleep(min(inp.processing_wait_s * waits, MAX_PROCESSING_WAIT_S))
                    res = await self._step("publication_reconcile", step, opts)
                    history.append({"step": "reconcile", "state": res.state, "code": res.code})
                    continue
                tries += 1
                if res.state == "DELIVERING":
                    await workflow.sleep(inp.stale_wait_s)
                res = await self._step("publication_reconcile", step, opts)
                history.append({"step": "reconcile", "state": res.state, "code": res.code})
                if res.state == "RECONCILE_REQUIRED":
                    await workflow.sleep(inp.reconcile_backoff_s * tries)
            if res.state in FINAL or res.state in LOOKUP:
                break
            if res.state == "FAILED_RETRYABLE":
                at = _parse(res.next_attempt_at)
                if at is not None and at > workflow.now():
                    await workflow.sleep((at - workflow.now()).total_seconds())
                continue
            break
        return {"job_id": inp.job_id, "state": res.state if res else None, "code": res.code if res else None,
                "platform_ref": res.platform_ref if res else None, "history": history}

    @staticmethod
    async def _step(name: str, step: PublicationStep, opts: dict[str, Any]) -> PublicationStepResult:
        try:
            return await workflow.execute_activity(name, step, result_type=PublicationStepResult, **opts)
        except ActivityError as e:
            if isinstance(e.cause, ApplicationError) and e.cause.non_retryable:
                raise  # refused before anything was sent (e.g. CREDENTIALS_NOT_IN_WORKER)
            return PublicationStepResult("DELIVERING", "WORKER_LOST", None, None)  # its outcome is not known


@contextmanager
def _alive() -> Iterator[None]:
    """Heartbeat from a side thread while the activity uploads."""
    import contextvars

    if not activity.in_activity():
        yield
        return
    stop = threading.Event()

    def beat() -> None:
        while not stop.wait(HEARTBEAT_S):
            activity.heartbeat()

    activity.heartbeat()
    t = threading.Thread(target=contextvars.copy_context().run, args=(beat,), name="publication-heartbeat", daemon=True)
    t.start()
    try:
        yield
    finally:
        stop.set()
        t.join(5)


def machine_principal(tenant_id: str, brand_id: str) -> Any:
    from brain_nexus.core.authz import Principal
    from brain_nexus.core.contracts import Scope

    return Principal(actor_id="system:publication-worker", roles=frozenset({"publisher"}),
                     scope=Scope(tenant_id=tenant_id, brand_id=brand_id, property_id=None), human=False)


class PublicationActivities:
    """Publisher-queue activities. ``services`` is injectable (tests); otherwise built lazily from settings."""

    def __init__(self, services: Any = None):
        self._services = services

    def _svc(self) -> Any:
        if self._services is None:
            from brain_nexus.config.settings import load_settings
            from brain_nexus.infra.db import Database
            from brain_nexus.publishing.engine.factory import build_services

            s = load_settings()
            self._services = build_services(Database(s.app_dsn()), s)
        return self._services

    def _run(self, fn: str, step: PublicationStep) -> PublicationStepResult:
        from brain_nexus.publishing.engine.service import EngineError

        svc = self._svc()
        if not svc.config.present("BN_YOUTUBE_TOKEN_KEY"):
            raise ApplicationError("the token-encryption key is not available in this worker process",
                                   type="CREDENTIALS_NOT_IN_WORKER", non_retryable=True)
        p = machine_principal(step.tenant_id, step.brand_id)
        try:
            with _alive():
                job = self._too_late(svc.engine, p, step) if fn == "execute" else None
                job = job or _when_due(lambda: getattr(svc.engine, fn)(p, step.job_id))
        except EngineError as e:
            if e.code in ("NOT_DUE", "RETRY_NOT_DUE"):
                at = (e.details or {}).get("not_before") or (e.details or {}).get("next_attempt_at")
                return PublicationStepResult("FAILED_RETRYABLE", e.code, at, None)
            if e.code == "RECONCILIATION_REQUIRED":
                return PublicationStepResult("RECONCILE_REQUIRED", e.code, None, None)
            if e.code == "DELIVERY_IN_PROGRESS":  # another worker holds the job, or an attempt is not stale yet
                return PublicationStepResult("DELIVERING", e.code, None, None)
            if e.code in ("JOB_CLOSED", "NOT_RECONCILABLE"):
                job = svc.engine.get(p, step.job_id)
                return PublicationStepResult(job["state"], job["last_code"], job["next_attempt_at"],
                                             job["platform_ref"])
            raise ApplicationError(e.message, type=e.code, non_retryable=True) from None
        return PublicationStepResult(job["state"], job["last_code"], job["next_attempt_at"], job["platform_ref"])

    @staticmethod
    def _too_late(engine: Any, p: Any, step: PublicationStep) -> dict[str, Any] | None:
        """Its date (or the time of its next try) is long over: held, not sent at whatever moment the worker comes back."""
        job = engine.get(p, step.job_id)
        started, date, retry = _parse(step.started_at), _parse(job["not_before"]), _parse(job["next_attempt_at"])
        if started is None or (retry is None and (date is None or date <= started)):
            return None  # nothing was to wait for: it goes as soon as a worker has it
        if engine.clock() - max(t for t in (started, date, retry) if t is not None) <= LATE:
            return None
        return engine.preflight_hold(p, step.job_id, DATE_PASSED, {"not_before": job["not_before"]})

    @activity.defn(name="publication_attempt")
    def publication_attempt(self, step: PublicationStep) -> PublicationStepResult:
        return self._run("execute", step)

    @activity.defn(name="publication_reconcile")
    def publication_reconcile(self, step: PublicationStep) -> PublicationStepResult:
        return self._run("reconcile", step)


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


NEARLY_DUE_S = 5.0


def _when_due(call: Any) -> Any:
    """The timer of the workflow follows the clock of the Temporal server. When that clock is a little ahead, the engine says
    "not due yet" and an immediate next round would use up the rounds of the job: the last seconds are waited for here."""
    from brain_nexus.publishing.engine.service import EngineError

    until = time.monotonic() + NEARLY_DUE_S
    while True:
        try:
            return call()
        except EngineError as e:
            at = _parse((e.details or {}).get("not_before") or (e.details or {}).get("next_attempt_at")) if e.code in (
                "NOT_DUE", "RETRY_NOT_DUE") else None
            left = (at - now_utc()).total_seconds() if at is not None else None
            if left is None or time.monotonic() + max(left, 0.0) >= until:
                raise
            time.sleep(max(left, 0.0) + 0.1)


__all__ = ["machine_principal", "PublicationWorkflow", "PublicationActivities", "PublicationInput", "PublicationStep",
           "PublicationStepResult", "PUBLICATION_ACTIVITY_NAMES"]
