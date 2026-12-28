"""Sandbox implementations for W09 "Shorts / Reels / native short-video production" on YouTube.

Seven (role, capability) handlers, one per W09 step, in the spec's order. They are deterministic and
produce *plans and manifests*, not media: no video, audio or image is rendered, synthesized or fetched
(no render, speech or image adapter is authorized). Every media artifact is a structured, hashed spec
marked ``synthetic`` and ``rendered: false`` that a human (and later an approved adapter) can act on.
Substantive narration comes only from approved brand knowledge (each beat keeps its item ID); without
it the script step returns HELD instead of inventing facts. None of this is LLM reasoning.

| Step | Role | Capability | Output |
|---|---|---|---|
| 1 | A15 Writing & Scripting | C021 Script narrative | timed short script (hook, points, close, disclosure) |
| 2 | A18 Creative Director | C022 Storyboard and shot list | shot list + safe-zone plan for the destination profile |
| 3 | A19 Video Production | C051 Shorts concept and cut | render manifest (cut list, codec/duration/aspect checks) |
| 4 | A21 Audio & Localization | C031 Subtitle and closed caption QA | timed captions (SRT) + readability checks |
| 5 | A20 Visual Design | C056 Thumbnail controlled variants | cover variants, clipping/misleading checks, selection |
| 6 | A28 Platform Adaptation | C027 Hashtag and keyword metadata | publish candidate (title, description, hashtags, assets) |
| 7 | A22 Creative Quality | C039 Creative final inspection | QA verdict -> human approval (never auto-approved) |

``SHORTS_PROFILE`` and ``CAPTION_RULES`` are sandbox configuration chosen for planning; they are not
statements of any platform's current requirements and must be checked against the platform's published
rules before any real render or upload.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from itertools import groupby
from typing import Any, Literal

from pydantic import Field

from brain_nexus.agents.central_brain import brand_voice, wording
from brain_nexus.agents.central_brain.compliance import (
    FINANCE_DISCLAIMER,
    brand_policy_findings,
    claim_ledger,
    content_policy,
)
from brain_nexus.agents.central_brain.contracts import ResultStatus
from brain_nexus.agents.central_brain.intent import PROMOTION_PATTERNS, signal_hits
from brain_nexus.agents.central_brain.registry import Implementation
from brain_nexus.agents.central_brain.skill_base import (
    DraftSentence,
    HandlerResult,
    KnowledgePoint,
    SkillModel,
    StepRuntime,
)

SHORTS_PROFILE: dict[str, Any] = {
    "profile_id": "sandbox.youtube_shorts.v1", "platform": "youtube", "width": 1080, "height": 1920,
    "aspect": "9:16", "fps": 30, "container": "mp4", "video_codec": "h264", "audio_codec": "aac",
    "max_duration_s": 60, "safe_zone": {"top_px": 220, "bottom_px": 420, "left_px": 60, "right_px": 140},
    "note": "sandbox configuration; verify against the platform's current published rules before a real render",
}
CAPTION_RULES: dict[str, float] = {"max_chars_per_line": 42, "max_lines": 2, "max_chars_per_second": 17.0,
                                   "min_cue_s": 1.0}
WORDS_PER_SECOND = 2.5  # narration pace used to time beats (sandbox assumption)
SPEECH_WPS = {"en": WORDS_PER_SECOND, "hi": 2.3}  # per language, sandbox assumption until a real voice is measured
BAIT_PATTERNS = (r"\byou won'?t believe\b", r"\bshocking\b", r"\bsecrets?\b", r"\bnobody (tells|knows)\b",
                 r"\bthis one trick\b", r"\bmust watch\b", r"\bgone wrong\b", r"\b\d+x\b", r"[$₹€£]\s?\d")
NARRATIVE_END = "\n\n---\n"  # separates the reviewable narrative from the asset manifest in the payload
STOPWORDS = frozenset("a an and the of in on for to with about basic basics how what why your our is are".split())


def _sha(obj: Any) -> str:
    raw = obj if isinstance(obj, str) else json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _cap(s: str) -> str:
    return s[:1].upper() + s[1:]


def _bait(text: str) -> list[str]:
    low = text.lower()
    return [p for p in BAIT_PATTERNS + PROMOTION_PATTERNS if re.search(p, low)] + signal_hits(low)


def _wrap(text: str, width: int) -> list[str]:
    lines: list[str] = []
    cur = ""
    for w in text.split():
        if not cur:
            cur = w
        elif len(cur) + 1 + len(w) <= width:
            cur = f"{cur} {w}"
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


# ---- 1. A15 / C021 Script narrative ---------------------------------------------------------------
class ScriptBeat(SkillModel):
    beat_id: str
    kind: Literal["hook", "point", "closing", "disclosure"]
    text: str
    support: tuple[str, ...]
    est_seconds: float


class ScriptInput(SkillModel):
    title: str = Field(min_length=1, max_length=200)
    topic: str = Field(min_length=1)
    key_points: tuple[KnowledgePoint, ...] = Field(min_length=1)
    financial: bool
    platform: str
    max_duration_s: int = Field(default=55, ge=10, le=60)
    words_per_second: float = Field(default_factory=lambda: pace(), ge=1.5, le=4.0)
    max_points: int = Field(default=5, ge=1, le=10)
    hook_style: Literal["lesson", "question", "key_fact"] = "lesson"  # Mission 44: the brand's approved learning
    voice: brand_voice.HouseVoice | None = None  # Mission 45: absent for a brand that said nothing about its content


class ScriptOutput(SkillModel):
    title: str
    beats: tuple[ScriptBeat, ...]
    est_duration_s: float
    word_count: int
    dropped_points: tuple[str, ...]
    left_out: tuple[dict[str, Any], ...] = ()  # why each dropped point is not in: item, its seconds, the room there was
    checks: dict[str, bool]
    sentences: tuple[DraftSentence, ...]
    generation_refs: tuple[str, ...]


READING_CPS_TARGET = 15.0  # beats stay on screen long enough to read their caption (limit is 17 cps)


PAUSE_STRONG, PAUSE_WEAK = tuple(".!?।॥"), tuple(",;:—–)")
PAUSE_BEFORE = frozenset("and or but so because which that when while before after if than with और या लेकिन पर तो क्योंकि जो कि जब ताकि".split())


def pace() -> float:
    """Speech pace of the run's language."""
    return SPEECH_WPS["hi" if wording.hindi() else "en"]


