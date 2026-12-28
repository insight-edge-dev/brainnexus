"""Sandbox implementations for W10 "Static creative, carousel and billboard workflow".

Six (role, capability) handlers, one per W10 step, in the spec's order. They produce **specifications**,
not images: no image is rendered, generated or fetched, because no image adapter is authorized (paid
usage OFF, spend cap 0). Image-generation prompts are *prepared* for a later, approved tool and are never
executed. Every artifact is a structured, hashed spec marked ``synthetic`` / ``rendered: false``.
Slide text comes only from approved brand knowledge (each point keeps its item ID) or from fixed,
labelled templates; without knowledge the copy step returns HELD instead of inventing facts. None of
this is LLM reasoning.

| Step | Role | Capability | Output (spec wording) |
|---|---|---|---|
| 1 | A18 Creative Director | C023 Visual identity | visual concept brief: palette, type, imagery rules, hierarchy, slide plan |
| 2 | A15 Writing & Scripting | C026 Captions and descriptions | copy deck: slide-by-slide copy, caption, alt text |
| 3 | A20 Visual Design | C024 Graphic and illustration | design versions + layout + asset specs + prepared image prompts |
| 4 | A22 Creative Quality | C033 Accessibility review | QA record with layout previews (contrast, legibility, safe zone, CTA) |
| 5 | A28 Platform Adaptation | C036 Platform-format adaptation | ready package + field availability (W10 variant of C036) |
| 6 | A43 Content & Rights | C034 Image/video provenance | exact-version claims/rights review -> human approval (W10 variant) |

``CREATIVE_PROFILES`` and the legibility thresholds are sandbox configuration chosen for planning; they
are not statements of any platform's current requirements and must be checked against the platform's
published rules before any real export or upload. WhatsApp Channels are *not assumed* to have a native
swipeable carousel: a carousel is planned as an ordered image sequence (1/N ... N/N).
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Literal

from pydantic import Field

from brain_nexus.agents.central_brain import brand_voice, wording
from brain_nexus.agents.central_brain.compliance import (
    CTA_PATTERNS,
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
    SkillModel,
    StepRuntime,
)

CREATIVE_FORMATS = ("static_post", "carousel")
_NOTE = "sandbox configuration; verify against the platform's current published rules before a real export"
CREATIVE_PROFILES: dict[str, dict[str, Any]] = {
    "whatsapp:static_post": {
        "profile_id": "sandbox.whatsapp_static.v1", "platform": "whatsapp", "format": "static_post",
        "width": 1080, "height": 1080, "aspect": "1:1", "min_slides": 1, "max_slides": 1, "safe_margin_px": 72,
        "file_type": "png", "color_space": "sRGB", "max_bytes": 5_000_000,
        "delivery": "single image with a caption message",
        "field_availability": {"image": "AVAILABLE", "caption": "AVAILABLE", "alt_text": "NOT_ASSUMED",
                               "hashtags": "NOT_USED", "links": "NOT_USED", "native_carousel": "NOT_APPLICABLE"},
        "note": _NOTE},
    "whatsapp:carousel": {
        "profile_id": "sandbox.whatsapp_image_sequence.v1", "platform": "whatsapp", "format": "carousel",
        "width": 1080, "height": 1080, "aspect": "1:1", "min_slides": 3, "max_slides": 6, "safe_margin_px": 72,
        "file_type": "png", "color_space": "sRGB", "max_bytes": 5_000_000,
        "delivery": "ordered image sequence (1/N ... N/N) with one caption message; no native carousel assumed",
        "field_availability": {"image": "AVAILABLE", "caption": "AVAILABLE", "alt_text": "NOT_ASSUMED",
                               "hashtags": "NOT_USED", "links": "NOT_USED", "native_carousel": "NOT_ASSUMED"},
        "note": _NOTE},
    "youtube:static_post": {
        "profile_id": "sandbox.youtube_community_image.v1", "platform": "youtube", "format": "static_post",
        "width": 1080, "height": 1080, "aspect": "1:1", "min_slides": 1, "max_slides": 1, "safe_margin_px": 72,
        "file_type": "png", "color_space": "sRGB", "max_bytes": 5_000_000,
        "delivery": "community image post with text",
        "field_availability": {"image": "AVAILABLE", "caption": "AVAILABLE", "alt_text": "UNVERIFIED",
                               "hashtags": "NOT_USED", "links": "NOT_USED", "native_carousel": "NOT_APPLICABLE"},
        "note": _NOTE},
    "youtube:carousel": {
        "profile_id": "sandbox.youtube_community_multi_image.v1", "platform": "youtube", "format": "carousel",
        "width": 1080, "height": 1080, "aspect": "1:1", "min_slides": 3, "max_slides": 5, "safe_margin_px": 72,
        "file_type": "png", "color_space": "sRGB", "max_bytes": 5_000_000,
        "delivery": "community multi-image post with text (support UNVERIFIED in the sandbox)",
        "field_availability": {"image": "AVAILABLE", "caption": "AVAILABLE", "alt_text": "UNVERIFIED",
                               "hashtags": "NOT_USED", "links": "NOT_USED", "native_carousel": "UNVERIFIED"},
        "note": _NOTE},
}
# Mobile legibility (sandbox rules): a 1080 px canvas is assumed to display ~360 px wide on a phone.
DISPLAY_WIDTH_PX = 360
LEGIBILITY = {"min_display_px": 12.0, "large_text_display_px": 18.0, "contrast_normal": 4.5, "contrast_large": 3.0,
              "max_text_chars_per_slide": 280, "max_alt_chars": 400}
GLYPH_WIDTH = 0.52  # average advance width / font size for a humanist sans (estimate for overflow checks)
LINE_HEIGHT = 1.3
HEADLINE_MAX, BODY_MAX = 60, 180
SANDBOX_STYLE = {  # used only when the brand style registry has no colours: marked NOT brand-approved
    "palette": {"background": "#FFFFFF", "text": "#1F2933", "primary": "#1F4E79", "secondary": "#3E7CB1",
                "accent": "#C8811A"},
    "typeface": "system sans-serif", "typeface_license": "UNVERIFIED (platform default font)"}
PALETTE_ROLES = ("background", "text", "primary", "secondary", "accent")
IMAGERY_ALLOWED = ("flat abstract shapes", "simple line icons", "neutral geometric illustration")
IMAGERY_PROHIBITED = ("cash, coins or money piles", "price charts, tickers or numbers", "upward profit arrows",
                      "real people, faces or likenesses", "third-party logos or trademarks",
                      "platform or broker interface screenshots", "luxury lifestyle imagery")
NEGATIVE_PROMPT = ("text", "letters", "numbers", "currency symbols", "money", "coins", "price chart", "candlesticks",
                   "arrows pointing up", "people", "faces", "hands", "logos", "trademarks", "watermark",
                   "screenshots")
BAIT_PATTERNS = (r"\byou won'?t believe\b", r"\bshocking\b", r"\bsecrets?\b", r"\bnobody (tells|knows)\b",
                 r"\bthis one trick\b", r"\bmust see\b", r"\b\d+x\b", r"[$₹€£]\s?\d")
PROMPT_BANNED = (r"\bin the style of\b", r"\blogo\b", r"\bcelebrity\b", r"\bphoto(graph)? of\b", r"[$₹€£]")
PACKAGE_END = "\n\n---\n"  # separates the reviewable caption from the creative manifest in the payload
# no digits: template text is not a claim. No order either: the points stand by how near they are to the topic, and nothing
# that is stored says which of them comes first in time.
COVER_BODY = "A short visual guide. Swipe through the images."
CLOSING_HEADLINE = "Keep this guide"
CLOSING_BODY = "Save this guide and review it before your next session."
SHORT_FOOTER = "Educational content only."


def _sha(obj: Any) -> str:
    raw = obj if isinstance(obj, str) else json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _cap(s: str) -> str:
    return s[:1].upper() + s[1:]


def _bait(text: str) -> list[str]:
    low = text.lower()
    return [p for p in BAIT_PATTERNS + PROMOTION_PATTERNS if re.search(p, low)] + signal_hits(low)


def _slug(text: str) -> str:
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", text.lower()))[:48].strip("-") or "creative"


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


def luminance(hex_color: str) -> float:
    """WCAG 2.x relative luminance of an sRGB colour such as ``#1F2933``."""
    h = hex_color.lstrip("#")
    out = []
    for i in (0, 2, 4):
        c = int(h[i:i + 2], 16) / 255.0
        out.append(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4)
    return 0.2126 * out[0] + 0.7152 * out[1] + 0.0722 * out[2]


