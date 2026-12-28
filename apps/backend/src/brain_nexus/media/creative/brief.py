"""Structured creative briefs and batch variation (Mission 41 Lane C, operator-approved beyond RC4; sandbox, pre-T00).

``build_batch`` turns a list of brief requests (topic, creative format, platform) plus the brand's research context
(``intelligence_hub.creative_brief_inputs``, through the Mission 40 ``composer.creative_brief.brief_from_intelligence``
bridge) and Creative DNA hints into one ``StructuredCreativeBrief`` per item. Everything is deterministic for the same
inputs and seed: no model call, no network.

A brief carries every field the operator asked for: target audience, objective, research evidence refs, angle, hook,
key message; visual concept, art direction, layout family, colour palette, typography hierarchy, artwork requirements;
brand, platform and financial restrictions, required disclaimers. Numbers come only from a verified calculation
(``finance``) or a supplied table with its source and date (``dataset``); copy passes the deterministic compliance rules (``central_brain.compliance``) and the claim ledger
before a brief exists. Items in one batch get different layout families, compositions, palettes, type scales and
artwork styles (``design.plan_variations``), and the batch carries a deterministic near-duplicate report.

A brief is a plan for human review: ``status`` BRIEF_READY_PENDING_HUMAN_REVIEW, ``approval_effect`` NONE.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from collections.abc import Callable
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from brain_nexus.media.creative import LANE
from brain_nexus.media.creative import language as lang
from brain_nexus.media.creative import dataset as dset
from brain_nexus.media.creative import finance as fin
from brain_nexus.media.creative.design import (
    LAYOUTS,
    NEAR_DUPLICATE_THRESHOLD,
    TYPE_SCALES,
    DesignChoice,
    LayoutFamily,
    near_duplicates,
    plan_variations,
)
from brain_nexus.media.creative.formats import FORMATS, FRAMES, THUMB_FRAMES, FormatRefused, resolve, safe_zone
from brain_nexus.media.creative.palette import Palette, derive_palette, hue_bucket, mix
from brain_nexus.media.creative.playbook import STATUS as PLAYBOOK_STATUS
from brain_nexus.media.creative.playbook import SCRIPT_FIRST, TOPICS, Point, Topic, match_topic
from brain_nexus.media.creative.references import ReferenceGuide

SCHEMA_ID = "bn.creative_brief.v2"
BRIEF_STATUS = "BRIEF_READY_PENDING_HUMAN_REVIEW"
HookPattern = Literal["question", "contrast", "number_led", "myth", "scenario", "checklist"]
HOOK_PATTERNS: tuple[HookPattern, ...] = ("question", "contrast", "number_led", "myth", "scenario", "checklist")
Role = Literal["cover", "point", "figure", "comparison", "timeline", "myth_fact", "framework", "checklist",
               "takeaway"]
ROLE_FAMILY: dict[str, LayoutFamily] = {"figure": "data_hero", "timeline": "timeline_flow",
                                        "comparison": "comparison_split", "myth_fact": "myth_fact",
                                        "framework": "framework_grid", "checklist": "checklist_card",
                                        "point": "editorial_split", "takeaway": "typographic_poster"}
DEFAULT_UNITS = {"carousel": 5, "motion_graphic": 4, "faceless_short": 6, "presenter_short": 4, "hybrid_short": 5,
                 "longform_education": 9, "script_captions": 5}
DEFAULT_UNITS_ON = {("motion_graphic", "whatsapp"): 3}  # the 30 s WhatsApp motion format holds three readable beats
COUNT_WORDS = {3: "Three", 4: "Four", 5: "Five", 6: "Six"}
_COUNTED = re.compile(rf"^({'|'.join(COUNT_WORDS.values())}|[3-6]) (?=(?:\w+ )?(?:checks|steps|things|questions|habits|ways|rules|"
                      r"points|reasons|tips|mistakes|signs)\b)", re.I)


def promised_items(headline: str) -> int | None:
    """How many items a headline announces ("Four checks before …"), or None when it announces none."""
    m = _COUNTED.match(headline)
    if m is None:
        return None
    w = m.group(1).capitalize()
    return int(w) if w.isdigit() else next(k for k, v in COUNT_WORDS.items() if v == w)


def _recount(line: str, shown: int) -> str:
    """The same line announcing the number of items that are really shown."""
    n = promised_items(line)
    return line if n is None or n == shown or shown not in COUNT_WORDS else _COUNTED.sub(f"{COUNT_WORDS[shown]} ", line)
# Timing plan (the composer storyboard's own estimate: no measured narration exists in the sandbox). Voiced formats are
# timed by their narration; a motion graphic (no voice) by the on-screen copy a viewer has to read.
NARRATION_WPS = {"motion_graphic": 4.0, "faceless_short": 2.6, "presenter_short": 2.6, "hybrid_short": 2.6,
                 "longform_education": 2.4, "script_captions": 2.6}
VOICED_FORMATS = frozenset({"faceless_short", "presenter_short", "hybrid_short", "longform_education",
                            "script_captions"})
DURATION_HEADROOM = 0.92  # plan to at most 92% of the platform maximum (frame snapping, transitions, measured voice)
SCENE_CAP_MS = {"motion_graphic": 12_000, "faceless_short": 15_000, "presenter_short": 16_000, "hybrid_short": 15_000,
                "longform_education": 30_000, "script_captions": 15_000}  # one layout held longer than this drags
MAX_BATCH = 12
SCHEME_MOOD = {"brand_light": "calm and clear, bright paper-white field", "brand_dark": "focused and premium, deep "
               "brand-tinted field", "accent_field": "warm and energetic, soft accent-tinted field",
               "duotone": "composed two-tone field in the brand's secondary hue", "paper_editorial":
               "considered editorial, warm paper stock", "ink_contrast": "high-contrast near-black field with "
               "one accent"}
STYLE_LABEL = {"topographic": "topographic contour", "isometric_blocks": "isometric block", "gradient_mesh":
               "soft gradient-field", "halftone_field": "halftone dot", "paper_layers": "layered paper-cut",
               "geometric_grid": "geometric tile", "concentric_orbits": "concentric orbit", "flow_ribbons":
               "flowing ribbon"}
TYPE_LABEL = {"editorial": "editorial serif-like rhythm with generous leading", "bold_display": "heavy display "
              "headlines over light supporting text", "technical": "tight technical scale with tabular figures",
              "humanist": "open humanist scale for long reading"}


class BriefRefused(ValueError):
    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None):
        super().__init__(f"{code}: {message}")
        self.code, self.message, self.details = code, message, details or {}


class _M(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


# ---- request ----------------------------------------------------------------------------------------------------
Background = Literal["auto", "studio", "category_place", "motion_graphics", "brand_colour"]


class SceneDirection(_M):
    """How the script wants one scene told (``director``): what carries it, and in words what its diagram shows."""
    treatment: Literal["", "presenter", "diagram", "place"] = ""
    diagram: str = Field(default="", max_length=200)


class CopyOverride(_M):
    """Caller copy (e.g. an approved script). Checked by the same compliance rules and claim ledger as the playbook."""
    script_ref: str = Field(min_length=1, max_length=120)
    headline: str = Field(default="", max_length=140)
    highlight: str = Field(default="", max_length=60)
    hook: str = Field(default="", max_length=160)
    key_message: str = Field(default="", max_length=240)
    points: tuple[str, ...] = Field(default=(), max_length=8)
    myth: str = Field(default="", max_length=160)
    fact: str = Field(default="", max_length=200)
    takeaway: str = Field(default="", max_length=160)
    exact: bool = Field(default=False, description="a finished script: only these words, no sandbox playbook text")
    sources: tuple[str, ...] = Field(default=(), max_length=3)  # names of the sources the script rests on (shown)
    pictures: tuple[Annotated[str, Field(min_length=3, max_length=300)], ...] = Field(
        default=(), max_length=10, description="what each scene's picture shows, in English: the opening, one per "
        "point, the closing; only with ``exact``")
    place: str = Field(default="", max_length=300, description="the one place the piece plays in, in English")
    scenes: tuple[SceneDirection, ...] = Field(default=(), max_length=10)  # like ``pictures``: opening, points, closing
    background: Background = "auto"  # what stands behind the presenter and the words (``director``)


Category = Literal["finance", "education", "technology", "healthcare", "real_estate", "general"]


class BriefRequest(_M):
    topic: str = Field(min_length=3, max_length=120)
    topic_key: str | None = Field(default=None, max_length=40)
    format_key: str = Field(max_length=40)
    platform: Literal["youtube", "whatsapp"]
    aspect: Literal["1:1", "4:5", "9:16", "16:9"] | None = None
    units: int | None = Field(default=None, ge=1, le=24)
    calc_kind: str | None = Field(default=None, max_length=40)
    calc_inputs: dict[str, float] | None = None
    copy_override: CopyOverride | None = None
    artwork_led: bool = False  # a layout that shows the picture large (worth a paid provider image)
    category: Category = "finance"  # decides the notice on every page; finance rules apply whenever the words are financial
    dataset: dset.DataRequest | None = None  # supplied figures with their source (instead of a calculation)
    language: lang.Language = "en"  # of the finished piece; a Hindi piece is made from approved Hindi words only

    def identity(self) -> str:
        """The request as hashed into batch and brief ids; a later field counts only when set (ids of older requests
        stay the same)."""
        doc = self.model_dump(mode="json")
        for key, unset in (("artwork_led", False), ("category", "finance"), ("dataset", None), ("language", "en")):
            if doc[key] == unset:
                del doc[key]
        for key in ("sources", "pictures", "exact", "place", "scenes"):
            if doc.get("copy_override") and not doc["copy_override"][key]:
                del doc["copy_override"][key]
        if doc.get("copy_override") and doc["copy_override"]["background"] == "auto":
            del doc["copy_override"]["background"]
        return json.dumps(doc, separators=(",", ":"), ensure_ascii=False)


# the notice every page of a non-financial item carries (SANDBOX TEXT, pending the compliance owner)
CATEGORY_NOTICE: dict[str, str] = {
    "healthcare": "General health information only. Not medical advice. Ask a qualified professional.",
    "real_estate": "General information only. Not investment, legal or tax advice.",
    "education": "For general information and education only.",
    "technology": "For general information and education only.",
    "general": "For general information and education only."}
_FINANCIAL = re.compile(
    r"\b(invest\w*|trad(e|er|ers|ing)\b(?! ?(school|show|mark))|stocks?|shares?\b(?= (price|market|hold))|equit(y|ies)|mutual funds?|sips?|"
    r"forex|currency pairs?|crypto\w*|bitcoin|portfolio|dividends?|bonds?|nifty|sensex|stop[- ]?loss|leverage|"
    r"derivatives?|futures and options|returns? on|interest rates?|compound(ing)? (interest|returns?)|brokerage|"
    r"wealth|retirement (fund|plan|corpus)|emergency fund|inflation|expense ratio)\b", re.I)


def is_financial(text: str) -> bool:
    return bool(_FINANCIAL.search(text)) or lang.is_financial_hi(text)


def notice_for(category: str, text: str) -> tuple[str, str]:
    """``(kind, text)`` of the notice on every page. A category never switches the finance rules off: financial words
    bring the finance disclaimer back whatever the category says."""
    from brain_nexus.agents.central_brain.compliance import FINANCE_DISCLAIMER

    if category == "finance" or is_financial(text):
        return "finance", FINANCE_DISCLAIMER
    return "category", CATEGORY_NOTICE[category]


ARTWORK_LED: tuple[LayoutFamily, ...] = ("editorial_split",)


# ---- brief sections ---------------------------------------------------------------------------------------------
class AudienceProfile(_M):
    segment: str
    description: str
    knowledge_level: Literal["new", "building", "experienced"]
    questions: tuple[str, ...]
    language: str = "en"
    locale: str = "IN"
    source: Literal["sandbox_playbook", "research_and_playbook"]


class EvidenceRef(_M):
    ref_id: str
    kind: Literal["research", "calculation", "knowledge", "creative_dna"]
    title: str
    synthetic: bool
    rights_basis: str
    used_for: str


class Messaging(_M):
    objective: str
    angle: str
    hook: str
    hook_pattern: HookPattern
    key_message: str
    supporting_points: tuple[str, ...]
    myth: str
    fact: str
    takeaway: str
    cta: str
    cta_kind: Literal["save_or_share_soft"] = "save_or_share_soft"
    copy_source: Literal["sandbox_playbook", "caller_script"]
    copy_ref: str
    copy_status: str


class TypeRole(_M):
    role: str
    size_px_at_1080: int
    weight: int
    line_height: float
    tracking_em: float
    case: str
    max_lines: int
    numerals: str


class TypographySpec(_M):
    family: str
    source: str
    licence: str
    licence_evidence: str
    variable_weight: bool
    type_scale: str
    ratio: float
    character: str
    hierarchy: tuple[TypeRole, ...]
    problems: tuple[str, ...]


class ArtworkRequirement(_M):
    style: str
    subject: str
    mood: str
    tones: tuple[str, ...]
    prompt: str
    screening_hits: tuple[str, ...]
    prohibited_imagery: tuple[str, ...]
    provider_route: str = "provider_gateway:mock"
    stand_in: str = "procedural_svg"
    text_in_artwork: bool = False
    note: str = ("the mock provider returns a reference and no pixels; the deterministic procedural stand-in in this "
                 "style and these tones is rendered and labelled as such")


class ChartPlan(_M):
    calc_id: str
    calc_kind: str
    chart_kind: str
    series: tuple[str, ...]
    unit: str
    labels_from: str = "verified_calculation"


class VisualDirection(_M):
    visual_concept: str
    art_direction: str
    design: DesignChoice
    layout_label: str
    hero: str
    density: str
    reading_path: str
    palette: Palette
    typography: TypographySpec
    artwork: ArtworkRequirement
    chart: ChartPlan | None
    primary_aspect: str
    aspects: tuple[str, ...]
    dna_influence: tuple[str, ...]


class AspectFrame(_M):
    """One deliverable frame (a list of records, not a map keyed by "9:16": every wire key stays snake_case)."""
    aspect: str
    width: int
    height: int
    safe_zone: dict[str, Any]


class PlatformRestriction(_M):
    platform: str
    format_key: str
    base_spec: str
    spec_status: str
    kind: str
    frames: tuple[AspectFrame, ...]
    min_duration_ms: int | None
    max_duration_ms: int | None
    min_units: int
    max_units: int
    publish: str = "BLOCKED: sandbox; no publication, upload or account action from this lane"

    def frame(self, aspect: str | None) -> tuple[int, int] | None:
        f = next((x for x in self.frames if x.aspect == aspect), None)
        return (f.width, f.height) if f else None

    def safe(self, aspect: str | None) -> dict[str, Any] | None:
        f = next((x for x in self.frames if x.aspect == aspect), None)
        return dict(f.safe_zone) if f else None


class Restrictions(_M):
    brand: tuple[str, ...]
    platform: PlatformRestriction
    financial: tuple[str, ...]
    prohibited_imagery: tuple[str, ...]


class Disclaimer(_M):
    kind: Literal["finance", "category", "calculation", "source"]
    text: str
    placement: str
    status: str


class SideSpec(_M):
    label: str
    figure: str = ""
    caption: str = ""
    points: tuple[str, ...] = ()
    ratio: float | None = None


class ContentUnit(_M):
    unit_id: str
    index: int
    role: Role
    layout_family: LayoutFamily
    composition: str
    kicker: str = ""
    headline: str
    highlight: str = ""
    body: str = ""
    points: tuple[str, ...] = ()
    cells: tuple[tuple[str, str], ...] = ()
    figure_key: str | None = None
    figure: str = ""
    figure_label: str = ""
    figure_caption: str = ""
    sides: tuple[SideSpec, ...] = ()
    myth: str = ""
    fact: str = ""
    milestones: tuple[tuple[str, str], ...] = ()
    chart: bool = False
    narration: str = ""
    presenter: bool = False
    picture_idea: str = Field(default="", max_length=300)  # the script's own idea for the picture of this unit
    # Creative Director (``director``): how this scene is told. Empty: a piece without its direction (as before)
    treatment: Literal["", "presenter", "diagram", "place"] = ""  # what carries the scene
    diagram: str = Field(default="", max_length=200)  # ``diagrams.KINDS``
    setting: str = Field(default="", max_length=300)  # the place or background, in the category's own world
    backdrop: str = Field(default="", max_length=20)  # a person's choice of background; empty: the engine decides


class TimingPlan(_M):
    method: str = ("composer.storyboard.estimate_narration_ms over the timed text of every unit (an estimate: no "
                   "measured narration in the sandbox)")
    voiced: bool
    words_per_second: float
    estimated_ms: int
    target_ms: int | None
    min_ms: int | None
    max_ms: int | None
    scenes_ms: tuple[int, ...]
    trimmed_units: tuple[str, ...] = ()


class ClaimRecord(_M):
    claim_id: str
    statement: str
    kind: str
    support: tuple[str, ...]
    status: str


class StructuredCreativeBrief(_M):
    schema_id: Literal["bn.creative_brief.v2"] = SCHEMA_ID
    brief_id: str
    batch_id: str
    slot: int
    tenant_id: str
    brand_id: str
    label: str = LANE
    topic: str
    topic_key: str
    format_key: str
    format_kind: str
    platform: str
    audience: AudienceProfile
    messaging: Messaging
    evidence: tuple[EvidenceRef, ...]
    research_base: dict[str, Any]
    visual: VisualDirection
    restrictions: Restrictions
    disclaimers: tuple[Disclaimer, ...]
    calculation: fin.VerifiedCalculation | dset.SourcedDataset | None
    units: tuple[ContentUnit, ...]
    claims: tuple[ClaimRecord, ...]
    policy: tuple[dict[str, str], ...]
    dna_refs: tuple[str, ...]
    design_fingerprint: dict[str, str]
    timing: TimingPlan | None = None
    guide: ReferenceGuide | None = None  # what the brand's approved references say about this piece
    synthetic: bool = True
    status: Literal["BRIEF_READY_PENDING_HUMAN_REVIEW"] = BRIEF_STATUS
    approval_effect: Literal["NONE"] = "NONE"
    human_review: Literal["REQUIRED"] = "REQUIRED"
    brief_sha256: str = ""

    def all_text(self) -> str:
        parts: list[str] = []
        for u in self.units:
            parts += [u.kicker, u.headline, u.body, *u.points, *(a + " " + b for a, b in u.cells), u.figure,
                      u.figure_label, u.figure_caption, u.myth, u.fact, u.narration,
                      *(f"{s.label} {s.figure} {s.caption} {' '.join(s.points)}" for s in u.sides),
                      *(f"{a} {b}" for a, b in u.milestones)]
        parts += [self.messaging.hook, self.messaging.key_message, self.messaging.takeaway, self.messaging.cta]
        return "\n".join(p for p in parts if p)


class DuplicateFinding(_M):
    a: str
    b: str
    similarity: float
    shared: tuple[str, ...]


class BatchPlan(_M):
    batch_id: str
    tenant_id: str
    brand_id: str
    label: str = LANE
    seed: str
    briefs: tuple[StructuredCreativeBrief, ...]
    design_duplicates: tuple[DuplicateFinding, ...]
    copy_duplicates: tuple[dict[str, str], ...]
    threshold: float = NEAR_DUPLICATE_THRESHOLD
    variation: dict[str, int]
    synthetic: bool = True


# ---- helpers ----------------------------------------------------------------------------------------------------
def _h(*parts: object, n: int = 16) -> str:
    return hashlib.sha256("|".join(str(p) for p in parts).encode("utf-8")).hexdigest()[:n]


def _canon(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def brief_digest(b: StructuredCreativeBrief) -> str:
    doc = b.model_dump(mode="json", exclude={"brief_sha256"} if b.guide is not None else {"brief_sha256", "guide"})
    for u in doc["units"]:  # a later field counts only when set: the digests of older briefs stay the same
        if not u["picture_idea"]:
            del u["picture_idea"]
        for k in ("treatment", "diagram", "setting", "backdrop"):  # an undirected brief keeps its identity
            if not u.get(k):
                u.pop(k, None)
    return hashlib.sha256(_canon(doc).encode("utf-8")).hexdigest()


_NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")


_PCT = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*(?:%|per\s?cent\b|प्रतिशत|फ़ीसदी|फीसदी)", re.I)


# "Page 1", "step 2 of 3", "part 2": a place in a row, not a figure. Only as a label that stands on its own, between the ends of
# a line or marks, small, and with no unit behind it: "step 5 times", "one step 50%", "we bring you to page 1" stay figures.
_PLACE_IN_A_ROW = re.compile(
    r"(?:^|(?<=[:;,.!?(\[–—|])|(?<= - ))[ \t]*(?:page|step|part|lesson|chapter|slide|पेज|पृष्ठ|चरण|कदम|क़दम|भाग|पाठ)[ \t]+(?:[1-9]|1\d|20)"
    r"(?:[ \t]+of[ \t]+(?:[1-9]|1\d|20))?(?=[ \t]*(?:$|[:;!?)\]|।]|[.,](?!\d)|—|[ \t]-[ \t]|–[ \t]))", re.I | re.M)
_SEARCH_PLACE = re.compile(r"\b(?:google|bing|seo|search|rank\w*|results?)\b|गूगल|सर्च|रैंक", re.I)  # a place in a search is a promise


def _without_places(text: str) -> str:
    return "\n".join(x if _SEARCH_PLACE.search(x) else _PLACE_IN_A_ROW.sub(" ", x) for x in text.split("\n"))


def numbers_outside(text: str, allowed: set[str], percents: set[str] | None = None) -> list[str]:
    """Numbers in ``text`` that are not figures of the verified calculation (list numbering and "step 2" excluded).
    ``percents``: a number written as a percentage must also be one of the calculation's percentages (a year count
    of 18 never licenses an "18%")."""
    allowed_n = {a.replace(",", "") for a in allowed}
    text = lang.ascii_digits(text)
    out = [m for m in _NUM.findall(_without_places(text)) if m.replace(",", "") not in allowed_n]
    if percents is not None:
        pct_n = {a.replace(",", "") for a in percents}
        out += [f"{m}%" for m in _PCT.findall(text) if m.replace(",", "") in allowed_n
                and m.replace(",", "") not in pct_n]
    return out


def _allowed_percents(calc: fin.VerifiedCalculation | None) -> set[str]:
    """The percentages a verified calculation may show: percent figures and every percentage its own sentences,
    assumptions and disclosure state."""
    if calc is None:
        return set()
    out: set[str] = set()
    for f in calc.figures:
        if f.unit == "percent":
            out |= set(_NUM.findall(f.text))
        out |= set(_PCT.findall(f.text)) | set(_PCT.findall(f.claim)) | set(_PCT.findall(f.label))
    for s in calc.series:
        if s.unit == "percent":
            for _x, v in s.points:
                out |= set(_NUM.findall(str(v))) | set(_NUM.findall(dset.point_text(calc, v)))
    for a in (*calc.assumptions, calc.disclosure, calc.method, *(c for _l, c, _s in getattr(calc, "changes", ()))):
        out |= set(_PCT.findall(a))
    return out


def _allowed_numbers(calc: fin.VerifiedCalculation | None) -> set[str]:
    if calc is None:
        return set()
    out: set[str] = set()
    for f in calc.figures:
        out |= set(_NUM.findall(f.text)) | set(_NUM.findall(f.claim)) | set(_NUM.findall(f.label))
    for s in calc.series:  # milestones show verified series points in the same deterministic formatting
        for x, v in s.points:
            out |= set(_NUM.findall(str(x))) | set(_NUM.findall(dset.point_text(calc, v)))
    for _l, ch, _s in getattr(calc, "changes", ()):
        out |= set(_NUM.findall(ch))
    out |= set(_NUM.findall(calc.disclosure))
    for a in calc.assumptions:
        out |= set(_NUM.findall(a))
    return out


def _copy_point(p: str) -> Point:
    """One point of a supplied script, never cut: "Title: text", or one sentence that is its own title."""
    title, sep, rest = p.partition(":")
    return Point(title.strip(), rest.strip(), p) if sep and rest.strip() and len(title) <= 60 else Point(p, "", p)


CELL_CHARS = 130
LIST_ITEM_CHARS = 90  # what a row of a list shows without small print


def _listed(points: tuple[Point, ...]) -> tuple[str, ...]:
    """The rows of a list of points: each point in full, or, when that would be small print, their own short titles
    (a voice still says the full text)."""
    full = tuple(p.narration for p in points)
    most = LIST_ITEM_CHARS if lang.devanagari_share(" ".join(full)) < 0.5 else 42  # taller lines: fewer fit a row
    if all(p.title and p.text for p in points) and max(map(lang.visible_len, full), default=0) > most:
        return tuple(p.title for p in points)
    return full


def _kicker(topic: str, limit: int = 28) -> str:
    """A short label from the caller's topic: whole words only, never ending on a connecting word."""
    words: list[str] = []
    for w in topic.split(",")[0].split():
        if words and len(" ".join([*words, w])) > limit:
            break
        words.append(w)
    joining = {"a", "an", "and", "at", "before", "by", "for", "from", "in", "of", "on", "or", "the", "to", "with"}
    while len(words) > 1 and words[-1].lower() in joining:
        words.pop()
    return " ".join(words)[:limit]


