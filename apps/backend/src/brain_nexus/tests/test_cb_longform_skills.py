"""Central Brain W08 (long-form YouTube video, specifications only): chapter script, 16:9 storyboard,
versioned cut manifest with chapter markers, then the W08 variants of the W09 caption / cover / metadata /
creative QA handlers. Pure handler tests (no DB, no network, no rendering) plus W08 planning."""

from types import SimpleNamespace

import pytest

from brain_nexus.agents.central_brain import skills_longform as lf
from brain_nexus.agents.central_brain import skills_video as v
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
from brain_nexus.agents.central_brain.planner import Planner, validate_plan
from brain_nexus.agents.central_brain.registry import CentralRegistry
from brain_nexus.agents.central_brain.skills import IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY
from brain_nexus.core.contracts import Scope
from brain_nexus.prompt_registry.snapshot import pinned_snapshot

TOPIC = "basic risk management in forex trading"
TITLE = "Basic risk management in forex trading: explained"
KEYWORDS = ("basic", "risk", "management", "forex", "trading")
POINTS = (
    lf.ChapterPoint(item_id="k1", title="What risk management means",
                    text="Risk management means deciding in advance how much of your account you are prepared to "
                         "lose on a single trade, and writing that limit down before you open any position at all."),
    lf.ChapterPoint(item_id="k2", title="Stop-loss orders",
                    text="A stop-loss order closes a position at a pre-set level to limit a loss. Place it where "
                         "your trade idea is proven wrong, not at a distance chosen only to feel comfortable."),
    lf.ChapterPoint(item_id="k3", title="Leverage",
                    text="Leverage increases both potential gains and potential losses. A small move against a "
                         "highly leveraged position can remove a large share of the account in a short time."),
    lf.ChapterPoint(item_id="k4", title="Position sizing",
                    text="Position sizing links the distance to your stop-loss with the amount you are willing to "
                         "risk, so every trade risks a similar, planned share of the account balance."),
)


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
    return FakeRT(next(i.tools for i in lf.LONGFORM_IMPLEMENTATIONS if i.capability_id == cap))


def _script(points=POINTS, financial=True, profile=lf.LONGFORM_PROFILE):
    return lf.longform_script(_rt("C058"), lf.LongScriptInput(
        title=TITLE, topic=TOPIC, points=points, financial=financial, platform="youtube", profile=profile,
        chapter_rules=lf.CHAPTER_RULES))


def _board(beats, profile=lf.LONGFORM_PROFILE):
    return lf.longform_storyboard(_rt("C022"), v.StoryboardInput(title=TITLE, beats=beats,
                                                                 brand_style=("calm, plain",), profile=profile))


def _cut(s, b, version=1, chapters=None):
    return lf.longform_cut(_rt("C052"), lf.LongCutInput(
        title=TITLE, shots=b.shots, storyboard_sha256=b.storyboard_sha256,
        chapters=s.chapters if chapters is None else chapters, profile=lf.LONGFORM_PROFILE, version=version))


def _meta(s, assets, chapters=None):
    chs = [{"title": c.title, "start_s": c.start_s} for c in s.chapters] if chapters is None else chapters
    return v.youtube_metadata(_rt("C027"), v.MetadataInput(
        title=s.title, topic=TOPIC, keywords=KEYWORDS, beats=s.beats, financial=True, format_limit_chars=5000,
        max_rounds=2, assets=assets, long_form=True, chapters=tuple(chs)))


def _chain():
    s = _script().output
    b = _board(s.beats).output
    c = _cut(s, b).output
    cap = v.caption_qa(_rt("C031"), v.CaptionInput(beats=s.beats, shots=b.shots, rules=v.CAPTION_RULES)).output
    cv = v.cover_variants(_rt("C056"), v.CoverInput(title=TITLE, topic=TOPIC, keywords=KEYWORDS, brand_style=(),
                                                     profile=lf.THUMBNAIL_PROFILE)).output
    assets = {"storyboard": b.storyboard_sha256, "render_manifest": c.manifest_sha256,
              "captions": cap.captions_sha256, "cover": cv.cover_sha256}
    return s, b, c, cap, cv, _meta(s, assets).output


