"""Mission 45: where a publication job stands, in words a client understands. A plan is never called a publication."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from brain_nexus.core.content_items import NEXT_STEP, STATUS_LABELS, Facts, derive
from brain_nexus.publishing import progress as PG

NOW = datetime(2030, 1, 1, tzinfo=timezone.utc)
SOON, PAST = NOW + timedelta(days=1), NOW - timedelta(days=1)


def job(state="PENDING", **kw):
    return {"state": state, "synthetic": True, "platform_ref": None, "receipt": None, "not_before": None, **kw}


def rel(state, outcome=None, expires_at=SOON):
    return {"state": state, "outcome": outcome, "expires_at": expires_at}


REAL = {"synthetic": False, "platform_ref": "dQw4w9WgXcQ", "receipt": {"placed_by": "a person"}}


@pytest.mark.parametrize(("j", "kind", "r", "key"), [
    (job(not_before=SOON), PG.HUMAN, None, "PLANNED"),
    (job(not_before=PAST), PG.HUMAN, None, "WAITING_FOR_RELEASE"),
    (job("HELD"), PG.HUMAN, None, "WAITING_FOR_RELEASE"),
    (job("HELD", not_before=SOON), PG.HUMAN, rel("REQUESTED"), "WAITING_FOR_RELEASE"),
    (job("HELD"), PG.HUMAN, rel("GO"), "RELEASED"),
    (job("HELD"), PG.HUMAN, rel("GO", expires_at=PAST), "WAITING_FOR_RELEASE"),
    (job("HELD"), PG.HUMAN, rel("REVOKED"), "WAITING_FOR_RELEASE"),
    (job("RECONCILE_REQUIRED", synthetic=False), PG.HUMAN, rel("PLACED", expires_at=PAST), "RELEASED"),
    (job("RECONCILE_REQUIRED", synthetic=False), PG.HUMAN, None, "UNKNOWN"),
    (job("PUBLISHED", **REAL), PG.HUMAN, rel("CLOSED", "PUBLISHED"), "PUBLISHED_BY_HAND"),
    (job("PUBLISHED", **{**REAL, "receipt": {"privacy_status": "private"}}), PG.HUMAN, rel("CLOSED", "PUBLISHED"), "UPLOADED_PRIVATE"),
    (job("PUBLISHED", **REAL), PG.HUMAN, None, "PUBLISHED"),
    (job("PUBLISHED", synthetic=False), PG.HUMAN, None, "UNKNOWN"),  # no receipt: nobody can say that it is out
    (job("PUBLISHED", platform_ref="mock-1", receipt={"synthetic": True}), PG.HUMAN, None, "TEST_ONLY"),
    (job("FAILED_TERMINAL"), PG.HUMAN, rel("CLOSED", "NOT_PLACED"), "NOT_POSTED"),
    (job("FAILED_TERMINAL"), PG.HUMAN, None, "FAILED"), (job("DENIED"), None, None, "FAILED"),
    (job("CANCELLED"), PG.HUMAN, rel("REVOKED"), "CANCELLED"),
    (job(not_before=SOON), "HUMAN_REHEARSAL", None, "TEST_ONLY"), (job("HELD"), None, None, "TEST_ONLY"),
])
def test_every_stand_has_its_own_words(j, kind, r, key):
    got = PG.of(j, kind, r, NOW)
    assert got["key"] == key and got["label"] == PG.WORDS[key][0]


def test_only_what_is_out_is_called_published():
    said = {k: label for k, (label, _) in PG.WORDS.items() if label.lower().startswith("published")}
    assert set(said) == {"PUBLISHED", "PUBLISHED_BY_HAND", "CORRECTING", "CORRECTED"}  # these two may still be visible
    assert len({label for label, _ in PG.WORDS.values()}) == len(PG.WORDS)  # no two stands read the same
    assert set(PG.FIRST) == set(PG.WORDS)


GO = {"has_run": True, "run_status": "AWAITING_EVIDENCE", "exec_status": "PREPARED", "approval": "GO"}


@pytest.mark.parametrize("key", sorted(NEXT_STEP))
def test_a_planned_piece_is_scheduled_and_never_published(key):
    status, reason, action = derive(Facts(**GO, progress=key, publications=(("PENDING", True, False),)))
    assert status == "scheduled" and STATUS_LABELS[status] == "Scheduled" and action == NEXT_STEP[key]
    assert "published" in reason and ("not" in reason.lower())  # says that nothing is published


def test_a_private_video_is_not_published_yet():
    status, reason, action = derive(Facts(**GO, progress="UPLOADED_PRIVATE", publications=(("PUBLISHED", False, False),)))
    assert status == "publishing" and "cannot see it" in reason and "public" in action


def test_a_private_video_that_two_people_say_is_public_is_published():
    real = job("PUBLISHED", **{**REAL, "receipt": {"privacy_status": "private"}})
    assert PG.of(real, PG.HUMAN, rel("CLOSED", "PUBLISHED"), NOW, None, True)["key"] == "MADE_PUBLIC"
    assert PG.of(real, PG.HUMAN, rel("CLOSED", "PUBLISHED"), NOW, "WITHDRAWN", True)["key"] == "WITHDRAWN"  # what was seen gone stays gone
    assert PG.of({**real, "synthetic": True}, PG.HUMAN, None, NOW, None, True)["key"] == "TEST_ONLY"
    status, reason, action = derive(Facts(**GO, progress="MADE_PUBLIC", publications=(("PUBLISHED", False, True),)))
    assert status == "published" and "Another person confirmed" in reason and action is None


def test_a_failed_post_leaves_the_approval_and_says_so():
    status, reason, _ = derive(Facts(**GO, progress="FAILED", publications=(("FAILED_TERMINAL", True, False),)))
    assert status == "approved" and "not published" in reason


def test_a_piece_with_several_jobs_shows_the_one_nearest_to_the_public():
    a, b = PG.of(job("CANCELLED"), PG.HUMAN, None, NOW), PG.of(job(not_before=SOON), PG.HUMAN, None, NOW)
    assert PG.leading([a, b]) == b and PG.leading([]) is None
