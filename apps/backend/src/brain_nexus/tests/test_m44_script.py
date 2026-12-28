"""Mission 44 (OP-11): the script of a real piece. A fake model answers; no provider, no key, no spend."""

from __future__ import annotations

import copy
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from brain_nexus.agents.central_brain import production_b9c as pb
from brain_nexus.agents.central_brain import production_design as pd
from brain_nexus.agents.central_brain import production_script as ps
from brain_nexus.agents.central_brain.intelligence import script_task as sc
from brain_nexus.agents.central_brain.intelligence.base import run_brain_task, task_purpose
from brain_nexus.agents.central_brain.model_tasks import ModelTaskHeld, TaskBinding
from brain_nexus.connectors.provider_types import ProviderResponse, Usage
from brain_nexus.scenarios.runner import _Held

FACTS = [
    {"item_id": "f1", "text": "Risk management means deciding in advance how much of your account you are prepared to lose on a"
                              " single forex trade, and writing that limit down before you open a position."},
    {"item_id": "f2", "text": "A stop-loss order closes a forex position at a pre-set level to limit a loss. Place it where your"
                              " trade idea is proven wrong, not where it feels comfortable."},
    {"item_id": "f3", "text": "Position sizing sets how large a forex trade is, so that the distance to the stop-loss and the size"
                              " together stay inside the loss you accepted before the trade."}]
GOOD = {
    "title": "Decide your loss before you trade", "hook": "Do you know what one trade may cost you before you open it?",
    "key_message": {"text": "A calm trader sets the limit first and lets the plan decide the rest of the trade.",
                    "evidence_ids": ["f1"]},
    "points": [
        {"heading": "Write down your limit", "text": "Decide in advance how much of your account you are prepared to lose on a "
         "single trade, and write that limit down.", "evidence_ids": ["f1"]},
        {"heading": "Give the stop a reason", "text": "A stop-loss order closes the position at a level you set before. Place it "
         "where your idea is proven wrong.", "evidence_ids": ["f2"]},
        {"heading": "Let the size follow", "text": "Position size comes last, so that the distance to the stop-loss stays inside "
         "the loss you accepted.", "evidence_ids": ["f3"]}],
    "closing": "Set the limit while you are calm, because nobody decides well in a hurry.",
    "pictures": {
        "place": "A small home trading desk by a wide window at dusk, two monitors with soft, unreadable light, a bookshelf behind",
        "opening": "A trader seen from behind sits still before two monitors with blurred candlestick shapes, wide view",
        "points": ["Close view of a hand writing a plan in a paper notebook beside a dark laptop, pen in sharp focus",
                   "A low side view along the edge of a glowing monitor, one soft price path far out of focus",
                   "A calculator and a trade journal lie next to a keyboard under one warm lamp, seen from above"],
        "closing": "An empty office chair is turned away from the dimmed screens, the evening city soft outside"},
    "scenes": [{"treatment": "place", "diagram": ""}, {"treatment": "place", "diagram": ""},
               {"treatment": "diagram", "diagram": "price falls to the stop level and the trade closes"},
               {"treatment": "diagram", "diagram": "a wider stop means a smaller position"}, {"treatment": "place", "diagram": ""}]}


class Rows(list):
    """An empty answer of the database."""

    def all(self):
        return self

    def first(self):
        return None


class Model:
    def __init__(self, *answers):
        self.answers, self.asked = list(answers), []

    def execute(self, request, *, cancel=None):
        self.asked.append(request)
        import json
        return ProviderResponse(idempotency_key=request.idempotency_key, provider_id="openai", model_id="m-text",
                                operation=request.operation, output_text=json.dumps(self.answers.pop(0)),
                                synthetic=False, usage=Usage(cost_microcredits=100, cost_status="KNOWN"))

    def estimate_microcredits(self, _r):
        return 1000

    def remaining_microcredits(self):
        return 100_000


