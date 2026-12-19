"""FORCE RLS proven as non-superuser roles; append-only audit/spend ledger; HMAC chain."""

import uuid

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError, ProgrammingError

from brain_nexus.config.settings import APP_ROLE, OWNER_ROLE
from brain_nexus.core import audit
from brain_nexus.tests.conftest import B1, T1, T2

TENANT_TABLES = ["tenants", "brands", "properties", "tasks", "idempotency_keys", "audit_log", "spend_limits",
                 "spend_accounts", "spend_reservations", "spend_ledger", "approvals", "publish_records",
                 "memory_items", "policy_versions", "policy_impacts",  # + 0005 (W26)
                 "context_handoffs"]  # + 0006 (W20 / T03)


def test_force_rls_enabled_on_every_tenant_table(admin_engine):
    with admin_engine.connect() as c:
        rows = dict(c.execute(text(
            "SELECT relname, relrowsecurity AND relforcerowsecurity FROM pg_class"
            " WHERE relname = ANY(:t) AND relkind='r'"), {"t": TENANT_TABLES}).all())
    assert set(rows) == set(TENANT_TABLES) and all(rows.values()), rows


def test_roles_are_not_superuser_and_cannot_bypass_rls(admin_engine):
    with admin_engine.connect() as c:
        rows = c.execute(text("SELECT rolname, rolsuper, rolbypassrls FROM pg_roles WHERE rolname = ANY(:r)"),
                         {"r": [APP_ROLE, OWNER_ROLE]}).all()
        owners = set(c.execute(text("SELECT DISTINCT tableowner FROM pg_tables WHERE schemaname='public'")).scalars())
    assert {r[0] for r in rows} == {APP_ROLE, OWNER_ROLE}
    assert all(not r[1] and not r[2] for r in rows)
    assert owners == {OWNER_ROLE}


def test_app_role_session_is_really_non_superuser(db):
    with db.scoped(T1) as c:
        assert c.execute(text("SELECT current_user")).scalar_one() == APP_ROLE
        assert c.execute(text("SHOW is_superuser")).scalar_one() == "off"


def test_no_claim_sees_nothing(db):
    with db.engine.begin() as c:  # no set_config at all
        assert c.execute(text("SELECT count(*) FROM tenants")).scalar_one() == 0
        assert c.execute(text("SELECT count(*) FROM brands")).scalar_one() == 0


def test_claim_after_commit_does_not_leak(db):
    with db.scoped(T1) as c:
        assert c.execute(text("SELECT count(*) FROM tenants")).scalar_one() == 1
    with db.engine.begin() as c:  # likely the same pooled connection; SET LOCAL ended with the tx
        assert c.execute(text("SELECT count(*) FROM tenants")).scalar_one() == 0


def test_tenant_claim_isolates_reads(db):
    with db.scoped(T1) as c:
        assert set(c.execute(text("SELECT tenant_id FROM brands")).scalars()) == {T1}
    with db.scoped(T2) as c:
        assert set(c.execute(text("SELECT tenant_id FROM brands")).scalars()) == {T2}


def test_cross_tenant_write_rejected_by_with_check(db):
    with pytest.raises(DBAPIError) as ei:
        with db.scoped(T1) as c:
            c.execute(text("INSERT INTO idempotency_keys VALUES (:t,'op','k','h','r',now())"), {"t": T2})
    assert "row-level security" in str(ei.value)


def test_force_rls_binds_table_owner(admin_engine):
    """The owner role normally bypasses RLS; FORCE makes the policy apply to it too."""
    with admin_engine.begin() as c:
        c.execute(text(f"SET LOCAL ROLE {OWNER_ROLE}"))
        assert c.execute(text("SELECT count(*) FROM tenants")).scalar_one() == 0
        c.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": T1})
        assert c.execute(text("SELECT count(*) FROM tenants")).scalar_one() == 1


def _seed_audit(db, settings, n=3):
    with db.scoped(T1, B1) as c:
        for i in range(n):
            env = audit.audit_envelope(tenant_id=T1, brand_id=B1, property_id=None, actor_id="a",
                                       event_type="test.audited", task_id="t", correlation_id="c",
                                       idempotency_key=f"k-{uuid.uuid4()}", payload_ref="p")
            audit.append(c, settings.audit_hmac_key, settings.audit_key_id, env, {"i": i})


def test_audit_chain_verifies_and_detects_tamper(db, settings):
    _seed_audit(db, settings)
    with db.scoped(T1) as c:
        chain = audit.load_chain(c, T1)
    ok, why = audit.verify_chain(chain, settings.audit_hmac_key)
    assert ok, why
    tampered = [dict(r) for r in chain]
    tampered[0] = {**tampered[0], "event": {**tampered[0]["event"], "detail": {"i": 999}}}
    assert audit.verify_chain(tampered, settings.audit_hmac_key)[0] is False
    assert audit.verify_chain(chain, b"x" * 32)[0] is False  # wrong key
    assert audit.verify_chain(chain[1:], settings.audit_hmac_key)[0] is False  # deletion/gap


def test_audit_write_fails_closed_without_key(db):
    env = audit.audit_envelope(tenant_id=T1, brand_id=None, property_id=None, actor_id="a", event_type="test.x",
                               task_id="t", correlation_id="c", idempotency_key="k", payload_ref="p")
    with pytest.raises(audit.AuditUnavailable):
        with db.scoped(T1) as c:
            audit.append(c, None, "none", env)


@pytest.mark.parametrize("table", ["audit_log", "spend_ledger"])
def test_append_only_app_role_cannot_update_or_delete(db, settings, table):
    _seed_audit(db, settings, 1)
    for stmt in (f"UPDATE {table} SET tenant_id = tenant_id", f"DELETE FROM {table}"):
        with pytest.raises(ProgrammingError) as ei:
            with db.scoped(T1) as c:
                c.execute(text(stmt))
        assert "permission denied" in str(ei.value)


@pytest.mark.parametrize("table", ["audit_log", "spend_ledger"])
def test_append_only_trigger_blocks_owner_raw_update(admin_engine, db, settings, table):
    """Even the table owner (and superuser) hits the append-only trigger on an existing row."""
    if table == "spend_ledger":
        from brain_nexus.connectors.provider_gateway import ProviderGateway
        from brain_nexus.tests.conftest import principal
        p = principal()
        assert ProviderGateway(db, settings).invoke(p, p.scope, "mock", "seed ledger", 5, f"k-{uuid.uuid4()}") \
            .decision.value == "ALLOW"
    _seed_audit(db, settings, 1)
    with admin_engine.connect() as c:
        assert c.execute(text(f"SELECT count(*) FROM {table}")).scalar_one() > 0
    for role_sql in (f"SET LOCAL ROLE {OWNER_ROLE}", None):
        for stmt in (f"UPDATE {table} SET tenant_id = tenant_id", f"DELETE FROM {table}",
                     f"TRUNCATE {table} CASCADE"):
            with pytest.raises(DBAPIError) as ei:
                with admin_engine.begin() as c:
                    if role_sql:
                        c.execute(text(role_sql))
                        c.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": T1})
                    c.execute(text(stmt))
            assert "append-only" in str(ei.value), stmt
