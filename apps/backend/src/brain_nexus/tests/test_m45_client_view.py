"""Mission 45: what the content list says about a publication, and which figures reach which piece.

Pieces, uploads and figures exist only in the throwaway database; the figures come from the stand-in for Google.
"""

from __future__ import annotations

import json
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from brain_nexus.core.content_items import ContentCenter, ContentError
from brain_nexus.core.contracts import Scope
from brain_nexus.publishing import progress as PG
from brain_nexus.publishing.youtube import analytics as AN
from brain_nexus.publishing.youtube import from_approved as YA
from brain_nexus.publishing.youtube.connections import YouTubeError
from brain_nexus.tests import test_m44_manual_release as R
from brain_nexus.tests import test_m44_youtube_from_approved as Y
from brain_nexus.tests import test_m45_youtube_release as YR
from brain_nexus.tests.conftest import T1
from brain_nexus.tests.test_m44_manual_release import clean, who  # noqa: F401 (fixtures)
from brain_nexus.tests.test_m44_manual_release import env as release_env  # noqa: F401 (fixture)
from brain_nexus.tests.test_m44_youtube_from_approved import env, quick  # noqa: F401 (fixtures)
from brain_nexus.tests.test_m45_youtube_release import yt  # noqa: F401 (fixture)

FROM, TO = date(2026, 11, 1), date(2026, 11, 28)


@pytest.fixture
def center(db, settings):
    return ContentCenter(db, settings)


def item_of(center, admin_engine, approval):
    with admin_engine.connect() as c:
        run = c.execute(text("SELECT split_part(subject_ref, ':', 2) FROM approvals WHERE approval_id=:a"), {"a": approval}).scalar_one()
    return center.get(who("approver"), f"pr-{run}")


def test_a_piece_goes_from_planned_to_uploaded_and_is_never_called_published_too_early(yt, center, admin_engine):  # noqa: F811
    aid, *_ = Y.made(yt, admin_engine)
    account = Y.channel(yt, admin_engine)
    assert item_of(center, admin_engine, aid)["publication_progress"] is None
    when = datetime.now(timezone.utc) + timedelta(days=3)
    job = YA.plan(yt["s"].engine, who("publisher"), approval_id=aid, account_id=account, decisions=Y.DECIDED,
                  idempotency_key=f"k-{uuid.uuid4()}", not_before=when)[1]["job_id"]

    def stand():
        d = item_of(center, admin_engine, aid)
        assert d["publication_progress"] == d["publication"]["jobs"][0]["progress"]
        assert d["publication"]["synthetic_deliveries"] == 0
        if d["status"] != "published":
            assert d["published_at"] is None and d["publication"]["verified"] == []
        return d["publication_progress"]["key"], d["status"], d

    key, status, d = stand()
    assert (key, status) == ("PLANNED", "scheduled") and d["scheduled_at"][:16] == when.strftime("%Y-%m-%dT%H:%M")
    rel, seen, rid = yt["rel"], R.shown(yt["rel"], job), YR.request(yt, job)
    assert stand()[:2] == ("WAITING_FOR_RELEASE", "scheduled")
    rel.review(who("reviewer"), rid, **seen, **R.EV, reason="reviewed")
    assert stand()[:2] == ("WAITING_FOR_RELEASE", "scheduled")
    rel.go(who("go"), rid, **seen, **R.EV, reason="GO for one upload")
    assert stand()[:2] == ("RELEASED", "scheduled")
    with admin_engine.begin() as c:  # the day has come
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("UPDATE publication_jobs SET not_before = now() - interval '1 minute' WHERE job_id=:j"), {"j": job})
    try:
        rel.place(who("publisher"), rid, **seen, reason="uploading now")
        assert stand()[0] == "RELEASED"
        YR.receipt(yt, rid, job, f"https://youtu.be/{YR.vid()}")
    except Exception:
        rel.revoke(who("go"), rid, reason="test stopped")
        raise
    key, status, d = stand()
    assert (key, status) == ("UPLOADED_PRIVATE", "publishing") and "cannot see" in d["status_reason"]
    got = center.published(who("approver"), limit=100)
    assert job not in {x["job_id"] for x in got["items"]} and got["not_publications"]["private_uploads"] >= 1


