"""Central Brain W10 (static image / carousel) skills: visual concept, copy deck, design + asset specs,
accessibility QA, ready package, exact-version rights review. Pure handler tests (no DB, no network, no
rendering) plus W10 planning and the per-workflow implementation variants of the registry."""

import json
import re
from types import SimpleNamespace

import pytest

from brain_nexus.agents.central_brain import skills_creative as c
from brain_nexus.agents.central_brain.compliance import FINANCE_DISCLAIMER
from brain_nexus.agents.central_brain.contracts import (
    ContextItem,
    ContextStatus,
    ExecutionContext,
    ObjectiveRequest,
    ResultStatus,
    StepDisposition,
    Trust,
)
from brain_nexus.agents.central_brain.intent import normalize
from brain_nexus.agents.central_brain.planner import Planner, PlanningRefused, validate_plan
from brain_nexus.agents.central_brain.registry import CentralRegistry, Implementation, RegistryValidationError
from brain_nexus.agents.central_brain.skills import IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY
from brain_nexus.core.contracts import Decision, Scope
from brain_nexus.prompt_registry.snapshot import pinned_snapshot

TOPIC = "basic risk management in forex trading"
TITLE = "Basic risk management in forex trading: a visual guide"
PTS = (c.CopyPoint(item_id="k1", title="Risk per trade",
                   text="Risk management means deciding in advance how much you can lose on one trade."),
       c.CopyPoint(item_id="k2", title="Stop-loss orders",
                   text="A stop-loss order closes a position at a pre-set level to limit a loss."),
       c.CopyPoint(item_id="k3", title="Leverage", text="Leverage increases both potential gains and potential losses."),
       c.CopyPoint(item_id="k4", title="Position size",
                   text="Position size should follow from the distance to your stop-loss."),
       c.CopyPoint(item_id="k5", title="Trading plan", text="A written trading plan helps you review decisions."))
STYLE = ("Plain, calm, beginner-friendly English.",
         "Visual style: primary #0B3C5D, secondary #328CC1, background #F7F9FB, text #1D2731, accent #D9B310. "
         "Typeface: Inter (SIL Open Font License 1.1).")


class FakeRT:
    def __init__(self, tools):
        self.tools, self.calls, self.used = set(tools), 0, []

    def use_tool(self, name):
        if name not in self.tools:
            raise PermissionError(name)
        self.used.append(name)

    def generate(self, prompt):
        self.calls += 1
        return SimpleNamespace(output=f"[synthetic] {prompt}", synthetic=True, units=1)


def _rt(cap):
    return FakeRT(next(i.tools for i in c.CREATIVE_IMPLEMENTATIONS if i.capability_id == cap))


def _profile(fmt="carousel", platform="whatsapp"):
    return c.profile_for(platform, fmt)


def _concept(fmt="carousel", style=STYLE, points=PTS, title=TITLE, platform="whatsapp"):
    return c.visual_concept(_rt("C023"), c.ConceptInput(
        title=title, topic=TOPIC, platform=platform, format=fmt, profile=_profile(fmt, platform), brand_style=style,
        point_ids=tuple(p.item_id for p in points), financial=True, audience_available=False))


def _copy(concept, fmt="carousel", points=PTS, title=TITLE, limit=1000):
    return c.copy_deck(_rt("C026"), c.CopyInput(title=title, topic=TOPIC, platform="whatsapp", format=fmt,
                                                slide_plan=concept.slide_plan, points=points, financial=True,
                                                caption_limit_chars=limit))


def _design(concept, deck, fmt="carousel", palette=None):
    return c.design_assets(_rt("C024"), c.DesignInput(
        title=deck.title, format=fmt, profile=_profile(fmt), palette=palette or concept.palette,
        typography=concept.typography, mood=concept.mood, imagery=concept.imagery, slides=deck.slides,
        concept_sha256=concept.concept_sha256, copy_sha256=deck.copy_sha256))


