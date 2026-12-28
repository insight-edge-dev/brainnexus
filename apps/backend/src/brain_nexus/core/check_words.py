"""What the checks of a finished piece found, in words for people (Mission 46). The stored text stays in the record; the page of a piece
and its passport show this one. A sentence that is plain already is not changed."""

from __future__ import annotations

import re
from typing import Any

_CODE = re.compile(r"(?<![\w-])(?:[A-Z]{1,2}-[A-Z]{3,}(?::[A-Za-z0-9_.-]+)*|[A-Z]{3,}(?:_[A-Z]+)+): ")  # V-REPETITION:still: or TOPIC_NOT_COVERED:
_TIMES = re.compile(r" ?\(ms\): \{([^{}]*)(?:\}|$)")                                       # (ms): {'u03a': 1800}, also cut at the end
_NAMES = re.compile(r"\[('[^\[\]]*'|\"[^\[\]]*\"|[\d, ]*)\]")                              # ['a', 'b'] or [1, 2]
_MANY = re.compile(r"\b(\d+) ([a-z ]*?[a-z])\(s\)")                                        # 3 tag(s)
_WORDS = (("advice, the stand-ins look alike: ", "Advice about the stand-ins: "), ("off-palette none", "all from the brand"),
          ("off-palette ", "not from the brand: "), (" (SANDBOX format limit)", ""), (" (SANDBOX rule, PENDING_OWNER)", ""))
_RULE = re.compile(r"^G7 \([A-Z_]+\): ")
_FIXED = {"no metadata produced": "not written yet", "sidecar present but its text was not readable for validation": "The file could not be read.",
          "ordered 1/N..N/N image sequence (no native carousel assumed)": "the pages in their order"}


def said(text: str) -> str:
    """A finding without codes, lists of a program and times in thousandths."""
    def times(m: re.Match[str]) -> str:
        n = [int(x) for x in re.findall(r": (\d+)(?=,|$)", m[1])]
        return f": in {len(n)} place{'' if len(n) == 1 else 's'}, up to {max(n) / 1000:.1f} s" if n else ""

    out = _TIMES.sub(times, _CODE.sub("", text))
    out = _NAMES.sub(lambda m: re.sub(r"['\"]", "", m[1]) or "none", out)
    return _MANY.sub(lambda m: f"{m[1]} {m[2]}{'' if m[1] == '1' else 's'}", out)


def _length(m: re.Match[str]) -> str:
    return f"{m[1]} of at most {m[2]} characters"


def detail(key: str, text: str, *, present: bool, ok: bool) -> str:
    """What one check of the package measured."""
    if text in _FIXED:
        return _FIXED[text]
    if key == "render_qa":
        return "The parts were put together without a fault." if ok else "The parts were put together, but the check of the finished file found a fault."
    if key == "disclaimer":
        where = re.match(r"educational disclaimer in the (\w+)( \(not required)?", text)
        if where:
            return (f"The notice stands in the {where[1]}." if present else "No notice is needed for this subject." if where[2]
                    else f"The notice is missing in the {where[1]}.")
    if key == "video" and (v := re.match(r"(\d+)x(\d+) (\d+) ms; needs ([\d:]+), (\d+|None)\.\.(\d+|None) ms", text)):
        span = f" and {int(v[5]) // 1000} to {int(v[6]) // 1000} s" if v[5] != "None" and v[6] != "None" else ""
        return f"{v[1]} × {v[2]}, {int(v[3]) / 1000:.1f} s; needs {v[4]}{span}"
    if key == "design_quality" and text.startswith("quality "):
        points, _, held = text.removeprefix("quality ").partition("; held: ")
        n = re.fullmatch(r"(\d+(?:\.[1-9]\d*)?)(?:\.0)?/100", points)  # stored as 98 or 98.0
        first = f"{n[1]} of 100 points" if n else "no points, because it contains test material" if points.startswith("not applicable") else "no points recorded"
        return first + (f"; must be solved: {said(held)}" if held else "")
    out = re.sub(r"\b(\d+)/(\d+) chars\b", _length, _RULE.sub("", text))
    out = re.sub(r"\(max (\d+)\)", r"(at most \1)", out)
    out = out.replace("; disclaimer present", "; the notice is in it").replace("; disclaimer MISSING", "; the notice is missing")
    out = out.replace("; disclaimer not required (non-financial content)", "; no notice is needed").replace("cue(s)", "subtitle(s)")
    out = re.sub(r"^no (SRT|VTT) sidecar$", r"no \1 file", re.sub(r"^no ([\d:]+) MP4$", r"no film in \1", out))
    out = said(out)
    for a, b in _WORDS:
        out = out.replace(a, b)
    return out


def quality(q: dict[str, Any]) -> dict[str, Any]:
    """The quality of a piece as its page shows it. The keys, the results and the scores stay as they are."""
    why = q["evaluation_reason"]
    if why and why.startswith("advisory scores "):
        why = "The scores below are advice. They approve nothing and stop nothing."
    return {**q, "evaluation_reason": why, "note": "The scores are advice. The checks of the files follow fixed rules.",
            "checks": [{**c, "detail": detail(c["key"], c["detail"], present=c["present"], ok=c["ok"])} for c in q["checks"]],
            "holds": [{**h, "reason": said(h["reason"])} for h in q["holds"]]}


__all__ = ["detail", "quality", "said"]
