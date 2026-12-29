"""Mission 48 (PROPOSED ADR-0088): the worker plans what a person approved, and still sends nothing by itself.

Same place as ``test_m47_routine_publishing``: the rules of a server, a throwaway database, the stand-in for Google in memory. Here the AI verdict is the
one that is shipped (``core.ai_governance.routine_release``) and no part of the amendment is in force, as on a server today: a standing permission alone
sends nothing, and every video needs its own review and GO."""

from __future__ import annotations

from datetime import timedelta

import pytest

from brain_nexus.publishing import routine, routine_verdict
from brain_nexus.publishing.engine import due
from brain_nexus.publishing.engine.service import EngineError
from brain_nexus.publishing.policy import Policies
from brain_nexus.publishing.youtube import from_approved as YA
from brain_nexus.tests.test_m44_manual_release import clean, who  # noqa: F401 (fixture)
from brain_nexus.tests.test_m44_manual_release import env as release_env  # noqa: F401 (fixture)
from brain_nexus.tests.test_m47_application_uploads import (NOW, W, begun, channel, env, held, in_a_moment, job_of, released, server,  # noqa: F401
                                                            sql, uploads, wait_for)
from brain_nexus.tests.test_m47_routine_publishing import entries, jobs, open_channel, video  # noqa: F401 (fixture)


@pytest.fixture(autouse=True)
def as_shipped(env):  # noqa: F811
    """No verdict made up here."""
    for s in ("s", "api"):
        env[s].live.routine = routine_verdict.routine_release


def ready(env, admin_engine, **limits) -> str:  # noqa: F811
    """A channel whose trial is passed, with its rules and a standing permission."""
    return open_channel(env, admin_engine, **limits)


def test_an_approved_video_is_planned_by_itself_and_waits_for_its_own_release(env, admin_engine):  # noqa: F811
    account = ready(env, admin_engine)
    undecided, aid = video(env, admin_engine), video(env, admin_engine, decision="GO")
    assert routine.plan_due(env["s"]) == {"PLANNED": 1} and jobs(admin_engine, undecided) == []
    (j,) = jobs(admin_engine, aid)
    assert j["not_before"] > NOW() and j["created_by"] == W.actor_id
    assert routine.plan_due(env["s"]) == {}  # once
    assert sql(admin_engine, "SELECT 1 FROM routine_approvals WHERE approval_id=:a", a=aid) == []  # nobody was passed over
    # its time comes and nobody released it: the standing permission alone sends nothing
    at = in_a_moment(admin_engine) + timedelta(seconds=6)
    sql(admin_engine, "UPDATE publication_jobs SET not_before=:at WHERE job_id=:j", at=at, j=j["job_id"])
    missing = env["api"].release.status(who("publisher"), j["job_id"])["upload"]["missing"][0]
    assert missing["code"] == "AI_CHECK_MISSING" and "asks for a release of its own" in missing["who"]
    # people review and release exactly this video; then the worker uploads it at its time
    released(env, j["job_id"])
    assert due.send_due(env["s"]) == {} and begun(env) == 0
    wait_for(admin_engine, at)
    assert due.send_due(env["s"]) == {"PUBLISHED": 1}, job_of(env, j["job_id"])["last_code"]
    assert [u["basis"] for u in uploads(admin_engine, account)] == ["GO", "GO"] and job_of(env, j["job_id"])["receipt"]["source"] == "PROVIDER"


def test_without_a_release_nothing_leaves(env, admin_engine):  # noqa: F811
    ready(env, admin_engine)
    aid = video(env, admin_engine, decision="GO")
    assert routine.plan_due(env["s"]) == {"PLANNED": 1}
    (j,) = jobs(admin_engine, aid)
    at = in_a_moment(admin_engine)
    sql(admin_engine, "UPDATE publication_jobs SET not_before=:at WHERE job_id=:j", at=at, j=j["job_id"])
    wait_for(admin_engine, at)
    assert held(env, j["job_id"]) == "AI_CHECK_MISSING"
    sql(admin_engine, "UPDATE publication_jobs SET not_before=:at WHERE job_id=:j", at=(later := in_a_moment(admin_engine) + timedelta(seconds=5)), j=j["job_id"])
    released(env, j["job_id"], "REVIEWED")  # the review alone is not enough
    wait_for(admin_engine, later)
    assert held(env, j["job_id"]) == "GO_PENDING"


