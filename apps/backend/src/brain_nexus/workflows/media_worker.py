"""Media worker probe workflow (home lane D, sandbox, pre-T00). Temporal is the sole durable scheduler.

The isolated media worker (``python -m brain_nexus.workflows.worker_main run --role media``) polls only the media task
queue. Today the media rendering itself still runs inside the API process (VPS_DEPLOYMENT_PLAN.md F3); moving the
render activities here is T13 engineering that needs the FFmpeg licence decision (D-9) and a render image. Until then
the only workflow registered on the media queue is this probe: it reports the worker's renderer capability (names and
status only, no paths), so the topology can prove that work routed to the media queue runs in the isolated container
and that core workflows are not served there. It has no database, no provider and no publish dependency.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

from temporalio import activity, workflow
from temporalio.common import RetryPolicy


@dataclass
class MediaProbeInput:
    correlation_id: str


@dataclass
class MediaProbeResult:
    role: str
    renderer_status: str
    renderer_policy: str
    synthetic: bool = True  # a probe result is never production or gate evidence
    publish: str = "BLOCKED"


@activity.defn(name="media_worker_capabilities")
def media_worker_capabilities(inp: MediaProbeInput) -> MediaProbeResult:
    from brain_nexus.media.render import engine

    caps = engine.capabilities()
    return MediaProbeResult(role="media", renderer_status=str(caps.status), renderer_policy=str(caps.policy))


@workflow.defn(name="MediaProbeWorkflow")
class MediaProbeWorkflow:
    @workflow.run
    async def run(self, inp: MediaProbeInput) -> MediaProbeResult:
        return await workflow.execute_activity(
            media_worker_capabilities, inp, start_to_close_timeout=timedelta(seconds=60),
            retry_policy=RetryPolicy(maximum_attempts=3))
