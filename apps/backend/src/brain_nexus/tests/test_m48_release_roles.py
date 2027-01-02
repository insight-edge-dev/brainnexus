"""Mission 48 (PROPOSED ADR-0088): the release reviewer and the release approver are appointed in the application (throwaway database; the sign-in
service is ``keycloak_stand_in``; everybody is invented). Before, no team list and no invitation could hold these roles, so nobody on a server could
review or release a publication."""

from __future__ import annotations

import uuid
from dataclasses import replace

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from brain_nexus.core.clients import operator_tenant
from brain_nexus.core.content_items import SCHEMA_REVISION
from brain_nexus.core.team import BY_PLATFORM, RELEASE, TEAM_ROLES
from brain_nexus.infra import bootstrap
from brain_nexus.publishing import manual_release as MR
from brain_nexus.publishing.engine.factory import build_services
from brain_nexus.tests import test_m47_people as P
from brain_nexus.tests.m44_support import drop_m44_rows
from brain_nexus.tests.test_b8d_identity_admin import app, idp, seeded  # noqa: F401 - fixtures
from brain_nexus.tests.test_m40r_migration_0040 import _alembic
from brain_nexus.tests.test_m47_people import world  # noqa: F401 - fixture

GROUPS = {"release_reviewer": "bn-release-reviewers", "release_human": "bn-release-approvers"}


@pytest.fixture(autouse=True)
def groups(monkeypatch):
    """The sign-in service of these tests has the two groups."""
    monkeypatch.setattr(P, "ROLES", {**P.ROLES, **GROUPS})
    monkeypatch.setattr(P, "PRIVILEGED", P.PRIVILEGED | RELEASE)


@pytest.fixture(autouse=True)
def nobody_left(admin_engine):
    """Other files of the run go below migration 0135, which refuses while somebody holds one of the roles."""
    yield
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        for t in ("client_invitations", "client_team_members"):
            c.execute(text(f"DELETE FROM {t} WHERE roles && ARRAY['release_reviewer','release_human']::text[]"))


def test_the_super_admin_appoints_the_two_people_of_a_release(world):  # noqa: F811
    w = world()
    for name, role in (("rae", "release_reviewer"), ("gil", "release_human")):
        actor = w.joined(w.owner, w.a, name, role)
        assert w.groups(name) == {GROUPS[role]}
        assert ["VERIFY_EMAIL", "UPDATE_PASSWORD", "CONFIGURE_TOTP"] in [todo for _to, todo in w.kc.mails]  # a second factor from the start
        with w.db.scoped(w.a) as c:
            held = c.execute(text("SELECT m.roles, t.roles FROM tenant_memberships m JOIN client_team_members t ON t.tenant_id=m.tenant_id AND t.actor_id=m.actor_id"
                                  " WHERE m.tenant_id=:t AND m.actor_id=:a AND m.active"), {"t": w.a, "a": actor}).one()
        assert tuple(held) == ([role], [role])


def test_they_reach_their_own_step_and_nobody_elses(world, app, db, settings, monkeypatch):  # noqa: F811
    """The steps of a release are open here as on a server; the release does not exist, so the right person gets as far as 404."""
    w = world()
    services = build_services(db, replace(settings, env="staging"))
    services.release.environ = {"BN_ENV": "staging", MR.SWITCH: "1"}
    monkeypatch.setattr(app.state, "publishing_services", services, raising=False)
    who = {role: w.session(w.joined(w.owner, w.a, name, role), role, w.a) for name, role in
           (("rae", "release_reviewer"), ("gil", "release_human"), ("pat", "publisher"))}
    seen = {"asset_sha256": "a" * 64, "content_sha256": "b" * 64, "reason": "looked at it"}
    for step, mine in (("review", "release_reviewer"), ("go", "release_human")):
        for platform in ("whatsapp", "youtube"):
            for role, client in who.items():
                r = client.post(f"/sandbox/v1/{platform}/releases/{uuid.uuid4()}/{step}", json=seen)
                assert (r.status_code, r.json()["error_code"]) == ((404, "NOT_FOUND") if role == mine else (403, "RELEASE_ROLE_REQUIRED")), (step, role, r.text)


def test_an_administrator_of_the_client_cannot_appoint_them_but_can_end_it(world):  # noqa: F811
    w = world()
    n = len(w.kc.users)
    for role in sorted(RELEASE):
        assert w.invite(w.boss_a, w.a, "rae", role, status=403)["error_code"] == "ROLE_BY_PLATFORM"
        r = w.boss_a.post(f"/sandbox/v1/clients/{w.a}/team", json={"actor_id": f"x-{role}", "display_name": "X", "roles": [role]})
        assert r.status_code in (403, 409) and r.json()["error_code"] in ("ROLE_BY_PLATFORM", "INVITE_PEOPLE"), r.text
    assert len(w.kc.users) == n
    pat = w.joined(w.owner, w.a, "pat", "publisher")
    assert w.roles(w.boss_a, w.a, pat, "publisher", "release_reviewer", status=403)["error_code"] == "ROLE_BY_PLATFORM"
    rae = w.joined(w.owner, w.a, "rae", "release_reviewer")
    # other work beside it is the client's to give; suspending and taking away too, bringing back is not
    assert w.roles(w.boss_a, w.a, rae, "release_reviewer", "sandbox_reviewer")["roles"] == ["release_reviewer", "sandbox_reviewer"]
    w.lifecycle(w.boss_a, w.a, rae, "suspended")
    assert w.lifecycle(w.boss_a, w.a, rae, "active", status=403)["error_code"] == "ROLE_BY_PLATFORM"
    w.lifecycle(w.owner, w.a, rae, "active")
    assert w.roles(w.boss_a, w.a, rae, "sandbox_reviewer")["roles"] == ["sandbox_reviewer"] and w.groups("rae") == {"bn-client-reviewers"}
    assert w.roles(w.boss_a, w.a, rae, "release_human", status=403)["error_code"] == "ROLE_BY_PLATFORM"


