"""Mission 44 (operator OP-11/OP-16, beyond RC4): a scene is cut into shots, by what it says and what there is to show.

Pure planning: no database, no provider, no renderer. The rendered result is tested in ``test_m44_media_quality``.
"""

from __future__ import annotations

from itertools import groupby

import pytest

from brain_nexus.media.composer import captions as cap
from brain_nexus.media.creative import brief as B
from brain_nexus.media.creative import direct as D
from brain_nexus.media.creative import edit as ED
from brain_nexus.media.creative import produce as P
from brain_nexus.media.creative import provider_media as PM
from brain_nexus.media.creative import shots as SH
from brain_nexus.media.creative import watch as W
from brain_nexus.tests import m44_media as M

T, BR = "tenant-a", "brand-a1"
WORDS_PER_S = 2.4


def _brief(fmt, topic, platform="youtube", **kw):
    return B.build_batch(tenant_id=T, brand_id=BR, seed="direct", requests=[
        B.BriefRequest(topic=topic, format_key=fmt, platform=platform, **kw)]).briefs[0]


def _plan(b, u, has=None, rhythm=D.SHORT):
    text = B.timed_text(u, True)
    length = len(text.split()) / WORDS_PER_S + 0.6
    say = D.estimated(text, length, 0.3)
    return length, say, D.direct(u, length, say, has or D.Has(picture=True, presenter=u.presenter), rhythm=rhythm)


PIECES = [("faceless_short", "Inflation and your savings"), ("presenter_short", "How an emergency fund protects a family"),
          ("hybrid_short", "SIP compounding basics"), ("faceless_short", "Diversification basics"),
          ("longform_education", "Diversification basics"), ("longform_education", "SIP compounding basics")]


@pytest.mark.parametrize(("fmt", "topic"), PIECES)
def test_every_scene_changes_its_picture_in_time_and_never_twice_the_same_way(fmt, topic):
    b = _brief(fmt, topic)
    r = D.LONG if fmt == "longform_education" else D.SHORT
    kinds, lengths = [], []
    for u in b.units:
        length, _say, got = _plan(b, u, rhythm=r)
        assert got[0].start_s == 0 and got[-1].end_s == pytest.approx(length, abs=0.01)
        assert all(a.end_s == z.start_s for a, z in zip(got, got[1:], strict=False))  # no gap, no overlap
        assert len({s.key for s in got}) == len(got)
        for a, z in zip(got, got[1:], strict=False):
            assert a.kind != z.kind or a.kind == "item", (u.unit_id, [s.kind for s in got])
        assert all(s.seconds >= 1.1 for s in got), (u.unit_id, [(s.kind, s.seconds) for s in got])
        kinds += [s.kind for s in got]
        lengths += [s.seconds for s in got]
        assert _plan(b, u, rhythm=r)[2] == got  # the same scene always gives the same shots
    aim = (2.0, 4.0) if r is D.SHORT else (2.6, 8.0)
    assert aim[0] <= sum(lengths) / len(lengths) <= aim[1], lengths
    assert max(lengths) <= r.most_s + 1.6 and len(set(kinds)) >= 3


def test_a_presenter_is_seen_in_two_framings_and_steps_aside():
    b = _brief("presenter_short", "How an emergency fund protects a family")
    for u in (u for u in b.units if u.presenter):
        _l, _s, got = _plan(b, u)
        kinds = [s.kind for s in got]
        assert kinds[0] == "wide" and set(kinds) - D.FACE, kinds
        assert all(s.seconds <= D.FACE_WORDS_S + 0.7 for s in got if s.kind == "wide" and s.head)
    all_kinds = [s.kind for u in b.units for s in _plan(b, u)[2]]
    assert {"wide", "close"} <= set(all_kinds) and "picture" in all_kinds
    faceless = [s.kind for u in b.units for s in _plan(b, u, D.Has(picture=True))[2]]
    assert not set(faceless) & D.FACE  # nothing promises a presenter that is not there


