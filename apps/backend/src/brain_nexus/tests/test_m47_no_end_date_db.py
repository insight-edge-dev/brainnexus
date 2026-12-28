"""Mission 47 (PROPOSED ADR-0079): an end date of an approval is a choice. Without one it counts until somebody ends it, it is used up or the price list
or the safeguards change; with one it stops exactly then, and the second person still confirms the same end. Throwaway database, no provider, no spend."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from brain_nexus.connectors import client_spend as cs
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic
from brain_nexus.tests.test_m41_le_benchmark_live_db import (  # noqa: F401 - fixtures
    _no_network, calls, fakes, live_gw, people, rows, scope)
from brain_nexus.tests.test_m44_activate_benchmark import desk  # noqa: F401 - fixture
from brain_nexus.tests.test_m44_generation_worker_db import client  # noqa: F401 - fixture
from brain_nexus.tests.test_m44_real_benchmark_db import owner  # noqa: F401 - fixture
from brain_nexus.tests.test_m45_automation_spending_db import robot  # noqa: F401 - fixture
from brain_nexus.tests.test_m45_client_spending_db import change, paid  # noqa: F401 - fixture
from brain_nexus.tests.test_m45_generation_activation_db import page  # noqa: F401 - fixture
from brain_nexus.tests.test_m47_migration_0128 import PARENT


def test_a_budget_without_an_end_counts_until_somebody_ends_it(paid, admin_engine, db):  # noqa: F811
    x = paid("nend")
    b = x.allow(days=None)
    assert b["expires_at"] is None and b["state"] == "in_force" and x.offer(x.piece())["possible"]
    change(admin_engine, "UPDATE client_spend_approvals SET created_at = now() - interval '400 days' WHERE tenant_id=:t", t=x.tn)  # long after 92 days
    assert x.offer(x.piece())["possible"] and x.see()["budgets"][0]["state"] == "in_force"
    with db.scoped(x.tn) as conn:
        assert cs.in_force(conn, x.tn)
    change(admin_engine, "UPDATE client_spend_approvals SET config_sha256 = :c WHERE tenant_id=:t", t=x.tn, c="b" * 64)
    assert x.missing(x.offer(x.piece())) == {"CLIENT_PRICES_CHANGED"}  # what it was given for
    far = x.allow(days=400)
    left = datetime.fromisoformat(far["expires_at"].replace("Z", "+00:00")) - datetime.now(timezone.utc)
    assert timedelta(days=399, hours=23) < left < timedelta(days=400)
    change(admin_engine, "UPDATE client_spend_approvals SET created_at = now() - interval '2 days', expires_at = now() - interval '1 second' WHERE tenant_id=:t"
                         " AND expires_at IS NOT NULL", t=x.tn)
    assert x.missing(x.offer(x.piece())) == {"CLIENT_BUDGET_EXPIRED"}  # a chosen end stops it exactly then


def test_a_standing_approval_without_an_end(robot, admin_engine):  # noqa: F811
    x = robot("nst")
    assert x.standing(x.autos[0], days=None)["expires_at"] is None
    change(admin_engine, "UPDATE client_spend_approvals SET created_at = now() - interval '400 days' WHERE tenant_id=:t AND automation_id IS NOT NULL", t=x.tn)
    s = x.see()["standing"][0]
    assert (s["state"], s["expires_at"]) == ("in_force", None)


def test_the_two_people_may_leave_the_end_open_and_still_name_the_same(page, admin_engine):  # noqa: F811
    page.approve(days=None)
    assert page.missing() == {"ACTIVATION_NOT_CONFIRMED"} and page.see()["waiting"]["expires_at"] is None
    v = page.confirm()
    assert v["in_force"]["expires_at"] is None and page.shut() is None
    change(admin_engine, "UPDATE generation_activations SET created_at = now() - interval '400 days'")
    assert page.shut() is None
    page.end()
    assert page.shut() == "ACTIVATION_ENDED"


def test_an_approval_without_the_old_end_stops_the_way_down(settings, admin_engine):
    from brain_nexus.infra import bootstrap

    drop_m44_rows(admin_engine)
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO tenants (tenant_id, name) VALUES ('t-noend', 'x') ON CONFLICT DO NOTHING"))
        c.execute(text("INSERT INTO client_spend_approvals (tenant_id, provider_id, kind, period, max_microcredits, per_run_max_microcredits, config_sha256,"
                       " actor_id, human_name, human_role, human, attestation, reason) VALUES ('t-noend', 'openai', 'APPROVE', 'month', 1000, 1000, :c, 'a',"
                       " 'Test Person', 'billing_approver', true, 'SIGNED_IN', 'test')"), {"c": "a" * 64})
    try:
        with pytest.raises(Exception, match="APPROVALS_WITHOUT_END_PRESENT"):
            _alembic("downgrade", PARENT)
    finally:
        drop_m44_rows(admin_engine)
        with admin_engine.begin() as c:
            c.execute(text("DELETE FROM tenants WHERE tenant_id = 't-noend'"))
        bootstrap.migrate(settings)
