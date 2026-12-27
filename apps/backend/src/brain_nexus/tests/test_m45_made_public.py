"""A private upload that a person made public on YouTube (Mission 45, PROPOSED): one person records the link and the time, another one
confirms it, and only then does any page call the video public. No upload, no network: the videos are rows in the throwaway database.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from brain_nexus.core import related_content as RC
from brain_nexus.core.content_items import ContentCenter
from brain_nexus.core.contracts import Scope
from brain_nexus.publishing import made_public as MP
from brain_nexus.publishing import progress as PG
from brain_nexus.publishing.registries.store import RegistryError, RegistryStore
from brain_nexus.publishing.youtube import performance as PF
from brain_nexus.tests import test_m44_manual_release as R
from brain_nexus.tests import test_m44_youtube_from_approved as Y
from brain_nexus.tests import test_m45_piece_performance as PP
from brain_nexus.tests import test_m45_youtube_release as YR
from brain_nexus.tests.conftest import T1
from brain_nexus.tests.test_m44_manual_release import clean, who  # noqa: F401 (fixtures)
from brain_nexus.tests.test_m44_manual_release import env as release_env  # noqa: F401 (fixture)
from brain_nexus.tests.test_m44_youtube_from_approved import env, quick  # noqa: F401 (fixtures)
from brain_nexus.tests.test_m45_piece_performance import channel  # noqa: F401 (fixture)
from brain_nexus.tests.test_m45_youtube_release import yt  # noqa: F401 (fixture)

REG = "made_public"
CHECKER = lambda **kw: who("reviewer", "sandbox_approver", **kw)  # noqa: E731


@pytest.fixture(autouse=True)
def nothing_left(admin_engine):
    yield
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("DELETE FROM registry_reviews WHERE entry_id IN (SELECT entry_id FROM registry_entries WHERE registry='made_public')"))
        c.execute(text("DELETE FROM registry_entries WHERE registry='made_public'"))


@pytest.fixture
def store(db):
    return RegistryStore(db)


@pytest.fixture
def up(yt, admin_engine):  # noqa: F811
    """A video that a person uploaded as private after its release: (approval, job, video)."""
    aid, *_ = Y.made(yt, admin_engine)
    job = Y.plan(yt, aid, Y.channel(yt, admin_engine))[1]["job_id"]
    rid, v = YR.upto(yt, job), YR.vid()
    YR.receipt(yt, rid, job, f"https://youtu.be/{v}")
    return str(aid), str(job), v


def said(v, at=None, link="https://youtu.be/{}"):
    return {"url": link.format(v), "public_at": (at or datetime.now(timezone.utc)).isoformat()}


def refused(code, fn, *a, **kw):
    with pytest.raises(RegistryError) as e:
        fn(*a, **kw)
    assert e.value.code == code, (e.value.code, str(e.value))
    return str(e.value)


def stand(db, job):
    with db.scoped(T1) as conn:  # without the brand in the claim, as the lists ask
        return PG.of_jobs(conn, T1, [job])[job]["key"]


def item(center, admin_engine, aid):
    with admin_engine.connect() as c:
        run = c.execute(text("SELECT split_part(subject_ref, ':', 2) FROM approvals WHERE approval_id=:a"), {"a": aid}).scalar_one()
    return center.get(who("approver"), f"pr-{run}")


def test_public_only_after_a_second_person_and_private_again_at_once(up, store, db, settings, admin_engine):
    aid, job, v = up
    center = ContentCenter(db, settings)

    def listed():
        got = center.published(who("approver"), limit=100)
        return next((x for x in got["items"] if x["job_id"] == job), None), got["not_publications"]["private_uploads"]

    def places():
        with db.scoped(T1, R.B) as conn:
            return RC.public_places(conn, T1, R.B, item(center, admin_engine, aid)["content_id"])

    with admin_engine.connect() as c:
        receipt = c.execute(text("SELECT receipt FROM publication_jobs WHERE job_id=:j"), {"j": job}).scalar()
    assert stand(db, job) == "UPLOADED_PRIVATE" and "records its link" in item(center, admin_engine, aid)["required_action"]
    hidden = listed()[1]
    at = datetime.now(timezone.utc)
    e = store.record(who("publisher"), R.B, REG, job, said(v, at))
    assert e["value"]["url"] == f"https://www.youtube.com/watch?v={v}"
    assert stand(db, job) == "UPLOADED_PRIVATE" and listed() == (None, hidden) and places() == []  # one person alone changes nothing
    store.review(CHECKER(), R.B, e["entry_id"], "APPROVED")
    d, (row, left) = item(center, admin_engine, aid), listed()
    assert stand(db, job) == "MADE_PUBLIC" and (d["status"], d["required_action"]) == ("published", None)
    assert d["publication_progress"]["label"] == "Made public by hand" and d["published_at"][:19] == at.strftime("%Y-%m-%dT%H:%M:%S")
    assert row["published_at"] == d["published_at"] and row["progress"]["key"] == "MADE_PUBLIC" and left == hidden - 1
    assert [(p["job_id"], p["url"]) for p in places()] == [(job, f"https://www.youtube.com/watch?v={v}")]
    with admin_engine.connect() as c:  # the receipt of the upload is as it was
        assert c.execute(text("SELECT receipt FROM publication_jobs WHERE job_id=:j"), {"j": job}).scalar() == receipt
    store.revoke(who("publisher"), R.B, REG, job, "set to private again")
    assert stand(db, job) == "UPLOADED_PRIVATE" and listed() == (None, hidden) and places() == []


def test_the_same_person_cannot_confirm_it_and_a_program_cannot_record_it(up, store, db):
    _, job, v = up
    for p in (who("publisher", human=False), CHECKER(), who("go")):
        refused("FORBIDDEN", store.record, p, R.B, REG, job, said(v))
    e = store.record(who("publisher"), R.B, REG, job, said(v))["entry_id"]
    refused("SELF_REVIEW", store.review, who("publisher", "publisher", "sandbox_approver"), R.B, e, "APPROVED")
    refused("FORBIDDEN", store.review, who("second"), R.B, e, "APPROVED")
    refused("FORBIDDEN", store.review, CHECKER(human=False), R.B, e, "APPROVED")
    assert stand(db, job) == "UPLOADED_PRIVATE"
    store.review(CHECKER(), R.B, e, "REJECTED")
    assert stand(db, job) == "UPLOADED_PRIVATE"


def test_what_cannot_be_so_is_refused(up, store, db):
    _, job, v = up
    now, by = datetime.now(timezone.utc), who("publisher")
    refused("OTHER_VIDEO", store.record, by, R.B, REG, job, said(YR.vid()))
    refused("PUBLIC_TIME", store.record, by, R.B, REG, job, said(v, now - timedelta(days=1)))
    refused("PUBLIC_TIME", store.record, by, R.B, REG, job, said(v, now + timedelta(hours=1)))
    refused("PIECE_NOT_FOUND", store.record, by, R.B, REG, str(uuid.uuid4()), said(v))
    for bad in (said(v, link="https://studio.youtube.com/video/{}/edit"), said(v, link="http://youtu.be/{}"), said(v, link="https://youtu.be.evil.example/{}"),
                {**said(v), "public_at": "2026-12-27T10:00:00"}, {**said(v), "public_at": "yesterday"}, {"url": said(v)["url"]}, {**said(v), "views": 5}):
        refused("VALIDATION_FAILED", store.record, by, R.B, REG, job, bad)
    refused("VALIDATION_FAILED", store.record, by, R.B, REG, "the-video", said(v))
    assert stand(db, job) == "UPLOADED_PRIVATE"


def test_practice_text_posts_and_open_uploads_are_no_video_that_can_be_public(env, yt, store, admin_engine):  # noqa: F811
    practice, _ = Y.rehearsal(env, admin_engine, Y.channel(env, admin_engine, connect=True))
    done = env["s"].engine.execute(who("publisher"), practice["job_id"])
    refused("NOT_UPLOADED", store.record, who("publisher"), R.B, REG, str(practice["job_id"]), said(done["platform_ref"]))
    aid, *_ = Y.made(yt, admin_engine)
    waiting = Y.plan(yt, aid, Y.channel(yt, admin_engine))[1]["job_id"]
    refused("NOT_UPLOADED", store.record, who("publisher"), R.B, REG, str(waiting), said(YR.vid()))


def test_a_video_that_was_removed_meanwhile_is_not_confirmed(up, store, monkeypatch):
    _, job, v = up
    e = store.record(who("publisher"), R.B, REG, job, said(v))["entry_id"]
    monkeypatch.setattr(PG, "called_back", lambda conn, tenant, jobs: {job: "WITHDRAWN"})
    refused("PIECE_WITHDRAWN", store.review, CHECKER(), R.B, e, "APPROVED")


def test_another_client_and_another_brand_see_and_record_nothing(up, store, db, admin_engine):
    _, job, v = up
    e = store.record(who("publisher"), R.B, REG, job, said(v))["entry_id"]
    other = Scope(tenant_id=R.OTHER, brand_id=None, property_id=None)
    refused("PIECE_NOT_FOUND", store.record, who("publisher", scope=other), R.B, REG, job, said(v))
    refused("NOT_FOUND", store.review, CHECKER(scope=other), R.B, e, "APPROVED")
    store.review(CHECKER(), R.B, e, "APPROVED")
    with db.scoped(R.OTHER) as conn:
        assert MP.confirmed(conn, R.OTHER, [(R.B, job)]) == {}
    with db.scoped(T1) as conn:
        assert MP.confirmed(conn, T1, [("another-brand", job)]) == {} and set(MP.confirmed(conn, T1, [(R.B, job)])) == {job}
        assert (conn.execute(text("SELECT coalesce(current_setting('app.brand_id', true), '')")).scalar() or "") == ""


def test_the_first_days_begin_when_the_public_could_see_it(channel, store, admin_engine):  # noqa: F811
    up_at, public = (datetime.now(timezone.utc) - timedelta(days=x) for x in (20, 10))
    job = channel["add"](20, synthetic=False, receipt={"synthetic": False, "observed_at": up_at.isoformat(), "privacy_status": "private"})
    before = PP.by_job(channel["of"].view(who("publisher"), channel["account"], 7))[job]
    assert before["state"] == "private"
    e = store.record(who("publisher"), R.B, REG, job, said(before["video_id"], public))
    store.review(CHECKER(), R.B, e["entry_id"], "APPROVED")
    x = PP.by_job(channel["of"].view(who("publisher"), channel["account"], 7))[job]
    assert (x["state"], x["period_start"]) == ("not_fetched", public.date().isoformat()) and PF.STATES["private"] == before["state_text"]