def test_a_shot_that_belongs_to_words_starts_when_they_are_said():
    u = _brief("faceless_short", "Inflation and your savings").units[0]
    text = ("Prices rise a little every year. Three habits help. Pay yourself first on salary day. Then raise the amount "
            "once a year. Keep the money apart from daily spending.")
    u = u.model_copy(update={"role": "checklist", "headline": "Three habits that help", "points": [
        "Pay yourself first", "Raise the amount", "Keep the money apart"], "cells": [], "narration": text})
    say = D.estimated(text, 14.0)
    got = D.direct(u, 14.0, say, D.Has(picture=True))
    points = [s for s in got if s.kind == "item"]
    assert [(s.n, s.head) for s in points] == [(1, "Pay yourself first"), (2, "Raise the amount"), (3, "Keep the money apart")]
    for s in points:
        first = D._spoken_at(say, s.head)
        assert first is not None and abs(s.start_s - say[first[0]].start_s) <= 0.05


def test_points_that_are_only_counted_up_share_one_page():
    u = _brief("faceless_short", "Diversification basics").units[0]
    text = "Before you start, check: costs; overlap; horizon; review date."
    u = u.model_copy(update={"role": "checklist", "headline": "Before you start", "cells": [], "narration": text,
                             "points": ["Costs", "Overlap", "Horizon", "Review date"]})
    say = D.estimated(text, 6.5)
    (page,) = [s for s in D.direct(u, 6.5, say, D.Has(picture=True)) if s.kind == "list"]
    assert page.lines == ("Costs", "Overlap", "Horizon", "Review date")
    assert list(page.line_at) == sorted(page.line_at) and len(page.line_at) == 4


def test_a_line_is_never_a_cut_sentence():
    assert D.short_line("A very long sentence that goes on and on without any stop until nobody can read it at a glance") == ""
    assert D.short_line("Set a limit first. Then, and only then, decide how large the position may be for you.") == "Set a limit first."
    assert D.said(D.estimated("Set a limit first. Then trade.", 3.0), "Set a limit first.")[0] == 0
    assert D.said(D.estimated("Set a limit before you trade.", 3.0), "Set a limit first.") is None


def test_the_second_framing_is_close_but_keeps_inside_the_photograph():
    from brain_nexus.media.creative.html import PageSpec

    class Photo:
        width, height, focus = 1024, 1536, (0.3, 0.3, 0.4, 0.4)

        def crop(self, *_a, **_k):
            raise AssertionError("only the first framing asks for the whole subject")

    s = PageSpec.__new__(PageSpec)
    s.width, s.height, s.variant, s.image = 1080, 1920, 0, Photo()
    seen = [SH.framing(s, look, at=(0.5, 0.4)) for look in range(1, 5)]
    assert len(set(seen)) == 4
    for x, y, w, h in seen:
        assert 0 <= x and 0 <= y and x + w <= 1.0001 and y + h <= 1.0001 and w < 0.75
        assert (w * 1024) / (h * 1536) == pytest.approx(1080 / 1920, abs=0.01)  # never stretched


def test_words_go_where_the_photograph_is_free():
    from brain_nexus.media.creative import provider_media as PM
    from brain_nexus.media.creative.html import PageSpec
    from brain_nexus.tests import m44_media as M

    def side(size, frame, places, **kw):
        s = PageSpec.__new__(PageSpec)
        s.width, s.height, s.variant = *frame, 0
        s.image = PM.Artwork.load(M.photo(1, size, subject="jar", **kw))
        return SH._clear(s, 0, *((at, field, words) for (at, field), words in zip(places, said, strict=True)))
    said = ((0.06, 0.55, 0.8, 0.2), (0.06, 0.12, 0.8, 0.2))
    tall = (((0.5, 0.3), (0.0, 0.55, 1.0, 0.45)), ((0.5, 0.66), (0.0, 0.0, 1.0, 0.4)))
    assert side((1024, 1536), (1080, 1920), tall, base=0.45) == 0  # as ordered: the subject ends above the middle
    assert side((1024, 1536), (1080, 1920), tall, base=0.88) == 1  # it stands low: the words go above it
    said = ((0.04, 0.3, 0.46, 0.35), (0.5, 0.3, 0.46, 0.35))
    wide = (((0.74, 0.5), (0.0, 0.0, 0.54, 1.0)), ((0.26, 0.5), (0.46, 0.0, 0.54, 1.0)))
    assert side((1536, 1024), (1920, 1080), wide, cx=0.76) == 0
    assert side((1536, 1024), (1920, 1080), wide, cx=0.2) == 1  # a subject on the left: the words go to the right