def contrast_ratio(fg: str, bg: str) -> float:
    a, b = sorted((luminance(fg), luminance(bg)), reverse=True)
    return round((a + 0.05) / (b + 0.05), 2)


def parse_visual_style(guidelines: tuple[str, ...]) -> dict[str, Any]:
    """Palette roles and typeface from brand guidelines (``primary #0B3C5D`` ...). Missing roles are
    filled from ``SANDBOX_STYLE`` and reported, never presented as brand-approved."""
    palette: dict[str, str] = {}
    typeface, license_ = None, None
    sources: list[str] = []
    for g in guidelines:
        found = re.findall(r"\b(primary|secondary|background|text|accent)\b\s*[:=]?\s*(#[0-9a-fA-F]{6})\b", g, re.I)
        for role, hexv in found:
            palette.setdefault(role.lower(), hexv.upper())
        m = re.search(r"typeface\s*[:=]\s*([A-Za-z0-9 \-]+?)\s*(?:\(([^)]{1,80})\))?\s*(?:[.;]|$)", g, re.I)
        if m and typeface is None:
            typeface, license_ = m.group(1).strip(), (m.group(2) or "").strip() or None
        if found or m:
            sources.append(g[:80])
    missing = [r for r in PALETTE_ROLES if r not in palette]
    for r in missing:
        palette[r] = SANDBOX_STYLE["palette"][r]
    return {"palette": palette, "typeface": typeface or SANDBOX_STYLE["typeface"],
            "typeface_license": license_ or ("UNVERIFIED (not recorded in the brand style registry)" if typeface
                                             else SANDBOX_STYLE["typeface_license"]),
            "brand_approved_roles": [r for r in PALETTE_ROLES if r not in missing], "defaulted_roles": missing,
            "typeface_from_brand": typeface is not None, "sources": sources}


# ---- shared models ---------------------------------------------------------------------------------
class CopyPoint(SkillModel):
    item_id: str
    title: str = Field(min_length=1, max_length=120)
    text: str = Field(min_length=1)


class SlidePlanItem(SkillModel):
    slide_no: int = Field(ge=1)
    role: Literal["single", "cover", "point", "closing"]
    point_item_id: str | None = None
    hierarchy: tuple[str, ...]  # element roles in reading order


class SlideCopy(SkillModel):
    slide_no: int
    role: Literal["single", "cover", "point", "closing"]
    index_label: str | None
    headline: str
    body: str
    footer: str
    support: tuple[str, ...]  # knowledge item IDs or template:/policy. markers
    alt_text: str


class Box(SkillModel):
    x: int
    y: int
    w: int
    h: int


class LayoutElement(SkillModel):
    element_id: str
    role: Literal["headline", "body", "footer", "index", "illustration", "background_shape"]
    box: Box
    text: str | None = None
    font_px: int | None = None
    weight: Literal["regular", "semibold", "bold"] | None = None
    color: str | None = None
    max_lines: int | None = None
    est_lines: int | None = None


class SlideLayout(SkillModel):
    slide_no: int
    background: str
    elements: tuple[LayoutElement, ...]
    layout_sha256: str


class ImagePrompt(SkillModel):
    prompt_id: str
    slide_no: int
    prompt: str
    negative_prompt: tuple[str, ...]
    aspect: str
    box: Box
    status: Literal["PREPARED_NOT_EXECUTED"] = "PREPARED_NOT_EXECUTED"
    executed: Literal[False] = False
    adapter: None = None
    reason: str = "no image-generation adapter is authorized in the sandbox (paid usage OFF, spend cap 0)"


class AssetSpec(SkillModel):
    asset_id: str
    slide_no: int
    file_name: str
    mime: str
    width: int
    height: int
    color_space: str
    max_bytes: int
    alt_text: str
    spec_sha256: str
    rendered: Literal[False] = False
    status: Literal["SPEC_ONLY_NOT_RENDERED"] = "SPEC_ONLY_NOT_RENDERED"
    rights: dict[str, Any]


class DesignVersion(SkillModel):
    version_id: str
    label: str
    background: str
    colors: dict[str, str]
    min_contrast: float
    contrast_ok: bool


# ---- 1. A18 / C023 Visual identity -> visual concept brief ------------------------------------------
class ConceptInput(SkillModel):
    title: str = Field(min_length=1, max_length=200)
    topic: str = Field(min_length=1)
    platform: str
    format: Literal["static_post", "carousel"]
    profile: dict[str, Any]
    brand_style: tuple[str, ...]  # all brand guideline/tone texts
    point_ids: tuple[str, ...]
    financial: bool
    audience_available: bool


class ConceptOutput(SkillModel):
    concept_id: str
    title: str
    objective: str
    key_message: str
    audience: str
    mood: tuple[str, ...]
    palette: dict[str, str]
    palette_source: dict[str, Any]
    typography: dict[str, Any]
    imagery: dict[str, tuple[str, ...]]
    hierarchy: tuple[str, ...]
    slide_plan: tuple[SlidePlanItem, ...]
    dropped_points: tuple[str, ...]
    brand_consistency: dict[str, Any]
    think_tank: dict[str, Any]
    profile_id: str
    checks: dict[str, bool]
    concept_sha256: str


