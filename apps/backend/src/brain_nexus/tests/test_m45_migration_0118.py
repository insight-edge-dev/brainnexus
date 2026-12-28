"""Migration 0118 (the deletion of a client reaches every record; throwaway database): every table with the rule ERASE is open to the running
deletion of exactly one client and to nothing else; the other places that delete rows can delete them; down and up again leave the same."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

import brain_nexus
from brain_nexus.config.settings import APP_ROLE, OWNER_ROLE
from brain_nexus.infra import bootstrap
from brain_nexus.tests.m44_support import drop_m44_rows, forget_ai_use
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

REV = "0118_deletion_reaches"
NAMES = {"privacy_erase_sees": "SELECT", "privacy_erase_takes": "DELETE"}
ERASED = ("SELECT c.relname FROM pg_class c JOIN privacy_rules p ON p.table_name = c.relname AND p.rule = 'ERASE' JOIN pg_attribute a ON a.attrelid = c.oid"
          " AND a.attname = 'tenant_id' AND NOT a.attisdropped WHERE c.relnamespace = 'public'::regnamespace AND c.relrowsecurity ORDER BY 1")
POLICIES = "SELECT tablename, policyname, cmd, roles::text, qual, permissive FROM pg_policies WHERE schemaname = 'public'"


def ours(c) -> list[tuple]:
    return [tuple(r) for r in c.execute(text(POLICIES + " AND policyname LIKE 'privacy\\_erase\\_%' ORDER BY 1, 2"))]


def test_every_table_that_is_erased_is_open_to_the_running_deletion_only(admin_engine):
    """The tables come from ``privacy_rules``: one that a later migration adds must end with ``SELECT privacy_reach()``."""
    with admin_engine.connect() as c:
        tables, found = c.execute(text(ERASED)).scalars().all(), ours(c)
        kept = set(c.execute(text("SELECT table_name FROM privacy_rules WHERE rule = 'KEEP'")).scalars())
        narrowing = c.execute(text(POLICIES + " AND permissive = 'RESTRICTIVE' AND cmd IN ('ALL', 'DELETE')")).all()
    assert len(tables) > 60 and {"knowledge_entries", "client_taxonomy_authorizations", "knowledge_promotions", "client_intelligence_items"} <= set(tables)
    assert {(t, n, cmd) for t, n, cmd, *_ in found} == {(t, n, cmd) for t in tables for n, cmd in NAMES.items()}
    for t, name, _cmd, roles, qual, kind in found:  # for the owner role, one client, and while the deletion runs
        assert roles == "{" + OWNER_ROLE + "}" and kind == "PERMISSIVE", (t, name, roles)
        assert "tenant_id = current_setting('app.tenant_id'" in qual and "current_setting('app.privacy_erase'" in qual and " AND " in qual and " OR " not in qual, qual
    assert not {t for t, *_ in found} & kept and "audit_log" in kept and narrowing == []


def test_no_table_can_be_forgotten_by_a_later_migration(admin_engine):
    """Read past row security, so also a table whose rows the application is not shown: with ``tenant_id`` it needs a rule; to be erased it needs
    ``tenant_id``; and one that names no client at all is on this list only after somebody looked whether data of clients is in it."""
    about_nobody = {"alembic_version", "users", "kill_switches", "privacy_rules", "subscription_plans", "restore_marks"}
    with admin_engine.connect() as c:
        rules = dict(c.execute(text("SELECT table_name, rule FROM privacy_rules")).tuples().all())
        tables = dict(c.execute(text("SELECT c.relname, EXISTS (SELECT 1 FROM pg_attribute a WHERE a.attrelid = c.oid AND a.attname = 'tenant_id' AND NOT a.attisdropped)"
                                     " FROM pg_class c WHERE c.relnamespace = 'public'::regnamespace AND c.relkind IN ('r', 'p') AND NOT c.relispartition")).tuples().all())
    assert {t for t, client in tables.items() if client and t not in rules} == set()
    assert {t for t, rule in rules.items() if rule == "ERASE" and not tables.get(t, True)} == set()
    assert {t for t, client in tables.items() if not client and t not in rules} <= about_nobody


def test_the_switch_gives_the_application_nothing(admin_engine):
    """It is a setting anybody can set; the policies are not for the application's role."""
    with admin_engine.connect() as c:
        rows = c.execute(text("SELECT table_name, has_table_privilege(:r, table_name, 'DELETE') FROM privacy_rules JOIN information_schema.tables USING (table_name)"
                              " WHERE table_schema = 'public' AND table_name IN ('knowledge_entries', 'knowledge_entry_versions', 'client_taxonomy_authorizations')"),
                         {"r": APP_ROLE}).all()
        assert len(rows) == 3 and not [t for t, may in rows if may]
        assert not c.execute(text("SELECT has_function_privilege(:r, 'privacy_reach()', 'EXECUTE')"), {"r": APP_ROLE}).scalar_one()
        c.execute(text(f'SET LOCAL ROLE "{APP_ROLE}"'))
        c.execute(text("SELECT set_config('app.tenant_id', 't-0118', true), set_config('app.brand_id', '', true), set_config('app.privacy_erase', 'on', true)"))
        with pytest.raises(DBAPIError, match="permission denied"):
            c.execute(text("DELETE FROM knowledge_entries"))


