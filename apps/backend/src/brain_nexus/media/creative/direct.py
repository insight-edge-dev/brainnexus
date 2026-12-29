"""Scene-by-scene direction of a video (Mission 44, operator OP-11/OP-16, beyond RC4; sandbox, pre-T00).

A narrated scene of eight to fifteen seconds is not one picture. ``direct`` cuts it into shots, each with its own
treatment, chosen from what the scene says and what there is to show:

* ``picture``   the scene's own photograph over the whole frame, with the headline;
* ``detail``    a closer framing of the same photograph, without words of its own;
* ``clip``      a moving B-roll clip over the whole frame, for as long as the clip really is;
* ``motion``    a finished motion-graphics clip, whole and without words of ours over it;
* ``wide`` / ``close``  the presenter in two framings;
* ``type``      one short line in very large letters on the brand colour;
* ``figure``    the verified figure with its chart building up;
* ``versus``    two sides against each other;
* ``item``      one point of a list, on its own, when it is spoken; also the opening of a point that has only words;
* ``list``      all points on one page, each arriving on its word, when the voice only counts them up;
* ``myth`` / ``fact``   the claim, then the answer.

No two neighbouring shots have the same treatment. Shots change on the first word of a phrase: at the point the voice
reaches it, otherwise at the clause nearest to the usual rhythm (``watch.AIM``). The words on screen are whole lines of
the brief, never a cut sentence. The same scene and speech always give the same shots.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from typing import Literal

from brain_nexus.media.creative import language as lang
from brain_nexus.media.creative.brief import ContentUnit, promised_items

Kind = Literal["picture", "detail", "clip", "wide", "close", "type", "figure", "versus", "item", "list", "myth", "fact", "motion", "diagram"]
PHOTO = frozenset({"picture", "detail", "clip", "fact"})
FACE = frozenset({"wide", "close"})
FACE_WORDS_S = 3.9  # words never stand longer beside a presenter's face
LONG_CHARS = 120  # what a wide page of a long lesson holds
TYPE_CHARS = 64  # a line that is read at a glance while the voice goes on


@dataclass(frozen=True)
class Rhythm:
    aim_s: float
    least_s: float
    most_s: float


SHORT, LONG = Rhythm(3.0, 1.5, 4.4), Rhythm(6.0, 2.6, 8.5)
PACE = {"fast": 0.8, "slow": 1.2}  # an approved reference may quicken or calm the cut; the limits of ``watch`` still hold


def rhythm_for(long: bool, pace: str = "") -> Rhythm:
    r, k = LONG if long else SHORT, PACE.get(pace, 1.0)
    return r if k == 1.0 else Rhythm(round(r.aim_s * k, 2), max(1.3, round(r.least_s * min(k, 1.0), 2)), round(r.most_s * k, 2))


@dataclass(frozen=True)
class Say:
    """One spoken word on the scene's own clock."""
    text: str
    start_s: float
    end_s: float


@dataclass(frozen=True)
class Has:
    """What the scene can show."""
    picture: bool = False
    clip_s: float = 0.0  # length of the scene's B-roll clip
    presenter: bool = False
    motion_s: float = 0.0  # length of its motion-graphics clip
    diagram: bool = False  # the direction gives the scene an animated diagram (``director``)

    @property
    def clip(self) -> bool:
        return self.clip_s > 0


@dataclass(frozen=True)
class Shot:
    key: str  # a, b, c ... within the scene
    kind: Kind
    start_s: float = 0.0
    end_s: float = 0.0
    head: str = ""
    highlight: str = ""
    label: str = ""
    n: int = 0  # number of a list item
    look: int = 0  # which framing of the photograph (0: the whole one)
    tone: int = 0  # alternates the colour field
    anchor: str = ""  # the spoken words this shot belongs to
    lines: tuple[str, ...] = ()  # of a list
    line_at: tuple[float, ...] = ()  # when each of them is said, on the scene's clock
    from_s: float = 0.0  # of a clip: where in it this shot begins
    beside: bool = False  # a line without a quiet place on its photograph stands next to it, not on a page of type
    spoken_head: bool = False  # the voice says the line while it stands there: no caption is needed on top
    graphic: bool = False  # the scene's diagram stands in this shot (beside a presenter, or ``diagram`` itself)
    running: bool = False  # the words are what the voice says just then, not a line of its own
    part: tuple[float, float] = (0.0, 1.0)  # how far the diagram is built up when the shot begins and ends

    @property
    def seconds(self) -> float:
        return self.end_s - self.start_s


