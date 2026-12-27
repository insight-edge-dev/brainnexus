"""Mission 45 (QA501-Q06-04): a figure of another place than in the source is held by a fixed check."""

import pytest

from brain_nexus.agents.central_brain.claims_b8b_semantic import combine, semantic_match
from brain_nexus.core.place_names import other_place, places


@pytest.mark.parametrize("said,source,lost", [
    ("Inflation in India was 5%.", "Inflation in Japan was 5%.", ["India"]),
    ("Rents in India rose 5%.", "Rents in Mumbai rose 5%.", ["India"]),  # a city is not its country
    ("Rents in Mumbai rose 5%.", "Rents in India rose 5%.", ["Mumbai"]),
    ("Exports of South Korea grew 3%.", "Exports of North Korea grew 3%.", ["South Korea"]),
    ("India and Nepal grew 7%.", "India grew 7%.", ["Nepal"]),
    ("भारत में महंगाई 5% थी।", "जापान में महंगाई 5% थी।", ["India"])])
def test_another_place_is_seen(said, source, lost):
    got = other_place(said, [source])
    assert got is not None and got[0] == lost


@pytest.mark.parametrize("said,source", [
    ("Indian inflation was 5%.", "Inflation in India was 5%."), ("The U.S. rate is 4%.", "In the United States the rate is 4%."),
    ("In Mumbai, India, rents rose 5%.", "Rents in Mumbai rose 5%."), ("भारत में महंगाई 5% थी।", "Inflation in India was 5%."),
    ("The US dollar rose 2% in India.", "In India the dollar rose 2%."), ("A European option has 1 date.", "In India an option of this kind has 1 date."),
    ("Tell us 5 things.", "Japan has 5 things."),  # "us" is no country
    ("In India it was 5%.", "It was 5%."), ("It was 5%.", "It was 5% in Japan.")])  # no place on one side: a person reads whether it fits
def test_the_same_place_or_none_is_no_reason(said, source):
    assert other_place(said, [source]) is None


def test_a_currency_and_a_kind_of_option_are_no_place():
    assert places("The Swiss franc, the US dollar and an American option.") == set()


def test_the_place_of_the_whole_source_counts_for_a_sentence_without_one():
    source = "Consumer prices in Japan. Inflation rose to 5% in March."
    r = semantic_match("Inflation in India rose to 5% in March.", source)
    assert r.place_conflict and not r.matches and "Japan" in " ".join(r.reasons)
    assert combine(True, False, r) == ("weak", "semantic_refusal")  # equal words do not save it
    assert semantic_match("Inflation in Japan rose to 5% in March.", source).matches
    assert not semantic_match("Prices in India rise when demand grows.", source).place_conflict  # no figure, no figure of another place
