"""Mission 45 (T015, independent look): what turns a subject into another one is not called nearly the same; the same subject in
other words still is."""

from __future__ import annotations

import pytest

from brain_nexus.agents.central_brain.topic_choice import _none_left, alike, next_open, same_topic


@pytest.mark.parametrize(("a", "b"), [
    ("Stop loss for long positions", "Stop loss for short positions"),
    ("How to trade gold in a rising market", "How to trade gold in a falling market"),
    ("How a call option works on expiry day", "How a put option works on expiry day"),
    ("Fixed rate home loans explained", "Floating rate home loans explained"),
    ("How to save tax before March", "How to save tax after March"),
    ("Bread with yeast at home", "Bread without yeast at home"),
    ("Risk of 10% per trade explained", "Risk of 25% per trade explained"),
    ("लंबी अवधि का निवेश कैसे करें", "छोटी अवधि का निवेश कैसे करें"),
    ("How to set a stop-loss on gold", "How to set a stop-loss on silver"),
    ("EUR/USD trading hours", "GBP/USD trading hours"),
    ("What a rate cut means for loans", "What a rate hike means for loans"),
    ("Weight loss after pregnancy", "Weight gain after pregnancy"),
    ("Risk per trade basics for forex beginners", "Risk management basics for forex beginners"),
    ("Gluten-free bread at home", "Bread at home"),
    ("Gluten-free sourdough bread at home", "Sourdough bread at home"),
    ("Morning workout in 10 minutes", "Morning workout in 20 minutes"),
    ("Morning workout at home", "Morning workout at home in 10 minutes"),
    ("बचत का आसान तरीका", "निवेश का आसान तरीका"),
    ("Opening a bank account online", "Opening a bank account online in Dubai"),
    ("How to read a balance sheet", "How to read a balance sheet of Tesla"),
    ("Stop loss orders on gold", "Stop loss orders on gold futures"),
    ("Healthy lunch boxes for school", "Healthy lunch boxes for work"),
    ("Leverage explained simply", "Leverage in practice"),
])
def test_opposites_and_other_figures_are_other_subjects(a, b):
    assert not same_topic(a, b) and not same_topic(b, a)


@pytest.mark.parametrize(("a", "b"), [
    ("Feeding a sourdough starter", "How feeding a sourdough starter works"),
    ("Support and resistance", "Resistance and support levels"),
    ("Long and short positions", "Short and long positions explained"),
    ("5 tips for feeding a sourdough starter", "7 tips for feeding a sourdough starter"),
    ("Scoring a round loaf", "Scoring a round loaf with a knife"),
    ("Risk of 10% per trade", "Risk of 10% per trade explained"),
    ("Feeding a sourdough starter", "How to feed a sourdough starter"),
    ("Feeding a sourdough starter", "Feeding the sourdough starter daily"),
    ("Preheating a baking stone", "Preheating a baking stone well"),
    ("What is a stop loss order", "Stop loss orders explained simply"),
    ("How to set a stop-loss on gold", "Setting a stop loss on gold"),
    ("What a rate cut means for loans", "Rate cuts and loans explained"),
    ("EUR/USD trading hours", "What are the trading hours of EUR/USD"),
    ("Risk per trade for beginners", "Risk per trade explained simply"),
    ("Morning workout in 10 minutes", "10 minutes morning workout for beginners"),
    ("Gluten-free bread at home", "How to make gluten free bread at home"),
    ("लंबी अवधि का निवेश कैसे करें", "लंबी अवधि का निवेश क्या है"),
])
def test_the_same_subject_in_other_words_stays_the_same(a, b):
    assert same_topic(a, b) and same_topic(b, a)


def test_a_run_passes_over_the_same_subject_and_never_over_a_similar_one():
    assert next_open(["Stop loss orders on silver", "Lot size"], 0, ["Stop loss orders on gold"]) == (0, [])
    assert next_open(["Setting a stop loss on gold", "Lot size"], 0, ["How to set a stop-loss on gold"])[0] == 1
    assert alike("Stop loss orders on silver", "Stop loss orders on gold") and not alike("Lot size", "Stop loss orders on gold")


def test_the_calendar_takes_the_same_words_once_in_whatever_order():
    """Open: which of two moves the other is not seen. The calendar would refuse the second entry anyway, so it is said before."""
    assert same_topic("How inflation moves the dollar", "How the dollar moves inflation")


def test_the_reason_without_a_subject_is_the_true_one():
    planned, short = {"excluded": "already planned: 'Lot size'"}, {"excluded": "score below 0.4"}
    assert _none_left([planned, planned]) == ("every subject of the approved notes is already planned or was made before; "
                                              "approve a note about a new subject, or name the subject yourself")
    assert _none_left([short]) == "no approved knowledge item qualifies as a topic"
    assert _none_left([planned, short]).startswith("1 of 2 subjects of the approved notes are already planned") and "score below 0.4" in _none_left([planned, short])
