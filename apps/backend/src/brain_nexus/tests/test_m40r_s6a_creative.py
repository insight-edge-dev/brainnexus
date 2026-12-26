"""Mission 40 recovery S6A: RC4 creative placements (DB-free; sandbox, pre-T00).

Each W08/W09/W10 format variant runs through the real planner, the real Central Brain step input builders (on a
bare ``CentralBrain``, no database) and the real ``StepEngine`` (plan validation, authorization, tool allowlist,
typed input/output, synthetic receipt) for every step of its plan, so the tests show the variant's sealed output
consumed by the downstream steps up to the final review. The two media capabilities run after a render through
``invoke_capability`` (one-step StepEngine plan). A fake provider gateway answers the mock reservations of the
script steps; nothing calls a provider, publishes or approves anything.
"""

from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from brain_nexus.agents.central_brain import skills as sk
from brain_nexus.agents.central_brain import skills_m40r_creative as S
from brain_nexus.agents.central_brain.contracts import (
    ContextItem,
    ContextStatus,
    ExecutionContext,
    ObjectiveRequest,
    ResultStatus,
    StepDisposition,
    Trust,
)
from brain_nexus.agents.central_brain.engine import StepEngine, StepFailure, StepRequest
from brain_nexus.agents.central_brain.intent import normalize
from brain_nexus.agents.central_brain.m40r_s6a_formats import BY_FORMAT, VARIANTS
from brain_nexus.agents.central_brain.planner import Planner, PlanningRefused, validate_plan
from brain_nexus.agents.central_brain.service import CentralBrain, default_registry
from brain_nexus.agents.central_brain.skills_creative import ConceptInput, DesignInput, profile_for
from brain_nexus.agents.central_brain.skills_longform import THUMBNAIL_PROFILE, LongCutInput
from brain_nexus.agents.central_brain.skills_video import SHORTS_PROFILE, CoverInput, StoryboardInput
from brain_nexus.core.contracts import Decision, Scope
from brain_nexus.media.render import engine as render_engine

TOPIC = "basic risk management in forex trading"
OBJECTIVE = f"Create an educational explainer on {TOPIC}"
VISUAL = ("Visual style: primary #0B3C5D, secondary #328CC1, background #F7F9FB, text #1D2731, accent #D9B310. "
          "Typeface: Inter (SIL Open Font License 1.1). Flat shapes, generous white space.")
LOW_CONTRAST = "Visual style: primary #808080, secondary #858585, background #7F7F7F, text #828282, accent #888888."
POINTS = (  # synthetic, general educational statements (no prices, figures, predictions or signals)
    ("Risk management in practice",
     "Risk management means deciding in advance how much of your account you are prepared to lose on a single trade, "
     "and writing that limit down before you open any position at all."),
    ("Placing a stop-loss",
     "A stop-loss order closes a position at a pre-set level to limit a loss. Place it where your trade idea is "
     "proven wrong, not at a distance chosen only to feel comfortable."),
    ("Leverage in practice",
     "Leverage increases both potential gains and potential losses. A small move against a highly leveraged "
     "position can remove a large share of the account in a short time."),
    ("Sizing each position",
     "Position sizing links the distance to your stop-loss with the amount you are willing to risk, so every trade "
     "risks a similar, planned share of the account balance."),
    ("Keeping a journal",
     "A trading journal records the reason for each trade, the planned risk and the result, so that repeated "
     "mistakes become visible when you review the notes each week."),
)
KNOWLEDGE = [{"item_id": f"k{i}", "kind": "knowledge", "title": t, "content": c, "source_ref": f"brand:guide#{i}",
              "tags": ["forex"], "version": 1} for i, (t, c) in enumerate(POINTS, start=1)]
GUIDELINES = [{"item_id": "g1", "kind": "tone", "title": "Tone",
               "content": "Calm, plain and friendly. Educational only."},
              {"item_id": "g2", "kind": "guideline", "title": "Visual style", "content": VISUAL}]
needs_ffmpeg = pytest.mark.skipif(render_engine.ffmpeg_path() is None, reason="dev-only FFmpeg not installed")


class FakeGateway:
    """Allows the synthetic mock reservation of provider-backed steps and answers with labelled synthetic text."""

    route_resolver = None

    def __init__(self):
        self.reserved, self.settled = [], []

    def reserve(self, principal, scope, provider_id, units, key, meta):
        self.reserved.append((provider_id, units))
        return SimpleNamespace(decision=Decision.ALLOW, reason="ok", reservation_id=f"res-{len(self.reserved)}")

    def call_reserved(self, principal, reservation_id, prompt, max_units):
        return SimpleNamespace(output=f"[synthetic] {prompt}", synthetic=True, units=1, provider_id="mock")

    def settle(self, principal, reservation_id, used):
        self.settled.append((reservation_id, used))
        return True