def _qa(deck, design, fmt="carousel", reviewer="A22", layouts=None):
    return c.accessibility_review(_rt("C033"), c.AccessQAInput(
        profile=_profile(fmt), layouts=layouts or design.layouts, slides=deck.slides, assets=design.assets,
        image_prompts=design.image_prompts, design_sha256=design.design_sha256, financial=True, author_role="A20",
        reviewer_role=reviewer))


def _package(deck, design, qa, fmt="carousel"):
    return c.ready_package(_rt("C036"), c.PackageInput(
        title=deck.title, platform="whatsapp", format=fmt, profile=_profile(fmt), caption=deck.caption,
        slides=deck.slides, assets=design.assets, selected_version_id=design.selected_version_id,
        design_sha256=design.design_sha256, qa_decision=qa.decision, qa_sha256=qa.qa_sha256, financial=True,
        format_limit_chars=1000, max_rounds=2, sentences=deck.sentences))


def _chain(fmt="carousel", style=STYLE):
    concept = _concept(fmt, style).output
    deck = _copy(concept, fmt).output
    design = _design(concept, deck, fmt).output
    qa = _qa(deck, design, fmt).output
    pkg = _package(deck, design, qa, fmt).output
    return concept, deck, design, qa, pkg


def _review_input(deck, design, pkg, **over):
    base = dict(payload=pkg.payload, payload_sha256=pkg.payload_sha256, caption=pkg.caption, slides=deck.slides,
                assets=design.assets, image_prompts=design.image_prompts, sentences=pkg.sentences, financial=True,
                regulated=True, format_limit_chars=1000, author_role="A15", reviewer_role="A43",
                source_refs={p.item_id: "sandbox-seed" for p in PTS},
                version_pins={"design_sha256": design.design_sha256})
    base.update(over)
    return c.CreativeReviewInput(**base)


# ---- 1. A18 / C023 ---------------------------------------------------------------------------------
def test_concept_plans_slides_from_knowledge():
    r = _concept()
    assert r.status is ResultStatus.COMPLETED and all(r.output.checks.values())
    plan = r.output.slide_plan
    prof = _profile()
    assert len(plan) == prof["max_slides"] == 6  # cover + 4 points + closing; never padded
    assert [p.role for p in plan] == ["cover", "point", "point", "point", "point", "closing"]
    assert [p.point_item_id for p in plan if p.role == "point"] == ["k1", "k2", "k3", "k4"]
    assert r.output.dropped_points == ("k5",)
    assert r.output.palette["primary"] == "#0B3C5D" and r.output.brand_consistency["palette_from_brand"] is True
    assert r.output.typography["family"] == "Inter" and "Open Font" in r.output.typography["license"]
    assert r.output.think_tank["invoked"] is False and "MISSING" in r.output.audience
    s = _concept("static_post")
    assert [p.role for p in s.output.slide_plan] == ["single"] and s.status is ResultStatus.COMPLETED


def test_concept_reports_defaulted_palette():
    r = _concept(style=("Plain, calm English.",))
    assert r.status is ResultStatus.COMPLETED
    bc = r.output.brand_consistency
    assert bc["palette_from_brand"] is False and set(bc["defaulted_roles"]) == set(c.PALETTE_ROLES)
    assert r.warnings and "not brand-approved" in r.warnings[0]
    assert r.output.palette == c.SANDBOX_STYLE["palette"] and r.output.typography["license"].startswith("UNVERIFIED")


def test_concept_holds_on_bait_or_no_knowledge():
    assert _concept(title="Shocking secret to double your money").status is ResultStatus.HELD
    held = _concept(points=())
    assert held.status is ResultStatus.HELD and held.output.checks["has_knowledge"] is False
    yt = _concept(platform="youtube")
    assert yt.output.profile_id == "sandbox.youtube_community_multi_image.v1" and len(yt.output.slide_plan) == 5