def test_words_never_stand_on_the_subject_wherever_it_is():
    """Whatever a real picture brings: another place, smaller words, or a page of their own, before the check fails."""
    from types import SimpleNamespace

    from brain_nexus.media.creative import provider_media as PM

    ways = set()
    for fx, fy, fw, fh in ((0.3, 0.3, 0.4, 0.4), (0.25, 0.5, 0.5, 0.42), (0.35, 0.05, 0.3, 0.3), (0.1, 0.1, 0.8, 0.8), (0.3, 0.42, 0.4, 0.2)):
        im = SimpleNamespace(width=1024, height=1536, focus=(fx, fy, fw, fh), energy=lambda _b: 0.0)
        im.crop = lambda w, h, _im=im, **kw: PM.Artwork.crop(_im, w, h, **kw)
        s = SimpleNamespace(width=1080, height=1920, variant=0, image=im)
        for need in (0.26, 0.16):
            places = (((0.5, 0.26), (0.0, 0.72 - need, 1.0, 0.28 + need), (0.06, 0.72 - need, 0.8, need)),
                      ((0.5, 0.66), (0.0, 0.0, 1.0, 0.12 + need), (0.06, 0.12, 0.8, need)))
            got = SH._clear(s, 0, *places)
            ways.add(got)
            if got is not None:
                at, field, words = places[got]
                x, y, w, h = im.crop(1080, 1920, at=at, text=field).box
                assert PM._cover(im.focus, (x + words[0] * w, y + words[1] * h, words[2] * w, words[3] * h)) <= 0.1
    assert {0, None} <= ways


def test_a_presenter_without_a_picture_does_not_borrow_one():
    """Another scene's picture between two framings of the presenter would be seen twice in the piece."""
    from types import SimpleNamespace

    from brain_nexus.media.creative import edit as ED

    b = _brief("presenter_short", "How an emergency fund protects a family", units=5)

    def media(source):
        return SimpleNamespace(artwork_for=lambda _b, _i: SimpleNamespace(source=source),
                               of=lambda _role: {u.unit_id: 1 for u in b.units if u.presenter})
    assert all(ED.has_picture(b, media("own"), u) for u in b.units)
    assert [ED.has_picture(b, media("borrowed"), u) for u in b.units] == [not u.presenter for u in b.units]


def test_the_captions_leave_out_what_the_screen_already_says():
    from brain_nexus.media.subtitles import Cue

    band, font = cap.band((1080, 1920), {"left_px": 60, "right_px": 130, "top_px": 200, "bottom_px": 400}), cap.font_for()
    cues = [Cue(index=1, start_ms=0, end_ms=5000, lines=("Set a limit first. Then decide the size of the trade.",))]
    timed = [(w, 200 + 420 * i, 580 + 420 * i) for i, w in enumerate("Set a limit first. Then decide the size of the trade.".split())]
    whole = cap.split(cues, band, font, timed=timed)
    assert " ".join(x for p in whole for x in p.lines).split() == [w for w, _a, _z in timed]
    parts = cap.split(cues, band, font, timed=timed, without=[(200, 1840)])
    assert parts and all(p.start_ms >= 1840 for p in parts)
    assert " ".join(x for p in parts for x in p.lines) == "Then decide the size of the trade."


