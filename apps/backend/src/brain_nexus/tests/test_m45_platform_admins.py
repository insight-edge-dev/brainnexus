"""Mission 45: further platform administrators, the last one, and ending all sessions of one (migration 0063; throwaway DB).

Two layers: ``core.platform_admins`` in operator organizations of its own (each test one), and the API with the development
sign-in provider. Every identity is synthetic."""

from __future__ import annotations

import importlib.util
import json
import uuid
from contextlib import contextmanager

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.core.audit import AuditUnavailable
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, ClientStore, claim, operator_tenant
from brain_nexus.core.contracts import Scope
from brain_nexus.core.identity_admin import AdminContext, AdminError, AdminPolicy, IdentityAdmin, bootstrap_platform_admin
from brain_nexus.core.identity_store import DbMembershipStore, DbSessionStore
from brain_nexus.core.platform_admins import PlatformAdmins
from brain_nexus.core.team import TeamStore
from brain_nexus.tests.conftest import T1
from brain_nexus.tests.test_b8d_identity_admin import (  # noqa: F401 - fixtures
    EXTRA, H, RUN, SCRIPTS, admin_client, app, client, idp, login, seeded)
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

ISSUER = "https://login.m45.example.test"
ASK = {"person_name": "Mira Example", "requested_by": "Olaf Sample", "reason": "a second administrator for holidays"}


@pytest.fixture()
def own(db, settings, monkeypatch):
    """An operator organization of its own, with its first administrator ``first``."""
    op = f"platform-operator-m45-{uuid.uuid4().hex[:6]}"
    monkeypatch.setenv("BN_PLATFORM_OPERATOR_TENANT", op)
    bootstrap_platform_admin(db, settings, issuer=ISSUER, subject=f"{op}-first", actor_id="first")
    return PlatformAdmins(db, settings)


def ctx(db, actor: str) -> AdminContext:
    with db.scoped(operator_tenant()) as c:
        uid = c.execute(text("SELECT user_id FROM tenant_memberships WHERE actor_id=:a"), {"a": actor}).scalar()
    return AdminContext(actor_id=actor, tenant_id=operator_tenant(), user_id=str(uid) if uid else None, session_id="s")


def ask(own, actor="second", **over):
    return own.ask(issuer=ISSUER, subject=f"{operator_tenant()}-{actor}", actor_id=actor, **{**ASK, **over})


def members(db) -> dict[str, bool]:
    with db.scoped(operator_tenant()) as c:
        return {a: x for a, x in c.execute(text("SELECT actor_id, active FROM tenant_memberships WHERE tenant_id=:t"),
                                           {"t": operator_tenant()})}


def events(db) -> list[dict]:
    with db.scoped(operator_tenant()) as c:
        return [r[0] for r in c.execute(text("SELECT event FROM audit_log WHERE tenant_id=:t ORDER BY chain_index"),
                                        {"t": operator_tenant()})]


def kinds(db) -> list[str]:
    return [e["envelope"]["event_type"] for e in events(db)]


def age(admin_engine, request_id: str, hours: int) -> None:
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("UPDATE platform_admin_requests SET requested_at = requested_at - make_interval(hours => :h),"
                       " expires_at = expires_at - make_interval(hours => :h) WHERE request_id = :i"),
                  {"h": hours, "i": request_id})


@contextmanager
def refused(code: str):
    with pytest.raises((AdminError, ClientError)) as e:
        yield
    assert e.value.code == code, e.value.message


# ---- asking gives nothing ----------------------------------------------------------------------------------------
def test_a_request_gives_nothing_and_is_recorded_without_the_subject(own, db):
    r = ask(own)
    assert r["state"] == "open" and r["able_to_act"] == 1 and members(db) == {"first": True}
    assert kinds(db) == ["identity.platform_admin_bootstrapped", "identity.platform_admin_requested"]
    assert f"{operator_tenant()}-second" not in json.dumps(events(db))
    with refused("REQUEST_EXISTS"):
        ask(own)
    with refused("MEMBERSHIP_EXISTS"):
        ask(own, "first")
    with refused("ACTOR_TAKEN"):
        own.ask(issuer=ISSUER, subject="somebody-else", actor_id="first", **ASK)