# ---- 2. A15 / C026 ---------------------------------------------------------------------------------
def test_copy_deck_verbatim_and_disclosed():
    concept = _concept().output
    r = _copy(concept)
    assert r.status is ResultStatus.DRAFT and all(r.output.checks.values()), r.output.checks
    slides = r.output.slides
    by_text = {p.text: p.item_id for p in PTS}
    for s in slides:
        if s.role == "point":
            assert by_text[s.body] == s.support[0]  # point text verbatim, sourced
    assert [s.index_label for s in slides] == [f"{i}/6" for i in range(1, 7)]
    assert slides[-1].footer == FINANCE_DISCLAIMER and all(s.footer for s in slides)
    assert FINANCE_DISCLAIMER in r.output.caption and "http" not in r.output.caption
    assert all(s.alt_text.startswith(f"Image {s.slide_no} of 6.") for s in slides)
    assert not any(ch.isdigit() for s in slides if s.role == "cover" for ch in s.body)  # template is not a claim


def test_copy_deck_drops_overlong_points():
    long = c.CopyPoint(item_id="kL", title="Long", text="word " * 50)
    pts = (PTS[0], long, PTS[1])
    concept = _concept(points=pts).output
    r = _copy(concept, points=pts)
    assert "kL" in r.output.dropped_points and r.status is ResultStatus.DRAFT
    assert [s.slide_no for s in r.output.slides] == list(range(1, len(r.output.slides) + 1))  # renumbered
    assert all(s.index_label == f"{s.slide_no}/{len(r.output.slides)}" for s in r.output.slides)
    # a static post leaves out whole points until its caption fits; the point on the image always stays
    concept = _concept("static_post").output
    full = _copy(concept, "static_post", limit=5000).output
    fits = _copy(concept, "static_post", limit=len(full.caption) - 1)
    assert not full.dropped_points and fits.status is ResultStatus.DRAFT and fits.output.checks["caption_length_ok"]
    assert len(fits.output.dropped_points) == 1 and fits.output.slides[0].support[0] not in fits.output.dropped_points
    kept = [p.text for p in PTS if p.item_id not in fits.output.dropped_points]
    assert all(f"• {t}" in fits.output.caption for t in kept) and len(kept) == len(PTS) - 1
    tight = _copy(_concept("static_post").output, "static_post", limit=200)
    assert tight.status is ResultStatus.HELD and tight.output.checks["caption_length_ok"] is False


# ---- 3. A20 / C024 ---------------------------------------------------------------------------------
def test_design_layouts_fit_and_prompts_not_executed():
    concept = _concept().output
    deck = _copy(concept).output
    r = _design(concept, deck)
    assert r.status is ResultStatus.DRAFT and all(r.output.checks.values()), r.output.checks
    out = r.output
    assert out.rendered is False and {v.version_id for v in out.versions} == {"v1-light", "v2-brand"}
    assert out.selected_version_id in {"v1-light", "v2-brand"}
    assert len(out.layouts) == len(out.assets) == 6
    assert all(a.status == "SPEC_ONLY_NOT_RENDERED" and a.rendered is False for a in out.assets)
    assert all(p.executed is False and p.adapter is None and p.status == "PREPARED_NOT_EXECUTED"
               for p in out.image_prompts)
    assert len(out.image_prompts) == 4  # point slides only
    assert all("no text" in p.prompt and "money" in p.negative_prompt for p in out.image_prompts)
    assert out.assets[0].file_name.endswith("-01-of-06.png") and len({a.spec_sha256 for a in out.assets}) == 6
    assert "rights" in out.assets[0].model_dump() and out.assets[0].rights["third_party_media"] == []


def test_design_holds_on_low_contrast():
    concept = _concept().output
    deck = _copy(concept).output
    grey = {"background": "#FFFFFF", "text": "#BBBBBB", "primary": "#CCCCCC", "secondary": "#DDDDDD",
            "accent": "#EEEEEE"}
    r = _design(concept, deck, palette=grey)
    assert r.status is ResultStatus.HELD and r.output.checks["contrast_ok"] is False
    assert "no version meets the threshold" in r.output.selection_reason
    assert c.contrast_ratio("#000000", "#FFFFFF") == 21.0 and c.contrast_ratio("#777777", "#FFFFFF") < 4.5