class FakeRT:
    def __init__(self, tools):
        self.tools, self.used = set(tools), []

    def use_tool(self, name):
        if name not in self.tools:
            raise PermissionError(name)
        self.used.append(name)


@pytest.fixture(scope="module")
def reg():
    return default_registry()


def _item(key, value):
    return ContextItem(key=key, status=ContextStatus.AVAILABLE, value=value, source="test", trust=Trust.SYSTEM)


def _ctx(platform, guidelines=GUIDELINES, knowledge=KNOWLEDGE):
    items = (_item("channel", {"platform": platform}), _item("topic_knowledge", list(knowledge)),
             _item("brand_guidelines", list(guidelines)), _item("content_history", []),
             _item("execution_constraints", {"format_limit_chars": 5000 if platform == "youtube" else 1000}),
             _item("brand_policy", {"version": 1, "policy_sha256": "p" * 64, "rules": []}),
             _item("objective", {"text": OBJECTIVE}))
    return ExecutionContext(context_version="c" * 64, scope=Scope(tenant_id="t-s6a", brand_id="b-s6a",
                                                                  property_id=None),
                            actor_id="a", items=items, missing=(), policies=())


def _obj(platform, fmt):
    return normalize(ObjectiveRequest(objective=OBJECTIVE, brand_id="b-s6a", platform=platform, channel_id="c",
                                      format=fmt))


def _brain():
    b = object.__new__(CentralBrain)  # the real input builders; no database (advisory duplicate lookups are skipped)
    b.memory = None
    b.memory_retrieval = None
    return b


def _exec(reg, plan, step, inputs, ctx):
    return StepEngine(reg, FakeGateway()).execute(StepRequest(
        execution_id="exec-s6a", correlation_id="corr-s6a", scope=ctx.scope, plan=plan, step=step, inputs=inputs,
        attempt=1, worker_id="test-s6a"))


def _chain(reg, platform, fmt, guidelines=GUIDELINES, until=None):
    """Plans the objective and executes each EXECUTE step in order like the workflow (a HELD step stops)."""
    ctx, obj, brain = _ctx(platform, guidelines), _obj(platform, fmt), _brain()
    plan = Planner(reg).plan(obj, ctx)
    assert validate_plan(plan, reg).valid
    prior, outs, inputs = {}, {}, {}
    for s in plan.steps:
        if s.disposition is not StepDisposition.EXECUTE:
            continue
        inputs[s.step_id] = brain.build_inputs(plan, s.step_id, ctx, obj, prior)
        if until == s.step_id:
            break
        out = _exec(reg, plan, s, inputs[s.step_id], ctx)
        assert set(out.tools_used) <= set(s.allowed_tools) and out.receipt.synthetic is True
        assert out.result.capability_id == s.capability_id
        prior[s.step_id], outs[s.step_id] = out.result.output, out
        if out.result.status in (ResultStatus.HELD, ResultStatus.FAILED):
            break
    return SimpleNamespace(plan=plan, ctx=ctx, obj=obj, prior=prior, outs=outs, inputs=inputs, brain=brain)


def _step(run, cap):
    return next(s for s in run.plan.steps if s.capability_id == cap)


def _caps(plan):
    return [s.capability_id for s in plan.steps]


DEFAULTS = {("W08", "youtube", "long_video"): ["C058", "C022", "C052", "C031", "C056", "C027", "C039"],
            ("W09", "youtube", "short_video"): ["C021", "C022", "C051", "C031", "C056", "C027", "C039"],
            ("W10", "whatsapp", "static_post"): ["C023", "C026", "C024", "C033", "C036", "C034"],
            ("W10", "whatsapp", "carousel"): ["C023", "C026", "C024", "C033", "C036", "C034"],
            ("W10", "youtube", "static_post"): ["C023", "C026", "C024", "C033", "C036", "C034"],
            ("W10", "youtube", "carousel"): ["C023", "C026", "C024", "C033", "C036", "C034"]}


# ---- (a) routing: only the variant's format/platform selects it; default plans unchanged ---------------------------
def test_default_plans_select_the_same_capabilities(reg):
    for (wf, platform, fmt), caps in DEFAULTS.items():
        plan = Planner(reg).plan(_obj(platform, fmt), _ctx(platform))
        assert plan.workflow_id == wf and _caps(plan) == caps, (wf, platform, fmt)
    w12 = Planner(reg).plan(_obj("whatsapp", "text"), _ctx("whatsapp"))
    assert w12.workflow_id == "W12" and "C030" not in _caps(w12)  # A43 C030 W12 is a media run, never a plan step
    rej = {r.capability_id: r.reason for r in w12.steps[3].routing.rejected}
    assert rej["C030"] == "step 4 output is produced by C034 (step pin)"


