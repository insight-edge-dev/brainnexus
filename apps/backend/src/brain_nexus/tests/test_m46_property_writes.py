"""Mission 46: what belongs to the whole brand (pages, consents, sources, results without a journey) is changed only by people of the whole
brand. Somebody limited to one property reads it, and records and checks only what is about a publication or a channel of that property."""

from __future__ import annotations

import secrets
from datetime import date, timedelta

import pytest
from sqlalchemy import text

from brain_nexus.tests import test_m45_conversions as CV
from brain_nexus.tests.conftest import T1
from brain_nexus.tests.test_m45_conversions import B, NOW, PAGE, H, entry, http, journey, piece, ready, visit  # noqa: F401 (two fixtures)

MINE, OTHER = "prop-m46-mine", "prop-m46-other"
for _n, _roles in (("mate", ["brand_editor", "publisher"]), ("checker", ["sandbox_approver"])):
    CV.TOKENS[_n] = secrets.token_urlsafe(32)
    CV.TABLE[CV.TOKENS[_n]] = {"actor_id": f"actor-m46-{_n}", "roles": _roles, "tenant_id": T1, "brand_id": B, "property_id": MINE, "human": True}


@pytest.fixture(scope="module")
def jobs(ready, admin_engine):  # noqa: F811
    out = {}
    for prop in (MINE, OTHER):
        out[prop] = piece(admin_engine, real=True)
        with admin_engine.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))
            c.execute(text("UPDATE publication_jobs SET property_id = :p WHERE job_id = CAST(:j AS uuid)"), {"p": prop, "j": out[prop]})
            c.execute(text("UPDATE social_accounts SET property_id = :p WHERE account_id = (SELECT account_id FROM publication_jobs WHERE job_id = CAST(:j AS uuid))"),
                      {"p": prop, "j": out[prop]})
    return out


def record(http, who, registry, subject, value=None, action="RECORD"):  # noqa: F811
    return http.post(f"/sandbox/v1/registries/{registry}/entries", headers=H(who), json={"subject_key": subject, "action": action, "value": value or {}})


def no(r):
    assert (r.status_code, r.json()["error_code"]) == (403, "SCOPE_DENIED") and "whole brand" in r.json()["message"], r.text


def test_what_belongs_to_the_whole_brand_is_read_and_not_changed(http, ready, jobs):  # noqa: F811
    for registry, subject, value in (("destination", "https://shop.example/new", {"regulated": False}), ("consent", "newsletter", {"basis": "a form", "purpose": "sending news"}),
                                     ("link_rule", "whatsapp", {"links_allowed": True}), ("journey", "of-the-other", journey(jobs[OTHER])),
                                     ("journey", "of-no-property", journey(ready["course-real"])),
                                     ("journey", "course-real", journey(jobs[MINE]))):  # the name of a journey that is not theirs
        no(record(http, "mate", registry, subject, value))
    for registry, subject in (("destination", PAGE), ("consent", "website-visitors"), ("callback_source", "shop-site"), ("journey", "course-real")):
        before = http.get(f"/sandbox/v1/registries/{registry}/entries", headers=H("mate"), params={"subject_key": subject})
        no(record(http, "mate", registry, subject, action="REVOKE"))
        got = http.get(f"/sandbox/v1/registries/{registry}/entries", headers=H("mate"), params={"subject_key": subject})
        assert got.status_code == 200 and got.json()["items"] == before.json()["items"], got.text  # read, and unchanged
        assert [x["status"] for x in got.json()["items"]].count("ACTIVE") == 1, got.text  # another test may have recorded the same page before
    assert record(http, "ed", "destination", "https://shop.example/new", {"regulated": False}).status_code == 201


def test_what_is_about_the_own_property_is_recorded_and_checked_there(http, jobs, admin_engine):  # noqa: F811
    mine = record(http, "mate", "journey", "of-mine", journey(jobs[MINE]))
    assert mine.status_code == 201, mine.text
    other = entry(http, "journey", "of-the-other", journey(jobs[OTHER]), approve=False)
    page = entry(http, "destination", "https://shop.example/second", {"regulated": False}, approve=False)
    rows = {x["entry_id"]: (x["may_decide"], x["why_not"]) for r in ("journey", "destination")
            for x in http.get(f"/sandbox/v1/registries/{r}/entries", headers=H("checker")).json()["items"]}
    assert rows[mine.json()["entry_id"]] == (True, None)
    review = lambda who, r, e: http.post(f"/sandbox/v1/registries/{r}/entries/{e}/review", headers=H(who), json={"decision": "approve"})  # noqa: E731
    for r, e in (("journey", other), ("destination", page)):
        assert rows[e["entry_id"]] == (False, "OTHER_PROPERTY")
        no(review("checker", r, e["entry_id"]))
        assert review("ap", r, e["entry_id"]).status_code == 201
    assert review("checker", "journey", mine.json()["entry_id"]).json()["status"] == "ACTIVE"
    look = {"what_was_seen": "Few people left after the last posts.", "seen_on": date.today().isoformat(), "until": (date.today() + timedelta(days=7)).isoformat()}
    with admin_engine.begin() as c:
        of = {p: c.execute(text("SELECT account_id FROM publication_jobs WHERE job_id = CAST(:j AS uuid)"), {"j": j}).scalar_one() for p, j in jobs.items()}
    no(record(http, "mate", "audience", of[OTHER], look))
    assert record(http, "mate", "audience", of[MINE], look).status_code == 201
    assert record(http, "mate", "audience", of[MINE], action="REVOKE").status_code == 201


def test_a_result_by_hand_belongs_to_the_property_of_its_publication(http, ready, jobs):  # noqa: F811
    entry(http, "journey", "result-mine", journey(jobs[MINE]))
    entry(http, "journey", "result-other", journey(jobs[OTHER]))
    at = (NOW() - timedelta(hours=1)).isoformat()

    def result(who, j, kind="click"):
        return http.post("/sandbox/v1/conversions/events", headers=H(who), json={"journey": j, "visit": visit() if j else None, "kind": kind, "occurred_at": at,
                                                                                 "evidence_ref": "shop export, week 52"})

    for j, kind in (("result-other", "click"), ("course-real", "click"), ("nobody-knows", "conversion"), (None, "conversion")):
        no(result("mate", j, kind))
        assert j == "nobody-knows" or result("ed", j, kind).status_code == 200
    got = result("mate", "result-mine")
    assert got.status_code == 200 and got.json()["counted"] is True, got.text
    assert http.get("/sandbox/v1/conversions", headers=H("mate")).status_code == 200


def test_the_page_knows_the_limit_of_a_person(http):  # noqa: F811
    limit = {who: http.get("/sandbox/v1/context", headers=H(who)).json()["limited_to_property"] for who in ("mate", "ed")}
    assert limit == {"mate": MINE, "ed": None}