def test_without_the_switch_the_owner_deletes_nothing_and_with_it_one_client_only(admin_engine):
    entry = ("INSERT INTO knowledge_entries (tenant_id, level, kind, title, owner, permission_basis, created_by) VALUES (:t, 'client', 'text', 'x', 'x', 'licensed', 'x')")
    with admin_engine.connect() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        for t in ("t-0118-a", "t-0118-b"):
            c.execute(text(entry), {"t": t})
        c.execute(text(f'SET LOCAL ROLE "{OWNER_ROLE}"'))
        c.execute(text("SELECT set_config('app.tenant_id', 't-0118-a', true), set_config('app.brand_id', '', true)"))
        gone = lambda: c.execute(text("DELETE FROM knowledge_entries WHERE tenant_id LIKE 't-0118-%'")).rowcount  # noqa: E731
        assert gone() == 0  # this was the defect: no error, no record
        c.execute(text("SELECT set_config('app.privacy_erase', 'on', true)"))
        assert gone() == 1
        c.execute(text("SELECT set_config('app.privacy_erase', '', true)"))
        c.execute(text("RESET ROLE"))
        assert c.execute(text("SELECT tenant_id FROM knowledge_entries WHERE tenant_id LIKE 't-0118-%'")).scalars().all() == ["t-0118-b"]
        c.rollback()


def test_every_other_place_that_deletes_rows_has_a_policy_for_it(admin_engine):
    """The same trap for the application's own deletions (search figures, raw research, vectors, favourites): read from the source, so a new one counts."""
    root = Path(brain_nexus.__file__).parent
    named = {m for f in root.rglob("*.py") if "tests" not in f.parts for m in re.findall(r"DELETE FROM ([a-z_]+) ", f.read_text(encoding="utf-8"))}
    by_owner = {"brain_execution_events", "media_job_events", "video_job_events"}  # event_keeping_clear (0119) runs as the owner
    assert {"research_raw_evidence", "search_observations", "semantic_vectors", "content_index"} <= named
    with admin_engine.connect() as c:
        walls = set(c.execute(text("SELECT relname FROM pg_class WHERE relnamespace = 'public'::regnamespace AND relkind = 'r' AND relrowsecurity")).scalars())
        may = {(t, role) for t, name, cmd, roles, _q, kind in c.execute(text(POLICIES)).all() if cmd in ("ALL", "DELETE") and kind == "PERMISSIVE"
               and name not in NAMES for role in roles.strip("{}").split(",")}
    can = lambda t, role: bool({(t, "public"), (t, role)} & may)  # noqa: E731
    assert [t for t in sorted(named & walls) if not can(t, APP_ROLE)] == []
    assert [t for t in sorted(by_owner) if not can(t, OWNER_ROLE)] == []


def test_down_and_up_again(settings, admin_engine):
    body = "SELECT pg_get_functiondef('privacy_erase(uuid, text, boolean)'::regprocedure)"
    drop_m44_rows(admin_engine)
    with admin_engine.begin() as c:
        forget_ai_use(c)
    with admin_engine.connect() as c:
        now, there = c.execute(text(body)).scalar_one(), ours(c)
    try:
        _alembic("downgrade", REV + "-1")
        with admin_engine.connect() as c:
            assert ours(c) == [] and "app.privacy_erase" not in c.execute(text(body)).scalar_one()
            assert c.execute(text("SELECT to_regproc('privacy_reach')")).scalar_one() is None
        _alembic("upgrade", REV)
        with admin_engine.connect() as c:
            tables = set(c.execute(text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")).scalars())
            assert c.execute(text(body)).scalar_one() == now and ours(c) == [r for r in there if r[0] in tables]  # tables of later migrations are not there yet
    finally:
        bootstrap.migrate(settings)
    with admin_engine.connect() as c:
        assert c.execute(text(body)).scalar_one() == now and ours(c) == there