@pytest.mark.parametrize("v", VARIANTS, ids=[v.fmt for v in VARIANTS])
def test_variant_format_routes_exactly_one_step(reg, v):
    for platform in v.platforms:
        plan = Planner(reg).plan(_obj(platform, v.fmt), _ctx(platform))
        base = DEFAULTS[(v.workflow_id, platform, v.base_format)]
        want = [v.capability_id if i == v.step - 1 else c for i, c in enumerate(base)]
        assert plan.workflow_id == v.workflow_id and _caps(plan) == want, (v.fmt, platform)
        st = plan.steps[v.step - 1]
        assert (st.role_id, st.disposition) == (v.role_id, StepDisposition.EXECUTE) and validate_plan(plan, reg).valid
        assert f"exact spec mapping ({v.role_id}, {v.capability_id}, {v.workflow_id})" in st.routing.selected_because
        assert any(r.capability_id == v.default_capability_id for r in st.routing.rejected)


def test_variant_format_is_refused_elsewhere_never_run_as_the_default(reg):
    for fmt, platform in (("carousel_cover_variants", "whatsapp"), ("static_post_cover_variants", "whatsapp"),
                          ("short_video_brand_identity", "whatsapp"), ("long_video_shorts_cutdown", "whatsapp")):
        with pytest.raises(PlanningRefused) as e:
            Planner(reg).plan(_obj(platform, fmt), _ctx(platform))
        assert e.value.decision is Decision.HOLD and e.value.code == "NO_EXECUTABLE_WORKFLOW", fmt
        assert f"format {fmt!r} runs only as" in e.value.message


def test_no_new_pair_and_media_steps_are_pin_alternatives(reg):
    assert len(sk.SANDBOX_EXECUTION_POLICY) == 141 and len({i.capability_id for i in sk.IMPLEMENTATIONS}) == 141
    from brain_nexus.media.render import capability_runtime as CR

    for role, cap, wf, idx in (("A22", "C063", "W10", 4), ("A43", "C030", "W12", 4)):
        impl = reg.implementation(role, cap, wf)
        assert impl is not None and impl.uses_provider is False
        plan = CR.single_step_plan(reg, role, cap, wf, impl, {"x": 1})
        assert plan.steps[0].workflow_step_index == idx and validate_plan(plan, reg).valid, (role, cap, wf)


# ---- A18 C023 W09/W08 step 2: visual identity on the storyboard ----------------------------------------------------
def test_identity_storyboard_applies_brand_palette_to_every_shot(reg):
    run = _chain(reg, "youtube", "short_video_brand_identity")
    s2 = run.prior["s2"]
    vi = s2["visual_identity"]
    assert _step(run, "C023").step_id == "s2" and run.outs["s2"].result.status is ResultStatus.COMPLETED
    assert vi["palette"]["primary"] == "#0B3C5D" and vi["defaulted_roles"] == [] and vi["typeface"] == "Inter"
    assert [p["shot_id"] for p in vi["shots"]] == [s["shot_id"] for s in s2["shots"]]
    assert all(p["contrast"] >= p["required"] for p in vi["shots"])
    assert all(p["text_color"] in s["visual"] and p["background"] in s["visual"] for p, s in zip(vi["shots"],
                                                                                                    s2["shots"]))
    assert all(s2["checks"][k] for k in ("identity_contrast_ok", "identity_mobile_legible",
                                         "identity_covers_every_shot", "identity_no_third_party_media"))
    # the sealed storyboard hash covers the identity and is what the downstream steps bind
    assert run.prior["s3"]["source_storyboard_sha256"] == s2["storyboard_sha256"]
    assert run.prior["s6"]["assets"]["storyboard"] == s2["storyboard_sha256"]
    default = _chain(reg, "youtube", "short_video", until="s3")
    assert default.prior["s2"]["storyboard_sha256"] != s2["storyboard_sha256"]
    assert run.prior["s7"]["decision"] == "HOLD_FOR_HUMAN_APPROVAL"
    assert run.prior["s7"]["asset_sha256"] == run.prior["s6"]["payload_sha256"]


def test_identity_storyboard_holds_on_low_contrast_palette(reg):
    run = _chain(reg, "youtube", "short_video_brand_identity",
                 guidelines=[{"item_id": "g9", "kind": "guideline", "title": "Visual style", "content": LOW_CONTRAST}])
    assert run.outs["s2"].result.status is ResultStatus.HELD and "s3" not in run.prior  # descendants never run
    assert run.prior["s2"]["checks"]["identity_contrast_ok"] is False
    inp = StoryboardInput(title="t", beats=run.inputs["s2"]["beats"], brand_style=(), profile=SHORTS_PROFILE)
    hr = S.identity_storyboard_short(FakeRT(S.BOARD_TOOLS), inp)  # no brand style: sandbox values, reported
    assert hr.status is ResultStatus.COMPLETED and hr.output.visual_identity["defaulted_roles"]
    assert any("not brand-approved" in w for w in hr.warnings)


