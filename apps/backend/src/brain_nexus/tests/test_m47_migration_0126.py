"""Migration 0126 (the managed store of a server, the compliance notices; throwaway database): append-only, the platform's own, walled off;
down is refused while a decision exists, and works without one."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.core.clients import claim, operator_tenant
from brain_nexus.infra import bootstrap
from brain_nexus.tests import test_m45_migration_0087 as before
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

REV = "0126_store_and_wording"
T = ("media_store_activations", "compliance_notices")
THERE = ("SELECT (SELECT count(*) FROM pg_class WHERE relname = ANY(:t) AND relkind = 'r' AND relrowsecurity AND relforcerowsecurity),"
         " (SELECT count(*) FROM pg_proc WHERE proname IN ('media_store_used', 'media_store_problems', 'notice_draft')),"
         " (SELECT count(*) FROM pg_policies WHERE policyname = 'media_store_total'), (SELECT count(*) FROM privacy_rules WHERE table_name = ANY(:t))")
STOP = "INSERT INTO media_store_activations (tenant_id, kind, reason, person_name, actor_id, attestation) VALUES (:t, 'STOP', 'an example', 'Example One', 'guard-1', 'SIGNED_IN')"
SAID = ("INSERT INTO compliance_notices (event_id, tenant_id, for_tenant, for_brand, category, language, version, wording, notice_sha256, event, origin, person_name,"
        " qualification_stated, reason, valid_until, actor_id, actor_role) VALUES (:i, :t, :ft, :fb, 'general', :l, 1, 'An example.', :k, :d, 'page', :n, 'an example',"
        " 'an example', {until}, 'guard-1', 'financial_reviewer')")


def said(**kw):
    return {"i": uuid.uuid4(), "ft": None, "fb": None, "l": "hi", "k": "a" * 64, "n": "Example One", "d": "approved", **kw}


def _operator(admin_engine):
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO tenants (tenant_id, name) SELECT :t, 'operator' WHERE NOT EXISTS (SELECT 1 FROM tenants WHERE tenant_id=:t)"), {"t": operator_tenant()})


def _clean(admin_engine):
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        for t in T:
            if c.execute(text("SELECT to_regclass(:t)"), {"t": t}).scalar():
                c.execute(text(f"DELETE FROM {t}"))


def test_only_the_platform_writes_and_nobody_changes_a_decision(db, admin_engine):
    _operator(admin_engine)
    _clean(admin_engine)
    mine = {"t": operator_tenant()}

    def no(sql, tenant=operator_tenant(), platform=True, **kw):
        with pytest.raises(DBAPIError), db.scoped(tenant) as c:
            claim(c, tenant, platform=platform)
            c.execute(text(sql), {**mine, **kw})

    no(STOP, platform=False)
    soon = "now() + interval '9 days'"
    no(SAID.format(until=soon), platform=False, **said())
    no(STOP, tenant="another-client")
    for until, kw in ((soon, {"d": "refused"}), ("now() + interval '800 days'", {}), ("now() - interval '1 day'", {}), (soon, {"n": None}),
                      (soon, {"ft": "client-one"}), ("NULL", {"d": "accepted"}), (soon, {"l": "Hindi"})):
        no(SAID.format(until=until), **said(**kw))
    no("INSERT INTO media_store_activations (tenant_id, kind, account_tag, no_extra_cost, max_uploads, max_total_bytes, max_file_bytes, expires_at, reason, person_name,"
       " actor_id, attestation) VALUES (:t, 'ACTIVATE', repeat('a', 32), false, 1, 1000000, 1000000, now() + interval '1 day', 'an example', 'Example One', 'x', 'SIGNED_IN')")
    with db.scoped(operator_tenant()) as c:
        claim(c, operator_tenant(), platform=True)
        c.execute(text(STOP), mine)
        c.execute(text(SAID.format(until=soon)), {**mine, **said()})
        c.execute(text(SAID.format(until=soon)), {**mine, **said(ft="client-one", fb="brand-one", k="b" * 64)})
        c.execute(text(SAID.format(until="NULL")), {**mine, **said(d="written")})
        assert c.execute(text("SELECT notice_draft(CAST(:s AS jsonb))"), {"s": '{"notices_used": ["' + said()["k"] + '"]}'}).scalar() is None
    no(SAID.format(until="NULL"), **said(d="written"))  # the same words are written once
    for t in T:
        no(f"UPDATE {t} SET reason = 'something else'")
        no(f"DELETE FROM {t}")
    for client, sees in (("another-client", 2), ("client-one", 3)):  # the notices for everybody and its own, never those of another client
        with db.scoped(client) as c:
            assert c.execute(text("SELECT count(*) FROM compliance_notices")).scalar() == sees
    with db.scoped("another-client") as c:
        assert c.execute(text("SELECT count(*) FROM media_store_activations")).scalar() == 0
        assert c.execute(text("SELECT media_store_problems(repeat('a', 32), 1, true)")).scalar() == ["STORE_NOT_ACTIVATED"]
        assert c.execute(text("SELECT coalesce(current_setting('app.media_store_total', true), '')")).scalar() == ""
    _clean(admin_engine)


def test_down_is_refused_while_a_decision_exists_and_up_again_sets_everything(settings, admin_engine, monkeypatch):
    monkeypatch.setattr(before, "REV", REV)
    parent = before._parent()
    _operator(admin_engine)

    def there():
        with admin_engine.connect() as c:
            return tuple(c.execute(text(THERE), {"t": list(T)}).one())

    drop_m44_rows(admin_engine)
    _clean(admin_engine)
    try:
        assert there() == (2, 3, 2, 2)
        with admin_engine.begin() as c:
            c.execute(text(STOP), {"t": operator_tenant()})
        with pytest.raises(DBAPIError, match="DECISIONS_PRESENT"):
            _alembic("downgrade", parent)
        assert there() == (2, 3, 2, 2)
        _clean(admin_engine)
        _alembic("downgrade", parent)
        assert there() == (0, 0, 0, 0)
        _alembic("upgrade", REV)
        assert there() == (2, 3, 2, 2)
    finally:
        _clean(admin_engine)
        bootstrap.migrate(settings)
