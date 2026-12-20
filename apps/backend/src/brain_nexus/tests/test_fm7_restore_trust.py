"""FM-7 (QA501-Q07-03): a restore never resurrects revoked trust. After a restore, ``deploy_db.py post-restore``
revokes every session that is still active in the restored copy (throwaway test DB only)."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text

from brain_nexus.core.authz import Principal
from brain_nexus.core.contracts import Scope
from brain_nexus.core.identity_store import DbMembershipStore, DbSessionStore
from brain_nexus.core.sessions import SessionError
from brain_nexus.infra import deploy_safety
from brain_nexus.tests.conftest import B1, B3, T1, T2

ISS = "https://idp.fm7.test"


def _session(db, settings, members, tenant, brand):
    sub, actor = f"sub-{uuid.uuid4().hex[:10]}", f"actor-{uuid.uuid4().hex[:10]}"
    m = members.grant(issuer=ISS, subject=sub, actor_id=actor, tenant_id=tenant, brand_id=brand, property_id=None,
                      roles=("publisher",), kind="internal", created_by="fm7-test")
    store = DbSessionStore(db, settings)
    p = Principal(actor_id=actor, roles=frozenset({"publisher"}),
                  scope=Scope(tenant_id=tenant, brand_id=brand, property_id=None), human=True)
    token, _ = store.create(p, auth_method="oidc", issuer=ISS, subject=sub, amr=("pwd",), user_id=m.user_id,
                            membership_id=m.membership_id)
    return store, token


def test_post_restore_revokes_every_active_session_and_keeps_revoked_ones_immutable(db, settings, admin_engine):
    members = DbMembershipStore(db)
    s1, tok1 = _session(db, settings, members, T1, B1)
    s2, tok2 = _session(db, settings, members, T2, B3)
    s3, tok3 = _session(db, settings, members, T1, B1)
    assert s3.revoke(tok3)  # revoked before the "restore": must keep its original reason
    s1.validate(tok1), s2.validate(tok2)

    raw = admin_engine.raw_connection()
    try:
        cur = raw.cursor()
        counts = deploy_safety.revoke_restored_sessions(cur)
        raw.commit()
    finally:
        raw.close()
    assert counts.get(T1, 0) >= 1 and counts.get(T2, 0) >= 1
    for store, tok in ((s1, tok1), (s2, tok2), (s3, tok3)):
        with pytest.raises(SessionError):
            store.validate(tok)
    with admin_engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM auth_sessions WHERE revoked_at IS NULL")).scalar_one() == 0
        reasons = {r[0] for r in c.execute(text("SELECT DISTINCT revoked_reason FROM auth_sessions"))}
    assert "revoked" in reasons and reasons & {"logout", "revoked"}
    # idempotent: a second run revokes nothing
    raw = admin_engine.raw_connection()
    try:
        assert deploy_safety.revoke_restored_sessions(raw.cursor()) == {}
        raw.commit()
    finally:
        raw.close()


def test_post_restore_requires_explicit_confirmation(monkeypatch):
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parents[3] / "scripts" / "deploy_db.py"
    spec = importlib.util.spec_from_file_location("bn_deploy_db_fm7", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    class _S:
        env = "staging"

    monkeypatch.setattr(mod, "load_settings", lambda: _S())
    with pytest.raises(SystemExit, match="--confirm-restored"):
        mod.main(["deploy_db.py", "post-restore"])