def test_identity_storyboard_long_form_and_wrong_aspect_refused(reg):
    run = _chain(reg, "youtube", "long_video_brand_identity")
    s2 = run.prior["s2"]
    assert _step(run, "C023").step_id == "s2" and s2["frame"] == {"width": 1920, "height": 1080}
    assert s2["visual_identity"]["text"]["display_width_px"] == 640 and all(s2["checks"].values())
    assert run.prior["s3"]["source_storyboard_sha256"] == s2["storyboard_sha256"]
    assert run.prior["s7"]["decision"] == "HOLD_FOR_HUMAN_APPROVAL"
    with pytest.raises(ValueError):  # a 9:16 profile never passes as the 16:9 long-form storyboard
        S.identity_storyboard_long(FakeRT(S.BOARD_TOOLS), StoryboardInput(
            title="t", beats=run.inputs["s2"]["beats"], brand_style=(VISUAL,), profile=SHORTS_PROFILE))


# ---- A20 C024 W09/W08 step 5: original graphic cover ----------------------------------------------------------------
def test_graphic_cover_composes_inside_safe_area(reg):
    for fmt, prof in (("short_video_graphic_cover", SHORTS_PROFILE), ("long_video_graphic_thumbnail",
                                                                      THUMBNAIL_PROFILE)):
        run = _chain(reg, "youtube", fmt)
        s5 = run.prior["s5"]
        g = s5["graphic"]
        sel = next(v for v in s5["variants"] if v["variant_id"] == s5["selected_variant_id"])
        assert _step(run, "C024").step_id == "s5" and all(g["checks"].values()), fmt
        assert g["canvas"] == {"width": prof["width"], "height": prof["height"]}
        head = next(x for x in g["layers"] if x["layer_id"] == "headline")
        assert head["text"] == sel["headline"] and head["lines"] == sel["headline_lines"]
        sa = g["safe_area_px"]
        for x in g["layers"][1:]:
            b = x["box"]
            assert sa["x"] <= b["x"] and b["x"] + b["w"] <= sa["x"] + sa["w"] and sa["y"] <= b["y"]
            assert b["y"] + b["h"] <= sa["y"] + sa["h"], (fmt, x["layer_id"])
        assert s5["image_spec"]["layout"] == "original_graphic_cover"
        assert s5["image_spec"]["graphic_sha256"] == s5["graphic_sha256"]
        assert run.prior["s6"]["assets"]["cover"] == s5["cover_sha256"]  # the sealed cover is the one bound
        assert run.prior["s7"]["decision"] == "HOLD_FOR_HUMAN_APPROVAL"


def test_graphic_cover_holds_without_eligible_headline_or_on_low_contrast():
    rt = FakeRT({"design manifest", "mobile preview"})
    bait = S.graphic_cover(rt, CoverInput(title="t", topic="shocking secrets nobody tells you about forex",
                                          keywords=("forex",), brand_style=(VISUAL,), profile=SHORTS_PROFILE))
    assert bait.status is ResultStatus.HELD and bait.output.graphic is None and bait.output.graphic_sha256 is None
    grey = S.graphic_cover(rt, CoverInput(title="t", topic=TOPIC, keywords=("risk", "forex"),
                                          brand_style=(LOW_CONTRAST,), profile=THUMBNAIL_PROFILE))
    assert grey.status is ResultStatus.HELD and grey.output.graphic["checks"]["graphic_text_contrast_ok"] is False


# ---- A22 C033 W09/W08 step 7: accessibility review on top of the C039 inspection -----------------------------------
def test_accessibility_review_adds_recheck_to_inspection(reg):
    for fmt in ("short_video_accessibility_review", "long_video_accessibility_review"):
        run = _chain(reg, "youtube", fmt)
        s7, inputs = run.prior["s7"], run.inputs["s7"]
        assert _step(run, "C033").step_id == "s7" and run.outs["s7"].result.status is ResultStatus.NEEDS_REVIEW
        # same review inputs as the C039 inspection (brand policy, claims pipeline) plus the package artifacts
        assert {"platform", "policy_rules", "claims_evidence", "claims_brief", "prior_content"} <= set(inputs)
        assert len(inputs["captions"]) == len(run.prior["s4"]["cues"]) and inputs["segments"]
        rv = s7["accessibility_review"]
        assert all(rv["checks"].values()) and rv["metrics"]["cues"] == len(run.prior["s4"]["cues"]), fmt
        assert s7["decision"] == "HOLD_FOR_HUMAN_APPROVAL" and s7["asset_sha256"] == run.prior["s6"]["payload_sha256"]
        assert s7["claims_pipeline"] is not None and all(s7["accessibility"][k] for k in rv["checks"])
        assert any(f["rule"] == "accessibility_needs_real_render" for f in s7["findings"])