def visual_concept(rt: StepRuntime, inp: ConceptInput) -> HandlerResult:
    """Concept brief from the brand style registry (guidelines) and the destination profile. The slide plan
    gives one slide per approved knowledge point (carousel) and never pads with invented content."""
    rt.use_tool("brand style registry")
    rt.use_tool("creative review")
    style = parse_visual_style(inp.brand_style)
    tone = " ".join(inp.brand_style).lower()
    mood = tuple(m for m in ("calm", "plain", "friendly", "clear", "serious") if m in tone) or ("calm", "clear")
    prof = inp.profile
    hierarchy = ("headline", "body", "illustration", "index", "footer")
    plan: list[SlidePlanItem] = []
    dropped: list[str] = []
    if inp.format == "static_post":
        plan.append(SlidePlanItem(slide_no=1, role="single", point_item_id=inp.point_ids[0] if inp.point_ids else None,
                                  hierarchy=("headline", "body", "illustration", "footer")))
    else:
        room = int(prof.get("max_slides", 6)) - 2
        keep = list(inp.point_ids[:room])
        dropped = list(inp.point_ids[room:])
        plan.append(SlidePlanItem(slide_no=1, role="cover", hierarchy=("headline", "body", "index", "footer")))
        for pid in keep:
            plan.append(SlidePlanItem(slide_no=len(plan) + 1, role="point", point_item_id=pid, hierarchy=hierarchy))
        plan.append(SlidePlanItem(slide_no=len(plan) + 1, role="closing", hierarchy=("headline", "body", "index",
                                                                                      "footer")))
    n = len(plan)
    checks = {
        "profile_matches_destination": prof.get("platform") == inp.platform and prof.get("format") == inp.format,
        "slide_count_ok": int(prof.get("min_slides", 1)) <= n <= int(prof.get("max_slides", 1)),
        "has_knowledge": bool(inp.point_ids),
        "no_offensive_or_unsupported_concept": not _bait(inp.title) and not _bait(inp.topic),
    }
    consistency = {
        "palette_from_brand": not style["defaulted_roles"],
        "defaulted_roles": style["defaulted_roles"],
        "typeface_from_brand": style["typeface_from_brand"],
        "cross_brand_assets_used": False,
        "notes": ([f"brand style registry has no {', '.join(style['defaulted_roles'])}: sandbox neutral values used "
                   "(not brand-approved)"] if style["defaulted_roles"] else ["palette taken from the brand style "
                                                                            "registry"]),
    }
    body = {"title": inp.title, "palette": style["palette"], "plan": [p.model_dump() for p in plan],
            "profile": prof.get("profile_id")}
    sha = _sha(body)
    out = ConceptOutput(
        concept_id="concept-" + sha[:12], title=inp.title,
        objective=f"Teach {inp.topic} as a {('single image' if inp.format == 'static_post' else f'{n}-image sequence')}"
                  f" on {inp.platform}; educational only",
        key_message=inp.title, audience="MISSING: no approved audience note" if not inp.audience_available
        else "approved brand audience notes", mood=mood, palette=style["palette"],
        palette_source={"brand_approved_roles": style["brand_approved_roles"],
                        "defaulted_roles": style["defaulted_roles"], "sources": style["sources"]},
        typography={"family": style["typeface"], "license": style["typeface_license"],
                    "headline_px": 80 if inp.format == "static_post" else 72, "body_px": 44, "small_px": 36,
                    "weights": {"headline": "bold", "body": "regular", "footer": "regular"}},
        imagery={"allowed": IMAGERY_ALLOWED, "prohibited": IMAGERY_PROHIBITED}, hierarchy=hierarchy,
        slide_plan=tuple(plan), dropped_points=tuple(dropped), brand_consistency=consistency,
        think_tank={"invoked": False, "reason": "single educational asset, not a complex campaign (W10 step 1 gate)"},
        profile_id=str(prof.get("profile_id", "")), checks=checks, concept_sha256=sha)
    if not all(checks.values()):
        failed = tuple(k for k, v in checks.items() if not v)
        return HandlerResult(ResultStatus.HELD, out, (f"concept checks failing: {failed}",), 0.0)
    warn = tuple(consistency["notes"]) if style["defaulted_roles"] else ()
    return HandlerResult(ResultStatus.COMPLETED, out, warn, 0.75)


_NOT_LAST = frozenset("a an and at by for from in of on or the to with".split())


def graphic_title(topic: str, ending: str) -> str:
    """The headline a topic gives. A long topic goes without the ending, a very long one keeps its first words: its length
    is no reason to hold a piece (Mission 44)."""
    said = topic[:1].upper() + topic[1:]
    for t in (said + ending, said):
        if len(t) <= HEADLINE_MAX:
            return t
    words = said[:HEADLINE_MAX + 1].rsplit(" ", 1)[0].split()
    while len(words) > 2 and words[-1].strip(",;:-").lower() in _NOT_LAST:
        words.pop()
    return " ".join(words)[:HEADLINE_MAX].rstrip(" ,;:-")


# ---- 2. A15 / C026 Captions and descriptions -> copy deck -------------------------------------------
class CopyInput(SkillModel):
    title: str = Field(min_length=1, max_length=200)
    topic: str = Field(min_length=1)
    platform: str
    format: Literal["static_post", "carousel"]
    slide_plan: tuple[SlidePlanItem, ...] = Field(min_length=1)
    points: tuple[CopyPoint, ...] = Field(min_length=1)
    financial: bool
    caption_limit_chars: int = Field(ge=200, le=5000)
    voice: brand_voice.HouseVoice | None = None  # Mission 45: absent for a brand that said nothing about its content


class CopyOutput(SkillModel):
    title: str
    slides: tuple[SlideCopy, ...]
    caption: str
    caption_sha256: str
    copy_sha256: str
    dropped_points: tuple[str, ...]
    checks: dict[str, bool]
    sentences: tuple[DraftSentence, ...]
    generation_refs: tuple[str, ...]


