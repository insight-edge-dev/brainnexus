"""Mission 44 (operator OP-11, beyond RC4): static pages around a real picture (``cards``) and the repair that uses what
is there. Pictures are local test fixtures; no provider is called."""

from __future__ import annotations

import pytest

from brain_nexus.media.creative import asset_plan as A
from brain_nexus.media.creative import html as H
from brain_nexus.media.creative import produce as P
from brain_nexus.media.creative import provider_media as PM
from brain_nexus.media.creative import qc, repair
from brain_nexus.media.creative import render as R
from brain_nexus.tests.m44_copy import HINDI
from brain_nexus.tests.test_m41_lc_produce import BR, T, _ctx
from brain_nexus.tests.test_m44_media_quality import _brief, _own_faults, _pictures, _report

pytestmark = pytest.mark.skipif(not R.available(), reason="Node.js with Playwright/Chromium is needed")
PIECES = {
    "graphic": ("social_static", "Inflation and your savings", "youtube", {}),
    "infographic": ("financial_infographic", "SIP growth over time", "youtube", {}),
    "costs": ("financial_infographic", "Expense ratio and returns", "youtube", {}),
    "concept": ("concept_explainer", "Risk and return", "youtube", {}),
    "whatsapp": ("educational_graphic", "How an emergency fund protects a family", "whatsapp", {}),
    "market": ("market_education", "Diversification basics", "youtube", {}),
    "hindi": ("social_static", "SIP की समझ", "whatsapp", {"language": "hi", "copy_override": HINDI}),
    "carousel": ("carousel", "Diversification basics", "whatsapp", {"units": 5}),
    "cover": ("youtube_thumbnail", "How an emergency fund protects a family", "youtube", {}),
}


@pytest.fixture(scope="module")
def pages(tmp_path_factory):
    """Every page of the pieces above in every format it is made in, measured in the browser."""
    tmp = tmp_path_factory.mktemp("cards")
    out, meta = [], {}
    for name, (fmt, topic, platform, kw) in PIECES.items():
        ctx = _ctx(tmp / name)
        b = _brief(fmt, topic, platform, **kw)
        media = PM.load(ctx, b, _pictures(ctx, b))
        cover = b.format_kind == "thumbnail"
        for u in b.units:
            for a in b.visual.aspects:
                fr = P.frame_for(b, a, thumbnail=cover)
                spec, _c, _w = P.page_spec(b, u, a, fr, thumbnail=cover, media=media,
                                           counter=f"{u.index + 1}/{len(b.units)}" if b.format_kind == "carousel" else "")
                pid = f"{name}_{u.unit_id}_{a.replace(':', 'x')}"
                out.append(R.Page(id=pid, html=H.page_html(spec), width=fr[0], height=fr[1], shots=[R.Shot(id="full")]))
                meta[pid] = (b, u, spec, list(spec.placed))
    res = R.render_pages(out, tmp / "w")
    return {pid: (*meta[pid], res[pid].metrics) for pid in meta}


def test_the_picture_is_a_part_of_the_page_and_never_a_small_box_in_it(pages):
    for pid, (_b, _u, spec, placed, _m) in pages.items():
        (q,) = [p for p in placed if p["el"] == "artwork"]
        b, w, h = q["box"], spec.width, spec.height
        edges = (b["x"] <= 1) + (b["y"] <= 1) + (b["x"] + b["w"] >= w - 1) + (b["y"] + b["h"] >= h - 1)
        assert edges >= 2, (pid, b)  # it runs to the edges of the page
        assert b["w"] * b["h"] >= 0.1 * w * h, (pid, b)
        assert q["subject_seen"] >= 0.75, (pid, q["subject_seen"])


def test_the_words_fit_stay_apart_and_leave_the_subject_free(pages):
    for pid, (_b, _u, spec, placed, m) in pages.items():
        s = P._metrics_summary(m, None, spec.safe, (spec.width, spec.height), placed=placed)
        assert not s["collisions"] and not s["clipped"] and not s["outside_frame"] and not s["outside_safe"], (pid, s["collisions"], s["clipped"], s["outside_safe"])
        assert not [x for x in s["on_subject"] if x["share"] > 0.1], (pid, s["on_subject"])
        assert all(t["fit_ok"] and t["fit_scale"] >= 0.8 for t in s["texts"]), (pid, [(t["id"], t["fit_scale"]) for t in s["texts"] if t["fit_scale"] < 0.8])
        u = min(spec.width, spec.height) / 1080
        fine = [t["font_px"] / u for t in s["texts"] if t["id"] in ("disclaimer", "source", "badge")]
        head = max(t["font_px"] / u for t in s["texts"])
        assert min(fine) >= 24 and head >= 48, (pid, min(fine), head)  # 8 px and 16 px (body text) on a phone


def test_a_carousel_opens_with_a_cover_and_leads_from_page_to_page(pages):
    own = [v for k, v in pages.items() if k.startswith("carousel") and k.endswith("1x1")]
    assert own[0][1].role == "cover" and own[-1][1].role == "takeaway"
    first = {e["id"] for e in own[0][4]["elements"]}
    assert not any(x.startswith("point_") for x in first)  # a promise; the next pages tell it
    lines = [{e["id"]: e["box"] for e in m["elements"] if e.get("box")} for *_x, m in own]
    assert ["next_line" in x for x in lines] == [True] * 4 + [False] and ["from_line" in x for x in lines] == [False] + [True] * 4
    assert len({round(x["next"]["y"]) for x in lines}) == 1  # always at the same place
    assert "cta" in lines[-1] and len({round(x["disclaimer"]["x"]) for x in lines}) == 1


