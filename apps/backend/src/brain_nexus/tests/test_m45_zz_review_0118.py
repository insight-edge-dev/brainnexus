"""Mission 45: a second reading of the deletion of a client (0118, 0121). Not for the product; throwaway database only."""

from __future__ import annotations

import json
import os
import shutil
import threading
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text

from brain_nexus.config.settings import APP_ROLE, OWNER_ROLE
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError
from brain_nexus.core.commercial import privacy as mod
from brain_nexus.core.contracts import Scope
from brain_nexus.memory import withdrawals
from brain_nexus.tests.test_m45_commercial_api import CLIENTS, MY, NAMED, OP, WHY, A, B, H, X, c, ok, world  # noqa: F401

SAID: list[str] = []


def say(k: str, v: object) -> None:
    SAID.append(f"{k}: {json.dumps(v, default=str)}")


BOSS = Principal(actor_id="m45cx-padmin", roles=frozenset({"platform_admin"}), human=True, scope=Scope(tenant_id=OP, brand_id=None, property_id=None))


def ready(c, admin_engine, cid: str) -> str:  # noqa: F811
    ok(c.post(f"{MY}/my-data/deletion", headers=H(f"{cid}:admin"), json=WHY), 201)
    with admin_engine.connect() as conn:
        rid = str(conn.execute(text("SELECT request_id FROM privacy_requests WHERE tenant_id=:t AND state='requested' AND kind='DELETION'"), {"t": cid}).scalar_one())
    ok(c.post(f"{X}/clients/{cid}/deletion/{rid}", headers=H("padmin"), json={**WHY, "approve": True, "waiting_days": 7}))
    for status in ("suspended", "archived"):
        v = ok(c.get(f"/sandbox/v1/clients/{cid}", headers=H("padmin")))["version"]
        ok(c.post(f"{CLIENTS}/{cid}/status", headers=H("padmin"), json={"status": status, "reason": "the client leaves", "expected_version": v}))
    with admin_engine.begin() as conn:
        conn.execute(text("SET LOCAL session_replication_role = replica"))
        conn.execute(text("UPDATE privacy_requests SET not_before=now() - interval '1 minute' WHERE request_id=CAST(:r AS uuid)"), {"r": rid})
    return rid


def files_of(cid: str) -> int:
    f = Path(os.environ["BN_MEDIA_STORE_DIR"]) / cid
    return sum(1 for x in f.rglob("*") if x.is_file()) if f.exists() else 0


def put(cid: str) -> None:
    from brain_nexus.media.rights import Provenance
    from brain_nexus.media.store import LocalAssetStore

    LocalAssetStore(os.environ["BN_MEDIA_STORE_DIR"]).put(cid, f"{cid}-one", b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x07\x00\x00\x00\x01\x08\x02\x00\x00\x00",
                                                          Provenance(source="manual_upload"), label="x")


def counts(admin_engine, cid: str) -> dict[str, int]:
    with admin_engine.connect() as conn:
        ts = conn.execute(text("SELECT table_name FROM information_schema.columns JOIN information_schema.tables USING (table_schema, table_name)"
                               " WHERE table_schema='public' AND column_name='tenant_id' AND table_type='BASE TABLE'")).scalars().all()
        return {t: n for t in ts if (n := conn.execute(text(f'SELECT count(*) FROM "{t}" WHERE tenant_id=:t'), {"t": cid}).scalar_one())}


def tried(f) -> str:
    try:
        f()
        return "DONE"
    except ClientError as e:
        return f"{e.status} {e.code}"
    except Exception as e:  # noqa: BLE001
        return f"{type(e).__name__}: {str(e)[:160]}"


