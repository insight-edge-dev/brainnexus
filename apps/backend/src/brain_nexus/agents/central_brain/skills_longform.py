"""Sandbox implementations for W08 "Long-form YouTube video production" (specifications only).

Seven steps in the spec's order, on the same seven roles as W09 Shorts. Two capabilities are new and
long-form specific; the other five are W08 variants of the W09 handlers (same code, long-form inputs):

| Step | Role | Capability | Output (spec wording) |
|---|---|---|---|
| 1 | A15 Writing & Scripting | C058 Chapters and timestamps (new) | script with timing, chapters and claims |
| 2 | A18 Creative Director | C022 Storyboard and shot list (W08 variant) | approved storyboard (16:9 safe area) |
| 3 | A19 Video Production | C052 Long-form video (new) | versioned long video: render manifest + chapter markers |
| 4 | A21 Audio & Localization | C031 Subtitle and caption QA (W08 variant) | audio and captions bundle (SRT; no voice) |
| 5 | A20 Visual Design | C056 Thumbnail controlled variants (W08 variant) | verified thumbnail candidates (16:9) |
| 6 | A28 Platform Adaptation | C027 Hashtag and keyword metadata (W08 variant) | YouTube ready package with a chapter list |
| 7 | A22 Creative Quality | C039 Creative final inspection (W08 variant) | QA report -> human approval (never automatic) |

Nothing is rendered, voiced, uploaded or published. Narration comes only from approved brand knowledge:
when it is too thin for a video longer than the Shorts maximum, the script step holds (use W09 instead)
rather than padding the video with invented material. ``LONGFORM_PROFILE``, ``THUMBNAIL_PROFILE`` and
``CHAPTER_RULES`` are sandbox planning configuration, not statements of any platform's current rules.
"""

from __future__ import annotations

import hashlib
import math
from typing import Any, Literal

from pydantic import Field

from brain_nexus.agents.central_brain import brand_voice, wording
from brain_nexus.agents.central_brain.compliance import FINANCE_DISCLAIMER
from brain_nexus.agents.central_brain.contracts import ResultStatus
from brain_nexus.agents.central_brain.registry import Implementation
from brain_nexus.agents.central_brain.skill_base import DraftSentence, HandlerResult, SkillModel, StepRuntime
from brain_nexus.agents.central_brain.skills_video import (
    CaptionInput,
    CaptionOutput,
    CoverInput,
    CoverOutput,
    CreativeQAInput,
    CreativeQAOutput,
    CutSegment,
    MetadataInput,
    MetadataOutput,
    RenderManifest,
    ScriptBeat,
    Shot,
    StoryboardInput,
    StoryboardOutput,
    _bait,
    _secs,
    _sha,
    board_for,
    caption_qa,
    clock,
    cover_variants,
    creative_final_inspection,
    fit_points,
    left_out_note,
    opening,
    pace,
    youtube_metadata,
)

LONGFORM_PROFILE: dict[str, Any] = {
    "profile_id": "sandbox.youtube_longform.v1", "platform": "youtube", "width": 1920, "height": 1080,
    "aspect": "16:9", "fps": 30, "container": "mp4", "video_codec": "h264", "audio_codec": "aac",
    "min_duration_s": 61, "max_duration_s": 1800, "max_segment_s": 30,
    "safe_zone": {"top_px": 60, "bottom_px": 160, "left_px": 96, "right_px": 96},
    "note": "sandbox configuration; verify against the platform's current published rules before a real render",
}
THUMBNAIL_PROFILE: dict[str, Any] = {
    "profile_id": "sandbox.youtube_thumbnail_16x9.v1", "platform": "youtube", "width": 1280, "height": 720,
    "aspect": "16:9", "safe_zone": {"top_px": 40, "bottom_px": 120, "left_px": 64, "right_px": 220},
    "note": "bottom-right kept clear for the duration overlay (sandbox assumption)",
}
CHAPTER_RULES: dict[str, int] = {"min_chapters": 3, "min_chapter_s": 10, "first_at_s": 0}


# ---- 1. A15 / C058 Chapters and timestamps: script with timing, chapters and claims ----------------
class ChapterPoint(SkillModel):
    item_id: str
    title: str = Field(min_length=1, max_length=120)
    text: str = Field(min_length=1)


class Chapter(SkillModel):
    chapter_id: str
    title: str
    start_s: float
    end_s: float
    beat_ids: tuple[str, ...]


class LongScriptInput(SkillModel):
    title: str = Field(min_length=1, max_length=200)
    topic: str = Field(min_length=1)
    points: tuple[ChapterPoint, ...] = Field(min_length=1)
    financial: bool
    platform: str
    profile: dict[str, Any]
    chapter_rules: dict[str, int]
    words_per_second: float = Field(default_factory=pace, ge=1.5, le=4.0)
    hook_style: Literal["lesson", "question", "key_fact"] = "lesson"  # Mission 44: the brand's approved learning
    voice: brand_voice.HouseVoice | None = None  # Mission 45: absent for a brand that said nothing about its content