def test_the_calendar_decides_the_days(env, admin_engine):  # noqa: F811
    """A channel that runs for days: each approved video at its own time, two days ahead, one a day."""
    ready(env, admin_engine, per_day=1)
    first = (NOW() + timedelta(days=1)).replace(hour=10, minute=30, second=0, microsecond=0)
    made = [video(env, admin_engine, decision="GO", at=first + timedelta(days=n)) for n in (0, 1, 5)]
    out = routine.plan_due(env["s"])
    assert out["PLANNED"] >= 1 and out["LATER"] >= 1 and out["PLANNED"] + out["LATER"] == 3
    assert [j["not_before"] for j in jobs(admin_engine, made[0])] == [first] and jobs(admin_engine, made[2]) == []


@pytest.mark.parametrize("slot, kept", [(timedelta(days=-1), False), (timedelta(hours=1), False), (timedelta(hours=5), True)])
def test_a_late_approval_leaves_people_the_time_for_the_release(env, admin_engine, slot, kept):  # noqa: F811
    """A release can be asked for only before the planned time. A video approved after its slot was planned five minutes later, and then held."""
    ready(env, admin_engine)
    said = (NOW() + slot).replace(second=0, microsecond=0)
    aid = video(env, admin_engine, decision="GO", at=said)
    assert routine.plan_due(env["s"]) == {"PLANNED": 1}
    (j,) = jobs(admin_engine, aid)
    assert j["not_before"] == said if kept else timedelta(hours=23, minutes=55) < j["not_before"] - NOW() < timedelta(hours=60)
    released(env, j["job_id"])  # request, review and GO, without choosing a time


@pytest.mark.parametrize("kind", ["no permission", "ended", "stopped", "regulated", "rejected", "withdrawn", "rehearsal", "WhatsApp"])
def test_what_is_not_planned(env, admin_engine, kind):  # noqa: F811
    account = channel(env, admin_engine) if kind == "no permission" else ready(env, admin_engine)
    aid = video(env, admin_engine, decision="GO", platform="whatsapp" if kind == "WhatsApp" else "youtube")
    change = {"regulated": "UPDATE approvals SET risk_class='regulated' WHERE approval_id=:a", "rejected": "UPDATE approvals SET decision='REJECTED' WHERE approval_id=:a",
              "withdrawn": "UPDATE approvals SET decision='REJECTED', invalidated_at=now(), invalidated_reason='test' WHERE approval_id=:a",
              "rehearsal": "UPDATE approvals SET approver_kind='SANDBOX_SYNTHETIC' WHERE approval_id=:a"}.get(kind)
    if change:
        assert sql(admin_engine, change, a=aid)
    if kind == "ended":
        sql(admin_engine, "INSERT INTO upload_authorization_ends (authorization_id, tenant_id, brand_id, ended_by, reason) SELECT authorization_id, tenant_id, brand_id, 'x', 'ended'"
            " FROM upload_authorizations WHERE account_id=:a", a=account)
    if kind == "stopped":
        Policies(env["api"].release).pause(who("go"), account, "stop")
    out = routine.plan_due(env["s"])
    assert "PLANNED" not in out and jobs(admin_engine, aid) == [], out


def test_a_program_plans_only_on_a_channel_with_a_permission(env, admin_engine):  # noqa: F811
    """The planner itself asks again, whoever calls it: a program is no publisher of its own."""
    say = {"self_declared_made_for_kids": False, "contains_synthetic_media": True, "paid_promotion": False, "privacy_status": "private"}
    ready(env, admin_engine)
    other, aid = channel(env, admin_engine), video(env, admin_engine, decision="GO")

    def plan(account: str, by_routine: bool = True) -> str:
        with pytest.raises(EngineError) as e:
            YA.plan(env["s"].engine, W, approval_id=aid, account_id=account, idempotency_key=f"k-{account}", decisions=say, by_routine=by_routine)
        return e.value.code
    assert plan(other) == "PERSON_DECIDES" and plan(other, by_routine=False) == "SIGNED_IN_PERSON_REQUIRED" and jobs(admin_engine, aid) == []


def test_many_undecided_pieces_do_not_hide_an_approved_one(env, admin_engine, monkeypatch):  # noqa: F811
    ready(env, admin_engine)
    for _ in range(3):
        video(env, admin_engine, at=NOW() - timedelta(days=3))
    aid = video(env, admin_engine, decision="GO")
    real = routine.pieces
    monkeypatch.setattr(routine, "pieces", lambda conn, g, **kw: real(conn, g, **{**kw, "limit": 2}))
    assert routine.plan_due(env["s"]) == {"PLANNED": 1} and len(jobs(admin_engine, aid)) == 1
