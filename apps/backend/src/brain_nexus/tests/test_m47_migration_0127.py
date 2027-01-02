"""Migration 0127 (uploads by the application; throwaway database): down gives back what was there before, up again sets it, the walls
between clients stand at every step, and no record of an upload or of a permission is ever dropped."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.infra import bootstrap
from brain_nexus.tests import test_m45_migration_0087 as before
from brain_nexus.tests.m44_support import UPLOADS, drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

REV = "0127_application_uploads"
SHAPE = """SELECT (SELECT string_agg(conname || ' ' || pg_get_constraintdef(oid), E'\\n' ORDER BY conname, oid) FROM pg_constraint
                    WHERE conrelid = 'manual_releases'::regclass),
                  (SELECT string_agg(column_name, ',' ORDER BY column_name) FROM information_schema.columns WHERE table_name = 'manual_releases'),
                  pg_get_functiondef('publication_jobs_real_guard()'::regprocedure) || pg_get_functiondef('manual_releases_guard()'::regprocedure),
                  (SELECT string_agg(tablename || '.' || policyname, ',' ORDER BY tablename, policyname) FROM pg_policies
                    WHERE tablename IN ('manual_releases', 'youtube_connections')),
                  (SELECT string_agg(tgname, ',' ORDER BY tgname) FROM pg_trigger WHERE tgrelid = 'manual_releases'::regclass AND NOT tgisinternal)"""
WALLS = "SELECT bool_and(relrowsecurity AND relforcerowsecurity) FROM pg_class WHERE relname = ANY(:t)"
HELD = """INSERT INTO manual_releases (release_id, tenant_id, brand_id, account_id, job_id, approval_id, asset_sha256, content_sha256, platform,
 channel_url, environment, state, author_keys, signer_keys, requested_by, requester_key, expires_at, way, visibility) VALUES (:i, 't', 'b', 'a', :i, :i,
 :h, :h, 'youtube', :u, 'staging', 'REVOKED', '{user:a}', '{user:b}', 'x', 'user:x', now() + interval '1 hour', 'application', 'private')"""


def test_round_trip_and_a_kept_record(settings, admin_engine, monkeypatch):
    monkeypatch.setattr(before, "REV", REV)
    parent = before._parent()

    def shape():
        with admin_engine.connect() as c:
            assert c.execute(text(WALLS), {"t": ["manual_releases", "youtube_connections", "privacy_rules"]}).scalar() is True
            return tuple(c.execute(text(SHAPE)).one())

    def there() -> tuple[int, int]:
        with admin_engine.connect() as c:
            return (c.execute(text("SELECT count(*) FROM pg_tables WHERE tablename = ANY(:t)"), {"t": list(UPLOADS)}).scalar_one(),
                    c.execute(text("SELECT count(*) FROM pg_proc WHERE proname IN ('application_uploads_due', 'application_uploads_open',"
                                   " 'youtube_channels_to_read', 'application_uploads_guard', 'manual_releases_way_guard', 'standing_authorizations_open',"
                                   " 'standing_refusal', 'routine_approvals_guard')")).scalar_one())

    drop_m44_rows(admin_engine)
    try:
        after = shape()
        assert there() == (5, 8) and "way" in after[1] and "application_uploads" in after[2]
        _alembic("downgrade", parent)
        old = shape()
        assert there() == (0, 0) and "way" not in old[1] and not any(w in old[0] + old[2] + old[3] + old[4] for w in ("application", "authorization_id"))
        _alembic("upgrade", "head")  # Mission 48: 0137 adds two platforms to what 0127 made
        assert shape() == after and there() == (5, 8)
        with admin_engine.begin() as c:
            assert c.execute(text(WALLS), {"t": list(UPLOADS)}).scalar() is True
            assert c.execute(text("SELECT count(*) FROM privacy_rules WHERE table_name = ANY(:t) AND rule = 'KEEP'"), {"t": list(UPLOADS)}).scalar() == 5
            c.execute(text("SET LOCAL session_replication_role = replica"))
            c.execute(text(HELD), {"i": uuid.uuid4(), "h": "a" * 64, "u": "https://www.youtube.com/channel/UC" + "a" * 22})
        with pytest.raises(DBAPIError, match="APPLICATION_UPLOADS_PRESENT"):
            _alembic("downgrade", parent)
        assert shape() == after and there() == (5, 8)  # a refused downgrade changes nothing
    finally:
        drop_m44_rows(admin_engine)
        bootstrap.migrate(settings)
