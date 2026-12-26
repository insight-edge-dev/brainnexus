"""Burned-in captions with their own reserved band (Mission 42, operator OP-11, beyond RC4; sandbox, pre-T00).

Captions used to be drawn at the platform-safe bottom, on top of the page's last items, footer and disclaimer. Now:

* ``band`` gives the strip that the layout must keep free (the renderers raise their
  bottom margin by ``reserve_px``, so every text in the strip is an ``outside_safe`` finding);
* ``split`` cuts each spoken passage into parts of at most ``lines`` lines measured with the real font, ending at a
  sentence or clause where possible. Words, order and the passage's window never change; the SRT / WebVTT files keep
  their own cues;
* ``ass`` draws them on one rounded panel per part. Nothing here needs a host font.
"""

from __future__ import annotations

import io
import struct
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from brain_nexus.media.subtitles import CLAUSE_END, PASSAGE_GAP_MS, SENTENCE_END, joined_to_next

MIN_PART_MS = 1000
LEADS_ON = frozenset("a an the of to and or but in on at for with from by is are your its their this that than as not".split())
WEIGHTLESS = frozenset("""through between because without against another however whether although towards include includes
including actually usually instead yourself themselves something anything everything while during before after about"""
                       .split())
LINE_EM = 1.3  # from one caption line to the next
PANEL, INK = "0B1B2B", "FFFFFF"  # contrast 17:1, independent of the picture or the brand palette behind it


@dataclass(frozen=True)
class CaptionFont:
    family: str
    data: bytes
    file: str
    source: str


@dataclass(frozen=True)
class Band:
    x: int
    y: int
    w: int
    h: int
    font_px: int
    lines: int
    reserve_px: int  # what the layout adds to its bottom margin
    accent: str = ""  # RRGGBB: heavier letters, and the word that matters in this colour
    most_ms: int = 0  # a part that would stand longer is cut, where the words allow it; 0: no wish

    def record(self) -> dict[str, Any]:
        return {k: getattr(self, k) for k in ("x", "y", "w", "h", "font_px", "lines", "reserve_px")} | (
            {"accent": self.accent} if self.accent else {}) | ({"most_ms": self.most_ms} if self.most_ms else {})


def band(frame: tuple[int, int], safe: dict[str, Any], *, foot_px: int = 0, font_px: float = 0, accent: str = "",
         lines: int = 0, most_ms: int = 0) -> Band:
    """The caption strip of a frame: two lines in a vertical or square frame, one long line in a wide one.

    A vertical player covers the platform's bottom margin all the time, so the strip lies above it. A wide player covers
    it only while its controls show: there the strip uses that margin down to the 5 % title-safe line, and the layout
    gives up only what does not fit. ``foot_px``: room for a line of fine print below the captions; ``font_px``: another
    size, at the 1080 reference; ``lines``: another number of lines (one: a few words at a time, read at a glance)."""
    w, h = frame
    u = min(w, h) / 1080.0
    wide = w > h
    px, lines = max(8, round((font_px or (40 if wide else 46)) * u)), lines or (1 if wide else 2)
    inner = round(px * LINE_EM) * lines + 2 * round(16 * u)
    left, right, margin = int(safe["left_px"]), int(safe["right_px"]), int(safe["bottom_px"])
    bottom = (min(margin, round(h * 0.05)) if wide else margin) + foot_px
    return Band(x=left, y=h - bottom - inner, w=w - left - right, h=inner, font_px=px, lines=lines,
                reserve_px=max(0, bottom + inner + round(20 * u) - margin), accent=accent.lstrip("#"), most_ms=most_ms)


@lru_cache(maxsize=8)
def font_for(brand_id: str | None = None, language: str = "en") -> CaptionFont:
    """The brand's verified font, else the pinned Geist, else the bundled font (the order the page layouts use). Hindi
    captions use the bundled Devanagari font, which also has the Latin letters and figures."""
    from brain_nexus.media.creative import fonts as fnt
    from brain_nexus.media.render import engine

    if language == "hi" and (deva := fnt.devanagari()) is not None:
        return CaptionFont(_family(deva), deva, "caption.ttf", "noto_devanagari")
    fs = fnt.resolve(brand_id or "sandbox")
    if fs.source == "brand_font":
        return CaptionFont(_family(fs.faces[0].data), fs.faces[0].data, "caption.ttf", fs.source)
    if fs.source == "geist_toolchain":  # ``resolve`` accepted this file by its pinned sha256
        data = (fnt._NEXT / fnt.GEIST_LICENCE_EVIDENCE[0]).read_bytes()
        return CaptionFont(_family(data), data, "caption.ttf", fs.source)
    return CaptionFont(engine.FONT_NAME, engine.font_bytes(), engine.FONT_FILE, fs.source)


def _family(data: bytes) -> str:
    from PIL import ImageFont

    return str(ImageFont.truetype(io.BytesIO(data), 16).getname()[0])


def _wrap(words: list[str], f: Any, width: float) -> list[str]:
    lines: list[str] = []
    for word in words:
        if lines and f.getlength(f"{lines[-1]} {word}") <= width:
            lines[-1] = f"{lines[-1]} {word}"
        else:
            lines.append(word)
    return lines


