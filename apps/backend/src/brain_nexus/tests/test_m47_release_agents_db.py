"""Mission 47 (PROPOSED ADR-0080 with ADR-0082): a release is offered to a server, three agents of that server read its changes, and the release center judges what
they said. Throwaway database and authority, invented release and people, stand-in model. The amendment is accepted by nobody; where a test needs it, it says so itself."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from sqlalchemy import text

from brain_nexus.core import amendments as AM
from brain_nexus.core import release_ai_reviews as R
from brain_nexus.core import release_reviews as RV
from brain_nexus.core.clients import operator_tenant
from brain_nexus.tests.m47_release import BASE, package, proof
from brain_nexus.tests.test_m47_release_center_db import APP, ROUTINE, s  # noqa: F401 - fixture

FILES = [{"path": APP + "core/priorities.py", "status": "M", "patch": "@@ -1 +1 @@\n-WORDS = 'ten'\n+WORDS = 'twenty'\n"}]
REVIEWS = [f"review_{k}" for k in RV.ROLES]


@pytest.fixture
def x(s, db, settings, admin_engine, monkeypatch):  # noqa: F811
    raw = package("a" * 40)

    def offer(files=FILES):
        return s.center.offer(package=raw, bundle=proof(raw), base=BASE, changed=ROUTINE, sources={}, makers=["maker@bn.test"], files=files)["candidate_id"]

    def changes() -> list[str]:
        with admin_engine.connect() as c:
            return [str(i) for i in c.execute(text("SELECT change_id FROM ai_release_changes WHERE commit_sha = :c"), {"c": "a" * 40}).scalars()]

    def stand_in() -> dict[str, str]:
        with monkeypatch.context() as m:
            m.setenv("BN_ENV", "test")  # a stand-in answers only where nothing is real
            return R.ReleaseReviews(db, settings).look(changes()[0])

    monkeypatch.setattr(AM, "accepted", lambda _conn, part: True if part in (AM.RELEASE_REVIEW, AM.RELEASE_APPROVAL) else None)
    yield SimpleNamespace(s=s, offer=offer, changes=changes, stand_in=stand_in, look=lambda: R.ReleaseReviews(db, settings).look(changes()[0]),
                          states=lambda: {s.conditions()[k] for k in REVIEWS})
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        for t in ("ai_release_reviews", "ai_release_changes"):
            c.execute(text(f"DELETE FROM {t}"))


def test_a_stand_in_never_lets_a_release_in_and_three_real_answers_do(x, db, admin_engine):
    x.offer()
    assert x.offer() and len(x.changes()) == 1  # brought twice, read once
    x.s.grant()
    assert x.states() == {"missing"} and x.s.next()["run"] is None
    assert x.stand_in() == {"reviewer": "pass", "verifier": "pass", "security": "pass"}
    with db.scoped(operator_tenant()) as conn:
        sha = conn.execute(text("SELECT package_sha256 FROM ai_release_changes")).scalar_one()
        assert [(r.role, r.simulated) for r in RV.reviews(conn, "a" * 40, sha)] == [(k, True) for k in RV.ROLES]
    assert x.states() == {"missing"} and x.s.next()["run"] is None  # it said yes three times, and it is no look
    with admin_engine.begin() as c:  # as if a real model had answered; no program of this product can write this
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("UPDATE ai_release_reviews SET synthetic = false, provider_id = 'invented', request_refs = '[\"r1\"]'::jsonb"))
    assert x.states() == {"ok"} and x.s.conditions()["review_agree"] == "ok"
    assert x.s.next()["run"]["commit"] == "a" * 40


def test_on_a_server_without_money_no_agent_answers_and_the_release_waits(x):
    x.offer()
    x.s.grant()
    assert set(x.look().values()) == {"no answer"}
    assert x.states() == {"missing"} and x.s.next()["run"] is None


def test_a_release_without_its_changes_gives_the_agents_nothing_to_read(x):
    x.offer(files=None)
    x.s.grant()
    assert x.changes() == [] and x.states() == {"missing"} and x.s.next()["run"] is None