def short_line(*texts: str, most: int = TYPE_CHARS) -> str:
    """The first whole sentence or clause that is short enough; nothing rather than a cut one."""
    for t in texts:
        t = t.strip()
        if t and lang.visible_len(t) <= most:
            return t
        for part in re.split(r"(?<=[.?!।;:])\s+", t):
            p = part.strip().rstrip(";:")
            if 10 <= lang.visible_len(p) <= most:
                return p
    return ""


def _plain(s: str) -> list[str]:
    return re.sub(r"[^\w₹%.,ऀ-ॿ]+", " ", s.lower()).replace(",", "").split()


def _spoken_at(say: tuple[Say, ...], phrase: str) -> tuple[int, int] | None:
    """(first, last) word of ``phrase`` in the speech; its first three words are enough."""
    want = [w.strip(".") for w in _plain(phrase)][:3]
    have = [(" ".join(_plain(w.text)) or "").strip(".") for w in say]
    if not want:
        return None
    for i in range(len(have) - len(want) + 1):
        if have[i:i + len(want)] == want:
            return i, min(len(have) - 1, i + len(_plain(phrase)) - 1)
    return None


def _stems(text: str) -> set[str]:
    return {w.strip(".")[:5] for w in _plain(text) if lang.visible_len(w) >= 4}


def _told_at(say: tuple[Say, ...], point: str, title: str, after: int) -> int | None:
    """The word from which on the voice tells a point: its title, else the sentence that shares most words with it."""
    got = _spoken_at(say[after:], title)
    if got is not None:
        return after + got[0]
    starts = [i for i in range(after, len(say)) if i == 0 or say[i - 1].text.rstrip("\"')")[-1:] in ".?!;:।"]
    best: tuple[int, int] | None = None
    want = _stems(point)
    for k, i in enumerate(starts):
        end = starts[k + 1] if k + 1 < len(starts) else len(say)
        heard = _stems(" ".join(w.text for w in say[i:end]))
        n = len(want & heard) + len(_stems(title) & heard)
        if n >= 2 and (best is None or n > best[0]):
            best = n, i
    return best[1] if best else None


def said(say: tuple[Say, ...], line: str) -> tuple[float, float] | None:
    """From when to when the voice says exactly this line, or None."""
    got = _spoken_at(say, line)
    if got is None:
        return None
    a = got[0]
    want = " ".join(w.strip(".") for w in _plain(line))
    for b in range(a, min(len(say), a + len(line.split()) + 3)):
        if " ".join(" ".join(x.strip(".") for x in _plain(w.text)) for w in say[a:b + 1]).split() == want.split():
            return say[a].start_s, say[b].end_s
    return None


def _cards(u: ContentUnit, say: tuple[Say, ...], r: Rhythm) -> list[Shot]:
    """What the scene shows besides photographs and the presenter, in the order it is told."""
    if u.role in ("framework", "checklist") and (u.cells or u.points):
        items = list(u.cells) or [(p, "") for p in u.points]
        # a point is shown while it is told; one the voice leaves out would only flash by, unless it was promised
        keep, ats, after = [], [], 0
        for i, (t, x) in enumerate(items[:6]):
            at = _told_at(say, f"{t} {x}", t, after)
            if at is not None:
                keep.append((i, t, " ".join(w.text for w in say[at:at + 3])))
                ats.append(at)
                after = at + 1
            elif promised_items(u.headline):
                keep.append((i, t, ""))
        told = [say[i].start_s for i in ats]
        if len(told) >= 3 and len(told) == len(items[:6]) and (told[-1] - told[0]) / (len(told) - 1) < r.least_s:
            return [Shot("", "list", lines=tuple(t for t, _x in items[:6]), line_at=tuple(told), anchor=keep[0][2])]
        if keep:
            return [Shot("", "item", head=t, n=i + 1, look=i + 1, tone=i, anchor=a) for i, t, a in keep]
    if u.figure:
        return [Shot("", "figure", anchor=u.figure)]
    if u.milestones:
        return [Shot("", "figure", anchor=u.milestones[-1][1])]
    if len(u.sides) == 2:
        return [Shot("", "versus", anchor=u.sides[0].label)]
    if u.myth and u.fact:
        return [Shot("", "myth", head=u.myth, anchor=u.myth), Shot("", "fact", head=u.fact, anchor=u.fact)]
    line = short_line(u.highlight if len(u.highlight.split()) > 2 else "", u.body)
    return [Shot("", "type", head=line, anchor=line)] if line and line != u.headline else []


