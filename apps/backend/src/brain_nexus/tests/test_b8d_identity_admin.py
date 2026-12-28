"""Batch 8 lane D: tenant identity administration, account status, denied-login audit, IdP readiness, and the
development loopback OIDC provider (``scripts/dev_oidc_provider.py``) driving the real ``create_app`` on the
throwaway database. Nothing leaves 127.0.0.1; every identity is synthetic."""

from __future__ import annotations

import atexit
import json
import sys
import uuid
from functools import cache
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from brain_nexus.app import create_app
from brain_nexus.config.environment import resolve_sources
from brain_nexus.core import audit
from brain_nexus.core.authz import DevTokenAuthenticator, Principal
from brain_nexus.core.contracts import Scope
from brain_nexus.core.identity_admin import subject_hash
from brain_nexus.core.identity_readiness import idp_readiness
from brain_nexus.core.identity_store import DbMembershipStore
from brain_nexus.core.sessions import SESSION_COOKIE
from brain_nexus.tests.conftest import B1, B2, B3, T1, T2, TOKEN_TABLE, TOKENS, insert_approval

SCRIPTS = Path(__file__).resolve().parents[3] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import dev_identity_seed  # noqa: E402
import dev_oidc_provider as devidp  # noqa: E402

APP_ORIGIN = "https://app.example.test"
REDIRECT = f"{APP_ORIGIN}/auth/callback"
RUN = uuid.uuid4().hex[:8]
EXTRA = {  # test-only synthetic users (unique per run: the throwaway DB is shared by the session)
    **{u: {"sub": f"{u}-{RUN}", "groups": ["bn-publishers"], "amr": ["pwd", "mfa"], "label": u}
       for u in ("t-target", "t-remove", "t-status")},
    "t-target2": {"sub": f"t-target2-{RUN}", "groups": ["bn-publishers", "bn-approvers"], "amr": ["pwd", "mfa"],
                  "label": "target 2"},
    "t-nobody": {"sub": f"t-nobody-{RUN}", "groups": ["bn-publishers"], "amr": ["pwd", "mfa"], "label": "none"},
    "t-admin-nomfa": {"sub": f"t-admin-nomfa-{RUN}", "groups": ["bn-admins"], "amr": ["pwd"], "label": "a"},
    "t-other-tenant": {"sub": f"t-other-{RUN}", "groups": ["bn-publishers"], "amr": ["pwd", "mfa"], "label": "b"},
    # Mission 41 lane I: a platform admin whose token proves no MFA (its operator membership is granted in the test)
    "t-padmin-nomfa": {"sub": f"t-padmin-nomfa-{RUN}", "groups": ["bn-platform-admins"], "amr": ["pwd"],
                       "label": "platform admin without MFA"},
}
H = {"Origin": APP_ORIGIN}


@cache
def _provider() -> devidp.DevOidcProvider:
    """One provider for the whole test run. ``test_m45_platform_admins`` uses these fixtures too: a second one would have another
    port, so another issuer, and the seeded people already belong to the first (one person per actor in a tenant)."""
    i = devidp.DevOidcProvider("127.0.0.1", 0, redirect_uris=(REDIRECT,), post_logout_uris=(f"{APP_ORIGIN}/",),
                               users={**devidp.SYNTHETIC_USERS, **EXTRA}).start()
    atexit.register(i.stop)
    return i


@pytest.fixture(scope="module")
def idp():
    return _provider()


_SEEDED: dict[str, dict] = {}  # issuer -> what the first use of ``seeded`` granted


@pytest.fixture(scope="module")
def seeded(idp, admin_engine, settings):
    from brain_nexus.infra.db import Database

    if idp.issuer in _SEEDED:
        return _SEEDED[idp.issuer]
    d = Database(settings.app_dsn())
    try:
        lines = dev_identity_seed.seed(d, settings, issuer=idp.issuer, tenant_id=T1, brand_id=B1)
        m = DbMembershipStore(d)
        m.grant(issuer=idp.issuer, subject=EXTRA["t-admin-nomfa"]["sub"], actor_id=f"t-admin-nomfa-{RUN}",
                tenant_id=T1, brand_id=None, property_id=None, roles=("tenant_admin",), created_by="test")
        other = m.grant(issuer=idp.issuer, subject=EXTRA["t-other-tenant"]["sub"], actor_id=f"t-other-{RUN}",
                        tenant_id=T2, brand_id=B3, property_id=None, roles=("publisher",), created_by="test")
    finally:
        d.dispose()
    return _SEEDED.setdefault(idp.issuer, {"lines": lines, "other": other})


@pytest.fixture()
def app(idp, seeded, monkeypatch, db, settings):
    env = devidp.backend_env(idp.issuer, redirects=(REDIRECT,), post_logout=(f"{APP_ORIGIN}/",))
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    return create_app(settings=settings, db=db, authn=DevTokenAuthenticator(TOKEN_TABLE))


def client(app) -> TestClient:
    return TestClient(app, base_url="https://testserver")


