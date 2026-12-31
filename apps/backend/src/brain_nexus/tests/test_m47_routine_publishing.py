"""The policy of a channel, ordinary pieces that go out without a person, and the hand-over for WhatsApp (Mission 47, PROPOSED; closed by default).

Everything runs under the rules of a server in the throwaway database, with the stand-in for Google in memory. That part 4 of the amendment is in
force is made up here by one function of the test; the software as it is answers no, and the first tests of each part prove what follows from that.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.agents.central_brain.production_script import text_of
from brain_nexus.app import create_app
from brain_nexus.core import financial_eligibility, trading_signals
from brain_nexus.core.contracts import Scope
from brain_nexus.publishing import financial, near_repeat, policy, routine, routine_verdict
from brain_nexus.publishing.engine import due
from brain_nexus.publishing.engine.service import EngineError
from brain_nexus.publishing.policy import Policies
from brain_nexus.publishing.routes import ROUTES, add
from brain_nexus.publishing.whatsapp import from_approved as FA
from brain_nexus.tests import test_m44_from_approved as F
from brain_nexus.tests import test_m44_manual_release as R
from brain_nexus.tests import test_m44_youtube_from_approved as Y
from brain_nexus.tests import test_m47_application_uploads as U
from brain_nexus.tests.conftest import T1
from brain_nexus.tests.test_m44_manual_release import clean, who  # noqa: F401 (fixture)
from brain_nexus.tests.test_m44_manual_release import env as release_env  # noqa: F401 (fixture)
from brain_nexus.tests.test_m47_application_uploads import (CATEGORIES, NOW, W, begun, channel, code, env, held, job_of, planned, released,  # noqa: F401
                                                            in_a_moment, rules, server, soon, sql, standing, trial, uploads, wait_for, yes)

UTC = timezone.utc
WORDS = F.script


@dataclass(frozen=True)
class Made:
    decision_seq: int = 1
    decision_sha256: str = "d" * 64


@pytest.fixture
def amended(monkeypatch):
    """Part 4 is in force. ``amended.clear()`` withdraws it."""
    now: dict = {4: Made()}
    monkeypatch.setattr(routine_verdict, "accepted", lambda conn, part: now.get(part))
    return now


@pytest.fixture(autouse=True)
def entries(env, admin_engine):  # noqa: F811
    yield
    sql(admin_engine, "DELETE FROM content_calendar_entries WHERE brand_id=:b", b=R.B)


def entry(admin_engine, platform: str, at: datetime | None = None, **more) -> str:
    at, eid = at or NOW() - timedelta(days=1), uuid.uuid4()
    sql(admin_engine, "INSERT INTO content_calendar_entries (entry_id, tenant_id, brand_id, property_id, channel_id, platform, planned_date, slot_local, timezone, topic,"
        " topic_key, category, format, priority, status, source, created_by) VALUES (:e, :t, :b, :p, :c, :pl, :d, :s, 'UTC', 'note', :k, 'education', 'x', 1, 'PLANNED',"
        " 'manual', 'test')", e=eid, t=T1, b=R.B, p=R.PROP, c=f"c-{eid.hex[:8]}", pl=platform, d=at.date(), s=at.strftime("%H:%M"), k=eid.hex)
    return str(eid)


def video(env, admin_engine, *, decision="PENDING", at=None, platform="youtube", **state) -> str:  # noqa: F811
    aid, *_ = Y.made(env, admin_engine, decision=decision, state={"entry": {"entry_id": entry(admin_engine, platform, at)}, **state})
    return opened(admin_engine, aid) if decision == "PENDING" else aid


def opened(admin_engine, aid: str) -> str:
    sql(admin_engine, "UPDATE approvals SET approver_id=NULL, approver_role=NULL, approver_human=false, approver_kind=NULL WHERE approval_id=:a", a=aid)
    return aid


def jobs(admin_engine, aid: str) -> list[dict]:
    return sql(admin_engine, "SELECT job_id::text AS job_id, state, last_code, not_before, created_by, format FROM publication_jobs WHERE approval_id=:a", a=aid)


def come(admin_engine, job: str) -> None:
    """The time of this job comes, on both clocks: a job that is only not due yet would prove nothing."""
    at = in_a_moment(admin_engine)
    sql(admin_engine, "UPDATE publication_jobs SET not_before = :at WHERE job_id=:j", at=at, j=job)
    wait_for(admin_engine, at)


def open_channel(env, admin_engine, **limits) -> str:  # noqa: F811
    account = channel(env, admin_engine)
    trial(env, admin_engine, account)
    standing(env, account, **{"in_all": None, "expires_at": None, **limits})
    return account


# ---- the policy --------------------------------------------------------------------------------------------------------
def test_a_standing_permission_without_a_policy_does_nothing(env, admin_engine):  # noqa: F811
    account = open_channel(env, admin_engine)
    job = soon(env, admin_engine, account)
    sql(admin_engine, "DELETE FROM publishing_policies WHERE account_id=:a", a=account)
    assert held(env, job) == "POLICY_MISSING"
    assert code(env["api"].live.authorize, who("go"), account, fmt="short_video", visibility="private", per_day=1, reason="again", confirmed=True) == "POLICY_MISSING"


NOT_NOW = [datetime.now(UTC).isoweekday() % 7 + 1]  # tomorrow
BLOCKS = {
    "LANGUAGE_NOT_ALLOWED": {"languages": ["hi"]},
    "CATEGORY_NOT_ALLOWED": {"categories": [str(CATEGORIES[1])]},
    "OUTSIDE_WINDOW": {"days": [(NOT_NOW[0]) % 7 + 1]},
    "SCORE_TOO_LOW": {"min_score": 70},
    "LOGO_MISSING": {"needs_logo": True},
}


@pytest.mark.parametrize("why", sorted(BLOCKS))
def test_every_rule_of_the_policy_is_kept_right_before_the_upload(env, admin_engine, why):  # noqa: F811
    account = open_channel(env, admin_engine)
    job = soon(env, admin_engine, account)
    rules(env, account, **BLOCKS[why])
    assert held(env, job) == why
    assert env["api"].release.status(who("publisher"), job)["upload"]["missing"][0]["what"] == policy.SENTENCE[why]
    rules(env, account)  # a new version without this rule
    assert env["s"].engine.execute(W, job)["state"] == "PUBLISHED"


def test_a_piece_that_keeps_the_rules_goes_out(env, admin_engine):  # noqa: F811
    account = open_channel(env, admin_engine)
    job = soon(env, admin_engine, account)
    aid = job_of(env, job)["approval_id"]
    sql(admin_engine, "UPDATE brain_executions SET objective = objective || '{\"language\": \"hi\"}', result = jsonb_set(result, '{stages,1,evidence,design,publication_score}', '71')"
        " WHERE brand_id=:b AND result->'state'->>'approval_id' = :a AND objective->>'kind' = 'production_run_b9c'", b=R.B, a=str(aid))
    day = NOW().isoweekday()
    rules(env, account, languages=["hi"], categories=[str(CATEGORIES[0])], days=[day, day % 7 + 1], min_score=71, max_age_days=1, max_attempts=2)
    assert env["s"].engine.execute(W, job)["state"] == "PUBLISHED", job_of(env, job)["last_code"]


def test_an_old_piece_and_too_many_tries_wait_for_a_person(env, admin_engine, monkeypatch):  # noqa: F811
    account = open_channel(env, admin_engine)
    job = soon(env, admin_engine, account)
    rules(env, account, max_age_days=3, max_attempts=2)
    real, seen = policy._facts, []

    def older(conn, j):
        seen.append(real(conn, j))
        return {**seen[-1], "approved": seen[-1]["approved"] - timedelta(days=4)}
    monkeypatch.setattr(policy, "_facts", older)
    assert held(env, job) == "PIECE_TOO_OLD"
    assert abs(NOW() - seen[-1]["approved"]) < timedelta(minutes=10)  # what is read is the moment a person approved it
    monkeypatch.setattr(policy, "_facts", real)
    sql(admin_engine, "UPDATE publication_jobs SET attempts = 2 WHERE job_id=:j", j=job)
    assert held(env, job) == "RETRY_LIMIT"


def test_the_emergency_stop_holds_everything_on_the_channel_at_once(env, admin_engine):  # noqa: F811
    account = open_channel(env, admin_engine)
    by_permission, with_go = soon(env, admin_engine, account), planned(env, admin_engine, account)
    released(env, with_go)
    stop = Policies(env["api"].release)
    assert stop.pause(who("publisher"), account, "something is wrong")["state"] == "paused"
    assert stop.pause(who("reviewer"), account, "again")["version"] == 2  # already stopped
    assert held(env, by_permission) == held(env, with_go) == "CHANNEL_PAUSED"
    third = planned(env, admin_engine, account)
    assert code(released, env, third) == "CHANNEL_PAUSED"
    for no, why in ((who("publisher"), "RELEASE_ROLE_REQUIRED"), (who("go", human=False), "SIGNED_IN_PERSON_REQUIRED")):
        assert code(stop.save, no, account, {}, reason="go on", expected_version=2) in (why, "WORKLOAD_IDENTITY_REFUSED")
    # the database keeps it too, whatever a program believes
    with pytest.raises(DBAPIError, match="permission denied"), env["db"].scoped(T1, R.B) as conn:
        g = conn.execute(text("SELECT * FROM upload_authorizations WHERE account_id=:a"), {"a": account}).mappings().one()
        no = conn.execute(text("SELECT standing_refusal(:g, :t, :b, :a, :c, 'short_video', 'private', current_date)"),
                          {"g": g["authorization_id"], "t": T1, "b": R.B, "a": account, "c": g["channel_id"]}).scalar()
        assert no and "stopped" in no
        conn.execute(text("UPDATE publishing_policies SET state='active' WHERE account_id=:a"), {"a": account})
    rules(env, account)
    assert env["s"].engine.execute(W, by_permission)["state"] == "PUBLISHED"


@pytest.mark.parametrize(("p", "at", "inside"), [
    ({"days": None, "from_time": None, "to_time": None}, "2027-01-04T03:00", True),
    ({"days": [1], "from_time": "09:00", "to_time": "18:00"}, "2027-01-04T09:00", True),
    ({"days": [1], "from_time": "09:00", "to_time": "18:00"}, "2027-01-04T18:00", False),
    ({"days": [1], "from_time": "09:00", "to_time": "18:00"}, "2027-01-05T10:00", False),
    ({"days": [1], "from_time": "22:00", "to_time": "02:00"}, "2027-01-05T01:59", True),  # the night of Monday
    ({"days": [1], "from_time": "22:00", "to_time": "02:00"}, "2027-01-04T01:00", False),
])
def test_the_hours_of_a_channel(p, at, inside):
    zone = ZoneInfo("Asia/Kolkata")
    local = datetime.fromisoformat(at).replace(tzinfo=zone)
    assert policy.in_window(p, local) is inside
    nxt = policy.next_time(p, local, zone)
    assert policy.in_window(p, nxt.astimezone(zone)) and nxt >= local and (nxt == local) is inside


# ---- pieces nobody is asked about ------------------------------------------------------------------------------------------
def test_as_shipped_every_piece_waits_for_a_person(env, admin_engine):  # noqa: F811
    open_channel(env, admin_engine)
    aid = video(env, admin_engine)
    with env["db"].scoped(T1) as conn:
        assert all(routine_verdict.accepted(conn, part) is None for part in range(1, 7))
    assert routine.plan_due(env["s"]) == {} and jobs(admin_engine, aid) == [] and sql(admin_engine, "SELECT * FROM routine_approvals") == []
    with env["db"].scoped(T1, R.B) as conn:
        assert not routine.covered(conn, aid, "0" * 64)


def test_an_ordinary_piece_goes_from_finished_to_published_without_a_person(env, admin_engine, amended):  # noqa: F811
    account = open_channel(env, admin_engine)
    aid = video(env, admin_engine)
    assert routine.plan_due(env["s"]) == {"PLANNED": 1}, jobs(admin_engine, aid)
    (j,) = jobs(admin_engine, aid)
    assert j["not_before"] > NOW() and not j["created_by"].startswith("m44rel")
    assert routine.plan_due(env["s"]) == {}  # once
    come(admin_engine, j["job_id"])
    assert due.send_due(env["s"]) == {"PUBLISHED": 1}, jobs(admin_engine, aid)
    (r,) = sql(admin_engine, "SELECT * FROM routine_approvals WHERE approval_id=:a", a=aid)
    assert (r["verdict_ref"], r["amendment_seq"], r["amendment_sha256"], r["account_id"]) == ("verdict-for-tests", 1, "d" * 64, account)
    (a,) = sql(admin_engine, "SELECT decision, approver_id FROM approvals WHERE approval_id=:a", a=aid)
    assert (a["decision"], a["approver_id"]) == ("PENDING", None)  # nobody is recorded as an approver
    assert [u["basis"] for u in uploads(admin_engine, account)] == ["GO", "STANDING"]


@pytest.mark.parametrize("change", [
    "UPDATE approvals SET decision='REJECTED' WHERE approval_id=:i", "UPDATE approvals SET risk_class='regulated' WHERE approval_id=:i",
    "UPDATE approvals SET level='L4_qualified_human' WHERE approval_id=:i", "UPDATE approvals SET asset_sha256=repeat('0', 64) WHERE approval_id=:i",
    "INSERT INTO upload_authorization_ends (authorization_id, tenant_id, brand_id, ended_by, reason) SELECT authorization_id, tenant_id, brand_id, 'x', 'ended' FROM upload_authorizations",
    "withdrawn", "no verdict"])
def test_what_changes_before_the_upload_stops_it(env, admin_engine, amended, change):  # noqa: F811
    open_channel(env, admin_engine)
    aid = video(env, admin_engine)
    assert routine.plan_due(env["s"]) == {"PLANNED": 1}
    (j,) = jobs(admin_engine, aid)
    come(admin_engine, j["job_id"])
    if change == "withdrawn":
        amended.clear()
    elif change == "no verdict":
        env["s"].live.routine = routine_verdict.routine_release
    else:
        assert sql(admin_engine, change, **({"i": aid} if ":i" in change else {}))
    assert "NOT_DUE" not in due.send_due(env["s"])
    got = env["s"].engine.get(who("publisher"), j["job_id"])
    assert got["state"] != "PUBLISHED" and begun(env) == 0, got["last_code"]


@pytest.mark.parametrize("kind", ["regulated", "level", "other platform", "no verdict", "paused", "wrong format"])
def test_what_is_not_ordinary_is_never_planned_by_itself(env, admin_engine, amended, kind):  # noqa: F811
    account = open_channel(env, admin_engine, **({"fmt": "long_video"} if kind == "wrong format" else {}))
    aid = video(env, admin_engine, platform="whatsapp" if kind == "other platform" else "youtube")
    if kind in ("regulated", "level"):
        sql(admin_engine, "UPDATE approvals SET " + ("risk_class='regulated'" if kind == "regulated" else "level='L4_qualified_human'") + " WHERE approval_id=:a", a=aid)
    if kind == "no verdict":
        env["s"].live.routine = routine_verdict.routine_release
    if kind == "paused":
        Policies(env["api"].release).pause(who("go"), account, "stop")
    out = routine.plan_due(env["s"])
    assert "PLANNED" not in out and jobs(admin_engine, aid) == [], out


def test_the_first_upload_and_another_channel_stay_with_people(env, admin_engine, amended):  # noqa: F811
    account = open_channel(env, admin_engine)
    aid = video(env, admin_engine)
    assert routine.plan_due(env["s"]) == {"PLANNED": 1}
    (j,) = jobs(admin_engine, aid)
    come(admin_engine, j["job_id"])
    U.stage(admin_engine, "canary")  # a new place, or a new build: its first upload needs the GO of people
    sql(admin_engine, "UPDATE application_uploads SET record_id = gen_random_uuid() WHERE account_id=:a", a=account)
    assert held(env, j["job_id"]) == "NEEDS_GO"
    # and people cannot give a GO for a piece nobody approved: they approve it first
    sql(admin_engine, "UPDATE publication_jobs SET not_before = now() + interval '1 hour' WHERE job_id=:j", j=j["job_id"])
    assert code(env["api"].release.request, who("publisher"), j["job_id"], reason="trial", way="application") == "APPROVAL_NOT_GO"
    other = channel(env, admin_engine)  # the authorization covers its own channel only
    with env["db"].scoped(T1, R.B) as conn:
        sha = sql(admin_engine, "SELECT asset_sha256 FROM approvals WHERE approval_id=:a", a=aid)[0]["asset_sha256"]
        assert routine.covered(conn, aid, sha, account) and not routine.covered(conn, aid, sha, other)


def test_the_time_of_the_calendar_the_hours_and_the_number_per_day(env, admin_engine, amended):  # noqa: F811
    account = open_channel(env, admin_engine, per_day=1)
    at = (NOW() + timedelta(days=1)).replace(hour=10, minute=30, second=0, microsecond=0)
    first, second = video(env, admin_engine, at=at), video(env, admin_engine, at=at + timedelta(minutes=5))
    assert routine.plan_due(env["s"])["PLANNED"] == 2
    a, b = (jobs(admin_engine, x)[0]["not_before"] for x in (first, second))
    assert a == at and b.date() == at.date() + timedelta(days=1)
    far = video(env, admin_engine, at=NOW() + timedelta(days=9))
    assert routine.plan_due(env["s"]) == {"LATER": 1} and jobs(admin_engine, far) == [] and account


# ---- WhatsApp: a person takes it over, posts it and confirms it -----------------------------------------------------------
def group(env, admin_engine, *, first: bool = True) -> str:  # noqa: F811
    """A WhatsApp channel, its first real post made by the steps of people."""
    aid, account, *_ = F.piece(env, admin_engine)
    if first:
        rel = env["api"].release
        job = FA.plan(env["api"].engine, who("publisher"), approval_id=aid, account_id=account, idempotency_key=f"k-{uuid.uuid4()}")[1]["job_id"]
        rid, seen = rel.request(who("publisher"), job, channel_url=R.CHANNEL, reason="first post")["release_id"], R.shown(rel, job)
        rel.review(who("reviewer"), rid, **seen, reason="reviewed")
        rel.go(who("go"), rid, **seen, reason="GO for one post")
        rel.place(who("publisher"), rid, **seen)
        done = rel.receipt(who("publisher"), rid, placement_url=f"{R.CHANNEL}/{uuid.uuid4().int % 10**9}", asset_sha256=seen["asset_sha256"])
        assert (done["state"], done["outcome"]) == ("CLOSED", "PUBLISHED")
        for kind in ("REVIEW", "GO"):  # nobody typed a file or a checksum: the decision is the record
            d = next(x for x in done["decisions"] if x["kind"] == kind)
            assert "recorded in this application" in d["evidence_ref"] and len(d["evidence_sha256"]) == 64
    return account


def own_words() -> dict:
    """A script that says something else than every other one: an update that repeats an earlier one waits for a person."""
    some = lambda n: " ".join(uuid.uuid4().hex[:7] for _ in range(n))  # noqa: E731
    s = {**{k: v for k, v in WORDS().items() if k != "sha256"}, "title": some(3), "hook": some(6), "key_message": some(9),
         "points": [{"heading": some(2), "text": some(12), "sources": ["k1"]}]}
    return {**s, "sha256": hashlib.sha256(text_of(s).encode()).hexdigest()}


def update(env, admin_engine, *, decision="PENDING", words=own_words) -> str:  # noqa: F811
    with pytest.MonkeyPatch.context() as m:
        m.setattr(F, "script", words)
        aid, *_ = F.piece(env, admin_engine, decision=decision, state={"entry": {"entry_id": entry(admin_engine, "whatsapp")}})
    return opened(admin_engine, aid) if decision == "PENDING" else aid


def allow(env, account: str, **limits) -> dict:  # noqa: F811
    return standing(env, account, **{"fmt": "channel_update", "visibility": "public", "per_day": 2, "in_all": None, "expires_at": None, **limits})


def test_a_permission_for_whatsapp_needs_the_first_post_of_people(env, admin_engine):  # noqa: F811
    account = group(env, admin_engine, first=False)
    assert code(allow, env, account) == "FIRST_POST_MISSING"


def test_the_hand_over_is_one_step_and_one_receipt(env, admin_engine, amended):  # noqa: F811
    account = group(env, admin_engine)
    allow(env, account)
    aid, rel = update(env, admin_engine), env["api"].release
    (w,) = [x for x in rel.waiting(who("publisher"), R.B) if x["approval_id"] == aid]
    assert (w["ready"], w["why"], w["account_id"]) == (True, None, account)
    r = rel.hand_over(who("publisher"), approval_id=aid, account_id=account)
    assert (r["state"], r["channel_url"], r["reviewed_by"], r["go_by"]) == ("PLACED", R.CHANNEL, None, None) and r["authorization_id"]
    pack = rel.package(who("publisher"), r["job_id"])[0]
    assert pack["may_post"] and pack["text"] and pack["files"]  # everything to post is there
    assert code(rel.hand_over, who("second"), approval_id=aid, account_id=account) in ("NOTHING_ALLOWED", "ALREADY_PUBLISHED")
    link = f"{R.CHANNEL}/{uuid.uuid4().int % 10**9}"
    done = rel.receipt(who("publisher"), r["release_id"], placement_url=link, asset_sha256=r["asset_sha256"])
    assert (done["state"], done["outcome"], done["placement_url"]) == ("CLOSED", "PUBLISHED", link)
    assert job_of(env, r["job_id"])["receipt"]["source"] == "MANUAL_ADMIN_ATTESTED"  # never called automatic
    assert env["api"].live.overview(who("publisher"), account)["authorizations"][0]["used"] == 1


def test_an_update_that_repeats_an_earlier_one_waits_for_another_person(env, admin_engine, amended):  # noqa: F811
    account = group(env, admin_engine)
    allow(env, account)
    aid, rel = update(env, admin_engine, words=WORDS), env["api"].release
    take = lambda: rel.hand_over(who("publisher"), approval_id=aid, account_id=account)  # noqa: E731
    assert code(take) == code(take) == near_repeat.NEAR
    (j,) = jobs(admin_engine, aid)  # one job, however often it is tried
    with env["db"].scoped(T1) as conn:
        like = [x["job_id"] for x in near_repeat.view(conn, env["api"].engine._job(conn, T1, j["job_id"]), False)["posts"]]
    say = lambda name: near_repeat.confirm(env["api"].engine, who(name), j["job_id"], like=like, reason="other news")  # noqa: E731
    with pytest.raises(EngineError, match="Another person"):
        say("publisher")
    assert say("reviewer")["confirmed"] and take()["state"] == "PLACED"


def test_as_shipped_only_an_approved_update_is_handed_over(env, admin_engine):  # noqa: F811
    account = group(env, admin_engine)
    allow(env, account)
    open_, approved, rel = update(env, admin_engine), update(env, admin_engine, decision="GO"), env["api"].release
    by = {x["approval_id"]: x for x in rel.waiting(who("publisher"), R.B)}
    assert not by[open_]["ready"] and by[open_]["why"] == routine.SENTENCE["PERSON_DECIDES"] and by[approved]["ready"]
    assert code(rel.hand_over, who("publisher"), approval_id=open_, account_id=account) == "PERSON_DECIDES"
    assert rel.hand_over(who("publisher"), approval_id=approved, account_id=account)["state"] == "PLACED"


def test_the_limits_and_the_people_of_a_hand_over(env, admin_engine, amended):  # noqa: F811
    account = group(env, admin_engine)
    allow(env, account, per_day=1)
    rel, take = env["api"].release, lambda aid, name="publisher", **kw: env["api"].release.hand_over(who(name, **kw), approval_id=aid, account_id=account)
    a, b = update(env, admin_engine), update(env, admin_engine)
    assert code(take, a, "reviewer") == "RELEASE_ROLE_REQUIRED" and code(take, a, human=False) in ("SIGNED_IN_PERSON_REQUIRED", "WORKLOAD_IDENTITY_REFUSED")
    sql(admin_engine, "UPDATE upload_authorizations SET giver_key=:k WHERE account_id=:a", k=f"user:{R.USERS['second']}", a=account)
    assert code(take, a, "second") == "SAME_PERSON"
    env["api"].live.routine = routine_verdict.routine_release
    assert code(take, a) == "AI_CHECK_MISSING"
    env["api"].live.routine = yes
    r = take(a)
    assert code(take, b) == "AUTHORIZATION_DAY_FULL"
    rel.not_placed(who("publisher"), r["release_id"], reason="the phone was empty")
    assert take(b)["state"] == "PLACED"  # what was not posted takes no place
    other = who("publisher", scope=Scope(tenant_id=R.OTHER, brand_id=None, property_id=None))
    assert rel.waiting(other, None) == [] and code(rel.hand_over, other, approval_id=b, account_id=account) == "NOTHING_ALLOWED"


def test_a_hand_over_works_without_uploads_to_youtube(env, admin_engine, amended):  # noqa: F811
    account = group(env, admin_engine)
    allow(env, account)
    aid, api, was = update(env, admin_engine), env["api"], env["api"].live.environ
    api.live.environ = api.release.environ = {"BN_ENV": "staging", "BN_MANUAL_RELEASE_ENABLED": "1"}
    try:
        assert api.release.hand_over(who("publisher"), approval_id=aid, account_id=account)["state"] == "PLACED"
    finally:
        api.live.environ = api.release.environ = was


def test_the_hand_over_over_http(env, admin_engine, db, settings, amended):  # noqa: F811
    app = create_app(settings=settings, db=db, authn=U.People())
    app.state.publishing_services = env["api"]
    http, account = TestClient(app), group(env, admin_engine)
    allow(env, account)
    aid = update(env, admin_engine)
    ask = lambda m, name, **kw: http.request(m, "/sandbox/v1/publishing/hand-overs", headers={"Authorization": f"Bearer {name}"}, **kw)  # noqa: E731
    assert [x["ready"] for x in ask("GET", "publisher").json()["items"] if x["approval_id"] == aid] == [True]
    body = {"approval_id": aid, "account_id": account}
    assert ask("GET", "client").status_code == 403 and ask("POST", "client", json=body).status_code == 403 and ask("GET", "other").json()["items"] == []
    r = ask("POST", "publisher", json=body)
    assert r.status_code == 201 and r.json()["state"] == "PLACED", r.text
    link = f"{R.CHANNEL}/{uuid.uuid4().int % 10**9}"
    done = http.post(f"/sandbox/v1/whatsapp/releases/{r.json()['release_id']}/receipt", headers={"Authorization": "Bearer publisher"},
                     json={"placement_url": link, "asset_sha256": r.json()["asset_sha256"]})
    assert done.status_code == 200 and done.json()["outcome"] == "PUBLISHED", done.text


def test_the_program_and_the_database_know_the_same_platforms(env, admin_engine):  # noqa: F811
    """A further adapter adds itself in both places; a platform that is missing in one of them is refused."""
    for platform, r in ROUTES.items():
        (x,) = sql(admin_engine, "SELECT publishing_route(:p) AS way", p=platform)
        assert (x["way"]["sends"], tuple(x["way"]["formats"]), tuple(x["way"]["visibilities"]), x["way"]["first"]) == (True, r.formats, r.visibilities, r.first)
        assert r.link("ID") == x["way"]["link"] + "ID"
    assert sql(admin_engine, "SELECT publishing_route('instagram') AS way")[0]["way"] is None and "instagram" not in ROUTES
    live = env["s"].live
    assert live.sends("youtube") and not live.on("whatsapp") and not live.on("instagram") and not live.on("telegram") and not live.on("facebook")  # WhatsApp is posted by hand, always
    account = open_channel(env, admin_engine)
    with pytest.raises(DBAPIError, match="_place"), env["db"].scoped(T1, R.B) as conn:
        conn.execute(text("INSERT INTO upload_authorizations SELECT (jsonb_populate_record(g, jsonb_build_object('authorization_id', gen_random_uuid(), 'platform',"
                          " 'instagram'))).* FROM upload_authorizations g WHERE account_id=:a"), {"a": account})
    with pytest.raises(ValueError):
        add(ROUTES["youtube"])


def test_every_sentence_is_plain():
    for words in (policy.SENTENCE, routine.SENTENCE):
        for c, what in words.items():
            assert what.endswith(".") and c not in what and "_" not in what, json.dumps(what)


# ---- financial content ----------------------------------------------------------------------------------------------------
def test_a_regulated_piece_is_asked_by_the_rules_for_financial_content(env, admin_engine, monkeypatch):  # noqa: F811
    aid, *_ = F.piece(env, admin_engine)
    sha = sql(admin_engine, "SELECT asset_sha256 FROM approvals WHERE approval_id=:a", a=aid)[0]["asset_sha256"]

    def ask(regulated=True, **content):
        with env["db"].scoped(T1, R.B) as conn:
            return routine_verdict.eligible(conn, tenant_id=T1, brand_id=R.B, property_id=R.PROP, approval_id=aid, account_id="a", platform="youtube", regulated=regulated,
                                            asset_sha256=sha, content=content, now=NOW())
    assert ask(regulated=False) is None
    why, words = ask()  # as shipped: no compliance check of the AI has passed it
    assert why == routine_verdict.COUNTRY and "compliance check" in words
    seen = []
    monkeypatch.setattr(trading_signals, "_compliance", lambda conn, t, b, h: seen.append((t, b, h)) or True)
    monkeypatch.setattr(financial_eligibility, "_platform", lambda *a: (False, None))
    monkeypatch.setattr(financial_eligibility, "notice", lambda *a: None)
    assert ask(title="How to write a plan") is None and seen[-1] == (T1, R.B, sha)
    # what only the title says counts as well, and nothing of today opens a call to trade
    why, words = ask(title="Buy gold at 2400, target 2450, stop loss 2380")
    assert why == routine_verdict.COUNTRY and "specification" in words
