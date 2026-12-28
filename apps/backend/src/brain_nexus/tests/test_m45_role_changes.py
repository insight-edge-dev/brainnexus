"""Mission 45 (TR07-05): a role is retired, or its work goes to another one. Held while anything depends on it, confirmed by a second
administrator, undone with a reason. The registry in use gives every role some work, so there every change is held; the way to the end is
shown with a registry in which the work was moved, as a new version of the program would do it."""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.agents.central_brain import role_moves as M
from brain_nexus.agents.central_brain.registry import RegistryValidationError
from brain_nexus.agents.central_brain.service import default_registry
from brain_nexus.app import create_app
from brain_nexus.core import role_changes as RC
from brain_nexus.core.authz import DevTokenAuthenticator
from brain_nexus.core.clients import ClientError
from brain_nexus.tests import m41ld_support as S
from brain_nexus.tests.test_m40r_migration_0040 import _alembic

URL = "/sandbox/v1/platform/role-changes"
WHY = "Two roles do the same check"
OLD, NEW = "A56", "A57"  # both only check instructions, and the other one may use every tool the first one needs


def clean(engine):
    with engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        if c.execute(text("SELECT to_regclass('role_changes')")).scalar() is not None:
            c.execute(text("DELETE FROM role_change_events"))
            c.execute(text("DELETE FROM role_changes"))


@pytest.fixture(scope="module")
def env(db, settings, admin_engine):
    w = S.world("m45roles")
    clean(admin_engine)
    c = TestClient(create_app(settings=settings, db=db, authn=DevTokenAuthenticator(w.table)))
    S.onboard(c, w)
    yield c, w
    clean(admin_engine)


@pytest.fixture()
def fresh(admin_engine):
    clean(admin_engine)
    yield
    clean(admin_engine)
    default_registry().retired_roles = frozenset()


@pytest.fixture(scope="module")
def after():
    return M.moved(default_registry(), OLD, NEW)


def ok(r, code=200):
    assert r.status_code == code, f"{r.status_code} {r.text[:900]}"
    return r.json()


def refused(r, status, code):
    assert (r.status_code, r.json()["error_code"]) == (status, code), r.text[:500]
    return r.json()


def started(engine, tenant, role, status="RUNNING"):
    eid = uuid.uuid4()
    with engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text(
            "INSERT INTO brain_executions (execution_id, tenant_id, brand_id, actor_id, correlation_id, idempotency_key, request_sha256,"
            " temporal_workflow_id, spec_workflow_id, status, objective, plan) VALUES (:e, :t, :b, 'm45roles', 'c', :k, :h, :k, 'W21', :s,"
            " '{}'::jsonb, jsonb_build_object('steps', jsonb_build_array(jsonb_build_object('role_id', CAST(:r AS text)))))"),
            {"e": eid, "t": tenant, "b": f"{tenant}-one", "k": f"m45r-{eid}", "h": "0" * 64, "s": status, "r": role})
    return eid


def finish(engine, eid):
    with engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("UPDATE brain_executions SET status = 'PREPARED' WHERE execution_id = :e"), {"e": eid})


# ---- what depends on a role ---------------------------------------------------------------------------------------------
def test_every_role_in_use_has_work_and_the_list_names_it():
    reg = default_registry()
    assert [r for r in reg.agents if not M.dependents(reg, r)] == []
    kinds = {x["kind"]: x for x in M.dependents(reg, "A15")}
    assert {"steps", "abilities", "waited_for"} <= set(kinds)
    for x in kinds.values():
        assert x["count"] == len(x["which"]) and x["moved_by"] == "release"
    name = reg.workflows["W12"].name
    assert any(s.startswith(f"{name}, step ") for s in kinds["steps"]["which"])


def test_the_moved_registry_is_complete_and_leaves_the_old_role_without_work(after):
    reg = default_registry()
    assert M.dependents(after, OLD) == []
    assert len(after.variants) == len(reg.variants) and len(after.agents) == len(reg.agents)
    for r, c, w in reg.variants:
        if r == OLD:
            assert after.authorize_step(NEW, c, w).decision == reg.authorize_step(r, c, w).decision
            assert after.authorize_step(OLD, c, w).policy_id == "registry.unmapped"
    assert M.dependents(reg, OLD)  # the registry in use is not touched


def test_a_role_that_may_not_do_the_work_does_not_fit():
    reg = default_registry()
    assert M.misfits(reg, OLD, NEW) == []
    assert any("may not use these tools" in x for x in M.misfits(reg, "A07", "A08"))
    with pytest.raises(RegistryValidationError):
        M.moved(reg, "A07", "A08")
    checker = next(a.id for a in reg.agents.values() if a.authority.startswith("Independent"))
    maker = next(a.id for a in reg.agents.values() if a.authority.startswith("L1"))
    assert any("may not decide" in x for x in M.misfits(reg, maker, checker))
    assert any("may not decide" in x for x in M.misfits(reg, checker, maker))


