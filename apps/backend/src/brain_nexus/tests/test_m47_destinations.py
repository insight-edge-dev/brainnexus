"""Accounts for publishing and the switch of each platform (Mission 47, PROPOSED ADR-0087). YouTube is the stand-in with recorded answers: nothing here
reaches Google or WhatsApp, and no real channel is connected. A closing during a running upload is in ``test_m44_publisher``."""

from __future__ import annotations

import os
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from brain_nexus.core.clients import operator_tenant
from brain_nexus.publishing.accounts import SAYS, connection_state, next_statuses
from brain_nexus.publishing.platforms.descriptors import DESCRIPTORS, ENABLED
from brain_nexus.publishing.platforms.switches import CLOSED_AS_SHIPPED, NEEDS
from brain_nexus.tests.conftest import T1, T2
from brain_nexus.tests.test_m39_yt_api import (  # noqa: F401
    B, H, H_CL, H_PLATFORM, H_T2, REDIRECT, _account, _connect, _secrets_in, _submit, env)

SW = "/sandbox/v1/platforms/switches"


def _now(c, platform="youtube", tenant=None) -> dict:
    r = c.get(SW, headers=H_PLATFORM, params={"client": tenant} if tenant else {})
    assert r.status_code == 200, r.text
    return next(x for x in r.json()["items"] if x["platform"] == platform)


def _set(c, open_: bool, platform="youtube", tenant=None, headers=H_PLATFORM, version=None, reason="a decision in a test"):
    if version is None:
        x = _now(c, platform, tenant)
        version = (x["client"] if tenant else x["installation"])["version"]
    return c.post(f"{SW}/{platform}", headers=headers, json={"tenant_id": tenant, "open": open_, "reason": reason, "expected_version": version})


def _acc(c, account: str, headers=H, **params) -> dict:
    for offset in range(0, 1000, 100):
        for x in c.get("/sandbox/v1/accounts", headers=headers, params={"limit": 100, "offset": offset, **params}).json()["items"]:
            if x["account_id"] == account:
                return x
    raise AssertionError(f"{account} is not in the list")


def _to(c, account: str, status: str, headers=H, **params):
    return c.post(f"/sandbox/v1/accounts/{account}/status", headers=headers, params=params, json={
        "status": status, "expected_version": _acc(c, account, headers, **params)["version"], "reason": "asked for in a test"})


@pytest.fixture()
def opened(env):  # noqa: F811
    """Whatever a test closed is opened again."""
    yield env
    c = env["client"]
    for tenant in (None, T1):
        for platform in ("youtube", "whatsapp"):
            x = _now(c, platform, tenant)
            if not (x["client"] if tenant else x["installation"])["open"]:
                assert _set(c, True, platform, tenant).status_code == 200


# ---- the switch ------------------------------------------------------------------------------------------------------------------------
def test_the_confirmed_scope_is_open_and_nothing_else_can_be_opened(env):  # noqa: F811
    c = env["client"]
    items = {x["platform"]: x for x in c.get(SW, headers=H_PLATFORM).json()["items"]}
    assert {k for k, x in items.items() if x["open"]} == ENABLED - CLOSED_AS_SHIPPED == {"whatsapp", "youtube"} and set(items) == set(DESCRIPTORS)
    assert set(NEEDS) == set(DESCRIPTORS) - {"whatsapp", "youtube"} and CLOSED_AS_SHIPPED == {"telegram", "facebook"}
    assert all(items[p]["can_open"] is True and items[p]["needs"] == NEEDS[p] for p in CLOSED_AS_SHIPPED)  # Mission 48: a person opens them
    for platform in sorted(set(NEEDS) - CLOSED_AS_SHIPPED):
        assert items[platform]["can_open"] is False and items[platform]["needs"] == NEEDS[platform]
        for tenant in (None, T1):
            r = _set(c, True, platform, tenant)
            assert (r.status_code, r.json()["error_code"]) == (409, "PLATFORM_NOT_CONNECTED"), r.text


