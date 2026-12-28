"""Mission 47 (PROPOSED ADR-0080): a duty of a release is kept until somebody ends it, checked before each use, and counts only with the accepted change.
Throwaway database, invented people."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.core import standing_roles as SR
from brain_nexus.core.authz import Principal
from brain_nexus.core.clients import ClientError, ClientStore, claim, operator_tenant
from brain_nexus.core.contracts import Scope
from brain_nexus.core.release_records import ReleaseRecords
from brain_nexus.tests.amendment_support import parts_in_force

OP = operator_tenant()
BOSS = Principal(actor_id="m47r-boss", roles=frozenset({"platform_admin"}), scope=Scope(tenant_id=OP, brand_id=None, property_id=None), human=True)
NAMES = {"m47r-ben": "Ben Builder", "m47r-tess": "Tess Tester", "m47r-ina": "Ina Independent"}


@pytest.fixture()
def team(db, settings, admin_engine):
    """Three accounts of the platform's team, each signed in today with a second factor."""
    ClientStore(db, settings).ensure_operator()
    ids = {}
    with admin_engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        for a in NAMES:
            u = ids[a] = x.execute(text("INSERT INTO users (issuer, subject, last_login_at) VALUES ('https://idp.test', :s, now()) RETURNING user_id"), {"s": uuid.uuid4().hex}).scalar_one()
            m = x.execute(text("INSERT INTO tenant_memberships (user_id, tenant_id, actor_id, roles, kind, created_by) VALUES (:u, :t, :a, ARRAY['platform_admin'], 'internal', 'test')"
                               " RETURNING membership_id"), {"u": u, "t": OP, "a": a}).scalar_one()
            x.execute(text("INSERT INTO auth_sessions (session_id, token_sha256, tenant_id, user_id, membership_id, actor_id, roles, human, auth_method, issuer, mfa, created_at, last_seen_at,"
                           " idle_timeout_s, absolute_expires_at) VALUES (:s, :h, :t, :u, :m, :a, ARRAY['platform_admin'], true, 'oidc', 'https://idp.test', true, now(), now(), 900,"
                           " now() + interval '8 hours')"), {"s": uuid.uuid4().hex[:24], "h": uuid.uuid4().hex * 2, "t": OP, "u": u, "m": m, "a": a})
    yield ids
    with admin_engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        x.execute(text("DELETE FROM standing_roles"))
        for t in ("auth_sessions", "tenant_memberships", "users"):
            x.execute(text(f"DELETE FROM {t} WHERE user_id = ANY(:u)"), {"u": list(ids.values())})


@pytest.fixture()
def desk(db, settings, team):
    me = SR.StandingRoles(db, settings)

    def do(duty, action="appoint", account=None, name=None, **kw):
        v = me.change(kw.pop("p", BOSS), duty, action=action, account=account, person_name=name or NAMES.get(account), own_name="Olga Owner", accept=kw.pop("accept", True))
        return next(d for d in v["duties"] if d["duty"] == duty)
    return do


def holder(db, duty):
    with db.scoped(OP) as conn:
        r = SR.holder(conn, duty)
    return r and r["account"]


def change(admin_engine, sql, **v):
    with admin_engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        x.execute(text(sql), v)


def test_without_the_accepted_change_the_list_decides_nothing(desk, db, admin_engine):
    assert desk("first_check", account="m47r-tess")["state"] == "active"
    assert holder(db, "first_check") is None
    with parts_in_force(admin_engine, 5):
        assert holder(db, "first_check") == "m47r-tess"
    assert holder(db, "first_check") is None


def test_a_withdrawn_role_stops_at_once(desk, db, admin_engine):
    with parts_in_force(admin_engine, 5):
        desk("first_check", account="m47r-tess")
        assert holder(db, "first_check") == "m47r-tess"
        assert desk("first_check", "withdraw")["state"] == "open"
        assert holder(db, "first_check") is None
        assert desk("first_check", account="m47r-ina")["account"] == "m47r-ina"  # and somebody else can take it


def _suspend(desk, db, admin_engine, team, sql, why, again):
    desk("first_check", account="m47r-tess")
    change(admin_engine, sql, u=team["m47r-tess"])
    assert holder(db, "first_check") is None  # checked before the use, not only once a month
    with db.scoped(OP) as conn:
        r = SR._last(conn, "first_check")[0]
    assert (r["event"], r["why"], r["given_by"]) == ("SUSPENDED", [why], SR.PROGRAM)
    if again:
        assert desk("first_check", "confirm")["state"] == "active"
        assert holder(db, "first_check") == "m47r-tess"  # the confirmation holds at the next use as well
    else:
        with pytest.raises(ClientError) as e:
            desk("first_check", "confirm")
        assert e.value.code == "ROLE_CHECK_FAILED"
    desk("first_check", "withdraw")


