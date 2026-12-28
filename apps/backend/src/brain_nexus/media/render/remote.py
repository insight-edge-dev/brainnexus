"""API side of the media job layer: submit, wait, live status, cancel; and the queue-mode hook of the render pipelines
(Mission 38 lane B, 2026-12-22; sandbox, pre-T00).

* ``submit``       claim the durable ``media_jobs`` row (idempotent per tenant + key, 409 on a different request) and
                   start ``MediaJobWorkflow`` under a deterministic workflow id (``workflows.dispatch.start_or_attach``:
                   USE_EXISTING + REJECT_DUPLICATE, so a duplicate submission never executes twice). ``queue`` mode
                   starts it on the core queue and returns at once (QUEUED). ``inprocess`` mode (development default)
                   runs a throwaway core + media worker in the API process and returns the terminal job.
* ``live_status``  the media activity's state, attempt, worker identity and heartbeat progress, read from Temporal.
* ``cancel``       ``cancel_requested_at`` + Temporal cancellation (the media activity kills its FFmpeg process trees).
* ``run_job`` / ``run_bundle``  the hook the render pipelines call in ``queue`` mode (``should_dispatch``): submit with
                   an input-derived idempotency key, wait for a media worker (``MediaJobUnavailable`` = 503 retryable
                   when none is polling, none starts the job within ``BN_MEDIA_JOB_START_WAIT_S`` or it does not
                   finish within its limit), and return the same ``RenderBundle`` / result the local renderer would
                   return. The API process never renders in ``queue`` mode.

A media worker runs every pipeline function with ``bind_local_only`` (and ``set_process_local_only`` for the whole
worker process), so the same functions render locally there and never dispatch again.
"""

from __future__ import annotations

import asyncio
import contextvars
import time
from typing import Any

from brain_nexus.media.store import StoreOfPieces

_LOCAL: contextvars.ContextVar[bool] = contextvars.ContextVar("bn_media_local_only", default=False)
_PROCESS_LOCAL = False
_DB: Any = None


class MediaJobFailed(RuntimeError):
    def __init__(self, code: str, detail: str, details: Any = None, job_id: str | None = None):
        super().__init__(f"{code}: {detail}")
        self.code, self.detail, self.details, self.job_id = code, detail, details, job_id


def set_process_local_only() -> None:
    """Media worker processes: every render in this process runs locally (never dispatches)."""
    global _PROCESS_LOCAL
    _PROCESS_LOCAL = True


def bind_local_only() -> contextvars.Token:
    return _LOCAL.set(True)


def unbind_local_only(tok: contextvars.Token) -> None:
    _LOCAL.reset(tok)


def is_local_only() -> bool:
    return _PROCESS_LOCAL or _LOCAL.get()


def bind_default_db(db: Any) -> None:
    """The API binds its database once (``build_media_jobs_router``) so library-level renders can record jobs."""
    global _DB
    _DB = db


def default_db() -> Any:
    return _DB


def dispatch_mode() -> str:
    from brain_nexus.config.settings import load_worker_config

    return load_worker_config(for_api=False).dispatch


def should_dispatch(ctx: Any = None) -> bool:
    """True when this render must go to a media worker: ``BN_TEMPORAL_DISPATCH=queue`` and not on a media worker."""
    return not is_local_only() and dispatch_mode() == "queue"


# ---- Temporal plumbing ---------------------------------------------------------------------------------------------
def _exec_input(row: dict[str, Any], internal: dict[str, Any], as_of: str, limits: Any,
                inject: dict[str, Any] | None) -> Any:
    from brain_nexus.workflows.media_activities import MediaJobExecInput

    return MediaJobExecInput(job_id=row["job_id"], attempt=int(row["attempt"]), tenant_id=row["tenant_id"],
                             brand_id=row["brand_id"], job_type=row["job_type"], params=dict(row["params"]["input"]),
                             internal={**internal, "timeout_s": limits.timeouts_s[row["job_type"]]},
                             actor_id=row["created_by"], correlation_id=row["correlation_id"], as_of=as_of,
                             timeout_s=float(limits.timeouts_s[row["job_type"]]), heartbeat_s=limits.heartbeat_s,
                             ffmpeg_threads=limits.ffmpeg_threads, disk_quota_mb=limits.disk_quota_mb, inject=inject)


