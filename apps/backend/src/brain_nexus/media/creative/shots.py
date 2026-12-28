"""The pages of a video's shots (Mission 44, operator OP-11/OP-16, beyond RC4; sandbox, pre-T00).

``direct`` decides what is shown; here every treatment gets its page. One grid for all of them: one margin, words left
aligned, a single quiet line of fine print at the same place in every shot, the captions above it. Few words in display
sizes with tight leading; the brand's accent marks one thing per shot, its primary colour is the field for type.

A photograph always fills the frame. Words stand on it only where a brand-tinted shade keeps them readable, and the
shade fades out before the subject. What moves (the photograph, a presenter, a clip) is laid under these pages by the
editor (``edit``); the page itself only holds the still parts, in separate layers.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace

from brain_nexus.media.creative import html as H
from brain_nexus.media.creative import language as lang
from brain_nexus.media.creative import logo as LG
from brain_nexus.media.creative import objects as OB
from brain_nexus.media.creative import photo as PH
from brain_nexus.media.creative.direct import FACE, Shot
from brain_nexus.media.creative.html import PageSpec, _aspect, _box, _chart, _est_lines, _px, _t, _u
from brain_nexus.media.creative.palette import contrast, ensure_contrast, from_hls, hls, luminance, mix
from brain_nexus.media.creative.provider_media import Box, _cover

FINE = H.FINE_VIDEO_PX
FINE_LH = 1.26
ON_WORDS = 0.08  # share of the subject that the words themselves may cover
CROWDED = 0.2  # share of the subject under the words' whole box: more, and the line gets a page of its own
CLOSER = 1.42  # how much closer a detail stands than the whole photograph
FACE_LOW = 0.44  # of a tall frame: above it nothing covers a presenter's face
WHITE = "#FFFFFF"


@dataclass(frozen=True)
class Area:
    """Where a page may put things. ``low``: the upper edge of the captions (or of the fine print without them)."""
    x: float
    y: float
    w: float
    low: float
    quiet_y: float
    quiet_h: float


SLACK = 1.05  # another computer sets the same font up to a few percent wider: every line is planned with that much air
BRAND = 30.0  # px at 1080: as large as the line that names the AI voice


def set_w(s: PageSpec, text: str, px: float, weight: int = 480, track: float = 0.0) -> float:
    """The width of a line in the page's own font, with the air another text engine may need."""
    from brain_nexus.media.creative.stills import _em

    return _em(s, text, weight, track) * px * SLACK


def set_rows(s: PageSpec, text: str, px: float, w: float, weight: int = 480, track: float = 0.0) -> int:
    """How many lines ``text`` takes in ``w``, measured in the page's own font."""
    n, cur = 1, ""
    for word in text.split():
        line = f"{cur} {word}".strip()
        if cur and set_w(s, line, px, weight, track) > w:
            n, cur = n + 1, word
        else:
            cur = line
    return n


def head_rows(s: PageSpec, text: str, px: float, w: float, em: float = 0.55) -> int:
    """Lines of a headline: the careful estimate, or the measured ones when they are more."""
    return max(_est_lines(text, px, w, em=em), set_rows(s, text, px, w, 780, 0.0 if s.language == "hi" else -0.025))


def quiet_rows(s: PageSpec, text: str, w: float, px: float = FINE, weight: int = 480) -> int:
    return max(1, set_rows(s, text, px * _u(s), w, weight))


def notice_w(s: PageSpec, w: float) -> float:
    """The required notice stands in two or three lines, not in one long one that nobody reads."""
    return w if _beside_thing(s) else w * (0.74 if s.language == "hi" else 0.9)


def _beside_thing(s: PageSpec) -> bool:
    """A tall page with a drawn object: the object stands at the right, down into the platform's own area, and the fine
    print is a narrow column at its left."""
    return bool(s.thing) and s.height > s.width * 1.5


def quiet_w(s: PageSpec, w: float) -> float:
    return min(w, 540 * _u(s)) if _beside_thing(s) else w


def quiet_h(s: PageSpec, w: float) -> float:
    """Height of the fine print of one shot."""
    w = quiet_w(s, w)
    u, lh, px = _u(s), 1.5 if s.language == "hi" else FINE_LH, H.notice_px(s)
    first = "  ".join(x for x in (s.badge, s.counter) if x)
    beside, sign = _brand_beside(s, w), _brand_room(s)[1] / u
    rows = quiet_rows(s, first, w, weight=680) * FINE if first else 0.0
    rows += quiet_rows(s, s.quiet_note, w) * FINE if s.quiet_note else 0
    rows += 0 if not _signs(s) else max(0.0, sign / lh - FINE) if beside and first else sign / lh
    return (rows + (quiet_rows(s, s.disclaimer, notice_w(s, w), px) * px if s.disclaimer else 0)) * lh * u


def _signs(s: PageSpec) -> bool:
    return bool(s.brand_name or s.logos) and not s.brand_card


def _brand_room(s: PageSpec) -> tuple[float, float]:
    """The place of the logo, or of the written name, in the fine print."""
    u = _u(s)
    if s.logos:
        return LG.room(s.logos, BRAND * u, s.width * 0.3)
    wide = set_w(s, s.brand_name, BRAND * u, 720)
    if _beside_thing(s):  # a long name breaks in the narrow column beside the object instead of running into it
        room = quiet_w(s, float(s.width)) - 21 * u
        return min(wide, room) + 21 * u, set_rows(s, s.brand_name, BRAND * u, room, 720) * BRAND * 1.2 * u
    return wide + 21 * u, BRAND * 1.2 * u


def _logo(s: PageSpec, ink: str, px: float, most: float) -> str:
    """The logo in the version that reads on every field the piece can show here, so that it stays the same from shot to shot."""
    k = 0 if contrast(ink, "#000000") >= contrast(ink, "#FFFFFF") else 1  # a light ink stands on the dark fields
    lit = [s, replace(s, sense="danger")]
    return LG.mark(s.logos, s.brand_name, px, tuple({_colours(q, t)[0] for q in lit for t in (k, k + 2)}), most)[0]


def _brand_beside(s: PageSpec, w: float) -> bool:
    """The brand's name has room in the first row of the fine print; a longer one gets a row of its own above it."""
    u = _u(s)
    first = "  ".join(x for x in (s.badge, s.counter) if x)
    return set_w(s, first, FINE * u, 680) + _brand_room(s)[0] + (18 + 24) * u <= w


def _dark(s: PageSpec) -> str:
    return mix(s.palette.primary, "#05080C", 0.78)


def _light(s: PageSpec) -> str:
    return mix(s.palette.primary, "#FFFFFF", 0.95)


def _ink_on(s: PageSpec, ground: str) -> str:
    return WHITE if luminance(ground) < 0.3 else mix(s.palette.primary, "#05080C", 0.72)


def _ground_for(s: PageSpec, tones: tuple[str, ...]) -> str:
    """The colour of the shade under words on a photograph: the brand's deep colour with white words, or, on a bright
    photograph, which a dark shade would turn grey, a light one with dark words."""
    dark, light = _dark(s), _light(s)
    k = _strength(tones, dark)
    return light if k > 0.5 and _strength(tones, light, _ink_on(s, light)) < k - 0.15 else dark


def _strength(tones: tuple[str, ...], ground: str, ink: str = WHITE) -> float:
    a = 0.3
    while a < 0.92 and min(contrast(ink, mix(t, ground, a)) for t in tones) < PH.ON_PICTURE_MIN:
        a += 0.03
    return round(min(a, 0.92), 2)


