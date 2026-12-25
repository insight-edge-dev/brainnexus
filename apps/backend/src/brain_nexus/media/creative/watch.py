"""Watching the finished video (Mission 44, operator OP-16, beyond RC4; sandbox, pre-T00).

A plan can say "six scenes" while the viewer sees one picture for a minute. So the final file itself is sampled and the
pictures are compared: when does the picture really change, how long is one framing on screen, which scenes look like an
earlier one. Moving words, a chart that builds up, a talking mouth or a slow zoom are no change of picture.

The limits (``LIMITS``) follow the usual practice of professional short-form editing, where a new picture comes every two
to four seconds and nothing stands for longer than about six, and of explainers, where four to eight seconds are normal
and twelve the end of patience. They are limits, not targets: a good edit stays well inside them.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

FPS = 4
GRID = 12  # cells along the short side of the frame
STEP = 26  # 0..255: a cell whose colour moved further shows something else
CUT_SHARE = 0.34  # of the cells: from here on it is another picture
SAME_SHARE = 0.16  # of the cells: two scenes that differ in less look the same
LAG = 3  # samples between the compared frames: a dissolve of up to 0.75 s counts as one change

# still_ms: longest stretch without a new picture. framing: share of the running time with one and the same framing.
# repeats: scenes that look like an earlier one. layout_run: neighbouring scenes with one layout.
LIMITS = {"short": {"still_ms": 6000, "framing": 0.45, "repeats": 0, "layout_run": 2},
          "long": {"still_ms": 12000, "framing": 0.40, "repeats": 1, "layout_run": 2}}
AIM = {"short": (2000, 4000), "long": (4000, 8000)}  # a new picture every so many ms


def cells(size: tuple[int, int]) -> tuple[int, int]:
    """Columns and rows of the small frame that is compared."""
    u = GRID / min(size)
    return max(GRID, round(size[0] * u)), max(GRID, round(size[1] * u))


def frames(video: Path, size: tuple[int, int], work: Path) -> tuple[list[bytes], int]:
    """(small RGB frames at ``FPS``, cells per row)."""
    from brain_nexus.media.render import engine

    cols, rows = cells(size)
    out = work / "watch.rgb"
    engine.run_ffmpeg(["-y", "-i", str(video), "-an", "-vf", f"fps={FPS},scale={cols}:{rows}:flags=area", "-pix_fmt",
                       "rgb24", "-f", "rawvideo", out.name], cwd=work)
    raw = out.read_bytes()
    out.unlink(missing_ok=True)
    n = cols * rows * 3
    return [raw[i:i + n] for i in range(0, len(raw) - n + 1, n)], cols


def differs(a: bytes, b: bytes) -> float:
    """Share of the cells that show another colour."""
    n = len(a) // 3
    return sum(max(abs(a[i] - b[i]), abs(a[i + 1] - b[i + 1]), abs(a[i + 2] - b[i + 2])) > STEP
               for i in range(0, n * 3, 3)) / max(1, n)


def cuts(fs: list[bytes]) -> list[int]:
    """Samples at which another picture stands."""
    out: list[int] = []
    i = LAG
    while i < len(fs):
        if differs(fs[i - LAG], fs[i]) >= CUT_SHARE:
            k = max(range(i - LAG + 1, i + 1), key=lambda j: differs(fs[j - 1], fs[j]))
            out.append(k)
            i = k + LAG + 1
        else:
            i += 1
    return out


def watch(video: Path, size: tuple[int, int], scenes: list[dict[str, Any]], work: Path) -> dict[str, Any]:
    """``scenes``: scene_id, start_ms, duration_ms, presenter, rendered_layout; a scene cut into shots also has
    ``layouts`` (one per shot) and ``picture_ms`` (when its own photographs and clips are on screen)."""
    fs, _cols = frames(video, size, work)
    if not fs:
        return {"samples": 0}
    ms = 1000 / FPS
    end = len(fs)
    at = [0, *cuts(fs), end]
    shots = [(a, b) for a, b in zip(at, at[1:], strict=False) if b > a]
    looks: list[tuple[bytes, float]] = []  # one framing and how long it is on screen altogether
    for a, b in shots:
        mid = fs[(a + b) // 2]
        for k, (look, t) in enumerate(looks):
            if differs(look, mid) < CUT_SHARE:
                looks[k] = (look, t + (b - a) * ms)
                break
        else:
            looks.append((mid, (b - a) * ms))
    longest = max(shots, key=lambda s: s[1] - s[0])
    seen: list[tuple[str, list[bytes]]] = []
    repeats = []
    for sc in scenes:
        a = sc["start_ms"] / ms
        n = sc["duration_ms"] / ms
        at_ms = sc.get("picture_ms")
        mine = [fs[min(end - 1, int(a + n * f))] for f in (0.35, 0.6, 0.85)] if at_ms is None else [
            fs[min(end - 1, int(t / ms))] for t in at_ms]
        # coming back to the presenter is normal: ``framing`` limits it
        if mine and (at_ms is not None or not sc.get("presenter")):
            twin = next((sid for sid, old in seen if min(differs(x, y) for x in old for y in mine) < SAME_SHARE), None)
            if twin:
                repeats.append([sc["scene_id"], twin])
            seen.append((sc["scene_id"], mine))
    run = best = 0
    last = None
    for kind in [k for sc in scenes for k in sc.get("layouts") or [sc.get("rendered_layout")]]:
        run = run + 1 if kind == last else 1
        best, last = max(best, run), kind
    total = end * ms
    return {"samples": end, "fps": FPS, "pictures": len(shots), "changes_ms": [round(k * ms) for k in at[1:-1]],
            "longest_still_ms": round((longest[1] - longest[0]) * ms), "longest_still_at_ms": round(longest[0] * ms),
            "mean_shot_ms": round(total / len(shots)), "same_framing_share": round(max(t for _l, t in looks) / total, 3),
            "repeats": repeats, "layout_run": best}


def verdict(seen: dict[str, Any], *, long: bool) -> list[tuple[str, bool, str]]:
    """(part, inside the limit, what was measured) for the quality check."""
    lim = LIMITS["long" if long else "short"]
    aim = AIM["long" if long else "short"]
    s, share = int(seen["longest_still_ms"]), float(seen["same_framing_share"])
    return [
        ("still", s <= lim["still_ms"], f"the same picture stands for up to {s / 1000:.1f} s (from "
         f"{seen['longest_still_at_ms'] / 1000:.1f} s; limit {lim['still_ms'] / 1000:.0f} s); {seen['pictures']} pictures, "
         f"a new one every {seen['mean_shot_ms'] / 1000:.1f} s (aim {aim[0] // 1000} to {aim[1] // 1000} s)"),
        ("framing", share <= lim["framing"], f"one framing fills {share:.0%} of the running time (limit "
         f"{lim['framing']:.0%})"),
        ("scenes", len(seen["repeats"]) <= lim["repeats"], "no scene looks like an earlier one" if not seen["repeats"] else
         f"scenes that look like an earlier one: {seen['repeats'][:4]}"),
        ("layout", int(seen["layout_run"]) <= lim["layout_run"], f"{seen['layout_run']} neighbouring scene(s) with one "
         f"layout (at most {lim['layout_run']})")]


__all__ = ["AIM", "LIMITS", "cuts", "differs", "frames", "verdict", "watch"]