def _even_lines(words: list[str], f: Any, width: float) -> list[str]:
    """The same number of lines as a greedy wrap, with the longest line as short as possible (no lone last word)."""
    best = _wrap(words, f, width)
    if len(best) != 2:
        return best
    opts = [(" ".join(words[:i]), " ".join(words[i:])) for i in range(1, len(words))]
    held = [i for i in range(1, len(words)) if joined_to_next(words[i - 1], words[i])]
    opts = [o for i, o in enumerate(opts, 1) if i not in held] or opts
    fit = [o for o in opts if max(f.getlength(o[0]), f.getlength(o[1])) <= width]
    return list(min(fit, key=lambda o: max(f.getlength(o[0]), f.getlength(o[1])))) if fit else best


@dataclass(frozen=True)
class Part:
    start_ms: int
    end_ms: int
    lines: tuple[str, ...]
    width_px: int


def _runs(cues: list[Any]) -> list[tuple[list[str], list[int]]]:
    """Cues that follow each other without a gap are one spoken passage; a pause starts a new one. Every cue keeps its
    own time (``subtitles.cues_from_script``); only the words inside one cue share it by length."""
    runs: list[tuple[list[str], list[int]]] = []
    for c in cues:
        words = " ".join(c.lines).split()
        if not words:
            continue
        if not runs or runs[-1][1][-1] != c.start_ms:
            runs.append(([], [c.start_ms]))
        total, seen = sum(len(w) + 1 for w in words), 0
        for w in words:
            seen += len(w) + 1
            runs[-1][0].append(w)
            runs[-1][1].append(c.start_ms + round((c.end_ms - c.start_ms) * seen / total))
    return runs


def _break_cost(word: str, last: bool, following: str = "") -> float:
    if following and joined_to_next(word, following):
        return 3.0  # a figure stays with its unit
    if last or word.endswith(SENTENCE_END):
        return 0.0
    if word.lower() in LEADS_ON:
        return 2.4  # "keep paying through a" waits for its next word
    return 0.4 if word.endswith(CLAUSE_END) else 1.6


def _passages(cues: list[Any], timed: list[tuple[str, int, int]] | None) -> list[tuple[list[str], list[int]]]:
    """Per spoken passage: its words and the time of every word boundary (one more than the words). Measured words keep
    their own times; without them the times are those of the cues (``_runs``)."""
    out: list[tuple[list[str], list[int]]] = []
    if timed:
        for text, s, e in timed:
            if out and s - out[-1][1][-1] < PASSAGE_GAP_MS:
                out[-1][0].append(text)
                out[-1][1][-1] = s
                out[-1][1].append(max(s + 1, e))
            else:
                out.append(([text], [s, max(s + 1, e)]))
        return out
    return _runs(cues)


def split(cues: list[Any], b: Band, font: CaptionFont, *, timed: list[tuple[str, int, int]] | None = None,
          without: list[tuple[int, int]] | None = None) -> list[Part]:
    """Parts of at most ``b.lines`` lines that end at a sentence or clause where possible. ``timed``: the measured
    words; a part then appears with its first word. ``without``: windows in which the picture itself shows the spoken
    line, large: no caption repeats it (the caption files keep every word)."""
    from PIL import ImageFont

    if timed and without:
        timed = [w for w in timed if not any(a - 40 <= w[1] < z - 40 for a, z in without)]
        if not timed:
            return []
    f = ImageFont.truetype(io.BytesIO(font.data), b.font_px)
    width = b.w - 2 * round(b.font_px * 0.7)
    out: list[Part] = []
    for words, at in _passages(cues, timed):
        n = len(words)
        best: list[tuple[float, int, list[str]]] = [(0.0, 0, [])]  # per prefix: cost, start of its last part, lines
        for i in range(1, n + 1):
            opts = []
            for k in range(i - 1, -1, -1):
                ls = _even_lines(words[k:i], f, width)
                if len(ls) > b.lines and k < i - 1:  # one word always stands alone rather than being dropped
                    break
                short = at[i] - at[k] < MIN_PART_MS and (k, i) != (0, n)
                # measured speech: a new sentence (and so a new scene) starts a new part
                joined = 1.4 * sum(w.endswith(SENTENCE_END) for w in words[k:i - 1]) if timed else 0.0
                opts.append((best[k][0] + 1.0 + _break_cost(words[i - 1], i == n, words[i] if i < n else "")
                             + (2.0 if short else 0.0) + (1.5 if b.most_ms and at[i] - at[k] > b.most_ms else 0.0) + joined, k, ls))
            best.append(min(opts, key=lambda o: o[0]))
        cuts, i = [], n
        while i:
            cuts.append((best[i][1], i, best[i][2]))
            i = best[i][1]
        for k, i, ls in reversed(cuts):
            out.append(Part(at[k], at[i] + (250 if timed and i == n else 0), tuple(ls),
                            round(max(f.getlength(x) for x in ls))))
    for i, p in enumerate(out[:-1]):  # the short hold after a passage never runs into the next one
        if p.end_ms > out[i + 1].start_ms:
            out[i] = Part(p.start_ms, out[i + 1].start_ms, p.lines, p.width_px)
    return out