@pytest.mark.parametrize("name", ["", "ab", "admin", "Root", "agent: helper", "12345"])
def test_the_names_of_people_are_required(own, name):
    with refused("NAMED_PERSON_REQUIRED"):
        ask(own, requested_by=name)
    with refused("NAMED_PERSON_REQUIRED"):
        ask(own, person_name=name)


def test_no_request_before_the_first_administrator(db, settings, monkeypatch):
    monkeypatch.setenv("BN_PLATFORM_OPERATOR_TENANT", f"platform-operator-m45-{uuid.uuid4().hex[:6]}")
    ClientStore(db, settings).ensure_operator()
    with refused("NO_FIRST_ADMIN"):
        ask(PlatformAdmins(db, settings))


# ---- confirming in the application ---------------------------------------------------------------------------------
def test_another_administrator_confirms(own, db):
    r = ask(own)
    out = own.decide(ctx(db, "first"), r["request_id"], confirm=True, note="known to me, confirmed by phone")
    assert [(x["actor_id"], x["you"]) for x in out["items"]] == [("first", True), ("second", False)] and out["able_to_act"] == 2
    m = DbMembershipStore(db).memberships_for(ISSUER, f"{operator_tenant()}-second", tenant_id=operator_tenant())
    assert len(m) == 1 and m[0].roles == {"platform_admin"} and m[0].human and m[0].brand_id is None
    last = events(db)[-1]
    assert last["envelope"]["actor_id"] == "first" and last["detail"]["requested_by"] == "Olaf Sample"
    with refused("REQUEST_CLOSED"):
        own.decide(ctx(db, "first"), r["request_id"], confirm=True, note="once more")


def test_refused_expired_and_unknown_requests_give_nothing(own, db, admin_engine):
    r = ask(own)
    out = own.decide(ctx(db, "first"), r["request_id"], confirm=False, note="I do not know this person")
    assert out["requests"][0]["state"] == "refused" and members(db) == {"first": True}
    late = ask(own)  # a new request is possible after a refusal
    age(admin_engine, late["request_id"], 24 * 8)
    for confirm in (lambda: own.decide(ctx(db, "first"), late["request_id"], confirm=True, note="too late now"),
                    lambda: own.confirm_on_server(late["request_id"], confirmed_by="Nora Second")):
        with refused("REQUEST_CLOSED"):
            confirm()
    states = {x["request_id"]: x["state"] for x in own.view(ctx(db, "first"))["requests"]}
    assert states == {r["request_id"]: "refused", late["request_id"]: "expired"}
    assert ask(own)["state"] == "open"  # and after an expiry
    for unknown in (str(uuid.uuid4()), "not-an-id"):
        with refused("NOT_FOUND"):
            own.decide(ctx(db, "first"), unknown, confirm=True, note="does not exist")
    assert members(db) == {"first": True}


def test_nobody_promotes_themselves(own, db):
    r = ask(own)
    with db.scoped(operator_tenant()) as c:
        claim(c, operator_tenant(), platform=True)
        uid = str(c.execute(text("SELECT user_id FROM platform_admin_requests WHERE request_id=:i"),
                            {"i": r["request_id"]}).scalar_one())
    # whoever holds the new person's account or name, in the application or on the server
    for me in (AdminContext("someone", operator_tenant(), uid, "s"), AdminContext("second", operator_tenant(), None, "s")):
        with refused("SELF_ADMINISTRATION"):
            own.decide(me, r["request_id"], confirm=True, note="it is me")
    with refused("SELF_ADMINISTRATION"):
        own.confirm_on_server(r["request_id"], confirmed_by="  mira   EXAMPLE ")
    assert members(db) == {"first": True}


