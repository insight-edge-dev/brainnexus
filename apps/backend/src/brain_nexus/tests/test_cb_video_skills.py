"""Central Brain W09 (YouTube Shorts) skills: script, storyboard, cut manifest, captions, cover, metadata,
creative QA. Pure handler tests (no DB, no network, no rendering) plus W09 planning."""

import hashlib
from types import SimpleNamespace

import pytest

from brain_nexus.agents.central_brain import skills_video as v
from brain_nexus.agents.central_brain.compliance import FINANCE_DISCLAIMER
from brain_nexus.agents.central_brain.contracts import (
    ContextItem,
    ContextStatus,
    ExecutionContext,
    ExecutionLimits,
    ObjectiveRequest,
    ResultStatus,
    StepDisposition,
    Trust,
)
from brain_nexus.agents.central_brain.intent import normalize
from brain_nexus.agents.central_brain.planner import Planner, PlanningRefused, validate_plan
from brain_nexus.agents.central_brain.registry import CentralRegistry
from brain_nexus.agents.central_brain.skills import IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY
from brain_nexus.core.contracts import Scope
from brain_nexus.prompt_registry.snapshot import pinned_snapshot

TOPIC = "basic risk management in forex trading"
TITLE = "Basic risk management in forex trading: the basics"
KP = (v.KnowledgePoint(item_id="k1", text="Risk management means deciding in advance how much you can lose."),
      v.KnowledgePoint(item_id="k2", text="A stop-loss order closes a position at a pre-set level to limit a loss."),
      v.KnowledgePoint(item_id="k3", text="Leverage increases both potential gains and potential losses."))
KEYWORDS = ("basic", "risk", "management", "forex", "trading")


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
    return FakeRT(next(i.tools for i in v.VIDEO_IMPLEMENTATIONS if i.capability_id == cap))


def _script(points=KP, financial=True, title=TITLE, max_s=55):
    return v.short_script(_rt("C021"), v.ScriptInput(title=title, topic=TOPIC, key_points=points,
                                                     financial=financial, platform="youtube", max_duration_s=max_s))


def _board(beats):
    return v.storyboard(_rt("C022"), v.StoryboardInput(title=TITLE, beats=beats, brand_style=("calm, plain",),
                                                       profile=v.SHORTS_PROFILE))


def _chain(financial=True):
    s = _script(financial=financial).output
    b = _board(s.beats).output
    c = v.shorts_cut(_rt("C051"), v.CutInput(title=TITLE, shots=b.shots, storyboard_sha256=b.storyboard_sha256,
                                             profile=v.SHORTS_PROFILE)).output
    cap = v.caption_qa(_rt("C031"), v.CaptionInput(beats=s.beats, shots=b.shots, rules=v.CAPTION_RULES)).output
    cv = v.cover_variants(_rt("C056"), v.CoverInput(title=TITLE, topic=TOPIC, keywords=KEYWORDS, brand_style=(),
                                                     profile=v.SHORTS_PROFILE)).output
    m = v.youtube_metadata(_rt("C027"), v.MetadataInput(
        title=s.title, topic=TOPIC, keywords=KEYWORDS, beats=s.beats, financial=financial, format_limit_chars=5000,
        max_rounds=2, assets={"storyboard": b.storyboard_sha256, "render_manifest": c.manifest_sha256,
                              "captions": cap.captions_sha256, "cover": cv.cover_sha256})).output
    return s, b, c, cap, cv, m


def _qa_input(m, cap, checks, **over):
    base = dict(payload=m.payload, payload_sha256=m.payload_sha256, sentences=m.sentences, financial=True,
                regulated=True, format_limit_chars=5000, author_role="A15", reviewer_role="A22",
                upstream_checks=checks, caption_cue_count=len(cap.cues), source_refs={"k1": "seed:k1"})
    base.update(over)
    return v.CreativeQAInput(**base)


# ---- 1. script -------------------------------------------------------------------------------------
def test_script_grounded_and_timed():
    r = _script()
    o = r.output
    assert r.status is ResultStatus.DRAFT and all(o.checks.values())
    assert [b.kind for b in o.beats] == ["hook", "point", "point", "point", "closing", "disclosure"]
    assert [b.support for b in o.beats if b.kind == "point"] == [("k1",), ("k2",), ("k3",)]
    assert o.beats[-1].text == FINANCE_DISCLAIMER
    assert o.est_duration_s == round(sum(b.est_seconds for b in o.beats), 1) <= 55
    for b in o.beats:  # on screen long enough to speak it and to read its caption
        assert b.est_seconds >= len(b.text.split()) / v.WORDS_PER_SECOND - 0.05
        assert b.est_seconds >= len(b.text) / v.READING_CPS_TARGET - 0.05
    assert o.generation_refs and o.generation_refs[0].startswith("mock:")