def ask(*answers, fmt="faceless_short", language="en", topic="Loss limits for forex beginners", facts=FACTS, said=()):
    m = Model(*answers)
    rt = SimpleNamespace(binding=TaskBinding(tenant_id="t", brand_id="b", workflow_id="W12", step_id="s", run_id="r",
                                             correlation_id="r", provider_id="openai", mode="provider"),
                         handle=m, step=SimpleNamespace(role_id="A15", capability_id="C096"))
    return run_brain_task(sc.SCRIPT_WRITING, {"topic": topic, "format": fmt, "language": language, "knowledge": facts,
                                              **({"client_said": said} if said else {})}, rt), m


def changed(**kw):
    d = copy.deepcopy(GOOD)
    d.update(kw)
    return d


def test_a_script_is_written_from_the_approved_facts_only():
    res, m = ask(GOOD)
    assert res.output.title == GOOD["title"] and res.provenance.synthetic is False and len(m.asked) == 1
    said = " ".join(p.text for x in m.asked[0].messages for p in x.parts)
    assert all(f["text"][:60] in said for f in FACTS) and "words_max=120" in said
    assert m.asked[0].options["purpose"] == "script_writing" == task_purpose(sc.TASK)


@pytest.mark.parametrize("bad", [
    changed(points=GOOD["points"][:2]), changed(closing=GOOD["hook"]),
    changed(pictures={**GOOD["pictures"], "opening": "Photo of piles of gold beside a rising chart on a big screen"}),
    changed(pictures={**GOOD["pictures"], "closing": GOOD["pictures"]["opening"]}),
    changed(pictures={**GOOD["pictures"], "closing": "A tailor seen from behind lays a paper pattern over cloth in a quiet workroom"}),
    changed(pictures={**GOOD["pictures"], "closing": "A trading monitor showing prices in large readable numbers, close view at dusk"}),
    changed(scenes=GOOD["scenes"][:3]), changed(scenes=[{"treatment": "presenter", "diagram": ""}, *GOOD["scenes"][1:]]),
    changed(points=[*GOOD["points"][:2], {**GOOD["points"][2], "text": "Cats like warm places near the kitchen in winter, "
                                          "and they sleep there for many quiet hours."}])])
def test_a_wrong_form_is_sent_back_once(bad):
    res, m = ask(bad, GOOD)
    assert res.output.title == GOOD["title"] and len(m.asked) == 2
    with pytest.raises(ModelTaskHeld):
        ask(bad, bad)


def test_a_repair_says_which_field_missed_which_limit():
    """D-57: the provider never sees our length limits, and the first real thumbnail was held for one it was not told."""
    res, m = ask(changed(pictures={**GOOD["pictures"], "opening": "A desk"}), GOOD)
    told = m.asked[1].messages[-1].parts[-1].text
    assert res.output.title == GOOD["title"] and "pictures.opening: string_too_short (at least 20 characters)" in told


def test_a_picture_too_many_costs_no_piece():
    extra = [*GOOD["pictures"]["points"], "none"]
    res, m = ask(changed(pictures={**GOOD["pictures"], "points": extra}))
    assert len(m.asked) == 1 and list(res.output.pictures.points) == GOOD["pictures"]["points"]


def test_a_presenter_says_little_on_camera():
    short = changed(key_message={**GOOD["key_message"], "text": "A written limit keeps one bad trade small."},
                    closing="Write the limit down before you begin.")
    res, m = ask({**short, "closing": "Write the limit down before you begin, then stay with it calmly until the whole trade is over."}, short,
                 fmt="presenter_short")
    asked = [" ".join(p.text for x in r.messages for p in x.parts) for r in m.asked]
    assert res.output.closing == short["closing"] and "words_closing_max=12" in asked[0]
    assert len(asked) == 2 and "words in closing, at most 12" in asked[1]