def _topic_from_copy(req: BriefRequest) -> Topic:
    c = req.copy_override
    assert c is not None
    if not (c.headline and c.key_message and len(c.points) >= 3 and c.takeaway):
        raise BriefRefused("COPY_INCOMPLETE", "caller copy needs headline, key_message, three points and takeaway")
    pts = tuple(_copy_point(p) for p in c.points)
    hook = c.hook or c.headline
    hi = req.language == "hi"
    return Topic(key="caller_copy", label=req.topic, match=(), kicker=_kicker(req.topic) if lang.matches(req.topic, req.language) else "", objective="explain_concept",
                 audience_label="Audience named in the approved script", audience_description="As in the approved "
                 "script (not reported here).", audience_level="building", questions=(),
                 angles=(c.key_message,), hooks={p: hook for p in HOOK_PATTERNS}, headline=c.headline,
                 highlight=c.highlight, key_message=c.key_message, points=pts, myth=c.myth, fact=c.fact,
                 fact_why="", checklist=_listed(pts[:6]), takeaway=c.takeaway,
                 # one request to save is enough
                 cta="" if re.search(r"\b(save|keep|bookmark)\b" if not hi else "सेव|सहेज", c.takeaway, re.I)
                 else lang.next_step(req.language, f"{req.topic} {c.headline}", c.takeaway))


