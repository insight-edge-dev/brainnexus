"""Mission 43: what a production run orders from the creative engine (pure), and when its content can be approved."""

from __future__ import annotations

import pytest

from brain_nexus.agents.central_brain import production_design as pd
from brain_nexus.agents.central_brain.production_package import build_package
from brain_nexus.core.content_items import Facts, derive
from brain_nexus.core.content_lifecycle import phases

A, B, C = (f"{x * 8}-{x * 4}-{x * 4}-{x * 4}-{x * 12}" for x in "abc")
SENTS = [{"text": "Most new bakers rush one step.", "support": ["template:hook"]},
         {"text": "Weigh the flour", "support": [A]},
         {"text": "A scale gives the same dough every time.", "support": [A]},
         {"text": "Let the dough rest for thirty minutes before you shape it.", "support": [B]},
         {"text": "Preheat the oven fully.", "support": [C]},
         {"text": "Save this for your next bake.", "support": ["template:closing"]}]


def _exec(sents):
    return {"steps": [{"step": 1, "output": {"sentences": [{"text": "old", "support": [A]}]}},
                      {"step": 2, "output": {"sentences": sents}}, {"step": 3, "output": {"caption": "x"}}]}


def test_points_are_the_runs_own_sentences_under_their_own_or_the_approved_title():
    pts = pd.points(pd.sentences(_exec(SENTS)), {B: "Rest the dough", C: "Preheat the oven fully"})
    assert pts == ["Weigh the flour: A scale gives the same dough every time.",
                   "Rest the dough: Let the dough rest for thirty minutes before you shape it.",
                   "Preheat the oven fully."]  # a title that only repeats the sentence is not added


def test_the_same_knowledge_remembered_twice_is_one_point():
    twice = [*SENTS, {"text": "Rest the dough. Let the dough rest for thirty minutes before you shape it.",
                      "support": ["mem:1"]}]
    assert pd.points(twice, {}) == pd.points(SENTS, {})


def test_one_picture_gets_one_whole_sentence_per_point():
    long = [*SENTS, {"text": "It takes an hour.", "support": [B]}]
    o = pd.order("static", "bread", _exec(long), {B: "Rest the dough"}, financial=False, run_id="r")
    assert o["copy_override"]["points"][1] == "Rest the dough: Let the dough rest for thirty minutes before you shape it."


def test_the_order_uses_only_the_runs_words():
    o = pd.order("shorts", "how to bake bread", _exec(SENTS), {B: "Rest the dough"}, financial=False, run_id="r1")
    c = o["copy_override"]
    assert (o["format_key"], o["platform"], o["aspect"], o["category"]) == ("faceless_short", "youtube", "9:16",
                                                                          "general")
    assert c["headline"] == "How to bake bread" and c["hook"] == SENTS[0]["text"]
    assert c["takeaway"] == SENTS[-1]["text"] and c["script_ref"] == "production-run:r1"
    assert c["key_message"] == "In this video: weigh the flour and rest the dough."


def test_a_script_with_too_little_to_design_with_is_declined_with_a_reason():
    with pytest.raises(pd.Declined) as e:
        pd.order("static", "bread", _exec(SENTS[:3]), {}, financial=False, run_id="r1")
    assert e.value.code == "SCRIPT_HAS_TOO_FEW_POINTS"


def test_only_the_sandbox_placeholders_are_not_a_hold():
    def rep(*ids, verdict="HELD"):
        return {"qc": {"verdict": verdict, "checks": [{"check_id": i, "passed": False, "severity": "blocker",
                                                       "detail": "d"} for i in ids]}}
    assert pd._holds(rep("P-NARRATION", "P-PRESENTER")) == []
    assert pd._holds(rep("P-NARRATION", "V-CONTRAST")) == ["V-CONTRAST: d"]
    assert pd._holds(rep(verdict="QC_PASSED")) == []


