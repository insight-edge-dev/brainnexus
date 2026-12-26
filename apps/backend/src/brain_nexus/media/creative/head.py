"""Where the presenter's head is (Mission 44, operator OP-11/OP-16, beyond RC4; sandbox, pre-T00).

A real presenter clip has its own room behind the speaker, any distance and any format. The framing of a shot needs the
head, so it is measured in the clip itself: a speaker moves, the room does not. Frames spread over the clip give, for
every small cell, how much it changes and its usual colour; the head is the group of moving skin-coloured cells in the
upper part, with the moving hair above it. A wall in the colour of skin stands still and is ignored. When nothing moves
the way a speaker does, the colours of one frame decide (``colour``), and only then the usual place (``assumed``): the
finished piece says which of the three it was.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

SIDE = 96  # cells along the long side
SAMPLES = 24
STILL = 1.6  # mean change (0..255) below which a cell is background, whatever the encoder does to it
FLAT = 14  # the most a colour changes along a line of a bar (0..255), encoder noise included
BAR = 0.02  # a bar is at least this share of the frame, on both sides
EDGE = 6  # pixels cut off with a bar: its edge is soft, and a video is cut at even lines
FACE_TALL = 1.4  # a face is at most so much taller than wide; skin below that is the neck


@dataclass(frozen=True)
class Head:
    """Shares of the clip's frame, from the top of the hair to the chin."""
    x: float
    y: float
    w: float
    h: float
    how: Literal["motion", "colour", "assumed"]

    @property
    def cx(self) -> float:
        return self.x + self.w / 2

    @property
    def chin(self) -> float:
        return self.y + self.h

    def record(self) -> dict[str, object]:
        return {"x": round(self.x, 3), "y": round(self.y, 3), "w": round(self.w, 3), "h": round(self.h, 3), "how": self.how}


def small_frames(video: Path, cols: int, rows: int, work: Path, *, fps: float, start_s: float = 0.0,
                 length_s: float | None = None, crop: tuple[float, float, float, float] | None = None,
                 grey: bool = False) -> list[bytes]:
    """Frames of a video as small raw pictures (RGB or grey), the way every measurement here looks at one."""
    from brain_nexus.media.render import engine

    out = work / f"small_{video.stem}.raw"
    cut = f"crop=iw*{crop[2]:.5f}:ih*{crop[3]:.5f}:iw*{crop[0]:.5f}:ih*{crop[1]:.5f}," if crop else ""
    args = ["-y", *(["-ss", f"{start_s:.3f}"] if start_s > 0 else []), "-i", str(video),
            *(["-t", f"{length_s:.3f}"] if length_s else []), "-an", "-vf", f"fps={fps:.4f},{cut}scale={cols}:{rows}:flags=area",
            "-pix_fmt", "gray" if grey else "rgb24", "-f", "rawvideo", out.name]
    engine.run_ffmpeg(args, cwd=work)
    raw = out.read_bytes()
    out.unlink(missing_ok=True)
    n = cols * rows * (1 if grey else 3)
    return [raw[i:i + n] for i in range(0, len(raw) - n + 1, n)]


def _groups(on: list[bool], cols: int, rows: int) -> list[list[int]]:
    """Connected cells (sides touching)."""
    left, out = {i for i, x in enumerate(on) if x}, []
    while left:
        todo, mine = [left.pop()], []
        while todo:
            i = todo.pop()
            mine.append(i)
            c, r = i % cols, i // cols
            for j in ((i - 1) if c else -1, (i + 1) if c < cols - 1 else -1, i - cols, (i + cols) if r < rows - 1 else -1):
                if j in left:
                    left.remove(j)
                    todo.append(j)
        out.append(mine)
    return out


def _grown(on: list[bool], cols: int, rows: int) -> list[bool]:
    return [on[i] or (i % cols > 0 and on[i - 1]) or (i % cols < cols - 1 and on[i + 1]) or (i >= cols and on[i - cols])
            or (i + cols < cols * rows and on[i + cols]) for i in range(cols * rows)]


def _span(v: list[int], share: float = 0.06) -> tuple[int, int]:
    """First and last index without the thin tails."""
    s = sorted(v)
    k = int(len(s) * share)
    return s[k], s[len(s) - 1 - k]


