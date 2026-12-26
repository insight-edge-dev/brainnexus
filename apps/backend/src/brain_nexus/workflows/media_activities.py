"""``media_render_clip``: the media-queue render activity (Mission 37 lane A2, I-3 increment; sandbox, pre-T00).

Scheduled by a core workflow (``DistributedRenderWorkflow``) with ``task_queue=<media queue>``, registered only on the
media worker (``worker_main`` refuses it on a core worker). A real FFmpeg render of a short synthetic clip that
heartbeats while FFmpeg runs and is idempotent per ``render_key`` (atomic output + manifest under
``BN_MEDIA_SCRATCH_DIR``; a retry that finds a valid manifest reuses the output; each real render appends one line to
``renders.log``). No database, provider or publish dependency. Kept out of ``media_worker`` so the workflow sandbox
never imports it.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import socket
import tempfile
import threading
import time
import wave
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from contextlib import contextmanager
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Any

from temporalio import activity
from temporalio.exceptions import ApplicationError

SCRATCH_ENV = "BN_MEDIA_SCRATCH_DIR"
_KEY = re.compile(r"^[0-9a-f]{32,64}$")


# ---- media_render_clip -----------------------------------------------------------------------------------------
@dataclass
class RenderClipInput:
    render_key: str  # deterministic (core_plan_render): sha256(tenant, brand, idempotency key)
    tenant_id: str
    brand_id: str
    correlation_id: str
    headline: str
    duration_ms: int = 1500
    width: int = 320
    height: int = 180
    fps: int = 12
    heartbeat_s: float = 2.0
    # test-only fault injection, honoured only when BN_ENV=test: {"hold_after_render_s": float, "attempts": int}
    inject: dict[str, Any] | None = None


@dataclass
class RenderClipResult:
    status: str  # RENDERED | RENDERER_UNAVAILABLE
    render_key: str
    attempt: int
    worker_role: str
    worker_pid: int
    worker_host: str
    reused: bool = False
    sha256: str | None = None
    bytes: int = 0
    duration_ms: int | None = None
    width: int | None = None
    height: int | None = None
    video_codec: str | None = None
    artifact_ref: str | None = None  # worker-local; no object store yet (I-3 / D-11)
    reason: str | None = None
    synthetic: bool = True
    publish: str = "BLOCKED"


def scratch_root() -> Path:
    raw = (os.environ.get(SCRATCH_ENV) or "").strip()
    root = Path(raw) if raw else Path(tempfile.gettempdir()) / "bn-media-scratch"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _silent_wav(duration_ms: int, rate: int = 48000) -> bytes:
    buf = BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\x00\x00" * (rate * duration_ms // 1000))
    return buf.getvalue()


def _card(headline: str, width: int, height: int) -> bytes:
    from PIL import Image, ImageDraw

    from brain_nexus.media.render.engine import font

    img = Image.new("RGB", (width, height), (18, 24, 38))
    d = ImageDraw.Draw(img)
    d.rectangle([0, height - 6, width, height], fill=(64, 156, 255))
    d.text((12, height // 2 - 10), headline[:60], fill=(240, 240, 240), font=font(max(10, height // 12)))
    d.text((12, 8), "SYNTHETIC - not for publication", fill=(160, 160, 160), font=font(max(8, height // 18)))
    out = BytesIO()
    img.save(out, format="PNG", optimize=False)
    return out.getvalue()


def _sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _valid_manifest(d: Path) -> dict[str, Any] | None:
    m, out = d / "manifest.json", d / "render.mp4"
    if not (m.is_file() and out.is_file()):
        return None
    try:
        man = json.loads(m.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return man if man.get("sha256") == _sha256_file(out) else None


def _heartbeat_while(fn, interval_s: float, details: dict[str, Any]) -> Any:
    """Run ``fn`` in a helper thread and heartbeat every ``interval_s`` until it returns (FFmpeg can take a while)."""
    with ThreadPoolExecutor(max_workers=1, thread_name_prefix="media-render") as ex:
        fut = ex.submit(fn)
        while True:
            activity.heartbeat(details)
            try:
                return fut.result(timeout=interval_s)
            except FutureTimeout:
                if activity.is_cancelled():
                    raise ApplicationError("render cancelled", type="CANCELLED", non_retryable=True) from None


_LEDGER_LOCK = threading.Lock()


@activity.defn(name="media_render_clip")
def media_render_clip(inp: RenderClipInput) -> RenderClipResult:
    from brain_nexus.media.render import engine
    from brain_nexus.media.render.video import TimelineScene, VideoTimeline, render_timeline

    info = activity.info()
    if not _KEY.match(inp.render_key):
        raise ApplicationError("render_key must be a lowercase hex digest", type="INPUT_INVALID", non_retryable=True)
    me = {"render_key": inp.render_key, "attempt": info.attempt, "worker_role": "media", "worker_pid": os.getpid(),
          "worker_host": socket.gethostname()}
    d = scratch_root() / inp.render_key
    hb = max(0.1, min(float(inp.heartbeat_s), 60.0))
    reused, man = False, _valid_manifest(d)
    if man is not None:
        reused = True  # a previous attempt (possibly on a worker that has since died) already rendered this key
    else:
        try:
            engine.h264_encoder()
        except engine.RendererUnavailable as e:
            return RenderClipResult(status="RENDERER_UNAVAILABLE", reason=str(e)[:300], **me)
        work = d.with_name(f"{inp.render_key}.work-{os.getpid()}-{info.attempt}")
        work.mkdir(parents=True, exist_ok=True)
        tl = VideoTimeline(width=inp.width, height=inp.height, fps=inp.fps, threads=1, preset="ultrafast",
                           scenes=(TimelineScene(scene_id="card", image=_card(inp.headline, inp.width, inp.height),
                                                 duration_ms=inp.duration_ms),),
                           audio_wav=_silent_wav(inp.duration_ms))
        mp4 = _heartbeat_while(lambda: render_timeline(tl, work), hb, {"phase": "rendering", **me})
        probe = engine.probe(mp4)
        man = {"render_key": inp.render_key, "sha256": _sha256_file(mp4), "bytes": mp4.stat().st_size,
               "duration_ms": probe.duration_ms, "width": probe.width, "height": probe.height,
               "video_codec": probe.video_codec, "rendered_by_pid": os.getpid(), "attempt": info.attempt,
               "synthetic": True}
        d.mkdir(parents=True, exist_ok=True)
        os.replace(mp4, d / "render.mp4")  # atomic on the same volume
        tmp = d / f"manifest.json.{os.getpid()}"
        tmp.write_text(json.dumps(man, sort_keys=True), encoding="utf-8")
        os.replace(tmp, d / "manifest.json")
        with _LEDGER_LOCK, (scratch_root() / "renders.log").open("a", encoding="utf-8") as f:
            f.write(json.dumps({"render_key": inp.render_key, "pid": os.getpid(), "attempt": info.attempt}) + "\n")
        shutil.rmtree(work, ignore_errors=True)
    _test_hold(inp, info.attempt, hb, {"phase": "rendered", "sha256": man["sha256"], **me})
    return RenderClipResult(status="RENDERED", reused=reused, sha256=man["sha256"], bytes=int(man["bytes"]),
                            duration_ms=man.get("duration_ms"), width=man.get("width"), height=man.get("height"),
                            video_codec=man.get("video_codec"), artifact_ref=f"media-scratch://{inp.render_key}/render.mp4",
                            **me)


def _test_hold(inp: RenderClipInput, attempt: int, hb: float, details: dict[str, Any]) -> None:
    """Test hook (BN_ENV=test only): keep heartbeating for ``hold_after_render_s`` on the first ``attempts`` attempts,
    i.e. *after* the side effect is durable, so a test can kill the worker at the worst moment."""
    inj = inp.inject or {}
    if not inj or (os.environ.get("BN_ENV") or "").strip().lower() != "test":
        return
    if attempt > int(inj.get("attempts", 1)):
        return
    marker = scratch_root() / f"{inp.render_key}.holding"
    marker.write_text(json.dumps({"pid": os.getpid(), "attempt": attempt}), encoding="utf-8")
    end = time.monotonic() + float(inj.get("hold_after_render_s", 0))
    while time.monotonic() < end:
        activity.heartbeat(details)
        if activity.is_cancelled():
            raise ApplicationError("render cancelled", type="CANCELLED", non_retryable=True)
        time.sleep(min(hb, max(0.0, end - time.monotonic())))


# ---- Mission 38 lane B: media_job_execute (every media job type) --------------------------------------------------
@dataclass
class MediaJobExecInput:
    job_id: str
    attempt: int  # logical job attempt (media_jobs.attempt), not the Temporal activity attempt
    tenant_id: str
    brand_id: str
    job_type: str
    params: dict[str, Any]
    internal: dict[str, Any]  # server-derived inputs (planned timeline, clip row, replayed speech results)
    actor_id: str
    correlation_id: str
    as_of: str
    timeout_s: float = 600.0
    heartbeat_s: float = 2.0
    ffmpeg_threads: int = 2
    disk_quota_mb: int = 2048
    # test-only fault injection, honoured only when BN_ENV=test:
    # {"hold_after_commit_s": s, "hold_before_commit_s": s, "ffmpeg_hold_s": s, "attempts": n}
    inject: dict[str, Any] | None = None


@dataclass
class MediaJobExecResult:
    status: str  # SUCCEEDED
    job_id: str
    attempt: int
    job_type: str
    output_sha256: str
    outputs: list[str]
    result: dict[str, Any]
    reused: bool
    activity_attempt: int
    worker_role: str
    worker_pid: int
    worker_identity: str
    ffmpeg_processes: int = 0
    synthetic: bool = True
    publish: str = "BLOCKED"


class _Progress:
    def __init__(self, base: dict[str, Any]):
        self.lock = threading.Lock()
        self.stage, self.pct, self.base = "starting", 1, base

    def __call__(self, stage: str, pct: int) -> None:
        with self.lock:
            self.stage, self.pct = stage, max(self.pct, min(99, int(pct)))

    def details(self, **extra: Any) -> dict[str, Any]:
        with self.lock:
            return {**self.base, "stage": self.stage, "progress": self.pct, **extra}


def _identity() -> str:
    return f"media:{os.getpid()}@{socket.gethostname()}"


@contextmanager
def _beating(every: float, details: Callable[[], dict[str, Any]]) -> Iterator[None]:
    """Heartbeat from a side thread while the activity thread is busy with storage. Saving a long video and reading it
    back can take longer than the heartbeat timeout; without this Temporal declares the healthy worker dead, cancels it
    and starts a second attempt. The activity's start-to-close timeout still bounds a storage call that hangs."""
    import contextvars

    stop = threading.Event()

    def run() -> None:
        while not stop.wait(every):
            activity.heartbeat(details())

    t = threading.Thread(target=contextvars.copy_context().run, args=(run,), name="media-heartbeat", daemon=True)
    activity.heartbeat(details())
    t.start()
    try:
        yield
    finally:
        stop.set()
        t.join(5)


