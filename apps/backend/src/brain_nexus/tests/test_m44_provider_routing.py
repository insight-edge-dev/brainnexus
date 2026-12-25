"""Mission 44 (operator OP-11, beyond RC4): which engine makes a part of a piece. Plain rules, pure; no provider."""

from __future__ import annotations

from brain_nexus.media.provider_pipeline import ProviderPipeline
from brain_nexus.media.provider_routing import Ask, choose

SEL = ProviderPipeline(text="openai", narration="elevenlabs", presenter="heygen", broll="auto", motion="auto")


def test_quality_and_format_choose_the_presenter():
    def pick(fmt, **sel):
        c = choose(Ask("presenter", fmt, "en", 30), SEL.model_copy(update=sel))
        return c.engine.key
    assert pick("faceless_short") == "avatar_6"                          # premium is the default
    assert pick("faceless_short", quality="economy") == "avatar_3"
    assert pick("faceless_short", quality="standard") == "avatar_3"
    assert pick("presenter_short", quality="standard") == "avatar_6"     # the speaker carries this format
    assert pick("faceless_short", quality="economy", presenter_engine="avatar_6") == "avatar_6"  # a named engine wins
    none = choose(Ask("presenter"), SEL.model_copy(update={"presenter": "none"}))
    assert none.engine is None and none.reasons == ["no presenter is selected"]


def test_the_budget_moves_an_automatic_choice_and_the_record_says_why():
    price = {"avatar_6": 3_300_000, "avatar_3": 660_000}
    c = choose(Ask("presenter", "presenter_short", "hi", 33, left_microcredits=1_000_000), SEL,
               cost=lambda e: price[e.key])
    r = c.record()
    assert r["engine"] == "avatar_3" and r["provider_id"] == "heygen"
    assert r["passed_over"] == [{"engine": "avatar_6", "reason": "costs up to 3300000 microcredits, 1000000 are left"}]
    assert choose(Ask("presenter", "presenter_short", left_microcredits=1), SEL, cost=lambda e: price[e.key]).engine is None


def test_a_named_engine_is_never_replaced_by_another_paid_one():
    named = SEL.model_copy(update={"presenter_engine": "avatar_6", "broll": "video_1"})
    why = {"avatar_6": "route PENDING_OWNER"}
    c = choose(Ask("presenter", seconds=30), named, ready=lambda e: why.get(e.key))
    assert c.engine.key == "avatar_6" and c.passed_over == [{"engine": "avatar_6", "reason": "route PENDING_OWNER"}]
    assert choose(Ask("presenter", seconds=30), SEL, ready=lambda e: why.get(e.key)).engine.key == "avatar_3"
    assert choose(Ask("b_roll", seconds=12), named, ready=lambda e: "off").engine.key == "video_1"


def test_scenes_fall_back_to_our_own_picture_and_figures_stay_with_our_chart_engine():
    assert choose(Ask("b_roll", seconds=12), SEL).engine.key == "video_1"
    assert choose(Ask("b_roll", seconds=30), SEL).engine.key == "picture"     # longer than one generated scene
    assert choose(Ask("b_roll", seconds=12), SEL, ready=lambda e: "no verified price").engine.key == "picture"
    assert choose(Ask("motion", seconds=30), SEL).engine.key == "hyperframes"
    figures = choose(Ask("motion", seconds=30, figures=True), SEL)
    assert figures.engine.key == "own" and "financial figures" in figures.reasons[0]
    assert choose(Ask("motion", seconds=30, figures=True), SEL.model_copy(update={"motion": "hyperframes"})
                  ).engine.key == "hyperframes"                               # chosen by a person; evidence is still checked
    assert ProviderPipeline().broll == "picture" and ProviderPipeline().motion == "own"  # nothing new is bought by default


def test_the_same_question_has_the_same_answer_and_unknown_languages_are_held():
    a = Ask("narration", "faceless_short", "ta")
    c = choose(a, SEL)
    assert c.passed_over[0]["reason"] == "does not speak ta" and choose(a, SEL).record() == c.record()
    assert choose(Ask("narration", language="hi"), SEL).engine.key == "elevenlabs"
    assert choose(Ask("narration", language="hi"), SEL.model_copy(update={"narration": "heygen"})).engine.key == "heygen"
