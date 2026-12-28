"""Durable media job API (Mission 38 lane B, 2026-12-22; sandbox, pre-T00). Prefix ``/sandbox/v1/media``.

* ``POST /jobs``                   submit (``Idempotency-Key`` required; publisher / brand_editor). ``queue`` mode: 202
                                   with the QUEUED job (a media worker executes it); ``inprocess`` mode (development
                                   default): the job runs on a throwaway in-process worker and the terminal job is
                                   returned (200). Same key + same request = the same job (200/202, never a second
                                   execution); same key + another request = 409 ``IDEMPOTENCY_CONFLICT``; a FAILED /
                                   CANCELLED job is re-queued only with ``retry: true`` (new attempt).
* ``GET  /jobs``                   the brand's jobs (``state``, ``job_type``, ``limit`` filters), newest first.
* ``GET  /jobs/{job_id}``          status + progress (live heartbeat stage/percentage from Temporal while running) +
                                   the transition history. Another tenant's or brand's job is 404 (forced RLS).
* ``POST /jobs/{job_id}/cancel``   cancel a QUEUED / RUNNING job (the worker kills its FFmpeg process trees; nothing is
                                   committed). A terminal job is returned unchanged.
* ``GET  /workers``                dispatch mode, queue names, and how many workers polled each queue recently.

Suspended / archived clients submit nothing (``require_client_executable``). Media jobs never call a provider and
never publish; every output is synthetic, publish BLOCKED.

The A2-proposed ``POST /sandbox/v1/media/distributed-renders`` is superseded by ``POST /jobs`` (``video_render`` et al.):
the job API carries the same deterministic-id / dedup / media-queue guarantees for every media operation, adds the
durable record, progress, list and cancel, so a second single-purpose route would only duplicate it.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Header, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text

from brain_nexus.core.authz import Principal
from brain_nexus.core.client_read import client_scope
from brain_nexus.core.client_words import record
from brain_nexus.core.clients import ClientError, is_client_person
from brain_nexus.core.contracts import AnswerTimestamp
from brain_nexus.core.commercial import work_credits as wc
from brain_nexus.media import media_jobs as mj
from brain_nexus.media import asset_scope
from brain_nexus.media.render import remote
from brain_nexus.sandbox.service import BRAND_REQUIRED, SandboxError, SandboxService, platform_only

WRITE_ROLES = frozenset({"publisher", "brand_editor"})


class SubmitBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    brand_id: str | None = None
    job_type: Literal["video_render", "audio_voiceover", "subtitles", "image_static", "carousel",
                      "presenter_timeline", "presenter_clip", "media_validation", "content_package",
                      "production_render", "voiced_video", "delivery_transcode"]  # Mission 39 lane F
    params: dict[str, Any] = Field(default_factory=dict)
    retry: bool = False


class CancelBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    brand_id: str | None = None


class MediaJobLive(BaseModel):
    model_config = ConfigDict(extra="allow")
    workflow_status: str | None = None
    activity: dict[str, Any] | None = None


class MediaJobOut(BaseModel):
    model_config = ConfigDict(extra="forbid")
    job_id: str
    brand_id: str
    job_type: str
    attempt: int
    state: Literal["QUEUED", "RUNNING", "SUCCEEDED", "FAILED", "CANCELLED"]
    stage: str
    progress_pct: int
    request_sha256: str
    output_sha256: str | None
    output_assets: list[str]
    output: dict[str, Any] | None
    error_code: str | None
    error_detail: str | None
    activity_attempts: int
    worker_identity: str | None
    reused_output: bool
    workflow_id: str
    correlation_id: str
    created_by: str
    cancel_requested_at: AnswerTimestamp | None
    started_at: AnswerTimestamp | None
    finished_at: AnswerTimestamp | None
    created_at: AnswerTimestamp
    updated_at: AnswerTimestamp
    live: MediaJobLive | None
    terminal: bool
    synthetic: Literal[True]
    publish: Literal["BLOCKED"]
    outcome: Literal["created", "existing", "requeued"] | None = None
    events: list[dict[str, Any]] | None = None


class MediaJobList(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[MediaJobOut]
    synthetic: Literal[True] = True


class MediaWorkersOut(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dispatch: str
    core_queue: str
    media_queue: str
    core_pollers: int | None
    media_pollers: int | None
    limits: dict[str, Any]
    note: str
    synthetic: Literal[True] = True


def build_media_jobs_router(svc: SandboxService) -> APIRouter:
    # Mission 43: a platform administrator may read one client's brand here (GET only, audited; core/client_read.py)
    r = APIRouter(prefix="/sandbox/v1/media", dependencies=[Depends(client_scope)])
    remote.bind_default_db(svc.db)  # library-level renders in queue mode record their jobs in this database

    def scope(authorization: str | None, brand_id: str | None, *, write: bool = False) -> tuple[Principal, str]:
        p = svc.principal(authorization)  # a client principal is refused
        if write and not (p.roles & WRITE_ROLES):
            raise SandboxError(403, "FORBIDDEN", "media jobs need the publisher or brand_editor role")
        if p.scope.brand_id is not None and brand_id not in (None, p.scope.brand_id):
            raise SandboxError(403, "SCOPE_DENIED", "brand is outside the authenticated scope")
        b = p.scope.brand_id or brand_id
        if not b:
            raise SandboxError(422, BRAND_REQUIRED, "brand_id is required for a multi-brand principal")
        with svc.db.scoped(p.scope.tenant_id, b) as conn:
            if conn.execute(text("SELECT 1 FROM brands WHERE brand_id=:b AND tenant_id=:t"),
                            {"b": b, "t": p.scope.tenant_id}).first() is None:
                raise SandboxError(404, "NOT_FOUND", "brand not found")
        return p, b

    def _err(e: mj.MediaJobError) -> SandboxError:
        return SandboxError(e.status, e.code, e.message, details=e.details or None)

    def _open(tenant: str, key: str) -> bool:
        with svc.db.scoped(tenant) as conn:
            return conn.execute(text("SELECT state FROM media_jobs WHERE tenant_id=:t AND idempotency_key=:k"),
                                {"t": tenant, "k": key}).scalar() in ("QUEUED", "RUNNING")

    def _pay(p: Principal, b: str, body: SubmitBody, params: dict[str, Any], key: str) -> Any:
        """Mission 45: a new job (or a new attempt) holds the client's credits; they are used or given back when it ends."""
        t = p.scope.tenant_id
        with svc.db.scoped(t) as conn:
            state = conn.execute(text("SELECT state FROM media_jobs WHERE tenant_id=:t AND idempotency_key=:k"), {"t": t, "k": key}).scalar()
            if state is not None and not (body.retry and state in ("FAILED", "CANCELLED")):
                return None  # asked again
            work = wc.of_job(conn, t, b, body.job_type, params, key)
        try:
            return wc.hold_order(svc.db, t, b, work, p.actor_id, "media_job") if work is not None else None
        except ClientError as e:
            raise SandboxError(e.status, e.code, e.message, details=e.details or None) from e

    def _internal(p: Principal, b: str, job_type: str, params: dict[str, Any]) -> dict[str, Any]:
        """Server-derived inputs (never client-supplied): planned presenter timeline, presenter clip row."""
        if job_type == "presenter_timeline":
            import hashlib

            from brain_nexus.media import video_jobs as vjobs
            from brain_nexus.media.render import presenter_timeline as ptl

            chunks, segs = params["chunks"], params["segments"]
            for c in chunks:
                if c.get("text") is not None and hashlib.sha256(str(c["text"]).encode("utf-8")).hexdigest() != \
                        c.get("sha256"):
                    raise SandboxError(409, "TIMELINE_SEGMENT_HASH_MISMATCH", "a chunk text does not match its sha256")
            try:
                st = vjobs.VideoJobStore(svc.db)
                jobs = {str(s.get("job_id")): st.get(p.scope.tenant_id, b, str(s.get("job_id"))) for s in segs}
                planned = ptl.plan_timeline(
                    [ptl.ExpectedChunk(index=int(c["index"]), sha256=str(c["sha256"]), chars=int(c["chars"]),
                                       text=c.get("text")) for c in chunks],
                    [ptl.SegmentRef(index=int(s["index"]), chunk_sha256=str(s["chunk_sha256"]),
                                    job_id=str(s["job_id"])) for s in segs], jobs)
            except (KeyError, TypeError, ValueError) as e:
                raise SandboxError(422, "VALIDATION_FAILED", f"invalid timeline parameters: {type(e).__name__}") from e
            except ptl.TimelineRefused as e:
                raise SandboxError(409, f"TIMELINE_{e.code}", str(e)[:400], details={"errors": e.errors[:16]}) from e
            return {"planned": ptl.planned_to_json(planned)}
        if job_type == "presenter_clip":
            from brain_nexus.media import video_jobs as vjobs

            job = vjobs.VideoJobStore(svc.db).get(p.scope.tenant_id, b, params["video_job_id"])
            if job is None:
                raise SandboxError(404, "NOT_FOUND", "video job not found")
            if job.get("state") != "COMPLETED" or not job.get("asset_sha256"):
                raise SandboxError(409, "VIDEO_JOB_NOT_COMPLETED", f"video job state {job.get('state')}")
            return {"clip": {"asset_sha256": job["asset_sha256"], "captions_sha256": job.get("captions_sha256"),
                             "bound_seconds": job.get("bound_seconds"), "synthetic": bool(job.get("synthetic", True)),
                             "provider_id": job.get("provider_id")}}
        return {}

    def told(p: Principal, view: dict[str, Any]) -> dict[str, Any]:
        """A job as this person may read it: which service made its voice or its presenter is for the platform."""
        return record(view) if is_client_person(p) else view

    @r.post("/jobs", response_model=MediaJobOut, status_code=202,
            responses={200: {"model": MediaJobOut, "description": "terminal job (in-process mode or a replay)"}})
    def submit(body: SubmitBody, request: Request, authorization: str | None = Header(default=None)) -> Any:
        from fastapi.responses import JSONResponse

        key = request.headers.get("Idempotency-Key")
        if not key:
            raise SandboxError(400, "IDEMPOTENCY_KEY_REQUIRED", "Idempotency-Key header is required on POST")
        p, b = scope(authorization, body.brand_id, write=True)
        svc.require_client_executable(p.scope.tenant_id)  # Mission 37: suspended clients start nothing
        t = p.scope.tenant_id
        held = None
        try:
            params = mj.validate_params(body.job_type, body.params)
            internal = _internal(p, b, body.job_type, params)
            held = _pay(p, b, body, params, key)
            row, outcome = remote.submit(svc.db, p.scope.tenant_id, b, job_type=body.job_type, params=params,
                                         idempotency_key=key, actor_id=p.actor_id,
                                         correlation_id=getattr(request.state, "correlation_id", "-"),
                                         internal=internal, retry=body.retry)
        except mj.MediaJobError as e:
            if held is not None and held.new and not _open(t, key):  # no job came into being, or it ended before
                wc.end_order(svc.db, t, held, 0, "no job was started")
            raise _err(e) from e
        out = MediaJobOut(**told(p, row), outcome=outcome).model_dump(mode="json")
        return JSONResponse(status_code=200 if row["terminal"] else 202, content=out)

    @r.get("/jobs", response_model=MediaJobList)
    def list_jobs(brand_id: str | None = Query(default=None), state: str | None = Query(default=None),
                  job_type: str | None = Query(default=None), limit: int = Query(default=50, ge=1, le=200),
                  authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p, b = scope(authorization, brand_id)
        if state is not None and state not in mj.STATES:
            raise SandboxError(422, "VALIDATION_FAILED", f"state must be one of {list(mj.STATES)}")
        if job_type is not None and job_type not in mj.JOB_TYPES:
            raise SandboxError(422, "VALIDATION_FAILED", f"job_type must be one of {list(mj.JOB_TYPES)}")
        rows = mj.MediaJobStore(svc.db).list(p.scope.tenant_id, b, state=state, job_type=job_type, limit=limit)
        return {"items": [told(p, mj.view(x)) for x in rows], "synthetic": True}

    @r.get("/jobs/{job_id}", response_model=MediaJobOut)
    def get_job(job_id: str, brand_id: str | None = Query(default=None),
                authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p, b = scope(authorization, brand_id)
        v = remote.status(svc.db, p.scope.tenant_id, b, job_id)
        if v is None:
            raise SandboxError(404, "NOT_FOUND", "media job not found")
        return told(p, {**v, "events": mj.MediaJobStore(svc.db).events(p.scope.tenant_id, b, job_id)})

    @r.post("/jobs/{job_id}/cancel", response_model=MediaJobOut)
    def cancel_job(job_id: str, body: CancelBody, authorization: str | None = Header(default=None)) -> dict[str, Any]:
        p, b = scope(authorization, body.brand_id, write=True)
        job = mj.MediaJobStore(svc.db).get(p.scope.tenant_id, b, job_id)
        if job is not None and (why := asset_scope.job_not_theirs(svc.db, p, b, job)) is not None:  # Mission 46
            raise SandboxError(403, "SCOPE_DENIED", why)
        v = remote.cancel(svc.db, p.scope.tenant_id, b, job_id)
        if v is None:
            raise SandboxError(404, "NOT_FOUND", "media job not found")
        return told(p, v)

    @r.get("/workers", response_model=MediaWorkersOut)
    def workers(authorization: str | None = Header(default=None)) -> dict[str, Any]:
        platform_only(svc.principal(authorization), "the workers of the platform are kept by the platform team")
        import asyncio

        from brain_nexus.config.settings import load_worker_config

        wc = load_worker_config()
        lim = mj.load_limits()

        async def _go() -> tuple[int, int]:
            from brain_nexus.workflows.worker import connect

            c = await connect()
            return await remote.media_pollers(c, wc.core_queue), await remote.media_pollers(c, wc.media_queue)

        try:
            core_n, media_n = asyncio.run(_go())
        except Exception:  # noqa: BLE001 - Temporal unreachable: "not reported", never 0
            core_n = media_n = None
        return {"dispatch": wc.dispatch, "core_queue": wc.core_queue, "media_queue": wc.media_queue,
                "core_pollers": core_n, "media_pollers": media_n,
                "limits": {"timeouts_s": lim.timeouts_s, "ffmpeg_threads": lim.ffmpeg_threads,
                           "disk_quota_mb": lim.disk_quota_mb, "max_activity_attempts": lim.max_activity_attempts,
                           "start_wait_s": lim.start_wait_s, "heartbeat_s": lim.heartbeat_s,
                           "heartbeat_timeout_s": lim.heartbeat_timeout_s,
                           "max_concurrent_activities": wc.max_concurrent_activities},
                "note": "pollers = workers that polled the queue for activities in the last 70 s (Temporal's view); "
                        "null = Temporal not reachable (not reported)"}

    return r


__all__ = ["build_media_jobs_router"]
