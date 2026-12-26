"""FFmpeg deployment: configurable binary, startup capability probe, licence flags, H.264 encoder selection
(Batch 9 lane 4, sandbox, pre-T00).

The owner decides which FFmpeg distribution production uses (``docs/sandbox/B8_C_ffmpeg_licensing.md``; PENDING_OWNER).
This module makes that a configuration change instead of a code change, and never accepts a licence itself:

* ``BN_FFMPEG_PATH``                   absolute path of the FFmpeg binary to use. When set, ONLY that binary is used
                                       (an invalid path means RENDERER_UNAVAILABLE; there is no silent fallback to the
                                       dev-only ``imageio-ffmpeg`` wheel). Unset: the dev wheel (sandbox only).
* ``BN_MEDIA_FFMPEG_LICENSE_POLICY``   ``any`` (sandbox default) or ``lgpl_only``: a build configured with
                                       ``--enable-gpl`` or ``--enable-nonfree`` is then refused (RENDERER_UNAVAILABLE),
                                       and the GPL encoder libx264 is never selected.
* ``BN_MEDIA_H264_ENCODERS``           comma-separated preference list (default ``DEFAULT_H264_PREFERENCE``). The first
                                       encoder that the build lists, that the policy allows and that passes a tiny
                                       trial encode on this host is selected; none => RENDERER_UNAVAILABLE.

The probe runs ``ffmpeg -version``, ``-encoders``, ``-decoders`` and ``-filters`` (argument lists, no shell, timeouts,
stdin closed). Results are cached per (path, size, mtime, policy, preference). The reported ``licence_class`` is a
reading of the build flags only, never a licence decision (``licence_decision`` is always ``PENDING_OWNER``).
"""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
import tempfile
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

FFMPEG_PATH_ENV = "BN_FFMPEG_PATH"
LICENSE_POLICY_ENV = "BN_MEDIA_FFMPEG_LICENSE_POLICY"
ENCODERS_ENV = "BN_MEDIA_H264_ENCODERS"
# libx264 first keeps today's deterministic sandbox output; production sets the env var per the owner's choice.
DEFAULT_H264_PREFERENCE = ("libx264", "libopenh264", "h264_qsv", "h264_amf", "h264_nvenc", "h264_mf")
GPL_ENCODERS = frozenset({"libx264", "libx264rgb"})
# encoders this renderer knows how to drive (argument sets below). VAAPI/D3D12 need a device upload graph: not wired.
SUPPORTED_H264 = frozenset({"libx264", "libopenh264", "h264_qsv", "h264_amf", "h264_nvenc", "h264_mf"})
PROBE_TIMEOUT_S = 20
Policy = Literal["any", "lgpl_only"]


