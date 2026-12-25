"""Cutting a video from its shots (Mission 44, operator OP-11/OP-16, beyond RC4; sandbox, pre-T00).

``direct`` says what every scene shows and when, ``shots`` draws the still parts, this module puts them together: each
shot is its own short clip (a moving photograph, a presenter in one framing, a B-roll clip, a chart that builds up, type
that arrives with the voice), and hard cuts join them on the word. Presenter and voice run through all shots of a scene:
a framing starts where the last one stopped, so lips and sound stay together.

The line of fine print stands at the same place in every shot, so it is quiet although the pictures change.
"""

from __future__ import annotations

import io
import json
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from brain_nexus.media.creative import dataset as dset
from brain_nexus.media.creative import direct as D
from brain_nexus.media.creative import html as H
from brain_nexus.media.creative import motion as MO
from brain_nexus.media.creative import provider_media as PM
from brain_nexus.media.creative import render as R
from brain_nexus.media.creative import shots as SH
from brain_nexus.media.creative import stamp
from brain_nexus.media.creative.brief import ContentUnit, StructuredCreativeBrief, timed_text
from brain_nexus.media.creative.palette import mix
from brain_nexus.media.creative.provider_media import Box

CAPTION_PX = {"9:16": 62, "16:9": 46}  # at the 1080 reference; a phone shows a third of it
CHART_FRAMES, CHART_FPS = 18, 15  # a chart builds up in a good second
RISE_S = 0.16  # words arrive quickly and then stand still
CLOSE = 1.42  # how much closer the second framing of a presenter is
HEAD_LEFT = 0.05  # room above the head in the close framing


@dataclass(frozen=True)
class Take:
    """One shot of one scene, in frames of that scene."""
    unit: ContentUnit
    shot: D.Shot
    first: int
    end: int
    lead_s: float  # when the voice starts in the scene
    say: tuple[D.Say, ...]

    @property
    def frames(self) -> int:
        return self.end - self.first


# ---- what is shown when -------------------------------------------------------------------------------------------
def takes(brief: StructuredCreativeBrief, sb: Any, counts: list[int], fps: int, voice: dict[int, Any],
          media: PM.ProviderMedia, overrides: dict[str, dict[str, Any]]) -> list[list[Take]]:
    rhythm = D.LONG if brief.format_key == "longform_education" else D.SHORT
    clips = media.of("presenter")
    out = []
    for sc, nf in zip(sb.scenes, counts, strict=True):
        u = brief.units[sc.section_index]
        length = nf / fps
        lead = max(0, (sc.narration_start_ms or sc.start_ms) - sc.start_ms) / 1000
        v = voice.get(sc.section_index)
        say = tuple(D.Say(w.text, lead + w.start_ms / 1000, lead + w.end_ms / 1000) for w in v.words) if v is not None \
            else D.estimated(timed_text(u, bool(brief.timing and brief.timing.voiced)), length)
        has = D.Has(picture=media.artwork_for(brief, u.index) is not None, presenter=u.unit_id in clips)
        got = D.direct(u, length, say, has, rhythm=rhythm)
        at = [0, *(round(s.start_s * fps) for s in got[1:]), nf]
        out.append([Take(u, s, a, b, lead, say) for s, a, b in zip(got, at, at[1:], strict=False) if b > a])
    return out


def area_for(brief: StructuredCreativeBrief, specs: list[H.PageSpec], fr: tuple[int, int], safe: dict[str, int],
             band: Any) -> SH.Area:
    """One grid for the whole piece: as much room for the fine print as its longest version needs."""
    w, h = fr
    u = min(fr) / 1080
    left, right = safe["left_px"], safe["right_px"]
    aw = float(w - left - right)
    q = foot_px(specs, aw, u)
    y = h - safe["bottom_px"] - q
    return SH.Area(left, float(safe["top_px"]), aw, float(band.y - 14 * u if band is not None else y - 22 * u), y, q)


