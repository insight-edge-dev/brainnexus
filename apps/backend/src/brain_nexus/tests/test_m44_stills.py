"""Mission 44 creative correction (beyond RC4): directed thumbnails and feed graphics (``stills``). No provider is called;
the presenter's frame is a drawn test picture."""

from __future__ import annotations

import io
import re

import pytest

from brain_nexus.media.creative import brief as B
from brain_nexus.media.creative import html as H
from brain_nexus.media.creative import produce as P
from brain_nexus.media.creative import render as R
from brain_nexus.media.creative import stills as ST
from brain_nexus.media.creative.brief import CopyOverride
from brain_nexus.media.creative.palette import contrast
from brain_nexus.tests.test_m41_lc_produce import BR, T

FOREX = dict(exact=True, headline="Position sizing: start with the loss you can accept", hook="How much of the account is at risk on one trade?",
             key_message="Position size follows from the loss limit and the distance to the stop-loss level.",
             points=("Loss limit: write down the most this trade may cost.", "Stop-loss level: where the idea is wrong.",
                     "Trade size: what fits both numbers."), takeaway="Decide the loss first, then the size.")
HEALTH = dict(exact=True, headline="Better sleep: what your evening does to your night", hook="Why do you wake up tired after eight hours?",
              key_message="A steady evening routine helps many people fall asleep more easily.",
              points=("Same bedtime: also at the weekend.", "Dim light: an hour before bed.", "No late coffee: caffeine stays for hours."),
              takeaway="Change one habit this week.")
HINDI = dict(exact=True, headline="पोज़िशन साइज़: पहले तय करें कितना नुकसान मंज़ूर है", hook="एक सौदे में कितना जोखिम है?",
             key_message="सौदे का आकार नुकसान की सीमा और स्टॉप-लॉस की दूरी से तय होता है।",
             points=("नुकसान की सीमा: पहले लिख लें।", "स्टॉप-लॉस स्तर: जहाँ सोच गलत साबित हो।", "सौदे का आकार: जो दोनों में बैठे।"),
             takeaway="पहले नुकसान तय करें, फिर आकार।")
COPY = {"forex": (FOREX, "Position sizing for forex beginners", "finance", "en"), "health": (HEALTH, "Better sleep habits", "healthcare", "en"),
        "hindi": (HINDI, "पोज़िशन साइज़ की समझ", "finance", "hi")}


def _brief(fmt: str, key: str, ref: str = "production-run:t1"):
    copy, topic, cat, tongue = COPY[key]
    return B.build_batch(tenant_id=T, brand_id=BR, seed="m44", requests=[B.BriefRequest(
        topic=topic, format_key=fmt, platform="youtube", category=cat, language=tongue,
        copy_override=CopyOverride(script_ref=ref, **copy))]).briefs[0]


def _spec(brief, aspect: str, **kw):
    thumb = brief.format_kind == "thumbnail"
    fr = P.frame_for(brief, aspect, thumbnail=thumb)
    plain, _c, _w = P.page_spec(brief, brief.units[0], aspect, fr, thumbnail=thumb)
    return ST.direct(plain, brief, brief.units[0], **kw), fr


def _frame() -> bytes:
    from PIL import Image, ImageDraw

    im = Image.new("RGB", (1280, 720), "#D8D4CC")
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, 1280, 30), fill="#000")
    d.rectangle((0, 690, 1280, 720), fill="#000")
    d.ellipse((560, 110, 720, 320), fill="#A86B4A")
    d.rectangle((500, 330, 780, 690), fill="#27455F")
    b = io.BytesIO()
    im.save(b, format="PNG")
    return b.getvalue()