def login(app, idp, user: str, *, tenant=T1, brand=B1, c: TestClient | None = None) -> tuple[TestClient, httpx.Response]:
    c = c or client(app)
    r = c.post("/auth/v1/login", json={"redirect_uri": REDIRECT, "tenant_id": tenant, "brand_id": brand,
                                       "property_id": None})
    assert r.status_code == 200, r.text
    hop = httpx.get(r.json()["authorization_url"] + f"&login_hint={user}", follow_redirects=False, timeout=5,
                    trust_env=False)
    assert hop.status_code == 302, hop.text
    q = {k: v[0] for k, v in parse_qs(urlsplit(hop.headers["location"]).query).items()}
    return c, c.post("/auth/v1/callback", json={"state": q["state"], "code": q["code"], "redirect_uri": REDIRECT})


def admin_client(app, idp) -> TestClient:
    c, r = login(app, idp, "dev-admin", brand=None)
    assert r.status_code == 200, r.text
    assert r.json()["roles"] == ["tenant_admin"] and r.json()["mfa"] is True
    return c


def memberships(c) -> list[dict]:
    r = c.get("/sandbox/v1/admin/memberships")
    assert r.status_code == 200, r.text
    return r.json()["items"]


def by_actor(c, actor) -> dict:
    return next(m for m in memberships(c) if m["actor_id"] == actor)


def grant_target(c, user="t-target", actor=None, roles=("publisher",)) -> dict:
    actor = actor or f"{user}-{RUN}-{uuid.uuid4().hex[:4]}"
    r = c.post("/sandbox/v1/admin/memberships", headers=H,
               json={"subject": EXTRA[user]["sub"], "actor_id": actor, "brand_id": B1, "roles": list(roles)})
    assert r.status_code == 201, r.text
    return r.json()


# ---- the development provider itself -----------------------------------------------------------------------
@pytest.mark.parametrize("env", ["staging", "production", "prod"])
def test_dev_idp_refuses_deployed_environments(env):
    with pytest.raises(devidp.RefusedToStart):
        devidp.check_allowed("127.0.0.1", {"BN_ENV": env})


@pytest.mark.parametrize("host", ["0.0.0.0", "192.168.1.10", "example.test", "::"])
def test_dev_idp_refuses_non_loopback_binds(host):
    with pytest.raises(devidp.RefusedToStart):
        devidp.check_allowed(host, {"BN_ENV": "development"})
    assert devidp.main(["--host", host, "--print-env"]) == 2


def test_dev_idp_protocol_rules(idp):
    disc = httpx.get(f"{idp.issuer}/.well-known/openid-configuration", trust_env=False).json()
    assert disc["issuer"] == idp.issuer and disc["code_challenge_methods_supported"] == ["S256"]
    base = {"response_type": "code", "client_id": idp.client_id, "scope": "openid", "state": "s",
            "code_challenge": "x" * 43, "code_challenge_method": "S256", "login_hint": "dev-admin"}
    bad_redirect = httpx.get(f"{idp.issuer}/authorize", params={**base, "redirect_uri": "https://evil.test/cb"},
                             trust_env=False, follow_redirects=False)
    assert bad_redirect.status_code == 400  # never redirects to an unregistered URI
    plain = httpx.get(f"{idp.issuer}/authorize", params={**base, "redirect_uri": REDIRECT,
                                                         "code_challenge_method": "plain"}, trust_env=False)
    assert plain.status_code == 400
    ok = httpx.get(f"{idp.issuer}/authorize", params={**base, "redirect_uri": REDIRECT}, trust_env=False,
                   follow_redirects=False)
    code = parse_qs(urlsplit(ok.headers["location"]).query)["code"][0]
    form = {"grant_type": "authorization_code", "code": code, "redirect_uri": REDIRECT, "client_id": idp.client_id,
            "code_verifier": "wrong-verifier"}
    assert httpx.post(f"{idp.issuer}/token", data=form, trust_env=False).status_code == 400
    assert httpx.post(f"{idp.issuer}/token", data=form, trust_env=False).status_code == 400  # single use
    page = httpx.get(f"{idp.issuer}/authorize", params={k: v for k, v in {**base, "redirect_uri": REDIRECT}.items()
                                                        if k != "login_hint"}, trust_env=False)
    assert page.status_code == 200 and "DEVELOPMENT ONLY" in page.text and "dev-approver-nomfa" in page.text


def test_seed_is_idempotent(seeded, idp, db, settings):
    again = dev_identity_seed.seed(db, settings, issuer=idp.issuer, tenant_id=T1, brand_id=B1)
    assert all(line.startswith(("kept", "status")) for line in again)
    assert any(line.startswith("granted") for line in seeded["lines"])