# ---- recovery on the server ----------------------------------------------------------------------------------------
def test_a_lost_administrator_is_replaced_by_two_people_after_a_waiting_time(own, db, admin_engine):
    r = ask(own)
    with refused("ADMINISTRATOR_MAY_ANSWER"):
        own.confirm_on_server(r["request_id"], confirmed_by="Nora Second")
    age(admin_engine, r["request_id"], 25)
    with refused("SECOND_PERSON_REQUIRED"):
        own.confirm_on_server(r["request_id"], confirmed_by="olaf  sample")
    assert members(db) == {"first": True}
    out = own.confirm_on_server(r["request_id"], confirmed_by="Nora Second")
    assert out["roles"] == ["platform_admin"] and members(db) == {"first": True, "second": True}
    e = events(db)[-1]
    assert e["envelope"]["event_type"] == "identity.platform_admin_confirmed"
    assert (e["detail"]["requested_by"], e["detail"]["closed_by"], e["detail"]["closed_in"]) == ("Olaf Sample", "Nora Second", "server")


def test_no_waiting_time_when_no_administrator_can_act(own, db):
    with db.scoped(operator_tenant()) as c:  # written past the rules, as a broken state would be
        c.execute(text("UPDATE tenant_memberships SET active=false, revoked_at=now(), revoked_by='test' WHERE active"))
    r = ask(own)
    assert r["able_to_act"] == 0
    own.confirm_on_server(r["request_id"], confirmed_by="Nora Second")
    assert members(db) == {"first": False, "second": True}


def test_without_an_audit_key_nothing_happens(own, db, settings):
    from dataclasses import replace

    r = ask(own)
    blind = PlatformAdmins(db, replace(settings, audit_hmac_key=None))
    with pytest.raises(AuditUnavailable):
        blind.decide(ctx(db, "first"), r["request_id"], confirm=True, note="no audit, no change")
    assert members(db) == {"first": True}
    assert own.view(ctx(db, "first"))["requests"][0]["state"] == "open"


# ---- the database keeps the rules too --------------------------------------------------------------------------------
def test_the_database_refuses_to_rewrite_a_request_or_to_show_it_to_others(own, db):
    r = ask(own)
    op = operator_tenant()

    def sql(q: str, platform=True, tenant=op):
        with db.scoped(tenant) as c:
            claim(c, tenant, platform=platform)
            return c.execute(text(q), {"i": r["request_id"], "t": op}).rowcount

    for q in ("DELETE FROM platform_admin_requests WHERE request_id=:i",
              "UPDATE platform_admin_requests SET person_name='x y z' WHERE request_id=:i",
              "UPDATE platform_admin_requests SET state='confirmed', closed_at=now() WHERE request_id=:i",
              "UPDATE platform_admin_requests SET state='confirmed', closed_at=now(), closed_by='Olaf Sample', closed_in='server',"
              " membership_id=(SELECT membership_id FROM tenant_memberships WHERE tenant_id=:t LIMIT 1) WHERE request_id=:i"):
        with pytest.raises(DBAPIError):
            sql(q)
    assert sql("SELECT 1 FROM platform_admin_requests WHERE request_id=:i", platform=False) == 0
    assert sql("SELECT 1 FROM platform_admin_requests WHERE request_id=:i", tenant=T1) == 0
    own.decide(ctx(db, "first"), r["request_id"], confirm=False, note="not needed any more")
    with pytest.raises(DBAPIError, match="never changes"):
        sql("UPDATE platform_admin_requests SET state='expired' WHERE request_id=:i")


# ---- the last one, and removing another ------------------------------------------------------------------------------
def two(own, db):
    own.decide(ctx(db, "first"), ask(own)["request_id"], confirm=True, note="known to me")
    return {x["actor_id"]: x["membership_id"] for x in own.view(ctx(db, "first"))["items"]}


def test_an_administrator_removes_another_but_never_the_last(own, db):
    ids = two(own, db)
    first, second = ctx(db, "first"), ctx(db, "second")
    with refused("SELF_ADMINISTRATION"):
        own.remove(first, ids["first"], reason="I leave the company")
    out = own.remove(second, ids["first"], reason="lost the second factor")
    assert [x["actor_id"] for x in out["items"]] == ["second"] and out["able_to_act"] == 1
    # somebody whose own session has not noticed yet that they were removed
    with refused("LAST_PLATFORM_ADMIN"):
        own.remove(first, ids["second"], reason="revenge is refused")
    with refused("MEMBERSHIP_INACTIVE"):
        own.remove(second, ids["first"], reason="once more, please")
    assert members(db) == {"first": False, "second": True}
    assert "identity.platform_admin_removed" in kinds(db)


