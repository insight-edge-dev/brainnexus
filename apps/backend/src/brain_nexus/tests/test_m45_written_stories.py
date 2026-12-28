"""Mission 45 (C020, C021): the article (W11) and the WhatsApp text (W12) have an opening of their own, points that build on
each other and an end that comes back to the start, from the same approved statements and nothing else. Pure tests."""

from __future__ import annotations

import pytest

from brain_nexus.agents.central_brain import skills as sk
from brain_nexus.agents.central_brain import skills_article as sa
from brain_nexus.agents.central_brain import story, wording
from brain_nexus.agents.central_brain.contracts import ResultStatus
from brain_nexus.agents.central_brain.skill_base import KnowledgePoint
from brain_nexus.tests import test_cb_article_skills as W11
from brain_nexus.tests import test_cb_skills as W12

STEAM = ("Never open the oven in the first ten minutes, because the steam is lost.",
         "Scoring a loaf decides where the crust opens once the oven spring begins.",
         "Oven spring is the last rise of a loaf in the hot oven.")
POINTS = [story.Point(k, story.name_of(t), t) for k, t in zip("abc", STEAM, strict=True)]


def draft(points=STEAM, title="Bread in a home oven"):
    rt = W12._rt("A15")
    return sk.draft_copy(rt, sk.DraftInput(title=title, topic="bread at home", tone=(), platform="whatsapp", key_points=tuple(
        KnowledgePoint(item_id=f"k{n}", text=t) for n, t in enumerate(points)))).output


def test_a_point_that_speaks_about_another_one_comes_after_it():
    assert [p.key for p in story.in_order(POINTS)] == ["c", "b", "a"]
    same = [story.Point(str(n), "", f"Sentence {n} about bread.") for n in range(4)]
    assert story.in_order(same) == same and story.in_order([]) == []  # nothing decides: the order given
    circle = [story.Point("x", "Crust", "Crust needs steam."), story.Point("y", "Steam", "Steam makes the crust.")]
    assert sorted(p.key for p in story.in_order(circle)) == ["x", "y"]


@pytest.mark.parametrize("text,title,name", [
    ("A stop-loss order closes a position.", "", "Stop-loss order"), ("Anything is possible.", "Risk per trade", "Risk per trade"),
    ("Keep a journal", "", ""), ("Flour is 14 % protein.", "What is flour?", "Flour"), ("Risk of 2 % is small.", "", "")])
def test_a_point_is_named_by_its_title_or_its_subject(text, title, name):
    assert story.name_of(text, title) == name


def test_the_whatsapp_text_is_a_story_of_the_approved_statements_only():
    d = draft()
    said = [s for s in d.sentences if not s.support[0].startswith("template:")]
    assert [s.text for s in said] == [STEAM[2], STEAM[1], STEAM[0]]
    assert d.opening in d.body
    assert d.body.index(d.opening) < d.body.index(STEAM[2]) and "Oven spring" in d.opening and "Oven spring" in d.sentences[-1].text
    other = draft(("Rye flour is darker than wheat flour.", "Rye dough keeps more water than wheat dough."))
    assert other.opening != d.opening  # made for this text
    assert not story.problems(d.opening, [s.text for s in d.sentences if s.text != d.opening])


def test_a_name_that_may_not_stand_in_an_opening_is_not_used():
    d = draft(("Guaranteed returns are a promise nobody can keep.", "Losses are part of trading."), "Promises")
    lines = [s.text for s in d.sentences if s.support[0].startswith("template:")]
    assert d.opening in d.body and not any("uaranteed" in x for x in lines)


def test_the_opening_keeps_the_rules_of_an_opening():
    assert not story.problems("Leverage: what does it mean?", ("Leverage",))
    for bad in ("x" * 161, "Buy gold now, it will double", "Read https://example.org first", "Up 40 % guaranteed?"):
        assert story.problems(bad, ()), bad
    assert story.problems("Leverage?", ("leverage",)) and sk._opening_checks(sk.DraftModelOutput(
        intro="A " * 100, points=({"text": "x", "evidence_ids": ("k1",)},), closing="Done."))


def test_the_article_has_its_own_opening_and_end_and_keeps_every_statement():
    res = W11._draft()
    d = res.output
    assert res.status is ResultStatus.DRAFT and d.checks["opening_ok"] and d.intro != sa.INTRO
    lines = d.payload.split("\n")
    assert lines[2] == d.intro and "Risk per trade" in d.intro and d.closing in lines and sa.INTRO in lines
    assert lines.index(d.closing) > lines.index("Leverage") and lines.index(sa.INTRO) > lines.index(d.closing)
    texts = {k["text"] for k in W11.KNOWLEDGE if k["kind"] == "knowledge"}
    assert {s.text for s in d.sentences if not s.support[0].startswith("template:")} == texts
    assert W11._factcheck(res).output.decision == "PASS_TO_NEXT_OWNER"
    asked = W11._draft(brief=W11._brief(sections=("Position size", "Risk per trade")).output).output
    assert [s.heading for s in asked.sections] == ["Position size", "Risk per trade"]  # a person's order stays
    assert asked.intro != d.intro


def test_an_opening_that_breaks_a_rule_holds_the_article(monkeypatch):
    monkeypatch.setattr(story, "opening", lambda points, subject: "Buy gold now, it will double")
    res = W11._draft()
    assert res.status is ResultStatus.HELD and any(f["rule"] == "opening" for f in res.output.findings)


def test_a_hindi_text_has_hindi_lines_or_none():
    token = wording.LANGUAGE.set("hi")
    try:
        assert wording.matches(story.opening([], "रोटी बनाना"), "hi") and story.opening([], "Bread") == ""
        assert story.ending(POINTS) == "" or wording.matches(story.ending(POINTS), "hi")
    finally:
        wording.LANGUAGE.reset(token)


def test_the_opening_is_in_the_record_of_the_article():
    from brain_nexus.sandbox.article_router import article_summary

    d = W11._draft().output.model_dump(mode="json")
    v = article_summary({"execution_id": "e", "status": "HELD", "steps": [{"capability_id": "C065", "role_id": "A15", "output": d}]})
    assert (v["opening"], v["closing"]) == (d["intro"], d["closing"])
