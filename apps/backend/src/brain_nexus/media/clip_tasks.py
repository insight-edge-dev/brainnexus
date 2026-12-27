"""Clips that are not a presenter: generated background scenes and motion graphics (Mission 44, OP-11, beyond RC4).

* ``generated_clip``: a short scene from a description (HeyGen Video 1). It shows no words, numbers, faces or logos: the
  words of a piece are always drawn by us.
* ``motion_graphic``: OUR page, rendered by HyperFrames frame by frame. Every visible text travels as a typed variable
  and is drawn exactly as sent; the renderer interprets nothing. Every number in it must stand in the approved evidence
  given with the story, else nothing is prepared (``FIGURE_WITHOUT_EVIDENCE``) and the chart stays in our own engine.
  The page follows the documented composition format: no script, no clock, no download, fonts inside the project.
* ``heygen_speech``: narration with a HeyGen voice, only a voice the owner's consent records name for this brand.

Pure: a prepared request is sent by ``media.generation`` through the sole provider gateway.
"""

from __future__ import annotations

import hashlib
import html
import io
import json
import re
import unicodedata
import zipfile
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from brain_nexus.connectors.adapters.heygen_studio import SPEECH_CHARS, VIDEO_1_SECONDS
from brain_nexus.connectors.provider_types import Operation, ProviderRequest
from brain_nexus.media.provider_tasks import PreparedTask

SIZES = {"16:9": (1920, 1080), "9:16": (1080, 1920), "1:1": (1080, 1080), "4:5": (1080, 1350)}
SCENE_RULES = (" Realistic, cinematic, steady camera, natural light. No text, no numbers, no logos, no brand names, no "
               "charts with values, no recognisable faces, no money falling, no luxury goods.")
_NUMBER = re.compile(r"\d[\d.,]*")