def _box(face: list[int], moves: list[float], thr: float, cols: int, rows: int) -> tuple[float, float, float, float]:
    x0, x1 = _span([i % cols for i in face])
    y0, y1 = _span([i // cols for i in face])
    w = x1 - x0 + 1
    y1 = min(y1, y0 + round(w * FACE_TALL) - 1)
    # the outline of the hair moves with the face, its inside may be one still dark area
    reach = range(max(0, y0 - round(0.85 * (y1 - y0 + 1))), y0)
    top = next((r for r in reach if sum(moves[r * cols + c] > thr for c in range(x0, x1 + 1)) >= max(2, w * 0.15)), y0)
    if top == y0:  # nothing seen above the face: the usual share
        top = max(0, y0 - round(0.22 * (y1 - y0 + 1)))
    return x0 / cols, top / rows, w / cols, (y1 - top + 1) / rows


def _outline(moves: list[float], thr: float, cols: int, rows: int) -> Head | None:
    """The head from movement alone (a wall in the tone of the face hides its colour): the highest moving outline, down
    to where it widens into the shoulders."""
    spans = []
    for r in range(rows):
        on = [c for c in range(cols) if moves[r * cols + c] > thr]
        spans.append((min(on), max(on)) if len(on) >= 2 else None)
    top = next((r for r in range(int(rows * 0.6)) if spans[r] and spans[r + 1] and spans[r + 2]), None)
    if top is None:
        return None
    near = [x for x in spans[top + 2:top + 2 + rows // 8] if x]
    if len(near) < 3:
        return None
    x0, x1 = sorted(x[0] for x in near)[len(near) // 4], sorted(x[1] for x in near)[-1 - len(near) // 4]
    w = x1 - x0 + 1
    if not 0.05 * cols <= w <= 0.62 * cols:
        return None
    low = next((r for r in range(top + w, min(rows, top + round(w * 1.7)))
                if (x := spans[r]) and x[1] - x[0] > 1.6 * w), min(rows - 1, top + round(w * 1.35)))
    return Head(x0 / cols, top / rows, w / cols, (low - top) / rows, "motion")


def measure(frames: list[bytes], cols: int, rows: int) -> Head:
    from brain_nexus.media.creative.motion import _is_skin

    n = cols * rows
    if not frames:
        return Head(0.35, 0.12, 0.3, 0.26, "assumed")
    k = len(frames)
    mean = [sum(f[i] for f in frames) / k for i in range(n * 3)]
    skin = [_is_skin((round(mean[i * 3]), round(mean[i * 3 + 1]), round(mean[i * 3 + 2]))) for i in range(n)]
    moves = [sum(abs(f[i * 3 + 1] - mean[i * 3 + 1]) for f in frames) / k for i in range(n)]  # green carries the light
    calm = sorted(moves)[n // 3]
    upper = int(rows * 0.72)
    for how, thr in (("motion", max(STILL, calm * 3)), ("colour", -1.0)):
        if how == "colour" and (seen := _outline(moves, max(STILL, calm * 3), cols, rows)) is not None:
            return seen
        on = [skin[i] and moves[i] > thr and i // cols < upper for i in range(n)]
        if how == "motion":
            # cheeks hardly change while the edges, the eyes and the mouth do: close the gaps, inside the skin only
            for _ in range(2):
                grown = _grown(on, cols, rows)
                on = [grown[i] and skin[i] and i // cols < upper for i in range(n)]
        best: tuple[float, list[int]] | None = None
        for g in _groups(on, cols, rows):
            xs, ys = [i % cols for i in g], [i // cols for i in g]
            w, h = max(xs) - min(xs) + 1, max(ys) - min(ys) + 1
            full = len(g) / (w * h)
            if len(g) < max(9, n * 0.002) or w > cols * 0.62 or full < 0.3 or h < w * 0.6 or (
                    how == "colour" and (min(xs) == 0 or max(xs) == cols - 1)):
                continue
            mid = 1 - abs(sum(xs) / len(xs) / cols - 0.5)  # hands are lower and farther out than a face
            high = 1.3 - sum(ys) / len(ys) / rows
            s = len(g) ** 0.5 * mid * high * (1 + min(6.0, sum(max(0.0, moves[i]) for i in g) / len(g)) / 3)
            if best is None or s > best[0]:
                best = s, g
        if best is not None:
            return Head(*_box(best[1], moves, max(STILL, calm * 3), cols, rows), how)  # type: ignore[arg-type]
    return Head(0.35, 0.12, 0.3, 0.26, "assumed") if rows > cols else Head(0.42, 0.14, 0.16, 0.34, "assumed")


def find(video: Path, work: Path) -> Head:
    from brain_nexus.media.render import engine

    p = engine.probe(video)
    w, h = p.width or 1080, p.height or 1920
    cols, rows = (SIDE, max(24, round(SIDE * h / w))) if w >= h else (max(24, round(SIDE * w / h)), SIDE)
    length = max(0.5, (p.duration_ms or 1000) / 1000)
    return measure(small_frames(video, cols, rows, work, fps=min(12.0, SAMPLES / length)), cols, rows)


EYES_FPS = 25
OPENING_S = 1.6  # so much of a clip's beginning is looked at picture by picture
SHUT = 0.25  # of the clip's usual share of white in the eyes: less, and the eyes are shut


def _face_skin(r: int, g: int, b: int) -> bool:
    return r > 70 and r > g * 1.12 and g >= b * 0.95 and r - b > 28


def _eye_white(frame: bytes, cols: int, rows: int) -> float | None:
    """How much of the upper face is white instead of skin (per thousand of its square): the white of open eyes; None
    without a face. Teeth are lower, hair is darker, and both sides of an eye are skin."""
    px = [(frame[i], frame[i + 1], frame[i + 2]) for i in range(0, len(frame), 3)]
    g = max(_groups([_face_skin(*q) for q in px], cols, rows), key=len, default=[])
    if len(g) < 0.02 * cols * rows:
        return None
    by: dict[int, list[int]] = {}
    for i in g:
        by.setdefault(i // cols, []).append(i % cols)
    span = {y: (min(x), max(x)) for y, x in by.items()}
    widest = max(b - a for a, b in span.values())
    top = next((y for y in sorted(span) if len(by[y]) > widest * 0.35), None)
    if top is None or widest < 12:
        return None
    face = sorted(b - a for y, (a, b) in span.items() if top <= y <= top + widest)
    w = face[len(face) // 2]
    white = 0
    for y in range(top + round(0.25 * w), min(rows, top + round(0.85 * w))):
        a, z = span.get(y, (0, 0))
        for r, gr, b in px[y * cols + a + 3:y * cols + max(a + 3, z - 2)]:
            white += b >= r * 0.86 and max(r, gr, b) > 62
    return 1000 * white / max(1, w * w)


def shut_for(video: Path, part: tuple[float, float, float, float], head: Head, work: Path) -> int | None:
    """For how many ms the eyes are shut when the clip begins (0: they are open); None where it cannot be told. Measured
    against the same face later in the clip, so that light, make-up and the size of the picture do not matter."""
    from brain_nexus.media.render import engine

    p = engine.probe(video)
    v = inside(part, (max(0.0, head.x + head.w * 0.1), max(0.0, head.y - 0.02), min(1.0, head.w * 0.8), min(1.0, head.h * 0.62)))
    wide, high = (p.width or 1080) * v[2], (p.height or 1920) * v[3]
    cols = 120
    rows = max(24, min(200, round(cols * high / max(1.0, wide))))
    first = [_eye_white(f, cols, rows) for f in small_frames(video, cols, rows, work, fps=EYES_FPS, length_s=OPENING_S, crop=v)]
    rest = [x for f in small_frames(video, cols, rows, work, fps=4, start_s=OPENING_S, crop=v) if (x := _eye_white(f, cols, rows)) is not None]
    if len(rest) < 5 or sum(x is not None for x in first) < 0.8 * len(first):
        return None
    usual = sorted(rest)[len(rest) // 2]
    if usual < 1.5:  # too small or too dark a face: the white of the eyes is not seen at all
        return None
    seen = [x if x is not None else 0.0 for x in first]
    if seen[0] >= SHUT * usual and sum(x >= SHUT * usual for x in seen[:4]) >= 3:
        return 0
    k = next((i for i in range(len(seen) - 2) if all(x >= SHUT * usual for x in seen[i:i + 3])), len(seen))
    return round(1000 * k / EYES_FPS)


TOP = 0.075  # room above the hair, as a share of the shown frame
CHIN = 0.42  # words start below: the chin stays above this line of a tall frame
CLOSE_HEAD = 0.34  # how much of the height a head fills in the close framing
MOST = 1.6  # closer than this the picture of a 1080p clip gets soft


def _bars(lines: list[list[bytes]]) -> tuple[int, int]:
    """How many lines at the start and at the end are one flat colour across, in every frame."""
    flat = [all(max(max(x[c::3]) - min(x[c::3]) for c in range(3)) <= FLAT for x in same) for same in zip(*lines, strict=True)]
    first = next((i for i, x in enumerate(flat) if not x), len(flat))
    last = next((i for i, x in enumerate(reversed(flat)) if not x), len(flat))
    return first, last


def picture_box(video: Path, work: Path) -> tuple[float, float, float, float]:
    """The part (x, y, w, h as shares) of a clip that holds its picture. A provider that is asked for a tall clip of a wide
    look puts the wide picture between flat bars; they are never shown. Bars stand on both sides: a plain wall above a
    speaker is no bar, because the speaker reaches the lower edge."""
    from PIL import Image

    from brain_nexus.media.render import video as rvideo

    shots = [Image.open(rvideo.poster_frame(video, at_ms=at, out_name=f"bars_{video.stem}_{at}.png")).convert("RGB")
             for at in (400, 1200, 2000)]
    w, h = shots[0].size
    x0, y0, x1, y1 = 0, 0, w, h
    a, b = _bars([[im.crop((0, y, w, y + 1)).tobytes() for y in range(h)] for im in shots])
    if min(a, b) >= BAR * h and a + b < 0.85 * h:
        y0, y1 = a + EDGE, h - b - EDGE
    a, b = _bars([[im.crop((x, y0, x + 1, y1)).tobytes() for x in range(w)] for im in shots])
    if min(a, b) >= BAR * w and a + b < 0.85 * w:
        x0, x1 = a + EDGE, w - b - EDGE
    return round(x0 / w, 5), round(y0 / h, 5), round((x1 - x0) / w, 5), round((y1 - y0) / h, 5)


def inside(part: tuple[float, float, float, float], v: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
    """The view ``v`` of a part of a clip, as a view of the whole clip."""
    return (round(part[0] + v[0] * part[2], 5), round(part[1] + v[1] * part[3], 5), round(v[2] * part[2], 5),
            round(v[3] * part[3], 5))


def view(head: Head, clip: tuple[int, int], box: tuple[float, float], *, close: bool = False, face_at: float = 0.5
         ) -> tuple[float, float, float, float]:
    """The part (x, y, w, h as shares) of the clip that fills ``box``: the head near the top, never cut, the face at
    ``face_at`` of the width; ``close``: a clearly closer second framing."""
    ratio = (box[0] / box[1]) / (clip[0] / clip[1])
    w, h = (1.0, 1.0 / ratio) if ratio >= 1 else (ratio, 1.0)
    tall = box[1] > box[0]
    # a head low in the clip comes up by going closer; the chin has to stay above the words
    k = 1.0
    if tall:
        room = head.chin - TOP * h
        k = max(1.0, min(1.25, (1 - TOP) / max(0.01, 1 - (head.y - TOP * h * 0.8)))) if head.y > TOP * 1.6 * h and room > CHIN * h else 1.0
    if close:
        k = max(k * 1.3, min(MOST, CLOSE_HEAD * h / max(0.02, head.h)))
    if face_at != 0.5:
        k = max(k, 1.25)
    # the whole head with some air stays inside, whatever the zoom
    k = min(k, max(1.0, min(h / (head.h * 1.25), w / (head.w * 1.35))))
    w, h = w / k, h / k
    x = min(1 - w, max(0.0, head.cx - w * face_at))
    y = min(1 - h, max(0.0, head.y - TOP * h))
    return round(x, 4), round(y, 4), round(w, 4), round(h, 4)


def on_page(head: Head, v: tuple[float, float, float, float], box: tuple[float, float, float, float]) -> dict[str, int]:
    """The head in page pixels when the view ``v`` of the clip fills ``box`` (x, y, w, h)."""
    x0, y0 = max(0.0, (head.x - v[0]) / v[2]), max(0.0, (head.y - v[1]) / v[3])
    x1, y1 = min(1.0, (head.x + head.w - v[0]) / v[2]), min(1.0, (head.chin - v[1]) / v[3])
    return {"x": round(box[0] + x0 * box[2]), "y": round(box[1] + y0 * box[3]), "w": round(max(0.0, x1 - x0) * box[2]),
            "h": round(max(0.0, y1 - y0) * box[3])}


__all__ = ["Head", "find", "measure", "inside", "on_page", "picture_box", "shut_for", "small_frames", "view"]
