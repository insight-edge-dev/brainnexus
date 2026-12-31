"""Migration 0137 (Telegram and Facebook; throwaway database): down gives back what was there before, up again sets it, and no record of a
connection or of a send is ever dropped. The database itself refuses a second post for one job."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.infra import bootstrap
from brain_nexus.tests import test_m45_migration_0087 as before
from brain_nexus.tests.m44_support import CHANNELS, drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

REV = "0137_telegram_facebook"
SHAPE = """SELECT (SELECT string_agg(conname || ' ' || pg_get_constraintdef(oid), E'\\n' ORDER BY conname, oid) FROM pg_constraint
                    WHERE conrelid IN ('manual_releases'::regclass, 'media_rights_decisions'::regclass)),
                  publishing_route('youtube')::text, publishing_route('whatsapp')::text, publishing_route('telegram') IS NOT NULL,
                  publishing_route('facebook') IS NOT NULL"""
CLOSED = ("instagram", "x", "website", "google_seo")


def test_round_trip_and_a_kept_record(settings, admin_engine, monkeypatch):
    monkeypatch.setattr(before, "REV", REV)
    parent = before._parent()

    def shape():
        with admin_engine.connect() as c:
            return tuple(c.execute(text(SHAPE)).one())

    def there() -> int:
        with admin_engine.connect() as c:
            return c.execute(text("SELECT count(*) FROM pg_tables WHERE tablename = ANY(:t)"), {"t": list(CHANNELS)}).scalar_one()

    drop_m44_rows(admin_engine)
    try:
        after = shape()
        assert there() == 4 and after[3:] == (True, True)
        with admin_engine.connect() as c:
            assert all(c.execute(text("SELECT publishing_route(:p) IS NULL"), {"p": p}).scalar() for p in CLOSED)
        _alembic("downgrade", parent)
        old = shape()
        assert there() == 0 and old[3:] == (False, False) and old[1:3] == after[1:3] and not any(w in old[0] for w in ("telegram", "facebook"))
        _alembic("upgrade", REV)
        assert shape() == after and there() == 4
        with admin_engine.begin() as c:
            assert dict(c.execute(text("SELECT table_name, rule FROM privacy_rules WHERE table_name = ANY(:t)"), {"t": list(CHANNELS)}).all()) == {
                "channel_readings": "ERASE", "channel_oauth_sessions": "ERASE", "channel_connections": "ERASE", "channel_sends": "KEEP"}
            assert set(c.execute(text("SELECT tablename FROM pg_policies WHERE policyname='privacy_erase_takes' AND tablename = ANY(:t)"),
                                 {"t": list(CHANNELS)}).scalars()) == set(CHANNELS) - {"channel_sends"}  # the deletion of a client reaches them
            c.execute(text("SET LOCAL session_replication_role = replica"))
            c.execute(text("INSERT INTO channel_connections (connection_id, tenant_id, brand_id, account_id, platform, external_id, operator_id, status, granted,"
                           " token_ref, synthetic, transport, connected_by) VALUES (:i, 't', 'b', 'a', 'telegram', '-1001234567890', '1', 'connected', '{}',"
                           " 'vault://bn/t/telegram/x', true, 'mock', 'u')"), {"i": uuid.uuid4()})
        with pytest.raises(DBAPIError, match="TELEGRAM_FACEBOOK_PRESENT"):
            _alembic("downgrade", parent)
        assert shape() == after and there() == 4
    finally:
        drop_m44_rows(admin_engine)
        bootstrap.migrate(settings)