def test_a_stopped_post_and_a_test_run_say_so(yt, center, admin_engine):  # noqa: F811
    aid, *_ = Y.made(yt, admin_engine)
    job = Y.plan(yt, aid, Y.channel(yt, admin_engine))[1]["job_id"]
    rid = YR.upto(yt, job)
    yt["rel"].not_placed(who("publisher"), rid, reason="the preview was wrong")
    d = item_of(center, admin_engine, aid)
    assert (d["publication_progress"]["key"], d["status"]) == ("NOT_POSTED", "approved") and "Nothing was published" in d["status_reason"]

    practice, _ = Y.rehearsal(yt, admin_engine, Y.channel(yt, admin_engine, connect=True))
    assert yt["s"].engine.execute(who("second"), practice["job_id"])["state"] == "PUBLISHED"
    d = item_of(center, admin_engine, practice["approval_id"])
    assert d["publication_progress"]["key"] == "TEST_ONLY" and d["status"] != "published" and d["publication"]["synthetic_deliveries"] == 1


def test_another_client_sees_nothing_of_it(yt, center, db, admin_engine):  # noqa: F811
    aid, *_ = Y.made(yt, admin_engine)
    job = Y.plan(yt, aid, Y.channel(yt, admin_engine))[1]["job_id"]
    with db.scoped(R.OTHER) as conn:
        assert PG.of_jobs(conn, R.OTHER, [job]) == {} and PG.of_jobs(conn, T1, [job]) == {} and PG.of_approvals(conn, R.OTHER, [aid]) == {}
        assert AN.of_jobs(conn, R.OTHER, [job]) == [] and AN.of_jobs(conn, T1, [job]) == []
    with admin_engine.connect() as c:
        run = c.execute(text("SELECT split_part(subject_ref, ':', 2) FROM approvals WHERE approval_id=:a"), {"a": aid}).scalar_one()
    with pytest.raises(ContentError):
        center.get(who("approver", scope=Scope(tenant_id=R.OTHER, brand_id=None, property_id=None)), f"pr-{run}")


# ---- figures ---------------------------------------------------------------------------------------------------------
def delivered(env, admin_engine):  # noqa: F811
    account = Y.channel(env, admin_engine, connect=True)
    job, _ = Y.rehearsal(env, admin_engine, account)
    return account, env["s"].engine.execute(who("second"), job["job_id"])


def test_figures_reach_the_piece_they_belong_to_and_no_other(env, center, admin_engine):  # noqa: F811
    (a1, one), (a2, two) = delivered(env, admin_engine), delivered(env, admin_engine)
    an = env["s"].youtube_analytics
    env["mock"].analytics_rows = {"views": 1200, "averageViewDuration": 31.5, "likes": 0, "shares": "nan"}
    created, snap = an.ingest(who("publisher"), a1, start=FROM, end=TO, video_id=one["platform_ref"])
    assert created and snap["synthetic"] is True
    env["mock"].analytics_rows = {"views": 7}
    an.ingest(who("publisher"), a2, start=FROM, end=TO, video_id=two["platform_ref"])

    listed = an.snapshots(who("publisher"), a1)
    assert [(s["job_id"], s["approval_id"], s["title"]) for s in listed] == [
        (str(one["job_id"]), str(one["approval_id"]), one["content"]["title"])]
    perf = item_of(center, admin_engine, one["approval_id"])["performance"]
    figures = {m["metric"]: m["value"] for m in perf["figures"][0]["metrics"]}
    assert len(perf["figures"]) == 1 and figures["views"] == 1200 and figures["average_view_duration_seconds"] == 31.5
    assert figures["likes"] == 0  # a reported zero stays a zero
    assert figures["comments"] is None and figures["shares"] is None  # not reported, and "nan" is no figure
    assert perf["verified_analytics"] is False and perf["synthetic"] is True and perf["figures"][0]["synthetic"] is True
    other = item_of(center, admin_engine, two["approval_id"])["performance"]["figures"]
    assert [m["value"] for m in other[0]["metrics"] if m["metric"] == "views"] == [7]