def _rgb(c: str, a: float) -> str:
    return f"rgba({int(c[1:3], 16)},{int(c[3:5], 16)},{int(c[5:7], 16)},{a:.3f})"


def _shade(s: PageSpec, y: float, strength: float, *, fade: float, el: str = "shade", ground: str = "") -> str:
    """From the lower edge up to ``y`` at full strength, then an eased way out over ``fade``."""
    top = max(0.0, y - fade)
    h = s.height - top
    d, k = ground or _dark(s), (y - top) / h * 100
    stops = [(0, 0.0), (k * 0.35, 0.22), (k * 0.7, 0.68), (k, 1.0), (100, 1.0)]
    css = ",".join(f"{_rgb(d, strength * v)} {p:.1f}%" for p, v in stops)
    return (f'<div class="scrim" data-layer="surface" data-el="{el}" style="{_box(0, top, s.width, h)}'
            f'background:linear-gradient(to bottom,{css})"></div>')


def _shade_top(s: PageSpec, y: float, strength: float, *, fade: float, ground: str = "") -> str:
    """The same from the upper edge down to ``y``."""
    h = min(float(s.height), y + fade)
    d, k = ground or _dark(s), y / h * 100
    css = ",".join(f"{_rgb(d, strength * v)} {p:.1f}%" for p, v in (
        (0, 1.0), (k, 1.0), (k + (100 - k) * 0.3, 0.68), (k + (100 - k) * 0.65, 0.22), (100, 0.0)))
    return (f'<div class="scrim" data-layer="surface" data-el="shade" style="{_box(0, 0, s.width, h)}'
            f'background:linear-gradient(to bottom,{css})"></div>')


def _side_shade(s: PageSpec, x: float, strength: float, *, fade: float, right: bool = False, ground: str = "") -> str:
    w = min(float(s.width), x + fade)
    d, k = ground or _dark(s), x / w * 100
    css = ",".join(f"{_rgb(d, strength * v)} {p:.1f}%" for p, v in (
        (0, 1.0), (k, 1.0), (k + (100 - k) * 0.35, 0.68), (k + (100 - k) * 0.68, 0.22), (100, 0.0)))
    return (f'<div class="scrim" data-layer="surface" data-el="shade" style="{_box(s.width - w if right else 0, 0, w, s.height)}'
            f'background:linear-gradient(to {"left" if right else "right"},{css})"></div>')


# ---- type ---------------------------------------------------------------------------------------------------------
def marked(text: str, highlight: str = "") -> str:
    """The one thing of a line that is stressed: the given words, else its figure, else its weightiest word."""
    if highlight and highlight in text:
        return highlight
    m = re.search(r"[₹$€]?\d[\d,.]*\s?(?:%|lakh|crore|years?|months?)?", text)
    if m and m.group().strip():
        return m.group().strip(" .,")
    words = [w.strip(".,?!:;\"'") for w in text.split()]
    long = [w for w in words if len(w) >= 7]
    return max(long, key=len) if long and len(words) > 2 and lang.devanagari_share(text) < 0.3 else ""


def _lead(s: PageSpec, tight: float) -> float:
    return max(tight, 1.28) if s.language == "hi" else tight


def _largest(s: PageSpec, text: str, w: float, h: float, *, most: float, least: float, lines: int, tight: float = 1.0,
             em: float = 0.55) -> float:
    """The largest size at which the line fits the box in at most ``lines`` lines."""
    u, px, least = _u(s), max(least * s.type_k, most * s.type_k), least * s.type_k
    longest = max((H._vis(x) for x in text.split()), default=1)
    widest = max((set_w(s, x, 1.0, 800, 0.0 if s.language == "hi" else -0.025) for x in text.split()), default=0.0)  # a word is never broken
    while px > least and (head_rows(s, text, px * u, w, em) > lines or longest * px * u * 0.6 > w or widest * px * u > w
                          or head_rows(s, text, px * u, w, em) * px * u * _lead(s, tight) > h):
        px -= 4
    return px


