"""Diagrams that carry a scene (Mission 44 creative correction): drawing, sums, honesty marks and the choice by meaning."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET

import pytest
from brain_nexus.media.creative import diagrams as D
from brain_nexus.media.creative import fonts as F
from brain_nexus.media.creative import html as H
from brain_nexus.media.creative import render as RD
from brain_nexus.media.creative.palette import contrast, derive_palette

BRANDS = {"blue": {"primary": "#17385B", "secondary": "#3E7CB1", "accent": "#D09A3A", "background": "#FFFFFF", "text": "#1F2933"},
          "green": {"primary": "#0F6B4F", "secondary": "#5DA88C", "accent": "#E4572E", "background": "#FFFFFF", "text": "#1F2933"}}
PAL = derive_palette(BRANDS["blue"], "brand_dark")
BOXES = ((960, 430, 1.0), (904, 603, 1.0), (960, 850, 1.0), (1080, 1300, 1.0), (1080, 900, 1.0), (1760, 800, 1.0), (640, 600, 0.667))
TRADING = {k for k, d in D.KINDS.items() if d.categories}
SIDES = [*D.KINDS, *(f"{k}:{side}" for k, side in D.OTHER_SIDE.items())]  # every picture, also the second one of a kind
NS = "{http://www.w3.org/2000/svg}"


def _texts(svg: str) -> list[str]:
    return [t.text or "" for t in ET.fromstring(svg).iter(f"{NS}text")]


def _own(kind: str) -> tuple[str, dict[str, object]]:
    key, _, side = kind.partition(":")
    return key, {"side": side} if side else {}


def _draw(kind: str, w: int = 1080, h: int = 1100, u: float = 1.0, *, dark: bool = True, lang: str = "en", **params: object):
    key, own = _own(kind)
    return D.render(key, PAL, w, h, unit_px=u, dark=dark, params={**own, **params} or None, language=lang)


def test_the_catalogue_names_every_kind_the_scenes_need():
    assert TRADING == {"candles_stop", "stop_distance", "position_size", "risk_budget", "leverage", "risk_plan", "trend_range", "stop_moved"}
    assert set(D.KINDS) - TRADING == {"compare_bars", "steps_flow", "growth_curve", "share_ring", "timeline_path", "checklist_ticks",
                                      "before_after", "funnel_steps"}
    for key, d in D.KINDS.items():
        assert d.key == key and d.label and d.tags and d.keywords and d.shapes and len(key) <= 40


@pytest.mark.parametrize("kind", SIDES)
@pytest.mark.parametrize("lang", ["en", "hi"])
def test_every_kind_is_valid_marked_and_repeatable_in_every_box(kind: str, lang: str):
    key, own = _own(kind)
    for w, h, u in BOXES:
        for brand in BRANDS.values():
            for dark in (True, False):
                pal = derive_palette(brand, "brand_dark" if dark else "brand_light")
                p = {**own, "thumb": w in (640, 904, 960)}
                r = D.render(key, pal, w, h, unit_px=u, dark=dark, params=p, language=lang)
                root = ET.fromstring(r.svg)
                assert root.get("viewBox") == f"0 0 {w} {h}"
                assert "NaN" not in r.svg and "nan" not in r.svg.lower().split() and "<filter" not in r.svg
                assert r.svg == D.render(key, pal, w, h, unit_px=u, dark=dark, params=p, language=lang).svg
                mark = {"en": "Illustrative", "hi": "केवल उदाहरण"}[lang]
                assert (mark in _texts(r.svg)) == D.KINDS[key].invented
                assert r.kind == f"diagram:{key}" and r.end_labels


@pytest.mark.parametrize("kind", SIDES)
def test_words_are_large_and_ids_do_not_clash(kind: str):
    svg = _draw(kind).svg
    sizes = {t.text: float(re.search(r"font-size:([\d.]+)px", t.get("style"))[1]) for t in ET.fromstring(svg).iter(f"{NS}text")
             if t.get("data-mark") is None}
    assert min(sizes.values()) >= 33.9, sizes
    ids = re.findall(r' id="([^"]+)"', svg)
    assert len(ids) == len(set(ids)) and set(re.findall(r"url\(#([^)]+)\)", svg)) <= set(ids)
    assert not set(ids) & set(re.findall(r' id="([^"]+)"', _draw(kind, 1080, 1000).svg))  # two on one page stay apart


@pytest.mark.parametrize("kind", SIDES)
def test_the_build_up_keeps_going_and_ends_complete(kind: str):
    svg = _draw(kind).svg
    spans = [(float(a), float(b)) for a, b in re.findall(r'data-at="(-?[\d.]+)" data-end="(-?[\d.]+)"', svg)]
    spans += [(float(b) - 1 / float(k), float(b)) for b, k in re.findall(r"clamp\(0,\((-?[\d.]+) - var\(--p,1\)\)\*([\d.]+),1\)", svg)]
    spans += [(-float(c) / float(k), (1 - float(c)) / float(k)) for c, k in re.findall(r"clamp\(0,([\d.]+) \+ var\(--p,1\)\*([\d.]+),1\)", svg)]  # one that was under way before the first picture
    spans += [(float(a), float(a) + float(n)) for a, n in re.findall(r"clamp\(0,\(var\(--p,1\) - ([\d.]+)\)/([\d.]+),1\)", svg)]  # one that runs at one speed
    assert max(b for _, b in spans) <= 1.0  # at p = 1 nothing is still under way
    assert any(a < 0 for a, _ in spans), "the first picture is empty"
    done = 0.0  # the longest time in which nothing moves, up to the last tenths
    for a, b in sorted(spans):
        assert a <= done + 0.1, (kind, done, a)
        done = max(done, b)
    assert done >= 0.75


def test_words_have_contrast_on_both_grounds():
    for brand in BRANDS.values():
        for dark in (True, False):
            pal = derive_palette(brand, "brand_dark" if dark else "brand_light")
            s = D._Stage("candles_stop", pal, 1080, 1000, 1.0, dark, {}, "en")
            assert contrast(s.ink, s.base) >= 7 and contrast(s.soft, s.base) >= 4.5 and contrast(s.acc_ink, s.base) >= 4.5
            assert contrast(s.on_acc, s.acc) >= 4.5 and contrast(s.hi, s.base) >= 4.5


def test_a_box_in_which_nothing_can_be_read_is_refused():
    for kind in SIDES:
        for w, h in ((980, 130), (980, 280), (300, 900)):
            with pytest.raises(D.DiagramError):
                _draw(kind, w, h)


def test_the_planned_loss_is_named_only_where_it_has_room():
    assert "Planned" in " ".join(_texts(_draw("candles_stop", 1080, 900).svg))
    low = " ".join(_texts(_draw("candles_stop", 960, 330).svg))
    assert "Entry" in low and "Stop-loss" in low and "Planned" not in low


@pytest.mark.skipif(not RD.available(), reason="needs Node with Playwright/Chromium")
@pytest.mark.parametrize("lang", ["en", "hi"])
def test_no_word_touches_another_or_leaves_its_picture(tmp_path, lang: str):
    fonts, pages = F.resolve(), []
    for w, h, u in BOXES[:3] if lang == "en" else BOXES[:1]:
        for kind in SIDES:
            svg = _draw(kind, w, h, u, lang=lang, thumb=w in (640, 904, 960)).svg
            page = (f"<!DOCTYPE html><html><head><meta charset=utf-8><style>{fonts.css(hindi=lang == 'hi')} *{{margin:0}} .chart svg{{display:block}}"
                    f"</style></head><body><div class=chart data-layer=chart>{svg}</div><script>{H._SCRIPT}</script></body></html>")
            name = f"{kind}_{w}_{h}".replace(":", "_")
            pages.append(RD.Page(name, page, w, h, [RD.Shot(name)]))
    res = RD.render_pages(pages, tmp_path)
    assert {k: v.metrics["chart_collisions"] for k, v in res.items() if v.metrics["chart_collisions"]} == {}
    # and while it builds up: no name lies on another for a moment, no number leaves its block
    assert {k: v.metrics["moving_collisions"] for k, v in res.items() if v.metrics["moving_collisions"]} == {}


@pytest.mark.skipif(not RD.available(), reason="needs Node with Playwright/Chromium")
def test_no_picture_ever_stands_still(tmp_path):
    from io import BytesIO

    from PIL import Image, ImageChops

    steps = [i / 20 for i in range(21)]  # a scene of 8 s: a picture every 0.4 s
    pages = []
    for kind in (k.replace(":", "_") for k in SIDES):
        svg = _draw(next(k for k in SIDES if k.replace(":", "_") == kind), 480, 430, 0.5, thumb=True).svg
        page = (f"<!DOCTYPE html><html><head><meta charset=utf-8><style>*{{margin:0}} body{{background:{PAL.background}}} .chart svg{{display:block}}"
                f"</style></head><body><div class=chart data-layer=chart>{svg}</div><script>{H._SCRIPT}</script></body></html>")
        pages.append(RD.Page(kind, page, 480, 430, [RD.Shot(f"{kind}_{i}", progress=p) for i, p in enumerate(steps)]))
    for kind, res in RD.render_pages(pages, tmp_path).items():
        shots = [Image.open(BytesIO(res.png(f"{kind}_{i}"))).convert("L") for i in range(len(steps))]
        change = [sum(ImageChops.difference(a, b).histogram()[4:]) / (480 * 430) for a, b in zip(shots, shots[1:], strict=False)]
        assert min(change) > 0.004, (kind, [round(c, 4) for c in change])


# ---- sums --------------------------------------------------------------------------------------------------------
def test_position_size_prints_a_sum_that_is_right():
    assert {"20", "4", "5", "units", "money you accept to lose", "loss per unit at the stop"} <= set(_texts(_draw("position_size").svg))
    assert {"300", "50", "6"} <= set(_texts(_draw("position_size", limit=300, distance=50).svg))
    for bad in ({"limit": 100, "distance": 30}, {"limit": 100, "distance": 20, "size": 6}, {"limit": 0}, {"distance": -5}, {"limit": 123}, {"distance": 3}):
        with pytest.raises(D.DiagramError):
            _draw("position_size", **bad)


def test_stop_distance_keeps_the_loss_equal_in_numbers_and_in_area():
    svg = _draw("stop_distance").svg
    assert {"4 × 5 = 20", "10 × 2 = 20", "Same loss limit: 20"} <= set(_texts(svg))
    with pytest.raises(D.DiagramError):
        _draw("stop_distance", tight_distance=10, wide_distance=4)
    with pytest.raises(D.DiagramError):
        _draw("stop_distance", wide_distance=7)


def test_a_moved_stop_loses_more_with_the_same_size():
    t = _texts(_draw("stop_moved").svg)
    assert {"20 planned", "40 in total", "Same trade size: 5 units", "Entry", "First stop", "Moved stop"} <= set(t)
    assert {"300 planned", "450 in total"} <= set(_texts(_draw("stop_moved", size=15, first_distance=20, moved_distance=30).svg))
    for bad in ({"first_distance": 8}, {"moved_distance": 2}, {"size": 7, "moved_distance": 45}):
        with pytest.raises(D.DiagramError):
            _draw("stop_moved", **bad)


def test_leverage_acts_on_the_whole_position():
    t = _texts(_draw("leverage").svg)
    assert {"1,000", "10,000", "× 10", "± 10", "± 100", "= 10% of the deposit"} <= set(t)
    for w, h, p in ((960, 430, {}), (904, 603, {}), (960, 850, {"thumb": True})):  # a low picture: the same move, never the share
        low = _texts(_draw("leverage", w, h, **p).svg)
        assert [x for x in low if "±" in x] in (["Same 1% move: ± 100"], ["± 10", "± 100"]) and not any("of the deposit" in x for x in low), (w, h, low)
    assert {"200", "4,000", "± 40", "= 20% of the deposit"} <= set(_texts(_draw("leverage", deposit=200, times=20, move_percent=1).svg))
    with pytest.raises(D.DiagramError):
        _draw("leverage", times=500)


def test_risk_budget_lights_the_stated_part():
    for n in (1, 2, 5):
        r = _draw("risk_budget", risk_percent=n)
        assert f"Example: {n}%" in _texts(r.svg) and f"{n}%" not in _texts(r.svg)  # never a bare figure that reads as advice
        assert r.svg.count('stroke-opacity="0.5"') == n
    assert "उदाहरण: 2%" in _texts(_draw("risk_budget", lang="hi").svg)
    with pytest.raises(D.DiagramError):
        _draw("risk_budget", risk_percent=60)


def _story(risk: int, times: int, piece: str) -> dict[str, dict[str, object]]:
    return {k: {**D.KINDS[k].defaults, **D.params_for(k, "", piece)} for k in TRADING}


@pytest.mark.parametrize(("risk", "times", "piece"), [(2, 10, ""), (1, 20, "Leverage of 1:20 is large. Risk 1% of the account on a trade."), (5, 10, "Some risk 5% of the account.")])
def test_all_trading_pictures_of_a_piece_tell_one_example(risk: int, times: int, piece: str):
    p = _story(risk, times, piece)
    if not piece:
        assert all(v == D.EXAMPLE[k] for kind in p.values() for k, v in kind.items())
    account = p["risk_budget"]["balance"]
    limit = account * p["risk_budget"]["risk_percent"] / 100
    assert p["risk_budget"]["risk_percent"] == risk and p["leverage"]["times"] == times and p["leverage"]["deposit"] == account == 1000
    assert limit == p["position_size"]["limit"] == p["stop_distance"]["limit"] == p["stop_moved"]["size"] * p["stop_moved"]["first_distance"]
    size = limit / p["position_size"]["distance"]
    assert size == p["stop_moved"]["size"] == limit / p["stop_distance"]["tight_distance"] == 5
    assert p["position_size"]["distance"] == p["stop_moved"]["first_distance"] == p["stop_distance"]["tight_distance"]
    said = {k: " | ".join(_texts(_draw(k, **p[k]).svg)) for k in TRADING}
    n = f"{limit:g}"
    assert f"{n} of 1,000" in said["risk_budget"] and "1,000" in said["leverage"] and f"{1000 * times:,}" in said["leverage"]
    assert f"Same loss limit: {n}" in said["stop_distance"] and f"{n} planned" in said["stop_moved"] and f"{2 * limit:g} in total" in said["stop_moved"]
    assert n in said["position_size"].split(" | ")
    allowed = {1, 2, 3, 5, 10, 100, 1000, 1000 * times, times, risk, limit, 2 * limit, limit / 5, limit / 2, 10 * times}
    if "position" in p["position_size"]:  # the units of the last picture make up the position of the first one
        assert f"5 units × {200 * times:,} = position of {1000 * times:,}" in said["position_size"]
        allowed.add(200 * times)
    for kind, words in said.items():
        assert {float(x.replace(",", "")) for x in re.findall(r"\d[\d,]*(?:\.\d+)?", words)} <= allowed, (kind, words)


@pytest.mark.parametrize("lang", ["en", "hi"])
@pytest.mark.parametrize("kind", SIDES)
def test_no_small_word_in_a_low_picture(kind: str, lang: str):
    for w, h, p in ((960, 430, {"thumb": True}), (904, 603, {"thumb": True}), (904, 603, {})):
        for t in ET.fromstring(_draw(kind, w, h, lang=lang, **p).svg).iter(f"{NS}text"):
            size = float(re.search(r"font-size:([\d.]+)px", t.get("style"))[1])
            assert size >= 33.9 or t.get("data-mark"), (kind, w, h, p, t.text, size)


def test_no_real_looking_figure_and_no_instrument():
    for bad in (1.0847, 1237, 84.63):
        with pytest.raises(D.DiagramError):
            _draw("position_size", limit=bad)
    for k in D.KINDS:
        said = " ".join(_texts(_draw(k).svg))
        assert not re.search(r"USD|EUR|GBP|INR|[$€£₹]|\d+\.\d{3,}|profit|guarante", said, re.I), said


def test_labels_and_words_come_from_the_caller_and_are_escaped():
    t = _texts(_draw("compare_bars", labels=["Home & office", "<Shop>"], values=[20, 60], show_values=True).svg)
    assert {"20", "60"} <= set(t) and "Home & office" in " ".join(t) and "<Shop>" in " ".join(t)
    assert "Before the class" in " ".join(_texts(_draw("before_after", before="Before the class").svg))
    assert "Daily limit" in " ".join(_texts(_draw("position_size", limit_label="Daily limit").svg))
    for kind, bad in (("steps_flow", ["Only one"]), ("funnel_steps", list("abcdef"))):
        with pytest.raises(D.DiagramError):
            _draw(kind, labels=bad)
    with pytest.raises(D.DiagramError):
        _draw("compare_bars", labels=["A", "B"], values=[1])
    with pytest.raises(D.DiagramError):
        _draw("no_such_kind")


# ---- the choice -------------------------------------------------------------------------------------------------
FITS = [
    ("A stop-loss sets an exit in advance, at the level where the reason for taking the trade no longer holds.", "forex", "candles_stop"),
    ("The position size and the distance to the stop-loss both matter when sizing a trade to fit.", "forex", "position_size"),
    ("A wider stop means a smaller trade for the same loss limit.", "Forex trading education", "stop_distance"),
    ("With a small deposit, leverage controls a much larger position, so losses can be larger too.", "forex", "leverage"),
    ("Decide what small part of your account you can afford to lose on one trade.", "forex", "risk_budget"),
    ("Moving the stop farther away while the trade is open raises the risk beyond what was accepted at the start.", "forex", "stop_moved"),
    ("Never widen your stop-loss once the trade is open.", "forex", "stop_moved"),
    ("खुले ट्रेड में स्टॉप-लॉस को दूर खिसकाने से जोखिम बढ़ जाता है।", "forex", "stop_moved"),
    ("Before a trade opens, the loss limit is written down.", "forex", "risk_budget"),
    ("Consider the stop distance and the position size together.", "forex", "position_size"),
    ("Start with the loss limit.", "forex", "risk_budget"),
    ("Before a trade opens, the plan is written down.", "forex", "risk_plan"),
    ("Is the market in a trend, or is it moving sideways?", "forex", "trend_range"),
    ("Traders place a stop-loss before they enter.", "", "candles_stop"),
    ("स्टॉप-लॉस पहले से तय करता है कि ट्रेड से कब बाहर निकलना है।", "forex", "candles_stop"),
    ("लीवरेज छोटी जमा राशि से बड़ी पोज़िशन खोलता है।", "forex", "leverage"),
    ("हर ट्रेड में खाते का सिर्फ़ छोटा हिस्सा जोखिम में रखें।", "forex", "risk_budget"),
    ("मार्केट ट्रेंड में है या साइडवेज़ चल रहा है?", "forex", "trend_range"),
    ("Cooking at home costs 60% less than ordering in.", "food", "compare_bars"),
    ("An LED bulb lasts longer than an old one and uses half as much power.", "home", "compare_bars"),
    ("Renovate your kitchen in four simple steps.", "interiors", "steps_flow"),
    ("First we scan the tooth, then we design the crown, and finally we fit it.", "dental clinic", "steps_flow"),
    ("Small savings add up over twenty years of time.", "personal finance", "growth_curve"),
    ("One third of your plate should be vegetables.", "nutrition", "share_ring"),
    ("Nearly 40% of home energy goes into heating water.", "energy", "share_ring"),
    ("In week one you walk; by week eight you run five kilometres.", "fitness", "timeline_path"),
    ("Here are the milestones from booking to moving in.", "real estate", "timeline_path"),
    ("Before you buy a used car, check these three things.", "automotive", "checklist_ticks"),
    ("Save this packing checklist for your next trip.", "travel", "checklist_ticks"),
    ("See how the living room was transformed: before and after.", "interiors", "before_after"),
    ("Many visitors come to your site, but only a few become customers.", "marketing", "funnel_steps"),
    ("We narrowed it down to three schools.", "education", "funnel_steps"),
]
NOTHING = [
    ("Add the garlic and stir until it smells sweet.", "cooking"),
    ("Fresh bread, warm from the oven, every morning.", "bakery"),
    ("Drink water and sleep well; your skin will thank you.", "health"),
    ("Talk to your doctor about any pain that stays.", "health"),
    ("Welcome to our new studio in the old town.", "yoga"),
    ("Our team is here for you all weekend.", "salon"),
    ("Follow us for more ideas like this.", "forex"),
    ("Your heart rate drops faster than you think.", "fitness"),
    ("Half of the onion goes in first.", "cooking"),
    # like words, another or the opposite message: no picture is better than a wrong one
    ("Move the stop to break-even when the trade goes your way.", "forex"),
    ("Trading without a stop-loss is a mistake.", "forex"),
    ("A stop-loss does not guarantee the price, because of gaps.", "forex"),
    ("A margin call closes the position.", "forex"),
    ("In a downtrend, prices keep making lower lows.", "forex"),
    ("Practise on a demo account without risk.", "forex"),
    ("Before you trade, look at the news calendar.", "forex"),
    ("Your account can grow over time.", "forex"),
    ("Use a funnel to pour the oil into the bottle.", "cooking"),
    ("Clean your oven in eight simple steps.", "home"),
    ("We used to be a small shop, now we have six.", "retail"),
    ("100% of the profit goes to the school.", "charity"),
    ("Hello and welcome back.", ""),
    ("", ""),
]
NEVER_TRADING = [
    ("Stop loss of moisture with a good night cream.", "skin care"),
    ("Exercise can slow the loss of muscle; stop when it hurts.", "health"),
    ("Set a stop on the drill so that every hole has the same depth.", "carpentry"),
    ("Our margin of error is small, and the risk to your account is low.", "banking app"),
    ("Leverage your network to find a first job.", "career"),
    ("Learn a trade at our school and size up your options.", "education"),
    ("The trend this season is linen, in a wide range of colours.", "fashion"),
    ("A small deposit holds your table for the whole evening.", "restaurant"),
    ("Position the lamp at the right distance and size.", ""),
    ("Reduce the risk of heart disease with a daily walk.", "health"),
]


@pytest.mark.parametrize(("text", "category", "kind"), FITS)
def test_pick_shows_what_the_sentence_says(text: str, category: str, kind: str):
    assert D.pick(text, category) == kind, D.ranked(text, category)


@pytest.mark.parametrize(("text", "category"), NOTHING)
def test_pick_stays_silent_when_nothing_fits(text: str, category: str):
    assert D.pick(text, category) == ""


@pytest.mark.parametrize(("text", "category"), NEVER_TRADING)
def test_a_trading_picture_never_reaches_another_subject(text: str, category: str):
    assert D.pick(text, category) not in TRADING


def test_a_trading_sentence_is_not_drawn_for_another_category():
    for text, category, kind in FITS:
        if kind in TRADING:
            for other in ("cooking", "health clinic", "travel"):
                assert D.pick(text, other) not in TRADING


def test_a_used_picture_is_not_shown_again():
    text = "A wider stop-loss distance means a smaller position size for the same loss limit."
    seen: set[str] = set()
    while k := D.pick(text, "forex", frozenset(seen)):
        assert k not in seen
        seen.add(k)
    assert {"stop_distance", "position_size", "candles_stop"} <= seen


def test_the_picture_takes_the_figure_the_voice_says():
    assert D.params_for("share_ring", "Nearly 40% of home energy goes into heating.") == {"part": 40}
    assert D.params_for("share_ring", "Three quarters of the garden is shade.") == {"part": 75}
    assert D.params_for("share_ring", "Two out of five customers come back.") == {"part": 40}
    third = D.params_for("share_ring", "One third of your plate should be vegetables.")
    assert round(third["part"], 2) == 33.33 and not any("%" in t for t in _texts(_draw("share_ring", **third).svg))
    assert D.params_for("risk_budget", "Risk 1% of the account on a trade.") == {"risk_percent": 1}
    assert D.params_for("position_size", "Then the size follows.", "Risk 1% of the account on a trade.") == {"limit": 10, "distance": 2}
    assert D.params_for("leverage", "With leverage of 1:20 the position is far larger.") == {"times": 20}
    assert D.params_for("share_ring", "Most of the garden is shade.") == {"part": 70, "figure": False}
    assert D.params_for("compare_bars", "Cooking at home costs 60% less than ordering in.") == {"values": [40, 100], "labels": ["Cooking at home", "Ordering in"]}
    assert D.params_for("compare_bars", "An LED bulb lasts five times longer than an old one.")["values"] == [100, 20]
    assert D.params_for("compare_bars", "The small van costs 400 a month, the large van costs more than 800 a month.").get("values") in (None, [400, 800])
    assert D.params_for("compare_bars", "An LED bulb uses half as much power as an old one.")["values"] == [50, 100]
    assert D.params_for("steps_flow", "Do it in four easy steps.") == {"labels": ["Step 1", "Step 2", "Step 3", "Step 4"]}
    assert D.params_for("checklist_ticks", "Check these three things.") == {}
    for k in D.KINDS:
        assert D.params_for(k, "Nothing with a figure.") == {}


@pytest.mark.parametrize("text", ["It costs more than you think.", "This takes longer than expected.", "Prices are higher than ever."])
def test_bars_need_two_things_with_a_name(text):
    """Bars called "Option A" and "Option B" say nothing; without two names in the sentence there is no such picture."""
    assert D.sides_of(text) == [] and D.pick(text) != "compare_bars"


@pytest.mark.parametrize("text", ["A second look costs less than a wrong contract.", "Cooking at home costs less than ordering in.", "Small savings add up over time.", "Most of the garden is shade."])
def test_no_chart_is_drawn_for_a_sentence_without_a_figure(text):
    """Bars of invented height are an invented figure, whatever is written under them."""
    assert D.pick(text) not in D.FIGURED