def foot_px(specs: list[H.PageSpec], width: float, u: float) -> float:
    lh = 1.5 if specs and specs[0].language == "hi" else SH.FINE_LH
    rows = max((sum(SH.quiet_rows(t, width, u) for t in SH.quiet_lines(s)) for s in specs), default=1)
    return rows * SH.FINE * lh * u


def spec_of(brief: StructuredCreativeBrief, t: Take, aspect: str, fr: tuple[int, int], *, media: PM.ProviderMedia,
            overrides: dict[str, Any], counter: str, wide_clip: bool, last: bool) -> tuple[H.PageSpec, Any]:
    """The page of one shot. The note of a calculation stands where its figures are, the names of a script's sources
    once, at the end; supplied data is named in every shot."""
    from brain_nexus.media.creative.produce import page_spec

    face = t.shot.kind in D.FACE
    unit = t.unit
    if t.shot.kind == "figure" and brief.calculation is not None:
        unit = unit.model_copy(update={"chart": True, "figure": unit.figure or unit.milestones[-1][1],
                                       "figure_label": unit.figure_label or unit.headline})
    if not face:
        unit = unit.model_copy(update={"presenter": False})
    spec, chart, _window = page_spec(brief, unit, aspect, fr, video=True, media=media, counter=counter,
                                     overrides=overrides, wide_clip=wide_clip)
    note = next((d.text for d in brief.disclaimers if d.kind == "calculation"), "")
    named = {d.text for d in brief.disclaimers if d.kind == "source"}
    data = isinstance(brief.calculation, dset.SourcedDataset)
    shows = t.shot.kind == "figure" or (t.shot.kind == "versus" and any(sd.figure for sd in unit.sides))
    told = brief.calculation is not None and any(c.isdigit() for c in t.shot.head)
    spec.quiet_note = ""
    if not shows:
        if data:
            spec.quiet_note = spec.source_line
            spec.source_line = ""
        elif told and note:
            spec.source_line = page_note(brief, note)
        else:
            spec.quiet_note = spec.source_line if last and spec.source_line in named else ""
            spec.source_line = ""
    spec.shot, spec.presenter, spec.lower_third = t.shot, None, None
    spec.presenter_full = False
    spec.presenter_framed = face and wide_clip and aspect != "16:9" and t.shot.kind == "wide" and (
        overrides.get("presenter_look") != "full")
    if t.shot.kind != "figure":
        spec.chart_svg, chart = "", None
    return spec, chart


def page_note(brief: StructuredCreativeBrief, note: str) -> str:
    from brain_nexus.media.creative import language as lang

    return lang.shown(brief.audience.language, note)


# ---- the presenter ------------------------------------------------------------------------------------------------
def framing(seen: bytes, shot: D.Shot, box: tuple[float, float], *, framed: bool) -> Box:
    """The part of the presenter's clip one shot shows: the whole of it, or closer round the face; beside words in a
    wide frame the face stands to the right of them."""
    from PIL import Image

    im = Image.open(io.BytesIO(seen))
    bw, bh = box
    if im.width > im.height:
        face = MO.face_centre(seen)
        if framed or bh > bw:
            return MO.wide_view(seen, bw, bh)
        k = 1.3 if shot.head else CLOSE if shot.kind == "close" else 1.0
        w = h = 1 / k
        x = min(1 - w, max(0.0, face - w * (0.68 if shot.head else 0.5)))
        return round(x, 4), round((1 - h) * 0.12, 4), round(w, 4), round(h, 4)
    ratio = (bw / bh) / (im.width / im.height)
    w, h = (1.0, 1.0 / ratio) if ratio >= 1 else (ratio, 1.0)
    lift = MO.head_lift(seen)
    top = (lift + MO.HEAD_TOP) / (1 + lift) if lift else MO.HEAD_TOP * 0.8
    k = CLOSE if shot.kind == "close" else 1 + lift
    w, h = w / k, h / k
    y = min(1 - h, max(0.0, top - (HEAD_LEFT if shot.kind == "close" else MO.HEAD_TOP) * h))
    return round((1 - w) / 2, 4), round(y, 4), round(w, 4), round(h, 4)


