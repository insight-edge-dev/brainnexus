"""Mission 47 (PROPOSED ADR-0086): one action in the application changes both sides, the application and the sign-in service (throwaway database; the
sign-in service is ``keycloak_stand_in``, not Keycloak). Sessions are real rows of signed-in people with a second step; everybody is invented."""

from __future__ import annotations

import json
import uuid
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from brain_nexus.config.environment import ConfigError
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientStore, operator_tenant
from brain_nexus.core.contracts import Scope
from brain_nexus.core.identity_admin import bootstrap_platform_admin
from brain_nexus.core.invitations import InvitationStore
from brain_nexus.core.oidc import DEFAULT_PRIVILEGED_ROLES
from brain_nexus.core.sessions import SESSION_COOKIE
from brain_nexus.core.sign_in_accounts import AccountsConfig, Provider, SignInAccounts
from brain_nexus.tests.keycloak_stand_in import Keycloak
from brain_nexus.tests.test_b8d_identity_admin import app, idp, seeded  # noqa: F401 - fixtures

ISSUER, SECRET = "https://sign-in.example.test/realms/test", "s" * 40
ROLES = {"tenant_admin": "bn-client-admins", "sandbox_approver": "bn-client-approvers", "financial_reviewer": "bn-financial-reviewers",
         "brand_editor": "bn-client-editors", "publisher": "bn-client-publishers", "sandbox_reviewer": "bn-client-reviewers",
         "client_viewer": "bn-client-viewers", "billing_approver": "bn-billing-approvers", "release_reviewer": "bn-release-reviewers",
         "release_human": "bn-release-approvers"}
ADMINS = "bn-platform-admins"
PRIVILEGED = frozenset({"platform_admin", "tenant_admin", "sandbox_approver", "financial_reviewer", "billing_approver", "release_reviewer", "release_human"})