# ---- 4. A22 / C033 ---------------------------------------------------------------------------------
def test_accessibility_passes_and_previews():
    concept = _concept().output
    deck = _copy(concept).output
    design = _design(concept, deck).output
    r = _qa(deck, design)
    assert r.status is ResultStatus.COMPLETED and r.output.decision == "PASS" and not r.output.defects
    assert all(x["ok"] for x in r.output.contrast) and all(x["display_px"] >= 12 for x in r.output.legibility)
    assert len(r.output.previews) == 6 and all(p["rendered"] is False for p in r.output.previews)
    assert r.output.previews[0]["kind"] == "layout_wireframe_from_spec"
    assert r.output.reviewed_design_sha256 == design.design_sha256


def test_accessibility_independent_defects():
    """The reviewer recomputes contrast and fit from the layout instead of trusting the designer's checks."""
    concept = _concept().output
    deck = _copy(concept).output
    design = _design(concept, deck).output
    lay = design.layouts[1]
    bad = []
    for e in lay.elements:
        if e.role == "body":
            e = e.model_copy(update={"color": lay.background, "font_px": 20})  # 1:1 contrast
        bad.append(e)
    layouts = (design.layouts[0], lay.model_copy(update={"elements": tuple(bad)})) + design.layouts[2:]
    r = _qa(deck, design, layouts=layouts)
    assert r.status is ResultStatus.HELD and r.output.decision == "HOLD"
    kinds = {d["check"] for d in r.output.defects}
    assert {"contrast", "min_font"} <= kinds


def test_accessibility_rejects_self_review():
    concept = _concept().output
    deck = _copy(concept).output
    design = _design(concept, deck).output
    with pytest.raises(PermissionError):
        _qa(deck, design, reviewer="A20")


# ---- 5. A28 / C036 (W10) ---------------------------------------------------------------------------
def test_package_binds_assets_and_fields():
    concept, deck, design, qa, pkg = _chain()
    assert all(pkg.checks.values()), pkg.checks
    assert pkg.payload.startswith(pkg.caption) and c.PACKAGE_END in pkg.payload
    for a in design.assets:
        assert a.spec_sha256 in pkg.payload  # the approval hash covers every asset spec
    assert design.design_sha256 in pkg.payload and "no image has been rendered" in pkg.payload
    assert pkg.field_availability["native_carousel"] == "NOT_ASSUMED" and pkg.manifest["rendered"] is False
    static = _chain("static_post")[-1]
    assert static.manifest["slides"] == 1 and static.field_availability["native_carousel"] == "NOT_APPLICABLE"


def test_package_holds_when_qa_failed():
    concept, deck, design, qa, _ = _chain()
    r = _package(deck, design, qa.model_copy(update={"decision": "HOLD"}))
    assert r.status is ResultStatus.HELD and r.output.checks["qa_passed"] is False


# ---- 6. A43 / C034 (W10) ---------------------------------------------------------------------------
def test_creative_review_holds_for_human():
    concept, deck, design, qa, pkg = _chain()
    r = c.creative_rights_review(_rt("C034"), _review_input(deck, design, pkg))
    assert r.status is ResultStatus.NEEDS_REVIEW and r.output.decision == "HOLD_FOR_HUMAN_APPROVAL"
    assert r.output.asset_sha256 == pkg.payload_sha256 and r.output.requires_qualified_human is True
    statuses = {cl["status"] for cl in r.output.claims}
    assert "PROHIBITED" not in statuses and "BRAND_KNOWLEDGE_ONLY" in statuses
    rules = {f["rule"] for f in r.output.findings}
    assert {"ai_image_disclosure", "creative_not_rendered"} <= rules and "rights_unverified" not in rules
    # without a recorded font licence the rights finding asks a human to resolve it
    c2, d2, g2, q2, p2 = _chain(style=("Plain, calm English.",))
    r2 = c.creative_rights_review(_rt("C034"), _review_input(d2, g2, p2))
    assert r2.output.decision == "HOLD_FOR_HUMAN_APPROVAL"
    assert any(f["rule"] == "rights_unverified" and f["severity"] == "HOLD" for f in r2.output.findings)