def _only_words(u: ContentUnit, has: Has) -> bool:
    """A point with nothing to show but its words: its number opens it, and what it means stands under its name."""
    return u.role == "point" and u.index > 0 and not (has.picture or has.clip or has.presenter or has.motion_s or has.diagram)


def _sequence(u: ContentUnit, has: Has, count: int, room: int, say: tuple[Say, ...], r: Rhythm) -> list[Shot]:
    cards = _cards(u, say, r)
    words = _only_words(u, has)
    if words:
        cards = [replace(c, head=c.head[:1].upper() + c.head[1:], label=u.headline, n=u.index) if c.kind == "type" else c for c in cards]
    if has.presenter and u.role != "takeaway":  # who speaks to the camera is seen while speaking: the line stands under the face
        cards = [replace(c, kind="close", look=1) if c.kind == "type" else c for c in cards]
    if len(cards) > count - 1 and cards[0].kind == "item":
        # every point gets its shot when there is time for it, or when the headline has counted them
        cards = cards if promised_items(u.headline) or room >= len(cards) + 1 else cards[:max(1, count - 1)]
    if has.motion_s:  # it tells the point itself: in the place of the scene's own card
        cards = [Shot("", "motion")]
    first = Shot("", "wide" if has.presenter else "clip" if has.clip else "picture" if has.picture else "item" if words else "type", head=u.headline,
                 highlight=u.highlight, n=u.index if words else 0)
    if u.role == "myth_fact" and not has.presenter:  # the claim itself opens the scene
        out, cards = [cards[0]], cards[1:]
    else:
        out = [first]
    closing = cards.pop() if u.role == "takeaway" and cards and count > 1 else None  # what to do now is said last
    count -= closing is not None
    fill = _fillers(has)
    k = 0
    while len(out) < count or cards:
        last = out[-1].kind
        between = _next_filler(fill, k, last, len(out))
        # nothing else to show between two pages of one kind (no picture, no presenter): the next one follows at once
        if cards and (last != cards[0].kind or cards[0].kind == "item" or between.kind == last):
            c = cards.pop(0)
            if c.kind == "fact" and not has.picture:
                c = replace(c, kind="type")
            out.append(c)
            continue
        out.append(between)
        k += 1
    if has.clip and not any(s.kind == "clip" for s in out):  # what was filmed for the scene is shown
        i = next((i for i, s in enumerate(out) if s.kind in ("detail", "picture", "fact")), None)
        if i is not None:
            out[i] = replace(out[i], kind="clip", label="fact" if out[i].kind == "fact" else "")
    return [*out, closing] if closing is not None else out


def _fillers(has: Has) -> list[Shot]:
    if has.presenter:
        rest = [Shot("", "clip")] if has.clip else []
        rest += [Shot("", "picture")] if has.picture else []
        return [*rest, Shot("", "close"), *([Shot("", "detail", look=1)] if has.picture else []), Shot("", "wide")]
    if has.clip and has.picture:
        return [Shot("", "picture"), Shot("", "clip"), Shot("", "detail", look=1), Shot("", "picture", look=2)]
    if has.picture:
        return [Shot("", "detail", look=1), Shot("", "picture", look=2), Shot("", "detail", look=3)]
    return [Shot("", "type")]


