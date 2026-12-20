"""Batch 7 lane B: migration 0013 identity tables + DB membership/session stores (throwaway Postgres only).

Forced RLS, the SECURITY DEFINER digest lookup, token-digest-only storage, idle/absolute expiry, rotation chain,
revocation (single, by session, by actor, by membership loss), immutability triggers and the audit chain."""

from __future__ import annotations

import hashlib
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.config.settings import APP_ROLE
from brain_nexus.core import audit
from brain_nexus.core.authz import Principal
from brain_nexus.core.contracts import Scope
from brain_nexus.core.identity_store import DbMembershipStore, DbSessionStore
from brain_nexus.core.sessions import SessionError
from brain_nexus.tests.conftest import B1, B3, T1, T2

ISS = "https://idp.store.test"


class Clock:
    def __init__(self, t: float = 1_900_000_000.0):
        self.t = t

    def __call__(self) -> float:
        return self.t


def _sub() -> str:
    return f"sub-{uuid.uuid4().hex[:10]}"


def _actor() -> str:
    return f"actor-{uuid.uuid4().hex[:10]}"


@pytest.fixture()
def members(db):
    return DbMembershipStore(db)


def _grant(members, sub, actor, tenant=T1, brand=B1, roles=("publisher",), kind="internal"):
    return members.grant(issuer=ISS, subject=sub, actor_id=actor, tenant_id=tenant, brand_id=brand,
                         property_id=None, roles=roles, kind=kind, created_by="test-admin")


def _session(db, settings, members, clock, **kw):
    store = DbSessionStore(db, settings, clock=clock, **kw)
    sub, actor = _sub(), _actor()
    m = _grant(members, sub, actor)
    p = Principal(actor_id=actor, roles=frozenset({"publisher"}), scope=Scope(tenant_id=T1, brand_id=B1,
                                                                              property_id=None), human=True)
    token, rec = store.create(p, auth_method="oidc", issuer=ISS, subject=sub, amr=("pwd",), user_id=m.user_id,
                              membership_id=m.membership_id)
    return store, token, rec, m


def test_identity_tables_have_forced_rls_and_minimal_grants(admin_engine):
    with admin_engine.connect() as c:
        rls = dict(c.execute(text("SELECT relname, relrowsecurity AND relforcerowsecurity FROM pg_class WHERE"
                                  " relname = ANY(:t) AND relkind='r'"),
                             {"t": ["users", "tenant_memberships", "auth_sessions"]}).all())
        grants = {(r[0], r[1]) for r in c.execute(text(
            "SELECT table_name, privilege_type FROM information_schema.role_table_grants WHERE grantee=:g"
            " AND table_name = ANY(:t)"), {"g": APP_ROLE, "t": list(rls)}).all()}
        definer = c.execute(text("SELECT prosecdef, proconfig FROM pg_proc WHERE proname='auth_session_lookup'"))\
            .first()
    assert rls == {"users": True, "tenant_memberships": True, "auth_sessions": True}
    assert not any(p in ("DELETE", "TRUNCATE") for _, p in grants)
    assert ("auth_sessions", "UPDATE") not in grants  # column-level UPDATE only
    assert definer[0] is True and any(x.startswith("search_path=") for x in definer[1])


def test_membership_lookup_is_tenant_scoped(members):
    sub = _sub()
    _grant(members, sub, _actor(), tenant=T1, brand=B1)
    got = members.memberships_for(ISS, sub, tenant_id=T1)
    assert len(got) == 1 and got[0].membership_id and got[0].roles == frozenset({"publisher"})
    assert members.memberships_for(ISS, sub, tenant_id=T2) == []
    assert members.memberships_for(ISS, sub) == []  # no tenant -> nothing
    assert members.memberships_for("https://other-issuer.test", sub, tenant_id=T1) == []


def test_users_and_memberships_invisible_across_tenants(db, members):
    sub = _sub()
    _grant(members, sub, _actor(), tenant=T2, brand=B3)
    with db.scoped(T1) as c:
        assert c.execute(text("SELECT count(*) FROM users u JOIN tenant_memberships m USING (user_id)"
                              " WHERE u.subject=:s"), {"s": sub}).scalar_one() == 0
        assert c.execute(text("SELECT count(*) FROM users WHERE subject=:s"), {"s": sub}).scalar_one() == 0
    with db.scoped(T2) as c:
        assert c.execute(text("SELECT count(*) FROM users WHERE subject=:s"), {"s": sub}).scalar_one() == 1


