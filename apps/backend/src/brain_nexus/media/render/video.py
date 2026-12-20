"""Video timeline assembly with FFmpeg: scene stills -> H.264/AAC MP4 (Batch 7 lane C, sandbox, pre-T00).

``render_timeline`` takes a ``VideoTimeline`` (frame, fps, ordered scenes with a still image and a frame-snapped
duration, an audio track, optional subtitles) and produces an MP4: H.264 (libx264, High profile), ``yuv420p``, AAC
audio, ``+faststart``. Subtitles are burned in with libass (``subtitles`` filter, Pillow's bundled font through
``fontsdir`` so no host font is used) and/or returned as SRT/WebVTT sidecars. Every run happens in a caller-owned
working directory with relative file names; nothing outside it is read or written.

Determinism: encoder settings are fixed (a fixed ``-threads`` count, bitexact flags, no metadata), so the same inputs
give the same bytes with the same FFmpeg build; the test suite asserts this. Each still is decoded once (ffconcat).

``poster_frame`` (PNG) and ``low_res_preview`` (small MP4) derive previews from a rendered MP4.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

import json

from brain_nexus.media.render import engine as _engine  # Batch 9 lane 4: encoder selection
from brain_nexus.media.render.engine import FONT_FILE, FONT_NAME, RenderError, run_ffmpeg, write_font_dir
from brain_nexus.media.render.ffmpeg_caps import encoder_args

MAX_SCENES = 400


class TimelineScene(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    scene_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$")
    image: bytes  # PNG/JPEG still at the frame size
    duration_ms: int = Field(ge=100, le=600_000)


class VideoTimeline(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    width: int = Field(ge=64, le=3840)
    height: int = Field(ge=64, le=3840)
    fps: int = Field(ge=1, le=60)
    scenes: tuple[TimelineScene, ...] = Field(min_length=1, max_length=MAX_SCENES)
    audio_wav: bytes  # assembled or synthetic audio (WAV); the output always has an AAC track
    srt: str | None = None
    burn_in: bool = True
    subtitle_font_px: int = Field(default=0, ge=0, le=200)  # 0 = derived from the frame height
    subtitle_margin_bottom_px: int = Field(default=0, ge=0, le=2000)
    crf: int = Field(default=23, ge=14, le=35)
    preset: Literal["ultrafast", "veryfast", "fast", "medium"] = "veryfast"
    audio_bitrate_k: int = Field(default=128, ge=64, le=320)
    # Batch 8 lane C: a FIXED encoder thread count (x264 output is repeatable for a given thread count; "auto" would
    # depend on the host CPU). 4 threads roughly halve a full-length 1080p render versus the Batch 7 single thread.
    threads: int = Field(default=4, ge=1, le=16)

    @property
    def duration_ms(self) -> int:
        return sum(s.duration_ms for s in self.scenes)


def _still_ext(data: bytes) -> str:
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:3] == b"\xff\xd8\xff":
        return "jpg"
    raise RenderError("scene still must be PNG or JPEG")


def _even(v: int) -> int:
    return v - (v % 2)


def render_timeline(tl: VideoTimeline, workdir: Path, *, out_name: str = "render.mp4", timeout_s: int = 300) -> Path:
    if tl.width % 2 or tl.height % 2:
        raise RenderError("yuv420p needs even frame dimensions")
    workdir.mkdir(parents=True, exist_ok=True)
    # Batch 8 lane C: each still is decoded ONCE through the ffconcat demuxer (per-scene ``duration``) and the ``fps``
    # filter repeats frames. The Batch 7 graph looped every still at the output rate (one PNG decode + scale + pad per
    # output frame), which made a full-length long-form render slow enough that callers rendered a truncated sample
    # below the PROPOSED long-form minimum (the C063 "encoding defect"). Scene boundaries are frame-snapped to 1/fps.
    lines = ["ffconcat version 1.0"]
    frames_total = 0
    for i, s in enumerate(tl.scenes):
        name = f"scene_{i:03d}.{_still_ext(s.image)}"
        (workdir / name).write_bytes(s.image)
        n_frames = max(1, round(s.duration_ms * tl.fps / 1000))
        frames_total += n_frames
        lines += [f"file {name}", f"duration {n_frames / tl.fps:.6f}"]
    lines.append(f"file scene_{len(tl.scenes) - 1:03d}.{_still_ext(tl.scenes[-1].image)}")  # ffconcat last-entry rule
    (workdir / "scenes.ffconcat").write_text("\n".join(lines) + "\n", encoding="ascii")
    (workdir / "audio.wav").write_bytes(tl.audio_wav)
    args: list[str] = ["-y", "-f", "concat", "-safe", "1", "-i", "scenes.ffconcat", "-i", "audio.wav"]
    n = 1
    parts = [f"[0:v]scale={tl.width}:{tl.height}:force_original_aspect_ratio=decrease,"
             f"pad={tl.width}:{tl.height}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={tl.fps},"
             f"trim=end_frame={frames_total},setpts=PTS-STARTPTS,format=yuv420p[vc]"]
    last = "vc"
    # Batch 9 lane 4: the H.264 encoder comes from the capability probe (BN_MEDIA_H264_ENCODERS / licence policy);
    # RendererUnavailable when none is usable. Burn-in needs the libass ``subtitles`` filter: without it the captions
    # ship as sidecars only and render_info.json says so.
    enc = _engine.h264_encoder()
    burn = bool(tl.srt and tl.burn_in and _engine.capabilities().subtitle_burn_in)
    if burn:
        (workdir / "subs.srt").write_text(tl.srt, encoding="utf-8")
        write_font_dir(workdir / "fonts")
        # libass scales SRT styles against PlayResY=288: convert pixel sizes to that space
        px = tl.subtitle_font_px or max(16, tl.height // 24)
        size = max(6, round(px * 288 / tl.height))
        margin = round((tl.subtitle_margin_bottom_px or tl.height // 12) * 288 / tl.height)
        style = (f"FontName={FONT_NAME},FontSize={size},PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,"
                 f"BorderStyle=3,Outline=1,Shadow=0,Alignment=2,MarginV={margin}")
        parts.append(f"[vc]subtitles=subs.srt:fontsdir=fonts:force_style='{style}'[vs]")
        last = "vs"
    dur = f"{tl.duration_ms / 1000:.3f}"
    args += ["-filter_complex", ";".join(parts), "-map", f"[{last}]", "-map", f"{n}:a",
             "-af", f"apad,atrim=0:{dur}", "-t", dur,
             *encoder_args(enc, width=tl.width, height=tl.height, fps=tl.fps, crf=tl.crf, preset=tl.preset),
             "-pix_fmt", "yuv420p", "-r", str(tl.fps), "-g", str(tl.fps * 2), "-threads", str(tl.threads),
             "-c:a", "aac", "-b:a", f"{tl.audio_bitrate_k}k", "-ar", "48000", "-ac", "2",
             "-movflags", "+faststart", "-map_metadata", "-1", "-map_chapters", "-1",
             "-fflags", "+bitexact", "-flags:v", "+bitexact", "-flags:a", "+bitexact", out_name]
    run_ffmpeg(args, cwd=workdir, timeout_s=timeout_s)
    out = workdir / out_name
    if not out.is_file() or out.stat().st_size == 0:
        raise RenderError("ffmpeg produced no output")
    (workdir / f"{out_name}.render_info.json").write_text(json.dumps(
        {"h264_encoder": enc, "subtitles_burned_in": burn,
         "subtitle_burn_in_skipped": bool(tl.srt and tl.burn_in and not burn)}), encoding="utf-8")
    return out


def render_info(mp4: Path) -> dict:
    """Encoder / burn-in facts written next to a ``render_timeline`` output (Batch 9 lane 4)."""
    p = mp4.parent / f"{mp4.name}.render_info.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}


def poster_frame(mp4: Path, *, at_ms: int = 0, out_name: str = "poster.png") -> Path:
    run_ffmpeg(["-y", "-ss", f"{at_ms / 1000:.3f}", "-i", mp4.name, "-frames:v", "1", "-map_metadata", "-1",
                "-fflags", "+bitexact", "-flags:v", "+bitexact", out_name], cwd=mp4.parent)
    return mp4.parent / out_name


def low_res_preview(mp4: Path, *, max_side: int = 360, out_name: str = "preview.mp4") -> Path:
    # Batch 8 lane C: setsar=1 keeps square pixels (the rounded -2 side otherwise gave e.g. 360x202 with a 1012:1011
    # SAR, so the container's display size read 359x202 instead of the encoded 360x202)
    vf = f"scale='if(gt(iw,ih),{_even(max_side)},-2)':'if(gt(iw,ih),-2,{_even(max_side)})',setsar=1"
    enc = _engine.h264_encoder()  # Batch 9 lane 4
    run_ffmpeg(["-y", "-i", mp4.name, "-vf", vf,
                *encoder_args(enc, width=max_side, height=max_side, fps=30, crf=30, still=False),
                "-pix_fmt", "yuv420p", "-threads", "1", "-c:a", "aac", "-b:a", "64k", "-movflags", "+faststart",
                "-map_metadata", "-1", "-fflags", "+bitexact", "-flags:v", "+bitexact", "-flags:a", "+bitexact",
                out_name], cwd=mp4.parent)
    return mp4.parent / out_name


def clean_workdir(workdir: Path) -> None:
    shutil.rmtree(workdir, ignore_errors=True)


__all__ = ["render_info", "FONT_FILE", "MAX_SCENES", "TimelineScene", "VideoTimeline", "clean_workdir", "low_res_preview",
           "poster_frame", "render_timeline"]
