"""A Short cut out of the stored long film (Mission 45, C051; PROPOSED, sandbox, pre-T00).

The film itself is used: its joined scenes without captions and its finished sound. Nothing is ordered, spoken or drawn again. Only
whole scenes are taken, in their order: the opening, the chosen points and the end with its notice. The wide picture stands whole,
over the full width, in an upright frame; the title, new captions in a size for a phone and the notice stand in the area that the
upright player leaves free. The captions keep the times of the film's own words.

``plan`` is pure. ``render`` runs where FFmpeg is, also on a media worker (job ``delivery_transcode`` with ``cut``).
"""

from __future__ import annotations

import io
import re
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from brain_nexus.media import subtitles

SHA = r"^[0-9a-f]{64}$"
FRAME = (1080, 1920)
GAP = 28
TITLE_PX, CAPTION_PX, NOTICE_PX = 56, 58, 32  # at the 1080 reference; the notice is never smaller than 32
FADE_S = 0.02  # no click where two parts of the sound meet


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Window(_M):
    key: str = Field(max_length=40)
    start_ms: int = Field(ge=0)
    end_ms: int = Field(gt=0)


class Cut(_M):
    """Everything the render needs; the words are those of the finished piece."""

    video_sha256: str = Field(pattern=SHA)   # the joined scenes, without captions and sound
    audio_sha256: str = Field(pattern=SHA)
    film_sha256: str = Field(pattern=SHA)    # the finished film it is a part of
    windows: list[Window] = Field(min_length=1, max_length=60)
    fps: int = Field(ge=10, le=60)
    language: str = Field(pattern=r"^[a-z]{2,3}$")
    title: str = Field(min_length=1, max_length=300)
    notice: str = Field(default="", max_length=1000)
    srt: str = Field(min_length=1, max_length=400_000)
    words: list[tuple[str, int, int]] = Field(default_factory=list, max_length=6000)
    comment: str | None = Field(default=None, max_length=500)  # what the film's file says about how it was made
    synthetic: bool
    marks: list[str] = Field(default_factory=list, max_length=10)
    most_ms: int = Field(gt=0, le=180_000)


class CutRefused(ValueError):
    """The film cannot be cut like this; the message is for the person who asked."""


def _plain(t: str) -> str:
    return " ".join(re.sub(r"[^\w\u0900-\u0963 ]", " ", str(t).lower()).split())


# ---- what is taken --------------------------------------------------------------------------------------------------------------
def plan(video: dict[str, Any], units: list[dict[str, Any]], headings: list[str], points: list[int]) -> list[Window]:
    """The scenes of the opening, the chosen points (numbers from 1) and the end. A scene is taken whole or not at all."""
    scenes = sorted(video.get("scenes") or [], key=lambda s: s["start_ms"])
    head = {u["unit_id"]: _plain(u.get("headline") or "") for u in units}
    of: dict[int, list[int]] = {}
    for n, h in enumerate(headings, 1):
        of[n] = [i for i, s in enumerate(scenes) if head.get(s["unit_id"]) and head[s["unit_id"]] == _plain(h)]
    if gone := [n for n in points if not of.get(n)]:
        raise CutRefused(f"Point {gone[0]} has no scene of its own in the film, so it cannot be cut out.")
    told = sorted(i for v in of.values() for i in v)
    if not told or told[0] == 0 or told[-1] == len(scenes) - 1:
        raise CutRefused("The film has no opening or no end of its own, so a Short from it would have no beginning or no notice.")
    # the way into a scene shows the scene before it: a part begins after it, and ends before the way into the next one
    into = {t["into"]: (int(t["at_ms"]), int(t["at_ms"]) + int(t["duration_ms"])) for t in video.get("transitions") or [] if t.get("into")}
    frame = 1000 / int(video["fps"])
    name = {i: "opening" for i in range(told[0])} | {i: f"point_{n}" for n in points for i in of[n]} | {
        i: "end" for i in range(told[-1] + 1, len(scenes))}
    out: list[Window] = []
    i = 0
    while i < len(scenes):
        if i not in name:
            i += 1
            continue
        last = i
        while last + 1 in name:  # scenes that follow each other in the film stay together, with their transition
            last += 1
        start = 0 if i == 0 else max(int(scenes[i]["start_ms"]), into.get(scenes[i]["scene_id"], (0, 0))[1])
        end = int(video["duration_ms"]) if last + 1 == len(scenes) else into.get(scenes[last + 1]["scene_id"], (int(scenes[last + 1]["start_ms"]),))[0]
        out.append(Window(key=name[i], start_ms=round(round(start / frame) * frame), end_ms=round(round(end / frame) * frame)))
        i = last + 1
    return out