class World:
    def __init__(self, app, db, settings, admin_engine, *, mail=True):  # noqa: F811
        self.app, self.db, self.settings, self.admin_engine = app, db, settings, admin_engine
        self.tag = uuid.uuid4().hex[:6]
        self.kc = Keycloak([*ROLES.values(), ADMINS], SECRET)
        self.rt = app.state.sandbox.auth_runtime
        self.a, self.b = f"m47a-{self.tag}", f"m47b-{self.tag}"
        bootstrap_platform_admin(db, settings, issuer=ISSUER, subject=self.kc.add(self.mail("owner"), ADMINS, otp=True)["id"], actor_id="owner")
        self.owner = self.session("owner", "platform_admin", operator_tenant())
        me = Principal(actor_id="owner", roles=frozenset({"platform_admin"}), human=True, scope=Scope(tenant_id=operator_tenant(), brand_id=None, property_id=None))
        for t in (self.a, self.b):
            ClientStore(db, settings).create(me, {"tenant_id": t, "display_name": t, "brands": [{"brand_id": f"{t}-brand", "name": t}]})
        self.set_mail(mail)
        self.boss_a, self.boss_b = (self.member(f"boss-{x}", "tenant_admin", t, "bn-client-admins") for x, t in (("a", self.a), ("b", self.b)))

    def mail(self, name: str) -> str:
        return f"{name}-{self.tag}@example.test"

    def set_mail(self, on: bool, environ: dict | None = None) -> None:
        cfg = AccountsConfig(url="http://proxy:8081", realm="test", issuer=ISSUER, client_id="brain-nexus-people", secret=SECRET, mail=on, groups=ROLES,
                             admin_groups=frozenset({ADMINS}), privileged=PRIVILEGED)
        self.rt.accounts = SignInAccounts(self.db, self.settings, cfg, Provider(cfg, httpx.MockTransport(self.kc)), environ or {})

    def session(self, actor: str, role: str, tenant: str, *, mfa: bool = True, method: str = "oidc") -> TestClient:
        with self.db.scoped(tenant) as c:
            m = c.execute(text("SELECT membership_id, user_id FROM tenant_memberships WHERE tenant_id=:t AND actor_id=:a AND active"),
                          {"t": tenant, "a": actor}).one()
        p = Principal(actor_id=actor, roles=frozenset({role}), human=True, scope=Scope(tenant_id=tenant, brand_id=None, property_id=None))
        tok, _ = self.rt.sessions.create(p, auth_method=method, issuer=ISSUER, subject="x", mfa=mfa, user_id=str(m.user_id), membership_id=str(m.membership_id))
        return TestClient(self.app, base_url="https://testserver", cookies={SESSION_COOKIE: tok}, headers={"Origin": "https://app.example.test"})

    def member(self, actor: str, role: str, tenant: str, *groups: str, sub: str | None = None) -> TestClient:
        """Somebody who was there before: on both sides, with a team entry."""
        sub = sub or self.kc.add(self.mail(actor), *groups, otp=role in PRIVILEGED)["id"]
        with self.db.scoped(tenant) as c:
            c.execute(text("SELECT set_config('app.oidc_issuer', :i, true), set_config('app.oidc_subject', :s, true)"), {"i": ISSUER, "s": sub})
            c.execute(text("INSERT INTO users (issuer, subject) VALUES (:i, :s) ON CONFLICT DO NOTHING"), {"i": ISSUER, "s": sub})
            uid = c.execute(text("SELECT user_id FROM users WHERE issuer=:i AND subject=:s"), {"i": ISSUER, "s": sub}).scalar_one()
            c.execute(text("INSERT INTO tenant_memberships (user_id, tenant_id, actor_id, roles, kind, human, created_by) VALUES (:u, :t, :a, :r, :k, true, 'test')"),
                      {"u": uid, "t": tenant, "a": actor, "r": [role], "k": "client" if role == "client_viewer" else "internal"})
            c.execute(text("INSERT INTO client_team_members (tenant_id, actor_id, display_name, roles, status, created_by, updated_by, access_mode, include_new_brands,"
                           " user_id) VALUES (:t, :a, :a, :r, 'active', 'test', 'test', 'all', true, :u)"), {"t": tenant, "a": actor, "r": [role], "u": uid})
        return self.session(actor, role, tenant)

    def invite(self, who: TestClient, tenant: str, name: str, *roles: str, status: int = 201, key: str | None = None, **more):
        r = who.post(f"/sandbox/v1/clients/{tenant}/invitations", headers={"Idempotency-Key": key} if key else {},
                     json={"actor_id": f"{name}.{self.tag}", "display_name": name, "roles": list(roles), "email": self.mail(name), **more})
        assert r.status_code == status, r.text
        return r.json()

    def accept(self, tenant: str, inv: dict, name: str) -> None:
        """The person signs in at the provider with the invitation: what the provider says is what stands there now."""
        u = self.kc.by(self.mail(name))
        assert u["enabled"] and u["emailVerified"]
        InvitationStore(self.db, self.settings).accept(
            tenant_id=tenant, token=inv["token"], issuer=ISSUER, claims={"sub": u["id"], "email": u["email"], "email_verified": True},
            idp_roles=frozenset(r for r, g in ROLES.items() if g in u["_groups"]))

    def joined(self, who: TestClient, tenant: str, name: str, *roles: str) -> str:
        inv = self.invite(who, tenant, name, *roles)
        self.kc.finished(self.mail(name), otp=bool(PRIVILEGED & set(roles)))
        self.accept(tenant, inv, name)
        return f"{name}.{self.tag}"

    def groups(self, name: str) -> set[str]:
        return self.kc.by(self.mail(name))["_groups"]

    def version(self, tenant: str, actor: str) -> int:
        return next(m["version"] for m in self.owner.get(f"/sandbox/v1/clients/{tenant}/team").json()["items"] if m["actor_id"] == actor)

    def lifecycle(self, who: TestClient, tenant: str, actor: str, to: str, status: int = 200) -> dict:
        r = who.post(f"/sandbox/v1/clients/{tenant}/team/{actor}/lifecycle", json={"to": to, "expected_version": self.version(tenant, actor), "reason": "a test"})
        assert r.status_code == status, r.text
        return r.json()

    def roles(self, who: TestClient, tenant: str, actor: str, *roles: str, status: int = 200) -> dict:
        r = who.post(f"/sandbox/v1/clients/{tenant}/team/{actor}/roles", json={"roles": list(roles), "expected_version": self.version(tenant, actor)})
        assert r.status_code == status, r.text
        return r.json()

    def sign_in(self, who: TestClient, tenant: str, actor: str, status: int = 200, **body) -> dict:
        r = who.post(f"/sandbox/v1/clients/{tenant}/team/{actor}/sign-in", json=body)
        assert r.status_code == status, r.text
        return r.json()

    def state(self, who: TestClient, tenant: str, actor: str) -> dict:
        r = who.get(f"/sandbox/v1/clients/{tenant}/team/{actor}/sign-in")
        assert r.status_code == 200, r.text
        return r.json()

    def events(self, tenant: str) -> list[dict]:
        with self.db.scoped(tenant) as c:
            return [r[0] for r in c.execute(text("SELECT event FROM audit_log WHERE tenant_id=:t ORDER BY chain_index"), {"t": tenant})]


@pytest.fixture()
def world(app, db, settings, admin_engine, monkeypatch):  # noqa: F811
    monkeypatch.setenv("BN_PLATFORM_OPERATOR_TENANT", f"platform-operator-m47-{uuid.uuid4().hex[:6]}")
    return lambda **kw: World(app, db, settings, admin_engine, **kw)


