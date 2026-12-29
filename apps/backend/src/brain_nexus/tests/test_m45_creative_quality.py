"""Mission 45: what the owner of the first real pieces found cheap, as rules a machine can see. Pure unit tests with
invented words: no provider, no renderer, no database."""

from __future__ import annotations

import io
import itertools
import re
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from brain_nexus.media.composer import captions as CAP
from brain_nexus.media.creative import brief as B
from brain_nexus.media.creative import diagrams as DIA
from brain_nexus.media.creative import direct as D
from brain_nexus.media.creative import director as DR
from brain_nexus.media.creative import edit as ED
from brain_nexus.media.creative import head as HD
from brain_nexus.media.creative import html as H
from brain_nexus.media.creative import language as LA
from brain_nexus.media.creative import motion as MO
from brain_nexus.media.creative import objects as OB
from brain_nexus.media.creative import produce as P
from brain_nexus.media.creative import provider_media as PM
from brain_nexus.media.creative import qc_media as QM
from brain_nexus.media.creative import series as SE
from brain_nexus.media.creative import shots as SH
from brain_nexus.media.creative import stills as ST
from brain_nexus.media.creative.palette import derive_palette, luminance
from brain_nexus.tests.test_m44_category_look import SCRIPT, brief, directed

DARK, LIGHT = derive_palette(None, "brand_dark"), derive_palette(None, "brand_light")


def _words(svg: str) -> str:
    return " ".join(x for x in re.findall(r">([^<]+)<", svg) if x.strip())


def _svg(kind: str, dark: bool = True, w: int = 936, h: int = 900, **params) -> str:
    return DIA.render(kind, DARK if dark else LIGHT, w, h, unit_px=1.0, dark=dark, params=params or None, language="en").svg


# ---- what a picture says -----------------------------------------------------------------------------------------
@pytest.mark.parametrize("dark", [True, False])
def test_a_stop_shows_the_last_low_it_rests_on_in_colours_that_never_change(dark):
    svg = _svg("candles_stop", dark)
    assert "Last low" in _words(svg) and DIA.RISING in svg and DIA.FALLING in svg


def test_the_planned_loss_carries_the_amount_of_the_example_only_when_it_is_given():
    assert "Planned loss: 20" in _words(_svg("candles_stop", amount=20))
    assert "Planned loss: 20" not in _words(_svg("candles_stop"))


@pytest.mark.parametrize("dark", [True, False])
def test_a_second_picture_of_a_stop_shows_what_the_order_does_not_the_same_again(dark):
    first, second = _svg("candles_stop", dark), _svg("candles_stop", dark, side="order")
    assert "Last low" in _words(first) and "Trade closed" not in _words(first)
    assert all(w in _words(second) for w in ("Entry", "Stop-loss", "Trade closed", "Without a")) and "Last low" not in _words(second)
    assert "Illustrative" in _words(second)


def test_only_the_second_stop_of_a_piece_turns_to_the_other_side():
    b = directed(brief(units=5), ("presenter", "candles_stop"), ("presenter", "candles_stop"), ("diagram", "position_size"), ("diagram", "position_size"), ("text", ""))
    got = [DR.direction_for(b).of(u.unit_id).params.get("side") for u in b.units]
    assert got == [None, "order", None, None, None]


# ---- one light, one line, one last page ---------------------------------------------------------------------------
def test_both_fields_of_a_piece_lie_on_the_same_side_of_the_light_but_are_not_the_same():
    s = H.PageSpec(unit_id="u", width=1080, height=1920, safe={}, palette=LIGHT, scale=P.TYPE_SCALES["standard"] if "standard" in P.TYPE_SCALES else next(iter(P.TYPE_SCALES.values())),
                   fonts=P.fnt.resolve("b"), family="editorial_split", composition="a")
    for mood, side in (("dark", lambda c: luminance(c) < 0.2), ("light", lambda c: luminance(c) > 0.35)):
        s.mood = mood
        fields = [SH._colours(s, SH._field_no(s, n))[0] for n in (0, 1)]
        assert all(side(c) for c in fields), (mood, fields)
        a, b = ([int(c[i:i + 2], 16) for i in (1, 3, 5)] for c in fields)
        assert max(abs(x - y) for x, y in zip(a, b, strict=True)) > 26  # a viewer, and ``watch``, sees another picture
    s.mood = ""
    assert luminance(SH._colours(s, 0)[0]) < 0.2 < luminance(SH._colours(s, 1)[0])


def test_a_market_or_a_presenter_plays_in_the_dark_and_everything_else_in_the_light_of_its_palette():
    b = brief(fmt="faceless_short")
    light = b.model_copy(update={"visual": b.visual.model_copy(update={"palette": LIGHT})})
    none = PM.ProviderMedia()
    assert ED.mood_of(light, none) == "light"
    assert ED.mood_of(light, none, SimpleNamespace(category_key="forex")) == "dark"
    assert ED.mood_of(light, none, SimpleNamespace(category_key="health")) == "light"
    dark = ED._in_mood(light, "dark")
    assert luminance(dark.visual.palette.background) < 0.2 and dark.units == light.units and ED._in_mood(light, "light") is light


def test_captions_of_an_upright_video_are_one_line_and_short():
    safe = {"top_px": 100, "bottom_px": 380, "left_px": 60, "right_px": 120}
    one, two = CAP.band((1080, 1920), safe, lines=1, most_ms=2200), CAP.band((1080, 1920), safe)
    assert one.h < two.h and one.most_ms == 2200


def test_the_closing_card_is_a_page_of_its_own_with_what_to_do_next():
    u = brief().units[-1]
    got = (D.Shot("a", "wide", start_s=0.0, end_s=3.0, head="The stop is part of the plan"),)
    a, b = ED.with_card(got, u, 5.4, "Save this for later.")
    assert (b.kind, b.start_s, b.end_s) == ("type", 3.0, 5.4) and "Save this" in b.head
    page = replace(b, start_s=1.0, end_s=3.0)
    assert ED.with_card((page,), u, 5.4, "Save this for later.")[-1].end_s == 5.4  # its own last page simply stays


# ---- the presenter ------------------------------------------------------------------------------------------------
def _eyes(monkeypatch, first, later=(4.0,) * 8):
    monkeypatch.setattr("brain_nexus.media.render.engine.probe", lambda _v: SimpleNamespace(width=1080, height=1920))
    monkeypatch.setattr(HD, "small_frames", lambda *_a, start_s=0.0, **_k: list(later if start_s else first))
    monkeypatch.setattr(HD, "_eye_white", lambda f, *_a: f)
    return HD.shut_for(None, (0, 0, 1, 1), HD.Head(0.4, 0.1, 0.2, 0.3, "motion"), None)


