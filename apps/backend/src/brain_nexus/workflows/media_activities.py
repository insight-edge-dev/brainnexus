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
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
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