def test_two_framings_of_one_photograph_in_a_row_give_way_to_the_spoken_line():
    u = _brief("faceless_short", "Inflation and your savings").units[0]
    text = ("Prices rise a little every year. That is easy to overlook. Your savings account pays less than that. "
            "So the same money buys less each year.")
    u = u.model_copy(update={"role": "point", "headline": "Prices rise every year", "body": "", "points": [], "cells": [],
                             "highlight": "", "figure": None, "milestones": [], "sides": [], "narration": text})
    got = D.direct(u, 13.0, D.estimated(text, 13.0), D.Has(picture=True))
    lines = [s for s in got if s.kind == "type"]
    assert lines and all(s.head.rstrip(".") + "." in text for s in lines), [(s.kind, s.head) for s in got]
    assert max(len(list(g)) for photo, g in groupby(got, key=lambda s: s.kind in D.PHOTO) if photo) <= 2
    assert all(D.SHORT.least_s - 0.01 <= s.seconds <= D.SHORT.most_s + 1.1 for s in got)


def test_a_chart_is_never_on_screen_for_less_than_it_takes_to_read():
    seq = [D.Shot("", "picture", 0.0, 3.0, head="How it builds"), D.Shot("", "detail", 3.0, 4.6, look=1),
           D.Shot("", "figure", 4.6, 6.4, anchor="x"), D.Shot("", "detail", 6.4, 8.1, look=1)]
    got = D._time_to_read(seq, D.SHORT)
    assert [s.kind for s in got] == ["picture", "detail", "figure"] and got[-1].seconds >= D.READ_S
    assert got[0].start_s == 0 and got[-1].end_s == 8.1 and all(a.end_s == z.start_s for a, z in zip(got, got[1:], strict=False))
    roomy = [seq[0], seq[1], seq[2], D.Shot("", "detail", 6.4, 9.6, look=1)]
    assert [round(s.seconds, 1) for s in D._time_to_read(roomy, D.SHORT)] == [3.0, 1.6, 2.6, 2.4]
    words = [seq[0], seq[2], D.Shot("", "type", 6.4, 8.1, head="A line")]
    assert D._time_to_read(words, D.SHORT)[-1] == words[-1]  # a spoken line keeps its time


def test_a_page_that_shows_the_spoken_line_large_has_no_caption_under_it():
    from types import SimpleNamespace

    from brain_nexus.media.creative import edit as ED

    say = tuple(D.Say(w, 0.5 + 0.4 * i, 0.9 + 0.4 * i) for i, w in enumerate("Risk: The amount can also fall in value.".split()))
    line = "The amount can also fall in value."
    scene = SimpleNamespace(start_ms=1000)
    late = ED.Take(None, D.Shot("b", "type", 2.0, 4.2, head=line), 48, 101, 0.5, say)
    assert ED._line_said(late, scene, 24) == [3000, 4700]  # from the page on; the words before it had their caption
    soon = ED.Take(None, D.Shot("b", "type", 1.17, 4.2, head=line), 28, 101, 0.5, say)
    assert ED._line_said(soon, scene, 24) == [1500, 4700]


def test_two_pages_of_type_in_a_row_stand_on_different_colours():
    from brain_nexus.media.creative import edit as ED

    assert ED._field_of(D.Shot("", "type", tone=2)) == ED._field_of(D.Shot("", "item", tone=0)) == 0
    assert ED._field_of(D.Shot("", "item", tone=1)) is None and ED._field_of(D.Shot("", "myth", tone=1)) == 1


def test_a_topic_is_matched_by_its_words_and_not_by_a_part_of_one():
    from brain_nexus.media.creative.playbook import match_topic

    assert match_topic("Loan EMI and total interest") is None  # "ter" in "interest" is no expense ratio
    with pytest.raises(B.BriefRefused):
        _brief("financial_infographic", "Loan EMI and total interest")
    assert [match_topic(t).key for t in ("Costs and TER of a fund", "Why SIPs work", "Diversified funds")] == [
        "expense_ratio", "sip_compounding", "diversification"]