# ---- which pieces -----------------------------------------------------------------------------------------------------
def test_only_a_directed_piece_gets_the_new_layouts():
    b = _brief("youtube_thumbnail", "forex")
    s, _ = _spec(b, "16:9")
    assert s.family == ST.FAMILY and ST.of(s).kind == "thumbnail" and 'data-env="markets"' in H.page_html(s)
    old = _brief("youtube_thumbnail", "forex", ref="approved-script-1")
    fr = P.frame_for(old, "16:9", thumbnail=True)
    plain, _c, _w = P.page_spec(old, old.units[0], "16:9", fr, thumbnail=True)
    before = H.page_html(plain)
    same = ST.direct(plain, old, old.units[0], presenter=_frame())
    assert same is plain and ST.of(plain) is None and H.page_html(plain) == before and "still_" not in before
    unit = old.units[0].model_copy(update={"treatment": "diagram"})  # the direction of one unit is enough
    assert ST.wanted(old, unit) and not ST.wanted(old, old.units[0])


def test_a_page_with_figures_that_need_their_disclosure_keeps_its_layout():
    b = _brief("educational_graphic", "forex")
    u = b.units[0]
    assert ST.wanted(b, u)
    assert not ST.wanted(b, u.model_copy(update={"milestones": (("Y1", "10"),)})) and not ST.wanted(b, u.model_copy(update={"figure": "10"}))


# ---- words ------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("sources,topic,line", [
    (("How much of the account is at risk on one trade?", "Decide the loss first, then the size."), "Position sizing", "Decide the loss first"),
    (("Position sizing: start with the loss you can accept",), "Position sizing", "Loss you can accept"),
    (("What does a stop-loss have to do with trade size?", "The loss limit comes before the trade size.",
      "Position sizing links trade size and stop-loss distance to a loss limit set before the trade."), "Position sizing", "Loss limit set before trade"),  # five words, no more
    (("Never risk money without the exit you planned",), "Exit planning", "Exit planning"),  # the end alone would say the opposite
    (("Is it cheaper to rent?", "x"), "Rent or buy", "Is it cheaper to rent?"),
])
def test_the_line_of_a_thumbnail_is_short_and_made_of_approved_words(sources, topic, line):
    assert ST.short_line(*sources, topic=topic) == line


@pytest.mark.parametrize("key", COPY)
def test_a_cover_says_two_to_five_words_from_the_copy(key):
    b = _brief("youtube_thumbnail", key)
    s, _ = _spec(b, "16:9")
    n = sum(w.lower() not in ("a", "an", "the") for w in s.headline.split())
    assert 2 <= n and len(s.headline.split()) <= 5 and s.headline.split()[0].lower() not in ("a", "an", "the"), s.headline
    said = " ".join(ST._bare_line(str(v)) for v in COPY[key][0].values()) + " " + ST._bare_line(COPY[key][1])
    assert ST._bare_line(s.headline) in said and s.highlight and s.highlight in s.headline and not s.source_line


def test_a_cover_never_says_the_torn_off_end_of_a_question_or_an_aside():
    got = ST.short_line("One idea before you begin", "What would a careful person look at first?", "Read it again, slowly and without any hurry.", topic="Size")
    assert got == "One idea before you begin"


def test_a_question_is_asked_only_where_a_sentence_leaves_it_open():
    said = "Trade size and stop-loss distance together determine whether the planned loss fits the limit."
    assert ST.open_question("Position sizing", said) == "Does the planned loss fit?"
    assert ST.open_question("Nobody knows whether the plan never fits.", "The planned loss fits the limit.", "Check whether the plan works.") == "Does the plan work?"
    assert ST.open_question("The loss limit comes before the trade size.") == ""


@pytest.mark.parametrize("key,art", [("forex", "size_fit"), ("hindi", "size_fit"), ("health", "")])
def test_a_cover_about_the_size_of_a_trade_shows_the_size(key, art):
    assert ST.of(_spec(_brief("youtube_thumbnail", key), "16:9")[0]).art == art


def test_the_brand_name_stands_on_every_piece_and_is_never_made_up():
    for fmt, a in (("youtube_thumbnail", "16:9"), ("youtube_thumbnail", "9:16"), ("educational_graphic", "1:1"), ("educational_graphic", "4:5")):
        for name in ("", "Harbour Learning"):
            s, _ = _spec(_brief(fmt, "forex"), a)
            s.brand_name = name
            page = H.page_html(s)
            assert ('data-el="brand"' in page) is bool(name) and (not name or name in page), (fmt, a)


