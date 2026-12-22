"""PublicationWorkflow: durable scheduling, retry and reconciliation of one publishing-engine job
(Mission 39 lane YT; sandbox, pre-T00). Temporal is the sole durable scheduler; the engine (``publishing.engine``)
decides everything else deterministically and every delivery still passes the sole gateway (``publishing.gate``).

Runs on the **core** queue (activities ``publication_attempt`` / ``publication_reconcile``). With the mock transport
an attempt is light (no rendering, no FFmpeg), so it belongs on core per the queue rule; a real upload streams the
asset in chunks from the media store and also stays on core (I/O-bound, bounded chunk size).

Loop (bounded by ``max_rounds``):
  * sleep until ``not_before`` (durable timer), then ``publication_attempt``
  * ``FAILED_RETRYABLE`` -> durable sleep until ``next_attempt_at`` -> attempt again
  * ``RECONCILE_REQUIRED`` -> ``publication_reconcile`` (provider lookup, never a blind retry); still unresolved
    after ``reconcile_tries`` -> the workflow ends and a human resolves it
  * ``PUBLISHED`` / ``HELD`` / ``DENIED`` / ``FAILED_TERMINAL`` / ``CANCELLED`` -> end

Activities run as the machine principal ``system:publication-worker`` (role ``publisher``, brand scope): takeover
fences therefore always apply. Credentials: the token-encryption key must be present in the process that executes the
activity. The long-lived core worker refuses publish credentials in its environment (``worker_main``), so in
``queue`` mode an attempt ends with ``CREDENTIALS_NOT_IN_WORKER`` (non-retryable, job untouched) until a dedicated
publisher worker role exists (PROPOSED); in ``inprocess`` mode (development / test) the API process runs it.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from temporalio import activity, workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ApplicationError

PUBLICATION_ACTIVITY_NAMES = frozenset({"publication_attempt", "publication_reconcile"})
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


@dataclass
class PublicationStep:
    tenant_id: str
    brand_id: str
    job_id: str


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
        step = PublicationStep(inp.tenant_id, inp.brand_id, inp.job_id)
        opts: dict[str, Any] = {"start_to_close_timeout": timedelta(minutes=30),
                                "retry_policy": RetryPolicy(maximum_attempts=1)}  # the engine owns retries
        nb = _parse(inp.not_before)
        if nb is not None and nb > workflow.now():
            await workflow.sleep((nb - workflow.now()).total_seconds())
        history: list[dict[str, Any]] = []
        res: PublicationStepResult | None = None
        for _ in range(max(1, inp.max_rounds)):
            res = await workflow.execute_activity("publication_attempt", step, result_type=PublicationStepResult,
                                                  **opts)
            history.append({"step": "attempt", "state": res.state, "code": res.code})
            tries = 0
            while res.state == "RECONCILE_REQUIRED" and tries < inp.reconcile_tries:
                tries += 1
                res = await workflow.execute_activity("publication_reconcile", step,
                                                      result_type=PublicationStepResult, **opts)
                history.append({"step": "reconcile", "state": res.state, "code": res.code})
                if res.state == "RECONCILE_REQUIRED":
                    await workflow.sleep(inp.reconcile_backoff_s * tries)
            if res.state in FINAL or res.state == "RECONCILE_REQUIRED":
                break
            if res.state == "FAILED_RETRYABLE":
                at = _parse(res.next_attempt_at)
                if at is not None and at > workflow.now():
                    await workflow.sleep((at - workflow.now()).total_seconds())
                continue
            break
        return {"job_id": inp.job_id, "state": res.state if res else None, "code": res.code if res else None,
                "platform_ref": res.platform_ref if res else None, "history": history}


class PublicationActivities:
    """Core-queue activities. ``services`` is injectable (tests); otherwise built lazily from settings."""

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

    @staticmethod
    def _principal(step: PublicationStep):
        from brain_nexus.core.authz import Principal
        from brain_nexus.core.contracts import Scope

        return Principal(actor_id="system:publication-worker", roles=frozenset({"publisher"}),
                         scope=Scope(tenant_id=step.tenant_id, brand_id=step.brand_id, property_id=None), human=False)

    def _run(self, fn: str, step: PublicationStep) -> PublicationStepResult:
        from brain_nexus.publishing.engine.service import EngineError

        svc = self._svc()
        if not svc.config.present("BN_YOUTUBE_TOKEN_KEY"):
            raise ApplicationError("the token-encryption key is not available in this worker process",
                                   type="CREDENTIALS_NOT_IN_WORKER", non_retryable=True)
        p = self._principal(step)
        try:
            job = getattr(svc.engine, fn)(p, step.job_id)
        except EngineError as e:
            if e.code in ("NOT_DUE", "RETRY_NOT_DUE"):
                at = (e.details or {}).get("not_before") or (e.details or {}).get("next_attempt_at")
                return PublicationStepResult("FAILED_RETRYABLE", e.code, at, None)
            if e.code == "RECONCILIATION_REQUIRED":
                return PublicationStepResult("RECONCILE_REQUIRED", e.code, None, None)
            if e.code in ("JOB_CLOSED", "NOT_RECONCILABLE"):
                job = svc.engine.get(p, step.job_id)
                return PublicationStepResult(job["state"], job["last_code"], job["next_attempt_at"],
                                             job["platform_ref"])
            raise ApplicationError(e.message, type=e.code, non_retryable=True) from None
        return PublicationStepResult(job["state"], job["last_code"], job["next_attempt_at"], job["platform_ref"])

    @activity.defn(name="publication_attempt")
    def publication_attempt(self, step: PublicationStep) -> PublicationStepResult:
        return self._run("execute", step)

    @activity.defn(name="publication_reconcile")
    def publication_reconcile(self, step: PublicationStep) -> PublicationStepResult:
        return self._run("reconcile", step)


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


__all__ = ["PublicationWorkflow", "PublicationActivities", "PublicationInput", "PublicationStep",
           "PublicationStepResult", "PUBLICATION_ACTIVITY_NAMES"]