def _workflow_input(row: dict[str, Any], media_queue: str, as_of: str, inject: dict[str, Any] | None) -> Any:
    from brain_nexus.media.media_jobs import load_limits
    from brain_nexus.workflows.media_job import MediaJobInput

    lim = load_limits()
    internal = dict(row["params"].get("internal") or {})
    return MediaJobInput(exec=_exec_input(row, internal, as_of, lim, inject), media_queue=media_queue,
                         start_to_close_s=float(lim.timeouts_s[row["job_type"]]) + 60.0,
                         heartbeat_timeout_s=lim.heartbeat_timeout_s, max_attempts=lim.max_activity_attempts)


async def _connect() -> Any:
    from brain_nexus.workflows.worker import connect

    return await connect()


def _inprocess_workers(client: Any, db: Any, core_q: str, media_q: str) -> Any:
    from concurrent.futures import ThreadPoolExecutor
    from contextlib import asynccontextmanager

    from temporalio.worker import Worker

    from brain_nexus.workflows.media_activities import media_job_execute
    from brain_nexus.workflows.media_job import MediaJobCore, MediaJobWorkflow

    @asynccontextmanager
    async def _ctx():
        with ThreadPoolExecutor(max_workers=4, thread_name_prefix="bn-inproc-media") as ex:
            core = Worker(client, task_queue=core_q, workflows=[MediaJobWorkflow],
                          activities=[MediaJobCore(db).core_media_job_finalize], activity_executor=ex)
            media = Worker(client, task_queue=media_q, activities=[media_job_execute], activity_executor=ex)
            async with core, media:
                yield

    return _ctx()


async def _start(client: Any, row: dict[str, Any], *, core_q: str, media_q: str, as_of: str,
                 inject: dict[str, Any] | None) -> Any:
    from brain_nexus.workflows.dispatch import start_or_attach
    from brain_nexus.workflows.media_job import MediaJobWorkflow

    return await start_or_attach(client, MediaJobWorkflow.run, _workflow_input(row, media_q, as_of, inject),
                                 workflow_id=row["workflow_id"], task_queue=core_q,
                                 request_sha256=f"{row['request_sha256']}:{row['attempt']}")


async def media_pollers(client: Any, queue: str, *, recent_s: float = 70.0) -> int:
    """How many workers polled ``queue`` for activities recently (Temporal's own poller list)."""
    from temporalio.api.enums.v1 import TaskQueueType
    from temporalio.api.taskqueue.v1 import TaskQueue
    from temporalio.api.workflowservice.v1 import DescribeTaskQueueRequest

    resp = await client.workflow_service.describe_task_queue(DescribeTaskQueueRequest(
        namespace=client.namespace, task_queue=TaskQueue(name=queue),
        task_queue_type=TaskQueueType.TASK_QUEUE_TYPE_ACTIVITY))
    now = time.time()
    return sum(1 for p in resp.pollers if p.last_access_time.ToSeconds() and now - p.last_access_time.ToSeconds()
               <= recent_s)


async def _live(client: Any, workflow_id: str) -> dict[str, Any] | None:
    try:
        desc = await client.get_workflow_handle(workflow_id).describe()
    except Exception:  # noqa: BLE001 - not started yet / Temporal unavailable: no live view
        return None
    raw = desc.raw_description
    out: dict[str, Any] = {"workflow_status": desc.status.name if desc.status else None, "activity": None}
    for pa in raw.pending_activities:
        if pa.activity_type.name != "media_job_execute":
            continue
        hb: dict[str, Any] = {}
        if pa.heartbeat_details and pa.heartbeat_details.payloads:
            try:
                vals = await client.data_converter.decode(pa.heartbeat_details.payloads)
                hb = vals[-1] if vals and isinstance(vals[-1], dict) else {}
            except Exception:  # noqa: BLE001
                hb = {}
        from temporalio.api.enums.v1 import PendingActivityState

        out["activity"] = {"state": PendingActivityState.Name(pa.state).replace("PENDING_ACTIVITY_STATE_", ""),
                           "attempt": pa.attempt, "worker_identity": pa.last_worker_identity or None,
                           "stage": hb.get("stage"), "progress": hb.get("progress"),
                           "last_failure": (pa.last_failure.message[:300] if pa.HasField("last_failure") else None)}
    return out


