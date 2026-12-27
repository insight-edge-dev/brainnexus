"""Migration 0086 (quiet hours, results of unknown origin, qualified visits, videos made public; throwaway database): down, up again,
and the refusal while any one of these facts is recorded."""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.infra import bootstrap
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

REV, PARENT = "0086_publishing_facts", "0086_publishing_facts-1"
WALLS = ("SELECT count(*) FROM pg_class WHERE relrowsecurity AND relforcerowsecurity AND relname IN ('registry_entries', 'conversion_events',"
         " 'channel_schedule_config', 'privacy_rules', 'unknown_results')")
RULE = "SELECT rule FROM privacy_rules WHERE table_name = 'unknown_results'"
H = "repeat('0', 64)"
ENTRY = ("INSERT INTO registry_entries (entry_id, tenant_id, brand_id, registry, subject_key, action, author_id, author_role, author_human,"
         f" synthetic, entry_sha256) VALUES (gen_random_uuid(), 't', 'b', '{{}}', 'x', 'RECORD', 'a', 'publisher', true, false, {H})")
CONFIG = ("INSERT INTO channel_schedule_config (tenant_id, brand_id, channel_id, platform, timezone, posts_per_week, slots, updated_by, quiet_from,"
          " quiet_to) VALUES ('t', 'm45-0086', 'c', 'whatsapp', 'UTC', 1, '{{10:00}}', 'x', {}, {})")
UNKNOWN = ("INSERT INTO unknown_results (result_id, tenant_id, brand_id, kind, recorded_via, provider, provider_account, provider_event, occurred_at,"
           f" recorded_by, evidence_ref, body_sha256) VALUES (gen_random_uuid(), 't', 'b', 'conversion', '{{}}', 'p', 'a', 'e', now(), 'x', {{}}, {H})")


def test_round_trip_and_every_refusal(settings, admin_engine):
    def one(sql):
        with admin_engine.connect() as c:
            return c.execute(text(sql)).scalar()

    def add(sql):
        with admin_engine.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))
            c.execute(text(sql))

    def clean():
        drop_m44_rows(admin_engine)
        with admin_engine.begin() as c:
            c.execute(text("DELETE FROM channel_schedule_config WHERE brand_id = 'm45-0086'"))

    clean()
    try:
        _alembic("downgrade", PARENT)
        assert one("SELECT to_regclass('unknown_results')") is None and one(RULE) is None and one(WALLS) == 4
        for old in (ENTRY.format("visit_rule"), ENTRY.format("made_public")):
            with pytest.raises(DBAPIError):
                add(old)
        _alembic("upgrade", REV)
        assert one(WALLS) == 5 and one(RULE) == "ERASE"
        for wrong in (CONFIG.format("'22:00'", "NULL"), CONFIG.format("'22:00'", "'22:00'"), CONFIG.format("'25:00'", "'07:00'"),
                      UNKNOWN.format("person", "NULL"), UNKNOWN.format("callback", "'seen'")):
            with pytest.raises(DBAPIError):
                add(wrong)
        for fact in (ENTRY.format("visit_rule"), ENTRY.format("made_public"), CONFIG.format("'22:00'", "'07:00'"), UNKNOWN.format("callback", "NULL")):
            add(fact)
            with pytest.raises(DBAPIError, match="PUBLISHING_FACTS_PRESENT"):
                _alembic("downgrade", PARENT)
            assert one(WALLS) == 5
            clean()
        add(CONFIG.format("NULL", "NULL"))  # a channel without quiet hours holds nothing back
        _alembic("downgrade", PARENT)
        assert one("SELECT count(*) FROM channel_schedule_config WHERE brand_id = 'm45-0086'") == 1
    finally:
        clean()
        bootstrap.migrate(settings)