# ---- inviting --------------------------------------------------------------------------------------------------------------------------------
def test_an_invitation_makes_the_account_and_the_person_can_use_it(world):
    w = world()
    inv = w.invite(w.owner, w.a, "ann", "sandbox_approver")
    u = w.kc.by(w.mail("ann"))
    assert inv["sign_in"]["done"] is True and inv["sign_in"]["one_time_password"] is None and inv["token"]
    assert u["_groups"] == {"bn-client-approvers"} and u["emailVerified"] is False and set(u["requiredActions"]) == {"UPDATE_PASSWORD", "CONFIGURE_TOTP"}
    assert w.kc.mails == [(w.mail("ann"), ["VERIFY_EMAIL", "UPDATE_PASSWORD", "CONFIGURE_TOTP"])]
    w.kc.finished(w.mail("ann"), otp=True)
    w.accept(w.a, inv, "ann")
    s = w.state(w.owner, w.a, f"ann.{w.tag}")
    assert (s["account"], s["fits"], s["second_step"], s["may_renew"]) == ("ready", True, True, True)
    e = [x for x in w.events(w.a) if x["envelope"]["event_type"].startswith("identity.sign_in")]
    assert [x["envelope"]["event_type"] for x in e] == ["identity.sign_in_account_changed"] and e[0]["detail"]["made"] is True
    assert w.mail("ann") not in json.dumps(w.events(w.a)) and u["id"] not in json.dumps(w.events(w.a))


def test_an_administrator_of_a_client_invites_too_but_only_there(world):
    w = world()
    assert w.invite(w.boss_a, w.a, "bea", "brand_editor")["sign_in"]["done"] is True and w.groups("bea") == {"bn-client-editors"}
    n = len(w.kc.users)
    assert w.invite(w.boss_a, w.b, "eve", "brand_editor", status=403)["error_code"] == "SCOPE_DENIED"
    editor = w.member("ed", "brand_editor", w.a, "bn-client-editors")
    assert w.invite(editor, w.a, "eve", "brand_editor", status=403)["error_code"] == "CLIENT_ADMIN_REQUIRED"
    assert len(w.kc.users) == n + 1


def test_the_reviewer_of_the_platform_is_invited_the_same_way(world):
    w = world()
    actor = w.joined(w.owner, operator_tenant(), "rita", "financial_reviewer")
    assert w.groups("rita") == {"bn-financial-reviewers"} and w.state(w.owner, operator_tenant(), actor)["fits"] is True


@pytest.mark.parametrize("roles,code", [(["platform_admin"], "ROLE_NOT_ALLOWED"), (["agent"], "ROLE_NOT_ALLOWED"), (["viewer"], "ROLE_WITHOUT_SIGN_IN"),
                                        (["tenant_admin", "sandbox_approver"], "ADMIN_APPROVER_SEPARATION"), (["client_viewer", "publisher"], "VALIDATION_FAILED"),
                                        (["tenant_admin", "billing_approver"], "ADMIN_APPROVER_SEPARATION"), (["publisher", "billing_approver"], "ROLE_ALONE")])
def test_roles_that_are_never_given_make_nothing(world, roles, code):
    w = world()
    n = len(w.kc.users)
    assert w.invite(w.owner, w.a, "x", *roles, status=422)["error_code"] == code
    assert len(w.kc.users) == n and w.owner.get(f"/sandbox/v1/clients/{w.a}/invitations").json()["total"] == 0


def test_the_account_of_a_platform_administrator_is_never_touched(world):
    w = world()
    before = json.dumps(w.kc.by(w.mail("owner")), default=sorted)
    said = w.invite(w.boss_a, w.a, "owner", "brand_editor", status=409)
    assert said["error_code"] == "ADDRESS_NOT_POSSIBLE" and "administrator" not in said["message"]  # a client learns nothing
    assert "platform administrator" in w.invite(w.owner, w.a, "owner", "brand_editor", status=409)["message"]
    w.kc.add(w.mail("future"), ADMINS)  # not one here yet: the group alone is enough to keep away
    w.invite(w.owner, w.a, "future", "brand_editor", status=409)
    assert w.groups("future") == {ADMINS} and json.dumps(w.kc.by(w.mail("owner")), default=sorted) == before
    assert not any(w.kc.groups[ADMINS] in c for c in w.kc.calls)


