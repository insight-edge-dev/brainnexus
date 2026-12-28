"""Batch 8 lane E: migration 0018 read-only revision fact (throwaway Postgres only).

The application role reads the database revision string through ``bn_schema_revision()`` (SECURITY DEFINER, fixed
search_path, EXECUTE revoked from PUBLIC) and still has no privilege on ``alembic_version`` itself; W25 step 3 gets
the real revision instead of "unknown"."""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.agents.central_brain import b6f_pipeline as bp
from brain_nexus.config.settings import APP_ROLE
from brain_nexus.core.content_items import SCHEMA_REVISION
from brain_nexus.tests.conftest import T1


def test_revision_function_is_definer_with_fixed_search_path_and_minimal_grant(admin_engine):
    with admin_engine.connect() as c:
        fn = c.execute(text("SELECT prosecdef, proconfig, provolatile, pronargs FROM pg_proc"
                            " WHERE proname = 'bn_schema_revision'")).first()
        app_exec = c.execute(text("SELECT has_function_privilege(:r, 'bn_schema_revision()', 'EXECUTE')"),
                             {"r": APP_ROLE}).scalar_one()
        public_exec = c.execute(text(
            "SELECT count(*) FROM information_schema.routine_privileges WHERE routine_name = 'bn_schema_revision'"
            " AND grantee = 'PUBLIC'")).scalar_one()
        table_grants = c.execute(text(
            "SELECT count(*) FROM information_schema.role_table_grants WHERE grantee = :g"
            " AND table_name = 'alembic_version'"), {"g": APP_ROLE}).scalar_one()
    assert fn is not None and fn[0] is True and fn[3] == 0 and fn[2] == "s"
    assert any(x.startswith("search_path=") for x in fn[1])
    assert app_exec is True and public_exec == 0
    assert table_grants == 0  # no table grant was added: least privilege is unchanged


def test_app_role_reads_only_the_revision_string(db):
    heads = bp.migration_heads()
    with db.scoped(T1) as conn:
        rev = conn.execute(text("SELECT bn_schema_revision()")).scalar_one()
    # Mission 39: ... 0033 -> 0035 -> 0037 -> 0036 (0034 unused); Mission 40: -> 0038 -> 0039 -> 0040;
    # Mission 41: -> 0041 (Cloudinary store) -> 0042 (content items) -> 0043 (category intelligence) -> 0044 (creative production); the tip is one
    # constant (core.content_items.SCHEMA_REVISION), updated centrally
    assert len(heads) == 1 and rev == heads[0] == SCHEMA_REVISION
    with pytest.raises(DBAPIError):
        with db.scoped(T1) as conn:
            conn.execute(text("SELECT version_num FROM alembic_version")).all()
    with pytest.raises(DBAPIError):
        with db.scoped(T1) as conn:
            conn.execute(text("UPDATE alembic_version SET version_num = 'x'"))


def test_w25_db_facts_report_the_real_revision(db):
    class Brain:
        pass

    b = Brain()
    b.db = db
    facts = bp._db_facts(b, T1)  # type: ignore[arg-type]
    assert facts["available"] is True
    assert facts["revision_current"] == bp.migration_heads()[0]
