"""Mission 47 (PROPOSED ADR-0080): who pays when agents look at a release. The platform's own budget, in the books of the clients. Throwaway database, invented
people, a stand-in at the network edge of the provider: no key, no provider, no money."""

from __future__ import annotations

import re

import pytest
from sqlalchemy import text

from brain_nexus.agents.central_brain.intelligence import release_tasks as RT
from brain_nexus.core import release_ai_reviews as R
from brain_nexus.core import release_review_money as RM
from brain_nexus.core.clients import operator_tenant
from brain_nexus.media.client_spending import ClientSpending
from brain_nexus.tests import m44_real
from brain_nexus.tests.m47_budgets import ADMIN, budgets_page, clear
from brain_nexus.tests.test_m41_le_benchmark_live_db import (  # noqa: F401 - fixtures
    _no_network, calls, fakes, live_gw, people, rows, scope)
from brain_nexus.tests.test_m44_activate_benchmark import desk  # noqa: F401 - fixture
from brain_nexus.tests.test_m44_generation_worker_db import client  # noqa: F401 - fixture
from brain_nexus.tests.test_m44_real_benchmark_db import owner  # noqa: F401 - fixture
from brain_nexus.tests.test_m45_client_spending_db import paid  # noqa: F401 - fixture
from brain_nexus.tests.test_m47_release_reviews_db import release  # noqa: F401 - fixture

OP, PAGE = operator_tenant(), "/sandbox/v1/platform/ai-reviews/money"


def answers(request) -> dict:
    """What a careful agent would answer to a release: every question of its task, with the first file it was given."""
    shown = "\n".join(p.text for m in request.messages for p in m.parts if p.text)
    asked = next(q for q in RT.QUESTIONS.values() if ", ".join(q) in shown)  # the verifier also sees what the reviewer was asked
    file = re.search(r"evidence_id=(file\.\d+)", shown).group(1)
    return {"answers": [{"question": k, "reply": "yes", "why": "The changed lines show it.", "evidence_ids": [file]} for k in asked], "findings": []}


@pytest.fixture
def money(paid, monkeypatch, db, settings, admin_engine):  # noqa: F811
    x = paid("rel")  # for its price list and its stand-in at the network edge; this client pays for nothing here
    page = budgets_page(monkeypatch, db, settings)
    monkeypatch.setattr(m44_real, "script", answers)
    clear(admin_engine)

    def call(k: str, method: str, path: str = "", body=None, status: int = 200):
        r = page.http.request(method, PAGE + path, headers=page.head(k), **({"json": body} if body is not None else {}))
        assert r.status_code == status, (r.status_code, r.text[:1500])
        return r.json()

    x.money = lambda k="admin", status=200: call(k, "GET", status=status)
    x.give = lambda month=3_000_000, each=1_500_000, k="admin", status=201, **kw: call(k, "POST", "", {
        "month_microcredits": month, "release_microcredits": each, "full_name": ADMIN, "reason": "agents look at releases", "code": page.code(), **kw}, status)
    x.stop = lambda: call("admin", "POST", "/end", {"reason": "the test is over"}, 201)
    x.page = page
    x.look = lambda change: R.ReleaseReviews(db, settings, gateway=ClientSpending(x.svc).gateway).look(change)
    yield x
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        for t in ("client_spend_ledger", "client_paid_run_ends", "client_paid_runs", "client_spend_approvals", "brain_execution_events", "brain_executions", "brands"):
            c.execute(text(f"DELETE FROM {t} WHERE tenant_id = :t AND " + ("brand_id = :b" if t != "brain_execution_events" else
                                                                         "execution_id NOT IN (SELECT execution_id FROM brain_executions WHERE brand_id <> :b)")), {"t": OP, "b": RM.BRAND})
    clear(admin_engine)


def orders(admin_engine) -> list[tuple]:
    return rows(admin_engine, "SELECT r.origin, r.started_by, r.attestation, e.execution_id IS NOT NULL, (SELECT count(*) FROM client_spend_ledger l WHERE l.execution_id = r.execution_id"
                " AND l.kind = 'reserve') FROM client_paid_runs r LEFT JOIN client_paid_run_ends e USING (execution_id) WHERE r.tenant_id = :t ORDER BY r.created_at", t=OP)