class LongScriptOutput(SkillModel):
    title: str
    beats: tuple[ScriptBeat, ...]
    chapters: tuple[Chapter, ...]
    est_duration_s: float
    word_count: int
    dropped_points: tuple[str, ...]
    left_out: tuple[dict[str, Any], ...] = ()
    merged_chapters: tuple[str, ...]
    checks: dict[str, bool]
    sentences: tuple[DraftSentence, ...]
    generation_refs: tuple[str, ...]


OVERVIEW = "We cover {n} part{s}, with chapters to jump between them."


def longform_script(rt: StepRuntime, inp: LongScriptInput) -> HandlerResult:
    """Introduction -> one chapter per approved knowledge point -> recap (+ disclosure for finance).
    Chapters shorter than the minimum are merged into a neighbour (never padded). Too long: the last
    points are dropped. Too short for long form: HELD (nothing is invented to reach a length)."""
    rt.use_tool("draft authoring")
    rt.use_tool("claim references")
    rt.use_tool("native format templates")
    pr, rules = inp.profile, inp.chapter_rules
    # the first point stays a chapter: a long video may open with what it explains later
    hook, hook_support, _ = opening(inp.hook_style, inp.topic, brand_voice.say(
        inp.voice, "long_hook", f"In this video: {inp.topic}, explained step by step.", inp.topic), list(inp.points))
    closing = wording.line(brand_voice.say(inp.voice, "long_closing", "That is the recap. Revisit each chapter before your next session."),
                           wording.closing(inp.topic))
    # Mission 44: a Hindi video names its first and last chapter with the engine's own labels, else with the topic
    first, last = wording.line("Introduction", wording.label("intro") or inp.topic), wording.line("Recap", wording.label("summary") or inp.topic)
    joined = wording.line(" and ", " · ")
    wps = inp.words_per_second
    fixed = [hook, closing, *([] if wording.hindi() else [OVERVIEW.format(n=len(inp.points), s="s")]),
             *([FINANCE_DISCLAIMER] if inp.financial else [])]
    room = float(pr["max_duration_s"]) - sum(_secs(x, wps) for x in fixed)
    points, left = fit_points(list(inp.points), room, wps, len(inp.points))
    held: tuple[str, ...] = ()
    if not points:
        shortest = min(inp.points, key=lambda p: _secs(p.text, wps))
        points, left = [shortest], [x for x in left if x["item_id"] != shortest.item_id]
        held = (f"no approved fact fits into {pr['max_duration_s']} s; the shortest, {shortest.item_id}, needs"
                f" {_secs(shortest.text, wps)} s: \"{shortest.text}\"",)
    dropped = [x["item_id"] for x in reversed(left)]

    def build() -> tuple[list[ScriptBeat], list[tuple[str, list[str]]]]:
        beats: list[ScriptBeat] = []
        groups: list[tuple[str, list[str]]] = []

        def add(kind: str, text: str, support: tuple[str, ...]) -> str:
            bid = f"b{len(beats) + 1}"
            beats.append(ScriptBeat(beat_id=bid, kind=kind, text=text, support=support,
                                    est_seconds=_secs(text, inp.words_per_second)))
            return bid

        ov = OVERVIEW.format(n=len(points), s="s" if len(points) != 1 else "")
        groups.append((first, [add("hook", hook, hook_support),
                               *([] if wording.hindi() else [add("hook", ov, ("template:overview",))])]))
        for p in points:
            groups.append((p.title, [add("point", p.text, (p.item_id,))]))
        recap = [add("closing", closing, ("template:closing",))]
        if inp.financial:
            recap.append(add("disclosure", FINANCE_DISCLAIMER, ("policy.adr0020_financial_content",)))
        groups.append((last, recap))
        return beats, groups

    beats, groups = build()
    secs = {b.beat_id: b.est_seconds for b in beats}
    # merge chapters below the minimum length into the previous one (the introduction into the next);
    # the surviving chapter's title names both parts, so no point disappears from the chapter list
    merged: list[str] = []
    chapters_raw: list[list[Any]] = [[t, ids] for t, ids in groups]
    i = 0
    while i < len(chapters_raw):
        dur = sum(secs[b] for b in chapters_raw[i][1])
        if dur < rules["min_chapter_s"] and len(chapters_raw) > 1:
            merged.append(chapters_raw[i][0])
            if i == 0:
                chapters_raw[1][1] = chapters_raw[0][1] + chapters_raw[1][1]
                chapters_raw[1][0] = f"{chapters_raw[0][0]}: {chapters_raw[1][0]}"  # "Introduction: <point>"
            else:
                chapters_raw[i - 1][1] = chapters_raw[i - 1][1] + chapters_raw[i][1]
                part = "recap" if chapters_raw[i][0] == "Recap" else chapters_raw[i][0]  # point titles kept as written
                chapters_raw[i - 1][0] = f"{chapters_raw[i - 1][0]}{joined}{part}"
            chapters_raw.pop(i)
            i = max(0, i - 1)
            continue
        i += 1
    chapters: list[Chapter] = []
    t = 0.0
    for n, (title, ids) in enumerate(chapters_raw, start=1):
        end = round(t + sum(secs[b] for b in ids), 1)
        chapters.append(Chapter(chapter_id=f"ch{n}", title=title[:120], start_s=round(t, 1), end_s=end,
                                beat_ids=tuple(ids)))
        t = end
    duration = round(t, 1)
    gen = rt.generate(f"Long-form script for: {inp.title}")
    refs = ["mock:" + hashlib.sha256(gen.output.encode()).hexdigest()[:16]]
    checks = {"long_enough": duration >= float(pr["min_duration_s"]),
              "fits_duration": duration <= float(pr["max_duration_s"]),
              "chapter_count_ok": len(chapters) >= rules["min_chapters"],
              "first_chapter_at_zero": bool(chapters) and chapters[0].start_s == float(rules["first_at_s"]),
              "chapter_length_ok": all(c.end_s - c.start_s >= rules["min_chapter_s"] for c in chapters),
              "claims_grounded": all(b.support for b in beats),
              "standalone_value": any(b.kind == "point" for b in beats),
              "no_bait": not _bait(f"{inp.title} {hook}"),
              "disclosure_ok": (not inp.financial) or any(b.kind == "disclosure" for b in beats)}
    sentences = [DraftSentence(text=inp.title, support=("template:title",))]
    sentences += [DraftSentence(text=b.text, support=b.support) for b in beats]
    out = LongScriptOutput(title=inp.title, beats=tuple(beats), chapters=tuple(chapters), est_duration_s=duration,
                           word_count=sum(len(b.text.split()) for b in beats), dropped_points=tuple(dropped),
                           left_out=tuple(left), merged_chapters=tuple(merged), checks=checks, sentences=tuple(sentences),
                           generation_refs=tuple(refs))
    if not checks["long_enough"]:
        return HandlerResult(ResultStatus.HELD, out, (
            f"approved brand knowledge supports only {duration} s of narration; a long-form video needs at least "
            f"{pr['min_duration_s']} s: add approved knowledge or plan a W09 Short (nothing is invented to fill time)",),
            0.0)
    if not checks["chapter_count_ok"]:
        return HandlerResult(ResultStatus.HELD, out, (
            f"approved brand knowledge gives only {len(chapters)} chapter(s) of at least {rules['min_chapter_s']} s "
            f"after merging short parts; a chaptered long-form video needs {rules['min_chapters']}: add fuller "
            "approved knowledge or plan a W09 Short (nothing is invented to fill chapters)",), 0.0)
    if not all(checks.values()):
        failed = tuple(k for k, v in checks.items() if not v)
        return HandlerResult(ResultStatus.HELD, out, (f"script checks failing: {failed}", *held), 0.0)
    return HandlerResult(ResultStatus.DRAFT, out, left_out_note(left), 0.6)