def test_1_catalogue(admin_engine):
    with admin_engine.connect() as conn:
        q = lambda s, **k: [list(r) for r in conn.execute(text(s), k)]  # noqa: E731
        say("roles", q("SELECT rolname, rolsuper, rolbypassrls, rolinherit, pg_has_role(:a, oid, 'MEMBER') FROM pg_roles WHERE rolname IN (:a, :o)", a=APP_ROLE, o=OWNER_ROLE))
        say("not owned by owner", q("SELECT relname FROM pg_class WHERE relnamespace='public'::regnamespace AND relkind IN ('r','p') AND pg_get_userbyid(relowner)<>:o", o=OWNER_ROLE))
        say("on delete does something", q("SELECT conrelid::regclass::text, (SELECT rule FROM privacy_rules WHERE table_name=conrelid::regclass::text), confrelid::regclass::text,"
                                          " confdeltype::text, pg_get_constraintdef(k.oid) FROM pg_constraint k WHERE contype='f' AND confdeltype IN ('c','n','d')"))
        say("kept points at erased", q("SELECT conrelid::regclass::text, confrelid::regclass::text, pg_get_constraintdef(k.oid) FROM pg_constraint k JOIN privacy_rules a ON a.table_name="
                                       "conrelid::regclass::text AND a.rule='KEEP' JOIN privacy_rules b ON b.table_name=confrelid::regclass::text AND b.rule='ERASE' WHERE contype='f'"))
        say("no rule points at erased", q("SELECT conrelid::regclass::text, confrelid::regclass::text FROM pg_constraint k JOIN privacy_rules b ON b.table_name=confrelid::regclass::text"
                                          " AND b.rule='ERASE' WHERE contype='f' AND NOT EXISTS (SELECT 1 FROM privacy_rules WHERE table_name=conrelid::regclass::text)"))
        has = "EXISTS (SELECT 1 FROM pg_attribute a WHERE a.attrelid=c.oid AND a.attname='tenant_id' AND NOT a.attisdropped)"
        say("erase without tenant_id", q(f"SELECT relname FROM pg_class c JOIN privacy_rules p ON p.table_name=relname AND rule='ERASE' WHERE relnamespace='public'::regnamespace AND relkind IN ('r','p') AND NOT {has}"))
        say("tenant_id without rule", q(f"SELECT relname, relrowsecurity, has_table_privilege(:a, c.oid, 'SELECT') FROM pg_class c WHERE relnamespace='public'::regnamespace AND relkind IN ('r','p') AND {has} AND NOT EXISTS (SELECT 1 FROM privacy_rules WHERE table_name=relname)", a=APP_ROLE))
        say("neither", q(f"SELECT relname FROM pg_class c WHERE relnamespace='public'::regnamespace AND relkind IN ('r','p') AND NOT {has} AND NOT EXISTS (SELECT 1 FROM privacy_rules WHERE table_name=relname)"))
        say("rule without table", q("SELECT table_name FROM privacy_rules WHERE to_regclass(table_name) IS NULL"))
        say("triggers not plain on", q("SELECT tgrelid::regclass::text, tgname, tgenabled::text FROM pg_trigger WHERE NOT tgisinternal AND tgenabled<>'O'"))
        say("operator rows in erased", [[t, n] for (t,) in q(f"SELECT relname FROM pg_class c JOIN privacy_rules p ON p.table_name=relname AND rule='ERASE' WHERE relnamespace='public'::regnamespace AND {has}")
                                        if (n := conn.execute(text(f"SELECT count(*) FROM {t} WHERE tenant_id=:o"), {"o": OP}).scalar_one())])
        say("app may on requests", q("SELECT p, has_table_privilege(:a, t, p) FROM unnest(ARRAY['INSERT','UPDATE','DELETE']) p, unnest(ARRAY['privacy_requests','legal_holds']) t", a=APP_ROLE))
        say("app may write rules", q("SELECT p, has_table_privilege(:a, 'privacy_rules', p) FROM unnest(ARRAY['INSERT','UPDATE','DELETE']) p", a=APP_ROLE))