# ---- without an e-mail service --------------------------------------------------------------------------------------------------------------
def test_without_mail_only_the_platform_gives_a_password_that_works_once(world):
    w = world(mail=False)
    assert w.invite(w.boss_a, w.a, "cyd", "publisher", status=409)["error_code"] == "SIGN_IN_BY_PLATFORM"
    assert w.invite(w.owner, w.a, "cyd", "publisher", status=422)["error_code"] == "ADDRESS_NOT_CHECKED"
    assert not any(u["email"] == w.mail("cyd") for u in w.kc.users.values())
    inv = w.invite(w.owner, w.a, "cyd", "publisher", key=f"key-{w.tag}-1", address_checked=True)
    pw, u = inv["sign_in"]["one_time_password"], w.kc.by(w.mail("cyd"))
    assert len(pw) == 20 and pw == u["_last"] and u["emailVerified"] is True and "UPDATE_PASSWORD" in u["requiredActions"] and w.kc.mails == []
    again = w.invite(w.owner, w.a, "cyd", "publisher", key=f"key-{w.tag}-1", status=200, address_checked=True)
    assert again["token"] is None and again["sign_in"] is None and u["_last"] == pw  # shown once; a repeated request changes nothing
    for t in (w.a, operator_tenant()):
        assert pw not in json.dumps(w.events(t))
    assert w.owner.get(f"/sandbox/v1/clients/{w.a}/sign-in-service").json() == {"managed": True, "mail": False, "roles": sorted(ROLES), "may_invite": True}
    assert w.boss_a.get(f"/sandbox/v1/clients/{w.a}/sign-in-service").json()["may_invite"] is False


# ---- one side fails ------------------------------------------------------------------------------------------------------------------------
def test_a_service_that_is_away_stops_an_invitation_before_anything(world):
    w = world()
    w.kc.down = True
    r = w.invite(w.owner, w.a, "dan", "publisher", status=503)
    assert r["error_code"] == "SIGN_IN_SERVICE_DOWN" and "Nothing was done" in r["message"]
    assert w.owner.get(f"/sandbox/v1/clients/{w.a}/invitations").json()["total"] == 0


@pytest.mark.parametrize("part", ["POST /admin/realms/test/users", "/groups/", "/execute-actions-email"])
def test_a_half_done_invitation_says_so_and_a_repeat_finishes_it(world, part):
    w = world()
    w.kc.fail = part
    inv = w.invite(w.owner, w.a, "dan", "sandbox_approver")
    assert inv["token"] and inv["sign_in"]["done"] is False and "internal words" not in json.dumps(inv)
    actor = f"dan.{w.tag}"
    assert w.sign_in(w.owner, w.a, actor, action="repeat")["done"] is False
    w.kc.fail = None
    assert w.sign_in(w.owner, w.a, actor, action="repeat")["done"] is True and len(w.kc.mails) == 1
    assert w.groups("dan") == {"bn-client-approvers"} and len([u for u in w.kc.users.values() if u["email"] == w.mail("dan")]) == 1
    w.kc.finished(w.mail("dan"), otp=True)
    w.accept(w.a, inv, "dan")
    assert w.sign_in(w.owner, w.a, actor, action="repeat")["done"] is True and len(w.kc.mails) == 1  # nothing more to do


def test_suspending_counts_at_once_here_and_a_repeat_finishes_it_there(world):
    w = world()
    actor = w.joined(w.owner, w.a, "fay", "publisher")
    s = w.session(actor, "publisher", w.a)
    w.kc.down = True
    out = w.lifecycle(w.boss_a, w.a, actor, "suspended")
    assert out["status"] == "suspended" and out["effects"]["revoked_sessions"] == 1 and out["sign_in"]["done"] is False
    assert s.get("/sandbox/v1/context").status_code == 401 and w.kc.by(w.mail("fay"))["enabled"] is True
    w.kc.down = False
    assert w.state(w.boss_a, w.a, actor)["fits"] is False
    assert w.sign_in(w.boss_a, w.a, actor, action="repeat")["done"] is True
    u = w.kc.by(w.mail("fay"))
    assert u["enabled"] is False and u["_groups"] == set() and u["_out"] >= 1
    assert w.lifecycle(w.boss_a, w.a, actor, "active")["sign_in"]["done"] is True
    assert u["enabled"] is True and u["_groups"] == {"bn-client-publishers"}
    assert w.lifecycle(w.boss_a, w.a, actor, "removed")["sign_in"]["done"] is True and u["enabled"] is False and u["id"] in w.kc.users


