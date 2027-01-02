"""Migration 0136 (company intelligence; throwaway database): down and up give the same tables with the walls between clients, and a profile is never dropped."""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.infra import bootstrap
from brain_nexus.tests import test_m45_migration_0087 as before
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

REV = "0136_company_intelligence"
SHAPE = """SELECT (SELECT count(*) FROM pg_class WHERE relname LIKE 'ci\\_%' AND relkind='r'), (SELECT count(*) FROM pg_class WHERE relname LIKE 'ci\\_%' AND relkind='r' AND
                   relrowsecurity AND relforcerowsecurity), (SELECT count(*) FROM pg_proc WHERE proname IN ('ci_waiting', 'ci_due', 'ci_model_waiting')),
                  (SELECT count(*) FROM privacy_rules WHERE table_name LIKE 'ci\\_%' AND rule='ERASE'), (SELECT relforcerowsecurity FROM pg_class WHERE relname='privacy_rules')"""


def test_down_and_up_give_the_same_and_a_profile_is_never_dropped(settings, admin_engine, monkeypatch):
    monkeypatch.setattr(before, "REV", REV)
    parent = before._parent()

    def shape():
        with admin_engine.connect() as c:
            return tuple(c.execute(text(SHAPE)).one())

    drop_m44_rows(admin_engine)
    there = shape()
    assert there[0] == there[1] == there[3] >= 10 and there[2] == 3 and there[4]
    try:
        _alembic("downgrade", parent)
        assert shape() == (0, 0, 0, 0, True)
        _alembic("upgrade", REV)
        assert shape() == there
        with admin_engine.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))
            c.execute(text("INSERT INTO ci_profiles (tenant_id, brand_id, version, created_by) VALUES ('m48-mig', 'm48-mig-b', 1, 'x')"))
        with pytest.raises(DBAPIError, match="company profiles are recorded"):
            _alembic("downgrade", parent)
        assert shape() == there
        with admin_engine.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))
            c.execute(text("DELETE FROM ci_profiles WHERE tenant_id='m48-mig'"))
    finally:
        bootstrap.migrate(settings)
    assert shape() == there
