"""Mission 45: events over several years, search words and seasons of a brand. Entered with a source, approved by another person,
used by the choice of a topic, named in the explanation and in the Context Passport. Without one: "not known"."""

from __future__ import annotations

import json
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.memory import brand_planning as BP
from brain_nexus.tests import m43_automation_support as A
from brain_nexus.tests import test_m44_learning_effect as L
from brain_nexus.tests import test_m45_experiments as X
from brain_nexus.tests.test_m41_content_api import _wire

W = L.bakeries("m45pl")
ONE, TWO = W.clients
B1, B2 = f"{ONE}-one", f"{TWO}-one"
c = L.c  # two bakeries with the same approved facts
eng, api, later = X.eng, X.api, X.later
URL = "/sandbox/v1/planning"
TODAY = datetime.now(timezone.utc).date()
STARTER, DOUGH, STEAM = (t for t, _ in L.FACTS)


def day(n: int) -> str:
    return (TODAY + timedelta(days=n)).isoformat()


def add(c, brand=B1, who=None, code=201, **kw):
    body = {"brand_id": brand, "kind": "event", "title": "Steam oven days", "source": "programme of the fair, page 2", **kw}
    if body["kind"] == "word":
        body = {"intent": "learn", "place": "title", **body}
    if body["kind"] == "event":
        body.setdefault("dates", [{"from": day(5), "to": day(6)}, {"from": day(370), "to": day(371)}])
    r = c.post(f"{URL}/entries", headers=W.h(who or f"{brand}:editor"), json=body)
    assert r.status_code == code, r.text
    return r.json()


def decide(c, entry, what="approved", brand=B1, who=None, code=200):
    r = c.post(f"{URL}/entries/{entry['entry_id']}/decision", headers=W.h(who or f"{brand.removesuffix('-one')}:approver"),
               json={"brand_id": brand, "decision": what, "note": "looked at the source"})
    assert r.status_code == code, r.text
    return r.json()


def season(c, subject, brand=B1, who=None):
    return A.ok(c.get(f"{URL}/seasons", headers=W.h(who or f"{brand}:editor"), params={"brand_id": brand, "subject": subject}))["items"][0]


# ---- the rules, without a database ------------------------------------------------------------------------------------------------------
def test_a_season_may_run_over_the_new_year_and_words_have_to_fit():
    assert BP.in_season("11-15", "01-06", date(2026, 12, 27)) and BP.in_season("11-15", "01-06", date(2027, 1, 3))
    assert not BP.in_season("11-15", "01-06", date(2027, 1, 7)) and BP.in_season("06-01", "08-31", date(2027, 6, 1))
    assert BP.about({"title": "Christmas cake"}, "Christmas cake without nuts") and not BP.about({"title": "Christmas cake"}, "Cake for a birthday")
    assert BP.about({"title": "rye"}, "Rye starter") and not BP.about({"title": "rye"}, "Sourdough")


def test_an_event_counts_only_near_one_of_its_dates():
    e = {"entry_id": "1", "ref": "plan:1", "kind": "event", "title": "Bread week", "lead_days": 10, "source": "fair", "last": {"by": "ann"},
         "dates": [{"from": "2027-05-10", "to": "2027-05-16"}, {"from": "2028-05-08", "to": "2028-05-14"}]}
    said = lambda d: BP.for_topic([e], "Bread week recipes", today=d)  # noqa: E731
    assert said(date(2027, 4, 29)) == [] and said(date(2027, 5, 17)) == []
    assert said(date(2027, 4, 30))[0]["counts"] == 1.0 and "2028-05-08" in said(date(2028, 5, 1))[0]["says"]
    assert BP.for_topic([e], "Rye starter", today=date(2027, 5, 11)) == []


def months(start_year: int, values: list[float]) -> dict[str, float]:
    return {f"{start_year + n // 12}-{n % 12 + 1:02d}": v for n, v in enumerate(values)}