def test_accessibility_review_blocks_on_caption_and_flash_defects(reg):
    run = _chain(reg, "youtube", "short_video_accessibility_review", until="s7")
    step, inputs = _step(run, "C033"), dict(run.inputs["s7"])
    cues = [dict(c) for c in inputs["captions"]]
    cues[0]["end_s"] = round(cues[0]["start_s"] + 0.5, 2)  # too fast to read and shorter than the minimum cue
    segs = [dict(s) for s in inputs["segments"]]
    segs[0]["end_s"] = round(segs[0]["start_s"] + 0.2, 1)  # a cut faster than three per second
    out = _exec(reg, run.plan, step, {**inputs, "captions": cues, "segments": segs}, run.ctx)
    o = out.result.output
    assert out.result.status is ResultStatus.HELD and o["decision"] == "BLOCKED"
    failed = {d["check"] for d in o["defects"] if d["component"] == "accessibility_review"}
    assert {"caption_reading_rate_ok", "captions_in_sync", "flash_rate_ok"} <= failed
    with pytest.raises(StepFailure) as e:  # the creator never reviews its own output
        _exec(reg, run.plan, step, {**inputs, "reviewer_role": inputs["author_role"]}, run.ctx)
    assert e.value.failure.failure_class.value == "POLICY_HOLD"


# ---- A19 C051 W08 step 3: Shorts cut-down of the long-form master -------------------------------------------------
def test_shorts_cutdown_from_long_form_master(reg):
    run = _chain(reg, "youtube", "long_video_shorts_cutdown")
    s3 = run.prior["s3"]
    cut = s3["shorts_cutdown"]
    assert _step(run, "C051").step_id == "s3" and all(cut["checks"].values())
    assert cut["profile_id"] == SHORTS_PROFILE["profile_id"] and cut["aspect"] == "9:16"
    assert 0 < cut["duration_s"] <= SHORTS_PROFILE["max_duration_s"]
    segs = cut["segments"]
    assert segs[0]["start_s"] == 0 and segs[0]["layout"] == "title_card" and segs[-1]["layout"] == "disclosure_card"
    assert all(a["end_s"] == b["start_s"] for a, b in zip(segs, segs[1:]))
    shots = {s["shot_id"]: s for s in run.prior["s2"]["shots"]}
    assert all(shots[x["source_shot_id"]]["end_s"] - shots[x["source_shot_id"]]["start_s"] ==
               pytest.approx(x["end_s"] - x["start_s"], abs=0.11) for x in segs)  # whole shots, never trimmed
    assert s3["chapter_markers"] and s3["duration_s"] > 60  # the long-form master is intact
    assert run.prior["s6"]["assets"]["render_manifest"] == s3["manifest_sha256"]
    assert run.prior["s7"]["decision"] == "HOLD_FOR_HUMAN_APPROVAL"


def test_shorts_cutdown_holds_without_points(reg):
    run = _chain(reg, "youtube", "long_video_shorts_cutdown", until="s3")
    inp = dict(run.inputs["s3"])
    inp["shots"] = [s for s in inp["shots"] if s["layout"] != "text_card"]
    hr = S.shorts_cutdown(FakeRT({"render queue", "video pipeline", "asset repository"}), LongCutInput(**inp))
    assert hr.status is ResultStatus.HELD and hr.output.shorts_cutdown["checks"]["cutdown_has_point"] is False


# ---- A18 C022 W10 step 1: carousel storyboard ---------------------------------------------------------------------
def test_carousel_storyboard_frames_the_sequence(reg):
    for platform in ("whatsapp", "youtube"):
        run = _chain(reg, platform, "carousel_storyboard")
        s1 = run.prior["s1"]
        sb = s1["storyboard"]
        assert _step(run, "C022").step_id == "s1" and all(sb["checks"].values()), platform
        assert [f["frame_no"] for f in sb["frames"]] == [p["slide_no"] for p in s1["slide_plan"]]
        assert [f["slide_role"] for f in sb["frames"]][0] == "cover" and sb["frames"][-1]["slide_role"] == "closing"
        assert [s["slide_no"] for s in run.prior["s2"]["slides"]] == [f["frame_no"] for f in sb["frames"]]
        assert run.inputs["s3"]["concept_sha256"] == s1["concept_sha256"]
        assert run.inputs["s6"]["version_pins"]["concept_sha256"] == s1["concept_sha256"]
        assert run.prior["s6"]["decision"] == "HOLD_FOR_HUMAN_APPROVAL"


