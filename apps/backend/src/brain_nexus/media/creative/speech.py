"""When each word of a real recording is spoken (Mission 44, operator OP-11, beyond RC4; sandbox, pre-T00).

Two sources, best first; the text-only estimate is never used once a recording exists:

1. ``provider_word_timings``: the times the speech provider returned with the recording (``ProviderInput.words``);
2. ``measured_pauses``: the pauses heard in the recording itself. Sentence and clause ends are matched to the measured
   pauses (dynamic programming: near the expected place, longer pauses for stronger stops) and the words between two
   matched pauses share that stretch of speech by their length. No speech recognition: whether the right words were
   spoken stays a human check.

All times are milliseconds from the start of the recording.
"""

from __future__ import annotations

import sys
import wave
from array import array
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from brain_nexus.media.creative.language import visible_len

HOP_MS = 10
MIN_PAUSE_MS = 110
PROVIDER, MEASURED = "provider_word_timings", "measured_pauses"


@dataclass(frozen=True)
class Word:
    text: str
    start_ms: int
    end_ms: int


@dataclass(frozen=True)
class Heard:
    """What the recording contains: where speech starts and ends, and its pauses."""
    start_ms: int
    end_ms: int
    pauses: tuple[tuple[int, int], ...]
    silent: bool = False


