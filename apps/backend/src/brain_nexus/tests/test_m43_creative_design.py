"""Mission 43 Lane B (operator OP-13/OP-16, beyond RC4): pictures that show the idea, layouts that fill the frame, and a
quality review that measures both. Renders with Chromium where it is available; no database, no provider.
"""

from __future__ import annotations

import re

import pytest

from brain_nexus.media.creative import brief as B
from brain_nexus.media.creative import html as H
from brain_nexus.media.creative import illustration as ill
from brain_nexus.media.creative import produce as P
from brain_nexus.media.creative import qc
from brain_nexus.media.creative import render as R
from brain_nexus.media.creative.palette import SCHEMES, contrast, derive_palette
from brain_nexus.media.creative.playbook import TOPICS

T, BR = "tenant-a", "brand-a1"
needs_renderer = pytest.mark.skipif(not R.available(), reason="Chromium not available")


def _brief(topic: str, fmt: str, platform: str = "youtube", seed: str = "d", **kw) -> B.StructuredCreativeBrief:
    req = B.BriefRequest(topic=topic, format_key=fmt, platform=platform, **kw)
    return B.build_batch(tenant_id=T, brand_id=BR, requests=[req], seed=seed).briefs[0]


@pytest.mark.parametrize("scene", sorted(ill.SCENES))
def test_a_scene_holds_no_text_and_no_outside_reference(scene):
    for scheme in SCHEMES:
        svg = ill.scene_svg(scene, derive_palette(None, scheme), 600, 400)
        assert "<text" not in svg and "href" not in svg and "<image" not in svg
        assert svg == ill.scene_svg(scene, derive_palette(None, scheme), 600, 400), "deterministic"
        assert svg.count('data-anim="rise"') >= 3, "built from parts a video can bring in one by one"
    assert ill.LABELS[scene]


@pytest.mark.parametrize("scheme", SCHEMES)
def test_the_headline_is_readable_on_the_picture_band(scheme):
    p = derive_palette(None, scheme)
    c = ill.ink_for(p)
    for bg in (c.bg, c.back):
        assert contrast(p.display, bg) >= 4.4 and contrast(p.ink, bg) >= 4.4


def test_the_picture_follows_the_subject():
    lead = {"sip compounding": "growth", "inflation": "shrinking_basket", "emergency fund": "umbrella",
            "expense ratio": "leaky_tank", "diversification": "baskets", "goal planning": "summit"}
    for topic, scene in lead.items():
        scenes = P.unit_scenes(_brief(topic, "faceless_short"))
        assert scenes[0] == scene
        assert all(scenes) and all(a != b for a, b in zip(scenes, scenes[1:], strict=False)), "never twice in a row"
    for text, scene in (("Cloud software for small teams", "circuit"), ("Heart health at work", "heart"),
                        ("Buying your first home", "home_key"), ("How forex rates move", "globe")):
        assert ill.match_scene(text) == scene
    assert ill.match_scene("zzz qqq") is None, "no match is reported, never dressed up as relevant"


def test_parts_get_their_own_picture_or_none():
    assert ill.spots_for(["inflation", "inflation"]) == []
    assert len(set(ill.spots_for(["prices rising", "a yearly review", "your home"]))) == 3


def test_every_topic_has_short_thumbnail_lines_that_pass_compliance():
    from brain_nexus.agents.central_brain.compliance import FINANCE_DISCLAIMER, content_policy

    for t in TOPICS.values():
        assert t.shorts and all(len(s) <= P.THUMB_CHARS for s in t.shorts)
        found = content_policy("\n".join((*t.shorts, FINANCE_DISCLAIMER)), financial=True, max_chars=9999)
        assert not [f for f in found if f.severity in ("BLOCK", "HOLD")]


