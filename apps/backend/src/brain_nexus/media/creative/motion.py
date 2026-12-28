"""How a real picture and a real presenter move in a scene (Mission 44, operator OP-11, beyond RC4; sandbox, pre-T00).

* ``PictureMotion``: the picture moves slowly inside its own box (a push, a pull or a drift, another one in every scene)
  while the words stand still. FFmpeg's ``perspective`` filter samples between pixels, so the movement never steps. That
  filter is GPL-only: a build without it (the server's) moves an enlarged picture with ``zoompan`` instead.
* ``screen_colour``: a presenter filmed on a plain green or blue screen is recognised by the clip's own border and keyed
  out over the unit's picture; any other clip is shown as it is.
* ``cutaway``: when a presenter talks for long, the unit's picture takes over for a while and the voice goes on.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from brain_nexus.media.creative.palette import hls

KINDS = ("push_in", "drift_right", "pull_out", "rise", "drift_left")
ZOOM = 1.09
CUT_FADE_S = 0.08  # picture and presenter change places with a cut: a slower dissolve shows a ghost of the face
TITLE_S = 3.2  # how long a headline may stand on the presenter
CUT_MIN_S = 6.0  # a shorter talking scene keeps the presenter


@dataclass(frozen=True)
class PictureMotion:
    path: Path
    x: int
    y: int
    w: int
    h: int
    mask: Path | None  # the shape of the box (rounded, arch); None: a plain rectangle
    kind: str
    towards: tuple[float, float] = (0.5, 0.42)  # where a push or pull closes in (0: left/top border, 1: right/bottom)
    zoom: float = ZOOM  # how much closer it comes

    def filter(self, frames: int, fps: int = 30) -> str:
        """The movement over ``frames`` output frames, as an FFmpeg filter."""
        from brain_nexus.media.render import engine

        t = f"(on/{max(1, frames)})"
        lo, hi = f"{1 / self.zoom:.5f}", 1.0
        flat = f"{1 - 1 / self.zoom:.5f}"
        ax, ay = (f"{v:.3f}" for v in self.towards)
        if self.kind == "push_in":
            s, ox, oy = f"({hi}-{flat}*{t})", f"({flat}*{t}*{ax})", f"({flat}*{t}*{ay})"
        elif self.kind == "pull_out":
            s, ox, oy = f"({lo}+{flat}*{t})", f"({flat}*(1-{t})*{ax})", f"({flat}*(1-{t})*{ay})"
        elif self.kind == "drift_right":
            s, ox, oy = lo, f"({flat}*{t})", f"({flat}/2)"
        elif self.kind == "drift_left":
            s, ox, oy = lo, f"({flat}*(1-{t}))", f"({flat}/2)"
        else:
            s, ox, oy = lo, f"({flat}/2)", f"({flat}*(1-{t}))"
        if not engine.capabilities().filters.get("perspective", True):
            # whole pixels of a picture four times as large: steps of a quarter of a pixel
            return (f"trim=end_frame=1,scale=iw*4:ih*4:flags=bicubic,zoompan=z='1/{s}':x='iw*{ox}':y='ih*{oy}':"
                    f"d={max(1, frames)}:s={self.w}x{self.h}:fps={fps}")
        x0, x1, y0, y1 = f"W*{ox}", f"W*({ox}+{s})", f"H*{oy}", f"H*({oy}+{s})"
        return (f"perspective=x0='{x0}':y0='{y0}':x1='{x1}':y1='{y0}':x2='{x0}':y2='{y1}':x3='{x1}':y3='{y1}':"
                "interpolation=cubic:sense=source:eval=frame")


def around_object(plate: Path, w: int, h: int, index: int) -> PictureMotion:
    """The camera of a drawn place with an object in its lower right: it closes in on the object or draws back from it,
    so little that neither side of the object leaves the picture or reaches the words beside it."""
    return PictureMotion(plate, 0, 0, w, h, None, ("push_in", "pull_out")[index % 2], (0.75, 0.6), 1.05)


def _even(v: float) -> int:
    n = max(2, int(round(v)))
    return n - n % 2


def movement(subject: tuple[float, float, float, float], index: int) -> tuple[str, tuple[float, float]]:
    """The movement of scene ``index`` that never cuts the subject (its box, fractions of the picture's box): the next
    one in turn that keeps it whole, else a push towards it."""
    flat, near = 1 - 1 / ZOOM, 0.03  # soft edges of a subject reach a little further than what stands out
    x0, y0, x1, y1 = subject[0], subject[1], subject[0] + subject[2], subject[1] + subject[3]
    # the borders that may leave the picture: at most the room the subject leaves there
    left, right, top, low = x0 - near, 1 - x1 - near, y0 - near, 1 - y1 - near

    def aim(before: float, after: float, usual: float) -> float:
        lo, hi = 1 - max(0.0, after) / flat, max(0.0, before) / flat  # both borders keep the subject inside
        if lo > hi:  # it fills the picture: the loss is shared by both sides
            return min(1.0, max(0.0, (lo + hi) / 2))
        return min(1.0, max(0.0, min(hi, max(lo, usual))))
    to = (round(aim(left, right, 0.5), 3), round(aim(top, low, 0.42), 3))
    wide, high = min(left, right) >= flat, min(top, low) >= flat
    half_w, half_h = min(left, right) >= flat / 2, min(top, low) >= flat / 2
    for k in range(len(KINDS)):
        kind = KINDS[(index + k) % len(KINDS)]
        if kind in ("push_in", "pull_out") or (wide and half_h if kind.startswith("drift") else high and half_w):
            return kind, to
    return "push_in", to


def picture_motion(art: Any, placed: dict[str, Any], art_layer: bytes | None, folder: Path, index: int
                   ) -> PictureMotion:
    """The picture of one page as a moving element. ``art_layer``: the page's artwork layer alone (its shape)."""
    import io

    from PIL import Image

    b = placed["box"]
    x, y = round(b["x"]), round(b["y"])
    w, h = _even(b["w"]), _even(b["h"])
    crop = tuple(placed["crop"])
    native = crop[2] * art.width
    k = max(1.0, min(1.12, native / w))
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / "picture.png"
    art.part(crop, (_even(w * k), _even(h * k))).save(p)
    mask = None
    if art_layer is not None:
        a = Image.open(io.BytesIO(art_layer)).convert("RGBA").getchannel("A").crop((x, y, x + w, y + h))
        if (a.getextrema() or (255, 255))[0] < 250:
            mask = folder / "shape.png"
            a.save(mask)
    q = placed.get("subject")  # on the page: the part of it that is seen
    seen = (0.25, 0.25, 0.5, 0.5) if not q else (max(0.0, (q["x"] - b["x"]) / b["w"]), max(0.0, (q["y"] - b["y"]) / b["h"]),
                                                 min(1.0, q["w"] / b["w"]), min(1.0, q["h"] / b["h"]))
    return PictureMotion(p, x, y, w, h, mask, *movement(seen, index))


def screen_colour(frame_png: bytes) -> str | None:
    """The colour of a plain green or blue screen behind the presenter, or None. Measured on the frame's upper border:
    one saturated colour all along it."""
    import io

    from PIL import Image

    im = Image.open(io.BytesIO(frame_png)).convert("RGB").resize((60, 90), Image.Resampling.BOX)
    px = im.load()
    edge = [px[c, r] for r in range(4) for c in range(60)] + [px[c, r] for r in range(4, 40) for c in (0, 1, 58, 59)]
    mean = tuple(sum(p[i] for p in edge) / len(edge) for i in range(3))
    if max(abs(p[i] - mean[i]) for p in edge for i in range(3)) > 26:
        return None
    colour = "#%02X%02X%02X" % tuple(round(v) for v in mean)
    hue, light, sat = hls(colour)
    if sat < 0.45 or not 0.15 < light < 0.75 or not (0.25 <= hue <= 0.45 or 0.55 <= hue <= 0.69):
        return None
    return colour


HAIR = 0.07  # the share of a tall frame between the forehead and the top of the head
HEAD_TOP = 0.1  # where the top of the head should stand in a tall frame


def _is_skin(p: tuple[int, int, int]) -> bool:
    red, green, blue = p
    hue, light, sat = hls("#%02X%02X%02X" % (red, green, blue))
    return red > green > blue and 0.01 <= hue <= 0.11 and 0.15 < light < 0.9 and sat > 0.15


def face_centre(frame_png: bytes) -> float:
    """Where the presenter's face stands across a wide frame (share of its width; the middle when none is found): the
    densest group of skin-coloured columns in the upper two thirds. A room in the same tones gives the middle."""
    import io

    from PIL import Image

    im = Image.open(io.BytesIO(frame_png)).convert("RGB").resize((64, 36), Image.Resampling.BOX)
    px = im.load()
    cols = [sum(_is_skin(px[c, r]) for r in range(2, 24)) for c in range(64)]
    if sum(1 for n in cols if n >= 3) > 26 or max(cols) < 4:  # the wall, or nobody
        return 0.5
    best = max(range(64 - 8), key=lambda c: sum(cols[c:c + 9]))
    part = cols[best:best + 9]
    return round(sum((best + i + 0.5) * n for i, n in enumerate(part)) / max(1, sum(part)) / 64, 3)


def wide_view(frame_png: bytes, box_w: float, box_h: float, *, zoom: float = 1.0) -> tuple[float, float, float, float]:
    """The part (x, y, w, h as shares) of a wide presenter clip that fills a box: around the face, from near the top."""
    import io

    from PIL import Image

    im = Image.open(io.BytesIO(frame_png))
    ratio = (box_w / box_h) / (im.width / im.height)
    w, h = (1.0, 1.0 / ratio) if ratio >= 1 else (ratio, 1.0)
    w, h = w / zoom, h / zoom
    x = min(1 - w, max(0.0, face_centre(frame_png) - w / 2))
    return round(x, 4), round((1 - h) * 0.2, 4), round(w, 4), round(h, 4)


def lifted(frame_png: bytes, view: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
    """The same view of a wide clip a little closer, so that a head low in it starts near the top (``head_lift``)."""
    import io

    from PIL import Image

    im = Image.open(io.BytesIO(frame_png)).convert("RGB")
    x, y, w, h = view
    out = io.BytesIO()
    im.crop((round(x * im.width), round(y * im.height), round((x + w) * im.width), round((y + h) * im.height))).save(out, "PNG")
    k = 1 + head_lift(out.getvalue())
    return round(x + (w - w / k) / 2, 4), round(y + h - h / k, 4), round(w / k, 4), round(h / k, 4)


def head_lift(frame_png: bytes) -> float:
    """How much (share of the frame) a tall presenter clip grows upwards so that the head starts near the top and the
    chin stays above the words."""
    import io

    from PIL import Image

    im = Image.open(io.BytesIO(frame_png)).convert("RGB")
    if im.width > im.height * 0.7:
        return 0.0
    im = im.resize((30, 100), Image.Resampling.BOX)
    px = im.load()

    def mean(r: int, cols: range) -> list[float]:
        return [sum(px[c, r][i] for c in cols) / len(cols) for i in range(3)]

    def skin(c: int, r: int) -> bool:
        return _is_skin(px[c, r])

    top = None  # the face is found first: hair can be as dark as the room behind it
    rows = [sum(skin(c, r) for c in range(11, 19)) >= 5 and not any(skin(c, r) for c in (0, 1, 28, 29))
            for r in range(70)]
    for r in range(70 - 8):
        if all(rows[r:r + 8]):
            top = r / 100 - HAIR
            break
    run = 0
    for r in range(60 if top is None else 0):  # no face found: where the middle of a row first differs from its sides
        mid = mean(r, range(12, 18))
        off = min(sum(abs(a - b) for a, b in zip(mid, mean(r, side), strict=True))
                  for side in (range(0, 4), range(26, 30)))
        run = run + 1 if off > 60 else 0
        if run == 4:
            top = (r - 3) / 100
            break
    if top is None:
        return 0.0
    return round(max(0.0, min(0.12, (top - HEAD_TOP) / (1 - top))), 3)


def key_filter(colour: str) -> str:
    green = 0.25 <= hls(colour)[0] <= 0.45
    return f"chromakey=0x{colour[1:]}:0.14:0.07,despill=type={'green' if green else 'blue'}:mix=0.6"


def cutaway(dur_s: float) -> tuple[float, float] | None:
    """From when to when the picture takes over from the presenter (seconds in the scene), or None."""
    if dur_s < CUT_MIN_S:
        return None
    a = dur_s * 0.44
    return round(a, 2), round(min(dur_s * 0.8, a + 5.0), 2)


__all__ = ["CUT_MIN_S", "KINDS", "PictureMotion", "around_object", "cutaway", "face_centre", "head_lift", "key_filter", "lifted", "picture_motion", "screen_colour", "wide_view"]
