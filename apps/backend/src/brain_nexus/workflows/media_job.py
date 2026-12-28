"""MediaJobWorkflow: one durable media job across the core and media queues (Mission 38 lane B; sandbox, pre-T00).

Runs on the **core** queue (registered on the core worker, or on the API's throwaway in-process worker in
``inprocess`` mode):

    media_job_execute        (task_queue = media queue: FFmpeg / Pillow on the media worker; heartbeat_timeout;
                              retried on another worker after a crash; WAIT_CANCELLATION_COMPLETED so FFmpeg is
                              killed before the job is marked CANCELLED)
    core_media_job_finalize  (core queue: media_jobs row -> SUCCEEDED | FAILED | CANCELLED, media_assets registration)

The media activity is scheduled with an explicit ``task_queue`` from the workflow input (filled by the API side from
``load_worker_config().media_queue``; a workflow never reads the environment). Retry policy: idempotent renders only
(``media_job_execute`` commits atomically and reuses a valid commit record), bounded attempts, deterministic refusals
non-retryable (``media_jobs.NON_RETRYABLE``).
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from temporalio import activity, workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError, ApplicationError, CancelledError, TimeoutError

with workflow.unsafe.imports_passed_through():
    from brain_nexus.media.media_jobs import NON_RETRYABLE
    from brain_nexus.workflows.media_activities import MediaJobExecInput, MediaJobExecResult

CORE_MEDIA_JOB_ACTIVITY_NAMES = frozenset({"core_media_job_finalize"})


@dataclass
class MediaJobInput:
    exec: MediaJobExecInput
    media_queue: str
    start_to_close_s: float
    heartbeat_timeout_s: float = 30.0
    max_attempts: int = 3


@dataclass
class FinalizeInput:
    job_id: str
    attempt: int
    tenant_id: str
    brand_id: str
    state: str
    actor_id: str
    output: dict[str, Any] | None = None
    output_sha256: str | None = None
    outputs: list[str] = field(default_factory=list)
    error_code: str | None = None
    error_detail: str | None = None
    activity_attempts: int = 0
    worker_identity: str | None = None
    reused: bool = False


def _failure(e: BaseException) -> tuple[str, str, Any]:
    cause = e.cause if isinstance(e, ActivityError) else e
    while isinstance(cause, ActivityError) and cause.cause is not None:
        cause = cause.cause
    if isinstance(cause, ApplicationError):
        details = list(cause.details) if cause.details else None
        return (cause.type or "MEDIA_JOB_ERROR"), str(cause.message)[:600], details
    if isinstance(cause, TimeoutError):
        return "ACTIVITY_TIMEOUT", f"media activity timed out ({cause.type})", None
    return "MEDIA_JOB_ERROR", f"{type(cause).__name__}: {cause}"[:600], None


@workflow.defn(name="MediaJobWorkflow")
class MediaJobWorkflow:
    @workflow.run
    async def run(self, inp: MediaJobInput) -> dict[str, Any]:
        x = inp.exec
        base = {"job_id": x.job_id, "attempt": x.attempt, "tenant_id": x.tenant_id, "brand_id": x.brand_id,
                "actor_id": "core-worker:media-job"}
        try:
            res: MediaJobExecResult = await workflow.execute_activity(
                "media_job_execute", x, result_type=MediaJobExecResult, task_queue=inp.media_queue,
                start_to_close_timeout=timedelta(seconds=inp.start_to_close_s),
                heartbeat_timeout=timedelta(seconds=inp.heartbeat_timeout_s),
                cancellation_type=workflow.ActivityCancellationType.WAIT_CANCELLATION_COMPLETED,
                retry_policy=RetryPolicy(initial_interval=timedelta(milliseconds=500), backoff_coefficient=1.5,
                                         maximum_attempts=inp.max_attempts,
                                         non_retryable_error_types=list(NON_RETRYABLE)))
            fin = FinalizeInput(**base, state="SUCCEEDED", output={"result": res.result, "reused": res.reused},
                                output_sha256=res.output_sha256, outputs=list(res.outputs),
                                activity_attempts=res.activity_attempt, worker_identity=res.worker_identity,
                                reused=res.reused)
        except asyncio.CancelledError:
            fin = FinalizeInput(**base, state="CANCELLED", error_code="CANCELLED",
                                error_detail="cancelled by request; FFmpeg processes of the job were killed")
        except ActivityError as e:
            if isinstance(e.cause, CancelledError):
                fin = FinalizeInput(**base, state="CANCELLED", error_code="CANCELLED",
                                    error_detail="cancelled by request; FFmpeg processes of the job were killed")
            else:
                code, detail, details = _failure(e)
                fin = FinalizeInput(**base, state="FAILED", error_code=code, error_detail=detail,
                                    output={"error": {"code": code, "detail": detail, "details": details}})
        return await workflow.execute_activity(
            "core_media_job_finalize", fin, result_type=dict, start_to_close_timeout=timedelta(seconds=60),
            retry_policy=RetryPolicy(initial_interval=timedelta(milliseconds=200), maximum_attempts=10))


class MediaJobCore:
    """Core-side activities (database + shared store for the media_assets registration)."""

    def __init__(self, db: Any):
        self.db = db

    @activity.defn(name="core_media_job_finalize")
    def core_media_job_finalize(self, fin: FinalizeInput) -> dict[str, Any]:
        from brain_nexus.media import asset_roles
        from brain_nexus.media import media_jobs as mj

        st = mj.MediaJobStore(self.db)
        row = st.finalize(fin.tenant_id, fin.brand_id, fin.job_id, fin.attempt, state=fin.state, output=fin.output,
                          output_sha256=fin.output_sha256, output_assets=fin.outputs, error_code=fin.error_code,
                          error_detail=fin.error_detail, activity_attempts=fin.activity_attempts,
                          worker_identity=fin.worker_identity, reused=fin.reused, actor=fin.actor_id)
        if row is None:
            raise ApplicationError("media job not found in its tenant scope", type="JOB_NOT_FOUND", non_retryable=True)
        registered = 0
        # Mission 41 lane B: the core worker registers from the credential-free index view (Cloudinary backend)
        store = mj.job_store(db=self.db, index_only=True) if fin.state == "SUCCEEDED" and fin.outputs else None
        if store is not None:  # the same backend the media worker committed into (local volume or S3)
            # an output made from real provider media is registered by the person who asked for it (the API call that
            # waits for this job): a worker is no human actor, and the registry refuses it (migration 0041 guard)
            mine = [s for s in fin.outputs if store.head(fin.tenant_id, fin.brand_id, s).provenance.synthetic]
            registered = mj.register_outputs(self.db, store, fin.tenant_id, fin.brand_id, mine,
                                             actor_id=row["created_by"], run=row["correlation_id"],
                                             roles=asset_roles.roles_of(((fin.output or {}).get("result") or {}).get("assets") or []))
        return {**mj.view(row), "registered_assets": registered}