def test_only_the_super_admin_sees_and_sets_it(env, admin_engine):  # noqa: F811
    c = env["client"]
    for headers in (H, H_CL, H_T2):
        assert c.get(SW, headers=headers).status_code == 403
        for client in (T1, T2):  # not even the own one, and not by the way of a page of a client either
            assert c.get(SW, headers=headers, params={"client": client}).status_code == 403
            assert c.get(SW, headers=headers, params={"client": client, "tenant_id": client, "brand_id": B}).status_code == 403
        assert _set(c, False, headers=headers, version=0).status_code == 403
        assert _set(c, False, headers=headers, version=0, tenant=T1).status_code == 403
    assert _now(c)["open"] is True
    assert _set(c, False, "nowhere", version=0).status_code == 404
    assert c.get(SW, headers=H_PLATFORM, params={"client": "no-such-client"}).status_code == 404
    looks = "SELECT count(*) FROM audit_log WHERE event->'envelope'->>'event_type'='platform.client_page.read' AND event->'detail'->>'path'='/platforms/switches'"
    with admin_engine.connect() as a:
        before = a.execute(text(looks)).scalar()
        assert c.get(SW, headers=H_PLATFORM, params={"client": T1}).json()["tenant_id"] == T1  # the client as a whole, no brand
        assert a.execute(text(looks)).scalar() == before + 1
    r = _set(c, False, reason="the key is sk-" + "a" * 40)
    assert r.json()["error_code"] == "SECRET_REFUSED"


def test_closing_holds_what_waits_and_opening_lets_it_go_on(opened, admin_engine):
    c, mock = opened["client"], opened["mock"]
    aid = _account(admin_engine, "m47d-close")
    assert _connect(c, mock, aid)[1].status_code == 200
    job = _submit(c, aid, sha=opened["assets"].add(os.urandom(900))).json()
    before, made = _now(c)["installation"]["version"], mock.inserted
    r = _set(c, False)
    x = next(i for i in r.json()["items"] if i["platform"] == "youtube")
    assert r.status_code == 200 and x["open"] is False and x["installation"]["version"] == before + 1
    assert x["installation"]["set_by"] == "actor-yt-platform" and x["installation"]["reason"] == "a decision in a test"
    assert _set(c, False).json()["error_code"] == "NOTHING_CHANGED"
    assert _set(c, True, version=before).json()["error_code"] == "VERSION_CONFLICT"
    # the same program, not started again: what waits stays, nothing new is taken and nothing is connected
    held = c.post(f"/sandbox/v1/publishing/jobs/{job['job_id']}/execute", headers=H).json()
    assert (held["state"], held["last_code"], held["attempts"]) == ("HELD", "PLATFORM_CLOSED", 0) and mock.inserted == made
    refused = _submit(c, aid, sha=opened["assets"].add(os.urandom(901)))
    assert (refused.status_code, refused.json()["error_code"]) == (403, "PLATFORM_CLOSED")
    start = c.post(f"/sandbox/v1/youtube/accounts/{aid}/oauth/start", headers=H, json={})
    assert (start.status_code, start.json()["error_code"]) == (403, "PLATFORM_CLOSED")
    a = _acc(c, aid)
    assert (a["platform_state"], a["connection_state"]) == ("CLOSED", "closed") and "a decision" not in str(a)
    assert "PLATFORM_CLOSED" in str(c.get(f"/sandbox/v1/youtube/accounts/{aid}/health", headers=H).json()["blockers"])
    assert "youtube" in c.get("/sandbox/v1/publishing/capabilities", headers=H).json()["disabled_platforms"]
    assert {i["platform"]: i["state"] for i in c.get("/sandbox/v1/platforms/connectors", headers=H).json()["items"]}["youtube"] == "CLOSED"
    assert _acc(c, _account(admin_engine, "m47d-wa-open", platform="whatsapp"))["platform_state"] == "ENABLED_PLANNING"
    assert _set(c, True).status_code == 200
    done = c.post(f"/sandbox/v1/publishing/jobs/{job['job_id']}/execute", headers=H).json()
    assert done["state"] == "PUBLISHED" and mock.inserted == made + 1
    assert _acc(c, aid)["connection_state"] == "test"


