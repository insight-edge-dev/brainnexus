"""Migration 0059 (manual release; throwaway database): down, up again, forced RLS, and the refusal while a release exists."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

PREV, TABLES = "0058_media_status", ("manual_releases", "manual_release_decisions")


def test_round_trip_and_refusal(settings, admin_engine):
    drop_m44_rows(admin_engine)
    try:
        _alembic("downgrade", PREV)
        with admin_engine.connect() as c:
            assert not [t for t in TABLES if c.execute(text("SELECT to_regclass(:t)"), {"t": t}).scalar()]
            assert not c.execute(text("SELECT count(*) FROM pg_proc WHERE proname IN ('manual_releases_expire',"
                                      " 'manual_releases_guard', 'publication_jobs_real_guard')")).scalar()
        _alembic("upgrade", "0059_manual_release")
        with admin_engine.begin() as c:
            for t in TABLES:
                assert c.execute(text("SELECT relrowsecurity AND relforcerowsecurity FROM pg_class WHERE relname=:t"), {"t": t}).scalar()
            c.execute(text("SET LOCAL session_replication_role = replica"))
            c.execute(text("INSERT INTO manual_releases (release_id, tenant_id, brand_id, account_id, job_id, approval_id,"
                           " asset_sha256, content_sha256, channel_url, environment, state, author_keys, signer_keys, requested_by,"
                           " requester_key, expires_at) VALUES (:i, 't', 'b', 'a', :i, :i, :h, :h,"
                           " 'https://whatsapp.com/channel/0029VaMigration01', 'staging', 'REQUESTED', '{user:a}', '{user:b}', 'x',"
                           " 'user:x', now() + interval '1 hour')"), {"i": uuid.uuid4(), "h": "a" * 64})
        with pytest.raises(DBAPIError, match="MANUAL_RELEASES_PRESENT"):
            _alembic("downgrade", PREV)
    finally:
        with admin_engine.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))
            if c.execute(text("SELECT to_regclass('manual_releases')")).scalar():
                c.execute(text("DELETE FROM manual_releases"))
        _alembic("upgrade", "head")
