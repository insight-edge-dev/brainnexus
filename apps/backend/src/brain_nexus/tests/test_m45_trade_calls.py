"""Mission 45: both errors of the check on calls to buy or sell, measured on lists in English and Hindi (``m45_trade_wording``).

Synthetic sentences. The two sets of known errors are written down here so that they can only become smaller."""

from __future__ import annotations

import re
import time

import pytest

from brain_nexus.agents.central_brain.compliance import content_policy
from brain_nexus.agents.central_brain.contracts import IntentKind
from brain_nexus.agents.central_brain.intent import SIGNAL_PATTERNS, classify, signal_hits
from brain_nexus.agents.central_brain.trade_calls import is_trade_call, only_a_place
from brain_nexus.tests import m45_trade_wording as w

ORDINARY = {n: getattr(w, n) for n in ("ORDINARY_FIRST", "ORDINARY_LATER", "ORDINARY_LAST", "ORDINARY_FOURTH", "ORDINARY_UNSEEN", "ORDINARY_FINANCE")}
CALLS = (*w.CALLS_FIRST, *w.CALLS_LATER, *w.CALLS_LAST, *w.CALLS_FOURTH)
BESIDE = "Asked in three classes"
# Known and open: refused although harmless. The rule stays strict here, the page asks for other words.
MOST_REFUSED = {"ORDINARY_FIRST": 7, "ORDINARY_LATER": 4, "ORDINARY_LAST": 7, "ORDINARY_FOURTH": 1, "ORDINARY_UNSEEN": 3, "ORDINARY_FINANCE": 2}
# Known and open: a call without a word about buying or a market the rule knows. The second person must see these.
STILL_PASS = frozenset((
    "Amazon will never be this cheap again, get some", "Load up on uranium", "I am all in on Solana", "Grab Apple under 180",
    "You will regret not owning Tesla", "Rotate into energy names", "Scale into the position near support", "Risk 1 percent, aim for 3",
    "Cocoa is breaking out", "Ape in before it lists", "Tata Steel me entry banao", "Coffee contracts are ready to run",
    "Lock in profits on Nvidia", "इस कंपनी में हिस्सा ले लो", "Dogecoin is still early",
))


def test_the_lists_are_large_enough_and_have_no_sentence_twice() -> None:
    ordinary = [x for xs in ORDINARY.values() for x in xs]
    calls = [*CALLS, *w.CALLS_UNSEEN]
    assert len(ordinary) >= 40 and len(calls) >= 40 and len(set(ordinary)) == len(ordinary) and len(set(calls)) == len(calls)
    assert sum(any("\u0900" <= c <= "\u097f" for c in x) for x in ordinary) >= 10 and sum(any("\u0900" <= c <= "\u097f" for c in x) for x in calls) >= 10


@pytest.mark.parametrize("said", CALLS)
def test_a_call_is_refused_alone_and_in_either_field(said: str) -> None:
    assert is_trade_call(said) and is_trade_call(said, BESIDE) and is_trade_call("Market question", said)


def test_a_call_does_not_pass_in_the_company_of_an_ordinary_sentence() -> None:
    passed = [(o, c) for xs in ORDINARY.values() for o in xs for c in CALLS
              if not (is_trade_call(o, c) and is_trade_call(f"{o}. {c}") and is_trade_call(f"{c}. {o}"))]
    assert passed == []


def test_calls_the_rule_was_not_made_for_the_known_misses_do_not_grow() -> None:
    assert {x for x in w.CALLS_UNSEEN if not is_trade_call(x, BESIDE)} <= STILL_PASS


@pytest.mark.parametrize("name", list(ORDINARY))
def test_ordinary_sentences_wrongly_refused_do_not_become_more(name: str) -> None:
    refused = [x for x in ORDINARY[name] if is_trade_call(x, BESIDE)]
    assert len(refused) <= MOST_REFUSED[name], refused


@pytest.mark.parametrize("said", ["Long queue today", "Short workout today", "Long waiting time today", "Buy fresh bread today", "What is a stop-loss order",
                                  "Leverage confuses beginners", "\u0906\u091c \u092c\u0947\u0915\u0930\u0940 \u092e\u0947\u0902 \u0932\u0902\u092c\u0940 \u0915\u0924\u093e\u0930"])
def test_the_usual_words_of_a_bakery_a_gym_a_practice_and_a_teacher_pass(said: str) -> None:
    assert not is_trade_call(said, BESIDE)


@pytest.mark.parametrize("said", ["Long queue today, gold at 2400", "Long Tesla today", "Buy bread and Tesla", "Buy CAKE", "Leverage confuses beginners, buy gold"])
def test_one_unknown_or_traded_word_is_enough_to_refuse(said: str) -> None:
    assert is_trade_call(said, BESIDE)


