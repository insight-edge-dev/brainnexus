"""Migration 0112 (what is held after a restore; throwaway database): down and up again leave the same tables and rules, the application
can neither set nor change a hold, clients and brands stay apart, and going back is refused while a hold is recorded."""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.infra import bootstrap
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

REV, T, OTHER, BR, BR2 = "0112_restore_holds", "tenant-m45-0112", "tenant-m45-0112b", "brand-m45-0112", "brand-m45-0112b"
TABLES = ("restore_hold_decisions", "restore_holds", "restore_marks")
DECIDE = ("INSERT INTO restore_hold_decisions (hold_id, tenant_id, brand_id, decision, compared, decided_by, human)"
          " SELECT hold_id, tenant_id, brand_id, 'release', :c, 'a-person', :h FROM restore_holds WHERE ref=:r")


def state(engine) -> dict[str, tuple]:
    out = {}
    with engine.connect() as c:
        for t in TABLES:
            a = {"t": t}
            out[t] = (
                c.execute(text("SELECT string_agg(conname || ' ' || pg_get_constraintdef(oid), '|' ORDER BY conname) FROM pg_constraint WHERE conrelid = to_regclass(:t)"), a).scalar(),
                c.execute(text("SELECT string_agg(policyname || ' ' || permissive || ' ' || coalesce(qual, ''), '|' ORDER BY policyname) FROM pg_policies WHERE tablename = :t AND policyname NOT LIKE 'privacy_erase_%'"), a).scalar(),
                c.execute(text("SELECT string_agg(grantee || ' ' || privilege_type || ' ' || column_name, '|' ORDER BY grantee, privilege_type, column_name)"
                               " FROM information_schema.column_privileges WHERE table_name = :t"), a).scalar(),
                c.execute(text("SELECT string_agg(tgname, '|' ORDER BY tgname) FROM pg_trigger WHERE tgrelid = to_regclass(:t) AND NOT tgisinternal"), a).scalar(),
                c.execute(text("SELECT relrowsecurity AND relforcerowsecurity FROM pg_class WHERE oid = to_regclass(:t)"), a).scalar())
        out["looks_up"] = c.execute(text("SELECT prosrc FROM pg_proc WHERE proname = 'publication_jobs_to_look_up'")).scalar_one()
        out["privacy"] = c.execute(text("SELECT count(*) FROM privacy_rules WHERE table_name LIKE 'restore_hold%'")).scalar_one()
    return out


def known(engine) -> str:
    with engine.connect() as c:
        return c.execute(text("SELECT restore_state()")).scalar_one()


def drop(engine) -> None:
    with engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        for t in TABLES[:2]:
            if c.execute(text("SELECT to_regclass(:t)"), {"t": t}).scalar():
                c.execute(text(f"DELETE FROM {t}"))


def held(engine) -> None:
    """One post of each of two brands, and the orders of the whole client."""
    with engine.begin() as c:
        c.execute(text("INSERT INTO tenants (tenant_id, name) VALUES (:t, :t), (:o, :o) ON CONFLICT DO NOTHING"), {"t": T, "o": OTHER})
        c.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": T})
        c.execute(text("INSERT INTO brands (brand_id, tenant_id, name) VALUES (:b, :t, :b), (:b2, :t, :b2) ON CONFLICT DO NOTHING"), {"t": T, "b": BR, "b2": BR2})
        c.execute(text("INSERT INTO restore_holds (tenant_id, brand_id, mark_id, kind, ref) SELECT :t, x.b, (SELECT mark_id FROM restore_marks LIMIT 1), x.k, x.r"
                       " FROM (VALUES (:b, 'publication', 'one'), (:b2, 'publication', 'two'), (NULL, 'orders', 'orders')) x (b, k, r)"), {"t": T, "b": BR, "b2": BR2})


def test_round_trip_and_refusal(settings, admin_engine):
    drop_m44_rows(admin_engine)
    drop(admin_engine)
    up = state(admin_engine)
    assert all(up[t][0] and up[t][3] for t in TABLES) and [up[t][4] for t in TABLES] == [True, True, False]  # the marks hold nothing of a client
    assert "RESTORED" in up["looks_up"] and up["privacy"] == 2 and known(admin_engine) == "known"
    try:
        _alembic("downgrade", REV + "-1")
        down = state(admin_engine)
        assert [down[t][0] for t in TABLES] == [None] * 3 and "RESTORED" not in down["looks_up"] and down["privacy"] == 0
        _alembic("upgrade", REV)
        assert state(admin_engine) == up and known(admin_engine) == "known"
        held(admin_engine)
        with pytest.raises(DBAPIError, match="RESTORE_HOLDS_PRESENT"):
            _alembic("downgrade", REV + "-1")
        assert state(admin_engine) == up  # nothing changed by the refusal
    finally:
        drop(admin_engine)
        bootstrap.migrate(settings)


def test_the_tables_protect_themselves(db, admin_engine):
    drop(admin_engine)
    try:
        held(admin_engine)
        with db.scoped(T) as c:
            assert sorted(c.execute(text("SELECT ref FROM restore_holds")).scalars()) == ["one", "orders", "two"]
        with db.scoped(T, BR) as c:  # who works for one brand sees its own and what counts for the whole client
            assert sorted(c.execute(text("SELECT ref FROM restore_holds")).scalars()) == ["one", "orders"]
        with db.scoped(OTHER) as c:
            assert c.execute(text("SELECT count(*) FROM restore_holds")).scalar_one() == 0
            assert c.execute(text(DECIDE), {"r": "one", "c": "looked there", "h": True}).rowcount == 0
        for q in ("INSERT INTO restore_holds (tenant_id, mark_id, kind, ref) VALUES ('tenant-m45-0112', gen_random_uuid(), 'orders', 'x')", "DELETE FROM restore_holds",
                  "UPDATE restore_holds SET ref='x'", "INSERT INTO restore_marks (kind) VALUES ('restored')", "SELECT 1 FROM restore_marks", "TRUNCATE restore_holds"):
            with pytest.raises(DBAPIError, match="permission denied"), db.scoped(T) as c:  # the application can neither set nor lift one
                c.execute(text(q))
        for bad in ({"c": "looked there", "h": False}, {"c": "  ", "h": True}):
            with pytest.raises(DBAPIError, match="check constraint"), db.scoped(T) as c:
                c.execute(text(DECIDE), {"r": "one", **bad})
        with db.scoped(T) as c:
            assert c.execute(text(DECIDE), {"r": "one", "c": "looked there", "h": True}).rowcount == 1
        with pytest.raises(DBAPIError, match="restore_hold_decisions_pkey"), db.scoped(T) as c:  # once
            c.execute(text(DECIDE), {"r": "one", "c": "looked again", "h": True})
        for q in ("UPDATE restore_hold_decisions SET compared='something else'", "DELETE FROM restore_hold_decisions", "UPDATE restore_holds SET ref='x'",
                  "DELETE FROM restore_marks"):
            with pytest.raises(DBAPIError), admin_engine.begin() as c:  # append-only for everybody
                c.execute(text(q))
    finally:
        drop(admin_engine)