def test_the_administrator_of_the_platform_organization_cannot_take_away_the_last_one(own, db, settings):
    """``tenant_admin`` in the operator organization manages people there (``core.identity_admin``)."""
    ids = two(own, db)
    people = IdentityAdmin(db, settings, DbSessionStore(db, settings), AdminPolicy(issuer=ISSUER))
    boss = AdminContext("boss", operator_tenant(), None, "s")
    first, second = ctx(db, "first").user_id, ctx(db, "second").user_id
    assert people.set_status(boss, first, "suspended", "on leave")["status"] == "suspended"
    for act in (lambda: people.remove(boss, ids["second"]), lambda: people.update_roles(boss, ids["second"], ["viewer"]),
                lambda: people.set_status(boss, second, "suspended", "x"),
                lambda: people.set_status(boss, second, "disabled", "x")):
        with refused("LAST_PLATFORM_ADMIN"):
            act()
    people.set_status(boss, first, "active", "back again")
    people.remove(boss, ids["second"])  # not the last one now
    assert members(db) == {"first": True, "second": False}


def test_a_team_list_is_no_second_way_to_lock_an_administrator_out(own, db, settings):
    me = Principal(actor_id="first", roles=frozenset({"platform_admin"}), human=True,
                   scope=Scope(tenant_id=operator_tenant(), brand_id=None, property_id=None))
    with refused("PLATFORM_ADMIN_NOT_IN_TEAM"):
        TeamStore(db, settings).add(me, operator_tenant(), {"actor_id": "first", "display_name": "First", "roles": ["viewer"]})
    clients = ClientStore(db, settings)
    v = clients.get(me, operator_tenant())["version"]
    with refused("PLATFORM_ADMIN_NOT_IN_TEAM"):
        clients.update(me, operator_tenant(), {"expected_version": v, "settings": {"team_roster_required": True}})


# ---- ending every session --------------------------------------------------------------------------------------------
def test_every_session_of_an_administrator_ends_in_every_organization(own, db, settings):
    two(own, db)
    store = DbSessionStore(db, settings)
    uid = ctx(db, "second").user_id
    cid = f"m45s-{uuid.uuid4().hex[:6]}"
    padmin = Principal(actor_id="first", roles=frozenset({"platform_admin"}), human=True,
                       scope=Scope(tenant_id=operator_tenant(), brand_id=None, property_id=None))
    ClientStore(db, settings).create(padmin, {"tenant_id": cid, "display_name": "M45 sessions (synthetic)"})

    def session(tenant: str, actor: str, user: str) -> str:
        with db.scoped(tenant) as c:
            c.execute(text("INSERT INTO tenant_memberships (user_id, tenant_id, actor_id, roles, kind, human, created_by)"
                           " VALUES (:u, :t, :a, '{client_viewer}', 'client', true, 'test') ON CONFLICT DO NOTHING"),
                      {"u": user, "t": tenant, "a": actor})
            mid = c.execute(text("SELECT membership_id FROM tenant_memberships WHERE tenant_id=:t AND actor_id=:a"),
                            {"t": tenant, "a": actor}).scalar_one()
        p = Principal(actor_id=actor, roles=frozenset({"viewer"}), human=True, scope=Scope(tenant_id=tenant, brand_id=None,
                                                                                            property_id=None))
        return store.create(p, auth_method="oidc", issuer=ISSUER, subject="x", mfa=True, user_id=user,
                            membership_id=str(mid))[0]

    mine, elsewhere = session(operator_tenant(), "second", uid), session(cid, "second-there", uid)
    other = session(operator_tenant(), "first", ctx(db, "first").user_id)
    with refused("NOT_FOUND"):
        own.end_sessions(actor_id="nobody", by="Olaf Sample", reason="lost laptop")
    with refused("SELF_ADMINISTRATION"):
        own.end_sessions(actor_id="second", by="second", reason="lost laptop", admin=ctx(db, "second"))
    assert own.end_sessions(actor_id="second", by="Olaf Sample", reason="lost laptop") == 2
    with db.engine.connect() as c:
        live = {}
        for t in (operator_tenant(), cid):
            c.execute(text("SELECT set_config('app.tenant_id', :t, false)"), {"t": t})
            live |= dict(c.execute(text("SELECT actor_id, revoked_at IS NULL FROM auth_sessions WHERE tenant_id=:t"), {"t": t}).all())
    assert live == {"second": False, "second-there": False, "first": True} and mine and elsewhere and other
    e = events(db)[-1]
    assert e["detail"]["ended_by"] == "Olaf Sample" and e["detail"]["revoked_sessions"] == 2
    assert members(db)["second"] is True  # the account stays


