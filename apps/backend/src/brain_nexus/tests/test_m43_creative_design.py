"""Mission 43 Lane B (operator OP-13/OP-16, beyond RC4): pictures that show the idea, layouts that fill the frame, and a
quality review that measures both. Renders with Chromium where it is available; no database, no provider.
"""

from __future__ import annotations

import io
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


# ---- lists, counted headlines and low charts --------------------------------------------------------------------
def test_a_headline_never_announces_more_items_than_it_shows():
    seen = 0
    for topic in ("sip compounding", "inflation", "emergency fund", "expense ratio", "diversification", "goal planning"):
        for fmt, platform in (("motion_graphic", "whatsapp"), ("faceless_short", "youtube"), ("carousel", "whatsapp")):
            for seed in ("a", "b", "c", "gallery"):
                b = _brief(topic, fmt, platform, seed)
                for u in b.units:
                    n = B.promised_items(u.headline)
                    if n is not None and u.role == "checklist":
                        seen += 1
                        assert n == len(u.points), (topic, fmt, seed, u.headline)
                assert b.messaging.hook == b.units[0].headline or B.promised_items(b.messaging.hook) is None or \
                    b.units[0].role != "checklist"
    assert seen >= 10
    assert B.promised_items("Four checks before you start") == 4 and B.promised_items("5 common mistakes to avoid") == 5
    assert B.promised_items("Four in ten families save") is None  # a statement about people, not a list


def test_milestones_keep_an_even_pace():
    b = next(x for x in (_brief("emergency fund", "faceless_short", seed=s) for s in ("gallery", "a", "b", "c", "e"))
             if any(u.milestones for u in x.units))
    labels = [a for u in b.units for a, _v in u.milestones]
    at = [int(x[1:]) for x in labels]
    assert 3 <= len(at) <= 6 and at[0] == 0 and len({b - a for a, b in zip(at, at[1:], strict=False)}) == 1, labels


def test_a_presenter_scene_shows_what_the_two_sides_say():
    b = next(x for x in (_brief("diversification", "presenter_short", seed=s) for s in ("gallery", "a", "b", "c", "e", "f"))
             if any(u.role == "comparison" for u in x.units))
    u = next(u for u in b.units if u.role == "comparison")
    spec, _c, window = P.page_spec(b, u, "9:16", (1080, 1920), video=True)
    html = H.page_html(spec)
    assert window and all(sd.figure or sd.points for sd in u.sides)
    for sd in u.sides:
        assert H.E(sd.figure or sd.points[0]) in html
    assert H.when("Y4") == "Year 4" and H.when("M12") == "Month 12" and H.when("2024") == "2024"


def test_the_parts_of_a_list_come_in_one_by_one_and_stay_long_enough_to_read():
    for n, dur in ((1, 4.0), (3, 10.0), (4, 6.0), (6, 5.0), (3, 2.0)):
        at = P.step_times(n, dur, 0.95)
        assert len(at) == n and at == sorted(at) and len(set(at)) == n and at[0] <= 0.95
        assert at[-1] + 0.35 <= dur * 0.7, "all parts are on screen when the key frame is taken"
    assert P.step_times(0, 5.0, 0.9) == []


@needs_renderer
def test_a_low_chart_keeps_its_labels_apart_and_a_page_is_complete_with_all_its_parts(tmp_path):
    from PIL import Image, ImageChops

    from brain_nexus.media.creative import charts as ch

    pal = derive_palette(None, SCHEMES[0])
    b = next(x for x in (_brief("inflation", "motion_graphic", "whatsapp", s) for s in ("gallery", "a", "b", "c"))
             if any(u.chart for u in x.units))
    calc = b.calculation
    full, low = ch.chart_for(calc, pal, 936, 520, unit_px=1.0), ch.chart_for(calc, pal, 936, 170, unit_px=1.0)
    assert low.svg.count("<line") < full.svg.count("<line") and low.axis_labels == full.axis_labels
    pages, lists = [], {}
    for u in b.units:
        spec, _c, _w = P.page_spec(b, u, "1:1", (1080, 1080), video=True)
        html = H.page_html(spec)
        n = len(set(re.findall(r'data-step="(\d+)"', html)))
        lists[u.unit_id] = n
        shots = [R.Shot(id="all", layers=["surface", "typography", "furniture"], transparent=True)] + [
            R.Shot(id=f"s{k}", layers=["surface", "typography", "furniture"], transparent=True, step=k)
            for k in range(n + 1)]
        pages.append(R.Page(id=u.unit_id, html=html, width=1080, height=1080, shots=shots))
    res = R.render_pages(pages, tmp_path)
    assert max(lists.values()) >= 3
    for uid, n in lists.items():
        assert res[uid].metrics["chart_collisions"] == []
        im = [Image.open(io.BytesIO(res[uid].png(x))).convert("RGBA") for x in ["all", *(f"s{k}" for k in range(n + 1))]]
        joined = im[1]
        for part in im[2:]:
            assert part.getchannel("A").getbbox(), "every part has something to show"
            joined = Image.alpha_composite(joined, part)
        diff = ImageChops.difference(joined.getchannel("A"), im[0].getchannel("A"))
        assert sum(diff.histogram()[64:]) < 200, "nothing is lost between the parts"


