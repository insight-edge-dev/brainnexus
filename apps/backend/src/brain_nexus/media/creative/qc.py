"""Creative quality control: weighted rubric, mandatory holds, verdict (Mission 41 Lane C, operator-approved beyond RC4,
OP-16; sandbox, pre-T00).

``evaluate(brief, production, ...)`` scores one production (``produce.produce_brief`` result) against the operator's
rubric with DETERMINISTIC checks over what was actually rendered (text boxes measured in Chromium, chart labels, the
technical validation of every file, loudness, caption timing, the rights manifest):

    visual design 20 · factual/financial accuracy 20 · professional presentation 15 · originality 15 · brand 10 ·
    readability/storytelling 10 · technical/platform 10

A criterion scores the severity-weighted share of its checks that pass. Mandatory overrides come first: a failing
check on financial accuracy, rights, compliance or authorization HOLDS the item whatever the aggregate. A failure that a
re-render cannot fix (a mock presenter placeholder, a synthetic narration guide, a near-duplicate design plan) also
holds it, with the reason. Otherwise the item passes QC (``QC_PASSED_PENDING_HUMAN_REVIEW``) or needs a bounded,
component-first repair (``repair.py``).

The AI-assisted evaluation (``StageAI`` "evaluation" through the provider gateway; the mock provider in the sandbox) is
ADVISORY: recorded with its provenance, weight 0, it never changes a score or the verdict. Nothing here accepts
anything commercially: ``human_acceptance`` is always NOT_ACCEPTED; human acceptance is a separate, independent step.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterator
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from brain_nexus.media.creative import LANE
from brain_nexus.media.creative import finance as fin
from brain_nexus.media.creative import language as lang
from brain_nexus.media.creative import qc_media as qm
from brain_nexus.media.creative.brief import _NUM, SCENE_CAP_MS, StructuredCreativeBrief, numbers_outside
from brain_nexus.media.creative.provider_media import WPS_RANGE

SCHEMA_ID = "bn.creative_qc.v1"
RUBRIC_VERSION = "op16.v4"  # v2 (Mission 44): blocking defects cap the shown score; v3: stand-ins and repetition block
#                             v4: a picture from another world and a presenter who is hardly seen block
RUBRIC: tuple[tuple[str, str, int], ...] = (
    ("visual_design", "Visual design", 20), ("financial_accuracy", "Factual and financial accuracy", 20),
    ("professional_presentation", "Professional presentation", 15), ("originality", "Originality", 15),
    ("brand", "Brand", 10), ("readability_storytelling", "Readability and storytelling", 10),
    ("technical_platform", "Technical and platform", 10))
MANDATORY = {"financial_accuracy": "FINANCIAL_ACCURACY", "rights": "RIGHTS", "compliance": "COMPLIANCE",
             "authorization": "AUTHORIZATION"}
SEVERITY_WEIGHT = {"blocker": 4, "major": 3, "minor": 1, "info": 0}
PASS_SCORE = 85.0
BLOCKED_SCORE = 49.0  # the highest score shown while a blocking defect exists: no average hides it
MIN_FIT_SCALE = 0.70  # text shrunk below 70% of its type scale reads as a layout failure
MIN_PX = {"display": 40.0, "headline": 30.0, "figure": 56.0, "subhead": 24.0, "body": 22.0, "label": 18.0,
          "caption": 18.0, "disclaimer": 15.0}  # smallest readable size per role at the 1080 reference
MIN_FINE_PX = 15.0  # disclaimers, sources, badges, counters
LAYER_TOLERANCE = 8.0  # mean RGB difference of the layer composite vs the one-pass render (soft artwork moves it)
LAYER_STRONG_PCT = 0.05  # % of pixels allowed to differ strongly (a missing or misplaced element exceeds it)
EMPTY_MAX = 0.24  # largest flat rectangle inside the safe area: more reads as an unfinished design
EMPTY_MAX_WIDE = 0.32  # scenes and thumbnails are read at a glance and hold less
DHASH_MIN_DISTANCE = 10  # of 64 bits: closer than this to another item of the batch = near-duplicate visual
PRESENTER_MIN_SHARE = 0.45  # of a presenter video: the presenter is visible for at least this part of it ...
PRESENTER_OPENING_MS, PRESENTER_OPENING_SEEN_MS = 3000, 1500  # ... and for at least so long within the first seconds
Verdict = Literal["QC_PASSED_PENDING_HUMAN_REVIEW", "REPAIR_REQUIRED", "HELD"]
Component = Literal["typography", "chart", "artwork", "layout", "subtitle", "audio", "render", "copy", "calculation",
                    "rights", "compliance", "authorization", "presenter", "narration", "plan", "none"]
_NO_NUMBER_IDS = re.compile(r"^(counter|badge|vs_t|lower_third|pnum.*|.*_n\d+)$")
_ORDINAL_IDS = re.compile(r"^(point|cell|item|ms)_?\d+(_title)?$")


class _M(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class CreativeQcCheck(_M):
    check_id: str
    criterion: str  # a rubric key, or compliance / rights / authorization (mandatory gates outside the score)
    passed: bool
    severity: Literal["blocker", "major", "minor", "info"]
    component: Component
    target: str = ""
    detail: str
    repairable: bool = False
    method: Literal["deterministic", "external_review"] = "deterministic"


class CreativeQcCriterion(_M):
    key: str
    label: str
    weight: int
    score: float
    points: float
    checks: int
    failed: int


class CreativeQcAdvisory(_M):
    label: str = ("AI-assisted evaluation: ADVISORY only (weight 0); it never changes a score, an override or the "
                  "verdict")
    kind: str  # mock | deterministic | real (real only with a real provider receipt; none in the sandbox)
    provider_id: str
    synthetic: bool
    scores: tuple[dict[str, Any], ...] = ()
    reservation: dict[str, Any] | None = None
    note: str = ""


class CreativeQcDefect(_M):
    """A failing check, in the words of the report."""
    check_id: str
    component: Component
    target: str = ""
    detail: str
    needs: Literal["render", "new_asset", "decision", "copy", "none"]  # what would remove it


class CreativeQcReport(_M):
    schema_id: Literal["bn.creative_qc.v1"] = SCHEMA_ID
    report_id: str
    label: str = LANE
    tenant_id: str
    brand_id: str
    brief_id: str
    brief_sha256: str
    batch_id: str
    format_key: str
    production_manifest_sha256: str
    primary_sha256: str
    attempt: int
    rubric_version: str = "op16.v1"
    criteria: tuple[CreativeQcCriterion, ...]
    checks: tuple[CreativeQcCheck, ...]
    score: float  # at most BLOCKED_SCORE while a blocking defect exists
    pass_score: float = PASS_SCORE
    rubric_score: float | None = None  # the weighted rubric before the cap (None: a report made before v2)
    blocking_defects: tuple[CreativeQcDefect, ...] = ()  # each one alone keeps the piece from passing
    awaiting_decision: tuple[CreativeQcDefect, ...] = ()  # nothing wrong with the piece: a person has to clear rights
    advice: tuple[CreativeQcDefect, ...] = ()
    external_review: qm.CreativeQcReview | None = None
    mandatory_holds: tuple[dict[str, str], ...]
    verdict: Verdict
    reasons: tuple[str, ...]
    repairable: tuple[str, ...]  # failing check ids a component repair addresses
    advisory: CreativeQcAdvisory
    output_origin: Literal["synthetic_sandbox", "provider_composed"] = "synthetic_sandbox"
    synthetic: bool = True
    human_acceptance: Literal["NOT_ACCEPTED"] = "NOT_ACCEPTED"
    commercial_acceptance: str = "NOT DECIDED BY CODE: independent human acceptance is a separate step"
    report_sha256: str = ""



# short names used in this package (the API contract names stay unique: CreativeQc*)
Check, Criterion, Advisory, QcReport = CreativeQcCheck, CreativeQcCriterion, CreativeQcAdvisory, CreativeQcReport

_SINCE_V2 = {"rubric_score", "blocking_defects", "awaiting_decision", "advice", "external_review"}


def report_digest(r: QcReport) -> str:
    """A stored v1 report keeps its digest: the fields that came later are not part of it."""
    skip = {"report_sha256"} | (_SINCE_V2 if r.rubric_version == "op16.v1" else set())
    return hashlib.sha256(json.dumps(r.model_dump(mode="json", exclude=skip), sort_keys=True,
                                     separators=(",", ":")).encode("utf-8")).hexdigest()


# ---- what was rendered ------------------------------------------------------------------------------------------
def surfaces(production: dict[str, Any]) -> Iterator[tuple[str, str, dict[str, Any], dict[str, Any] | None,
                                                            dict[str, Any]]]:
    """(target id, kind, metrics, validation, record) of every rendered page, video scene and thumbnail."""
    for pg in production.get("pages") or []:
        yield pg["page_id"], "page", pg["metrics"], pg.get("validation"), pg
    video = production.get("video") or {}
    for sc in video.get("scenes") or []:
        for s in sc.get("shots") or []:  # a scene cut into shots: every shot is a picture of its own
            yield f"{sc['scene_id']}.{s['key']}", "scene", s["metrics"], None, {**sc, **s}
        if not sc.get("shots"):
            yield sc["scene_id"], "scene", sc["metrics"], None, sc
    th = production.get("thumbnail")
    if th:
        yield f"thumbnail_{th['page_id']}", "thumbnail", th["metrics"], th.get("validation"), th


def rendered_text(metrics: dict[str, Any], *, numbers: bool = False) -> str:
    """Every text the page rendered (HTML text boxes + chart SVG text). ``numbers``: drop list ordinals, counters
    and badges (numbering, not figures)."""
    parts = []
    for t in metrics.get("texts") or []:
        txt = str(t.get("text") or "")
        if numbers:
            if t.get("id") == "brand" or _NO_NUMBER_IDS.match(str(t.get("id"))):  # a brand may be called "Studio 24"
                continue
            if _ORDINAL_IDS.match(str(t.get("id"))):
                txt = re.sub(r"^\s*\d{1,2}\b\s*", "", txt)
        parts.append(txt)
    parts.append(str(metrics.get("svg_text") or ""))
    return "\n".join(p for p in parts if p)


def diagram_problem(brief: StructuredCreativeBrief, m: dict[str, Any]) -> tuple[bool, str]:
    """An illustrative diagram says so in the picture, and shows exactly the numbers of its own recomputation."""
    from brain_nexus.media.creative import diagrams as dia

    key, params = str(m["chart"]["kind"]).partition(":")[2], m["chart"].get("params") or None
    if key not in dia.KINDS:
        return False, f"unknown diagram {key!r}"
    shown = str(m.get("svg_text") or "")
    marks = ("Illustrative", "केवल उदाहरण")
    if dia.KINDS[key].invented and not any(x in shown for x in marks):
        return False, f"the diagram {key} shows invented figures without its 'Illustrative' mark"
    want: set[str] = set()
    for w, h, few in ((936, 900, False), (960, 430, True), (900, 600, True)):  # the drawing for a full and for a low box
        try:
            again = dia.render(key, brief.visual.palette, w, h, unit_px=1.0, dark=True, language=brief.audience.language,
                               params={**(params or {}), **({"thumb": True} if few else {})})
        except (dia.DiagramError, ValueError):
            continue
        want |= set(_NUM.findall(" ".join(re.findall(r">([^<>]+)</t", again.svg))))
    extra = sorted(set(_NUM.findall(shown)) - want)
    return (False, f"the diagram {key} shows numbers that its recomputation does not give: {extra[:6]}") if extra else (
        True, f"the diagram {key} is marked as illustrative and equals its recomputation")


def _even(v: float) -> int:  # the renderer's frame rounding (produce.frame_for)
    n = max(2, int(round(v)))
    return n - (n % 2)


def _ham(a: str, b: str) -> int:
    return bin(int(a, 16) ^ int(b, 16)).count("1")


def _ref_px(font_px: float | None, frame: list[int] | tuple[int, ...]) -> float:
    return float(font_px or 0) * 1080.0 / max(1, min(frame))


# ---- the direction of a piece: its pictures belong to its subject, its presenter is really there ------------------------
def _ordered_as(production: dict[str, Any], unit_id: str) -> list[str]:
    """What is recorded about the picture made for this unit: its order and, where one was stored, its description."""
    out: list[str] = []
    pics = [x for x in (production.get("artwork") or {}).get("units") or [] if x.get("unit_id") == unit_id]
    made = [i for i in production.get("provider_inputs") or [] if i.get("role") == "artwork" and i.get("unit_id") == unit_id]
    for rec in (*pics, *made):
        out += [str(rec[k]) for k in ("prompt", "description") if rec.get(k)]
    return list(dict.fromkeys(out))


def picture_problems(brief: StructuredCreativeBrief, production: dict[str, Any]) -> tuple[dict[str, str], str, list[str]]:
    """({unit: what is wrong with its picture}, the category in words, the units looked at) of a directed or real piece."""
    from brain_nexus.media.creative import asset_plan as ap
    from brain_nexus.media.creative import category as cat
    from brain_nexus.media.creative.brief import timed_text

    look = ap.look_of(brief)
    lent = {u["unit_id"] for u in (production.get("artwork") or {}).get("units") or [] if u.get("source") == "borrowed"}
    bad: dict[str, str] = {}
    seen: list[str] = []
    for u in brief.units:
        if not ap.is_directed(brief, u) or u.unit_id in lent or ap.carried(u) == "presenter":
            continue
        told = _ordered_as(production, u.unit_id)
        if not told:  # the order follows from the brief; without a direction it was the script's idea, word for word
            told = [u.setting] if ap.carried(u) == "diagram" and u.setting else \
                [u.picture_idea] if u.picture_idea and not u.setting else [ap.scene_of(brief, u, look)]
        seen.append(u.unit_id)
        text = timed_text(u, True) or u.headline
        for t in told:
            got = cat.relevance(look, t, text)
            if not got.ok:
                bad[u.unit_id] = (f"the picture of {u.unit_id} ({u.headline[:60]!r}) {got.reasons[0]}. Repair: order a new picture for "
                                  f"this scene only, for example: {cat.own_scene(look, brief.topic, u.index)[:130]}")
                break
    return bad, look.label, seen


def presenter_seen(production: dict[str, Any]) -> list[tuple[int, int]]:
    """From when to when (ms) the presenter is in the picture, from the shots that were rendered."""
    from brain_nexus.media.creative.direct import FACE

    spans: list[tuple[int, int]] = []
    for sc in (production.get("video") or {}).get("scenes") or []:
        a, b = int(sc.get("start_ms") or 0), int(sc.get("start_ms") or 0) + int(sc.get("duration_ms") or 0)
        if sc.get("shots"):
            spans += [(int(s["start_ms"]), int(s["end_ms"])) for s in sc["shots"]
                      if (s["presenter_visible"] if s.get("presenter_visible") is not None else s.get("kind") in FACE or bool(s.get("sync")))]
        elif sc.get("presenter"):
            cut = sc.get("cutaway_ms")
            spans += [(a, a + int(cut[0])), (a + int(cut[1]), b)] if cut else [(a, b)]
    out: list[tuple[int, int]] = []
    for a, b in sorted(x for x in spans if x[1] > x[0]):
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def _direction_checks(add: Any, brief: StructuredCreativeBrief, production: dict[str, Any]) -> None:
    from brain_nexus.media.creative import asset_plan as ap
    from brain_nexus.media.creative.formats import FORMATS

    if not any(ap.is_directed(brief, u) for u in brief.units):
        return
    if (production.get("artwork") or {}).get("used_in_render"):  # a drawn stand-in is refused as such already
        bad, world, seen = picture_problems(brief, production)
        for unit, detail in bad.items():
            add(f"V-WORLD:{unit}", "visual_design", False, "blocker", "artwork", detail, target=unit)
        if not bad and seen:
            add("V-WORLD", "visual_design", True, "blocker", "artwork", f"every picture belongs to {world}")
    video = production.get("video") or {}
    fmt = FORMATS.get(brief.format_key)
    if not video or fmt is None or fmt.presenter == "none":
        return
    spans, total = presenter_seen(production), int(video.get("duration_ms") or 0)
    first = sum(max(0, min(b, PRESENTER_OPENING_MS) - a) for a, b in spans if a < PRESENTER_OPENING_MS)
    add("P-PRESENTER-OPENING", "professional_presentation", first >= PRESENTER_OPENING_SEEN_MS, "blocker", "presenter",
        f"the presenter opens the video ({first / 1000:.1f} s of the first {PRESENTER_OPENING_MS // 1000} s)"
        if first >= PRESENTER_OPENING_SEEN_MS else
        f"the presenter is visible for {first / 1000:.1f} s of the first {PRESENTER_OPENING_MS // 1000} s (at least "
        f"{PRESENTER_OPENING_SEEN_MS / 1000:.1f} s): open the video with the presenter")
    if fmt.presenter == "full":
        there = sum(b - a for a, b in spans)
        share = there / total if total else 0.0
        add("P-PRESENTER-TIME", "professional_presentation", share >= PRESENTER_MIN_SHARE, "blocker", "presenter",
            f"the presenter is visible for {share:.0%} of the video" + ("" if share >= PRESENTER_MIN_SHARE else
            f" ({there / 1000:.0f} of {total / 1000:.0f} s), at least {PRESENTER_MIN_SHARE:.0%} is needed in a presenter video: let the "
            "presenter carry more scenes, beside the diagram or full frame"))


# ---- checks -----------------------------------------------------------------------------------------------------
def _checks(brief: StructuredCreativeBrief, production: dict[str, Any], *, tenant_id: str, brand_id: str,
            peer_hashes: dict[str, str], dna_profiles: list[Any], batch_duplicates: set[str]) -> list[Check]:
    from brain_nexus.agents.central_brain.compliance import FINANCE_DISCLAIMER, claim_ledger, content_policy, \
        split_sentences
    from brain_nexus.media.creative import dataset as dset
    from brain_nexus.media.creative.brief import CATEGORY_NOTICE, _allowed_numbers, \
        _allowed_percents, is_financial, promised_items

    out: list[Check] = []

    def add(cid: str, criterion: str, passed: bool, severity: str, component: str, detail: str, *,
            target: str = "", repairable: bool = False) -> None:
        out.append(Check(check_id=cid, criterion=criterion, passed=bool(passed), severity=severity,  # type: ignore
                         component=component, target=target, detail=detail[:400],  # type: ignore[arg-type]
                         repairable=bool(repairable) and not passed))

    for u in brief.units:  # "Four checks" over three items is a mistake every viewer sees
        n, shown = promised_items(u.headline), len(u.points) or len(u.cells)
        if n is not None and u.role in ("checklist", "framework") and shown:
            add(f"S-COUNT:{u.unit_id}", "readability_storytelling", n == shown, "major", "copy",
                f"the headline announces {n} items and {shown} are shown", target=u.unit_id)
    calc = brief.calculation
    allowed = _allowed_numbers(calc)
    for d in brief.disclaimers:  # a named source may carry its year or issue number
        if d.kind == "source":
            allowed |= set(_NUM.findall(d.text))
    notice = next((d for d in brief.disclaimers if d.kind in ("finance", "category")), None)
    finance = notice is None or notice.kind == "finance"
    required = FINANCE_DISCLAIMER if finance else notice.text if notice.text in CATEGORY_NOTICE.values() else ""
    tongue = brief.audience.language
    required = lang.shown(tongue, required)
    percents = _allowed_percents(calc)
    expected = None  # the chart recomputed from the verified calculation: its scale marks are not claims
    if calc is not None:
        from brain_nexus.media.creative import charts as ch

        try:
            expected = ch.chart_for(calc, brief.visual.palette, 936, 520, unit_px=1.0)
        except (KeyError, StopIteration, ValueError):
            expected = None
    axis_nums = {n for lab in (expected.axis_labels if expected else []) for n in _NUM.findall(lab)}
    surf = list(surfaces(production))
    disclosure = next((d.text for d in brief.disclaimers if d.kind == "calculation"), "")
    disclosure = lang.shown(tongue, disclosure)
    all_text: list[str] = []
    for tid, kind, m, val, rec in surf:
        texts = {t["id"]: t for t in (m.get("texts") or [])}
        frame = m.get("frame") or rec.get("frame") or [1080, 1080]
        # visual design
        bad_fit = [f["id"] for f in m.get("fit_boxes") or [] if not f.get("fit_ok")] + \
            [t["id"] for t in texts.values() if t.get("fit_ok") is False]
        add(f"V-FIT:{tid}", "visual_design", not bad_fit, "major", "typography",
            "every text fits its box" if not bad_fit else f"text does not fit: {sorted(set(bad_fit))[:6]}",
            target=tid, repairable=True)
        small = [(f["id"], f["scale"]) for f in m.get("fit_boxes") or [] if float(f.get("scale") or 1) < MIN_FIT_SCALE]
        add(f"V-SCALE:{tid}", "visual_design", not small, "minor", "typography",
            f"no text box shrunk below {MIN_FIT_SCALE:.0%}" if not small else f"text shrunk to fit: {small[:4]}",
            target=tid, repairable=True)
        coll = m.get("collisions") or []
        add(f"V-COLLIDE:{tid}", "visual_design", not coll, "major", "typography",
            "no overlapping text" if not coll else f"{len(coll)} text overlap(s): {coll[:3]}", target=tid,
            repairable=True)
        cc = m.get("chart_collisions") or []
        if m.get("chart"):
            add(f"V-CHARTTEXT:{tid}", "visual_design", not cc, "major", "chart",
                "every chart label readable" if not cc else f"chart labels on top of each other: {cc[:3]}", target=tid)
            mv = m.get("moving_collisions") or []
            if str(m["chart"].get("kind") or "").startswith("diagram:"):
                add(f"V-CHARTMOVE:{tid}", "visual_design", not mv, "major", "chart",
                    "names and figures keep clear of each other while the diagram builds up" if not mv else
                    f"on top of each other, or outside their block, while the diagram builds up: {mv[:3]}", target=tid)
        clip = m.get("clipped") or []
        add(f"V-CLIP:{tid}", "visual_design", not clip, "major", "typography",
            "no clipped text" if not clip else f"clipped: {clip[:6]}", target=tid, repairable=True)
        torn = m.get("torn") or []
        add(f"V-WORD:{tid}", "visual_design", not torn, "major", "typography",
            "every word stands on one line" if not torn else f"words broken over two lines: {torn[:6]}", target=tid, repairable=True)
        if kind != "scene":
            lc, sp = rec.get("layer_consistency"), rec.get("layer_strong_diff_pct")
            ok = lc is not None and float(lc) <= LAYER_TOLERANCE and (sp is None or float(sp) <= LAYER_STRONG_PCT)
            add(f"V-LAYERS:{tid}", "visual_design", ok, "minor", "render",
                f"layer composite vs one-pass render: mean difference {lc}, strongly different pixels {sp}%",
                target=tid, repairable=True)
        pic = m.get("picture") or {}
        if pic.get("scene"):
            hit = pic.get("text_over") or []
            add(f"V-PICTURE:{tid}", "visual_design", not hit, "major", "layout",
                "no text over the illustration" if not hit else f"text over the illustration: {hit[:4]}", target=tid)
        empty = m.get("empty_share")
        if empty is not None:
            limit = EMPTY_MAX if kind == "page" and brief.format_kind != "thumbnail" else EMPTY_MAX_WIDE
            add(f"V-EMPTY:{tid}", "visual_design", float(empty) <= limit, "major" if float(empty) > limit * 1.4 else
                "minor", "layout", f"largest empty area {float(empty):.0%} of the usable frame (limit {limit:.0%})",
                target=tid)
        over = m.get("presenter_overlap") or []
        if over:
            add(f"V-PRESENTER:{tid}", "visual_design", False, "major", "layout",
                f"text over the presenter window: {over[:4]}", target=tid, repairable=False)
        # professional presentation
        if val is not None:
            add(f"P-VALID:{tid}", "professional_presentation", val.get("verdict") in ("PASS", "PASS_WITH_FLAGS"),
                "major", "render", f"technical validation {val.get('verdict')} {val.get('violations', [])[:3]}",
                target=tid, repairable=True)
        osafe = m.get("outside_safe") or []
        add(f"P-SAFE:{tid}", "professional_presentation", not osafe, "major", "typography",
            "all text inside the platform safe zone" if not osafe else f"outside the safe zone: {osafe[:5]}",
            target=tid, repairable=True)
        oframe = m.get("outside_frame") or []
        add(f"P-FRAME:{tid}", "professional_presentation", not oframe, "major", "typography",
            "no text outside the frame" if not oframe else f"outside the frame: {oframe[:5]}", target=tid,
            repairable=True)
        fb = sorted({g for t in texts.values() for g in (t.get("fallback") or [])} | set(m.get("svg_fallback") or []))
        add(f"P-GLYPHS:{tid}", "professional_presentation", not fb, "major", "typography",
            "every glyph from the licensed font" if not fb else f"glyph fallback: {fb[:8]}", target=tid)
        # readability
        over_lines = [t["id"] for t in texts.values() if t.get("max_lines") and t.get("lines")
                      and int(t["lines"]) > int(t["max_lines"])]
        add(f"S-LINES:{tid}", "readability_storytelling", not over_lines, "minor", "typography",
            "line limits kept" if not over_lines else f"over the line limit: {over_lines[:5]}", target=tid,
            repairable=True)
        tiny = [t["id"] for t in texts.values() if t.get("font_px") and t["id"] != "lower_third" and (
            _ref_px(t["font_px"], frame) < (MIN_FINE_PX if t["id"] in ("disclaimer", "source", "badge", "counter")
                                            else MIN_PX.get(str(t.get("role")), 18.0)))]
        add(f"S-SIZE:{tid}", "readability_storytelling", not tiny, "minor", "typography",
            "text sizes readable at the platform size" if not tiny else f"text too small: {tiny[:5]}", target=tid,
            repairable=True)
        qm.surface_checks(add, brief, production, tid, m, rec if kind == "scene" else None)
        # financial accuracy (mandatory)
        chart = m.get("chart")
        if chart and str(chart.get("kind") or "").startswith("diagram:"):  # an illustration, not a calculation of the piece
            ok, why = diagram_problem(brief, m)
            add(f"F-DIAGRAM:{tid}", "financial_accuracy", ok, "blocker", "chart", why, target=tid)
            m, chart = {**m, "svg_text": ""}, None  # its own numbers were recomputed; every other number is still checked
        nums = numbers_outside(rendered_text(m, numbers=True), allowed | (axis_nums if chart else set()),
                               percents | (axis_nums if chart else set()))
        add(f"F-NUMBERS:{tid}", "financial_accuracy", not nums, "blocker", "copy",
            "every number on screen comes from the verified calculation" if not nums
            else f"numbers not from the verified calculation: {sorted(set(nums))[:8]}", target=tid)
        if chart:
            ok = (calc is not None and expected is not None and chart.get("calc_id") == calc.calc_id
                  and chart.get("kind") == expected.kind and list(chart.get("end_labels") or []) == expected.end_labels
                  and list(chart.get("axis_labels") or []) == expected.axis_labels)
            add(f"F-CHART:{tid}", "financial_accuracy", ok, "blocker", "chart",
                f"chart {chart.get('kind')} of {chart.get('calc_id')} equals its recomputation from the verified "
                f"calculation (end labels {chart.get('end_labels')})" if ok
                else "chart differs from its recomputation from the verified calculation", target=tid)
        # compliance (mandatory): the disclaimer on every page/scene, the calculation disclosure next to figures
        dis = texts.get("disclaimer", {}).get("text", "")
        shown = bool(required) and dis.strip() == required
        what = "finance disclaimer" if finance else "category notice"
        add(f"C-DISCLAIMER:{tid}", "compliance", shown, "blocker", "compliance",
            f"{what} shown" if shown else f"{what} missing or changed", target=tid)
        shows = any(t in texts for t in ("figure",)) or any(k.startswith(("ms", "side")) for k in texts) or chart
        supplied = isinstance(calc, dset.SourcedDataset)
        if disclosure and (supplied or (shows and kind != "thumbnail")):
            src = texts.get("source", {}).get("text", "")
            add(f"C-DISCLOSURE:{tid}", "compliance", src.strip() == disclosure.strip(), "blocker", "compliance",
                "calculation disclosure shown next to the figures" if src.strip() == disclosure.strip()
                else "calculation disclosure missing next to a figure", target=tid)
        all_text.append(rendered_text(m))
    text = "\n".join(all_text)
    if production.get("script"):
        text += "\n" + "\n".join(f"{s.get('on_screen', '')}\n{s.get('narration', '')}"
                                 for s in production["script"].get("sections", []))
    qm.piece_checks(add, brief, production, allowed=allowed, percents=percents)
    _direction_checks(add, brief, production)
    # financial accuracy: the calculation itself
    if calc is not None:
        try:
            dset.verify_any(calc)
            add("F-RECOMPUTE", "financial_accuracy", True, "blocker", "calculation",
                f"{calc.kind} {calc.calc_id} recomputed and identical")
        except fin.CalculationRefused as e:
            add("F-RECOMPUTE", "financial_accuracy", False, "blocker", "calculation", f"{e.code}: {e.message}")
    else:
        add("F-RECOMPUTE", "financial_accuracy", True, "info", "calculation",
            "no calculation: the item carries no figures (numbers on screen are refused)")
    # compliance over everything rendered
    if not finance:
        add("C-CATEGORY", "compliance", not is_financial(f"{brief.topic}\n{text}"), "blocker", "compliance",
            "no financial statement under a non-financial notice" if not is_financial(f"{brief.topic}\n{text}")
            else "financial statements need the finance disclaimer")
    findings = [f for f in content_policy(text + "\n" + FINANCE_DISCLAIMER, financial=finance, max_chars=10**6)
                if f.severity in ("BLOCK", "HOLD")]
    add("C-POLICY", "compliance", not findings, "blocker", "compliance",
        "deterministic compliance rules pass on the rendered text" if not findings
        else f"{len(findings)} finding(s): {[f.rule for f in findings][:5]}")
    support = {s: ((f"calculation:{calc.calc_id}",) if calc else ("rendered",)) for s in split_sentences(text)}
    bad = [c for c in claim_ledger(text, support) if c.status == "PROHIBITED"]
    add("C-CLAIMS", "compliance", not bad, "blocker", "compliance",
        "no predictive or regulated claim in the rendered text" if not bad
        else f"prohibited claims: {[c.statement[:60] for c in bad][:3]}")
    # rights (mandatory)
    rights = production.get("rights") or {}
    add("R-MANIFEST", "rights", not rights.get("not_cleared") and rights.get("records", 0) > 0, "blocker", "rights",
        f"rights manifest: {rights.get('records', 0)} record(s), not cleared {rights.get('not_cleared', [])[:3]}")
    fonts = production.get("fonts") or {}
    font_ok = bool(fonts.get("licence")) and bool(fonts.get("licence_evidence")) and not fonts.get("problems")
    add("R-FONTS", "rights", font_ok, "blocker", "rights",
        f"font {fonts.get('family')} licence {fonts.get('licence')}: {str(fonts.get('licence_evidence'))[:160]}")
    art = production.get("artwork") or {}
    gw = art.get("gateway") or {}
    inputs = list(production.get("provider_inputs") or [])
    art_rights = [r for r in rights.get("inputs") or [] if r.get("role") == "artwork"]
    art_ok = not art.get("used_in_render") or (bool(art_rights) and all(r.get("cleared") for r in art_rights))
    add("R-ARTWORK", "rights", art_ok, "blocker", "rights",
        "artwork layer: own procedural stand-in (no third-party image used)" if not art.get("used_in_render")
        else "provider artwork used: rights cleared by a human decision" if art_ok
        else "provider artwork used: its rights need a human decision (licence UNKNOWN)")
    if dna_profiles:
        from brain_nexus.media.creative import dna

        orig = dna.originality(text, dna_profiles, tenant_id=tenant_id, brand_id=brand_id)
        add("R-DNA-COPY", "rights", bool(orig.get("ok")), "blocker", "copy",
            f"no reference text reused ({orig.get('checked_profiles')} Creative DNA profile(s), "
            f"{orig.get('shingle_words')}-word shingles)" if orig.get("ok")
            else f"text overlaps a Creative DNA reference: {orig.get('hits', [])[:3]}")
    # authorization (mandatory)
    scope_ok = (brief.tenant_id, brief.brand_id) == (tenant_id, brand_id)
    add("A-SCOPE", "authorization", scope_ok, "blocker", "authorization",
        "brief, production and report in one tenant/brand scope" if scope_ok else "scope mismatch")
    gate = production.get("publish_status") == "BLOCKED" and production.get("approval_effect") == "NONE"
    add("A-PUBLISH", "authorization", gate, "blocker", "authorization",
        "publish BLOCKED, approval effect NONE (QC never approves or publishes)")
    assets = production.get("assets") or []
    real = [a.get("asset_sha256") for a in assets if a.get("synthetic") is False]
    # real origin is accepted only together with the verified gateway receipt of EVERY provider input (Mission 42)
    receipts = bool(inputs) and all(i.get("receipt") and i.get("provider_id") not in (None, "mock") for i in inputs)
    add("A-SYNTHETIC", "authorization", not real or receipts, "blocker", "authorization",
        "every output labelled synthetic (sandbox placeholders)" if not real
        else f"made from {len(inputs)} provider asset(s), each with a recorded provider request" if receipts
        else f"outputs claim real origin without a provider receipt: {real[:3]}")
    if gw.get("decision") not in (None, "NOT_SENT") and gw.get("synthetic") is False and not gw.get("receipt"):
        add("A-PROVIDER", "authorization", False, "blocker", "authorization", "a real provider answer without receipt")
    # professional presentation: placeholders a re-render cannot fix
    video = production.get("video") or {}
    pres = video.get("presenter") or {}
    if pres and pres.get("synthetic") is False and pres.get("receipts"):
        add("P-PRESENTER", "professional_presentation", True, "blocker", "presenter",
            f"AI presenter by {pres.get('provider_id')} (disclosed on screen)")
    elif pres:
        add("P-PRESENTER", "professional_presentation", False, "blocker", "presenter",
            "presenter is the mock provider's placeholder (no avatar, no AI video): a real presenter needs the "
            "guarded provider activation")
    audio = video.get("audio") or {}
    spoken = audio.get("provider_voice") or {}
    if spoken.get("sources") and all(x.get("receipt") for x in spoken["sources"]):
        add("P-NARRATION", "professional_presentation", True, "blocker", "narration",
            f"provider speech for {len(spoken['sources'])} scene(s), timed to its measured length")
        lo, hi = WPS_RANGE
        odd = [(x.get("unit_id"), x.get("words_per_second")) for x in spoken["sources"]
               if not lo <= float(x.get("words_per_second") or 0) <= hi]
        add("P-SPEECH-PACE", "professional_presentation", not odd, "major", "narration",
            f"spoken pace within {lo}..{hi} words/s (whether the words match the script is for a human)" if not odd
            else f"speech length does not fit its script: {odd[:4]}")
    elif audio.get("voice"):
        add("P-NARRATION", "professional_presentation", False, "blocker", "narration",
            "narration is a SYNTHETIC timing guide (no speech): real narration needs the guarded voice provider")
    # originality
    add("O-DESIGN", "originality", brief.brief_id not in batch_duplicates, "major", "plan",
        "design plan differs from every other item of the batch" if brief.brief_id not in batch_duplicates
        else "near-duplicate design plan in the batch (re-plan the batch)")
    mine = [(tid, rec.get("dhash")) for tid, _k, _m, _v, rec in surf if rec.get("dhash")]
    near = [(tid, pid) for tid, h in mine for pid, ph in peer_hashes.items() if h and ph and _ham(h, ph) <
            DHASH_MIN_DISTANCE]
    add("O-VISUAL", "originality", not near, "major", "artwork",
        f"perceptual hash at least {DHASH_MIN_DISTANCE}/64 bits from every other item" if not near
        else f"visually near another item: {near[:3]}", repairable=True)
    inner = [(a[0], b[0]) for i, a in enumerate(mine) for b in mine[i + 1:] if _ham(a[1], b[1]) < 4
             and a[0].split("_")[-1] == b[0].split("_")[-1]]
    add("O-INTERNAL", "originality", not inner, "minor", "artwork",
        "units differ visually from each other" if not inner else f"near-identical units: {inner[:3]}",
        repairable=True)
    if "scenes" in art:  # does the picture show the subject (a drawn concept, or a provider image made for this brief)?
        blank = [u.unit_id for u, s in zip(brief.units, art.get("scenes") or [], strict=False) if s is None]
        add("V-RELEVANT", "visual_design", not blank, "major" if len(blank) == len(brief.units) else "minor", "artwork",
            "the picture is a provider image made for this brief" if art.get("used_in_render") else
            "every unit has a picture of its idea" if not blank else
            f"abstract artwork, unrelated to the subject: {blank[:6]}")
    # brand
    pal = brief.visual.palette
    add("B-PALETTE", "brand", bool(pal.ok), "major", "plan",
        f"brand palette ({pal.scheme}) with contrast-checked roles" if pal.ok else "palette contrast below target")
    add("B-FONTS", "brand", font_ok, "minor", "typography", f"brand type: {fonts.get('family')}")
    kit = [r for r in brief.restrictions.brand if "PENDING" in r]
    add("B-KIT", "brand", not kit, "minor", "plan",
        "brand kit approved" if not kit else "sandbox template: brand kit PENDING owner approval")
    # readability and storytelling
    u0 = brief.units[0]
    hook_ok = u0.headline.strip() == brief.messaging.hook.strip() or brief.messaging.hook.strip() in u0.narration
    add("S-HOOK", "readability_storytelling", hook_ok, "minor", "copy", "the first unit opens with the hook")
    if len(brief.units) > 1:
        add("S-TAKEAWAY", "readability_storytelling", brief.units[-1].role == "takeaway", "minor", "copy",
            "the item closes on a takeaway")
    if video:
        sync = (video.get("validation") or {}).get("subtitle_sync") or {}
        warn = list(sync.get("readability_warnings") or [])
        if video.get("cues"):
            measured = bool((audio.get("provider_voice") or {}).get("sources"))  # then the speaker sets the pace
            add("S-CAPTIONS", "readability_storytelling", not warn, "minor" if measured else "major", "subtitle",
                "caption cues readable" if not warn else f"caption readability: {warn[:3]}", repairable=not measured)
        if video.get("burned_in_captions"):
            b = video.get("caption_band")
            hit = [f"{tid}:{t['id']}" for tid, kind, m, _v, rec in surf if kind == "scene" and not rec.get("captions_muted")
                   for t in m.get("texts", []) if b and t.get("box") and t["box"]["y"] + t["box"]["h"] > b["y"] + 2
                   and t["box"]["y"] < b["y"] + b["h"] - 2]
            for tid, kind, m, _v, rec in surf:  # nor may they stand on a chart or on the presenter's face
                if kind != "scene" or rec.get("captions_muted") or not b:
                    continue
                height = (m.get("frame") or [1, 1])[1]
                face = (rec.get("sync") or {}).get("face")
                lows = [("chart", c["y"], c["y"] + c["h"]) for c in m.get("charts") or []] + (
                    [("face", face[1] * height, (face[1] + face[3]) * height)] if face else [])
                hit += [f"{tid}:{what}" for what, top, end in lows if end > b["y"] + 2 and top < b["y"] + b["h"] - 2]
            add("S-CAPTION-COVER", "readability_storytelling", bool(b) and not hit, "major", "layout",
                "captions have their own strip; no text, chart or face under them" if b and not hit else
                "captions were drawn over the design (no reserved strip)" if not b else
                f"under the captions: {hit[:4]}", repairable=True)
        said = [" ".join(u.narration.lower().split()) for u in brief.units if u.narration]
        twice = sorted({x for x in said if said.count(x) > 1})
        add("S-REPEAT", "readability_storytelling", not twice, "major", "plan",
            "every scene says something new" if not twice else f"narration said more than once: {twice[0][:80]!r}")
        cap = SCENE_CAP_MS.get(brief.format_key)
        slow = [s["scene_id"] for s in video.get("scenes", []) if cap and s.get("duration_ms", 0) > cap + 2000]
        add("S-PACING", "readability_storytelling", not slow, "minor", "plan",
            "no scene holds one layout too long" if not slow else f"long scenes: {slow[:4]}")
    if production.get("script"):
        errs = production["script"].get("caption_errors") or []
        add("S-CAPTIONS", "readability_storytelling", not errs, "major", "subtitle",
            "caption cues valid" if not errs else f"caption errors: {errs[:3]}", repairable=True)
    # technical and platform
    plat = brief.restrictions.platform
    scale = int(production.get("scale") or 1)
    add("T-SCALE", "technical_platform", scale == 1, "major", "render",
        "rendered at the platform size" if scale == 1 else f"preview render at 1/{scale} size (not a deliverable)",
        repairable=True)
    for tid, kind, m, _val, rec in surf:
        if kind == "thumbnail":
            continue
        asp = rec.get("aspect") or production.get("aspects", [None])[0]
        want = plat.frame(asp) if asp else None
        got = rec.get("frame") or m.get("frame")
        ok = bool(want) and list(got or []) == [_even(want[0] / scale), _even(want[1] / scale)]
        add(f"T-FRAME:{tid}", "technical_platform", ok, "major", "render", f"frame {got} for {asp} (platform {want})",
            target=tid, repairable=True)
    if video:
        val = video.get("validation") or {}
        d, lo, hi = int(video.get("duration_ms") or 0), plat.min_duration_ms, plat.max_duration_ms
        add("T-DURATION", "technical_platform", (lo is None or d >= lo) and (hi is None or d <= hi), "major", "plan",
            f"{d} ms within {lo}..{hi} ms")
        loud = val.get("loudness") or {}
        add("T-LOUDNESS", "technical_platform", bool(loud.get("within_target")), "major", "audio",
            f"integrated {loud.get('integrated_lufs')} LUFS, true peak {loud.get('true_peak_dbtp')} dBTP "
            f"(target {loud.get('target_lufs')} +/- {loud.get('target_tolerance_lu')}, {loud.get('target_status')})",
            repairable=True)
        sync = val.get("subtitle_sync") or {}
        if video.get("cues"):
            add("T-SYNC", "technical_platform", bool(sync.get("in_sync")), "major", "subtitle",
                f"captions in sync ({sync.get('method', 'deterministic timing')})", repairable=True)
        add("T-VIDEO", "technical_platform", val.get("verdict") in ("PASS", "PASS_WITH_FLAGS"), "major", "render",
            f"video validation {val.get('verdict')} {val.get('violations', [])[:3]}", repairable=True)
    th = production.get("thumbnail")
    if th:
        add("T-THUMB", "technical_platform", (th.get("validation") or {}).get("verdict") in ("PASS", "PASS_WITH_FLAGS"),
            "major", "typography", f"thumbnail validation {(th.get('validation') or {}).get('verdict')}",
            repairable=True)
    return out


def _defect(c: Check) -> CreativeQcDefect:
    needs = "decision" if c.criterion == "rights" or c.check_id == "C-WORDING" else "render" if c.repairable else "copy" \
        if c.component in ("copy", "plan", "calculation") else "new_asset" \
        if c.component in ("artwork", "narration", "presenter") else "none"
    return CreativeQcDefect(check_id=c.check_id, component=c.component, target=c.target, detail=c.detail,
                            needs=needs)  # type: ignore[arg-type]


def sort_out(checks: list[Check]) -> tuple[list[CreativeQcDefect], list[CreativeQcDefect], list[CreativeQcDefect]]:
    """(blocking defects, what a person still has to decide, advice). Open rights and a draft wording are no defect of
    the piece, but they hold it all the same."""
    bad = [c for c in checks if not c.passed]
    rights = [c for c in bad if c.check_id in ("R-MANIFEST", "R-ARTWORK") or (c.check_id == "C-WORDING" and c.severity == "minor")]
    block = [c for c in bad if c.severity in ("blocker", "major") and c not in rights]
    return ([_defect(c) for c in block], [_defect(c) for c in rights],
            [_defect(c) for c in bad if c not in block and c not in rights])


def _criteria(checks: list[Check]) -> tuple[list[Criterion], float]:
    out, total = [], 0.0
    for key, label, weight in RUBRIC:
        mine = [c for c in checks if c.criterion == key]
        w_all = sum(SEVERITY_WEIGHT[c.severity] for c in mine)
        w_ok = sum(SEVERITY_WEIGHT[c.severity] for c in mine if c.passed)
        score = 1.0 if w_all == 0 else w_ok / w_all
        pts = round(weight * score, 2)
        total += pts
        out.append(Criterion(key=key, label=label, weight=weight, score=round(score, 4), points=pts,
                             checks=len(mine), failed=sum(1 for c in mine if not c.passed)))
    return out, round(total, 2)


def decide(checks: list[Check], score: float) -> tuple[Verdict, list[str], list[dict[str, str]], list[str]]:
    """Mandatory overrides first, then unrepairable failures, then the aggregate."""
    failing = [c for c in checks if not c.passed]
    holds = [{"category": MANDATORY[c.criterion], "check_id": c.check_id, "reason": c.detail}
             for c in failing if c.criterion in MANDATORY and c.severity != "info"]  # any failing gate check
    if holds:
        cats = sorted({h["category"] for h in holds})
        return "HELD", [f"MANDATORY_OVERRIDE: {', '.join(cats)} (held regardless of the score {score})"], holds, []
    hard = [c for c in failing if c.severity in ("blocker", "major") and not c.repairable]
    # a draft can never pass, but what a render can fix in it is still fixed first
    draft = bool(hard) and all(c.check_id == "V-PLACEHOLDER" for c in hard)
    if hard and not (draft and any(c.repairable and c.severity in ("blocker", "major") for c in failing)):
        return "HELD", [f"NOT_REPAIRABLE_BY_RENDER: {c.check_id}: {c.detail}" for c in hard[:6]], [], []
    fix = [c.check_id for c in failing if c.repairable]
    serious = [c for c in failing if c.severity in ("blocker", "major")]
    if not serious and score >= PASS_SCORE:
        return "QC_PASSED_PENDING_HUMAN_REVIEW", [f"score {score} >= {PASS_SCORE}; no failing major check; human "
                                                  "acceptance still required"], [], fix
    if fix:
        return "REPAIR_REQUIRED", [f"score {score}; {len(serious)} failing major check(s); component repair "
                                   f"planned for {len(fix)} check(s)"], [], fix
    return "HELD", [f"QUALITY_BELOW_THRESHOLD: score {score} < {PASS_SCORE} and nothing a re-render can fix"], [], []


def advisory_evaluation(ai: Any, text: str) -> Advisory:
    """``ai``: a ``StageAI`` (mock mode in the sandbox) or None. Recorded only; weight 0."""
    if ai is None:
        return Advisory(kind="not_run", provider_id="none", synthetic=True, note="no AI evaluation requested")
    try:
        out, prov = ai.run("evaluation", {"candidate": text[:20_000],
                                          "criteria": ["clarity", "brand_voice", "platform_fit", "risk_language"]})
    except Exception as e:  # noqa: BLE001 - an advisory failure never blocks the deterministic verdict
        return Advisory(kind="failed", provider_id="none", synthetic=True, note=f"advisory failed: {type(e).__name__}")
    return Advisory(kind=str(prov.get("kind")), provider_id=str(prov.get("provider_id")),
                    synthetic=bool(prov.get("synthetic", True)), scores=tuple(out.get("scores") or ()),
                    reservation=prov.get("reservation"), note=str(prov.get("fallback_reason") or ""))


def evaluate(brief: StructuredCreativeBrief, production: dict[str, Any], *, tenant_id: str, brand_id: str,
             attempt: int = 0, peer_hashes: dict[str, str] | None = None, dna_profiles: list[Any] | None = None,
             batch_duplicates: set[str] | None = None, ai: Any = None,
             reviewer: qm.Reviewer | None = None) -> QcReport:
    with lang.for_brand(tenant_id, brand_id):
        checks = _checks(brief, production, tenant_id=tenant_id, brand_id=brand_id, peer_hashes=peer_hashes or {},
                         dna_profiles=dna_profiles or [], batch_duplicates=batch_duplicates or set())
    findings, seen = qm.external(reviewer, brief, production)
    checks += [Check(check_id=f"X-REVIEW-{i}" + (f":{f.target}" if f.target else ""), criterion="visual_design",
                     passed=False, severity=f.severity, component=f.component, target=f.target, detail=f.detail,
                     method="external_review") for i, f in enumerate(findings, 1)]
    crit, rubric = _criteria(checks)
    blocking, waiting, advice = sort_out(checks)
    score = min(rubric, BLOCKED_SCORE) if blocking else rubric  # ``rubric_score`` still tells how good the design is
    verdict, reasons, holds, fix = decide(checks, score)
    text = "\n".join(rendered_text(m) for _t, _k, m, _v, _r in surfaces(production))
    adv = advisory_evaluation(ai, text)
    rid = "qc-" + hashlib.sha256(f"{brief.brief_id}|{production.get('manifest_sha256')}|{attempt}".encode()
                                 ).hexdigest()[:16]
    synthetic = production.get("synthetic") is not False
    rep = QcReport(report_id=rid, synthetic=synthetic,
                   output_origin="synthetic_sandbox" if synthetic else "provider_composed", tenant_id=tenant_id,
                   brand_id=brand_id, brief_id=brief.brief_id,
                   brief_sha256=brief.brief_sha256, batch_id=brief.batch_id, format_key=brief.format_key,
                   production_manifest_sha256=str(production.get("manifest_sha256") or ""),
                   primary_sha256=str(production.get("primary_sha256") or ""), attempt=attempt,
                   criteria=tuple(crit), checks=tuple(checks), score=score, mandatory_holds=tuple(holds),
                   rubric_version=RUBRIC_VERSION, rubric_score=rubric, blocking_defects=tuple(blocking),
                   awaiting_decision=tuple(waiting), advice=tuple(advice), external_review=seen,
                   verdict=verdict, reasons=tuple(reasons), repairable=tuple(fix), advisory=adv)
    return rep.model_copy(update={"report_sha256": report_digest(rep)})


__all__ = ["Advisory", "BLOCKED_SCORE", "Check", "CreativeQcDefect", "CreativeQcAdvisory", "CreativeQcCheck", "CreativeQcCriterion",
           "CreativeQcReport", "Criterion", "MANDATORY", "PASS_SCORE", "PRESENTER_MIN_SHARE", "QcReport", "RUBRIC", "SCHEMA_ID",
           "advisory_evaluation", "decide", "evaluate", "picture_problems", "presenter_seen", "rendered_text", "report_digest", "surfaces"]