def test_stand_ins_hold_a_real_run_and_only_mark_a_simulated_one():
    def rep(*bad, used=False, clip=None):
        return {"qc": {"verdict": "HELD", "checks": [{"check_id": c, "passed": False, "severity": "blocker", "detail": "d"}
                                                      for c in bad]},
                "production": {"synthetic": True, "artwork": {"used_in_render": used}, "video": {"presenter": clip}}}
    drawn = rep("V-PLACEHOLDER", "V-REPETITION:still", "V-CONTRAST")
    assert pd.findings(drawn, simulated=False) == (["V-PLACEHOLDER: d", "V-REPETITION:still: d", "V-CONTRAST: d"], [])
    holds, notes = pd.findings(drawn, simulated=True)
    assert holds == ["V-CONTRAST: d"]  # a visible fault of the layout is a fault in every run
    assert notes[0] == "test fixture, never publishable: d" and notes[1].startswith("advice") and len(notes) == 2
    # with pictures or a real presenter in it, the repetition is not the stand-ins' fault
    for seen in (rep("V-REPETITION:still", used=True), rep("V-REPETITION:still", clip={"synthetic": False})):
        assert pd.findings(seen, simulated=True) == (["V-REPETITION:still: d"], [])
    assert pd.media_origin({"synthetic": False}) == "REAL_AI_GENERATED"
    for p in ({}, {"synthetic": True}, {"synthetic": False, "fixture": True}, {"synthetic": None}):
        assert pd.media_origin(p) == "TEST_FIXTURE"


def test_the_package_never_shows_a_score_of_a_test_fixture():
    q = {"score": 93.0, "holds": [], "media_origin": "TEST_FIXTURE", "score_text": "not applicable (test fixture, never publishable)"}
    p = build_package("static", design_quality=q)
    item = next(i for i in p["items"] if i["key"] == "design_quality")
    assert item["present"] and item["ok"] and "93" not in item["detail"] and "never publishable" in item["detail"]
    assert p["checks"]["design_quality"]["score"] is None and p["checks"]["design_quality"]["media_origin"] == "TEST_FIXTURE"


def test_chapters_take_the_times_of_the_rendered_video():
    brief = {"units": [{"unit_id": "u1", "headline": "Hook"}, {"unit_id": "u2", "headline": "Weigh the flour."},
                       {"unit_id": "u3", "headline": "Too soon"}, {"unit_id": "u4", "headline": "Rest the dough"}]}
    marks = pd.chapters(brief, {"scenes": [{"unit_id": "u1", "start_ms": 0}, {"unit_id": "u2", "start_ms": 12400},
                                           {"unit_id": "u3", "start_ms": 15000}, {"unit_id": "u4", "start_ms": 65000}]})
    assert marks == [(0, "Introduction"), (12, "Weigh the flour"), (65, "Rest the dough")]
    d = pd.with_chapters("About bread.\n\n0:00 Intro\n0:30 Old\n\n#bread", marks)
    assert d == "About bread.\n\n0:00 Introduction\n0:12 Weigh the flour\n1:05 Rest the dough\n\n#bread"
    assert pd.with_chapters("No chapters.", marks) == "No chapters."


def test_a_short_end_is_no_chapter_and_planned_times_never_stay():
    brief = {"units": [{"unit_id": f"u{i}", "headline": f"Part {i}"} for i in range(1, 6)]}
    scenes = [{"unit_id": f"u{i}", "start_ms": ms} for i, ms in ((1, 0), (2, 12900), (3, 22100), (4, 40000), (5, 61000))]
    want = [(0, "Introduction"), (12, "Part 2"), (40, "Part 4")]  # part 3 begins 9.2 s after part 2, the end lasts 6 s
    assert pd.chapters(brief, {"scenes": scenes, "duration_ms": 67000}) == want
    assert pd.chapters(brief, {"scenes": scenes, "duration_ms": 71000}) == [*want, (61, "Part 5")]
    assert pd.with_chapters("About bread.\n0:00 Intro\n0:30 Old\n#bread", want[:2]) == "About bread.\n#bread"


def _facts(s14: str, exec_status: str = "RUNNING") -> Facts:
    st = [(i, f"s{i}", "PASS", "") for i in range(1, 14)] + [(14, "video_composition", s14, ""),
                                                             (15, "evaluation", "PENDING" if s14 != "PASS" else "PASS",
                                                              "")]
    return Facts(has_run=True, exec_status=exec_status, run_status="RUNNING", stages=st, approval="PENDING")


def test_content_waits_for_approval_only_when_its_media_is_finished():
    assert derive(_facts("PENDING"))[0] == "rendering"
    assert derive(_facts("PASS"))[0] == "awaiting_approval"
    assert derive(_facts("HELD"))[0] != "awaiting_approval"  # stage 15 is still open
    assert derive(_facts("PENDING", "COMPLETED"))[0] == "awaiting_approval"  # a run that ended is not "making" it


def test_the_timeline_does_not_open_the_approval_while_it_renders():
    f = _facts("PENDING")
    stages = [{"index": i, "key": k, "status": s, "reason": r, "started_at": None, "finished_at": None}
              for i, k, s, r in f.stages]
    out = phases(f, stages, requested_at=None, requested_by=None, approval={"requested_at": "2026-12-25T00:00:00Z"})
    by = {p["key"]: p["state"] for p in out["phases"]}
    assert by["awaiting_approval"] == "not_started" and by["rendering"] == "current"


