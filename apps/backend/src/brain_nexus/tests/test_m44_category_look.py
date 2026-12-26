"""Mission 44, creative correction: a piece is photographed in its category's own world, and a picture from another trade holds it.

Pure unit tests: no provider, no renderer, no database. The rejected picture ideas are paraphrased from the four pieces the
owner refused (2026-12-26); no client data.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from brain_nexus.agents.central_brain.intelligence import script_task as sc
from brain_nexus.agents.central_brain.model_tasks import ModelTask
from brain_nexus.connectors.gateway_policy import openai_structured_schema_problem
from brain_nexus.media.creative import artwork as art
from brain_nexus.media.creative import asset_plan as A
from brain_nexus.media.creative import brief as B
from brain_nexus.media.creative import category as C
from brain_nexus.media.creative import language as lang
from brain_nexus.media.creative import qc

# what the four rejected forex pieces showed
REJECTED = (
    "A carpenter's hand tests a raw drawer in its opening, tight side view in a workshop at first light",
    "A wooden doorstop holds a storeroom door, seen from floor level in a provisions shop at midmorning",
    "Two plain cartons stand beside a shallow loading shelf, from directly overhead at a packing bench at noon",
    "The metal fence of a tile cutter beside a clean cut edge, medium view in a workshop in late afternoon",
    "A tailor seen from behind lays a blank paper pattern over cloth in a workroom at dusk",
    "A long steel beam rests on a small wooden block, wide view inside a fabrication shop at sunrise",
    "A tailor's hand sets a straightedge across plain cotton, tight overhead view at a workbench",
    "A crate is eased into the last open bay of a delivery van, view from the loading ramp",
    "A small brass key beside a broad steel shutter, detail at a repair shop at dusk",
    "A pencil tip draws a firm line on blank kraft paper, close view at a packing bench in the early morning",
    "A folded cotton bundle fits inside a shallow crate at a textile counter in late afternoon",
    "A single spool rests beside neatly cut fabric in an alterations shop at dusk",
    "A stack of plain tile offcuts fits beneath a shelf in a workshop, three-quarter view from above",
    "A rubber wheel chock rests snug against a delivery trolley in a loading bay at dusk")
FITTING = (
    "A trader seen from behind studies three monitors with soft, unreadable candlestick shapes",
    "A position plan in a paper notebook lies beside a laptop with a blurred candlestick chart",
    "A news anchor's empty chair in a financial news studio, large blurred wall displays behind",
    "Green and red candles glow softly on a wide monitor in a dark room",
    "A home trading desk beside a kitchen window with two monitors at dawn",
    "A dark control room with one wide wall display and a soft price path, no boats, no tailors",
    "A hand writes a plan in a notebook beside a closed laptop under a desk lamp",
    "A trading workshop: rows of laptops with blurred charts, a speaker seen from behind")
SCRIPT = B.CopyOverride(
    script_ref="production-run:r1", headline="Where the stop belongs", hook="What makes a stop level more than a guess?",
    key_message="The stop belongs where the trade idea no longer holds.", exact=True,
    points=("Define the exit: a stop-loss closes a forex position at a level that was set before.",
            "Match size to distance: the distance to the stop and the size of the trade belong together.",
            "Keep the risk: moving the stop away raises the risk beyond what was accepted."),
    takeaway="The stop is part of the plan, not a guess.")


def brief(pictures=(), fmt="presenter_short", topic="Placing a stop-loss for forex beginners", ref="production-run:r1", units=5, **kw):
    script = SCRIPT.model_copy(update={"pictures": tuple(pictures), "script_ref": ref})
    return B.build_batch(tenant_id="t", brand_id="b", seed="s", requests=[B.BriefRequest(
        topic=topic, format_key=fmt, platform="youtube", copy_override=script, units=units, **kw)]).briefs[0]


def directed(b, *how):
    """``how``: (treatment, diagram) per unit, as the creative director sets it."""
    place = C.look_for("finance.forex").settings[0]
    return b.model_copy(update={"units": tuple(u.model_copy(update={"treatment": t, "diagram": d, "setting": place})
                                               for u, (t, d) in zip(b.units, how, strict=True))})


def pictures(b, n=9, **kw):
    return {x.unit_id: x for x in A.plan_assets(b, max_images=n, **kw) if x.role == "artwork"}


# ---- the look -----------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("category,topic,key", [
    ("finance.forex", "", "forex"), ("finance", "Placing a stop-loss for beginners", "forex"), ("finance", "Leverage in practice", "forex"), ("", "Keeping losses small", "forex"),
    ("finance", "Portfolio rebalancing", "investing"), ("finance", "Inflation and your savings", "investing"), ("finance", "", "investing"),
    ("finance", "Do not put all eggs in one basket: diversification", "investing"), ("finance", "Financial health check-up", "investing"),
    ("general", "Health insurance explained", "insurance"), ("banking", "", "insurance"), ("healthcare", "Better sleep", "health"),
    ("general", "Warming up at home", "fitness"), ("general", "Resistance training for beginners", "fitness"),
    ("education", "Exam revision plan", "education"), ("education", "Forex education for beginners", "forex"),
    ("real_estate", "Checklist before renting", "real_estate"), ("technology", "Data warehouse basics", "technology"),
    ("finance", "Reading the dough", "food"), ("general", "Running a small bakery", "food"), ("travel", "", "travel"),
    ("e-commerce", "Returns policy", "retail"), ("general", "Trading hours of our shop", "retail"),
    ("", "लीवरेज को पहले समझें", "forex"), ("", "शेयर बाज़ार की समझ", "forex"), ("", "शेयर बाजार की समझ", "forex"), ("general", "SIP की समझ", "investing"),
    ("", "बीमा क्यों ज़रूरी है", "insurance"), ("", "रसोई में मसाले", "food"), ("", "घर पर योग", "fitness"),
    ("beekeeping", "Your first hive", "general"), ("general", "How to read a contract", "general"), ("", "पक्षियों की दुनिया", "general"), ("", "", "general")])
def test_category_and_topic_choose_the_world(category, topic, key):
    assert C.look_for(category, topic).key == key


@pytest.mark.parametrize("key", [*C._LOOKS, "beekeeping", "wedding photography", "logo design", ""])
def test_every_look_is_worth_a_photograph_and_agrees_with_itself(key):
    look = C.look_for(key.replace("_", " "))
    assert len(look.settings) >= 3 and len(look.subjects) >= 5 and look.thumbnail_ideas and look.unrelated and look.diagram_tags
    for s in (*look.settings, *look.subjects, *look.thumbnail_ideas):
        assert 40 <= len(s) <= 300 and s.isascii() and not art.screen_prompt(s) and not C.readable(s), s
        assert C.relevance(look, s).ok, (s, C.relevance(look, s))
    assert not {w for w in look.vocabulary if w in look.unrelated}


def test_an_unknown_category_gets_its_own_place_and_never_a_trading_desk():
    look = C.look_for("beekeeping", "Your first hive")
    assert all("beekeeping" in s for s in (*look.settings, *look.subjects)) and "candlestick" in look.unrelated
    assert not C.relevance(look, "A trading desk with several monitors and candlestick shapes").ok
    assert not C.relevance(look, "A tailor lays a paper pattern over cloth").ok
    got = C.relevance(look, "A person in a white veil lifts a frame from a wooden box in an orchard")
    assert got.ok and "a person has to judge" in got.reasons[0]  # what no rule knows is said, not refused


# ---- one picture ----------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("idea", REJECTED)
def test_the_rejected_pictures_do_not_belong_to_a_forex_lesson(idea):
    got = C.relevance(C.look_for("finance", "Position sizing for forex beginners"), idea, "Match the size to the distance of the stop.")
    assert not got.ok and got.score < C.OK_SCORE and "forex and trading" in got.reasons[0]


@pytest.mark.parametrize("idea", FITTING)
def test_pictures_of_the_trade_itself_are_welcome(idea):
    assert C.relevance(C.look_for("finance", "Position sizing for forex beginners"), idea).ok


@pytest.mark.parametrize("category,topic,idea,ok", [
    ("food", "", "A loaf cools on a board in a warm kitchen", True), ("finance.forex", "", "A loaf cools on a board in a warm kitchen", False),
    ("retail", "", "A delivery van at the loading bay of a warehouse", True), ("insurance", "", "A delivery van at the loading bay of a warehouse", False),
    ("logistics", "", "A forklift between pallets in a warehouse", True), ("travel", "", "Small boats at a quiet jetty", True),
    ("technology", "", "Small boats at a quiet jetty", False), ("tailoring", "", "A tailor cuts cloth at a workbench", True),
    ("fitness", "", "A tailor cuts cloth at a workbench", False), ("real_estate", "", "The open kitchen of a show flat in daylight", True),
    ("health", "Sleep", "A dark bedroom with fresh linen", True), ("education", "", "A student writes at a library table", True),
    ("education", "", "A trader before candlestick charts at a trading desk", False), ("insurance", "", "A family with a folder on a sofa", True),
    ("technology", "", "An aisle of a dark server room", True), ("finance", "Diversification: eggs in one basket", "Three woven baskets of fruit", False),
    ("finance.forex", "", "An empty chair by an open window at dusk", False), ("finance.forex", "", "A calm street in a small town", False),
    ("finance", "Long-term investing", "A trader seen from behind before a candlestick chart on a laptop", True), ("food", "", "A small sailing boat", False),
    ("finance.forex", "", "पुराने घर की खिड़की", False), ("finance.forex", "", "", False)])
def test_the_same_picture_is_right_for_one_category_and_wrong_for_another(category, topic, idea, ok):
    assert C.relevance(C.look_for(category, topic), idea).ok is ok


def test_what_a_prompt_forbids_is_not_what_it_shows():
    look = C.look_for("finance.forex")
    assert C.relevance(look, "A trader at two monitors. Nothing from another trade: no tailor, no warehouse. Do not draw a kitchen.").ok
    old = "A small brass key beside a shutter. Realistic editorial photography for a financial magazine; a close view."
    assert not C.relevance(look, old).ok  # the word "financial" of the craft line does not make it a finance picture


def test_only_readable_things_are_refused_on_a_screen():
    for fine in ("Monitors with soft, unreadable candlestick shapes", "A chart without readable text", "A screen with blurred lines"):
        assert not C.readable(fine), fine
    for bad in ("A screen showing prices of a pair", "A clearly readable chart", "A bank with its logo", "A pile of coins", "A sign saying the word 'risk'"):
        assert C.readable(bad), bad


# ---- the order --------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("fmt,units", [("presenter_short", 5), ("faceless_short", 5), ("youtube_thumbnail", 1), ("social_static", 1), ("carousel", 5)])
@pytest.mark.parametrize("ideas", [(), REJECTED[:5], FITTING[:5]])
def test_a_real_piece_is_photographed_in_its_own_world(fmt, units, ideas):
    kw = {"platform": "whatsapp"} if fmt in ("social_static", "carousel") else {}
    script = SCRIPT.model_copy(update={"pictures": ideas})
    b = B.build_batch(tenant_id="t", brand_id="b", seed="s", requests=[B.BriefRequest(
        topic="Placing a stop-loss for forex beginners", format_key=fmt, copy_override=script, units=units, **{"platform": "youtube", **kw})]).briefs[0]
    look, got = A.look_of(b), pictures(b)
    assert look.key == "forex" and got
    for unit, need in got.items():
        t = need.text
        assert not art.screen_prompt(t) and len(t) < 4000 and A.UNREADABLE in t and A.AVOID_DIRECTED in t and "no tailor" in t, unit
        assert C.relevance(look, t).ok and "The place:" in t and "same place" in t
        assert "words will be placed there" in t or "clear space around it" in t
        assert not any(x[:30].lower() in t.lower() for x in (*REJECTED, *A.SUBJECTS.values(), *A.PLACES))
        if ideas == FITTING[:5]:
            assert any(t.startswith(x) for x in FITTING)
    places = {t.text.split("The place: ")[1].split(" Realistic")[0] for t in got.values()}
    assert len(places) == 1 and len({t.text.split(" The place:")[0] for t in got.values()}) == len(got)


def test_an_undirected_sandbox_piece_keeps_its_order_word_for_word():
    b = brief(ref="fixture-en")
    assert not any(A.is_directed(b, u) for u in b.units)
    assert all(A.AVOID in n.text and "The place:" not in n.text for n in pictures(b).values())


def test_a_presenter_needs_no_picture_and_diagrams_share_one_calm_view():
    b = directed(brief(FITTING[:5]), ("presenter", ""), ("diagram", "stop"), ("diagram", "size"), ("place", ""), ("presenter", ""))
    got = pictures(b, max_clips=3)
    assert set(got) == {"u02", "u04"} and got["u04"].text.startswith(FITTING[3])
    plate = got["u02"]
    assert not plate.required and "a diagram will be placed there" in plate.text and FITTING[1] not in plate.text and "no person" in plate.text
    assert set(pictures(b, 1)) == {None} or set(pictures(b, 1)) == {"u04"}  # the scene itself comes before the background
    assert {n.unit_id for n in A.plan_assets(b, max_images=9, max_clips=3) if n.role == "b_roll"} == {"u04"}
    roll = next(n.text for n in A.plan_assets(b, max_images=9, max_clips=3) if n.role == "b_roll")
    assert len(roll) <= 2000 and "As a film clip" in roll and roll.endswith("no visual metaphor.") and C.relevance(A.look_of(b), roll).ok
    # a diagram nobody could name, or a presenter without a clip, still needs a picture
    # (the presenter is filmed for the opening, the middle and the closing unit)
    odd = directed(brief(FITTING[:5]), ("presenter", ""), ("presenter", ""), ("presenter", ""), ("diagram", ""), ("presenter", ""))
    assert {"u02", "u04"} <= set(pictures(odd)) and "u03" not in pictures(odd)


def test_a_setting_from_another_world_is_not_used():
    b = brief(FITTING[:5])
    b = b.model_copy(update={"units": tuple(u.model_copy(update={"setting": "A tailor's workroom with bolts of cloth"}) for u in b.units)})
    assert all("workroom" not in n.text for n in pictures(b).values())


# ---- the gate --------------------------------------------------------------------------------------------------------------
def gate(b, scenes=None, total=None, **production):
    out: list[qc.Check] = []

    def add(cid, criterion, passed, severity, component, detail, *, target="", repairable=False):
        out.append(qc.Check(check_id=cid, criterion=criterion, passed=passed, severity=severity, component=component, target=target,
                            detail=detail, repairable=repairable and not passed))

    video = {"scenes": scenes, "duration_ms": total} if scenes else None
    qc._direction_checks(add, b, {"artwork": {"used_in_render": True}, "video": video, **production})
    return out


def shots(*parts):
    return [{"scene_id": "s1", "start_ms": 0, "duration_ms": parts[-1][2], "shots": [
        {"key": str(i), "kind": k, "start_ms": a, "end_ms": z} for i, (k, a, z) in enumerate(parts)]}]


@pytest.mark.parametrize("first", [0, 5, 9])
def test_replaying_the_rejected_pieces_holds_every_scene(first):
    b = brief(REJECTED[first:first + 5], fmt="faceless_short")
    bad = gate(b)
    assert [c.check_id for c in bad] == [f"V-WORLD:{u.unit_id}" for u in b.units] and not any(c.passed or c.repairable for c in bad)
    assert all("this scene only" in c.detail and c.target in c.detail and "forex and trading" in c.detail for c in bad)
    assert qc.decide(bad, 100.0)[0] == "HELD" and {d.needs for d in qc.sort_out(bad)[0]} == {"new_asset"}


def test_one_wrong_picture_names_its_scene_only():
    b = brief((*FITTING[:2], REJECTED[4], *FITTING[2:4]), fmt="faceless_short")
    assert [c.target for c in gate(b)] == ["u03"]
    fine = gate(brief(FITTING[:5], fmt="faceless_short"))
    assert [(c.check_id, c.passed) for c in fine] == [("V-WORLD", True)]


def test_the_recorded_order_and_description_count_more_than_the_plan():
    b = directed(brief(FITTING[:5], fmt="faceless_short"), *[("place", "")] * 5)
    assert all(c.passed for c in gate(b))
    seen = {"used_in_render": True, "units": [{"unit_id": "u02", "source": "own", "description": REJECTED[0]},
                                              {"unit_id": "u03", "source": "borrowed", "description": REJECTED[0]}]}
    assert [c.target for c in gate(b, artwork=seen) if not c.passed] == ["u02"]
    old = [{"role": "artwork", "unit_id": "u04", "prompt": f"{REJECTED[1]}. Realistic editorial photography for a financial magazine."}]
    assert [c.target for c in gate(b, provider_inputs=old) if not c.passed] == ["u04"]


def test_a_presenter_video_shows_its_presenter():
    b = brief(FITTING[:5])
    # the rejected Short: 5.3 s of 37.4 s
    old = shots(("wide", 0, 2300), ("picture", 2300, 32768), ("wide", 32768, 35768), ("type", 35768, 37368))
    got = {c.check_id: c for c in gate(b, old, 37368) if c.check_id.startswith("P-")}
    assert got["P-PRESENTER-OPENING"].passed and not got["P-PRESENTER-TIME"].passed and "14%" in got["P-PRESENTER-TIME"].detail
    assert qc.decide(list(got.values()), 100.0)[0] == "HELD"
    good = shots(("wide", 0, 9000), ("picture", 9000, 20000), ("close", 20000, 30000))
    assert all(c.passed for c in gate(b, good, 30000))
    late = {c.check_id: c.passed for c in gate(b, shots(("picture", 0, 5000), ("wide", 5000, 30000)), 30000)}
    assert late["P-PRESENTER-TIME"] and not late["P-PRESENTER-OPENING"]
    beside = shots(("wide", 0, 4000), ("diagram", 4000, 20000), ("picture", 20000, 30000))
    beside[0]["shots"][1]["presenter_visible"] = True
    assert all(c.passed for c in gate(b, beside, 30000))
    whole = [{"scene_id": "s1", "start_ms": 0, "duration_ms": 10000, "presenter": True, "cutaway_ms": [4000, 8000]}]
    assert qc.presenter_seen({"video": {"scenes": whole}}) == [(0, 4000), (8000, 10000)]
    assert qc.PRESENTER_MIN_SHARE >= 0.45


def test_older_and_presenterless_pieces_are_not_judged_by_it():
    assert gate(brief(ref="fixture-en"), shots(("picture", 0, 9000)), 9000) == []
    assert not [c for c in gate(brief(FITTING[:5], fmt="faceless_short"), shots(("picture", 0, 9000)), 9000) if c.check_id.startswith("P-")]


# ---- the script -------------------------------------------------------------------------------------------------------------
def script_in(topic="Placing a stop-loss for forex beginners", fmt="faceless_short", category="", text=None):
    return sc.ScriptIn(topic=topic, format=fmt, category=category, knowledge=({"item_id": "f1", "text": text or (
        "A stop-loss order closes a forex position at a level that was set before the trade was opened.")},))


CTX = SimpleNamespace(evidence=lambda i, t, *, trusted, provenance: SimpleNamespace(evidence_id=i, text=t))


@pytest.mark.parametrize("category,topic", [("", "Placing a stop-loss for forex beginners"), ("food", "Reading the dough"), ("beekeeping", "Your first hive"),
                                            ("", "घर पर योग"), ("retail", "Packing orders")])
def test_the_writer_is_told_the_world_of_the_topic(category, topic):
    params, _ev = sc._prepare(script_in(topic, category=category), CTX)
    look = C.look_for(category, topic)
    assert all(isinstance(v, int | bool) or (len(v) <= 120 and "\n" not in v) for v in params.values())
    if look.derived:  # the user's own words are evidence, never a parameter
        assert "hive" not in str(params) and "place_a" not in params
    else:
        assert params["world"] == look.label and look.settings[0].startswith(params["place_a"])


@pytest.mark.parametrize("category,topic", [("", "Placing a stop-loss for forex beginners"), ("food", "Reading the dough"), ("beekeeping", "Your first hive")])
def test_the_sample_script_keeps_the_rules_of_its_pictures(category, topic):
    for fmt in ("faceless_short", *(["longform_education"] if category != "beekeeping" else [])):
        i = script_in(topic, fmt, category)
        out = sc._fallback(i, CTX)
        assert len(out.scenes) == len(out.points) + 2
        assert not [e for e in sc._checks(out, i, None) if "pictures" in e or "scenes" in e]


def test_a_refused_picture_says_why_and_what_to_show():
    i = script_in()
    out = sc._fallback(i, CTX)
    bad = out.model_copy(update={"pictures": out.pictures.model_copy(update={"opening": REJECTED[0]})})
    err = next(e for e in sc._checks(bad, i, None) if "pictures.opening" in e)
    assert "carpenter" in err and "forex and trading" in err and "like:" in err and len(err) <= 200


def test_an_answer_recorded_before_1_2_0_is_still_read():
    old = sc._fallback(script_in(), CTX).model_dump(mode="json")
    del old["scenes"], old["pictures"]["place"]
    got = sc.ScriptOut.model_validate(old)
    assert got.scenes == () and got.pictures.place == "" and list(got.pictures.points) == old["pictures"]["points"]
    assert sc.TEMPLATE[1] == "1.2.0"


def test_the_provider_accepts_the_new_answer_form():
    task = ModelTask.model_construct(output_model=sc.ScriptOut)
    assert openai_structured_schema_problem(task.json_schema()) is None
    assert not lang.devanagari_share(sc.TEMPLATE[2])
