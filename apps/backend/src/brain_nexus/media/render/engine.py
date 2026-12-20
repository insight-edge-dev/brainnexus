"""Renderer runtime: FFmpeg discovery, bounded subprocess execution, probing, and the bundled font (Batch 7 lane C).

* FFmpeg comes only from the dev-only ``imageio-ffmpeg`` wheel (bundled GPLv3 FFmpeg build, sandbox only; production
  images exclude it). When it is absent, or ``BN_MEDIA_RENDERER=off``, every video/audio renderer returns a structured
  ``RENDERER_UNAVAILABLE`` result instead of raising or guessing.
* FFmpeg is always called with an argument list (never a shell), a working directory owned by the caller, a timeout,
  ``-nostdin`` and ``-protocol_whitelist file`` so no network protocol can be opened.
* ``probe`` parses ``ffmpeg -i`` stderr (no ffprobe ships with the wheel): container, codec, pixel format, size, fps,
  duration, audio codec / sample rate. Fields that cannot be read stay ``None``.
* Fonts: Pillow's bundled default font (Aileron Regular, a limited character set) is used for every text render so
  output never depends on host fonts. It is written to a caller-owned directory for libass (``fontsdir``).
"""

from __future__ import annotations

import os
import re
import subprocess
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from brain_nexus.media.render import ffmpeg_caps  # Batch 9 lane 4: BN_FFMPEG_PATH, probe, encoder selection

RENDERER_ENV = "BN_MEDIA_RENDERER"  # "off" disables FFmpeg rendering (production images ship without FFmpeg)
DEFAULT_TIMEOUT_S = 180
FONT_NAME = "Aileron"
FONT_FILE = "bn-default-aileron.ttf"
FONT_LICENSE = ("Aileron Regular (Sora Sagano, dotcolon.net) bundled with Pillow 13.0.0: CC0 1.0 per the designer's page "
                "https://dotcolon.net/font/aileron/ (read 2026-12-20, Batch 8 lane C); Pillow's docs state no licence; "
                "bundled file version not verified; owner licence review PENDING")
FFMPEG_LICENSE = ("FFmpeg 9.0.2 GPLv3 build bundled by imageio-ffmpeg 0.8.2 (BSD-2 wrapper), includes libx264 (GPL) and "
                  "libass: SANDBOX ONLY; production needs a licensing decision (PENDING_OWNER)")


class RendererUnavailable(RuntimeError):
    """Raised internally; public renderers convert it to a ``RenderFailure`` with ``code=RENDERER_UNAVAILABLE``."""

    code = "RENDERER_UNAVAILABLE"


class RenderError(RuntimeError):
    code = "RENDER_FAILED"