def test_script_drops_points_to_fit():
    long = tuple(v.KnowledgePoint(item_id=f"k{i}", text=("Point number one explains a careful habit " * 2).strip())
                 for i in range(1, 6))
    r = _script(points=long, max_s=20)
    assert r.output.dropped_points and r.output.dropped_points[0] == "k5"  # last points dropped first
    assert len([b for b in r.output.beats if b.kind == "point"]) >= 1
    if r.status is ResultStatus.HELD:  # never shortens a point: if one point cannot fit it holds
        assert "fits_duration" in r.warnings[0]
    else:
        assert r.output.est_duration_s <= 20


def test_script_holds_on_bait_title():
    r = _script(title="You won't believe this shocking forex secret")
    assert r.status is ResultStatus.HELD and r.output.checks["no_bait"] is False


# ---- 2. storyboard ---------------------------------------------------------------------------------
def test_storyboard_safe_zones_and_timeline():
    s = _script().output
    r = _board(s.beats)
    o = r.output
    assert r.status is ResultStatus.COMPLETED and all(o.checks.values())
    assert o.destination_profile == "sandbox.youtube_shorts.v1" and o.third_party_media == ()
    sa = o.safe_area_px
    for sh in o.shots:
        bx = sh.text_box_px
        assert bx["x"] >= sa["x"] and bx["y"] >= sa["y"]
        assert bx["x"] + bx["w"] <= sa["x"] + sa["w"] and bx["y"] + bx["h"] <= sa["y"] + sa["h"]
    assert o.shots[0].start_s == 0 and o.duration_s == s.est_duration_s
    assert len(o.storyboard_sha256) == 64


def test_storyboard_refuses_generic_profile():
    s = _script().output
    generic = {**v.SHORTS_PROFILE, "platform": "any", "aspect": "16:9"}
    with pytest.raises(ValueError):
        v.storyboard(_rt("C022"), v.StoryboardInput(title=TITLE, beats=s.beats, brand_style=(), profile=generic))


# ---- 3. cut manifest -------------------------------------------------------------------------------
def test_cut_manifest_checks_destination():
    s, b, c, *_ = _chain()
    assert all(c.checks.values()) and c.rendered is False and c.status == "MANIFEST_ONLY" and c.synthetic is True
    assert (c.width, c.height, c.aspect) == (1080, 1920, "9:16")
    assert [x.shot_id for x in c.segments] == [x.shot_id for x in b.shots]
    assert c.source_storyboard_sha256 == b.storyboard_sha256 and c.render_id.endswith(c.manifest_sha256[:16])


def test_cut_holds_when_too_long():
    s = _script().output
    b = _board(s.beats).output
    short_profile = {**v.SHORTS_PROFILE, "max_duration_s": 5}
    r = v.shorts_cut(_rt("C051"), v.CutInput(title=TITLE, shots=b.shots, storyboard_sha256=b.storyboard_sha256,
                                             profile=short_profile))
    assert r.status is ResultStatus.HELD and r.output.checks["duration_ok"] is False


# ---- 4. captions -----------------------------------------------------------------------------------
def test_captions_readable_and_timed():
    s, b, c, cap, *_ = _chain()
    assert all(cap.checks.values())
    assert all(len(line) <= 42 for cue in cap.cues for line in cue.lines)
    assert all(cue.chars_per_second <= 17 for cue in cap.cues)
    assert cap.cues[0].start_s == 0 and cap.cues[-1].end_s == b.shots[-1].end_s
    assert cap.srt.startswith("1\n00:00:00,000 --> ") and "Not financial" in cap.srt
    assert cap.captions_sha256 == hashlib.sha256(cap.srt.encode()).hexdigest()
    assert "no speech was synthesized" in cap.audio["voice"]


def test_captions_hold_on_fast_reading():
    s = _script().output
    b = _board(s.beats).output
    squeezed = tuple(sh.model_copy(update={"end_s": round(sh.start_s + 1.0, 1)}) for sh in b.shots)
    r = v.caption_qa(_rt("C031"), v.CaptionInput(beats=s.beats, shots=squeezed, rules=v.CAPTION_RULES))
    assert r.status is ResultStatus.HELD and r.output.checks["reading_rate_ok"] is False
    with pytest.raises(ValueError):  # timing must cover every beat
        v.caption_qa(_rt("C031"), v.CaptionInput(beats=s.beats, shots=b.shots[:-1], rules=v.CAPTION_RULES))


