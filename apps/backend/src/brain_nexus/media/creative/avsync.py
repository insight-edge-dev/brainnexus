"""Lip sync, measured in the finished file (Mission 44, operator OP-16, beyond RC4; sandbox, pre-T00).

The presenter's own clip has lips and sound together. In the finished video both must still sit at the same distance:
the sound is found again in the final mix (cross-correlation of the loudness curves), the picture in the final frames
(the movement of the face). The difference of the two shifts is what a viewer would see as bad lip sync. No model and no
speech recognition; whether the lips of the delivered clip itself fit its words is judged by a person.
"""

from __future__ import annotations

import sys
from array import array
from pathlib import Path
from typing import Any

RATE = 8000
STEP_MS = 4  # one value of the loudness curve
REACH_MS = 400
SURE = 0.45  # correlation below which a shift is not trusted
LIMIT_MS = 60  # two frames at 30 fps: people notice sound that is about 45 ms early or 125 ms late (ITU-R BT.1359)
FPS = 30
WINDOW_S = 6.0


def curve(media: Path, work: Path, *, start_s: float, length_s: float) -> list[float]:
    """The loudness of a stretch of sound, one value per ``STEP_MS``."""
    from brain_nexus.media.render import engine

    out = work / f"curve_{media.stem}.raw"
    engine.run_ffmpeg(["-y", "-i", str(media), "-vn", "-af", f"aresample={RATE}:async=1:first_pts=0,atrim=start={start_s:.4f}:"
                       f"duration={length_s:.4f},highpass=f=120", "-ac", "1", "-ar", str(RATE), "-f", "s16le", out.name], cwd=work)
    raw = array("h")
    raw.frombytes(out.read_bytes()[: out.stat().st_size // 2 * 2])
    out.unlink(missing_ok=True)
    if sys.byteorder != "little":
        raw.byteswap()
    n = RATE * STEP_MS // 1000
    v = [sum(abs(x) for x in raw[i:i + n]) / n for i in range(0, len(raw) - n + 1, n)]
    return [(x / 32768) ** 0.5 for x in v]  # quiet parts count as well


def _norm(v: list[float]) -> list[float]:
    m = sum(v) / max(1, len(v))
    d = [x - m for x in v]
    s = sum(x * x for x in d) ** 0.5
    return [x / s for x in d] if s > 1e-9 else [0.0] * len(d)


def best_lag(want: list[float], heard: list[float], reach: int) -> tuple[int, float]:
    """``heard`` starts ``reach`` values earlier than ``want`` should: (how many values later it really is, how sure)."""
    n = min(len(want), len(heard) - 2 * reach)
    if n < 20:
        return 0, 0.0
    a = _norm(want[:n])
    best = (0, -1.0)
    for lag in range(2 * reach + 1):
        r = sum(x * y for x, y in zip(a, _norm(heard[lag:lag + n]), strict=True))
        if r > best[1]:
            best = lag - reach, r
    return best


def sound_shift(clip: Path, final: Path, work: Path, *, clip_from_s: float, final_from_s: float, length_s: float
                ) -> tuple[int, float]:
    """How much later (ms) than planned the clip's sound is heard in the final file."""
    lead = min(final_from_s, REACH_MS / 1000)
    reach = round(lead * 1000 / STEP_MS)
    a = curve(clip, work, start_s=clip_from_s, length_s=length_s)
    b = curve(final, work, start_s=final_from_s - lead, length_s=length_s + 2 * lead)
    lag, r = best_lag(a, b, reach)
    return lag * STEP_MS, round(r, 3)


def picture_shift(clip: Path, final: Path, work: Path, *, clip_from_s: float, final_from_s: float, length_s: float,
                  view: tuple[float, float, float, float], face: tuple[float, float, float, float],
                  box: tuple[float, float, float, float] = (0.0, 0.0, 1.0, 1.0)) -> tuple[int, float]:
    """How much later (ms) the clip's picture is seen. ``view``: the part of the clip that is shown; ``box``: where it
    stands in the final frame; ``face``: the part of the final frame with the face and nothing over it (all shares)."""
    from brain_nexus.media.creative.head import small_frames

    cols, rows, lead = 16, 20, 8
    kx, ky = view[2] / box[2], view[3] / box[3]
    mine = (view[0] + (face[0] - box[0]) * kx, view[1] + (face[1] - box[1]) * ky, face[2] * kx, face[3] * ky)
    # inside the shot on both sides: the neighbouring shots show something else
    skip = lead / FPS
    n_s = length_s - 2 * skip
    if n_s < 0.5:
        return 0, 0.0
    a = small_frames(clip, cols, rows, work, fps=FPS, start_s=max(0.0, clip_from_s + skip), length_s=n_s, crop=mine, grey=True)
    b = small_frames(final, cols, rows, work, fps=FPS, start_s=final_from_s, length_s=length_s, crop=face, grey=True)
    n = min(len(a), len(b) - 2 * lead)
    if n < 12:
        return 0, 0.0

    def moves(fs: list[bytes], cells: list[int]) -> list[list[float]]:
        out = []
        for c in cells:
            v = [float(f[c]) for f in fs]
            m = sum(v) / len(v)
            out.append([x - m for x in v])
        return out
    # where the clip moves most (mouth, jaw, eyes); the rest of the face is coding noise
    all_moves = moves(a[:n], list(range(cols * rows)))
    cells = sorted(range(cols * rows), key=lambda c: -sum(x * x for x in all_moves[c]))[: cols * rows // 12]
    base = [all_moves[c] for c in cells]
    power = sum(x * x for v in base for x in v)
    if power / (n * len(cells)) < 1.0:  # the face does not move: nothing to compare
        return 0, 0.0
    best = (0, -1.0)
    for lag in range(2 * lead + 1):
        other = moves(b[lag:lag + n], cells)
        p2 = sum(x * x for v in other for x in v)
        r = sum(x * y for v, w in zip(base, other, strict=True) for x, y in zip(v, w, strict=True)) / max(1e-9, (power * p2) ** 0.5)
        if r > best[1]:
            best = lag - lead, r
    return round(best[0] * 1000 / FPS), round(best[1], 3)


def measure(clip: Path, final: Path, work: Path, *, clip_from_s: float, final_from_s: float, length_s: float,
            view: tuple[float, float, float, float], face: tuple[float, float, float, float],
            box: tuple[float, float, float, float] = (0.0, 0.0, 1.0, 1.0)) -> dict[str, Any]:
    """One shot of a presenter: where its sound and its picture really are in the finished file."""
    length = min(WINDOW_S, length_s)
    sound, s_sure = sound_shift(clip, final, work, clip_from_s=clip_from_s, final_from_s=final_from_s, length_s=length)
    pic, p_sure = picture_shift(clip, final, work, clip_from_s=clip_from_s, final_from_s=final_from_s, length_s=length,
                                view=view, face=face, box=box)
    return {"sound_ms": sound, "sound_sure": s_sure, "picture_ms": pic, "picture_sure": p_sure,
            "lips_ms": sound - pic if min(s_sure, p_sure) >= SURE else None}


def verdict(found: list[dict[str, Any]]) -> tuple[bool, str]:
    known = [f for f in found if f["lips_ms"] is not None]
    if not known:
        return False, "lip sync could not be measured in the finished file: watch it"
    worst = max(known, key=lambda f: abs(f["lips_ms"]))
    return abs(worst["lips_ms"]) <= LIMIT_MS, (f"lips and sound differ by at most {abs(worst['lips_ms'])} ms in {len(known)} of "
                                               f"{len(found)} presenter shot(s) (limit {LIMIT_MS} ms; worst at "
                                               f"{worst.get('at_ms', 0) / 1000:.1f} s)")


__all__ = ["LIMIT_MS", "best_lag", "curve", "measure", "picture_shift", "sound_shift", "verdict"]