# ---- roles ----------------------------------------------------------------------------------------------------------------------------------
def test_roles_are_given_and_taken_on_both_sides(world):
    w = world()
    actor = w.joined(w.owner, w.a, "gus", "publisher")
    s = w.session(actor, "publisher", w.a)
    out = w.roles(w.boss_a, w.a, actor, "publisher", "sandbox_approver")
    assert out["roles"] == ["publisher", "sandbox_approver"] and out["revoked_sessions"] == 1 and out["sign_in"]["done"] is True
    assert s.get("/sandbox/v1/context").status_code == 401
    assert w.groups("gus") == {"bn-client-publishers", "bn-client-approvers"} and "CONFIGURE_TOTP" in w.kc.by(w.mail("gus"))["requiredActions"]
    with w.db.scoped(w.a) as c:
        held = c.execute(text("SELECT roles FROM tenant_memberships WHERE tenant_id=:t AND actor_id=:a AND active"), {"t": w.a, "a": actor}).scalars().all()
    assert held == [["publisher", "sandbox_approver"]]
    assert w.roles(w.boss_a, w.a, actor, "sandbox_reviewer")["roles"] == ["sandbox_reviewer"] and w.groups("gus") == {"bn-client-reviewers"}
    assert w.roles(w.owner, w.a, actor, "tenant_admin")["sign_in"]["done"] is True and w.groups("gus") == {"bn-client-admins"}
    assert w.roles(w.owner, w.a, actor, "client_viewer")["roles"] == ["client_viewer"] and w.groups("gus") == {"bn-client-viewers"}


def test_nobody_raises_themselves_and_the_last_administrator_stays(world):
    w = world()
    for roles in (["tenant_admin"], ["publisher"], ["sandbox_approver"]):
        assert w.roles(w.boss_a, w.a, "boss-a", *roles, status=403)["error_code"] == "SELF_ESCALATION"
    assert w.roles(w.owner, w.a, "boss-a", "publisher", status=409)["error_code"] == "LAST_ADMIN"
    assert w.lifecycle(w.owner, w.a, "boss-a", "suspended", status=409)["error_code"] == "LAST_ADMIN"
    assert w.sign_in(w.boss_a, w.a, "boss-a", status=403, action="repeat")["error_code"] == "SELF_ADMINISTRATION"
    assert w.roles(w.owner, w.a, "boss-a", "tenant_admin", "sandbox_approver", status=422)["error_code"] == "ADMIN_APPROVER_SEPARATION"
    assert w.groups("boss-a") == {"bn-client-admins"}
    r = w.boss_a.post(f"/sandbox/v1/clients/{w.b}/team/boss-b/roles", json={"roles": ["publisher"], "expected_version": 0})
    assert r.status_code == 403 and r.json()["error_code"] == "SCOPE_DENIED"


# ---- one person, two clients ---------------------------------------------------------------------------------------------------------------
def test_what_another_client_gives_stays(world):
    w = world()
    at_a = w.joined(w.owner, w.a, "hal", "publisher")
    inv = w.invite(w.boss_b, w.b, "hal", "brand_editor")
    assert "have an account" not in inv["sign_in"]["text"] or "Somebody who has" in inv["sign_in"]["text"]
    assert w.groups("hal") == {"bn-client-publishers", "bn-client-editors"} and len(w.kc.mails) == 1  # no second password link
    w.accept(w.b, inv, "hal")
    w.lifecycle(w.boss_a, w.a, at_a, "suspended")
    assert w.kc.by(w.mail("hal"))["enabled"] is True and w.groups("hal") == {"bn-client-editors"}
    assert w.sign_in(w.boss_b, w.b, at_a, status=200, action="renew", spoke_with_person=True)["done"] is True  # nothing at A any more
    w.lifecycle(w.boss_a, w.a, at_a, "active")
    assert w.sign_in(w.boss_b, w.b, at_a, status=403, action="renew", spoke_with_person=True)["error_code"] == "SIGN_IN_BY_PLATFORM"
    assert w.state(w.boss_b, w.b, at_a)["may_renew"] is False and w.state(w.owner, w.b, at_a)["may_renew"] is True


def test_an_open_invitation_elsewhere_keeps_its_group(world):
    w = world()
    at_a = w.joined(w.owner, w.a, "ivy", "publisher")
    inv = w.invite(w.boss_b, w.b, "ivy", "brand_editor")
    w.lifecycle(w.boss_a, w.a, at_a, "removed")
    assert w.groups("ivy") == {"bn-client-editors"} and w.kc.by(w.mail("ivy"))["enabled"] is True
    w.accept(w.b, inv, "ivy")


def test_a_withdrawn_invitation_takes_the_account_back(world):
    w = world()
    inv = w.invite(w.boss_a, w.a, "jon", "publisher")
    r = w.boss_a.post(f"/sandbox/v1/clients/{w.a}/invitations/{inv['invitation_id']}/revoke", json={"expected_version": inv["version"], "reason": "wrong person"})
    assert r.status_code == 200 and r.json()["sign_in"]["done"] is True
    assert w.kc.by(w.mail("jon"))["enabled"] is False and w.groups("jon") == set()
    assert w.invite(w.boss_b, w.b, "jon", "brand_editor")["sign_in"]["done"] is True and w.kc.by(w.mail("jon"))["enabled"] is True


def test_a_viewer_and_a_maker_need_two_addresses(world):
    w = world()
    w.joined(w.owner, w.a, "kim", "client_viewer")
    assert w.invite(w.boss_b, w.b, "kim", "publisher", status=409)["error_code"] == "ADDRESS_NOT_POSSIBLE"
    assert w.groups("kim") == {"bn-client-viewers"}