def _test_inject(inp: MediaJobExecInput, attempt: int) -> dict[str, Any]:
    inj = inp.inject or {}
    if not inj or (os.environ.get("BN_ENV") or "").strip().lower() != "test":
        return {}
    return inj if attempt <= int(inj.get("attempts", 1)) else {}


def _hold(seconds: float, hb: float, details: Any, marker: Path | None, what: dict[str, Any]) -> None:
    if marker is not None:
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(json.dumps({"pid": os.getpid(), **what}), encoding="utf-8")
    end = time.monotonic() + float(seconds)
    while time.monotonic() < end:
        activity.heartbeat(details())
        if activity.is_cancelled():
            from temporalio.exceptions import CancelledError

            raise CancelledError("media job cancelled while held (test)")
        time.sleep(min(hb, max(0.0, end - time.monotonic())))


@activity.defn(name="media_job_execute")
def media_job_execute(inp: MediaJobExecInput) -> MediaJobExecResult:
    """Run one media job on the media worker (see ``media/media_job_exec.py``).

    Heartbeats progress every ``heartbeat_s``; a missed heartbeat lets Temporal retry the activity on another worker.
    Cancellation (user cancel, job timeout, temp-disk quota, worker shutdown after the grace period) kills every FFmpeg
    process tree of the job; nothing is committed. Outputs are committed atomically at the end, then a commit record;
    a retry that finds a valid commit record returns it (same output hash, no second render)."""
    import contextvars

    from temporalio.exceptions import CancelledError

    from brain_nexus.media import media_job_exec as X
    from brain_nexus.media.media_jobs import job_store
    from brain_nexus.media.render import engine, remote
    from brain_nexus.media.render.pipelines import RenderContext
    from brain_nexus.media.store import LocalAssetStore, MediaStoreError, StoreScopeError, _check

    info = activity.info()
    ident = _identity()
    me = {"job_id": inp.job_id, "attempt": inp.attempt, "activity_attempt": info.attempt, "worker": ident}
    try:  # Mission 39 lane F: the shared local volume or (BN_MEDIA_STORE_BACKEND=s3) the S3-compatible store
        real = job_store()  # Mission 41 lane B: or Cloudinary, authorized by the database-issued grant
    except MediaStoreError as e:
        code = getattr(e, "code", None)
        if code == "CLOUDINARY_NOT_AUTHORIZED":  # fail closed and explicit: no silent fallback to another store
            raise ApplicationError(f"media store not authorized: {str(e)[:200]}", type="CLOUDINARY_NOT_AUTHORIZED",
                                   non_retryable=True) from None
        raise ApplicationError(f"media store misconfigured: {str(e)[:200]}", type="MEDIA_STORE_NOT_CONFIGURED",
                               non_retryable=False) from None
    if real is None:
        raise ApplicationError("BN_MEDIA_STORE_DIR (the shared media volume) is not set on this media worker",
                               type="MEDIA_STORE_NOT_CONFIGURED", non_retryable=False)
    try:
        _check(inp.tenant_id, inp.brand_id)
    except StoreScopeError as e:
        raise ApplicationError(str(e), type="INPUT_INVALID", non_retryable=True) from None
    hb = max(0.1, min(float(inp.heartbeat_s), 60.0))
    prog = _Progress(me)
    inj = _test_inject(inp, info.attempt)
    marker_dir = scratch_root() / "markers"

    def result(rec: dict[str, Any], reused: bool, n_ffmpeg: int = 0) -> MediaJobExecResult:
        return MediaJobExecResult(status="SUCCEEDED", job_id=inp.job_id, attempt=inp.attempt, job_type=inp.job_type,
                                  output_sha256=rec["output_sha256"], outputs=list(rec["outputs"]),
                                  result=rec["result"], reused=reused, activity_attempt=info.attempt,
                                  worker_role="media", worker_pid=os.getpid(), worker_identity=ident,
                                  ffmpeg_processes=n_ffmpeg)

    with _beating(hb, prog.details):  # verifies the hash of every stored output
        prior = X.load_commit(real, inp.tenant_id, inp.brand_id, inp.job_id, inp.attempt)
    if prior is not None:  # a previous activity attempt (possibly on a worker that died) already committed this job
        activity.heartbeat(prog.details(stage="reused"))
        return result(prior, True)

    jobdir = scratch_root() / "jobs" / inp.tenant_id / inp.brand_id / f"{inp.job_id}-a{inp.attempt}-t{info.attempt}"
    X.remove_tree(jobdir)
    (jobdir / "work").mkdir(parents=True, exist_ok=True)
    store = X.StagedStore(real, LocalAssetStore(jobdir / "stage"))
    ctx = RenderContext(store=store, tenant_id=inp.tenant_id, brand_id=inp.brand_id, as_of=inp.as_of,
                        workdir=jobdir / "work", recorded_by=inp.actor_id[:120], correlation_id=inp.correlation_id)
    deadline = time.monotonic() + max(1.0, float(inp.timeout_s))
    ctl = engine.JobControl(threads=max(1, int(inp.ffmpeg_threads)), deadline=deadline)
    quota = max(1, int(inp.disk_quota_mb)) * 1024 * 1024

    def body() -> tuple[dict[str, Any], str | None]:
        t1, t2 = engine.bind_job_control(ctl), remote.bind_local_only()
        try:
            if inj.get("ffmpeg_hold_s"):
                d = jobdir / "work" / "hold"
                d.mkdir(parents=True, exist_ok=True)
                engine.run_ffmpeg(["-re", "-f", "lavfi", "-i", f"nullsrc=s=16x16:r=5:d={float(inj['ffmpeg_hold_s'])}",
                                   "-f", "null", "-"], cwd=d, timeout_s=3600)
            return X.run_handler(inp.job_type, inp.params, inp.internal, ctx, prog)
        finally:
            remote.unbind_local_only(t2)
            engine.unbind_job_control(t1)

    failure: tuple[str, str] | None = None
    with ThreadPoolExecutor(max_workers=1, thread_name_prefix="media-job") as ex:
        fut = ex.submit(contextvars.copy_context().run, body)
        try:
            while True:
                activity.heartbeat(prog.details(ffmpeg_running=ctl.running()))
                if inj.get("ffmpeg_hold_s") and ctl.running():
                    m = marker_dir / f"{inp.job_id}.ffmpeg"
                    if not m.exists():
                        m.parent.mkdir(parents=True, exist_ok=True)
                        m.write_text(json.dumps({"pid": os.getpid(), "pids": [p.pid for p in list(ctl._procs)]}),
                                     encoding="utf-8")
                try:
                    out, primary = fut.result(timeout=hb)
                    break
                except FutureTimeout:
                    pass
                if activity.is_cancelled():
                    raise CancelledError("media job cancelled")
                if time.monotonic() > deadline:
                    failure = ("JOB_TIMEOUT", f"{inp.job_type} exceeded its {inp.timeout_s:g}s limit")
                elif X.dir_bytes(jobdir) > quota:
                    failure = ("DISK_QUOTA_EXCEEDED", f"job temp files exceeded {inp.disk_quota_mb} MB")
                if failure:
                    ctl.cancel(failure[0])
                    try:
                        fut.result(timeout=60)
                    except Exception:  # noqa: BLE001 - the cancelled render's own error is superseded by ``failure``
                        pass
                    raise ApplicationError(failure[1], type=failure[0], non_retryable=True)
        except BaseException as e:  # incl. the SDK's thread-cancel CancelledError
            if isinstance(e, ApplicationError) and failure:
                X.remove_tree(jobdir)
                raise
            shutdown = activity.is_worker_shutdown()
            ctl.cancel("worker shutdown" if shutdown else "cancelled")  # kill every FFmpeg process tree now
            try:
                fut.result(timeout=60)
            except BaseException:  # noqa: BLE001 - the render's own failure after the kill is expected
                pass
            X.remove_tree(jobdir)
            if isinstance(e, X.JobFailure):
                raise ApplicationError(e.detail, *([e.details] if e.details else []), type=e.code,
                                       non_retryable=not e.retryable) from None
            if isinstance(e, (engine.RenderError, engine.RendererUnavailable)):
                code = "RENDERER_UNAVAILABLE" if isinstance(e, engine.RendererUnavailable) else "RENDER_FAILED"
                raise ApplicationError(str(e)[:500], type=code, non_retryable=True) from None
            if shutdown and not isinstance(e, ApplicationError):  # hand the job back: another worker retries it
                raise ApplicationError("media worker shutting down; job handed back", type="WORKER_SHUTDOWN",
                                       non_retryable=False) from None
            raise
    if ctl.cancelled:
        X.remove_tree(jobdir)
        raise CancelledError("media job cancelled")
    if not primary:
        X.remove_tree(jobdir)
        raise ApplicationError(f"{inp.job_type} produced no output", type="RENDER_FAILED", non_retryable=True)
    try:
        if inj.get("hold_before_commit_s"):
            _hold(float(inj["hold_before_commit_s"]), hb, lambda: prog.details(stage="pre-commit"),
                  marker_dir / f"{inp.job_id}.precommit", {"attempt": info.attempt})
        prog("committing", 95)
        # the commit must not be torn, and on a remote store it can outlast the heartbeat timeout
        with _beating(hb, prog.details), activity.shield_thread_cancel_exception():
            outputs = store.commit(inp.tenant_id, inp.brand_id)
            rec = {"job_id": inp.job_id, "attempt": inp.attempt, "job_type": inp.job_type, "output_sha256": primary,
                   "outputs": outputs, "result": out, "result_sha256": X.output_digest(out),
                   "committed_by": ident, "activity_attempt": info.attempt, "synthetic": True, "publish": "BLOCKED"}
            X.write_commit(real, inp.tenant_id, inp.brand_id, inp.job_id, inp.attempt, rec)
        with _LEDGER_LOCK, (scratch_root() / "media_jobs.log").open("a", encoding="utf-8") as f:
            f.write(json.dumps({"job_id": inp.job_id, "attempt": inp.attempt, "pid": os.getpid(),
                                "activity_attempt": info.attempt, "output_sha256": primary}) + "\n")
    finally:
        X.remove_tree(jobdir)  # temp dirs (staging + work) never outlive the activity
    if inj.get("hold_after_commit_s"):
        _hold(float(inj["hold_after_commit_s"]), hb, lambda: prog.details(stage="committed"),
              marker_dir / f"{inp.job_id}.holding", {"attempt": info.attempt})
    return result(rec, False, ctl.started)