@pytest.mark.parametrize("text", [
    "This method gives guaranteed profits on every single trade that you decide to open with your account today.",
    "Decide in advance to risk 2% of your account on a single trade, and write that limit down first."])
def test_a_promise_or_an_unknown_figure_is_never_asked_for_again(text):
    bad = changed(points=[{**GOOD["points"][0], "text": text}, *GOOD["points"][1:]])
    with pytest.raises(ModelTaskHeld) as e:
        ask(bad, GOOD)
    assert "never repaired" in str(e.value.reason) and len(e.value.attempts) == 1


def ctx(effective="real", script=None, answer=None, held=None):
    def run(key, inp):
        if held:
            raise held
        return copy.deepcopy(answer), {"kind": "real" if effective == "real" else "deterministic", "model_id": "m-text"}

    st = {"full": {"intent": {"domain": "finance.forex"}, "result": {"payload": "sample words", "claims": [1]}}}
    nothing = SimpleNamespace(scalar=lambda: None, scalars=list, mappings=Rows)  # a brand that registered no page and chose no engine
    db = SimpleNamespace(scoped=lambda *_a: nullcontext(SimpleNamespace(execute=lambda *_a: nothing)))
    c = SimpleNamespace(req={"topic": "Loss limits"}, st=st, spec=SimpleNamespace(key="shorts"), co=SimpleNamespace(svc=SimpleNamespace(db=db)),
                        p=SimpleNamespace(scope=SimpleNamespace(tenant_id="t")), ai=SimpleNamespace(effective_mode=effective, run=run, refusals=[
        {"code": "NO_APPROVED_SPEND_CAP", "detail": "x"}]), _facts=lambda: FACTS,
                        runner=SimpleNamespace(_art=lambda *_a: None, brand_id="b", property_id=None, out_dir=SimpleNamespace(name="run-1")))
    c.remember = lambda k, v: st.__setitem__(k, v)
    return c, SimpleNamespace(evidence={}, reason="", artifacts=[])


def test_the_run_reads_and_approves_the_words_that_were_written():
    c, rec = ctx(answer=GOOD)
    ps.write(c, rec, format_key="faceless_short", platform="youtube", language="en")
    s = c.st["script"]
    full = ps.overlay(c.st["full"], s)
    assert GOOD["points"][0]["text"] in full["result"]["payload"] and "sample words" not in full["result"]["payload"]
    assert s["notice"] in full["result"]["payload"] and full["result"]["payload_sha256"] == s["sha256"]
    assert s["link"]["code"] == "NO_PAGE" and "cta" not in s  # Mission 45: no registered page, no link, and it says so
    copy_ = ps.copy_of(s, "run-1")
    assert copy_["exact"] and len(copy_["pictures"]) == len(copy_["points"]) + 2 and s["sources"] == ["f1", "f2", "f3"]


def test_without_the_model_there_is_no_script_and_no_other_text():
    c, rec = ctx(effective="deterministic", answer=GOOD)
    with pytest.raises(_Held) as h:
        ps.write(c, rec, format_key="faceless_short", platform="youtube", language="en")
    assert "REAL_SCRIPT_MISSING" in h.value.reason and "NO_APPROVED_SPEND_CAP" in h.value.reason and "script" not in c.st


def test_every_format_a_run_can_make_has_a_shape_and_a_ceiling():
    from brain_nexus.media.piece_limits import MOST

    makes = {x for v in pd.MAKES.values() for x in v} | {v[0] for v in pd.FORMAT.values()}
    assert makes == set(sc.SHAPES) == set(pd.REAL_PIECE)
    for f in makes:  # a picture for every scene the script can have
        kind = f in ("educational_graphic", "social_static", "financial_infographic", "youtube_thumbnail", "article")  # one picture, or none
        assert kind or MOST[f].pictures >= sc.SHAPES[f].points[1] + 2, f
    with pytest.raises(ValueError):
        pb.ProductionRunCreate(brand_id="b", pipeline="static", design={"format": "presenter_short"})


