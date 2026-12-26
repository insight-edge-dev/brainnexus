"""Mission 45: a person can say that a running send does not come back, and "it was not published" needs a second person.

Saying so stops the running send before it makes the video exist, or its late answer is only written down. Nothing is sent again until
somebody else than the person who started the send confirms that the channel has nothing; an answer that names a published item, or a
send that is still running, stands against it. Everything runs against the stand-in for Google.
"""

from __future__ import annotations

import pytest
from sqlalchemy import text

from brain_nexus.core.contracts import Decision, Scope
from brain_nexus.publishing.engine.contracts import DeliveryResult
from brain_nexus.publishing.gate import PublishOutcome
from brain_nexus.tests import test_m44_youtube_from_approved as Y
from brain_nexus.tests.test_m44_manual_release import clean, refused, who  # noqa: F401 (fixture clean)
from brain_nexus.tests.test_m44_manual_release import env as release_env  # noqa: F401 (fixture)
from brain_nexus.tests.test_m44_youtube_from_approved import env, quick  # noqa: F401 (fixtures)

NO = {"published": False, "platform_ref": None, "reason": "looked at the channel: nothing there"}


def planned(env, admin_engine) -> str:  # noqa: F811
    return Y.rehearsal(env, admin_engine, Y.channel(env, admin_engine, connect=True))[0]["job_id"]


def events(admin_engine, job: str) -> list[str]:
    with admin_engine.connect() as c:
        return list(c.execute(text("SELECT event FROM publication_job_events WHERE job_id=:j ORDER BY seq"), {"j": job}).scalars())


def stopped(env, admin_engine, monkeypatch) -> str:  # noqa: F811
    """`publisher` starts the send, `second` sees it hang and says that its result is unknown."""
    engine, mock, job, seen = env["s"].engine, env["mock"], planned(env, admin_engine), []
    videos, real = mock.inserted, mock.request

    def hang(method, url, **kw):  # the upload is announced, no part of the file has been sent
        out = real(method, url, **kw)
        if method == "POST" and "upload" in url and not seen:
            seen.append(engine.mark_unknown(who("second"), job, "the upload has not moved for an hour"))
            refused(engine.resolve, "DELIVERY_IN_PROGRESS", who("second"), job, **NO)  # the first worker still sends
        return out

    with monkeypatch.context() as m:
        m.setattr(mock, "request", hang)
        after = engine.execute(who("publisher"), job)
    assert seen[0]["state"] == after["state"] == "RECONCILE_REQUIRED" and seen[0]["last_code"] == "MARKED_UNKNOWN"
    assert mock.inserted == videos  # the running send stopped by itself before the video existed
    return job


def test_an_unknown_result_is_never_sent_again_until_another_person_looked(env, admin_engine, monkeypatch):  # noqa: F811
    engine, mock = env["s"].engine, env["mock"]
    job = stopped(env, admin_engine, monkeypatch)
    videos = mock.inserted
    refused(engine.execute, "RECONCILIATION_REQUIRED", who("second"), job)
    refused(engine.resolve, "SAME_PERSON", who("publisher"), job, **NO)
    assert engine.get(who("publisher"), job)["state"] == "RECONCILE_REQUIRED"
    assert engine.resolve(who("second"), job, **NO)["state"] == "FAILED_RETRYABLE"
    assert engine.execute(who("second"), job)["state"] == "PUBLISHED" and mock.inserted == videos + 1
    got = events(admin_engine, job)
    assert got.index("marked_unknown") < got.index("late_result") < got.index("resolved_not_published") < got.index("published")


def test_a_late_answer_that_names_a_video_stands_against_not_published(env, admin_engine, monkeypatch):  # noqa: F811
    engine = env["s"].engine
    job = stopped(env, admin_engine, monkeypatch)
    with admin_engine.connect() as c:
        row = dict(c.execute(text("SELECT * FROM publication_jobs WHERE job_id=:j"), {"j": job}).mappings().one())
    engine._settle(who("publisher"), row, env["s"].youtube_adapter, engine._ctx(row, "worker", row["attempts"]),
                   PublishOutcome(Decision.ALLOW, "SANDBOX_DELIVERED"),
                   DeliveryResult(outcome="SUCCEEDED", code="OK", platform_ref="latevideo01", receipt={"video_id": "latevideo01"}))
    refused(engine.resolve, "LATE_RESULT_SAYS_SENT", who("second"), job, **NO)
    assert engine.get(who("second"), job)["state"] == "RECONCILE_REQUIRED"


def test_only_a_running_send_can_be_called_unknown_and_only_by_a_publisher_of_the_client(env, admin_engine):  # noqa: F811
    engine, job = env["s"].engine, planned(env, admin_engine)
    refused(engine.mark_unknown, "NOT_SENDING", who("publisher"), job, "nothing is running")
    refused(engine.mark_unknown, "HUMAN_PUBLISHER_REQUIRED", who("approver"), job, "not my role")
    refused(engine.mark_unknown, "HUMAN_PUBLISHER_REQUIRED", who("publisher", human=False), job, "a service")
    refused(engine.mark_unknown, "NOT_FOUND", who("publisher", scope=Scope(tenant_id=Y.R.OTHER, brand_id=None, property_id=None)), job, "another client")
    assert engine.execute(who("publisher"), job)["state"] == "PUBLISHED"
    refused(engine.mark_unknown, "NOT_SENDING", who("second"), job, "it has its receipt")