def _pictures(req: BriefRequest) -> tuple[str, ...]:
    """The script's own picture ideas; each one belongs to one passage, so a wrong count is refused, never cut."""
    from brain_nexus.media.creative import artwork as art

    c = req.copy_override
    if c is None or not c.pictures:
        return ()
    if not c.exact or len(c.pictures) != len(c.points) + 2:
        raise BriefRefused("COPY_PICTURES_MISMATCH", "picture ideas need a finished script (exact) and one idea for the "
                           "opening, each point and the closing", {"given": len(c.pictures), "wanted": len(c.points) + 2})
    if hits := [p[:80] for p in c.pictures if art.screen_prompt(p) or lang.devanagari_share(p) > 0]:
        raise BriefRefused("ARTWORK_PROMPT_REFUSED", "a picture idea fails the imagery rules (English words, no money "
                           "signs, logos or known people)", {"ideas": hits})
    return c.pictures


def _topic_from_data(req: BriefRequest) -> Topic:
    """The words of a chart or market update: what the table says and where it comes from, nothing else (no cause, no
    outlook: those need a sourced script)."""
    assert req.dataset is not None
    d = req.dataset
    ds = dset.build(d)
    lead = ds.figures[0].claim
    pts = [Point(d.title, "", lead)]
    if d.shape == "trend":
        hi, lo = ds.figure("highest"), ds.figure("lowest")
        pts = [Point("Start and end", lead, lead), Point("Highest value", hi.claim, hi.claim),
               Point("Lowest value", lo.claim, lo.claim)]
    elif d.shape == "snapshot":
        pts = [Point(r.label, f.claim, f.claim) for r, f in zip(d.rows, ds.figures, strict=True)]
    else:
        ranked = sorted(d.rows, key=lambda r: -r.value)
        pts = [Point(r.label, f"{d.measure}: {dset.value_text(r.value, d.unit)}.",
                     f"{r.label}: {dset.value_text(r.value, d.unit)}.") for r in ranked]
    kick = "Market update" if d.market else "In numbers"
    return Topic(key="supplied_data", label=req.topic, match=(), kicker=kick, objective="explain_concept",
                 audience_label="Readers who want the figures with their source",
                 audience_description="Readers of a factual update; no advice and no outlook.", audience_level="building",
                 questions=(f"{d.title}: what do the figures show?",), angles=(lead,),
                 hooks={p: d.title for p in HOOK_PATTERNS}, headline=d.title, highlight="", key_message=lead,
                 points=tuple(pts), myth="", fact="", fact_why="", checklist=(),
                 takeaway="Read figures together with their date and source.", cta="Save this for reference.",
                 concept="figures laid out for comparison")


def _check_language(req: BriefRequest) -> None:
    """The approved words are in the language of the piece (nothing here translates)."""
    c = req.copy_override
    if req.language == "hi" and c is None:
        raise BriefRefused("COPY_REQUIRED", "a Hindi piece is made from approved Hindi words; the sandbox copy is "
                           "English only")
    if c is None:
        return
    parts = [x for x in (c.headline, c.hook, c.key_message, *c.points, c.myth, c.fact, c.takeaway) if x]
    wrong = [x for x in parts if not lang.matches(x, req.language)]
    # single words of the other language inside a point are normal; a whole line of it is not
    if wrong and (req.language == "hi" or not lang.matches(" ".join(parts), "en")):
        raise BriefRefused("COPY_LANGUAGE_MISMATCH", f"the piece is in {'Hindi' if req.language == 'hi' else 'English'}"
                           ", the supplied words are not", {"lines": [x[:80] for x in wrong[:5]]})
    if bad := lang.prohibited(" ".join(parts)):
        raise BriefRefused("COPY_POLICY_BLOCKED", "copy promises a result or presses to trade", {"phrases": bad})


def _resolve_topic(req: BriefRequest) -> Topic:
    _check_language(req)
    if req.language == "hi":
        return _topic_from_copy(req)
    if req.dataset is not None and req.copy_override is None:
        return _topic_from_data(req)
    if req.copy_override is not None and req.topic_key is None and (
            (known := match_topic(req.topic)) is None or known.key in SCRIPT_FIRST or req.category != "finance"
            or req.dataset or req.copy_override.exact):
        return _topic_from_copy(req)
    t = match_topic(req.topic, req.topic_key)
    if t is None:
        raise BriefRefused("TOPIC_NOT_IN_PLAYBOOK", "no sandbox copy for this topic; supply an approved script "
                           "(copy_override)", {"known_topics": sorted(TOPICS)})
    if req.copy_override is not None:  # approved copy replaces the playbook text, keeps the topic's structure
        c = req.copy_override
        pts = tuple(_copy_point(p) for p in c.points) or t.points
        t = Topic(**{**t.__dict__, "headline": c.headline or t.headline, "highlight": c.highlight if c.headline
                     else t.highlight, "key_message": c.key_message or t.key_message, "points": pts,
                     "myth": c.myth or t.myth, "fact": c.fact or t.fact, "takeaway": c.takeaway or t.takeaway,
                     "hooks": {**t.hooks, **({p: c.hook for p in HOOK_PATTERNS} if c.hook else {})}})
    return t


def _calculation(req: BriefRequest, topic: Topic) -> dset.Numbers | None:
    if req.dataset is not None:
        if req.calc_kind or req.calc_inputs:
            raise BriefRefused("ONE_SOURCE_OF_NUMBERS", "an item takes its figures from a calculation or a data set, "
                               "not from both")
        try:
            return dset.accept(req.dataset)
        except fin.CalculationRefused as e:
            raise BriefRefused(e.code, e.message) from e
    kind, inputs = (req.calc_kind, req.calc_inputs) if req.calc_kind else (topic.calc or (None, None))
    if kind is None:
        return None
    if req.calc_inputs and not req.calc_kind and topic.calc:
        inputs = {**topic.calc[1], **req.calc_inputs}
    try:
        calc = fin.compute(kind, dict(inputs or {}))
        fin.verify(calc)
    except fin.CalculationRefused as e:
        raise BriefRefused(e.code, e.message) from e
    return calc


