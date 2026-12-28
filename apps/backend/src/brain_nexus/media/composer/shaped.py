"""Hindi words in the composer's own scenes (Mission 44).

Pillow without its optional shaping library draws Devanagari letter by letter: vowel signs stand in the wrong place and
joined letters fall apart. The captions already have a correct drawer, libass in FFmpeg, and a bundled, sha256-pinned
Hindi font. Here the same two draw a line once as a mask, and the scene paints that mask in its colour. Lines without a
Devanagari letter, and every English video, are drawn exactly as before.
"""

from __future__ import annotations

import io
import re
import struct
import tempfile
from functools import lru_cache
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

_DEVA = re.compile(r"[\u0900-\u097F]")
REF_PX = 160  # words are measured once at this size; the width scales with the size
_ASS = ("[Script Info]\nScriptType: v4.00+\nWrapStyle: 2\nPlayResX: {w}\nPlayResY: {h}\n\n[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
        "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, "
        "MarginV, Encoding\nStyle: T,{family},{size},&H00FFFFFF&,&H00FFFFFF&,&H00000000&,&H00000000&,0,0,0,0,100,100,0,0,1,"
        "0,0,7,0,0,0,1\n\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
        "Dialogue: 0,0:00:00.00,0:00:10.00,T,,0,0,0,,{{\\an7\\pos({x},{y})}}{text}\n")


class HindiUnavailable(RuntimeError):
    """The font or FFmpeg's text filter is missing: Hindi is then refused, never drawn wrongly."""


def available() -> bool:
    from brain_nexus.media.creative import fonts as fnt
    from brain_nexus.media.render import engine

    return fnt.devanagari() is not None and engine.capabilities().subtitle_burn_in


@lru_cache(maxsize=64)
def _plain(px: int) -> Any:
    from brain_nexus.media.creative import fonts as fnt

    data = fnt.devanagari()
    if data is None:
        raise HindiUnavailable("the bundled Hindi font is missing or was changed")
    return ImageFont.truetype(io.BytesIO(data), px)


@lru_cache(maxsize=1)
def _line_box() -> tuple[float, float]:
    """Ascent and descent in ems by which libass sizes the font (OS/2 "win"); Pillow reads other, smaller ones."""
    from brain_nexus.media.creative import fonts as fnt

    data = fnt.devanagari() or b""
    at = {data[i:i + 4]: struct.unpack(">I", data[i + 8:i + 12])[0]
          for i in range(12, 12 + 16 * struct.unpack(">H", data[4:6])[0], 16)}
    upm = struct.unpack(">H", data[at[b"head"] + 18:at[b"head"] + 20])[0]
    asc, desc = struct.unpack(">HH", data[at[b"OS/2"] + 74:at[b"OS/2"] + 78])
    return asc / upm, desc / upm


@lru_cache(maxsize=1024)
def line_mask(text: str, px: int) -> tuple[Any, int]:
    """(grey mask of the line, margin): the line's upper left corner lies at (margin, margin) of the mask."""
    from brain_nexus.media.composer import captions
    from brain_nexus.media.render import engine

    f, font = _plain(px), captions.font_for(None, "hi")
    asc, desc = f.getmetrics()
    up, down = _line_box()
    m = max(4, px)
    w, h = (int(f.getlength(text)) + px + 2 * m + 1) & ~1, (asc + desc + 2 * m + 1) & ~1
    with tempfile.TemporaryDirectory(prefix="bn-hi-") as tmp:
        d = Path(tmp)
        (d / font.file).write_bytes(font.data)
        (d / "line.ass").write_text(_ASS.format(w=w, h=h, family=font.family, size=round(px * (up + down), 2),
                                                x=m, y=round(m + asc - px * up),
                                                text=captions._text(text)), encoding="utf-8")
        engine.run_ffmpeg(["-y", "-f", "lavfi", "-i", f"color=c=black:s={w}x{h}:r=1:d=1", "-vf",
                           "subtitles=line.ass:fontsdir=.,format=gray", "-frames:v", "1", "line.png"], cwd=d, timeout_s=60)
        with Image.open(d / "line.png") as im:
            mask = im.convert("L")
    if mask.getbbox() is None:
        raise HindiUnavailable("FFmpeg drew no Hindi text")
    return mask, m


@lru_cache(maxsize=4096)
def _word_width(word: str) -> float:
    """Width in ems."""
    if not _DEVA.search(word):
        return float(_plain(REF_PX).getlength(word)) / REF_PX
    x0, _y0, x1, _y1 = line_mask(word, REF_PX)[0].getbbox()
    return (x1 - x0) / REF_PX + 0.05


class HindiFont:
    """What the scene painters use of a font: a size and the width of a text."""

    def __init__(self, px: int):
        self.px, self.plain = px, _plain(px)

    def getlength(self, text: str) -> float:
        if not _DEVA.search(text):
            return float(self.plain.getlength(text))
        gap = self.plain.getlength(" ")
        return sum(_word_width(w) for w in text.split()) * self.px + gap * text.count(" ")


class Draw(ImageDraw.ImageDraw):
    """Pillow's drawing with correctly joined Hindi letters."""

    def __init__(self, im: Any):
        super().__init__(im)
        self._target = im

    def text(self, xy: Any, text: str, fill: Any = None, font: Any = None, **kw: Any) -> None:  # type: ignore[override]
        if not isinstance(font, HindiFont):
            return super().text(xy, text, fill=fill, font=font, **kw)
        if not _DEVA.search(text):
            return super().text(xy, text, fill=fill, font=font.plain, **kw)
        mask, m = line_mask(text, font.px)
        self._target.paste(tuple(fill), (round(xy[0]) - m, round(xy[1]) - m), mask)
        return None


__all__ = ["Draw", "HindiFont", "HindiUnavailable", "available", "line_mask"]
