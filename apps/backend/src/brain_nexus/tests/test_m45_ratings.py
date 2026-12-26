"""People rate finished pieces blind (Mission 45): the comparison with the machine is computed, never guessed, and through the
application every person answers once, without having seen the score. Synthetic rows, throwaway database, nothing is drawn."""

from __future__ import annotations

import json
import secrets
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.media.creative import ratings as RT
from brain_nexus.scenarios import inprocess
from brain_nexus.tests.conftest import T1, T2

GOOD = dict.fromkeys(RT.QUESTIONS, 4)
B1, B2, B3 = "brand-m45rate", "brand-m45rate-two", "brand-m45rate-other"
URL = "/sandbox/v1/creative/ratings"


def _row(score, publish, passed=True, promise="kept", fmt="carousel", **answers):
    return {"format_key": fmt, "platform": "whatsapp", "language": "en", "score": score, "passed": passed, "answers": {**GOOD, **answers}, "publish": publish, "promise": promise}


def test_people_stand_beside_the_machine_per_kind_of_piece():
    a, b = RT.compare([_row(92, False, look=1), _row(88, True), _row(60, True, passed=False), _row(90, True, fmt="youtube_thumbnail", promise="broken")])
    assert (a["format_key"], a["answers"], a["machine_passed_people_refused"], a["machine_held_people_accepted"], a["weakest"]) == ("carousel", 3, 1, 1, "look")
    assert a["would_publish"] == 0.67 and a["questions"]["look"] == 3.0 and b["promise_broken"] == 1
    assert a["proposed_pass_mark"] is None and RT.compare([]) == []


def test_a_pass_mark_needs_enough_answers_of_both_kinds():
    bad, good = [_row(s, False) for s in (70, 74, 78, 82)], [_row(s, True) for s in (85.4, 88, 90, 91, 93, 95)]
    assert RT.pass_mark(bad + good) == 86
    assert RT.pass_mark(good * 3) is None  # nobody refused anything: where the line runs is not known
    assert RT.pass_mark((bad + good)[:9]) is None
    assert RT.pass_mark([_row(s, s % 2 == 0) for s in range(80, 95)]) is None  # the score says nothing about what people want


@pytest.fixture(scope="module")
def env(db, settings):
    who, people = {}, {}
    for t, b in ((T1, B1), (T1, B2), (T2, B3)):
        who[b] = inprocess.principals(t, b, f"{b}-std", b[-9:])
        people[b] = [secrets.token_urlsafe(24) for _ in range(2)]
        for i, tok in enumerate(people[b]):
            who[b].table[tok] = {"actor_id": f"{b}-person-{i}", "roles": ["brand_editor"], "tenant_id": t, "brand_id": b, "human": True}
        inprocess.seed_brand(settings, db, tenant_id=t, brand_id=b, property_id=f"{b}-std")
    with inprocess.build_client(settings, db, {k: v for p in who.values() for k, v in p.table.items()}) as c:
        yield {"c": c, "who": who, "people": people}


def _h(tok):
    return {"Authorization": f"Bearer {tok}"}


def _piece(env, db, t, b, seed, score=91.0, verdict="QC_PASSED_PENDING_HUMAN_REVIEW"):
    r = env["c"].post("/sandbox/v1/creative/lab/briefs", headers=_h(env["who"][b].author.token), json={
        "brand_id": b, "seed": seed, "items": [{"topic": "Risk per trade", "format_key": "carousel", "platform": "whatsapp", "category": "finance"}]})
    assert r.status_code == 200, r.text
    rid = "qc-" + uuid.uuid4().hex[:16]
    doc = {"qc": {}, "production": {"assets": [{"role": "slide_1", "asset_sha256": "a" * 64, "mime_type": "image/png"}, {"role": "layer:headline", "asset_sha256": "b" * 64, "mime_type": "image/png"},
                                               {"role": "manifest", "asset_sha256": "c" * 64, "mime_type": "application/json"}]}}
    with db.scoped(t, b) as conn:
        conn.execute(text("INSERT INTO creative_qc_reports (report_id, tenant_id, brand_id, brief_id, verdict, score, attempts, report, report_sha256, synthetic, created_by) "
                          "VALUES (:r, :t, :b, :i, :v, :s, 0, CAST(:d AS jsonb), :h, true, 'test')"),
                     {"r": rid, "t": t, "b": b, "i": r.json()["briefs"][0]["brief_id"], "v": verdict, "s": score, "d": json.dumps(doc), "h": "0" * 64})
    return rid


