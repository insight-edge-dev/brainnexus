"""Migration 0138 (topic queue; throwaway database): the lists that automations had are carried over without loss, down and up give the same table with the
walls between clients, and nothing that a person or the program added is dropped."""

from __future__ import annotations

import json
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.infra import bootstrap
from brain_nexus.publishing.calendar import topic_key
from brain_nexus.tests import test_m45_migration_0087 as before
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

REV = "0138_topic_queue"
T, B = "m48-mig-client", "m48-mig-brand"
SHAPE = """SELECT (SELECT relrowsecurity AND relforcerowsecurity FROM pg_class WHERE oid = to_regclass('topic_queue')),
                  (SELECT count(*) FROM pg_trigger WHERE tgrelid = to_regclass('topic_queue') AND NOT tgisinternal),
                  (SELECT count(*) FROM pg_trigger WHERE tgname = 'topic_queue_follow_run'), (SELECT rule FROM privacy_rules WHERE table_name = 'topic_queue'),
                  (SELECT count(*) FROM information_schema.columns WHERE table_name = 'automations' AND column_name LIKE 'topic_level%'),
                  (SELECT count(*) FROM pg_class WHERE relname IN ('automations', 'automation_versions', 'brands', 'privacy_rules') AND relforcerowsecurity)"""
THERE = (True, 3, 1, "ERASE", 3, 4)
LISTED = ["Feeding a starter", "  Folding   the dough ", "folding the dough", "How to store rye bread", "रोटी का आटा"]


def _automation(c, name: str, settings: dict, *, state: str = "APPROVED", status: str = "active") -> str:
    aid = str(uuid.uuid4())
    c.execute(text("INSERT INTO automations (automation_id, tenant_id, brand_id, name, template_id, status, latest_version, approved_version, created_by) VALUES"
                   " (:a, :t, :b, :n, 'whatsapp_educational', :s, 1, :v, 'writer')"),
              {"a": aid, "t": T, "b": B, "n": name, "s": status, "v": 1 if state == "APPROVED" else None})
    c.execute(text("INSERT INTO automation_versions (automation_id, tenant_id, version, state, definition, definition_sha256, created_by, approved_by, approved_at) VALUES"
                   " (:a, :t, 1, :s, CAST(:d AS jsonb), :h, 'writer', :ok, CASE WHEN CAST(:ok AS text) IS NULL THEN NULL ELSE now() END)"),
              {"a": aid, "t": T, "s": state, "d": json.dumps({"settings": settings}), "h": "0" * 64, "ok": "approver" if state == "APPROVED" else None})
    return aid


def test_lists_are_carried_over_and_nothing_added_is_dropped(settings, admin_engine, monkeypatch):
    monkeypatch.setattr(before, "REV", REV)
    parent = before._parent()

    def shape():
        with admin_engine.connect() as c:
            return tuple(c.execute(text(SHAPE)).one())

    drop_m44_rows(admin_engine)
    try:
        assert shape() == THERE
        _alembic("downgrade", parent)
        assert shape() == (None, 0, 0, None, 0, 4)
        with admin_engine.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))
            c.execute(text("INSERT INTO tenants (tenant_id, name) VALUES (:t, 'x') ON CONFLICT DO NOTHING"), {"t": T})
            c.execute(text("INSERT INTO brands (brand_id, tenant_id, name) VALUES (:b, :t, 'x') ON CONFLICT DO NOTHING"), {"b": B, "t": T})
            old = _automation(c, "Old list", {"content_format": "whatsapp_text", "topic_rotation": LISTED})
            twenty = _automation(c, "Twenty", {"content_format": "youtube_short", "language": "hi-IN", "topic_rotation": [f"Loaf number{n}" for n in range(20)]}, status="paused")
            for name, s, kw in (("Themes", {"content_format": "whatsapp_text", "topic_source": "knowledge", "topic_rotation": ["Bread at home"]}, {}),
                                ("Draft", {"content_format": "whatsapp_text", "topic_rotation": ["Not approved yet"]}, {"state": "DRAFT"}),
                                ("Gone", {"content_format": "whatsapp_text", "topic_rotation": ["Archived long ago"]}, {"status": "archived"}),
                                ("One", {"content_format": "whatsapp_text", "topic_hint": "A single subject"}, {})):
                _automation(c, name, s, **kw)
        _alembic("upgrade", REV)
        assert shape() == THERE
        with admin_engine.begin() as c:
            c.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": T})
            rows = [dict(r) for r in c.execute(text("SELECT * FROM topic_queue WHERE tenant_id=:t ORDER BY position"), {"t": T}).mappings()]
            mine = [r for r in rows if str(r["automation_id"]) == old]
            assert [r["subject"] for r in mine] == ["Feeding a starter", "Folding the dough", "How to store rye bread", "रोटी का आटा"]  # in order, one of the two alike
            assert all((r["state"], r["source"], r["proposed_by"], r["decided_by"], r["pipeline"], r["language"]) == ("approved", "list", "writer", "approver", "whatsapp", "en") for r in mine)
            assert all(r["topic_key"] == topic_key(r["subject"]) for r in rows)  # the comparison of the program
            more = [r for r in rows if str(r["automation_id"]) == twenty]
            assert len(more) == 20 and {(r["pipeline"], r["language"]) for r in more} == {("shorts", "hi")} and len(rows) == 24
            assert c.execute(text("SELECT definition->'settings'->'topic_rotation' FROM automation_versions WHERE automation_id=CAST(:a AS uuid)"), {"a": old}).scalar() == LISTED
        _alembic("downgrade", parent)  # carried lists are still in their versions: nothing is lost
        assert shape() == (None, 0, 0, None, 0, 4)
        _alembic("upgrade", REV)
        with admin_engine.begin() as c:
            c.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": T})
            assert c.execute(text("SELECT count(*) FROM topic_queue WHERE tenant_id=:t"), {"t": T}).scalar() == 24
            c.execute(text("INSERT INTO topic_queue (tenant_id, brand_id, subject, topic_key, language, source, proposed_by) VALUES (:t, :b, 'Added by hand', 'added hand', 'en', 'person', 'writer')"),
                      {"t": T, "b": B})
        with pytest.raises(DBAPIError, match="TOPICS_PRESENT"):
            _alembic("downgrade", parent)
        assert shape() == THERE  # a refused downgrade changes nothing
    finally:
        with admin_engine.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))
            for t in ("topic_queue", "automation_versions", "automations", "brands", "tenants"):
                if c.execute(text("SELECT to_regclass(:t)"), {"t": t}).scalar() is not None:
                    c.execute(text(f"DELETE FROM {t} WHERE tenant_id=:t"), {"t": T})
        drop_m44_rows(admin_engine)
        bootstrap.migrate(settings)