# ---- access rules --------------------------------------------------------------------------------------------
def test_admin_access_needs_oidc_session_mfa_and_admin_role(app, idp):
    dev = client(app)
    r = dev.get("/sandbox/v1/admin/access", headers={"Authorization": f"Bearer {TOKENS['publisher']}"})
    assert r.status_code == 200 and r.json()["can_administer"] is False
    assert r.json()["reason"] == "ADMIN_SESSION_REQUIRED"
    r = dev.get("/sandbox/v1/admin/memberships", headers={"Authorization": f"Bearer {TOKENS['publisher']}"})
    assert r.status_code == 403 and r.json()["error_code"] == "ADMIN_SESSION_REQUIRED"
    assert client(app).get("/sandbox/v1/admin/memberships").status_code == 401
    op, r = login(app, idp, "dev-operator")
    assert r.status_code == 200
    assert op.get("/sandbox/v1/admin/access").json()["reason"] == "ADMIN_ROLE_REQUIRED"
    assert op.get("/sandbox/v1/admin/memberships").json()["error_code"] == "ADMIN_ROLE_REQUIRED"
    # an admin without MFA cannot even sign in: tenant_admin is privileged and is the only role
    _, r = login(app, idp, "t-admin-nomfa", brand=None)
    assert r.status_code == 403 and r.json()["reason"] == "NO_ROLES"
    a = admin_client(app, idp)
    acc = a.get("/sandbox/v1/admin/access").json()
    assert acc["can_administer"] is True and acc["mfa"] is True and "tenant_admin" in acc["privileged_roles"]
    assert "tenant_admin" not in acc["assignable_roles"]
    r = a.post("/sandbox/v1/admin/memberships", json={"subject": "x", "actor_id": "x", "roles": ["publisher"]})
    assert r.status_code == 403 and r.json()["error_code"] == "CSRF_ORIGIN_DENIED"
    r = a.post("/sandbox/v1/admin/memberships", headers={"Origin": "https://evil.example"},
               json={"subject": "x", "actor_id": "x", "roles": ["publisher"]})
    assert r.json()["error_code"] == "CSRF_ORIGIN_DENIED"
    actors = {m["actor_id"] for m in memberships(a)}
    assert {"dev-tenant-admin", "dev-operator", "dev-approver", "dev-approver-nomfa", "dev-suspended"} <= actors
    assert f"t-other-{RUN}" not in actors  # another tenant's membership is invisible (RLS)


def test_privileged_roles_need_mfa_on_every_request(app, idp, admin_engine):
    """A session row that somehow carries a privileged role without MFA never exercises it."""
    rt = app.state.sandbox.auth_runtime
    m = by_actor(admin_client(app, idp), "dev-operator")
    p = Principal(actor_id="dev-operator", roles=frozenset({"publisher", "sandbox_approver"}),
                  scope=Scope(tenant_id=T1, brand_id=B1, property_id=None), human=True)
    token, _ = rt.sessions.create(p, auth_method="oidc", issuer=idp.issuer, subject="x", mfa=False,
                                  user_id=m["user_id"], membership_id=m["membership_id"])
    c = TestClient(app, base_url="https://testserver", cookies={SESSION_COOKIE: token})
    assert c.get("/sandbox/v1/context").json()["roles"] == ["publisher"]
    appr = insert_approval(admin_engine, brand_id=B1, property_id=None, decision="PENDING",
                           subject_ref=f"sandbox:content:b8d-{uuid.uuid4().hex[:6]}", asset_sha256="5" * 64,
                           risk_class="standard", author_id="someone-else")
    r = c.post(f"/sandbox/v1/approvals/{appr}/decision", headers={**H, "Idempotency-Key": f"i-{uuid.uuid4()}"},
               json={"decision": "approve", "asset_hash": "5" * 64})
    assert r.status_code == 403


# ---- grant / update / remove -----------------------------------------------------------------------------------
def test_grant_rules_and_new_member_can_sign_in(app, idp):
    a = admin_client(app, idp)
    own = by_actor(a, "dev-tenant-admin")
    cases = [
        ({"subject": EXTRA["t-target"]["sub"], "actor_id": "x1", "brand_id": B1, "roles": ["tenant_admin"]},
         422, "ROLE_NOT_ASSIGNABLE"),
        ({"subject": EXTRA["t-target"]["sub"], "actor_id": "x2", "brand_id": B1, "roles": ["founder"]},
         422, "ROLE_NOT_ASSIGNABLE"),
        ({"subject": EXTRA["t-target"]["sub"], "actor_id": "x3", "brand_id": B1, "roles": ["agent"]},
         422, "ROLE_NOT_ASSIGNABLE"),
        ({"subject": own["subject"], "actor_id": "x4", "brand_id": B1, "roles": ["sandbox_approver"]},
         403, "SELF_ADMINISTRATION"),
        ({"subject": EXTRA["t-target"]["sub"], "actor_id": "dev-tenant-admin", "brand_id": B1,
          "roles": ["publisher"]}, 403, "SELF_ADMINISTRATION"),
        ({"subject": EXTRA["t-target"]["sub"], "actor_id": "x5", "brand_id": B3, "roles": ["publisher"]},
         404, "NOT_FOUND"),  # a brand of another tenant does not exist here
        ({"subject": EXTRA["t-target"]["sub"], "actor_id": "x6", "brand_id": B1, "roles": ["publisher"],
          "issuer": "https://other-idp.example"}, 422, "ISSUER_NOT_CONFIGURED"),
        ({"subject": EXTRA["t-target"]["sub"], "actor_id": "x7", "brand_id": B1, "roles": ["publisher"],
          "kind": "client"}, 422, "CLIENT_ROLES_ONLY"),
        ({"subject": EXTRA["t-target"]["sub"], "actor_id": "dev-operator", "brand_id": B2, "roles": ["publisher"]},
         409, "ACTOR_TAKEN"),
    ]
    for body, status, code in cases:
        r = a.post("/sandbox/v1/admin/memberships", headers=H, json=body)
        assert (r.status_code, r.json()["error_code"]) == (status, code), (body, r.text)
    m = grant_target(a, roles=("publisher", "sandbox_approver"))
    assert m["created_by"] == "dev-tenant-admin" and m["mfa_required_roles"] == ["sandbox_approver"]
    r = a.post("/sandbox/v1/admin/memberships", headers=H, json={"subject": m["subject"], "actor_id": m["actor_id"],
                                                                 "brand_id": B1, "roles": ["publisher"]})
    assert r.status_code == 409 and r.json()["error_code"] == "MEMBERSHIP_EXISTS"
    _, r = login(app, idp, "t-target")  # groups: publishers only -> intersected with the membership
    assert r.status_code == 200 and r.json()["roles"] == ["publisher"] and r.json()["actor_id"] == m["actor_id"]