def test_the_illustrative_mark_is_quieter_than_the_notice_of_a_cover():
    b = _brief("youtube_thumbnail", "forex")
    fr = P.frame_for(b, "16:9", thumbnail=True)
    u = b.units[0].model_copy(update={"diagram": "candles_stop"})
    plain, _c, _w = P.page_spec(b, u, "16:9", fr, thumbnail=True)
    s = ST.direct(plain, b, u)
    (px,) = re.findall(r'font-size:([\d.]+)px[^>]*data-mark="illustrative"', H.page_html(s))
    assert 20 <= float(px) <= H.notice_px(s) * H._u(s) * 0.8


def test_the_place_follows_the_category_and_never_falls_back_to_a_market():
    assert [ST.kin(c) for c in ("forex education", "healthcare", "real_estate", "software", "pet grooming", "")] == [
        "markets", "care", "city", "grid", "open", "open"]
    pal = _brief("youtube_thumbnail", "health").visual.palette
    a = ST.environment("healthcare", pal, 1280, 720, True, "s1")
    assert a == ST.environment("healthcare", pal, 1280, 720, True, "s1") != ST.environment("healthcare", pal, 1280, 720, True, "s2")
    assert "<text" not in a and "http" not in a.replace("http://www.w3.org/2000/svg", "")
    for dark in (True, False):
        p = ST.stage_palette(pal, dark)
        assert contrast(p.display, p.background) >= 9 and contrast(p.ink_muted, p.background) >= 4.5 and contrast(p.on_accent, p.accent) >= 4.5


def test_a_presenter_frame_loses_its_bars_and_fills_a_shape():
    cut = ST.cut_presenter(_frame(), face=(560 / 1280, 110 / 720, 160 / 1280, 210 / 720))
    assert cut.art.height < 670 and abs(cut.face[1] * cut.art.height - (110 - (720 - cut.art.height) / 2)) < 8
    x, y, w, h = cut.crop(500, 720, face=0.4, at=(0.55, 0.33))
    assert x <= cut.face[0] and x + w >= cut.face[0] + cut.face[2] and y >= 0 and y + h <= 1.0001


def test_a_cover_shows_one_object_and_a_graphic_gives_its_visual_room():
    b = _brief("youtube_thumbnail", "forex")
    u = b.units[0].model_copy(update={"diagram": "position_size"})
    fr = P.frame_for(b, "16:9", thumbnail=True)
    plain, _c, _w = P.page_spec(b, u, "16:9", fr, thumbnail=True)
    s = ST.direct(plain, b, u, params={"limit": 100, "distance": 20})
    st, page = ST.of(s), H.page_html(s)
    assert (st.art, st.diagram, st.params) == ("size_fit", "", None) and 'data-el="size_fit"' in page  # one object, not a sum in three rows
    assert not re.search(r"<tspan[^>]*>[^<]*\d", page)  # and no figure in it
    g = _brief("educational_graphic", "forex")
    for a in ("1:1", "4:5", "9:16"):
        for c in ST.COMPOSITIONS:
            s, fr = _spec(g, a, composition=c, points=["Put the limit in writing", "Set the stop-loss level", "Size the position"])
            page = H.page_html(s)
            m = re.search(r'data-el="diagram" style="left:[\d.]+px;top:[\d.]+px;width:[\d.]+px;height:([\d.]+)px', page)
            assert m and float(m[1]) >= ST.LEAST * fr[0] - 1 and len(ST.of(s).points) == 3, (a, c)
            assert ST.of(s).composition == c, (a, c, ST.of(s).composition)


# ---- the finished pages ---------------------------------------------------------------------------------------------------
needs_browser = pytest.mark.skipif(not R.available(), reason="Node.js with Playwright/Chromium is needed")