def copy_deck(rt: StepRuntime, inp: CopyInput) -> HandlerResult:
    """Slide-by-slide copy. Point text is used verbatim (never shortened or paraphrased: no factual
    substitution); a point longer than ``BODY_MAX`` is dropped with a note instead."""
    rt.use_tool("draft authoring")
    rt.use_tool("claim references")
    rt.use_tool("native format templates")
    by_id = {p.item_id: p for p in inp.points}
    n = len(inp.slide_plan)
    last_words = brand_voice.say(inp.voice, "note_closing", CLOSING_BODY)
    footer_full = FINANCE_DISCLAIMER if inp.financial else ""
    slides: list[SlideCopy] = []
    dropped: list[str] = []
    refs: list[str] = []
    sentences: list[DraftSentence] = []
    for item in inp.slide_plan:
        label = f"{item.slide_no}/{n}" if n > 1 else None
        last = item.slide_no == n
        footer = footer_full if (last or n == 1) else (SHORT_FOOTER if inp.financial else "")
        if item.role in ("single", "point"):
            p = by_id.get(item.point_item_id or "")
            if p is None:
                dropped.append(item.point_item_id or "?")
                continue
            if len(p.text) > BODY_MAX:
                dropped.append(p.item_id)
                continue
            headline = inp.title if item.role == "single" else _cap(p.title)
            support = (p.item_id,)
            body = p.text
        elif item.role == "cover":
            headline, body, support = inp.title, wording.line(COVER_BODY.format(n=n), inp.topic), ("template:cover",)
        else:
            headline, body, support = (wording.line(CLOSING_HEADLINE, wording.label("recap") or inp.title),
                                       wording.line(last_words, wording.closing(inp.topic)), ("template:closing",))
        gen = rt.generate(f"Copy for slide {item.slide_no}/{n}: {headline}")
        refs.append("mock:" + hashlib.sha256(gen.output.encode()).hexdigest()[:16])
        alt = wording.line(f"Image {item.slide_no} of {n}. Text: {headline}. {body} Simple flat illustration, no people.",
                           f"{headline}। {body}")
        slides.append(SlideCopy(slide_no=item.slide_no, role=item.role, index_label=label, headline=headline,
                                body=body, footer=footer, support=support, alt_text=alt[:LEGIBILITY["max_alt_chars"]]))
        h_support = ("template:title",) if item.role in ("single", "cover") else support
        if item.role == "closing":
            h_support = ("template:closing",)
        sentences.append(DraftSentence(text=headline, support=h_support))
        sentences.append(DraftSentence(text=body, support=support))
    # renumber after drops so the sequence stays contiguous
    total = len(slides)
    slides = [s.model_copy(update={"slide_no": i, "index_label": f"{i}/{total}" if total > 1 else None,
                                   "body": wording.line(COVER_BODY.format(n=total), inp.topic) if s.role == "cover" else s.body,
                                   "alt_text": s.alt_text.replace(f"Image {s.slide_no} of {n}.",
                                                                  f"Image {i} of {total}.")})
              for i, s in enumerate(slides, start=1)]
    if inp.format == "carousel" and slides and slides[0].role == "cover":
        sentences = [DraftSentence(text=wording.line(COVER_BODY.format(n=total), inp.topic), support=("template:cover",))
                     if d.support == ("template:cover",) else d for d in sentences]
    intro = wording.line(brand_voice.say(inp.voice, "note_intro", f"A short learning note on {inp.topic}.", inp.topic), inp.topic)
    closing = wording.line(last_words if inp.format == "carousel" else brand_voice.say(
        inp.voice, "note_closing", "Save this note and review it before your next session."),
                           wording.closing(inp.topic))
    if inp.format == "static_post":
        tail = len(f"\n\n_{FINANCE_DISCLAIMER}_") if inp.financial else 0
        on_image = {s.support[0] for s in slides if s.role in ("single", "point")}
        while True:  # Mission 43: whole points are left out (never shortened) until the caption fits, as in text drafts
            shown = [p for p in inp.points if p.item_id not in dropped]
            bullets = "\n".join(f"• {p.text}" for p in shown)
            caption = f"*{inp.title}*\n\n{intro}\n\n{bullets}\n\n{closing}"
            extra = [p.item_id for p in shown if p.item_id not in on_image]
            if len(caption) + tail <= inp.caption_limit_chars or not extra:
                break
            dropped.append(extra[-1])
        for p in inp.points:
            if p.item_id not in dropped:
                sentences.append(DraftSentence(text=p.text, support=(p.item_id,)))
    else:
        seq = wording.line(brand_voice.say(inp.voice, "images_intro", f"A visual guide to {inp.topic} in a few images. Swipe through them.",
                                           inp.topic), inp.topic)
        caption = f"*{inp.title}*\n\n{seq}\n\n{closing}"
        sentences.append(DraftSentence(text=seq, support=("template:sequence",)))
    sentences.append(DraftSentence(text=intro, support=("template:intro",)))
    sentences.append(DraftSentence(text=closing, support=("template:closing",)))
    if inp.financial:
        caption = f"{caption}\n\n_{FINANCE_DISCLAIMER}_"
        sentences.append(DraftSentence(text=FINANCE_DISCLAIMER, support=("policy.adr0020_financial_content",)))
        sentences.append(DraftSentence(text=SHORT_FOOTER, support=("policy.adr0020_financial_content",)))
    point_slides = [s for s in slides if s.role in ("single", "point")]
    text_all = " ".join([caption] + [f"{s.headline} {s.body}" for s in slides]).lower()
    checks = {
        "has_points": bool(point_slides),
        "every_point_sourced": all(s.support and not s.support[0].startswith("template:") for s in point_slides),
        "headline_length_ok": all(len(s.headline) <= HEADLINE_MAX for s in slides),
        "body_length_ok": all(len(s.body) <= BODY_MAX for s in slides),
        "caption_length_ok": len(caption) <= inp.caption_limit_chars,
        "disclosure_ok": (not inp.financial) or (FINANCE_DISCLAIMER in caption and bool(slides)
                                                 and slides[-1].footer == FINANCE_DISCLAIMER),
        "no_cta": not (inp.financial and any(re.search(p, text_all) for p in CTA_PATTERNS)),
        "no_links": "http" not in text_all and "www." not in text_all,
        "slide_count_ok": inp.format == "static_post" and total == 1 or inp.format == "carousel" and total >= 3,
        "alt_text_ok": all(0 < len(s.alt_text) <= LEGIBILITY["max_alt_chars"] for s in slides),
    }
    deck = [s.model_dump(mode="json") for s in slides]
    out = CopyOutput(title=inp.title, slides=tuple(slides), caption=caption, caption_sha256=_sha(caption),
                     copy_sha256=_sha({"slides": deck, "caption": caption}), dropped_points=tuple(dropped),
                     checks=checks, sentences=tuple(sentences), generation_refs=tuple(refs))
    if not all(checks.values()):
        failed = tuple(k for k, v in checks.items() if not v)
        return HandlerResult(ResultStatus.HELD, out, (f"copy checks failing: {failed}",), 0.0)
    return HandlerResult(ResultStatus.DRAFT, out, (), 0.65)


# ---- 3. A20 / C024 Graphic and illustration -> design versions and asset specs ----------------------
class DesignInput(SkillModel):
    title: str
    format: Literal["static_post", "carousel"]
    profile: dict[str, Any]
    palette: dict[str, str]
    typography: dict[str, Any]
    mood: tuple[str, ...]
    imagery: dict[str, tuple[str, ...]]
    slides: tuple[SlideCopy, ...] = Field(min_length=1)
    concept_sha256: str
    copy_sha256: str


class DesignOutput(SkillModel):
    versions: tuple[DesignVersion, ...]
    selected_version_id: str
    selection_reason: str
    layouts: tuple[SlideLayout, ...]
    image_prompts: tuple[ImagePrompt, ...]
    assets: tuple[AssetSpec, ...]
    checks: dict[str, bool]
    design_sha256: str
    rendered: Literal[False] = False
    note: str = "layout and asset specifications only: no image was rendered, generated or exported"


def _text_fit(text: str, font_px: int, box: Box) -> tuple[int, int]:
    cpl = max(1, int(box.w / (GLYPH_WIDTH * font_px)))
    lines = len(_wrap(text, cpl)) if text else 0
    max_lines = max(1, int(box.h / (font_px * LINE_HEIGHT)))
    return lines, max_lines


def _inside(b: Box, m: int, w: int, h: int) -> bool:
    return b.x >= m and b.y >= m and b.x + b.w <= w - m and b.y + b.h <= h - m