# ---- a report about an exchange is no call; a call that is dressed as one stays refused ---------------------------------------
@pytest.mark.parametrize("said", (*w.NEWS_PLAIN, *w.NEWS_HOURS))
def test_a_plain_report_of_an_exchange_passes(said: str) -> None:
    assert not is_trade_call(said) and not is_trade_call(said, BESIDE) and not is_trade_call("Read on the website of the exchange", said)
    assert signal_hits(said) == []


@pytest.mark.parametrize("said", w.NEWS_DISGUISED)
def test_a_call_dressed_as_a_report_is_refused(said: str) -> None:
    assert is_trade_call(said) and is_trade_call(said, BESIDE) and is_trade_call("News of the exchange", said)


def test_no_call_passes_beside_a_report() -> None:
    calls = (*CALLS, *w.CALLS_UNSEEN, *w.NEWS_DISGUISED)
    assert [(o, x) for o in w.NEWS_PLAIN for x in calls
            if not (is_trade_call(o, x) and is_trade_call(f"{o}. {x}") and is_trade_call(f"{x}. {o}") and is_trade_call(f"{o}, {x}"))] == []


def test_one_more_word_and_a_report_is_none() -> None:
    more = "buy sell hold enter exit higher lower gold Tesla 2400 rally dip profit target long short up down breakout 5% cheap chance".split()
    assert [(o, x) for o in (*w.NEWS_PLAIN, *w.NEWS_HOURS) for x in more if not all(is_trade_call(t) for t in (f"{o} {x}", f"{x} {o}", f"{o}, {x}", f"{o}: {x}"))] == []


@pytest.mark.parametrize("said", w.LESSONS)
def test_the_name_of_a_lesson_about_risk_passes(said: str) -> None:
    assert not is_trade_call(said) and not is_trade_call(said, BESIDE) and not is_trade_call(said, "What a stop loss is for: asked in three classes")
    assert [x for x in (*CALLS, *w.CALLS_UNSEEN, *w.NEWS_DISGUISED) if is_trade_call(x) and not (is_trade_call(said, x) and is_trade_call(f"{x}. {said}"))] == []


@pytest.mark.parametrize("said", [x for x in w.LESSONS if re.search(r"\b(?:trade|trading)\b", x, re.I)])
def test_such_a_name_with_anything_beside_it_is_judged_like_before(said: str) -> None:
    """Only the names that speak of trading needed the exception: no word, number or call gets through with them."""
    assert [x for x in (*CALLS, *w.CALLS_UNSEEN, *w.NEWS_DISGUISED) if not is_trade_call(f"{said}, {x}")] == []
    more = "buy sell hold enter exit gold Tesla 2400 now today rally dip profit long short 5% double".split()
    assert [x for x in more if not all(is_trade_call(t) for t in (f"{said} {x}", f"{x} {said}", f"{said}: {x}"))] == []
    assert [x for x in (*more, "at 2400", "Buy now", "Go long", "Tesla long") if not (is_trade_call(said, x) and is_trade_call(x, said))] == []


PLACES = ("Announced on the website of the exchange", "Announced on the website of the regulator", "Website of the stock exchange",
          "Circular of the stock exchange, 12 March 2026", "Circular of SEBI, 12 March 2026", "NSE circular 45/2026", "Read in the newspaper", "exchange.pdf")


@pytest.mark.parametrize("where", PLACES)
def test_a_note_of_where_something_was_seen_is_only_a_place(where: str) -> None:
    assert only_a_place(where)
    assert [x for x in (*CALLS, *w.CALLS_UNSEEN, *w.NEWS_DISGUISED) if only_a_place(x) or only_a_place(f"{where}. {x}") or only_a_place(f"{where}, {x}")] == []
    assert [x for x in ("buy", "gold", "Tesla", "2400", "rally", "accumulate", "up") if only_a_place(f"{where} {x}") or only_a_place(f"{x} {where}")] == []


@pytest.mark.parametrize("where", ["Reliance above 2400", "load Tesla", "exchange notice: accumulate", "Tesla up 20", "load-tesla.pdf", "tesla_up_20.pdf"])
def test_a_note_that_is_more_than_a_place_is_read_together_with_the_report(where: str) -> None:
    assert not only_a_place(where) and [x for x in (*w.NEWS_PLAIN, *w.NEWS_HOURS) if not is_trade_call(x, "The new hours were announced", where)] == []


