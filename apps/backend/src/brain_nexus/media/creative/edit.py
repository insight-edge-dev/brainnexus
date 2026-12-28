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
from brain_nexus.media.creative import diagrams as DG
from brain_nexus.media.creative import direct as D
from brain_nexus.media.creative import head as HD
from brain_nexus.media.creative import html as H
from brain_nexus.media.creative import motion as MO
from brain_nexus.media.creative import provider_media as PM
from brain_nexus.media.creative import render as R
from brain_nexus.media.creative import shots as SH
from brain_nexus.media.creative import stamp
from brain_nexus.media.creative import watch as W
from brain_nexus.media.creative.brief import ContentUnit, StructuredCreativeBrief, timed_text
from brain_nexus.media.creative.palette import derive_palette, luminance, mix
from brain_nexus.media.creative.provider_media import Box

CAPTION_PX = {"9:16": 62, "16:9": 46}  # at the 1080 reference; a phone shows a third of it
CAPTION_MOST_MS = 2200  # in an upright video a few words at a time, one line, gone again quickly
CARD_LEAST_S, CARD_AFTER_S = 1.2, 0.04  # a silent rest at least so long is a closing card; it comes so soon after the last word
WHOLE: Box = (0.0, 0.0, 1.0, 1.0)
ENLARGED = 2.2  # a presenter filmed smaller than this never fills a tall frame: it would be soft
CHART_FRAMES, CHART_FPS = 18, 15  # a chart builds up in a good second
DIAGRAM_FPS = 15  # of an animated diagram, which builds up while the voice explains it
SPLIT, ALONE, TITLED = 0.35, 0.53, 0.45  # share of a tall frame for a framed presenter: beside a diagram, alone, over a line as large as other titles
CURTAIN_MOST_MS, CURTAIN_S = 1000, 0.36  # shut eyes may be covered for so long; the title card then goes up in so many seconds
RISE_S = 0.16  # words arrive quickly and then stand still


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
          media: PM.ProviderMedia, overrides: dict[str, dict[str, Any]], direction: Any = None) -> list[list[Take]]:
    rhythm = D.rhythm_for(brief.format_key == "longform_education", brief.guide.pace if brief.guide is not None else "")
    clips = media.of("presenter")
    out = []
    for sc, nf in zip(sb.scenes, counts, strict=True):
        u = brief.units[sc.section_index]
        length = nf / fps
        lead = max(0, (sc.narration_start_ms or sc.start_ms) - sc.start_ms) / 1000
        v = voice.get(sc.section_index)
        say = tuple(D.Say(w.text, lead + w.start_ms / 1000, lead + w.end_ms / 1000) for w in v.words) if v is not None \
            else D.estimated(timed_text(u, bool(brief.timing and brief.timing.voiced)), length)
        has = D.Has(picture=has_picture(brief, media, u), presenter=u.unit_id in clips,
                    clip_s=media.clips.get(("b_roll", u.unit_id), (0,))[0] / 1000,
                    motion_s=media.clips.get(("motion", u.unit_id), (0,))[0] / 1000,
                    diagram=direction is not None and bool(direction.of(u.unit_id).diagram))
        ends = max((w.end_s for w in say), default=length) + CARD_AFTER_S
        card = v is not None and sc is sb.scenes[-1] and length - ends >= CARD_LEAST_S
        got = D.direct(u, ends if card else length, say, has, rhythm=rhythm)
        if card:
            got = with_card(got, u, length, brief.messaging.cta, face=say if has.presenter else ())
        at = [0, *(round(s.start_s * fps) for s in got[1:]), nf]
        out.append([Take(u, s, a, b, lead, say) for s, a, b in zip(got, at, at[1:], strict=False) if b > a])
    before = None
    for scene in out:  # two pages of type in a row, also across a scene: on the two fields in turn, or it looks like one page
        for k, t in enumerate(scene):
            field = _field_of(t.shot)
            if field is not None and field == before and t.shot.kind in ("type", "myth"):
                scene[k] = replace(t, shot=replace(t.shot, tone=t.shot.tone + 1))
                field = 1 - field
            before = field
    return out


ASK_LEAST_S = 1.4  # a shorter cut to another framing would only flash by


def with_card(got: tuple[D.Shot, ...], u: ContentUnit, length: float, cta: str, *, face: tuple[D.Say, ...] = ()) -> tuple[D.Shot, ...]:
    """The closing card stands until the end: the scene's own last page of type, else one of its own after the last word,
    with what to do next (or the point of the piece) and the brand's name. ``face``: the words of a
    presenter, who is seen for every one of them; the last request gets the other framing when it is long enough for a cut.
    The card follows when they are done."""
    last = got[-1]
    if last.kind == "type" and not last.running and face:
        ask = next((w.start_s for w in face if (r := D.said(face, last.head)) is not None and w.start_s >= r[0] - 0.01), last.start_s)
        before, start = got[-2] if len(got) > 1 else None, max(ask, last.start_s)
        card = replace(last, start_s=last.end_s, end_s=length, spoken_head=False)
        if before is not None and before.kind in D.FACE and last.end_s - start < ASK_LEAST_S and last.end_s - before.start_s <= D.FACE_WORDS_S + 0.08:
            # the request is said over the same picture, in captions: the line above them stands in the room over the captions
            return (*got[:-2], replace(before, end_s=last.end_s, spoken_head=False), card)
        start = start if last.end_s - start >= ASK_LEAST_S and before is not None and start - before.start_s <= D.FACE_WORDS_S else last.start_s
        spoken = replace(last, kind="wide" if before is not None and before.kind == "close" else "close", head="", highlight="", label="", look=0, start_s=start)
        lead = (*got[:-2], replace(before, end_s=start)) if before is not None else ()
        return (*lead, spoken, replace(card, key="abcdefghijklmnopqrstuvwxyz"[len(got) % 26]))
    if last.kind == "type" and not last.running:
        return (*got[:-1], replace(last, end_s=length))
    shown = {s.head.rstrip(".") for s in got if s.head}
    lines = [x for x in (D.short_line(cta), D.short_line(u.highlight if len(u.highlight.split()) > 2 else "", u.body), D.short_line(u.headline)) if x]
    line = next((x for x in lines if x.rstrip(".") not in shown), lines[0] if lines else "")
    if not line:
        return (*got[:-1], replace(last, end_s=length))
    return (*got, D.Shot("abcdefghijklmnopqrstuvwxyz"[len(got) % 26], "type", start_s=last.end_s, end_s=length, head=line, tone=1))