def _overlap(a: Box, b: Box) -> bool:
    return a.x < b.x + b.w and b.x < a.x + a.w and a.y < b.y + b.h and b.y < a.y + a.h


def _layout(slide: SlideCopy, version: DesignVersion, typo: dict[str, Any], prof: dict[str, Any],
            fmt: str) -> SlideLayout:
    W, H, m = int(prof["width"]), int(prof["height"]), int(prof["safe_margin_px"])
    inner = W - 2 * m
    hp, bp, sp = int(typo["headline_px"]), int(typo["body_px"]), int(typo["small_px"])
    c = version.colors
    big = slide.role in ("single", "cover")
    boxes = {  # vertical rhythm on a 1:1 canvas; all inside the safe margin
        "index": Box(x=m, y=m, w=240, h=54),
        "headline": Box(x=m, y=(140 if slide.index_label else 110) if big else 150, w=inner,
                        h=(310 if slide.index_label else 330) if big else 200),
        "body": Box(x=m, y=470 if big else 380, w=inner, h=290 if big else 330),
        "illustration": Box(x=W - m - 260, y=770, w=260, h=110),
        "footer": Box(x=m, y=H - m - 110, w=inner, h=110),
    }
    els: list[LayoutElement] = [LayoutElement(element_id=f"s{slide.slide_no}-bg", role="background_shape",
                                              box=Box(x=0, y=0, w=W, h=H), color=version.background)]
    if slide.index_label:
        lines, mx = _text_fit(slide.index_label, sp, boxes["index"])
        els.append(LayoutElement(element_id=f"s{slide.slide_no}-index", role="index", box=boxes["index"],
                                 text=slide.index_label, font_px=sp, weight="semibold", color=c["small"],
                                 max_lines=mx, est_lines=lines))
    for role, px, weight, color in (("headline", hp if big else 72, "bold", c["headline"]),
                                    ("body", bp, "regular", c["body"])):
        txt = slide.headline if role == "headline" else slide.body
        lines, mx = _text_fit(txt, px, boxes[role])
        els.append(LayoutElement(element_id=f"s{slide.slide_no}-{role}", role=role, box=boxes[role], text=txt,
                                 font_px=px, weight=weight, color=color, max_lines=mx, est_lines=lines))
    if slide.role in ("single", "point"):
        els.append(LayoutElement(element_id=f"s{slide.slide_no}-illustration", role="illustration",
                                 box=boxes["illustration"], color=c["accent"]))
    if slide.footer:
        lines, mx = _text_fit(slide.footer, sp, boxes["footer"])
        els.append(LayoutElement(element_id=f"s{slide.slide_no}-footer", role="footer", box=boxes["footer"],
                                 text=slide.footer, font_px=sp, weight="regular", color=c["small"], max_lines=mx,
                                 est_lines=lines))
    body = {"slide": slide.slide_no, "bg": version.background, "els": [e.model_dump(mode="json") for e in els],
            "fmt": fmt}
    return SlideLayout(slide_no=slide.slide_no, background=version.background, elements=tuple(els),
                       layout_sha256=_sha(body))


def _versions(palette: dict[str, str]) -> list[DesignVersion]:
    light = {"headline": palette["primary"], "body": palette["text"], "small": palette["text"],
             "accent": palette["accent"]}
    brand = {"headline": palette["background"], "body": palette["background"], "small": palette["background"],
             "accent": palette["accent"]}
    out = []
    for vid, label, bg, colors in (("v1-light", "Light background", palette["background"], light),
                                   ("v2-brand", "Brand colour background", palette["primary"], brand)):
        ratios = [contrast_ratio(colors[k], bg) for k in ("headline", "body", "small")]
        mn = min(ratios)
        out.append(DesignVersion(version_id=vid, label=label, background=bg, colors=colors, min_contrast=mn,
                                 contrast_ok=mn >= LEGIBILITY["contrast_normal"]))
    return out


def design_assets(rt: StepRuntime, inp: DesignInput) -> HandlerResult:
    """Two colourways (design versions) -> pick the one with the best text contrast -> per-slide layout,
    prepared image prompts and asset specs. Nothing is drawn: the prompts are for a later approved tool."""
    rt.use_tool("design manifest")
    rt.use_tool("mobile preview")
    prof = inp.profile
    versions = _versions(inp.palette)
    eligible = [v for v in versions if v.contrast_ok]
    pick = max(eligible or versions, key=lambda v: (v.min_contrast, v.version_id == "v1-light"))
    reason = (f"{pick.label}: lowest text contrast {pick.min_contrast}:1 (threshold "
              f"{LEGIBILITY['contrast_normal']}:1)" + ("" if eligible else "; no version meets the threshold"))
    layouts = [_layout(s, pick, inp.typography, prof, inp.format) for s in inp.slides]
    W, H, m = int(prof["width"]), int(prof["height"]), int(prof["safe_margin_px"])
    n = len(inp.slides)
    slug = _slug(inp.title)
    prompts: list[ImagePrompt] = []
    assets: list[AssetSpec] = []
    mood = ", ".join(inp.mood)
    colors = ", ".join(inp.palette[k] for k in ("primary", "secondary", "accent"))
    for s, lay in zip(inp.slides, layouts, strict=True):
        ill = next((e for e in lay.elements if e.role == "illustration"), None)
        if ill is not None:
            subject = re.sub(r"[^A-Za-z0-9 ,'-]", "", s.headline)[:60]
            prompts.append(ImagePrompt(
                prompt_id=f"prompt-{s.slide_no:02d}", slide_no=s.slide_no,
                prompt=(f"Flat vector illustration, {mood} mood, abstract symbolic motif for the idea '{subject}', "
                        f"limited palette {colors}, generous negative space, no text"),
                negative_prompt=NEGATIVE_PROMPT, aspect=f"{ill.box.w}:{ill.box.h}", box=ill.box))
        rights = {"status": "NOT_YET_PRODUCED", "third_party_media": [],
                  "font": {"family": inp.typography.get("family"), "license": inp.typography.get("license")},
                  "illustration": ("to be produced later by an approved image tool; licence and AI disclosure must "
                                   "be recorded before use") if ill is not None else "none",
                  "logo": "none: no brand logo asset is recorded in the brand style registry"}
        assets.append(AssetSpec(
            asset_id=f"asset-{s.slide_no:02d}", slide_no=s.slide_no,
            file_name=f"{slug}-{s.slide_no:02d}-of-{n:02d}.{prof['file_type']}", mime=f"image/{prof['file_type']}",
            width=W, height=H, color_space=str(prof["color_space"]), max_bytes=int(prof["max_bytes"]),
            alt_text=s.alt_text, spec_sha256=lay.layout_sha256, rights=rights))
    text_els = [e for lay in layouts for e in lay.elements if e.text]
    checks = {
        "aspect_ok": prof.get("aspect") == "1:1" and W == H,
        "slide_count_ok": int(prof["min_slides"]) <= n <= int(prof["max_slides"]),
        "safe_zone_ok": all(_inside(e.box, m, W, H) for lay in layouts for e in lay.elements
                            if e.role != "background_shape"),
        "no_overlap": all(not _overlap(a.box, b.box) for lay in layouts
                          for i, a in enumerate(lay.elements) for b in lay.elements[i + 1:]
                          if "background_shape" not in (a.role, b.role)),
        "text_fits": all((e.est_lines or 0) <= (e.max_lines or 0) for e in text_els),
        "min_font_ok": all((e.font_px or 0) * DISPLAY_WIDTH_PX / W >= LEGIBILITY["min_display_px"] for e in text_els),
        "text_density_ok": all(len(s.headline) + len(s.body) <= LEGIBILITY["max_text_chars_per_slide"]
                               for s in inp.slides),
        "contrast_ok": pick.contrast_ok,
        "prompts_screened": all(not any(re.search(p, pr.prompt, re.I) for p in PROMPT_BANNED + BAIT_PATTERNS)
                                for pr in prompts),
        "rights_recorded": all(a.rights.get("status") and a.rights.get("third_party_media") == [] for a in assets),
    }
    design_sha = _sha({"version": pick.version_id, "layouts": [x.layout_sha256 for x in layouts],
                       "prompts": [p.model_dump(mode="json") for p in prompts], "concept": inp.concept_sha256,
                       "copy": inp.copy_sha256})
    out = DesignOutput(versions=tuple(versions), selected_version_id=pick.version_id, selection_reason=reason,
                       layouts=tuple(layouts), image_prompts=tuple(prompts), assets=tuple(assets), checks=checks,
                       design_sha256=design_sha)
    if not all(checks.values()):
        failed = tuple(k for k, v in checks.items() if not v)
        return HandlerResult(ResultStatus.HELD, out, (f"design checks failing: {failed}",), 0.0)
    return HandlerResult(ResultStatus.DRAFT, out, (), 0.7)