# ---- 2. A18 / C022 (W08 variant) storyboard on the 16:9 profile ------------------------------------
def longform_storyboard(rt: StepRuntime, inp: StoryboardInput) -> HandlerResult:
    return board_for(rt, inp, "16:9", "long-form storyboard needs the destination-specific 16:9 profile "
                                      "(no universal spec assumed)")


# ---- 3. A19 / C052 Long-form video: versioned render manifest with chapter markers -----------------
class LongCutInput(SkillModel):
    title: str
    shots: tuple[Shot, ...] = Field(min_length=1)
    storyboard_sha256: str
    chapters: tuple[Chapter, ...] = Field(min_length=1)
    profile: dict[str, Any]
    version: int = Field(default=1, ge=1)


class LongRenderManifest(RenderManifest):
    version: int
    chapter_markers: tuple[dict[str, Any], ...]


def longform_cut(rt: StepRuntime, inp: LongCutInput) -> HandlerResult:
    """Cut list + chapter markers checked against the 16:9 profile. A content correction is a new version
    whose hash differs, so any approval of the old hash no longer matches (W08 exception rule)."""
    rt.use_tool("video pipeline")
    rt.use_tool("render queue")
    rt.use_tool("asset repository")
    pr = inp.profile
    segs = tuple(CutSegment(shot_id=s.shot_id, start_s=s.start_s, end_s=s.end_s, transition="cut") for s in inp.shots)
    duration = round(inp.shots[-1].end_s - inp.shots[0].start_s, 1)
    g = math.gcd(int(pr["width"]), int(pr["height"]))
    markers = tuple({"chapter_id": c.chapter_id, "title": c.title, "at_s": c.start_s, "timestamp": clock(c.start_s)}
                    for c in inp.chapters)
    checks = {"duration_ok": float(pr["min_duration_s"]) <= duration <= float(pr["max_duration_s"]),
              "aspect_ok": f"{int(pr['width']) // g}:{int(pr['height']) // g}" == pr["aspect"] == "16:9",
              "codec_ok": (pr["container"], pr["video_codec"], pr["audio_codec"]) == ("mp4", "h264", "aac"),
              "pacing_ok": all(1.0 <= s.end_s - s.start_s <= float(pr["max_segment_s"]) for s in segs),
              "chapters_inside_timeline": all(0 <= m["at_s"] < duration for m in markers)
              and markers[0]["at_s"] == 0}
    body = {"profile": pr["profile_id"], "version": inp.version, "segments": [s.model_dump(mode="json") for s in segs],
            "chapters": list(markers), "storyboard": inp.storyboard_sha256}
    sha = _sha(body)
    out = LongRenderManifest(
        render_id=f"render-{sha[:16]}", adapter="mock-render-queue", rendered=False, status="MANIFEST_ONLY",
        container=pr["container"], video_codec=pr["video_codec"], audio_codec=pr["audio_codec"],
        width=int(pr["width"]), height=int(pr["height"]), aspect=pr["aspect"], fps=int(pr["fps"]), duration_s=duration,
        segments=segs, source_storyboard_sha256=inp.storyboard_sha256, checks=checks, manifest_sha256=sha,
        note=("no media was rendered; a render timeout would resume from this stage output; a real export needs an "
              "approved render adapter and human QA of the file"), synthetic=True, version=inp.version,
        chapter_markers=markers)
    if not all(checks.values()):
        failed = tuple(k for k, v in checks.items() if not v)
        return HandlerResult(ResultStatus.HELD, out, (f"destination checks failing: {failed}",), 0.0)
    return HandlerResult(ResultStatus.COMPLETED, out, (), 0.8)