def test_the_platform_pays_from_its_own_budget_and_every_request_is_in_the_books(money, release, db, admin_engine):  # noqa: F811
    change, commit = release()
    assert money.money()["state"] == "missing"
    assert set(money.look(change).values()) == {"no answer"} and not money.fake.calls and orders(admin_engine) == []  # nobody allowed it: nothing is asked
    v = money.give()
    assert (v["state"], v["ready"], v["month_microcredits"], v["release_microcredits"], v["person_name"]) == ("allowed", True, 3_000_000, 1_500_000, ADMIN)
    assert money.look(change) == {"reviewer": "pass", "verifier": "pass", "security": "pass"}, [r["findings"] for r in rows_of(db, change)]
    assert money.fake.calls == {"openai": 3} and orders(admin_engine) == [("AUTOMATION", "olga@bn.test", "STANDING_APPROVAL", True, 3)]
    with db.scoped(OP) as conn:
        got = R.rows(conn, commit, "b" * 64)
    assert [r["role"] for r in got] == list(R.ROLES) and not any(r["simulated"] for r in got) and all(r["evidence"] for r in got)
    assert 0 < money.money()["used_microcredits"] <= 1_500_000
    assert money.look(change) and money.fake.calls == {"openai": 3}  # nobody is asked or paid twice


def rows_of(db, change):
    with db.scoped(OP) as conn:
        return [dict(r) for r in conn.execute(text("SELECT role, findings FROM ai_release_reviews WHERE change_id = CAST(:c AS uuid)"), {"c": str(change)}).mappings()]


def test_who_allows_it_and_how_it_stops(money, release, db, admin_engine, monkeypatch):  # noqa: F811
    assert money.give(k="bot", status=403) and money.give(k="checker", status=403) and money.money(k="checker", status=403)
    assert money.give(each=RM.MOST + 1, month=9_000_000, status=422)["error_code"] == "RELEASE_MONEY_TOO_MUCH"
    assert money.give(code="AAAA-BBBB-CCCC", status=409)["error_code"] == "START_CODE_INVALID"
    with monkeypatch.context() as m:
        m.setenv("CLAUDECODE", "1")
        assert money.give(status=409)["error_code"] == "AGENT_OR_CI_SESSION"
    assert money.money()["state"] == "missing"
    money.give()
    assert money.stop()["state"] == "ended"
    change, _ = release()
    assert set(money.look(change).values()) == {"no answer"} and not money.fake.calls
    money.give(month=10, each=10)  # allowed, and far too little: the request is never sent
    change, _ = release()
    assert set(money.look(change).values()) == {"no answer"} and not money.fake.calls
    money.give()
    money.page.stop()  # the emergency stop of the page Budgets holds these looks as well
    change, _ = release()
    assert set(money.look(change).values()) == {"no answer"} and not money.fake.calls


def test_a_look_that_cost_money_and_gave_no_answer_is_not_paid_for_again_and_again(money, release, db, settings, admin_engine, monkeypatch):  # noqa: F811
    money.give()
    change, _ = release()
    due = R.ReleaseReviews(db, settings).due
    assert due() == [str(change)]
    monkeypatch.setattr(m44_real, "script", lambda _r: {"answers": [], "findings": []})  # an answer nobody can use
    asked = []
    for n in range(R.PAID_TRIES):
        assert "no answer" in money.look(change).values(), n
        asked.append(money.fake.calls["openai"])
        with admin_engine.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))
            c.execute(text("UPDATE ai_release_reviews SET created_at = created_at - interval '2 hours'"))
    said = rows(admin_engine, "SELECT role, request_refs, findings FROM ai_release_reviews WHERE change_id = CAST(:c AS uuid) ORDER BY seq", c=str(change))
    # the first try was sent and is on record as one that may have cost money; until that is settled the rule about unclear orders sends nothing more
    assert asked[0] > 0 and set(asked) == {asked[0]}, (asked, said)
    assert [bool(r[1]) for r in said] == [True] + [False] * (len(said) - 1) and all("may have been charged" in r[2] for r in said[2:]), said
    assert due() == [str(change)]
    with admin_engine.begin() as c:  # settled each time, and each further try cost money as well: then a person asks why
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("UPDATE ai_release_reviews SET request_refs = '[\"run:x\"]' WHERE change_id = CAST(:c AS uuid) AND role = 'reviewer'"), {"c": str(change)})
    assert due() == []
