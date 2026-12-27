"""Mission 45 (UI 11): selections of the Client Studio (throwaway database). The part that reads a file is held and not installed: nothing
is imported and the page says so. What is stored is a draft that a second person decides about, and that switches nothing on."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text

from brain_nexus.core.studio_receipts import NOT_HERE
from brain_nexus.tests import m45_content_support as S
from brain_nexus.tests.conftest import T1

PATH = "client-studio/selections"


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


def stored(admin_engine, by: str = "somebody-else") -> str:
    """A made-up draft, as an earlier import left it."""
    rid = str(uuid.uuid4())
    with admin_engine.begin() as a:
        a.execute(text("INSERT INTO studio_receipts (tenant_id, receipt_id, reference, receipt_sha256, receipt, draft, issued_at, imported_by) VALUES"
                       " (:t, :i, 'Made-up selection', repeat('a', 64), '{}', CAST(:d AS jsonb), now(), :by)"),
                  {"t": T1, "i": rid, "by": by,
                   "d": '{"wishes": [], "properties": 1, "channels": 1, "monthly_inr": 1, "first_month_inr": 1, "pricing_version": "made-up",'
                        ' "live": false, "paid": false, "publish": false, "budget_inr": 0}'})
    return rid


def test_nothing_is_imported_while_the_check_is_not_installed(c, admin_engine):
    v = S.call(c, "boss", PATH)
    assert (v["ready"], v["can_import"], v["why_not"], v["items"]) == (False, False, NOT_HERE, [])
    S.call(c, "boss", PATH, {"text": "{}"}, code=409, error="PRICE_LIST_MISSING")
    for who in ("maker", "viewer", "bot", "padmin"):  # one brand only, read only, no person, platform
        S.call(c, who, PATH, {"text": "{}"}, code=403)
    with admin_engine.connect() as a:
        assert a.execute(text("SELECT count(*) FROM studio_receipts")).scalar() == 0


def test_a_second_person_decides_once_and_nothing_starts(c, db, admin_engine):
    counts = "SELECT (SELECT count(*) FROM brands), (SELECT count(*) FROM social_accounts), (SELECT count(*) FROM publication_jobs)"
    with db.scoped(T1) as conn:
        before = conn.execute(text(counts)).one()
    rid = stored(admin_engine)
    (x,) = S.call(c, "boss", PATH)["items"]
    assert x["state"] == "draft" and x["review_blocked"] is None
    (x,) = S.call(c, "boss", f"{PATH}/{rid}/decision", {"accept": True, "note": "fits the plan"})["items"]
    assert x["state"] == "accepted" and x["review_note"] == "fits the plan"
    S.call(c, "boss", f"{PATH}/{rid}/decision", {"accept": False, "note": "changed my mind"}, code=409, error="ALREADY_DECIDED")
    with db.scoped(T1) as conn:
        assert conn.execute(text(counts)).one() == before


def test_who_may_not_see_or_decide(c, admin_engine):
    stored(admin_engine)
    assert S.call(c, "padmin", PATH, tenant_id=T1)["items"][0]["review_blocked"]
    S.call(c, "stranger", PATH, code=403)
    with admin_engine.connect() as a:
        me = a.execute(text("SELECT imported_by FROM studio_receipts")).scalar_one()
    assert me == "somebody-else"


def test_the_person_who_brought_it_does_not_decide(c, admin_engine):
    rid = stored(admin_engine)
    S.call(c, "boss", f"{PATH}/{rid}/decision", {"accept": True, "note": "first look"})
    with admin_engine.connect() as a:
        boss = a.execute(text("SELECT reviewed_by FROM studio_receipts WHERE receipt_id = :i"), {"i": rid}).scalar_one()
    own = stored(admin_engine, by=boss)
    S.call(c, "boss", f"{PATH}/{own}/decision", {"accept": True, "note": "my own word"}, code=409, error="SECOND_PERSON")