def levels(wav: Path) -> tuple[list[float], int]:
    """RMS per 10 ms (0..1) of a 16-bit PCM WAV, and its length in ms."""
    with wave.open(str(wav), "rb") as w:
        ch, sr, n = w.getnchannels(), w.getframerate(), w.getnframes()
        if w.getsampwidth() != 2:
            raise ValueError("16-bit PCM expected")
        raw = array("h", w.readframes(n))
    if sys.byteorder != "little":
        raw.byteswap()
    step = max(1, sr * HOP_MS // 1000) * ch
    stride = max(ch, step // 160 // ch * ch)  # 160 samples describe 10 ms well enough
    out = []
    for i in range(0, len(raw), step):
        part = raw[i:i + step:stride]
        out.append((sum(x * x for x in part) / max(1, len(part))) ** 0.5 / 32768)
    return out, round(n * 1000 / sr)


def listen(wav: Path) -> Heard:
    lv, total = levels(wav)
    ordered = sorted(lv)
    loud = ordered[int(len(ordered) * 0.95)] if ordered else 0.0
    if loud < 0.001:  # below -60 dBFS: nothing is said
        return Heard(0, total, (), True)
    floor = ordered[int(len(ordered) * 0.05)]
    gate = max(loud * 0.06, min(floor * 2.5, loud * 0.25))
    on = [x > gate for x in lv]
    first, last = on.index(True), len(on) - 1 - on[::-1].index(True)
    pauses, i = [], first
    while i <= last:
        if on[i]:
            i += 1
            continue
        j = i
        while j <= last and not on[j]:
            j += 1
        if (j - i) * HOP_MS >= MIN_PAUSE_MS:
            pauses.append((i * HOP_MS, j * HOP_MS))
        i = j
    return Heard(first * HOP_MS, min(total, (last + 1) * HOP_MS), tuple(pauses))


def _stop(word: str) -> float:
    """How strong the stop after a word is: 1 a sentence, 0.5 a clause, 0 none."""
    w = word.rstrip("\"'”’)")
    return 1.0 if w.endswith((".", "?", "!", "।", "॥")) else 0.5 if w.endswith((",", ";", ":", "–", "—")) else 0.0


def _weight(word: str) -> float:
    digits = sum(c.isdigit() for c in word)
    return max(2.0, visible_len(word) + 1.0 + digits * 1.6)  # a figure takes longer to say than to read


def align(text: str, heard: Heard) -> tuple[Word, ...]:
    """The words of ``text`` placed on the recording by its pauses."""
    words = text.split()
    if not words:
        return ()
    a, z = heard.start_ms, max(heard.end_ms, heard.start_ms + 1)
    voiced = [(a, z)]
    for p in heard.pauses:  # the stretches in which somebody speaks
        s, e = voiced.pop()
        voiced += [(s, p[0]), (p[1], e)]
    speech = sum(e - s for s, e in voiced)
    w = [_weight(x) for x in words]
    tot = sum(w)
    ends = [i for i, x in enumerate(words[:-1]) if _stop(x)]

    def at(ms: float) -> float:
        """Clock time after ``ms`` of actual speech."""
        for s, e in voiced:
            if ms <= e - s:
                return s + ms
            ms -= e - s
        return float(z)

    said, acc = [], 0.0
    for x in w:
        acc += x
        said.append(speech * acc / tot)  # speech time at the end of each word
    before = []  # speech time before each pause
    acc = 0.0
    for (s, e), _p in zip(voiced, heard.pauses, strict=False):
        acc += e - s
        before.append(acc)
    # match stops (in order) to pauses (in order); an unmatched stop or pause costs a little
    n, m = len(ends), len(heard.pauses)
    scale = max(400.0, speech / max(1, n + 1) * 0.6)
    cost = [[0.0] * (m + 1) for _ in range(n + 1)]
    take = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n + 1):
        for j in range(m + 1):
            if not i and not j:
                continue
            opts = []
            if i:
                opts.append((cost[i - 1][j] + (1.2 if _stop(words[ends[i - 1]]) == 1.0 else 0.55), 1))
            if j:
                s, e = heard.pauses[j - 1]
                opts.append((cost[i][j - 1] + min(0.9, (e - s) / 600), 2))
            if i and j:
                off = abs(said[ends[i - 1]] - before[j - 1]) / scale
                if off <= 2.0:
                    opts.append((cost[i - 1][j - 1] + off, 3))
            cost[i][j], take[i][j] = min(opts)
    pairs, i, j = [], n, m
    while i or j:
        t = take[i][j]
        if t == 3:
            pairs.append((ends[i - 1], heard.pauses[j - 1]))
        i, j = i - (t in (1, 3)), j - (t in (2, 3))
    pairs.reverse()
    out: list[Word] = []
    k0, t0, s0 = 0, float(a), 0.0
    for k, (ps, pe), sp in [*((k, p, before[heard.pauses.index(p)]) for k, p in pairs),
                            (len(words) - 1, (z, z), float(speech))]:
        part = w[k0:k + 1]
        span, acc = sp - s0, 0.0
        for d, x in enumerate(part):
            st = at(s0 + span * acc / sum(part) + (0.5 if d else 0)) if d else t0
            acc += x
            en = at(s0 + span * acc / sum(part)) if d < len(part) - 1 else float(ps)
            out.append(Word(words[k0 + d], round(st), max(round(st) + 1, round(en))))
        k0, t0, s0 = k + 1, float(pe), sp
    return tuple(out)


def _norm(s: str) -> str:
    return "".join(c for c in s.lower() if c.isalnum() or "\u0900" <= c <= "\u097F")


def from_provider(text: str, given: list[Any]) -> tuple[tuple[Word, ...], float]:
    """The script's own words with the provider's times, and the share of words that agree. ``given``: (word, start ms,
    end ms). The provider may split or join words, so both are followed letter by letter."""
    words = text.split()
    chars: list[tuple[int, int]] = []
    heard = []
    for g in given:
        t, s, e = (g.text, g.start_ms, g.end_ms) if hasattr(g, "text") else (g[0], int(g[1]), int(g[2]))
        cs = _norm(str(t))
        heard.append(cs)
        for i in range(len(cs)):
            chars.append((round(s + (e - s) * i / len(cs)), round(s + (e - s) * (i + 1) / len(cs))))
    want = "".join(_norm(x) for x in words)
    same = "".join(heard)
    if not chars or not want:
        return (), 0.0
    agree = sum(a == b for a, b in zip(want, same, strict=False)) / max(len(want), len(same))
    k = len(chars) / len(want)
    out, pos, prev = [], 0, 0
    for x in words:
        n = len(_norm(x))
        lo = min(len(chars) - 1, int(pos * k))
        hi = min(len(chars) - 1, max(lo, int((pos + n) * k) - 1))
        s, e = (chars[lo][0], chars[hi][1]) if n else (prev, prev + 1)
        s = max(s, prev)
        out.append(Word(x, s, max(s + 1, e)))
        prev, pos = out[-1].start_ms, pos + n
    return tuple(out), round(agree, 4)


def from_alignment(answer: dict[str, Any]) -> tuple[tuple[str, int, int], ...]:
    """``ProviderInput.words`` from a speech provider's letter times (ElevenLabs ``with-timestamps``: ``characters`` with
    their start and end in seconds). The times of the text as it was sent are used, not those of the normalised one, in
    which "\u20b95,000" is written out."""
    a = answer.get("alignment") or answer.get("normalized_alignment") or answer
    chars = a.get("characters") or []
    starts = a.get("character_start_times_seconds") or []
    ends = a.get("character_end_times_seconds") or []
    if not chars or not len(chars) == len(starts) == len(ends):
        return ()
    out: list[tuple[str, int, int]] = []
    word, t0, t1 = "", 0.0, 0.0
    for c, s, e in [*zip(chars, starts, ends, strict=True), (" ", 0.0, 0.0)]:
        if str(c).isspace():
            if word:
                out.append((word, round(t0 * 1000), max(round(t0 * 1000) + 1, round(t1 * 1000))))
            word, t1 = "", 0.0
            continue
        if not word:
            t0 = float(s)
        word, t1 = word + str(c), max(t1, float(e))
    return tuple(out)


def shifted(words: tuple[Word, ...], by_ms: int, *, limit_ms: int | None = None) -> tuple[Word, ...]:
    top = limit_ms if limit_ms is not None else 1 << 40
    return tuple(Word(x.text, min(top - 1, max(0, x.start_ms + by_ms)), min(top, max(1, x.end_ms + by_ms)))
                 for x in words)


__all__ = ["Heard", "MEASURED", "PROVIDER", "Word", "align", "from_alignment", "from_provider", "levels", "listen", "shifted"]