def test_a_failed_check_and_a_long_absence_suspend_the_role(desk, db, admin_engine, team, settings):
    with parts_in_force(admin_engine, 5):
        for sql, why, again in (
                ("UPDATE users SET last_login_at = now() - interval '91 days' WHERE user_id = :u", "ABSENT", True),
                ("UPDATE auth_sessions SET mfa = false WHERE user_id = :u", "SECOND_FACTOR", False)):
            _suspend(desk, db, admin_engine, team, sql, why, again)
            change(admin_engine, "UPDATE users SET last_login_at = now() WHERE user_id = :u", u=team["m47r-tess"])
            change(admin_engine, "UPDATE auth_sessions SET mfa = true WHERE user_id = :u", u=team["m47r-tess"])
        _suspend(desk, db, admin_engine, team, "UPDATE tenant_memberships SET roles = ARRAY['viewer'] WHERE user_id = :u", "RIGHT", False)
        change(admin_engine, "UPDATE tenant_memberships SET roles = ARRAY['platform_admin'] WHERE user_id = :u", u=team["m47r-tess"])
        _suspend(desk, db, admin_engine, team, "UPDATE users SET disabled_at = now() WHERE user_id = :u", "ACCOUNT", False)


def test_the_guardian_looks_by_itself_and_says_it(desk, db, admin_engine, team, settings):
    from brain_nexus.core.guardian import reviews

    desk("second_check", account="m47r-ina")
    now = datetime.now(timezone.utc)
    assert SR.check_all(db, now) == []
    with db.scoped(OP) as conn:
        n = conn.execute(text("SELECT count(*) FROM standing_roles")).scalar_one()
    assert SR.check_all(db, now + timedelta(days=2)) == []
    with db.scoped(OP) as conn:
        assert conn.execute(text("SELECT count(*) FROM standing_roles WHERE event = 'CHECKED'")).scalar_one() == 1 and n == 1
    change(admin_engine, "UPDATE auth_sessions SET mfa = false WHERE user_id = :u", u=team["m47r-ina"])
    reviews.check_platform(db, settings, datetime.now(timezone.utc))
    with db.scoped(OP) as conn:
        assert conn.execute(text("SELECT count(*) FROM guardian_alerts WHERE kind = 'standing_role.suspended' AND state = 'open'")).scalar_one() == 1
    desk("second_check", "withdraw")
    reviews.check_platform(db, settings, datetime.now(timezone.utc))
    with db.scoped(OP) as conn:
        assert conn.execute(text("SELECT count(*) FROM guardian_alerts WHERE kind = 'standing_role.suspended' AND state = 'open'")).scalar_one() == 0


def test_two_roles_that_do_not_go_together_are_refused(desk, db, team):
    desk("builder", account="m47r-ben")
    desk("first_check", account="m47r-tess")
    for duty, who in (("second_check", "m47r-ben"), ("second_check", "m47r-tess"), ("release_go", "m47r-ben")):
        with pytest.raises(ClientError) as e:
            desk(duty, account=who)
        assert e.value.code == "ROLE_CONFLICT"
    with pytest.raises(ClientError) as e:  # another account with the name of the same person
        desk("second_check", account="m47r-ina", name="Tess  tester")
    assert e.value.code == "ROLE_CONFLICT"
    assert desk("release_go", account="m47r-tess")["state"] == "active"


def test_a_program_appoints_and_confirms_nobody(desk, db, team):
    agent = Principal(actor_id="agent:A46@x", roles=frozenset({"platform_admin"}), scope=Scope(tenant_id=OP, brand_id=None, property_id=None), human=True)
    with pytest.raises(ClientError):
        desk("builder", account="m47r-ben", p=agent)
    for over in ({"e": "APPOINTED", "by": "agent:A46@standing-roles"}, {"e": "CONFIRMED", "by": "agent:A46@standing-roles"}):
        with pytest.raises(DBAPIError), db.scoped(OP) as conn:
            claim(conn, OP, platform=True)
            conn.execute(text("INSERT INTO standing_roles (tenant_id, duty, event, user_id, account, person_name, given_by, given_name) VALUES (:t, 'builder', :e, :u, 'm47r-ben', 'Ben Builder',"
                              " :by, 'Some Body')"), {"t": OP, "u": team["m47r-ben"], **over})
    desk("builder", account="m47r-ben")
    with pytest.raises(DBAPIError), db.scoped(OP) as conn:
        conn.execute(text("UPDATE standing_roles SET account = 'x'"))


def test_the_record_of_a_release_takes_its_people_from_here(desk, db, settings, admin_engine):
    for duty, who in (("builder", "m47r-ben"), ("first_check", "m47r-tess"), ("second_check", "m47r-ina")):
        desk(duty, account=who)
    body = {"name": "the next release", "scope_tenant": "nobody-here", "scope_brand": "b", "scope_property": "p", "platform": "youtube", "expires_at": datetime.now(timezone.utc) + timedelta(days=3)}
    with pytest.raises(ClientError) as e:
        ReleaseRecords(db, settings).record(BOSS, body)
    assert e.value.code == "THREE_PEOPLE_REQUIRED"  # as before: they are named for this release
    with parts_in_force(admin_engine, 5), pytest.raises(ClientError) as e:
        ReleaseRecords(db, settings).record(BOSS, body)
    assert e.value.code == "NOT_FOUND"  # the people are known now; only the invented client is not