def test_an_account_switched_off_on_the_server_is_not_switched_on_by_a_client(world):
    w = world()
    actor = w.joined(w.owner, w.a, "leo", "publisher")
    u = w.kc.by(w.mail("leo"))
    u["enabled"] = False  # idp_admin.sh disable
    assert w.sign_in(w.boss_a, w.a, actor, action="repeat")["done"] is False and u["enabled"] is False
    assert w.invite(w.boss_b, w.b, "leo", "publisher", status=409)["error_code"] == "ADDRESS_NOT_POSSIBLE"
    assert w.sign_in(w.owner, w.a, actor, action="repeat")["done"] is True and u["enabled"] is True


# ---- a lost phone --------------------------------------------------------------------------------------------------------------------------
def test_a_new_sign_in_ends_the_old_one_completely(world):
    w = world()
    actor = w.joined(w.owner, w.a, "mia", "sandbox_approver")
    s, u = w.session(actor, "sandbox_approver", w.a), w.kc.by(w.mail("mia"))
    assert w.sign_in(w.boss_a, w.a, actor, status=422, action="renew")["error_code"] == "PERSON_NOT_CHECKED" and u["_cred"]
    out = w.sign_in(w.boss_a, w.a, actor, action="renew", spoke_with_person=True)
    assert out["done"] is True and out["one_time_password"] is None and u["_cred"] == {} and s.get("/sandbox/v1/context").status_code == 401
    assert w.kc.mails[-1] == (w.mail("mia"), ["VERIFY_EMAIL", "UPDATE_PASSWORD", "CONFIGURE_TOTP"])
    w.set_mail(False)
    assert w.sign_in(w.boss_a, w.a, actor, status=409, action="renew", spoke_with_person=True)["error_code"] == "SIGN_IN_BY_PLATFORM"
    assert len(w.sign_in(w.owner, w.a, actor, action="renew", spoke_with_person=True)["one_time_password"]) == 20
    w.kc.down = True
    s = w.session(actor, "sandbox_approver", w.a)
    assert w.sign_in(w.owner, w.a, actor, action="renew", spoke_with_person=True)["done"] is False


def test_the_sessions_here_end_even_when_the_service_stops_half_way(world):
    w = world()
    actor = w.joined(w.owner, w.a, "ned", "publisher")
    s = w.session(actor, "publisher", w.a)
    w.kc.fail = "/logout"
    assert w.sign_in(w.owner, w.a, actor, action="renew", spoke_with_person=True)["done"] is False
    assert s.get("/sandbox/v1/context").status_code == 401


# ---- who may do it --------------------------------------------------------------------------------------------------------------------------
def test_no_session_without_a_second_step_and_no_program_of_an_ai_gives_access(world):
    w = world()
    n = len(w.kc.users)
    # Without the second step the administrator's role is not there at all: the session holds no role of the team entry.
    # A session of a development token holds the role, but no person signed in for it.
    for how, code in (({"mfa": False}, "TEAM_ROLES_EXCLUDED"), ({"method": "dev_token"}, "ADMIN_SESSION_REQUIRED")):
        assert w.invite(w.session("boss-a", "tenant_admin", w.a, **how), w.a, "x", "publisher", status=403)["error_code"] == code
    assert len(w.kc.users) == n and w.invite(w.boss_a, w.a, "y", "publisher") and len(w.kc.users) == n + 1
    actor = w.joined(w.owner, w.a, "oda", "publisher")
    w.set_mail(True, environ={"CLAUDECODE": "1"})
    assert w.invite(w.owner, w.a, "x", "publisher", status=409)["error_code"] == "AGENT_OR_CI_SESSION"
    assert w.roles(w.owner, w.a, actor, "publisher", "brand_editor", status=409)["error_code"] == "AGENT_OR_CI_SESSION"
    assert w.lifecycle(w.owner, w.a, actor, "suspended")["sign_in"]["done"] is True  # taking away always works
    assert w.lifecycle(w.owner, w.a, actor, "active", status=409)["error_code"] == "AGENT_OR_CI_SESSION"
    assert len(w.kc.users) == n + 2