# ---- 1. A15 C058 script, chapters and timing --------------------------------------------------------
def test_longform_script_chapters_and_timing():
    r = _script()
    o = r.output
    assert r.status is ResultStatus.DRAFT and all(o.checks.values())
    # the template introduction and recap are shorter than a chapter: they fold into the neighbouring
    # point chapter, whose title names both, so every point still appears in the chapter list
    assert [c.title for c in o.chapters] == ["Introduction: What risk management means", "Stop-loss orders",
                                             "Leverage", "Position sizing and recap"]
    assert o.merged_chapters == ("Introduction", "Recap")
    assert o.chapters[0].start_s == 0
    for a, b in zip(o.chapters, o.chapters[1:], strict=False):  # contiguous, no gaps or overlaps
        assert a.end_s == b.start_s
    assert all(c.end_s - c.start_s >= lf.CHAPTER_RULES["min_chapter_s"] for c in o.chapters)
    assert lf.LONGFORM_PROFILE["min_duration_s"] <= o.est_duration_s <= lf.LONGFORM_PROFILE["max_duration_s"]
    assert o.est_duration_s == o.chapters[-1].end_s
    assert [b.support for b in o.beats if b.kind == "point"] == [("k1",), ("k2",), ("k3",), ("k4",)]
    assert o.beats[-1].text == FINANCE_DISCLAIMER  # the disclosure is part of the recap chapter
    assert o.beats[-1].beat_id in o.chapters[-1].beat_ids
    covered = [bid for c in o.chapters for bid in c.beat_ids]
    assert covered == [b.beat_id for b in o.beats]  # every beat in exactly one chapter, in order
    assert o.generation_refs and o.generation_refs[0].startswith("mock:")
    assert not o.dropped_points


def test_longform_script_merges_short_chapters_and_holds_when_thin():
    short = lf.ChapterPoint(item_id="k5", title="One-line reminder", text="Keep a trading journal.")
    r = _script(points=(*POINTS[:3], short, POINTS[3]))
    o = r.output
    assert "One-line reminder" in o.merged_chapters  # merged into a neighbour, never padded
    assert "One-line reminder" not in [c.title for c in o.chapters]
    assert "Leverage and One-line reminder" in [c.title for c in o.chapters]  # named, not hidden
    assert any(("k5",) == b.support for b in o.beats)  # its narration is kept
    assert all(c.end_s - c.start_s >= lf.CHAPTER_RULES["min_chapter_s"] for c in o.chapters)
    assert r.status is ResultStatus.DRAFT
    thin = _script(points=(lf.ChapterPoint(item_id="k1", title="Stops", text="Use a stop-loss order."),))
    assert thin.status is ResultStatus.HELD and thin.output.checks["long_enough"] is False
    assert "W09 Short" in thin.warnings[0] and "nothing is invented" in thin.warnings[0]
    tight = {**lf.LONGFORM_PROFILE, "max_duration_s": 60}  # too long: the last points are dropped
    d = _script(profile=tight).output
    assert d.dropped_points and d.dropped_points[0] == "k4"


# ---- 2. A18 C022 (W08 variant) 16:9 storyboard -------------------------------------------------------
def test_longform_storyboard_uses_16x9_safe_area():
    s = _script().output
    r = _board(s.beats)
    o = r.output
    assert r.status is ResultStatus.COMPLETED and all(o.checks.values())
    assert o.destination_profile == "sandbox.youtube_longform.v1" and o.third_party_media == ()
    sa = o.safe_area_px
    assert sa["w"] > sa["h"]  # landscape safe area
    for sh in o.shots:
        bx = sh.text_box_px
        assert bx["x"] >= sa["x"] and bx["y"] >= sa["y"]
        assert bx["x"] + bx["w"] <= sa["x"] + sa["w"] and bx["y"] + bx["h"] <= sa["y"] + sa["h"]
    assert o.duration_s == s.est_duration_s
    with pytest.raises(ValueError):  # the vertical Shorts profile is refused for long form
        _board(s.beats, profile=v.SHORTS_PROFILE)
    with pytest.raises(ValueError):  # and W09 still refuses the 16:9 profile
        v.storyboard(_rt("C022"), v.StoryboardInput(title=TITLE, beats=s.beats, brand_style=(),
                                                    profile=lf.LONGFORM_PROFILE))


# ---- 3. A19 C052 versioned cut manifest with chapter markers ----------------------------------------
def test_longform_cut_manifest_chapters_and_versions():
    s = _script().output
    b = _board(s.beats).output
    r = _cut(s, b)
    c = r.output
    assert r.status is ResultStatus.COMPLETED and all(c.checks.values())
    assert c.rendered is False and c.status == "MANIFEST_ONLY" and c.synthetic is True
    assert (c.width, c.height, c.aspect) == (1920, 1080, "16:9") and c.version == 1
    assert [m["title"] for m in c.chapter_markers] == [ch.title for ch in s.chapters]
    assert c.chapter_markers[0]["timestamp"] == "0:00"
    assert all(v.CHAPTER_LINE.match(f"{m['timestamp']} {m['title']}") for m in c.chapter_markers)
    v2 = _cut(s, b, version=2).output  # a correction is a new version: a new hash, old approvals no longer match
    assert v2.version == 2 and v2.manifest_sha256 != c.manifest_sha256
    late = (s.chapters[0].model_copy(update={"start_s": c.duration_s + 5}),)
    held = _cut(s, b, chapters=late)
    assert held.status is ResultStatus.HELD and held.output.checks["chapters_inside_timeline"] is False
    assert v.clock(59.9) == "0:59" and v.clock(61) == "1:01" and v.clock(3725) == "1:02:05"


