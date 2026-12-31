"""Mission 48, fault scenarios: an open incident stops every way out, also a post by hand; and two clocks that do not agree (PROPOSED, beyond RC4).

Scenario IDs: R3.6, R2.18. The rules of a server with a stand-in for Google (Mission 47) and the release by hand (Mission 44), all made up in
the throwaway database. ``xfail(strict)`` marks an expected result the product does not give yet.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta, timezone

import pytest

from brain_nexus.publishing.engine.service import EngineError
from brain_nexus.tests import test_m44_manual_release as R
from brain_nexus.tests import test_m47_application_uploads as U
from brain_nexus.tests.conftest import T1
from brain_nexus.tests.test_m44_manual_release import clean, who  # noqa: F401 (fixture)
from brain_nexus.tests.test_m44_manual_release import env as release_env  # noqa: F401 (fixture)
from brain_nexus.tests.test_m47_application_uploads import env, server, sql  # noqa: F401 (fixture)

TITLE = "m47 only for tests"  # ``env`` takes these away again
IST = timezone(timedelta(hours=5, minutes=30))


def incident(admin_engine, severity: str = "critical") -> str:
    return str(sql(admin_engine, U.INCIDENT.replace("'warning'", f"'{severity}'") + " RETURNING incident_id", t=T1, b=R.B, l="brand", k=R.B)[0]["incident_id"])


def closed(admin_engine, iid: str) -> None:
    assert sql(admin_engine, "UPDATE guardian_incidents SET state='closed', repair='made up, only for tests', repair_proof='a test', cause='other',"
               " repaired_by='m48-r', repaired_key='user:m48-r', repaired_at=now(), close_note='made up', closed_by='m48-c', closed_key='user:m48-c', closed_at=now()"
               " WHERE incident_id=:i", i=uuid.UUID(iid))


def test_r3_6_an_open_critical_incident_stops_the_upload_and_the_go_of_the_application(env, admin_engine):  # noqa: F811
    account = U.channel(env, admin_engine)
    job, later = U.planned(env, admin_engine, account), U.planned(env, admin_engine, account)
    U.released(env, job)
    incident(admin_engine)
    assert U.held(env, job) == "INCIDENT_OPEN"
    assert U.code(env["api"].release.request, who("publisher"), later, reason="next", way="application") in ("INCIDENT_OPEN", "ANOTHER_RELEASE_IS_OPEN")


@pytest.mark.xfail(strict=True, raises=(AssertionError, pytest.fail.Exception), reason="M48 defect: the release by hand never asks for open incidents; review, GO and posting go on during a critical one")
@pytest.mark.parametrize("before", ["REQUESTED", "REVIEWED", "GO"])
def test_r3_6_an_open_critical_incident_stops_the_next_step_of_a_post_by_hand(env, admin_engine, before):  # noqa: F811
    rel = env["rel"]
    job, _ = R.item(env, admin_engine)
    rid, seen = R.upto(env, job, before), R.shown(rel, job)
    incident(admin_engine)
    step = {"REQUESTED": lambda: rel.review(who("reviewer"), rid, **seen, **R.EV, reason="reviewed"),
            "REVIEWED": lambda: rel.go(who("go"), rid, **seen, **R.EV, reason="GO for one post"),
            "GO": lambda: rel.place(who("publisher"), rid, **seen, reason="posting now")}[before]
    R.refused(step, "INCIDENT_OPEN")


@pytest.mark.xfail(strict=True, raises=(AssertionError, pytest.fail.Exception), reason="M48 defect: a GO given before an incident is good again once the incident is closed; no fresh review is asked for")
def test_r3_6_after_an_incident_the_old_go_is_not_enough(env, admin_engine):  # noqa: F811
    account = U.channel(env, admin_engine)
    job = U.planned(env, admin_engine, account)
    U.released(env, job)
    iid = incident(admin_engine)
    assert U.held(env, job) == "INCIDENT_OPEN"
    closed(admin_engine, iid)
    got = env["s"].engine.execute(U.W, job)
    assert got["state"] == "HELD" and U.begun(env) == 0, got["state"]


# ---- clocks --------------------------------------------------------------------------------------------------------------
def test_r2_18_a_time_in_india_is_the_same_moment_in_utc_and_nothing_goes_before_it(env, admin_engine):  # noqa: F811
    account = U.channel(env, admin_engine)
    U.trial(env, admin_engine, account)
    at = (datetime.now(IST) + timedelta(hours=3)).replace(microsecond=0)
    job = U.planned(env, admin_engine, account, at=at)
    (row,) = sql(admin_engine, "SELECT not_before FROM publication_jobs WHERE job_id=:j", j=uuid.UUID(job))
    assert row["not_before"] == at.astimezone(UTC) and row["not_before"].astimezone(IST).hour == at.hour
    U.released(env, job)
    assert U.due.send_due(env["s"]) == {} and U.begun(env) == 0
    with pytest.raises(EngineError) as e:
        env["s"].engine.execute(U.W, job)
    assert e.value.code == "NOT_DUE", e.value.code
    assert U.begun(env) == 0


def test_r2_18_a_time_that_just_passed_is_refused_in_every_way_to_write_it(env, admin_engine):  # noqa: F811
    account = U.channel(env, admin_engine)
    for at in (datetime.now(IST) - timedelta(seconds=5), datetime.now(UTC) - timedelta(seconds=5),
               (datetime.now(UTC) - timedelta(seconds=5)).replace(tzinfo=None)):
        assert U.code(U.planned, env, admin_engine, account, at=at) == "SCHEDULE_IN_PAST"


def test_r2_18_a_go_that_ran_out_stays_ended_when_the_clock_of_the_worker_is_slow(env, admin_engine, monkeypatch):  # noqa: F811
    """The worker's computer is ten minutes behind the database: a GO that ended one minute ago by the database must not send anything."""
    account = U.channel(env, admin_engine)
    job = U.planned(env, admin_engine, account)
    U.released(env, job)
    sql(admin_engine, "UPDATE manual_releases SET created_at=now() - interval '2 days', expires_at=now() - interval '1 minute' WHERE job_id=:j", j=job)
    slow = lambda: datetime.now(UTC) - timedelta(minutes=10)
    for x in (env["s"].live, env["s"].engine, env["s"].release):
        monkeypatch.setattr(x, "clock", slow)
    got = env["s"].engine.execute(U.W, job)
    assert (got["state"], U.begun(env)) == ("HELD", 0), (got["state"], got["last_code"])


