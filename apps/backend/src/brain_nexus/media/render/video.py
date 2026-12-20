"""Video timeline assembly with FFmpeg: scene stills -> H.264/AAC MP4 (Batch 7 lane C, sandbox, pre-T00).

``render_timeline`` takes a ``VideoTimeline`` (frame, fps, ordered scenes with a still image and a frame-snapped
duration, an audio track, optional subtitles) and produces an MP4: H.264 (libx264, High profile), ``yuv420p``, AAC
audio, ``+faststart``. Subtitles are burned in with libass (``subtitles`` filter, Pillow's bundled font through
``fontsdir`` so no host font is used) and/or returned as SRT/WebVTT sidecars. Every run happens in a caller-owned
working directory with relative file names; nothing outside it is read or written.

Determinism: encoder settings are fixed (``-threads 1``, bitexact flags, no metadata), so the same inputs give the
same bytes with the same FFmpeg build; the test suite asserts this.

``poster_frame`` (PNG) and ``low_res_preview`` (small MP4) derive previews from a rendered MP4.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from brain_nexus.media.render.engine import FONT_FILE, FONT_NAME, RenderError, run_ffmpeg, write_font_dir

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

    @property
    def duration_ms(self) -> int:
        return sum(s.duration_ms for s in self.scenes)


def _even(v: int) -> int:
    return v - (v % 2)


def render_timeline(tl: VideoTimeline, workdir: Path, *, out_name: str = "render.mp4", timeout_s: int = 300) -> Path:
    if tl.width % 2 or tl.height % 2:
        raise RenderError("yuv420p needs even frame dimensions")
    workdir.mkdir(parents=True, exist_ok=True)
    args: list[str] = ["-y"]
    for i, s in enumerate(tl.scenes):
        name = f"scene_{i:03d}.img"
        (workdir / name).write_bytes(s.image)
        args += ["-loop", "1", "-framerate", str(tl.fps), "-t", f"{s.duration_ms / 1000:.3f}", "-i", name]
    (workdir / "audio.wav").write_bytes(tl.audio_wav)
    args += ["-i", "audio.wav"]
    n = len(tl.scenes)
    parts = [f"[{i}:v]scale={tl.width}:{tl.height}:force_original_aspect_ratio=decrease,"
             f"pad={tl.width}:{tl.height}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={tl.fps},format=yuv420p[v{i}]"
             for i in range(n)]
    parts.append("".join(f"[v{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=0[vc]")
    last = "vc"
    if tl.srt and tl.burn_in:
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
             "-c:v", "libx264", "-preset", tl.preset, "-crf", str(tl.crf), "-profile:v", "high",
             "-pix_fmt", "yuv420p", "-r", str(tl.fps), "-g", str(tl.fps * 2), "-threads", "1",
             "-c:a", "aac", "-b:a", f"{tl.audio_bitrate_k}k", "-ar", "48000", "-ac", "2",
             "-movflags", "+faststart", "-map_metadata", "-1", "-map_chapters", "-1",
             "-fflags", "+bitexact", "-flags:v", "+bitexact", "-flags:a", "+bitexact", out_name]
    run_ffmpeg(args, cwd=workdir, timeout_s=timeout_s)
    out = workdir / out_name
    if not out.is_file() or out.stat().st_size == 0:
        raise RenderError("ffmpeg produced no output")
    return out


def poster_frame(mp4: Path, *, at_ms: int = 0, out_name: str = "poster.png") -> Path:
    run_ffmpeg(["-y", "-ss", f"{at_ms / 1000:.3f}", "-i", mp4.name, "-frames:v", "1", "-map_metadata", "-1",
                "-fflags", "+bitexact", "-flags:v", "+bitexact", out_name], cwd=mp4.parent)
    return mp4.parent / out_name


def low_res_preview(mp4: Path, *, max_side: int = 360, out_name: str = "preview.mp4") -> Path:
    vf = f"scale='if(gt(iw,ih),{_even(max_side)},-2)':'if(gt(iw,ih),-2,{_even(max_side)})'"
    run_ffmpeg(["-y", "-i", mp4.name, "-vf", vf, "-c:v", "libx264", "-preset", "veryfast", "-crf", "30",
                "-pix_fmt", "yuv420p", "-threads", "1", "-c:a", "aac", "-b:a", "64k", "-movflags", "+faststart",
                "-map_metadata", "-1", "-fflags", "+bitexact", "-flags:v", "+bitexact", "-flags:a", "+bitexact",
                out_name], cwd=mp4.parent)
    return mp4.parent / out_name


def clean_workdir(workdir: Path) -> None:
    shutil.rmtree(workdir, ignore_errors=True)


__all__ = ["FONT_FILE", "MAX_SCENES", "TimelineScene", "VideoTimeline", "clean_workdir", "low_res_preview",
           "poster_frame", "render_timeline"]