def test_a_clip_that_opens_with_shut_eyes_is_noticed_and_one_that_cannot_be_measured_says_so(monkeypatch):
    assert _eyes(monkeypatch, [4.0] * 20) == 0
    late = _eyes(monkeypatch, [0.1] * 10 + [4.0] * 20)
    assert late == round(1000 * 10 / HD.EYES_FPS)
    assert _eyes(monkeypatch, [None] * 20) is None and _eyes(monkeypatch, [4.0] * 20, later=(0.4,) * 8) is None


def test_a_simulated_presenter_never_stands_the_same_way_in_two_scenes_in_a_row():
    for n in range(3, 9):
        b = brief(units=5)
        units = [b.units[0].model_copy(update={"index": i}) for i in range(n)]
        how = [P.presenter_framing(u, n) for u in units]
        assert how[0] == how[-1] == "lead" and all(x != y for x, y in itertools.pairwise(how)), how
    safe = {"top_px": 100, "bottom_px": 380, "left_px": 60, "right_px": 120}
    boxes = [P.presenter_window("9:16", (1080, 1920), safe, k) for k in ("lead", "aside", "card")]
    assert boxes[0]["w"] == 1080 and boxes[1]["w"] < 0.5 * 1080 < boxes[2]["w"] < 1080


@pytest.mark.parametrize("role", ["cover", "point", "figure", "comparison", "timeline", "framework", "checklist", "takeaway"])
def test_a_scene_is_always_cut_into_a_few_shots_whatever_there_is_to_show(role):
    """Without a picture and a presenter the cut looked for a filler of another kind for ever, until the memory was full."""
    u = brief(units=5).units[1].model_copy(update={"role": role, "body": "Save a small amount every month before you spend.", "highlight": "", "figure": "", "cells": (),
                                                   "points": ("Set a goal", "Pay yourself first", "Check it monthly") if role in ("framework", "checklist") else ()})
    for has in itertools.product((False, True), repeat=2):
        for length in (1.5, 6.0, 14.0, 40.0):
            r = D.rhythm_for(False, "")
            got = D._sequence(u, D.Has(picture=has[0], presenter=has[1]), max(1, round(length / r.aim_s)), int(length / r.least_s), (), r)
            assert 1 <= len(got) <= max(1, round(length / r.aim_s)) + 6, (role, has, length)


# ---- the fine print -------------------------------------------------------------------------------------------------
def _page(name: str, badge: str = "AI-generated presenter and voice") -> H.PageSpec:
    return H.PageSpec(unit_id="u", width=1080, height=1920, safe={}, palette=LIGHT, scale=next(iter(P.TYPE_SCALES.values())), fonts=P.fnt.resolve("b"),
                      family="editorial_split", composition="a", brand_name=name, badge=badge,
                      disclaimer="Educational content only. Not financial advice. Trading involves risk of loss.")


def test_the_brand_and_the_notice_stand_in_one_flow_and_a_long_name_gets_a_row_of_its_own():
    short, long = _page("Northlight"), _page("Northlight Foreign Exchange School 24")
    w = 940.0
    assert SH._brand_beside(short, w) and not SH._brand_beside(long, w)
    assert SH.quiet_h(long, w) >= SH.quiet_h(short, w) + SH.BRAND
    a = SH.Area(60, 100, w, 1300, 1400, SH.quiet_h(long, w))
    for s in (short, long):
        out = SH.quiet(s, a, "#FFFFFF")
        assert out.count("\"left:") == 1 and "position:absolute" not in out and "Northlight" in out  # only the block is placed, nothing in it


def test_lines_are_planned_with_the_air_another_text_engine_needs():
    s = _page("Northlight")
    text = "The stop belongs where the trade idea no longer holds."
    real = ST._em(s, text, 780, -0.025) * 80
    assert SH.set_w(s, text, 80, 780, -0.025) == pytest.approx(real * SH.SLACK) and SH.SLACK >= 1.03
    assert SH.set_rows(s, text, 80, real * 1.01, 780, -0.025) == 2 and SH.set_rows(s, text, 80, real * 1.06, 780, -0.025) == 1


# ---- covers and graphics ---------------------------------------------------------------------------------------------
@pytest.mark.parametrize("head,word", [("Does the planned loss fit?", "Planned loss"), ("What is your risk?", "Planned loss"),
                                       ("How big should a trade be?", "Trade size"), ("Size before risk", "Trade size")])
def test_the_block_of_a_cover_is_what_its_headline_asks_about(head, word):
    assert ST.block_word(head) == word and ST.answers(head, word)
    assert not ST.answers(head, "Trade size" if word == "Planned loss" else "Planned loss")


def test_a_question_never_stands_below_the_picture_that_answers_it():
    assert "summit" not in ST.compositions("What does one trade risk?") and "summit" in ST.compositions("What one trade risks")
    assert ST._tag_line("Risk per trade for forex") == "Risk per trade" and ST._tag_line("Risk per trade") == "Risk per trade"


# ---- the checks see each fault ----------------------------------------------------------------------------------------
def _checked(**shots) -> dict[str, tuple[bool, str]]:
    """The checks of a finished video whose two shots carry these measurements."""
    b = directed(brief(units=5), ("diagram", "candles_stop"), ("diagram", "candles_stop"), ("diagram", "candles_stop"), ("diagram", "candles_stop"), ("text", ""))
    two = [{"key": k, "kind": "type" if k == "b" else "diagram", "drawn": True, "start_ms": i * 3000, "end_ms": 3000 + i * 3000, "luma": 0.2, "stands_ms": 900,
            **{n: v[i] for n, v in shots.items()}} for i, k in enumerate("ab")]
    vid = {"scenes": [{"unit_id": b.units[0].unit_id, "scene_id": "s01", "shots": two}]}
    out: dict[str, tuple[bool, str]] = {}
    QM.piece_checks(lambda cid, _d, ok, sev, _c, detail, **_k: out.__setitem__(cid, (ok, sev)), b, {"video": vid, "provider_inputs": [{"role": "narration"}]},
                    allowed=set(), percents=set())
    return out


def test_every_new_check_passes_a_sound_piece_and_names_a_broken_one():
    names = ("V-MOOD", "V-STANDS", "S-CLOSING")
    good = _checked()
    assert all(good[n][0] for n in names)
    assert not _checked(luma=(0.15, 0.9))["V-MOOD"][0]
    assert not _checked(stands_ms=(2600, 900))["V-STANDS"][0] and _checked(stands_ms=(900, 2600))["V-STANDS"][0]  # the closing card is there to be read
    assert not _checked(end_ms=(3000, 4000))["S-CLOSING"][0]
    assert "P-EYES" not in good
    assert _checked(eyes_shut_ms=(0, None))["P-EYES"][0] and _checked(eyes_shut_ms=(600, None), eyes_covered=(True, None))["P-EYES"][0]
    assert _checked(eyes_shut_ms=(1500, None), eyes_covered=(False, None))["P-EYES"] == (False, "blocker")