APART = [(["release_reviewer", "release_human"], "RELEASE_SEPARATION"), (["tenant_admin", "release_human"], "ADMIN_APPROVER_SEPARATION"),
         (["tenant_admin", "release_reviewer"], "ADMIN_APPROVER_SEPARATION")]


@pytest.mark.parametrize("roles,code", APART)
def test_what_one_person_never_holds_together(world, admin_engine, roles, code):  # noqa: F811
    w = world()
    n = len(w.kc.users)
    assert w.invite(w.owner, w.a, "x", *roles, status=422)["error_code"] == code and len(w.kc.users) == n
    actor = w.joined(w.owner, w.a, "pat", "publisher")
    assert w.roles(w.owner, w.a, actor, *roles, status=422)["error_code"] == code
    # the database says no as well, whatever a program believes: in the team list and in an invitation
    inv = w.invite(w.owner, w.a, "quin", "publisher")
    for q, args in (("UPDATE client_team_members SET roles=:r, version=version+1 WHERE tenant_id=:t AND actor_id=:i", {"i": actor}),
                    ("INSERT INTO client_invitations SELECT (jsonb_populate_record(v, jsonb_build_object('invitation_id', gen_random_uuid(), 'actor_id', 'other', 'token_sha256',"
                     " repeat('9', 64), 'roles', CAST(:r AS text[])))).* FROM client_invitations v WHERE tenant_id=:t AND invitation_id=CAST(:i AS uuid)", {"i": inv["invitation_id"]})):
        with pytest.raises(IntegrityError, match="_release_sep"), admin_engine.begin() as c:
            c.execute(text(q), {"r": roles, "t": w.a, **args})


def test_somebody_who_only_looks_has_no_part_in_a_release(world):  # noqa: F811
    w = world()
    assert w.invite(w.owner, w.a, "x", "client_viewer", "release_reviewer", status=422)["error_code"] == "VALIDATION_FAILED"


def test_one_brand_and_the_platforms_own_people(world):  # noqa: F811
    w = world()
    inv = w.invite(w.owner, w.a, "rae", "release_reviewer", brand_id=f"{w.a}-brand")
    assert inv["brand_id"] == f"{w.a}-brand"
    actor = w.joined(w.owner, operator_tenant(), "tom", "release_reviewer")  # the reviewer of the price list, a duty of the release
    assert w.state(w.owner, operator_tenant(), actor)["fits"] is True


def test_the_migration_takes_no_role_away_silently(world, settings, admin_engine):  # noqa: F811
    drop_m44_rows(admin_engine)  # what other files recorded: the newer changes of the tables refuse for reasons of their own
    w = world()
    rae = w.joined(w.owner, w.a, "rae", "release_reviewer")
    with pytest.raises(Exception, match="RELEASE_ROLES_PRESENT"):
        _alembic("downgrade", "0129_ai_governance")
    assert bootstrap.current_revision(settings) == SCHEMA_REVISION and w.state(w.owner, w.a, rae)["fits"] is True  # nothing was undone

    def rules() -> list[tuple]:
        with admin_engine.connect() as c:
            return [tuple(x) for x in c.execute(text(
                "SELECT c.relname, c.relforcerowsecurity, o.conname, pg_get_constraintdef(o.oid) FROM pg_constraint o JOIN pg_class c ON c.oid = o.conrelid"
                " WHERE c.relname IN ('client_team_members', 'client_invitations') AND o.contype = 'c' ORDER BY 1, 3"))]
    full = rules()
    assert all(forced for _, forced, *_ in full) and sum("release_human" in d for *_, d in full) == 4
    w.roles(w.owner, w.a, rae, "publisher")
    with admin_engine.begin() as c:  # the accepted invitation still names the role
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("DELETE FROM client_invitations WHERE roles && ARRAY['release_reviewer','release_human']::text[]"))
    try:
        _alembic("downgrade", "0129_ai_governance")
        below = rules()
        assert not any("release_" in d for *_, d in below) and all(forced for _, forced, *_ in below) and len(below) == len(full) - 2
    finally:
        _alembic("upgrade", "head")
    assert rules() == full


def test_the_lists_agree():
    assert RELEASE < TEAM_ROLES and BY_PLATFORM == RELEASE | {"billing_approver"}