def test_2_the_app_role_alone(c, world, db, settings, admin_engine):  # noqa: F811
    with db.engine.connect() as conn:
        t = conn.begin()
        conn.execute(text("SELECT set_config('app.tenant_id', :t, true), set_config('app.brand_id', '', true), set_config('app.privacy_erase', 'on', true)"), {"t": B})
        out = {}
        for what, sql in {"read of A with the switch": "SELECT count(*) FROM automations WHERE tenant_id='m45cx'", "delete of B with the switch": "DELETE FROM memory_items WHERE tenant_id='m45cy'",
                          "own request": "INSERT INTO privacy_requests (tenant_id, kind, state, reason, requested_by) VALUES ('m45cy','DELETION','requested','an example','one') RETURNING request_id",
                          "own approval": "UPDATE privacy_requests SET state='approved', decided_by='two', decided_at=now(), decision_reason='an example', not_before=now() - interval '1 day' WHERE tenant_id='m45cy' AND state='requested' RETURNING request_id",
                          "born approved": "INSERT INTO privacy_requests (tenant_id, kind, state, reason, requested_by, decided_by, decided_at, not_before) VALUES ('m45cy','DELETION','approved','an example','one','two',now(),now() - interval '1 day') RETURNING request_id",
                          "archives": "UPDATE tenants SET status='archived', version=version+1 WHERE tenant_id='m45cy'",
                          "erases": "SELECT privacy_erase((SELECT request_id FROM privacy_requests WHERE tenant_id='m45cy' AND state='approved'), 'automations', false)",
                          "erases a kept table": "SELECT privacy_erase((SELECT request_id FROM privacy_requests WHERE tenant_id='m45cy' AND state='approved'), 'audit_log', false)"}.items():
            try:
                with conn.begin_nested():
                    r = conn.execute(text(sql))
                    out[what] = str(r.scalar()) if r.returns_rows else f"{r.rowcount} rows"
            except Exception as e:  # noqa: BLE001
                out[what] = str(getattr(e, "orig", e))[:140]
        t.rollback()
    say("the application's role by itself", out)


def test_3_holds_breaks_and_two_at_once(c, world, db, settings, admin_engine, monkeypatch):  # noqa: F811
    p = mod.Privacy(db, settings)
    put(A)
    rid, real = ready(c, admin_engine, A), shutil.rmtree
    say("files before", files_of(A))
    full, other = counts(admin_engine, A), counts(admin_engine, B)

    # 1. a hold is placed while the files go
    def hold_first(folder, **k):
        monkeypatch.setattr(mod.shutil, "rmtree", real)
        p.hold(BOSS, A, NAMED)
        real(folder, **k)

    monkeypatch.setattr(mod.shutil, "rmtree", hold_first)
    say("carry out, a hold comes between the look and the files", tried(lambda: p.carry_out(BOSS, A, rid, A)))
    now = counts(admin_engine, A)
    say("then: files, rows changed", [files_of(A), {t: [full.get(t, 0), now.get(t, 0)] for t in full | now if full.get(t) != now.get(t)}])
    with db.scoped(A) as conn:
        hid = str(p._held(conn, A)[0]["entry_id"])
    p.hold(BOSS, A, {**NAMED, "lifts": hid})

    # 2. it breaks off in the middle
    put(A)
    full, n, erase = counts(admin_engine, A), [0], mod.Privacy._erase

    def breaks(conn, r, t, *, count):
        if not count:
            n[0] += 1
            if n[0] == 9:
                raise RuntimeError("the server stops")
        return erase(conn, r, t, count=count)

    monkeypatch.setattr(mod.Privacy, "_erase", staticmethod(breaks))
    say("breaks off", tried(lambda: p.carry_out(BOSS, A, rid, A)))
    monkeypatch.setattr(mod.Privacy, "_erase", staticmethod(erase))
    now = counts(admin_engine, A)
    say("then: files, rows changed, disabled triggers", [files_of(A), {t: [full.get(t, 0), now.get(t, 0)] for t in full | now if full.get(t) != now.get(t)}, off(admin_engine)])

    # the switch, on every connection of the pool
    with db.scoped(A) as conn:
        try:
            with conn.begin_nested():
                erase(conn, rid, "audit_log", count=True)
        except Exception as e:  # noqa: BLE001
            say("refused", str(e.orig)[:80])
        say("switch after a refused and a good call", [conn.execute(text("SELECT current_setting('app.privacy_erase', true)")).scalar(), erase(conn, rid, "automations", count=True),
                                                        conn.execute(text("SELECT current_setting('app.privacy_erase', true)")).scalar()])
    held = [db.engine.connect() for _ in range(4)]
    say("switch in the pool", [h.execute(text("SELECT current_setting('app.privacy_erase', true)")).scalar() for h in held])
    for h in held:
        h.close()

    # 3. twice at once
    bar, end, got = threading.Barrier(2, timeout=60), withdrawals.end_copies, []

    def together(*a, **k):
        bar.wait()
        return end(*a, **k)

    monkeypatch.setattr(withdrawals, "end_copies", together)
    ts = [threading.Thread(target=lambda: got.append(tried(lambda: p.carry_out(BOSS, A, rid, A)))) for _ in range(2)]
    [t.start() for t in ts]
    [t.join(90) for t in ts]
    monkeypatch.setattr(withdrawals, "end_copies", end)
    say("two at once", got)
    now = counts(admin_engine, A)
    with admin_engine.connect() as conn:
        erased = set(conn.execute(text("SELECT table_name FROM privacy_rules WHERE rule='ERASE'")).scalars())
        r = conn.execute(text("SELECT state, result->>'files_erased', result->>'tries', result->>'rows_erased' FROM privacy_requests WHERE request_id::text=:r"), {"r": rid}).one()
        say("state, files, tries, rows in the record", list(r))
        say("done events", conn.execute(text("SELECT count(*) FROM audit_log WHERE tenant_id=:t AND event->'envelope'->>'event_type'='privacy.deletion_done'"), {"t": A}).scalar())
    say("left in erased tables", {t: n for t, n in now.items() if t in erased})
    say("kept rows fewer", {t: [full[t], now.get(t, 0)] for t in full if t not in erased and now.get(t, 0) < full[t]})
    mine = counts(admin_engine, B)
    say("the other client changed", {t: [other.get(t, 0), mine.get(t, 0)] for t in other | mine if other.get(t) != mine.get(t)})
    say("disabled triggers", off(admin_engine))