def _display(s: PageSpec, el: str, text: str, px: float, *, lines: int, highlight: str = "", steps: int = 0,
             tight: float = 1.0) -> str:
    """Display type. ``steps`` > 0: it appears in that many groups of words, one after another."""
    from html import escape

    hot = marked(text, highlight)
    track = "0" if s.language == "hi" else "-0.025em"
    st = f"font-size:{_px(px * _u(s))};line-height:{_lead(s, tight)};letter-spacing:{track};font-weight:780;text-wrap:balance"
    inner = H._headline_html(text, hot)
    if steps > 1 and len(text.split()) > 3:
        words, spans = text.split(), []
        a = text.find(hot) if hot else -1
        at, n = 0, len(words)
        for k in range(steps):
            part = []
            for w in words[n * k // steps:n * (k + 1) // steps]:
                at = text.index(w, at)
                part.append(f"<mark>{escape(w)}</mark>" if a >= 0 and a <= at < a + len(hot) else escape(w))
                at += len(w)
            spans.append(f'<span data-layer="typography" data-step="{k + 1}">{" ".join(part)}</span>')
        inner = " ".join(spans)
    return _t(el, "display", text, max_lines=lines, inner=inner, style=st)


def _small(s: PageSpec, el: str, text: str, px: float, *, lines: int = 2, weight: int = 560, style: str = "") -> str:
    return _t(el, "body", text, max_lines=lines, style=f"font-size:{_px(px * _u(s))};line-height:{_lead(s, 1.22)};"
              f"font-weight:{weight};{style}")


def _tag(s: PageSpec, el: str, text: str, px: float = 38) -> str:
    """A short label on the accent colour."""
    return (f'<div class="shtag" data-layer="surface" data-el="{el}_box" style="padding:{_px(10 * _u(s))} {_px(22 * _u(s))}">'
            f'{_t(el, "label", text, max_lines=1, fit=False, style=f"font-size:{_px(px * _u(s))};line-height:1.15;font-weight:720;color:var(--on-accent)")}</div>')


def _col(x: float, y: float, w: float, h: float, inner: str, *, just: str, gap: float, el: str = "text") -> str:
    return (f'<div class="col" data-fit-box="{el}" style="{_box(x, y, w, h)}justify-content:{just};align-items:flex-start;'
            f'gap:{_px(gap)}">{inner}</div>')


def quiet(s: PageSpec, a: Area, ink: str) -> str:
    """The one line of fine print: what is AI-generated and the required notice, always at the same place."""
    st = f"font-size:{_px(FINE * _u(s))};line-height:{FINE_LH if s.language != 'hi' else 1.5};color:{ink}"
    def line(el: str, text: str, css: str = "") -> str:
        return f'<div data-layer="furniture" data-el="{el}" data-text="1" style="{css}">{H.E(text)}</div>' if text else ""
    first = line("badge", s.badge, "font-weight:680") + line("counter", s.counter)
    mark = _brand(s, ink) if _signs(s) else ""  # in one flow with the notice, so that the two can never meet
    w = quiet_w(s, a.w)
    if mark and _brand_beside(s, w):
        first, mark = first + mark, ""
    return (f'<div class="shquiet" data-layer="furniture" style="{_box(a.x, a.quiet_y, w, a.quiet_h)}{st}">'
            + (f'<div class="shrow">{mark}</div>' if mark else "")
            + (f'<div class="shrow" style="gap:{_px(18 * _u(s))}">{first}</div>' if first else "")
            + line("disclaimer", s.disclaimer, f"font-size:{_px(H.notice_px(s) * _u(s))};max-width:{_px(notice_w(s, w))}")
            + line("source", s.quiet_note) + "</div>")


def _brand(s: PageSpec, ink: str) -> str:
    """The brand's logo or its own name, small, at the same place on every page: at the right end of the first row of the fine print."""
    u = _u(s)
    side = "" if _beside_thing(s) else "margin-left:auto;"
    if s.logos:
        return f'<div data-layer="furniture" style="{side}">{_logo(s, ink, BRAND * u, s.width * 0.3)}</div>'
    return (f'<div data-layer="furniture" style="{side}display:flex;align-items:center;gap:{_px(12 * u)}">'
            f'<span style="width:{_px(9 * u)};height:{_px(30 * u)};background:var(--accent);border-radius:{_px(3 * u)}"></span>'
            + _t("brand", "small", s.brand_name, layer="furniture", fit=False, max_lines=3 if _beside_thing(s) else 1,
                 style=f"font-size:{_px(BRAND * u)};font-weight:720;letter-spacing:0;line-height:1.2" + ("" if _beside_thing(s) else ";white-space:nowrap")) + "</div>")


# ---- photographs --------------------------------------------------------------------------------------------------
def framing(s: PageSpec, look: int, *, at: tuple[float, float], text: Box | None = None) -> Box:
    """The part of the photograph a shot shows. ``look`` 0: the whole subject with its room; more: closer, from
    another side each time."""
    im = s.image
    if look == 0:
        return im.crop(s.width, s.height, at=at, text=text, variant=s.variant).box
    ratio = (s.width / s.height) / (im.width / im.height)
    w, h = (1.0, 1.0 / ratio) if ratio >= 1 else (ratio, 1.0)
    k = CLOSER * (1.0, 0.85, 1.18, 0.92)[(look - 1) % 4]
    w, h = w / k, h / k
    fx, fy, fw, fh = im.focus
    dx, dy = ((-0.16, 0.06), (0.2, -0.1), (0.1, 0.16), (-0.2, -0.12), (0.0, 0.2), (0.18, 0.08))[(look - 1 + s.variant) % 6]
    x = min(1 - w, max(0.0, fx + fw / 2 + dx * w - w / 2))
    y = min(1 - h, max(0.0, fy + fh / 2 + dy * h - h * 0.44))
    return round(x, 5), round(y, 5), round(w, 5), round(h, 5)


def _clear(s: PageSpec, look: int, *places: tuple[tuple[float, float], Box, Box], crowded: float = CROWDED,
           on_words: float = ON_WORDS) -> int | None:
    """Which of the places (where the subject goes, the whole field of the words, the words themselves) leaves the
    photograph's subject free; None: none does. The order asks for room below (beside) it; a real photograph may still
    have its subject somewhere else, or fill the frame with it."""
    if look:
        return 0
    fit = []
    for i, (at, text, words) in enumerate(places):
        v = s.image.crop(s.width, s.height, at=at, text=text, variant=s.variant)
        x, y, w, h = v.box
        on = _cover(s.image.focus, (x + words[0] * w, y + words[1] * h, words[2] * w, words[3] * h))
        if v.under <= crowded and on <= on_words:
            fit.append((v.under > 0.08, v.under if v.under > 0.08 else 0.0, i))
    return min(fit)[2] if fit else None


def _photo(s: PageSpec, look: int, *, at: tuple[float, float], text: Box | None = None) -> tuple[str, Box]:
    crop = framing(s, look, at=at, text=text)
    # a close framing cuts its subject on purpose: only the whole one is measured for it
    return PH.place(s, 0, 0, s.width, s.height, crop=crop, el="artwork" if look == 0 else "closeup")


def _under(s: PageSpec, crop: Box, y0: float, y1: float, x1: float | None = None, x0: float = 0.0) -> tuple[str, ...]:
    return s.image.region_tones(crop, (x0 / s.width, y0 / s.height, ((x1 or s.width) - x0) / s.width, (y1 - y0) / s.height))


SMALLER = 0.76  # words that have no free place get one size smaller before they leave the photograph
GREY = ("#101010", "#8A8A8A", "#E8E8E8")  # what a clip shows when nobody has looked at it


def _apart(s: PageSpec, a: Area, sh: Shot) -> str:
    """A line that finds no quiet place on its photograph: alone on the light field (what stands next to it is dark), or,
    where that would be one more page of type in a row, next to the photograph."""
    if not sh.beside:
        return type_(s, a, replace(sh, tone=1))  # in a piece with one light: its other field
    assert s.image is not None
    u, W, H_ = _u(s), float(s.width), float(s.height)
    wide = _aspect(s) == "16:9"
    left = W * 0.54 - 60 * u - a.x
    more = max(0.0, quiet_h(s, left) - a.quiet_h) if wide else 0.0  # beside the photograph the fine print takes another line
    own = wide and (more <= 1 or a.low >= a.quiet_y - 40 * u)  # there is no caption above it: the photograph fills the height
    if own:
        a = replace(a, w=left, quiet_y=a.quiet_y - more, quiet_h=a.quiet_h + more, low=min(a.low, a.quiet_y - more - 22 * u))
    bx = (W * 0.54, 0.0, W * 0.46, H_ if own else a.quiet_y - 18 * u) if wide else (0.0, 0.0, W, H_ * H_FRAMED)
    crop = s.image.crop(bx[2], bx[3], at=(0.5, 0.5), variant=s.variant + sh.look).box
    art, _c = PH.place(s, *bx, crop=crop, el="artwork" if sh.look == 0 else "closeup")
    colour, ink = _colours(s, _field_no(s, 1))
    x, y = a.x, a.y + 20 * u if wide else bx[3] + 34 * u
    w, h = (left if wide else a.w), a.low - 24 * u - y
    tag = lang.label(s.language, sh.kind) if sh.kind == "fact" else ""
    px = _largest(s, sh.head, w, h * 0.9 - (90 * u if tag else 0), most=124 if wide else 118, least=62, lines=6 if wide else 5, tight=0.98)
    words = _col(x, y, w, h, (_tag(s, "fact_label", tag) if tag else "") + _display(
        s, "fact" if tag else "headline", sh.head, px, lines=6 if wide else 5, highlight=sh.highlight, tight=0.98), just="center", gap=26 * u)
    return _field(s, colour, ink, art + words + quiet(s, a, ink))


def picture(s: PageSpec, a: Area, sh: Shot, *, tag: str = "", size: float = 1.0) -> str:
    """A photograph (or a moving clip) over the whole frame, with or without its line."""
    u, W, H_ = _u(s), float(s.width), float(s.height)
    wide = _aspect(s) == "16:9"
    head = sh.head
    if s.words_off and head and s.image is not None and sh.kind != "clip":  # a repair: the line and the picture part
        return _apart(s, a, sh)
    tight = 0.98
    clip = sh.kind == "clip" or s.image is None
    tw = min(a.w, W * 0.5) if wide else a.w
    room = (a.low - a.y) * (0.8 if wide else 0.4)
    n = 5 if wide else 4
    px = _largest(s, head, tw, room - (90 * u if tag else 0), most=132 if not wide else 120, least=64, lines=n, tight=tight) * size if head else 0
    need = (head_rows(s, head, px * u, tw) * px * u * _lead(s, tight) * 1.04 + (90 * u if tag else 0)) if head else 0
    y = a.low - 34 * u - need
    other = False  # words to the right, or above, where the photograph is free
    x = a.x
    if clip:
        art, tones = "", s.under_tones or GREY
        foot = tones
        if s.words_up and head and not wide:
            other, y = True, a.y + 24 * u
    elif wide and head:
        ty = (a.y + ((a.low - a.y) - need) * 0.5) / H_
        places = (((0.74, 0.5), (0.0, 0.0, 0.54, 1.0), (a.x / W, ty, tw / W, need / H_)),
                  ((0.26, 0.5), (0.46, 0.0, 0.54, 1.0), ((a.x + a.w - tw) / W, ty, tw / W, need / H_)))
        got = _clear(s, sh.look, *places)
        if got is None and size == 1.0 and px * SMALLER >= 58:
            return picture(s, a, sh, tag=tag, size=SMALLER)
        if got is None:
            return _apart(s, a, sh)
        other = bool(got)
        x = a.x + a.w - tw if other else a.x
        art, crop = _photo(s, sh.look, at=places[other][0], text=places[other][1])
        tones = _under(s, crop, a.y, a.low, W if other else W * 0.52, W * 0.48 if other else 0.0)
        foot = _under(s, crop, a.low, H_)
    elif head:
        top = a.y + 24 * u
        places = (((0.5, max(0.26, (y / H_) * 0.56)), (0.0, y / H_, 1.0, 1 - y / H_), (a.x / W, y / H_, tw / W, need / H_)),
                  ((0.5, 0.66), (0.0, 0.0, 1.0, (top + need) / H_), (a.x / W, top / H_, tw / W, need / H_)))
        got = _clear(s, sh.look, *places)
        if got is None and size == 1.0 and px * SMALLER >= 58:
            return picture(s, a, sh, tag=tag, size=SMALLER)
        if got is None:
            return _apart(s, a, sh)
        other = bool(got)
        art, crop = _photo(s, sh.look, at=places[other][0], text=places[other][1])
        if other:
            y = top
        tones = _under(s, crop, 0, y + need) if other else _under(s, crop, min(y, a.low - 10 * u), H_)
        foot = _under(s, crop, a.low, H_) if other else ()
    else:
        art, crop = _photo(s, sh.look, at=(0.5, 0.42))
        tones, foot = _under(s, crop, a.low - 10 * u, H_), ()
    g = _ground_for(s, (*tones, *foot))
    ink = _ink_on(s, g)
    k = _strength((*tones, *foot), g, ink)
    if wide and head:
        shade = _side_shade(s, a.x + tw, k, fade=W * 0.24, right=other, ground=g) + _shade(
            s, a.low, _strength(foot, g, ink), fade=130 * u, el="shade_foot", ground=g)
        y = a.y + ((a.low - a.y) - need) * 0.5
    elif other:
        shade = _shade_top(s, y + need, _strength(tones, g, ink), fade=300 * u, ground=g) + _shade(
            s, a.low, _strength(foot, g, ink), fade=170 * u, el="shade_foot", ground=g)
    else:
        shade = _shade(s, (y - 24 * u) if head else a.low, k, fade=(330 if head else 200) * u, ground=g)
    words = ""
    if head:
        words = _col(x, y - 20 * u, tw, need + 34 * u, (_tag(s, "fact_label", tag) if tag else "") + _display(
            s, "fact" if tag else "headline", head, px, lines=n, highlight=sh.highlight, tight=tight),
            just="center" if wide else "flex-start" if other else "flex-end", gap=24 * u)
    if ink != WHITE:
        return art + shade + _on_light(s, words, g, ink) + quiet(s, a, ink)
    return art + shade + _on_dark(s, words, tones, k) + quiet(s, a, WHITE)


def _on_light(s: PageSpec, inner: str, ground: str, ink: str) -> str:
    hot = ensure_contrast(s.palette.accent, mix(ground, "#000000", 0.12), 3.9)[0]
    on = "#0B0F14" if luminance(hot) > 0.2 else WHITE
    return f'<div style="--ink:{ink};--display:{ink};--ink-muted:{ink};--accent:{hot};--on-accent:{on}">{inner}</div>'


def _on_dark(s: PageSpec, inner: str, tones: tuple[str, ...] = (), strength: float = 1.0) -> str:
    """White words with one in the accent colour, which is made as light as the lightest ground under it needs."""
    dark = _dark(s)
    ground = max((mix(t, dark, strength) for t in tones), key=luminance, default=dark)
    hot = ensure_contrast(ensure_contrast(mix(s.palette.accent, "#FFFFFF", 0.12), dark, 5.0)[0], ground, 3.4)[0]
    return f'<div style="--ink:{WHITE};--display:{WHITE};--ink-muted:#D9E0E7;--accent:{hot};--on-accent:#0B0F14">{inner}</div>'


def presenter(s: PageSpec, a: Area, sh: Shot) -> str:
    """Words under the presenter's face; the clip itself is laid under the page. A clip filmed wider than tall stands in
    the upper part (``presenter_framed``), its words on the brand colour below."""
    u = _u(s)
    wide = _aspect(s) == "16:9"
    dark = _dark(s)
    tones = s.under_tones or GREY
    ground = ""
    share = s.share or H_FRAMED
    if s.presenter_framed:  # the clip fills the upper part, the brand's deep colour carries the words
        ground = _backing(s, 0) + (_melt(s, s.height * share) if s.environ is not None else "")
    if sh.graphic and not wide:  # beside what they explain: the presenter above, the diagram below
        top = s.height * share + (8 * u if s.presenter_framed else 0)
        top = min(top, a.low - 14 * u - DIAGRAM_LOW * u)  # beside a clip filmed tall the fine print and the captions leave less
        under = "" if s.presenter_framed else _shade(s, top + 60 * u, 0.94, fade=300 * u)
        return ground + under + quiet(s, a, WHITE) + f'<div class="push">{_chart(s, a.x - 12 * u, top, a.w + 24 * u, a.low - 14 * u - top)}</div>'
    if sh.graphic:
        x = s.width * 0.5
        return ground + _side_shade(s, s.width - x, 0.92, fade=s.width * 0.14, right=True) + quiet(s, a, WHITE) + _chart(
            s, x, a.y + 20 * u, a.x + a.w - x, a.low - a.y - 40 * u)
    if not sh.head:
        return ground + ("" if ground else _shade(s, a.low, _strength(tones, dark), fade=260 * u)) + quiet(s, a, WHITE)
    tw = min(a.w, s.width * 0.42) if wide else a.w
    top = s.height * (share if s.presenter_framed else min(0.62, s.face_low or FACE_LOW)) + 30 * u  # from the chin that was measured
    room = (a.low - a.y) * 0.8 if wide else a.low - 26 * u - top
    px = _largest(s, sh.head, tw, room, most=(124 if s.share else 112) if s.presenter_framed else 96, least=52, lines=4, tight=1.0)
    need = head_rows(s, sh.head, px * u, tw) * px * u * _lead(s, 1.0) * 1.04
    y = a.y + (a.low - a.y - need) / 2 if wide else a.low - 26 * u - need if not s.presenter_framed else top
    words = _col(a.x, y - 10 * u, tw, max(need, room if s.presenter_framed else 0) + 16 * u, _display(
        s, "headline", sh.head, px, lines=4, highlight=sh.highlight), just="center" if wide or s.presenter_framed else "flex-end", gap=20 * u)
    shade = "" if s.presenter_framed else _side_shade(s, a.x + tw, _strength(tones, dark), fade=s.width * 0.24) if wide else \
        _shade(s, y + 30 * u, _strength(tones, dark), fade=380 * u)
    return ground + shade + _on_dark(s, words) + quiet(s, a, WHITE)


def motion(s: PageSpec, a: Area) -> str:
    """A finished motion-graphics clip brings its own words: here only the line of fine print."""
    if s.whole:
        return _shade(s, a.low, _strength(s.under_tones or GREY, _dark(s)), fade=200 * _u(s)) + quiet(s, a, WHITE)
    colour, ink = _colours(s, _field_no(s, 0))
    return _field(s, colour, ink, quiet(s, a, ink), "")


DIAGRAM_LOW = 340  # px at 1080: the least height a diagram gets beside a presenter
H_FRAMED = 0.46  # the share of a tall frame a wide clip fills


# ---- on the brand's colours ---------------------------------------------------------------------------------------
def _field(s: PageSpec, colour: str, ink: str, inner: str, extra: str = "", *, tone: int | None = None, stand: OB.Place | None = None) -> str:
    hot = ensure_contrast(s.palette.accent if luminance(colour) > 0.3 else mix(s.palette.accent, "#FFFFFF", 0.12), colour, 4.0)[0]
    on = "#0B0F14" if luminance(hot) > 0.2 else WHITE
    back = _backing(s, tone, stand) if tone is not None and s.environ is not None else (
        f'<div data-layer="background" data-el="field" style="position:absolute;inset:0;background:{colour}"></div>')
    return (f'{back}{extra}'
            f'<div style="--ink:{ink};--display:{ink};--ink-muted:{ink};--accent:{hot};--on-accent:{on}">{inner}</div>')


def stand(s: PageSpec, a: Area, *, under: bool = False, near: bool | None = None) -> OB.Place | None:
    """Where the scene's object stands: large in the lower right of a tall page, from under the words down to where the
    platform puts its own buttons; at the right of a wide one. ``under``: below a diagram or a list, so smaller.
    ``near``: from closer."""
    if not s.thing or s.environ is None:
        return None
    u, W, H_ = _u(s), float(s.width), float(s.height)
    near = (s.near if near is None else near) and not under
    if _beside_thing(s):
        spoken = a.quiet_y - a.low > 90 * u  # captions stand there: the object begins below them
        top = a.quiet_y - 10 * u if spoken else a.low + 6 * u if under else H_ * 0.575
        return OB.fit(s.thing, a.x + quiet_w(s, a.w) + 14 * u, W - 18 * u, top, H_ * 0.93, page_h=H_, near=near)
    if under:
        return None
    if _aspect(s) == "16:9":
        # from closer it reaches down to the fine print, never under it: the brand's name stands at the right end of that line
        return OB.fit(s.thing, W * 0.6, W - 40 * u, a.y, a.low, page_h=a.quiet_y + 10 * u if _signs(s) else H_, near=near)
    top = a.low - 20 * u - min(H_ * 0.34, (a.low - a.y) * 0.45)  # the words keep more than half of the height
    return OB.fit(s.thing, W * 0.42, W - 30 * u, top, a.low - 20 * u, page_h=a.low, near=False)


def _above(s: PageSpec, a: Area, at: OB.Place | None) -> Area:
    """The room of the words of a page whose object stands at ``at``."""
    if at is None or _aspect(s) == "16:9":
        return a
    return replace(a, low=min(a.low, at.top - 14 * _u(s)))


def _beside(s: PageSpec, a: Area, at: OB.Place | None, share: float) -> float:
    """The width of the words on a wide page: with an object at the right they keep to the left half."""
    if _aspect(s) != "16:9":
        return a.w
    return a.w * (min(share, 0.54) if at is not None else share)


def _backing(s: PageSpec, tone: int, at: OB.Place | None = None) -> str:
    """What stands behind words and diagrams: the category's drawn environment, else the plain brand colour; in it the
    object of the scene."""
    colour = _colours(s, tone)[0]
    drawn = s.environ(s.width, s.height, tone % 2 == 0, tone) if s.environ is not None else ""
    top = 0.94 if tone % 2 == 0 else 0.84  # a light place stays visible under its tint
    if at is not None:
        top -= 0.14  # the object carries the page, the place may show more of itself
    wash = (f'<div style="position:absolute;inset:0;background:linear-gradient(160deg,{_rgb(colour, top)} 0%,{_rgb(colour, top - 0.14)} 55%,'
            f'{_rgb(colour, top - 0.34)} 100%)"></div>') if drawn and tone % 4 >= 2 else ""
    return (f'<div data-layer="background" data-el="field" style="position:absolute;inset:0;overflow:hidden;background:{colour}">'
            f'{drawn}{wash}{_object(s, colour, at)}</div>')


def _object(s: PageSpec, colour: str, at: OB.Place | None) -> str:
    if at is None:
        return ""
    clear = ""
    if _beside_thing(s) and s.area is not None:  # behind the fine print the field stays quiet
        a = s.area
        w, h = a.x + quiet_w(s, a.w), a.quiet_h
        clear = (f'<div style="{_box(-w * 0.7, a.quiet_y - h, w * 2.2, h * 3)}position:absolute;background:radial-gradient(closest-side,'
                 f'{_rgb(colour, 0.7)} 0%,{_rgb(colour, 0.5)} 55%,{_rgb(colour, 0)} 100%)"></div>')
    return clear + OB.svg(s.thing, s.palette, s.width, s.height, at, field=colour)


def _melt(s: PageSpec, y: float) -> str:
    """The lower edge of a framed clip runs out into the environment instead of ending in a hard line."""
    u, d = _u(s), _colours(s, 0)[0]
    h = 150 * u
    return (f'<div class="scrim" data-layer="surface" data-el="shade" style="{_box(0, y - h, s.width, h + 2 * u)}background:linear-gradient('
            f'to bottom,{_rgb(d, 0)} 0%,{_rgb(d, 0.55)} 55%,{_rgb(d, 1)} 100%)"></div>'
            f'<div data-layer="surface" data-el="edge" style="{_box(0, y - 3 * u, s.width * 0.42, 6 * u)}position:absolute;'
            f'background:linear-gradient(to right,{s.palette.accent},{_rgb(_hex6(s.palette.accent), 0)})"></div>')


def _hex6(c: str) -> str:
    return c if re.fullmatch(r"#[0-9A-Fa-f]{6}", c) else "#FFFFFF"


def diagram(s: PageSpec, a: Area, sh: Shot) -> str:
    """An animated diagram as the picture: the whole of it with the line of the scene above, or, closer, alone and larger."""
    u = _u(s)
    wide = _aspect(s) == "16:9"
    tone = diagram_tone(s.mood, sh)
    colour, ink = _colours(s, tone)
    words, y = "", a.y + 16 * u
    if sh.head and not wide:
        px = _largest(s, sh.head, a.w, (a.low - a.y) * 0.25, most=118, least=64, lines=3, tight=0.98)
        need = head_rows(s, sh.head, px * u, a.w) * px * u * _lead(s, 0.98) * 1.05
        bar = f'<div data-layer="surface" data-el="bar" style="width:{_px(120 * u)};height:{_px(12 * u)};background:var(--accent)"></div>'
        words = _col(a.x, y, a.w, need + 44 * u, bar + _display(s, "headline", sh.head, px, lines=4, highlight=sh.highlight, tight=0.98),
                     just="flex-start", gap=24 * u)
        y += need + 74 * u
    x, w = a.x - 12 * u, a.w + 24 * u
    if wide and sh.head:
        tw = a.w * 0.34
        px = _largest(s, sh.head, tw, (a.low - a.y) * 0.7, most=104, least=56, lines=5, tight=0.98)
        words = _col(a.x, a.y, tw, a.low - a.y, _display(s, "headline", sh.head, px, lines=6, highlight=sh.highlight, tight=0.98), just="center", gap=0)
        x, w, y = a.x + tw + 50 * u, a.w - tw - 50 * u, a.y + 20 * u
    chart = _chart(s, x, y, w, a.low - 18 * u - y)
    return _field(s, colour, ink, words + quiet(s, a, ink), tone=tone, stand=stand(s, a, under=True)) + f'<div class="push">{chart}</div>'


def _field_no(s: PageSpec, n: int) -> int:
    """The tone of a piece's field ``n`` (0 or 1). A piece plays in one light: its second field is the same place, a
    little brighter, never the opposite."""
    return n if not s.mood else (0 if s.mood == "dark" else 1) + 2 * (n % 2)


def diagram_tone(mood: str, sh: Shot) -> int:
    return sh.tone if not mood else (0 if mood == "dark" else 1) + 2 * ((sh.tone // 2) % 2)


def _colours(s: PageSpec, tone: int) -> tuple[str, str]:
    """(field, ink): the brand's primary colour, or its light counterpart, in turn."""
    if s.sense == "danger" and s.environ is not None and s.mood:  # a warning is lit in red, in both lights
        if tone % 2 == 0:
            return mix(s.palette.primary, "#2A0810" if tone % 4 == 0 else "#5E121E", 0.86), WHITE
        return mix("#FBFAF7", "#D8402F", 0.07 if tone % 4 == 1 else 0.26), mix(s.palette.primary, "#05080C", 0.66)
    if s.mood and tone % 4 == 3:  # inside one light the closer view keeps nearer to the wide one: a clear tint of the brand, never a grey, and
        # deep enough that the viewer sees a new picture (``watch``)
        h, _l, c = hls(s.palette.primary)
        if c < 0.22:  # a brand of ink and grey: its accent gives the warmth
            h, _l, c = hls(s.palette.accent)
        return from_hls(h, 0.80, min(0.7, max(0.42, c)) if c > 0.08 else c), mix(s.palette.primary, "#05080C", 0.66)
    if tone % 4 == 2:  # the closer view of a dark scene: the same place, lit in the brand's own colour
        return ensure_contrast(mix(s.palette.primary, "#05080C", 0.06), WHITE, 6.0)[0], WHITE
    if tone % 4 == 3:  # the closer view of a light one
        return mix(s.palette.primary, "#FBFAF7", 0.62), mix(s.palette.primary, "#05080C", 0.66)
    if tone % 2 == 0:
        deep = mix(s.palette.primary, "#05080C", 0.38 if s.mood else 0.28)  # the wide view of a dark piece leaves room for a lit closer one
        return ensure_contrast(deep, WHITE, 7.0)[0], WHITE
    return mix(s.palette.primary, "#FBFAF7", 0.93), mix(s.palette.primary, "#05080C", 0.6)


def _sweep(s: PageSpec, ink: str, n: int) -> str:
    """One large quiet shape of the brand behind the type, so that a field is no blank page."""
    r = s.width * (0.92 if s.height > s.width else 0.5)
    cx, cy = (s.width * (0.98 if n % 2 == 0 else 0.1), s.height * (0.2 if n % 3 else 0.3))
    return (f'<div data-layer="background" style="{_box(cx - r / 2, cy - r / 2, r, r)}position:absolute;border-radius:50%;'
            f'border:{_px(r * 0.17)} solid {ink};opacity:0.07"></div>')


def _signed(s: PageSpec, ink: str) -> str:
    """The brand signs the last page."""
    u = _u(s)
    if s.logos:
        return f'<div data-layer="surface" style="margin-top:{_px(24 * u)}">{_logo(s, ink, 78 * u, s.width * 0.5)}</div>'
    return (f'<div data-layer="surface" style="display:flex;align-items:center;gap:{_px(20 * u)};margin-top:{_px(24 * u)}">'
            f'<span style="width:{_px(14 * u)};height:{_px(56 * u)};background:var(--accent);border-radius:{_px(4 * u)}"></span>'
            + _t("brand", "small", s.brand_name, layer="furniture", max_lines=2,
                 style=f"color:{ink};font-size:{_px(54 * u)};font-weight:740;letter-spacing:-0.01em;line-height:1.1") + "</div>")


LONG_LINE_S = 2.8  # a page with three words or fewer that is shown for longer than this moves twice
UNDERLINED = ("type", "myth", "item")  # pages whose line is underlined once it has been read


def _stroke(s: PageSpec, steps: int) -> str:
    """The stroke under a finished line: the page's last part. A line of three words that is shown for long gets it in
    two parts, so that the page never waits."""
    u = _u(s)
    one = (f'<div data-layer="surface" data-el="stroke" data-step="{steps + 1}" style="width:{_px(260 * u)};height:{_px(14 * u)};'
           f'background:var(--accent)"></div>')
    if steps or s.shot is None or s.shot.seconds <= LONG_LINE_S:
        return one
    return (f'<div style="display:flex;gap:{_px(14 * u)}">{one}<div data-layer="surface" data-el="stroke_2" data-step="2" style="width:{_px(120 * u)};'
            f'height:{_px(14 * u)};background:var(--accent)"></div></div>')


def type_steps(line: str) -> int:
    """A line arrives in groups of about two words, so that something happens for as long as it is spoken."""
    return max(3, min(6, round(len(line.split()) / 2)))


def note(s: PageSpec, a: Area, sh: Shot) -> str:
    """What a numbered point means: its number and name stay small on top, the explanation stands large under them."""
    u = _u(s)
    tone = _field_no(s, sh.tone)
    colour, ink = _colours(s, tone)
    wide = _aspect(s) == "16:9"
    at, whole = stand(s, a), a
    a, tw = _above(s, a, at), _beside(s, a, at, 0.8)
    d, gap = 108 * u, 28 * u
    size = min(56.0, max(40.0, 56 * (tw - d - gap) / max(1.0, set_w(s, sh.label, 56 * u, 720) * SLACK)))
    rows = min(2, set_rows(s, sh.label, size * u, (tw - d - gap) / SLACK, 720))
    top = max(d, rows * size * u * _lead(s, 1.12) + 8 * u)
    y = a.y + 24 * u
    # the number is no wider than its figures: a wider box reaches past the disc, and its contrast is then measured on the page behind
    badge = (f'<div data-layer="surface" data-el="badge" style="{_box(a.x, y + (top - d) / 2, d, d)}position:absolute;border-radius:50%;background:var(--accent)"></div>'
             + _col(a.x, y + (top - d) / 2, d, d, f'<div data-layer="typography" data-el="pnum_{sh.n}" data-text="1" style="align-self:center;font-size:{_px(64 * u)};'
                    f'line-height:1;font-weight:820;color:var(--on-accent)">{sh.n}</div>', just="center", gap=0, el="number"))
    name = _col(a.x + d + gap, y, tw - d - gap, top, _small(s, "note_name", sh.label, size, lines=2, weight=720), just="center", gap=0, el="name")
    rule = f'<div data-layer="surface" data-el="rule" style="{_box(a.x, y + top + 34 * u, tw, 4 * u)}position:absolute;background:{_rgb(ink, 0.24)}"></div>'
    y1 = y + top + 74 * u
    h = a.low - 40 * u - y1
    px = _largest(s, sh.head, tw, h * 0.8, most=150 if not wide else 128, least=68, lines=7 if not wide else 4, tight=1.02)
    n = type_steps(sh.head)
    words = _col(a.x, y1, tw, h, _display(s, "body", sh.head, px, lines=8 if not wide else 5, highlight=sh.highlight, steps=n, tight=1.02)
                 + _stroke(s, n), just="center", gap=40 * u)
    return _field(s, colour, ink, badge + name + rule + words + quiet(s, whole, ink), "" if s.environ is not None else _sweep(s, ink, sh.tone + sh.n), tone=tone, stand=at)


def low(s: PageSpec, a: Area, sh: Shot) -> str:
    """A line that follows the one before: at the foot of the page, beside a bar, with the place open above it."""
    u = _u(s)
    tone = _field_no(s, sh.tone)
    colour, ink = _colours(s, tone)
    wide = _aspect(s) == "16:9"
    bar, gap = 14 * u, 40 * u
    tw = _beside(s, a, stand(s, a), 0.7) - bar - gap
    px = _largest(s, sh.head, tw, (a.low - a.y) * (0.7 if wide else 0.56), most=132 if not wide else 112, least=64, lines=6 if not wide else 4, tight=1.02)
    h = head_rows(s, sh.head, px * u, tw) * px * u * _lead(s, 1.02) * 1.05 + 20 * u
    y = a.low - 60 * u - h
    words = _col(a.x + bar + gap, y, tw, h, _display(s, "body", sh.head, px, lines=7 if not wide else 5, highlight=sh.highlight, steps=type_steps(sh.head), tight=1.02),
                 just="center", gap=0)
    at = stand(s, a, near=False)
    if at is not None and not wide:  # the open place above the words holds the object
        at = OB.fit(s.thing, a.x + a.w * 0.3, a.x + a.w, a.y, y - 50 * u, page_h=float(s.height)) if y - 50 * u - a.y > 260 * u else None
    line = f'<div data-layer="surface" data-el="bar" style="{_box(a.x, y, bar, h)}position:absolute;background:var(--accent)"></div>'
    return _field(s, colour, ink, line + words + quiet(s, a, ink), "" if s.environ is not None else _sweep(s, ink, 3), tone=tone, stand=at)


def type_(s: PageSpec, a: Area, sh: Shot) -> str:
    if sh.n and sh.label:
        return note(s, a, sh)
    if sh.look and not s.brand_card:
        return low(s, a, sh)
    u = _u(s)
    tone = _field_no(s, sh.tone)
    colour, ink = _colours(s, tone)
    wide = _aspect(s) == "16:9"
    at, whole = stand(s, a), a
    a, tw = _above(s, a, at), _beside(s, a, at, 0.8)
    h = a.low - a.y - 40 * u
    tag = lang.label(s.language, sh.kind) if sh.kind in ("myth", "fact") else ""
    px = _largest(s, sh.head, tw, h * 0.86, most=190 if not wide else 168, least=72, lines=7 if not wide else 4, tight=0.98)
    el = sh.kind if sh.kind in ("myth", "fact") else "body" if sh.head != s.headline else "headline"
    n = type_steps(sh.head)
    inner = _col(a.x, a.y + 20 * u, tw, h, (_tag(s, f"{sh.kind}_label", tag, 44) if tag else "") + _display(
        s, el, sh.head, px, lines=8 if not wide else 5, highlight=sh.highlight, steps=n, tight=0.98) + _stroke(s, n if len(sh.head.split()) > 3 else 0)
        + (_signed(s, ink) if s.brand_card and (s.brand_name or s.logos) else ""),
                 just="center", gap=40 * u)
    return _field(s, colour, ink, inner + quiet(s, whole, ink), "" if s.environ is not None else _sweep(s, ink, sh.tone + len(sh.head)), tone=tone, stand=at)


def item(s: PageSpec, a: Area, sh: Shot) -> str:
    """One point of a list: its number and its words, on the photograph and on the brand colour in turn."""
    u = _u(s)
    wide = _aspect(s) == "16:9"
    on_photo = s.image is not None and sh.tone % 2 == 1
    at, whole = None if on_photo else stand(s, a), a
    a, tw = _above(s, a, at), _beside(s, a, at, 0.62)
    most = 150 if not wide else 128
    px = _largest(s, sh.head, tw, (a.low - a.y) * 0.5, most=most, least=64, lines=4, tight=0.98)
    need = head_rows(s, sh.head, px * u, tw) * px * u * _lead(s, 0.98) * 1.05
    big = 170 if on_photo else 300 if not wide else 230
    num = (f'<div data-layer="typography" data-el="pnum_{sh.n}" data-text="1" style="font-size:{_px(big * u)};line-height:0.86;'
           f'font-weight:820;letter-spacing:-0.05em;color:var(--accent)">{sh.n}</div>')
    h = need + big * u * 0.9 + 94 * u
    y = a.low - 40 * u - h if on_photo else a.y + (a.low - a.y - h) / 2
    words = _col(a.x, y, tw, h, num + _display(s, f"item_{sh.n}", sh.head, px, lines=4, highlight=sh.highlight, steps=2, tight=0.98) + _stroke(s, 2 if len(sh.head.split()) > 3 else 0),
                 just="flex-end" if on_photo else "center", gap=30 * u)
    if on_photo:
        art, crop = _photo(s, sh.look, at=(0.5, 0.3))
        # the whole photograph in the shade of the brand: a quiet ground for the number and the words
        tones = _under(s, crop, y, s.height)
        k = min(0.92, max(0.74, _strength(tones, _dark(s)) + 0.14))
        shade = (f'<div class="scrim" data-layer="surface" data-el="shade" style="{_box(0, 0, s.width, s.height)}'
                 f'background:{_rgb(_dark(s), k)}"></div>')
        return art + shade + _on_dark(s, words, tones, k) + quiet(s, a, WHITE)
    tone = _field_no(s, sh.tone // 2)
    colour, ink = _colours(s, tone)
    return _field(s, colour, ink, words + quiet(s, whole, ink), "" if s.environ is not None else _sweep(s, ink, sh.n), tone=tone, stand=at)


def list_(s: PageSpec, a: Area, sh: Shot) -> str:
    """Every point on one page, large; each arrives when it is said."""
    u = _u(s)
    tone = _field_no(s, 0)
    colour, ink = _colours(s, tone)
    wide = _aspect(s) == "16:9"
    n = len(sh.lines)
    gap, num = 30 * u, 110 * u
    room = a.low - a.y - 60 * u
    # a wide frame is low: many points stand in two columns instead of getting small
    cols = 2 if wide and n > 4 else 1
    between = 70 * u
    w = (a.w - between) / 2 if cols == 2 else a.w * (0.86 if wide else 1)
    split = -(-n // cols)
    px = 92.0 if not wide else 76.0
    least = 62.0 if cols == 2 else 46.0

    def high(px: float) -> float:
        rows = [_est_lines(t, px * u, w - num, em=0.55) * px * u * _lead(s, 1.04) + 2 * gap + 2 * u for t in sh.lines]
        return max(sum(rows[:split]), sum(rows[split:]))
    while px > least and high(px) > room:
        px -= 2
    if high(px) > room:  # the air between the rows gives way before the words do
        gap = 16 * u
    rows = []
    for i, t in enumerate(sh.lines):
        rows.append(f'<div class="shline" data-layer="surface" data-step="{i + 1}" style="padding:{_px(gap)} 0;border-top:{_px(3 * u)} solid '
                    f'{_rgb(ink, 0.22)}"><div data-layer="typography" data-el="pnum_{i + 1}" data-text="1" style="flex:0 0 {_px(num)};'
                    f'font-size:{_px(px * u)};line-height:1.04;font-weight:820;color:var(--accent)">{i + 1}</div>'
                    + _t(f"item_{i + 1}", "display", t.rstrip("."), max_lines=3, style=f"font-size:{_px(px * u)};line-height:"
                         f"{_lead(s, 1.04)};letter-spacing:{'0' if s.language == 'hi' else '-0.02em'};font-weight:760") + "</div>")
    inner = "".join(_col(a.x + c * (w + between), a.y + 20 * u, w, room, "".join(rows[c * split:(c + 1) * split]),
                         just="flex-start" if cols == 2 else "center", gap=0, el="text" if c == 0 else "text_2") for c in range(cols))
    return _field(s, colour, ink, inner + quiet(s, a, ink), "" if s.environ is not None else _sweep(s, ink, n), tone=tone, stand=stand(s, a, under=True))


def figure(s: PageSpec, a: Area, sh: Shot) -> str:
    """The verified figure very large, its meaning, and its chart, which builds up; the assumptions stand with it."""
    u = _u(s)
    wide = _aspect(s) == "16:9"
    bg, ink = s.palette.background, s.palette.display
    value = s.figure or (s.milestones[-1][1] if s.milestones else "")
    label = s.figure_label or (s.headline if s.milestones else "")
    label = re.sub(r"\s+at the assumptions below$", "", label)
    note = _small(s, "source", s.source_line, FINE, lines=3, weight=460) if s.source_line else ""
    note_h = min(3, _est_lines(s.source_line, FINE * u, a.w, em=0.52)) * FINE * u * _lead(s, 1.22) + 12 * u if note else 0
    tw = a.w * 0.4 if wide else a.w
    px = _largest(s, value, tw, 400 * u, most=250 if not wide else 190, least=90, lines=1, tight=0.95)
    num = _t("figure", "figure", value, max_lines=1, style=f"font-size:{_px(px * u)};line-height:0.95;letter-spacing:-0.035em;font-weight:820")
    lab = _small(s, "figure_label", label, 50, lines=3, weight=620)
    lab_h = _est_lines(label, 50 * u, tw, em=0.54) * 50 * u * _lead(s, 1.22)
    bar = f'<div data-layer="surface" data-el="bar" style="width:{_px(150 * u)};height:{_px(14 * u)};background:var(--accent)"></div>'
    head_h = px * u + lab_h + 100 * u
    if wide:
        words = _col(a.x, a.y, tw, a.low - a.y, bar + num + lab + note, just="center", gap=28 * u)
        cx = a.x + tw + 60 * u
        chart = _chart(s, cx, a.y + 60 * u, a.x + a.w - cx, a.low - a.y - 110 * u)
    else:
        words = _col(a.x, a.y, tw, head_h, bar + num + lab, just="flex-start", gap=26 * u)
        cy = a.y + head_h + 30 * u
        ch = a.low - 30 * u - note_h - cy
        chart = _chart(s, a.x, cy, a.w, ch) if ch > 200 * u else ""
        words += _col(a.x, a.low - 20 * u - note_h, a.w, note_h, note, just="flex-end", gap=0, el="note") if note else ""
    return _field(s, bg, ink, words + quiet(s, a, s.palette.ink), "") + chart


def versus(s: PageSpec, a: Area, sh: Shot) -> str:
    """Two sides, each on its own half of the frame."""
    u = _u(s)
    wide = _aspect(s) == "16:9"
    W, H_ = float(s.width), float(s.height)
    out, foot = "", ""
    note_h = 0.0
    if s.source_line:
        note_h = min(3, _est_lines(s.source_line, FINE * u, a.w, em=0.52)) * FINE * u * _lead(s, 1.22) + 16 * u
    cut = W / 2 if wide else a.y + (a.low - a.y) * 0.49
    ink = WHITE
    for i, sd in enumerate(s.sides[:2]):
        colour, ink = _colours(s, _field_no(s, i))
        bx = (0 if i == 0 else cut, 0, cut, H_) if wide else (0, 0 if i == 0 else cut, W, cut if i == 0 else H_ - cut)
        x = a.x if i == 0 or not wide else cut + 60 * u
        w = (cut - a.x - 60 * u if i == 0 else a.x + a.w - x) if wide else a.w
        y0 = a.y if i == 0 or wide else cut + 30 * u
        y1 = a.low - 20 * u - note_h if i == 1 or wide else cut - 20 * u
        parts = [_small(s, f"side{i + 1}_label", sd.label, 58 if not wide else 74, lines=2, weight=700)]
        if sd.figure:
            px = _largest(s, sd.figure, w, 300 * u, most=190, least=80, lines=1, tight=0.95)
            parts.append(_t(f"side{i + 1}_figure", "figure", sd.figure, max_lines=1, style=f"font-size:{_px(px * u)};"
                            "line-height:0.95;letter-spacing:-0.03em;font-weight:820"))
            if sd.caption:
                parts.append(_small(s, f"side{i + 1}_caption", sd.caption, 40, lines=2))
            if sd.ratio is not None:
                parts.append(f'<div data-layer="surface" data-el="ratio_{i + 1}" style="width:{sd.ratio * 100:.1f}%;height:{_px(26 * u)};'
                             'background:var(--accent)"></div>')
        else:
            parts += [_small(s, f"side{i + 1}_p{k + 1}", p, 54 if not wide else 56, lines=3, weight=540) for k, p in enumerate(sd.points[:2])]
        if wide:  # both labels on one line
            y0 += (y1 - y0) * 0.2
        out += (f'<div data-layer="background" style="position:absolute;{_box(*bx)}background:{colour}"></div>'
                f'<div style="--ink:{ink};--display:{ink};--accent:{ensure_contrast(s.palette.accent, colour, 3.2)[0]}">'
                + _col(x, y0, w, y1 - y0, "".join(parts), just="flex-start" if wide else "center", gap=26 * u, el=f"side_{i + 1}") + "</div>")
    if note_h:
        foot = (f'<div style="--ink:{ink}">' + _col(a.x if not wide else cut + 60 * u, a.low - 14 * u - note_h, a.w if not wide else a.x + a.w - cut - 60 * u,
                note_h, _small(s, "source", s.source_line, FINE, lines=3, weight=460), just="flex-end", gap=0, el="note") + "</div>")
    if wide:  # the fine print runs over both halves: it gets a field of its own
        c0, i0 = _colours(s, _field_no(s, 0))
        out += f'<div data-layer="surface" style="position:absolute;{_box(0, a.quiet_y - 16 * u, W, H_ - a.quiet_y + 16 * u)}background:{c0}"></div>'
        ink = i0
    return out + foot + quiet(s, a, ink)


def page(s: PageSpec) -> str:
    sh: Shot = s.shot
    a: Area = s.area
    if sh.kind in FACE:
        return presenter(s, a, sh)
    if sh.kind in ("picture", "detail", "clip"):
        return picture(s, a, sh, tag=lang.label(s.language, "fact") if sh.label == "fact" else "")
    if sh.kind == "motion":
        return motion(s, a)
    if sh.kind == "diagram":
        return diagram(s, a, sh)
    if sh.kind == "fact":
        return picture(s, a, sh, tag=lang.label(s.language, "fact")) if s.image is not None else type_(s, a, sh)
    if sh.kind == "figure":
        return figure(s, a, sh)
    if sh.kind == "versus":
        return versus(s, a, sh)
    if sh.kind == "list":
        return list_(s, a, sh)
    if sh.kind == "item":
        return item(s, a, sh)
    return type_(s, a, sh)


def css(s: PageSpec) -> str:
    return """
.shot mark{background:none;color:var(--accent);padding:0}
.shot .display{color:var(--display);text-wrap:balance;width:100%} .shot .body,.shot .figure{color:var(--ink);width:100%}
.push .chart{transform-origin:50% 50%;transform:scale(calc(0.955 + 0.045*var(--p,1)))}
.shtag{background:var(--accent);flex:0 0 auto}
.shrow{display:flex} .shline{display:flex;width:100%;align-items:baseline}
.shquiet>div{text-wrap:balance}
.shquiet{position:absolute;display:flex;flex-direction:column;justify-content:flex-end;font-weight:460}
"""


__all__ = ["Area", "CLOSER", "css", "framing", "marked", "page", "quiet_rows"]
