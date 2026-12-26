"""Media-queue workflows and activities (home lane D + Mission 37 lane A2, sandbox, pre-T00). Temporal is the sole
durable scheduler.

The isolated media worker (``python -m brain_nexus.workflows.worker_main run --role media``) polls only the media task
queue. It registers:

* ``MediaProbeWorkflow`` / ``media_worker_capabilities``: reports the renderer capability (names and status only).
* ``media_render_clip`` (A2, I-3 increment; ``workflows/media_activities.py``): a real FFmpeg render of a short
  synthetic clip, scheduled *by a core workflow* (``DistributedRenderWorkflow``, ``workflows/distributed.py``) with
  ``task_queue=<media queue>``, so the render runs on the media worker and never on a core worker. Heartbeats while
  FFmpeg runs; idempotent per ``render_key`` (a retry after a worker crash reuses the durable output).

Mission 38 lane B: ``media_job_execute`` (``workflows/media_activities.py``) runs every durable media job type
(W08/W09 cut, voiceover, subtitles, static image, carousel, presenter timeline, presenter clip processing, media
validation, content package) scheduled by ``MediaJobWorkflow`` (``workflows/media_job.py``); with
``BN_TEMPORAL_DISPATCH=queue`` the render pipelines no longer run inside the API process (residual exceptions:
``docs/sandbox/M38_MEDIA_WORKERS.md`` section 1). Outputs go to the shared media volume ``BN_MEDIA_STORE_DIR`` (no
object-store credential, I-3 / D-11); the GPL FFmpeg build is sandbox-only (D-9). No database, no provider, no publish
dependency.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

from temporalio import activity, workflow
from temporalio.common import RetryPolicy

# Activity / workflow names the media role may register (worker_main's registration guard uses these).
MEDIA_ACTIVITY_NAMES = frozenset({"media_worker_capabilities", "media_render_clip", "media_job_execute"})
MEDIA_WORKFLOW_NAMES = frozenset({"MediaProbeWorkflow"})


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