def test_a_sign_in_that_was_under_way_when_it_closed_stores_nothing_and_a_channel_can_still_be_disconnected(opened, admin_engine):
    c, mock = opened["client"], opened["mock"]
    aid, old = _account(admin_engine, "m47d-under-way"), _account(admin_engine, "m47d-leaves")
    assert _connect(c, mock, old)[1].status_code == 200
    st = c.post(f"/sandbox/v1/youtube/accounts/{aid}/oauth/start", headers=H, json={}).json()
    code = mock.authorize(code_challenge=st["code_challenge"], seed="m47d-under-way")
    assert _set(c, False).status_code == 200
    r = c.post("/sandbox/v1/youtube/oauth/callback", headers=H, json={"state": st["state"], "code": code, "redirect_uri": REDIRECT})
    assert (r.status_code, r.json()["error_code"]) == (403, "PLATFORM_CLOSED")
    with admin_engine.connect() as a:
        assert a.execute(text("SELECT count(*) FROM youtube_connections WHERE account_id=:a"), {"a": aid}).scalar() == 0
    gone = c.post(f"/sandbox/v1/youtube/accounts/{old}/revoke", headers=H, json={"reason": "leaves the platform"})
    assert gone.status_code == 200 and gone.json()["provider_revocation"] == "REVOKED"


def test_closing_for_one_client_leaves_the_others_alone(opened, admin_engine, db):
    c = opened["client"]
    mine = _account(admin_engine, "m47d-mine")
    theirs = _account(admin_engine, "m47d-theirs", tenant=T2, brand="brand-b1", prop=None)
    assert _set(c, False, tenant=T1, reason="only this client is told to stop").status_code == 200
    assert _now(c)["open"] is True and _now(c, tenant=T1)["open"] is False and _now(c, tenant=T2)["open"] is True
    assert _acc(c, mine)["connection_state"] == "closed" and _acc(c, theirs, H_T2)["connection_state"] == "not_connected"
    for account, headers, code in ((mine, H, 403), (theirs, H_T2, 201)):
        assert c.post(f"/sandbox/v1/youtube/accounts/{account}/oauth/start", headers=headers, json={}).status_code == code
    with db.scoped(T2) as conn:  # the record of another client is not there for this one
        assert conn.execute(text("SELECT count(*) FROM platform_switches WHERE level='client' AND tenant_id=:t"), {"t": T1}).scalar() == 0


def test_the_records_are_kept_and_only_an_administrator_writes_one(opened, admin_engine, db):
    c = opened["client"]
    assert _set(c, False, "whatsapp").status_code == 200 and _set(c, True, "whatsapp").status_code == 200
    with admin_engine.connect() as a:
        rows = a.execute(text("SELECT version, open, set_by FROM platform_switches WHERE level='installation' AND platform='whatsapp' ORDER BY version")).all()
        said = a.execute(text("SELECT count(*) FROM audit_log WHERE tenant_id=:t AND event->'envelope'->>'event_type' IN ('platform.closed', 'platform.opened')"
                              " AND event->'detail'->>'platform'='whatsapp'"), {"t": operator_tenant()}).scalar()
    assert [(o, by) for _, o, by in rows[-2:]] == [(False, "actor-yt-platform"), (True, "actor-yt-platform")] and said >= 2
    for sql in ("UPDATE platform_switches SET open = false", "DELETE FROM platform_switches"):
        with pytest.raises(DBAPIError), db.scoped(operator_tenant()) as conn:
            conn.execute(text(sql))
    with pytest.raises(DBAPIError), db.scoped(T1) as conn:  # without the claim of the administrator
        conn.execute(text("INSERT INTO platform_switches (tenant_id, level, platform, version, open, reason, set_by) VALUES (:t, 'client', 'youtube',"
                          " 900, true, 'by itself', 'x')"), {"t": T1})
    with pytest.raises(DBAPIError), admin_engine.begin() as a:
        a.execute(text("DELETE FROM platform_switches"))


# ---- the accounts ------------------------------------------------------------------------------------------------------------------------
def _yt(status="connected", synthetic=False, code="CONNECTED"):
    return {"status": status, "synthetic": synthetic, "last_health_code": code}


