"""Mission 45, C045: the profile of a channel is written by one person and approved by another; it names who can get the channel back,
links only to approved pages, and says when another account is connected than the one that was meant (throwaway database, synthetic)."""

from __future__ import annotations

import json
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.tests.test_m45_guardian_db import H, approve, c, no, ok, people, q, two_clients  # noqa: F401

A, B = "m45cp", "m45cq"
people(A, B)
ONE, YT = f"{A}-one", "m45cp-yt"
ADMIN, AUTHOR, APPROVER = f"{A}:admin", f"{A}:author", f"{A}:approver"
TEAM = {"m45cp-asha": "Asha", "m45cp-ravi": "Ravi", "m45cp-lena": "Lena"}


@pytest.fixture(scope="module")
def world(c, admin_engine):  # noqa: F811
    out = two_clients(c, A, B)
    q(admin_engine, "INSERT INTO social_accounts (account_id, tenant_id, brand_id, platform, handle, display_name, status, created_by) VALUES"
      " (:a, :t, :b, 'youtube', 'm45cp-yt', 'Channel', 'draft', 'm45cp')", a=YT, t=A, b=ONE)
    for k, v in TEAM.items():
        q(admin_engine, "INSERT INTO client_team_members (tenant_id, actor_id, display_name, roles, brand_id, created_by, updated_by) VALUES"
          " (:t, :a, :n, ARRAY['brand_editor'], :b, 'm45cp', 'm45cp')", t=A, a=k, n=v, b=ONE)
    yield out
    _clear(admin_engine)
    with admin_engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        x.execute(text("DELETE FROM client_team_members WHERE tenant_id=:t"), {"t": A})
        x.execute(text("DELETE FROM social_accounts WHERE account_id=:a"), {"a": YT})


@pytest.fixture(autouse=True)
def empty(world, admin_engine):
    yield
    _clear(admin_engine)


def _clear(admin_engine) -> None:
    with admin_engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        x.execute(text("DELETE FROM channel_profiles WHERE tenant_id=:t"), {"t": A})
        x.execute(text("DELETE FROM youtube_connections WHERE account_id=:a"), {"a": YT})
        x.execute(text("UPDATE client_team_members SET status='active' WHERE tenant_id=:t"), {"t": A})
        x.execute(text("UPDATE social_accounts SET owner_actor_id=NULL WHERE account_id=:a"), {"a": YT})


def at(account: str = YT, more: str = "") -> str:
    return f"/sandbox/v1/accounts/{account}/profile{more}"


def words(version: int = 0, **kw) -> dict:
    return {"expected_version": version, "description": "Short lessons about money, for beginners.", "links": [], "platform_identity": None,
            "looks_after": "m45cp-asha", "recovery_owner": "m45cp-ravi", "recovery_second": "m45cp-lena", **kw}


def write(c, version=0, who=AUTHOR, **kw):  # noqa: F811
    return c.post(at(), headers=H(who), json=words(version, **kw))


def decide(c, version=1, approve=True, who=APPROVER, note=None):  # noqa: F811
    return c.post(at(more="/decision"), headers=H(who), json={"version": version, "approve": approve, "note": note})


def test_one_writes_another_approves_and_the_channel_has_its_person(c, admin_engine):  # noqa: F811
    start = ok(c.get(at(), headers=H(AUTHOR)))
    assert (start["version"], start["current"], start["proposed"]) == (0, None, None) and {x["name"] for x in start["people"]} >= set(TEAM.values())
    v = ok(write(c))
    assert v["current"] is None and v["proposed"]["version"] == 1 and v["actions"]["decide"]["allowed"] is False
    assert ok(c.get(at(), headers=H(APPROVER)))["actions"]["decide"]["allowed"] is True
    v = ok(decide(c))
    assert v["proposed"] is None and [(x["part"], x["name"], x["active"]) for x in v["current"]["people"]] == [
        ("looks_after", "Asha", True), ("recovery_owner", "Ravi", True), ("recovery_second", "Lena", True)]
    with admin_engine.connect() as x:
        assert x.execute(text("SELECT owner_actor_id FROM social_accounts WHERE account_id=:a"), {"a": YT}).scalar() == "m45cp-asha"
        assert x.execute(text("SELECT count(*) FROM audit_log WHERE event->'envelope'->>'task_id'=:a AND event->'envelope'->>'event_type' LIKE"
                              " 'channel.profile.%'"), {"a": YT}).scalar() == 2