@pytest.mark.parametrize("values,state,span", [
    ([5.0] * 11, "too_few", None), ([5.0] * 12, "all_year", None), ([0.0] * 12, "unclear", None),
    ([10, 10, 10, 10, 10, 10, 10, 10, 10, 10, 40, 60], "seasonal", ("11-01", "12-31")), ([60, 10, 10, 10, 10, 10, 10, 10, 10, 10, 10, 50], "seasonal", ("12-01", "01-31")),
    ([60, 10, 10, 10, 10, 60, 10, 10, 10, 10, 10, 10], "unclear", None), ([10] * 11 + [14], "unclear", None)])
def test_figures_say_all_year_or_a_season_only_when_they_carry_it(values, state, span):
    got = BP.from_months(months(2025, [float(v) for v in values]))
    assert got["state"] == state and (span is None or (got["from_day"], got["to_day"]) == span), got


def test_a_gap_in_the_months_breaks_the_year():
    m = months(2025, [5.0] * 14)
    del m["2025-06"]
    assert BP.from_months(m)["state"] == "too_few"


# ---- entering and approving -----------------------------------------------------------------------------------------------------------
def test_an_entry_needs_a_source_a_second_person_and_real_dates(c):
    e = add(c, title="Harvest market", dates=[{"from": day(400), "to": day(402)}, {"from": day(30), "to": day(31)}], lead_days=14)
    assert e["state"] == "waiting" and not e["now"] and e["own"] and [d["from"] for d in e["dates"]] == [day(30), day(400)]
    assert add(c, title="harvest  market", code=409)["error_code"] == "ALREADY_THERE"
    for bad in ({"source": "x"}, {"dates": []}, {"dates": [{"from": day(3), "to": day(1)}]}, {"dates": [{"from": day(-9), "to": day(-8)}]},
                {"dates": [{"from": day(1), "to": day(9)}, {"from": day(5), "to": day(12)}]}, {"kind": "word", "dates": [{"from": day(1), "to": day(2)}]},
                {"kind": "season"}, {"kind": "season", "season": {"all_year": True, "from_day": "01-01", "to_day": "02-01"}},
                {"kind": "season", "season": {"all_year": False}}, {"kind": "word", "title": "Buy bitcoin now"}, {"kind": "word", "intent": None}, {"intent": "learn", "place": "title"}, {"approved": True}):
        add(c, code=422, **{"title": "Another market", **bad})
    assert decide(c, e, who=f"{B1}:editor", code=403)["error_code"] == "APPROVER_REQUIRED"
    ok = decide(c, e)
    assert ok["state"] == "approved" and ok["decided_by"] != ok["created_by"]
    assert decide(c, e, "rejected", code=409)["error_code"] == "DECIDED_ALREADY"
    assert decide(c, e, "withdrawn", who=f"{B1}:editor")["state"] == "withdrawn" and add(c, title="Harvest market")["state"] == "waiting"


def test_nobody_approves_his_own_entry_not_even_in_the_database(c, db):
    e = add(c, title="Own idea", who=f"{ONE}:admin1")  # an administrator may write and approve
    assert decide(c, e, who=f"{ONE}:admin1", code=403)["error_code"] == "SECOND_PERSON"
    put = "INSERT INTO brand_planning_decisions (decision_id, entry_id, tenant_id, brand_id, decision, note, actor_id) VALUES (:i, CAST(:e AS uuid), :t, :b, 'approved', 'own', :a)"
    with pytest.raises(DBAPIError, match="another person"), db.scoped(ONE, B1) as conn:
        conn.execute(text(put), {"i": uuid.uuid4(), "e": e["entry_id"], "t": ONE, "b": B1, "a": e["created_by"]})
    for q in ("UPDATE brand_planning_entries SET title = 'x'", "DELETE FROM brand_planning_entries"):
        with pytest.raises(DBAPIError), db.scoped(ONE, B1) as conn:
            conn.execute(text(q))