def _t(name: str) -> str:
    return f"test_cb_longform_skills::{name}"


W08 = frozenset({"W08"})
YT = frozenset({"YouTube"})
LONGFORM_IMPLEMENTATIONS: tuple[Implementation, ...] = (
    Implementation("A15", "C058", W08, LongScriptInput, LongScriptOutput,
                   frozenset({"draft authoring", "claim references", "native format templates"}), longform_script,
                   (_t("test_longform_script_chapters_and_timing"),
                    _t("test_longform_script_merges_short_chapters_and_holds_when_thin")), "1.0.0-sandbox",
                   platforms=YT),
    Implementation("A18", "C022", W08, StoryboardInput, StoryboardOutput,
                   frozenset({"storyboard editor", "brand style registry", "creative review"}), longform_storyboard,
                   (_t("test_longform_storyboard_uses_16x9_safe_area"),), "1.0.0-sandbox", uses_provider=False),
    Implementation("A19", "C052", W08, LongCutInput, LongRenderManifest,
                   frozenset({"render queue", "video pipeline", "asset repository"}), longform_cut,
                   (_t("test_longform_cut_manifest_chapters_and_versions"),), "1.0.0-sandbox", platforms=YT,
                   uses_provider=False),
    Implementation("A21", "C031", W08, CaptionInput, CaptionOutput,
                   frozenset({"subtitle editor", "language glossary"}), caption_qa,
                   (_t("test_longform_chain_captions_cover_metadata_and_qa"),), "1.0.0-sandbox", uses_provider=False),
    Implementation("A20", "C056", W08, CoverInput, CoverOutput,
                   frozenset({"design manifest", "mobile preview"}), cover_variants,
                   (_t("test_longform_chain_captions_cover_metadata_and_qa"),), "1.0.0-sandbox", platforms=YT,
                   uses_provider=False),
    Implementation("A28", "C027", W08, MetadataInput, MetadataOutput,
                   frozenset({"native-format templates", "metadata validator"}), youtube_metadata,
                   (_t("test_longform_metadata_lists_chapters"),), "1.0.0-sandbox", uses_provider=False),
    Implementation("A22", "C039", W08, CreativeQAInput, CreativeQAOutput,
                   frozenset({"read-only media preview", "spec validators", "defect registry"}),
                   creative_final_inspection,
                   (_t("test_longform_chain_captions_cover_metadata_and_qa"),), "1.0.0-sandbox", uses_provider=False),
)

__all__ = ["LONGFORM_IMPLEMENTATIONS", "LONGFORM_PROFILE", "THUMBNAIL_PROFILE", "CHAPTER_RULES", "LongScriptOutput"]