# ---- 4-7. W08 variants of the W09 handlers ---------------------------------------------------------
def test_longform_chain_captions_cover_metadata_and_qa():
    s, b, c, cap, cv, m = _chain()
    assert all(cap.checks.values()) and len(cap.cues) > len(s.beats)  # long beats split into several cues
    assert all(c.end_s - c.start_s >= v.CAPTION_RULES["min_cue_s"] for c in cap.cues)  # no flashed cue
    assert all(cv.checks.values()) and cv.selected_variant_id
    assert all(m.checks.values())
    checks = {"storyboard": b.checks, "render": c.checks, "captions": cap.checks, "cover": cv.checks,
              "metadata": m.checks}
    qa = v.creative_final_inspection(_rt("C039"), v.CreativeQAInput(
        payload=m.payload, payload_sha256=m.payload_sha256, sentences=m.sentences, financial=True, regulated=True,
        format_limit_chars=5000, author_role="A15", reviewer_role="A22", upstream_checks=checks,
        caption_cue_count=len(cap.cues), source_refs={k.item_id: f"seed:{k.item_id}" for k in POINTS}))
    o = qa.output
    assert qa.status is ResultStatus.NEEDS_REVIEW and o.decision == "HOLD_FOR_HUMAN_APPROVAL"  # never automatic
    assert o.defects == () and o.asset_sha256 == m.payload_sha256
    assert not any(v.CHAPTER_LINE.match(cl["statement"]) for cl in o.claims)  # chapter list is not a claim
    assert {tuple(cl["support"]) for cl in o.claims if cl["status"] == "BRAND_KNOWLEDGE_ONLY"} == {
        ("k1",), ("k2",), ("k3",), ("k4",)}
    with pytest.raises(PermissionError):  # the script author cannot review its own video
        v.creative_final_inspection(_rt("C039"), v.CreativeQAInput(
            payload=m.payload, payload_sha256=m.payload_sha256, sentences=m.sentences, financial=True,
            regulated=True, format_limit_chars=5000, author_role="A15", reviewer_role="A15",
            upstream_checks=checks, caption_cue_count=len(cap.cues), source_refs={}))


def test_longform_metadata_lists_chapters():
    s, b, c, cap, cv, m = _chain()
    assert m.description.startswith(f"A learning video on {TOPIC}.")
    lines = m.description.split("Chapters:\n", 1)[1].split("\n\n", 1)[0].splitlines()
    assert lines[0].startswith("0:00 Introduction") and len(lines) == len(s.chapters)
    assert m.checks["chapters_ok"] is True and "http" not in m.payload
    assert FINANCE_DISCLAIMER in m.payload
    two = [{"title": "Introduction", "start_s": 0}, {"title": "Recap", "start_s": 40}]
    held = _meta(s, m.assets, chapters=two)  # fewer than three chapters: no chapter list on the platform
    assert held.status is ResultStatus.HELD and held.output.checks["chapters_ok"] is False
    late = [{"title": "Intro", "start_s": 5}, {"title": "A", "start_s": 20}, {"title": "B", "start_s": 40}]
    assert _meta(s, m.assets, chapters=late).output.checks["chapters_ok"] is False  # must start at 0:00


# ---- W08 planning ----------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def reg():
    return CentralRegistry(pinned_snapshot(), IMPLEMENTATIONS, SANDBOX_EXECUTION_POLICY)


def _ctx():
    items = (ContextItem(key="channel", status=ContextStatus.AVAILABLE, value={"platform": "youtube"}, source="config",
                         trust=Trust.SYSTEM),)
    return ExecutionContext(context_version="c" * 64, scope=Scope(tenant_id="t", brand_id="b", property_id=None),
                            actor_id="a", items=items, missing=(), policies=())


def _obj(fmt):
    return normalize(ObjectiveRequest(objective=f"Create an educational YouTube video explaining {TOPIC}",
                                      brand_id="b", platform="youtube", channel_id="c", format=fmt))


def test_w08_plan_routes_long_video_to_seven_executable_steps(reg):
    plan = Planner(reg).plan(_obj("long_video"), _ctx())
    assert plan.workflow_id == "W08" and validate_plan(plan, reg).valid
    assert [(s.role_id, s.capability_id) for s in plan.steps] == [
        ("A15", "C058"), ("A18", "C022"), ("A19", "C052"), ("A21", "C031"), ("A20", "C056"), ("A28", "C027"),
        ("A22", "C039")]
    assert all(s.disposition is StepDisposition.EXECUTE for s in plan.steps)
    assert sum(s.timeout_s * s.max_attempts for s in plan.steps) <= plan.limits.total_timeout_s
    assert plan.approval.level == "L4_qualified_human"  # forex topic is regulated
    assert Planner(reg).plan(_obj("short_video"), _ctx()).workflow_id == "W09"  # Shorts unchanged
