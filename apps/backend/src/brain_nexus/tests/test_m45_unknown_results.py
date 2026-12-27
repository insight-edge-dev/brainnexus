"""Results of unknown origin and qualified visits (Mission 45, C123, C129, T056; PROPOSED where it goes beyond them), over the API and
the database. As in ``test_m45_conversions``: rows in the throwaway database, a key made here, no website, nothing leaves the process.
"""

from __future__ import annotations

import json
import uuid
from datetime import timedelta

import pytest

from brain_nexus.tests.test_m45_conversions import B2, KEY_REF, NOW, PAGE, H, entry, event, http, lost, ready, report, send, totals, visit  # noqa: F401


# ---- results of unknown origin ---------------------------------------------------------------------------------------
def unknown(http, name="ed"):
    u = report(http, name)["unknown"]
    return (u["reported"], u["by_hand"], u["taken_back"]), u["items"]


def test_a_result_of_unknown_origin_is_listed_and_counted_for_no_piece(http, ready):
    (r, h, back), figures = unknown(http)[0], [(j["journey"], j["figures"]) for j in report(http)["journeys"]]
    before, e = totals(http), lost(visit=visit())
    first, again = send(http, e).json(), send(http, e).json()
    assert (first["counted"], first["duplicate"], first["origin"]) == (False, False, "unknown")
    assert (again["event_id"], again["duplicate"]) == (first["event_id"], True)
    assert send(http, {**e, "occurred_at": NOW().isoformat()}).json()["error_code"] == "EVENT_CONFLICT"
    named = send(http, lost(journey="nobody-recorded-this", visit=visit()))  # a name that was never recorded says no more than none
    assert named.json()["origin"] == "unknown"
    n, items = unknown(http)
    assert n == (r + 2, h, back) and {"nobody-recorded-this", None} <= {i["reported_as"] for i in items}
    assert e["visit"] not in json.dumps(report(http))  # its code is not kept
    assert totals(http) == before and [(j["journey"], j["figures"]) for j in report(http)["journeys"]] == figures
    # the same event with its piece later does not count beside it
    assert send(http, {**e, "journey": "course-real"}).json()["error_code"] == "EVENT_CONFLICT"
    undo = lost(kind="reversal", reverses=e["event_id"], occurred_at=NOW().isoformat())
    assert send(http, {**undo, "reverses": "e-none"}).json()["error_code"] == "ORDER"
    assert send(http, undo).json()["origin"] == "unknown" and send(http, undo).json()["duplicate"] is True
    assert send(http, {**undo, "event_id": "e-second-undo"}).json()["error_code"] == "ALREADY_COUNTED"
    assert unknown(http)[0] == (r + 1, h, back + 1) and totals(http) == before


def test_a_counted_result_is_not_taken_back_without_its_journey(http, ready):
    v = visit()
    sale = event(v=v, kind="conversion", at=NOW())
    send(http, event(v=v)), send(http, sale)
    before = totals(http), unknown(http)[0]
    assert send(http, lost(kind="reversal", reverses=sale["event_id"], occurred_at=NOW().isoformat())).json()["error_code"] == "ORDER"
    assert send(http, {**sale, "journey": None, "visit": None}).json()["error_code"] == "EVENT_CONFLICT"
    assert (totals(http), unknown(http)[0]) == before


@pytest.mark.parametrize("change", [{"kind": "click"}, {"kind": "purchase"}, {"journey": "someone@example.com"}, {"journey": "caller-9876543210"},
                                    {"journey": "course-real"}, {"visit": "98765432101"}, {"email": "a@example.com"}, {"journey": 5}])
def test_what_is_no_result_of_unknown_origin_is_refused(http, ready, change):
    before = unknown(http)[0]
    assert send(http, lost(**change)).json()["error_code"] == "EVENT_INVALID" and unknown(http)[0] == before


def test_unknown_origin_needs_the_signature_of_a_source_in_force(http, ready):
    before = unknown(http)[0]
    assert send(http, lost(), key="x" * 40).status_code == 401 and send(http, lost(), brand=B2).status_code == 401
    entry(http, "callback_source", "gone-site", {"provider": "own-website", "provider_account": "gone.example", "destination": PAGE, "key_ref": KEY_REF})
    e = lost()
    assert send(http, e, source="gone-site").json()["origin"] == "unknown"
    entry(http, "callback_source", "gone-site", action="REVOKE")
    assert send(http, lost(), source="gone-site").json()["error_code"] == "SOURCE_ENDED"
    assert send(http, lost(kind="reversal", reverses=e["event_id"], occurred_at=NOW().isoformat())).json()["error_code"] == "ORDER"  # another source
    assert send(http, lost(kind="reversal", reverses=e["event_id"], occurred_at=NOW().isoformat()), source="gone-site").json()["origin"] == "unknown"
    r, h, back = before
    assert unknown(http)[0] == (r, h, back + 1)