@pytest.mark.parametrize("account, platform, yt, state", [
    ({"status": "draft"}, "ENABLED_PLANNING", None, "not_connected"), ({"status": "pending_authorization"}, "ENABLED_PLANNING", None, "waiting"),
    ({"status": "draft"}, "ENABLED_PLANNING", _yt(), "connected"), ({"status": "connected_synthetic"}, "ENABLED_PLANNING", _yt(synthetic=True), "test"),
    ({"status": "connected_synthetic"}, "ENABLED_PLANNING", None, "test"), ({"status": "draft"}, "ENABLED_PLANNING", _yt(code="REFRESH_HTTP_503"), "renewal_failed"),
    ({"status": "draft"}, "ENABLED_PLANNING", _yt("needs_reauth", code="REFRESH_INVALID_GRANT"), "needs_sign_in"),
    ({"status": "draft"}, "ENABLED_PLANNING", _yt("needs_reauth", code="SCOPES_REDUCED"), "permission_missing"),
    ({"status": "connected_synthetic"}, "ENABLED_PLANNING", _yt("revoked", True), "disconnected"), ({"status": "suspended"}, "ENABLED_PLANNING", _yt(), "paused"),
    ({"status": "disabled"}, "ENABLED_PLANNING", _yt(), "off"), ({"status": "draft"}, "CLOSED", _yt(), "closed"),
    ({"status": "disabled"}, "DISABLED_BY_SCOPE", None, "unavailable"), ({"status": "archived"}, "CLOSED", None, "archived"),
    ({"status": "draft", "platform": "whatsapp"}, "ENABLED_PLANNING", None, "not_ready"),
    ({"status": "connected_synthetic", "platform": "whatsapp"}, "ENABLED_PLANNING", None, "by_hand")])
def test_an_account_says_what_is_really_there(account, platform, yt, state):
    assert connection_state({"platform": "youtube", **account}, platform, yt) == state and (state in SAYS or state == "closed")


def test_a_real_connection_never_becomes_one_of_the_stand_in():
    a = {"platform": "youtube", "status": "draft"}
    assert next_statuses(a, _yt()) == {"suspended", "disabled", "archived"} and "suspended" not in next_statuses(a, None)
    assert next_statuses({**a, "status": "suspended"}, _yt()) == {"draft", "disabled", "archived"}
    assert next_statuses({**a, "status": "suspended"}, None) == {"connected_synthetic", "disabled", "archived"}


def test_a_connected_channel_is_paused_goes_on_without_a_new_sign_in_and_is_disconnected_before_it_is_archived(env, admin_engine):  # noqa: F811
    c, mock = env["client"], env["mock"]
    aid = _account(admin_engine, "m47d-pause")
    assert _connect(c, mock, aid)[1].status_code == 200
    with admin_engine.begin() as a:  # as after a sign-in at Google itself; no request is made with it
        a.execute(text("UPDATE youtube_connections SET synthetic=false, transport='real' WHERE account_id=:a"), {"a": aid})
        a.execute(text("UPDATE social_accounts SET status='draft', authorization_state='authorized' WHERE account_id=:a"), {"a": aid})
    assert _acc(c, aid)["connection_state"] == "connected"
    paused = _to(c, aid, "suspended").json()
    assert (paused["connection_state"], paused["authorization_state"], paused["next_statuses"]) == ("paused", "authorized", ["archived", "disabled", "draft"])
    assert _to(c, aid, "connected_synthetic").json()["error_code"] == "INVALID_TRANSITION"
    again = _to(c, aid, "draft").json()
    assert (again["connection_state"], again["authorization_state"]) == ("connected", "authorized")
    assert _to(c, aid, "archived").json()["error_code"] == "DISCONNECT_FIRST"
    with admin_engine.begin() as a:
        a.execute(text("UPDATE youtube_connections SET synthetic=true, transport='mock' WHERE account_id=:a"), {"a": aid})
    assert c.post(f"/sandbox/v1/youtube/accounts/{aid}/revoke", headers=H, json={"reason": "the client leaves"}).status_code == 200
    assert _acc(c, aid)["connection_state"] == "disconnected"
    assert _to(c, aid, "archived").json()["connection_state"] == "archived"