# ---- public API (sync; called from FastAPI threadpool routes and library code) ---------------------------------------
def submit(db: Any, tenant_id: str, brand_id: str, *, job_type: str, params: dict[str, Any], idempotency_key: str,
           actor_id: str, correlation_id: str, internal: dict[str, Any] | None = None, retry: bool = False,
           as_of: str | None = None, inject: dict[str, Any] | None = None) -> tuple[dict[str, Any], str]:
    """Claim + start. Returns (job view, outcome). ``inprocess`` mode waits for the terminal state."""
    from brain_nexus.config.settings import load_worker_config
    from brain_nexus.core.contracts import format_utc, utc_now_ms
    from brain_nexus.media import media_jobs as mj
    from brain_nexus.workflows.dispatch import inprocess_queue_for

    as_of = as_of or format_utc(utc_now_ms())
    sha = mj.request_sha256(job_type, brand_id, params)
    st = mj.MediaJobStore(db)
    row, outcome = st.claim(tenant_id, brand_id, job_type=job_type, idempotency_key=idempotency_key,
                            params={"input": params, "internal": internal or {}}, request_sha=sha, actor_id=actor_id,
                            correlation_id=correlation_id, retry=retry)
    if row["state"] in mj.TERMINAL:
        return mj.view(row), outcome
    wc = load_worker_config()

    async def _go() -> None:
        client = await _connect()
        if wc.dispatch == "queue":
            await _start(client, row, core_q=wc.core_queue, media_q=wc.media_queue, as_of=as_of, inject=inject)
            return
        core_q = inprocess_queue_for(row["workflow_id"])
        async with _inprocess_workers(client, db, core_q, core_q + "-media"):
            h = await _start(client, row, core_q=core_q, media_q=core_q + "-media", as_of=as_of, inject=inject)
            await h.result()

    try:
        asyncio.run(_go())
    except mj.MediaJobError:
        raise
    except Exception as e:  # noqa: BLE001 - Temporal unreachable etc.: the row stays QUEUED; a retry re-attaches
        if wc.dispatch == "queue":
            raise mj.MediaJobUnavailable(f"media job could not be started: {type(e).__name__}",
                                         job_id=row["job_id"], state=row["state"]) from e
        if not _is_workflow_failure(e):
            raise mj.MediaJobUnavailable(f"in-process media job failed to run: {type(e).__name__}",
                                         job_id=row["job_id"], state=row["state"]) from e
    return mj.view(st.get(tenant_id, brand_id, row["job_id"]) or row), outcome


def _is_workflow_failure(e: BaseException) -> bool:
    from temporalio.client import WorkflowFailureError

    return isinstance(e, WorkflowFailureError)


def status(db: Any, tenant_id: str, brand_id: str | None, job_id: str) -> dict[str, Any] | None:
    """The job (RLS-scoped) + live Temporal progress while not terminal; QUEUED -> RUNNING once a worker started it."""
    from brain_nexus.media import media_jobs as mj

    st = mj.MediaJobStore(db)
    row = st.get(tenant_id, brand_id, job_id)
    if row is None:
        return None
    if row["state"] in mj.TERMINAL:
        return mj.view(row)

    async def _go() -> dict[str, Any] | None:
        return await _live(await _connect(), row["workflow_id"])

    try:
        live = asyncio.run(_go())
    except Exception:  # noqa: BLE001 - Temporal unavailable: the durable row is still the truth
        live = None
    act = (live or {}).get("activity")
    if act and act["state"] == "STARTED":
        row = st.mark_running(tenant_id, row["brand_id"], job_id, row["attempt"], activity_attempt=act["attempt"],
                              worker_identity=act["worker_identity"], stage=act.get("stage"),
                              progress=act.get("progress"), actor="api:status") or row
    return mj.view(row, live)


