"""Migration 0125 (two people open real AI content on a server; throwaway database): down and up again, the wall of a development computer is the
same before and after, and nothing recorded is deleted on the way down."""

from __future__ import annotations

import pytest
from sqlalchemy import text

from brain_nexus.core.clients import operator_tenant
from brain_nexus.infra import bootstrap
from brain_nexus.tests.conftest import T1
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

REV, PARENT, T = "0125_generation_activation", "0124_work_exceptions", "generation_activations"
NAMES = ("SELECT proname FROM pg_proc WHERE proname LIKE 'generation_activation%' OR proname IN ('client_spend_approvals_ceiling')")


def _budget(c, most: int) -> None:
    c.execute(text("INSERT INTO client_spend_approvals (tenant_id, provider_id, kind, period, max_microcredits, per_run_max_microcredits, config_sha256,"
                   " actor_id, human_name, human_role, human, attestation, reason, expires_at) VALUES (:t, 'openai', 'APPROVE', 'month', :m, 1000, :c, 'a',"
                   " 'Test Person', 'billing_approver', true, 'SIGNED_IN', 'test', now() + interval '30 days')"), {"t": T1, "m": most, "c": "a" * 64})


def _walls(engine) -> list:
    out = []
    with engine.connect() as c, c.begin() as tx:
        c.execute(text("SELECT set_config('app.development_total', 'on', true)"))
        for p, a in (("openai", 10_000_000), ("openai", 10_000_001), (None, 40_000_000), (None, 40_000_001)):
            out.append(c.execute(text("SELECT client_spend_wall(:p, :a, true)"), {"p": p, "a": a}).scalar_one())
        tx.rollback()
    for most in (10_000_000, 10_000_001):
        with engine.connect() as c, c.begin() as tx:
            try:
                _budget(c, most)
                out.append("ok")
            except Exception as e:  # noqa: BLE001 - which rule says it differs, that it is refused does not
                out.append("violates check constraint" in str(e))
            tx.rollback()
    return out


def test_down_and_up_again_and_a_development_computer_notices_nothing(settings, admin_engine):
    drop_m44_rows(admin_engine)
    want = [[], ["OWNER_PROVIDER_LIMIT"], [], ["OWNER_TOTAL_LIMIT"], "ok", True]
    try:
        assert _walls(admin_engine) == want
        _alembic("downgrade", PARENT)
        with admin_engine.connect() as c:
            assert c.execute(text("SELECT to_regclass(:t)"), {"t": T}).scalar() is None and not c.execute(text(NAMES)).all()
            assert c.execute(text("SELECT count(*) FROM pg_policies WHERE policyname = 'release_decisions_installation'")).scalar_one() == 0
        assert _walls(admin_engine) == want
        _alembic("upgrade", REV)
        assert _walls(admin_engine) == want
        with admin_engine.connect() as c:
            assert c.execute(text("SELECT relrowsecurity AND relforcerowsecurity FROM pg_class WHERE relname=:t"), {"t": T}).scalar()
            assert c.execute(text("SELECT relforcerowsecurity FROM pg_class WHERE relname='client_spend_approvals'")).scalar()
    finally:
        bootstrap.migrate(settings)


@pytest.mark.parametrize("what", ["record", "budget"])
def test_a_record_and_a_larger_budget_stop_the_way_down(settings, admin_engine, what):
    drop_m44_rows(admin_engine)
    with admin_engine.begin() as c:
        if what == "record":
            c.execute(text("INSERT INTO tenants (tenant_id, name) VALUES (:t, 'x') ON CONFLICT DO NOTHING"), {"t": operator_tenant()})
            c.execute(text(f"INSERT INTO {T} (tenant_id, kind, statement, actor_id, human_name, human_role) VALUES (:t, 'END', 'ended', 'o', 'Olga Owner',"
                           " 'platform_admin')"), {"t": operator_tenant()})
        else:
            c.execute(text("SET LOCAL session_replication_role = replica"))  # as if a server had allowed it
            _budget(c, 10_000_001)
    try:
        with pytest.raises(Exception):  # noqa: B017 - alembic's own error type
            _alembic("downgrade", PARENT)
        with admin_engine.connect() as c:
            assert c.execute(text(f"SELECT (SELECT count(*) FROM {T}) + (SELECT count(*) FROM client_spend_approvals)")).scalar_one() == 1
    finally:
        drop_m44_rows(admin_engine)
        bootstrap.migrate(settings)
