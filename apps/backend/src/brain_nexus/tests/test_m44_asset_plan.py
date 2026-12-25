"""Mission 44 (operator OP-11, beyond RC4): what a brief asks real providers for, and Hindi briefs.

Pure unit tests: no provider, no renderer, no database.
"""

from __future__ import annotations

import re

import pytest

from brain_nexus.media.creative import artwork as art
from brain_nexus.media.creative import asset_plan as A
from brain_nexus.media.creative import brief as B
from brain_nexus.media.creative import illustration as ill
from brain_nexus.media.creative import language as lang
from brain_nexus.tests.m44_copy import HINDI


def _brief(fmt="social_static", topic="Inflation and your savings", platform="whatsapp", seed="s", **kw):
    return B.build_batch(tenant_id="t", brand_id="b", seed=seed, requests=[
        B.BriefRequest(topic=topic, format_key=fmt, platform=platform, **kw)]).briefs[0]


PIECES = [("social_static", "whatsapp", {}), ("financial_infographic", "whatsapp", {}), ("carousel", "whatsapp", {"units": 5}),
          ("youtube_thumbnail", "youtube", {}), ("motion_graphic", "whatsapp", {}), ("faceless_short", "youtube", {}),
          ("presenter_short", "youtube", {}), ("hybrid_short", "youtube", {"units": 4}),
          ("longform_education", "youtube", {"units": 7})]


@pytest.mark.parametrize("fmt,platform,kw", PIECES)
@pytest.mark.parametrize("topic", ["Inflation and your savings", "Diversification basics", "Fund costs and expense ratio"])
def test_every_picture_prompt_is_art_direction_without_words_figures_or_people(fmt, platform, kw, topic):
    if fmt == "financial_infographic" and topic.startswith("Divers"):
        topic = "Why a SIP rewards starting early"  # an infographic needs a verified calculation
    b = _brief(fmt, topic, platform, **kw)
    needs = A.plan_assets(b, max_images=12)
    pics = [n for n in needs if n.role == "artwork"]
    assert pics and needs == A.plan_assets(b, max_images=12)  # deterministic: the ids are part of the request key
    assert len({n.need_id for n in needs}) == len(needs)
    for n in pics:
        asked = n.text.replace(A.AVOID, "")
        assert A.AVOID in n.text and not art.screen_prompt(n.text)
        assert not re.search(r"[₹$€£%]", asked) and not re.search(r"\d(?! ?mm| mm)", asked.replace("50 mm", ""))
        assert "Colours:" in asked and "same medium" in asked
        assert "empty, because words will be placed there" in asked or "clear space around it" in asked
        assert min(n.width, n.height) >= 256


def test_every_concept_has_a_concrete_subject():
    assert set(ill.SCENES) <= set(A.SUBJECTS)
    assert not [k for k, v in A.SUBJECTS.items() if art.screen_prompt(v)]
    texts = [n.text.split(".")[0] for n in A.plan_assets(_brief("carousel", units=5), max_images=5)]
    assert len(set(texts)) == 5  # another subject on every slide
    style = {re.search(r"\. (.+?); (.+?);", n.text).group(1) for n in A.plan_assets(_brief("carousel", units=5), max_images=5)}
    assert len(style) == 1  # ... in one medium


def test_a_small_budget_goes_to_the_pictures_that_matter():
    b = _brief("hybrid_short", platform="youtube", units=4)
    lead_first = [n.unit_id for n in A.plan_assets(b, max_images=2) if n.role == "artwork"]
    assert len(lead_first) == 2
    talk = {u.unit_id for u in b.units if u.presenter}
    assert not set(lead_first) & talk  # a talking scene can do without its picture
    one = [n for n in A.plan_assets(b, max_images=1) if n.role == "artwork"]
    assert [(n.need_id, n.unit_id, n.required) for n in one] == [("art:cover", None, True)]
    assert not [n for n in A.plan_assets(b, max_images=0) if n.role == "artwork"]
    with_all = [n for n in A.plan_assets(b, max_images=9) if n.role == "artwork"]
    assert {n.purpose for n in with_all if n.unit_id in talk} <= {"b_roll"}


def test_the_spoken_words_are_exactly_the_captioned_ones():
    b = _brief("hybrid_short", platform="youtube", units=4)
    spoken = {n.unit_id: n for n in A.plan_assets(b, max_images=1) if n.role != "artwork"}
    assert set(spoken) == {u.unit_id for u in b.units}
    for u in b.units:
        n = spoken[u.unit_id]
        assert n.text == B.timed_text(u, True) and n.role == ("presenter" if u.presenter else "narration")
        assert n.language == "en" and n.max_seconds >= 4
    assert not [n for n in A.plan_assets(_brief(), max_images=1) if n.role != "artwork"]  # a post has no voice


def test_a_hindi_brief_needs_hindi_copy_and_asks_for_a_hindi_voice():
    kw = {"topic": "SIP की समझ", "platform": "youtube", "language": "hi"}
    b = _brief("faceless_short", copy_override=HINDI, units=4, **kw)
    assert b.audience.language == "hi" and all(lang.matches(B.timed_text(u, True), "hi") for u in b.units)
    needs = A.plan_assets(b, max_images=4)
    voice = [n for n in needs if n.role == "narration"]
    assert len(voice) == len(b.units) and {n.language for n in voice} == {"hi"}
    assert not any(re.search(r"[ऀ-ॿ]", n.text) for n in needs if n.role == "artwork")  # a model would draw the letters
    with pytest.raises(B.BriefRefused) as e:
        _brief("faceless_short", **kw)
    assert e.value.code == "COPY_REQUIRED"  # nothing is machine-translated
    with pytest.raises(B.BriefRefused) as e:
        _brief("faceless_short", topic="SIP basics", platform="youtube", copy_override=HINDI)
    assert e.value.code == "COPY_LANGUAGE_MISMATCH"
    assert "language" not in B.BriefRequest(topic="SIP basics", format_key="social_static", platform="whatsapp").identity()


@pytest.mark.parametrize("h", [220, 260, 300, 380, 520])
def test_a_chart_never_puts_a_value_beside_the_wrong_line(h):
    from brain_nexus.media.creative import charts

    b = _brief("motion_graphic", "Goal planning for a family", "whatsapp")
    svg = charts.chart_for(b.calculation, b.visual.palette, 936, h, unit_px=1.0).svg
    ends = charts.chart_for(b.calculation, b.visual.palette, 936, h, unit_px=1.0).end_labels
    assert len(ends) == 2 and all(e in svg for e in ends)
    spots = [(float(y), float(c)) for c, y in re.findall(
        r'cy="([\d.]+)"[^>]*/><text x="[\d.]+" y="([\d.]+)"[^>]*>[^<]', svg)]  # (label, end of its line)
    assert len(spots) in (0, 2)  # none: both values stand in the legend, next to the names of their series
    if spots:
        assert (spots[0][0] < spots[1][0]) == (spots[0][1] < spots[1][1])
        for i, (label, own) in enumerate(spots):  # and nearer to its own line's end than to the other one
            assert abs(label - 10 - own) <= abs(label - 10 - spots[1 - i][1])