def test_membership_rules_enforced_by_schema(db, members, admin_engine):
    sub, actor = _sub(), _actor()
    m = _grant(members, sub, actor)
    with pytest.raises(ValueError):  # client membership with internal roles (python guard)
        _grant(members, _sub(), _actor(), roles=("publisher",), kind="client")
    with pytest.raises(DBAPIError, match="already belongs"):  # one actor id = one user per tenant
        _grant(members, _sub(), actor, brand=None)
    with pytest.raises(DBAPIError):  # duplicate active scope
        _grant(members, sub, actor)
    with pytest.raises(DBAPIError, match="permission denied"):  # app role: column-level UPDATE grant only
        with db.scoped(T1) as c:
            c.execute(text("UPDATE tenant_memberships SET roles=ARRAY['founder'] WHERE membership_id=:m"),
                      {"m": m.membership_id})
    with pytest.raises(DBAPIError, match="immutable"):  # and the trigger holds even for privileged sessions
        with admin_engine.begin() as c:
            c.execute(text("UPDATE tenant_memberships SET roles=ARRAY['founder'] WHERE membership_id=:m"),
                      {"m": m.membership_id})
    with pytest.raises(DBAPIError):  # app role has no DELETE
        with db.scoped(T1) as c:
            c.execute(text("DELETE FROM tenant_memberships WHERE membership_id=:m"), {"m": m.membership_id})
    assert members.revoke(m.membership_id, tenant_id=T1, by="test-admin") is True
    with pytest.raises(DBAPIError, match="reactivated"):
        with db.scoped(T1) as c:
            c.execute(text("UPDATE tenant_memberships SET active=true, revoked_at=NULL WHERE membership_id=:m"),
                      {"m": m.membership_id})
    assert members.memberships_for(ISS, sub, tenant_id=T1) == []


def test_only_the_token_digest_is_stored_and_lookup_is_minimal(db, settings, members):
    store, token, rec, _ = _session(db, settings, members, Clock())
    digest = hashlib.sha256(token.encode()).hexdigest()
    with db.scoped(T1) as c:
        cols = c.execute(text("SELECT * FROM auth_sessions WHERE session_id=:s"), {"s": rec.session_id})\
            .mappings().one()
    assert token not in {str(v) for v in cols.values()} and cols["token_sha256"] == digest
    with db.engine.begin() as c:  # no tenant claim: the app role sees no session row directly...
        assert c.execute(text("SELECT count(*) FROM auth_sessions")).scalar_one() == 0
        c.execute(text("SELECT set_config('app.session_digest', :d, true)"), {"d": digest})
        assert c.execute(text("SELECT count(*) FROM auth_sessions")).scalar_one() == 0  # owner-only policy
        rows = c.execute(text("SELECT * FROM auth_session_lookup(:d)"), {"d": digest}).mappings().all()
        assert [set(r.keys()) for r in rows] == [{"session_row_id", "tenant_id"}] and rows[0]["tenant_id"] == T1
        assert c.execute(text("SELECT count(*) FROM auth_session_lookup(:d)"), {"d": "0" * 64}).scalar_one() == 0
        assert c.execute(text("SELECT count(*) FROM auth_session_lookup('x'' OR 1=1 --')")).scalar_one() == 0
    with db.scoped(T2) as c:
        assert c.execute(text("SELECT count(*) FROM auth_sessions WHERE session_id=:s"),
                         {"s": rec.session_id}).scalar_one() == 0


def test_validate_touch_idle_and_absolute_expiry(db, settings, members):
    clock = Clock()
    store, token, rec, _ = _session(db, settings, members, clock, idle_timeout_s=600, absolute_timeout_s=1800)
    assert store.validate(token).principal.actor_id == rec.principal.actor_id
    clock.t += 590
    assert store.validate(token).last_seen_at == clock.t  # activity extends the idle window
    clock.t += 590
    store.validate(token)
    clock.t += 590  # 1770 s since login: still inside the absolute window
    store.validate(token)
    clock.t += 40  # 1810 s: absolute lifetime reached, activity cannot extend it
    with pytest.raises(SessionError) as ei:
        store.validate(token)
    assert ei.value.reason == "SESSION_EXPIRED"
    with pytest.raises(SessionError) as ei:
        store.validate(token)
    assert ei.value.reason == "NO_SESSION"  # the expiry revoked the row

    store2, token2, _, _ = _session(db, settings, members, clock, idle_timeout_s=600, absolute_timeout_s=1800)
    clock.t += 601
    with pytest.raises(SessionError) as ei:
        store2.validate(token2)
    assert ei.value.reason == "SESSION_IDLE"