def off(admin_engine) -> int:
    with admin_engine.connect() as conn:
        return conn.execute(text("SELECT count(*) FROM pg_trigger WHERE NOT tgisinternal AND tgenabled='D'")).scalar_one()


def test_4_tables_of_later_migrations(c, world, db, settings, admin_engine):  # noqa: F811
    p = mod.Privacy(db, settings)
    rid = ready(c, admin_engine, B)
    base = p._plan(B, rid)
    say("before", [base["undecided"], base["closed"]])
    made = {"zz_no_grant": ("tenant_id text, x int", "", None), "zz_hidden": ("tenant_id text, x int", f'GRANT SELECT ON zz_hidden TO "{APP_ROLE}"', "current_setting(''app.platform_admin'', true) = ''on''"),
            "zz_child": ("parent text, words text", f'GRANT SELECT ON zz_child TO "{APP_ROLE}"', None), "zz_open": ("tenant_id text, x int", f'GRANT SELECT ON zz_open TO "{APP_ROLE}"', "true"),
            "zz_child_no_rule": ("parent text, words text", f'GRANT SELECT ON zz_child_no_rule TO "{APP_ROLE}"', None)}
    for t, (cols, grant, seen) in made.items():
        with admin_engine.begin() as conn:
            conn.execute(text(f'SET LOCAL ROLE "{OWNER_ROLE}"'))
            conn.execute(text(f"CREATE TABLE {t} ({cols})"))
            conn.execute(text(f"INSERT INTO {t} VALUES ('{B}', {1 if 'x int' in cols else chr(39) + 'w' + chr(39)})"))
            if grant:
                conn.execute(text(grant))
            if seen:
                conn.execute(text(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY"))
                conn.execute(text(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY"))
                conn.execute(text(f"CREATE POLICY s ON {t} FOR SELECT USING ({seen.replace(chr(39) * 2, chr(39))})"))
            if t == "zz_child":
                conn.execute(text("RESET ROLE"))
                conn.execute(text("INSERT INTO privacy_rules VALUES ('zz_child', 'ERASE', 'an example')"))
        try:
            x: dict = {}
            r = tried(lambda: x.update(p._plan(B, rid)))
            say(t, [r, x.get("undecided"), x.get("closed"), t in x.get("order", [])])
        finally:
            with admin_engine.begin() as conn:
                conn.execute(text(f"DROP TABLE {t}"))
                conn.execute(text("DELETE FROM privacy_rules WHERE table_name=:t"), {"t": t})


def test_9_say_it():
    pytest.fail("\n" + "\n".join("E  " + s for s in SAID))