# ---- 5. cover --------------------------------------------------------------------------------------
def test_cover_variants_select_eligible():
    r = v.cover_variants(_rt("C056"), v.CoverInput(title=TITLE, topic=TOPIC, keywords=KEYWORDS, brand_style=(),
                                                   profile=v.SHORTS_PROFILE))
    o = r.output
    assert r.status is ResultStatus.COMPLETED and len(o.variants) == 3
    sel = next(x for x in o.variants if x.variant_id == o.selected_variant_id)
    assert sel.eligible and not sel.clipped and not sel.misleading_signals
    assert sel.score == max(x.score for x in o.variants if x.eligible)
    assert o.image_spec["rendered"] is False and "no image adapter" in o.image_spec["generator"]


def test_cover_rejects_misleading_and_clipped():
    bad = v.cover_variants(_rt("C056"), v.CoverInput(title="t", topic="shocking secret to double your money",
                                                     keywords=("money",), brand_style=(), profile=v.SHORTS_PROFILE))
    assert bad.status is ResultStatus.HELD and bad.output.selected_variant_id is None
    assert all(x.misleading_signals for x in bad.output.variants)
    long_topic = "an extraordinarily comprehensive multi-part introduction to international currency markets"
    clipped = v.cover_variants(_rt("C056"), v.CoverInput(title="t", topic=long_topic, keywords=("currency",),
                                                         brand_style=(), profile=v.SHORTS_PROFILE))
    # Mission 44: the full wordings are still refused as clipped; the first words that fit are offered instead of a hold.
    *full, short = clipped.output.variants
    assert full and all(x.clipped and not x.eligible for x in full)
    assert short.eligible and not short.clipped and clipped.output.selected_variant_id == short.variant_id
    assert long_topic.lower().startswith(short.headline.lower()) and short.headline.split()[-1].lower() not in v.STOPWORDS
    # Words that cannot be shortened to fit: every variant is clipped and nothing is selected.
    solid = "internationalization" * 4
    held = v.cover_variants(_rt("C056"), v.CoverInput(title="t", topic=f"{solid} {solid} {solid} {solid}", brand_style=(),
                                                      keywords=("currency",), profile=v.SHORTS_PROFILE))
    assert all(x.clipped for x in held.output.variants) and held.status is ResultStatus.HELD


# ---- 6. metadata -----------------------------------------------------------------------------------
def test_metadata_candidate_binds_assets():
    s, b, c, cap, cv, m = _chain()
    assert all(m.checks.values())
    assert m.assets == {"storyboard": b.storyboard_sha256, "render_manifest": c.manifest_sha256,
                        "captions": cap.captions_sha256, "cover": cv.cover_sha256}
    for sha in m.assets.values():
        assert sha in m.payload
    assert m.payload_sha256 == hashlib.sha256(m.payload.encode()).hexdigest()
    assert FINANCE_DISCLAIMER in m.payload and "http" not in m.payload
    r = v.youtube_metadata(_rt("C027"), v.MetadataInput(title=TITLE, topic=TOPIC, keywords=KEYWORDS, beats=s.beats,
                                                        financial=True, format_limit_chars=5000, max_rounds=2,
                                                        assets={"storyboard": b.storyboard_sha256}))
    assert r.status is ResultStatus.HELD and r.output.checks["assets_complete"] is False


def test_metadata_hashtags_relevant_only():
    s = _script().output
    r = v.youtube_metadata(_rt("C027"), v.MetadataInput(
        title=TITLE, topic=TOPIC, keywords=KEYWORDS + ("crypto", "giveaway", "viral", "forex", "Forex", "risk"), beats=s.beats, financial=True,
        format_limit_chars=5000, max_rounds=2, assets={k: "a" * 64 for k in v.ASSET_KEYS}))
    tags = r.output.hashtags
    assert 0 < len(tags) <= 3 and len(set(tags)) == len(tags)
    assert not {"#crypto", "#giveaway", "#viral"} & set(tags)
    assert all(t[1:] in TOPIC for t in tags)


# ---- 7. creative QA --------------------------------------------------------------------------------
def _checks(b, c, cap, cv, m):
    return {"storyboard": b.checks, "render": c.checks, "captions": cap.checks, "cover": cv.checks,
            "metadata": m.checks}