def test_rotation_chain_keeps_deadline_and_kills_old_token(db, settings, members):
    clock = Clock()
    store, token, rec, _ = _session(db, settings, members, clock)
    clock.t += 30
    new_token, new = store.rotate(token)
    assert new_token != token and new.session_id == rec.session_id
    assert new.absolute_expires_at == rec.absolute_expires_at and new.row_id != rec.row_id
    with pytest.raises(SessionError):
        store.validate(token)
    assert store.validate(new_token).session_id == rec.session_id
    with db.scoped(T1) as c:
        chain = c.execute(text("SELECT session_row_id, rotated_from, revoked_reason FROM auth_sessions WHERE"
                               " session_id=:s ORDER BY created_at, last_seen_at"), {"s": rec.session_id}).all()
    by_id = {str(r[0]): r for r in chain}
    assert by_id[new.row_id][1] is not None and str(by_id[new.row_id][1]) == rec.row_id
    assert by_id[rec.row_id][2] == "rotated"
    with pytest.raises(ValueError):
        store.rotate(new_token, principal=Principal(actor_id="someone-else", roles=frozenset({"publisher"}),
                                                    scope=new.principal.scope))


def test_revoke_single_session_and_actor_and_membership_loss(db, settings, members):
    clock = Clock()
    store, token, rec, m = _session(db, settings, members, clock)
    assert store.revoke(token) is True and store.revoke(token) is False
    with pytest.raises(SessionError):
        store.validate(token)
    # several sessions of one actor -> revoke_actor kills them all (and only in that tenant)
    p = rec.principal
    toks = [store.create(p, auth_method="oidc", issuer=ISS, user_id=m.user_id, membership_id=m.membership_id)[0]
            for _ in range(3)]
    assert store.active_count(T1) >= 3
    assert store.revoke_actor(p.actor_id, tenant_id=T1, by="test-admin") == 3
    for t in toks:
        with pytest.raises(SessionError):
            store.validate(t)
    with pytest.raises(ValueError):
        store.revoke_actor(p.actor_id)  # actor ids are tenant-local: the tenant is required
    # revoke by session id
    t5, r5 = store.create(p, auth_method="oidc", issuer=ISS, user_id=m.user_id, membership_id=m.membership_id)
    assert store.revoke_session(r5.session_id, tenant_id=T2) == 0  # other tenant: invisible
    assert store.revoke_session(r5.session_id, tenant_id=T1) == 1
    # membership revoked -> its sessions stop working at the next request
    t6, _ = store.create(p, auth_method="oidc", issuer=ISS, user_id=m.user_id, membership_id=m.membership_id)
    assert members.revoke(m.membership_id, tenant_id=T1, by="test-admin")
    with pytest.raises(SessionError):
        store.validate(t6)


def test_session_rows_are_tamper_resistant(db, settings, members, admin_engine):
    store, token, rec, _ = _session(db, settings, members, Clock())
    for stmt in ("UPDATE auth_sessions SET roles=ARRAY['founder'] WHERE session_id=:s",
                 "UPDATE auth_sessions SET absolute_expires_at = absolute_expires_at + interval '1 hour'"
                 " WHERE session_id=:s",
                 "DELETE FROM auth_sessions WHERE session_id=:s"):
        with pytest.raises(DBAPIError):
            with db.scoped(T1) as c:
                c.execute(text(stmt), {"s": rec.session_id})
    with pytest.raises(DBAPIError, match="immutable"):  # trigger, beyond the column grants
        with admin_engine.begin() as c:
            c.execute(text("UPDATE auth_sessions SET roles=ARRAY['founder'] WHERE session_id=:s"),
                      {"s": rec.session_id})
    store.revoke(token)
    with pytest.raises(DBAPIError, match="immutable"):
        with db.scoped(T1) as c:
            c.execute(text("UPDATE auth_sessions SET revoked_at=NULL, revoked_reason=NULL WHERE session_id=:s"),
                      {"s": rec.session_id})


def test_auth_events_are_in_the_hmac_audit_chain(db, settings, members):
    clock = Clock()
    store, token, rec, _ = _session(db, settings, members, clock)
    new_token, _ = store.rotate(token)
    store.revoke(new_token)
    with db.scoped(T1) as c:
        rows = audit.load_chain(c, T1)
    ok, why = audit.verify_chain(rows, settings.audit_hmac_key)
    assert ok, why
    mine = [r["event"]["envelope"]["event_type"] for r in rows
            if r["event"]["envelope"]["payload_ref"] == f"auth_session:{rec.session_id}"]
    assert mine == ["auth.login", "auth.session_rotated", "auth.logout"]
    assert all(token not in str(r["event"]) and new_token not in str(r["event"]) for r in rows)