def test_r2_18_an_approval_that_ran_out_stays_ended_when_the_clock_of_the_worker_is_slow(env, admin_engine, monkeypatch):  # noqa: F811
    account = U.channel(env, admin_engine)
    job = U.planned(env, admin_engine, account)
    U.released(env, job)
    assert sql(admin_engine, "UPDATE approvals SET expires_at=now() - interval '1 minute' WHERE approval_id=(SELECT approval_id FROM publication_jobs WHERE job_id=:j)",
               j=uuid.UUID(job))
    slow = lambda: datetime.now(UTC) - timedelta(minutes=10)
    for x in (env["s"].live, env["s"].engine, env["s"].release):
        monkeypatch.setattr(x, "clock", slow)
    got = env["s"].engine.execute(U.W, job)
    assert (got["state"], U.begun(env)) == ("HELD", 0), (got["state"], got["last_code"])


def test_r2_18_a_worker_whose_clock_is_fast_sends_nothing_before_the_time_by_the_database(env, admin_engine, monkeypatch):  # noqa: F811
    """The loop of the worker asks the database what is due, so a clock that is fast by one hour starts nothing."""
    account = U.channel(env, admin_engine)
    U.trial(env, admin_engine, account)
    job = U.planned(env, admin_engine, account, at=datetime.now(UTC) + timedelta(minutes=30))
    U.released(env, job)
    fast = lambda: datetime.now(UTC) + timedelta(hours=1)
    for x in (env["s"].live, env["s"].engine, env["s"].release):
        monkeypatch.setattr(x, "clock", fast)
    assert U.due.send_due(env["s"]) == {} and U.begun(env) == 0