def length_ms(windows: list[Window]) -> int:
    return sum(w.end_ms - w.start_ms for w in windows)


def moved(windows: list[Window], items: list[Any], start: Any, end: Any, make: Any) -> list[Any]:
    """What lies in a window, at its new time. Something that begins in a window belongs to it and ends with it at the latest."""
    out, at = [], 0
    for w in windows:
        out += [make(x, start(x) - w.start_ms + at, min(end(x), w.end_ms) - w.start_ms + at) for x in items if w.start_ms <= start(x) < w.end_ms - 40]
        at += w.end_ms - w.start_ms
    return out


def captions_of(c: Cut) -> tuple[list[subtitles.Cue], list[tuple[str, int, int]]]:
    cues, bad = subtitles.parse_subtitles(c.srt, "srt")
    if bad or not cues:
        raise CutRefused("The captions of the film cannot be read.")
    new = moved(c.windows, cues, lambda x: x.start_ms, lambda x: x.end_ms, lambda x, a, b: x.model_copy(update={"start_ms": a, "end_ms": b}))
    return [x.model_copy(update={"index": i}) for i, x in enumerate(new, 1)], moved(c.windows, c.words, lambda x: x[1], lambda x: x[2], lambda x, a, b: (x[0], a, b))


# ---- where it stands ------------------------------------------------------------------------------------------------------------
def layout(c: Cut, font: Any, safe: dict[str, Any], wide: tuple[int, int]) -> dict[str, Any]:
    """The places of the title, the film, the captions and the notice; ``CutRefused`` when the words do not fit."""
    from PIL import ImageFont

    from brain_nexus.media.composer import captions as C

    w, h = FRAME
    left, right, top, foot = (int(safe[k]) for k in ("left_px", "right_px", "top_px", "bottom_px"))
    room = w - left - right

    def lines(t: str, px: int, most: int) -> tuple[list[str], int]:
        while True:
            got = C._wrap(t.split(), ImageFont.truetype(io.BytesIO(font.data), px), room)
            if len(got) <= most:
                return got, px
            if px <= NOTICE_PX:
                raise CutRefused("The title or the notice is too long for an upright picture.")
            px -= 2

    title, title_px = lines(c.title, TITLE_PX, 3)
    notice, notice_px = lines(c.notice, NOTICE_PX, 6) if c.notice else ([], NOTICE_PX)
    film_h = 2 * round(w * wide[1] / wide[0] / 2)
    title_h, notice_h = round(len(title) * title_px * 1.25), round(len(notice) * notice_px * 1.3)
    film_y = top + title_h + GAP
    band_h = round(CAPTION_PX * C.LINE_EM) * 2 + 32
    band_y = film_y + film_h + GAP
    notice_y = h - foot - notice_h
    if band_y + band_h + (GAP if notice else 0) > notice_y:
        raise CutRefused("The title and the notice leave no room for the captions in an upright picture.")
    return {"title": title, "title_px": title_px, "title_y": top, "film_y": film_y, "film_h": film_h, "notice": notice, "notice_px": notice_px,
            "notice_y": notice_y, "centre_x": left + room // 2,
            "band": C.Band(x=left, y=band_y, w=room, h=band_h, font_px=CAPTION_PX, lines=2, reserve_px=0)}


