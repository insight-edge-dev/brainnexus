"""Scene composition, transitions, narration alignment, audio mix and final encode (Mission 39 lane F; sandbox).

* **Clips.** Scene ``i`` is encoded for ``duration_i + T_{i+1}`` (the next scene's transition overlap), so an
  ``xfade`` into scene ``i+1`` starts exactly at its storyboard start: every scene keeps its start time and the total
  equals the storyboard duration (frame-exact). A ``cut`` joins with ``concat``.
* **Narration alignment.** Each narration clip is placed at its scene's ``narration_start_ms`` (lead-in after the scene
  start) with ``adelay``; the bed is a silent (or SYNTHETIC tone) track of the exact timeline length. A presenter scene
  whose clip carries its own (lip-synced / provider) voice contributes the clip's audio instead of a narration clip.
* **Loudness.** The mix is normalised with the existing mixer target (``loudnorm=I=-16:TP=-1.5:LRA=11``, identical to
  ``render/audio.py``) and measured afterwards with EBU R128 (``media.loudness``); the target is a SANDBOX assumption
  PENDING_OWNER, so a deviation is flagged, never hidden.
* **Subtitles** come from the narration windows (start = narration start, end = start + measured narration length),
  split by the existing caption rules (``subtitles.cues_from_script``), rendered as SRT + WebVTT and checked with the
  existing sync report (``render.production.subtitle_sync_report``). Optional burn-in uses libass with the bundled font.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from brain_nexus.media import subtitles
from brain_nexus.media.composer import captions
from brain_nexus.media.composer.storyboard import ProductionStoryboard
from brain_nexus.media.render import engine

LOUDNORM = "loudnorm=I=-16:TP=-1.5:LRA=11"
SAMPLE_RATE = 48_000


@dataclass
class AudioPlacement:
    path: Path  # staged file inside the work directory
    start_ms: int
    max_ms: int | None = None  # trimmed to this length (a narration never runs into the next scene)
    sha256: str = ""
    role: str = "narration"


@dataclass
class ComposeResult:
    mp4: Path
    audio_wav: Path
    srt: str
    vtt: str
    cues: list[subtitles.Cue]
    sync: dict[str, Any]
    burned_in: bool
    encoder: str
    clip_count: int
    transitions: list[dict[str, Any]] = field(default_factory=list)


def clip_frames(sb: ProductionStoryboard) -> list[int]:
    """Frames per scene clip: own duration + the overlap of the transition INTO the next scene."""
    out = []
    for i, s in enumerate(sb.scenes):
        nxt = sb.scenes[i + 1].transition_ms if i + 1 < len(sb.scenes) else 0
        out.append(max(1, round((s.duration_ms + nxt) * sb.fps / 1000)))
    return out


def join_clips(sb: ProductionStoryboard, clips: list[Path], work: Path, *, timeout_s: int = 900) -> tuple[Path, list]:
    """Join scene clips with their transitions in one FFmpeg graph (video only)."""
    from brain_nexus.media.render.ffmpeg_caps import encoder_args

    if len(clips) != len(sb.scenes):
        raise engine.RenderError("one clip per scene is required")
    names = []
    for i, c in enumerate(clips):
        n = f"c{i:03d}.mp4"
        (work / n).write_bytes(c.read_bytes())
        names.append(n)
    args: list[str] = ["-y"]
    for n in names:
        args += ["-i", n]
    parts = [f"[{i}:v]fps={sb.fps},settb=AVTB,setpts=PTS-STARTPTS,format=yuv420p[n{i}]" for i in range(len(names))]
    cur = "[n0]"
    total_frames = round(sb.duration_ms * sb.fps / 1000)
    acc = (sb.scenes[0].duration_ms + (sb.scenes[1].transition_ms if len(sb.scenes) > 1 else 0)) / 1000
    used: list[dict[str, Any]] = []
    for i in range(1, len(sb.scenes)):
        s = sb.scenes[i]
        nxt = sb.scenes[i + 1].transition_ms if i + 1 < len(sb.scenes) else 0
        li = (s.duration_ms + nxt) / 1000
        out = f"[j{i}]"
        if s.transition_in == "cut" or s.transition_ms <= 0:
            parts.append(f"{cur}[n{i}]concat=n=2:v=1:a=0{out}")
            acc += li
            used.append({"into": s.scene_id, "type": "cut", "at_ms": s.start_ms})
        else:
            d = s.transition_ms / 1000
            off = acc - d
            parts.append(f"{cur}[n{i}]xfade=transition={s.transition_in}:duration={d:.3f}:offset={off:.3f}{out}")
            acc = acc + li - d
            used.append({"into": s.scene_id, "type": s.transition_in, "at_ms": round(off * 1000),
                         "duration_ms": s.transition_ms})
        cur = out
    enc = engine.h264_encoder()
    w, h = sb.frame
    fg = ";".join(parts + [f"{cur}fps={sb.fps},trim=end_frame={total_frames},setpts=PTS-STARTPTS,format=yuv420p[v]"])
    args += ["-filter_complex", fg, "-map", "[v]", "-frames:v", str(total_frames),
             *encoder_args(enc, width=w, height=h, fps=sb.fps, crf=18, preset="ultrafast", still=False),
             "-pix_fmt", "yuv420p", "-r", str(sb.fps), "-threads", "2", "-an", "-map_metadata", "-1",
             "-fflags", "+bitexact", "-flags:v", "+bitexact", "joined.mp4"]
    engine.run_ffmpeg(args, cwd=work, timeout_s=timeout_s)
    for n in names:
        (work / n).unlink(missing_ok=True)
    return work / "joined.mp4", used


def mix_audio(duration_ms: int, placements: list[AudioPlacement], work: Path, *, bed_wav: bytes | None = None,
              normalize: bool = True, timeout_s: int = 600) -> Path:
    """Place every clip at its start, sum over a bed of the exact timeline length, normalise, write stereo 48 kHz
    PCM WAV (``mix.wav``)."""
    dur = f"{duration_ms / 1000:.3f}"
    args: list[str] = ["-y"]
    if bed_wav is not None:
        (work / "bed.wav").write_bytes(bed_wav)
        args += ["-i", "bed.wav"]
    else:
        args += ["-f", "lavfi", "-t", dur, "-i", f"anullsrc=r={SAMPLE_RATE}:cl=stereo"]
    parts, labels = [f"[0:a]aresample={SAMPLE_RATE},aformat=channel_layouts=stereo,apad,atrim=0:{dur}[a0]"], ["[a0]"]
    for k, p in enumerate(placements, start=1):
        if p.path.parent != work:
            raise engine.RenderError("audio placements must be staged in the work directory")
        args += ["-i", p.path.name]
        trim = f",atrim=0:{p.max_ms / 1000:.3f}" if p.max_ms else ""
        d = max(0, int(p.start_ms))
        parts.append(f"[{k}:a]aresample={SAMPLE_RATE},aformat=channel_layouts=stereo{trim},asetpts=PTS-STARTPTS,"
                     f"adelay={d}|{d}[a{k}]")
        labels.append(f"[a{k}]")
    norm = f",{LOUDNORM}" if normalize else ""
    parts.append(f"{''.join(labels)}amix=inputs={len(labels)}:duration=first:normalize=0{norm},"
                 f"aresample={SAMPLE_RATE},apad,atrim=0:{dur},aformat=sample_fmts=s16:channel_layouts=stereo[out]")
    args += ["-filter_complex", ";".join(parts), "-map", "[out]", "-c:a", "pcm_s16le", "-map_metadata", "-1",
             "-fflags", "+bitexact", "-flags:a", "+bitexact", "mix.wav"]
    engine.run_ffmpeg(args, cwd=work, timeout_s=timeout_s)
    return work / "mix.wav"


def narration_cues(sb: ProductionStoryboard) -> tuple[list[subtitles.Cue], list[tuple[int, int]]]:
    segs, windows = [], []
    for s in sb.scenes:
        if not s.narration or s.narration_start_ms is None:
            continue
        end_cap = s.start_ms + s.duration_ms - 1
        end = min(s.narration_start_ms + max(1000, s.narration_ms), end_cap)
        segs.append(subtitles.ScriptSegment(text=s.narration, start_ms=s.narration_start_ms, end_ms=end))
        windows.append((s.start_ms, s.start_ms + s.duration_ms))
    return (subtitles.cues_from_script(segs) if segs else []), windows


def caption_band(frame: tuple[int, int], safe: dict[str, int], *, burn_in: bool, foot_px: int = 0, font_px: float = 0,
                 accent: str = "", lines: int = 0, most_ms: int = 0) -> captions.Band | None:
    """The strip a layout keeps free, or None when this production burns no captions in."""
    return captions.band(frame, safe, foot_px=foot_px, font_px=font_px, accent=accent, lines=lines, most_ms=most_ms) if burn_in and engine.capabilities().subtitle_burn_in else None


def final_encode(sb: ProductionStoryboard, video: Path, audio: Path, work: Path, *, cues: list[subtitles.Cue],
                 band: captions.Band | None, brand_id: str | None = None, timeout_s: int = 900,
                 language: str = "en", timed_words: list[tuple[str, int, int]] | None = None,
                 chapters: list[dict[str, Any]] | None = None, comment: str | None = None,
                 without: list[tuple[int, int]] | None = None) -> tuple[Path, bool]:
    """``band``: where the captions are burned in (``caption_band``, kept free by the layout); None burns none.
    ``timed_words``: measured speech, so that every burned-in part appears with its first word. ``chapters``
    (``start_ms``, ``end_ms``, ``title``): written into the MP4, for players that show them.
    ``without``: windows in which the picture shows the spoken line itself. ``comment``: the file's comment tag (the disclosure of AI-generated media travels with the video)."""
    from brain_nexus.media.render.ffmpeg_caps import encoder_args

    w, h = sb.frame
    enc = engine.h264_encoder()
    burn = bool(cues and band is not None and engine.capabilities().subtitle_burn_in)
    vf = "format=yuv420p"
    if burn and band is not None:
        font = captions.font_for(brand_id, language)
        (work / "fonts").mkdir(parents=True, exist_ok=True)
        (work / "fonts" / font.file).write_bytes(font.data)
        (work / "subs.ass").write_text(captions.ass(captions.split(cues, band, font, timed=timed_words, without=without), band, (w, h), font),
                                       encoding="utf-8")
        vf = "subtitles=subs.ass:fontsdir=fonts,format=yuv420p"
    dur = f"{sb.duration_ms / 1000:.3f}"
    frames = round(sb.duration_ms * sb.fps / 1000)
    if video.parent != work:
        (work / "video_in.mp4").write_bytes(video.read_bytes())
        video = work / "video_in.mp4"
    meta: list[str] = []
    if chapters:
        esc = str.maketrans({c: "\\" + c for c in "=;#\\"})
        (work / "chapters.txt").write_text(";FFMETADATA1\n" + "".join(
            f"[CHAPTER]\nTIMEBASE=1/1000\nSTART={c['start_ms']}\nEND={c['end_ms']}\n"
            f"title={str(c['title']).translate(esc)}\n" for c in chapters), encoding="utf-8")
        meta = ["-f", "ffmetadata", "-i", "chapters.txt"]
    args = ["-y", "-i", video.name, "-i", audio.name, *meta, "-map", "0:v", "-map", "1:a", "-vf", vf,
            "-frames:v", str(frames), "-t", dur,
            *encoder_args(enc, width=w, height=h, fps=sb.fps, crf=23, preset="veryfast", still=False),
            "-pix_fmt", "yuv420p", "-r", str(sb.fps), "-g", str(sb.fps * 2), "-threads", "2",
            "-c:a", "aac", "-b:a", "128k", "-ar", str(SAMPLE_RATE), "-ac", "2", "-movflags", "+faststart",
            # a global "-map_metadata -1" would drop the chapter titles too
            *(["-map_metadata:g", "-1", "-map_metadata:s:v", "-1", "-map_metadata:s:a", "-1", "-map_chapters", "2"]
              if chapters else ["-map_metadata", "-1", "-map_chapters", "-1"]),
            *(["-metadata", f"comment={comment}"] if comment else []), "-fflags", "+bitexact", "-flags:v", "+bitexact",
            "-flags:a", "+bitexact", "final.mp4"]
    engine.run_ffmpeg(args, cwd=work, timeout_s=timeout_s)
    out = work / "final.mp4"
    if not out.is_file() or out.stat().st_size == 0:
        raise engine.RenderError("final encode produced no output")
    return out, burn


def extract_audio(clip: Path, work: Path, name: str) -> Path:
    """The audio track of a presenter clip as WAV (for scenes whose voice comes from the clip itself)."""
    if clip.parent != work:
        (work / f"{name}.mp4").write_bytes(clip.read_bytes())
        clip = work / f"{name}.mp4"
    # the sound may start later than the picture in the file: that gap belongs to the lips
    engine.run_ffmpeg(["-y", "-i", clip.name, "-vn", "-af", "aresample=async=1:first_pts=0", "-ac", "2", "-ar", str(SAMPLE_RATE), "-c:a", "pcm_s16le",
                       "-map_metadata", "-1", f"{name}.wav"], cwd=work)
    return work / f"{name}.wav"


__all__ = ["AudioPlacement", "ComposeResult", "LOUDNORM", "caption_band", "clip_frames", "extract_audio", "final_encode",
           "join_clips", "mix_audio", "narration_cues"]
