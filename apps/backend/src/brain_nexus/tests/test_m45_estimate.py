"""The estimate of the next four weeks (Mission 45, C124): never without its range and assumption, nothing below the minimum, real and practice
apart, and compared with what came."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, time, timedelta, timezone

import pytest
from sqlalchemy import text

from brain_nexus.publishing import estimate as E
from brain_nexus.tests.test_m45_conversions import B, B2, H, NOW, T1, event, http, ready, report, send, totals, visit  # noqa: F401 (fixtures)


@pytest.mark.parametrize(("weeks", "all_of_it", "state"), [
    ([2, 1, 1, 1, 1, 1, 1, 1], True, "too_few"),  # nine results
    ([0, 0, 0, 0, 0, 0, 0, 90], True, "too_few"),  # one busy week
    ([5, 5, 5, 0, 0, 0, 0, 0], True, "too_few"),
    ([0] * 8, True, "too_few"),
    ([9] * 8, False, "too_short")])
def test_without_a_basis_there_is_no_number(weeks, all_of_it, state):
    x = E.rule(weeks, all_of_it)
    assert x["state"] == state and (x["value"], x["low"], x["high"]) == (None, None, None) and x["results"] == sum(weeks)


def test_the_range_follows_how_much_the_weeks_differ():
    even, uneven = E.rule([5] * 8, True), E.rule([0, 10] * 4, True)
    assert even["value"] == uneven["value"] == 20
    assert 0 <= uneven["low"] < even["low"] < 20 < even["high"] < uneven["high"]  # even weeks still leave chance: never a single number
    assert E.rule([10, 0, 1, 1, 1, 0, 0, 0], True)["low"] == 0  # never below nothing


@pytest.fixture()
def history(http, ready, admin_engine):  # noqa: F811
    """Results of past weeks, as they would have been stored then. ``put(days ago, how many)``; everything is removed at the end."""
    made = []

    def like(journey):
        v = visit()
        sale = event(journey, v, kind="conversion", at=NOW() - timedelta(minutes=2))
        assert send(http, event(journey, v, at=NOW() - timedelta(minutes=3))).status_code == 200 and send(http, sale).status_code == 200
        with admin_engine.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))
            row = c.execute(text("SELECT to_jsonb(e) FROM visit_events e WHERE report_key=:k"), {"k": sale["event_id"]}).scalar_one()
            c.execute(text("DELETE FROM visit_events WHERE visit=:v"), {"v": v})
        return row

    rows = {}

    def put(days, n=1, *, journey="course-real", stored_days=None, change=None):
        if journey not in rows:
            rows[journey] = like(journey)
        row = rows[journey]
        at = datetime.combine(NOW().date(), time(12), timezone.utc) - timedelta(days=days)
        stored = at if stored_days is None else datetime.combine(NOW().date(), time(12), timezone.utc) - timedelta(days=stored_days)
        with admin_engine.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))
            for _ in range(n):
                eid = str(uuid.uuid4())
                c.execute(text("INSERT INTO visit_events SELECT (jsonb_populate_record(NULL::visit_events, CAST(:r AS jsonb))).*"), {"r": json.dumps({
                    **row, "event_id": eid, "visit": visit(), "report_key": f"old-{eid}", "occurred_at": at.isoformat(), "created_at": stored.isoformat(), **(change or {})})})
                made.append(eid)
        return made[-1]

    yield put
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("DELETE FROM visit_events WHERE event_id = ANY(CAST(:ids AS uuid[]))"), {"ids": made})


def of(http, how="reported", who="ed"):  # noqa: F811
    return next((x for x in report(http, who)["estimates"] if x["how"] == how), None)


def test_estimate_and_what_came(http, history):  # noqa: F811
    counted = totals(http)
    for week in range(12):
        history(1 + 7 * week, 3)
    x = of(http)
    assert (x["state"], x["results"], x["value"]) == ("estimated", 24, 12) and x["low"] < 12 < x["high"] and x["assumption"] == E.ASSUMPTION
    today = NOW().date()
    assert (x["start"], x["end"]) == (today.isoformat(), (today + timedelta(days=27)).isoformat())
    assert (x["from_start"], x["from_end"]) == ((today - timedelta(days=56)).isoformat(), (today - timedelta(days=1)).isoformat())
    assert (x["before"]["value"], x["before"]["came"], x["before"]["inside"], x["before"]["end"]) == (12, 12, True, x["from_end"])
    history(3, 40)
    assert (of(http)["before"]["value"], of(http)["before"]["came"], of(http)["before"]["inside"]) == (12, 52, False)  # an estimate that was wrong stays visible
    assert totals(http)["practice"] == counted["practice"] and "estimate" not in json.dumps(report(http)["totals"])


def test_what_was_not_known_then_is_not_used_for_the_comparison(http, history):  # noqa: F811
    for week in range(12):
        history(1 + 7 * week, 3)
    before = of(http)["before"]
    history(40, 9, stored_days=20)  # happened before, but reported only later
    back = history(41)
    assert of(http)["before"]["value"] > before["value"] - 1
    with_one = of(http)["before"]["value"], of(http)["results"]
    history(5, change={"kind": "reversal", "takes_back": back})  # taken back this week: today it counts no more, four weeks ago it did
    assert (of(http)["before"]["value"], of(http)["results"]) == (with_one[0], with_one[1] - 1)
    assert with_one[0] <= before["value"] + 1  # the nine late ones are not in it


def test_real_practice_and_brands_do_not_mix(http, history):  # noqa: F811
    for week in range(9):
        history(1 + 7 * week, 3, journey="course-practice")
    assert of(http, "practice")["state"] == "estimated"
    real = of(http)
    assert real is None or (real["state"], real["value"]) == ("too_short", None)
    assert report(http, "ed2")["brand_id"] == B2 != B and of(http, "practice", "ed2") is None
    r = http.get("/sandbox/v1/conversions", headers=H("ed"), params={"start": "2026-01-01", "end": "2026-01-02"}).json()
    assert next(x for x in r["estimates"] if x["how"] == "practice")["state"] == "estimated"  # it does not depend on the period that is looked at
    assert T1 not in json.dumps(r["estimates"])


def test_weeks_with_too_few_results_say_so(http, history):  # noqa: F811
    for week in range(9):
        history(1 + 7 * week, journey="course-practice")
    x = of(http, "practice")
    assert (x["state"], x["value"], x["before"]) == ("too_few", None, None) and "It takes at least 10" in x["text"]
