"""Mission 45: what a correction (``core.corrections``) changes in the words about a publication, everywhere they are shown.

"Published" stays true while a mistake may still be visible, and only a person who saw the platform makes it "corrected" or
"withdrawn". Everything exists only in the throwaway database; "published" is a row a test wrote.
"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from sqlalchemy import text

from brain_nexus.core.content_items import Facts, derive
from brain_nexus.publishing import progress as PG
from brain_nexus.tests import m45_content_support as S
from brain_nexus.tests.conftest import T1, T2

NATIVE = {"receipt": {"release_id": "r", "asset_sha256": "0" * 64}}


@pytest.fixture(scope="module")
def c(db, settings, tmp_path_factory, admin_engine):
    S.wipe(admin_engine)
    with S.app(db, settings, tmp_path_factory) as client:
        yield client
    S.wipe(admin_engine)


@pytest.fixture(autouse=True)
def clean(admin_engine):
    yield
    S.wipe(admin_engine)
    with admin_engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        x.execute(text("DELETE FROM brain_executions WHERE idempotency_key LIKE 'm45c-%'"))


def key(db, job, tenant=T1, brand=None):
    with db.scoped(tenant, brand) as conn:
        return PG.of_jobs(conn, tenant, [job]).get(job, {}).get("key")


def mistake(c, piece, remedy):
    return S.call(c, "maker", f"content/items/{piece['id']}/corrections", {
        "kind": "wrong_fact", "remedy": remedy, "what_is_wrong": "The share is wrong.", "what_is_right": "It is two percent." if remedy == "correct" else None})


def seen(c, v):
    (place,) = [i for i in v["items"] if i["kind"] == "published"]
    return S.call(c, "maker", f"content/corrections/{v['correction_id']}/items/{place['item_id']}",
                  {"note": "I looked at the channel.", "observed_at": datetime.now(timezone.utc).isoformat(), "evidence": "screenshot-1.png"})


@pytest.mark.parametrize(("remedy", "after", "status"), [("correct", "CORRECTED", "published"), ("withdraw", "WITHDRAWN", "cancelled")])
def test_the_words_follow_what_a_person_saw_on_the_platform(c, db, admin_engine, remedy, after, status):
    p, other = S.finished(admin_engine, "Spread explained", pipeline="longform"), S.finished(admin_engine, "Lots explained", pipeline="longform")
    for x in (p, other):
        S.approve(c, "approver", x)
    job, untouched = S.job(admin_engine, p, **NATIVE), S.job(admin_engine, other, ref="dQw4w9WgXcR", **NATIVE)
    assert key(db, job) == "PUBLISHED"
    v = mistake(c, p, remedy)
    # a mistake alone withdraws nothing: the piece may still be visible
    assert key(db, job) == key(db, job, brand=S.A) == "CORRECTING" and key(db, untouched) == "PUBLISHED"
    item = S.call(c, "maker", f"content/items/{p['id']}")
    assert item["status"] == "published" and "still be visible" in item["status_reason"] and item["publication_progress"]["key"] == "CORRECTING"
    seen(c, v)
    assert key(db, job) == after and key(db, untouched) == "PUBLISHED"
    item = S.call(c, "maker", f"content/items/{p['id']}")
    assert item["status"] == status and item["publication_progress"]["key"] == after
    (row,) = [x for x in S.call(c, "maker", "content/published")["items"] if x["job_id"] == job]
    assert row["progress"]["key"] == after
    assert key(db, job, T2) is None and key(db, job, T2, S.OTHER) is None  # another client reads neither the job nor its correction


def test_a_piece_that_waited_is_approved_again_and_then_planned_again(c, db, admin_engine):
    bad, waits = S.finished(admin_engine, "Rollover explained"), S.finished(admin_engine, "First piece", script=S.words("First piece", sources=("f1", "f2")))
    for x in (bad, waits):
        S.approve(c, "approver", x)
    job = S.job(admin_engine, waits, state="PENDING")
    v = mistake(c, bad, "withdraw")
    assert key(db, job) == "APPROVE_AGAIN"
    S.call(c, "approver", f"content/corrections/{v['correction_id']}/close", {"note": "Checked it all."})
    assert key(db, job) == "APPROVE_AGAIN"  # the end of a correction frees nothing
    S.approve(c, "approver", waits, confirmed_checks=["delivery"])
    assert key(db, job) == "PLAN_AGAIN"


def test_the_state_of_a_piece_with_a_correction():
    base = {"has_run": True, "run_status": "AWAITING_EVIDENCE", "exec_status": "PREPARED", "approval": "PENDING", "publications": (("PUBLISHED", False, True),)}
    status, why, action = derive(Facts(**base, progress="CORRECTING"))
    assert (status, why) == ("published", PG.WORDS["CORRECTING"][1]) and "platform" in action
    assert derive(Facts(**base, progress="CORRECTED"))[::2] == ("published", None)
    assert derive(Facts(**base, progress="WITHDRAWN"))[::2] == ("cancelled", None)
