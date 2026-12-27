"""Migrations 0082 (what an agent used, findings set aside) and 0083 (planned comparisons; throwaway database): down and up again."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from sqlalchemy import text

import brain_nexus
from brain_nexus.core.content_items import SCHEMA_REVISION
from brain_nexus.infra import bootstrap
from brain_nexus.tests.m44_support import forget_ai_use
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

VERSIONS = Path(brain_nexus.__file__).parents[2] / "migrations" / "versions"
STATE = ("SELECT c.relname, c.relrowsecurity AND c.relforcerowsecurity, (SELECT count(*) FROM pg_policies p WHERE p.tablename = c.relname),"
         " (SELECT count(*) FROM pg_trigger t WHERE t.tgrelid = c.oid AND NOT t.tgisinternal) FROM pg_class c WHERE c.relkind = 'r' AND c.relname = ANY(:t)"
         " ORDER BY 1")


@pytest.mark.parametrize("revision", ["0082_intelligence_use", "0083_real_experiments"])
def test_round_trip(settings, admin_engine, revision):
    with admin_engine.begin() as c:
        forget_ai_use(c)  # 0116 stands above
    spec = importlib.util.spec_from_file_location(revision, VERSIONS / f"{revision}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    def state():
        with admin_engine.connect() as c:
            return [tuple(r) for r in c.execute(text(STATE), {"t": list(module.TABLES)})]

    full = state()
    assert len(full) == len(module.TABLES) and all(bound and policies for _, bound, policies, _ in full)
    try:
        _alembic("downgrade", f"{revision}-1")
        assert state() == []
    finally:
        bootstrap.migrate(settings)
    assert state() == full  # compared at the newest state: a later migration may add a rule to these tables
    with admin_engine.connect() as c:
        assert c.execute(text("SELECT version_num FROM alembic_version")).scalar() == SCHEMA_REVISION