@pytest.fixture(scope="module")
def pages(tmp_path_factory):
    jobs = {f"cover_{k}": ("youtube_thumbnail", k, "16:9", {}) for k in COPY}
    jobs["cover_presenter"] = ("youtube_thumbnail", "forex", "16:9", {"presenter": _frame()})
    jobs["cover_tall"] = ("youtube_thumbnail", "forex", "9:16", {"presenter": _frame()})
    for i, c in enumerate(ST.COMPOSITIONS):
        a, k = (("4:5", "forex"), ("9:16", "hindi"), ("4:5", "health"))[i]
        jobs[f"{c}_square"] = ("educational_graphic", "forex", "1:1", {"composition": c, "dark": i % 2 == 0})
        jobs[f"{c}_{k}"] = ("educational_graphic", k, a, {"composition": c, "dark": i % 2 == 1})
    jobs["photo_presenter"] = ("educational_graphic", "forex", "4:5", {"presenter": _frame()})
    out, meta = [], {}
    for name, (fmt, key, a, kw) in jobs.items():
        b = _brief(fmt, key)
        s, fr = _spec(b, a, points=list(COPY[key][0]["points"]), **kw)
        s.brand_name = "Harbour Learning"
        out.append(R.Page(id=name, html=H.page_html(s), width=fr[0], height=fr[1], shots=P._shots_static()))
        meta[name] = (b, s, fr)
    res = R.render_pages(out, tmp_path_factory.mktemp("stills"))
    return {n: (*meta[n], res[n]) for n in meta}


@needs_browser
def test_words_fit_stay_apart_and_can_be_read(pages):
    for name, (b, s, fr, r) in pages.items():
        layers = {n: r.png(f"layer_{n}") for n in P.LAYERS}
        m = P._metrics_summary(r.metrics, None, s.safe, fr, placed=s.placed, under=P.composite(layers, P.LAYERS[1:-1]))
        assert not (m["collisions"] or m["clipped"] or m["outside_frame"] or m["outside_safe"]), (name, m["collisions"], m["clipped"], m["outside_safe"])
        assert all(t["fit_ok"] and t["fit_scale"] >= 0.8 for t in m["texts"]), (name, [(t["id"], t["fit_scale"]) for t in m["texts"]])
        assert not [c for c in m["contrast"] if c["ratio"] < (3.0 if c["font_px"] * 1080 / min(fr) >= 48 else 4.5)], (name, m["contrast"])
        assert P.layer_consistency(P.composite(layers), r.png("full")) < 8.0, name
        t = {x["id"]: x for x in m["texts"]}
        want = next(d.text for d in b.disclaimers if d.kind in ("finance", "category"))
        assert t["disclaimer"]["text"].strip() == P.lang.shown(s.language, want), name  # in full, never shortened
        fine = min(t[i]["font_px"] * 1080 / min(fr) for i in ("disclaimer", "badge") if i in t)
        assert fine >= (H.FINE_COVER_PX if s.thumb and fr[0] > fr[1] else H.NOTICE_MIN_PX) - 0.1, (name, fine)
        assert t["disclaimer"]["font_px"] * 1080 / fr[0] >= H.NOTICE_MIN_PX - 0.05, (name, t["disclaimer"]["font_px"])


@needs_browser
def test_a_cover_is_a_poster_and_the_words_leave_the_face_free(pages):
    for name in [n for n in pages if n.startswith("cover") and n != "cover_tall"]:
        _b, s, fr, r = pages[name]
        e = next(x for x in r.metrics["elements"] if x["id"] == "headline")
        line = e["font_px"] * (1.16 if s.language == "hi" else 0.95) / fr[1]  # of the words that count; the lead above them is small on purpose
        assert 0.12 <= line <= (0.27 if s.language == "hi" else 0.26) and e["lines"] <= 4, (name, line, e["lines"])
        assert r.metrics["elements"] and next(x for x in r.metrics["elements"] if x["id"] == "disclaimer")["lines"] <= 3
    for name in ("cover_presenter", "cover_tall", "photo_presenter"):
        _b, s, fr, r = pages[name]
        (q,) = [x for x in s.placed if x["el"] == "presenter"]
        assert not [x["id"] for x in r.metrics["elements"] if x.get("ink") and P._overlaps(x["ink"], q["face"], 12)], name
        sheet = next((x["box"] for x in r.metrics["elements"] if x["id"] == "sheet"), None)
        assert sheet is None or not P._overlaps(sheet, q["face"])
        assert q["box"]["x"] + q["box"]["w"] >= fr[0] - 1  # it runs out of the frame
    st = ST.of(pages["cover_tall"][1])
    assert not st.diagram and st.params is None  # no picture across the face, and none in the record