def test_carousel_storyboard_refuses_static_post_and_holds_thin():
    rt = FakeRT(S.BOARD_TOOLS)
    with pytest.raises(ValueError):
        S.carousel_storyboard(rt, ConceptInput(
            title="t", topic=TOPIC, platform="whatsapp", format="static_post", profile=profile_for("whatsapp",
                                                                                                 "static_post"),
            brand_style=(VISUAL,), point_ids=("k1",), financial=True, audience_available=False))
    thin = S.carousel_storyboard(rt, ConceptInput(
        title="t", topic=TOPIC, platform="whatsapp", format="carousel", profile=profile_for("whatsapp", "carousel"),
        brand_style=(VISUAL,), point_ids=(), financial=True, audience_available=False))
    assert thin.status is ResultStatus.HELD and thin.output.storyboard["checks"]["storyboard_has_point_frames"] is False


# ---- A20 C056 W10 step 3: controlled cover variants ---------------------------------------------------------------
def test_cover_variants_select_one_factor_variant(reg):
    for fmt in ("carousel_cover_variants", "static_post_cover_variants"):
        run = _chain(reg, "youtube", fmt)
        s3 = run.prior["s3"]
        default = _chain(reg, "youtube", BY_FORMAT[fmt].base_format, until="s4")
        assert _step(run, "C056").step_id == "s3" and s3["selected_cover_variant_id"], fmt
        cv = {v["variant_id"]: v for v in s3["cover_variants"]}
        assert cv["cv1"]["layout_sha256"] == default.prior["s3"]["layouts"][0]["layout_sha256"]  # baseline = design
        sel = cv[s3["selected_cover_variant_id"]]
        assert sel["eligible"] and s3["layouts"][0]["layout_sha256"] == sel["layout_sha256"]
        assert s3["assets"][0]["spec_sha256"] == s3["layouts"][0]["layout_sha256"]
        assert all(s3["checks"][k] for k in ("cover_variant_selected", "cover_variants_controlled",
                                             "cover_text_unchanged", "contrast_ok", "safe_zone_ok"))
        assert run.prior["s4"]["reviewed_design_sha256"] == s3["design_sha256"]
        assert run.prior["s4"]["decision"] == "PASS" and run.prior["s6"]["decision"] == "HOLD_FOR_HUMAN_APPROVAL"


def test_cover_variants_hold_on_bait_headline(reg):
    run = _chain(reg, "youtube", "carousel_cover_variants", until="s3")
    inp = dict(run.inputs["s3"])
    slides = [dict(s) for s in inp["slides"]]
    slides[0]["headline"] = "Shocking secrets nobody tells you"
    hr = S.design_cover_variants(FakeRT({"design manifest", "mobile preview"}), DesignInput(**{**inp,
                                                                                            "slides": slides}))
    assert hr.status is ResultStatus.HELD and hr.output.selected_cover_variant_id is None
    assert hr.output.checks["cover_variant_selected"] is False
    assert all(v["misleading_signals"] for v in hr.output.cover_variants)


# ---- A22 C039 W10 step 4: creative final inspection ----------------------------------------------------------------
def test_final_inspection_passes_clean_design(reg):
    for platform, fmt in (("whatsapp", "carousel_final_inspection"), ("youtube", "static_post_final_inspection")):
        run = _chain(reg, platform, fmt)
        s4 = run.prior["s4"]
        assert _step(run, "C039").step_id == "s4" and s4["decision"] == "PASS", (platform, fmt)
        assert all(s4["final_inspection"]["checks"].values())
        assert run.inputs["s5"]["qa_sha256"] == s4["qa_sha256"] and run.inputs["s5"]["qa_decision"] == "PASS"
        assert run.inputs["s6"]["version_pins"]["qa_sha256"] == s4["qa_sha256"]
        assert run.prior["s6"]["decision"] == "HOLD_FOR_HUMAN_APPROVAL"


def test_final_inspection_holds_on_garbled_misaligned_and_unbound(reg):
    run = _chain(reg, "whatsapp", "carousel_final_inspection", until="s4")
    step, inputs = _step(run, "C039"), json.loads(json.dumps(run.inputs["s4"]))
    inputs["slides"][1]["body"] = inputs["slides"][1]["body"] + " the the placeholder"
    head = next(e for e in inputs["layouts"][1]["elements"] if e["role"] == "headline")
    head["box"]["x"] += 6
    inputs["assets"][0]["spec_sha256"] = "0" * 64
    out = _exec(reg, run.plan, step, inputs, run.ctx)
    o = out.result.output
    assert out.result.status is ResultStatus.HELD and o["decision"] == "HOLD"
    checks = o["final_inspection"]["checks"]
    assert not checks["final_text_not_garbled"] and not checks["final_alignment_ok"]
    assert not checks["final_assets_bound_to_layouts"]
    assert {"doubled_word", "placeholder_text"} <= {g["issue"] for g in o["final_inspection"]["garbled"]}
    with pytest.raises(StepFailure) as e:
        _exec(reg, run.plan, step, {**run.inputs["s4"], "reviewer_role": run.inputs["s4"]["author_role"]}, run.ctx)
    assert e.value.failure.failure_class.value == "POLICY_HOLD"