def test_admin_cannot_change_or_remove_or_suspend_self(app, idp):
    a = admin_client(app, idp)
    own = by_actor(a, "dev-tenant-admin")
    for r in (a.put(f"/sandbox/v1/admin/memberships/{own['membership_id']}/roles", headers=H,
                    json={"roles": ["publisher"]}),
              a.post(f"/sandbox/v1/admin/memberships/{own['membership_id']}/remove", headers=H),
              a.put(f"/sandbox/v1/admin/accounts/{own['user_id']}/status", headers=H,
                    json={"status": "suspended", "reason": "self"})):
        assert r.status_code == 403 and r.json()["error_code"] == "SELF_ADMINISTRATION", r.text


def test_role_change_is_regrant_and_revokes_sessions(app, idp):
    a = admin_client(app, idp)
    m = grant_target(a, "t-target2", roles=("publisher",))
    t, r = login(app, idp, "t-target2")
    assert r.status_code == 200 and r.json()["roles"] == ["publisher"]
    r = a.put(f"/sandbox/v1/admin/memberships/{m['membership_id']}/roles", headers=H,
              json={"roles": ["publisher", "sandbox_approver"]})
    assert r.status_code == 200, r.text
    new = r.json()
    assert new["previous_membership_id"] == m["membership_id"] and new["membership_id"] != m["membership_id"]
    assert new["roles"] == ["publisher", "sandbox_approver"] and new["revoked_sessions"] == 1
    assert t.get("/sandbox/v1/context").status_code == 401  # the old session died with the old membership
    r = a.put(f"/sandbox/v1/admin/memberships/{new['membership_id']}/roles", headers=H,
              json={"roles": ["tenant_admin", "sandbox_approver"]})
    assert r.status_code == 422 and r.json()["error_code"] == "ROLE_NOT_ASSIGNABLE"
    _, r = login(app, idp, "t-target2")
    assert r.json()["roles"] == ["publisher", "sandbox_approver"] and r.json()["mfa"] is True
    old = a.put(f"/sandbox/v1/admin/memberships/{m['membership_id']}/roles", headers=H, json={"roles": ["viewer"]})
    assert old.status_code == 409 and old.json()["error_code"] == "MEMBERSHIP_INACTIVE"


def test_removal_revokes_the_users_sessions_and_login(app, idp):
    a = admin_client(app, idp)
    m = grant_target(a, "t-remove")
    t, r = login(app, idp, "t-remove")
    assert r.status_code == 200 and t.get("/sandbox/v1/context").status_code == 200
    r = a.post(f"/sandbox/v1/admin/memberships/{m['membership_id']}/remove", headers=H)
    assert r.status_code == 200 and r.json()["active"] is False and r.json()["revoked_sessions"] >= 1
    assert r.json()["revoked_by"] == "dev-tenant-admin"
    assert t.get("/sandbox/v1/context").status_code == 401
    _, r = login(app, idp, "t-remove")
    assert r.status_code == 403 and r.json()["reason"] == "NO_MEMBERSHIP"
    again = a.post(f"/sandbox/v1/admin/memberships/{m['membership_id']}/remove", headers=H)
    assert again.status_code == 409


def test_account_status_suspend_reactivate_disable(app, idp):
    a = admin_client(app, idp)
    _, r = login(app, idp, "dev-suspended")  # seeded suspended
    assert r.status_code == 403 and r.json()["reason"] == "ACCOUNT_SUSPENDED"
    m = grant_target(a, "t-status")
    t, r = login(app, idp, "t-status")
    assert r.status_code == 200
    url = f"/sandbox/v1/admin/accounts/{m['user_id']}/status"
    r = a.put(url, headers=H, json={"status": "suspended", "reason": "investigation"})
    assert r.status_code == 200 and r.json()["previous_status"] == "active" and r.json()["revoked_sessions"] >= 1
    assert t.get("/sandbox/v1/context").status_code == 401
    assert by_actor(a, m["actor_id"])["account_status"] == "suspended"
    _, r = login(app, idp, "t-status")
    assert r.status_code == 403 and r.json()["reason"] == "ACCOUNT_SUSPENDED"
    assert a.put(url, headers=H, json={"status": "active", "reason": "cleared"}).status_code == 200
    t, r = login(app, idp, "t-status")
    assert r.status_code == 200
    assert a.put(url, headers=H, json={"status": "disabled", "reason": "left"}).json()["revoked_sessions"] >= 1
    r = a.put(url, headers=H, json={"status": "active", "reason": "undo"})
    assert r.status_code == 409 and r.json()["error_code"] == "ACCOUNT_DISABLED_TERMINAL"
    _, r = login(app, idp, "t-status")
    assert r.status_code == 403 and r.json()["reason"] == "ACCOUNT_DISABLED"
    r = a.put(f"/sandbox/v1/admin/accounts/{uuid.uuid4()}/status", headers=H, json={"status": "suspended",
                                                                                  "reason": "x"})
    assert r.status_code == 404