def test_creative_review_blocks_and_tamper():
    concept, deck, design, qa, pkg = _chain()
    with pytest.raises(PermissionError):
        c.creative_rights_review(_rt("C034"), _review_input(deck, design, pkg, reviewer_role="A15"))
    with pytest.raises(ValueError):
        c.creative_rights_review(_rt("C034"), _review_input(deck, design, pkg, payload=pkg.payload + " "))
    bad = deck.slides[1].model_copy(update={"body": "Buy signal: enter now at 1.0850 for guaranteed profit."})
    slides = (deck.slides[0], bad) + deck.slides[2:]
    r = c.creative_rights_review(_rt("C034"), _review_input(deck, design, pkg, slides=slides))
    assert r.status is ResultStatus.HELD and r.output.decision == "BLOCKED"
    risky = design.image_prompts[0].model_copy(update={"prompt": "photo of a celebrity holding a logo"})
    r = c.creative_rights_review(_rt("C034"), _review_input(deck, design, pkg,
                                                              image_prompts=(risky,) + design.image_prompts[1:]))
    assert r.output.decision == "BLOCKED" and any(f["rule"] == "prompt_rights_risk" for f in r.output.findings)


# ---- W10 planning and registry variants -------------------------------------------------------------
@pytest.fixture(scope="module")
def reg():
    return CentralRegistry(pinned_snapshot(), IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY)


def _ctx(platform="whatsapp"):
    items = (ContextItem(key="channel", status=ContextStatus.AVAILABLE, value={"platform": platform}, source="config",
                         trust=Trust.SYSTEM),)
    return ExecutionContext(context_version="c" * 64, scope=Scope(tenant_id="t", brand_id="b", property_id=None),
                            actor_id="a", items=items, missing=(), policies=())


def _obj(fmt, platform="whatsapp"):
    return normalize(ObjectiveRequest(objective=f"Create educational content explaining {TOPIC}", brand_id="b",
                                      platform=platform, channel_id="c", format=fmt))


W10_ROUTE = [("A18", "C023"), ("A15", "C026"), ("A20", "C024"), ("A22", "C033"), ("A28", "C036"), ("A43", "C034")]


@pytest.mark.parametrize("fmt,platform", [("carousel", "whatsapp"), ("static_post", "whatsapp"),
                                          ("carousel", "youtube"), ("static_post", "youtube")])
def test_w10_plan_routes_six_steps_for_creative_formats(reg, fmt, platform):
    plan = Planner(reg).plan(_obj(fmt, platform), _ctx(platform))
    assert plan.workflow_id == "W10" and validate_plan(plan, reg).valid
    assert [(s.role_id, s.capability_id) for s in plan.steps] == W10_ROUTE
    assert all(s.disposition is StepDisposition.EXECUTE for s in plan.steps)
    assert sum(s.timeout_s * s.max_attempts for s in plan.steps) <= plan.limits.total_timeout_s
    assert plan.approval.level == "L4_qualified_human"  # forex topic is regulated
    s1 = plan.steps[0].routing
    # Mission 40 recovery S6A: A18 C022 now also declares W10 (the ``carousel_storyboard`` format variant), so for
    # these formats it is rejected by the step pin instead of "not declared for W10"; still never selected here
    assert any(r.capability_id == "C022" and "(step pin)" in r.reason for r in s1.rejected)


def test_w10_text_formats_keep_their_workflows(reg):
    assert Planner(reg).plan(_obj("text_post"), _ctx()).workflow_id == "W12"
    assert Planner(reg).plan(_obj("short_video", "youtube"), _ctx("youtube")).workflow_id == "W09"