class RenderFailure(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    ok: Literal[False] = False
    code: Literal["RENDERER_UNAVAILABLE", "RENDER_FAILED", "INPUT_INVALID"]
    reason: str
    synthetic: Literal[True] = True


def ffmpeg_path() -> str | None:
    """Path of the FFmpeg binary to use, or None when rendering is disabled, no binary is configured/installed, or the
    configured licence policy refuses the build (Batch 9 lane 4: ``BN_FFMPEG_PATH`` + ``ffmpeg_caps``)."""
    if os.environ.get(RENDERER_ENV, "").strip().lower() in ("off", "0", "false", "disabled"):
        return None
    path, _src, _why = ffmpeg_caps.resolve_binary(_ffmpeg_from_wheel)
    if path is not None and ffmpeg_caps.policy_from_env() == "lgpl_only":
        c = capabilities()
        if c.enable_gpl or c.enable_nonfree or c.version is None:
            return None
    return path


def capabilities() -> ffmpeg_caps.FFmpegCapabilities:
    """Startup capability probe of the configured FFmpeg (cached): version, licence flags, encoders, filters."""
    if os.environ.get(RENDERER_ENV, "").strip().lower() in ("off", "0", "false", "disabled"):
        return ffmpeg_caps.FFmpegCapabilities(status="RENDERER_UNAVAILABLE", reason=f"{RENDERER_ENV}=off",
                                              path_source="none", policy=ffmpeg_caps.policy_from_env())
    path, src, why = ffmpeg_caps.resolve_binary(_ffmpeg_from_wheel)
    return ffmpeg_caps.probe_capabilities(path, src, why)


def h264_encoder() -> str:
    """The selected H.264 encoder; RendererUnavailable when none is usable under the licence policy."""
    c = capabilities()
    if c.status != "AVAILABLE" or c.selected_h264_encoder is None:
        raise RendererUnavailable(f"{c.reason}")
    return c.selected_h264_encoder


@lru_cache(maxsize=1)
def _ffmpeg_from_wheel() -> str | None:
    try:
        import imageio_ffmpeg  # dev-only dependency
    except ImportError:
        return None
    try:
        p = imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:  # noqa: BLE001 - the wheel raises RuntimeError when its binary is missing
        return None
    return p if p and Path(p).is_file() else None


def require_ffmpeg() -> str:
    p = ffmpeg_path()
    if p is None:
        raise RendererUnavailable("FFmpeg renderer unavailable (BN_FFMPEG_PATH unset or invalid and the dev-only "
                                  "imageio-ffmpeg not installed, the licence policy refused the build, or "
                                  f"{RENDERER_ENV}=off); video/audio rendering is disabled in this image")
    return p


def run_ffmpeg(args: list[str], *, cwd: Path, timeout_s: int = DEFAULT_TIMEOUT_S) -> str:
    """Run FFmpeg with an argument list in ``cwd``; returns stderr. Raises RenderError on non-zero exit/timeout."""
    exe = require_ffmpeg()
    cmd = [exe, "-hide_banner", "-nostdin", "-loglevel", "error", "-protocol_whitelist", "file,pipe", *args]
    try:
        cp = subprocess.run(cmd, cwd=str(cwd), capture_output=True, timeout=timeout_s, check=False,  # noqa: S603
                            stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired as e:
        raise RenderError(f"ffmpeg timed out after {timeout_s}s") from e
    err = cp.stderr.decode("utf-8", "replace")
    if cp.returncode != 0:
        raise RenderError(f"ffmpeg exited {cp.returncode}: {err.strip()[-400:]}")
    return err


class ProbeInfo(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    container: str | None = None
    duration_ms: int | None = None
    video_codec: str | None = None
    pix_fmt: str | None = None
    width: int | None = None
    height: int | None = None
    fps: float | None = None
    audio_codec: str | None = None
    sample_rate_hz: int | None = None
    channels: str | None = None
    subtitle_streams: int = 0


_DUR = re.compile(r"Duration: (\d+):(\d{2}):(\d{2})\.(\d{2})")
_INPUT = re.compile(r"Input #0, ([^,\s]+)")
_VID = re.compile(r"Stream #\S+: Video: (\w+)[^,]*, (\w+)[^,]*(?:\([^)]*\))?, (\d+)x(\d+)")
_FPS = re.compile(r"(\d+(?:\.\d+)?) fps")
_AUD = re.compile(r"Stream #\S+: Audio: (\w+)[^,]*, (\d+) Hz, (\w+)")


def probe(path: Path, *, timeout_s: int = 30) -> ProbeInfo:
    """Read stream metadata with ``ffmpeg -i`` (exit code 1 is expected: no output file)."""
    exe = require_ffmpeg()
    cp = subprocess.run([exe, "-hide_banner", "-nostdin", "-protocol_whitelist", "file", "-i", path.name],  # noqa: S603
                        cwd=str(path.parent), capture_output=True, timeout=timeout_s, check=False,
                        stdin=subprocess.DEVNULL)
    s = cp.stderr.decode("utf-8", "replace")
    out: dict[str, object] = {}
    if m := _INPUT.search(s):
        out["container"] = m.group(1)
    if m := _DUR.search(s):
        h, mi, se, cs = (int(x) for x in m.groups())
        out["duration_ms"] = ((h * 60 + mi) * 60 + se) * 1000 + cs * 10
    for line in s.splitlines():
        if (m := _VID.search(line)) and "video_codec" not in out:
            out.update(video_codec=m.group(1), pix_fmt=m.group(2), width=int(m.group(3)), height=int(m.group(4)))
            if f := _FPS.search(line):
                out["fps"] = float(f.group(1))
        elif (m := _AUD.search(line)) and "audio_codec" not in out:
            out.update(audio_codec=m.group(1), sample_rate_hz=int(m.group(2)), channels=m.group(3))
        elif "Subtitle:" in line:
            out["subtitle_streams"] = int(out.get("subtitle_streams", 0)) + 1  # type: ignore[call-overload]
    return ProbeInfo(**out)  # type: ignore[arg-type]


@lru_cache(maxsize=1)
def font_bytes() -> bytes:
    from PIL import ImageFont

    f = ImageFont.load_default(size=10)
    path = getattr(f, "path", None)
    if path is None or not hasattr(path, "getvalue"):
        raise RenderError("Pillow default TrueType font unavailable (FreeType support missing)")
    return path.getvalue()


def write_font_dir(d: Path) -> Path:
    d.mkdir(parents=True, exist_ok=True)
    (d / FONT_FILE).write_bytes(font_bytes())
    return d


def font(size: int):
    from PIL import ImageFont

    return ImageFont.load_default(size=size)


__all__ = ["DEFAULT_TIMEOUT_S", "FFMPEG_LICENSE", "FONT_LICENSE", "FONT_NAME", "ProbeInfo", "RENDERER_ENV",
           "RenderError", "RenderFailure", "RendererUnavailable", "ffmpeg_path", "font", "font_bytes", "probe",
           "require_ffmpeg", "run_ffmpeg", "write_font_dir", "capabilities", "h264_encoder"]