def test_session_administration(app, idp):
    a = admin_client(app, idp)
    t1, r1 = login(app, idp, "dev-approver")
    t2, r2 = login(app, idp, "dev-approver")
    assert r1.status_code == r2.status_code == 200
    items = a.get("/sandbox/v1/admin/sessions").json()["items"]
    sids = {s["session_id"] for s in items}
    assert {r1.json()["session_id"], r2.json()["session_id"]} <= sids
    row = next(s for s in items if s["session_id"] == r1.json()["session_id"])
    assert row["mfa"] is True and row["actor_id"] == "dev-approver" and "token" not in json.dumps(row)
    r = a.post(f"/sandbox/v1/admin/sessions/{r1.json()['session_id']}/revoke", headers=H)
    assert r.status_code == 200 and r.json()["revoked_sessions"] == 1
    assert t1.get("/sandbox/v1/context").status_code == 401 and t2.get("/sandbox/v1/context").status_code == 200
    r = a.post("/sandbox/v1/admin/actors/dev-approver/sessions/revoke", headers=H)
    assert r.status_code == 200 and r.json()["revoked_sessions"] >= 1
    assert t2.get("/sandbox/v1/context").status_code == 401
    assert a.post(f"/sandbox/v1/admin/sessions/{'0' * 24}/revoke", headers=H).status_code == 404


def test_cross_tenant_administration_is_denied(app, idp, seeded):
    a = admin_client(app, idp)
    other = seeded["other"]
    o, r = login(app, idp, "t-other-tenant", tenant=T2, brand=B3)
    assert r.status_code == 200
    assert a.post(f"/sandbox/v1/admin/memberships/{other.membership_id}/remove", headers=H).status_code == 404
    assert a.put(f"/sandbox/v1/admin/memberships/{other.membership_id}/roles", headers=H,
                 json={"roles": ["viewer"]}).status_code == 404
    assert a.put(f"/sandbox/v1/admin/accounts/{other.user_id}/status", headers=H,
                 json={"status": "suspended", "reason": "x"}).status_code == 404
    assert a.post(f"/sandbox/v1/admin/sessions/{r.json()['session_id']}/revoke", headers=H).status_code == 404
    assert a.post(f"/sandbox/v1/admin/actors/t-other-{RUN}/sessions/revoke", headers=H).json()[
        "revoked_sessions"] == 0
    assert r.json()["session_id"] not in {s["session_id"] for s in a.get("/sandbox/v1/admin/sessions").json()["items"]}
    assert o.get("/sandbox/v1/context").status_code == 200  # untouched
    # the other tenant's member is no admin of anything
    assert o.get("/sandbox/v1/admin/memberships").json()["error_code"] == "ADMIN_ROLE_REQUIRED"


def test_operator_action_then_independent_mfa_approval(app, idp, admin_engine):
    op, r = login(app, idp, "dev-operator")
    assert r.status_code == 200 and r.json()["roles"] == ["publisher", "sandbox_approver"]
    appr = insert_approval(admin_engine, brand_id=B1, property_id=None, decision="PENDING",
                           subject_ref=f"sandbox:content:b8d-{uuid.uuid4().hex[:6]}", asset_sha256="6" * 64,
                           risk_class="standard", author_id="dev-operator")
    body = {"decision": "approve", "asset_hash": "6" * 64}
    r = op.post(f"/sandbox/v1/approvals/{appr}/decision", headers={**H, "Idempotency-Key": f"i-{uuid.uuid4()}"},
                json=body)
    assert r.status_code == 409 and r.json()["error_code"] == "SELF_APPROVAL"  # existing contract
    _, r = login(app, idp, "dev-approver-nomfa")  # approver without MFA: the role is withheld -> refused
    assert r.status_code == 403 and r.json()["reason"] == "NO_ROLES"
    adm = admin_client(app, idp)
    r = adm.post(f"/sandbox/v1/approvals/{appr}/decision", headers={**H, "Idempotency-Key": f"i-{uuid.uuid4()}"},
                 json=body)
    assert r.status_code == 403  # the tenant admin holds no approval power
    ap, r = login(app, idp, "dev-approver")
    r = ap.post(f"/sandbox/v1/approvals/{appr}/decision", headers={**H, "Idempotency-Key": f"i-{uuid.uuid4()}"},
                json=body)
    assert r.status_code == 200, r.text
    assert r.json()["decision"] == "GO" and r.json()["approver_id"] == "dev-approver"
    with admin_engine.begin() as c:  # a synthetic identity's decision is never recorded as human
        row = c.execute(text("SELECT approver_human, approver_kind FROM approvals WHERE approval_id = :a"),
                        {"a": appr}).one()
    assert tuple(row) == (False, "SANDBOX_SYNTHETIC")
    assert ap.post("/auth/v1/logout").json()["revoked"] is True
    assert ap.get("/sandbox/v1/context").status_code == 401