def test_the_page_people_and_access_of_a_client_keeps_both_sides_in_step(world):
    w = world()
    actor = w.joined(w.owner, w.a, "pam", "publisher")
    m = next(x for x in w.boss_a.get("/sandbox/v1/admin/memberships").json()["items"] if x["actor_id"] == actor)
    r = w.boss_a.put(f"/sandbox/v1/admin/accounts/{m['user_id']}/status", json={"status": "suspended", "reason": "on leave"})
    assert r.status_code == 200 and r.json()["sign_in"]["done"] is True and w.kc.by(w.mail("pam"))["enabled"] is False
    r = w.boss_a.put(f"/sandbox/v1/admin/accounts/{m['user_id']}/status", json={"status": "active", "reason": "back"})
    assert r.json()["sign_in"]["done"] is True and w.groups("pam") == {"bn-client-publishers"}
    r = w.boss_a.post(f"/sandbox/v1/admin/memberships/{m['membership_id']}/remove")
    assert r.status_code == 200 and r.json()["sign_in"]["done"] is True and w.kc.by(w.mail("pam"))["enabled"] is False


def test_what_administrators_did_can_be_read(world):
    w = world()
    actor = w.joined(w.owner, w.a, "quin", "publisher")
    w.lifecycle(w.boss_a, w.a, actor, "suspended")
    seen = w.boss_a.get(f"/sandbox/v1/clients/{w.a}/people-activity").json()
    did = [(x["action"], x["by"], x["person"]) for x in seen["items"]]
    assert ("team.member_suspended", "boss-a", actor) in did and ("team.member_invited", "owner", actor) in did and seen["total"] >= len(did)
    assert next(x for x in seen["items"] if x["action"] == "team.member_suspended")["reason"] == "a test"
    every = w.owner.get(f"/sandbox/v1/clients/{operator_tenant()}/people-activity").json()["items"]
    assert ("team.member_invited", w.a) in {(x["action"], x["client"]) for x in every}
    assert w.boss_a.get(f"/sandbox/v1/clients/{w.b}/people-activity").status_code == 403


def test_where_accounts_are_made_elsewhere_everything_stays_as_it_was(world):
    w = world()
    w.rt.accounts = None
    n = len(w.kc.calls)
    assert w.invite(w.boss_a, w.a, "rob", "billing_approver", status=403)["error_code"] == "ROLE_BY_PLATFORM"
    assert w.invite(w.owner, w.a, "rob", "billing_approver")["sign_in"] is None
    assert w.state(w.owner, w.a, f"rob.{w.tag}")["managed"] is False and len(w.kc.calls) == n
    assert w.sign_in(w.owner, w.a, f"rob.{w.tag}", status=409, action="repeat")["error_code"] == "SIGN_IN_NOT_MANAGED"


def test_a_billing_approver_is_made_by_the_super_admin_alone_and_reaches_the_unclear_orders_of_that_organization(world):
    w = world()
    n = len(w.kc.users)
    offered = {who: "billing_approver" in c.get(f"/sandbox/v1/clients/{w.a}/sign-in-service").json()["roles"] for who, c in (("owner", w.owner), ("boss", w.boss_a))}
    assert offered == {"owner": True, "boss": False}
    assert w.invite(w.boss_a, w.a, "cleo", "billing_approver", status=403)["error_code"] == "ROLE_BY_PLATFORM"
    # somebody who is Super Admin is not the other person who looks at the bill
    for org in (w.a, operator_tenant()):
        assert w.invite(w.owner, org, "second", "billing_approver", status=409, email=w.mail("owner"))["error_code"] == "ADDRESS_NOT_POSSIBLE"
    assert w.invite(w.owner, w.a, "cleo", "billing_approver", status=422, brand_id=f"{w.a}-brand")["error_code"] == "ROLE_ALONE"
    assert len(w.kc.users) == n
    cleo = w.joined(w.owner, w.a, "cleo", "billing_approver")
    u = w.kc.by(w.mail("cleo"))
    assert u["_groups"] == {"bn-billing-approvers"} and ["VERIFY_EMAIL", "UPDATE_PASSWORD", "CONFIGURE_TOTP"] in [todo for _to, todo in w.kc.mails]
    orders, s = "/sandbox/v1/guardian/open-orders", w.session(cleo, "billing_approver", w.a)
    assert s.get(orders).status_code == 200 and w.boss_a.get(orders).status_code == 403
    assert w.session(cleo, "billing_approver", w.a, mfa=False).get(orders).status_code == 403  # not without the second step

    def settle(tenant):
        return s.post(f"{orders}/{uuid.uuid4()}/settle", json={"tenant_id": tenant, "charged_usd": None, "evidence": "bill, line 1"}, headers={"Idempotency-Key": uuid.uuid4().hex}).status_code
    assert (settle(w.a), settle(w.b)) == (404, 403)  # may settle there, and only there
    # the client's administrator can take the role away, not give it back or make it reach further
    assert w.roles(w.boss_a, w.a, cleo, "publisher")["roles"] == ["publisher"] and w.groups("cleo") == {"bn-client-publishers"}
    assert w.roles(w.boss_a, w.a, cleo, "publisher", "billing_approver", status=403)["error_code"] == "ROLE_BY_PLATFORM"
    assert w.groups("cleo") == {"bn-client-publishers"}
    assert w.session(cleo, "publisher", w.a).get(orders).status_code == 403
    # the same way back, given by the Super Admin; the limits of a single brand are gone with it, and nobody narrows it by brand
    assert w.roles(w.owner, w.a, cleo, "billing_approver")["roles"] == ["billing_approver"] and w.groups("cleo") == {"bn-billing-approvers"}
    s = w.session(cleo, "billing_approver", w.a)
    assert s.get(orders).status_code == 200 and (settle(w.a), settle(w.b)) == (404, 403)
    r = w.boss_a.put(f"/sandbox/v1/clients/{w.a}/team/{cleo}/access", json={"expected_version": w.version(w.a, cleo), "grants": [], "include_new_brands": False, "reason": "a test"})
    assert (r.status_code, r.json()["error_code"]) == (409, "ADMIN_SEES_EVERYTHING"), r.text
    own = w.joined(w.owner, operator_tenant(), "olaf", "billing_approver")
    assert w.groups("olaf") == {"bn-billing-approvers"} and w.session(own, "billing_approver", operator_tenant()).get(orders).status_code == 200