# ---- in the application -------------------------------------------------------------------------------------------------
def test_a_change_in_the_registry_in_use_is_held_with_the_list(env, fresh):
    c, w = env
    look = ok(c.get(URL, headers=w.h("padmin1"), params={"role_id": "A15"}))
    assert look["changes"] == [] and look["look"]["still_needed"] and len(look["roles"]) == 65
    d = ok(c.post(URL, headers=w.h("padmin1"), json={"role_id": OLD, "successor_id": NEW, "reason": WHY}), 201)["changes"][0]
    assert (d["state"], d["asked_by_me"], d["successor_id"]) == ("held", True, NEW)
    assert all(x["moved_by"] == "release" and x["kind"] != "misfit" for x in d["still_needed"])
    e = refused(c.post(f"{URL}/{d['change_id']}/events", headers=w.h("padmin2"), json={"event": "confirmed", "note": "I agree with it"}),
                409, "ROLE_STILL_NEEDED")
    assert e["details"]["still_needed"]
    refused(c.post(URL, headers=w.h("padmin2"), json={"role_id": OLD, "successor_id": None, "reason": WHY}), 409, "ROLE_CHANGE_OPEN")
    refused(c.post(f"{URL}/{d['change_id']}/events", headers=w.h("padmin1"), json={"event": "put_back", "note": "not retired yet"}),
            409, "ROLE_CHANGE_MOVED_ON")
    b = ok(c.post(f"{URL}/{d['change_id']}/events", headers=w.h("padmin1"), json={"event": "taken_back", "note": "not needed now"}), 201)
    assert b["changes"][0]["state"] == "taken_back" and not any(r["retired"] for r in b["roles"])


def test_only_administrators_of_the_platform_and_only_known_roles(env, fresh):
    c, w = env
    client = next(k for k, t in w.tok.items() if w.table[t]["tenant_id"] in w.clients)
    refused(c.get(URL, headers=w.h(client)), 403, "PLATFORM_ADMIN_REQUIRED")
    refused(c.post(URL, headers=w.h("pbot"), json={"role_id": OLD, "reason": WHY}), 403, "FORBIDDEN")
    refused(c.post(URL, headers=w.h("padmin1"), json={"role_id": "A99", "reason": WHY}), 404, "NOT_FOUND")
    refused(c.post(URL, headers=w.h("padmin1"), json={"role_id": OLD, "successor_id": OLD, "reason": WHY}), 422, "VALIDATION_FAILED")
    refused(c.post(f"{URL}/{uuid.uuid4()}/events", headers=w.h("padmin1"), json={"event": "taken_back", "note": "unknown change"}),
            404, "NOT_FOUND")


def test_work_was_moved_then_a_run_is_finished_first_then_the_role_is_retired_and_put_back(env, fresh, db, settings, admin_engine, after):
    _, w = env
    one, two = w.p("padmin1"), w.p("padmin2")
    roles = RC.RoleChanges(db, settings, after)
    run = started(admin_engine, w.clients[1], OLD)
    try:
        d = roles.ask(one, OLD, NEW, WHY)["changes"][0]
        assert [(x["kind"], x["count"], x["which"], x["moved_by"]) for x in d["still_needed"]] == [("runs", 1, [w.clients[1]], "here")]
        with pytest.raises(ClientError) as e:
            roles.end(two, d["change_id"], "confirmed", "the work was moved")
        assert e.value.code == "ROLE_STILL_NEEDED" and OLD not in after.retired_roles
        finish(admin_engine, run)
        assert roles.view(one)["changes"][0]["state"] == "ready"
        with pytest.raises(ClientError) as e:
            roles.end(one, d["change_id"], "confirmed", "I confirm my own")
        assert e.value.code == "SECOND_ADMIN_REQUIRED"
        b = roles.end(two, d["change_id"], "confirmed", "the work was moved")
        assert b["changes"][0]["state"] == "retired" and [r["role_id"] for r in b["roles"] if r["retired"]] == [OLD]
        assert after.retired_roles == {OLD}

        # another worker reads it before it plans; with an older program the role is refused, the others go on
        reg = default_registry()
        r, cap, wf = next(k for k in sorted(reg.variants) if k[0] == OLD and reg.authorize_step(*k).decision.value == "ALLOW")
        RC.apply(db, reg)
        assert reg.authorize_step(r, cap, wf).policy_id == "policy.role_retired" and not reg.executable_pair(r, cap)
        assert reg.authorize_step("A15", "C096", "W12").decision.value == "ALLOW"

        # the role that took the work cannot go before the work goes on, and a retired role takes none
        assert "took_over" in {x["kind"] for x in roles.view(one, NEW)["look"]["still_needed"]}
        assert any(x["text"].endswith("is retired itself") for x in roles.view(one, "A58", OLD)["look"]["still_needed"])

        b = roles.end(one, d["change_id"], "put_back", "the other role made more mistakes")
        assert b["changes"][0]["state"] == "put_back" and after.retired_roles == frozenset()
        RC.apply(db, reg)
        assert reg.authorize_step(r, cap, wf).decision.value == "ALLOW"
        assert roles.ask(two, OLD, None, "We try it once more later")["changes"][0]["state"] == "ready"
    finally:
        after.retired_roles = frozenset()
        with admin_engine.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))
            c.execute(text("DELETE FROM brain_executions WHERE execution_id = :e"), {"e": run})