def test_a_person_records_a_result_of_unknown_origin_with_its_evidence(http, ready):
    r, h, back = unknown(http)[0]
    body = {"kind": "conversion", "occurred_at": (NOW() - timedelta(hours=2)).isoformat(), "evidence_ref": "shop export, week 52, line 4"}

    def post(name="ed", **kw):
        return http.post("/sandbox/v1/conversions/events", headers=H(name), json={**body, **kw})

    got = post().json()
    assert (got["counted"], got["origin"]) == (False, "unknown") and post().json()["duplicate"] is True
    assert unknown(http)[0] == (r, h + 1, back)
    for name in ("bot", "client", "ap"):
        assert post(name).status_code == 403
    assert post(evidence_ref="mail of a@example.com").json()["error_code"] == "PERSONAL_DATA" and post(evidence_ref=None).status_code == 422
    assert post(kind="click").json()["error_code"] == "EVENT_INVALID"
    assert post(occurred_at=(NOW() - timedelta(days=31)).isoformat()).json()["error_code"] == "EVENT_TIME"
    undo = post(kind="reversal", reverses=got["event_id"], occurred_at=NOW().isoformat())
    assert undo.json()["origin"] == "unknown" and unknown(http)[0] == (r, h, back + 1)
    assert unknown(http, "ed2") == ((0, 0, 0), [])  # another client sees none of it
    assert post("ed2", kind="reversal", reverses=got["event_id"], occurred_at=NOW().isoformat()).json()["error_code"] == "ORDER"


# ---- qualified visits under a recorded definition ---------------------------------------------------------------------
def test_a_qualified_visit_counts_only_under_the_definition_in_force(http, ready):
    def seen(v, definition, **kw):
        return send(http, event(v=v, kind="qualified", at=NOW(), **({"definition": definition} if definition else {}), **kw)).json()

    def counted():
        j = next(x for x in report(http)["journeys"] if x["journey"] == "course-real")
        return {q["definition"]: q["visits"] for q in j["qualified"] if q["how"] == "reported"}

    v, before = visit(), totals(http)
    send(http, event(v=v))
    assert report(http)["definitions"] == [] and seen(v, str(uuid.uuid4()))["error_code"] == "DEFINITION_MISSING"
    rule = {"label": "Read the page", "meaning": "The page was open for thirty seconds and scrolled to its end."}
    waiting = entry(http, "visit_rule", "qualified-visit", rule, approve=False)
    assert seen(v, waiting["entry_id"])["error_code"] == "DEFINITION_MISSING"  # nobody approved it yet
    one = entry(http, "visit_rule", "qualified-visit", rule)["entry_id"]
    assert seen(v, waiting["entry_id"])["error_code"] == "DEFINITION_CHANGED" and seen(v, None)["error_code"] == "EVENT_INVALID"
    assert seen(visit(), one)["error_code"] == "ORDER"  # no click before it
    assert seen(v, one)["counted"] is True and seen(v, one)["error_code"] == "ALREADY_COUNTED"
    assert send(http, {**event(v=visit()), "definition": one}).json()["error_code"] == "EVENT_INVALID"  # a click has no definition
    assert counted() == {one: 1}
    two = entry(http, "visit_rule", "qualified-visit", {**rule, "meaning": "The page was open for one minute."})["entry_id"]
    w = visit()
    send(http, event(v=w))
    assert seen(w, one)["error_code"] == "DEFINITION_CHANGED" and seen(w, two)["counted"] is True
    assert counted() == {one: 1, two: 1}  # apart, never added
    assert [(d["definition"], d["in_force"]) for d in report(http)["definitions"]] == [(two, True), (one, False)]
    c, k, back = before["reported"]
    assert totals(http)["reported"] == (c + 2, k, back)  # a qualified visit is no click and no result
    sale = event(v=v, kind="conversion", at=NOW())
    assert send(http, sale).json()["counted"] is True  # and stands in the way of none
    body = {"journey": "course-real", "visit": visit(), "kind": "click", "occurred_at": NOW().isoformat(), "evidence_ref": "site report"}
    assert http.post("/sandbox/v1/conversions/events", headers=H("ed"), json=body).json()["counted"] is True
    r = http.post("/sandbox/v1/conversions/events", headers=H("ed"), json={**body, "kind": "qualified", "definition": two, "occurred_at": NOW().isoformat()})
    assert r.json()["counted"] is True, r.text
    entry(http, "visit_rule", "qualified-visit", action="REVOKE")
    assert seen(w, two)["error_code"] in ("DEFINITION_MISSING", "ALREADY_COUNTED") and counted() == {one: 1, two: 1}


def test_a_definition_is_said_in_words_and_is_the_only_one(http, ready):
    good = {"label": "Read the page", "meaning": "The page was open for thirty seconds."}
    for subject, value in (("another-visit", good), ("qualified-visit", {**good, "meaning": "short"}), ("qualified-visit", {"label": "x"}),
                           ("qualified-visit", {**good, "seconds": 30})):
        assert entry(http, "visit_rule", subject, value, code=422)["error_code"] == "VALIDATION_FAILED"
    assert report(http, "ed2")["definitions"] == []