@needs_renderer
@pytest.mark.parametrize(("aspect", "n"), [("16:9", 3), ("16:9", 6), ("9:16", 4)])
def test_a_page_with_every_point_of_a_video_stays_readable(tmp_path, aspect, n):
    """D-54: six points of a long video ran out of the wide frame and got too small for a phone."""
    from types import SimpleNamespace

    from brain_nexus.media.creative import direct as D
    from brain_nexus.media.creative import edit as ED
    from brain_nexus.media.creative import qc_media

    said = ("Decide the most you may lose", "Keep the risk in writing", "Look at the distance to the stop", "Take the size from it",
            "Compare it with your last trades", "Close the loop every week")[:n]
    br = _brief("diversification", "longform_education" if aspect == "16:9" else "faceless_short")
    fr = P.frame_for(br, aspect)
    spec, _c, _w = P.page_spec(br, br.units[1], aspect, fr, video=True)
    spec.shot = D.Shot("", "list", lines=said, line_at=tuple(float(k) for k in range(n)))
    spec.area = ED.area_for(br, [spec], fr, spec.safe, SimpleNamespace(y=round(fr[1] * 0.8)))
    res = R.render_pages([R.Page(id="p", html=H.page_html(spec), width=fr[0], height=fr[1], shots=[R.Shot(id="full")])], tmp_path)
    m = P._metrics_summary(res["p"].metrics, None, spec.safe, fr, None)
    assert [b["id"] for b in m["fit_boxes"] if not b["fit_ok"]] == [] == m["clipped"] == m["outside_safe"] == m["collisions"]
    words = [t for t in m["texts"] if t["id"].startswith("item_")]
    assert len(words) == n
    assert min(t["font_px"] for t in words) * qc_media.PHONE_W / min(fr) >= qc_media.PHONE_TEXT_PX




@needs_renderer
@pytest.mark.parametrize("aspect", ["16:9", "9:16"])
def test_a_line_without_a_quiet_place_can_stand_next_to_its_photograph(tmp_path, aspect):
    """D-54: a third page of type in a row looked like one page; the photograph stays and the words stand beside it."""
    from brain_nexus.media.creative import direct as D
    from brain_nexus.media.creative import edit as ED
    from brain_nexus.media.creative import provider_media as PM
    from brain_nexus.media.creative import qc_media
    from brain_nexus.tests import m44_media as M

    br = _brief("diversification", "longform_education" if aspect == "16:9" else "faceless_short")
    fr = P.frame_for(br, aspect)
    pages, specs = [], {}
    for name, beside in (("alone", False), ("beside", True)):
        spec, _c, _w = P.page_spec(br, br.units[1], aspect, fr, video=True)
        spec.image = PM.Artwork.load(M.photo(5, (1536, 1024) if aspect == "16:9" else (1024, 1536), subject="plant"))
        spec.words_off = True  # no quiet place on it
        spec.shot = D.Shot("a", "picture", head="Decide the most you may lose before you open the trade", beside=beside)
        spec.area = ED.area_for(br, [spec], fr, spec.safe, None)
        pages.append(R.Page(id=name, html=H.page_html(spec), width=fr[0], height=fr[1], shots=[R.Shot(id="full")]))
        specs[name] = spec
    res = R.render_pages(pages, tmp_path)
    assert not specs["alone"].placed and len(specs["beside"].placed) == 1
    m = P._metrics_summary(res["beside"].metrics, None, specs["beside"].safe, fr, None)
    assert [b["id"] for b in m["fit_boxes"] if not b["fit_ok"]] == [] == m["clipped"] == m["outside_safe"] == m["collisions"]
    art = specs["beside"].placed[0]["box"]
    for w in (t for t in m["texts"] if t["id"] == "headline"):
        assert w["font_px"] * qc_media.PHONE_W / min(fr) >= qc_media.PHONE_TEXT_PX
    assert 0.35 <= art["w"] * art["h"] / (fr[0] * fr[1]) <= 0.5


# ---- a client's finished script -----------------------------------------------------------------------------------
_OWN = {"script_ref": "run-1", "headline": "Risk per trade", "exact": True,
        "key_message": "Decide the most you accept to lose before the trade.",
        "points": ("Risk per trade: Decide in advance how much of the account a single trade may lose, and write it down "
                   "before you open the position, every time.",
                   "Placing a stop-loss: Place it where the idea is proven wrong.",
                   "Keeping a journal: Write down why each position was opened."),
        "takeaway": "Save this guide for your next session."}


def _own(fmt="carousel", topic="Diversification basics", **kw):
    from brain_nexus.media.creative import brief as B

    return B.build_batch(tenant_id="t", brand_id="b", seed="s", requests=[B.BriefRequest(
        topic=topic, format_key=fmt, platform="whatsapp", aspect="1:1", copy_override=B.CopyOverride(**_OWN),
        **kw)]).briefs[0]


def test_an_exact_script_never_gets_playbook_sentences_even_on_a_playbook_topic():
    b = _own(units=5)
    assert b.calculation is None and {u.role for u in b.units} <= {"cover", "point", "takeaway", "checklist", "framework"}
    said = " ".join(b.all_text().split()).lower()
    for foreign in ("fund", "portfolio", "asset", "myth"):
        assert foreign not in said, foreign
    assert b.units[-1].body == ""  # the closing line already asks to save it


def test_long_points_are_listed_by_title_and_one_picture_says_the_main_point():
    b = _own("social_static")
    u = b.units[0]
    assert _OWN["key_message"] in (u.body, u.headline)
    assert all(len(p) <= 90 for p in u.points) and not u.cells


def test_everyday_trades_have_their_own_pictures():
    from brain_nexus.media.creative.illustration import LABELS, SCENES, match_scene

    want = {"Feed the starter": "starter", "Steam for a crisp crust": "oven", "Bread dough hydration": "bowl",
            "Cooling a loaf": "loaf", "Warming up at home": "mat", "The bodyweight squat": "dumbbell",
            "Progress in home workouts": "dumbbell", "Buying your first home": "home_key"}
    assert {k: match_scene(k) for k in want} == want and set(SCENES) == set(LABELS)