def cancel(db: Any, tenant_id: str, brand_id: str, job_id: str, *, wait_s: float = 10.0) -> dict[str, Any] | None:
    from brain_nexus.media import media_jobs as mj

    st = mj.MediaJobStore(db)
    row = st.get(tenant_id, brand_id, job_id)
    if row is None or row["state"] in mj.TERMINAL:
        return None if row is None else mj.view(row)
    st.request_cancel(tenant_id, brand_id, job_id)

    async def _go() -> None:
        client = await _connect()
        try:
            await client.get_workflow_handle(row["workflow_id"]).cancel()
        except Exception:  # noqa: BLE001 - not started / already closed
            return
        end = time.monotonic() + wait_s
        while time.monotonic() < end:
            cur = st.get(tenant_id, brand_id, job_id)
            if cur is None or cur["state"] in mj.TERMINAL:
                return
            await asyncio.sleep(0.25)

    try:
        asyncio.run(_go())
    except Exception:  # noqa: BLE001 - Temporal unavailable: cancel_requested_at is durable
        pass
    return status(db, tenant_id, brand_id, job_id)


# ---- pipeline hook (queue mode) ------------------------------------------------------------------------------------
def _shared_store(ctx: Any, db: Any = None) -> Any:
    from brain_nexus.media.media_jobs import MediaJobUnavailable, job_store
    from brain_nexus.media.store import MediaStoreError

    try:  # Mission 39 lane F: the local shared volume or the S3-compatible store (BN_MEDIA_STORE_BACKEND=s3)
        # Mission 41 lane B: or Cloudinary, governed by the database here (the API process); the common
        # MediaStoreError covers its refusals.
        store = job_store(db=db)
    except MediaStoreError as e:
        raise MediaJobUnavailable(f"media store misconfigured: {str(e)[:200]}") from None
    if store is None:
        raise MediaJobUnavailable("queue dispatch needs BN_MEDIA_STORE_DIR (the media volume shared with the media "
                                  "workers)")
    return store


def _same_store(a: Any, b: Any) -> bool:
    from pathlib import Path

    ra = getattr(a, "root", None) or getattr(a, "index_root", None)  # Mission 41 lane B: Cloudinary index root
    rb = getattr(b, "root", None) or getattr(b, "index_root", None)
    try:
        return ra is not None and rb is not None and Path(ra).resolve() == Path(rb).resolve()
    except OSError:
        return False


def _copy(src: Any, dst: Any, tenant: str, brand: str, shas: list[str]) -> None:
    from brain_nexus.media.store import AssetNotFound

    for sha in dict.fromkeys(s for s in shas if s):
        try:
            dst.head(tenant, brand, sha)
            continue
        except AssetNotFound:
            pass
        rec = src.head(tenant, brand, sha)
        dst.put(tenant, brand, src.get(tenant, brand, sha), rec.provenance, label=rec.label)


def run_job(ctx: Any, job_type: str, params: dict[str, Any], *, internal: dict[str, Any] | None = None,
            input_shas: list[str] | None = None, idempotency_key: str | None = None) -> dict[str, Any]:
    """Queue-mode hook: run one media job on a media worker and return its result (as the local renderer would).

    Raises ``MediaJobUnavailable`` (503, retryable) when no worker takes or finishes it, ``MediaJobFailed`` when the job
    FAILED / was CANCELLED. Outputs are copied into ``ctx.store`` when that is not the shared media volume."""
    from brain_nexus.config.settings import load_worker_config
    from brain_nexus.media import media_jobs as mj

    db = getattr(ctx, "db", None) or default_db()
    if db is None:
        raise mj.MediaJobUnavailable("no database is bound for media job records (API not initialised)")
    shared = _shared_store(ctx, db)
    local_store = ctx.store
    inputs = local_store if isinstance(local_store, StoreOfPieces) else StoreOfPieces(local_store, db)
    for sha in filter(None, input_shas or []):  # the media worker has no database to ask
        inputs.ask(ctx.tenant_id, ctx.brand_id, sha)
    if input_shas and not _same_store(local_store, shared):
        _copy(local_store, shared, ctx.tenant_id, ctx.brand_id, list(input_shas))
    params = mj.validate_params(job_type, params)
    key = idempotency_key or f"auto-{job_type}-{mj.request_sha256(job_type, ctx.brand_id, params)[:48]}"
    row, _ = submit(db, ctx.tenant_id, ctx.brand_id, job_type=job_type, params=params, idempotency_key=key,
                    actor_id=str(ctx.recorded_by or "render.pipeline"), correlation_id=str(ctx.correlation_id),
                    internal=internal, retry=True, as_of=ctx.as_of)
    if not row["terminal"]:
        row = _wait(db, ctx.tenant_id, ctx.brand_id, row, load_worker_config(), mj.load_limits())
    if row["state"] != "SUCCEEDED":
        err = ((row.get("output") or {}).get("error") or {})
        raise MediaJobFailed(row.get("error_code") or "MEDIA_JOB_FAILED", row.get("error_detail") or "",
                             err.get("details"), job_id=row["job_id"])
    if not _same_store(local_store, shared):
        _copy(shared, local_store, ctx.tenant_id, ctx.brand_id, list(row["output_assets"]))
    res = dict((row.get("output") or {}).get("result") or {})
    res["_media_job"] = {"job_id": row["job_id"], "attempt": row["attempt"], "worker_identity":
                         row.get("worker_identity"), "reused_output": row.get("reused_output"),
                         "output_sha256": row["output_sha256"]}
    return res