def key_word(words: list[str]) -> int | None:
    """The word of a caption that carries it: a figure, else the longest word of some weight."""
    for i, w in enumerate(words):
        if any(c.isdigit() for c in w):
            return i
    long = max((i for i, w in enumerate(words) if w.lower().strip(".,;:?!") not in WEIGHTLESS),
               key=lambda i: len(words[i].strip(".,;:?!")), default=None)
    return long if long is not None and len(words) > 2 and len(words[long].strip(".,;:?!")) >= 7 else None


def _ts(ms: int) -> str:
    cs = ms // 10
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def _text(s: str) -> str:
    return s.replace("\\", "\u2216").replace("{", "(").replace("}", ")")  # no override tag can come from a script


def _panel(w: int, h: int, r: int) -> str:
    k = round(r * 0.45)
    return (f"m {r} 0 l {w - r} 0 b {w - k} 0 {w} {k} {w} {r} l {w} {h - r} b {w} {h - k} {w - k} {h} {w - r} {h} "
            f"l {r} {h} b {k} {h} 0 {h - k} 0 {h - r} l 0 {r} b 0 {k} {k} 0 {r} 0")


def _line_box(data: bytes) -> tuple[float, float]:
    """Ascent and descent (in em) by which libass sizes a font: the OS/2 "win" values, else the ones Pillow reads. For
    the Devanagari font they are half as large again as the others: its captions came out at two thirds of their size."""
    n = struct.unpack(">H", data[4:6])[0]
    at = {data[12 + 16 * i:16 + 16 * i]: struct.unpack(">I", data[20 + 16 * i:24 + 16 * i])[0] for i in range(n)}
    if b"OS/2" in at and b"head" in at:
        upm = struct.unpack(">H", data[at[b"head"] + 18:at[b"head"] + 20])[0]
        asc, desc = struct.unpack(">HH", data[at[b"OS/2"] + 74:at[b"OS/2"] + 78])
        if asc + desc and upm:
            return asc / upm, desc / upm
    from PIL import ImageFont

    a, d = ImageFont.truetype(io.BytesIO(data), 1000).getmetrics()
    return a / 1000, d / 1000


def ass(parts: list[Part], b: Band, frame: tuple[int, int], font: CaptionFont) -> str:
    """An ASS document at frame resolution. Every line is placed by itself, ``LINE_EM`` apart, whatever the font says."""
    asc, desc = _line_box(font.data)
    size, pitch = round(b.font_px * (asc + desc), 1), b.font_px * LINE_EM
    drop = round(b.font_px * (0.35 - (asc - desc) / 2))  # the letters, not the font's own box, stand in the middle
    pad_x, pad_y = round(b.font_px * 0.6), round(b.font_px * 0.28)
    cx, cy = b.x + b.w // 2, b.y + b.h // 2
    head = ("[Script Info]\nScriptType: v4.00+\nWrapStyle: 2\nScaledBorderAndShadow: yes\n"
            f"PlayResX: {frame[0]}\nPlayResY: {frame[1]}\n\n[V4+ Styles]\n"
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, "
            "Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, "
            "MarginL, MarginR, MarginV, Encoding\n"
            f"Style: T,{font.family},{size},{_colour(INK)},{_colour(INK)},{_colour(PANEL)},{_colour(PANEL)},"
            f"{-1 if b.accent else 0},0,0,0,100,100,0,0,1,0,0,5,0,0,0,1\n\n[Events]\n"
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")
    rows = []
    for p in parts:
        t = f"{_ts(p.start_ms)},{_ts(p.end_ms)},T,,0,0,0,,"
        w = min(b.w, p.width_px + 2 * pad_x)
        h = min(b.h, round(pitch * len(p.lines)) + 2 * pad_y)
        rows.append(f"Dialogue: 0,{t}{{\\an7\\pos({cx - w // 2},{cy - h // 2})\\1c{_colour(PANEL)}\\1a&H14&\\p1}}"
                    + _panel(w, h, round(b.font_px * 0.3)))
        hot = key_word(" ".join(p.lines).split()) if b.accent else None
        n = 0
        for i, line in enumerate(p.lines):
            y = round(cy + (i - (len(p.lines) - 1) / 2) * pitch) + drop
            text = " ".join(f"{{\\1c{_colour(b.accent)}}}{_text(w)}{{\\1c{_colour(INK)}}}" if n + k == hot else _text(w)
                            for k, w in enumerate(line.split()))
            n += len(line.split())
            rows.append(f"Dialogue: 1,{t}{{\\an5\\pos({cx},{y})}}{text}")
    return head + "\n".join(rows) + "\n"


def _colour(rgb: str) -> str:
    return f"&H00{rgb[4:6]}{rgb[2:4]}{rgb[0:2]}&" if len(rgb) == 6 else rgb


__all__ = ["Band", "CaptionFont", "Part", "ass", "band", "font_for", "split"]