class MotionScene(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    heading: str = Field(min_length=1, max_length=60)
    text: str = Field(default="", max_length=160)
    figure: str = Field(default="", max_length=20)  # shown large; it must stand in the evidence


class MotionStory(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    title: str = Field(min_length=3, max_length=80)
    scenes: tuple[MotionScene, ...] = Field(min_length=1, max_length=8)
    source: str = Field(default="", max_length=140)  # shown on every scene that has a figure
    disclaimer: str = Field(default="", max_length=160)
    evidence: tuple[str, ...] = ()  # approved texts and dataset values the figures come from

    @model_validator(mode="after")
    def _figures(self) -> "MotionStory":
        if any(s.figure for s in self.scenes) and not self.source:
            raise ValueError("a figure needs its source")
        return self


class ClipNeed(BaseModel):
    """What a piece needs besides pictures, speech and a presenter (the counterpart of ``AssetNeed``)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    need_id: str = Field(pattern=r"^(roll|motion):[a-z0-9_]{1,40}$")
    role: Literal["b_roll", "motion"]
    unit_id: str | None = Field(default=None, pattern=r"^u[0-9]{2}$")
    text: str = Field(min_length=3, max_length=2000)  # b_roll: the scene; motion: a short description for the record
    seconds: int = Field(ge=3, le=120)
    aspect_ratio: Literal["16:9", "9:16", "1:1"] = "9:16"
    language: Literal["en", "hi"] | None = None
    story: MotionStory | None = None
    accent: str = Field(default="#27C2A0", pattern=r"^#[0-9A-Fa-f]{6}$")
    look: tuple[str, str, str] | None = None  # the piece's own background, text and quiet text; None: our dark page
    required: bool = True

    @model_validator(mode="after")
    def _shape(self) -> "ClipNeed":
        if (self.role == "motion") != (self.story is not None) or self.need_id.startswith("roll") != (self.role == "b_roll"):
            raise ValueError("a motion graphic has a story, a background scene has none")
        return self


# ---- figures ---------------------------------------------------------------------------------------------------------
def numbers(text: str) -> set[str]:
    """Every number of a text in one form: ASCII digits, no thousands separators, no trailing full stop."""
    out = set()
    for m in _NUMBER.findall(text):
        plain = "".join(str(unicodedata.digit(c)) if c.isdigit() else c for c in m).rstrip(".,").replace(",", "")
        out.add(plain)
    return out


def unproved(story: MotionStory) -> list[str]:
    """Numbers on the screen that are not in the approved evidence. ``figure`` keeps its unit in the same evidence."""
    have: set[str] = set().union(*(numbers(e) for e in story.evidence)) if story.evidence else set()
    shown = [story.title, story.source, *(x for s in story.scenes for x in (s.heading, s.text, s.figure))]
    missing = set().union(*(numbers(t) for t in shown)) - have
    norm = " ".join(story.evidence).replace(" ", "").casefold()
    missing |= {s.figure for s in story.scenes if s.figure and s.figure.replace(" ", "").casefold() not in norm}
    return sorted(missing)


# ---- our page --------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Composition:
    data: bytes                 # the ZIP file
    sha256: str
    variables: dict[str, str]
    seconds: int


@lru_cache(maxsize=2)
def _fonts() -> tuple[tuple[str, bytes, str], ...]:
    from brain_nexus.media.creative.fonts import _geist

    fs = _geist()
    return () if fs is None else tuple((f"fonts/f{i}.woff2", f.data, f.unicode_range or "") for i, f in
                                       enumerate(fs.faces))


def _css(w: int, h: int, accent: str, n: int, cut: list[float], seconds: int, look: tuple[str, str, str] | None = None) -> str:
    ground, ink, quiet = look or ("#0B1220", "#F4F7FB", "#B9C6D8")
    wall = ground if look else "linear-gradient(160deg,#0B1220 0%,#111D33 60%,#0E2A33 100%)"
    m, big = round(w * 0.08), round(min(w, h) * (0.115 if h > w else 0.1))
    face = "".join(f"@font-face{{font-family:'BN Text';src:url('{p}') format('woff2');font-weight:100 900;"
                   + (f"unicode-range:{r};" if r else "") + "}" for p, _d, r in _fonts())
    out = [face, f"html,body{{margin:0;background:{ground}}}",
           f"#root{{position:relative;width:{w}px;height:{h}px;overflow:hidden;color:{ink};font-family:'BN Text',"
           f"sans-serif;background:{wall}}}",
           ".clip{position:absolute;inset:0}", f".head{{position:absolute;left:{m}px;right:{m}px;top:{round(h * .07)}px;"
           f"font-size:{round(big * .36)}px;font-weight:600;color:{quiet}}}",
           f".box{{position:absolute;left:{m}px;right:{m}px;top:{round(h * .15)}px;bottom:{round(h * .24)}px;display:flex;"
           "flex-direction:column;justify-content:center}",
           f".ring{{position:absolute;right:{-round(w * .3)}px;bottom:{-round(w * .38)}px;width:{w}px;height:{w}px;fill:none;"
           f"stroke:{accent};stroke-linecap:round;opacity:.2;transform-origin:50% 50%;animation:turn {seconds}s linear both}}",
           ".ring circle{stroke-dasharray:1 1;animation:draw 1.8s cubic-bezier(.2,.8,.2,1) both}",
           ".ring circle+circle{animation-delay:.35s}.ring circle+circle+circle{animation-delay:.7s}",
           "@keyframes draw{from{stroke-dashoffset:1}to{stroke-dashoffset:.28}}",
           "@keyframes turn{from{transform:rotate(-70deg)}to{transform:rotate(20deg)}}",
           f".bar{{width:{round(w * .16)}px;height:{max(6, round(h * .006))}px;border-radius:9px;background:{accent};"
           "transform-origin:left}",
           f".h{{margin:{round(big * .5)}px 0 0;font-size:{big}px;line-height:1.12;font-weight:750;text-wrap:balance;letter-spacing:-.01em}}",
           f".f{{margin:{round(big * .4)}px 0 0;font-size:{round(big * 1.9)}px;line-height:1;font-weight:800;color:{accent}}}",
           f".t{{margin:{round(big * .45)}px 0 0;font-size:{round(big * .56)}px;line-height:1.38;text-wrap:balance;color:{ink}}}",
           f".foot{{position:absolute;left:{m}px;right:{m}px;bottom:{round(h * (.17 if h > w else .07))}px;"
           f"font-size:{round(big * .26)}px;line-height:1.4;color:{quiet}}}",
           f".line{{position:absolute;left:0;bottom:0;height:{max(6, round(h * .006))}px;width:100%;background:{accent};"
           f"transform-origin:left;animation:grow {seconds}s linear both}}",
           "@keyframes grow{from{transform:scaleX(0)}to{transform:scaleX(1)}}",
           "@keyframes up{from{opacity:0;transform:translateY(46px)}to{opacity:1;transform:none}}",
           "@keyframes pop{from{opacity:0;transform:scale(.86)}to{opacity:1;transform:none}}",
           "@keyframes away{from{opacity:1}to{opacity:0}}"]
    for i in range(n):
        a, b = cut[i], cut[i + 1]
        for cls, kind, off in (("bar", "grow", .05), ("h", "up", .15), ("f", "pop", .35), ("t", "up", .9)):
            out.append(f"#s{i} .{cls}{{animation:{kind} .6s cubic-bezier(.2,.8,.2,1) {a + off:.2f}s both}}")
        if i < n - 1:
            out.append(f"#s{i} .box{{animation:away .25s ease-in {b - .25:.2f}s both}}")
    return "".join(out)


def composition(story: MotionStory, *, aspect_ratio: str, seconds: int, accent: str,
                look: tuple[str, str, str] | None = None) -> Composition:
    """The project HyperFrames renders. The same story gives the same bytes."""
    w, h = SIZES[aspect_ratio]
    weight = [2 + len(s.heading + s.text + s.figure) / 14 for s in story.scenes]  # reading time decides the length
    cut, at = [0.0], 0.0
    for x in weight:
        at += seconds * x / sum(weight)
        cut.append(round(at, 2))
    cut[-1] = float(seconds)
    var: dict[str, str] = {"title": story.title}
    body = []
    for i, s in enumerate(story.scenes):
        rows = ['<div class="bar"></div>', f'<h2 class="h" data-var-text="heading_{i}"></h2>']
        var[f"heading_{i}"] = s.heading
        for cls, name, val in (("f", "figure", s.figure), ("t", "text", s.text)):
            if val:
                rows.append(f'<p class="{cls}" data-var-text="{name}_{i}"></p>')
                var[f"{name}_{i}"] = val
        foot = ""
        if s.figure:
            foot = '<p class="foot" data-var-text="source"></p>'
            var["source"] = story.source
        elif i == len(story.scenes) - 1 and story.disclaimer:
            foot = '<p class="foot" data-var-text="disclaimer"></p>'
            var["disclaimer"] = story.disclaimer
        body.append(f'<section id="s{i}" class="clip" data-start="{cut[i]:g}" data-duration="{cut[i + 1] - cut[i]:.2f}"'
                    f' data-track-index="1"><div class="box">{"".join(rows)}</div>{foot}</section>')
    # the page's own defaults are the same texts, so a render without variables shows the same words
    decl = json.dumps([{"id": k, "type": "string", "label": k.replace("_", " "), "default": v}
                       for k, v in sorted(var.items())], ensure_ascii=True)
    page = (f'<!doctype html><html lang="en" data-composition-variables="{html.escape(decl, quote=True)}"><head>'
            f'<meta charset="UTF-8"><meta name="viewport" content="width={w}, height={h}"><title>Motion graphic</title>'
            f'<style>{_css(w, h, accent, len(story.scenes), cut, seconds, look)}</style></head><body>'
            f'<div id="root" data-composition-id="main" data-no-timeline data-start="0" data-duration="{seconds}"'
            f' data-width="{w}" data-height="{h}"><svg class="ring" viewBox="0 0 100 100" aria-hidden="true">'
            '<circle cx="50" cy="50" r="48" pathLength="1" stroke-width="1.6"/><circle cx="50" cy="50" r="38" pathLength="1" '
            'stroke-width="3.2"/><circle cx="50" cy="50" r="26" pathLength="1" stroke-width="1.6"/></svg>'
            f'{"".join(body)}'
            f'<div id="title" class="clip" data-start="0" data-duration="{seconds}" data-track-index="2">'
            '<div class="head" data-var-text="title"></div><div class="line"></div></div></div></body></html>')
    for k, v in var.items():  # the text also stands in the page: a renderer without bindings draws the same words
        page = page.replace(f'data-var-text="{k}"></', f'data-var-text="{k}">{html.escape(v)}</')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in [("index.html", page.encode("utf-8")), *((p, d) for p, d, _r in _fonts())]:
            z.writestr(zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0)), data)
    data = buf.getvalue()
    return Composition(data, hashlib.sha256(data).hexdigest(), var, seconds)


# ---- requests --------------------------------------------------------------------------------------------------------
def bound_s(seconds: int, increment: int) -> int:
    """Seconds that may be billed: one more than ordered (a container is rarely exact), in whole billing steps."""
    return -(-(seconds + 1) // increment) * increment


def _request(n: ClipNeed, *, kind: str, purpose: str, text: str, tenant_id: str, brand_id: str, correlation_id: str,
             run_id: str | None, increment: int, variant: int, extra: Mapping[str, Any], provider_id: str = "heygen") -> PreparedTask:
    bound = bound_s(n.seconds, increment)
    opts = {"clip_kind": kind, "purpose": purpose, "aspect_ratio": n.aspect_ratio, "seconds": n.seconds,
            "max_duration_s": bound, "media_purpose": n.role, **extra}
    # the billing step changes the bound, never the clip: it is no part of the key
    spec = hashlib.sha256(json.dumps({"t": tenant_id, "b": brand_id, "x": text, "v": variant, **({} if provider_id == "heygen" else {"p": provider_id}),
                                      "o": {k: v for k, v in opts.items() if k != "max_duration_s"}},
                                     sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return PreparedTask(task_id=n.need_id.replace(":", "-"), status="PREPARED",
                        reason=f"request prepared (bound {bound}s)", spec_sha256=spec, request=ProviderRequest(
                            idempotency_key=f"media:video:{spec[:40]}", correlation_id=correlation_id,
                            tenant_id=tenant_id, brand_id=brand_id, provider_id=provider_id, operation=Operation.VIDEO,
                            input_texts=(text,), max_output_units=bound, options=opts, run_id=run_id))


def prepare_clip(n: ClipNeed, *, increment: int, variant: int = 0, provider_id: str = "heygen", **about: Any
                 ) -> tuple[PreparedTask, Composition | None]:
    """``about``: tenant_id, brand_id, correlation_id, run_id. ``provider_id``: who makes a generated scene; a composition is HeyGen's."""
    def held(why: str) -> tuple[PreparedTask, None]:
        return PreparedTask(task_id=n.need_id.replace(":", "-"), status="HELD", reason=why), None

    if n.role == "b_roll":
        if not VIDEO_1_SECONDS[0] <= n.seconds <= VIDEO_1_SECONDS[1]:
            return held(f"CLIP_LENGTH: a generated scene runs {VIDEO_1_SECONDS[0]} to {VIDEO_1_SECONDS[1]} seconds")
        return _request(n, kind="generated", purpose="generated_clip", text=n.text.strip() + SCENE_RULES,
                        increment=increment, variant=variant, extra={}, provider_id=provider_id, **about), None
    assert n.story is not None
    if (bad := unproved(n.story)):
        return held("FIGURE_WITHOUT_EVIDENCE: " + ", ".join(bad[:6]) + " is not in the approved evidence")
    if n.language == "hi" and not _covers(n.story):
        return held("FONT_MISSING: the project's font has no Devanagari letters; use our own motion engine")
    comp = composition(n.story, aspect_ratio=n.aspect_ratio, seconds=n.seconds, accent=n.accent, look=n.look)
    return _request(n, kind="composition", purpose="motion_graphics", text=n.text, increment=increment, variant=variant,
                    extra={"project_sha256": comp.sha256, "variables": comp.variables}, **about), comp


def _covers(story: MotionStory) -> bool:
    text = story.model_dump_json(exclude={"evidence"})
    return not any("\u0900" <= c <= "\u097f" for c in text)


def heygen_speech(*, task_id: str, text: str, language: str, voice_id: str | None, avatars: Mapping[str, Any],
                  tenant_id: str, brand_id: str, correlation_id: str, run_id: str | None, variant: int = 0,
                  as_of: date | None = None) -> PreparedTask:
    """Narration with a HeyGen voice. The avatar consent records name the approved HeyGen voices of a brand; without a
    chosen voice the first approved one speaks."""
    today = as_of or date.today()
    ok: Iterable[str] = sorted({v for c in avatars.values() if brand_id in c.brands and c.expires_on >= today
                                for v in c.voice_ids})
    voice = voice_id or next(iter(ok), None)
    if voice is None or voice not in ok:
        return PreparedTask(task_id=task_id, status="HELD", reason="VOICE_CONSENT_MISSING: no recorded consent names this "
                            "HeyGen voice for the brand")
    if len(text) > SPEECH_CHARS:
        return PreparedTask(task_id=task_id, status="HELD", reason="SEGMENTED: the text is longer than one request")
    spec = hashlib.sha256(json.dumps({"t": tenant_id, "b": brand_id, "x": text, "voice": voice, "l": language,
                                      "v": variant}, sort_keys=True).encode()).hexdigest()
    return PreparedTask(task_id=task_id, status="PREPARED", reason=f"request prepared ({len(text)} characters)",
                        spec_sha256=spec, request=ProviderRequest(
                            idempotency_key=f"media:speech:{spec[:40]}", correlation_id=correlation_id,
                            tenant_id=tenant_id, brand_id=brand_id, provider_id="heygen", operation=Operation.SPEECH,
                            input_texts=(text,), max_output_units=max(1, len(text)), run_id=run_id,
                            options={"voice_id": voice, "language": language, "media_purpose": "narration"}))


__all__ = ["ClipNeed", "Composition", "MotionScene", "MotionStory", "bound_s", "composition", "heygen_speech", "numbers",
           "prepare_clip", "unproved"]