def test_a_person_rates_a_piece_once_and_without_its_score(env, db):
    c, (one, two) = env["c"], env["people"][B1]
    first, second = _piece(env, db, T1, B1, "rate-1"), _piece(env, db, T1, B1, "rate-2", score=55.0, verdict="HELD")
    r = c.get(f"{URL}/next", headers=_h(one))
    assert r.status_code == 200, r.text
    got = r.json()
    assert got["left"] == 2 and got["piece"]["report_id"] == first and got["may_rate"]
    assert [a["role"] for a in got["piece"]["assets"]] == ["slide_1"]  # the finished pages, not the working files
    assert "score" not in r.text and "verdict" not in r.text and "91" not in json.dumps(got["piece"]["assets"])
    say = {"report_id": first, "answers": GOOD, "promise": "kept", "publish": False}
    r = c.post(URL, headers=_h(one), json=say)
    assert r.status_code == 422 and r.json()["error_code"] == "REASON_MISSING"
    assert c.post(URL, headers=_h(one), json={**say, "answers": {"look": 5}, "note": "too full"}).json()["error_code"] == "ANSWERS_NOT_COMPLETE"
    assert c.post(URL, headers=_h(one), json={**say, "answers": {**GOOD, "look": 6}, "note": "too full"}).status_code == 422
    assert c.post(URL, headers=_h(one), json={**say, "note": "the second slide is too full"}).status_code == 201
    r = c.post(URL, headers=_h(one), json={**say, "publish": True})
    assert r.status_code == 409 and r.json()["error_code"] == "ALREADY_RATED"
    assert c.get(f"{URL}/next", headers=_h(one)).json()["piece"]["report_id"] == second
    assert c.get(f"{URL}/next", headers=_h(two)).json()["left"] == 2  # everybody answers for themselves
    s = c.get(f"{URL}/summary", headers=_h(two)).json()
    assert s["answers"] == 1 and s["groups"][0]["machine_passed_people_refused"] == 1 and s["notes"][0]["note"] == "the second slide is too full"


def test_a_program_never_rates_and_no_brand_sees_the_pieces_of_another(env, db):
    c, rid = env["c"], _piece(env, db, T1, B1, "rate-3")
    say = {"report_id": rid, "answers": GOOD, "promise": "none", "publish": True}
    assert c.post(URL, headers=_h(env["who"][B1].approver.token), json=say).json()["error_code"] == "HUMAN_REQUIRED"
    for other in (B2, B3):
        tok = env["people"][other][0]
        assert c.get(f"{URL}/next", headers=_h(tok)).json() | {"questions": 0} == {"left": 0, "piece": None, "may_rate": True, "questions": 0}
        assert c.post(URL, headers=_h(tok), json=say).status_code == 404
        assert c.get(f"{URL}/summary", headers=_h(tok)).json()["answers"] == 0
        assert c.get(f"{URL}/summary", params={"brand_id": B1}, headers=_h(tok)).status_code == 403


def test_an_answer_is_never_changed_or_removed(env, db):
    for sql in ("UPDATE creative_ratings SET publish=true", "DELETE FROM creative_ratings"):
        with pytest.raises(DBAPIError), db.scoped(T1, B1) as conn:
            conn.execute(text(sql))