@needs_browser
def test_three_compositions_that_look_different(pages):
    from brain_nexus.media.creative.produce import dhash

    h = [dhash(pages[f"{c}_square"][3].png("full")) for c in ST.COMPOSITIONS]
    assert min(bin(int(a, 16) ^ int(b, 16)).count("1") for i, a in enumerate(h) for b in h[i + 1:]) >= 10, h


# ---- whole sentences as points (M47) --------------------------------------------------------------------------------------
SAID = {"forex": ["A stop-loss order closes a forex position at a pre-set level to limit a loss", "A stop-loss only limits a forex loss when it is left in place",
                  "Leverage increases both potential gains and potential losses in forex trading"],
        "health": ["Go to bed at the same time every evening, also at the weekend", "Turn the bright lights down one hour before you want to sleep",
                   "Coffee in the afternoon can keep you awake for many hours"],
        "hindi": ["सौदा खोलने से पहले लिख लें कि आप कितना नुकसान उठा सकते हैं", "स्टॉप-लॉस वहाँ रखें जहाँ आपकी सोच गलत साबित होती है",
                  "सौदे का आकार इन दोनों संख्याओं से तय होता है"]}


def test_a_headline_that_counts_keeps_all_of_its_points_or_none():
    b = _brief("educational_graphic", "forex")
    for head, least in (("How much of the account is at risk?", 2), ("Three rules for the loss on one trade", 0)):
        s, _ = _spec(b, "1:1", points=SAID["forex"], composition="summit")
        s.headline = head
        H.page_html(s)
        assert len(ST.of(s).points) in (least, 3), (head, ST.of(s).points)


def test_a_graphic_without_a_diagram_shows_no_empty_sheet():
    s, _ = _spec(_brief("educational_graphic", "health"), "1:1", points=SAID["health"], composition="panel")
    assert not ST.of(s).diagram and 'data-el="sheet"' not in H.page_html(s)


@needs_browser
def test_whole_sentences_are_as_easy_to_read_as_short_points(tmp_path):
    """A square gave its points 84 px, however long they were: they shrank to 20 px, were cut off and the piece was held."""
    out, meta = [], {}
    for key in SAID:
        for a in ("1:1", "4:5", "9:16", "16:9"):
            for c in (*ST.COMPOSITIONS, "photo"):
                s, fr = _spec(_brief("educational_graphic", key), a, points=SAID[key], **({"presenter": _frame()} if c == "photo" else {"composition": c}))
                name = f"{key}_{a.replace(':', 'x')}_{c}"
                out.append(R.Page(id=name, html=H.page_html(s), width=fr[0], height=fr[1], shots=[R.Shot(id="full")]))
                meta[name] = (s, fr)
    res, shown = R.render_pages(out, tmp_path), 0
    for name, (s, fr) in meta.items():
        r = res[name]
        m = P._metrics_summary(r.metrics, None, s.safe, fr, placed=s.placed, under=r.png("full"))
        assert not (m["collisions"] or m["clipped"] or m["outside_frame"] or m["outside_safe"]) and all(t["fit_ok"] for t in m["texts"]), (name, m["clipped"])
        points = [t for t in m["texts"] if re.fullmatch(r"point_\d", t["id"])]
        shown += bool(points)
        assert all(t["font_px"] * 1080 / min(fr) >= 29 for t in points), (name, [t["font_px"] for t in points])
        head = next(t for t in m["texts"] if t["id"] == "headline")
        assert head["font_px"] * 1080 / min(fr) >= 48, (name, head["font_px"])  # the headline does not pay for them
    assert shown >= 0.8 * len(meta), shown