def test_reviewer_summary_names_the_variant_that_ran(reg):
    for platform, fmt in (("youtube", "static_post_cover_variants"), ("youtube", "carousel_cover_variants"),
                          ("youtube", "static_post_final_inspection"), ("whatsapp", "carousel_final_inspection"),
                          ("youtube", "short_video_graphic_cover"), ("youtube", "long_video_shorts_cutdown")):
        run = _chain(reg, platform, fmt)
        role_out = {s.role_id: run.prior.get(s.step_id) for s in run.plan.steps}
        fv = CentralBrain._media_summary(run.plan, role_out)["format_variant"]
        v = BY_FORMAT[fmt]
        assert (fv["format"], fv["capability_id"], fv["variant_of"], fv["step"]) == (
            fmt, v.capability_id, v.default_capability_id, v.step), (platform, fmt)
    default = _chain(reg, "whatsapp", "carousel")
    summary = CentralBrain._media_summary(default.plan, {s.role_id: default.prior.get(s.step_id)
                                                         for s in default.plan.steps})
    assert "format_variant" not in summary  # the default plan's summary is unchanged


# ---- media: A22 C063 W10 (YouTube carousel slideshow) and A43 C030 W12 (WhatsApp motion audio) ---------------------
@pytest.fixture()
def work():
    d = Path(tempfile.mkdtemp(prefix="bn-s6a-"))
    yield d
    shutil.rmtree(d, ignore_errors=True)


def _rctx(work):
    from brain_nexus.media.render.pipelines import RenderContext
    from brain_nexus.media.store import LocalAssetStore

    return RenderContext(store=LocalAssetStore(work / "store"), tenant_id="t-s6a", brand_id="brand-s6a",
                         as_of="2026-12-24T00:00:00Z", workdir=work / "w", recorded_by="test-s6a")


@needs_ffmpeg
def test_slideshow_encoding_qa_on_youtube_carousel_render(work):
    from brain_nexus.media.render import production as X
    from brain_nexus.media.render import samples

    ctx = _rctx(work)
    b = X.render_carousel(ctx, samples.w10_design("carousel", platform="youtube"), profile_key="youtube:carousel",
                          slideshow=True, slide_ms=1000, dims=(160, 160))
    run = next(r for r in b.capability_runs if r.capability_id == "C063")
    assert (run.role_id, run.workflow_id, run.status, run.runtime) == ("A22", "W10", "NEEDS_REVIEW",
                                                                       "central_brain.step_engine")
    assert run.step_id == "s4" and run.plan_sha256 and run.evidence_synthetic is True and run.record_sha256
    o = run.output
    assert o["report"]["verdict"] == "PASS" and o["defects"] == [] and o["rules"]["width"] == 160
    assert o["playback_tested"] is False and o["approval_effect"] == "NONE" and o["preview_scaled"] is True
    assert b.status == "RENDERED" and b.checks["slideshow"]["encoding_qa"]["status"] == "NEEDS_REVIEW"
    rec = json.loads(ctx.store.get("t-s6a", "brand-s6a", run.record_sha256))
    assert rec["synthetic"] is True and rec["capability_id"] == "C063" and rec["approval_effect"] == "NONE"
    wa = X.render_carousel(ctx, samples.w10_design("carousel"), slideshow=True, slide_ms=1000, dims=(160, 160))
    assert [r.capability_id for r in wa.capability_runs] == ["C030"]  # the WhatsApp carousel is unchanged
    assert "encoding_qa" not in wa.checks["slideshow"]


def test_slideshow_encoding_qa_holds_on_mismatch_and_missing_media(work):
    from brain_nexus.media.inspect import inspect_bytes
    from brain_nexus.media.render.pipelines import invoke_capability

    ctx = _rctx(work)
    base = {"profile_key": "youtube:carousel", "frame": [160, 160], "slides": 3, "slide_ms": 1000}
    none = invoke_capability(ctx, "A22", "C063", "W10", {**base, "measured": None})
    assert none.status == "HELD" and none.output["defects"][0].startswith("NO_RENDERED_MEDIA")
    import io

    from PIL import Image

    png = io.BytesIO()
    Image.new("RGB", (160, 160), "#0B3C5D").save(png, format="PNG")
    wrong = invoke_capability(ctx, "A22", "C063", "W10", {**base, "measured": inspect_bytes(png.getvalue())
                                                          .model_dump(mode="json")})
    assert wrong.status == "HELD" and any("kind image != video" in d for d in wrong.output["defects"])
    bad = invoke_capability(ctx, "A22", "C063", "W10", {**base, "slides": 1, "measured": None})
    assert bad.status == "FAILED" and bad.failure_class == "MISSING_CONTEXT"  # typed input gate (>= 2 slides)
    wa = invoke_capability(ctx, "A22", "C063", "W10", {**base, "profile_key": "whatsapp:carousel", "measured": None})
    assert wa.status == "FAILED"  # only the YouTube carousel slideshow profile is accepted