def _rows(lay: dict[str, Any], font: Any, end_ms: int) -> str:
    """The title and the notice as subtitle rows that stand the whole time, in the font of the captions (Hindi is shaped there)."""
    from brain_nexus.media.composer import captions as C

    asc, desc = C._line_box(font.data)
    out = []
    for what, pitch, colour in (("title", 1.25, "FFFFFF"), ("notice", 1.3, "D5DCE6")):
        px = lay[f"{what}_px"]
        for i, line in enumerate(lay[what]):
            y = round(lay[f"{what}_y"] + (i + 0.5) * px * pitch + px * (0.35 - (asc - desc) / 2))
            look = f"\\an5\\pos({lay['centre_x']},{y})\\fs{px * (asc + desc):.1f}\\1c{C._colour(colour)}" + ("\\b1" if what == "title" else "")
            out.append(f"Dialogue: 1,{C._ts(0)},{C._ts(end_ms + 100)},T,,0,0,0,,{{{look}}}{C._text(line)}")
    return "\n".join(out) + "\n"


def render(ctx: Any, c: Cut) -> dict[str, Any]:
    """The upright file, its captions and a still, stored with their origin, and the checks of exactly this file."""
    from brain_nexus.media.composer import captions as C
    from brain_nexus.media.composer import checks
    from brain_nexus.media.composer.produce import _Out
    from brain_nexus.media.creative.formats import safe_zone
    from brain_nexus.media.render import engine
    from brain_nexus.media.render import video as rvideo
    from brain_nexus.media.render.ffmpeg_caps import encoder_args

    if not engine.capabilities().subtitle_burn_in:
        raise engine.RendererUnavailable("this media worker cannot draw captions into a picture")
    total = length_ms(c.windows)
    if total > c.most_ms:
        raise CutRefused(f"It takes {total / 1000:.0f} seconds in the film; a Short here has at most {c.most_ms / 1000:.0f}. Leave a point out.")
    w, h = FRAME
    cues, words = captions_of(c)
    font = C.font_for(ctx.brand_id, c.language)
    work: Path = ctx.scratch("cut")
    try:
        (work / "film.mp4").write_bytes(ctx.store.get(ctx.tenant_id, ctx.brand_id, c.video_sha256))  # both hash-verified
        (work / "sound.wav").write_bytes(ctx.store.get(ctx.tenant_id, ctx.brand_id, c.audio_sha256))
        was = engine.probe(work / "film.mp4")
        if not was.width or not was.height or was.width <= was.height:
            raise CutRefused("The film is not a wide one.")
        safe = safe_zone("9:16", FRAME, brand_id=ctx.brand_id)
        lay = layout(c, font, safe, (was.width, was.height))
        (work / "fonts").mkdir()
        (work / "fonts" / font.file).write_bytes(font.data)
        parts = C.split(cues, lay["band"], font, timed=words or None)
        (work / "subs.ass").write_text(C.ass(parts, lay["band"], FRAME, font) + _rows(lay, font, total), encoding="utf-8")
        graph, n = [], len(c.windows)
        for i, x in enumerate(c.windows):
            a, b = x.start_ms / 1000, x.end_ms / 1000
            graph.append(f"[0:v]trim=start={a:.4f}:end={b:.4f},setpts=PTS-STARTPTS[v{i}]")
            graph.append(f"[1:a]atrim=start={a:.4f}:end={b:.4f},asetpts=PTS-STARTPTS,afade=t=in:d={FADE_S},"
                         f"afade=t=out:st={b - a - FADE_S:.4f}:d={FADE_S}[a{i}]")
        graph.append("".join(f"[v{i}][a{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=1[film][a]")
        graph.append("[film]split[one][two]")
        # behind the film: the film itself, large, soft and dark, so that the words on it can be read
        graph.append(f"[one]scale=90:160:force_original_aspect_ratio=increase,crop=90:160,gblur=sigma=6,scale={w}:{h}:flags=bicubic,"
                     "eq=brightness=-0.28:saturation=0.7,drawbox=c=black@0.45:t=fill[back]")
        graph.append(f"[two]scale={w}:{lay['film_h']}:flags=lanczos[front]")
        graph.append(f"[back][front]overlay=0:{lay['film_y']},fps={c.fps},subtitles=subs.ass:fontsdir=fonts,format=yuv420p[v]")
        frames = round(total * c.fps / 1000)
        engine.run_ffmpeg(["-y", "-i", "film.mp4", "-i", "sound.wav", "-filter_complex", ";".join(graph), "-map", "[v]", "-map", "[a]",
                           "-frames:v", str(frames), "-t", f"{total / 1000:.3f}",
                           *encoder_args(engine.h264_encoder(), width=w, height=h, fps=c.fps, crf=21, preset="veryfast", still=False),
                           "-pix_fmt", "yuv420p", "-r", str(c.fps), "-g", str(c.fps * 2), "-threads", "2", "-c:a", "aac", "-b:a", "160k", "-ar", "48000",
                           "-ac", "2", "-movflags", "+faststart", "-map_metadata", "-1", "-map_chapters", "-1",
                           *(["-metadata", f"comment={c.comment}"] if c.comment else []), "-fflags", "+bitexact", "-flags:v", "+bitexact",
                           "-flags:a", "+bitexact", "short.mp4"], cwd=work, timeout_s=900)
        srt = subtitles.render_srt(cues)
        spots, at = [], 0
        for x in c.windows:
            spots.append((at, at + x.end_ms - x.start_ms))
            at = spots[-1][1]
        val = checks.validate_video(work / "short.mp4", frame=FRAME, fps=c.fps, expected_ms=total, min_ms=None, max_ms=c.most_ms, srt=srt, windows=spots)
        out = _Out(ctx, c.synthetic, (), parents=(c.film_sha256, c.video_sha256, c.audio_sha256), marks=tuple(c.marks))
        video = out.put("video", (work / "short.mp4").read_bytes(), label="Short cut from the film" + (" (TEST FIXTURE)" if c.synthetic else ""), kind="mp4")
        own = (video["asset_sha256"],)
        files = {"video": video, "srt": out.put("srt", srt.encode(), label="captions of the Short (SRT)", kind="srt", derived=own),
                 "vtt": out.put("vtt", subtitles.render_vtt(cues, language=c.language).encode(), label="captions of the Short (WebVTT)", kind="vtt", derived=own),
                 "poster": out.put("poster", rvideo.poster_frame(work / "short.mp4", at_ms=min(1500, total // 2)).read_bytes(),
                                   label="a still of the Short", kind="png", derived=own)}
    finally:
        ctx.cleanup()
    band = lay["band"]
    inside = lay["title_y"] >= int(safe["top_px"]) and max(band.y + band.h, lay["notice_y"] + round(len(lay["notice"]) * lay["notice_px"] * 1.3)) <= h - int(safe["bottom_px"])
    found = [
        {"key": "whole", "ok": True, "text": f"{total / 1000:.1f} seconds of whole scenes from the film. No scene is cut in the middle."},
        {"key": "file", "ok": not val["violations"], "text": "; ".join(val["violations"]) or f"The file plays from start to end in {w} x {h}."},
        {"key": "captions", "ok": bool(parts) and bool(val["subtitle_sync"] and val["subtitle_sync"]["in_sync"]),
         "text": f"{len(parts)} captions, {'at the measured times of the words' if words else 'timed by their length'}."},
        {"key": "safe_area", "ok": inside, "text": "The title, the captions and the notice stand where the upright player covers nothing."},
        {"key": "notice", "ok": bool(lay["notice"]) or not c.notice, "text": "The notice stands in the picture the whole time." if c.notice else "This piece needs no notice."}]
    if (loud := val["loudness"]) is not None and loud.get("within_target") is False:
        found.append({"key": "loudness", "ok": True, "text": "Listen to it: the loudness is outside the target."})
    return {"files": {k: v["asset_sha256"] for k, v in files.items()}, "assets": out.assets, "duration_ms": total, "checks": found,
            "windows": [x.model_dump() for x in c.windows], "synthetic": c.synthetic}


__all__ = ["Cut", "CutRefused", "Window", "captions_of", "layout", "length_ms", "moved", "plan", "render"]