@pytest.mark.parametrize("subject", ["jar", "plant", "blocks", "umbrella"])
@pytest.mark.parametrize("bright", [False, True])
def test_the_next_shot_of_the_same_photograph_is_a_new_picture_for_the_watcher(subject, bright):
    art = PM.Artwork.load(M.photo(3, subject=subject, bright=bright))
    before, seen = None, []
    for shot in (D.Shot("a", "picture", 0.0, 3.0, head="Prices rise every year"), D.Shot("b", "detail", 3.0, 6.0, look=1),
                 D.Shot("c", "picture", 6.0, 9.0), D.Shot("d", "detail", 9.0, 12.0, look=1), D.Shot("e", "picture", 12.0, 15.0, look=2),
                 D.Shot("f", "picture", 15.0, 18.0, head="What does it buy later?")):
        b = _brief("faceless_short", "Inflation and your savings", "youtube")
        spec, _c, _w = P.page_spec(b, b.units[0], "9:16", (1080, 1920), video=True)
        spec.image, spec.shot, spec.variant = art, shot, 0
        spec.area = ED.area_for(b, [spec], (1080, 1920), spec.safe, None)
        ED._new_framing(spec, before)
        now = art.part(tuple(spec.placed[0]["crop"]), W.cells((1080, 1920))).tobytes()
        if before is not None:
            seen.append(round(W.differs(art.part(tuple(before[1]), W.cells((1080, 1920))).tobytes(), now), 2))
        before = (art, spec.placed[0]["crop"])
    assert min(seen) >= W.CUT_SHARE, seen


# ---- the way of a real script into the engine ------------------------------------------------------------------------------
def test_the_production_path_accepts_what_a_script_directs_and_the_chosen_background():
    from brain_nexus.agents.central_brain import production_script as PS
    from brain_nexus.media.creative import asset_plan as A
    from brain_nexus.media.creative import brief as B
    from brain_nexus.sandbox.creative_lab_router import CreativeLabItem

    script = {"title": "Where the stop belongs", "hook": "What makes a stop level more than a guess?", "key_message": "The stop belongs where the trade idea no longer holds.",
              "points": [{"heading": "Define the exit", "text": "a stop-loss closes a forex position at a level that was set before."},
                         {"heading": "Match size to distance", "text": "the distance to the stop and the size of the trade belong together."},
                         {"heading": "Keep the risk", "text": "moving the stop away raises the risk beyond what was accepted."}],
              "closing": "The stop is part of the plan, not a guess.", "pictures": [], "place": "A quiet trading desk at dusk with two monitors",
              "scenes": [{"treatment": "diagram", "diagram": "a candle path with an entry and a stop-loss"}] * 4 + [{"treatment": "place", "diagram": ""}]}
    seen = {}
    for choice in ("auto", "studio", "category_place", "motion_graphics", "brand_colour"):
        copy = {**PS.copy_of(script, "4803bf42"), "background": choice}
        item = CreativeLabItem(topic="Placing a stop-loss for forex beginners", format_key="faceless_short", platform="youtube", copy_override=copy)
        assert len(item.copy_override.scenes) == 5 and item.copy_override.place and item.copy_override.background == choice
        req = B.BriefRequest.model_validate(item.model_dump(exclude_none=True))
        b = B.build_batch(tenant_id="t", brand_id="b", seed="s", requests=[req]).briefs[0]
        pics = [n for n in A.plan_assets(b, max_images=6) if n.role == "artwork"]
        seen[choice] = (b.units[0].setting, b.units[0].backdrop, sum("a diagram will be placed there" in n.text for n in pics))
    assert "quiet trading desk" in seen["auto"][0] and seen["auto"][1:] == ("", 1)
    assert "studio" in seen["studio"][0].lower() and "studio" not in seen["category_place"][0].lower()
    assert seen["category_place"][0] != seen["auto"][0] and seen["studio"][2] == 1
    assert seen["motion_graphics"][1:] == ("motion_graphics", 0) and seen["brand_colour"][1:] == ("brand_colour", 0)