def _motion(ctx, narration, **extra):
    from brain_nexus.media.composer.produce import produce
    from brain_nexus.tests.test_m39_media_production import _script

    return produce(ctx, {"format": "whatsapp_motion", "script": _script(1).model_dump(mode="json"), "scale": 8,
                         "fps": 8, "narration": narration, **extra})


def _tone(ms):
    from brain_nexus.media.render import audio as raudio

    return raudio.synthetic_bed(raudio.AudioBedSpec(duration_ms=ms))


@needs_ffmpeg
def test_whatsapp_motion_audio_clearance_runs_in_production(work):
    from brain_nexus.media.composer.produce import missing_rights, produce
    from brain_nexus.media.rights import Provenance
    from brain_nexus.tests.test_m39_media_production import _script

    ctx = _rctx(work)
    syn = Provenance(source="synthetic", license_status="SYNTHETIC", synthetic=True, recorded_by="test")
    n0 = ctx.store.put("t-s6a", "brand-s6a", _tone(2200), syn, label="mock narration 0")
    n1 = ctx.store.put("t-s6a", "brand-s6a", _tone(2600), syn, label="mock narration 1")
    res = _motion(ctx, [{"section_index": 0, "asset_sha256": n0.sha256},
                        {"section_index": 1, "asset_sha256": n1.sha256}], music="synthetic_bed")
    ac, run = res["audio_clearance"], res["capability_runs"][0]
    assert (ac["role_id"], ac["capability_id"], ac["workflow_id"], ac["status"]) == ("A43", "C030", "W12", "HELD")
    assert run["runtime"] == "central_brain.step_engine" and run["step_id"] == "s4" and run["evidence_synthetic"]
    roles = sorted(a["role"] for a in ac["assets"])
    assert roles == ["music", "voice", "voice"] and set(ac["blocked"]) >= {n0.sha256, n1.sha256}
    assert ac["all_cleared"] is False and ac["approval_effect"] == "NONE"
    rec = next(a for a in res["assets"] if a["role"] == "capability_run")
    assert rec["asset_sha256"] == ac["record_sha256"] and rec["publish_status"] == "BLOCKED"
    rm = json.loads(ctx.store.get("t-s6a", "brand-s6a", res["rights_manifest_sha256"]))
    assert missing_rights(rm, [a["asset_sha256"] for a in res["assets"] if a["role"] not in
                               ("rights_manifest", "validation_report", "preview_package")]) == []
    assert res["publish"] == "BLOCKED" and res["approval_effect"] == "NONE" and rm["publishable"] is False
    short = produce(ctx, {"format": "youtube_short", "script": _script(1).model_dump(mode="json"), "scale": 8,
                          "fps": 8, "narration": [{"section_index": 0, "asset_sha256": n0.sha256}]})
    assert "audio_clearance" not in short and all(a["role"] != "capability_run" for a in short["assets"])


@needs_ffmpeg
def test_whatsapp_motion_cleared_narration_needs_human_only(work):
    from brain_nexus.media.rights import Provenance

    ctx = _rctx(work)
    lic = Provenance(source="manual_upload", license_status="CLEARED", license_evidence_ref="lic:test/0001",
                     uses=("whatsapp",), recorded_by="test")
    n = ctx.store.put("t-s6a", "brand-s6a", _tone(2300), lic, label="licensed narration (test)")
    res = _motion(ctx, [{"section_index": 0, "asset_sha256": n.sha256}])
    ac = res["audio_clearance"]
    assert ac["status"] == "NEEDS_REVIEW" and ac["all_cleared"] is True and ac["blocked"] == []
    assert [a["role"] for a in ac["assets"]] == ["voice"]  # narration placed, no bed mixed
    assert ac["approval"] == "INDEPENDENT_HUMAN_REQUIRED" and res["publish"] == "BLOCKED"
    wrong_use = Provenance(source="manual_upload", license_status="CLEARED", license_evidence_ref="lic:test/0002",
                           uses=("youtube",), recorded_by="test")
    n2 = ctx.store.put("t-s6a", "brand-s6a", _tone(2400), wrong_use, label="narration licensed for another use")
    held = _motion(ctx, [{"section_index": 0, "asset_sha256": n2.sha256}])["audio_clearance"]
    assert held["status"] == "HELD" and held["blocked"] == [n2.sha256]