def test_another_client_neither_reads_nor_decides(c, db):
    e = add(c, title="Private feast")
    assert c.get(URL, headers=W.h(f"{B2}:editor"), params={"brand_id": B1}).status_code in (403, 404)
    assert c.get(f"{URL}/seasons", headers=W.h(f"{B2}:editor"), params={"brand_id": B1, "subject": "x"}).status_code in (403, 404)
    r = c.post(f"{URL}/entries/{e['entry_id']}/decision", headers=W.h(f"{TWO}:approver"), json={"brand_id": B2, "decision": "approved", "note": "not mine"})
    assert r.status_code == 404
    assert "Private feast" not in json.dumps(A.ok(c.get(URL, headers=W.h(f"{B2}:editor"), params={"brand_id": B2})))
    with db.scoped(TWO, B2) as conn:
        assert conn.execute(text("SELECT count(*) FROM brand_planning_entries WHERE entry_id = CAST(:e AS uuid)"), {"e": e["entry_id"]}).scalar_one() == 0


# ---- all year, seasonal, not known --------------------------------------------------------------------------------------------------
def test_a_subject_is_not_known_until_a_person_confirmed_it(c):
    s = "Gingerbread houses"
    assert season(c, s) == {**season(c, s), "state": "not_known", "in_season": None, "waiting": False, "text": "Not known."}
    e = add(c, kind="season", title=s, season={"all_year": False, "from_day": "11-15", "to_day": "01-06"}, source="sales of the shop, last three years")
    assert (season(c, s)["state"], season(c, s)["waiting"]) == ("not_known", True)
    decide(c, e)
    got = season(c, s)
    assert (got["state"], got["from_day"], got["to_day"], got["basis"], got["waiting"]) == ("seasonal", "11-15", "01-06", "person", False)
    assert got["in_season"] is BP.in_season("11-15", "01-06", TODAY) and got["confirmed_by"] and "15 November to 6 January" in got["text"]
    assert season(c, s, B2)["state"] == "not_known"  # the other bakery knows nothing of it
    decide(c, add(c, kind="season", title="Rye bread", season={"all_year": True}))
    assert season(c, "Rye bread")["state"] == "all_year"
    decide(c, e, "withdrawn", who=f"{B1}:editor")
    assert season(c, s)["state"] == "not_known"


def test_a_season_from_figures_needs_twelve_months_and_a_person(api, eng, later):
    j = X.job(eng)
    subject = f"Piece {j[:4]}"  # the title of the piece
    url = f"{URL}/seasons/from-figures"
    body = {"brand_id": X.B, "title": subject}
    assert api.post(url, headers=X.h("ann"), json=body).json()["error_code"] == "FIGURES_DO_NOT_CARRY"
    X.publish(eng, j, 5)
    first = (TODAY.replace(day=1) + timedelta(days=100)).replace(day=1)
    with eng.begin() as conn:
        vid = conn.execute(text("SELECT platform_ref FROM publication_jobs WHERE job_id = :j"), {"j": j}).scalar_one()
        at = first
        for n in range(12):
            nxt = (at + timedelta(days=32)).replace(day=1)
            views = (nxt - at).days * (60 if at.month in (6, 7) else 10)
            conn.execute(text("INSERT INTO youtube_analytics_snapshots (snapshot_id, tenant_id, brand_id, connection_id, youtube_channel_id, level, video_id, source,"
                              " period_start, period_end, metrics, availability, content_sha256, synthetic, created_by, revision) SELECT :i, :t, :b, connection_id,"
                              " youtube_channel_id, 'video', :v, 'analytics_api', :f, :l, CAST(:m AS jsonb), '{}', :h, false, 'm45pl', 1 FROM youtube_connections WHERE account_id = :a"),
                         {"i": uuid.uuid4(), "t": X.T, "b": X.B, "v": vid, "f": at, "l": nxt - timedelta(days=1), "m": json.dumps({"views": views}), "h": X.sha(f"{j}{n}"), "a": X.ACC})
            at = nxt
    r = api.post(url, headers=X.h("ann"), json=body)
    assert r.status_code == 201, r.text
    e = r.json()
    assert (e["basis"], e["state"], e["from_day"], e["to_day"], e["figures"]["videos"]) == ("figures", "waiting", "06-01", "07-31", 1) and len(e["figures"]["months"]) == 12
    _wire(api.get(URL, headers=X.h("ann"), params={"brand_id": X.B}).json())  # what the page may show
    ask = lambda: api.get(f"{URL}/seasons", headers=X.h("ann"), params={"brand_id": X.B, "subject": subject}).json()["items"][0]  # noqa: E731
    assert (ask()["state"], ask()["waiting"]) == ("not_known", True)  # figures alone never decide
    says = lambda who: api.post(f"{URL}/entries/{e['entry_id']}/decision", headers=X.h(who), json={"brand_id": X.B, "decision": "approved", "note": "fits our summers"})  # noqa: E731
    assert (e["own"], says("ann").json()["error_code"], says("ben").status_code) == (True, "SECOND_PERSON", 200)  # whoever asked for it does not approve it
    assert (ask()["state"], ask()["basis"]) == ("seasonal", "figures")
    shown = api.get(f"{URL}/seasons", headers=X.h("view"), params={"brand_id": X.B, "subject": subject})
    assert shown.status_code == 200 and shown.json()["items"][0]["confirmed_by"] is None  # a client sees the answer, not our people
    assert api.post(f"{URL}/entries", headers=X.h("view"), json={"brand_id": X.B, "kind": "word", "title": "bread", "source": "we know it"}).status_code == 403


