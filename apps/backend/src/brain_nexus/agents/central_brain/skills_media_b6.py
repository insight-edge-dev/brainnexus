"""Batch 6 lane D: creative and multimedia capabilities (sandbox, pre-T00).

Six (role, capability) handlers on the ``brain_nexus.media`` primitives. Deterministic code only; no handler calls a
provider (``uses_provider=False``), renders video/audio, or publishes. Each is registered for the spec workflows it
is mapped to; the planner keeps the existing W08/W09/W10/W12/W26 step routes unchanged with explicit step pins
(see the Batch 6 lane D block at the end of ``planner.py``): these are registered, tested and authorized pairs that
no workflow plan routes to today; ``/sandbox/v1/creative`` exposes the same ``brain_nexus.media`` primitives.

| Role | Capability | Workflows | Output |
|---|---|---|---|
| A19 Video Production | C028 Video edit pacing | W08, W09 | deterministic composition manifest + pacing report |
| A20 Visual Design | C025 Thumbnail concept selection | W08, W09, W10 | concept checks, rights gate, selection, PNG layout hash |
| A21 Audio & Localization | C029 Audio quality and voice | W08, W09 | voiceover request spec (gateway only) + measured audio QA |
| A21 Audio & Localization | C032 Localization | W08, W09 | localized SRT/VTT from human translations; glossary checks |
| A22 Creative Quality | C063 Video encoding and playback QA | W08, W09 | container/codec/frame/duration QA vs PROPOSED profile |
| A43 Content & Rights | C030 Music and sound effects clearance | W10, W26 | per-asset licence decision; unknown => BLOCKED |

Not implemented (exact missing dependency in ``docs/sandbox/B6_D_media.md``): A19 C053 / C080 / C090,
A20 C081 / C082 / C083 / C115.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any, Literal

from pydantic import Field

from brain_nexus.agents.central_brain.contracts import ResultStatus
from brain_nexus.agents.central_brain.registry import Implementation
from brain_nexus.agents.central_brain.skill_base import HandlerResult, SkillModel, StepRuntime
from brain_nexus.agents.central_brain.skills_video import COVER_FONT_PX, COVER_MAX_LINES, _bait
from brain_nexus.media import preview, provider_tasks, subtitles, timeline, validation
from brain_nexus.media.inspect import MediaInfo
from brain_nexus.media.loudness import LoudnessRecord  # final mission fm-4-media
from brain_nexus.media.rights import Provenance, rights_decision

Fmt = Literal["short_video", "long_video"]
CHAR_W = 0.55  # same average glyph width assumption as skills_video


def _t(name: str) -> str:
    return f"test_media_b6_skills::{name}"


# ---- A19 C028 Video edit pacing ------------------------------------------------------------------------------
class PacingInput(SkillModel):
    storyboard: timeline.Storyboard
    rules: timeline.PacingRules = timeline.PacingRules()
    voice_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    captions_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


class PacingOutput(SkillModel):
    manifest: dict[str, Any]
    pacing: dict[str, Any]
    suggestions: tuple[str, ...]
    rendered: Literal[False] = False
    synthetic: Literal[True] = True


def edit_pacing(rt: StepRuntime, inp: PacingInput) -> HandlerResult:
    rt.use_tool("video pipeline")
    m = timeline.composition_manifest(inp.storyboard, captions_sha256=inp.captions_sha256,
                                      voice_sha256=inp.voice_sha256)
    rep = timeline.pacing_report(m, inp.rules)
    sug = []
    for i in rep["issues"]:
        sug.append({"shot_too_short": f"{i['scene_id']}: extend to >= {inp.rules.min_shot_ms}ms or merge",
                    "shot_too_long": f"{i['scene_id']}: split or trim to <= {inp.rules.max_shot_ms}ms",
                    "slow_hook": f"{i['scene_id']}: open within {inp.rules.hook_max_ms}ms",
                    "monotone_rhythm": f"{i['scene_id']}: vary shot length"}[i["issue"]])
    out = PacingOutput(manifest=m, pacing=rep, suggestions=tuple(sug))
    if rep["issues"]:
        return HandlerResult(ResultStatus.NEEDS_REVIEW, out, (f"{len(rep['issues'])} pacing issue(s)",), 0.5)
    return HandlerResult(ResultStatus.COMPLETED, out, ("manifest only: nothing rendered",), 0.8)


# ---- A20 C025 Thumbnail concept selection ------------------------------------------------------------------
class ThumbnailConcept(SkillModel):
    concept_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,31}$")
    headline: str = Field(min_length=1, max_length=120)
    imagery: Literal["brand_template", "scene_still", "stored_asset"] = "brand_template"
    asset_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    provenance: Provenance | None = None
    keywords: tuple[str, ...] = ()


class ConceptInput(SkillModel):
    format: Fmt
    use: str = "youtube"
    as_of: str
    concepts: tuple[ThumbnailConcept, ...] = Field(min_length=1, max_length=12)


class ConceptVerdict(SkillModel):
    concept_id: str
    lines: tuple[str, ...]
    clipped: bool
    misleading_signals: tuple[str, ...]
    rights: dict[str, Any] | None
    score: float
    eligible: bool


class ConceptOutput(SkillModel):
    profile_id: str
    profile_status: Literal["PROPOSED"]
    verdicts: tuple[ConceptVerdict, ...]
    selected_concept_id: str | None
    selection_reason: str
    layout_preview_sha256: str
    layout_preview: Literal["png wireframe (no text/imagery), rendered locally"] = \
        "png wireframe (no text/imagery), rendered locally"
    final_thumbnail_rendered: Literal[False] = False
    synthetic: Literal[True] = True


def _wrap(text: str, per_line: int) -> list[str]:
    lines, cur = [], ""
    for w in text.split():
        cand = f"{cur} {w}".strip()
        if len(cand) > per_line and cur:
            lines.append(cur)
            cur = w
        else:
            cur = cand
    return lines + ([cur] if cur else [])


def concept_selection(rt: StepRuntime, inp: ConceptInput) -> HandlerResult:
    rt.use_tool("design manifest")
    rt.use_tool("mobile preview")
    from brain_nexus.agents.central_brain.youtube_profiles import PROPOSED_YOUTUBE_CREATIVE_PROFILES

    prof = PROPOSED_YOUTUBE_CREATIVE_PROFILES[inp.format]
    th, sz = prof.thumbnail, prof.thumbnail["safe_zone"]
    per_line = int((int(th["width"]) - sz["left_px"] - sz["right_px"]) // (COVER_FONT_PX * CHAR_W))
    verdicts = []
    for c in inp.concepts:
        lines = _wrap(c.headline, per_line)
        clipped = len(lines) > COVER_MAX_LINES or any(len(x) > per_line for x in lines)
        bait = tuple(_bait(c.headline))
        rights = None
        if c.imagery != "brand_template":
            d = rights_decision(c.asset_sha256 or "0" * 64, c.provenance, use=inp.use, as_of=inp.as_of)
            rights = d.model_dump()
            if c.asset_sha256 is None:
                rights["reasons"] = (*rights["reasons"], "imagery asset not stored")
                rights["publishable"], rights["status"] = False, "BLOCKED"
        kw = {k.lower() for k in c.keywords}
        words = set(re.findall(r"[a-z0-9-]+", c.headline.lower()))
        score = round(0.6 * (len(words & kw) / max(1, len(kw))) + 0.4 * (1 - len(c.headline) / 120), 4)
        ok = not clipped and not bait and (rights is None or rights["publishable"])
        verdicts.append(ConceptVerdict(concept_id=c.concept_id, lines=tuple(lines), clipped=clipped,
                                       misleading_signals=bait, rights=rights, score=score, eligible=ok))
    elig = sorted((v for v in verdicts if v.eligible), key=lambda v: (-v.score, v.concept_id))
    png = preview.layout_png(int(th["width"]), int(th["height"]), dict(sz))
    out = ConceptOutput(profile_id=prof.profile_id, profile_status="PROPOSED", verdicts=tuple(verdicts),
                        selected_concept_id=elig[0].concept_id if elig else None,
                        selection_reason=(f"highest score {elig[0].score} of {len(elig)} eligible (relevance 0.6, "
                                          "brevity 0.4; ties by id)") if elig else
                        "no eligible concept (clipped, misleading or rights not cleared)",
                        layout_preview_sha256=hashlib.sha256(png).hexdigest())
    if not elig:
        return HandlerResult(ResultStatus.HELD, out, ("no eligible thumbnail concept",), 0.0)
    return HandlerResult(ResultStatus.NEEDS_REVIEW, out,
                         ("profile is PROPOSED (not owner-approved): human review required",), 0.6)


# ---- A21 C029 Audio quality and voice ----------------------------------------------------------------------
class AudioInput(SkillModel):
    tenant_id: str
    brand_id: str
    correlation_id: str
    voice: provider_tasks.VoiceTask
    provider_id: str = "mock"
    measured: MediaInfo | None = None  # from media.inspect on a stored local file
    max_duration_ms: int | None = Field(default=None, ge=500)
    loudness: LoudnessRecord | None = None  # final mission fm-4-media: EBU R128 measured on the same file


class AudioOutput(SkillModel):
    voiceover_task: dict[str, Any]
    qa: dict[str, Any] | None
    loudness: LoudnessRecord | None = None  # final mission fm-4-media (reported; the target is a SANDBOX assumption)
    speech_synthesized: Literal[False] = False
    synthetic: Literal[True] = True


def audio_quality(rt: StepRuntime, inp: AudioInput) -> HandlerResult:
    rt.use_tool("audio tools")
    prep = provider_tasks.prepare_voiceover(inp.voice, tenant_id=inp.tenant_id, brand_id=inp.brand_id,
                                            correlation_id=inp.correlation_id, provider_id=inp.provider_id)
    task = {"status": prep.status, "reason": prep.reason, "spec_sha256": prep.spec_sha256,
            "idempotency_key": prep.request.idempotency_key if prep.request else None,
            "operation": "speech", "provider_id": inp.provider_id, "generation": prep.generation,
            "sent": False}
    qa = None
    if inp.measured is not None:
        qa = validation.validate_media(inp.measured, validation.voiceover_rules(inp.max_duration_ms)).model_dump()
    out = AudioOutput(voiceover_task=task, qa=qa, loudness=inp.loudness)
    if prep.status == "HELD":
        return HandlerResult(ResultStatus.HELD, out, (prep.reason,), 0.0)
    if qa is None:
        return HandlerResult(ResultStatus.HELD, out, ("no measured audio: speech synthesis is disabled; upload a "
                                                      "recorded voiceover for QA",), 0.0)
    if qa["verdict"] != "PASS":
        return HandlerResult(ResultStatus.NEEDS_REVIEW, out, (f"audio QA {qa['verdict']}",), 0.3)
    return HandlerResult(ResultStatus.COMPLETED, out,
                         tuple(f"loudness: {f}" for f in (inp.loudness.findings if inp.loudness else ())), 0.8)


# ---- A21 C032 Localization ---------------------------------------------------------------------------------
class Translation(SkillModel):
    locale: str = Field(pattern=r"^[a-z]{2}(-[A-Z]{2})?$")
    lines: tuple[str, ...]  # one translated text per source cue, in order
    translator: str = Field(min_length=1, max_length=120)  # a human translator reference (never machine)
    method: Literal["human"]


class GlossaryTerm(SkillModel):
    source: str = Field(min_length=1, max_length=80)
    target: dict[str, str]  # locale -> required rendering


class LocalizationInput(SkillModel):
    source_segments: tuple[subtitles.ScriptSegment, ...] = Field(min_length=1, max_length=500)
    target_locales: tuple[str, ...] = Field(min_length=1, max_length=20)
    translations: tuple[Translation, ...] = ()
    glossary: tuple[GlossaryTerm, ...] = ()


class LocaleTrack(SkillModel):
    locale: str
    status: Literal["READY", "HELD"]
    reasons: tuple[str, ...]
    srt_sha256: str | None
    vtt_sha256: str | None
    vtt: str | None


class LocalizationOutput(SkillModel):
    source_cues: int
    tracks: tuple[LocaleTrack, ...]
    machine_translation: Literal[False] = False
    synthetic: Literal[True] = True


def localization(rt: StepRuntime, inp: LocalizationInput) -> HandlerResult:
    rt.use_tool("subtitle editor")
    rt.use_tool("language glossary")
    segs = list(inp.source_segments)
    src_cues = subtitles.cues_from_script(segs)
    by_loc = {t.locale: t for t in inp.translations}
    tracks = []
    for loc in inp.target_locales:
        t = by_loc.get(loc)
        reasons: list[str] = []
        if t is None:
            tracks.append(LocaleTrack(locale=loc, status="HELD", reasons=("no human translation supplied",),
                                      srt_sha256=None, vtt_sha256=None, vtt=None))
            continue
        if len(t.lines) != len(segs):
            reasons.append(f"{len(t.lines)} translated lines for {len(segs)} source segments")
        for g in inp.glossary:
            want = g.target.get(loc)
            for i, s in enumerate(segs):
                if g.source.lower() in s.text.lower() and i < len(t.lines):
                    if want is None:
                        reasons.append(f"glossary term {g.source!r} has no {loc} rendering")
                    elif want.lower() not in t.lines[i].lower():
                        reasons.append(f"segment {i + 1}: glossary term {g.source!r} must read {want!r}")
        loc_segs = []
        if not reasons:
            # keep the source timing: each translated line replaces its source segment's text, same window
            t0 = 0
            for s, line in zip(segs, t.lines, strict=True):
                start = s.start_ms if s.start_ms is not None else t0
                src = subtitles.cues_from_script([s], offset_ms=start)
                end = s.end_ms if s.end_ms is not None else src[-1].end_ms
                loc_segs.append(subtitles.ScriptSegment(text=line, start_ms=start, end_ms=end))
                t0 = end
            cues = subtitles.cues_from_script(loc_segs)
            reasons.extend(subtitles.validate_cues(cues))
        if reasons:
            tracks.append(LocaleTrack(locale=loc, status="HELD", reasons=tuple(reasons), srt_sha256=None,
                                      vtt_sha256=None, vtt=None))
            continue
        srt, vtt = subtitles.render_srt(cues), subtitles.render_vtt(cues, language=loc)
        tracks.append(LocaleTrack(locale=loc, status="READY", reasons=(), vtt=vtt,
                                  srt_sha256=hashlib.sha256(srt.encode()).hexdigest(),
                                  vtt_sha256=hashlib.sha256(vtt.encode()).hexdigest()))
    out = LocalizationOutput(source_cues=len(src_cues), tracks=tuple(tracks))
    held = [x.locale for x in tracks if x.status == "HELD"]
    if held:
        return HandlerResult(ResultStatus.HELD, out, (f"locales held: {held}",), 0.0)
    return HandlerResult(ResultStatus.NEEDS_REVIEW, out, ("human language review required before publication",),
                         0.7)


# ---- A22 C063 Video encoding and playback QA -----------------------------------------------------------------
class EncodingInput(SkillModel):
    format: Fmt
    measured: MediaInfo | None = None  # None when only a render manifest exists (nothing rendered)
    manifest_duration_ms: int | None = Field(default=None, ge=0)


class EncodingOutput(SkillModel):
    rules_id: str
    rules_status: Literal["PROPOSED"]
    report: dict[str, Any] | None
    defects: tuple[str, ...]
    playback_tested: Literal[False] = False  # no decoder/player runs in the sandbox (container metadata only)
    approval_effect: Literal["NONE"] = "NONE"
    synthetic: Literal[True] = True


def encoding_qa(rt: StepRuntime, inp: EncodingInput) -> HandlerResult:
    rt.use_tool("spec validators")
    rules = validation.youtube_rules(inp.format, "video")
    if inp.measured is None:
        out = EncodingOutput(rules_id=rules.rules_id, rules_status="PROPOSED", report=None,
                             defects=("NO_RENDERED_MEDIA: only a render manifest exists",))
        return HandlerResult(ResultStatus.HELD, out, ("nothing rendered: encoding QA needs a real export",), 0.0)
    rt.use_tool("defect registry")
    rep = validation.validate_media(inp.measured, rules)
    defects = list(rep.violations) + [f"unverifiable: {u}" for u in rep.unverifiable]
    if (inp.manifest_duration_ms is not None and inp.measured.duration_ms is not None
            and abs(inp.measured.duration_ms - inp.manifest_duration_ms) > 1000):
        defects.append(f"duration {inp.measured.duration_ms}ms differs from the manifest "
                       f"{inp.manifest_duration_ms}ms by more than 1s")
    out = EncodingOutput(rules_id=rules.rules_id, rules_status="PROPOSED", report=rep.model_dump(),
                         defects=tuple(defects))
    if defects:
        return HandlerResult(ResultStatus.HELD, out, (f"{len(defects)} encoding defect(s)",), 0.0)
    return HandlerResult(ResultStatus.NEEDS_REVIEW, out,
                         ("metadata matches the PROPOSED profile; playback not tested; human QA required",), 0.6)


# ---- A43 C030 Music and sound effects clearance ------------------------------------------------------------
class AudioAsset(SkillModel):
    asset_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    role: Literal["music", "sfx", "voice", "ambience"]
    title: str = Field(default="", max_length=200)
    provenance: Provenance | None = None


class ClearanceInput(SkillModel):
    use: str = Field(min_length=1, max_length=40)
    as_of: str
    assets: tuple[AudioAsset, ...] = Field(min_length=1, max_length=200)


class ClearanceOutput(SkillModel):
    decisions: tuple[dict[str, Any], ...]
    blocked: tuple[str, ...]
    all_cleared: bool
    approval: Literal["INDEPENDENT_HUMAN_REQUIRED"] = "INDEPENDENT_HUMAN_REQUIRED"
    synthetic: Literal[True] = True


def music_clearance(rt: StepRuntime, inp: ClearanceInput) -> HandlerResult:
    rt.use_tool("rights and license registry")
    decisions = []
    for a in inp.assets:
        d = rights_decision(a.asset_sha256, a.provenance, use=inp.use, as_of=inp.as_of)
        decisions.append({"asset_sha256": a.asset_sha256, "role": a.role, "title": a.title, **d.model_dump()})
    blocked = tuple(d["asset_sha256"] for d in decisions if not d["publishable"])
    out = ClearanceOutput(decisions=tuple(decisions), blocked=blocked, all_cleared=not blocked)
    if blocked:
        return HandlerResult(ResultStatus.HELD, out, (f"{len(blocked)} asset(s) BLOCKED: licence not cleared",), 0.0)
    return HandlerResult(ResultStatus.NEEDS_REVIEW, out, ("cleared on record; independent human approval required",),
                         0.7)


W08_W09 = frozenset({"W08", "W09"})
MEDIA_B6_IMPLEMENTATIONS: tuple[Implementation, ...] = (
    Implementation("A19", "C028", W08_W09, PacingInput, PacingOutput, frozenset({"video pipeline"}), edit_pacing,
                   (_t("test_c028_pacing_manifest_deterministic_and_issues"),), "1.0.0-sandbox", uses_provider=False),
    Implementation("A20", "C025", frozenset({"W08", "W09", "W10"}), ConceptInput, ConceptOutput,
                   frozenset({"design manifest", "mobile preview"}), concept_selection,
                   (_t("test_c025_selection_rejects_clipped_bait_and_uncleared_imagery"),), "1.0.0-sandbox",
                   uses_provider=False),
    Implementation("A21", "C029", W08_W09, AudioInput, AudioOutput, frozenset({"audio tools"}), audio_quality,
                   (_t("test_c029_voice_held_without_approved_voice_and_wav_qa"),), "1.0.0-sandbox",
                   uses_provider=False),
    Implementation("A21", "C032", W08_W09, LocalizationInput, LocalizationOutput,
                   frozenset({"subtitle editor", "language glossary"}), localization,
                   (_t("test_c032_localization_human_only_glossary_and_timing"),), "1.0.0-sandbox",
                   uses_provider=False),
    Implementation("A22", "C063", W08_W09, EncodingInput, EncodingOutput,
                   frozenset({"spec validators", "defect registry"}), encoding_qa,
                   (_t("test_c063_encoding_qa_from_real_mp4_metadata"),), "1.0.0-sandbox", uses_provider=False),
    Implementation("A43", "C030", frozenset({"W10", "W26"}), ClearanceInput, ClearanceOutput,
                   frozenset({"rights and license registry"}), music_clearance,
                   (_t("test_c030_unknown_licence_blocks_and_cleared_needs_human"),), "1.0.0-sandbox",
                   uses_provider=False),
)

__all__ = ["MEDIA_B6_IMPLEMENTATIONS"]