def _number_hook(calc: fin.VerifiedCalculation) -> str:
    f = calc.figure
    k = calc.kind
    if k == "sip_growth":
        return f"{f('monthly_amount').text} a month, {f('years').text}: about {f('final_value').text}"
    if k == "lumpsum_growth":
        return f"{f('amount').text} left for {f('years').text}: about {f('final_value').text}"
    if k == "cost_of_delay":
        return f"Waiting {f('delay_years').text} can cost about {f('difference').text}"
    if k == "inflation_erosion":
        return f"After {f('years').text}, {f('amount').text} buys what {f('real_value').text} buys today"
    if k == "expense_ratio_drag":
        return f"A {f('difference').text} gap from yearly costs alone"
    if k == "emergency_fund":
        return f"{f('months').text} of expenses: a {f('target').text} safety net"
    return calc.figures[0].claim


def _comparison_sides(calc: fin.VerifiedCalculation | None, topic: Topic) -> tuple[SideSpec, ...]:
    if calc is not None and calc.kind in ("cost_of_delay", "expense_ratio_drag"):
        a, b = (("start_now", "start_later") if calc.kind == "cost_of_delay"
                else ("value_low_cost", "value_high_cost"))
        fa, fb = calc.figure(a), calc.figure(b)
        top = max(fa.value, fb.value) or 1.0
        if calc.kind == "cost_of_delay":
            cap = {a: f"Over {calc.figure('years').text}", b: f"Starts after {calc.figure('delay_years').text}"}
        else:
            cap = {a: f"After {calc.figure('years').text}", b: f"After {calc.figure('years').text}"}
        return (SideSpec(label=fa.label, figure=fa.text, caption=cap[a], ratio=round(fa.value / top, 4)),
                SideSpec(label=fb.label, figure=fb.text, caption=cap[b], ratio=round(fb.value / top, 4)))
    if isinstance(calc, dset.SourcedDataset) and calc.kind == "dataset_compare" and len(calc.request.rows) == 2:
        top = max(r.value for r in calc.request.rows) or 1.0
        if min(r.value for r in calc.request.rows) >= 0:
            return tuple(SideSpec(label=r.label, figure=dset.value_text(r.value, calc.request.unit),
                                  caption=calc.request.measure, ratio=round(r.value / top, 4))
                         for r in calc.request.rows)
    if topic.sides:
        return tuple(SideSpec(label=lab, points=pts) for lab, pts in topic.sides)
    return ()