# ---- the server command ----------------------------------------------------------------------------------------------
def _script(monkeypatch, *, person=True, env="staging"):
    spec = importlib.util.spec_from_file_location("bn_deploy_identity_m45", SCRIPTS / "deploy_identity.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    for m in mod.AGENT_MARKERS:
        monkeypatch.delenv(m, raising=False)
    if not person:
        monkeypatch.setenv("CLAUDECODE", "1")
    from dataclasses import replace

    from brain_nexus.config import environment, settings as st

    base = st.load_settings()
    monkeypatch.setattr(st, "load_settings", lambda: replace(base, env=env))
    monkeypatch.setattr(environment, "bootstrap_environment", lambda *a, **k: _Src())
    return mod


class _Src(dict):
    env = "staging"

    def get(self, k, d=None):
        return {"BN_OIDC_ISSUER": ISSUER}.get(k, d)


REQUEST = ["request-admin", "--issuer", ISSUER, "--subject", "s-cli", "--actor", "cli", "--person", "Mira Example",
           "--requested-by", "Olaf Sample", "--reason", "second administrator"]


def test_the_command_refuses_an_ai_session_and_a_development_computer(own, db, monkeypatch, capsys):
    ai = _script(monkeypatch, person=False)
    assert ai.main(REQUEST) == 2 and "AI or CI session" in capsys.readouterr().err
    assert ai.main(["confirm-admin", "--request", str(uuid.uuid4()), "--confirmed-by", "Nora Second"]) == 2
    assert members(db) == {"first": True}


def test_the_command_refuses_outside_a_server(own, monkeypatch, capsys):
    assert _script(monkeypatch, env="development").main(REQUEST) == 2
    assert "staging/production only" in capsys.readouterr().err


def test_the_command_needs_the_role_at_the_provider(own, monkeypatch, capsys):
    from brain_nexus.core import oidc

    cmd = _script(monkeypatch)
    monkeypatch.setattr(oidc, "load_oidc_config", lambda *a, **k: None)
    assert cmd.main(REQUEST) == 2 and "could not sign in" in capsys.readouterr().err
    assert cmd.main([*REQUEST[:2], "https://other.example.test", *REQUEST[3:]]) == 2
    assert "BN_OIDC_ISSUER" in capsys.readouterr().err


def test_the_command_from_request_to_ended_sessions(own, db, admin_engine, monkeypatch, capsys):
    from types import SimpleNamespace

    from brain_nexus.core import oidc

    cmd = _script(monkeypatch)
    monkeypatch.setattr(oidc, "load_oidc_config", lambda *a, **k: SimpleNamespace(
        role_mapping=SimpleNamespace(internal={"admins": {"platform_admin"}})))
    assert cmd.main(REQUEST) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["created"] is False and "after 24 hours" in out["next"] and "s-cli" not in json.dumps(out)
    confirm = ["confirm-admin", "--request", out["request_id"], "--confirmed-by", "Nora Second"]
    assert cmd.main(confirm) == 2 and "24 hours" in capsys.readouterr().err
    age(admin_engine, out["request_id"], 25)
    assert cmd.main(confirm) == 0 and json.loads(capsys.readouterr().out)["created"] is True
    assert members(db) == {"first": True, "cli": True}
    assert cmd.main(["end-sessions", "--actor", "cli", "--by", "Olaf Sample", "--reason", "lost laptop"]) == 0
    assert json.loads(capsys.readouterr().out)["ended_sessions"] == 0


# ---- the API ---------------------------------------------------------------------------------------------------------
URL = "/sandbox/v1/admin/platform-administrators"


def test_the_api_is_for_a_signed_in_platform_administrator_only(app, idp):  # noqa: F811
    assert client(app).get(URL).status_code == 401
    for c in (admin_client(app, idp), login(app, idp, "dev-operator")[0]):
        for r in (c.get(URL), c.post(f"{URL}/{uuid.uuid4()}/remove", headers=H, json={"reason": "not allowed"}),
                  c.post(f"{URL}/requests/{uuid.uuid4()}/decision", headers=H, json={"decision": "confirm", "note": "please"})):
            assert (r.status_code, r.json()["error_code"]) == (403, "PLATFORM_ADMIN_REQUIRED"), r.text
    from brain_nexus.tests.conftest import TOKENS

    r = client(app).get(URL, headers={"Authorization": f"Bearer {TOKENS['publisher']}"})
    assert (r.status_code, r.json()["error_code"]) == (403, "ADMIN_SESSION_REQUIRED")


def test_request_confirm_end_and_remove_through_the_api(app, idp, db, settings):  # noqa: F811
    c, r = login(app, idp, "dev-platform-admin", tenant=operator_tenant(), brand=None)
    assert r.status_code == 200, r.text
    actor = f"m45-api-{RUN}"
    req = PlatformAdmins(db, settings).ask(issuer=idp.issuer, subject=EXTRA["t-nobody"]["sub"], actor_id=actor, **ASK)
    listed = next(x for x in c.get(URL).json()["requests"] if x["request_id"] == req["request_id"])
    assert listed["state"] == "open" and listed["person_name"] == "Mira Example" and listed["for_you"] is False
    path = f"{URL}/requests/{req['request_id']}/decision"
    body = {"decision": "confirm", "note": "known to me"}
    r = c.post(path, json=body)  # no Origin
    assert r.json()["error_code"] == "CSRF_ORIGIN_DENIED"
    assert c.post(path, headers=H, json={"decision": "confirm", "note": "x"}).status_code == 422
    r = c.post(path, headers=H, json=body)
    assert r.status_code == 200, r.text
    new = next(x for x in r.json()["items"] if x["actor_id"] == actor)
    me = next(x for x in r.json()["items"] if x["you"])
    assert EXTRA["t-nobody"]["sub"] not in r.text  # the provider's identifier is not shown
    r = c.post(f"{URL}/{me['membership_id']}/sessions/end", headers=H, json={"reason": "it is me"})
    assert (r.status_code, r.json()["error_code"]) == (403, "SELF_ADMINISTRATION")
    r = c.post(f"{URL}/{new['membership_id']}/sessions/end", headers=H, json={"reason": "lost laptop"})
    assert r.status_code == 200 and r.json() == {"revoked_sessions": 0}, r.text
    r = c.post(f"{URL}/{new['membership_id']}/remove", headers=H, json={"reason": "test is over"})
    assert r.status_code == 200 and actor not in [x["actor_id"] for x in r.json()["items"]], r.text


# ---- migration -------------------------------------------------------------------------------------------------------
def test_0063_down_and_up_and_a_refusal_while_records_exist(own, admin_engine, settings, downgradable):
    from brain_nexus.infra import bootstrap

    ask(own)
    try:
        with pytest.raises(DBAPIError, match="PLATFORM_ADMIN_RECORDS_PRESENT"):
            _alembic("downgrade", "0063_platform_admins-1")
        with admin_engine.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))
            c.execute(text("DELETE FROM platform_admin_requests"))
            c.execute(text("DELETE FROM incident_acknowledgements"))
        _alembic("downgrade", "0063_platform_admins-1")
        with admin_engine.connect() as c:
            assert c.execute(text("SELECT to_regclass('platform_admin_requests'), to_regclass('incident_acknowledgements')")).one() == (None, None)
    finally:
        bootstrap.migrate(settings)
    with admin_engine.connect() as c:
        assert c.execute(text("SELECT bool_and(relrowsecurity AND relforcerowsecurity), count(*) FROM pg_class WHERE relname IN"
                              " ('platform_admin_requests', 'incident_acknowledgements')")).one() == (True, 2)
