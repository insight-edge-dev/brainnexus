"""Subtitles: cue timing from a script, SRT/WebVTT rendering, parsing and validation (Batch 6 lane D).

Deterministic, stdlib only. Timing comes from measured words, from caller-supplied segment timings or, when absent, from
the planning pace of the script stage (``SPEECH_WPS``); inside a segment always by the script stage's own cue times. Readability limits are the existing
``skills_video.CAPTION_RULES`` (sandbox configuration). No speech recognition, no machine translation.
"""

from __future__ import annotations

import re
import textwrap
import unicodedata
from collections.abc import Sequence
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from brain_nexus.agents.central_brain.skills_video import CAPTION_RULES, SPEECH_WPS, cue_seconds, split_cues


class ScriptSegment(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    text: str = Field(min_length=1, max_length=2000)
    start_ms: int | None = Field(default=None, ge=0)
    end_ms: int | None = Field(default=None, ge=0)


class Cue(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    index: int = Field(ge=1)
    start_ms: int = Field(ge=0)
    end_ms: int = Field(ge=0)
    lines: tuple[str, ...] = Field(min_length=1)


_DEVANAGARI = re.compile("[\u0900-\u097f]")
# a figure and its unit are read together: "₹12 lakh", "8% a year", "10 years" never break across lines or cues
_FIGURE = re.compile(r"^[^\w\s]*\d[\d,.]*%?$")
UNITS = frozenset(("lakh", "crore", "thousand", "million", "billion", "percent", "per", "a", "year", "years", "month",
                   "months", "week", "weeks", "day", "days", "hour", "hours", "minute", "minutes", "points", "rupees",
                   "लाख", "करोड़", "करोड़", "हज़ार", "हजार", "प्रतिशत", "रुपये", "रुपए", "साल", "वर्ष", "महीने", "महीना", "दिन",
                   "घंटे", "मिनट"))


def visible_len(text: str) -> int:
    """Length as a reader sees it: a Devanagari vowel sign or halant belongs to its letter (Latin text: ``len``)."""
    return sum(1 for c in text if unicodedata.category(c) not in ("Mn", "Mc", "Cf"))


def joined_to_next(word: str, following: str) -> bool:
    """True when a line break between the two words would part a figure from its unit."""
    return bool(_FIGURE.match(word)) and following.rstrip(".,;:?!।\"')").lower() in UNITS


SENTENCE_END, CLAUSE_END = (".", "?", "!", "।", "॥"), (",", ";", ":", "–", "—")
PASSAGE_GAP_MS = 700  # a longer pause ends a caption


def _pack(words: list[str], width: int) -> list[str] | None:
    """One or two lines of at most ``width`` visible characters, as even as possible; None when it does not fit."""
    whole = " ".join(words)
    if visible_len(whole) <= width:
        return [whole]
    best = None
    for i in range(1, len(words)):
        a, b = " ".join(words[:i]), " ".join(words[i:])
        n = max(visible_len(a), visible_len(b))
        if n <= width and not joined_to_next(words[i - 1], words[i]) and (best is None or n < best[0]):
            best = (n, [a, b])
    return best[1] if best else None


BREATH_MS = 60  # a gap between two captions that nobody sees
TAIL_MS = 350  # the last caption of a passage may stay this much longer: nothing follows it
HOLD_MS = 250  # a caption may come this much before, or stay this much after, the words it shows


def _held(cues: list[Cue], first: int = 0, last: int | None = None) -> list[Cue]:
    """Cues spoken faster than they can be read get more time: first from the pause after them, then from the pause before,
    then a moment from a neighbour that has time to spare. None is shown before ``first`` or after ``last``."""
    cps, min_ms = float(CAPTION_RULES["max_chars_per_second"]), int(CAPTION_RULES["min_cue_s"] * 1000)
    at = [[c.start_ms, c.end_ms] for c in cues]
    need = [max(min_ms, round(sum(visible_len(x) for x in c.lines) * 1000 / cps) + 5) for c in cues]
    tail = TAIL_MS if last is None or not cues else max(0, min(TAIL_MS, last - at[-1][1]))

    def short(i: int) -> int:
        return max(0, need[i] - (at[i][1] - at[i][0]))
    for i, c in enumerate(cues):
        nxt = i + 1 < len(cues)
        if nxt:
            at[i][1] += min(short(i), max(0, at[i + 1][0] - at[i][1]))
        prev = at[i - 1][1] if i else first
        if i and 0 < at[i][0] - prev <= BREATH_MS and short(i) > at[i][0] - prev:
            at[i][0] = prev  # no gap worth showing: the two follow each other
        at[i][0] -= min(short(i), HOLD_MS, max(0, at[i][0] - prev))
        if nxt and short(i):
            spare = at[i + 1][1] - at[i + 1][0] - need[i + 1] + (tail if i + 2 == len(cues) else 0)
            give = min(short(i), HOLD_MS, max(0, spare))
            at[i + 1][0] += give
            at[i][1] += give
        if i and short(i):
            give = min(short(i), HOLD_MS - (c.start_ms - at[i][0]), max(0, at[i - 1][1] - at[i - 1][0] - need[i - 1]))
            if at[i - 1][1] == at[i][0] and give > 0:
                at[i - 1][1] -= give
                at[i][0] -= give
    if cues:
        at[-1][1] += min(short(len(cues) - 1), tail)
    if any(short(i) for i in range(len(cues))):  # every caption a moment earlier, so that the time before the first word helps
        before, missing = [list(x) for x in at], [short(i) for i in range(len(cues))]
        for i in range(len(cues) - 1, -1, -1):
            free = HOLD_MS - (cues[i].start_ms - at[i][0])
            if i and at[i - 1][1] != at[i][0]:
                continue
            give = max(0, min(short(i), free, at[i][0] - first if i == 0 else free))
            at[i][0] -= give
            if i:
                at[i - 1][1] -= give
        if sum(map(short, range(len(cues)))) >= sum(missing):
            at[:] = before
    return [Cue(index=c.index, start_ms=a, end_ms=b, lines=c.lines) for c, (a, b) in zip(cues, at, strict=True)]


def cues_from_words(words: Sequence[tuple[str, int, int]], within: tuple[int, int] | None = None) -> list[Cue]:
    """Cues of measured speech: ``(word, start ms, end ms)``. A cue starts with its first word and ends with its last
    one (held a moment longer when nothing follows at once); it breaks at sentences, clauses and pauses. ``within``: the
    scene the words belong to, no cue leaves it."""
    width, min_ms = int(CAPTION_RULES["max_chars_per_line"]), int(CAPTION_RULES["min_cue_s"] * 1000)
    n = len(words)
    best: list[tuple[float, int, list[str]]] = [(0.0, 0, [])]
    for i in range(1, n + 1):
        opts = []
        for k in range(i - 1, -1, -1):
            if k < i - 1 and words[k + 1][1] - words[k][2] >= PASSAGE_GAP_MS:
                break  # a long pause never lies inside a cue
            lines = _pack([w[0] for w in words[k:i]], width)
            if lines is None and k < i - 1:
                break
            last = words[i - 1][0]
            gap = words[i][1] - words[i - 1][2] if i < n else PASSAGE_GAP_MS
            cost = 0.0 if i == n or last.endswith(SENTENCE_END) or gap >= 450 else 0.5 if last.endswith(
                CLAUSE_END) else 1.6
            if i < n and joined_to_next(last, words[i][0]):
                cost += 3.0
            cost += 3.2 * sum(w[0].endswith(SENTENCE_END) for w in words[k:i - 1])  # one sentence per cue
            room = (words[i][1] if i < n else words[i - 1][2] + 600) - words[k][1]
            late = visible_len(" ".join(w[0] for w in words[k:i])) * 1000 / float(CAPTION_RULES["max_chars_per_second"]) - room
            if late > 0:
                cost += 1.5 if late <= 300 else 3.5  # spoken fast: a cue may borrow a moment on both sides, but only so much
            if visible_len(" ".join(w[0] for w in words[k:i])) < 14 and not (k == 0 or words[k - 1][0].endswith(SENTENCE_END)):
                cost += 0.6  # the last word or two of a sentence do not stand alone
            opts.append((best[k][0] + 1.0 + cost + (4.0 if room < min_ms else 0.0), k,
                         lines or textwrap.wrap(words[k][0], width=width)[:2]))
        best.append(min(opts, key=lambda o: o[0]))
    cuts, i = [], n
    while i:
        cuts.append((best[i][1], i, best[i][2]))
        i = best[i][1]
    out: list[Cue] = []
    for k, i, lines in reversed(cuts):
        start, end = words[k][1], words[i - 1][2]
        nxt = words[i][1] if i < n else max(end, min(end + 600, within[1])) if within else end + 600
        end = min(nxt, max(end + 250, start + min_ms)) if nxt - end > 120 else nxt
        out.append(Cue(index=len(out) + 1, start_ms=start, end_ms=max(start + 1, end), lines=tuple(lines)))
    return _held(out, *(within or ()))


def cues_from_script(segments: list[ScriptSegment], *, offset_ms: int = 0) -> list[Cue]:
    """One or more cues per segment, parted and timed as the script stage planned them (``skills_video.split_cues`` and
    ``cue_seconds``): each cue gets the share of its segment that speaking and reading it takes, not its share of letters."""
    cues: list[Cue] = []
    t = offset_ms
    for seg in segments:
        wps = SPEECH_WPS["hi" if _DEVANAGARI.search(seg.text) else "en"]
        chunks = split_cues(seg.text) or [[seg.text.strip()]]
        need = [cue_seconds(c, wps) for c in chunks]
        start = seg.start_ms if seg.start_ms is not None else t
        end = seg.end_ms if seg.end_ms is not None else start + round(sum(need) * 1000)
        cs = start
        for k, chunk in enumerate(chunks):
            ce = end if k == len(chunks) - 1 else start + round((end - start) * sum(need[:k + 1]) / sum(need))
            cues.append(Cue(index=len(cues) + 1, start_ms=cs, end_ms=max(ce, cs), lines=tuple(chunk)))
            cs = ce
        t = end
    return cues


def _ts(ms: int, sep: str) -> str:
    h, rem = divmod(ms, 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, ms_ = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}{sep}{ms_:03d}"


def render_srt(cues: list[Cue]) -> str:
    return "".join(f"{c.index}\n{_ts(c.start_ms, ',')} --> {_ts(c.end_ms, ',')}\n" + "\n".join(c.lines) + "\n\n"
                   for c in cues)


def render_vtt(cues: list[Cue], *, language: str | None = None) -> str:
    head = "WEBVTT" + (f"\nLanguage: {language}" if language else "") + "\n\n"
    return head + "".join(f"{c.index}\n{_ts(c.start_ms, '.')} --> {_ts(c.end_ms, '.')}\n" + "\n".join(c.lines)
                          + "\n\n" for c in cues)


_TIME = re.compile(r"^(\d{2,}):([0-5]\d):([0-5]\d)[,.](\d{3})$")


def _parse_ts(s: str) -> int | None:
    m = _TIME.match(s.strip())
    if not m:
        return None
    h, mi, se, ms = (int(x) for x in m.groups())
    return ((h * 60 + mi) * 60 + se) * 1000 + ms


def parse_subtitles(text: str, fmt: Literal["srt", "vtt"]) -> tuple[list[Cue], list[str]]:
    errs: list[str] = []
    body = text.replace("\r\n", "\n").strip("\ufeff")
    if fmt == "vtt":
        if not body.startswith("WEBVTT"):
            return [], ["vtt: missing WEBVTT header"]
        body = body.split("\n\n", 1)[1] if "\n\n" in body else ""
    cues: list[Cue] = []
    for n, block in enumerate(b for b in body.split("\n\n") if b.strip()):
        rows = block.strip("\n").split("\n")
        if "-->" not in rows[0]:
            rows = rows[1:]
        if not rows or "-->" not in rows[0]:
            errs.append(f"block {n + 1}: no timing line")
            continue
        a, _, b = rows[0].partition("-->")
        start, end = _parse_ts(a), _parse_ts(b.split()[0] if b.split() else "")
        if start is None or end is None:
            errs.append(f"block {n + 1}: bad timestamp")
            continue
        lines = tuple(r for r in rows[1:] if r.strip())
        if not lines:
            errs.append(f"block {n + 1}: empty cue")
            continue
        cues.append(Cue(index=len(cues) + 1, start_ms=start, end_ms=end, lines=lines))
    return cues, errs


def validate_cues(cues: list[Cue], *, media_duration_ms: int | None = None) -> list[str]:
    """Ordering, overlap, minimum duration, line length/count and reading speed (CAPTION_RULES)."""
    errs: list[str] = []
    width, max_lines = int(CAPTION_RULES["max_chars_per_line"]), int(CAPTION_RULES["max_lines"])
    min_ms, cps = int(CAPTION_RULES["min_cue_s"] * 1000), float(CAPTION_RULES["max_chars_per_second"])
    if not cues:
        return ["no cues"]
    prev_end = -1
    for c in cues:
        tag = f"cue {c.index}"
        if c.end_ms <= c.start_ms:
            errs.append(f"{tag}: end not after start")
            continue
        if c.start_ms < prev_end:
            errs.append(f"{tag}: overlaps the previous cue")
        if c.end_ms - c.start_ms < min_ms:
            errs.append(f"{tag}: shorter than {min_ms}ms")
        if len(c.lines) > max_lines:
            errs.append(f"{tag}: {len(c.lines)} lines > {max_lines}")
        for ln in c.lines:
            if visible_len(ln) > width:
                errs.append(f"{tag}: line longer than {width} chars")
        chars = sum(visible_len(x) for x in c.lines)
        if chars / ((c.end_ms - c.start_ms) / 1000) > cps:
            errs.append(f"{tag}: reading speed above {cps} chars/s")
        if media_duration_ms is not None and c.end_ms > media_duration_ms:
            errs.append(f"{tag}: ends after the media ({media_duration_ms}ms)")
        prev_end = c.end_ms
    return errs


__all__ = ["Cue", "ScriptSegment", "cues_from_script", "cues_from_words", "joined_to_next", "parse_subtitles", "render_srt", "render_vtt",
           "validate_cues", "visible_len"]