# ---- denied-login audit ----------------------------------------------------------------------------------------
def test_denied_logins_are_audited_without_token_contents(app, idp, admin_engine, settings, monkeypatch):
    a = admin_client(app, idp)
    reasons = []

    def attempt(user, expect, **kw):
        _, r = login(app, idp, user, **kw)
        assert r.status_code in (401, 403) and r.json()["reason"] == expect, r.text
        reasons.append(expect)

    attempt("t-nobody", "NO_MEMBERSHIP")
    attempt("dev-suspended", "ACCOUNT_SUSPENDED")
    attempt("dev-approver-nomfa", "NO_ROLES")  # recorded as MFA_REQUIRED
    real_sign = idp.key.sign
    monkeypatch.setattr(idp.key, "sign", lambda claims: real_sign({**claims, "aud": "another-client"}))
    attempt("dev-operator", "BAD_AUDIENCE")
    monkeypatch.setattr(idp.key, "sign", lambda claims: real_sign({**claims, "iss": "http://127.0.0.1:9"}))
    attempt("dev-operator", "BAD_ISSUER")
    monkeypatch.setattr(idp.key, "sign", lambda claims: real_sign(claims)[:-6] + "AAAAAA")
    attempt("dev-operator", "BAD_SIGNATURE")
    monkeypatch.setattr(idp.key, "sign", real_sign)
    _, r = login(app, idp, "t-nobody", tenant="tenant-does-not-exist", brand=None)
    assert r.status_code == 403  # refused; no chain is created for an invented tenant
    items = a.get("/sandbox/v1/admin/login-denials?limit=20").json()["items"]
    got = [i["reason"] for i in items[:6]]
    assert sorted(got) == sorted(["NO_MEMBERSHIP", "ACCOUNT_SUSPENDED", "MFA_REQUIRED", "BAD_AUDIENCE", "BAD_ISSUER",
                                  "BAD_SIGNATURE"])
    nobody = next(i for i in items if i["reason"] == "NO_MEMBERSHIP")
    assert nobody["subject_hash"] == subject_hash(settings.audit_hmac_key, idp.issuer, EXTRA["t-nobody"]["sub"])
    assert next(i for i in items if i["reason"] == "BAD_SIGNATURE")["subject_hash"] is None
    with admin_engine.begin() as c:
        rows = c.execute(text("SELECT event::text FROM audit_log WHERE tenant_id = :t AND"
                              " event->'envelope'->>'event_type' = 'auth.login_denied'"), {"t": T1}).scalars().all()
        assert rows and not any(EXTRA["t-nobody"]["sub"] in x or "eyJ" in x for x in rows)
        assert c.execute(text("SELECT count(*) FROM audit_log WHERE tenant_id = 'tenant-does-not-exist'")).scalar() == 0
        chain = audit.load_chain(c, T1)
    assert audit.verify_chain_keys(chain, {settings.audit_key_id: settings.audit_hmac_key})[0]


# ---- readiness -----------------------------------------------------------------------------------------------
def test_readiness_tells_only_the_platform_more_than_ready(app, idp, monkeypatch):
    unknown = client(app)
    unknown.cookies.set(SESSION_COOKIE, "nobody")
    for c in (client(app), unknown, admin_client(app, idp), login(app, idp, "dev-client-viewer")[0]):  # an administrator of a client too
        r = c.get("/auth/v1/readiness")
        assert (r.status_code, r.json()) == (200, {"status": "READY"}), r.text
    r = client(app).get("/auth/v1/readiness", headers={"Authorization": "Bearer unknown"})
    assert (r.status_code, r.json()) == (200, {"status": "READY"})


def test_readiness_endpoint_reports_checks_without_values(app, idp):
    c, r = login(app, idp, "dev-platform-admin", tenant=_op(), brand=None)
    assert r.status_code == 200, r.text
    r = c.get("/auth/v1/readiness")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "READY", body
    assert body["env"] and len(body["checks"]) > 5 and body["missing"] == []
    assert idp.issuer not in r.text and idp.client_id not in r.text and REDIRECT not in r.text


def _src(env: str, **kw):
    base = {"BN_ENV": env, "BN_CONFIG_FILES": "0", **devidp.backend_env("http://127.0.0.1:8189")}
    base.update({k: v for k, v in kw.items() if v is not None})
    for k in [k for k, v in kw.items() if v is None]:
        base.pop(k, None)
    return resolve_sources(base), base