def _break_cost(words: list[str], j: int) -> float:
    """How unnatural it is to pause before ``words[j]``: 0 after a full stop or at the end, 1 in the middle of a phrase."""
    if j == len(words) or words[j - 1].endswith(PAUSE_STRONG):
        return 0.0
    from brain_nexus.media.subtitles import joined_to_next  # reads this module's rules, so it cannot be imported above

    if joined_to_next(words[j - 1], words[j]):
        return 3.0  # a figure stays with its unit
    return 0.1 if words[j - 1].endswith(PAUSE_WEAK) else 0.4 if words[j].lower() in PAUSE_BEFORE else 1.0


def split_cues(text: str, rules: dict[str, float] = CAPTION_RULES) -> list[list[str]]:
    """The caption cues of a text as lists of lines: few, evenly filled, parted at natural pauses. The words and their
    order are the text's own; nothing is shortened."""
    width, most = int(rules["max_chars_per_line"]), int(rules["max_lines"])
    words = text.split()
    room = width * most
    best: list[tuple[float, int]] = [(0.0, 0)] + [(float("inf"), 0)] * len(words)
    for j in range(1, len(words) + 1):
        size = -1
        for i in range(j - 1, -1, -1):
            size += len(words[i]) + 1
            if i < j - 1 and (size > room or len(_wrap(" ".join(words[i:j]), width)) > most):
                break
            cost = best[i][0] + 1.5 + 2 * _break_cost(words, j) + ((room - min(size, room)) / room) ** 2
            if cost < best[j][0]:
                best[j] = (cost, i)
    out: list[list[str]] = []
    j = len(words)
    while j:
        i = best[j][1]
        out.append(_wrap(" ".join(words[i:j]), width))
        j = i
    return out[::-1]


def cue_seconds(cue: list[str], wps: float, rules: dict[str, float] = CAPTION_RULES) -> float:
    """The time one cue needs to be spoken and to be read, never under the minimum cue time."""
    text = " ".join(cue)
    return max(float(rules["min_cue_s"]), len(text.split()) / wps, len(text) / READING_CPS_TARGET)


def _secs(text: str, wps: float) -> float:
    """On-screen time of a beat: what its caption cues need one after the other. Until Mission 44 only the whole text
    was measured, so a short cue took its minimum time from the long one before it, which then was too fast to read."""
    return round(max(1.5, sum(cue_seconds(c, wps) for c in split_cues(text))), 1)


def scenes_of(text: str, seconds: float, limit: float) -> list[tuple[str, float]]:
    """A beat as consecutive scenes of at most ``limit`` seconds, parted between two cues, at the most natural pause that
    keeps them even: (exact words, share of the time). One scene when it fits."""
    if seconds <= limit:
        return [(text, 1.0)]
    cues = [" ".join(c) for c in split_cues(text)]
    need = [cue_seconds([c], pace()) for c in cues]
    total = sum(need)
    words = text.split()
    ends = [sum(len(c.split()) for c in cues[:k]) for k in range(len(cues) + 1)]
    cap = limit * total / seconds * 0.98
    even = total / math.ceil(total / cap)
    best: list[tuple[float, int]] = [(0.0, 0)] + [(float("inf"), 0)] * len(cues)
    for j in range(1, len(cues) + 1):
        for i in range(j - 1, -1, -1):
            took = sum(need[i:j])
            if took > cap and i < j - 1:
                break
            cost = best[i][0] + 1.0 + 2 * _break_cost(words, ends[j]) + ((took - even) / even) ** 2
            if cost < best[j][0]:
                best[j] = (cost, i)
    out: list[tuple[str, float]] = []
    j = len(cues)
    while j:
        i = best[j][1]
        out.append((" ".join(cues[i:j]), sum(need[i:j]) / total))
        j = i
    return out[::-1]


def fit_points(points: list[Any], room: float, wps: float, most: int) -> tuple[list[Any], list[dict[str, Any]]]:
    """The approved points that fit into ``room`` seconds, in their order of relevance, and those left out with the
    reason. A point is taken whole or not at all."""
    kept: list[Any] = []
    left: list[dict[str, Any]] = []
    used = 0.0
    for p in points:
        if len(kept) == most:
            break
        need = _secs(p.text, wps)
        if used + need <= room + 1e-6:
            kept.append(p)
            used += need
        else:
            left.append({"item_id": p.item_id, "reason": "TOO_LONG", "needs_s": need, "room_s": round(max(0.0, room - used), 1)})
    return kept, left


def left_out_note(left: list[dict[str, Any]]) -> tuple[str, ...]:
    return (f"left out, because the video would be too long: {', '.join(x['item_id'] for x in left)}",) if left else ()


def opening(style: str, topic: str, english: str, points: list[Any]) -> tuple[str, tuple[str, ...], int]:
    """The first words of a video, what supports them and how many points they use up (Mission 44). ``key_fact``
    opens with the first approved point itself, so it works in every language and invents nothing; it needs a second
    point to go on with. ``question`` has an approved wording in English only."""
    if style == "key_fact" and len(points) > 1:
        return points[0].text, (points[0].item_id,), 1
    if style == "question":
        return wording.line(f"What should you know about this: {topic}?", topic), ("template:hook",), 0
    return wording.line(english, topic), ("template:hook",), 0