def _milestones(calc: fin.VerifiedCalculation | None) -> tuple[tuple[str, str], ...]:
    if calc is None or not calc.series or len(calc.series[0].points) < 3:
        return ()
    if isinstance(calc, dset.SourcedDataset):  # every supplied value or none: a skipped one could be the point
        rows = calc.series[0].points
        return tuple((x, dset.point_text(calc, v)) for x, v in rows) if (
            calc.kind == "dataset_trend" and len(rows) <= 6 and min(v for _x, v in rows) >= 0) else ()
    pts = calc.series[0].points
    end = len(pts) - 1
    step = max(1, -(-end // 5))  # equal distances, six rows at most: a skipped month would change the pace shown
    idx = list(range(0, len(pts), step))
    if idx[-1] != end:
        idx = [*(idx[:-1] if len(idx) > 5 or end - idx[-1] < step / 2 else idx), end]
    return tuple((str(pts[i][0]), dset.point_text(calc, pts[i][1]))
                 for i in idx)


def _available(topic: Topic, calc: fin.VerifiedCalculation | None, language: str = "en") -> dict[str, bool]:
    """What the item can show. The labels of a calculation are English: in another language it only backs the numbers
    in the approved words."""
    calc = calc if language == "en" else None
    sides = _comparison_sides(calc, topic)
    return {"figure": calc is not None, "series": bool(calc and calc.series and (len(calc.series[0].points) >= 3 or calc.kind.startswith("dataset_"))),
            "sequence": bool(_milestones(calc)),
            "comparison": len(sides) == 2,
            # a cell of a grid holds a short text; longer supplied ones are told one by one or listed by title
            "points": len(topic.points) >= 3 and not (_supplied(topic) and max(
                len(p.text or p.title) for p in topic.points[:4]) > CELL_CHARS), "myth_fact": bool(topic.myth and
                                                                                               topic.fact),
            "checklist": len(topic.checklist) >= 3}


def eligible_families(fmt_layouts: tuple[str, ...], avail: dict[str, bool]) -> list[LayoutFamily]:
    out: list[LayoutFamily] = []
    for fam in fmt_layouts:
        d = LAYOUTS[fam]
        need_ok = all(avail.get(n, False) for n in d.needs)
        if fam == "checklist_card":
            need_ok = need_ok and avail["checklist"]
        if need_ok:
            out.append(fam)  # type: ignore[arg-type]
    return out or ["editorial_split"]


LEAD_ROLE: dict[str, Role] = {"data_hero": "figure", "timeline_flow": "timeline", "comparison_split": "comparison",
                              "myth_fact": "myth_fact", "framework_grid": "framework",
                              "checklist_card": "checklist", "editorial_split": "cover",
                              "typographic_poster": "cover"}
# hook patterns that read well over each lead unit (a figure-led unit never repeats its number in the headline)
HOOK_FOR_ROLE: dict[str, tuple[HookPattern, ...]] = {
    "figure": ("question", "contrast", "scenario"), "timeline": ("question", "contrast", "number_led", "scenario"),
    "comparison": ("question", "contrast", "scenario", "number_led"), "myth_fact": ("myth", "question"),
    "checklist": ("checklist", "question"), "framework": ("question", "contrast"),
    "cover": ("question", "contrast", "number_led", "scenario", "myth")}


def _hook_patterns(topic: Topic, calc: fin.VerifiedCalculation | None, lead: LayoutFamily) -> list[HookPattern]:
    out: list[HookPattern] = []
    for p in HOOK_FOR_ROLE[LEAD_ROLE[lead]]:
        if p == "myth" and not (topic.myth and topic.fact):
            continue
        if p == "checklist" and len(topic.checklist) < 3:
            continue
        if p == "number_led" and calc is None and "number_led" not in topic.hooks:
            continue
        if p in topic.hooks or p == "number_led":
            out.append(p)
    return out or ["question"]


def _hook(topic: Topic, pattern: HookPattern, calc: fin.VerifiedCalculation | None, n_check: int) -> str:
    if pattern == "number_led" and calc is not None and topic.key not in ("caller_copy", "supplied_data"):
        return _number_hook(calc)
    h = topic.hooks.get(pattern) or topic.hooks.get("question") or topic.headline
    return h.replace("{n}", COUNT_WORDS.get(n_check, str(n_check)))


# ---- unit planning ----------------------------------------------------------------------------------------------
def _unit_roles(kind: str, fmt_key: str, n: int, lead: LayoutFamily, avail: dict[str, bool],
                presenter: str, points: int, requested: bool,
                supplied: bool = False, exact: bool = False) -> tuple[list[Role], list[bool]]:
    """Content role of every unit plus whether the presenter appears in it (full: every unit; alternate: the
    presenter carries the talking units and B-roll motion graphics carry the data units).

    Mission 42: no unit repeats another one. When the topic has fewer kinds of unit than ``n``, single-point units
    (at most ``points``, each about another point) fill a requested count or a gap of two and more; otherwise fewer than
    ``n`` roles are returned. ``supplied`` (the caller's script): every point is told exactly once, alone or, when there
    are fewer units than points, in a list of two and more (``_groups``); a long video closes with a labelled recap."""
    first = LEAD_ROLE[lead]
    if kind in ("static", "thumbnail"):
        return [first], [False]
    middle: list[Role] = []
    for role, ok in (("figure", avail["figure"]), ("framework", avail["points"]), ("myth_fact", avail["myth_fact"]),
                     ("comparison", avail["comparison"]), ("timeline", avail["sequence"]),
                     ("checklist", avail["checklist"])):
        if ok and role != first:
            middle.append(role)  # type: ignore[arg-type]
    body_n = max(0, n - 2)
    if supplied:
        rest = [x for x in middle if x not in ("framework", "checklist")]
        opening: list[Role] = ["cover"] if fmt_key == "longform_education" and first not in ("cover", "framework",
                                                                                            "checklist") else []
        recap: list[Role] = ["framework"] if fmt_key == "longform_education" and body_n >= 4 else []
        rest = rest[:max(0, body_n - len(opening) - len(recap) - 1)]
        slots = max(0, body_n - len(opening) - len(rest) - len(recap))
        middle = [*opening, *("point" if size == 1 else "checklist" for size in _groups(points, slots)), *rest, *recap]
    elif fmt_key == "longform_education":
        extra = max(4, body_n - len(middle))
        lead_in = min(points, 2)
        tail = min(points - lead_in, extra - 2)
        middle = [*(["point"] * lead_in), *middle, *(["point"] * tail)]  # type: ignore[list-item]
    elif (gap := body_n - len(middle)) > (0 if requested else 1):
        at = middle.index("framework") if "framework" in middle else 0  # the points first, then their overview
        middle[at:at] = ["point"] * min(gap, points)  # type: ignore[list-item]
    roles: list[Role] = [first, *middle[:body_n], "takeaway"]
    roles = roles[:n] if n >= 2 else roles[:1]
    return roles, _presenter_units(roles, middle=not exact or presenter == "full", back=presenter == "full") if presenter in ("full", "alternate") else [False] * len(roles)


def _presenter_units(roles: list[Role], *, middle: bool = True, back: bool = False) -> list[bool]:
    """The units the presenter speaks on camera: the opening and the closing; in a draft of five units and more also the
    talking one nearest to the middle (``middle``; in a hybrid piece a finished script does without, in a presenter video the
    presenter comes back for it: the owner wants to see who speaks for about half of the time). The others are told by the
    same voice over their own diagrams and places: a face that stays for a whole Short tires the eye, and every second of
    it is paid for."""
    n = len(roles)
    on = {0, n - 1}
    if back and n == 4:
        on.add(2)
    elif middle and n >= 5:
        on.add(min(range(2, n - 2), key=lambda i: (roles[i] not in ("point", "myth_fact"), abs(i - (n - 1) / 2), i)))
    return [i in on for i in range(n)]


def _groups(points: int, slots: int) -> list[int]:
    """Sizes of ``points`` split over at most ``slots`` consecutive units, as evenly as possible."""
    k = min(points, slots)
    return [points // k + (i < points % k) for i in range(k)] if k else []


def _low(t: str) -> str:
    return t[:1].lower() + t[1:] if t[1:2].islower() or t[1:2] == " " else t


def _milestone_line(calc: dset.Numbers, miles: tuple[tuple[str, str], ...]) -> str:
    if isinstance(calc, dset.SourcedDataset):
        return f"{calc.request.measure}: " + "; ".join(f"{a}, {b}" for a, b in miles) + "."
    """The timeline in words, from the same verified series points the unit shows."""
    def when(x: str) -> str:
        return f"{x[1:]} {'years' if x[0] == 'Y' else 'months'}" if x[:1] in ("Y", "M") and x[1:].isdigit() else x

    label = calc.series[0].label
    what = f"with a {label}, the amount" if label.lower().endswith("cost") else _low(label)
    mid, last = miles[len(miles) // 2], miles[-1]
    return (f"On the assumptions shown, {what} is about {mid[1]} after {when(mid[0])} and about {last[1]} after "
            f"{when(last[0])}.")


def _sides_line(sides: tuple[SideSpec, ...]) -> str:
    """Both sides in one sentence, so that shortening a script can never keep only one of them."""
    # "At 0.5% yearly cost" is said without its "At": after "... the long run?" it reads like a trade ("long at 5")
    parts = [f"{sd.label.removeprefix('At ')}: about {sd.figure}" if sd.figure else
             f"{sd.label}: {', '.join(_low(x) for x in sd.points)}" for sd in sides]
    return f"{parts[0]}; {_low(parts[1])}."


def _family_for(role: Role, lead: LayoutFamily, i: int, fmt_layouts: tuple[str, ...]) -> LayoutFamily:
    if i == 0:
        return lead
    fam = ROLE_FAMILY.get(role, "editorial_split")
    if fam not in fmt_layouts:
        fam = lead
    return fam


def _supplied(topic: Topic) -> bool:
    """The points are the caller's own (``_topic_from_copy``): the units tell each one once, never the same list twice."""
    return topic.key == "caller_copy" or any(not p.text for p in topic.points)


def _units(topic: Topic, calc: fin.VerifiedCalculation | None, design: DesignChoice, roles: list[Role],
           presenter: list[bool], fmt_layouts: tuple[str, ...], hook: str, hook_pattern: HookPattern, angle: str,
           slot: int, language: str = "en", pictures: tuple[str, ...] = (),
           scenes: tuple[SceneDirection, ...] = ()) -> tuple[ContentUnit, ...]:
    calc = calc if language == "en" else None

    def lab(key: str) -> str:
        return lang.label(language, key)

    out: list[ContentUnit] = []
    point_i = 0
    sides = _comparison_sides(calc, topic)
    miles = _milestones(calc)
    hero_key = None
    if calc is not None:
        hero_key = {"sip_growth": "final_value", "lumpsum_growth": "final_value", "cost_of_delay": "difference",
                    "inflation_erosion": "real_value", "expense_ratio_drag": "difference",
                    "emergency_fund": "target"}.get(calc.kind, calc.figures[0].key)
    data = calc if isinstance(calc, dset.SourcedDataset) else None
    diff_claim = (calc.figure("difference").claim if calc is not None and calc.kind in (
        "cost_of_delay", "expense_ratio_drag") else "")
    lead_head = hook if len(hook) <= 90 else topic.headline
    used_comp: dict[str, int] = {}
    cells = tuple((p.title, p.text) for p in topic.points[:4])
    say = hook if hook[-1:] in ".?!।" else hook + ("।" if language == "hi" else ".")
    supplied = _supplied(topic)
    told = 0  # supplied script: the points told so far, by the units after the lead
    groups = iter(_groups(len(topic.points), sum(r in ("point", "checklist") for r in roles[1:])))
    for i, role in enumerate(roles):
        fam = _family_for(role, design.layout_family, i, fmt_layouts)
        comps = LAYOUTS[fam].compositions
        if i == 0:
            comp = design.composition
        else:
            start = comps.index(design.composition) if design.composition in comps else 0
            comp = comps[(start + used_comp.get(fam, 0) + 1 + slot) % len(comps)]
        used_comp[fam] = used_comp.get(fam, 0) + 1
        base: dict[str, Any] = {"unit_id": f"u{i + 1:02d}", "index": i, "role": role, "layout_family": fam,
                                "composition": comp, "kicker": topic.kicker, "presenter": presenter[i]}
        head = lead_head if i == 0 else ""
        if pictures:  # a unit that tells several points shows the first one
            base["picture_idea"] = pictures[0] if i == 0 else pictures[-1] if role == "takeaway" else \
                pictures[told + 1] if role in ("point", "checklist") else ""
        if len(scenes) == len(topic.points) + 2 and (told_by := scenes[0] if i == 0 else scenes[-1] if role == "takeaway" else
                                                     scenes[told + 1] if role in ("point", "checklist") else None) is not None:
            base |= {"treatment": told_by.treatment, "diagram": told_by.diagram}
        if role == "cover":
            u = ContentUnit(**base, headline=head or topic.headline,
                            highlight=topic.highlight if (head or topic.headline) == topic.headline else "",
                            body=topic.key_message,  # a supplied script's points are told by the units that follow
                            points=tuple(p.title for p in topic.points[:3]) if not supplied or (  # on a single page nothing follows
                                len(roles) == 1 and all(p.text for p in topic.points[:3])) else (),
                            narration=(f"{say} " if i == 0 else "") + topic.key_message)
        elif role == "figure" and calc is not None and hero_key:
            f = calc.figure(hero_key)
            others = [x for x in calc.figures if x.key != hero_key and x.unit == "INR"][:2] if data is None else \
                [x for x in data.figures if x.key in ("change", "gap")]
            u = ContentUnit(**base, headline=head or topic.headline, highlight="" if head else topic.highlight,
                            figure_key=hero_key, figure=f.text,
                            figure_label=(f"{f.label} at the assumptions below" if calc.kind != "emergency_fund"
                                          and data is None else f.label),
                            figure_caption="; ".join(f"{x.label}: {x.text}" for x in others), chart=True,
                            narration=(f"{say} " if i == 0 else "") + f.claim)
        elif role == "timeline" and miles:
            shrink = calc is not None and calc.kind == "inflation_erosion"
            u = ContentUnit(**base, headline=head or (f"{data.request.measure} over time" if data is not None
                                                      else "How buying power shrinks over time" if shrink
                                                      else "How the amount builds over time"),
                            milestones=miles, body=topic.key_message,
                            narration=(f"{say} " if i == 0 else "")
                            + (topic.key_message if calc is None else calc.figures[0].claim if "figure" not in roles
                               and "comparison" not in roles else _milestone_line(calc, miles)))
        elif role == "comparison" and len(sides) == 2:
            u = ContentUnit(**base, headline=head or (angle if len(angle) <= 80 else topic.headline), sides=sides,
                            body=(diff_claim or topic.key_message)[:220],
                            narration=(f"{say} " if i == 0 else "")
                            + (_sides_line(sides) if ("figure" if diff_claim else "cover") in roles
                               else diff_claim or topic.key_message))
        elif role == "myth_fact":
            mh = head if (i == 0 and hook_pattern == "question") else lab("myth_or_fact")
            # a lead myth/fact unit opens with the item's hook (a myth-pattern hook already states the myth)
            lead_in = "" if i else (f"{say} " if hook_pattern == "myth" else f"{say} {lab('myth')}: {topic.myth} ")
            u = ContentUnit(**base, headline=mh, myth=topic.myth, fact=topic.fact, body=topic.fact_why,
                            narration=(f"{lead_in}{lab('fact')}: {topic.fact} {topic.fact_why}" if i == 0
                                       else ("" if hook_pattern == "myth" else f"{lab('myth')}: {topic.myth} ")
                                       + f"{lab('fact')}: {topic.fact} {topic.fact_why}").strip())
        elif supplied and role in ("framework", "checklist") and i == 0:  # shows every point; the next units tell them
            u = ContentUnit(**base, headline=head, cells=cells if role == "framework" else (),
                            points=_listed(topic.points[:6]) if role == "checklist" else (),
                            # a single picture with a list of titles says its main point, not only "save this"
                            body="" if role != "checklist" else topic.key_message if len(roles) == 1 and _listed(
                                topic.points[:6])[0] == topic.points[0].title and topic.points[0].text
                            else topic.takeaway, narration=f"{say} {topic.key_message}")
        elif supplied and role == "framework":  # the recap of a long video: a list of every point
            base |= {"role": "checklist", "layout_family": "checklist_card",
                     "composition": LAYOUTS["checklist_card"].compositions[0]}
            u = ContentUnit(**base, headline=lab("recap"), points=tuple(p.title for p in topic.points[:6]),
                            narration=lab("recap_lead") + "; ".join(_low(p.title.rstrip(".।")) for p in topic.points[:6])
                            + ("." if language == "en" else "।"))
        elif supplied and role in ("point", "checklist"):
            mine = topic.points[told:told + next(groups)]
            head = mine[0].title if len(mine) == 1 else lab("more" if told else "remember")
            told += len(mine)
            u = ContentUnit(**base, headline=head, body=mine[0].text if len(mine) == 1 else "",
                            points=() if len(mine) == 1 else _listed(mine),
                            narration=" ".join(p.narration for p in mine))
        elif role == "framework":
            u = ContentUnit(**base, headline=head or topic.headline, highlight="" if head else topic.highlight,
                            cells=cells, narration=(f"{say} " if i == 0 else "")
                            + " ".join([*([("The main points: " if language == "en" else lab("recap_lead"))
                                           + "; ".join(_low(a).rstrip("।.") for a, _b in cells)
                                           + (". " if language == "en" else "।").strip()]
                                          if "point" in roles else []),
                                        # explained here only when no unit of their own does it
                                        *(p.narration for p in topic.points[roles.count("point"):4])]))
        elif role == "checklist":
            items = tuple(topic.checklist[:6])
            ch = _hook(topic, "checklist", calc, len(items)) if "checklist" in topic.hooks else topic.headline
            u = ContentUnit(**base, headline=head or ch, points=items, body=topic.takeaway,
                            narration="Before you start, check: " + "; ".join(items) + ".")
        elif role == "takeaway":
            u = ContentUnit(**base, headline=topic.takeaway, body=topic.cta, narration=f"{topic.takeaway} {topic.cta}")
        else:  # point
            p = topic.points[point_i % len(topic.points)]
            point_i += 1
            u = ContentUnit(**base, headline=p.title, body=p.text, narration=p.narration)
        out.append(u)
    # storytelling: no two units of one item carry the same headline (an audience question or another angle instead)
    alts = [*topic.questions, *topic.angles, topic.key_message]
    used: set[str] = set()
    final: list[ContentUnit] = []
    for u in out:
        if u.index > 0 and u.headline.strip().lower() in used:
            alt = next((a for a in alts if len(a) <= 90 and a.strip().lower() not in used), None)
            if alt:
                u = u.model_copy(update={"headline": alt, "highlight": u.highlight if u.highlight in alt else ""})
        used.add(u.headline.strip().lower())
        final.append(u)
    return tuple(final)


# ---- timing -------------------------------------------------------------------------------------------------------
def timed_text(u: ContentUnit, voiced: bool) -> str:
    """The text a scene is timed by: its narration when voiced, otherwise the on-screen copy a viewer reads."""
    if voiced:
        return (u.narration or u.headline)[:1500]
    parts = [u.headline, u.figure, u.figure_label, u.body, *u.points, *(f"{a} {b}".strip() for a, b in u.cells),
             u.myth, u.fact, *(f"{s.label} {s.figure}".strip() for s in u.sides),
             *(f"{a} {b}" for a, b in u.milestones)]
    return " ".join(p for p in parts if p)[:1500] or u.headline


def scene_ms(u: ContentUnit, voiced: bool, wps: float) -> int:
    """Estimated scene length with the storyboard's own rules (lead-in, narration estimate, tail, minimum)."""
    from brain_nexus.media.composer.storyboard import LEAD_IN_MS, MIN_SCENE_MS, TAIL_MS, estimate_narration_ms

    kind = "presenter" if u.presenter else "kinetic_text"
    return max(MIN_SCENE_MS[kind], LEAD_IN_MS + estimate_narration_ms(timed_text(u, voiced), wps) + TAIL_MS)


def _shorter(u: ContentUnit, voiced: bool) -> ContentUnit | None:
    """One step shorter timed text for a unit (None when nothing more can go without losing its message).
    Voiced: drop the last narration sentence (the first one carries the unit), a checklist reads three items. A myth is
    never spoken without its fact, and a unit that shows figures never loses the verified claim that explains them.
    No voice: supporting copy goes first, then lists keep three items, cells keep their titles."""
    from brain_nexus.agents.central_brain.compliance import split_sentences

    tongue = "hi" if lang.devanagari_share(u.narration) > 0.5 else "en"
    if voiced:
        if u.role in ("figure", "timeline", "comparison"):
            return None
        if u.role == "myth_fact":
            head, sep, tail = u.narration.partition(f"{lang.label(tongue, 'fact')}: {u.fact}")
            if tail.strip():
                return u.model_copy(update={"narration": head + sep})
            if head.startswith(lang.label(tongue, "myth") + ": ") and u.index > 0:  # the myth stays on screen beside the fact
                return u.model_copy(update={"narration": sep})
            return None
        sents = split_sentences(u.narration) if tongue == "en" else lang.sentences(u.narration)
        if len(sents) > 1:
            return u.model_copy(update={"narration": " ".join(sents[:-1])})
        if u.narration.startswith("Before you start, check: ") and len(u.points) > 3 and not u.narration.endswith(
                "on screen."):
            return u.model_copy(update={"narration": "Before you start, check: " + "; ".join(u.points[:3])
                                        + "; the rest are on screen."})
        return None
    if u.body:
        return u.model_copy(update={"body": ""})
    if u.figure_caption:
        return u.model_copy(update={"figure_caption": ""})
    if len(u.points) > 3:
        return u.model_copy(update={"points": u.points[:3]})
    if any(b for _a, b in u.cells):
        return u.model_copy(update={"cells": tuple((a, "") for a, _b in u.cells)})
    if any(s.caption for s in u.sides):
        return u.model_copy(update={"sides": tuple(s.model_copy(update={"caption": ""}) for s in u.sides)})
    return None


def duration_limits(spec: Any) -> tuple[int | None, int | None]:
    hi = spec.max_duration_ms
    if hi and spec.profile_max_duration_s:
        hi = min(hi, int(spec.profile_max_duration_s) * 1000)
    return spec.min_duration_ms, hi


def _fit_timing(units: tuple[ContentUnit, ...], fmt: Any, spec: Any, *, own_words: bool = False
                ) -> tuple[tuple[ContentUnit, ...], TimingPlan | None]:
    """Plan every timed format inside its platform limits BEFORE anything is rendered: the longest scene is shortened
    one step at a time (``_shorter``); when nothing more can go the brief is refused (never truncated mid-sentence,
    never sped up). A script is timed as a Short."""
    if fmt.key not in NARRATION_WPS:
        return units, None
    if fmt.kind == "text":
        from brain_nexus.media.composer.spec import spec_for

        spec = spec_for("youtube_short")
    voiced, wps = fmt.key in VOICED_FORMATS, NARRATION_WPS[fmt.key]
    lo, hi = duration_limits(spec)
    target = int(hi * DURATION_HEADROOM) if hi else None
    us, trimmed = list(units), []
    cap = SCENE_CAP_MS.get(fmt.key)
    for i in range(len(us)):  # pacing: shorten a scene that holds one layout too long (kept when it cannot shrink)
        while cap and scene_ms(us[i], voiced, wps) > cap and (s := _shorter(us[i], voiced)) is not None:
            us[i] = s
            trimmed += [] if s.unit_id in trimmed else [s.unit_id]
    while target is not None and sum(scene_ms(u, voiced, wps) for u in us) > target:
        for i in sorted(range(len(us)), key=lambda k: (-scene_ms(us[k], voiced, wps), k)):
            s = _shorter(us[i], voiced)
            if s is not None:
                us[i] = s
                trimmed += [] if s.unit_id in trimmed else [s.unit_id]
                break
        else:
            est = sum(scene_ms(u, voiced, wps) for u in us)
            raise BriefRefused("SCRIPT_TOO_LONG_FOR_FORMAT", f"{len(us)} units need about {est} ms; {fmt.key} allows "
                               f"{hi} ms (planned to {target} ms): use fewer units",
                               {"estimated_ms": est, "max_ms": hi, "target_ms": target, "units": len(us)})
    for i, u in enumerate(us):  # a list that lost an item no longer announces it
        if u.role == "checklist" and u.points and not own_words and (h := _recount(u.headline, len(u.points))) != u.headline:
            us[i] = u.model_copy(update={"headline": h, "narration": u.narration.replace(u.headline, h)})
    scenes = tuple(scene_ms(u, voiced, wps) for u in us)
    if lo is not None and sum(scenes) < lo:
        raise BriefRefused("SCRIPT_TOO_SHORT_FOR_FORMAT", f"{len(us)} units give about {sum(scenes)} ms; {fmt.key} "
                           f"needs at least {lo} ms: use more units",
                           {"estimated_ms": sum(scenes), "min_ms": lo, "units": len(us)})
    return tuple(us), TimingPlan(voiced=voiced, words_per_second=wps, estimated_ms=sum(scenes), target_ms=target,
                                 min_ms=lo, max_ms=hi, scenes_ms=scenes, trimmed_units=tuple(trimmed))


# ---- the brief --------------------------------------------------------------------------------------------------
def _typography(design: DesignChoice, brand_id: str, template_id: str | None) -> TypographySpec:
    from brain_nexus.media.creative import fonts

    fs = fonts.resolve(brand_id, template_id)
    sc = TYPE_SCALES[design.type_scale]
    return TypographySpec(family=fs.family_name, source=fs.source, licence=fs.licence,
                          licence_evidence=fs.licence_evidence, variable_weight=fs.variable_weight,
                          type_scale=sc.scale_id, ratio=sc.ratio, character=TYPE_LABEL[sc.scale_id],
                          hierarchy=tuple(TypeRole(role=lv.role, size_px_at_1080=lv.size_px, weight=lv.weight,
                                                   line_height=lv.line_height, tracking_em=lv.tracking_em,
                                                   case=lv.case, max_lines=lv.max_lines, numerals=lv.numerals)
                                          for lv in sc.levels),
                          problems=tuple(fs.problems))


def _restrictions(fmt_key: str, platform: str, spec: Any, aspects: tuple[str, ...], brand_id: str,
                  template_id: str | None, style_findings: tuple[str, ...], kind: str, lo: int, hi: int
                  ) -> Restrictions:
    from brain_nexus.agents.central_brain.skills_creative import IMAGERY_PROHIBITED

    frames: list[AspectFrame] = []
    for a in aspects:
        fr = THUMB_FRAMES[a] if kind == "thumbnail" else FRAMES[a]
        frames.append(AspectFrame(aspect=a, width=fr[0], height=fr[1], safe_zone=safe_zone(
            a, fr, thumbnail=kind == "thumbnail", brand_id=brand_id, template_id=template_id)))
    brand = ("Sandbox template only: SANDBOX TEMPLATE - NOT BRAND APPROVED (brand kit PENDING owner)",
             "Brand palette roles kept; contrast-corrected roles are recorded in the palette adjustments",
             "No third-party logos, marks or brand names in copy or artwork",
             "Per-brand assets and memory only; no cross-brand reuse", *style_findings)
    financial = ("Numbers only from the verified calculation in this brief; no market data, prices, index levels, "
                 "fund returns or performance claims",
                 "No buy/sell signals, recommendations, targets or personalised advice",
                 "No guaranteed or predicted outcomes; illustrative assumptions are labelled as assumptions",
                 "No regulated calls to action (join, subscribe, open an account, DM)",
                 "Currency INR in Indian grouping (lakh/crore); units on every figure",
                 "Educational disclaimer on every unit; calculation disclosure where a figure appears")
    return Restrictions(
        brand=brand,
        platform=PlatformRestriction(platform=platform, format_key=fmt_key, base_spec=spec.key,
                                     spec_status=spec.status, kind=kind, frames=tuple(frames),
                                     min_duration_ms=spec.min_duration_ms,
                                     max_duration_ms=(min(spec.max_duration_ms, spec.profile_max_duration_s * 1000)
                                                      if spec.max_duration_ms and spec.profile_max_duration_s
                                                      else spec.max_duration_ms),
                                     min_units=lo, max_units=hi),
        financial=financial, prohibited_imagery=tuple(IMAGERY_PROHIBITED))


def _research(topic: Topic, research: dict[str, Any] | None, tenant_id: str, brand_id: str, brief_id: str,
              fmt_key: str) -> tuple[dict[str, Any], list[EvidenceRef], bool]:
    """Mission 40 research bridge (``brief_from_intelligence``): only IDs, keywords and signal kinds are kept;
    research text is untrusted and never enters copy."""
    if not research:
        return ({"status": "not reported", "evidence_refs": [], "keywords": [], "trending": False,
                 "competitor_gap_count": 0}, [], True)
    from brain_nexus.media.composer.creative_brief import ContentGoal, brief_from_intelligence

    base = brief_from_intelligence(
        tenant_id=uuid.uuid5(uuid.NAMESPACE_URL, tenant_id), brand_id=uuid.uuid5(uuid.NAMESPACE_URL, brand_id),
        brief_id=brief_id, goal=ContentGoal.EDUCATE, format_keys=(fmt_key,), topic=topic.label[:120],
        research_context=research.get("research_context") or {}, evidence_items=research.get("evidence_items") or [],
        audience_label=topic.audience_label[:80], audience_description=topic.audience_description[:300],
        synthetic=bool(research.get("synthetic", True)))
    ta = base.primary_topic()
    refs = [EvidenceRef(ref_id=r, kind="research", title="research item (tags: " + ", ".join(
        next((i.get("tags", []) for i in research.get("evidence_items", []) if i.get("id") == r), [])[:4]) + ")",
                        synthetic=bool(research.get("synthetic", True)), rights_basis="recorded on the research "
                        "source (not re-derived here)", used_for="topic relevance and angle selection")
            for r in ta.evidence_refs[:10]]
    gaps = sum(len(c.content_gaps) for c in base.competitors)
    return ({"status": "from intelligence hub", "evidence_refs": list(ta.evidence_refs[:20]),
             "keywords": list(ta.keywords), "trending": ta.trending, "trend_confidence": ta.trend_confidence,
             "competitor_count": len(base.competitors), "competitor_gap_count": gaps,
             "bridge": "media.composer.creative_brief.brief_from_intelligence"}, refs,
            bool(research.get("synthetic", True)))


def _claims_and_policy(text: str, topic: Topic, calc: fin.VerifiedCalculation | None, copy_ref: str,
                       calc_lines: set[str] | None = None, notice: tuple[str, str] = ("finance", "")
                       ) -> tuple[tuple[ClaimRecord, ...], tuple[dict[str, str], ...]]:
    from brain_nexus.agents.central_brain.compliance import FINANCE_DISCLAIMER, claim_ledger, content_policy

    findings = content_policy(text + "\n" + FINANCE_DISCLAIMER, financial=notice[0] == "finance", max_chars=20000)
    policy = tuple(f.as_dict() for f in findings)
    blocks = [f for f in findings if f.severity in ("BLOCK", "HOLD")]
    if blocks:
        raise BriefRefused("COPY_POLICY_BLOCKED", "copy fails the deterministic compliance rules",
                           {"findings": [f.as_dict() for f in blocks]})
    calc_sentences = ({f.claim for f in calc.figures} | set(calc_lines or ())) if calc else set()
    support: dict[str, tuple[str, ...]] = {}
    from brain_nexus.agents.central_brain.compliance import split_sentences

    for s in split_sentences(text):
        if calc and (s in calc_sentences or any(s in c for c in calc_sentences)):
            support[s] = (f"calculation:{calc.calc_id}",)
        else:
            support[s] = (copy_ref,)
    ledger = claim_ledger(text, support)
    bad = [c for c in ledger if c.status == "PROHIBITED"]
    if bad:
        raise BriefRefused("COPY_CLAIM_PROHIBITED", "copy contains predictive or regulated claims",
                           {"claims": [c.as_dict() for c in bad]})
    out = []
    for c in ledger:
        status = c.status
        if c.support and all(x.startswith("calculation:") for x in c.support):
            status = "VERIFIED_CALCULATION"
        out.append(ClaimRecord(claim_id=c.claim_id, statement=c.statement, kind=c.kind, support=c.support,
                               status=status))
    return tuple(out), policy


def build_brief(*, tenant_id: str, brand_id: str, req: BriefRequest, design: DesignChoice, slot: int, batch_id: str,
                topic: Topic, calc: fin.VerifiedCalculation | None, research: dict[str, Any] | None = None,
                dna_refs: tuple[str, ...] = (), dna_influence: tuple[str, ...] = (), hook_pattern: HookPattern,
                template_id: str | None = None, colours: dict[str, str] | None = None,
                guide: ReferenceGuide | None = None) -> StructuredCreativeBrief:
    from brain_nexus.media.composer.brand import resolve_style
    from brain_nexus.media.creative import artwork as art

    fmt, spec = resolve(req.format_key, req.platform)
    brief_id = "bf-" + _h(tenant_id, brand_id, batch_id, slot, req.identity())
    style = resolve_style(brand_id, template_id, colours)
    if guide is not None and guide.light and (guide.light == "dark") != (design.palette_scheme in ("brand_dark", "ink_contrast")):
        design = design.model_copy(update={"palette_scheme": f"brand_{guide.light}"})
    base = style.palette
    # an approved brand kit, and the main colour a person chose for the brand, stand above what a reference shows
    if guide is not None and guide.primary and not style.brand_approved and not (colours or {}).get("primary"):
        base = {**base, "primary": guide.primary, "secondary": mix(guide.primary, "#FFFFFF", 0.3), "accent": guide.accent or base["accent"]}
    palette = derive_palette(base, design.palette_scheme)
    aspects = ((req.aspect,) + tuple(a for a in fmt.aspects if a != req.aspect)) if req.aspect in fmt.aspects \
        else fmt.aspects
    if req.aspect and req.aspect not in fmt.aspects:
        raise BriefRefused("ASPECT_NOT_SUPPORTED", f"{fmt.key} renders {list(fmt.aspects)}")
    lo = max(fmt.min_units, spec.min_slides if fmt.kind == "carousel" else 1)
    hi = min(fmt.max_units, spec.max_slides) if fmt.kind == "carousel" else fmt.max_units
    n = req.units or DEFAULT_UNITS_ON.get((fmt.key, req.platform)) or DEFAULT_UNITS.get(fmt.key, 1)
    if not lo <= n <= hi:
        raise BriefRefused("UNIT_COUNT_OUT_OF_RANGE", f"{fmt.key} on {req.platform} takes {lo}..{hi} units")
    avail = _available(topic, calc, req.language)
    if fmt.requires_calculation and calc is None:
        raise BriefRefused("CALCULATION_REQUIRED", f"{fmt.key} needs a verified calculation")
    if fmt.requires_dataset and not isinstance(calc, dset.SourcedDataset):
        raise BriefRefused("DATASET_REQUIRED", f"{fmt.key} needs supplied data with its source and date")
    if fmt.key == "market_update" and not calc.market_data:  # type: ignore[union-attr]
        raise BriefRefused("MARKET_DATA_REQUIRED", "a market update needs data declared as market data")
    if fmt.requires_copy and req.copy_override is None:
        raise BriefRefused("COPY_REQUIRED", f"{fmt.key} is made from the client's approved words, never invented")
    angle = topic.angles[slot % len(topic.angles)]
    n_check = min(6, len(topic.checklist))
    hook = _hook(topic, hook_pattern, calc, n_check)
    while True:  # a default unit count shrinks until the timing plan fits; a requested count is kept or refused
        roles, flags = _unit_roles(fmt.kind, fmt.key, n, design.layout_family, avail, fmt.presenter,
                                   len(topic.points), req.units is not None, _supplied(topic),
                                   req.copy_override is not None and req.copy_override.exact)
        if len(roles) < n and (req.units or len(roles) < lo):
            raise BriefRefused("NOT_ENOUGH_CONTENT", f"this topic has content for {len(roles)} different units; "
                               "ask for fewer units or supply more copy", {"units_available": len(roles)})
        n = len(roles)
        units = _units(topic, calc, design, roles, flags, fmt.layouts, hook, hook_pattern, angle, slot, req.language,
                       _pictures(req), req.copy_override.scenes if req.copy_override else ())
        try:
            units, timing = _fit_timing(units, fmt, spec, own_words=_supplied(topic))
            break
        except BriefRefused as e:
            if req.units or e.code != "SCRIPT_TOO_LONG_FOR_FORMAT" or n <= lo:
                raise
            n -= 1
    if req.copy_override is not None and (req.copy_override.scenes or req.copy_override.place or req.copy_override.background != "auto"):
        from brain_nexus.media.creative.director import plan_units

        units = plan_units(units, category=req.category, topic=req.topic, place=req.copy_override.place,
                           background=req.copy_override.background)
    shows_figures = isinstance(calc, dset.SourcedDataset) or any(u.figure or u.milestones or u.chart or any(sd.figure for sd in u.sides) for u in units)
    copy_ref = (f"script:{req.copy_override.script_ref}" if req.copy_override
                else f"knowledge:sandbox_playbook:{topic.key}")
    research_base, ev, research_syn = _research(topic, research, tenant_id, brand_id, brief_id, fmt.key)
    research_base = {**research_base, "research_synthetic": research_syn}
    evidence = [*ev]
    if calc is not None:
        evidence.append(EvidenceRef(ref_id=f"calculation:{calc.calc_id}", kind="calculation",
                                    title=f"{calc.kind} ({calc.method})"[:300],
                                    synthetic=isinstance(calc, dset.SourcedDataset) and calc.sample,
                                    rights_basis="own deterministic calculation" if not isinstance(
                                        calc, dset.SourcedDataset) else f"{calc.request.source.basis}: "
                                    f"{calc.request.source.name} {calc.request.source.reference}".strip()[:300],
                                    used_for="every number on screen" if shows_figures
                                    else "available; no figure shown in this format"))
    evidence.append(EvidenceRef(ref_id=copy_ref, kind="knowledge", title=f"copy: {topic.label}", synthetic=True,
                                rights_basis="own sandbox text" if not req.copy_override else "caller script",
                                used_for="educational statements (brand knowledge only; human review)"))
    for r in dna_refs:
        evidence.append(EvidenceRef(ref_id=r, kind="creative_dna", title="Creative DNA insight", synthetic=True,
                                    rights_basis="eligible reference (permission basis recorded on the source)",
                                    used_for="design direction only; no text, logo or media reused"))
    text = "\n".join(p for u in units for p in (u.headline, u.body, *u.points, *(a + ". " + b for a, b in u.cells),
                                                  u.myth, u.fact, u.narration, u.figure_caption, u.figure_label,
                                                  *(f"{x}: {y}" for x, y in u.milestones),
                                                  *(f"{sd.label}: {sd.figure}. {sd.caption}" for sd in u.sides))
                      if p)
    text += "\n" + "\n".join((hook, topic.key_message, topic.takeaway, topic.cta))
    allowed = _allowed_numbers(calc)
    stray = numbers_outside(text, allowed, _allowed_percents(calc))
    if stray:
        raise BriefRefused("UNVERIFIED_NUMBER", "copy contains numbers that are not from the verified calculation",
                           {"numbers": sorted(set(stray))[:20]})
    calc_lines = {x for u in units for x in (
        u.figure_caption, u.figure_label, *(f"{m}: {v}" for m, v in u.milestones),
        *(f"{sd.label}: {sd.figure}. {sd.caption}" for sd in u.sides if sd.figure))} if calc else set()
    if calc is not None and hook_pattern == "number_led":
        calc_lines.add(hook)
    notice = notice_for(req.category, f"{req.topic}\n{text}")
    claims, policy = _claims_and_policy(text, topic, calc, copy_ref, {x for x in calc_lines if x}, notice)
    subject = topic.concept or f"the idea of {topic.label.lower()}"
    mood = SCHEME_MOOD[design.palette_scheme]
    prompt = art.image_prompt(subject, design.artwork_style, mood, palette.artwork)
    hits = tuple(art.screen_prompt(prompt))
    if hits:
        raise BriefRefused("ARTWORK_PROMPT_REFUSED", "artwork prompt fails screening", {"hits": list(hits)})
    from brain_nexus.agents.central_brain.skills_creative import IMAGERY_PROHIBITED

    artwork = ArtworkRequirement(style=design.artwork_style, subject=subject, mood=mood, tones=palette.artwork,
                                 prompt=prompt, screening_hits=hits, prohibited_imagery=tuple(IMAGERY_PROHIBITED))
    chart = None
    if calc is not None and any(u.chart or u.role in ("timeline", "comparison") for u in units):
        from brain_nexus.media.creative.charts import chart_kind

        ck = chart_kind(calc)
        chart = ChartPlan(calc_id=calc.calc_id, calc_kind=calc.kind, chart_kind=ck[0], series=tuple(ck[1]),
                          unit=calc.series[0].unit if calc.series else "INR")
    lay = LAYOUTS[design.layout_family]
    visual = VisualDirection(
        visual_concept=f"{lay.label}: {subject}, told through a {STYLE_LABEL[design.artwork_style]} artwork layer "
                       f"and {('a verified ' + calc.kind.replace('_', ' ') + ' figure') if calc else 'typography'}",
        art_direction=f"{mood}; {TYPE_LABEL[design.type_scale]}; {lay.density} density; "
                      f"{design.motion_language} motion; hero = {lay.hero}; composition {design.composition}",
        design=design, layout_label=lay.label, hero=lay.hero, density=lay.density, reading_path=lay.reading_path,
        palette=palette, typography=_typography(design, brand_id, template_id), artwork=artwork, chart=chart,
        primary_aspect=aspects[0], aspects=aspects, dna_influence=dna_influence + tuple(f"reference: {n}" for n in (guide.notes if guide is not None else ())))
    disclaimers = [Disclaimer(kind=notice[0], text=notice[1], placement="footer of every unit; caption "  # type: ignore[arg-type]
                              "text of every post", status="SANDBOX_TEXT_PENDING_OWNER_COMPLIANCE_REVIEW")]
    if calc is not None and shows_figures:
        disclaimers.append(Disclaimer(kind="calculation", text=calc.disclosure, placement="footer of every unit "
                                      "that shows a figure", status=calc.disclosure_status))
    named = req.copy_override.sources if req.copy_override else ()
    if named:
        disclaimers.append(Disclaimer(kind="source", text=lang.label(req.language, "source" if len(named) == 1 else "sources")
                                      + "; ".join(named) + ".", placement="footer of every unit without a figure note",
                                      status="NAMED_BY_THE_SCRIPT_PENDING_HUMAN_REVIEW"))
    if units[0].role == "checklist" and units[0].points and not _supplied(topic):
        hook = _recount(hook, len(units[0].points))
    messaging = Messaging(objective=topic.objective, angle=angle, hook=hook, hook_pattern=hook_pattern,
                          key_message=topic.key_message, supporting_points=tuple(p.text for p in topic.points[:4]),
                          myth=topic.myth, fact=topic.fact, takeaway=topic.takeaway, cta=topic.cta,
                          copy_source="caller_script" if req.copy_override else "sandbox_playbook",
                          copy_ref=copy_ref, copy_status="CALLER_SCRIPT_PENDING_HUMAN_REVIEW" if req.copy_override
                          else PLAYBOOK_STATUS)
    audience = AudienceProfile(segment=topic.audience_label, description=topic.audience_description,
                               knowledge_level=topic.audience_level, questions=topic.questions,
                               source="research_and_playbook" if research else "sandbox_playbook",
                               language=req.language)
    hue_map = {design.palette_scheme: hue_bucket(palette.background)}
    b = StructuredCreativeBrief(
        brief_id=brief_id, batch_id=batch_id, slot=slot, tenant_id=tenant_id, brand_id=brand_id, topic=req.topic,
        topic_key=topic.key, format_key=fmt.key, format_kind=fmt.kind, platform=req.platform, audience=audience,
        messaging=messaging, evidence=tuple(evidence), research_base=research_base, visual=visual,
        restrictions=_restrictions(fmt.key, req.platform, spec, aspects, brand_id, template_id,
                                   tuple(style.findings), fmt.kind, lo, hi),
        disclaimers=tuple(disclaimers), calculation=calc, units=units, claims=claims, policy=policy,
        dna_refs=tuple(dna_refs), design_fingerprint=design.fingerprint(hue_map[design.palette_scheme]),
        timing=timing, guide=guide, synthetic=True)  # sandbox copy and mock provider: never real evidence
    return b.model_copy(update={"brief_sha256": brief_digest(b)})


def _dup(briefs: list[StructuredCreativeBrief], x: dict[str, Any]) -> DuplicateFinding:
    return DuplicateFinding(a=briefs[int(x["a"])].brief_id, b=briefs[int(x["b"])].brief_id,
                            similarity=float(x["similarity"]), shared=tuple(x["shared"]))


def build_batch(*, tenant_id: str, brand_id: str, requests: list[BriefRequest], seed: str,
                research_for: Callable[[str], dict[str, Any] | None] | None = None,
                dna_hints: dict[str, Any] | None = None, template_id: str | None = None,
                colours: dict[str, str] | None = None,
                guide_for: Callable[[str, str], ReferenceGuide | None] | None = None) -> BatchPlan:
    """``colours``: the brand's own palette by role (``core.brand_basics.look``).
    ``dna_hints``: ``{"preferred_families": [...], "refs": [...], "notes": [...]}`` from the Creative DNA library.
    ``guide_for(brief_id, format_kind)``: what the brand's approved references say about one piece (``references``)."""
    if not 1 <= len(requests) <= MAX_BATCH:
        raise BriefRefused("BATCH_SIZE_OUT_OF_RANGE", f"a batch holds 1..{MAX_BATCH} items")
    batch_id = "bt-" + _h(tenant_id, brand_id, seed, *[r.identity() for r in requests])
    topics, calcs, eligible = [], [], []
    for r in requests:
        try:
            fmt, _spec = resolve(r.format_key, r.platform)
        except FormatRefused as e:
            raise BriefRefused(e.code, e.message) from e
        t = _resolve_topic(r)
        c = _calculation(r, t)
        topics.append(t)
        calcs.append(c)
        if r.language != "en" and (fmt.requires_calculation or fmt.requires_dataset):
            raise BriefRefused("FORMAT_NOT_IN_LANGUAGE", f"{fmt.key} shows calculation or data labels, which exist in "
                               "English only")
        elig = eligible_families(fmt.layouts, _available(t, c, r.language))
        if _supplied(t) and fmt.kind not in ("static", "thumbnail"):  # the units after it tell the points one by one
            elig = [f for f in elig if f not in ("framework_grid", "checklist_card")] or elig
        if fmt.kind == "carousel":  # its first page is a cover: one line and a picture that make one want the next page
            elig = [f for f in elig if LEAD_ROLE[f] == "cover"] or elig
        if r.artwork_led:
            elig = [f for f in elig if f in ARTWORK_LED and f in fmt.layouts]
            if not elig:
                raise BriefRefused("ARTWORK_LED_NOT_AVAILABLE", f"{fmt.key} has no artwork-led layout (its data or "
                                   "checklist carries the design)")
        eligible.append(elig)
    infl: list[tuple[str, ...]] = [()] * len(requests)
    pref = list((dna_hints or {}).get("preferred_families") or [])
    if pref:
        for i, el in enumerate(eligible):
            both = [f for f in el if f in pref]
            if len(both) >= 2:
                eligible[i] = both
                infl[i] = tuple(f"layout family limited to Creative DNA preference: {f}" for f in both)
    from brain_nexus.media.composer.brand import resolve_style
    from brain_nexus.media.creative.palette import SCHEMES

    guides: list[ReferenceGuide | None] = [None] * len(requests)
    if guide_for is not None:
        guides = [guide_for("bf-" + _h(tenant_id, brand_id, batch_id, i, r.identity()), resolve(r.format_key, r.platform)[0].kind) for i, r in enumerate(requests)]
        for i, g in enumerate(guides):
            liked = [f for f in eligible[i] if g is not None and f in g.families]
            if liked and requests[i].copy_override is None:  # a finished script keeps the layouts that hold all its words
                eligible[i] = liked
    style = resolve_style(brand_id, template_id, colours)
    hue_for = {s: hue_bucket(derive_palette(style.palette, s).background) for s in SCHEMES}
    look = batch_id
    if len(requests) == 1 and requests[0].copy_override and requests[0].copy_override.script_ref.startswith("production-run:"):
        # the look follows from the words, not from the number of the run that shows them: another try is the same piece
        same = requests[0].copy_override.model_copy(update={"script_ref": "production-run"})
        look = "bt-" + _h(tenant_id, brand_id, seed, requests[0].model_copy(update={"copy_override": same}).identity())
    designs = plan_variations(len(requests), eligible, seed=f"{look}|{seed}", hue_for=hue_for)
    used_hooks: dict[str, set[str]] = {}
    briefs: list[StructuredCreativeBrief] = []
    hs = int(_h(seed, n=8), 16)
    for i, (r, t, c, d) in enumerate(zip(requests, topics, calcs, designs, strict=True)):
        pats = _hook_patterns(t, c, d.layout_family)
        seen = used_hooks.setdefault(t.key, set())
        order = pats[(hs + i) % len(pats):] + pats[:(hs + i) % len(pats)]
        pat = next((p for p in order if p not in seen), order[0])
        seen.add(pat)
        research = research_for(r.topic) if research_for else None
        briefs.append(build_brief(tenant_id=tenant_id, brand_id=brand_id, req=r, design=d, slot=i,
                                  batch_id=batch_id, topic=t, calc=c, research=research,
                                  dna_refs=tuple((dna_hints or {}).get("refs") or ())[:12],
                                  dna_influence=infl[i], hook_pattern=pat, template_id=template_id, colours=colours, guide=guides[i]))
    dups = near_duplicates([b.design_fingerprint for b in briefs])
    design_dups = tuple(_dup(briefs, x) for x in dups)
    copy_dups = []
    for i in range(len(briefs)):
        for j in range(i + 1, len(briefs)):
            if briefs[i].units[0].headline.strip().lower() == briefs[j].units[0].headline.strip().lower():
                copy_dups.append({"a": briefs[i].brief_id, "b": briefs[j].brief_id, "field": "lead headline"})
    variation = {"layout_families": len({b.visual.design.layout_family for b in briefs}),
                 "compositions": len({(b.visual.design.layout_family, b.visual.design.composition) for b in briefs}),
                 "palette_schemes": len({b.visual.design.palette_scheme for b in briefs}),
                 "artwork_styles": len({b.visual.design.artwork_style for b in briefs}),
                 "type_scales": len({b.visual.design.type_scale for b in briefs}),
                 "hook_patterns": len({b.messaging.hook_pattern for b in briefs})}
    return BatchPlan(batch_id=batch_id, tenant_id=tenant_id, brand_id=brand_id, seed=seed, briefs=tuple(briefs),
                     design_duplicates=design_dups, copy_duplicates=tuple(copy_dups), variation=variation)


__all__ = ["AspectFrame", "BRIEF_STATUS", "BatchPlan", "BriefRefused", "BriefRequest", "ContentUnit", "CopyOverride",
           "DURATION_HEADROOM", "HOOK_PATTERNS", "NARRATION_WPS", "SCHEMA_ID", "StructuredCreativeBrief", "TimingPlan",
           "VOICED_FORMATS", "brief_digest", "build_batch", "build_brief", "duration_limits", "eligible_families",
           "numbers_outside", "scene_ms", "timed_text"]
