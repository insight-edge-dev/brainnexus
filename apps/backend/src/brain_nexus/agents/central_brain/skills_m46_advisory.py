"""Mission 46 (CA44-C022 for W06, CA44-C023 for W07; PROPOSED; sandbox, pre-T00): two advisory creative results.

Both are mapped capabilities of the creative role that no plan step runs: W06 step 5 runs the visual concept (C023) and
W07 step 4 the plan of the decision (C022). Which place they get in those plans is an open decision of the owner, so no
plan changes here. A person asks for one beside a finished run (``proposed_annex``: PROPOSED, OFF by default, never in
staging or production), and it reads only what that run recorded:

* W06 / C022: the reviewed text of the run as a sequence of scenes: what is shown, what is said, when, and the change
  between two scenes. The words are the text's own words, in its order; nothing is shortened or added.
* W07 / C023: colours, type, spacing and voice for the content the decision is about, the same rules for every format of
  its platform. Only values that the brand approved are used; a missing one is named, never filled in.

A missing input, a text that is not the reviewed one, or a decision that is not the examined one is HELD with its reason.
Everything is computed from the inputs alone: the same run gives the same result and the same hash.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import Field

from brain_nexus.agents.central_brain.contracts import ExecutionPlan, ResultStatus
from brain_nexus.agents.central_brain.registry import Implementation
from brain_nexus.agents.central_brain.skill_base import DraftSentence, HandlerResult, SkillModel, StepRuntime
from brain_nexus.agents.central_brain.skills_creative import (
    BODY_MAX,
    DISPLAY_WIDTH_PX,
    IMAGERY_ALLOWED,
    IMAGERY_PROHIBITED,
    LEGIBILITY,
    LINE_HEIGHT,
    PALETTE_ROLES,
    _bait,
    _sha,
    _wrap,
    contrast_ratio,
    parse_visual_style,
    profile_for,
)
from brain_nexus.agents.central_brain.skills_longform import LONGFORM_PROFILE
from brain_nexus.agents.central_brain.skills_m40r_creative import (
    BOARD_TOOLS,
    CARD_COLOURS,
    NON_TEXT_CONTRAST,
    VIDEO_DISPLAY_WIDTH_PX,
    _best,
    _failed,
)
from brain_nexus.agents.central_brain.skills_thinktank import EvidenceItem, MatrixOutput, PlanOutput, SessionOutput
from brain_nexus.agents.central_brain.skills_video import FONT_PX, SHORTS_PROFILE, WORDS_PER_SECOND

VERSION = "1.0.0-sandbox+m46"
MIN_SCENE_S = 2.0  # sandbox rule: no scene is shorter
TYPE_PX = {"headline_px": 72, "body_px": 44, "small_px": 36}  # the sizes of the image formats (visual_concept)
MOOD_WORDS = ("calm", "plain", "friendly", "clear", "serious", "warm", "direct", "formal")
PASSED = "HOLD_FOR_HUMAN_APPROVAL"  # what the compliance record (W06) and the review (W07) say when nothing stops the work


def _card(pal: dict[str, str], layout: str, display_px: float) -> dict[str, Any]:
    """Colours of one kind of scene and the contrast its text needs at the size a phone shows it."""
    bg_role, cands = CARD_COLOURS[layout]
    bg = pal[bg_role]
    role = _best(pal, tuple(c for c in cands if c in pal), bg)
    need = LEGIBILITY["contrast_large" if display_px >= LEGIBILITY["large_text_display_px"] else "contrast_normal"]
    return {"background_role": bg_role, "background": bg, "text_role": role, "text_color": pal[role],
            "contrast": contrast_ratio(pal[role], bg), "required": need}


# ---- A18 / C022 for W06: the reviewed text as a sequence of scenes ----------------------------------------------------
class SequenceInput(SkillModel):
    title: str = Field(min_length=1, max_length=200)
    platform: str
    profile: dict[str, Any]
    brand_style: tuple[str, ...]
    payload: str
    payload_sha256: str
    sentences: tuple[DraftSentence, ...]
    knowledge_ids: tuple[str, ...]
    review: dict[str, Any]  # decision and asset_sha256 of the run's compliance record


class Scene(SkillModel):
    scene_no: int = Field(ge=1)
    part: str  # title | opening | point | closing | notice
    layout: str
    shown: str
    said: str
    graphic: str
    support: tuple[str, ...]
    continues: bool  # the same sentence goes on from the scene before
    change: str  # none | cut | hold
    start_s: float
    end_s: float
    colours: dict[str, Any]


class SequenceOutput(SkillModel):
    title: str
    platform: str
    canvas: dict[str, int]
    scenes: tuple[Scene, ...]
    duration_s: float
    asset_sha256: str  # the exact text the sequence is made from
    palette_source: dict[str, Any]
    checks: dict[str, bool]
    issues: dict[str, tuple[int, ...]]
    rights: dict[str, Any]
    plain: tuple[str, ...]  # the result in plain words, one line per scene
    rendered: bool = False
    sequence_sha256: str


_PART = {"title": "title", "opening": "opening", "intro": "opening", "hook": "opening", "closing": "closing",
         "ending": "closing"}
_LAYOUT = {"title": "title_card", "opening": "text_card", "point": "text_card", "closing": "end_card",
           "notice": "disclosure_card"}
_ORDER = {"title": 0, "opening": 1, "point": 2, "closing": 3}


def _part(s: DraftSentence) -> str:
    for x in s.support:
        if x.startswith("template:"):
            return _PART.get(x.split(":", 1)[1], "notice")
        if x.startswith("policy."):
            return "notice"
    return "point"


def _seconds(text: str) -> float:
    return round(max(MIN_SCENE_S, len(text.split()) / WORDS_PER_SECOND), 1)


def scene_sequence(rt: StepRuntime, inp: SequenceInput) -> HandlerResult:
    """One scene per sentence of the reviewed text; a long sentence goes on over the next scene, word for word."""
    if hashlib.sha256(inp.payload.encode("utf-8")).hexdigest() != inp.payload_sha256:
        raise PermissionError("the text is not the version its hash names")
    if not inp.review:
        raise PermissionError("this run has no finished review of its text")
    if inp.review.get("asset_sha256") != inp.payload_sha256:
        raise PermissionError("the review belongs to another version of the text")
    if inp.review.get("decision") != PASSED:
        raise PermissionError(f"the review of this text says {inp.review.get('decision') or 'nothing'}")
    if not inp.sentences:
        raise PermissionError("this run has no text to put into scenes")
    rt.use_tool("storyboard editor")
    rt.use_tool("brand style registry")
    style = parse_visual_style(inp.brand_style)
    display = round(TYPE_PX["body_px"] * DISPLAY_WIDTH_PX / int(inp.profile["width"]), 1)
    scenes: list[Scene] = []
    at = 0.0
    for s in inp.sentences:
        part = _part(s)
        for i, piece in enumerate(_wrap(s.text, BODY_MAX)):
            took = _seconds(piece)
            scenes.append(Scene(
                scene_no=len(scenes) + 1, part=part, layout=_LAYOUT[part], shown=piece, said=piece,
                graphic=(f"{IMAGERY_ALLOWED[1]} for the point, no figures" if part == "point" else "brand colours only"),
                support=s.support, continues=i > 0, change="hold" if i else "cut" if scenes else "none",
                start_s=at, end_s=round(at + took, 1), colours=_card(style["palette"], _LAYOUT[part], display)))
            at = round(at + took, 1)
    parts = [_ORDER[x.part] for x in scenes if x.part in _ORDER]
    known = set(inp.knowledge_ids)
    flat = " ".join(inp.payload.replace("*", " ").replace("_", " ").split())
    issues = {
        "too_long_to_read": tuple(x.scene_no for x in scenes if len(x.shown) > BODY_MAX),
        "low_contrast": tuple(x.scene_no for x in scenes if x.colours["contrast"] < x.colours["required"]),
        "without_approved_source": tuple(x.scene_no for x in scenes if x.part == "point"
                                         and (not x.support or not set(x.support) <= known)),
        "not_in_the_text": tuple(x.scene_no for x in scenes
                                 if " ".join(x.shown.replace("*", " ").replace("_", " ").split()) not in flat),
        "bait": tuple(x.scene_no for x in scenes if _bait(x.shown))}
    checks = {
        "order_tells_one_story": parts == sorted(parts) and _ORDER["point"] in parts,
        "nothing_lost_or_added": not issues["not_in_the_text"] and " ".join(x.shown for x in scenes).split()
        == " ".join(s.text for s in inp.sentences).split(),
        "time_without_gaps": all(a.end_s == b.start_s for a, b in zip(scenes, scenes[1:], strict=False)),
        "readable_on_a_phone": display >= LEGIBILITY["min_display_px"] and not issues["too_long_to_read"],
        "contrast_ok": not issues["low_contrast"],
        "points_have_an_approved_source": not issues["without_approved_source"],
        "no_bait": not issues["bait"]}
    body = {"asset": inp.payload_sha256, "profile": inp.profile.get("profile_id"),
            "scenes": [x.model_dump(mode="json") for x in scenes]}
    out = SequenceOutput(
        title=inp.title, platform=inp.platform,
        canvas={"width": int(inp.profile["width"]), "height": int(inp.profile["height"])}, scenes=tuple(scenes),
        duration_s=at, asset_sha256=inp.payload_sha256,
        palette_source={"brand_approved_roles": style["brand_approved_roles"],
                        "defaulted_roles": style["defaulted_roles"]},
        checks=checks, issues=issues,
        rights={"third_party_media": [], "voice": "none recorded: a person or a voice with a licence says the words",
                "note": "the scenes name brand colours and simple shapes only; no picture, clip or sound is used"},
        plain=tuple(f"{x.start_s:g} to {x.end_s:g} s · {x.part}: {x.shown}" for x in scenes), sequence_sha256=_sha(body))
    failed = _failed(checks)
    if failed:
        return HandlerResult(ResultStatus.HELD, out, (f"checks failing: {', '.join(failed)}",), 0.0)
    warn = ((f"the brand has no approved colour for {', '.join(style['defaulted_roles'])}: neutral values are shown "
             "in its place",) if style["defaulted_roles"] else ())
    return HandlerResult(ResultStatus.NEEDS_REVIEW, out, warn, 0.7)


# ---- A18 / C023 for W07: one visual identity for every format of the decided content ----------------------------------
class IdentityInput(SkillModel):
    session: SessionOutput
    matrix: MatrixOutput
    proposal: PlanOutput
    review: dict[str, Any]  # disposition and the reviewed hashes of the independent review
    evidence: tuple[EvidenceItem, ...]
    evidence_ids: tuple[str, ...]


class FormatIdentity(SkillModel):
    format: str
    profile_id: str
    canvas: dict[str, int]
    phone_width_px: int
    type_px: dict[str, int]
    smallest_on_a_phone_px: float
    margins_px: dict[str, int]
    line_height: float
    cards: dict[str, dict[str, Any]]


class IdentityOutput(SkillModel):
    session_id: str
    option_id: str
    decision_title: str
    platform: str
    target_format: str
    palette: dict[str, str]  # approved values only
    missing_roles: tuple[str, ...]
    accent_for_shapes: bool
    typeface: str | None
    typeface_licence: str | None
    voice: tuple[str, ...]
    imagery: dict[str, tuple[str, ...]]
    sources: tuple[dict[str, str], ...]
    formats: tuple[FormatIdentity, ...]
    checks: dict[str, bool]
    open_points: tuple[str, ...]
    plain: tuple[str, ...]
    plan_sha256: str  # the exact decision the identity belongs to
    identity_sha256: str


NEEDED_ROLES = ("background", "text", "primary")  # every kind of scene uses these
FORMATS = {"whatsapp": ("static_post", "carousel"), "youtube": ("static_post", "carousel", "short_video", "long_video")}
_VIDEO = {"short_video": SHORTS_PROFILE, "long_video": LONGFORM_PROFILE}


def _format_identity(platform: str, fmt: str, pal: dict[str, str]) -> FormatIdentity:
    if fmt in _VIDEO:
        prof = _VIDEO[fmt]
        phone, sizes = VIDEO_DISPLAY_WIDTH_PX[prof["aspect"]], {"body_px": FONT_PX}
        margins = {k.removesuffix("_px"): int(v) for k, v in prof["safe_zone"].items()}
    else:
        prof = profile_for(platform, fmt) or {}
        phone, sizes = DISPLAY_WIDTH_PX, dict(TYPE_PX)
        margins = dict.fromkeys(("top", "bottom", "left", "right"), int(prof["safe_margin_px"]))
    smallest = round(min(sizes.values()) * phone / int(prof["width"]), 1)
    return FormatIdentity(
        format=fmt, profile_id=prof["profile_id"], canvas={"width": int(prof["width"]), "height": int(prof["height"])},
        phone_width_px=phone, type_px=sizes, smallest_on_a_phone_px=smallest, margins_px=margins, line_height=LINE_HEIGHT,
        cards={k: _card(pal, k, smallest) for k in CARD_COLOURS})


def decision_identity(rt: StepRuntime, inp: IdentityInput) -> HandlerResult:
    """The approved look of the brand, worked out for the content the decision is about."""
    s, pl = inp.session, inp.proposal
    if (pl.session_id, pl.matrix_sha256) != (s.session_id, inp.matrix.matrix_sha256):
        raise PermissionError("the plan does not belong to this session")
    if inp.review.get("plan_sha256") != pl.plan_sha256:
        raise PermissionError("the review belongs to another version of the decision, or there is none")
    if inp.review.get("disposition") != PASSED:
        raise PermissionError(f"the review of this decision says {inp.review.get('disposition')}")
    if s.session_kind != "creative":
        raise PermissionError("this decision is not about content: it has no look to describe")
    if s.target_platform not in FORMATS or s.target_format is None:
        raise PermissionError("the session names no platform and format: nothing says what the look is for")
    if s.target_format not in FORMATS[s.target_platform]:
        raise PermissionError(f"{s.target_format} on {s.target_platform} has no picture: there is no look to describe")
    if any(e.brand_id != s.brand_id for e in inp.evidence):
        raise PermissionError("a style note belongs to another brand")
    rt.use_tool("brand style registry")
    used = tuple(e for e in inp.evidence if e.kind in ("guideline", "tone") and e.item_id in set(inp.evidence_ids))
    style = parse_visual_style(tuple(e.text for e in used))
    approved = {r: style["palette"][r] for r in PALETTE_ROLES if r in style["brand_approved_roles"]}
    lacking = [r for r in NEEDED_ROLES if r not in approved]
    if lacking:
        raise PermissionError(f"the brand has no approved colour for {', '.join(lacking)}: add it to the brand's style "
                              "notes, nothing is made up here")
    rt.use_tool("creative review")
    order = (s.target_format, *(f for f in FORMATS[s.target_platform] if f != s.target_format))
    formats = tuple(_format_identity(s.target_platform, f, approved) for f in order)
    said = " ".join(e.text for e in used if e.kind == "tone").lower()
    voice = tuple(w for w in MOOD_WORDS if w in said.replace("-", " ").replace(",", " ").replace(".", " ").split())
    typeface = style["typeface"] if style["typeface_from_brand"] else None
    licence = style["typeface_license"] if typeface else None
    accent = "accent" in approved and contrast_ratio(approved["accent"], approved["background"]) >= NON_TEXT_CONTRAST
    missing = tuple(r for r in PALETTE_ROLES if r not in approved)
    checks = {
        "contrast_ok": all(c["contrast"] >= c["required"] for f in formats for c in f.cards.values()),
        "readable_on_a_phone": all(f.smallest_on_a_phone_px >= LEGIBILITY["min_display_px"] for f in formats),
        "only_approved_colours": all(c[k] in approved.values() for f in formats for c in f.cards.values()
                                     for k in ("background", "text_color")),
        "the_same_in_every_format": len({_sha({k: (c["background"], c["text_color"]) for k, c in f.cards.items()})
                                         for f in formats}) == 1}
    open_points = tuple(x for x in (
        f"no approved colour for {', '.join(missing)}: not used" if missing else "",
        "no approved typeface: a person names one" if typeface is None else
        f"licence of the typeface {typeface}: {licence}",
        "the accent colour is too close to the background: not used for lines and shapes"
        if "accent" in approved and not accent else "",
        "" if voice else "the brand's notes name no tone that can be shown",
        "sizes and distances are rules of this sandbox: a person looks at the real picture") if x)
    title = pl.title
    plain = (f"For: {title} ({s.target_format} on {s.target_platform})",
             "Colours: " + ", ".join(f"{r} {v}" for r, v in approved.items()),
             f"Typeface: {typeface or 'not approved yet'}", f"Voice: {', '.join(voice) or 'not described'}",
             *(f"{f.format}: smallest text {f.smallest_on_a_phone_px:g} px on a phone, lowest contrast "
               f"{min(c['contrast'] for c in f.cards.values()):g} to 1" for f in formats),
             *(f"Open: {x}" for x in open_points))
    sources = tuple({"item_id": e.item_id, "title": e.title, "source_ref": e.source_ref, "version": str(e.version)}
                    for e in used)
    body = {"plan": pl.plan_sha256, "palette": approved, "typeface": typeface, "voice": voice, "sources": sources,
            "formats": [f.model_dump(mode="json") for f in formats]}
    out = IdentityOutput(
        session_id=s.session_id, option_id=pl.option_id, decision_title=title, platform=s.target_platform,
        target_format=s.target_format, palette=approved, missing_roles=missing, accent_for_shapes=accent,
        typeface=typeface, typeface_licence=licence, voice=voice,
        imagery={"allowed": IMAGERY_ALLOWED, "prohibited": IMAGERY_PROHIBITED}, sources=sources, formats=formats,
        checks=checks, open_points=open_points, plain=plain, plan_sha256=pl.plan_sha256, identity_sha256=_sha(body))
    failed = _failed(checks)
    if failed:
        return HandlerResult(ResultStatus.HELD, out, (f"checks failing: {', '.join(failed)}",), 0.0)
    return HandlerResult(ResultStatus.NEEDS_REVIEW, out, open_points, 0.7)


# ---- how the annex reaches them ----------------------------------------------------------------------------------------
@dataclass(frozen=True)
class OwnAnnex:
    """A capability with its own handler. ``beside`` is the step of the same role whose recorded inputs it starts from."""

    implementation: Implementation
    beside: str
    inputs: Callable[[ExecutionPlan, dict[str, Any], dict[str, dict[str, Any]]], dict[str, Any]]


def _by_role(plan: ExecutionPlan, prior: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {s.role_id: prior.get(s.step_id) or {} for s in plan.steps}


def _sequence_inputs(plan: ExecutionPlan, base: dict[str, Any], prior: dict[str, dict[str, Any]]) -> dict[str, Any]:
    out = _by_role(plan, prior)
    text, comp = out["A28"], out["A41"]
    return {"title": base["title"], "platform": base["platform"], "profile": base["profile"],
            "brand_style": base["brand_style"], "payload": text.get("payload", ""),
            "payload_sha256": text.get("payload_sha256", ""), "sentences": text.get("sentences", []),
            "knowledge_ids": [k["item_id"] for k in out["A14"].get("key_points", [])],
            "review": {k: comp[k] for k in ("decision", "asset_sha256") if k in comp}}


def _identity_inputs(plan: ExecutionPlan, base: dict[str, Any], prior: dict[str, dict[str, Any]]) -> dict[str, Any]:
    out = _by_role(plan, prior)
    rv = out["A44"]
    return {"session": base["session"], "matrix": base["matrix"], "proposal": out["A18"], "evidence": base["evidence"],
            "evidence_ids": base["records"]["evidence_ids"],
            "review": {"disposition": rv.get("disposition"), "plan_sha256": (rv.get("reviewed") or {}).get("plan")}}


def _t(name: str) -> str:
    return f"test_m46_advisory_creative.py::{name}"


OWN: dict[tuple[str, str, str], OwnAnnex] = {
    ("A18", "C022", "W06"): OwnAnnex(
        Implementation("A18", "C022", frozenset({"W06"}), SequenceInput, SequenceOutput, BOARD_TOOLS, scene_sequence,
                       (_t("test_the_reviewed_text_becomes_scenes_in_its_own_words"),
                        _t("test_a_text_that_is_not_the_reviewed_one_is_held")), VERSION, uses_provider=False),
        "C023", _sequence_inputs),
    ("A18", "C023", "W07"): OwnAnnex(
        Implementation("A18", "C023", frozenset({"W07"}), IdentityInput, IdentityOutput, BOARD_TOOLS, decision_identity,
                       (_t("test_one_look_for_every_format_of_the_decided_content"),
                        _t("test_nothing_is_made_up_for_a_brand_without_colours")), VERSION, uses_provider=False),
        "C022", _identity_inputs)}

__all__ = ["OWN", "IdentityOutput", "OwnAnnex", "SequenceOutput", "decision_identity", "scene_sequence"]