def test_the_engines_quality_report_is_an_item_of_the_package():
    q = {"brief_id": "b", "report_id": "r", "score": 97, "verdict": "QC_PASSED", "holds": []}
    ok = {i["key"]: i for i in build_package("static", design_quality=q)["items"]}
    assert ok["design_quality"]["ok"] is True and "palette_membership" not in ok
    bad = {i["key"]: i for i in build_package("static", design_quality={**q, "holds": ["V-CONTRAST: low"]})["items"]}
    assert bad["design_quality"]["ok"] is False and "V-CONTRAST" in bad["design_quality"]["detail"]
    assert "design_quality" not in {i["key"] for i in build_package("static")["items"]}


def test_a_busy_media_worker_is_waited_for_and_any_other_refusal_is_a_reason(monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setattr(pd, "BUSY_PAUSE_S", 0.0)
    answers = [(503, {"error_code": "MEDIA_WORKER_UNAVAILABLE"})] * 2 + [(200, {"ok": 1}), (422, {"error_code": "X"})]
    keys = []

    def post(path, who, body, headers):
        keys.append(headers["Idempotency-Key"])
        return answers.pop(0)

    ctx = SimpleNamespace(api=SimpleNamespace(post=post), who="w")
    assert pd._call(ctx, "/p", {}, key="k") == {"ok": 1} and keys == ["k"] * 3
    with pytest.raises(pd.Declined) as e:
        pd._call(ctx, "/p", {}, key="k")
    assert e.value.code == "X"


def test_a_run_reads_what_is_known_about_its_topic_not_what_was_stored_first():
    from brain_nexus.memory.brand_memory import rank_by_topic

    rows = [{"title": t, "content": c} for t, c in (
        ("Feed the starter", "Use equal weights."), ("Cooling a loaf", "Cool it on a rack."),
        ("Shaping a round loaf", "Fold the edges of the loaf."), ("Storing bread", "Keep the loaf in paper."))]
    assert [r["title"] for r in rank_by_topic(rows, "Shaping a round loaf")] == [
        "Shaping a round loaf", "Cooling a loaf", "Storing bread", "Feed the starter"]
    assert [r["title"] for r in rank_by_topic(rows[::-1], "feeding a starter")][0] == "Feed the starter"
    assert rank_by_topic(rows, "the basics") == rows


HI = [{"text": "ज़्यादातर नए बेकर एक कदम छोड़ देते हैं।", "support": ["template:hook"]},
      {"text": "आटा तौलें। तराज़ू से हर बार एक जैसा आटा बनता है।", "support": [A]},
      {"text": "Weigh the flour every time.", "support": [A]},
      {"text": "आकार देने से पहले आटे को तीस मिनट आराम दें।", "support": [B]},
      {"text": "ओवन को पूरा गरम करें।", "support": [C]},
      {"text": "अगली बार के लिए इसे सहेज लें।", "support": ["template:closing"]}]


def _hi(sents, topic="ब्रेड कैसे बनाएं", key="shorts"):
    return pd.order(key, topic, _exec(sents), {B: "आटे को आराम दें", C: "Preheat the oven"}, financial=False, run_id="r",
                    language="hi")


def test_a_hindi_piece_has_hindi_words_only():
    o = _hi(HI)
    c = o["copy_override"]
    words = [c["headline"], c["hook"], c["key_message"], c["takeaway"], *c["points"]]
    assert o["language"] == "hi" and len(c["points"]) >= 3
    assert not [w for w in words if any("a" <= x <= "z" for x in w.lower())], words
    assert "language" not in pd.order("shorts", "bread", _exec(SENTS), {}, financial=False, run_id="r")


@pytest.mark.parametrize("sents,topic", [(HI[:4], "ब्रेड कैसे बनाएं"), (HI, "how to bake bread"), (SENTS, "ब्रेड कैसे बनाएं"),
                                         ([*HI[:-1], SENTS[-1]], "ब्रेड कैसे बनाएं")])
def test_missing_hindi_wording_is_never_replaced_by_english(sents, topic):
    with pytest.raises(pd.Declined) as e:
        _hi(sents, topic)
    assert e.value.code == "WORDING_MISSING"


def test_an_engine_without_languages_never_gets_a_hindi_order(monkeypatch):
    from brain_nexus.sandbox.creative_lab_router import CreativeLabItem

    if "language" in CreativeLabItem.model_fields:
        assert pd._known_fields({"language": "hi"}) == {"language": "hi"}
        return
    assert pd._known_fields({"language": "en", "topic": "x"}) == {"topic": "x"}
    with pytest.raises(pd.Declined) as e:
        pd._known_fields({"language": "hi", "topic": "x"})
    assert e.value.code == "LANGUAGE_NOT_SUPPORTED"


@pytest.mark.parametrize(("topic", "about", "other"), [
    ("लीवरेज क्या करता है", "लीवरेज के कारण नुकसान भी उतनी ही तेज़ी से बढ़ता है।", "पहले स्टॉप-लॉस की दूरी देखें, यह काम क्या करता है।"),
    ("स्टॉप-लॉस कहाँ लगाएँ", "पहले स्टॉप-लॉस की दूरी देखें।", "लीवरेज कहाँ मदद करता है, यह पहले समझें।"),
    ("What leverage does", "Leverage makes gains and losses larger.", "What a trading journal does for you."),
    ("Leverage explained simply", "Leverage in practice: Leverage increases both potential gains and potential losses.",
     "Keeping a trading journal, explained simply: write every trade down."),
    ("SIP explained", "A SIP invests the same sum every month.", "A stop-loss order, explained: it limits a loss.")])
def test_small_words_never_decide_whether_a_script_is_about_its_topic(topic, about, other):
    assert pd._covers(topic, [about]) and not pd._covers(topic, [other])


@pytest.mark.parametrize("topic", ["Explained simply", "The basics: a guide for beginners", "How to do it", "7 tips"])
def test_a_title_without_a_subject_is_covered_by_nothing(topic):
    assert not pd._covers(topic, [f"{topic}: Leverage increases both potential gains and potential losses."])


@pytest.mark.parametrize("key,want", [(k, w) for k, ws in pd.MAKES.items() for w in ws])
def test_a_simulated_piece_is_ordered_in_the_format_the_run_asks_for(key, want):
    from types import SimpleNamespace

    form = pd.format_of(SimpleNamespace(req={"design": {"format": want}}, spec=SimpleNamespace(key=key)))
    o = pd.order(key, "how to bake bread", _exec(SENTS), {B: "Rest the dough"}, financial=False, run_id="r1", form=form)
    assert (o["format_key"], o["platform"], o["aspect"]) == form and form[0] == want


@pytest.mark.parametrize("point,ordered", [("A pip is the smallest usual step of a price.", True), ("Leverage increases both gains and losses.", False)])
def test_a_real_piece_without_approved_knowledge_on_its_topic_orders_no_media(monkeypatch, point, ordered):
    """Known from the script alone: it was asked only after the pictures and the voice had been paid for (M47)."""
    from types import SimpleNamespace

    from brain_nexus.scenarios import runner

    class Ordered(Exception):
        pass

    def order(*_a, **_kw):
        raise Ordered

    topic = "What a pip is"
    monkeypatch.setattr(pd, "enabled", lambda: True)
    monkeypatch.setattr(runner, "is_financial", lambda _full: False)
    monkeypatch.setattr(pd, "orders_real_media", lambda _ctx: True)
    monkeypatch.setattr(pd, "_real_item", lambda *_a, **_kw: {"topic": topic, "aspect": "1:1", "copy_override": {"points": [point]}})
    monkeypatch.setattr(pd, "_known_fields", lambda item: item)
    monkeypatch.setattr(pd, "_brief", lambda *_a, **_kw: {"brief_id": "bf-1"})
    monkeypatch.setattr(pd, "_real_media", order)
    ctx = SimpleNamespace(st={"full": {}, "script": {"key_message": ""}}, req={"topic": topic}, spec=SimpleNamespace(key="static"),
                          runner=SimpleNamespace(out_dir=SimpleNamespace(name="run-1"), brand_id="b"))
    with pytest.raises(Ordered if ordered else pd.Declined) as e:
        pd.render(ctx, SimpleNamespace(evidence={}))
    assert ordered or e.value.code == "TOPIC_NOT_COVERED" and topic in e.value.message


def test_a_topic_that_counts_shows_as_many_points_as_it_says():
    four = [*SENTS[:-1], {"text": "Cool it on a rack.", "support": ["d" * 8]}, SENTS[-1]]
    many = lambda topic: len(pd.order("carousel", topic, _exec(four), {}, financial=False, run_id="r")["copy_override"]["points"])  # noqa: E731
    assert many("Better bread at home") == 4 and many("Three steps to better bread") == 3