# ---- a carousel is one series -------------------------------------------------------------------------------------------
def _set(topic="Placing a stop-loss for forex beginners"):
    return B.build_batch(tenant_id="t", brand_id="b", seed="s", requests=[B.BriefRequest(topic=topic, format_key="carousel", platform="whatsapp", units=5, copy_override=SCRIPT)]).briefs[0]


def _slides(topic="Placing a stop-loss for forex beginners", **kw) -> tuple[list[H.PageSpec], list[str]]:
    b = _set(topic=topic, **kw)
    way = DR.direction_for(b)
    media = PM.ProviderMedia()
    media.drawn, media.brand_name = True, "Sample School"
    specs = []
    for u in b.units:
        s, _c, _w = P.page_spec(b, u, "1:1", P.frame_for(b, "1:1"), media=media, counter=f"{u.index + 1}/{len(b.units)}")
        scene = way.of(u.unit_id)
        assert ST.wanted(b, u)
        specs.append(ST.direct(s, b, u, category=way.category_key, params=scene.params or None, diagram=scene.diagram))
    return specs, [H.page_html(s) for s in specs]


def test_a_directed_carousel_is_one_series_with_a_cover_one_idea_a_slide_and_an_action():
    specs, pages = _slides()
    kinds = [s.still.composition for s in specs]
    assert kinds[0] == "cover" and kinds[-1] == "action" and set(kinds[1:-1]) <= {"number", "diagram"} and "diagram" in kinds
    titles = [s.headline.rstrip(".") for s in specs[1:-1]]
    for i, (s, html) in enumerate(zip(specs, pages, strict=True)):
        assert html.count('data-el="part_') == len(specs) and html.count('data-el="artwork"') == 1
        assert f"left:{-i * 1080}px" in html.replace(".0px", "px")  # its own part of the one place behind the set
        assert 'data-el="next"' in html and s.disclaimer.split(".")[0] in html
        assert s.body[:1] == s.body[:1].upper()
    assert all(t in pages[0] and t in pages[-1] for t in titles) and specs[-1].still.cta in pages[-1]
    assert len({s.still.seed for s in specs}) == 1


def test_a_set_with_photographs_or_with_figures_keeps_the_pages_made_for_them():
    b = _set()
    u = b.units[1]
    assert SE.suits(b)
    two = b.model_copy(update={"units": (b.units[0], u.model_copy(update={"myth": "More size, more gain.", "fact": "More size, more loss."}), *b.units[2:])})
    assert not SE.suits(two) and not ST.wanted(two, u)
    s = _page("Sample")
    s.image = object()
    assert SE.direct(s, b, u, category="forex") is s and ST.of(s) is None


@pytest.mark.parametrize("category,place", [("insurance", "shelter"), ("food", "table"), ("fitness", "lanes"), ("education", "shelves"), ("travel", "hills"),
                                            ("retail", "goods"), ("healthcare", "care"), ("real_estate", "city"), ("technology", "grid"), ("forex", "markets")])
def test_every_category_has_a_place_of_its_own_and_only_a_market_shows_a_market(category, place):
    assert ST.kin(category) == place
    drawn = {ST.environment(k, DARK, 400, 400, True, "s").split('data-env="')[1].split('"')[0] for k in (category, "forex")}
    assert drawn == {place, "markets"}


def test_a_silent_draft_of_a_script_is_cut_like_the_finished_piece_but_never_one_with_half_a_voice():
    b = brief(fmt="faceless_short")
    none = PM.ProviderMedia()
    assert P.is_directed(b, none)
    face = b.model_copy(update={"units": (b.units[0].model_copy(update={"presenter": True}), *b.units[1:])})
    assert not P.is_directed(face, none)  # its presenter is still missing
    half = SimpleNamespace(of=lambda role: {b.units[0].unit_id: 1} if role == "narration" else {})
    assert not P.is_directed(b, half)


# ---- a film that has only its words ---------------------------------------------------------------------------------
LONG = ("this fixture sentence is long enough to need several pages and it goes on for quite a while, as such sentences do, "
        "until the viewer has read all of it")


def _silent(units: int = 5, body: str = "write down what has to be decided") -> list[list[D.Shot]]:
    b = brief(units=units)
    out = []
    for u in b.units:
        role = "cover" if u.index == 0 else "takeaway" if u.index == len(b.units) - 1 else "point"
        u = u.model_copy(update={"role": role, "body": body, "highlight": "", "figure": "", "cells": (), "points": (), "sides": (), "milestones": (), "myth": "", "fact": ""})
        length = max(3.4, len(f"{u.headline} {u.body}".split()) / 2.6)
        out.append(list(D.direct(u, length, D.estimated(f"{u.headline}. {u.body}.", length), D.Has())))
    return out


@pytest.mark.parametrize("body", ["write down what has to be decided", LONG])
def test_a_film_with_only_words_never_shows_an_empty_page_or_one_layout_three_times(body):
    names, run = [], 0
    for scene in _silent(body=body):
        assert all(s.head for s in scene), [(s.key, s.kind, s.head) for s in scene]
        names += ["note" if s.n and s.label else "type_low" if s.look else "type" if s.kind == "type" else s.kind for s in scene]
    for a, b in zip(["", *names], names, strict=False):
        run = run + 1 if a == b else 1
        assert run <= 2, names
    assert {"item", "note"} <= set(names)


def test_words_that_only_run_along_are_never_the_closing_card():
    last = _silent(body=LONG)[-1]
    u = brief(units=5).units[-1]
    got = ED.with_card(tuple(last), u, last[-1].end_s + 2.2, "Save this for later.")
    assert last[-1].running and len(got) == len(last) + 1 and got[-1].head == "Save this for later." and not got[-1].running


def test_an_empty_page_is_a_fault_the_check_can_see():
    assert _checked(says=(True, False))["V-EMPTY-PAGE"] == (False, "blocker") and _checked(says=(True, True))["V-EMPTY-PAGE"][0]


@pytest.mark.parametrize("line", ["Why does sleep not come on command?", "Short sessions with breaks are remembered longer.", "Communication mmmmmmmmmmmmmm wins"])
def test_the_largest_size_of_a_line_never_breaks_its_longest_word(line):
    s = _page("Northlight")
    px = SH._largest(s, line, 880.0, 1100.0, most=190, least=40, lines=7, tight=0.98)
    assert max(SH.set_w(s, w, px, 780, -0.025) for w in line.split()) <= 880.0