def short_script(rt: StepRuntime, inp: ScriptInput) -> HandlerResult:
    """Hook -> one beat per approved knowledge point -> closing (-> disclosure for finance). Bounded fit: takes the
    points that fit ``max_duration_s`` in their order and records those left out; never shortens a point. HELD, with the
    sentence named, only when no approved point fits."""
    rt.use_tool("draft authoring")
    rt.use_tool("claim references")
    rt.use_tool("native format templates")
    closing = wording.line(brand_voice.say(inp.voice, "short_closing", "Save this short and revisit it before your next session."),
                           wording.closing(inp.topic))
    every, wps = list(inp.key_points), inp.words_per_second
    rest = _secs(closing, wps) + (_secs(FINANCE_DISCLAIMER, wps) if inp.financial else 0.0)
    held: tuple[str, ...] = ()
    for style in dict.fromkeys((inp.hook_style, "lesson")):  # an opening with a long fact may leave no room: plain one then
        hook, hook_support, used = opening(
            style, inp.topic, brand_voice.say(inp.voice, "short_hook", f"Quick lesson: {inp.topic}.", inp.topic), every)
        room = inp.max_duration_s - rest - _secs(hook, wps)
        points, left = fit_points(every[used:], room, wps, inp.max_points - used if inp.max_points > used else 1)
        if points:
            break
    if not points:
        shortest = min(every, key=lambda p: _secs(p.text, wps))
        points, left = [shortest], [x for x in left if x["item_id"] != shortest.item_id]
        held = (f"no approved fact fits into {inp.max_duration_s} s; the shortest, {shortest.item_id}, needs"
                f" {_secs(shortest.text, wps)} s and there are {round(max(0.0, room), 1)} s: \"{shortest.text}\"",)
    dropped = [x["item_id"] for x in reversed(left)]

    def build() -> list[ScriptBeat]:
        beats = [ScriptBeat(beat_id="b1", kind="hook", text=hook, support=hook_support,
                            est_seconds=_secs(hook, inp.words_per_second))]
        for p in points:
            beats.append(ScriptBeat(beat_id=f"b{len(beats) + 1}", kind="point", text=p.text, support=(p.item_id,),
                                    est_seconds=_secs(p.text, inp.words_per_second)))
        beats.append(ScriptBeat(beat_id=f"b{len(beats) + 1}", kind="closing", text=closing,
                                support=("template:closing",), est_seconds=_secs(closing, inp.words_per_second)))
        if inp.financial:
            beats.append(ScriptBeat(beat_id=f"b{len(beats) + 1}", kind="disclosure", text=FINANCE_DISCLAIMER,
                                    support=("policy.adr0020_financial_content",),
                                    est_seconds=_secs(FINANCE_DISCLAIMER, inp.words_per_second)))
        return beats

    beats = build()
    refs = ["mock:" + hashlib.sha256(rt.generate(f"Short script for: {inp.title}").output.encode()).hexdigest()[:16]]
    duration = round(sum(b.est_seconds for b in beats), 1)
    checks = {"fits_duration": duration <= inp.max_duration_s,
              "claims_grounded": all(b.support for b in beats),
              "standalone_value": any(b.kind == "point" for b in beats),
              "no_bait": not _bait(f"{inp.title} {hook}"),  # the packaging must not be bait (W09 gate)
              "disclosure_ok": (not inp.financial) or any(b.kind == "disclosure" for b in beats)}
    sentences = [DraftSentence(text=inp.title, support=("template:title",))]
    sentences += [DraftSentence(text=b.text, support=b.support) for b in beats]
    out = ScriptOutput(title=inp.title, beats=tuple(beats), est_duration_s=duration,
                       word_count=sum(len(b.text.split()) for b in beats), dropped_points=tuple(dropped),
                       left_out=tuple(left), checks=checks, sentences=tuple(sentences), generation_refs=tuple(refs))
    if not all(checks.values()):
        failed = tuple(k for k, v in checks.items() if not v)
        return HandlerResult(ResultStatus.HELD, out, (f"script checks failing: {failed}", *held), 0.0)
    return HandlerResult(ResultStatus.DRAFT, out, left_out_note(left), 0.6)


# ---- 2. A18 / C022 Storyboard and shot list --------------------------------------------------------
class Shot(SkillModel):
    shot_id: str
    beat_id: str
    start_s: float
    end_s: float
    layout: Literal["title_card", "text_card", "end_card", "disclosure_card"]
    on_screen_lines: tuple[str, ...]
    text_box_px: dict[str, int]  # x, y, w, h inside the frame
    visual: str
    safe_zone_ok: bool


class StoryboardInput(SkillModel):
    title: str
    beats: tuple[ScriptBeat, ...] = Field(min_length=1)
    brand_style: tuple[str, ...]
    profile: dict[str, Any]


class StoryboardOutput(SkillModel):
    destination_profile: str
    frame: dict[str, int]
    safe_area_px: dict[str, int]
    shots: tuple[Shot, ...]
    duration_s: float
    style_notes: tuple[str, ...]
    third_party_media: tuple[str, ...]
    checks: dict[str, bool]
    storyboard_sha256: str


MAX_SHOT_S = 15.0  # one scene of a Short; the cut refuses a longer one
LAYOUT = {"hook": "title_card", "point": "text_card", "closing": "end_card", "disclosure": "disclosure_card"}
FONT_PX, CHAR_W, LINE_H = 56, 0.55, 1.25  # sandbox typography for on-screen text


def storyboard(rt: StepRuntime, inp: StoryboardInput) -> HandlerResult:
    return board_for(rt, inp, "9:16", "storyboard needs a destination-specific vertical profile "
                                      "(no universal spec assumed)")