def test_readiness_rules():
    src, env = _src("development")
    assert idp_readiness(src, environ=env)["status"] == "READY"
    src, env = _src("staging")  # http issuer and loopback redirects are development-only
    rep = idp_readiness(src, environ=env)
    assert rep["status"] == "NOT_READY" and {"issuer_https", "redirect_allowlist"} <= set(rep["missing"])
    src, env = _src("development", BN_OIDC_CLIENT_SECRET="inline-value-xyz")
    rep = idp_readiness(src, environ=env)
    assert "client_secret_referenced" in rep["missing"] and "inline-value-xyz" not in json.dumps(rep)
    src, env = _src("development", BN_OIDC_CLIENT_SECRET_REF="BN_TEST_REF_ABSENT")
    assert "client_secret_referenced" in idp_readiness(src, environ=env)["missing"]
    src, env = _src("development", BN_OIDC_REDIRECT_ALLOWLIST=json.dumps(["http://127.0.0.1:3100/*"]))
    assert "redirect_allowlist" in idp_readiness(src, environ=env)["missing"]
    src, env = _src("development", BN_OIDC_ALLOWED_ALGS=json.dumps(["HS256"]))
    assert "allowed_algorithms" in idp_readiness(src, environ=env)["missing"]
    src, env = _src("development", BN_OIDC_CLIENT_ID="bn-*")
    assert "audience_exact" in idp_readiness(src, environ=env)["missing"]
    src, env = _src("development", BN_OIDC_MFA_PRIVILEGED_ROLES=json.dumps(["sandbox_approver"]))
    assert "mfa_privileged_roles" in idp_readiness(src, environ=env)["missing"]
    src, env = _src("production", BN_OIDC_ISSUER=None, BN_PROTO_DEV_TOKENS='{"t": {}}')
    rep = idp_readiness(src, environ=env)
    assert rep["status"] == "NOT_READY" and "dev_auth_disabled_when_deployed" in rep["missing"]
    src, env = _src("development", BN_OIDC_ISSUER=None)
    assert idp_readiness(src, environ=env)["status"] == "PENDING"


# ---- migration 0017 ------------------------------------------------------------------------------------------
def test_account_status_table_forced_rls_minimal_grants_and_terminal_disable(admin_engine, db, seeded, idp):
    from brain_nexus.config.settings import APP_ROLE

    with admin_engine.begin() as c:
        rls = c.execute(text("SELECT relrowsecurity, relforcerowsecurity FROM pg_class"
                             " WHERE relname = 'tenant_account_status'")).one()
        assert tuple(rls) == (True, True)
        privs = set(c.execute(text("SELECT privilege_type FROM information_schema.role_table_grants WHERE"
                                   " table_name = 'tenant_account_status' AND grantee = :r"), {"r": APP_ROLE}).scalars())
        assert "DELETE" not in privs and "TRUNCATE" not in privs and {"SELECT", "INSERT"} <= privs
    with db.engine.begin() as c:  # without a tenant claim nothing is visible
        assert c.execute(text("SELECT count(*) FROM tenant_account_status")).scalar() == 0
    with db.engine.begin() as c:
        c.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": T2})
        assert c.execute(text("SELECT count(*) FROM tenant_account_status WHERE tenant_id = :t"),
                         {"t": T1}).scalar() == 0
    uid = seeded["other"].user_id
    with db.engine.begin() as c:
        c.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": T2})
        c.execute(text("INSERT INTO tenant_account_status (tenant_id, user_id, status, reason, changed_by)"
                       " VALUES (:t, :u, 'disabled', 'test', 'test')"), {"t": T2, "u": uid})
    with pytest.raises(Exception), db.engine.begin() as c:
        c.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": T2})
        c.execute(text("UPDATE tenant_account_status SET status = 'active' WHERE user_id = :u"), {"u": uid})
    with pytest.raises(Exception), db.engine.begin() as c:
        c.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": T2})
        c.execute(text("DELETE FROM tenant_account_status WHERE user_id = :u"), {"u": uid})


# ---- Mission 41 lane I: dev identity for both portals (operator instruction 2026-12-24; development only) ----------
def _op() -> str:
    from brain_nexus.core.clients import operator_tenant

    return operator_tenant()


def test_m41li_seed_grants_the_platform_admin_in_the_operator_tenant_and_the_viewer_in_the_client_brand(seeded, idp, db,
                                                                                                      settings):
    lines = seeded["lines"]
    assert any(x.startswith("granted dev-platform-admin -> dev-platform-admin ['platform_admin'] (tenant-wide) in "
                            + _op()) for x in lines), lines
    assert any(x.startswith(f"granted dev-client-viewer -> dev-client-viewer ['client_viewer'] {B1}") for x in lines), lines
    again = dev_identity_seed.seed(db, settings, issuer=idp.issuer, tenant_id=T1, brand_id=B1)
    assert {x.split()[1] for x in again if x.startswith("kept")} >= {"dev-platform-admin", "dev-client-viewer"}
    with db.engine.begin() as c:  # the operator membership: human, tenant-wide, internal; the viewer's: client kind
        c.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": _op()})
        row = c.execute(text("SELECT kind, human, brand_id, roles FROM tenant_memberships WHERE tenant_id = :t"
                             " AND actor_id = 'dev-platform-admin' AND active"), {"t": _op()}).one()
        assert (row.kind, row.human, row.brand_id, list(row.roles)) == ("internal", True, None, ["platform_admin"])
        c.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": T1})
        row = c.execute(text("SELECT kind, human, brand_id, roles FROM tenant_memberships WHERE tenant_id = :t"
                             " AND actor_id = 'dev-client-viewer' AND active"), {"t": T1}).one()
        assert (row.kind, row.human, row.brand_id, list(row.roles)) == ("client", False, B1, ["client_viewer"])


