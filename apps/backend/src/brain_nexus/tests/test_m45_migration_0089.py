"""Migration 0089 (second person for prices, taxes apart, limits per brand; throwaway database): down, up again, what was there before
keeps its state, and the refusals."""

from __future__ import annotations

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.infra import bootstrap
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

REV = "0089_second_person"
NEW, CHANGED = ("price_decisions", "brand_credit_limits"), ("credit_price_versions", "plan_terms", "usage_rate_cards", "usage_fx_records", "shared_costs")
WALL = "SELECT relrowsecurity AND relforcerowsecurity FROM pg_class WHERE relname = '{}'"
COST = ("INSERT INTO shared_costs (tenant_id, name, category, amount_micro, currency, period_start, period_end, basis, source_ref, example, reason,"
        " recorded_by) VALUES ('platform-operator', 'A fee', 'other', 10, 'INR', '2026-11-01', '2026-11-30', 'NOT_SHARED_YET', 'example', true, 'why', 'x')"
        " RETURNING cost_id")


def _put(engine, sql: str):
    with engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        r = c.execute(text(sql))
        return r.scalar() if r.returns_rows else None


def test_round_trip_keeps_the_state_of_old_entries_and_refuses_with_records(settings, admin_engine):
    cfg = Config(str(bootstrap.BACKEND_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(bootstrap.BACKEND_ROOT / "migrations"))
    parent = ScriptDirectory.from_config(cfg).get_revision(REV).down_revision
    drop_m44_rows(admin_engine)
    try:
        _alembic("downgrade", parent)
        with admin_engine.connect() as c:
            assert all(c.execute(text(f"SELECT to_regclass('{t}')")).scalar() is None for t in NEW)
        old = _put(admin_engine, COST)
        _alembic("upgrade", REV)
        new = _put(admin_engine, COST)
        with admin_engine.connect() as c:
            got = {r[0]: r[1:] for r in c.execute(text("SELECT cost_id, needs_second, tax_micro, fee_micro, purpose FROM shared_costs"))}
            assert got[old] == (False, None, None, None) and got[new][0] is True  # nothing is claimed about an old entry
            assert all(c.execute(text(WALL.format(t))).scalar() for t in (*NEW, *CHANGED, "usage_invoice_entries", "privacy_rules"))
            assert c.execute(text("SELECT count(*) FROM privacy_rules WHERE table_name = ANY(:t)"), {"t": list(NEW)}).scalar() == 2
        with pytest.raises(DBAPIError, match="SECOND_PERSON_RECORDS_PRESENT"):
            _alembic("downgrade", parent)
        drop_m44_rows(admin_engine)
        for row in ("INSERT INTO brand_credit_limits (tenant_id, brand_id, version, month_microcredits, reason, changed_by) VALUES ('t', 'b', 1, 5, 'because', 'x')",
                    "INSERT INTO price_decisions (tenant_id, kind, ref, outcome, person_name, reason, decided_by) VALUES ('t', 'CREDIT_PRICE', '1',"
                    " 'APPROVED', 'Somebody', 'because', 'x')"):
            _put(admin_engine, row)
            with pytest.raises(DBAPIError, match="SECOND_PERSON_RECORDS_PRESENT"):
                _alembic("downgrade", parent)
            drop_m44_rows(admin_engine)
    finally:
        drop_m44_rows(admin_engine)
        bootstrap.migrate(settings)