# ---- 4. A22 / C033 Accessibility review -> QA record with previews ----------------------------------
class AccessQAInput(SkillModel):
    profile: dict[str, Any]
    layouts: tuple[SlideLayout, ...] = Field(min_length=1)
    slides: tuple[SlideCopy, ...] = Field(min_length=1)
    assets: tuple[AssetSpec, ...]
    image_prompts: tuple[ImagePrompt, ...]
    design_sha256: str
    financial: bool
    author_role: str
    reviewer_role: str


class AccessQAOutput(SkillModel):
    decision: Literal["PASS", "HOLD"]
    contrast: tuple[dict[str, Any], ...]
    legibility: tuple[dict[str, Any], ...]
    defects: tuple[dict[str, str], ...]
    checks: dict[str, bool]
    previews: tuple[dict[str, Any], ...]
    reviewed_design_sha256: str
    qa_sha256: str
    note: str = "previews are layout wireframes built from the spec, not rendered images"


def accessibility_review(rt: StepRuntime, inp: AccessQAInput) -> HandlerResult:
    """Independent re-check of the design spec (does not trust the designer's own checks): WCAG contrast
    per text element, mobile legibility, alt text, reading order, CTA/link absence, prompt hygiene."""
    rt.use_tool("read-only media preview")
    rt.use_tool("spec validators")
    rt.use_tool("defect registry")
    if inp.author_role == inp.reviewer_role:
        raise PermissionError("creator cannot review its own output (R16-02)")
    W = int(inp.profile["width"])
    contrast: list[dict[str, Any]] = []
    legible: list[dict[str, Any]] = []
    defects: list[dict[str, str]] = []
    for lay in inp.layouts:
        for e in lay.elements:
            if not e.text or not e.color or not e.font_px:
                continue
            display = round(e.font_px * DISPLAY_WIDTH_PX / W, 1)
            large = display >= LEGIBILITY["large_text_display_px"]
            need = LEGIBILITY["contrast_large"] if large else LEGIBILITY["contrast_normal"]
            ratio = contrast_ratio(e.color, lay.background)
            contrast.append({"element_id": e.element_id, "ratio": ratio, "required": need, "ok": ratio >= need})
            legible.append({"element_id": e.element_id, "display_px": display,
                            "ok": display >= LEGIBILITY["min_display_px"]
                            and (e.est_lines or 0) <= (e.max_lines or 0)})
            if ratio < need:
                defects.append({"component": e.element_id, "check": "contrast", "severity": "CRITICAL",
                                "detail": f"{ratio}:1 < {need}:1"})
            if display < LEGIBILITY["min_display_px"]:
                defects.append({"component": e.element_id, "check": "min_font", "severity": "CRITICAL",
                                "detail": f"{display}px on a {DISPLAY_WIDTH_PX}px display"})
            if (e.est_lines or 0) > (e.max_lines or 0):
                defects.append({"component": e.element_id, "check": "text_overflow", "severity": "CRITICAL",
                                "detail": f"{e.est_lines} lines > {e.max_lines}"})
    slides_text = " ".join(f"{s.headline} {s.body} {s.footer}" for s in inp.slides).lower()
    n = len(inp.slides)
    checks = {
        "contrast_ok": all(c["ok"] for c in contrast),
        "legibility_ok": all(x["ok"] for x in legible),
        "alt_text_present": len(inp.assets) == n and all(a.alt_text.strip() for a in inp.assets),
        "reading_order_ok": [s.slide_no for s in inp.slides] == list(range(1, n + 1))
        and all(s.index_label == (f"{s.slide_no}/{n}" if n > 1 else None) for s in inp.slides),
        "layouts_match_slides": [x.slide_no for x in inp.layouts] == [s.slide_no for s in inp.slides],
        "no_cta_or_link": not any(re.search(p, slides_text) for p in CTA_PATTERNS)
        and "http" not in slides_text and "www." not in slides_text,
        "no_text_in_illustrations": all("text" in p.negative_prompt and "no text" in p.prompt
                                        for p in inp.image_prompts),
        "disclosure_visible": (not inp.financial) or inp.slides[-1].footer == FINANCE_DISCLAIMER,
        "assets_not_rendered": all(a.rendered is False for a in inp.assets),
    }
    for k, ok in checks.items():
        if not ok and k not in ("contrast_ok", "legibility_ok"):
            defects.append({"component": "package", "check": k, "severity": "CRITICAL", "detail": k})
    previews = tuple({"slide_no": lay.slide_no, "kind": "layout_wireframe_from_spec", "rendered": False,
                      "background": lay.background, "layout_sha256": lay.layout_sha256,
                      "elements": [{"role": e.role, "box": e.box.model_dump(), "text": e.text, "color": e.color,
                                    "font_px": e.font_px} for e in lay.elements if e.role != "background_shape"]}
                     for lay in inp.layouts)
    decision: Literal["PASS", "HOLD"] = "HOLD" if defects else "PASS"
    qa_sha = _sha({"design": inp.design_sha256, "decision": decision, "defects": defects, "checks": checks})
    out = AccessQAOutput(decision=decision, contrast=tuple(contrast), legibility=tuple(legible),
                         defects=tuple(defects), checks=checks, previews=previews,
                         reviewed_design_sha256=inp.design_sha256, qa_sha256=qa_sha)
    if defects:
        return HandlerResult(ResultStatus.HELD, out, tuple(f"{d['component']}.{d['check']}" for d in defects[:10]),
                             0.9)
    return HandlerResult(ResultStatus.COMPLETED, out, (), 0.85)