def test_creative_qa_holds_for_human():
    s, b, c, cap, cv, m = _chain()
    r = v.creative_final_inspection(_rt("C039"), _qa_input(m, cap, _checks(b, c, cap, cv, m)))
    o = r.output
    assert r.status is ResultStatus.NEEDS_REVIEW and o.decision == "HOLD_FOR_HUMAN_APPROVAL"
    assert o.asset_sha256 == m.payload_sha256 and o.defects == () and all(o.accessibility.values())
    assert o.requires_qualified_human is True
    points = [cl for cl in o.claims if cl["status"] == "BRAND_KNOWLEDGE_ONLY"]
    assert {tuple(cl["support"]) for cl in points} == {("k1",), ("k2",), ("k3",)}
    assert not any(cl["statement"].startswith("#") for cl in o.claims)
    assert not any(sha in cl["statement"] for cl in o.claims for sha in m.assets.values())  # manifest not a claim
    assert any(f["rule"] == "media_not_rendered" for f in o.findings)


def test_creative_qa_blocks_critical_defects():
    s, b, c, cap, cv, m = _chain()
    checks = _checks(b, c, cap, cv, m)
    checks["captions"] = {**checks["captions"], "reading_rate_ok": False}
    r = v.creative_final_inspection(_rt("C039"), _qa_input(m, cap, checks))
    assert r.status is ResultStatus.HELD and r.output.decision == "BLOCKED"
    assert {"component": "captions", "check": "reading_rate_ok", "severity": "CRITICAL"} in r.output.defects
    del checks["cover"]
    r2 = v.creative_final_inspection(_rt("C039"), _qa_input(m, cap, checks))
    assert {"component": "cover", "check": "present", "severity": "CRITICAL"} in r2.output.defects
    # prohibited claim in the narrative blocks too
    bad = m.payload.replace("Leverage increases", "Leverage is guaranteed to double your money and increases")
    import hashlib as h
    r3 = v.creative_final_inspection(_rt("C039"), _qa_input(m, cap, _checks(b, c, cap, cv, m), payload=bad,
                                                            payload_sha256=h.sha256(bad.encode()).hexdigest()))
    assert r3.output.decision == "BLOCKED"


def test_creative_qa_rejects_self_review_and_tamper():
    s, b, c, cap, cv, m = _chain()
    with pytest.raises(PermissionError):
        v.creative_final_inspection(_rt("C039"), _qa_input(m, cap, _checks(b, c, cap, cv, m), reviewer_role="A15"))
    with pytest.raises(ValueError):
        v.creative_final_inspection(_rt("C039"), _qa_input(m, cap, _checks(b, c, cap, cv, m),
                                                           payload=m.payload + " "))


# ---- W09 planning ----------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def reg():
    return CentralRegistry(pinned_snapshot(), IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY)


def _ctx():
    items = (ContextItem(key="channel", status=ContextStatus.AVAILABLE, value={"platform": "youtube"}, source="config",
                         trust=Trust.SYSTEM),)
    return ExecutionContext(context_version="c" * 64, scope=Scope(tenant_id="t", brand_id="b", property_id=None),
                            actor_id="a", items=items, missing=(), policies=())


def _obj():
    return normalize(ObjectiveRequest(objective=f"Create an educational YouTube short explaining {TOPIC}",
                                      brand_id="b", platform="youtube", channel_id="c"))


def test_w09_plan_routes_seven_executable_steps_within_budget(reg):
    plan = Planner(reg).plan(_obj(), _ctx())
    assert plan.workflow_id == "W09" and validate_plan(plan, reg).valid
    assert [(s.role_id, s.capability_id) for s in plan.steps] == [
        ("A15", "C021"), ("A18", "C022"), ("A19", "C051"), ("A21", "C031"), ("A20", "C056"), ("A28", "C027"),
        ("A22", "C039")]
    assert all(s.disposition is StepDisposition.EXECUTE for s in plan.steps)
    lim = plan.limits
    assert sum(s.timeout_s * s.max_attempts for s in plan.steps) <= lim.total_timeout_s == 300
    assert plan.steps[2].routing.selected_because[-1].startswith("exact platform match")  # C051 YouTube
    assert plan.approval.level == "L4_qualified_human"  # forex topic is regulated


def test_w09_budget_too_small_is_held(reg):
    with pytest.raises(PlanningRefused) as e:
        Planner(reg, ExecutionLimits(total_timeout_s=60)).plan(_obj(), _ctx())
    assert e.value.code == "PLAN_BUDGET"


def test_w09_holds_when_a_role_is_disabled():
    r = CentralRegistry(pinned_snapshot(), IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY, disabled_roles=frozenset({"A21"}))
    with pytest.raises(PlanningRefused) as e:
        Planner(r).plan(_obj(), _ctx())
    assert e.value.code == "NO_EXECUTABLE_AGENT" and "A21" in e.value.message
