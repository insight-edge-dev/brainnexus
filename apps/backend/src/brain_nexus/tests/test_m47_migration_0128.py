"""Migration 0128 (the budgets of the Super Admin; throwaway database): down and up again gives back every function of before to the letter, the
rules of before hold without a budget, and nothing recorded is deleted on the way down."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from sqlalchemy import text

from brain_nexus.core.clients import operator_tenant
from brain_nexus.infra import bootstrap
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic
from brain_nexus.tests.test_m45_migration_0125 import _walls

REV = "0128_spending_budgets"
FILE = Path(__file__).resolve().parents[3] / "migrations" / "versions" / f"{REV}.py"
PARENT = re.findall(r'^down_revision = "(\w+)"', FILE.read_text(encoding="utf-8"), re.M)[0]  # whatever it follows when all migrations are joined
OURS = "SELECT proname FROM pg_proc WHERE proname LIKE 'spending_%'"
TABLES = ("spending_budgets", "spending_budget_notices", "spending_budget_waits", "spending_stops", "provider_price_lists", "provider_price_ceilings")


def _money(engine) -> dict[str, str]:
    """Every function that decides about a client's or a test's money."""
    with engine.connect() as c:
        return {r[0]: r[1] for r in c.execute(text(
            "SELECT oid::regprocedure::text, pg_get_functiondef(oid) || coalesce(proacl::text, '') FROM pg_proc WHERE pronamespace = 'public'::regnamespace"
            " AND (proname LIKE 'client_spend%' OR proname LIKE 'development_%' OR proname LIKE 'generation_activation%')"))}


def _policies(engine) -> set[tuple[str, str]]:
    with engine.connect() as c:
        return {tuple(r) for r in c.execute(text("SELECT tablename, policyname FROM pg_policies"))}


def test_down_and_up_again_gives_back_exactly_the_rules_of_before(settings, admin_engine):
    drop_m44_rows(admin_engine)
    want = [[], ["OWNER_PROVIDER_LIMIT"], [], ["OWNER_TOTAL_LIMIT"], "ok", True]
    try:
        up, rules = _money(admin_engine), _policies(admin_engine)
        assert _walls(admin_engine) == want
        _alembic("downgrade", PARENT)
        down = _money(admin_engine)
        assert _walls(admin_engine) == want and not any("spending_" in x for x in down.values())
        with admin_engine.connect() as c:
            assert not c.execute(text(OURS)).all() and not [t for t in TABLES if c.execute(text("SELECT to_regclass(:t)"), {"t": t}).scalar()]
            assert not c.execute(text("SELECT 1 FROM pg_attribute WHERE attrelid = 'client_paid_runs'::regclass AND attname IN ('workflow_kind', 'for_property') AND NOT attisdropped")
                                 ).all()
        changed = {k.partition("(")[0] for k in set(up) | set(down) if up.get(k) != down.get(k)}
        assert changed == {"client_spend_run_problems", "client_spend_open_run", "client_spend_problems", "client_spend_book",
                           "client_spend_budget", "client_spend_standing", "generation_activation_now"}
        _alembic("upgrade", REV)
        assert _money(admin_engine) == up and _policies(admin_engine) >= {x for x in rules if x[0].startswith("spend")}
        _alembic("downgrade", PARENT)
        assert _money(admin_engine) == down
        _alembic("upgrade", REV)
        with admin_engine.connect() as c:
            for t in (*TABLES, "client_paid_runs", "brain_executions", "privacy_rules"):
                assert c.execute(text("SELECT relrowsecurity AND relforcerowsecurity FROM pg_class WHERE oid = to_regclass(:t)"), {"t": t}).scalar(), t
    finally:
        bootstrap.migrate(settings)


def test_a_recorded_budget_stops_the_way_down(settings, admin_engine):
    drop_m44_rows(admin_engine)
    op = operator_tenant()
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO tenants (tenant_id, name) VALUES (:t, 'x') ON CONFLICT DO NOTHING"), {"t": op})
        c.execute(text("SELECT set_config('app.tenant_id', :t, true), set_config('app.platform_admin', 'on', true)"), {"t": op})
        c.execute(text("INSERT INTO spending_budgets (tenant_id, scope, period, kind, version, max_microcredits, actor_id, human_name, human_role, human,"
                       " attestation, confirmation, reason) VALUES (:t, 'global', 'day', 'SET', 1, 1000, 'o', 'Olga Owner', 'platform_admin', true, 'SIGNED_IN',"
                       " '0.001', 'a test')"), {"t": op})
    try:
        with pytest.raises(Exception, match="SPENDING_BUDGETS_PRESENT"):
            _alembic("downgrade", PARENT)
        with admin_engine.connect() as c:
            assert c.execute(text("SELECT count(*) FROM spending_budgets")).scalar_one() == 1
    finally:
        drop_m44_rows(admin_engine)
        bootstrap.migrate(settings)