# ---- 5. A28 / C036 (W10 variant) -> ready artifact and metadata -------------------------------------
class PackageInput(SkillModel):
    title: str
    platform: str
    format: Literal["static_post", "carousel"]
    profile: dict[str, Any]
    caption: str
    slides: tuple[SlideCopy, ...] = Field(min_length=1)
    assets: tuple[AssetSpec, ...] = Field(min_length=1)
    selected_version_id: str
    design_sha256: str
    qa_decision: str
    qa_sha256: str
    financial: bool
    format_limit_chars: int = Field(ge=200, le=5000)
    max_rounds: int = Field(ge=0, le=3)
    sentences: tuple[DraftSentence, ...]


class PackageOutput(SkillModel):
    title: str
    payload: str
    payload_sha256: str
    caption: str
    manifest: dict[str, Any]
    field_availability: dict[str, str]
    rounds: tuple[dict[str, Any], ...]
    checks: dict[str, bool]
    sentences: tuple[DraftSentence, ...]


FORMAT_LABEL = {"static_post": "static image post", "carousel": "carousel (ordered image sequence)"}


def ready_package(rt: StepRuntime, inp: PackageInput) -> HandlerResult:
    """Binds the caption, the slide copy and every asset spec hash into one reviewable payload. The
    approval later covers exactly this hash. Bounded rounds only shorten the caption's bullet list."""
    rt.use_tool("native-format templates")
    rt.use_tool("metadata validator")
    prof = inp.profile
    caption = re.sub(r"[ \t]+", " ", inp.caption).strip()
    rounds: list[dict[str, Any]] = []
    sentences = list(inp.sentences)
    for r in range(1, inp.max_rounds + 1):
        if len(caption) <= inp.format_limit_chars:
            break
        lines = caption.split("\n")
        bullets = [i for i, x in enumerate(lines) if x.startswith("• ")]
        if len(bullets) <= 1:
            rounds.append({"round": r, "changes": ["no automatic fix available"], "length": len(caption)})
            break
        removed = lines.pop(bullets[-1])
        caption = "\n".join(lines)
        rounds.append({"round": r, "changes": [f"dropped caption bullet '{removed[2:40]}...' (still on its slide)"],
                       "length": len(caption)})
    n = len(inp.slides)
    manifest = {
        "format": inp.format, "profile_id": prof.get("profile_id"), "delivery": prof.get("delivery"),
        "slides": n, "canvas": f"{prof.get('width')}x{prof.get('height')} ({prof.get('aspect')})",
        "design_version": inp.selected_version_id, "design_sha256": inp.design_sha256, "qa_sha256": inp.qa_sha256,
        "assets": [{"slide_no": a.slide_no, "file_name": a.file_name, "spec_sha256": a.spec_sha256,
                    "rendered": False} for a in inp.assets],
        "rendered": False, "synthetic": True}
    lines = [f"Creative package: {FORMAT_LABEL[inp.format]} · {n} image(s) · {manifest['canvas']} · "
             f"profile {prof.get('profile_id')}",
             "Specifications only: no image has been rendered or generated.",
             f"Design version {inp.selected_version_id} · design sha256 {inp.design_sha256}"]
    for s in inp.slides:
        lines.append(f"[{s.index_label or 'single'}] {s.headline} | {s.body}" + (f" | {s.footer}" if s.footer else ""))
    for a in inp.assets:
        lines.append(f"asset {a.slide_no:02d} {a.file_name} spec sha256 {a.spec_sha256}")
    payload = caption + PACKAGE_END + "\n".join(lines)
    avail = dict(prof.get("field_availability", {}))
    checks = {
        "caption_length_ok": len(caption) <= inp.format_limit_chars,
        "disclaimer_ok": (not inp.financial) or FINANCE_DISCLAIMER in caption,
        "structure_ok": caption.startswith("*") and "\n\n" in caption,
        "no_links": "http" not in payload and "www." not in payload,
        "assets_complete": len(inp.assets) == n and all(re.fullmatch(r"[0-9a-f]{64}", a.spec_sha256)
                                                        for a in inp.assets),
        "qa_passed": inp.qa_decision == "PASS",
        "fields_recorded": bool(avail) and all(isinstance(v, str) and v for v in avail.values()),
    }
    out = PackageOutput(title=inp.title, payload=payload, payload_sha256=_sha(payload), caption=caption,
                        manifest=manifest, field_availability=avail, rounds=tuple(rounds), checks=checks,
                        sentences=tuple(sentences))
    if not all(checks.values()):
        failed = tuple(k for k, v in checks.items() if not v)
        return HandlerResult(ResultStatus.HELD, out, (f"package checks failing: {failed}",), 0.0)
    return HandlerResult(ResultStatus.COMPLETED, out, (), 0.8)


# ---- 6. A43 / C034 (W10 variant) -> exact-version claims and rights review ---------------------------
class CreativeReviewInput(SkillModel):
    payload: str
    payload_sha256: str
    caption: str
    slides: tuple[SlideCopy, ...] = Field(min_length=1)
    assets: tuple[AssetSpec, ...] = Field(min_length=1)
    image_prompts: tuple[ImagePrompt, ...]
    sentences: tuple[DraftSentence, ...]
    financial: bool
    regulated: bool
    format_limit_chars: int
    author_role: str
    reviewer_role: str
    source_refs: dict[str, str]
    version_pins: dict[str, str]  # concept / copy / design / qa hashes
    platform: str = ""
    policy_rules: tuple[dict[str, Any], ...] = ()  # brand's current versioned policy (W26)


class CreativeReviewOutput(SkillModel):
    decision: Literal["HOLD_FOR_HUMAN_APPROVAL", "BLOCKED"]
    asset_sha256: str
    claims: tuple[dict[str, Any], ...]
    findings: tuple[dict[str, str], ...]
    rights: tuple[dict[str, Any], ...]
    provenance: dict[str, Any]
    version_pins: dict[str, str]
    requires_qualified_human: bool
    summary: str


