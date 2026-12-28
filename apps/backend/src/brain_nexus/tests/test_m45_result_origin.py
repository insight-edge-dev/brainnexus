"""Where a result of unknown origin came from, found out later (Mission 45, C129, PROPOSED), over the API and the throwaway database. As in
``test_m45_conversions``: the pieces are rows, the key is made here, nothing leaves the process."""

from __future__ import annotations

import uuid
from datetime import timedelta

from brain_nexus.tests.test_m45_conversions import B2, NOW, H, entry, http, lost, piece, ready, report, send, totals, visit, waits_for_another  # noqa: F401
from brain_nexus.tests.test_m45_next_steps import wrong
from brain_nexus.tests.test_m45_unknown_results import unknown

HOW = "The order names the code that stood only in this post."


def origins(http, name="ed"):  # noqa: F811
    r = http.get("/sandbox/v1/result-origins", headers=H(name))
    assert r.status_code == 200, r.text
    return r.json()


def a_result(http, **kw):  # noqa: F811
    e = lost(visit=visit(), **kw)
    return e, send(http, e).json()["event_id"]


def found(http, job):  # noqa: F811
    return next((x["results"] for x in origins(http)["found_later"] if x["job_id"] == job), 0)


def test_a_result_is_joined_to_its_piece_by_two_people_and_counted_nowhere(http, ready):  # noqa: F811
    job = ready["course-real"]
    _, rid = a_result(http)
    before = totals(http), unknown(http)[0], [(j["journey"], j["figures"]) for j in report(http)["journeys"]]
    assert {p["job_id"] for p in origins(http)["pieces"]} >= {job} and ready["course-practice"] not in {p["job_id"] for p in origins(http)["pieces"]}
    entry(http, "origin", rid, {"job_id": job, "basis": HOW}, approve=False)
    word = next(w for w in origins(http)["words"] if w["result_id"] == rid)
    waits_for_another(http, "result-origins", word["entry_id"])
    assert (word["status"], word["job_id"], word["basis"]) == ("PENDING_REVIEW", job, HOW) and found(http, job) == 0  # one person is not enough
    entry(http, "origin", rid, {"job_id": job, "basis": HOW})
    assert found(http, job) == 1
    assert (totals(http), unknown(http)[0], [(j["journey"], j["figures"]) for j in report(http)["journeys"]]) == before  # said, not measured
    entry(http, "origin", rid, action="REVOKE")
    assert found(http, job) == 0 and rid not in {w["result_id"] for w in origins(http)["words"]}


def test_a_result_that_is_taken_back_later_is_found_no_more(http, ready):  # noqa: F811
    job = ready["course-real"]
    e, rid = a_result(http)
    entry(http, "origin", rid, {"job_id": job, "basis": HOW})
    waiting, other = a_result(http)
    asked = entry(http, "origin", other, {"job_id": job, "basis": HOW}, approve=False)
    n = found(http, job)
    for x in (e, waiting):
        assert send(http, lost(kind="reversal", reverses=x["event_id"], occurred_at=NOW().isoformat())).json()["origin"] == "unknown"
    assert found(http, job) == n - 1 and not {rid, other} & {w["result_id"] for w in origins(http)["words"]}
    r = http.post(f"/sandbox/v1/registries/origin/entries/{asked['entry_id']}/review", headers=H("ap"), json={"decision": "approve"})
    assert r.status_code == 409 and r.json()["error_code"] == "RESULT_TAKEN_BACK"  # it is asked again when it is approved
    wrong(http, "origin", rid, {"job_id": job, "basis": HOW}, "RESULT_TAKEN_BACK")


def test_every_refusal_and_the_wall_between_clients(http, ready, admin_engine):  # noqa: F811
    job = ready["course-real"]
    _, rid = a_result(http)
    good = {"job_id": job, "basis": HOW}
    for bad in ({**good, "basis": "a guess"}, {**good, "basis": "mail of a@example.com about it"}, {**good, "basis": "she called from 98765 43210 today"},
                {**good, "job_id": "x"}, {"basis": HOW}, {**good, "amount": 5}):
        wrong(http, "origin", rid, bad, "VALIDATION_FAILED")
    wrong(http, "origin", "not-an-id", good, "VALIDATION_FAILED")
    wrong(http, "origin", str(uuid.uuid4()), good, "RESULT_NOT_FOUND")
    for no in (str(uuid.uuid4()), ready["course-practice"], piece(admin_engine, real=True, brand=B2), piece(admin_engine, real=True, state="HELD")):
        wrong(http, "origin", rid, {**good, "job_id": no}, "PIECE_NOT_PUBLISHED")  # practice, another client's or never sent
    _, old = a_result(http, occurred_at=(NOW() - timedelta(days=3)).isoformat())
    wrong(http, "origin", old, good, "RESULT_BEFORE_PIECE")
    far = http.post("/sandbox/v1/registries/origin/entries", headers=H("ed2"), json={"subject_key": rid, "action": "RECORD", "value": good})
    assert far.json()["error_code"] == "RESULT_NOT_FOUND"
    for name in ("client", "ap"):
        r = http.post("/sandbox/v1/registries/origin/entries", headers=H(name), json={"subject_key": rid, "action": "RECORD", "value": good})
        assert r.status_code == 403
    own = entry(http, "origin", rid, good, approve=False)
    assert http.post(f"/sandbox/v1/registries/origin/entries/{own['entry_id']}/review", headers=H("ed"), json={"decision": "approve"}).status_code == 403
    assert job not in {p["job_id"] for p in origins(http, "ed2")["pieces"]} and origins(http, "ed2")["words"] == []
    assert http.get(f"/sandbox/v1/result-origins?brand_id={B2}", headers=H("ed")).status_code == 403