def test_the_approved_one_stays_in_force_until_the_next_is_approved(c):  # noqa: F811
    ok(write(c)), ok(decide(c))
    v = ok(write(c, 1, description="Another text about the channel."))
    assert v["current"]["version"] == 1 and v["proposed"]["version"] == 2
    no(decide(c, 2, approve=False), 422, "VALIDATION_FAILED")  # a refusal says why
    v = ok(decide(c, 2, approve=False, note="too general for this channel"))
    assert v["current"]["version"] == 1 and [(x["version"], x["state"], x["decision_note"]) for x in v["earlier"]] == [
        (2, "refused", "too general for this channel")]
    ok(write(c, 2, description="A third text about the channel."))
    v = ok(decide(c, 3))
    assert v["current"]["version"] == 3 and [(x["version"], x["state"]) for x in v["earlier"]] == [(2, "refused"), (1, "replaced")]


def test_nobody_decides_about_their_own_words(c):  # noqa: F811
    ok(write(c, who=ADMIN))
    no(decide(c, who=ADMIN), 409, "SELF_APPROVAL")
    no(decide(c, who=AUTHOR), 403, "FORBIDDEN")  # may write, may not decide
    ok(decide(c))


def test_two_people_at_the_same_time_and_an_old_page(c):  # noqa: F811
    ok(write(c))
    no(write(c), 409, "VERSION_CONFLICT")
    no(write(c, 1), 409, "DECISION_OPEN")
    no(decide(c, 2), 409, "VERSION_CONFLICT")
    ok(decide(c))
    no(decide(c), 409, "VERSION_CONFLICT")


def test_what_a_profile_may_say(c, db):  # noqa: F811
    no(write(c, recovery_second="m45cp-ravi"), 422, "TWO_PEOPLE_NEEDED")
    no(write(c, recovery_owner="m45cq-admin"), 409, "PERSON_NOT_AVAILABLE")  # somebody of another client
    no(write(c, description="Sign in with password: Sommer2026!x"), 422, "SECRET_REFUSED")
    url = f"https://profile-{uuid.uuid4().hex[:8]}.test/"
    no(write(c, links=[url]), 409, "LINK_NOT_APPROVED")
    approve(db, A, url)
    v = ok(write(c, links=[url, url]))
    assert v["proposed"]["links"] == [url] and url in [x["url"] for x in v["pages"]]


ALL = {"promise": "You learn one thing about money in a minute.", "rhythm": "every Monday and Thursday", "series": ["Money on Monday", "Asked by you"],
       "behind_it": "Run by the example team. Some links earn a commission."}


def test_promise_rhythm_series_and_who_is_behind_it_are_approved_with_the_profile(c, admin_engine):  # noqa: F811
    v = ok(write(c))
    assert [v["proposed"][k] for k in ALL] == [None, None, [], None]  # not written yet, and said so
    ok(decide(c)), ok(write(c, 1, **{**ALL, "promise": "  You learn one thing\nabout money in a minute. "}))
    v = ok(c.get(at(), headers=H(APPROVER)))
    assert {k: v["proposed"][k] for k in ALL} == ALL and v["current"]["promise"] is None  # what is in force stays until the decision
    v = ok(decide(c, 2))
    assert {k: v["current"][k] for k in ALL} == ALL
    for k, new in (("promise", "'Something else for people'"), ("rhythm", "'daily'"), ("series", "ARRAY['x']"), ("behind_it", "'nobody'")):
        with pytest.raises(DBAPIError):
            q(admin_engine, f"UPDATE channel_profiles SET {k}={new} WHERE tenant_id=:t", t=A)