class FFmpegCapabilities(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    status: Literal["AVAILABLE", "RENDERER_UNAVAILABLE"]
    reason: str
    path_source: Literal["BN_FFMPEG_PATH", "dev_wheel", "none"]
    binary_name: str | None = None  # file name only (no host path in API output)
    binary_sha256: str | None = None
    version: str | None = None
    configure_flags: tuple[str, ...] = ()
    enable_gpl: bool = False
    enable_nonfree: bool = False
    enable_version3: bool = False
    licence_class: Literal["LGPL", "GPL", "NONFREE_NOT_REDISTRIBUTABLE", "UNKNOWN"] = "UNKNOWN"
    licence_decision: Literal["PENDING_OWNER"] = "PENDING_OWNER"
    policy: Policy = "any"
    h264_encoders_listed: tuple[str, ...] = ()
    h264_trials: dict[str, bool] = {}
    selected_h264_encoder: str | None = None
    selected_encoder_gpl: bool | None = None
    aac_encoder: bool = False
    pcm_encoder: bool = False
    decoders: dict[str, bool] = {}  # mp3, aac, opus, flac, pcm_s16le
    filters: dict[str, bool] = {}  # subtitles (libass), sidechaincompress, loudnorm
    subtitle_burn_in: bool = False
    synthetic: Literal[True] = True


def policy_from_env() -> Policy:
    v = (os.environ.get(LICENSE_POLICY_ENV) or "any").strip().lower()
    return "lgpl_only" if v in ("lgpl_only", "lgpl", "lgpl-only") else "any"


def preference_from_env() -> tuple[str, ...]:
    raw = os.environ.get(ENCODERS_ENV)
    if not raw:
        return DEFAULT_H264_PREFERENCE
    return tuple(x.strip() for x in raw.split(",") if x.strip() in SUPPORTED_H264)


def _run(exe: str, args: list[str]) -> str:
    cp = subprocess.run([exe, "-hide_banner", *args], capture_output=True, timeout=PROBE_TIMEOUT_S,  # noqa: S603
                        check=False, stdin=subprocess.DEVNULL)
    return (cp.stdout + cp.stderr).decode("utf-8", "replace")


_ENC_LINE = re.compile(r"^\s*([VAS])[A-Z.]{5}\s+(\S+)\s", re.MULTILINE)
_FILTER_LINE = re.compile(r"^\s*[A-Z.]{2,3}\s+(\S+)\s", re.MULTILINE)


def parse_codec_list(text: str) -> set[str]:
    """Names from ``ffmpeg -encoders`` / ``-decoders`` output (lines like `` V....D libx264  ...``)."""
    return {m.group(2) for m in _ENC_LINE.finditer(text) if m.group(2) != "="}


def parse_filter_list(text: str) -> set[str]:
    return {m.group(1) for m in _FILTER_LINE.finditer(text)}


def parse_version(text: str) -> tuple[str | None, tuple[str, ...]]:
    ver = re.search(r"ffmpeg version (\S+)", text)
    conf = re.search(r"configuration:(.*)", text)
    flags = tuple(conf.group(1).split()) if conf else ()
    return (ver.group(1) if ver else None), flags


def licence_class(flags: tuple[str, ...]) -> Literal["LGPL", "GPL", "NONFREE_NOT_REDISTRIBUTABLE", "UNKNOWN"]:
    if not flags:
        return "UNKNOWN"
    if "--enable-nonfree" in flags:
        return "NONFREE_NOT_REDISTRIBUTABLE"
    if "--enable-gpl" in flags:
        return "GPL"
    return "LGPL"


def encoder_args(encoder: str, *, width: int, height: int, fps: int, crf: int = 23, preset: str = "veryfast",
                 still: bool = True) -> list[str]:
    """Video encoder arguments for one supported H.264 encoder (yuv420p input)."""
    if encoder == "libx264":
        a = ["-c:v", "libx264", "-preset", preset]
        if still:
            a += ["-tune", "stillimage"]
        return a + ["-crf", str(crf), "-profile:v", "high"]
    # bitrate-controlled encoders: ~0.08 bits per pixel per frame, scaled from the CRF knob, floor 300 kbit/s
    kbps = max(300, int(width * height * fps * 0.08 * (2 ** ((23 - crf) / 6)) / 1000))
    if encoder == "libopenh264":
        return ["-c:v", "libopenh264", "-b:v", f"{kbps}k"]
    if encoder in ("h264_qsv", "h264_amf", "h264_nvenc", "h264_mf"):
        return ["-c:v", encoder, "-b:v", f"{kbps}k"]
    raise ValueError(f"unsupported H.264 encoder {encoder!r}")


def _trial(exe: str, encoder: str) -> bool:
    """Encode 3 frames of a 128x128 colour source to a temporary MP4; True when FFmpeg exits 0 with output."""
    with tempfile.TemporaryDirectory(prefix="bn-ffprobe-") as d:
        cmd = [exe, "-hide_banner", "-nostdin", "-loglevel", "error", "-f", "lavfi", "-i",
               "color=c=gray:s=128x128:r=30:d=0.1", "-frames:v", "3", "-pix_fmt", "yuv420p",
               *encoder_args(encoder, width=128, height=128, fps=30), "-y", "t.mp4"]
        try:
            cp = subprocess.run(cmd, cwd=d, capture_output=True, timeout=PROBE_TIMEOUT_S, check=False,  # noqa: S603
                                stdin=subprocess.DEVNULL)
        except (subprocess.TimeoutExpired, OSError):
            return False
        out = Path(d) / "t.mp4"
        return cp.returncode == 0 and out.is_file() and out.stat().st_size > 0


def _sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def resolve_binary(wheel_finder) -> tuple[str | None, Literal["BN_FFMPEG_PATH", "dev_wheel", "none"], str]:
    """(path, source, reason). ``BN_FFMPEG_PATH`` wins and never falls back to the dev wheel."""
    configured = (os.environ.get(FFMPEG_PATH_ENV) or "").strip()
    if configured:
        p = Path(configured)
        if not p.is_absolute():
            return None, "BN_FFMPEG_PATH", f"{FFMPEG_PATH_ENV} must be an absolute path"
        if not p.is_file():
            return None, "BN_FFMPEG_PATH", f"{FFMPEG_PATH_ENV} does not point to a file"
        return str(p), "BN_FFMPEG_PATH", "configured binary"
    w = wheel_finder()
    if w is None:
        return None, "none", "no FFmpeg: BN_FFMPEG_PATH unset and the dev-only imageio-ffmpeg wheel is not installed"
    return w, "dev_wheel", "dev-only imageio-ffmpeg wheel (sandbox only)"


def probe_capabilities(path: str | None, source: Literal["BN_FFMPEG_PATH", "dev_wheel", "none"], reason: str, *,
                       policy: Policy | None = None, preference: tuple[str, ...] | None = None) -> FFmpegCapabilities:
    pol = policy or policy_from_env()
    pref = preference if preference is not None else preference_from_env()
    if path is None:
        return FFmpegCapabilities(status="RENDERER_UNAVAILABLE", reason=reason, path_source=source, policy=pol)
    st = Path(path).stat()
    return _probe_cached(path, st.st_size, st.st_mtime_ns, source, pol, pref)


@lru_cache(maxsize=16)
def _probe_cached(path: str, _size: int, _mtime: int, source: Literal["BN_FFMPEG_PATH", "dev_wheel", "none"],
                  pol: Policy, pref: tuple[str, ...]) -> FFmpegCapabilities:
    base = {"path_source": source, "binary_name": Path(path).name, "policy": pol}
    try:
        ver_text = _run(path, ["-version"])
        enc = parse_codec_list(_run(path, ["-encoders"]))
        dec = parse_codec_list(_run(path, ["-decoders"]))
        flt = parse_filter_list(_run(path, ["-filters"]))
    except (subprocess.TimeoutExpired, OSError) as e:
        return FFmpegCapabilities(status="RENDERER_UNAVAILABLE", reason=f"FFmpeg probe failed: {type(e).__name__}",
                                  **base)
    version, flags = parse_version(ver_text)
    if version is None:
        return FFmpegCapabilities(status="RENDERER_UNAVAILABLE", reason="binary did not identify as FFmpeg", **base)
    gpl, nonfree = "--enable-gpl" in flags, "--enable-nonfree" in flags
    listed = tuple(e for e in pref if e in enc) + tuple(sorted(e for e in enc if e.startswith("h264_") or
                                                                e in ("libx264", "libopenh264")) )
    listed = tuple(dict.fromkeys(listed))
    filters = {f: f in flt for f in ("subtitles", "sidechaincompress", "loudnorm", "fps", "scale", "pad", "perspective")}
    info = dict(base, binary_sha256=_sha256_file(Path(path)), version=version, configure_flags=flags,
                enable_gpl=gpl, enable_nonfree=nonfree, enable_version3="--enable-version3" in flags,
                licence_class=licence_class(flags), h264_encoders_listed=listed, aac_encoder="aac" in enc,
                pcm_encoder="pcm_s16le" in enc,
                decoders={d: d in dec for d in ("mp3", "aac", "opus", "flac", "pcm_s16le", "png", "mjpeg")},
                filters=filters, subtitle_burn_in=filters["subtitles"])
    if pol == "lgpl_only" and (gpl or nonfree):
        return FFmpegCapabilities(status="RENDERER_UNAVAILABLE", **info,
                                  reason="licence policy lgpl_only refuses this build ("
                                         + ", ".join(f for f in ("--enable-gpl", "--enable-nonfree") if f in flags)
                                         + "): configure an LGPL build via BN_FFMPEG_PATH")
    trials: dict[str, bool] = {}
    chosen = None
    for e in pref:
        if e not in enc or e not in SUPPORTED_H264 or (pol == "lgpl_only" and e in GPL_ENCODERS):
            continue
        trials[e] = _trial(path, e)
        if trials[e]:
            chosen = e
            break
    missing = [n for n, ok in (("aac encoder", info["aac_encoder"]), ("pcm_s16le encoder", info["pcm_encoder"]),
                               ("fps/scale/pad filters", all(filters[f] for f in ("fps", "scale", "pad"))))
               if not ok]
    if chosen is None or missing:
        why = []
        if chosen is None:
            why.append("no usable H.264 encoder from preference " + ",".join(pref)
                       + (" (trial failed: " + ",".join(k for k, v in trials.items() if not v) + ")" if trials else ""))
        if missing:
            why.append("missing " + ", ".join(missing))
        return FFmpegCapabilities(status="RENDERER_UNAVAILABLE", reason="; ".join(why), h264_trials=trials, **info)
    return FFmpegCapabilities(status="AVAILABLE", reason=f"{source}: H.264 via {chosen}", h264_trials=trials,
                              selected_h264_encoder=chosen, selected_encoder_gpl=chosen in GPL_ENCODERS, **info)


def clear_cache() -> None:
    _probe_cached.cache_clear()


__all__ = ["DEFAULT_H264_PREFERENCE", "ENCODERS_ENV", "FFMPEG_PATH_ENV", "FFmpegCapabilities", "GPL_ENCODERS",
           "LICENSE_POLICY_ENV", "SUPPORTED_H264", "clear_cache", "encoder_args", "licence_class",
           "parse_codec_list", "parse_filter_list", "parse_version", "policy_from_env", "preference_from_env",
           "probe_capabilities", "resolve_binary"]