# ---- one shot as a clip -------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Moving:
    """What moves under the page: a photograph, or a part of a clip from ``from_s`` on (negative: its first frame
    waits)."""
    picture: MO.PictureMotion | None = None
    clip: Path | None = None
    view: Box = (0.0, 0.0, 1.0, 1.0)
    from_s: float = 0.0
    box: tuple[int, int, int, int] = (0, 0, 2, 2)


def _clip(out: Path, nf: int, fps: int, fr: tuple[int, int], d: Path, *, moving: Moving | None, chart: bool,
          steps: list[tuple[Path, int, int, float]], mark: Path | None) -> Path:
    from brain_nexus.media.render import engine
    from brain_nexus.media.render.ffmpeg_caps import encoder_args

    w, h = fr
    u = min(fr) / 1080
    dur = nf / fps
    args: list[str] = ["-y"]
    fg: list[str] = []
    k = n = 0
    cur = ""

    def still(p: Path) -> int:
        nonlocal k
        args.extend(["-loop", "1", "-framerate", str(fps), "-t", f"{dur + 0.1:.3f}", "-i", str(p)])
        k += 1
        return k - 1

    def over(label: str, x: Any = 0, y: Any = 0) -> None:
        nonlocal cur, n
        n += 1
        fg.append(f"{cur}[{label}]overlay=x={x}:y={y}:format=auto:eof_action=repeat[o{n}]")
        cur = f"[o{n}]"
    fg.append(f"[{still(d / 'plate.png')}:v]setsar=1,format=rgba[bg]")
    cur = "[bg]"
    if moving is not None and moving.picture is not None:
        p = moving.picture
        fg.append(f"[{still(p.path)}:v]{p.filter(nf)},scale={p.w}:{p.h},setsar=1,format=rgba[mv]")
        over("mv", p.x, p.y)
    elif moving is not None and moving.clip is not None:
        x, y, bw, bh = moving.box
        v = moving.view
        if moving.from_s > 0:
            args.extend(["-ss", f"{moving.from_s:.3f}"])
        args.extend(["-i", str(moving.clip)])
        wait = max(0.0, -moving.from_s)
        fg.append(f"[{k}:v]fps={fps},setpts=PTS-STARTPTS,tpad=start_mode=clone:start_duration={wait:.3f}:stop_mode=clone:"
                  f"stop_duration={dur:.3f},crop=iw*{v[2]}:ih*{v[3]}:iw*{v[0]}:ih*{v[1]},scale={bw}:{bh}:flags=lanczos,"
                  "setsar=1,format=rgba[mv]")
        k += 1
        over("mv", x, y)
    fg.append(f"[{still(d / 'surface.png')}:v]format=rgba[sf]")
    over("sf")
    if chart:
        args.extend(["-framerate", str(CHART_FPS), "-i", str(d / "c_%03d.png")])
        fg.append(f"[{k}:v]fps={fps},tpad=stop_mode=clone:stop_duration={dur:.3f},format=rgba[ch]")
        k += 1
        over("ch")
    for i, (p, x, y, at) in enumerate(steps):
        fg.append(f"[{still(p)}:v]format=rgba,fade=t=in:st={at:.3f}:d={RISE_S}:alpha=1[s{i}]")
        over(f"s{i}", x, f"'{y}+{26 * u:.1f}*pow(max(0,1-max(0,t-{at:.3f})/{RISE_S * 1.6:.2f}),2)'")
    fg.append(f"[{still(d / 'furniture.png')}:v]format=rgba[fu]")
    over("fu")
    if mark is not None:
        fg.append(f"[{still(mark)}:v]format=rgba[mk]")
        over("mk")
    fg.append(f"{cur}trim=end_frame={nf},setpts=PTS-STARTPTS,format=yuv420p[v]")
    args += ["-filter_complex", ";".join(fg), "-map", "[v]", "-frames:v", str(nf),
             *encoder_args(engine.h264_encoder(), width=w, height=h, fps=fps, crf=17, preset="ultrafast", still=False),
             "-pix_fmt", "yuv420p", "-r", str(fps), "-threads", "2", "-an", "-map_metadata", "-1",
             "-fflags", "+bitexact", "-flags:v", "+bitexact", out.name]
    engine.run_ffmpeg(args, cwd=out.parent, timeout_s=600)
    return out