@pytest.mark.parametrize("part, said, code", [
    ("promise", "Follow us to win a prize every week", "PROMISE_NOT_ALLOWED"),
    ("promise", "Guaranteed profit for everybody who reads", "PROMISE_NOT_ALLOWED"),
    ("description", "You must follow this channel to understand money", "PROMISE_NOT_ALLOWED"),
    ("series", ["Hurry up Monday"], "PROMISE_NOT_ALLOWED"),
    ("rhythm", "daily, act now", "PROMISE_NOT_ALLOWED"),
    ("behind_it", "password: Sommer2026!x", "SECRET_REFUSED"),
    ("series", ["Monday", "monday"], "VALIDATION_FAILED"),
    ("series", ["  "], "VALIDATION_FAILED"),
    ("promise", "useful", "VALIDATION_FAILED")])
def test_what_a_channel_may_not_promise(c, part, said, code):  # noqa: F811
    r = write(c, **{part: said})
    no(r, 422, code)
    assert ok(c.get(at(), headers=H(AUTHOR)))["version"] == 0  # nothing was stored


def _run(admin_engine, status="NEEDS_REVIEW", brand=ONE, tenant=A, capability="C061", platform="youtube", promise="You learn something useful."):
    """What the step that drafts a promise leaves in the history of its run (see ``brain_executions``)."""
    run = uuid.uuid4()
    said = {"platform": platform, "value_proposition": promise, "schedule_promise": None, "series_candidates": [{"theme": "budget"}], "ownership_disclosure": "MISSING"}
    with admin_engine.begin() as x:
        x.execute(text("SET LOCAL session_replication_role = replica"))
        x.execute(text("INSERT INTO brain_executions (execution_id, tenant_id, brand_id, actor_id, correlation_id, idempotency_key, request_sha256,"
                       " temporal_workflow_id, spec_workflow_id, status, objective) VALUES (:e, :t, :b, 'm45cp', 'c', :k, 'r', 'w', 'W15', 'PLANNED', '{}')"), {"e": run, "t": tenant, "b": brand, "k": f"m45cp-{run}"})
        x.execute(text("INSERT INTO brain_execution_events (tenant_id, execution_id, seq, kind, role_id, capability_id, payload) VALUES (:t, :e, 1, 'routing',"
                       " 'A31', :c, CAST(:p AS jsonb))"), {"t": tenant, "e": run, "c": capability, "p": json.dumps({"supporting_run": {"status": status, "output": said}})})
    return str(run)


def test_the_drafted_words_are_a_suggestion_and_stay_with_their_brand(c, admin_engine):  # noqa: F811
    look = lambda: ok(c.get(at(), headers=H(AUTHOR)))  # noqa: E731
    try:
        assert look()["draft"] is None
        run = _run(admin_engine)
        for other in ({"status": "HELD"}, {"capability": "C095", "platform": "whatsapp"}, {"brand": f"{A}-two"}, {"tenant": B, "brand": f"{B}-one"}):
            _run(admin_engine, **{"promise": "Words that are not for this channel.", **other})
        v = look()
        assert {k: v["draft"][k] for k in ("promise", "rhythm", "series", "run", "names_who_is_behind_it")} == {
            "promise": "You learn something useful.", "rhythm": None, "series": ["budget"], "run": run, "names_who_is_behind_it": False}
        assert (v["version"], v["current"], v["proposed"]) == (0, None, None)  # nobody has written or approved anything
        ok(write(c, promise=v["draft"]["promise"], series=v["draft"]["series"]))
        no(decide(c, who=AUTHOR), 403, "FORBIDDEN")
        assert ok(decide(c))["current"]["promise"] == "You learn something useful."
    finally:
        with admin_engine.begin() as x:
            x.execute(text("SET LOCAL session_replication_role = replica"))
            x.execute(text("DELETE FROM brain_execution_events WHERE execution_id IN (SELECT execution_id FROM brain_executions WHERE actor_id='m45cp')"))
            x.execute(text("DELETE FROM brain_executions WHERE actor_id='m45cp'"))


