"""Mission 45, addendum part 3: the overview of what is known about one brand and the page of all feedback: every figure from the store of the
page behind it, nothing of another client or brand, and no figure where nothing was recorded. Two invented clients (throwaway DB)."""

from __future__ import annotations

import pytest
from sqlalchemy import text

from brain_nexus.memory.feed_work import FeedWorker
from brain_nexus.scenarios import inprocess
from brain_nexus.tests import m41ld_support as S

W = S.world("m45center")
A, B = W.clients
ONE, TWO, OTHER = f"{A}-one", f"{A}-two", f"{B}-one"
URL, C = "/sandbox/v1/training-center", "/sandbox/v1/clients"


def _ok(r, code=200):
    assert r.status_code == code, r.text
    return r.json()


def _err(r, status, code):
    assert (r.status_code, r.json().get("error_code")) == (status, code), r.text


@pytest.fixture(scope="module")
def c(db, settings):
    from brain_nexus.tests.conftest import TOKEN_TABLE

    with pytest.MonkeyPatch.context() as mp, inprocess.build_client(settings, db, {**TOKEN_TABLE, **W.table}) as client:
        mp.setenv("BN_TEMPORAL_DISPATCH", "queue")
        S.onboard(client, W)
        yield client


def _get(c, who, path="", **q):
    return c.get(URL + path, headers=W.h(who), params={"brand_id": ONE, **q})


def _feed(c, db, settings, tenant, brand, words, title):
    e = _ok(c.post(f"{C}/{tenant}/library", headers=W.h(f"{tenant}:admin1"), json={"ai_use": "allowed", "text": words, "title": title, "brand_id": brand}), 202)
    FeedWorker(db, settings, isolation="inline").run_once(20)
    return e["entry"]["entry_id"]


def test_before_anything_is_fed_nothing_is_claimed(c):
    d = _ok(_get(c, f"{ONE}:editor"))
    assert d["documents"]["in_use"] == 0 and d["documents"]["changed_at"] is None and d["last_pieces"] == []
    assert d["sources"]["last_read_at"] is None and d["work"]["last_finished_at"] is None and d["questions_30_days"] == {"n": 0, "last_at": None}
    assert d["feedback"] == {"total": 0, "open": 0, "more": False} and d["learning"] == {"waiting": 0, "applied": 0} and d["known"]["client"] == 0


def test_the_figures_follow_what_people_do_and_equal_the_library(c, db, settings):
    e = _feed(c, db, settings, A, ONE, "Our sourdough MOHNKRONE rests eighteen hours.", "Rest")
    refused = _feed(c, db, settings, A, ONE, "We open at noon on Mondays, said a note without a date.", "Hours")
    _feed(c, db, settings, A, TWO, "Only for the second brand.", "Second")
    _feed(c, db, settings, B, OTHER, "DINKELSTERN rests twenty hours.", "Other")
    before = _ok(_get(c, f"{ONE}:editor"))
    assert before["documents"]["to_approve"] == 2 and before["work"]["running"] == 0 and before["work"]["last_finished_at"]
    _ok(c.post(f"{C}/{A}/library/{e}/versions/1/review", headers=W.h(f"{A}:admin2"), json={"decision": "approve", "note": "checked with the baker"}))
    _ok(c.post(f"{C}/{A}/library/{refused}/versions/1/review", headers=W.h(f"{A}:admin2"), json={"decision": "reject", "note": "no date on it"}))
    _ok(c.post("/sandbox/v1/knowledge-playground/tries", headers=W.h(f"{ONE}:editor"), json={"brand_id": ONE, "question": "How long does it rest"}))
    d = _ok(_get(c, f"{ONE}:editor"))
    for state in ("to_approve", "archived"):  # a refused entry is put away
        listed = _ok(c.get(f"{C}/{A}/library", headers=W.h(f"{ONE}:editor"), params={"state": state}))
        assert d["documents"][state] == listed["total"] == (1 if state == "archived" else 0), state
    assert d["questions_30_days"]["n"] == 1
    rows = {x["ref"]: x for x in _ok(_get(c, f"{ONE}:editor", "/feedback"))["items"]}
    assert set(rows) == {e, refused} and rows[e]["said"] == "checked with the baker" and rows[e]["led_to"]["state"] == "waiting"  # no piece yet
    assert rows[refused]["kind"] == "refused" and rows[refused]["led_to"]["state"] == "closed" and d["feedback"]["total"] == 2
    only = _ok(_get(c, f"{ONE}:editor", "/feedback", about="knowledge", state="closed"))
    assert [x["ref"] for x in only["items"]] == [refused] and only["matching"] == 1 and only["total"] == 2
    assert _ok(_get(c, f"{ONE}:editor", "/feedback", about="reference"))["items"] == []
    _ok(c.post(f"{C}/{A}/library/{e}/archive", headers=W.h(f"{A}:admin1"), json={"reason": "the recipe changed"}))
    assert _ok(_get(c, f"{ONE}:editor"))["documents"]["archived"] == 2
    assert {x["ref"]: x for x in _ok(_get(c, f"{ONE}:editor", "/feedback"))["items"]}[e]["led_to"]["state"] == "closed"


def test_nothing_of_another_client_or_brand(c):
    for path in ("", "/feedback"):
        _err(_get(c, f"{TWO}:editor", path), 403, "SCOPE_DENIED")
        _err(_get(c, f"{B}:admin1", path), 404, "NOT_FOUND")
        _err(_get(c, f"{B}:admin1", path, tenant_id=A), 403, "SCOPE_DENIED")
        _err(_get(c, f"{A}:admin1", path, brand_id=OTHER), 404, "NOT_FOUND")
    assert _ok(_get(c, f"{TWO}:editor", brand_id=TWO))["documents"]["archived"] == 0  # fed for the first brand alone
    assert _ok(_get(c, f"{B}:admin1", "/feedback", brand_id=OTHER))["total"] == 0


def test_a_platform_administrator_reads_one_client_and_that_is_recorded(c, db):
    count = "SELECT count(*) FROM audit_log WHERE event->'envelope'->>'event_type'='client.knowledge.asked'"
    with db.scoped(A) as conn:
        before = conn.execute(text(count)).scalar()
    d = _ok(_get(c, "padmin1", tenant_id=A))
    assert d["tenant_id"] == A and d["documents"]["archived"] == 2 and _ok(_get(c, "padmin1", "/feedback", tenant_id=A))["total"] == 2
    _err(_get(c, "padmin1", tenant_id=B), 404, "NOT_FOUND")
    with db.scoped(A) as conn:
        assert conn.execute(text(count)).scalar() == before + 2


def test_a_read_only_account_sees_its_brand_and_not_how_the_team_works(c):
    d = _ok(_get(c, f"{ONE}:viewer"))
    assert d["team"] is False and d["documents"]["archived"] == 2
    assert d["known"] is None and d["learning"] is None and d["memory_waiting"] is None and d["instruction_drafts"] is None
    f = _ok(_get(c, f"{ONE}:viewer", "/feedback"))
    assert f["items"] == [] and "instruction" not in f["counts"] and "checked with the baker" not in str(f)  # words of the team stay with the team
