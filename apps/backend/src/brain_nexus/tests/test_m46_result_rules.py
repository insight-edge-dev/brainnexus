"""Which reports about a visit count (Mission 46): the plain rules, without a database."""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from brain_nexus.publishing import result_rules as R

NOW = datetime(2026, 12, 20, 12, 0, 30, tzinfo=timezone.utc)
HOUR, DAY = timedelta(hours=1), timedelta(days=1)
JOB = "job-1"


def code(bad):
    return bad and (bad[1] if isinstance(bad, R.Refusal) else bad[0])


def stored(kind, at=NOW - HOUR, via="callback", job=JOB, provider="site", account="shop.example"):
    return {"event_id": f"id-{kind}", "provider_event": f"key-{kind}", "occurred_at": at, "recorded_via": via, "job_id": job,
            "provider": provider, "provider_account": account}


def visit(*kinds, **kw):
    return {k: stored(k, **kw) for k in kinds}


# ---- the report ------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(("kind", "reverses", "definition", "want"), [
    ("click", None, None, None), ("conversion", None, None, None), ("qualified", None, "d", None), ("reversal", "e", None, None),
    ("click", "e", None, "EVENT_INVALID"), ("conversion", None, "d", "EVENT_INVALID"), ("qualified", None, None, "EVENT_INVALID"),
    ("qualified", "e", "d", "EVENT_INVALID"), ("reversal", None, None, "EVENT_INVALID"), ("reversal", "e", "d", "EVENT_INVALID"),
    ("purchase", None, None, "EVENT_INVALID"), ("", None, None, "EVENT_INVALID")])
def test_a_kind_has_its_own_field_and_no_other(kind, reverses, definition, want):
    assert code(R.fields(kind, reverses=reverses, definition=definition)) == want


def test_the_same_words_again_are_a_repetition_and_other_words_a_conflict():
    assert R.repeated("a", "a") is None and code(R.repeated("a", "b")) == "EVENT_CONFLICT"


# ---- times ------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(("kind", "days"), [("click", 28), ("qualified", 28), ("conversion", 28), ("reversal", 180)])
def test_every_kind_has_its_limit(kind, days):
    assert R.MAX_AGE[kind] == timedelta(days=days)
    assert R.timing(kind, NOW - timedelta(days=days), NOW) is None
    late = R.timing(kind, NOW - timedelta(days=days, seconds=1), NOW)
    assert code(late) == "EVENT_TIME" and f"{days} days" in late.message


def test_the_future_is_refused_and_a_small_difference_of_clocks_is_not():
    assert R.timing("click", NOW + timedelta(seconds=R.SKEW_S), NOW) is None
    assert code(R.timing("click", NOW + timedelta(seconds=R.SKEW_S + 1), NOW)) == "EVENT_TIME"


def test_nothing_happens_before_the_piece_was_public():
    since = NOW - HOUR  # 11:00:30
    assert R.timing("click", since, NOW, since) is None and R.timing("click", since.replace(second=0), NOW, since) is None  # whole minutes
    assert code(R.timing("click", since - timedelta(minutes=1), NOW, since)) == "EVENT_TIME"


def test_the_page_says_the_same_limits():
    page = Path(__file__).parents[4] / "frontend/src/lib/conversions-client.ts"
    said = re.search(r'EVENT_TIME: "(.*)"', page.read_text(encoding="utf-8"))[1]
    assert re.findall(r"(\d+) days", said) == [str(R.NEW_EVENT_LIMIT.days), str(R.TAKE_BACK_LIMIT.days)]


def test_since_when_the_public_can_see_a_piece():
    out, seen, opened = NOW - 3 * HOUR, NOW - 2 * HOUR, NOW - HOUR
    hidden = {"privacy_status": "private", "observed_at": seen.isoformat()}
    assert R.public_since({}, out, None, False) == out and R.public_since(None, None, None, False) is None
    assert R.public_since({"observed_at": seen.isoformat().replace("+00:00", "Z")}, out, None, False) == seen
    for unreadable in ("soon", None, "2026-12-20T10:00:00"):  # without a zone nobody knows the moment
        assert R.public_since({"observed_at": unreadable}, out, None, False) == out
    assert R.public_since(hidden, out, None, False) is None and R.public_since(hidden, out, opened, False) == opened
    assert R.public_since({"privacy_status": "private"}, out, None, True) == out  # practice was never public


# ---- the journey ------------------------------------------------------------------------------------------------------------
GOOD = R.Ground(piece={"state": "PUBLISHED", "receipt": {"synthetic": False}, "platform_ref": "ref"}, practice=False, approved=True, removed=False,
                public_since=NOW - DAY, linked=True, page=True, consent={"entry_id": "c"}, source={"entry_id": "s"}, source_page=True)
JOURNEY = {"source": "shop", "expires_on": "2026-12-20"}


