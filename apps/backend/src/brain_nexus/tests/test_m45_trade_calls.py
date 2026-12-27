"""Mission 45: both errors of the check on calls to buy or sell, measured on lists in English and Hindi (``m45_trade_wording``).

Synthetic sentences. The two sets of known errors are written down here so that they can only become smaller."""

from __future__ import annotations

import pytest

from brain_nexus.agents.central_brain.trade_calls import is_trade_call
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