def _joined(clips: list[Path], out: Path) -> Path:
    """Hard cuts, frame by frame, without another encoding."""
    from brain_nexus.media.render import engine

    if len(clips) == 1:
        out.write_bytes(clips[0].read_bytes())
        return out
    (out.parent / "list.txt").write_text("".join(f"file '{c.name}'\n" for c in clips), encoding="utf-8")
    engine.run_ffmpeg(["-y", "-f", "concat", "-safe", "0", "-i", "list.txt", "-c", "copy", "-map_metadata", "-1",
                       "-fflags", "+bitexact", out.name], cwd=out.parent, timeout_s=300)
    return out


def _words_in(pr: Any, names: list[str], times: list[float], d: Path) -> list[tuple[Path, int, int, float]]:
    from PIL import Image

    out = []
    for name, at in zip(names, times, strict=True):
        im = Image.open(io.BytesIO(pr.png(name))).convert("RGBA")
        box = im.getchannel("A").getbbox()
        if box is None:
            continue
        p = d / f"{name}.png"
        im.crop(box).save(p)
        out.append((p, box[0], box[1], at))
    return out


def step_times(t: Take, n: int, fps: int) -> list[float]:
    """When each of ``n`` groups of words arrives: with the voice when it says the line, else in quick succession."""
    if n <= 0:
        return []
    if len(t.shot.line_at) == n:
        return [round(max(0.03 + 0.12 * k, x - t.first / fps - 0.1), 3) for k, x in enumerate(t.shot.line_at)]
    words = t.shot.head.split()
    start = t.first / fps
    got = D._spoken_at(t.say, t.shot.head) if words else None
    if got is not None and got[1] - got[0] + 1 >= len(words):
        at = [t.say[got[0] + len(words) * k // n].start_s - start for k in range(n)]
        if 0 <= at[0] + 0.3 and at[-1] <= t.shot.seconds * 0.7:
            return [round(max(0.03, x - 0.06), 3) for x in at]
    gap = min(0.32, t.shot.seconds * 0.4 / n)
    return [round(0.03 + gap * k, 3) for k in range(n)]


def _ground(pr: Any, spec: H.PageSpec, fr: tuple[int, int], m: Moving | None, seen: bytes | None, chart: bool) -> bytes:
    """What the words stand on, at rest."""
    from PIL import Image

    def rgba(name: str) -> Any:
        return Image.open(io.BytesIO(pr.png(name))).convert("RGBA")
    base = rgba("plate")
    if m is not None and m.picture is not None and spec.image is not None:
        base.paste(spec.image.part(tuple(spec.placed[0]["crop"]), fr), (0, 0))
    elif m is not None and seen is not None:
        c = Image.open(io.BytesIO(seen)).convert("RGB")
        v = m.view
        c = c.crop((round(v[0] * c.width), round(v[1] * c.height), round((v[0] + v[2]) * c.width), round((v[1] + v[3]) * c.height)))
        base.paste(c.resize((m.box[2], m.box[3])), (m.box[0], m.box[1]))
    for name in ("surface", *([f"c_{CHART_FRAMES - 1:03d}"] if chart else [])):
        base = Image.alpha_composite(base, rgba(name))
    out = io.BytesIO()
    base.convert("RGB").save(out, "PNG")
    return out.getvalue()


# ---- the piece ----------------------------------------------------------------------------------------------------
def render(ctx: Any, out: Any, brief: StructuredCreativeBrief, sb: Any, *, aspect: str, fr: tuple[int, int], fps: int,
           work: Path, burn_in: bool, media: PM.ProviderMedia, voice: dict[int, Any],
           overrides: dict[str, dict[str, Any]], safe: dict[str, int]) -> dict[str, Any]:
    """Joined picture, caption band, scenes and transitions of a piece whose media are all there."""
    from brain_nexus.media.composer import compose
    from brain_nexus.media.creative.produce import _metrics_summary, dhash
    from brain_nexus.media.render import video as rvideo

    counts = compose.clip_frames(sb)
    looks: dict[str, bytes] = {}
    files: dict[str, Path] = {}
    (work / "clips").mkdir(exist_ok=True)
    for uid, i in media.of("presenter").items():
        if uid is None:
            continue
        files[uid] = work / "clips" / f"{uid}.mp4"
        files[uid].write_bytes(media.data[i.asset_sha256])
        looks[uid] = rvideo.poster_frame(files[uid], at_ms=400, out_name=f"{uid}.png").read_bytes()
    plan = takes(brief, sb, counts, fps, voice, media, overrides)
    many = brief.format_key == "longform_education"
    specs: list[tuple[Take, H.PageSpec, Any]] = []
    for i, scene in enumerate(plan):
        for k, t in enumerate(scene):
            seen = looks.get(t.unit.unit_id)
            spec, chart = spec_of(brief, t, aspect, fr, media=media, overrides=overrides.get(t.unit.unit_id) or {},
                                  counter=f"{i + 1}/{len(plan)}" if many else "", wide_clip=_is_wide(seen),
                                  last=i == len(plan) - 1 and k == len(scene) - 1)
            specs.append((t, spec, chart))
    u = min(fr) / 1080
    foot = foot_px([s for _t, s, _c in specs], fr[0] - safe["left_px"] - safe["right_px"], u)
    low = safe["bottom_px"] - round(fr[1] * 0.05) if fr[0] > fr[1] else 0  # in a wide frame the band counts from 5 %
    band = compose.caption_band(fr, safe, burn_in=burn_in and bool(voice), foot_px=round(foot + 14 * u) + max(0, low),
                                font_px=CAPTION_PX.get(aspect, 50), accent=_caption_accent(brief))
    area = area_for(brief, [s for _t, s, _c in specs], fr, safe, band)
    pages = []
    for t, spec, _chart in specs:
        # a line that the voice reads out needs no caption on top: it may use that room
        if t.shot.kind in D.FACE and t.unit.unit_id in looks:
            spec.under_tones = _lower_tones(looks[t.unit.unit_id])
        spec.area = replace(area, low=area.quiet_y - 26 * u) if voice and _line_only(t, fps) else area
        html = H.page_html(spec)
        n = max((int(x) for x in _steps_in(html)), default=0)
        shots = [R.Shot(id="full"), R.Shot(id="plate", layers=["background"]),
                 R.Shot(id="surface", layers=["surface"], transparent=True, step=0),
                 R.Shot(id="words", layers=["typography"], transparent=True, step=0),
                 R.Shot(id="furniture", layers=["furniture"], transparent=True)]
        shots += [R.Shot(id=f"w_{k + 1}", layers=["surface", "typography"], transparent=True, step=k + 1) for k in range(n)]
        if spec.chart_svg:
            shots += [R.Shot(id=f"c_{k:03d}", layers=["chart"], transparent=True, progress=round(k / (CHART_FRAMES - 1), 4))
                      for k in range(CHART_FRAMES)]
        pages.append((R.Page(id=f"{t.unit.unit_id}_{t.shot.key}", html=html, width=fr[0], height=fr[1], shots=shots), n))
    res = R.render_pages([p for p, _n in pages], work / "pages")
    mark = None
    if media.fixture:
        mark = work / "mark.png"
        mark.write_bytes(stamp.strip(*fr))
    clips, units_out = [], []
    todo = iter(zip(specs, pages, strict=True))
    for sc, scene in zip(sb.scenes, plan, strict=True):
        unit = brief.units[sc.section_index]
        folder = work / sc.scene_id
        folder.mkdir(exist_ok=True)
        parts, shots_out = [], []
        for k in range(len(scene)):
            (t, spec, chart), (page, n) = next(todo)
            pr = res[page.id]
            d = folder / t.shot.key
            d.mkdir(exist_ok=True)
            for name in ("plate", "surface", "furniture"):
                (d / f"{name}.png").write_bytes(pr.png(name))
            has_chart = bool(spec.chart_svg)
            if has_chart:
                for f in range(CHART_FRAMES):
                    (d / f"c_{f:03d}.png").write_bytes(pr.png(f"c_{f:03d}"))
            m, seen = None, looks.get(unit.unit_id)
            if t.shot.kind in D.FACE and seen is not None:
                bh = 2 * round(fr[1] * SH.H_FRAMED / 2) if spec.presenter_framed else fr[1]
                m = Moving(clip=files[unit.unit_id], view=framing(seen, t.shot, (fr[0], bh), framed=spec.presenter_framed),
                           from_s=round(t.first / fps - t.lead_s, 3), box=(0, 0, fr[0], bh))
            elif spec.placed and spec.image is not None:
                m = Moving(picture=MO.picture_motion(spec.image, spec.placed[0], None, d, unit.index + k))
            times = step_times(t, n, fps)
            words = _words_in(pr, ["words", *(f"w_{j + 1}" for j in range(n))], [0.03, *times], d)
            parts.append(_clip(folder / f"{t.shot.key}.mp4", t.frames, fps, fr, d, moving=m, chart=has_chart, steps=words,
                               mark=mark))
            at = round(t.frames / fps * 1000 * 0.7)
            png = rvideo.poster_frame(parts[-1], at_ms=at, out_name=f"{t.shot.key}_key.png").read_bytes()
            key = out.put("scene_keyframe", png, label=f"{brief.brief_id} {sc.scene_id} shot {t.shot.key} at {at} ms "
                          "(composed scene)", kind="png", extra={"unit_id": unit.unit_id})
            face = t.shot.kind in D.FACE
            shots_out.append({
                "key": t.shot.key, "kind": t.shot.kind, "layout": "type" if t.shot.kind in ("picture", "fact") and m is None else
                t.shot.kind if t.shot.kind != "item" else
                "item_on_picture" if spec.placed else "item_on_colour", "start_ms": sc.start_ms + round(t.first * 1000 / fps),
                "end_ms": sc.start_ms + round(t.end * 1000 / fps), "captions_muted": bool(voice) and _line_only(t, fps),
                "line_said_ms": _line_said(t, sc, fps) if voice else None,
                "keyframe_sha256": key["asset_sha256"], "keyframe_at_ms": at, "dhash": dhash(png),
                "chart_frames": CHART_FRAMES if has_chart else 0, "steps": n,
                "picture_motion": m.picture.kind if m is not None and m.picture is not None else None,
                "words_on_presenter_ms": (round(t.shot.seconds * 1000) if t.shot.head else 0) if face else None,
                "metrics": {**_metrics_summary(pr.metrics, chart, safe, fr, _face_window(fr) if face and not
                                               spec.presenter_framed else None,
                                               under=[(_ground(pr, spec, fr, m, seen, has_chart), None)], placed=spec.placed),
                            "fills_frame": True, "empty_share": 0.0}})
        clips.append(_joined(parts, folder / f"{sc.scene_id}.mp4"))
        units_out.append({
            "unit_id": unit.unit_id, "scene_id": sc.scene_id, "role": unit.role, "layout_family": unit.layout_family,
            "composition": unit.composition, "rendered_layout": shots_out[0]["kind"], "presenter": unit.presenter,
            "start_ms": sc.start_ms, "duration_ms": sc.duration_ms, "transition_in": sc.transition_in,
            "keyframe_sha256": shots_out[0]["keyframe_sha256"], "keyframe_at_ms": shots_out[0]["keyframe_at_ms"],
            "dhash": shots_out[0]["dhash"], "clip_flat": PM.flat_share_of(looks[unit.unit_id]) if unit.unit_id in looks else None,
            "presenter_shown": None if unit.unit_id not in looks else "two_framings", "metrics": shots_out[0]["metrics"],
            "shots": shots_out, "layouts": [s["layout"] for s in shots_out],
            "picture_ms": [(s["start_ms"] + s["end_ms"]) // 2 for s in shots_out if s["kind"] in D.PHOTO and s["layout"] != "type"]})
    joined, transitions = compose.join_clips(sb, clips, work)
    return {"joined": joined, "transitions": transitions, "band": band, "scenes": units_out}


def _lower_tones(png: bytes) -> tuple[str, ...]:
    """The colours of a presenter's clip where the words will stand."""
    from PIL import Image

    im = Image.open(io.BytesIO(png)).convert("RGB")
    return PM._tones(im.crop((0, round(im.height * 0.45), im.width, im.height)).resize((64, 64)))


def _steps_in(html: str) -> list[str]:
    import re

    return re.findall(r'data-step="(\d+)"', html)


def _is_wide(png: bytes | None) -> bool:
    from PIL import Image

    if png is None:
        return False
    w, h = Image.open(io.BytesIO(png)).size
    return bool(w > h)


def _face_window(fr: tuple[int, int]) -> dict[str, int]:
    """The part of a full-frame presenter that no word may cover."""
    w, h = fr
    return {"x": round(w * 0.55), "y": 0, "w": round(w * 0.25), "h": round(h * 0.7)} if w > h else \
        {"x": round(w * 0.14), "y": round(h * 0.06), "w": round(w * 0.72), "h": round(h * (SH.FACE_LOW - 0.06))}


def _caption_accent(brief: StructuredCreativeBrief) -> str:
    """The brand's accent, light enough for the dark caption field."""
    from brain_nexus.media.creative.palette import ensure_contrast

    return ensure_contrast(mix(brief.visual.palette.accent, "#FFFFFF", 0.15), "#0B1B2B", 6.0)[0]


def muted(scenes: list[dict[str, Any]]) -> list[tuple[int, int]]:
    """The windows without captions: while the voice says a line that the screen shows, or has just shown, in full."""
    return [(s["line_said_ms"][0], s["line_said_ms"][1]) for sc in scenes for s in sc.get("shots") or [] if s.get("line_said_ms")]


def _line_only(t: Take, fps: int) -> bool:
    """The voice says nothing but the shown line during the shot."""
    got = D.said(t.say, t.shot.head) if t.shot.head else None
    return got is not None and got[0] <= t.first / fps + 0.5 and got[1] >= t.end / fps - 0.35


def _line_said(t: Take, sc: Any, fps: int) -> list[int] | None:
    got = D.said(t.say, t.shot.head) if t.shot.head else None
    if got is not None and t.first == 0 and sum(w.start_s < got[0] - 0.01 for w in t.say) <= 2:
        got = (0.0, got[1])  # "Myth:", which the page shows as its label, is no caption of its own
    if got is not None and _line_only(t, fps):
        return [sc.start_ms + round(max(got[0], t.first / fps - 0.2) * 1000), sc.start_ms + round(max(got[1], t.end / fps) * 1000)]
    if got is None or min(got[1], t.end / fps) - max(got[0], t.first / fps) < 0.75 * (got[1] - got[0]):
        return None
    return [sc.start_ms + round(got[0] * 1000), sc.start_ms + round(got[1] * 1000)]


def shot_list(scenes: list[dict[str, Any]]) -> str:
    return json.dumps([{k: s[k] for k in ("key", "kind", "start_ms", "end_ms")} for sc in scenes for s in sc["shots"]])


__all__ = ["CAPTION_PX", "Take", "area_for", "framing", "muted", "render", "step_times", "takes"]