# ---- the choice of a topic ------------------------------------------------------------------------------------------------------------
def test_an_approved_plan_changes_the_next_subject_and_the_page_and_passport_name_it(c, db, settings):
    pick = lambda cid=ONE: L.choose(db, settings, cid)  # noqa: E731
    before, neighbour = pick(), pick(TWO)["selected"]["topic"]
    first = before["selected"]["topic"]
    last = [x for x in before["candidates"] if x["excluded"] is None][-1]["topic"]  # what may not be chosen (left by other files) stands behind them
    assert before["plans_used"] == [] and first != last
    e = add(c, title=last, lead_days=20)
    w = add(c, kind="word", title=last, source="search page of the shop")
    out = [add(c, kind="season", title=t, season={"all_year": False, "from_day": (TODAY + timedelta(days=60)).strftime("%m-%d"),
                                                  "to_day": (TODAY + timedelta(days=90)).strftime("%m-%d")}) for t in {STARTER, DOUGH, STEAM} - {last}]
    assert pick()["selected"]["topic"] == first and pick()["plans_used"] == []  # nobody approved them yet
    for x in (e, w, *out):
        decide(c, x)
    after = pick()
    assert after["selected"]["topic"] == last, [(x["topic"], x["score"], x["components"]) for x in after["candidates"]]
    assert after["effect"]["changed_by_plans"] and after["effect"]["without_plans"] == first
    assert after["selected"]["components"]["calendar"] == 1.0 and next(x for x in after["candidates"] if x["topic"] == first)["components"]["calendar"] == 0.0
    assert pick(TWO)["selected"]["topic"] == neighbour and pick(TWO)["plans_used"] == []
    v = L.produce(c, ONE)
    assert v["topic"] == last, L.stage(v, "topic_selection")
    why = A.ok(c.get(f"/sandbox/v1/category-knowledge/executions/{v['run_id']}/why", headers=W.h(f"{B1}:editor"), params={"brand_id": B1}))
    said = why["influence"]["plans"]
    assert {x["kind"] for x in said} >= {"event", "word"} and "topic" in why["influence"]["changed"] and "calendar and search words changed the topic" in why["rationale"]
    assert any(r["purpose"] == "approved_plan" and not r["claim_support"] for r in why["references"])  # a plan proves nothing
    seen = A.ok(c.get(f"/sandbox/v1/executions/{v['run_id']}/contexts", headers=W.h(f"{B1}:editor"), params={"brand_id": B1}))["items"]
    named = [p for x in seen for p in x["plans"]]
    assert any(p["title"] == last and p["source"] == "programme of the fair, page 2" and p["approved_by"] for p in named), [(x["role_id"], x["plans"]) for x in seen]
    decide(c, e, "withdrawn", who=f"{B1}:editor")
    assert all(x["kind"] != "event" for x in pick()["plans_used"])