def test_the_closer_view_of_a_light_piece_is_a_clear_tint_and_no_grey():
    from brain_nexus.media.creative.palette import hls

    s = _page("Northlight")
    s.mood = "light"
    near = SH._colours(s, 3)[0]
    assert luminance(near) > 0.5 and (hls(near)[2] >= 0.4 or hls(s.palette.primary)[2] <= 0.08)


def test_a_list_drawn_on_the_opening_carries_the_names_of_the_points():
    b = brief(units=5)
    units = [u.model_copy(update={"role": "point", "headline": h, "points": ()}) if 0 < u.index < 4 else u.model_copy(update={"points": ()})
             for u, h in zip(b.units, ("", "Visit by day", "Test everything", "Read the contract", ""), strict=True)]
    assert DR._names(units[0], tuple(units)) == ["Visit by day", "Test everything", "Read the contract"] and DR._names(units[2], tuple(units)) == []
    units[1] = units[1].model_copy(update={"headline": "A name that is far too long to be read at a glance"})
    assert DR._names(units[0], tuple(units)) == []


# ---- the thing a scene speaks of ------------------------------------------------------------------------------------
FLAT = [("What do people forget when they view a flat?", ""), ("Visit by day", "Daylight shows damp walls."), ("Test everything", "Open the taps, the windows and every door."),
        ("Read the contract", "Ask who pays for repairs before you sign."), ("Take the list with you", "")]


def test_every_scene_shows_the_thing_it_speaks_of():
    assert OB.for_piece(FLAT, "Checklist before renting a flat", "city") == ["checklist", "window", "tap", "contract", "checklist"]
    copies = OB.for_piece([("When did you last open a file from your backup?", ""), ("Keep a second copy", "Store it away."), ("Automate it", "What needs memory is forgotten.")], "Backups", "grid")
    assert copies[1:] == ["drives", "gears"] and copies[0] not in copies[1:]


@pytest.mark.parametrize(("line", "family", "right", "never"), [
    ("Store it away from the first one.", "grid", "safe", "shop"), ("Store the copy safely.", "grid", "drives", "shop"), ("Restore one file this week.", "grid", "restore", "table"),
    ("Try it with your next meeting.", "open", "table", "dumbbell"), ("Why do meetings end without a decision?", "open", "table", "signpost"), ("Invite few", "open", "people", "signpost"),
    ("Only people who decide or know the facts.", "open", "people", "signpost"), ("What do people forget when they view a flat?", "city", "", "people"),
    ("A second look costs less than a wrong contract.", "city", "contract", "leaky_tank"), ("Bring one file back every month.", "grid", "restore", "loaf"),
    ("A quiet half hour helps the mind to slow down.", "care", "phone", "clock"), ("Get up at about the same hour each day.", "care", "clock", "phone")])
def test_the_object_follows_the_sense_of_the_sentence(line, family, right, never):
    got = OB.for_piece([("Qwx", ""), (line, ""), ("Zzz", "")], "Qwx", family)[1]
    assert got == right if right else got in OB._CATEGORY[family]
    assert got != never


def test_a_scene_that_names_nothing_gets_the_neutral_thing_of_its_category():
    assert OB.for_piece([("Qwx", ""), ("Qwx", ""), ("Qwx", "")], "Qwx", "care")[1] in OB._CATEGORY["care"]


def test_the_explanation_shows_its_own_thing_only_when_it_plainly_names_one():
    moved = "Moving the stop farther away while the trade is open raises the risk beyond what was accepted at the start."
    film = [("Does the loss fit?", ""), ("Define the exit", "A stop-loss is an order that closes a position."), ("Keep the original risk", moved), ("The stop is part of the plan", "")]
    assert OB.for_piece(film, "Placing a stop-loss", "markets")[1:3] == ["shield", "warning"]  # no tick over what goes wrong
    assert "warning" not in OB.for_piece([("Qwx", ""), ("Keep the risk small", "Write the limit down before the trade opens."), ("Zzz", "")], "Qwx", "markets")
    assert OB.second("Store it away from the first one.", "drives", "gears") == "safe"
    assert OB.second("Daylight shows damp walls and worn windows.", "window", "tap") == ""  # the same thing: it is looked at from closer
    assert OB.second("Bring one file back every month.", "calendar", "restore") == "" == OB.second("Zzz qwx.", "books", "")


@pytest.mark.parametrize("name", sorted(OB.SCENES))
def test_going_closer_never_cuts_what_the_object_says(name):
    whole, near = (OB.fit(name, 474.0, 1062.0, 1104.0, 1785.0, page_h=1920.0, near=n) for n in (False, True))
    x0, y0, x1, y1 = OB.BOXES[name]
    for p, (l, t, r, b) in ((whole, (x0, y0, x1, y1)), (near, (x0, y0, OB.FOCUS.get(name, x1), y1))):
        assert p.x + (l - 0.5) * p.size >= 473 and p.x + (r - 0.5) * p.size <= 1063 and p.ground + (t - 0.86) * p.size >= 1103 and p.ground + (b - 0.86) * p.size <= 1901
    assert near.size >= whole.size and set(OB.BOXES) == set(OB.SCENES)


def test_a_general_piece_is_not_set_among_school_books_and_a_claim_is_no_insurance():
    script = B.CopyOverride(script_ref="production-run:m", headline="Half the meeting", hook="Why do meetings end without a decision?", key_message="A meeting needs a question.", exact=True,
                            points=("Ask one question: write it down.", "Invite few: only who decides.", "End with a name: a person and a date."), takeaway="Try it with your next meeting.")
    got = {}
    for category, topic in (("general", "Running better meetings"), ("education", "Exam revision plan"), ("technology", "Backups for small teams")):  # they share one notice
        b = B.build_batch(tenant_id="t", brand_id="b", seed="s", requests=[B.BriefRequest(topic=topic, format_key="faceless_short", platform="youtube", category=category, units=5, copy_override=script)]).briefs[0]
        got[category] = ST.kin(DR.direction_for(b).category_key)
    assert got == {"general": "open", "education": "shelves", "technology": "grid"}
    from brain_nexus.media.creative import category as C

    assert C.look_for("general", "The first claim of this text").key != "insurance" and C.look_for("general", "How to file a claim after an accident").key == "insurance"


def test_running_a_business_is_no_sport():
    from brain_nexus.media.creative import category as C

    assert C.look_for("general", "Running better meetings").key != "fitness" and C.look_for("running").key == "fitness" == C.look_for("general", "Running shoes for beginners").key


@pytest.mark.parametrize("family", ["care", "city", "shelves", "grid", "table", "goods", "lanes", "hills", "shelter", "markets", "open", "unheard of"])
def test_words_that_name_nothing_still_get_an_object_and_never_the_same_twice_in_a_row(family):
    got = OB.for_piece([("Qwx", "zzz")] * 9, "Qwx", family)
    assert len(got) == 9 and set(got) <= set(OB.SCENES) and all(a != b for a, b in itertools.pairwise(got)) and len(set(got)) >= 6