def board_for(rt: StepRuntime, inp: StoryboardInput, aspect: str, refusal: str) -> HandlerResult:
    """Shot list inside the destination's safe area. W09 needs the vertical profile, W08 the 16:9 one. A beat longer
    than one scene may last (``MAX_SHOT_S``, or the profile's ``max_segment_s``) goes on in the next scene."""
    rt.use_tool("storyboard editor")
    rt.use_tool("brand style registry")
    rt.use_tool("creative review")
    pr = inp.profile
    if pr.get("platform") != "youtube" or pr.get("aspect") != aspect:
        raise ValueError(refusal)
    W, H, sz = int(pr["width"]), int(pr["height"]), pr["safe_zone"]
    safe = {"x": sz["left_px"], "y": sz["top_px"], "w": W - sz["left_px"] - sz["right_px"],
            "h": H - sz["top_px"] - sz["bottom_px"]}
    per_line = max(8, int(safe["w"] // (FONT_PX * CHAR_W)))
    line_px = int(FONT_PX * LINE_H)
    shots: list[Shot] = []
    t = 0.0
    longest = float(pr.get("max_segment_s") or MAX_SHOT_S)
    parts: list[tuple[ScriptBeat, str, float]] = []  # beat, the words of the scene, when the scene ends
    for b in inp.beats:
        cut = scenes_of(b.text, b.est_seconds, longest)
        at = 0.0
        for n, (words, share) in enumerate(cut):
            at = b.est_seconds if n == len(cut) - 1 else at + b.est_seconds * share
            parts.append((b, words, round(t + at, 1)))
        t = round(t + b.est_seconds, 1)
    t = 0.0
    for i, (b, words, end) in enumerate(parts, start=1):
        lines = _wrap(words, per_line)
        h = len(lines) * line_px + 48
        w = min(safe["w"], max(len(x) for x in lines) * int(FONT_PX * CHAR_W) + 48)
        box = {"x": safe["x"] + (safe["w"] - w) // 2, "y": safe["y"] + max(0, (safe["h"] - h) // 2), "w": w, "h": h}
        ok = (box["x"] >= safe["x"] and box["y"] >= safe["y"] and box["x"] + box["w"] <= safe["x"] + safe["w"]
              and box["y"] + box["h"] <= safe["y"] + safe["h"] and all(len(x) <= per_line for x in lines))
        shots.append(Shot(shot_id=f"sh{i}", beat_id=b.beat_id, start_s=round(t, 1), end_s=end, layout=LAYOUT[b.kind],
                          on_screen_lines=tuple(lines), text_box_px=box,
                          visual="brand template background with icon placeholder; no third-party footage",
                          safe_zone_ok=ok))
        t = end
    checks = {"safe_zone_ok": all(s.safe_zone_ok for s in shots),
              "covers_all_beats": [k for k, _ in groupby(s.beat_id for s in shots)] == [b.beat_id for b in inp.beats],
              "every_word_shown": " ".join(x for s in shots for x in s.on_screen_lines).split()
              == [w for b in inp.beats for w in b.text.split()],
              "timeline_contiguous": all(a.end_s == b.start_s for a, b in zip(shots, shots[1:])),
              "destination_specific": True}
    body = {"profile": pr["profile_id"], "shots": [s.model_dump(mode="json") for s in shots]}
    out = StoryboardOutput(destination_profile=pr["profile_id"], frame={"width": W, "height": H}, safe_area_px=safe,
                           shots=tuple(shots), duration_s=round(t, 1),
                           style_notes=tuple(inp.brand_style[:5]) or ("no brand visual guideline on file",),
                           third_party_media=(), checks=checks, storyboard_sha256=_sha(body))
    if not all(checks.values()):
        failed = tuple(k for k, v in checks.items() if not v)
        return HandlerResult(ResultStatus.HELD, out, (f"storyboard checks failing: {failed}",), 0.0)
    return HandlerResult(ResultStatus.COMPLETED, out, (), 0.8)


# ---- 3. A19 / C051 Shorts concept and cut ----------------------------------------------------------
class CutSegment(SkillModel):
    shot_id: str
    start_s: float
    end_s: float
    transition: Literal["cut"]


class CutInput(SkillModel):
    title: str
    shots: tuple[Shot, ...] = Field(min_length=1)
    storyboard_sha256: str
    profile: dict[str, Any]


class RenderManifest(SkillModel):
    render_id: str
    adapter: Literal["mock-render-queue"]
    rendered: Literal[False]
    status: Literal["MANIFEST_ONLY"]
    container: str
    video_codec: str
    audio_codec: str
    width: int
    height: int
    aspect: str
    fps: int
    duration_s: float
    segments: tuple[CutSegment, ...]
    source_storyboard_sha256: str
    checks: dict[str, bool]
    manifest_sha256: str
    note: str
    synthetic: Literal[True]


def shorts_cut(rt: StepRuntime, inp: CutInput) -> HandlerResult:
    """Builds the cut list and checks it against the destination profile; queues nothing real."""
    rt.use_tool("video pipeline")
    rt.use_tool("render queue")
    rt.use_tool("asset repository")
    pr = inp.profile
    segs = tuple(CutSegment(shot_id=s.shot_id, start_s=s.start_s, end_s=s.end_s, transition="cut") for s in inp.shots)
    duration = round(inp.shots[-1].end_s - inp.shots[0].start_s, 1)
    g = math.gcd(int(pr["width"]), int(pr["height"]))
    checks = {"duration_ok": 0 < duration <= float(pr["max_duration_s"]),
              "aspect_ok": f"{int(pr['width']) // g}:{int(pr['height']) // g}" == pr["aspect"],
              "codec_ok": (pr["container"], pr["video_codec"], pr["audio_codec"]) == ("mp4", "h264", "aac"),
              "pacing_ok": all(1.0 <= round(s.end_s - s.start_s, 3) <= MAX_SHOT_S for s in segs)}
    body = {"profile": pr["profile_id"], "segments": [s.model_dump(mode="json") for s in segs],
            "storyboard": inp.storyboard_sha256}
    sha = _sha(body)
    out = RenderManifest(
        render_id=f"render-{sha[:16]}", adapter="mock-render-queue", rendered=False, status="MANIFEST_ONLY",
        container=pr["container"], video_codec=pr["video_codec"], audio_codec=pr["audio_codec"],
        width=int(pr["width"]), height=int(pr["height"]), aspect=pr["aspect"], fps=int(pr["fps"]), duration_s=duration,
        segments=segs, source_storyboard_sha256=inp.storyboard_sha256, checks=checks, manifest_sha256=sha,
        note="no media was rendered; a real export needs an approved render adapter and human QA of the file",
        synthetic=True)
    if not all(checks.values()):
        failed = tuple(k for k, v in checks.items() if not v)
        return HandlerResult(ResultStatus.HELD, out, (f"destination checks failing: {failed}",), 0.0)
    return HandlerResult(ResultStatus.COMPLETED, out, (), 0.8)


# ---- 4. A21 / C031 Subtitle and closed caption QA --------------------------------------------------
class Cue(SkillModel):
    index: int
    start_s: float
    end_s: float
    lines: tuple[str, ...]
    chars_per_second: float


class CaptionInput(SkillModel):
    beats: tuple[ScriptBeat, ...] = Field(min_length=1)
    shots: tuple[Shot, ...] = Field(min_length=1)
    language: Literal["en"] = "en"
    rules: dict[str, float]


class CaptionOutput(SkillModel):
    language: str
    cues: tuple[Cue, ...]
    srt: str
    audio: dict[str, str]
    checks: dict[str, bool]
    captions_sha256: str


def _ts(s: float) -> str:
    ms = int(round(s * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def _cue_times(cues: list[list[str]], window: float, rules: dict[str, float]) -> list[float]:
    """The time of each cue in a scene: first what it takes at the reading limit, then the rest by what each one needs.
    A window too short for that is shared by need, and the QA check says so."""
    need = [cue_seconds(c, pace(), rules) for c in cues]
    base = [max(float(rules["min_cue_s"]) + 0.01, len(" ".join(c)) / (0.99 * float(rules["max_chars_per_second"])))
            for c in cues]
    spare = window - sum(base)
    if spare < 0:
        return [window * n / sum(need) for n in need]
    return [b + spare * n / sum(need) for b, n in zip(base, need)]


def caption_qa(rt: StepRuntime, inp: CaptionInput) -> HandlerResult:
    """One or more cues per scene inside its window, parted at natural pauses; then readability QA. A beat may go on over
    several scenes; the words shown in them must be exactly the beat's."""
    rt.use_tool("subtitle editor")
    rt.use_tool("language glossary")
    r = inp.rules
    per_line, max_lines = int(r["max_chars_per_line"]), int(r["max_lines"])
    scenes: dict[str, list[Shot]] = {}
    for s in inp.shots:
        scenes.setdefault(s.beat_id, []).append(s)
    if set(scenes) != {b.beat_id for b in inp.beats}:
        raise ValueError("caption timing needs the scenes of every script beat and no others")
    cues: list[Cue] = []
    for b in inp.beats:
        own = scenes[b.beat_id]
        texts = [b.text] if len(own) == 1 else [" ".join(s.on_screen_lines) for s in own]
        if " ".join(texts).split() != b.text.split():
            raise ValueError(f"the scenes of {b.beat_id} do not show exactly its words")
        for shot, words in zip(own, texts):
            chunks = split_cues(words, r)
            times = _cue_times(chunks, shot.end_s - shot.start_s, r)
            t = shot.start_s
            for n, c in enumerate(chunks):
                length = len(" ".join(c))
                stop = shot.end_s if n == len(chunks) - 1 else round(t + times[n], 2)
                dur = max(0.01, stop - t)
                cues.append(Cue(index=len(cues) + 1, start_s=round(t, 2), end_s=round(stop, 2), lines=tuple(c),
                                chars_per_second=round(length / dur, 2)))
                t = stop
    srt = "\n".join(f"{c.index}\n{_ts(c.start_s)} --> {_ts(c.end_s)}\n" + "\n".join(c.lines) + "\n" for c in cues)
    checks = {"line_length_ok": all(len(x) <= per_line for c in cues for x in c.lines),
              "max_lines_ok": all(len(c.lines) <= max_lines for c in cues),
              "reading_rate_ok": all(c.chars_per_second <= r["max_chars_per_second"] for c in cues),
              "min_duration_ok": all(c.end_s - c.start_s >= r["min_cue_s"] for c in cues),
              "no_overlap_ok": all(a.end_s <= b.start_s for a, b in zip(cues, cues[1:])),
              "language_ok": inp.language == "en", "media_rights_ok": True}
    audio = {"voice": "none: no speech was synthesized (no authorized speech adapter)",
             "music": "none", "rights": "no third-party audio used"}
    out = CaptionOutput(language=inp.language, cues=tuple(cues), srt=srt, audio=audio, checks=checks,
                        captions_sha256=_sha(srt))
    if not all(checks.values()):
        failed = tuple(k for k, v in checks.items() if not v)
        fast = [" ".join(c.lines) for c in cues if c.chars_per_second > r["max_chars_per_second"]]
        return HandlerResult(ResultStatus.HELD, out, (f"caption QA failing: {failed}",
                                                      *(f"too fast to read: \"{x}\"" for x in fast[:3])), 0.0)
    return HandlerResult(ResultStatus.COMPLETED, out, (), 0.85)


# ---- 5. A20 / C056 Thumbnail controlled variants ---------------------------------------------------
class CoverVariant(SkillModel):
    variant_id: str
    headline: str
    headline_lines: tuple[str, ...]
    controlled_factor: str
    clipped: bool
    misleading_signals: tuple[str, ...]
    score: float
    eligible: bool


class CoverInput(SkillModel):
    title: str
    topic: str
    keywords: tuple[str, ...]
    brand_style: tuple[str, ...]
    profile: dict[str, Any]


class CoverOutput(SkillModel):
    variants: tuple[CoverVariant, ...]
    selected_variant_id: str | None
    selection_reason: str
    image_spec: dict[str, Any]
    checks: dict[str, bool]
    cover_sha256: str


COVER_TEMPLATES = (("{T}", "headline = topic"), ("{T}: the basics", "headline = topic + 'the basics'"),
                   ("Learn {T}", "headline = 'Learn' + topic"))
COVER_FONT_PX, COVER_MAX_LINES = 96, 3


def _shorter(topic: str, per_line: int) -> str | None:
    """The first words of a long topic that fit on the cover; it never ends on a word like "for" or "the"."""
    words = topic.split()
    for n in range(len(words) - 1, 1, -1):
        head = " ".join(words[:n]).rstrip(" ,;:-")
        if head.split()[-1].lower() in STOPWORDS:
            continue
        lines = _wrap(_cap(head), per_line)
        if len(lines) <= COVER_MAX_LINES and all(len(x) <= per_line for x in lines):
            return head
    return None


def cover_variants(rt: StepRuntime, inp: CoverInput) -> HandlerResult:
    """Controlled variants: only the headline wording changes; layout, palette and background are fixed.
    Rejects clipped or misleading headlines; the reviewer sees every variant and the reason for the pick."""
    rt.use_tool("design manifest")
    rt.use_tool("mobile preview")
    pr = inp.profile
    sz = pr["safe_zone"]
    per_line = int((int(pr["width"]) - sz["left_px"] - sz["right_px"]) // (COVER_FONT_PX * CHAR_W))
    kw = {k for k in inp.keywords if k not in STOPWORDS}
    variants: list[CoverVariant] = []
    forms = [(tmpl.format(T=inp.topic), factor) for tmpl, factor in COVER_TEMPLATES]
    if len(_wrap(_cap(inp.topic), per_line)) > COVER_MAX_LINES and (short := _shorter(inp.topic, per_line)):
        forms.append((short, "headline = first words of the topic"))  # Mission 44: a long topic is no reason to hold a piece
    for i, (said, factor) in enumerate(forms, start=1):
        head = _cap(said)
        lines = _wrap(head, per_line)
        clipped = len(lines) > COVER_MAX_LINES or any(len(x) > per_line for x in lines)
        bait = tuple(_bait(head))
        words = set(re.findall(r"[a-z0-9-]+", head.lower()))
        relevance = len(words & kw) / max(1, len(kw))
        score = round(0.7 * relevance + 0.3 * (1 - len(head) / 120), 4)
        variants.append(CoverVariant(variant_id=f"v{i}", headline=head, headline_lines=tuple(lines),
                                     controlled_factor=factor, clipped=clipped, misleading_signals=bait,
                                     score=score, eligible=not clipped and not bait))
    ok = sorted((v for v in variants if v.eligible), key=lambda v: (-v.score, v.variant_id))
    best = ok[0] if ok else None
    spec = {"canvas": {"width": int(pr["width"]), "height": int(pr["height"])}, "layout": "brand_template_centered",
            "background": "brand template (no stock, generated or third-party imagery)",
            "headline": best.headline if best else None, "font_px": COVER_FONT_PX,
            "generator": "none: specification only (no image adapter authorized)", "rendered": False,
            "synthetic": True}
    checks = {"has_eligible_variant": best is not None,
              "no_clipped_text": best is not None and not best.clipped,
              "no_misleading_imagery": best is not None and not best.misleading_signals,
              "controlled_single_factor": len({v.controlled_factor for v in variants}) == len(variants)}
    out = CoverOutput(variants=tuple(variants), selected_variant_id=best.variant_id if best else None,
                      selection_reason=(f"highest score {best.score} among {len(ok)} eligible variant(s) "
                                        "(keyword relevance 0.7, brevity 0.3); ties by variant id") if best
                      else "no eligible variant: every headline clipped or misleading",
                      image_spec=spec, checks=checks, cover_sha256=_sha(spec))
    if not all(checks.values()):
        failed = tuple(k for k, v in checks.items() if not v)
        return HandlerResult(ResultStatus.HELD, out, (f"cover checks failing: {failed}",), 0.0)
    return HandlerResult(ResultStatus.COMPLETED, out, (), 0.75)


# ---- 6. A28 / C027 Hashtag and keyword metadata ----------------------------------------------------
class MetadataInput(SkillModel):
    title: str
    topic: str
    keywords: tuple[str, ...]
    beats: tuple[ScriptBeat, ...] = Field(min_length=1)
    financial: bool
    format_limit_chars: int = Field(ge=200, le=5000)
    assets: dict[str, str]  # storyboard / render_manifest / captions / cover -> sha256
    max_rounds: int = Field(ge=0, le=3)
    long_form: bool = False  # W08: a learning video with a chapter list in the description
    chapters: tuple[dict[str, Any], ...] = ()  # W08: {title, start_s}; navigation metadata, not claims
    # Batch 5 lane C: the W08/W09 media package specification the candidate's assets must satisfy (W06 YouTube
    # attaches it; informational: the handler's asset checks are unchanged and no hash is ever filled in from it)
    media_spec: dict[str, Any] | None = None
    voice: brand_voice.HouseVoice | None = None  # Mission 45: absent for a brand that said nothing about its content


class MetadataOutput(SkillModel):
    title: str
    description: str
    hashtags: tuple[str, ...]
    payload: str
    payload_sha256: str
    assets: dict[str, str]
    rounds: tuple[dict[str, Any], ...]
    checks: dict[str, bool]
    sentences: tuple[DraftSentence, ...]


TITLE_MAX, HASHTAG_MAX = 100, 3  # sandbox configuration
#: words that only join others: nobody looks for "#per" (English and Hindi)
JOINING = frozenset(
    "about after all and any are before between but can does during each every from has have how into its more most much not off onto other out over "
    "per same should some such than that the their them then there these they this those through too under until upon very via was were when where "
    "which while who whose why will with within without would you your \u0914\u0930 \u092e\u0947\u0902 \u0932\u093f\u090f \u092a\u094d\u0930\u0924\u093f \u092f\u0939 \u0935\u0939".split())
ASSET_KEYS = ("storyboard", "render_manifest", "captions", "cover")
CHAPTER_LINE = re.compile(r"^\d{1,2}:\d{2}(:\d{2})? \S")  # "0:00 Introduction": navigation, not a claim


def clock(s: float) -> str:
    """Chapter timestamp as shown in a description: m:ss, or h:mm:ss from one hour."""
    t = int(s)
    return f"{t // 3600}:{t // 60 % 60:02d}:{t % 60:02d}" if t >= 3600 else f"{t // 60}:{t % 60:02d}"


def youtube_metadata(rt: StepRuntime, inp: MetadataInput) -> HandlerResult:
    """Publish *candidate* only (live publishing is OFF): title, description, relevant hashtags and the
    hashes of every planned asset, in one payload whose hash the reviewer and the human approve."""
    rt.use_tool("native-format templates")
    rt.use_tool("metadata validator")
    title = inp.title if len(inp.title) <= TITLE_MAX else inp.title[:TITLE_MAX].rsplit(" ", 1)[0]
    from brain_nexus.agents.central_brain.topic_choice import subject_words

    # "Leverage explained simply" is found by its subject, never by "#explained" or "#simply"
    words = [w for w in re.findall(r"[a-z0-9\u0900-\u097f]+", inp.topic.lower()) if w not in STOPWORDS and len(w) >= 3]
    topic_words = subject_words([w for w in words if w not in JOINING] or words)
    tags: list[str] = []
    for w in [k for k in inp.keywords if k in topic_words] + topic_words:
        if f"#{w}" not in tags and len(tags) < HASHTAG_MAX:
            tags.append(f"#{w}")
    points = [b for b in inp.beats if b.kind == "point"]
    intro = wording.line(brand_voice.intro(inp.voice, inp.topic, inp.long_form), inp.topic)
    heading = wording.line("Chapters:")
    chapter_lines = [f"{clock(float(c['start_s']))} {c['title']}" for c in inp.chapters]
    disclosure = "AI-assisted synthetic sandbox draft."
    rounds: list[dict[str, Any]] = []

    def render(pts: list[ScriptBeat]) -> tuple[str, str]:
        desc = intro + ("\n\n" + "\n".join([*([heading] if heading else []), *chapter_lines]) if chapter_lines else "")
        desc += "\n\n" + "\n".join(f"• {b.text}" for b in pts)
        if inp.financial:
            desc += f"\n\n_{FINANCE_DISCLAIMER}_"
        desc += f"\n\n{disclosure}"
        manifest = "\n".join(f"{k}: {inp.assets.get(k, '')}" for k in ASSET_KEYS)
        payload = (f"*{title}*\n\n{desc}\n\n{' '.join(tags)}{NARRATIVE_END}"
                   f"Asset manifest (synthetic, not rendered):\n{manifest}")
        return desc, payload

    desc, payload = render(points)
    for n in range(1, inp.max_rounds + 1):
        if len(payload) <= inp.format_limit_chars or len(points) <= 1:
            break
        dropped = points.pop()
        desc, payload = render(points)
        rounds.append({"round": n, "changes": [f"dropped point {dropped.support[0]} to fit "
                                               f"{inp.format_limit_chars} chars"], "length": len(payload)})
    checks = {"length_ok": len(payload) <= inp.format_limit_chars, "title_length_ok": len(title) <= TITLE_MAX,
              "hashtags_relevant": all(t[1:] in topic_words for t in tags),
              "hashtag_count_ok": 0 < len(tags) <= HASHTAG_MAX, "no_links": "http" not in payload,
              "disclaimer_ok": (not inp.financial) or FINANCE_DISCLAIMER in payload,
              "assets_complete": all(re.fullmatch(r"[0-9a-f]{64}", inp.assets.get(k, "")) for k in ASSET_KEYS)}
    if inp.long_form:  # YouTube-style chapter list (sandbox rule set; verify before a real upload)
        checks["chapters_ok"] = (len(chapter_lines) >= 3 and chapter_lines[0].startswith("0:00 ")
                                 and all(CHAPTER_LINE.match(x) for x in chapter_lines))
    sentences = [DraftSentence(text=title, support=("template:title",)),
                 DraftSentence(text=intro, support=("template:intro",)),
                 DraftSentence(text=disclosure, support=("template:disclosure",))]
    if chapter_lines and heading:
        sentences.append(DraftSentence(text=heading, support=("template:chapters",)))
    sentences += [DraftSentence(text=b.text, support=b.support) for b in points]
    if inp.financial:
        sentences.append(DraftSentence(text=FINANCE_DISCLAIMER, support=("policy.adr0020_financial_content",)))
    out = MetadataOutput(title=title, description=desc, hashtags=tuple(tags), payload=payload,
                         payload_sha256=_sha(payload), assets={k: inp.assets.get(k, "") for k in ASSET_KEYS},
                         rounds=tuple(rounds), checks=checks, sentences=tuple(sentences))
    if not all(checks.values()):
        failed = tuple(k for k, v in checks.items() if not v)
        return HandlerResult(ResultStatus.HELD, out, (f"metadata checks failing: {failed}",), 0.0)
    return HandlerResult(ResultStatus.COMPLETED, out, (), 0.8)


# ---- 7. A22 / C039 Creative final inspection -------------------------------------------------------
class CreativeQAInput(SkillModel):
    payload: str
    payload_sha256: str
    sentences: tuple[DraftSentence, ...]
    financial: bool
    regulated: bool
    format_limit_chars: int
    author_role: str
    reviewer_role: str
    upstream_checks: dict[str, dict[str, bool]]  # storyboard / render / captions / cover / metadata
    caption_cue_count: int
    source_refs: dict[str, str]
    platform: str = ""
    policy_rules: tuple[dict[str, Any], ...] = ()  # brand's current versioned policy (W26)


class CreativeQAOutput(SkillModel):
    decision: Literal["HOLD_FOR_HUMAN_APPROVAL", "BLOCKED"]
    asset_sha256: str
    claims: tuple[dict[str, Any], ...]
    findings: tuple[dict[str, str], ...]
    defects: tuple[dict[str, str], ...]
    accessibility: dict[str, bool]
    provenance: dict[str, Any]
    requires_qualified_human: bool
    summary: str


def creative_final_inspection(rt: StepRuntime, inp: CreativeQAInput) -> HandlerResult:
    """Read-only inspection of the whole package. Critical defects block before compliance review
    (W09 gate); otherwise the exact payload hash is held for a human, never approved here."""
    rt.use_tool("read-only media preview")
    rt.use_tool("spec validators")
    rt.use_tool("defect registry")
    if inp.author_role == inp.reviewer_role:
        raise PermissionError("creator cannot review its own output (R16-02)")
    if _sha(inp.payload) != inp.payload_sha256:
        raise ValueError("payload does not match the hash under review")
    narrative = inp.payload.split(NARRATIVE_END, 1)[0]
    support = {s.text: s.support for s in inp.sentences}
    claims = claim_ledger(narrative.replace("*", "").replace("_", ""),
                          {k.strip("*_• "): v for k, v in support.items()})
    claims = [c for c in claims if not c.statement.startswith("#")  # hashtag line is metadata, not a claim
              and not CHAPTER_LINE.match(c.statement)]  # W08 chapter timestamps are navigation metadata
    findings = [f.as_dict() for f in content_policy(narrative, financial=inp.financial,
                                                     max_chars=inp.format_limit_chars)]
    findings += [f.as_dict() for f in brand_policy_findings(
        narrative, inp.policy_rules, inp.platform, source_refs=tuple(sorted(set(inp.source_refs.values()))))]
    for c in claims:
        if c.status == "PROHIBITED":
            findings.append({"rule": "claim_prohibited", "severity": "BLOCK", "detail": c.statement[:80]})
        elif c.status == "UNSUPPORTED":
            findings.append({"rule": "claim_unsupported", "severity": "HOLD", "detail": c.statement[:80]})
    defects = [{"component": comp, "check": k, "severity": "CRITICAL"}
               for comp, chk in sorted(inp.upstream_checks.items()) for k, ok in sorted(chk.items()) if not ok]
    for comp in ("storyboard", "render", "captions", "cover", "metadata"):
        if comp not in inp.upstream_checks:
            defects.append({"component": comp, "check": "present", "severity": "CRITICAL"})
    access = {"captions_present": inp.caption_cue_count > 0,
              "captions_readable": all(inp.upstream_checks.get("captions", {}).values()) and
              bool(inp.upstream_checks.get("captions")),
              "on_screen_text_in_safe_zone": bool(inp.upstream_checks.get("storyboard", {}).get("safe_zone_ok"))}
    for k, ok in access.items():
        if not ok:
            defects.append({"component": "accessibility", "check": k, "severity": "CRITICAL"})
    findings.append({"rule": "media_not_rendered", "severity": "INFO",
                     "detail": "manifest-only package: a human must inspect a real render before any publication"})
    blocked = bool(defects) or any(f["severity"] == "BLOCK" for f in findings)
    refs = sorted({r for c in claims for r in c.support})
    provenance = {"asset_sha256": inp.payload_sha256,
                  "origin": "sandbox templates + approved brand knowledge; media specs only (nothing rendered)",
                  "ai_disclosure": "AI-assisted synthetic sandbox draft", "third_party_media": [],
                  "source_refs": [{"item_id": r, "source_ref": inp.source_refs.get(r, "unknown")} for r in refs],
                  "independent_evidence": "none: brand knowledge is not independent evidence (QA501-Q06-02)"}
    material = [c for c in claims if c.status != "NO_MATERIAL_CLAIM"]
    summary = (f"{len(material)} material claims typed (brand knowledge only, none independently verified); "
               f"{len(defects)} critical defect(s). "
               + ("BLOCKED before compliance review." if blocked else "Held for human approval of the exact hash."))
    out = CreativeQAOutput(decision="BLOCKED" if blocked else "HOLD_FOR_HUMAN_APPROVAL",
                           asset_sha256=inp.payload_sha256, claims=tuple(c.as_dict() for c in claims),
                           findings=tuple(findings), defects=tuple(defects), accessibility=access,
                           provenance=provenance, requires_qualified_human=inp.regulated or inp.financial,
                           summary=summary)
    if blocked:
        reasons = [f"{d['component']}.{d['check']}" for d in defects]
        reasons += [f["detail"] for f in findings if f["severity"] == "BLOCK"]
        return HandlerResult(ResultStatus.HELD, out, tuple(reasons), 0.9)
    return HandlerResult(ResultStatus.NEEDS_REVIEW, out, (), 0.8)


def _t(name: str) -> str:
    return f"test_cb_video_skills::{name}"


W09 = frozenset({"W09"})
YT = frozenset({"YouTube"})
VIDEO_IMPLEMENTATIONS: tuple[Implementation, ...] = (
    Implementation("A15", "C021", W09, ScriptInput, ScriptOutput,
                   frozenset({"draft authoring", "claim references", "native format templates"}), short_script,
                   (_t("test_script_grounded_and_timed"), _t("test_script_drops_points_to_fit"),
                    _t("test_script_holds_on_bait_title")), "1.0.0-sandbox"),
    Implementation("A18", "C022", W09, StoryboardInput, StoryboardOutput,
                   frozenset({"storyboard editor", "brand style registry", "creative review"}), storyboard,
                   (_t("test_storyboard_safe_zones_and_timeline"), _t("test_storyboard_refuses_generic_profile")),
                   "1.0.0-sandbox", uses_provider=False),
    Implementation("A19", "C051", W09, CutInput, RenderManifest,
                   frozenset({"render queue", "video pipeline", "asset repository"}), shorts_cut,
                   (_t("test_cut_manifest_checks_destination"), _t("test_cut_holds_when_too_long")),
                   "1.0.0-sandbox", platforms=YT, uses_provider=False),
    Implementation("A21", "C031", W09, CaptionInput, CaptionOutput,
                   frozenset({"subtitle editor", "language glossary"}), caption_qa,
                   (_t("test_captions_readable_and_timed"), _t("test_captions_hold_on_fast_reading")),
                   "1.0.0-sandbox", uses_provider=False),
    Implementation("A20", "C056", W09, CoverInput, CoverOutput,
                   frozenset({"design manifest", "mobile preview"}), cover_variants,
                   (_t("test_cover_variants_select_eligible"), _t("test_cover_rejects_misleading_and_clipped")),
                   "1.0.0-sandbox", platforms=YT, uses_provider=False),
    Implementation("A28", "C027", W09, MetadataInput, MetadataOutput,
                   frozenset({"native-format templates", "metadata validator"}), youtube_metadata,
                   (_t("test_metadata_candidate_binds_assets"), _t("test_metadata_hashtags_relevant_only")),
                   "1.0.0-sandbox", uses_provider=False),
    Implementation("A22", "C039", W09, CreativeQAInput, CreativeQAOutput,
                   frozenset({"read-only media preview", "spec validators", "defect registry"}),
                   creative_final_inspection,
                   (_t("test_creative_qa_holds_for_human"), _t("test_creative_qa_blocks_critical_defects"),
                    _t("test_creative_qa_rejects_self_review_and_tamper")), "1.0.0-sandbox", uses_provider=False),
)

__all__ = ["VIDEO_IMPLEMENTATIONS", "SHORTS_PROFILE", "CAPTION_RULES", "NARRATIVE_END", "ASSET_KEYS", "board_for",
           "clock", "CHAPTER_LINE"]