def test_a_whatsapp_channel_needs_no_key_only_a_person_who_posts(env, admin_engine):  # noqa: F811
    c = env["client"]
    with admin_engine.begin() as x:  # other tests give this client the usual limit, and it has many accounts by now
        x.execute(text("UPDATE client_entitlements SET max_accounts=1000 WHERE tenant_id=:t"), {"t": T1})
    r = c.post("/sandbox/v1/accounts", headers=H, json={"brand_id": B, "platform": "whatsapp", "handle": f"m47d-{uuid.uuid4().hex[:6]}", "display_name": "Notices"})
    a = r.json()
    assert r.status_code == 201, r.text
    assert a["connection_state"] == "not_ready" and "connected_synthetic" in a["next_statuses"]
    b = _to(c, a["account_id"], "connected_synthetic").json()
    assert b["connection_state"] == "by_hand" and "by hand" in b["connection_text"] and b["live_enabled"] is False
    assert _to(c, a["account_id"], "suspended").json()["connection_state"] == "paused"
    assert _to(c, a["account_id"], "connected_synthetic").json()["connection_state"] == "by_hand"


def test_a_super_admin_connects_a_channel_of_a_client_and_nobody_else_reaches_over(env, admin_engine, caplog):  # noqa: F811
    c, mock = env["client"], env["mock"]
    aid = _account(admin_engine, "m47d-for-client")
    of = {"tenant_id": T1}
    assert c.post(f"/sandbox/v1/youtube/accounts/{aid}/oauth/start", headers=H_T2, params=of, json={}).status_code == 403
    r = c.post(f"/sandbox/v1/youtube/accounts/{aid}/oauth/start", headers=H_PLATFORM, params=of, json={})
    assert r.status_code == 201, r.text
    st = r.json()
    back = {"state": st["state"], "code": mock.authorize(code_challenge=st["code_challenge"], seed="m47d-for-client"), "redirect_uri": REDIRECT}
    assert c.post("/sandbox/v1/youtube/oauth/callback", headers=H_PLATFORM, json=back).status_code == 400  # the client was not named
    assert c.post("/sandbox/v1/youtube/oauth/callback", headers=H_T2, params=of, json=back).status_code == 403
    r = c.post("/sandbox/v1/youtube/oauth/callback", headers=H_PLATFORM, params=of, json=back)
    assert r.status_code == 200 and r.json()["connected_by"] == "actor-yt-platform", r.text
    seen = [r.text]
    for method, path in (("get", "health"), ("post", "refresh")):
        x = c.request(method.upper(), f"/sandbox/v1/youtube/accounts/{aid}/{path}", headers=H_PLATFORM, params=of)
        assert x.status_code == 200 and x.json()["healthy"] is True, x.text
        seen.append(x.text)
        assert c.request(method.upper(), f"/sandbox/v1/youtube/accounts/{aid}/{path}", headers=H_T2, params=of).status_code == 403
    assert _acc(c, aid, H_PLATFORM, tenant_id=T1)["connection_state"] == "test"
    with admin_engine.connect() as a:
        said = a.execute(text("SELECT event::text FROM audit_log WHERE event->'envelope'->>'event_type' LIKE 'platform.publishing_access' OR"
                              " event->'envelope'->>'task_id' = :a"), {"a": aid}).scalars().all()
    assert any("youtube.connect" in x for x in said)
    everything = "\n".join([*seen, *said, caplog.text])
    assert not [s for s in _secrets_in(mock) if s in everything]


def test_an_account_belongs_to_its_client(env, admin_engine):  # noqa: F811
    c = env["client"]
    aid = _account(admin_engine, "m47d-alone")
    assert c.get("/sandbox/v1/accounts", headers=H_T2, params={"q": aid}).json()["total"] == 0
    assert c.post(f"/sandbox/v1/accounts/{aid}/status", headers=H_T2, json={"status": "archived", "expected_version": 0, "reason": "not theirs"}).status_code == 404
    assert c.post(f"/sandbox/v1/accounts/{aid}/status", headers=H_CL, json={"status": "archived", "expected_version": 0, "reason": "a reader"}).status_code == 403