def test_a_page_without_a_picture_of_its_own_is_a_page_of_type(tmp_path):
    ctx = _ctx(tmp_path)
    b = _brief("carousel", "Diversification basics", "whatsapp", units=5)
    media = PM.load(ctx, b, [p for p in _pictures(ctx, b) if p.unit_id == "u01"])
    shown = []
    for u in b.units:
        spec, _c, _w = P.page_spec(b, u, "1:1", (1080, 1080), counter=f"{u.index + 1}/5", media=media)
        H.page_html(spec)
        shown.append(len(spec.placed))
    assert shown == [1, 0, 0, 0, 0]


def test_a_static_picture_is_ordered_for_the_place_it_gets():
    b = _brief("carousel", "Diversification basics", "whatsapp", units=5)
    needs = [n for n in A.plan_assets(b, max_images=9) if n.role == "artwork"]
    assert "the upper half must stay calm" in needs[0].text and needs[0].width == needs[0].height
    band = next(n for n, u in zip(needs, b.units, strict=True) if u.role == "framework")
    assert "in the right third" in band.text and band.width > 2 * band.height


def test_words_on_the_subject_leave_the_picture_and_nothing_is_bought(tmp_path):
    ctx = _ctx(tmp_path)
    b = _brief("carousel", "Diversification basics", "whatsapp", units=4)
    given = _pictures(ctx, b)
    res = P.produce_brief(ctx, b, provider_inputs=given)
    assert not _own_faults(_report(b, res)), _report(b, res).blocking_defects
    pid = f"u{len(b.units):02d}_1x1"
    page = next(p for p in res["pages"] if p["page_id"] == pid)
    box = page["metrics"]["photo"][0]["box"]  # the closing page: words on the picture, which ends above the notice's own zone
    assert box["w"] == 1080 and box["y"] == 0 and 0.75 * 1080 < box["h"] < 1080
    hurt = {**res, "pages": [{**p, "metrics": {**p["metrics"], "on_subject": [{"id": "headline", "share": 0.4}]}} if p is page else p
                             for p in res["pages"]]}
    rep = _report(b, hurt)
    c = next(x for x in rep.checks if x.check_id == f"V-ON-SUBJECT:{pid}")
    assert not c.passed and c.repairable and c.severity == "major"
    rep = rep.model_copy(update={"checks": tuple(x for x in rep.checks if x.passed or x is c)})
    plan = repair.plan(b, hurt, rep, attempt=1, history=[])
    assert plan.strategy == "component" and [a.component for a in plan.actions] == ["layout"]
    assert plan.render["overrides"] == {b.units[-1].unit_id: {"words_off": True}}
    assert repair.asset_requests(b, hurt, rep) == ((), ())  # what is there comes first
    fixed = P.produce_brief(ctx, b, provider_inputs=given, **{k: v for k, v in plan.render.items() if k not in ("aspects", "scale")},
                            aspects=tuple(plan.render["aspects"]), scale=plan.render["scale"])
    after = next(p for p in fixed["pages"] if p["page_id"] == pid)
    pic, head = after["metrics"]["photo"][0]["box"], next(t["box"] for t in after["metrics"]["texts"] if t["id"] == "headline")
    apart = head["x"] >= pic["x"] + pic["w"] or head["x"] + head["w"] <= pic["x"] + 1 or head["y"] >= pic["y"] + pic["h"] - 1
    assert apart and not _own_faults(_report(b, fixed)), (pic, head)
    same = [p["page_id"] for p, q in zip(res["pages"], fixed["pages"], strict=True) if p["layers"] == q["layers"]]
    assert pid not in same and len(same) == len(res["pages"]) - sum(p["unit_id"] == b.units[-1].unit_id for p in res["pages"])
    assert qc.PASS_SCORE == 85.0 and BR and T


def test_a_figure_keeps_its_unit_and_a_hindi_word_its_particle(tmp_path):
    def el(name, text, em):
        return (f'<div data-el="{name}" data-layer="typography" data-text="1" style="width:{em}em;font-size:60px;line-height:80px">'
                f"{text}</div>")
    body = (el("part", "Save for 10", 30).replace("width:30em", "display:inline-block") + el("held", "Save for 10 years", 5.9)
            + el("hi_part", "हर महीने बचत", 30).replace("width:30em", "display:inline-block") + el("hi", "हर महीने बचत में", 5.6)
            + el("whole", "Save for 10 years", 30))
    page = f"<html><body style=\"margin:0;font-family:sans-serif\">{body}<script>{H._SCRIPT}</script></body></html>"
    got = {e["id"]: e for e in R.render_pages([R.Page(id="p", html=page, width=1080, height=1080, shots=[R.Shot(id="full")])],
                                              tmp_path)["p"].metrics["elements"]}
    assert got["held"]["lines"] == got["hi"]["lines"] == 2 and got["whole"]["lines"] == 1
    assert got["held"]["ink"]["w"] < got["part"]["ink"]["w"] - 20  # "Save for / 10 years", not "Save for 10 / years"
    assert got["hi"]["ink"]["w"] < got["hi_part"]["ink"]["w"] - 20
    assert got["held"]["text"] == "Save for 10 years"  # what the checks read is unchanged