def test_registry_variants_are_per_workflow(reg):
    w12, w10 = reg.implementation("A28", "C036", "W12"), reg.implementation("A28", "C036", "W10")
    assert w12 is not None and w10 is not None and w12.input_model is not w10.input_model
    assert reg.declared_workflows("A43", "C034") == ("W10", "W12", "W26")
    assert reg.authorize_step("A28", "C036", "W10").decision is Decision.ALLOW
    # Mission 40 recovery S6A placed (A20, C024, W09) (``short_video_graphic_cover``); a mapped triple the pair
    # still does not declare keeps proving the refusal
    assert reg.authorize_step("A20", "C024", "W09").decision is Decision.ALLOW
    assert reg.authorize_step("A18", "C022", "W06").policy_id == "registry.workflow_not_declared"
    dup = c.CREATIVE_IMPLEMENTATIONS[0]
    with pytest.raises(RegistryValidationError) as e:
        CentralRegistry(pinned_snapshot(), IMPLEMENTATIONS + (dup,), SANDBOX_EXECUTION_POLICY)
    assert any("duplicate implementation" in p for p in e.value.problems)
    untested = Implementation("A28", "C036", frozenset({"W10"}), c.PackageInput, c.PackageOutput,
                              frozenset({"metadata validator"}), c.ready_package, (), "0")
    base = tuple(i for i in IMPLEMENTATIONS if not (i.role_id == "A28" and "W10" in i.workflows))
    with pytest.raises(RegistryValidationError):  # every variant of an authorized pair must declare tests
        CentralRegistry(pinned_snapshot(), base + (untested,), SANDBOX_EXECUTION_POLICY)


def test_w10_holds_when_a_role_is_disabled():
    r = CentralRegistry(pinned_snapshot(), IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY, disabled_roles=frozenset({"A22"}))
    with pytest.raises(PlanningRefused) as e:
        Planner(r).plan(_obj("carousel"), _ctx())
    assert e.value.code == "NO_EXECUTABLE_AGENT" and "A22" in e.value.message


def test_parse_visual_style_never_invents_brand_values():
    s = c.parse_visual_style(STYLE)
    assert s["defaulted_roles"] == [] and s["typeface"] == "Inter"
    partial = c.parse_visual_style(("Brand colours: primary #112233.",))
    assert partial["brand_approved_roles"] == ["primary"] and "text" in partial["defaulted_roles"]
    assert json.dumps(partial)  # serializable


@pytest.mark.parametrize("voice", [None, "formal", "friendly", "energetic", "calm", "plain"])
@pytest.mark.parametrize("language", ["en", "hi"])
def test_a_carousel_does_not_claim_an_order_that_nobody_recorded(voice, language):
    """The points stand by how near they are to the topic: "in order" would tell a reader to follow steps that are none."""
    from brain_nexus.agents.central_brain import brand_voice, wording

    house = brand_voice.HouseVoice(manner=voice) if voice else None
    token = wording.LANGUAGE.set(language)
    try:
        deck = c.copy_deck(_rt("C026"), c.CopyInput(title=TITLE, topic=TOPIC, platform="whatsapp", format="carousel", points=PTS, financial=True,
                                                    slide_plan=_concept().output.slide_plan, caption_limit_chars=1000, voice=house)).output
    finally:
        wording.LANGUAGE.reset(token)
    said = " ".join([deck.caption, *(f"{s.headline} {s.body} {s.alt_text}" for s in deck.slides)])
    assert not re.search(r"\bin order\b|\bin sequence\b|\bstep by step\b|क्रम", said, re.I), said
    cover = next(s for s in deck.slides if s.role == "cover")
    if language == "en":
        assert "Swipe through the images." in cover.body and "Swipe through them." in deck.caption
    else:  # no English template line in a Hindi piece: the cover carries its topic
        assert cover.body == TOPIC and "Swipe" not in said