def test_the_people_who_release_a_publication_get_their_accounts_from_the_super_admin_alone(world):
    """Mission 48 (PROPOSED ADR-0088): the independent reviewer and the person who gives the GO."""
    w = world()
    n, service = len(w.kc.users), f"/sandbox/v1/clients/{w.a}/sign-in-service"
    for role in ("release_reviewer", "release_human"):
        assert role in w.owner.get(service).json()["roles"] and role not in w.boss_a.get(service).json()["roles"]
        assert w.invite(w.boss_a, w.a, "rolf", role, status=403)["error_code"] == "ROLE_BY_PLATFORM"
    assert w.invite(w.owner, w.a, "rolf", "release_reviewer", "release_human", status=422)["error_code"] == "RELEASE_SEPARATION"
    assert len(w.kc.users) == n  # a refused invitation leaves no account behind
    rolf, gwen = w.joined(w.owner, w.a, "rolf", "release_reviewer"), w.joined(w.owner, w.a, "gwen", "release_human")
    assert (w.groups("rolf"), w.groups("gwen")) == ({"bn-release-reviewers"}, {"bn-release-approvers"})
    assert {"release_reviewer", "release_human"} <= DEFAULT_PRIVILEGED_ROLES  # the second step is asked of both, as the settings of a server have it
    assert [m for m in w.kc.mails if m[0] in (w.mail("rolf"), w.mail("gwen"))] == [(w.mail(x), ["VERIFY_EMAIL", "UPDATE_PASSWORD", "CONFIGURE_TOTP"]) for x in ("rolf", "gwen")]
    # nobody becomes both, and the client's administrator can only take the role away
    assert w.roles(w.owner, w.a, rolf, "release_reviewer", "release_human", status=422)["error_code"] == "RELEASE_SEPARATION" and w.groups("rolf") == {"bn-release-reviewers"}
    assert w.roles(w.boss_a, w.a, gwen, "publisher")["roles"] == ["publisher"] and w.groups("gwen") == {"bn-client-publishers"}
    assert w.roles(w.boss_a, w.a, gwen, "release_human", status=403)["error_code"] == "ROLE_BY_PLATFORM" and w.groups("gwen") == {"bn-client-publishers"}


# ---- settings ------------------------------------------------------------------------------------------------------------------------------
def test_the_settings_are_complete_or_refused():
    mapping = SimpleNamespace(internal={"bn-client-admins": ["tenant_admin"], ADMINS: ["platform_admin"], "two": ["publisher", "brand_editor"]},
                              client={"bn-client-viewers": ["client_viewer"]})
    auth = SimpleNamespace(config=SimpleNamespace(issuer=ISSUER, role_mapping=mapping, mfa=SimpleNamespace(privileged_roles=PRIVILEGED)))
    good = {"BN_IDP_PEOPLE_URL": "http://proxy:8081", "BN_IDP_PEOPLE_SECRET": SECRET}
    c = AccountsConfig.from_sources(good, auth)
    assert c.groups == {"tenant_admin": "bn-client-admins", "client_viewer": "bn-client-viewers"} and c.admin_groups == {ADMINS} and c.mail is False
    assert c.realm == "test" and SECRET not in repr(c) and AccountsConfig.from_sources({}, auth) is None
    for bad in ({**good, "BN_IDP_PEOPLE_SECRET": "short"}, {**good, "BN_IDP_PEOPLE_URL": "http://proxy:8081/admin"}, {**good, "BN_IDP_PEOPLE_URL": "proxy"}):
        with pytest.raises(ConfigError):
            AccountsConfig.from_sources(bad, auth)
    with pytest.raises(ConfigError):
        AccountsConfig.from_sources(good, None)
