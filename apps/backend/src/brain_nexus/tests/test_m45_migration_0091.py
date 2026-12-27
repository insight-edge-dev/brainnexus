"""Migration 0091 (credits of work outside a piece; throwaway database): down, up again, and the refusal while such a hold exists."""

from __future__ import annotations

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.infra import bootstrap
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

REV = "0091_work_credits"
COLS = "SELECT count(*) FROM information_schema.columns WHERE table_name='credit_reservations' AND column_name IN ('unit', 'quantity', 'unit_microcredits', 'parent_reservation_id')"
HOLD = ("INSERT INTO credit_reservations (tenant_id, wallet_id, idempotency_key, amount_microcredits, created_by, used_by_brand_id, work_kind, pipeline,"
        " price_version, unit, quantity, unit_microcredits) VALUES ('t', gen_random_uuid(), 'k', {}, 'x', 'b', '{}', 'picture', 1, {})")


def test_round_trip_and_the_refusal_while_such_a_hold_exists(settings, admin_engine):
    cfg = Config(str(bootstrap.BACKEND_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(bootstrap.BACKEND_ROOT / "migrations"))
    parent = ScriptDirectory.from_config(cfg).get_revision(REV).down_revision

    def put(sql: str) -> None:
        with admin_engine.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))
            c.execute(text(sql))

    def one(sql: str):
        with admin_engine.connect() as c:
            return c.execute(text(sql)).scalar()

    drop_m44_rows(admin_engine)
    try:
        _alembic("downgrade", parent)
        assert one(COLS) == 0
        with pytest.raises(DBAPIError):
            put("INSERT INTO credit_reservations (tenant_id, wallet_id, idempotency_key, amount_microcredits, created_by, used_by_brand_id, work_kind,"
                " pipeline, price_version) VALUES ('t', gen_random_uuid(), 'k', 1, 'x', 'b', 'generation', 'picture', 1)")
        _alembic("upgrade", REV)
        assert one(COLS) == 4 and one("SELECT relrowsecurity AND relforcerowsecurity FROM pg_class WHERE relname='credit_reservations'")
        for wrong in (HOLD.format(3, "generation", "'picture', 2, 1"), HOLD.format(2, "production_run", "'picture', 2, 1"), HOLD.format(2, "media_job", "NULL, NULL, NULL")):
            with pytest.raises(DBAPIError):  # the amount is units times price, and only such work has units
                put(wrong)
        put(HOLD.format(2, "generation", "'picture', 2, 1"))
        with pytest.raises(DBAPIError, match="WORK_CREDITS_PRESENT"):
            _alembic("downgrade", parent)
    finally:
        drop_m44_rows(admin_engine)
        bootstrap.migrate(settings)
