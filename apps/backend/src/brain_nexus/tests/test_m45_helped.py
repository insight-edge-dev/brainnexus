"""Two pieces before one result (Mission 45, TR05-04): the result counts once, for the piece it was reported for, and the piece from before is named
as having helped. The website reports both clicks under the same code of the visit; nothing here marks a visitor."""

from __future__ import annotations

from datetime import timedelta

import pytest

from brain_nexus.publishing import result_rules as rules
from brain_nexus.tests.test_m45_conversions import B2, H, KEY_REF, NOW, PAGE, entry, event, http, journey, piece, ready, report, send, totals, visit  # noqa: F401 (fixtures)
from brain_nexus.tests.test_m45_visit_opt_out import stop


@pytest.fixture(scope="module")
def second(http, ready, admin_engine):  # noqa: F811
    entry(http, "journey", "course-second", journey(piece(admin_engine, real=True), name="Second piece"))
    return "course-second"


def ago(**kw):
    return NOW() - timedelta(**kw)


def ok(http, e, **kw):  # noqa: F811
    r = send(http, e, **kw)
    assert r.status_code == 200 and r.json()["counted"] is True, r.text
    return e


def of(http, name, who="ed"):  # noqa: F811
    j = next(j for j in report(http, who)["journeys"] if j["journey"] == name)
    return {"own": {f["how"]: f["conversions"] for f in j["figures"]}, "helped": {h["how"]: h["results"] for h in j["helped"]},
            "by": {(h["how"], h["journey"], h["name"]): h["results"] for h in j["helped_by"]}}


def through_two(http, second):  # noqa: F811
    v = visit()
    ok(http, event(v=v, at=ago(hours=30)))
    ok(http, event(second, v, at=ago(hours=2)))
    return v, ok(http, event(second, v, kind="conversion", at=ago(hours=1)))


def test_one_result_is_counted_once_and_the_piece_before_is_named(http, second):  # noqa: F811
    all_before, first, last = totals(http)["reported"], of(http, "course-real"), of(http, second)
    v, sale = through_two(http, second)
    assert totals(http)["reported"] == (all_before[0] + 2, all_before[1] + 1, all_before[2])  # two clicks, one result
    now, other = of(http, "course-real"), of(http, second)
    assert now["own"].get("reported", 0) == first["own"].get("reported", 0) and now["helped"]["reported"] == first["helped"].get("reported", 0) + 1
    key = ("reported", "course-real", "Course page")
    assert other["own"]["reported"] == last["own"].get("reported", 0) + 1 and other["by"][key] == last["by"].get(key, 0) + 1
    assert other["helped"] == last["helped"]
    # the website reports the same result once more, for the first piece: it is not counted a second time
    r = send(http, event(v=v, kind="conversion", at=ago(minutes=50)))
    assert (r.status_code, r.json()["error_code"]) == (409, "ALREADY_COUNTED") and "others helped" in r.json()["message"]
    assert send(http, sale).json()["duplicate"] is True and totals(http)["reported"][1] == all_before[1] + 1
    # taken back: nobody helped with a result that is none
    ok(http, event(second, v, kind="reversal", at=NOW(), reverses=sale["event_id"]))
    assert of(http, "course-real")["helped"] == first["helped"] and of(http, second)["by"] == last["by"] and totals(http)["reported"][1] == all_before[1]


def test_what_is_no_help(http, second, admin_engine):  # noqa: F811
    before = of(http, "course-real")["helped"]
    v = visit()  # clicked only after the result
    ok(http, event(second, v, at=ago(hours=3)))
    ok(http, event(second, v, kind="conversion", at=ago(hours=2)))
    ok(http, event(v=v, at=ago(hours=1)))
    ok(http, event(v=visit(), at=ago(hours=3)))  # another visit
    v = visit()  # practice and real are two worlds: neither helps the other, and each keeps its own result
    ok(http, event("course-practice", v, at=ago(hours=3)))
    ok(http, event("course-practice", v, kind="conversion", at=ago(hours=2)))
    ok(http, event(v=v, at=ago(hours=3)))
    ok(http, event(v=v, kind="conversion", at=ago(hours=1)))
    assert of(http, "course-real")["helped"] == before and not of(http, "course-practice")["helped"]
    entry(http, "journey", "course-twice", journey(piece(admin_engine, real=True), name="First name"))
    job = next(j for j in report(http)["journeys"] if j["journey"] == "course-twice")["job_id"]
    entry(http, "journey", "course-again", journey(job, name="Second name"))
    v = visit()  # two journeys of one piece: it does not help itself, and still there is one result
    for j in ("course-twice", "course-again"):
        ok(http, event(j, v, at=ago(hours=3)))
    ok(http, event("course-again", v, kind="conversion", at=ago(hours=2)))
    assert not of(http, "course-twice")["helped"] and not of(http, "course-again")["by"]
    assert send(http, event("course-twice", v, kind="conversion", at=ago(hours=2))).json()["error_code"] == "ALREADY_COUNTED"


