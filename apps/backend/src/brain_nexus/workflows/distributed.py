"""DistributedRenderWorkflow: one workflow that crosses the core and media queues (Mission 37 lane A2; sandbox, pre-T00).

Runs on the **core** queue (registered only on the core worker):

  core_plan_render (core queue)  ->  media_render_clip (task_queue = media queue, heartbeat_timeout)
                                 ->  core_accept_render (core queue)

* The media activity is scheduled with an explicit ``task_queue`` taken from the workflow input (filled by the API side
  from ``load_worker_config().media_queue``; a workflow must not read the environment), so FFmpeg never runs on a core
  worker. The core worker cannot execute it anyway: ``worker_main`` refuses to register media activities there.
* ``heartbeat_timeout`` (default ``BN_WORKER_HEARTBEAT_TIMEOUT_S``) lets Temporal notice a dead media worker and retry
  the activity on another one; ``media_render_clip`` is idempotent per ``render_key`` so a retry never renders twice
  once the output is durable.
* Each activity reports the role and process id that ran it; the result is synthetic and the clip is never published
  (``publish: BLOCKED``). Nothing here calls a provider or touches the database.
"""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from temporalio import activity, workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ApplicationError

with workflow.unsafe.imports_passed_through():
    from brain_nexus.workflows.media_activities import RenderClipInput, RenderClipResult

CORE_RENDER_ACTIVITY_NAMES = frozenset({"core_plan_render", "core_accept_render"})


@dataclass
class DistributedRenderInput:
    tenant_id: str
    brand_id: str
    idempotency_key: str
    correlation_id: str
    headline: str
    media_queue: str
    duration_ms: int = 1500
    heartbeat_s: float = 2.0
    heartbeat_timeout_s: float = 30.0
    media_start_to_close_s: float = 300.0
    media_max_attempts: int = 5
    inject: dict[str, Any] | None = None  # test-only, forwarded to the media activity (honoured only when BN_ENV=test)


@dataclass
class RenderPlan:
    render_key: str
    headline: str
    duration_ms: int
    worker_role: str
    worker_pid: int


@dataclass
class RenderAcceptance:
    status: str
    worker_role: str
    worker_pid: int
    reason: str | None = None


@dataclass
class DistributedRenderResult:
    status: str
    render_key: str
    media: RenderClipResult
    plan_pid: int
    accept_pid: int
    ran_on: dict[str, str] = field(default_factory=dict)  # activity -> role
    synthetic: bool = True
    publish: str = "BLOCKED"


def render_key_for(tenant_id: str, brand_id: str, idempotency_key: str) -> str:
    return hashlib.sha256("\x1f".join(["bn-render", tenant_id, brand_id, idempotency_key]).encode()).hexdigest()[:40]


@activity.defn(name="core_plan_render")
def core_plan_render(inp: DistributedRenderInput) -> RenderPlan:
    """Deterministic validation + render key (never an LLM). Rejects input the media worker must not receive."""
    if not inp.tenant_id or not inp.brand_id or not inp.idempotency_key:
        raise ApplicationError("tenant_id, brand_id and idempotency_key are required", type="INPUT_INVALID",
                               non_retryable=True)
    headline = " ".join(inp.headline.split())[:120]
    if not headline:
        raise ApplicationError("headline is required", type="INPUT_INVALID", non_retryable=True)
    if not (500 <= inp.duration_ms <= 10_000):
        raise ApplicationError("duration_ms must be 500..10000", type="INPUT_INVALID", non_retryable=True)
    return RenderPlan(render_key=render_key_for(inp.tenant_id, inp.brand_id, inp.idempotency_key), headline=headline,
                      duration_ms=inp.duration_ms, worker_role="core", worker_pid=os.getpid())


