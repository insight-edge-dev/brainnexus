"""Mission 42 (operator OP-11/OP-13, beyond RC4): what a video says. No unit repeats another one, and shortening a
script to the platform length never removes the fact of a myth or the verified claim behind a figure. Pure unit.
"""

from __future__ import annotations

import pytest

from brain_nexus.media.creative import brief as B
from brain_nexus.media.creative import qc
from brain_nexus.media.creative.playbook import TOPICS

VOICED = ("faceless_short", "presenter_short", "hybrid_short", "longform_education")
COPY = {"script_ref": "s1", "headline": "Read the fee table first", "key_message": "Fees are known before you start.",
        "points": ("Find the yearly cost in the scheme document.", "Compare it with a similar scheme.",
                   "Check the exit rules.", "Write down what you decided."),
        "takeaway": "Know the cost before you begin."}


def _brief(fmt: str, topic: str, seed: str = "s", **kw) -> B.StructuredCreativeBrief:
    req = B.BriefRequest(topic=topic.replace("_", " "), format_key=fmt, platform="youtube", **kw)
    return B.build_batch(tenant_id="tenant-a", brand_id="brand-a1", requests=[req], seed=seed).briefs[0]


def _content(u: B.ContentUnit) -> tuple:
    return (u.body, u.points, u.cells, u.figure, tuple(str(s) for s in u.sides), u.milestones, u.myth, u.fact)


@pytest.mark.parametrize("fmt", VOICED)
@pytest.mark.parametrize("topic", sorted(TOPICS))
def test_no_unit_repeats_another_and_no_meaning_is_cut(fmt, topic):
    for seed in ("a", "b", "c", "d"):
        br = _brief(fmt, topic, seed, topic_key=topic)
        said = [u.narration for u in br.units]
        assert all(said) and len(set(said)) == len(said), said
        assert len({_content(u) for u in br.units}) == len(br.units), [u.role for u in br.units]
        for u in br.units:
            if u.role == "myth_fact":
                assert u.fact in u.narration, u.narration
            if u.role == "figure":
                assert br.calculation is not None and br.calculation.figures[0].claim in u.narration
            if u.role == "comparison" and u.sides[0].figure:
                assert all(s.figure in u.narration for s in u.sides), u.narration


@pytest.mark.parametrize("fmt", (*VOICED, "script_captions"))
def test_every_position_in_a_batch_passes_the_compliance_rules(fmt):
    """The order of the words around a figure depends on the item's place in its batch (hook, angle, lead layout)."""
    reqs = [B.BriefRequest(topic=TOPICS[k].label, topic_key=k, format_key=fmt, platform="youtube")
            for k in sorted(TOPICS)]
    for seed in range(12):  # a refused brief raises COPY_POLICY_BLOCKED
        B.build_batch(tenant_id="tenant-a", brand_id="brand-a1", requests=reqs, seed=f"order-{seed}")


def test_the_timeline_speaks_the_series_points_it_shows():
    u = next(x for x in _brief("longform_education", "sip_compounding", topic_key="sip_compounding").units
             if x.role == "timeline")
    assert u.milestones[-1][1] in u.narration and u.milestones[len(u.milestones) // 2][1] in u.narration
    assert "assumptions shown" in u.narration


def test_a_default_count_shrinks_and_a_requested_count_is_filled_with_new_points_or_refused():
    assert len(_brief("faceless_short", "diversification", topic_key="diversification").units) == 5  # default is 6
    roles = [u.role for u in _brief("faceless_short", "diversification", topic_key="diversification", units=7).units]
    assert len(roles) == 7 and roles.count("point") == 2
    with pytest.raises(B.BriefRefused) as e:
        _brief("longform_education", "diversification", topic_key="diversification", units=20)
    assert e.value.code == "NOT_ENOUGH_CONTENT" and e.value.details["units_available"] < 20


def test_an_approved_script_becomes_points_and_an_overview_without_repeats():
    br = _brief("faceless_short", "an unlisted subject", copy_override=COPY)
    said = [u.narration for u in br.units]
    assert len(set(said)) == len(said) >= 4 and "checklist" not in [u.role for u in br.units]


def test_quality_review_fails_a_script_that_says_the_same_thing_twice():
    br = _brief("faceless_short", "inflation", topic_key="inflation")
    prod = {"video": {"scenes": [], "duration_ms": 40_000, "validation": {"verdict": "PASS"}, "cues": 0}}

    def repeat(b):
        got = qc._checks(b, prod, tenant_id="tenant-a", brand_id="brand-a1", peer_hashes={}, dna_profiles=[],
                         batch_duplicates=set())
        return next(c for c in got if c.check_id == "S-REPEAT")

    assert repeat(br).passed
    twice = br.units[2].model_copy(update={"narration": br.units[1].narration})
    bad = repeat(br.model_copy(update={"units": (*br.units[:2], twice, *br.units[3:])}))
    assert not bad.passed and bad.severity == "major" and not bad.repairable


@pytest.mark.parametrize("stage", ["smoke", "full"])
def test_every_benchmark_brief_fits_its_format_whatever_layout_is_chosen(stage):
    """A refused brief stops the whole batch, so one script that comes out too short would stop a paid stage."""
    from brain_nexus.media.benchmark.definition import definition

    items = [d for d in definition().deliverables if stage in d.stages and d.brief is not None]
    reqs = [B.BriefRequest(**d.brief.model_dump(exclude_none=True)) for d in items]
    for seed in range(20):
        plan = B.build_batch(tenant_id="tenant-a", brand_id="brand-a1", requests=reqs, seed=f"bench-{seed}")
        for d, br in zip(items, plan.briefs, strict=True):
            said = [u.narration for u in br.units if u.narration]
            assert br.format_key not in VOICED or len(set(said)) == len(said), (d.deliverable_id, said)


@pytest.mark.parametrize("deliverable", ["D05", "D08", "D09", "D10", "D11", "D12"])
def test_a_supplied_script_is_shown_uncut_and_each_point_is_told_once(deliverable):
    from brain_nexus.media.benchmark.definition import definition

    d = next(x for x in definition().deliverables if x.deliverable_id == deliverable)
    req = B.BriefRequest(**d.brief.model_dump(exclude_none=True))
    points = req.copy_override.points
    for seed in range(20):
        plan = B.build_batch(tenant_id="tenant-a", brand_id="brand-a1", requests=[req], seed=f"sup-{seed}")
        units = plan.briefs[0].units
        shown = [x for u in units for x in (*u.points, *(a for a, _b in u.cells))]
        shown += [u.headline for u in units if u.role == "point"]
        assert set(shown) == set(points), shown  # every approved sentence, in full
        told = " ".join(u.narration for u in units if u.headline != "Recap" and u.index > 0)
        assert [told.count(x) for x in points] == [1] * len(points), told
        assert [u.headline for u in units].count("Recap") == (1 if deliverable == "D12" else 0)
        assert all(not (u.body and u.body == u.headline) for u in units)
        assert units[0].role not in ("framework", "checklist")  # no opening list that the next units only repeat
        assert req.copy_override.key_message in units[0].narration or units[0].body


@pytest.mark.parametrize(("topic", "label"), [
    ("Forex position sizing in four steps", "Forex position sizing"), ("Fees, step by step", "Fees"),
    ("Forex leverage and loss size", "Forex leverage and loss size"), ("The", "The"), ("x" * 40, "x" * 28)])
def test_the_label_above_a_title_is_never_cut_inside_a_word(topic, label):
    assert B._kicker(topic) == label
