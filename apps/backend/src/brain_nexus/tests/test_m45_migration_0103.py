"""Migration 0103 (what a key may do, its use, addresses and messages; throwaway database): down and up again leave the same tables and
rules, the tables protect themselves, and going back is refused while an address or a wider key exists."""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.infra import bootstrap
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

REV, T, OTHER = "0103_interface_messages", "tenant-m45-0103", "tenant-m45-0103b"
TABLES = ("interface_messages", "interface_targets", "interface_key_days", "interface_keys")


def state(engine) -> dict[str, tuple]:
    out = {}
    with engine.connect() as c:
        for t in TABLES:
            a = {"t": t}
            out[t] = (
                c.execute(text("SELECT string_agg(conname || ' ' || pg_get_constraintdef(oid), '|' ORDER BY conname) FROM pg_constraint WHERE conrelid = to_regclass(:t)"), a).scalar(),
                c.execute(text("SELECT string_agg(policyname || ' ' || permissive || ' ' || coalesce(qual, ''), '|' ORDER BY policyname) FROM pg_policies WHERE tablename = :t AND policyname NOT LIKE 'privacy_erase_%'"), a).scalar(),
                c.execute(text("SELECT string_agg(privilege_type || ' ' || column_name, '|' ORDER BY privilege_type, column_name) FROM information_schema.column_privileges"
                               " WHERE table_name = :t"), a).scalar(),
                c.execute(text("SELECT relrowsecurity AND relforcerowsecurity FROM pg_class WHERE oid = to_regclass(:t)"), a).scalar())
    return out


def rules(engine) -> int:
    with engine.connect() as c:
        return c.execute(text("SELECT count(*) FROM privacy_rules WHERE table_name = ANY(:t)"), {"t": list(TABLES)}).scalar_one()


def drop(engine) -> None:
    with engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        for t in TABLES:
            if c.execute(text("SELECT to_regclass(:t)"), {"t": t}).scalar():
                c.execute(text(f"DELETE FROM {t}"))


def run(engine, q: str) -> None:
    with engine.begin() as c:
        c.execute(text("INSERT INTO tenants (tenant_id, name) VALUES (:t, :t), (:o, :o) ON CONFLICT DO NOTHING"), {"t": T, "o": OTHER})
        c.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": T})
        c.execute(text(q), {"t": T})


KEY = ("INSERT INTO interface_keys (tenant_id, name, secret_sha256, per_minute, may, expires_at, created_by) VALUES (:t, 'Example', repeat('a', 64), 5, {may},"
       " now() + interval '5 days', 'x')")
TARGET = "INSERT INTO interface_targets (tenant_id, name, address, asked_by) VALUES (:t, 'Example', '{to}', 'x')"
ALLOW = "UPDATE interface_targets SET state='allowed', decided_by='o', decided_person='Example Person', decided_reason='their own shop', decided_at=now(), cursor_at=now()"


def test_round_trip_and_refusal(settings, admin_engine):
    drop_m44_rows(admin_engine)  # the way down passes 0102, which refuses while another file's judgements exist
    drop(admin_engine)
    up = state(admin_engine)
    assert all(v[0] and v[1] and v[3] is True for v in up.values()) and rules(admin_engine) == 4
    try:
        run(admin_engine, KEY.format(may="ARRAY['pieces']"))
        _alembic("downgrade", REV + "-1")  # a key as it was before is no reason to refuse
        assert [state(admin_engine)[t][0] for t in TABLES[:3]] == [None] * 3 and rules(admin_engine) == 1
        _alembic("upgrade", REV)
        assert state(admin_engine) == up and rules(admin_engine) == 4
        with admin_engine.connect() as c:
            assert c.execute(text("SELECT may FROM interface_keys")).scalars().all() == [["pieces"]]
        drop(admin_engine)
        for q in (KEY.format(may="ARRAY['pieces', 'ask']"), TARGET.format(to="https://a.example/")):
            run(admin_engine, q)
            with pytest.raises(DBAPIError, match="TARGETS_PRESENT"):
                _alembic("downgrade", REV + "-1")
            assert state(admin_engine) == up  # nothing changed by the refusal
            drop(admin_engine)
    finally:
        drop(admin_engine)
        bootstrap.migrate(settings)


def test_the_tables_protect_themselves(db, admin_engine):
    drop(admin_engine)
    try:
        for bad in ("http://a.example/", "https://a.example:99/", "https://a.example/?x=1", "https://u@a.example/"):
            with pytest.raises(DBAPIError):
                run(admin_engine, TARGET.format(to=bad))
        for bad in ("ARRAY[]::text[]", "ARRAY['publish']"):
            with pytest.raises(DBAPIError):
                run(admin_engine, KEY.format(may=bad))
        with pytest.raises(DBAPIError, match="starts as a question"):
            run(admin_engine, "INSERT INTO interface_targets (tenant_id, name, address, asked_by, state, decided_by, decided_person, decided_reason, decided_at, cursor_at)"
                              " VALUES (:t, 'Example', 'https://a.example/', 'x', 'allowed', 'o', 'Example Person', 'their own', now(), now())")
        run(admin_engine, KEY.format(may="ARRAY['pieces']"))
        with pytest.raises(DBAPIError):
            run(admin_engine, "UPDATE interface_keys SET may=ARRAY['pieces', 'ask']")  # a key never gets more
        run(admin_engine, TARGET.format(to="https://a.example/"))
        with pytest.raises(DBAPIError, match="never changes"):
            run(admin_engine, "UPDATE interface_targets SET address='https://b.example/'")
        run(admin_engine, ALLOW)
        for bad, why in (("decided_person='Somebody Else'", "decision never changes"), ("state='refused'", "can only be stopped")):
            with pytest.raises(DBAPIError, match=why):
                run(admin_engine, f"UPDATE interface_targets SET {bad}")
        message = "INSERT INTO interface_messages (tenant_id, target_id, body) SELECT tenant_id, target_id, '{\"a\": 1}' FROM interface_targets WHERE tenant_id=:t"
        run(admin_engine, message)
        with pytest.raises(DBAPIError, match="interface_messages_one_waits"):
            run(admin_engine, message)
        with pytest.raises(DBAPIError, match="words of a message"):
            run(admin_engine, "UPDATE interface_messages SET body='{}'")
        with db.scoped(OTHER) as c:
            assert [c.execute(text(f"SELECT count(*) FROM {t}")).scalar_one() for t in TABLES] == [0, 0, 0, 0]
        with db.scoped(T) as c:
            c.execute(text("UPDATE interface_messages SET state='sent', ended_at=now()"))
        with pytest.raises(DBAPIError, match="ended never changes"), db.scoped(T) as c:
            c.execute(text("UPDATE interface_messages SET state='waiting', ended_at=NULL"))
        with pytest.raises(DBAPIError), db.scoped(T) as c:
            c.execute(text("DELETE FROM interface_targets"))
        run(admin_engine, "UPDATE interface_targets SET state='stopped', stopped_by='x', stopped_at=now()")
        with pytest.raises(DBAPIError, match="stays so"):
            run(admin_engine, "UPDATE interface_targets SET stopped_by='y'")
    finally:
        drop(admin_engine)