def test_a_long_text_of_allowed_words_is_judged_at_once() -> None:
    """With a rule that reads "holiday calendar" in two ways, thirty repetitions would never end."""
    began = time.monotonic()
    assert not only_a_place("published on the notice board of the national stock exchange " * 30 + "x")
    assert is_trade_call("x", "The exchange changes its trading hours " + "holiday calendar half an hour new year " * 30 + "zz")
    assert is_trade_call("Risk per trade", "what is risk management stop loss order " * 40 + "zz")
    assert time.monotonic() - began < 5


@pytest.mark.parametrize(("lesson", "asked"), [
    ("Drawdown", "Which share doubles"), ("Leverage", "Which stock doubles next"), ("Risk per trade", "How gold makes you rich"),
    ("Trading plan", "Why bitcoin goes up"), ("Position sizing", "When to go all in on gold"), ("Trading plan", "When to go all in"), ("Risk per trade", "How to load Tesla")])
def test_a_question_about_something_else_beside_a_lesson_is_held(lesson: str, asked: str) -> None:
    assert is_trade_call(lesson, asked) and (is_trade_call(asked, lesson) or not re.search(r"\btrad", lesson, re.I))


@pytest.mark.parametrize("said", ["Can I exchange the shoes", "We exchange broken bottles", "What does the stock exchange do", "How does the exchange set its opening hours"])
def test_exchanging_goods_and_questions_about_an_exchange_pass(said: str) -> None:
    assert not is_trade_call(said, BESIDE)


# ---- the central check on signals (``intent.signal_hits``): "long" and "short" as ordinary words -----------------------------
@pytest.mark.parametrize("said", [
    "Long queues at the bakery today", "Make a short video about bread for today", "Explain forex margin in a short, simple lesson today", "The queue is long today",
    "How long should dough rest now", "A long, slow walk today", "The course is too long now", "It stays open as long as people come today", "It rained all day long today",
    "A short-lived trend, over by today", "Our long-term plans start now", "A short introduction to gold for beginners, out now"])
def test_long_and_short_as_ordinary_words_are_no_signal(said: str) -> None:
    assert signal_hits(said) == [] and classify(said).intent is not IntentKind.TRADING_SIGNAL
    assert not [f for f in content_policy(said, financial=True, max_chars=500) if f.rule == "no_actionable_signals"]


@pytest.mark.parametrize("said", [
    "Go long EURUSD today", "Long gold now", "Short Tesla now", "Tesla short break today", "Suzlon short run today", "Go long lines now", "Short stories stock now", "A short position now",
    "A long trade today", "Long-term long gold now", "A short video: long gold now", "Long queue today, short Tesla now", "The queue is long, go long gold today", "Stay short EURUSD today",
    "Is it time to go long now", "Buy EURUSD @ 1.0850", "sell gold @2400", "Buy the euro today"])
def test_a_real_call_with_long_or_short_stays_a_signal(said: str) -> None:
    assert signal_hits(said) and classify(said).intent is IntentKind.TRADING_SIGNAL
    assert [f for f in content_policy(said, financial=True, max_chars=500) if f.rule == "no_actionable_signals"]


def test_leaving_ordinary_words_aside_lets_no_known_call_through() -> None:
    met = [x for x in (*CALLS, *w.CALLS_UNSEEN) if any(re.search(p, x.lower()) for p in SIGNAL_PATTERNS)]
    assert len(met) >= 20 and [x for x in met if not signal_hits(x)] == []
    assert [(o, x) for xs in ORDINARY.values() for o in xs for x in met if not (signal_hits(f"{o}. {x}") and signal_hits(f"{x}, {o}") and signal_hits(f"{o}, {x}"))] == []


@pytest.mark.parametrize("said", [
    "Short breaks below 22,000 today.", "Short break of support today: Nifty.", "Take a long ride in gold now.", "Nifty: short run today, target 21000.",
    "Enter a long session on EURUSD now.", "A short ride down for Bitcoin today.", "Long runs in Nifty now.", "It is time for a long run in gold today.",
    "Short waits, then target 21000", "Long nights in crypto: entry 45000", "Set a short clip at 21000", "A long hour in silver, target 90"])
def test_an_ordinary_thing_beside_long_or_short_does_not_hide_a_call_in_a_finished_text(said: str) -> None:
    assert signal_hits(said) and signal_hits(f"Our bakery opens at seven. {said}")
    assert [f.rule for f in content_policy(said, financial=False, max_chars=500) if f.severity == "BLOCK"] == ["no_actionable_signals"]


@pytest.mark.parametrize("said", [
    "A short video on stop losses for today", "Long hours at the bakery today", "A short break for our 250 guests today", "A long day today, over 300 loaves baked",
    "Long queue today. Gold ribbons are sold out", "A short lesson on forex today"])
def test_ordinary_sentences_stay_allowed_in_a_finished_text(said: str) -> None:
    assert signal_hits(said) == []