def test_two_accounts_of_one_person_are_not_two_administrators(env, fresh, db, settings, admin_engine, after):
    _, w = env
    one, two = w.p("padmin1"), w.p("padmin2")
    roles = RC.RoleChanges(db, settings, after)
    cid = roles.ask(one, OLD, NEW, WHY)["changes"][0]["change_id"]
    assert roles.view(two)["changes"][0]["asked_by_me"] is False
    with admin_engine.begin() as c:  # the same person, first with one account and now with another
        c.execute(text("SET LOCAL session_replication_role = replica"))
        uid = c.execute(text("INSERT INTO users (issuer, subject) VALUES ('https://idp.m45roles.test', :s) RETURNING user_id"), {"s": str(uuid.uuid4())}).scalar()
        for a, active in ((one, False), (two, True)):
            c.execute(text("INSERT INTO tenant_memberships (user_id, tenant_id, brand_id, actor_id, roles, kind, created_by, active, revoked_at) VALUES"
                           " (:u, :t, NULL, :a, ARRAY['platform_admin'], 'internal', 'test', :on, CASE WHEN :on THEN NULL ELSE now() END)"),
                      {"u": uid, "t": S.OP, "a": a.actor_id, "on": active})
    try:
        assert roles.view(two)["changes"][0]["asked_by_me"] is True
        with pytest.raises(ClientError) as e:
            roles.end(two, cid, "confirmed", "the work was moved")
        assert e.value.code == "SECOND_ADMIN_REQUIRED" and after.retired_roles == frozenset()
    finally:
        with admin_engine.begin() as c:
            c.execute(text("SET LOCAL session_replication_role = replica"))
            c.execute(text("DELETE FROM tenant_memberships WHERE user_id = :u"), {"u": uid})
            c.execute(text("DELETE FROM users WHERE user_id = :u"), {"u": uid})


def test_the_database_keeps_the_rules_and_the_way_back(env, fresh, db, settings, admin_engine, after):
    _, w = env
    one = w.p("padmin1")
    cid = RC.RoleChanges(db, settings, after).ask(one, OLD, None, WHY)["changes"][0]["change_id"]

    def put(event, who, platform="on"):
        with db.scoped(S.OP) as c:
            c.execute(text("SELECT set_config('app.platform_admin', :p, true)"), {"p": platform})
            c.execute(text("INSERT INTO role_change_events (change_id, tenant_id, event, note, program, actor_id) VALUES (:c, :t, :e,"
                           " 'written directly', :g, :w)"), {"c": cid, "t": S.OP, "e": event, "g": "0" * 64, "w": who})

    for event, who, platform in (("confirmed", one.actor_id, "on"), ("put_back", "somebody", "on"), ("confirmed", "somebody", "")):
        with pytest.raises(DBAPIError):
            put(event, who, platform)
    put("confirmed", "somebody")
    with pytest.raises(DBAPIError):
        put("taken_back", one.actor_id)
    for sql in ("UPDATE role_changes SET reason = 'another reason'", "DELETE FROM role_change_events"):
        with pytest.raises(DBAPIError), admin_engine.begin() as c:
            c.execute(text(sql))
    with db.scoped(w.clients[0]) as c:
        assert c.execute(text("SELECT count(*) FROM role_changes")).scalar_one() == 0


def test_the_migration_goes_back_only_without_records(env, fresh, db, settings, admin_engine, after, downgradable):
    _, w = env
    RC.RoleChanges(db, settings, after).ask(w.p("padmin1"), OLD, None, WHY)
    try:
        with pytest.raises(Exception, match="ROLE_CHANGES_PRESENT"):
            _alembic("downgrade", "0110_role_changes-1")
        clean(admin_engine)
        _alembic("downgrade", "0110_role_changes-1")
        with admin_engine.connect() as c:
            assert c.execute(text("SELECT to_regclass('role_changes')")).scalar() is None
    finally:
        _alembic("upgrade", "head")
