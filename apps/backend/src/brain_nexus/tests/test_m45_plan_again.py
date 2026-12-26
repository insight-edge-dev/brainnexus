"""Mission 45: a piece whose first job ended, or that was approved again, can be planned again and then really be released.

The job carries the version that people approved (a release asks for exactly that one). A count of earlier jobs never stands in
for it, and a job for another version says so instead of "waiting for release".
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text

from brain_nexus.publishing import progress as PG
from brain_nexus.tests import test_m39_wa_api as WA
from brain_nexus.tests import test_m44_from_approved as F
from brain_nexus.tests import test_m44_manual_release as R
from brain_nexus.tests import test_m44_youtube_from_approved as Y
from brain_nexus.tests import test_m45_youtube_release as YR
from brain_nexus.tests.conftest import T1
from brain_nexus.tests.test_m44_manual_release import clean, http, who  # noqa: F401 (fixtures)
from brain_nexus.tests.test_m44_manual_release import env as release_env  # noqa: F401 (fixture)
from brain_nexus.tests.test_m44_youtube_from_approved import env, quick  # noqa: F401 (fixtures)
from brain_nexus.tests.test_m45_youtube_release import yt  # noqa: F401 (fixture)


@pytest.fixture(params=["whatsapp", "youtube"])
def way(request, yt, admin_engine):  # noqa: F811
    """A finished approved piece of one platform and how it is planned on its channel."""
    if request.param == "youtube":
        aid, account, plan, url = Y.made(yt, admin_engine)[0], Y.channel(yt, admin_engine), Y.plan, YR.CHANNEL
    else:
        aid, account, *_ = F.piece(yt, admin_engine)
        plan, url = F.plan, R.CHANNEL
    engine = yt["s"].engine
    return {"aid": aid, "engine": engine, "rel": yt["rel"], "url": url, "admin": admin_engine,
            "plan": lambda key=None: plan(yt, aid, account, key=key),
            "ask": lambda job: yt["rel"].request(who("publisher"), job, channel_url=url, reason="the first post"),
            "state": lambda job: engine.get(who("publisher"), job)["state"]}


def approval(way, decision: str, version: int) -> None:
    """What the approval says now; the signature under an accepted version is a new one."""
    with way["admin"].begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("UPDATE approvals SET decision=:d, content_version=:v, approver_kind=:k WHERE approval_id=:a"),
                  {"d": decision, "v": version, "k": PG.HUMAN if decision == "GO" else None, "a": way["aid"]})
        if decision == "GO":
            c.execute(text(
                "INSERT INTO approval_signoffs SELECT (jsonb_populate_record(s, jsonb_build_object('signoff_id', gen_random_uuid(),"
                " 'content_version', CAST(:v AS int)))).* FROM approval_signoffs s WHERE approval_id=:a AND content_version=1"),
                {"a": way["aid"], "v": version})


def stands(way, db, job) -> str:
    with db.scoped(T1) as c:
        return PG.of_jobs(c, T1, [job])[job]["key"]


def test_after_a_cancelled_job_the_piece_is_planned_again_and_released(way, db):
    first = way["plan"]()[1]["job_id"]
    way["engine"].cancel(who("publisher"), first, "another week")
    key = f"k-{uuid.uuid4()}"
    made, second = way["plan"](key)
    assert made and second["job_id"] != first and second["content_version"] == 1  # the approved version, not a count
    assert way["plan"](key) == (False, second)  # the same request again is the same job
    assert stands(way, db, second["job_id"]) == "WAITING_FOR_RELEASE"
    assert way["ask"](second["job_id"])["state"] == "REQUESTED"
    assert Y.code_of(way["plan"]) == "DUPLICATE_PUBLICATION"


def test_a_piece_that_was_approved_again_is_planned_again(way, db):
    old = way["plan"]()[1]["job_id"]
    approval(way, "PENDING", 2)
    assert stands(way, db, old) == "APPROVE_AGAIN"
    assert Y.code_of(way["plan"]) == "APPROVAL_NOT_GO"
    R.refused(way["ask"], "CONTENT_VERSION_MISMATCH", old)
    approval(way, "GO", 2)
    assert stands(way, db, old) == "PLAN_AGAIN"
    R.refused(way["ask"], "CONTENT_VERSION_MISMATCH", old)  # a new approval never revives the old job
    made, new = way["plan"]()
    assert made and new["content_version"] == 2 and new["job_id"] != old
    assert way["state"](old) == "CANCELLED" and stands(way, db, new["job_id"]) == "WAITING_FOR_RELEASE"
    assert way["ask"](new["job_id"])["state"] == "REQUESTED"
    assert Y.code_of(way["plan"]) == "DUPLICATE_PUBLICATION" and way["state"](new["job_id"]) != "CANCELLED"


@pytest.mark.parametrize("state", ["DELIVERING", "RECONCILE_REQUIRED", "PUBLISHED"])
def test_what_may_be_out_is_never_planned_again_not_even_after_a_new_approval(way, state):
    job = way["plan"]()[1]["job_id"]
    with way["admin"].begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("UPDATE publication_jobs SET state=:s, platform_ref=:p, receipt=CAST(:r AS jsonb) WHERE job_id=:j"),
                  {"s": state, "j": job, **({"p": "ref-1", "r": "{}"} if state == "PUBLISHED" else {"p": None, "r": None})})
    approval(way, "GO", 2)
    assert Y.code_of(way["plan"]) == "DUPLICATE_PUBLICATION" and way["state"](job) == state


def test_a_job_leads_to_its_piece_and_only_inside_its_client(way, http, admin_engine):  # noqa: F811
    job = way["plan"]()[1]["job_id"]
    with admin_engine.connect() as c:
        run = c.execute(text("SELECT execution_id FROM brain_executions WHERE result->'state'->>'approval_id' = :a"), {"a": way["aid"]}).scalar()
    url = f"/sandbox/v1/publishing/jobs/{job}"
    one, many = http.get(url, headers=WA.H_PUB).json(), http.get("/sandbox/v1/publishing/jobs", headers=WA.H_PUB).json()["items"]
    assert one["content_id"] == f"pr-{run}" == next(j for j in many if j["job_id"] == job)["content_id"]
    assert http.get(url, headers=WA.H_T2).status_code == 404


def test_the_words_of_a_job_follow_its_approval():
    def of(kind, decision, approved=1, state="HELD", planned=1):
        return PG.of({"state": state, "synthetic": True, "content_version": planned, "decision": decision, "approved_version": approved}, kind)["key"]

    assert of(PG.HUMAN, "GO") == "WAITING_FOR_RELEASE"
    assert of(PG.HUMAN, "GO", 2) == "PLAN_AGAIN" and of(None, "PENDING", 2) == "APPROVE_AGAIN" and of(PG.HUMAN, "REVOKED") == "APPROVE_AGAIN"
    assert of(PG.HUMAN, "GO", 2, state="RECONCILE_REQUIRED") == "UNKNOWN"  # it may be out: a new approval changes nothing about that
    assert of("HUMAN_REHEARSAL", "GO", 2) == of(None, "PENDING") == of(None, None) == "TEST_ONLY"