def test_another_website_and_a_record_by_hand_are_other_visits(http, second, admin_engine):  # noqa: F811
    entry(http, "callback_source", "second-site", {"provider": "own-website", "provider_account": "second.example", "destination": PAGE, "key_ref": KEY_REF})
    entry(http, "journey", "elsewhere", journey(piece(admin_engine, real=True), source="second-site"))
    v, before = visit(), of(http, "course-real")["helped"]
    ok(http, event(v=v, at=ago(hours=3)))
    ok(http, event("elsewhere", v, at=ago(hours=3)), source="second-site")
    ok(http, event("elsewhere", v, kind="conversion", at=ago(hours=2)), source="second-site")  # the same letters by chance
    assert of(http, "course-real")["helped"] == before
    ok(http, event(v=v, kind="conversion", at=ago(hours=1)))  # so its own result counts
    v = visit()
    for j, kind, h in (("course-real", "click", 4), (second, "click", 3), (second, "conversion", 2)):
        r = http.post("/sandbox/v1/conversions/events", headers=H("ed"), json={"journey": j, "visit": v, "kind": kind, "occurred_at": ago(hours=h).isoformat(),
                                                                                     "evidence_ref": "shop export, week 52"})
        assert r.status_code == 200, r.text
    got = of(http, "course-real")["helped"]
    assert got["by_hand"] == before.get("by_hand", 0) + 1 and got.get("reported", 0) == before.get("reported", 0)


def test_whoever_does_not_want_to_be_measured_is_out_of_every_piece(http, second):  # noqa: F811
    all_before, before, out = totals(http)["reported"], of(http, "course-real")["helped"], report(http)["opted_out"]
    v, _ = through_two(http, second)
    ask = stop(v)  # said on the page of the first piece
    assert send(http, ask).status_code == 200 and send(http, ask).json()["duplicate"] is True
    assert totals(http)["reported"] == all_before and of(http, "course-real")["helped"] == before
    assert report(http)["opted_out"] == out + 1  # one visit, whatever number of pieces it came through
    for j, kind in ((second, "qualified"), (second, "conversion"), ("course-real", "conversion")):
        extra = {"definition": "x"} if kind == "qualified" else {}
        assert send(http, event(j, v, kind=kind, **extra)).json()["error_code"] == "VISIT_OPTED_OUT"


def test_the_help_of_a_journey_that_ended_stays_visible(http, second, admin_engine):  # noqa: F811
    entry(http, "journey", "ended-first", journey(piece(admin_engine, real=True), name="Ended piece"))
    v = visit()
    ok(http, event("ended-first", v, at=ago(hours=40)))
    ok(http, event(second, v, at=ago(hours=2)))
    entry(http, "journey", "ended-first", action="REVOKE")
    ok(http, event(second, v, kind="conversion", at=ago(hours=1)))
    assert of(http, second)["by"][("reported", "ended-first", "Ended piece")] == 1
    r = http.get("/sandbox/v1/conversions", headers=H("ed"), params={"start": NOW().date().isoformat(), "end": NOW().date().isoformat()}).json()
    names = {h["journey"] for j in r["journeys"] for h in j["helped_by"]}  # the click was before the period, the result is in it
    assert "ended-first" in names or ago(hours=1).date() != NOW().date()


def test_another_brand_sees_nothing_of_it(http, second):  # noqa: F811
    through_two(http, second)
    got = http.get("/sandbox/v1/conversions", headers=H("ed2")).json()
    assert got["brand_id"] == B2 and not any(j["helped"] or j["helped_by"] for j in got["journeys"])


@pytest.mark.parametrize(("change", "refused"), [({}, True), ({"kind": "click"}, False), ({"provider": "x"}, False), ({"account_name": "x"}, False), ({"synthetic": True}, False)])
def test_the_rule_of_one_result(change, refused):
    other = {"kind": "conversion", "provider": "p", "account_name": "a", "synthetic": False, **change}
    got = rules.once([other], "conversion", "p", "a", False)
    assert (got is not None) is refused and rules.once([other], "click", "p", "a", False) is None