def ground(**change):
    return R.Ground(**{**GOOD.__dict__, **change})


def test_a_journey_holds_through_its_last_day():
    assert R.fault(JOURNEY, GOOD, date(2026, 12, 20)) is None and code(R.fault(JOURNEY, GOOD, date(2026, 12, 21))) == "JOURNEY_EXPIRED"


@pytest.mark.parametrize(("change", "want"), [
    ({"piece": None}, "PIECE_NOT_FOUND"), ({"piece": {**GOOD.piece, "state": "HELD"}}, "PIECE_NOT_PUBLISHED"),
    ({"piece": {**GOOD.piece, "receipt": None}}, "PIECE_NOT_PUBLISHED"), ({"piece": {**GOOD.piece, "platform_ref": None}}, "PIECE_NOT_PUBLISHED"),
    ({"piece": {**GOOD.piece, "receipt": {"expires_at": "2026-01-01T00:00:00Z"}}}, "RECEIPT_EXPIRED"),
    ({"piece": {**GOOD.piece, "receipt": {"expires_at": "nobody knows"}}}, "RECEIPT_EXPIRED"), ({"approved": False}, "PIECE_WITHDRAWN"),
    ({"removed": True}, "PIECE_WITHDRAWN"), ({"public_since": None}, "PIECE_NOT_PUBLISHED"), ({"page": False}, "DESTINATION_NOT_REGISTERED"),
    ({"linked": False}, "LINK_NOT_IN_PIECE"), ({"consent": None}, "CONSENT_MISSING"), ({"source": None}, "SOURCE_NOT_REGISTERED"),
    ({"source_page": False}, "SOURCE_OF_ANOTHER_PAGE")])
def test_one_thing_that_is_not_true_is_enough(change, want):
    got = R.fault(JOURNEY, ground(**change), date(2026, 12, 20))
    assert code(got) == want and len(got[1]) > 10


def test_a_journey_without_a_source_asks_for_none_and_no_website_reports_for_it():
    alone = {**JOURNEY, "source": None}
    assert R.fault(alone, ground(source=None, source_page=False), date(2026, 12, 20)) is None
    assert R.reporter(alone, "person", None) is None and R.reporter(JOURNEY, "person", None) is None and R.reporter(JOURNEY, "callback", "shop") is None
    for j, source in ((alone, "shop"), (JOURNEY, "other")):
        assert code(R.reporter(j, "callback", source)) == "SOURCE_OF_ANOTHER_JOURNEY"


# ---- the visit --------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("kind", ["qualified", "conversion"])
def test_a_later_step_needs_an_earlier_click_of_the_same_piece(kind):
    at = NOW - HOUR
    assert R.follows(visit("click"), kind, at, "callback", JOB) is None  # the same moment is not earlier than the click
    assert code(R.follows({}, kind, at, "callback", JOB)) == "ORDER"
    assert code(R.follows(visit("click"), kind, at - timedelta(seconds=1), "callback", JOB)) == "ORDER"
    assert code(R.follows(visit("click", job="job-2"), kind, at, "callback", JOB)) == "ORDER"  # the journey names another piece now


def test_a_visit_has_one_event_of_each_kind_and_one_way_of_reporting():
    assert R.follows({}, "click", NOW, "callback", JOB) is None
    for kind in ("click", "qualified", "conversion"):
        full = visit("click", kind)
        assert code(R.follows(full, kind, NOW, "callback", JOB)) == "ALREADY_COUNTED"
        assert code(R.follows(full, kind, NOW, "person", JOB)) == "MIXED_SOURCES"
    assert R.follows(visit("click", "qualified"), "conversion", NOW, "callback", JOB) is None  # neither stands in the way of the other
    assert R.follows(visit("click", "conversion"), "qualified", NOW, "callback", JOB) is None


def test_a_counted_result_is_taken_back_once_by_its_own_reporter():
    v = visit("click", "conversion")

    def ask(seen=v, named="key-conversion", at=NOW, via="callback", provider="site", account="shop.example"):
        return code(R.undone(seen, named, at, via, provider, account))

    assert ask() is None and ask(named="id-conversion") is None and ask(at=NOW - HOUR) is None
    assert ask(seen={}) == ask(seen=visit("click")) == ask(named="key-click") == ask(named=None) == "ORDER"
    assert ask(at=NOW - HOUR - timedelta(seconds=1)) == "ORDER"
    assert ask(via="person") == "MIXED_SOURCES"
    assert ask(account="other.example") == ask(provider="other") == "SOURCE_OF_ANOTHER_JOURNEY"
    assert ask(seen=visit("click", "conversion", "reversal")) == "ALREADY_COUNTED"


def test_only_the_definition_in_force_makes_a_visit_qualified():
    assert R.definition("a", "a") is None
    assert code(R.definition("a", None)) == "DEFINITION_MISSING" and code(R.definition("a", "b")) == "DEFINITION_CHANGED"