@pytest.mark.parametrize("name", sorted(OB.SCENES))
def test_an_object_holds_no_word_and_no_figure(name):
    out = OB.svg(name, LIGHT, 1080, 1920, OB.Place(740, 1760, 760, 1100), field="#E6EAF0")
    assert "<text" not in out and "nan" not in out and out.count("<g") == out.count("</g>")


@pytest.mark.parametrize("size", [(1080, 1920), (1080, 1350), (1920, 1080), (1080, 1080)])
@pytest.mark.parametrize("near", [False, True])
def test_the_object_begins_under_the_words_and_fills_what_was_empty(size, near):
    w, h = size
    a = SH.Area(60, h * 0.11, w - 200.0, h * 0.68, h * 0.7, h * 0.08)
    s = replace(_page("Northlight"), width=w, height=h, thing="window", near=near, environ=lambda *_a: "<svg></svg>", area=a)
    at = SH.stand(s, a)
    words = SH._above(s, a, at)
    if w <= h:
        assert words.low < at.top and (near or at.ground > h * (0.85 if h > w * 1.5 else 0.6))
        assert words.low - words.y > h * 0.22  # and leaves the words their room
    else:
        assert SH._beside(s, a, at, 0.8) + a.x < at.x + (OB.BOXES["window"][0] - 0.5) * at.size
    assert SH.stand(replace(s, thing=""), a) is None and SH.stand(replace(s, environ=None), a) is None


def test_a_long_name_breaks_beside_the_object_instead_of_running_into_it():
    short, long = (replace(_page(n), thing="window", environ=lambda *_a: "") for n in ("Northlight", "Northlight Foreign Exchange School 24"))
    a = SH.Area(60, 220, 880, 1300, 1320, SH.quiet_h(long, 880.0))
    assert SH.quiet_h(long, 880.0) > SH.quiet_h(short, 880.0) and "nowrap" not in SH.quiet(long, a, "#0B1B2B") and "nowrap" in SH.quiet(replace(long, thing=""), a, "#0B1B2B")
    assert SH._brand_room(long)[0] <= SH.quiet_w(long, 880.0) + 1


@pytest.mark.parametrize("name", sorted(OB.SCENES))
def test_on_a_wide_page_the_object_from_closer_never_reaches_under_the_brands_name(name):
    a = SH.Area(96, 110, 1728, 630, 758, 160)  # the fine print, with the brand's name at its right end, begins at 758
    s = replace(_page("Northlight"), width=1920, height=1080, thing=name, near=True, environ=lambda *_a: "<svg></svg>", area=a)
    at = SH.stand(s, a)
    assert at.top + (OB.BOXES[name][3] - OB.BOXES[name][1]) * at.size <= a.quiet_y


def test_captions_and_the_object_never_share_a_place():
    s = replace(_page("Northlight"), thing="window", environ=lambda *_a: "<svg></svg>")
    a = SH.Area(60, 220, 880, 1080, 1330, 160)  # the captions stand between 1080 and 1330
    assert SH.stand(s, a).top >= a.quiet_y - 12 and SH.stand(s, a, under=True).top >= a.quiet_y - 12


def test_a_page_with_only_words_on_a_field_is_a_fault_the_check_can_see():
    assert "V-BARE" not in _checked()  # an older record says nothing about objects
    assert _checked(kind=("type", "type"), object=("window", None))["V-BARE"] == (False, "major") and _checked(kind=("type", "type"), object=("window", "tap"))["V-BARE"][0]


@pytest.mark.parametrize(("topic", "takeaway", "kind"), [
    ("Checklist before renting a flat", "Go twice.", "save_list"), ("Loan or lease: how to choose", "Look at the whole term.", "save_choice"),
    ("Running better meetings", "Try it.", "save_team"), ("Exam plan", "Start today.", "save_learn"), ("Better sleep habits", "Keep one.", "save_habit")])
def test_the_last_request_follows_what_the_piece_is_for(topic, takeaway, kind):
    for lang in ("en", "hi"):
        assert LA.next_step(lang, topic, takeaway) == LA.label(lang, kind)
    assert LA.next_step("en", "Colour", "Look.") in (LA.label("en", "save"), LA.label("en", "save_pass"))


def test_only_a_market_is_ever_lit_in_red():
    u = (b := brief()).units[1].model_copy(update={"headline": "a mistake and a loss", "body": "a mistake and a loss"})
    for category, red in (("real_estate", False), ("healthcare", False), ("finance.forex", True)):
        how = SimpleNamespace(category_key=category, of=lambda _u: SimpleNamespace(diagram="", params={}))
        spec, _chart = ED.spec_of(b, ED.Take(u, D.Shot("a", "type", 0.0, 2.0, head=u.headline), 0, 50, 0.0, ()), "9:16", (1080, 1920), media=PM.ProviderMedia(), overrides={},
                                  counter="", wide_clip=False, last=False, direction=how)
        assert (spec.sense == "danger") == red, category


@pytest.mark.parametrize("kind", sorted(DIA.KINDS))
def test_a_diagram_never_waits_for_its_next_part(kind):
    """A slow stretch of a long scene (about 0.065 of the build-up in a second) stood still for two seconds."""
    svg = DIA.render(kind, DARK, 1000, 900, unit_px=1.0, dark=True, params=DIA.params_for(kind, "From 40 to 65 in 3 steps", "x")).svg
    for a, b, s in ((0.16, 0.4535, 4.5), (0.4535, 0.7516, 4.6), (0.16, 1.0, 9.0)):
        got = DIA.paced(svg, a, b, s, round(s * 15))
        assert len(got) == round(s * 15) and got == sorted(got) and got[0] == a and got[-1] == b
        spans = [(x, y) for x, y in DIA.moves(svg) if y > a and x < b]
        waits = [0.0, *(k / 15 for k, q in enumerate(got) if any(x <= q <= y for x, y in spans)), s]
        assert max(y - x for x, y in itertools.pairwise(waits)) <= 1.2, (kind, a, b)