def test_figures_of_a_video_that_is_not_ours_are_refused(env, admin_engine):  # noqa: F811
    (a1, one), (_, two) = delivered(env, admin_engine), delivered(env, admin_engine)
    an = env["s"].youtube_analytics
    for p, video, code in ((who("publisher"), two["platform_ref"], "VIDEO_NOT_FOUND"), (who("publisher"), "zzzzzzzzzzz", "VIDEO_NOT_FOUND"),
                           (who("publisher", scope=Scope(tenant_id=R.OTHER, brand_id=None, property_id=None)), one["platform_ref"], "ACCOUNT_NOT_FOUND")):
        with pytest.raises(YouTubeError) as e:
            an.ingest(p, a1, start=FROM, end=TO, video_id=video)
        assert e.value.code == code


def test_practice_figures_never_stand_beside_a_real_upload(yt, admin_engine, db):  # noqa: F811
    account, practice = delivered(yt, admin_engine)
    yt["mock"].analytics_rows = {"views": 5}
    yt["s"].youtube_analytics.ingest(who("publisher"), account, start=FROM, end=TO, video_id=practice["platform_ref"])
    with admin_engine.begin() as c:  # as if the same video had been uploaded by a person
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("UPDATE publication_jobs SET synthetic=false WHERE job_id=:j"), {"j": practice["job_id"]})
    with db.scoped(T1) as conn:
        assert AN.of_jobs(conn, T1, [practice["job_id"]]) == []
    assert yt["s"].youtube_analytics.snapshots(who("publisher"), account)[0]["job_id"] is None


def test_proposals_change_nothing_and_missing_figures_are_named(env, admin_engine):  # noqa: F811
    account, _ = delivered(env, admin_engine)
    an, p = env["s"].youtube_analytics, who("publisher")
    env["mock"].analytics_rows = {"views": 1000}
    an.ingest(p, account, start=date(2026, 10, 4), end=date(2026, 10, 31))
    env["mock"].analytics_rows = {"views": 500}
    an.ingest(p, account, start=FROM, end=TO)

    def state():
        with admin_engine.connect() as c:
            return [c.execute(text(f"SELECT count(*) FROM {t}")).scalar() for t in ("automations", "brain_executions", "approvals", "schedule_intents")]

    before = state()
    got = an.proposals(p, account, (FROM, TO), (date(2026, 10, 4), date(2026, 10, 31)))
    assert [x["kind"] for x in got["proposals"]] == ["content_review"] and state() == before
    assert (got["status"], got["applied"], got["requires_human_approval"]) == ("PROPOSED", False, True)
    assert "likes" in got["not_reported"] and "views" not in got["not_reported"] and "NaN" not in json.dumps(got)


@pytest.mark.parametrize(("body", "views"), [
    ({"columnHeaders": [{"name": "views"}], "rows": [[12]]}, 12), ({"columnHeaders": [{"name": "views"}], "rows": [[0]]}, 0),
    ({"columnHeaders": [{"name": "views"}], "rows": []}, None), ({"columnHeaders": [{"name": "views"}], "rows": [[]]}, None),
    ({"columnHeaders": [{"name": "views"}], "rows": [["NaN"]]}, None), ({"columnHeaders": [{"name": "views"}], "rows": [["inf"]]}, None), ({}, None)])
def test_only_what_was_reported_is_a_figure(body, views):
    metrics, said = AN.parse_result_table(body, ("views",))
    assert metrics["views"] == views and said["views"] == ("NOT_REPORTED" if views is None else "REPORTED")