@activity.defn(name="core_accept_render")
def core_accept_render(plan: RenderPlan, media: RenderClipResult) -> RenderAcceptance:
    """Core-side acceptance of the media result: deterministic checks only; nothing is stored or published."""
    me = {"worker_role": "core", "worker_pid": os.getpid()}
    if media.render_key != plan.render_key:
        return RenderAcceptance(status="REJECTED", reason="render key mismatch", **me)
    if media.status != "RENDERED":
        return RenderAcceptance(status="RENDERER_UNAVAILABLE", reason=media.reason, **me)
    if not media.synthetic or media.publish != "BLOCKED":
        return RenderAcceptance(status="REJECTED", reason="media result must be synthetic and unpublishable", **me)
    if not media.sha256 or len(media.sha256) != 64 or media.bytes <= 0:
        return RenderAcceptance(status="REJECTED", reason="media result carries no valid output digest", **me)
    return RenderAcceptance(status="RENDERED_PENDING_REVIEW", **me)


@workflow.defn(name="DistributedRenderWorkflow")
class DistributedRenderWorkflow:
    @workflow.run
    async def run(self, inp: DistributedRenderInput) -> DistributedRenderResult:
        short = RetryPolicy(initial_interval=timedelta(milliseconds=200), maximum_attempts=3,
                            non_retryable_error_types=["INPUT_INVALID"])
        plan: RenderPlan = await workflow.execute_activity(
            core_plan_render, inp, start_to_close_timeout=timedelta(seconds=30), retry_policy=short)
        media: RenderClipResult = await workflow.execute_activity(
            "media_render_clip",
            RenderClipInput(render_key=plan.render_key, tenant_id=inp.tenant_id, brand_id=inp.brand_id,
                            correlation_id=inp.correlation_id, headline=plan.headline, duration_ms=plan.duration_ms,
                            heartbeat_s=inp.heartbeat_s, inject=inp.inject),
            result_type=RenderClipResult, task_queue=inp.media_queue,
            start_to_close_timeout=timedelta(seconds=inp.media_start_to_close_s),
            heartbeat_timeout=timedelta(seconds=inp.heartbeat_timeout_s),
            retry_policy=RetryPolicy(initial_interval=timedelta(milliseconds=500), backoff_coefficient=1.5,
                                     maximum_attempts=inp.media_max_attempts,
                                     non_retryable_error_types=["INPUT_INVALID", "CANCELLED"]))
        acc: RenderAcceptance = await workflow.execute_activity(
            core_accept_render, args=[plan, media], start_to_close_timeout=timedelta(seconds=30), retry_policy=short)
        return DistributedRenderResult(
            status=acc.status, render_key=plan.render_key, media=media, plan_pid=plan.worker_pid,
            accept_pid=acc.worker_pid,
            ran_on={"core_plan_render": plan.worker_role, "media_render_clip": media.worker_role,
                    "core_accept_render": acc.worker_role})


def start_distributed_render(tenant_id: str, brand_id: str, idempotency_key: str, headline: str,
                             correlation_id: str, *, inject: dict[str, Any] | None = None,
                             timeout_s: float | None = None) -> DistributedRenderResult:
    """API-side entry (queue dispatch only: rendering never runs in the API process or on a core worker).

    Deterministic workflow id from tenant + idempotency key; duplicates attach (``workflows.dispatch``)."""
    import asyncio

    from brain_nexus.config.settings import load_worker_config
    from brain_nexus.workflows.dispatch import dispatch, workflow_id_for
    from brain_nexus.workflows.worker import connect

    wc = load_worker_config()
    inp = DistributedRenderInput(tenant_id=tenant_id, brand_id=brand_id, idempotency_key=idempotency_key,
                                 correlation_id=correlation_id, headline=headline, media_queue=wc.media_queue,
                                 heartbeat_s=wc.media_heartbeat_s, heartbeat_timeout_s=wc.media_heartbeat_timeout_s,
                                 inject=inject)
    wid = workflow_id_for("media-render", tenant_id, f"{brand_id}:{idempotency_key}")
    sha = hashlib.sha256(f"{brand_id}\x1f{headline}".encode()).hexdigest()

    async def _go() -> DistributedRenderResult:
        client = await connect()
        return await dispatch(client, DistributedRenderWorkflow.run, inp, workflow_id=wid, task_queue=wc.core_queue,
                              result_type=DistributedRenderResult, request_sha256=sha,
                              timeout_s=timeout_s if timeout_s is not None else wc.dispatch_timeout_s)

    return asyncio.run(_go())