def creative_rights_review(rt: StepRuntime, inp: CreativeReviewInput) -> HandlerResult:
    rt.use_tool("content review")
    rt.use_tool("disclosure checks")
    rt.use_tool("rights and license registry")
    if inp.author_role == inp.reviewer_role:
        raise PermissionError("creator cannot review its own output (R16-02)")
    if _sha(inp.payload) != inp.payload_sha256:
        raise ValueError("payload does not match the hash under review")
    if not inp.payload.startswith(inp.caption):
        raise ValueError("caption under review is not the caption in the payload")
    support = {s.text.strip("*_• "): s.support for s in inp.sentences}
    claims = claim_ledger(inp.caption.replace("*", "").replace("_", ""), support)
    for s in inp.slides:
        for txt in (s.headline, s.body):
            claims += [c for c in claim_ledger(txt, support) if all(c.claim_id != x.claim_id for x in claims)]
    findings = [f.as_dict() for f in content_policy(inp.caption, financial=inp.financial,
                                                     max_chars=inp.format_limit_chars)]
    slide_text = "\n".join(f"{s.headline}. {s.body}" for s in inp.slides) + "\n" + inp.slides[-1].footer
    for f in content_policy(slide_text, financial=inp.financial, max_chars=100_000):
        d = f.as_dict()
        if d["rule"] != "content_policy" and d not in findings:
            findings.append({**d, "detail": "slides: " + d["detail"]})
    licenses = tuple(sorted({str((a.rights.get("font") or {}).get("license") or "") for a in inp.assets} - {""}))
    for f in brand_policy_findings(inp.caption + "\n" + slide_text, inp.policy_rules, inp.platform,
                                   source_refs=tuple(sorted(set(inp.source_refs.values()))), licenses=licenses,
                                   chars=len(inp.caption)):
        findings.append(f.as_dict())
    for c in claims:
        if c.status == "PROHIBITED":
            findings.append({"rule": "claim_prohibited", "severity": "BLOCK", "detail": c.statement[:80]})
        elif c.status == "UNSUPPORTED":
            findings.append({"rule": "claim_unsupported", "severity": "HOLD", "detail": c.statement[:80]})
    rights: list[dict[str, Any]] = []
    for a in inp.assets:
        r = a.rights
        issues = []
        if r.get("third_party_media"):
            issues.append("third-party media present without a recorded licence")
        font_lic = str((r.get("font") or {}).get("license") or "")
        if not font_lic or font_lic.upper().startswith("UNVERIFIED"):
            issues.append("font licence not recorded in the brand style registry")
        rights.append({"asset_id": a.asset_id, "file_name": a.file_name, "status": r.get("status"),
                       "issues": issues, "spec_sha256": a.spec_sha256})
    if any(x["issues"] for x in rights):
        findings.append({"rule": "rights_unverified", "severity": "HOLD",
                         "detail": "asset rights uncertain: replace or record the licence before production"})
    for p in inp.image_prompts:
        if any(re.search(b, p.prompt, re.I) for b in PROMPT_BANNED):
            findings.append({"rule": "prompt_rights_risk", "severity": "BLOCK",
                             "detail": f"{p.prompt_id}: likeness, logo or style-imitation request"})
    if inp.image_prompts:
        findings.append({"rule": "ai_image_disclosure", "severity": "INFO",
                         "detail": "illustrations would be AI-generated by a later approved tool: disclose and "
                                   "license before use; none was generated"})
    findings.append({"rule": "creative_not_rendered", "severity": "INFO",
                     "detail": "specification-only package: a human must inspect real exports before any publication"})
    blocked = any(f["severity"] == "BLOCK" for f in findings)
    refs = sorted({r for c in claims for r in c.support if not r.startswith(("template:", "policy."))})
    provenance = {
        "asset_sha256": inp.payload_sha256,
        "origin": "sandbox templates + approved brand knowledge; image specs and prepared prompts only",
        "ai_disclosure": "AI-assisted synthetic sandbox draft", "third_party_media": [],
        "source_refs": [{"item_id": r, "source_ref": inp.source_refs.get(r, "unknown")} for r in refs],
        "independent_evidence": "none: brand knowledge is not independent evidence (QA501-Q06-02)"}
    material = [c for c in claims if c.status != "NO_MATERIAL_CLAIM"]
    summary = (f"{len(material)} material claims typed across caption and {len(inp.slides)} image(s) (brand knowledge "
               f"only, none independently verified); rights: "
               f"{sum(1 for x in rights if x['issues'])} asset(s) need a licence record. "
               + ("BLOCKED by policy." if blocked else "Held for human approval of the exact version hash."))
    out = CreativeReviewOutput(decision="BLOCKED" if blocked else "HOLD_FOR_HUMAN_APPROVAL",
                               asset_sha256=inp.payload_sha256, claims=tuple(c.as_dict() for c in claims),
                               findings=tuple(findings), rights=tuple(rights), provenance=provenance,
                               version_pins=dict(inp.version_pins),
                               requires_qualified_human=inp.regulated or inp.financial, summary=summary)
    if blocked:
        return HandlerResult(ResultStatus.HELD, out, tuple(f["detail"] for f in findings if f["severity"] == "BLOCK"),
                             0.9)
    return HandlerResult(ResultStatus.NEEDS_REVIEW, out, (), 0.8)


def profile_for(platform: str, fmt: str) -> dict[str, Any] | None:
    return CREATIVE_PROFILES.get(f"{platform}:{fmt}")


def _t(name: str) -> str:
    return f"test_cb_creative_skills::{name}"


W10 = frozenset({"W10"})
CREATIVE_IMPLEMENTATIONS: tuple[Implementation, ...] = (
    Implementation("A18", "C023", W10, ConceptInput, ConceptOutput,
                   frozenset({"brand style registry", "creative review"}), visual_concept,
                   (_t("test_concept_plans_slides_from_knowledge"), _t("test_concept_reports_defaulted_palette"),
                    _t("test_concept_holds_on_bait_or_no_knowledge")), "1.0.0-sandbox", uses_provider=False),
    Implementation("A15", "C026", W10, CopyInput, CopyOutput,
                   frozenset({"draft authoring", "claim references", "native format templates"}), copy_deck,
                   (_t("test_copy_deck_verbatim_and_disclosed"), _t("test_copy_deck_drops_overlong_points")),
                   "1.0.0-sandbox"),
    Implementation("A20", "C024", W10, DesignInput, DesignOutput,
                   frozenset({"design manifest", "mobile preview"}), design_assets,
                   (_t("test_design_layouts_fit_and_prompts_not_executed"), _t("test_design_holds_on_low_contrast")),
                   "1.0.0-sandbox", uses_provider=False),
    Implementation("A22", "C033", W10, AccessQAInput, AccessQAOutput,
                   frozenset({"read-only media preview", "spec validators", "defect registry"}),
                   accessibility_review,
                   (_t("test_accessibility_passes_and_previews"), _t("test_accessibility_independent_defects"),
                    _t("test_accessibility_rejects_self_review")), "1.0.0-sandbox", uses_provider=False),
    Implementation("A28", "C036", W10, PackageInput, PackageOutput,
                   frozenset({"native-format templates", "metadata validator"}), ready_package,
                   (_t("test_package_binds_assets_and_fields"), _t("test_package_holds_when_qa_failed")),
                   "1.0.0-sandbox", uses_provider=False),
    Implementation("A43", "C034", W10, CreativeReviewInput, CreativeReviewOutput,
                   frozenset({"content review", "disclosure checks", "rights and license registry"}),
                   creative_rights_review,
                   (_t("test_creative_review_holds_for_human"), _t("test_creative_review_blocks_and_tamper")),
                   "1.0.0-sandbox", uses_provider=False),
)

__all__ = ["CREATIVE_IMPLEMENTATIONS", "CREATIVE_FORMATS", "CREATIVE_PROFILES", "PACKAGE_END", "profile_for",
           "contrast_ratio", "parse_visual_style"]
