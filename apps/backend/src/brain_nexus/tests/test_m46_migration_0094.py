"""Migration 0094 (plain names for what visits brought; throwaway database): down and up again with rows in the tables. Nothing but names
changes: the rows, the walls, the policies, the triggers and the rights are the same before and after, and the old names come back whole."""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.infra import bootstrap
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

REV, PARENT = "0094_result_names", "0094_result_names-1"
NEW, OLD = ("measured_accounts", "visit_events", "unknown_results"), ("callback_accounts", "conversion_events", "unknown_results")
WORDS = ("callback_accounts", "conversion_events", "provider_account", "provider_event", "reverses", "consent_ref")
NAMES = ("SELECT 'c' AS what, conname AS name, pg_get_constraintdef(oid) AS body FROM pg_constraint WHERE conrelid = to_regclass(:t) UNION ALL SELECT 'i', i.relname,"
         " pg_get_indexdef(i.oid) FROM pg_index x JOIN pg_class i ON i.oid = x.indexrelid WHERE x.indrelid = to_regclass(:t) UNION ALL SELECT 't', tgname,"
         " pg_get_triggerdef(oid) FROM pg_trigger WHERE tgrelid = to_regclass(:t) AND NOT tgisinternal UNION ALL SELECT 'p', polname, pg_get_expr(polqual, polrelid)"
         " FROM pg_policy WHERE polrelid = to_regclass(:t) UNION ALL SELECT 'a', attname, format_type(atttypid, atttypmod) FROM pg_attribute WHERE"
         " attrelid = to_regclass(:t) AND attnum > 0 UNION ALL SELECT 'g', grantee, privilege_type FROM information_schema.role_table_grants WHERE table_name = :t"
         " UNION ALL SELECT 'w', relrowsecurity::text, relforcerowsecurity::text FROM pg_class WHERE oid = to_regclass(:t) UNION ALL SELECT 'r', rule, what"
         " FROM privacy_rules WHERE table_name = :t ORDER BY 1, 2, 3")
H = "repeat('0', 64)"
EVENT = ("INSERT INTO conversion_events (event_id, tenant_id, brand_id, journey, journey_entry_id, job_id, destination, consent_ref, recorded_via, provider,"
         " provider_account, provider_event, visit, kind, reverses, occurred_at, synthetic, recorded_by, body_sha256) VALUES (CAST(:i AS uuid), 't', 'b', 'j',"
         f" gen_random_uuid(), gen_random_uuid(), 'https://a.example', 'c', 'callback', 'p', 'a', :k, 'visit-one', :k, CAST(:r AS uuid), now(), false, 'x', {H})")
ONE, TWO = "00000000-0000-4000-8000-000000000001", "00000000-0000-4000-8000-000000000002"


def test_only_names_change_and_they_all_come_back(settings, admin_engine):
    def look(tables):
        with admin_engine.connect() as c:
            return [[tuple(r) for r in c.execute(text(NAMES), {"t": t})] for t in tables]

    def rows(sql):
        with admin_engine.connect() as c:
            return [tuple(r) for r in c.execute(text(sql))]

    def shape(seen):
        return [sorted((k, len([r for r in t if r[0] == k])) for k in {r[0] for r in t}) for t in seen]

    drop_m44_rows(admin_engine)
    try:
        _alembic("downgrade", PARENT)
        before = look(OLD)
        with admin_engine.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))
            c.execute(text("INSERT INTO callback_accounts (provider, provider_account, tenant_id, brand_id) VALUES ('p1', 'a', 't', 'b')"))
            for i, k, r in ((ONE, "conversion", None), (TWO, "reversal", ONE)):
                c.execute(text(EVENT), {"i": i, "k": k, "r": r})
        _alembic("upgrade", REV)
        after = look(NEW)
        # the unique key over (provider, account_name, …) is called "…_provider_account_name_…": two new words, not the old one
        left = [(name, body) for t in after for what, name, body in t if what in "ciat" and any(
            w in f"{name} {body}".replace("provider_account_name", "") for w in WORDS)]
        assert left == [] and shape(after) == shape(before)
        assert rows("SELECT account_name, brand_id FROM measured_accounts") == [("a", "b")]
        assert rows("SELECT report_key, consent_entry, takes_back::text FROM visit_events ORDER BY event_id") == [("conversion", "c", None), ("reversal", "c", ONE)]
        assert all(("w", "true", "true") in t and ("p", "access_scope") in [r[:2] for r in t] and any(r[0] == "r" for r in t) for t in after)
        assert rows("SELECT relrowsecurity AND relforcerowsecurity FROM pg_class WHERE relname = 'privacy_rules'") == [(True,)]
        for sql in ("UPDATE visit_events SET kind='click'", "DELETE FROM visit_events", "DELETE FROM measured_accounts", "TRUNCATE measured_accounts"):
            with pytest.raises(DBAPIError), admin_engine.begin() as c:
                c.execute(text(sql))
        _alembic("downgrade", PARENT)  # also with rows in it
        assert look(OLD) == before and rows("SELECT count(*) FROM conversion_events") == [(2,)]
    finally:
        drop_m44_rows(admin_engine)
        bootstrap.migrate(settings)