def test_who_has_left_is_said_and_cannot_be_approved(c, admin_engine):  # noqa: F811
    ok(write(c)), ok(decide(c)), ok(write(c, 1))
    q(admin_engine, "UPDATE client_team_members SET status='disabled', version=version+1 WHERE tenant_id=:t AND actor_id='m45cp-ravi'", t=A)
    v = ok(c.get(at(), headers=H(APPROVER)))
    assert {x["part"]: x["active"] for x in v["current"]["people"]} == {"looks_after": True, "recovery_owner": False, "recovery_second": True}
    no(decide(c, 2), 409, "PERSON_NOT_AVAILABLE")
    ok(decide(c, 2, approve=False, note="name somebody else"))


def test_another_connected_account_is_named_and_one_for_practice_says_nothing(c, admin_engine):  # noqa: F811
    right, wrong = "UC" + "r" * 22, "UC" + "w" * 22
    ok(write(c, platform_identity=right)), ok(decide(c))
    connected = lambda who, practice: q(  # noqa: E731
        admin_engine, "INSERT INTO youtube_connections (connection_id, tenant_id, brand_id, account_id, youtube_channel_id, status, granted_scopes,"
        " synthetic, transport, connected_by) VALUES (gen_random_uuid(), :t, :b, :a, :c, 'connected', '{}', :p, :m, 'm45cp')", t=A, b=ONE, a=YT, c=who,
        p=practice, m="mock" if practice else "real")
    gone = lambda: q(admin_engine, "DELETE FROM youtube_connections WHERE account_id=:a", a=YT)  # noqa: E731
    look = lambda: ok(c.get(at(), headers=H(AUTHOR)))  # noqa: E731
    assert look()["identity_fits"] is None
    connected(wrong, True)
    assert look()["identity_fits"] is None and look()["connected_as"] is None
    gone()
    connected(wrong, False)
    assert look()["identity_fits"] is False
    gone()
    connected(right, False)
    assert look()["identity_fits"] is True


def test_other_clients_viewers_and_the_platform_stay_out(c):  # noqa: F811
    ok(write(c))
    for who in (f"{B}:admin", f"{B}:author"):
        no(c.get(at(), headers=H(who)), 404, "NOT_FOUND")
        no(write(c, who=who), 404, "NOT_FOUND")
    no(c.get(at(), headers=H(f"{A}:viewer")), 403, "FORBIDDEN")
    no(c.get(at(), headers=H("one")), 403, "FORBIDDEN")
    no(write(c, 1, who=APPROVER), 403, "FORBIDDEN")


def test_the_database_keeps_the_rules_by_itself(c, admin_engine):  # noqa: F811
    ok(write(c))
    for sql in ("UPDATE channel_profiles SET description='Something else entirely' WHERE tenant_id=:t",
                "UPDATE channel_profiles SET state='approved', decided_by=written_by, decided_at=now() WHERE tenant_id=:t",
                "UPDATE channel_profiles SET state='replaced', decided_by='x', decided_at=now() WHERE tenant_id=:t",
                "DELETE FROM channel_profiles WHERE tenant_id=:t"):
        with pytest.raises(DBAPIError):
            q(admin_engine, sql, t=A)
    ok(decide(c))
    with pytest.raises(DBAPIError):
        q(admin_engine, "UPDATE channel_profiles SET decision_note='changed later' WHERE tenant_id=:t", t=A)
