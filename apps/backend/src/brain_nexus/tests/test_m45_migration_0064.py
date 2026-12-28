"""Migration 0064 (release by hand for YouTube; throwaway database): down, up again, and the refusals while a record needs it."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.infra import bootstrap
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

REV, PARENT = "0064_youtube_release", "0064_youtube_release-1"
COLUMN = "SELECT count(*) FROM information_schema.columns WHERE table_name='manual_releases' AND column_name='platform'"
RLS = ("SELECT bool_and(relrowsecurity AND relforcerowsecurity) FROM pg_class WHERE relname IN ('manual_releases', 'social_accounts')")
ROW = ("INSERT INTO manual_releases (release_id, tenant_id, brand_id, account_id, job_id, approval_id, asset_sha256, content_sha256,"
       " platform, channel_url, environment, state, author_keys, signer_keys, requested_by, requester_key, expires_at) VALUES (:i, 't',"
       " 'b', 'a', :i, :i, :h, :h, 'youtube', :u, 'staging', 'REQUESTED', '{user:a}', '{user:b}', 'x', 'user:x',"
       " now() + interval '1 hour')")


def test_round_trip_and_refusal(settings, admin_engine):
    drop_m44_rows(admin_engine)
    row = {"i": uuid.uuid4(), "h": "a" * 64, "u": "https://www.youtube.com/channel/UC" + "a" * 22}
    try:
        _alembic("downgrade", PARENT)
        with admin_engine.connect() as c:
            assert c.execute(text(COLUMN)).scalar() == 0 and c.execute(text(RLS)).scalar()
        _alembic("upgrade", REV)
        with admin_engine.connect() as c:
            assert c.execute(text(COLUMN)).scalar() == 1 and c.execute(text(RLS)).scalar()
        with pytest.raises(DBAPIError), admin_engine.begin() as c:  # a WhatsApp link is no YouTube channel
            c.execute(text("SET LOCAL session_replication_role = replica"))
            c.execute(text(ROW), {**row, "u": "https://whatsapp.com/channel/0029VaMigration01"})
        with admin_engine.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))
            c.execute(text(ROW), row)
        with pytest.raises(DBAPIError, match="YOUTUBE_RELEASES_PRESENT"):
            _alembic("downgrade", PARENT)
        with admin_engine.connect() as c:
            assert c.execute(text(RLS)).scalar()  # a refused downgrade leaves the walls as they were
    finally:
        with admin_engine.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))
            c.execute(text("DELETE FROM manual_releases"))
        bootstrap.migrate(settings)