def _field_of(s: D.Shot) -> int | None:
    """Which of the two colour fields a page of type stands on; None: on a picture."""
    if s.kind in ("type", "myth"):
        return s.tone % 2
    return (s.tone // 2) % 2 if s.kind == "item" and s.tone % 2 == 0 else None


def has_picture(brief: StructuredCreativeBrief, media: PM.ProviderMedia, u: ContentUnit) -> bool:
    """Whether the scene has a photograph to show. A presenter without one of their own needs none: another scene's
    picture between their two framings would only be the same picture again."""
    a = media.artwork_for(brief, u.index)
    return a is not None and (a.source == "own" or not (u.presenter and u.unit_id in media.of("presenter")))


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
    return max((SH.quiet_h(s, width) for s in specs), default=SH.FINE * SH.FINE_LH * u)


def spec_of(brief: StructuredCreativeBrief, t: Take, aspect: str, fr: tuple[int, int], *, media: PM.ProviderMedia,
            overrides: dict[str, Any], counter: str, wide_clip: bool, last: bool,
            small_clip: bool = False, direction: Any = None, mood: str = "") -> tuple[H.PageSpec, Any]:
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
    spec.presenter_full, spec.mood = False, mood
    spec.brand_card = last and t.shot.kind == "type"
    spec.presenter_framed = face and aspect != "16:9" and ((wide_clip and (t.shot.kind == "wide" or small_clip)) or bool(t.shot.graphic) or (
        not wide_clip and t.shot.kind == "close" and t.shot.look == 1 and bool(t.shot.head))) and (
        overrides.get("presenter_look") != "full" or (bool(t.shot.graphic) and not wide_clip))  # a diagram never lies over a face
    if t.shot.kind != "figure":
        spec.chart_svg, chart = "", None
    if direction is not None:
        from brain_nexus.media.creative import stills as ST

        spec.sense = ST.sense_of(direction.of(t.unit.unit_id).diagram, f"{t.unit.headline} {t.unit.body}", t.unit.index, len(brief.units))
        if spec.sense == "danger" and ST.kin(direction.category_key) != "markets":
            spec.sense = "level"  # red light belongs to a market; everywhere else a piece keeps its one palette
        spec.environ = None if t.unit.backdrop == "brand_colour" else _environment(brief, direction, t.unit.index, t.shot.graphic, spec.sense)
        if spec.presenter_framed:
            spec.share = SPLIT if t.shot.graphic else TITLED if t.shot.head else ALONE
        if t.shot.graphic:
            chart = _diagram(brief, direction.of(t.unit.unit_id), t.shot, spec, fr)
    if not has_picture(brief, media, t.unit):
        spec.image = None
    asks = last and t.shot.head.rstrip(".") == D.short_line(brief.messaging.cta).rstrip(".")
    if direction is not None and t.shot.kind in DRAWN and _only_drawn(brief, media):
        from brain_nexus.media.creative import objects as OB
        from brain_nexus.media.creative import stills as ST

        things = OB.for_piece([(x.headline, x.body) for x in brief.units], brief.topic, ST.kin(direction.category_key))
        spec.thing = OB.closing(t.shot.head) if asks else things[t.unit.index]
        again = not asks and ord(t.shot.key[:1] or "a") % 2 == 0  # "b", "d": the second look at a scene
        if again and (other := OB.second(t.shot.head, spec.thing, [*things, ""][t.unit.index + 1])):
            spec.thing = other
        else:
            spec.near = again
        if t.shot.graphic and fr[1] > fr[0] and spec.thing != "warning":
            spec.thing = ""  # the diagram is the picture and takes the room; beside it only a warning says something of its own
    return spec, chart


DRAWN = ("type", "myth", "fact", "item", "list", "diagram")  # pages that carry the scene's object where no photograph does


def _only_drawn(brief: StructuredCreativeBrief, media: PM.ProviderMedia) -> bool:
    """A piece whose places are all drawn: its pages show drawn objects. Next to a photographed place a drawing would be
    a second style in one piece; a presenter's own pages (``D.FACE``) never carry one."""
    return not media.clips and not any(has_picture(brief, media, u) for u in brief.units)


def _environment(brief: StructuredCreativeBrief, direction: Any, index: int, calm: bool = False, sense: str = "") -> Any:
    from brain_nexus.media.creative import stills as ST

    def draw(w: int, h: int, dark: bool, tone: int) -> str:
        return ST.environment(direction.category_key, brief.visual.palette, w, h, dark, index * 3 + tone, calm, sense)
    return draw


def mood_of(brief: StructuredCreativeBrief, media: PM.ProviderMedia, direction: Any = None) -> str:
    """The one light a piece plays in. A presenter's words stand on the brand's deep colour, and a market is shown on a
    dark screen; everything else follows the palette the piece was designed with."""
    from brain_nexus.media.creative import stills as ST

    if brief.guide is not None and brief.guide.light and not any(u is not None for u in media.of("presenter")):
        return brief.guide.light  # the light of the brand's approved references
    dark = luminance(brief.visual.palette.background) < 0.2 or any(u is not None for u in media.of("presenter")) or (
        direction is not None and ST.kin(direction.category_key) == "markets")
    return "dark" if dark else "light"


def _in_mood(brief: StructuredCreativeBrief, mood: str, direction: Any = None) -> StructuredCreativeBrief:
    """The same brief with the brand's palette for this light, so that figures and charts stand on it too; a brand
    without colours of its own gets those of its category."""
    from brain_nexus.media.creative import stills as ST

    p = brief.visual.palette if direction is None else ST.house_palette(brief.visual.palette, direction.category_key)
    if (luminance(p.background) < 0.2) == (mood == "dark"):
        return brief if p is brief.visual.palette else brief.model_copy(update={"visual": brief.visual.model_copy(update={"palette": p})})
    other = derive_palette(p.source_palette, "brand_dark" if mood == "dark" else "brand_light")
    return brief.model_copy(update={"visual": brief.visual.model_copy(update={"palette": other})})


def _diagram(brief: StructuredCreativeBrief, scene: Any, shot: D.Shot, spec: H.PageSpec, fr: tuple[int, int]) -> Any:
    """The scene's diagram, drawn for the box the page gives it."""
    from brain_nexus.media.creative import diagrams as DIA

    u = min(fr) / 1080
    dark = shot.kind != "diagram" or SH.diagram_tone(spec.mood, shot) % 2 == 0
    # beside a presenter there is room for the picture and its few names only
    params = {**scene.params, **({"thumb": True} if shot.kind in D.FACE else {})} or None

    def draw(w: int, h: int) -> str:
        low = {**(params or {}), "thumb": True} if h < 0.62 * w and not DIA.halves(
            scene.diagram, w, h, u) else params  # under a headline: fewer words, set larger
        return DIA.render(scene.diagram, brief.visual.palette, max(w, 2), max(h, 2), unit_px=u, dark=dark, params=low,
                          language=brief.audience.language).svg
    got = DIA.render(scene.diagram, brief.visual.palette, round(936 * u), round(900 * u), unit_px=u, dark=dark,
                     params=params, language=brief.audience.language)
    spec.chart_svg, spec.chart_draw, got.params = got.svg, draw, params
    return got


def page_note(brief: StructuredCreativeBrief, note: str) -> str:
    from brain_nexus.media.creative import language as lang

    return lang.shown(brief.audience.language, note)


# ---- the presenter ------------------------------------------------------------------------------------------------
def framing(head: HD.Head, clip: tuple[int, int], shot: D.Shot, box: tuple[float, float], *,
            wide_frame: bool = False) -> Box:
    """The part of the presenter's clip one shot shows: as filmed, or closer round the face; beside words in a wide frame
    the face stands to the right of them."""
    beside = bool(shot.head) and wide_frame and clip[0] > clip[1]
    return HD.view(head, clip, box, close=shot.kind == "close", face_at=0.68 if beside else 0.5)


def _without_bars(clip: Path, part: Box) -> Path:
    from brain_nexus.media.render import engine
    from brain_nexus.media.render.ffmpeg_caps import encoder_args

    out = clip.with_name(f"{clip.stem}_picture.mp4")
    engine.run_ffmpeg(["-y", "-i", clip.name, "-an", "-vf", f"crop=2*floor(iw*{part[2]}/2):2*floor(ih*{part[3]}/2):"
                       f"iw*{part[0]}:ih*{part[1]},setsar=1", *encoder_args(engine.h264_encoder(), width=1080, height=1080, fps=30, crf=16,
                       preset="veryfast", still=False), "-pix_fmt", "yuv420p", out.name], cwd=clip.parent, timeout_s=300)
    return out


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
    slower: float = 1.0


def _clip(out: Path, nf: int, fps: int, fr: tuple[int, int], d: Path, *, moving: Moving | None, chart: bool,
          steps: list[tuple[Path, int, int, float]], mark: Path | None, chart_fps: int = CHART_FPS,
          drift: MO.PictureMotion | None = None, curtain: tuple[Path, int, float] | None = None) -> Path:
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
    # a drawn environment is never still: the camera drifts through it while the scene goes on
    fg.append(f"[{still(d / 'plate.png')}:v]" + (f"{drift.filter(nf, fps)},scale={w}:{h}," if drift is not None else "") + "setsar=1,format=rgba[bg]")
    cur = "[bg]"
    if moving is not None and moving.picture is not None:
        p = moving.picture
        fg.append(f"[{still(p.path)}:v]{p.filter(nf, fps)},scale={p.w}:{p.h},setsar=1,format=rgba[mv]")
        over("mv", p.x, p.y)
    elif moving is not None and moving.clip is not None:
        x, y, bw, bh = moving.box
        v = moving.view
        if moving.from_s > 0:
            args.extend(["-ss", f"{moving.from_s:.3f}"])
        args.extend(["-i", str(moving.clip)])
        wait = max(0.0, -moving.from_s)
        fg.append(f"[{k}:v]setpts=(PTS-STARTPTS)*{moving.slower:.4f},fps={fps},tpad=start_mode=clone:start_duration={wait:.3f}:stop_mode=clone:"
                  f"stop_duration={dur:.3f},crop=iw*{v[2]}:ih*{v[3]}:iw*{v[0]}:ih*{v[1]},scale={bw}:{bh}:flags=lanczos,"
                  "setsar=1,format=rgba[mv]")
        k += 1
        over("mv", x, y)
    def up() -> None:
        assert curtain is not None
        path, high, goes = curtain
        fg.append(f"[{still(path)}:v]format=rgba[cu]")
        over("cu", 0, f"'-{high + 4}*pow(min(1,max(0,t-{goes:.3f})/{CURTAIN_S}),2)'")
    if curtain is not None and curtain[1] < h:
        up()
    fg.append(f"[{still(d / 'surface.png')}:v]format=rgba[sf]")
    over("sf")
    if chart:
        args.extend(["-framerate", str(chart_fps), "-i", str(d / "c_%03d.png")])
        fg.append(f"[{k}:v]fps={fps},tpad=stop_mode=clone:stop_duration={dur:.3f},format=rgba[ch]")
        k += 1
        over("ch")
    for i, (p, x, y, at) in enumerate(steps):
        if at < 0:  # there from the first frame
            fg.append(f"[{still(p)}:v]format=rgba[s{i}]")
            over(f"s{i}", x, y)
            continue
        fg.append(f"[{still(p)}:v]format=rgba,fade=t=in:st={at:.3f}:d={RISE_S}:alpha=1[s{i}]")
        over(f"s{i}", x, f"'{y}+{26 * u:.1f}*pow(max(0,1-max(0,t-{at:.3f})/{RISE_S * 1.6:.2f}),2)'")
    if curtain is not None and curtain[1] >= h:
        up()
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


STROKE_MS = 1300  # after the last word the page underlines it at the latest now: a line that is read never stands frozen


LONG_GAP_S = 1.5  # nothing that is explained waits longer for its next part, where the page has parts to give


def step_times(t: Take, n: int, fps: int) -> list[float]:
    """When each part of a page arrives. A page of type ends with a stroke under its line (``shots.UNDERLINED``): halfway
    through the time the finished line is read."""
    if t.shot.kind not in SH.UNDERLINED or n < 1:
        return _word_steps(t, n, fps)
    if n == 1:  # a line of three words stands there at once
        return [round(min(STROKE_MS / 1000, t.shot.seconds / 2), 3)]
    if n == 2:  # the same line for longer: its stroke comes in two parts
        return [round(t.shot.seconds * k / 3, 3) for k in (1, 2)]
    at = _word_steps(t, n - 1, fps)
    at = [*at, round(at[-1] + max(0.25, (t.shot.seconds - at[-1]) / 2), 3)]
    if not t.shot.line_at and max(b - a for a, b in zip(at, [*at[1:], t.shot.seconds], strict=True)) > LONG_GAP_S:
        return [round(0.03 + k * t.shot.seconds / n, 3) for k in range(n)]  # a short line on a long page: its parts share the time
    return at


def _word_steps(t: Take, n: int, fps: int) -> list[float]:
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
            # a page never stands empty while the speaker draws breath
            return [round(min(0.2, max(0.03, at[0] - 0.06)), 3), *(round(max(0.03, x - 0.06), 3) for x in at[1:])]
    gap = min(0.5, t.shot.seconds * 0.4 / n)
    return [round(0.03 + gap * k, 3) for k in range(n)]


def _ground(pr: Any, spec: H.PageSpec, fr: tuple[int, int], m: Moving | None, seen: bytes | None, chart: int) -> bytes:
    """What the words stand on, at rest."""
    from PIL import Image

    def rgba(name: str) -> Any:
        return Image.open(io.BytesIO(pr.png(name))).convert("RGBA")
    base = rgba("plate")
    if m is not None and m.picture is not None and spec.image is not None:
        b = spec.placed[0]["box"]
        base.paste(spec.image.part(tuple(spec.placed[0]["crop"]), (round(b["w"]), round(b["h"]))), (round(b["x"]), round(b["y"])))
    elif m is not None and seen is not None:
        c = Image.open(io.BytesIO(seen)).convert("RGB")
        v = m.view
        c = c.crop((round(v[0] * c.width), round(v[1] * c.height), round((v[0] + v[2]) * c.width), round((v[1] + v[3]) * c.height)))
        base.paste(c.resize((m.box[2], m.box[3])), (m.box[0], m.box[1]))
    for name in ("surface", *([f"c_{chart - 1:03d}"] if chart else [])):
        base = Image.alpha_composite(base, rgba(name))
    out = io.BytesIO()
    base.convert("RGB").save(out, "PNG")
    return out.getvalue()


NEW_FRAMING = W.CUT_SHARE + 0.06  # the slow move and the words take a little of the difference


OTHER_SCENE = W.SAME_SHARE + 0.06  # so much of a photograph, dimmed as under a headline, differs from those of earlier scenes
DIMMED = 0.6


def _new_framing(spec: H.PageSpec, before: tuple[PM.Artwork, Any] | None, earlier: list[tuple[PM.Artwork, Any]] | None = None) -> str:
    """The page of a shot. When the shot before shows the same photograph, this one shows a part of it that the eye, and
    ``watch``, takes for a new picture: the first framing that differs enough as measured, else the one that differs most.
    ``earlier``: what other scenes showed; the same photograph, or one that looks like it, is shown from another side here."""
    html, shot, variant = H.page_html(spec), spec.shot, spec.variant
    if shot is None or not spec.placed:
        return html
    size = W.cells((spec.width, spec.height))
    shown = lambda x: x[0].part(tuple(x[1]), size).tobytes()  # noqa: E731
    dim = lambda b: bytes(int(v * DIMMED) for v in b)  # noqa: E731
    apart = [(dim(shown(x)), dim, OTHER_SCENE) for x in earlier or ()]
    if before is not None:
        apart.append((shown(before), bytes, NEW_FRAMING))
    if not apart:
        return html
    others = [(k, variant) for k in range(shot.look + 1, shot.look + 12)] if shot.look else [
        *((0, v) for v in range(variant + 1, variant + 5)), *((k, variant) for k in range(1, 13))]
    best = -1.0
    for look, v in [(shot.look, variant), *others]:
        trial = replace(spec, shot=replace(shot, look=look), variant=v, placed=[])
        page = H.page_html(trial)
        if not trial.placed:
            continue
        now = shown((spec.image, trial.placed[0]["crop"]))
        new = min(W.differs(old, as_seen(now)) / least for old, as_seen, least in apart)  # 1: far enough from all of them
        if new > best:
            best, html = new, page
            spec.placed[:], spec.shot, spec.variant = trial.placed, trial.shot, v
        if new >= 1:
            break
    return html


FACE_PLACES = ((1.0, 0.4), (1.0, 0.6), (1.25, 0.5), (1.25, 0.4), (1.25, 0.6), (1.5, 0.5), (1.0, 0.36), (1.0, 0.64))


def _new_view(poster: bytes, head: HD.Head, clip: tuple[int, int], v: Box, before: bytes | None, fr: tuple[int, int], *,
              fixed: bool, low: float = 1.0) -> tuple[Box, bytes]:
    """The view of a full-frame presenter shot and how it looks in small. When the shot before showed the presenter too
    and this framing hardly differs, the face stands closer or to one side, the whole head with air inside the frame and
    above ``low``, where the captions begin."""
    from PIL import Image

    im = Image.open(io.BytesIO(poster)).convert("RGB")
    size = W.cells(fr)
    small = lambda b: im.resize(size, Image.Resampling.BOX, box=(b[0] * im.width, b[1] * im.height, min(im.width, (b[0] + b[2]) * im.width),  # noqa: E731
                                                                min(im.height, (b[1] + b[3]) * im.height))).tobytes()
    best, look = v, small(v)
    if before is None or fixed or (far := W.differs(before, look)) >= NEW_FRAMING:
        return best, look
    for closer, at in FACE_PLACES:
        w, h = v[2] / closer, v[3] / closer
        x, y = min(1 - w, max(0.0, head.cx - w * at)), min(1 - h, max(0.0, head.y - HD.TOP * h))
        if not (head.x - 0.1 * head.w >= x and head.x + 1.1 * head.w <= x + w and head.y >= y and head.chin + 0.03 * head.h <= y + h * low):
            continue
        b = (round(x, 4), round(y, 4), round(w, 4), round(h, 4))
        now = small(b)
        if (d := W.differs(before, now)) > far:
            best, look, far = b, now, d
        if far >= NEW_FRAMING:
            break
    return best, look


# ---- the piece ----------------------------------------------------------------------------------------------------
def render(ctx: Any, out: Any, brief: StructuredCreativeBrief, sb: Any, *, aspect: str, fr: tuple[int, int], fps: int,
           work: Path, burn_in: bool, media: PM.ProviderMedia, voice: dict[int, Any],
           overrides: dict[str, dict[str, Any]], safe: dict[str, int], direction: Any = None) -> dict[str, Any]:
    """Joined picture, caption band, scenes and transitions of a piece whose media are all there."""
    from PIL import Image

    from brain_nexus.media.composer import compose
    from brain_nexus.media.creative.produce import VIDEO_KINDS, _metrics_summary, dhash
    from brain_nexus.media.render import video as rvideo

    counts = compose.clip_frames(sb)
    looks: dict[str, bytes] = {}
    files: dict[str, Path] = {}
    heads: dict[str, HD.Head] = {}
    sizes: dict[str, tuple[int, int]] = {}
    shut: dict[str, int | None] = {}  # how long a clip begins with shut eyes
    parts_of: dict[str, Box] = {}  # where the picture stands in the clip
    (work / "clips").mkdir(exist_ok=True)
    moving = _moving_clips(media, work, fr)
    for uid, i in media.of("presenter").items():
        if uid is None:
            continue
        files[uid] = work / "clips" / f"{uid}.mp4"
        files[uid].write_bytes(media.data[i.asset_sha256])
        parts_of[uid] = HD.picture_box(files[uid], work / "clips")
        shown = files[uid] if parts_of[uid] == WHOLE else _without_bars(files[uid], parts_of[uid])  # measured only
        looks[uid] = rvideo.poster_frame(shown, at_ms=400, out_name=f"{uid}.png").read_bytes()
        heads[uid] = HD.find(shown, work / "clips")
        sizes[uid] = Image.open(io.BytesIO(looks[uid])).size
        shut[uid] = HD.shut_for(files[uid], parts_of[uid], heads[uid], work / "clips")
    plan = takes(brief, sb, counts, fps, voice, media, overrides, direction)
    many = brief.format_key == "longform_education"
    mood = mood_of(brief, media, direction)
    brief = _in_mood(brief, mood, direction)
    specs: list[tuple[Take, H.PageSpec, Any]] = []
    for i, scene in enumerate(plan):
        for k, t in enumerate(scene):
            seen = looks.get(t.unit.unit_id)
            spec, chart = spec_of(brief, t, aspect, fr, media=media, overrides=overrides.get(t.unit.unit_id) or {},
                                  counter=f"{i + 1}/{len(plan)}" if many else "", wide_clip=_is_wide(seen),
                                  small_clip=fr[1] > ENLARGED * sizes.get(t.unit.unit_id, fr)[1],
                                  last=i == len(plan) - 1 and k == len(scene) - 1, direction=direction, mood=mood)
            specs.append((t, spec, chart))
    u = min(fr) / 1080
    foot = foot_px([s for _t, s, _c in specs], fr[0] - safe["left_px"] - safe["right_px"], u)
    low = safe["bottom_px"] - round(fr[1] * 0.05) if fr[0] > fr[1] else 0  # in a wide frame the band counts from 5 %
    captioned = VIDEO_KINDS[brief.format_key]["voice"] and VIDEO_KINDS[brief.format_key]["captions"]  # also a silent draft of a narrated piece
    band = compose.caption_band(fr, safe, burn_in=burn_in and (bool(voice) or captioned), foot_px=round(foot + 30 * u) + max(0, low),
                                font_px=CAPTION_PX.get(aspect, 50), accent=_caption_accent(brief),
                                **({"lines": 1, "most_ms": CAPTION_MOST_MS} if fr[1] > fr[0] else {}))
    area = area_for(brief, [s for _t, s, _c in specs], fr, safe, band)
    pages = []
    views: list[tuple[Box, tuple[int, int, int, int], dict[str, int]] | None] = []  # of the presenter: view, box, head on the page
    before: tuple[PM.Artwork, Any] | None = None  # the photograph of the shot before, and which part of it
    earlier: list[tuple[PM.Artwork, Any]] = []  # the photographs of the scenes before, and which part of them
    here: list[tuple[PM.Artwork, Any]] = []
    face_before: bytes | None = None  # the presenter in the shot before, full frame, in small
    posters: dict[tuple[str, str], PM.Artwork] = {}  # a filmed place in small, for the photograph that follows it
    typed = False  # the shot before was a page of type
    covers: list[R.Page] = []
    for i, (t, spec, _chart) in enumerate(specs):
        views.append(None)
        # a line that the voice reads out needs no caption on top: it may use that room
        uid = t.unit.unit_id
        if i and specs[i - 1][0].unit.unit_id != uid:
            earlier, here = [*earlier, *here], []  # ``before`` stays: it is the picture this one follows
        face_seen, face_before, filmed = face_before, None, None
        if t.shot.kind in D.FACE and uid in looks:
            if spec.presenter_framed and t.shot.graphic and sizes[uid][1] > sizes[uid][0]:  # filmed tall: as much as the whole head needs
                need = heads[uid].h * 1.18 * fr[0] * sizes[uid][1] / sizes[uid][0]
                spec.share = max(SPLIT, min(need, area.low - (SH.DIAGRAM_LOW + 22) * u) / fr[1])
            box = (0, 0, fr[0], 2 * round(fr[1] * (spec.share or SH.H_FRAMED) / 2) if spec.presenter_framed else fr[1])
            v = framing(heads[uid], sizes[uid], t.shot, (box[2], box[3]), wide_frame=fr[0] > fr[1])
            if not spec.presenter_framed:
                v, face_before = _new_view(looks[uid], heads[uid], sizes[uid], v, face_seen, fr, fixed=bool(t.shot.head) and fr[0] > fr[1],
                                           low=band.y / fr[1] if band is not None else 1.0)
            spec.under_tones = _lower_tones(looks[uid], v)
            face = HD.on_page(heads[uid], v, box)
            views[-1] = HD.inside(parts_of[uid], v), box, face
            spec.face_low = (face["y"] + face["h"]) / fr[1]
        elif t.shot.kind in ("clip", "motion"):
            c = moving[("b_roll" if t.shot.kind == "clip" else "motion", uid)]
            spec.under_tones, spec.whole, spec.words_up = c.tones, c.whole, c.words_up
            filmed = (posters.setdefault((t.shot.kind, uid), PM.Artwork.load(c.poster)), c.view) if c.whole else None
        spec.area = replace(area, low=area.quiet_y - 26 * u) if voice and _line_only(t, fps) else area
        html = _new_framing(spec, before, earlier)
        off = spec.image is not None and not spec.placed and t.shot.kind in ("picture", "fact")  # its line left the photograph
        if off and (typed or (i + 1 < len(specs) and specs[i + 1][0].shot.kind == "type")):
            spec.shot = replace(spec.shot, beside=True)  # no second page of type next to one: the photograph stays
            html, off = _new_framing(spec, before, earlier), False
        typed = off or t.shot.kind == "type"
        before = (spec.image, spec.placed[0]["crop"]) if spec.image is not None and spec.placed else filmed
        here += [before] if before is not None else []
        n = max((int(x) for x in _steps_in(html)), default=0)
        shots = [R.Shot(id="full"), R.Shot(id="plate", layers=["background"]),
                 R.Shot(id="surface", layers=["surface"], transparent=True, step=0),
                 R.Shot(id="words", layers=["typography"], transparent=True, step=0),
                 R.Shot(id="furniture", layers=["furniture"], transparent=True)]
        shots += [R.Shot(id=f"w_{k + 1}", layers=["surface", "typography"], transparent=True, step=k + 1) for k in range(n)]
        if spec.chart_svg:
            shots += [R.Shot(id=f"c_{k:03d}", layers=["chart"], transparent=True, progress=p) for k, p in enumerate(_progress(t, fps, spec.chart_svg))]
        pages.append((R.Page(id=f"{t.unit.unit_id}_{t.shot.key}", html=html, width=fr[0], height=fr[1], shots=shots), n))
        if (seen_at := views[-1]) is not None and t.first == 0 and 0 < (shut.get(uid) or 0) <= CURTAIN_MOST_MS:
            covers.append(R.Page(id=f"{uid}_curtain", html=H.page_html(_curtain(brief, spec, t, seen_at[1], area, u)), width=fr[0], height=fr[1],
                                 shots=[R.Shot(id="full")]))
    res = R.render_pages([*(p for p, _n in pages), *covers], work / "pages")
    mark = None
    if media.mark:
        mark = work / "mark.png"
        mark.write_bytes(stamp.strip(*fr, media.mark))
    clips, units_out = [], []
    todo = iter(zip(specs, pages, views, strict=True))
    for sc, scene in zip(sb.scenes, plan, strict=True):
        unit = brief.units[sc.section_index]
        folder = work / sc.scene_id
        folder.mkdir(exist_ok=True)
        parts, shots_out = [], []
        for k in range(len(scene)):
            (t, spec, chart), (page, n), seen_at = next(todo)
            pr = res[page.id]
            d = folder / t.shot.key
            d.mkdir(exist_ok=True)
            for name in ("plate", "surface", "furniture"):
                (d / f"{name}.png").write_bytes(pr.png(name))
            has_chart = bool(spec.chart_svg)
            built = _progress(t, fps, spec.chart_svg) if has_chart else []
            if has_chart:
                for f in range(len(built)):
                    (d / f"c_{f:03d}.png").write_bytes(pr.png(f"c_{f:03d}"))
            m, seen = None, looks.get(unit.unit_id)
            frozen = 0
            if seen_at is not None:
                m = Moving(clip=files[unit.unit_id], view=seen_at[0], from_s=round(t.first / fps - t.lead_s, 3), box=seen_at[1])
            elif t.shot.kind in ("clip", "motion"):
                c = moving[("b_roll" if t.shot.kind == "clip" else "motion", unit.unit_id)]
                left = max(0.2, c.length_s - t.shot.from_s)
                slower = min(D.SLOWER, max(1.0, t.shot.seconds / left))
                frozen = max(0, round((t.shot.seconds - left * slower) * 1000))
                m, seen = Moving(clip=c.path, view=c.view, from_s=t.shot.from_s, box=c.box, slower=slower), c.poster
            elif spec.placed and spec.image is not None:
                m = Moving(picture=MO.picture_motion(spec.image, spec.placed[0], None, d, unit.index + k))
            times = step_times(t, n, fps)
            opens = sc is sb.scenes[0] and k == 0  # the first frame is the piece's still in a feed: its line stands there
            drift = None if spec.environ is None else MO.around_object(d / "plate.png", *fr, unit.index + k) if spec.thing else MO.PictureMotion(
                d / "plate.png", 0, 0, *fr, None, MO.KINDS[(unit.index + k) % 5])
            curtain = None
            if t.first == 0 and seen_at is not None and (cover := res.get(f"{unit.unit_id}_curtain")) is not None:
                (_x, _y, bw, bh) = seen_at[1]
                Image.open(io.BytesIO(cover.png("full"))).convert("RGB").crop((0, 0, bw, bh)).save(d / "curtain.png")
                curtain = d / "curtain.png", bh, round(max(0.1, t.lead_s + (shut[unit.unit_id] or 0) / 1000 - 0.12), 3)  # the lower edge goes first: the eyes last
            first = _head_at(t, curtain[2] if curtain is not None else None, _card_line(brief, t.unit))
            words = _words_in(pr, ["words", *(f"w_{j + 1}" for j in range(n))], [-1.0] * (n + 1) if opens else [first, *times], d)
            parts.append(_clip(folder / f"{t.shot.key}.mp4", t.frames, fps, fr, d, moving=m, chart=has_chart, steps=words,
                               mark=mark, chart_fps=DIAGRAM_FPS if t.shot.graphic else CHART_FPS, drift=drift, curtain=curtain))
            at = round(t.frames / fps * 1000 * 0.7)
            png = rvideo.poster_frame(parts[-1], at_ms=at, out_name=f"{t.shot.key}_key.png").read_bytes()
            key = out.put("scene_keyframe", png, label=f"{brief.brief_id} {sc.scene_id} shot {t.shot.key} at {at} ms "
                          "(composed scene)", kind="png", extra={"unit_id": unit.unit_id})
            face = t.shot.kind in D.FACE
            i = media.of("presenter").get(unit.unit_id)
            shots_out.append({
                "key": t.shot.key, "kind": t.shot.kind, "diagram": direction.of(unit.unit_id).diagram if t.shot.graphic else None,
                "layout": f"{t.shot.kind}:{direction.of(unit.unit_id).diagram}:{t.shot.look}" if t.shot.graphic else "beside" if spec.placed and spec.shot.beside else "type" if t.shot.kind in ("picture", "fact") and m is None else
                ("note" if t.shot.n and t.shot.label else "type_low" if t.shot.look else "type") if t.shot.kind == "type" else t.shot.kind if t.shot.kind != "item" else
                "item_on_picture" if spec.placed else "item_on_colour", "start_ms": sc.start_ms + round(t.first * 1000 / fps),
                "end_ms": sc.start_ms + round(t.end * 1000 / fps), "captions_muted": bool(voice) and _line_only(t, fps),
                "line_said_ms": _line_said(t, sc, fps) if voice else None,
                "keyframe_sha256": key["asset_sha256"], "keyframe_at_ms": at, "dhash": dhash(png),
                "object": spec.thing or None, "says": bool(t.shot.head or t.shot.lines or t.shot.graphic), "chart_frames": len(built), "steps": n,
                "picture_motion": m.picture.kind if m is not None and m.picture is not None else None,
                "eyes_shut_ms": shut.get(unit.unit_id) if t.first == 0 and seen_at is not None else None, "eyes_covered": curtain is not None,
                "clip_frozen_ms": frozen, "luma": _luma(png), "drawn": t.shot.kind not in D.FACE and m is None,
                "stands_ms": round(1000 * _stands(d, t, fps, times, built=len(built)))
                if t.shot.graphic or (m is None and t.shot.kind in ("type", "myth", "list", "item")) else None,
                "head": heads[unit.unit_id].record() if face and unit.unit_id in heads else None,
                # what the finished file is measured against: lips and sound of this clip (``avsync``)
                "sync": {"asset_sha256": i.asset_sha256, "clip_from_s": round(t.first / fps - t.lead_s, 3), "view": list(seen_at[0]),
                         "box": [round(seen_at[1][0] / fr[0], 4), round(seen_at[1][1] / fr[1], 4),
                                 round(seen_at[1][2] / fr[0], 4), round(seen_at[1][3] / fr[1], 4)],
                         "face": _face_seen(seen_at[2], fr)} if i is not None and seen_at is not None else None,
                "words_on_presenter_ms": (round(t.shot.seconds * 1000) if t.shot.head and not spec.presenter_framed else 0) if face else None,
                "metrics": {**_metrics_summary(pr.metrics, chart, safe, fr, seen_at[2] if seen_at is not None else None,
                                               under=[(_ground(pr, spec, fr, m, seen, len(built)), None)], placed=spec.placed),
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


def _progress(t: Take, fps: int, svg: str) -> list[float]:
    """How far the chart or diagram of a shot is built up in each of its pictures."""
    if not t.shot.graphic:
        return [round(k / (CHART_FRAMES - 1), 4) for k in range(CHART_FRAMES)]
    a, b = t.shot.part
    n = max(2, round(t.frames / fps * DIAGRAM_FPS))
    out = DG.paced(svg, a, b, t.frames / fps, n)
    return out[:next((k + 1 for k, p in enumerate(out) if p >= 1.0), n)]  # complete: the last picture stays


def _card_line(brief: StructuredCreativeBrief, unit: ContentUnit) -> str:
    """What the title card over a presenter says."""
    return brief.topic if unit.index == 0 or not D.short_line(unit.headline, most=40) else unit.headline


def _head_at(t: Take, goes: float | None, card: str) -> float:
    """When the words of a page come in (s). A line that the title card above says already waits until the card goes up: it
    never stands twice in one picture."""
    return 0.03 if goes is None or t.shot.head.strip().casefold() != card.strip().casefold() else round(goes + CURTAIN_S / 2, 3)


def _curtain(brief: StructuredCreativeBrief, spec: H.PageSpec, t: Take, box: tuple[int, int, int, int], area: SH.Area, u: float) -> H.PageSpec:
    """The title card that stands over the presenter while their eyes are still shut, and goes up when they open: the
    piece's subject in large letters on the category's own place."""
    shot = D.Shot("a", "type", head=_card_line(brief, t.unit), tone=1)
    return replace(spec, shot=shot, placed=[], presenter_framed=False, image=None, chart_svg="", chart_draw=None, highlight="", brand_card=True,
                   area=replace(area, y=min(area.y, box[3] * 0.12), low=box[3] - 10 * u if box[3] < spec.height else area.low))


def _luma(png: bytes) -> float:
    """Mean brightness of a finished picture, 0 to 1."""
    from PIL import Image, ImageStat

    return round(ImageStat.Stat(Image.open(io.BytesIO(png)).convert("L")).mean[0] / 255, 3)


STANDS_STEP = 3  # pictures of a diagram between two compared ones (0.2 s)
MOVED_LEVEL, MOVED_SHARE = 24, 0.0012  # a part of the picture this large shows something else: more than a slow push alone


def _stands(d: Path, t: Take, fps: int, times: list[float], *, built: int) -> float:
    """The longest time (s) in which the main content of a drawn page does not change: a diagram measured in its own
    pictures, words by their arrival. The drift of the place behind it and the slow push do not count."""
    from PIL import Image, ImageChops

    end = t.frames / fps
    if not built:
        at = [0.0, *sorted(times), end]
        return max(b - a for a, b in zip(at, at[1:], strict=False))
    n = built
    best = last = 0.0
    before = None
    for f in [*range(0, n - 1, STANDS_STEP), n - 1]:
        im = Image.open(d / f"c_{f:03d}.png").convert("RGBA")
        im = im.resize((270, max(1, round(270 * im.height / im.width))), Image.Resampling.BOX)
        flat = Image.alpha_composite(Image.new("RGBA", im.size, "#808080"), im).convert("RGB")
        if before is not None:
            # in colour: a blue or golden part is as bright as the grey behind it, and in brightness alone it never arrived
            r, g, b = ImageChops.difference(before, flat).split()
            hist = ImageChops.lighter(ImageChops.lighter(r, g), b).histogram()
            if sum(hist[MOVED_LEVEL:]) > MOVED_SHARE * flat.width * flat.height * 0.5:
                best, last = max(best, f / DIAGRAM_FPS - last), f / DIAGRAM_FPS
        before = flat
    return max(best, end - last)


@dataclass(frozen=True)
class MovingClip:
    path: Path
    length_s: float
    view: Box
    box: tuple[int, int, int, int]
    whole: bool  # fills the frame
    poster: bytes
    tones: tuple[str, ...]
    words_up: bool = False  # what it shows is below: the words go above


def _moving_clips(media: PM.ProviderMedia, work: Path, fr: tuple[int, int]) -> dict[tuple[str, str], MovingClip]:
    """B-roll fills the frame, cut around what it shows; a motion-graphics clip is never cut: in another format it stands
    whole on the brand colour."""
    from brain_nexus.media.render import video as rvideo

    out = {}
    for (role, uid), (ms, w, h) in media.clips.items():
        i = media.of(role)[uid]  # type: ignore[index]
        p = work / "clips" / f"{role}_{uid}.mp4"
        p.write_bytes(media.data[i.asset_sha256])
        posters = [rvideo.poster_frame(p, at_ms=round(ms * f), out_name=f"{role}_{uid}_{k}.png").read_bytes()
                   for k, f in enumerate((0.1, 0.5, 0.85))]
        view, box, whole, up = (0.0, 0.0, 1.0, 1.0), (0, 0, *fr), True, False
        if role == "b_roll":
            arts = [PM.Artwork.load(x) for x in posters]
            view = arts[1].crop(*fr, at=(0.5, 0.42)).box

            def busy(y0: float, y1: float) -> float:  # how much of the subject stands in this part of the frame
                return sum(PM._cover(a.focus, (view[0], view[1] + y0 * view[3], view[2], (y1 - y0) * view[3])) for a in arts)
            up = busy(0.08, 0.36) + 0.15 < busy(0.4, 0.7)
        elif abs(w / h - fr[0] / fr[1]) / (fr[0] / fr[1]) > 0.03:
            k = min(fr[0] / w, fr[1] / h)
            bw, bh = 2 * round(w * k / 2), 2 * round(h * k / 2)
            box, whole = ((fr[0] - bw) // 2, round((fr[1] - bh) * 0.4), bw, bh), False
        tones = tuple(t for x in posters for t in (PM.image_tones(x) if up else _lower_tones(x)))
        out[(role, uid)] = MovingClip(p, ms / 1000, view, box, whole, posters[1], tones, up)
    return out


def _face_seen(b: dict[str, int], fr: tuple[int, int]) -> list[float]:
    """The face on the page as shares, below the mark of a test fixture and with a little of what surrounds it."""
    y0 = max(b["y"] / fr[1], 0.07)
    y1 = min(1.0, (b["y"] + b["h"]) / fr[1])
    return [round(b["x"] / fr[0], 4), round(y0, 4), round(max(0.02, b["w"] / fr[0]), 4), round(max(0.02, y1 - y0), 4)]


def lip_sync(ctx: Any, final: Path, scenes: list[dict[str, Any]], work: Path) -> list[dict[str, Any]]:
    """The longest presenter shot of every scene, measured in the finished file."""
    from brain_nexus.media.creative import avsync

    out = []
    for sc in scenes:
        mine = [s for s in sc.get("shots") or [] if s.get("sync")]
        s = max(mine, key=lambda x: x["end_ms"] - x["start_ms"], default=None)
        if s is None:
            continue
        q = s["sync"]
        clip = work / f"sync_{sc['unit_id']}.mp4"
        clip.write_bytes(ctx.store.get(ctx.tenant_id, ctx.brand_id, q["asset_sha256"]))
        late = max(0.0, -q["clip_from_s"])  # the clip starts a little after the scene
        got = avsync.measure(clip, final, work, clip_from_s=q["clip_from_s"] + late, final_from_s=s["start_ms"] / 1000 + late,
                             length_s=(s["end_ms"] - s["start_ms"]) / 1000 - late, view=tuple(q["view"]), face=tuple(q["face"]),
                             box=tuple(q["box"]))
        clip.unlink(missing_ok=True)
        out.append({"unit_id": sc["unit_id"], "shot": s["key"], "at_ms": s["start_ms"], **got})
    return out


def _lower_tones(png: bytes, part: Box = (0.0, 0.0, 1.0, 1.0)) -> tuple[str, ...]:
    """The colours of a presenter's clip where the words will stand, in the part of it that is shown."""
    from PIL import Image

    im = Image.open(io.BytesIO(png)).convert("RGB")
    x, y, w, h = part
    return PM._tones(im.crop((round(im.width * x), round(im.height * (y + h * 0.45)), round(im.width * (x + w)), round(im.height * (y + h)))).resize((64, 64)))


def _steps_in(html: str) -> list[str]:
    import re

    return re.findall(r'data-step="(\d+)"', html)


def _is_wide(png: bytes | None) -> bool:
    from PIL import Image

    if png is None:
        return False
    w, h = Image.open(io.BytesIO(png)).size
    return bool(w > h)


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
    if got is not None and t.shot.graphic is False and getattr(t.unit, "presenter", False) and got[0] <= t.first / fps + 0.5 and not any(
            got[1] - 0.01 <= w.start_s < t.end / fps - 0.05 for w in t.say):
        return True  # the line, then a breath: nothing else is said before the picture changes
    return got is not None and got[0] <= t.first / fps + 0.5 and got[1] >= t.end / fps - 0.35


def _line_said(t: Take, sc: Any, fps: int) -> list[int] | None:
    got = D.said(t.say, t.shot.head) if t.shot.head else None
    if got is not None and t.first == 0 and sum(w.start_s < got[0] - 0.01 for w in t.say) <= 2:
        got = (0.0, got[1])  # "Myth:", which the page shows as its label, is no caption of its own
    k = next((i for i, w in enumerate(t.say) if got is not None and abs(w.start_s - got[0]) < 0.01), 0)
    if got is not None and k and t.say[k - 1].text.endswith(":") and (k == 1 or t.say[k - 2].text[-1:] in ".?!।"):
        got = (t.say[k - 1].start_s, got[1])  # nor is "Fact:"
    if got is not None and t.shot.kind == "type" and got[1] <= t.first / fps + 0.02 and not t.shot.spoken_head:
        return None  # it was said before this page came: the words had their captions
    if got is not None and _line_only(t, fps):
        return [sc.start_ms + round(max(got[0], t.first / fps - 0.7) * 1000), sc.start_ms + round(max(got[1], t.end / fps) * 1000)]
    first = t.first / fps
    if got is not None and t.shot.kind in ("type", "myth", "fact") and got[0] < first < got[1] - 0.4 and got[1] <= t.end / fps + 0.1:
        # the voice was already saying it when the page came: from there on the page shows it, large
        return [sc.start_ms + round((got[0] if first - got[0] <= 0.7 else first) * 1000), sc.start_ms + round(got[1] * 1000)]
    if got is None or min(got[1], t.end / fps) - max(got[0], t.first / fps) < 0.75 * (got[1] - got[0]):
        return None
    return [sc.start_ms + round(got[0] * 1000), sc.start_ms + round(got[1] * 1000)]


def shot_list(scenes: list[dict[str, Any]]) -> str:
    return json.dumps([{k: s[k] for k in ("key", "kind", "start_ms", "end_ms")} for sc in scenes for s in sc["shots"]])


__all__ = ["CAPTION_PX", "Take", "area_for", "framing", "muted", "render", "step_times", "takes"]