def _wait(db: Any, tenant: str, brand: str, row: dict[str, Any], wc: Any, lim: Any) -> dict[str, Any]:
    from brain_nexus.media import media_jobs as mj

    st = mj.MediaJobStore(db)
    total = float(lim.timeouts_s[row["job_type"]]) * lim.max_activity_attempts + 60.0

    async def _go() -> dict[str, Any]:
        client = await _connect()
        if await media_pollers(client, wc.media_queue) == 0:
            raise mj.MediaJobUnavailable(f"no media worker is polling {wc.media_queue}; the job stays QUEUED",
                                         job_id=row["job_id"], state="QUEUED")
        t0, started = time.monotonic(), False
        while True:
            cur = st.get(tenant, brand, row["job_id"]) or row
            if cur["state"] in mj.TERMINAL:
                return mj.view(cur)
            if not started:
                live = await _live(client, row["workflow_id"])
                act = (live or {}).get("activity")
                started = bool(act and act["state"] == "STARTED")
                if not started and time.monotonic() - t0 > lim.start_wait_s:
                    raise mj.MediaJobUnavailable(f"no media worker started the job within {lim.start_wait_s:g}s",
                                                 job_id=row["job_id"], state=cur["state"])
            if time.monotonic() - t0 > total:
                raise mj.MediaJobUnavailable("the media job did not finish within its limit", job_id=row["job_id"],
                                             state=cur["state"])
            await asyncio.sleep(0.25)

    try:
        return asyncio.run(_go())
    except mj.MediaJobUnavailable:
        raise
    except Exception as e:  # noqa: BLE001
        raise mj.MediaJobUnavailable(f"media job wait failed: {type(e).__name__}", job_id=row["job_id"]) from e


def run_bundle(ctx: Any, job_type: str, params: dict[str, Any], *, kind: str, workflow_id: str | None,
               internal: dict[str, Any] | None = None, input_shas: list[str] | None = None) -> Any:
    """``run_job`` for renderers that return a ``RenderBundle``. A FAILED job maps to the bundle status the local
    renderer would have returned (RENDERER_UNAVAILABLE / INPUT_INVALID / FAILED); nothing is fabricated."""
    from brain_nexus.media.render.pipelines import RenderBundle

    from brain_nexus.media.media_jobs import MediaJobError

    try:
        res = run_job(ctx, job_type, params, internal=internal, input_shas=input_shas)
    except MediaJobError as e:  # parameters the job layer refuses: what the local renderer calls INPUT_INVALID
        return RenderBundle(kind=kind, workflow_id=workflow_id, status="INPUT_INVALID",  # type: ignore[arg-type]
                            reason=f"{e.code}: {e.message}"[:600])
    except MediaJobFailed as e:
        st = {"RENDERER_UNAVAILABLE": "RENDERER_UNAVAILABLE", "INPUT_INVALID": "INPUT_INVALID"}.get(e.code, "FAILED")
        return RenderBundle(kind=kind, workflow_id=workflow_id, status=st,  # type: ignore[arg-type]
                            reason=f"media job {e.job_id} {e.code}: {e.detail}"[:600])
    b = RenderBundle.model_validate(res["bundle"])
    return b.model_copy(update={"checks": {**b.checks, "media_job": res["_media_job"]}})


__all__ = ["MediaJobFailed", "bind_default_db", "bind_local_only", "cancel", "default_db", "dispatch_mode",
           "is_local_only", "media_pollers", "run_bundle", "run_job", "set_process_local_only", "should_dispatch",
           "status", "submit", "unbind_local_only"]