def _next_filler(fill: list[Shot], k: int, *beside: object) -> Shot:
    for i in range(len(fill)):
        s = fill[(k + i) % len(fill)]
        if s.kind not in beside and not (beside[0] == "fact" and s.kind in PHOTO and any(x.kind in FACE for x in fill)):
            # the same photograph again: from another side each time
            return replace(s, look=s.look + 2 * (k // len(fill))) if s.kind in PHOTO else s
    return fill[k % len(fill)]


def _cut_points(say: tuple[Say, ...], length: float) -> list[tuple[float, float]]:
    """(time, how good a cut is there): the first word of a sentence, of a clause, of any phrase."""
    out = []
    for a, b in zip(say, say[1:], strict=False):
        end = a.text.rstrip("\"')")[-1:]
        out.append((b.start_s, 0.0 if end in ".?!।" else 0.25 if end in ",;:" else 0.8))
    return [(t, c) for t, c in out if 0 < t < length]


def _snap(points: list[tuple[float, float]], t: float, lo: float, hi: float) -> float:
    fit = [(abs(p - t) + c * 0.9, p) for p, c in points if lo <= p <= hi]
    return min(fit)[1] if fit else min(hi, max(lo, t))


def _staged(u: ContentUnit, length_s: float, say: tuple[Say, ...], has: Has, r: Rhythm) -> tuple[Shot, ...]:
    """A scene that is carried by its presenter and its diagram: the presenter stays on screen for all they say, first
    alone, then beside what they explain; without one, the place (if there is one) opens and the diagram builds up while
    the voice explains it, in two views: the whole, then closer. In a long lesson a scene goes on for longer than a drawing has
    something new to show: between its views stands what the voice says (``_long_drawn``)."""
    n = max(1, round(length_s / (r.aim_s + 0.7)))
    first = Shot("", "wide", head=u.headline, highlight=u.highlight)
    if has.presenter:
        more = [first if u.index == 0 else replace(first, kind="close"), Shot("", "close", graphic=True), Shot("", "wide", look=1), Shot("", "close", graphic=True, look=1)]
        plan = more[:max(2, min(n, 4))] if length_s >= 2 * r.least_s else more[:1]
    else:
        whole, closer = Shot("", "diagram", graphic=True, head=u.headline, highlight=u.highlight), Shot(
            "", "diagram", graphic=True, look=1)
        photo = Shot("", "clip" if has.clip else "picture") if has.clip or has.picture else None
        plan = [whole, closer]
        if photo is not None and n >= 3:
            plan = [replace(photo, head=u.headline, highlight=u.highlight), whole, closer]
        if n >= 4 or length_s / len(plan) > r.most_s + 1:
            plan.append(replace(photo, kind="detail", look=1) if photo is not None and has.picture else Shot(
                "", "diagram", graphic=True, look=2))
        if length_s < 2 * r.least_s + 0.6:
            plan = plan[:1]
        elif r.aim_s > DRAWN_S:
            plan = _long_drawn(length_s, has.picture, whole, closer, r)
    # every second scene plays in a light room; inside a scene the light only comes closer, it never flips
    plan = [replace(s, tone=u.index % 2 + 2 * (s.look % 2)) if s.kind == "diagram" else s for s in plan]
    at = _staged_cuts(u, length_s, say, has, r, plan)
    while has.presenter and 1 < len(plan) < len(more) and length_s >= r.least_s * (len(plan) + 1) and max(
            b - a for a, b in zip(at, at[1:], strict=False)) > STANDS_S:  # one framing never stands for so long
        plan = more[:len(plan) + 1]
        at = _staged_cuts(u, length_s, say, has, r, plan)
    timed = [replace(s, start_s=a, end_s=b) for s, a, b in zip(plan, at, at[1:], strict=False)]
    if any(s.kind == "type" for s in timed):
        timed = _with_words(timed, u, say, r)
    out, total = [], sum(s.seconds for s in timed if s.graphic and s.part == NOT_SET) or 1.0
    done = 0.0
    for s in timed:
        a, b = s.start_s, s.end_s
        part = s.part
        if s.graphic and part == NOT_SET:  # built up for most of the time it is seen, then it stands to be read
            part = tuple(round(min(1.0, STARTS_AT + (1 - STARTS_AT) * x / total / BUILT_AT), 4) for x in (done, done + b - a))
            done += b - a
        said_first = bool(s.head) and a == 0 and (got := _spoken_at(say, s.head)) is not None and got[0] == 0
        out.append(replace(s, key="abcdefgh"[len(out)], start_s=a, end_s=b, part=part, spoken_head=said_first))
    return tuple(out)


WHOLE_CLAUSE = 2.5
DRAWN_S = 5.0  # one view of a drawing: longer than this it has nothing new to show


def _long_drawn(length_s: float, picture: bool, whole: Shot, closer: Shot, r: Rhythm) -> list[Shot]:
    """The pictures of a long scene that explains with a drawing: another page stands between two views of it, the scene's
    photograph without words, or what the voice says just then. Every view builds the whole drawing up: the second half of
    most drawings holds little that is new, and alone it would only stand there."""
    if length_s < 3 * r.least_s + 1.2:
        # two short views, one after the other; the closer one begins a little before the first one ended, or it had only a last stroke to show
        return [replace(whole, part=(STARTS_AT, 0.65)), replace(closer, part=(0.35, 1.0))]
    n = max(3, round(length_s / DRAWN_S))
    page = Shot("", "type")
    photo = [Shot("", "detail", look=1), Shot("", "detail", look=3)] if picture else [page, page]
    again = replace(whole, head="", highlight="", look=2)
    turns = [whole, photo[0], closer, page, again, photo[1], replace(closer, look=3)]
    return [replace(s, part=ALL) if s.graphic else s for s in turns[:n]]


STANDS_S = 5.4


def _staged_cuts(u: ContentUnit, length_s: float, say: tuple[Say, ...], has: Has, r: Rhythm, plan: list[Shot]) -> list[float]:
    points, k = _cut_points(say, length_s), len(plan)
    if any(s.kind == "type" for s in plan):  # what stands on a page of words begins and ends with a clause where it can
        points = [(t, c * WHOLE_CLAUSE) for t, c in points]
    at = [0.0]
    line = said(say, u.headline) if has.presenter and k > 1 and say else None
    after = next((w.start_s for w in say if w.start_s >= line[1] - 0.01), None) if line is not None and line[0] == say[0].start_s else None
    if after is not None and r.least_s <= after <= min(r.most_s + 1.4, length_s - r.least_s * (k - 1)):
        at.append(round(after, 3))  # the presenter says the opening line: it stands there exactly as long
    for i in range(len(at), k):
        want = at[-1] + (length_s - at[-1]) / (k - i + 1) * (1.12 if plan[i - 1].graphic else 0.94)
        at.append(round(_snap(points, want, at[-1] + r.least_s, length_s - r.least_s * (k - i)), 3))
    return [*at, length_s]


STARTS_AT = 0.16  # a diagram is never an empty field: its first parts stand there with the first frame
ALL, NOT_SET = (STARTS_AT, 1.0), (0.0, 1.0)
BUILT_AT = 1.0  # a diagram is complete at about three quarters of its time; to the end it breathes, it never stands frozen


def direct(u: ContentUnit, length_s: float, say: tuple[Say, ...], has: Has, *, rhythm: Rhythm = SHORT) -> tuple[Shot, ...]:
    """The shots of one scene of ``length_s`` seconds."""
    r = rhythm
    if has.diagram and not has.motion_s:
        return _staged(u, length_s, say, has, r)
    count = max(1, round(length_s / r.aim_s), -(-length_s // r.most_s).__int__())
    shots = _sequence(u, has, count, int(length_s / r.least_s), say, r)
    most_fit = max(1, int(length_s / r.least_s))
    shots = shots[:most_fit]
    shots = _make_room(shots, say, r)
    points = _cut_points(say, length_s)
    n = len(shots)
    fixed: dict[int, float] = {0: 0.0, n: length_s}
    head = _spoken_at(say, shots[0].head) if shots[0].head else None
    if head is not None and head[0] == 0:
        shots[0] = replace(shots[0], spoken_head=True)
        end = say[head[1]].end_s if head[1] + 1 >= len(say) else say[head[1] + 1].start_s
        while n > 2 and not (shots[1].head or shots[1].anchor) and shots[2].kind != shots[0].kind and (
                nxt := _spoken_at(say, shots[2].anchor) if shots[2].anchor else None) and (
                say[nxt[0]].start_s - end < r.least_s):  # what follows is said at once: no picture in between
            del shots[1]
            n -= 1
            fixed = {0: 0.0, n: length_s}
        if n > 1 and end >= r.least_s and length_s - end >= (r.least_s * (n - 1) if n > 2 else 1.2):
            fixed[1] = end
    last = max(k for k in fixed if k < n)
    for i in range(1, n):
        got = _spoken_at(say, shots[i].anchor) if shots[i].anchor and i not in fixed else None
        if got is None:
            continue
        t = say[got[0]].start_s
        if shots[i].kind == "figure":  # the chart builds up while the sentence leads to the figure
            t = _snap(points, t - 1.2, 0, t)
        after = r.least_s * (n - i) if i < n - 1 else min(r.least_s, 1.2)
        if t - fixed[last] >= r.least_s * (i - last) and length_s - t >= after:
            fixed[i], last = t, i
    at = [0.0]
    keys = sorted(fixed)
    for a, b in zip(keys, keys[1:], strict=False):
        for i in range(a + 1, b):
            weight = [1.6 if s.kind in ("figure", "list") else 1.0 for s in shots[a:b]]  # a chart takes longer to read
            want = fixed[a] + (fixed[b] - fixed[a]) * sum(weight[:i - a]) / sum(weight)
            at.append(round(_snap(points, want, at[-1] + r.least_s, fixed[b] - r.least_s * (b - i)), 3))
        at.append(round(fixed[b], 3))
    shots = [replace(s, start_s=x, end_s=y) for s, x, y in zip(shots, at, at[1:], strict=False)]
    done = _with_words(_within_clips(_time_to_read(_spoken_lines(_split(shots, points, has, r), say, r), r), has, r), u, say, r)
    return tuple(replace(s, key="abcdefghijklmnopqrstuvwxyz"[i % 26]) for i, s in enumerate(done))


def _whole(say: tuple[Say, ...], a: float, b: float, most: int) -> str:
    """The whole sentence, or whole part of one, that is said for most of the time from ``a`` to ``b``; "" when none is short
    enough to be read large. A page that begins or ends in the middle of a sentence looks like a mistake."""
    for least in (0.45, 0.2):  # two sentences can share a page about equally: then the one said longer
        for sharp in (".?!।", ".?!।;:", ".?!।;:,"):
            best, share, i = "", least, 0
            for j, w in enumerate(say):
                if w.text.rstrip("\"')")[-1:] not in sharp and j < len(say) - 1:
                    continue
                line = " ".join(x.text for x in say[i:j + 1]).rstrip(",;:")
                got = (min(b, w.end_s) - max(a, say[i].start_s)) / max(0.1, b - a)
                if j - i >= 2 and lang.visible_len(line) <= most and got > share + 0.01:
                    best, share = line, got
                i = j + 1
            if best:
                return best[:1].upper() + best[1:]
    return ""


def _with_words(shots: list[Shot], u: ContentUnit, say: tuple[Say, ...], r: Rhythm) -> list[Shot]:
    """Where a scene has nothing to show, a page never stands empty: it carries what the voice says while it is seen, set
    in turn in the middle, low beside a bar, or under the name of the point. Without any words the page before stays."""
    out: list[Shot] = []
    for s in shots:
        if s.kind != "type" or s.head:
            out.append(s)
            continue
        words = _whole(say, s.start_s, s.end_s, LONG_CHARS if r.aim_s > DRAWN_S else TYPE_CHARS + 16) or " ".join(w.text for w in say if s.start_s - 0.05 <= w.start_s < s.end_s - 0.05).rstrip(",;:")
        named_first = f"{u.headline}: "
        if words.casefold().startswith(named_first.casefold()) and len(words) > len(named_first) + 12:  # its name stands on the scene already
            words = words[len(named_first):][:1].upper() + words[len(named_first) + 1:]
        if not words:
            if out:
                out[-1] = replace(out[-1], end_s=s.end_s)
            continue
        before = out[-1] if out else None
        named = u.role == "point" and u.index > 0 and before is not None and not before.label
        out.append(replace(s, head=words, anchor=words, running=True, label=u.headline if named and before is not None and before.kind != "item" else "",
                           n=u.index if named and before is not None and before.kind != "item" else 0,
                           look=1 if before is not None and before.kind == "type" and before.look == 0 and not named else 0))
    return out


READ_S = 2.6  # nobody reads a chart in less


def _time_to_read(shots: list[Shot], r: Rhythm) -> list[Shot]:
    """A chart that would only flash by gets time from the wordless picture after or before it; one that is then too short
    itself goes."""
    out = list(shots)
    for i in [k for k, s in enumerate(out) if s.kind in ("figure", "list")][::-1]:
        for j in (i + 1, i - 1):
            short = READ_S - out[i].seconds
            if short <= 0.05 or not 0 <= j < len(out) or out[j].head or out[j].anchor or out[j].kind not in PHOTO:
                continue
            whole = out[j].seconds - short < r.least_s
            if whole and (j == 0 or len(out) < 3 or out[j].kind == "clip" or out[i].seconds + out[j].seconds > r.most_s + 1.2):
                continue
            take = out[j].seconds if whole else short
            if j > i:
                out[i] = replace(out[i], end_s=round(out[i].end_s + take, 3))
                out[j] = replace(out[j], start_s=out[i].end_s)
            else:
                out[i] = replace(out[i], start_s=round(out[i].start_s - take, 3))
                out[j] = replace(out[j], end_s=out[i].start_s)
            if whole:
                del out[j]
                i -= j < i
    return out


SLOWER = 1.2  # a clip may run so much slower before a viewer sees it


def _within_clips(shots: list[Shot], has: Has, r: Rhythm) -> list[Shot]:
    """A clip is shown once, from its beginning on, and never longer than it is: what is left of a shot goes to a
    photograph (or the presenter)."""
    out: list[Shot] = []
    used = {"clip": 0.0, "motion": 0.0}
    todo = list(shots)
    while todo:
        s = todo.pop(0)
        if s.kind not in used:
            out.append(s)
            continue
        left = (has.clip_s if s.kind == "clip" else has.motion_s) - used[s.kind]
        if s.seconds <= left * SLOWER:
            out.append(replace(s, from_s=round(used[s.kind], 3)))
            used[s.kind] += min(left, s.seconds)
            continue
        beside = {x.kind for x in (*out[-1:], *todo[:1])}
        rest = [k for k in (("picture", "detail") if has.picture else ()) if k not in beside] + (
            ["close"] if has.presenter and "close" not in beside else [])
        if not rest:
            out.append(replace(s, from_s=round(used[s.kind], 3)))  # nothing else to show: the check reports the frozen rest
            used[s.kind] += max(0.0, left)
        elif (cut := min(left, s.seconds - min(1.2, r.least_s))) >= r.least_s:
            out.append(replace(s, end_s=round(s.start_s + cut, 3), from_s=round(used[s.kind], 3)))
            used[s.kind] += cut
            todo.insert(0, Shot("", rest[0], start_s=round(s.start_s + cut, 3), end_s=s.end_s,  # type: ignore[arg-type]
                                look=1 if rest[0] == "detail" else 0))
        else:
            kind = "picture" if s.head and has.picture else rest[0]
            out.append(replace(s, kind=kind, look=1 if kind == "detail" else 0))  # type: ignore[arg-type]
    return out


def _clauses(say: tuple[Say, ...]) -> list[tuple[str, float, float]]:
    """(words, from, to) of every whole sentence, or whole last clause of one, that is short enough to be read large."""
    out = []
    a = 0
    for i, w in enumerate(say):
        end = w.text.rstrip("\"')")[-1:]
        if end in ".?!।" or i == len(say) - 1:
            for k in (a, *(j + 1 for j in range(a, i) if say[j].text.rstrip("\"')")[-1:] in ":;")):
                line = " ".join(x.text for x in say[k:i + 1])
                if i - k >= 2 and lang.visible_len(line) <= TYPE_CHARS + 16:
                    out.append((line[:1].upper() + line[1:], say[k].start_s, w.end_s))
                    break
            a = i + 1
    return out


def _spoken_lines(shots: list[Shot], say: tuple[Say, ...], r: Rhythm) -> list[Shot]:
    """Two framings of one photograph in a row are one picture to the eye: the second gives way to what the voice says
    just then, word by word in large letters, if that is a whole short sentence."""
    out = list(shots)
    used = {x.head.rstrip(".") for x in out if x.head}
    lines = _clauses(say)
    i = 1
    while i < len(out):
        s, before = out[i], out[i - 1]
        after = out[i + 1] if i + 1 < len(out) else None
        i += 1
        if s.head or s.kind not in PHOTO - {"clip"} or not (before.kind in PHOTO - {"clip"} or (before.kind == "item" and before.tone % 2)):
            continue
        for line, a, z in lines:
            end, more = s.end_s, 0
            if after is not None and not after.head and after.kind in PHOTO and z > end + 0.4:
                end, more = after.end_s, 1  # a longer line takes the place of both
            following = out[i + more] if i + more < len(out) else None
            if line.rstrip(".") in used or (following is not None and following.kind in ("type", "myth")):
                continue
            if a - before.start_s < r.least_s - 0.001 or a - before.start_s > r.most_s + 1.0 or z > end + 0.4 or (
                    not r.least_s <= end - a <= r.most_s + 1.2) or a > s.end_s - 0.3:
                continue
            out[i - 2] = replace(before, end_s=a)
            out[i - 1:i + more] = [Shot("", "type", head=line, start_s=a, end_s=end, tone=i, anchor=line)]
            used.add(line.rstrip("."))
            break
    return out


def _make_room(shots: list[Shot], say: tuple[Say, ...], r: Rhythm) -> list[Shot]:
    """A shot that belongs to spoken words comes on time: pictures without words of their own step aside for it."""
    out = list(shots)
    i, at, last = 1, 0.0, 0
    while i < len(out):
        got = _spoken_at(say, out[i].anchor) if out[i].anchor else None
        if got is not None:
            t = say[got[0]].start_s
            while t - at < r.least_s * (i - last) and i - last > 1 and not (out[i - 1].head or out[i - 1].anchor) and (
                    out[i - 2].kind != out[i].kind):
                del out[i - 1]
                i -= 1
            at, last = t, i
        i += 1
    return out


def _split(shots: list[Shot], points: list[tuple[float, float]], has: Has, r: Rhythm) -> list[Shot]:
    """A shot that would stand too long gives its second half to another framing."""
    fill = [s for s in _fillers(has) if s.kind != "type"]
    out = list(shots)
    i = k = 0
    while i < len(out) and fill and len(out) < 26:
        s = out[i]
        most = r.most_s + 1.2 if s.kind in ("figure", "list") else FACE_WORDS_S if s.kind in FACE and s.head else r.most_s + 0.6 if s.spoken_head else r.most_s
        if s.seconds <= most:
            i += 1
            continue
        # words stay as long as they may, a picture gives half of its time away
        mid = _snap(points, s.start_s + (most - 0.3 if s.head else min(most, s.seconds / 2)), s.start_s + r.least_s, min(s.end_s - r.least_s, s.start_s + most))
        after = out[i + 1].kind if i + 1 < len(out) else None
        extra = replace(_next_filler(fill, k, s.kind, after), start_s=mid, end_s=s.end_s)
        if extra.kind == s.kind:
            i += 1
            continue
        out[i:i + 1] = [replace(s, end_s=mid), extra]
        i, k = i + 1, k + 1
    return out


def estimated(text: str, length_s: float, lead_s: float = 0.0) -> tuple[Say, ...]:
    """Word times without a recording (a silent piece): by the length of the words."""
    words = text.split()
    total = sum(len(w) + 1 for w in words) or 1
    t, out = lead_s, []
    for w in words:
        d = (length_s - lead_s) * (len(w) + 1) / total
        out.append(Say(w, round(t, 3), round(t + d, 3)))
        t += d
    return tuple(out)


__all__ = ["FACE", "Has", "Kind", "LONG", "PHOTO", "Rhythm", "SHORT", "Say", "Shot", "direct", "estimated", "said", "short_line"]