@pytest.mark.parametrize("item,want", [
    ({"role": "artwork", "provider_id": "openai", "status": "FAILED", "reason": "CONTENT_REFUSED"}, "artwork u02 (openai): FAILED"),
    ({"role": "narration", "provider_id": "elevenlabs", "status": "NOT_SENT", "reason": "STOPPED"}, "narration u02 (elevenlabs)"),
    ({"role": "presenter", "provider_id": "heygen", "status": "UNCERTAIN", "reason": "TIMEOUT"}, "presenter u02 (heygen)")])
def test_a_missing_asset_names_itself_its_provider_and_the_reason(item, want):
    real = {"status": "INCOMPLETE", "items": [{"need_id": "x:u02", "unit_id": "u02", "required": True, **item}], "codes": []}
    gone = pd._missing(real)
    assert want in pd.Blocked(gone, {}).reason and gone[0]["reason"] == item["reason"]
    assert pd._missing({"status": "REFUSED", "codes": ["NO_GO"], "items": []})[0]["reason"] == "NO_GO"
    assert not pd._missing({"status": "COMPLETE", "items": [{**real["items"][0], "status": "READY"}]})


def test_a_long_topic_gives_a_headline_that_fits_and_no_piece_is_held_for_it():
    from brain_nexus.agents.central_brain.skills_creative import HEADLINE_MAX, graphic_title

    assert graphic_title("stop-loss basics", ": the basics") == "Stop-loss basics: the basics"
    assert graphic_title("Writing a forex trading journal every day for beginners", ": the basics") == \
        "Writing a forex trading journal every day for beginners"
    long = graphic_title("Risk per trade and position sizing step by step for forex beginners", ": the basics")
    assert long == "Risk per trade and position sizing step by step for forex" and len(long) <= HEADLINE_MAX


def test_the_writer_of_the_benchmark_tests_keeps_the_form_of_every_piece():
    """Otherwise the full stage would only show the faults of its stand-in writer."""
    from types import SimpleNamespace as N

    from brain_nexus.agents.central_brain.intelligence import script_task as S
    from brain_nexus.media.benchmark import pieces as P
    from brain_nexus.tests import m44_real as MR

    told = MR.facts()
    ev = "\n".join(f"<<<EVIDENCE evidence_id=ev{i} trust=trusted kind=knowledge>>>\n{c}\n<<<END" for i, (_t, c) in enumerate(told))
    for form, lang in {(p.format, p.language or "en") for p in P.PIECES}:
        s = S.SHAPES[form]
        ask = f"points_min={s.points[0]} words_per_point={s.per_point} spoken={s.spoken} language={lang}" + (
            f" words_opening_max={s.on_camera[0]}" if s.on_camera else "")
        out = S.ScriptOut.model_validate(MR.script(N(messages=[N(parts=[N(text=f"{ask}\n{ev}")])])))
        given = N(format=form, language=lang, category="", topic="Forex for beginners",
                  knowledge=[N(item_id=f"ev{i}", text=c) for i, (_t, c) in enumerate(told)])
        assert S._checks(out, given, None) == [], (form, lang)


def test_a_topic_that_counts_asks_for_exactly_that_many_points():
    """"Three checks before a trade" came with four points (M47)."""
    from types import SimpleNamespace

    from brain_nexus.agents.central_brain.intelligence import script_task as S

    ask = lambda topic, form: S._how_many(SimpleNamespace(topic=topic, format=form))  # noqa: E731
    assert ask("Three checks before you open a trade", "carousel") == (3, 3) and ask("4 rules for the loss on a trade", "faceless_short") == (4, 4)
    assert ask("How to place a stop-loss", "carousel") == S.SHAPES["carousel"].points
    assert ask("Six signs of a tired trader", "carousel") == S.SHAPES["carousel"].points  # it cannot hold six: the title then counts nothing
