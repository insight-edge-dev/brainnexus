"""Mission 48 (PROPOSED ADR-0088): whoever has to do the next step of a publication reads it in the notifications of the client, once for each step.

Same place as ``test_m47_routine_publishing`` (throwaway database, the stand-in for Google in memory), with the AI verdict that is shipped."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text

from brain_nexus.core.client_insights import ClientInsights
from brain_nexus.publishing import notices, routine, routine_verdict
from brain_nexus.publishing.whatsapp import from_approved as FA
from brain_nexus.tests import m45_content_support as CS
from brain_nexus.tests import test_m44_manual_release as R
from brain_nexus.tests.conftest import T1
from brain_nexus.tests.test_m44_manual_release import clean, who  # noqa: F401 (fixture)
from brain_nexus.tests.test_m44_manual_release import env as release_env  # noqa: F401 (fixture)
from brain_nexus.tests.test_m47_application_uploads import channel, code, env, released, server, sql  # noqa: F401 (fixture)
from brain_nexus.tests.test_m47_routine_publishing import Made, allow, entries, group, jobs, open_channel, update, video  # noqa: F401 (fixture)


@pytest.fixture(autouse=True)
def as_shipped(env, admin_engine):  # noqa: F811
    for s in ("s", "api"):
        env[s].live.routine = routine_verdict.routine_release
    sql(admin_engine, "DELETE FROM client_notifications WHERE tenant_id=:t", t=T1)


def told(admin_engine) -> list[dict]:
    return sql(admin_engine, "SELECT kind, severity, title, detail, subject_type, subject_id, brand_id FROM client_notifications WHERE tenant_id=:t AND (kind LIKE 'release_%'"
               " OR kind LIKE 'publication_%') ORDER BY created_at, kind", t=T1)


def go(env, aid: str) -> str | None:  # noqa: F811
    """The step of ``approval_decision.decide`` after a person approved this piece for publication."""
    with env["db"].scoped(T1) as conn:
        a = conn.execute(text("SELECT approval_id, tenant_id, brand_id, property_id, risk_class, content_version FROM approvals WHERE approval_id=:a"), {"a": aid}).mappings().one()
        return notices.approved(conn, a)


def test_from_the_plan_to_the_go_each_next_person_is_told_once(env, admin_engine):  # noqa: F811
    open_channel(env, admin_engine)
    sql(admin_engine, "DELETE FROM client_notifications WHERE tenant_id=:t", t=T1)  # those of the trial
    aid = video(env, admin_engine, decision="GO")
    assert go(env, aid) is None  # the worker plans it by itself, so nobody is asked to
    assert routine.plan_due(env["s"]) == {"PLANNED": 1} and routine.plan_due(env["s"]) == {}
    (j,) = jobs(admin_engine, aid)
    released(env, j["job_id"])
    got = told(admin_engine)
    assert [x["kind"] for x in got] == ["publication_needs_release", "release_needs_review", "release_needs_go", "release_will_be_sent"]
    for x, role in zip(got, ("a publisher who did not make it", "a release reviewer who had no part", "a release approver, another person", "uploads it at its planned time")):
        assert role in x["detail"] and x["brand_id"] == R.B and (x["subject_type"], x["subject_id"][:3]) == ("content", "pr-") and "YouTube" in x["title"], x
    people = {who(n).actor_id for n in ("publisher", "reviewer", "go")}
    assert not any(p in x["title"] + x["detail"] for x in got for p in people)  # the role that is asked, never a person


def test_a_release_by_hand_ends_with_the_person_who_posts(env, admin_engine):  # noqa: F811
    group(env, admin_engine)
    got = told(admin_engine)
    assert [x["kind"] for x in got] == ["release_needs_review", "release_needs_go", "release_post_now"] and all("WhatsApp" in x["title"] for x in got)
    assert "records its link" in got[-1]["detail"] and got[-1]["severity"] == "warning"


def test_an_approved_update_for_whatsapp_waits_for_a_publisher(env, admin_engine, monkeypatch):  # noqa: F811
    account = group(env, admin_engine)
    allow(env, account)
    sql(admin_engine, "DELETE FROM client_notifications WHERE tenant_id=:t", t=T1)
    aid = update(env, admin_engine, decision="GO")
    assert go(env, aid) and go(env, aid) is None  # once
    (x,) = told(admin_engine)
    assert x["kind"] == "publication_to_plan" and '"Plan for WhatsApp"' in x["detail"] and "Ready to post" not in x["detail"]  # the short way is closed today
    monkeypatch.setattr(routine_verdict, "accepted", lambda conn, part: {4: Made()}.get(part))
    assert go(env, other := update(env, admin_engine, decision="GO")) and other != aid
    assert "Ready to post on WhatsApp" in told(admin_engine)[-1]["detail"]


def test_a_video_without_a_standing_permission_is_planned_by_a_person(env, admin_engine):  # noqa: F811
    channel(env, admin_engine)
    assert go(env, video(env, admin_engine, decision="GO")) and '"Plan for YouTube"' in told(admin_engine)[0]["detail"]


def test_an_approved_video_the_worker_cannot_plan_is_not_forgotten(env, admin_engine):  # noqa: F811
    """The permission is for Shorts, the video is a long one: nobody would have been told."""
    channel_ = open_channel(env, admin_engine)
    sql(admin_engine, "UPDATE upload_authorizations SET format='long_video' WHERE account_id=:a", a=channel_)
    sql(admin_engine, "DELETE FROM client_notifications WHERE tenant_id=:t", t=T1)
    aid = video(env, admin_engine, decision="GO")
    assert go(env, aid) is None and routine.plan_due(env["s"]) == routine.plan_due(env["s"]) == {"WRONG_FORMAT": 1} and jobs(admin_engine, aid) == []
    (x,) = told(admin_engine)  # once, however often the worker looks again
    assert x["kind"] == "publication_to_plan" and "names another format" in x["detail"] and '"Plan for YouTube"' in x["detail"]


def test_a_permission_for_one_automation_leaves_the_others_to_a_person(env, admin_engine):  # noqa: F811
    account = open_channel(env, admin_engine)
    sql(admin_engine, "UPDATE upload_authorizations SET automation_id=:u WHERE account_id=:a", u=uuid.uuid4(), a=account)
    sql(admin_engine, "DELETE FROM client_notifications WHERE tenant_id=:t", t=T1)
    assert go(env, video(env, admin_engine, decision="GO")) and '"Plan for YouTube"' in told(admin_engine)[0]["detail"]
    assert routine.plan_due(env["s"]) == {}


def test_no_notice_for_what_goes_nowhere(env, admin_engine):  # noqa: F811
    """A piece without an entry in the calendar belongs to no platform."""
    aid = video(env, admin_engine, decision="GO")
    sql(admin_engine, "DELETE FROM content_calendar_entries WHERE brand_id=:b", b=R.B)
    assert go(env, aid) is None and told(admin_engine) == []


def test_a_refused_step_tells_nobody(env, admin_engine):  # noqa: F811
    account = group(env, admin_engine, first=False)
    aid = update(env, admin_engine, decision="GO")
    acc = sql(admin_engine, "SELECT account_id FROM social_accounts WHERE brand_id=:b AND platform='whatsapp' AND account_id=:a", b=R.B, a=account)[0]["account_id"]
    job = FA.plan(env["api"].engine, who("publisher"), approval_id=aid, account_id=acc, idempotency_key=f"k-{uuid.uuid4()}")[1]["job_id"]
    rel = env["api"].release
    rid, seen = rel.request(who("publisher"), job, channel_url=R.CHANNEL, reason="first post")["release_id"], R.shown(rel, job)
    assert code(rel.go, who("go"), rid, **seen, reason="too early") == "RELEASE_STATE"
    assert code(rel.review, who("publisher"), rid, **seen, reason="my own") == "RELEASE_ROLE_REQUIRED"
    assert [x["kind"] for x in told(admin_engine)] == ["release_needs_review"]


def test_other_clients_read_nothing_of_it(env, admin_engine, settings):  # noqa: F811
    group(env, admin_engine)
    see = ClientInsights(env["db"], settings)
    assert see.notifications(who("reviewer"), T1)["total"] >= 3
    with env["db"].scoped(R.OTHER) as conn:
        assert conn.execute(text("SELECT count(*) FROM client_notifications WHERE kind LIKE 'release_%'")).scalar() == 0


def test_a_real_approval_for_publication_asks_the_publisher(db, settings, admin_engine, tmp_path_factory):
    """Through the page and the API: the person approves, the publishers of the client read it."""
    with CS.app(db, settings, tmp_path_factory) as c:
        for publication in (False, True):
            sql(admin_engine, "DELETE FROM client_notifications WHERE tenant_id=:t", t=T1)
            piece, at = CS.finished(admin_engine, "Position size in three steps", pipeline="shorts"), datetime.now(UTC) + timedelta(days=1)
            entry_id = uuid.uuid4()
            with admin_engine.begin() as x:
                x.execute(text("SET LOCAL session_replication_role = replica"))
                x.execute(text("INSERT INTO content_calendar_entries (entry_id, tenant_id, brand_id, property_id, channel_id, platform, planned_date, slot_local, timezone,"
                               " topic, topic_key, category, format, priority, status, source, created_by) VALUES (:e, :t, :b, :p, :c, 'youtube', :d, '10:00', 'UTC', 'note', :c,"
                               " 'education', 'x', 1, 'PLANNED', 'manual', 'm45c-maker')"),
                          {"e": entry_id, "t": T1, "b": CS.A, "p": CS.PROP, "c": entry_id.hex, "d": at.date()})
            CS.change(admin_engine, piece, entry={"entry_id": str(entry_id)})
            CS.approve(c, "approver", piece, publication=publication)
            seen = [n for n in CS.call(c, "maker", f"clients/{T1}/notifications")["items"] if n["kind"] == "publication_to_plan"]
            if not publication:
                assert seen == []
                continue
            (n,) = seen
            assert (n["subject_type"], n["subject_id"], n["brand_id"]) == ("content", piece["id"], CS.A) and '"Plan for YouTube"' in n["detail"]
            assert "Position size in three steps" in n["title"] and not [x for x in CS.call(c, "neighbour", f"clients/{T1}/notifications")["items"] if x["kind"] == "publication_to_plan"]