def test_a_supplied_script_never_gets_an_invented_or_cut_thumbnail_line():
    copy = B.CopyOverride(script_ref="s1", headline="Three habits make a trading journal worth keeping for years",
                          key_message="A journal turns trades into lessons.",
                          points=("Write the reason before the trade.", "Note the exit rule.", "Review every week."),
                          takeaway="Keep it short. Review it weekly.")
    br = _brief("Trading journal habits", "youtube_thumbnail", copy_override=copy)
    line = P.thumb_line(br)
    said = " ".join((copy.headline, copy.key_message, copy.takeaway, br.topic, br.messaging.hook))
    assert line in said and (line == copy.headline or len(line) < len(copy.headline))


def test_bars_have_the_true_proportion_of_their_figures():
    br = _brief("sip compounding", "longform_education")
    u = next(x for x in br.units if x.role == "timeline")
    spec, _c, _w = P.page_spec(br, u, "16:9", (1920, 1080), video=True)
    pts = dict((str(x), v) for x, v in br.calculation.series[0].points)
    top = max(pts.values())
    assert spec.milestone_ratio == [pytest.approx(pts[lab] / top) for lab, _v in u.milestones]
    assert len(re.findall(r'data-layer="chart" data-el="ms\d_bar"', H.page_html(spec))) == len(u.milestones)


@needs_renderer
@pytest.mark.parametrize(("fmt", "platform", "aspect", "mode"), [
    ("carousel", "whatsapp", "1:1", "still"), ("carousel", "whatsapp", "4:5", "still"),
    ("faceless_short", "youtube", "9:16", "video"), ("longform_education", "youtube", "16:9", "video"),
    ("faceless_short", "youtube", "9:16", "thumb"), ("longform_education", "youtube", "16:9", "thumb")])
def test_every_topic_renders_without_clipped_covered_or_missing_content(tmp_path, fmt, platform, aspect, mode):
    pages, meta = [], {}
    for topic in ("sip compounding", "inflation", "emergency fund", "expense ratio", "diversification", "goal planning"):
        br = _brief(topic, fmt, platform)
        for u in br.units[:1] if mode == "thumb" else br.units:
            fr = P.frame_for(br, aspect, thumbnail=mode == "thumb")
            spec, chart, win = P.page_spec(br, u, aspect, fr, thumbnail=mode == "thumb", video=mode == "video",
                                           reserve_bottom_px=170 if mode == "video" else 0)
            pid = f"p{len(pages):02d}"
            pages.append(R.Page(id=pid, html=H.page_html(spec), width=fr[0], height=fr[1], shots=[R.Shot(id="full")]))
            meta[pid] = (topic, u, spec, chart, win, fr)
    res = R.render_pages(pages, tmp_path)
    bad = []
    for pid, (topic, u, spec, chart, win, fr) in meta.items():
        m = P._metrics_summary(res[pid].metrics, chart, spec.safe, fr, win)
        empty = P.empty_share(res[pid].png("full"), fr, spec.safe)
        found = {"fit": [b["id"] for b in m["fit_boxes"] if not b["fit_ok"]], "collisions": m["collisions"],
                 "clipped": m["clipped"], "unsafe": m["outside_safe"], "over_picture": m["picture"]["text_over"],
                 "no_picture": spec.scene is None,
                 "empty": empty if empty > (qc.EMPTY_MAX if mode == "still" else qc.EMPTY_MAX_WIDE) else 0}
        if any(found.values()):
            bad.append((topic, u.role, u.layout_family, u.composition, {k: v for k, v in found.items() if v}))
    assert not bad, bad


def test_empty_share_measures_the_largest_flat_area():
    import io
    import random

    from PIL import Image

    safe = {"top_px": 0, "bottom_px": 0, "left_px": 0, "right_px": 0}
    r = random.Random(1)
    im = Image.new("L", (240, 240), 255)
    for x in range(0, 240, 5):
        for y in range(0, 120, 5):
            im.paste(r.choice((0, 255)), (x, y, x + 5, y + 5))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    assert P.empty_share(buf.getvalue(), (240, 240), safe) == pytest.approx(0.5, abs=0.06)
