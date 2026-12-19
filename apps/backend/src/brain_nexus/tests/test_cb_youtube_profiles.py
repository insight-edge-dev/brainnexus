"""Batch 5 lane C: PROPOSED YouTube visual profiles never satisfy the W06 creative-profile gate; the W06 YouTube
candidate carries the W09/W08 media package specification without inventing hashes (no DB, no network)."""

import pytest

from brain_nexus.agents.central_brain import w06_youtube as yt
from brain_nexus.agents.central_brain.contracts import FailureClass, StepDisposition
from brain_nexus.agents.central_brain.media_contracts import w08_package_spec, w09_package_spec
from brain_nexus.agents.central_brain.skills_longform import CHAPTER_RULES, LONGFORM_PROFILE, THUMBNAIL_PROFILE
from brain_nexus.agents.central_brain.skills_video import CAPTION_RULES, SHORTS_PROFILE
from brain_nexus.agents.central_brain.standard_pipeline import w06_inputs
from brain_nexus.agents.central_brain.youtube_profiles import (
    PENDING_OWNER_FIELDS,
    PROPOSED_YOUTUBE_CREATIVE_PROFILES,
    proposals_view,
)
from brain_nexus.tests.test_cb_skills import FakeRT
from brain_nexus.tests.test_cb_standard_skills import _ctx
from brain_nexus.tests.test_cb_w06_youtube import _obj, _run, reg  # noqa: F401 (fixture)


def test_proposals_are_marked_proposed_and_never_approved():
    assert set(PROPOSED_YOUTUBE_CREATIVE_PROFILES) == {"short_video", "long_video"}
    for fmt, p in PROPOSED_YOUTUBE_CREATIVE_PROFILES.items():
        assert p.status == "PROPOSED" and p.approved_by is None and p.synthetic is True and p.format == fmt
        assert p.pending_owner_fields == PENDING_OWNER_FIELDS
        assert p.profile_id not in {a.profile_id for a in yt.APPROVED_YOUTUBE_CREATIVE_PROFILES.values()}
    assert dict(yt.APPROVED_YOUTUBE_CREATIVE_PROFILES) == {}
    with pytest.raises(TypeError):
        PROPOSED_YOUTUBE_CREATIVE_PROFILES["short_video"] = None  # read-only mapping
    v = proposals_view()
    assert v["approved_count"] == 0 and v["status"] == "PROPOSED" and len(v["items"]) == 2


def test_proposal_values_come_only_from_the_w08_w09_specs():
    s, lf = PROPOSED_YOUTUBE_CREATIVE_PROFILES["short_video"], PROPOSED_YOUTUBE_CREATIVE_PROFILES["long_video"]
    for p, src in ((s, SHORTS_PROFILE), (lf, LONGFORM_PROFILE)):
        for k in ("width", "height", "aspect", "fps", "container", "video_codec", "audio_codec", "max_duration_s",
                  "safe_zone"):
            assert getattr(p, k) == src[k], k
        assert p.caption_rules == CAPTION_RULES
    assert s.aspect == "9:16" and lf.aspect == "16:9"
    assert lf.min_duration_s == LONGFORM_PROFILE["min_duration_s"] and lf.chapter_rules == CHAPTER_RULES
    assert s.min_duration_s is None and s.chapter_rules is None
    assert (lf.thumbnail["width"], lf.thumbnail["height"]) == (THUMBNAIL_PROFILE["width"], THUMBNAIL_PROFILE["height"])
    assert s.media_package_spec_id == w09_package_spec().spec_id
    assert lf.media_package_spec_id == w08_package_spec().spec_id


@pytest.mark.parametrize("fmt", ["short_video", "long_video"])
def test_proposals_cannot_open_the_creative_gate(fmt):
    with pytest.raises(yt.CreativeProfilePending) as e:
        yt.creative_profile_gate(fmt, PROPOSED_YOUTUBE_CREATIVE_PROFILES)  # type: ignore[arg-type]
    assert e.value.approved_present is False and e.value.code == yt.CREATIVE_PROFILE_PENDING
    with pytest.raises(yt.CreativeProfilePending):
        yt.creative_profile_gate(fmt)


@pytest.mark.parametrize("fmt", ["short_video", "long_video"])
def test_w06_youtube_run_still_holds_at_the_creative_profile(reg, fmt):  # noqa: F811
    """Short: steps 1-4 pass and step 5 holds with CREATIVE_PROFILE_PENDING. Long: the (pre-existing) stricter
    fact-check already returns the draft at step 4; either way nothing from step 5 on runs."""
    plan, out, results, failure = _run(reg, _ctx("youtube"), _obj(fmt=fmt))
    if fmt == "short_video":
        assert failure is not None and failure.failure_class is FailureClass.MISSING_CONTEXT
        assert yt.CREATIVE_PROFILE_PENDING in failure.message and failure.step_id == "s5"
    later = [s for s in plan.steps if s.disposition is StepDisposition.EXECUTE and s.workflow_step_index >= 5]
    assert later and not any(s.step_id in out for s in later)  # nothing after the hold ran


@pytest.mark.parametrize("fmt,spec", [("short_video", w09_package_spec), ("long_video", w08_package_spec)])
def test_w06_candidate_inputs_carry_the_media_package_spec_without_hashes(reg, fmt, spec):  # noqa: F811
    plan, out, _, _ = _run(reg, _ctx("youtube"), _obj(fmt=fmt))
    s6 = next(s for s in plan.steps if s.workflow_step_index == 6)
    raw = w06_inputs(plan, s6, _ctx("youtube"), _obj(fmt=fmt), out, reg.sha256)
    assert raw["media_spec"] == spec().model_dump(mode="json")
    assert set(raw["assets"].values()) == {""}  # no hash invented from the spec
    impl = reg.implementation("A28", "C027", "W06")
    hr = impl.handler(FakeRT(impl.tools), impl.input_model.model_validate(raw))
    assert hr.output.checks["assets_complete"] is False