def test_m41li_platform_admin_signs_in_to_the_operator_tenant_and_gets_the_super_admin_portal(app, idp):
    c, r = login(app, idp, "dev-platform-admin", tenant=_op(), brand=None)
    assert r.status_code == 200, r.text
    assert r.json()["roles"] == ["platform_admin"] and r.json()["mfa"] is True
    me = c.get("/sandbox/v1/portal/me")
    assert me.status_code == 200, me.text
    b = me.json()
    assert (b["portal"], b["platform_role"], b["client_role"], b["tenant_id"], b["brand_id"], b["human"]) == (
        "super_admin", "platform_admin", None, _op(), None, True)
    assert {"clients.manage", "clients.read_all", "content.read_all_clients", "platform.health"} <= set(b["permissions"])
    for path in ("/sandbox/v1/platform/overview", "/sandbox/v1/platform/clients", "/sandbox/v1/platform/plans"):
        r = c.get(path)
        assert r.status_code == 200, (path, r.text[:300])
    # the same identity has no membership in a client tenant: it cannot sign in there (no implicit client access)
    _, r = login(app, idp, "dev-platform-admin", tenant=T1, brand=None)
    assert r.status_code == 403 and r.json()["reason"] == "NO_MEMBERSHIP", r.text


def test_m41li_platform_admin_without_mfa_cannot_sign_in(app, idp, db):
    DbMembershipStore(db).grant(issuer=idp.issuer, subject=EXTRA["t-padmin-nomfa"]["sub"],
                                actor_id=f"t-padmin-nomfa-{RUN}", tenant_id=_op(), brand_id=None, property_id=None,
                                roles=("platform_admin",), human=True, created_by="test")
    _, r = login(app, idp, "t-padmin-nomfa", tenant=_op(), brand=None)
    assert r.status_code == 403 and r.json()["reason"] == "NO_ROLES", r.text  # privileged role withheld without MFA


def test_m41li_client_viewer_signs_in_to_a_read_only_client_portal(app, idp):
    c, r = login(app, idp, "dev-client-viewer", tenant=T1, brand=B1)
    assert r.status_code == 200, r.text
    assert r.json()["roles"] == ["client_viewer"]
    b = c.get("/sandbox/v1/portal/me").json()
    assert (b["portal"], b["client_role"], b["platform_role"], b["tenant_id"], b["brand_id"]) == (
        "client", "client_viewer", None, T1, B1)
    assert "content.decide" not in b["permissions"] and "automations.author" not in b["permissions"]
    assert c.get("/sandbox/v1/content/items?limit=5").status_code == 200  # reads its own client's content
    r = c.get("/sandbox/v1/approvals")  # a team-only surface
    assert r.status_code == 403 and r.json()["error_code"] == "FORBIDDEN", r.text
    r = c.get("/sandbox/v1/platform/clients")
    assert r.status_code == 403, r.text
    r = c.post("/sandbox/v1/admin/memberships", headers=H, json={"subject": "x", "actor_id": "x", "roles": ["viewer"]})
    assert r.status_code == 403, r.text


def test_m41li_platform_admin_is_never_assignable_through_the_admin_api_or_configuration(app, idp):
    a = admin_client(app, idp)
    r = a.post("/sandbox/v1/admin/memberships", headers=H, json={
        "subject": EXTRA["t-target"]["sub"], "actor_id": f"x-padmin-{RUN}", "brand_id": None, "roles": ["platform_admin"]})
    assert (r.status_code, r.json()["error_code"]) == (422, "ROLE_NOT_ASSIGNABLE"), r.text
    from brain_nexus.config.environment import ConfigError
    from brain_nexus.core.identity_admin import AdminPolicy

    with pytest.raises(ConfigError):
        AdminPolicy.from_sources({"BN_AUTH_ADMIN_ASSIGNABLE_ROLES": json.dumps(["publisher", "platform_admin"])}, None)


def test_m41li_dev_provider_role_maps_keep_internal_and_client_groups_apart(idp):
    from brain_nexus.core.oidc import RoleMapping

    env = devidp.backend_env(idp.issuer)
    internal = json.loads(env["BN_OIDC_ROLE_MAP"])
    client_map = json.loads(env["BN_OIDC_CLIENT_ROLE_MAP"])
    assert internal["bn-platform-admins"] == ["platform_admin"] and client_map == {"bn-client-viewers": ["client_viewer"]}
    m = RoleMapping(claim="groups", internal={k: frozenset(v) for k, v in internal.items()},
                    client={k: frozenset(v) for k, v in client_map.items()})
    # a client group never yields an internal power, even when combined with an internal group
    assert m.roles_for({"groups": ["bn-client-viewers", "bn-platform-admins"]}) == frozenset({"client_viewer"})
    assert m.roles_for({"groups": ["bn-platform-admins"]}) == frozenset({"platform_admin"})
