"""Mission 41 Lane C (operator-approved beyond RC4, OP-13): layout geometry that QC alone did not catch or that failed
only at platform size. Pure (no renderer, no database): the generated page geometry and chart SVG are checked.

* a chart's end label never covers the line it labels (a falling series puts it below the end point);
* the typographic poster's ``offset_diagonal`` text column is sized from its copy (a 9:16 video's safe zone left a
  fixed column too short at 1080 x 1920: the headline was clipped);
* a thumbnail's boosted headline gets a head box sized from its copy, and its steps keep their titles only.
"""

from __future__ import annotations

import re

import pytest

from brain_nexus.media.creative import brief as B
from brain_nexus.media.creative import charts as ch
from brain_nexus.media.creative import html as H
from brain_nexus.media.creative import produce as P

T, BR = "tenant-a", "brand-a1"
BOX = re.compile(r'data-(?:fit-box|el)="([a-z_0-9]+)" style="left:([-\d.]+)px;top:([-\d.]+)px;width:([-\d.]+)px;'
                 r'height:([-\d.]+)px')
LONG = "Start with an amount you can keep paying, then give it time."


def _brief(fmt: str, topic_key: str, platform: str) -> B.StructuredCreativeBrief:
    req = B.BriefRequest(topic=topic_key.replace("_", " "), topic_key=topic_key, format_key=fmt, platform=platform)
    return B.build_batch(tenant_id=T, brand_id=BR, requests=[req], seed="layout").briefs[0]


def _boxes(html: str) -> dict[str, tuple[float, float, float, float]]:
    return {m.group(1): tuple(float(x) for x in m.groups()[1:]) for m in BOX.finditer(html)}  # type: ignore[misc]


def _end_label(svg: str) -> tuple[float, float, float]:
    m = re.search(r'<circle cx="([\d.]+)" cy="([\d.]+)"[^>]*/><text x="([\d.]+)" y="([\d.]+)"', svg)
    assert m, "the end label follows its end point marker"
    return float(m.group(2)), float(m.group(3)), float(m.group(4))


def _polylines(svg: str) -> list[list[tuple[float, float]]]:
    out = []
    for d in re.findall(r'<path d="([^"]+)" fill="none"', svg):
        out.append([(float(a), float(b)) for a, b in re.findall(r"[ML]([-\d.]+),([-\d.]+)", d)])
    return out


def test_est_lines_is_a_greedy_word_wrap():
    assert H._est_lines("", 40, 400) == 0
    per7 = 10 * 0.56 * 7  # seven characters per line at 10 px
    assert H._est_lines("aaa bbb", 10, per7) == 1
    assert H._est_lines("aaa bbb ccc", 10, per7) == 2
    assert H._est_lines("averyveryverylongword", 10, per7) == 1  # one word never splits in the estimate


@pytest.mark.parametrize(("topic_key", "falling"), [("inflation", True), ("sip_compounding", False)])
def test_a_chart_end_label_never_covers_the_line_it_labels(topic_key, falling):
    br = _brief("financial_infographic", topic_key, "whatsapp")
    assert br.calculation is not None
    r = ch.chart_for(br.calculation, br.visual.palette, 936, 520, unit_px=1.0)
    assert r.kind == "area_line"
    cy, lx, ly = _end_label(r.svg)
    assert (ly > cy) is falling, "a falling series is labelled below its end point, a rising one above it"
    fs = 30.0
    lw = len(r.end_labels[0]) * fs * 0.6
    assert not ch._crosses(_polylines(r.svg), lx - lw, lx, ly - fs * 0.8, ly + fs * 0.22, 0.0)


def _poster_unit(br: B.StructuredCreativeBrief) -> B.ContentUnit:
    return br.units[-1].model_copy(update={"layout_family": "typographic_poster", "composition": "offset_diagonal",
                                           "headline": LONG, "highlight": "", "kicker": "SIP basics",
                                           "body": "Save this explainer for your next review."})


# Mission 43 replaced the geometry (``layouts``): the guarantees stay, the coordinates follow the new design.
@pytest.mark.parametrize("composition", ["stacked_left", "centered_axis", "offset_diagonal"])
@pytest.mark.parametrize(("aspect", "frame", "video"), [("9:16", (1080, 1920), True), ("4:5", (1080, 1350), False),
                                                        ("1:1", (1080, 1080), False)])
def test_the_poster_text_column_holds_its_copy_and_stays_off_the_picture(aspect, frame, video, composition):
    br = _brief("faceless_short" if video else "market_education", "sip_compounding" if video else "diversification",
                "youtube" if video else "whatsapp")
    unit = _poster_unit(br).model_copy(update={"composition": composition})
    spec, _c, _w = P.page_spec(br, unit, aspect, frame, video=video)
    html = H.page_html(spec)
    z = H._zones(spec)
    _tx, ty, tw, th = _boxes(html)["text"]
    size = float(re.search(r'data-el="headline"[^>]*font-size:([\d.]+)px', html).group(1))  # type: ignore[union-attr]
    assert th >= H._poster_need(spec, tw, size) - 0.5, "the column holds the estimated copy at the size it is set in"
    assert ty >= z["y0"] - 0.5 and ty + th <= H._foot_top(spec, z, z["w"]) + 0.5, "between the safe top and the footer"


def test_a_thumbnail_carries_one_short_line_and_no_supporting_copy():
    br = _brief("faceless_short", "sip_compounding", "youtube")
    lead = br.units[0].model_copy(update={
        "layout_family": "framework_grid", "composition": "steps_horizontal", "highlight": "",
        "headline": "Why does a SIP feel slow in the first few years?",
        "cells": (("Start with what you can sustain", "A smaller amount paid every month beats a larger one."),
                  ("Let compounding run", "Growth earns growth."), ("Step up with your income", "Raise it."),
                  ("Review, do not react", "Check once a year."))})
    br = br.model_copy(update={"units": (lead, *br.units[1:])})
    fr = P.frame_for(br, "9:16", thumbnail=True)
    spec, _c, _w = P.page_spec(br, lead, "9:16", fr, thumbnail=True)
    html = H.page_html(spec)
    assert len(spec.headline) <= P.THUMB_CHARS and spec.headline != lead.headline, "a long question gets a short line"
    assert "cell_1" not in html and "A smaller amount" not in html
    # an ordinary page keeps the full headline and the step captions
    spec2, _c, _w = P.page_spec(br, lead, "9:16", (1080, 1920))
    html2 = H.page_html(spec2)
    assert spec2.headline == lead.headline and 'data-el="cell_1_text"' in html2 and "head" in _boxes(html2)