def test_a_coloured_part_that_arrives_is_seen_and_a_picture_that_stands_still_is_not_excused(tmp_path):
    """Blue squares as bright as the grey they are compared on counted as nothing: whole rows of them arrived unseen."""
    from PIL import Image

    def film(name, squares):
        (d := tmp_path / name).mkdir()
        for f in [*range(0, 74, ED.STANDS_STEP), 74]:
            im = Image.new("RGBA", (1060, 500))
            for k in range(squares(f)):
                im.paste("#3E86C8", (60 + 90 * k, 200, 130 + 90 * k, 270))
            im.save(d / f"c_{f:03d}.png")
        return ED._stands(d, SimpleNamespace(frames=150), 30, [], built=75)

    assert abs(Image.new("RGB", (1, 1), "#3E86C8").convert("L").getpixel((0, 0)) - 128) < ED.MOVED_LEVEL
    assert film("one_after_another", lambda f: 1 + f // 15) <= 1.2
    assert film("nothing_new", lambda _f: 5) == 5.0


@pytest.mark.parametrize("name", sorted(OB.SCENES))
def test_the_camera_never_pushes_an_object_out_of_the_picture_or_into_the_words(name):
    w, left = 1080.0, 474.0
    p = OB.fit(name, left, w - 18, 1104.0, 1785.0, page_h=1920.0)
    x0, _y0, x1, _y1 = OB.BOXES[name]
    m = MO.around_object(Path("plate.png"), 1080, 1920, 0)
    for edge in (x0, x1):
        x = p.x + (edge - 0.5) * p.size
        closest = (x - w * m.towards[0]) * m.zoom + w * m.towards[0]
        assert left - 20 <= closest <= w


def test_drawn_objects_stand_beside_a_presenter_but_never_beside_photographs(monkeypatch):
    b = brief()
    media = SimpleNamespace(clips=(), of=lambda role: {b.units[0].unit_id: 1} if role == "presenter" else {})
    monkeypatch.setattr(ED, "has_picture", lambda *_a: False)
    assert ED._only_drawn(b, media) and not set(ED.DRAWN) & set(D.FACE)  # a page with the person carries no drawing
    assert not ED._only_drawn(b, SimpleNamespace(clips=("clip",), of=media.of))
    monkeypatch.setattr(ED, "has_picture", lambda *_a: True)
    assert not ED._only_drawn(b, media)


def test_a_presenter_is_seen_for_every_word_of_the_ending_and_the_card_comes_after():
    b = brief()
    u = b.units[-1]
    got = (D.Shot("a", "wide", 0.0, 1.9, head=u.headline), D.Shot("b", "type", 1.9, 3.94, head="Save this for later."))
    say = lambda ask, end: (D.Say("The", 0.2, 0.5), D.Say("guess.", 1.5, 2.4), D.Say("Save", ask, ask + 0.2), D.Say("this", ask + 0.2, ask + 0.4),  # noqa: E731
                            D.Say("for", ask + 0.4, ask + 0.6), D.Say("later.", ask + 0.6, end))
    face, card = ED.with_card(got, u, 6.5, "Save this for later.", face=say(2.9, 3.9))  # too short for a cut: one framing
    assert (face.kind, face.end_s, card.kind, card.start_s, card.end_s) == ("wide", 3.94, "type", 3.94, 6.5) and card.head == "Save this for later."
    assert not face.spoken_head  # the request is said over it in captions: the line keeps to the room above them
    long = (got[0], replace(got[1], end_s=4.6))
    face, words, card = ED.with_card(long, u, 6.5, "Save this for later.", face=say(2.9, 4.5))
    assert (face.kind, words.kind, card.kind) == ("wide", "close", "type") and not words.head and len({face.key, words.key, card.key}) == 3
    assert (face.end_s, words.start_s, words.end_s, card.start_s) == (2.9, 2.9, 4.6, 4.6)
    assert [s.kind for s in ED.with_card(got, u, 6.5, "Save this for later.")] == ["wide", "type"]  # nobody is there to be seen


def test_a_label_knows_how_much_of_the_thing_it_covers():
    s = SimpleNamespace(placed=[{"el": "artwork", "subject": {"x": 100, "y": 100, "w": 200, "h": 100}}, {"el": "presenter"}])
    assert ST._covers(s, 0, 0, 90, 90) == 0 and ST._covers(s, 100, 100, 100, 50) == 0.25
    assert ST._covers(SimpleNamespace(placed=[]), 0, 0, 90, 90) == 0


@pytest.mark.parametrize(("name", "shown"), [("Northlight", ("kicker", "brand")), ("Northlight Foreign Exchange School", ("brand",))])
def test_every_word_of_a_wide_cover_can_be_read_on_a_phone(name, shown):
    s = replace(_page(name), width=1280, height=720, kicker="Risk per trade", headline="Decide the size first", badge="", counter="",
                safe={"top_px": 40, "bottom_px": 40, "left_px": 50, "right_px": 50}, shot=None, environ=None, area=None)
    html = ST._cover_wide(s, ST.Still("thumbnail", "cover", "finance_education", True, "a"))
    for el in shown:  # beside a long name the topic's tag is left off instead of getting small
        found = re.search(rf'data-el="{el}"[^>]*?font-size:([\d.]+)px', html)
        assert found and float(found[1]) * QM.PHONE_W / 1280 >= QM.PHONE_COVER_PX, el


def test_the_lit_line_of_a_place_runs_below_a_diagram_and_its_light_has_no_hard_edge():
    for w, h in ((1080, 1920), (1080, 1350), (1920, 1080)):
        svg = ST.environment("finance_education", DARK, w, h, True, 3, True, "level")
        line = [float(y) for y in re.findall(r'<rect x="0" y="([\d.]+)" width="%d" height="[\d.]+" fill="#\w+" opacity="0.8' % w, svg)]
        assert len(line) == 1 and (line[0] > 0.6 * h if h > 1.4 * w else line[0] > 0.5 * h)
        band = float(re.search(r'height="([\d.]+)" fill="#\w+" opacity="0.42" filter="url\(#\w+3\)"', svg)[1])
        blur, room = re.search(r'3" x="-20%" y="-(\d+)%"[^>]*><feGaussianBlur stdDeviation="([\d.]+)"', svg).groups()[::-1]
        assert float(room) / 100 * band >= 3 * float(blur)


@pytest.mark.parametrize("thumb", [False, True])
def test_the_parts_of_an_account_fill_the_width_of_a_low_box(thumb):
    svg = DIA.render("risk_budget", DARK, 940, 480, unit_px=1.0, dark=True, params={"thumb": True} if thumb else None).svg
    xs = [float(x) + float(w) for x, w in re.findall(r'<rect x="([\d.]+)" y="[\d.]+" width="([\d.]+)"', svg)]
    assert max(xs) > 940 * 0.9


@pytest.mark.parametrize("seconds", [1.6, 2.7, 3.6, 4.6])
def test_a_page_of_three_words_never_waits_too_long(seconds):
    shot = D.Shot("a", "item", 0.0, seconds, head="Keep one time", n=1)
    s = replace(_page("Northlight"), safe={"top_px": 100, "bottom_px": 380, "left_px": 60, "right_px": 120}, shot=shot, environ=lambda *_a: "<svg></svg>", area=SH.Area(60, 211, 880.0, 1306, 1344, 154))
    n = max(int(x) for x in ED._steps_in(H.page_html(s)))
    at = ED.step_times(ED.Take(brief().units[1], shot, 0, round(seconds * 25), 0.0, ()), n, 25)
    assert len(at) == n and max(b - a for a, b in itertools.pairwise([0.0, *at, seconds])) * 1000 <= QM.STANDS_MS


@pytest.mark.parametrize("seconds", [2.0, 3.0, 4.0, 4.6])
def test_a_short_line_on_a_long_page_shares_out_its_time(seconds):
    t = ED.Take(brief().units[1], D.Shot("a", "item", 0.0, seconds, head="Match size to distance"), 0, round(seconds * 25), 0.0, ())
    at = ED.step_times(t, 3, 25)
    assert len(at) == 3 and at == sorted(at) and max(b - a for a, b in itertools.pairwise([*at, seconds])) <= 1.6


def test_the_name_on_a_cover_stands_on_its_own_field_whatever_lies_under_it():
    s = replace(_PAGE, brand_name="Harbour Learning", width=1280, height=720, safe={"left_px": 48, "right_px": 48, "top_px": 30, "bottom_px": 40})
    s.still = ST.Still("thumbnail", "", "forex", True, "seed")
    html, w = ST._brand(s, 26.7, 300.0, 60.0)
    assert f"background:{DARK.background};" in html and "left:300.0px" in html and w > 100  # it never moves onto the tag beside it


# ---- the same picture never stands too long, and never comes back unchanged ------------------------------------------
def test_a_diagram_after_a_photograph_is_seen_in_two_different_views():
    u = brief(units=5).units[2].model_copy(update={"presenter": False})
    say = D.estimated(f"{u.headline}. " + "one more word " * 8, 12.0)
    photo, whole, closer = D._staged(u, 12.0, say, D.Has(picture=True, diagram=True), D.SHORT)[:3]
    assert (photo.kind, whole.kind, closer.kind) == ("picture", "diagram", "diagram")
    assert whole.head == u.headline and not closer.head and whole.look != closer.look  # with its line, then closer without it
    assert photo.spoken_head and not whole.spoken_head  # it is read out once: the later page keeps its captions


@pytest.mark.parametrize("seconds", [10.7, 12.4, 13.5, 14.8, 19.8, 26.0, 34.0])
@pytest.mark.parametrize("picture", [False, True])
def test_in_a_long_lesson_a_drawing_never_stands_longer_than_it_has_something_to_show(seconds, picture):
    u = brief(units=5).units[2].model_copy(update={"presenter": False})
    say = D.estimated(f"{u.headline}. " + "First we look at the plan, then we write it down. " * round(seconds / 4), seconds)
    shots = D.direct(u, seconds, say, D.Has(picture=picture, diagram=True), rhythm=D.LONG)
    drawn = [s for s in shots if s.kind == "diagram"]
    assert len(drawn) >= 2 and max(s.seconds for s in drawn) <= D.DRAWN_S * 1.4
    assert all(a.kind != b.kind for a, b in itertools.pairwise(shots))  # another page stands between two views of it
    assert any(s.kind == "detail" for s in shots) is picture
    assert all(s.head for s in shots if s.kind == "type") and shots[0].head == u.headline
    assert all(s.part == D.ALL for s in drawn)  # a finished drawing would only stand there: every view builds it up
    assert shots[-1].end_s == seconds and all(a.end_s == b.start_s for a, b in itertools.pairwise(shots))


def test_a_page_of_words_shows_a_whole_sentence_and_never_the_middle_of_two():
    u = brief(units=5).units[2].model_copy(update={"presenter": False})
    lines = ("A stop-loss order closes a position at a pre-set level to limit a loss.", "Place it where your idea is proven wrong, not where it feels comfortable.",
             "Look at the distance first and only then at the size of the trade.")
    say = D.estimated(f"{u.headline}. " + " ".join(lines), 20.0)
    pages = [s.head for s in D.direct(u, 20.0, say, D.Has(diagram=True), rhythm=D.LONG) if s.kind == "type"]
    assert pages and set(pages) <= {*lines, "Place it where your idea is proven wrong", "Not where it feels comfortable."}


def test_a_page_across_two_sentences_shows_the_longer_said_one_and_a_long_part_fits_whole():
    one, two = "Leverage increases both gains and losses in trading.", "Beginners should understand the size of the full position."
    say = D.estimated(f"{one} {two}", 10.0)
    cut = next(i for i, w in enumerate(say) if w.text == "Beginners")
    middle = say[cut].start_s
    assert D._whole(say, middle - 1.6, middle + 1.4, D.LONG_CHARS) == one and D._whole(say, middle - 1.4, middle + 1.6, D.LONG_CHARS) == two
    three = D.estimated("Look first. One short word here. And then a third one follows. " * 2, 10.0)
    assert D._whole(three, 1.0, 9.0, D.LONG_CHARS)  # none of them fills half the page
    long = "Risk management means deciding in advance how much of your account you are prepared to lose on a single trade"
    say = D.estimated(f"{long}, and writing that limit down before you open a position.", 12.0)
    assert D._whole(say, 2.0, 6.0, D.LONG_CHARS) == long


def test_a_journal_is_never_shown_as_a_boat():
    texts = [("How to begin", ""), ("Keeping a trading journal", "A journal records why each position was opened."), ("Read it again", "")]
    assert OB.for_piece(texts, "Trading for beginners", "markets")[1] == "checklist"


def test_a_short_scene_of_a_long_lesson_shows_its_drawing_in_two_views_and_no_page_of_words():
    """A page of words there stood right before the closing pages: three of them in a row."""
    u = brief(units=5).units[2].model_copy(update={"presenter": False})
    say = D.estimated(f"{u.headline}. " + "First we look at the plan, then we write it down. " * 2, 8.0)
    a, b = D.direct(u, 8.0, say, D.Has(diagram=True), rhythm=D.LONG)
    assert (a.kind, b.kind) == ("diagram", "diagram") and a.look != b.look and a.part[0] < b.part[0] < a.part[1] < b.part[1] == 1.0


def _wall(size=(960, 540)):
    """A presenter before a room with something in it: blocks of different light, and a head in the middle."""
    from PIL import Image, ImageDraw

    im = Image.new("RGB", size, "#26303c")
    d = ImageDraw.Draw(im)
    for i in range(0, size[0], 80):
        d.rectangle((i, 0, i + 39, size[1]), fill="#7d8894" if (i // 80) % 2 else "#48525e")
    d.ellipse((420, 60, 540, 230), fill="#d2a184")
    out = io.BytesIO()
    im.save(out, "PNG")
    return out.getvalue(), HD.Head(420 / size[0], 60 / size[1], 120 / size[0], 170 / size[1], "motion")


def test_two_presenter_shots_in_a_row_never_look_the_same_and_never_cut_the_head():
    fr, clip = (1080, 1920), (960, 540)
    poster, head = _wall()
    v = HD.view(head, clip, fr)
    first, seen = ED._new_view(poster, head, clip, v, None, fr, fixed=False)
    assert first == v
    second, again = ED._new_view(poster, head, clip, v, seen, fr, fixed=False)
    assert second != v and ED.W.differs(seen, again) >= ED.NEW_FRAMING
    x, y, w, h = second
    assert x < head.x and x + w > head.x + head.w and y <= head.y and y + h > head.chin  # the whole head with air
    assert ED._new_view(poster, head, clip, v, seen, fr, fixed=True)[0] == v  # beside words the face keeps its place
    third = ED._new_view(poster, head, clip, v, seen, fr, fixed=False, low=0.6)[0]
    assert (head.chin - third[1]) / third[3] <= 0.6  # never closer than the captions under the chin allow


def test_a_photograph_that_comes_back_in_a_later_scene_is_shown_from_another_side(monkeypatch):
    from PIL import Image

    im = Image.effect_noise((900, 900), 120).convert("RGB")
    art = SimpleNamespace(part=lambda crop, size: im.crop(tuple(int(v * 900) for v in (crop[0], crop[1], crop[0] + crop[2], crop[1] + crop[3]))).resize(
        size, Image.Resampling.NEAREST))
    here = lambda look: (0.05 * look, 0.05 * look, 0.4, 0.4)  # noqa: E731

    def page(spec):
        spec.placed.append({"crop": here(spec.shot.look)})
        return f"look {spec.shot.look}"

    monkeypatch.setattr(ED.H, "page_html", page)
    new = lambda *a: ED._new_framing(replace(_PAGE, image=art, shot=D.Shot("a", "picture"), placed=[]), *a)  # noqa: E731
    assert new(None) == new(None, []) == "look 0"
    assert new(None, [(art, here(0))]) != "look 0"  # another scene showed exactly this part
    assert new((SimpleNamespace(part=art.part), here(0))) != "look 0"  # nor a filmed place or a photograph that looks just like it
    dark = Image.new("RGB", (900, 900))
    other = SimpleNamespace(part=lambda _crop, size: dark.resize(size))
    assert new((other, here(0)), [(other, here(0))]) == "look 0"  # another picture: nothing to avoid


_PAGE = H.PageSpec(unit_id="u", width=1080, height=1080, safe={}, palette=DARK, scale=next(iter(P.TYPE_SCALES.values())),
                   fonts=P.fnt.resolve("b"), family="editorial_split", composition="a")


def test_a_very_wide_place_shows_the_small_move_beside_the_blocks():
    """In a film of 16:9 the low box had one block and nothing that happened later."""
    assert DIA.halves("leverage", 1090, 522, 1.0) and not DIA.halves("leverage", 936, 900, 1.0) and not DIA.halves("risk_budget", 1752, 526, 1.0)
    svg, wider = _svg("leverage", w=1090, h=522), _svg("leverage", w=1752, h=526)
    assert {"± 10", "± 100"} <= set(re.findall(r">([^<]+)<", svg)) and "= 10% of the deposit" in _words(wider)
    assert max(a for a, _b in DIA.moves(svg)) > 0.6 and "of the deposit" not in _words(_svg("leverage", w=1752, h=526, thumb=True))


def test_the_larger_move_comes_late_enough_to_fill_a_second_shot_and_its_reach_is_marked():
    """The second shot of the wide picture had nothing new after its first second."""
    svg, upright = _svg("leverage", w=1752, h=526), _svg("leverage", w=936, h=900)
    assert svg.count('data-anim="slide"') == 2 and 'data-anim="slide"' not in upright  # one light edge to each side
    late = [a for a, _b in DIA.moves(svg)]
    assert sum(0.7 < a < 0.95 for a in late) >= 4 > sum(0.7 < a < 0.95 for a in [m[0] for m in DIA.moves(upright)])


def _upright_spec(monkeypatch, shot, *, body="The level is set before the trade.", kind="candles_stop", wide=False):
    b = brief()
    monkeypatch.setattr(ED, "has_picture", lambda *_a: False)
    units = [u.model_copy(update={"headline": "Keep the plan", "body": body}) if i == 1 else u for i, u in enumerate(b.units)]
    b = b.model_copy(update={"units": units})
    how = SimpleNamespace(category_key="finance.forex", of=lambda _u: SimpleNamespace(diagram=kind, params={}))
    return ED.spec_of(b, ED.Take(units[1], shot, 0, 100, 0.0, ()), "9:16", (1080, 1920), media=PM.ProviderMedia(), overrides={}, counter="",
                      wide_clip=wide, last=False, direction=how)[0]


def test_an_upright_diagram_stands_alone_and_only_a_warning_keeps_its_sign(monkeypatch):
    shot = D.Shot("a", "diagram", 0.0, 4.0, head="Keep the plan", graphic=True)
    wrong = "Moving the stop farther away raises the risk beyond the plan."
    assert _upright_spec(monkeypatch, shot).thing == "" and _upright_spec(monkeypatch, shot, body=wrong).thing == "warning"
    assert _upright_spec(monkeypatch, replace(shot, kind="type", graphic=False)).thing  # a page of type keeps its object


def test_a_line_under_a_presenter_is_as_large_as_other_titles(monkeypatch):
    spec = _upright_spec(monkeypatch, D.Shot("a", "wide", 0.0, 3.0, head="What makes a stop-loss level more than a comfortable guess?"), wide=True)
    assert spec.presenter_framed and spec.share == ED.TITLED < ED.ALONE
    spec.area = SH.Area(60, 220, 880, 1335, 1361, 140)
    big = max(float(x) for x in re.findall(r"font-size:([\d.]+)px", SH.presenter(spec, spec.area, spec.shot)))
    assert big >= 80


def test_a_title_never_stands_twice_in_one_picture():
    """The title card over a presenter whose eyes are still shut says the scene's title; the same title below waits for it."""
    u = brief().units[1]
    t = ED.Take(u, D.Shot("a", "wide", 0.0, 2.2, head=u.headline), 0, 55, 0.0, ())
    card = ED._card_line(brief(), u)
    assert ED._head_at(t, None, card) == 0.03  # no card: at once
    assert card == u.headline and 0.5 < ED._head_at(t, 0.5, card) < 0.5 + ED.CURTAIN_S
    assert ED._head_at(t, 0.5, "Another line") == 0.03  # two different lines may stand together
