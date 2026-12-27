"""Migration 0093 (a post of its own has no source piece; throwaway database): down, up again, the wall stays, and the refusal."""

from __future__ import annotations

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.infra import bootstrap
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

REV = "0093_own_posts"
RULE = "SELECT count(*) FROM pg_constraint WHERE conname = 'native_versions_source'"
WALL = "SELECT relrowsecurity AND relforcerowsecurity FROM pg_class WHERE relname = 'native_versions'"
EMPTY = "SELECT is_nullable FROM information_schema.columns WHERE table_name = 'native_versions' AND column_name = 'source_run_id'"
POST = ("INSERT INTO native_versions (native_id, revision, tenant_id, brand_id, content_id, content_version, platform, format, body, body_sha256,"
        " profile_ref, created_by) VALUES ('00000000-0000-4000-8000-0000000000aa', 1, 't', 'b', 'nv-00000000-0000-4000-8000-0000000000aa', 1,"
        " 'whatsapp', 'poll', '{}', repeat('a', 64), 'platform', 'x')")


def test_round_trip_and_the_refusal_while_such_a_post_exists(settings, admin_engine):
    cfg = Config(str(bootstrap.BACKEND_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(bootstrap.BACKEND_ROOT / "migrations"))
    parent = ScriptDirectory.from_config(cfg).get_revision(REV).down_revision

    def state():
        with admin_engine.connect() as c:
            return tuple(c.execute(text(q)).scalar() for q in (RULE, WALL, EMPTY))

    drop_m44_rows(admin_engine)
    try:
        _alembic("downgrade", parent)
        assert state() == (0, True, "NO")
        _alembic("upgrade", REV)
        assert state() == (1, True, "YES")
        with admin_engine.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))
            c.execute(text(POST))
        with pytest.raises(DBAPIError, match="OWN_POSTS_PRESENT"):
            _alembic("downgrade", parent)
        assert state() == (1, True, "YES")  # a refused way down leaves everything as it was, the wall too
    finally:
        drop_m44_rows(admin_engine)
        bootstrap.migrate(settings)
