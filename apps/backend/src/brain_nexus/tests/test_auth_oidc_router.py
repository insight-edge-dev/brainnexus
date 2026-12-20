"""Batch 6 lane E: /auth/v1 router (DB-free app with only this router; mocked IdP; no network)."""

from __future__ import annotations

from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from brain_nexus.core.oidc import OidcAuthenticator
from brain_nexus.core.sessions import SESSION_COOKIE, SessionStore
from brain_nexus.sandbox.auth_router import build_auth_router
from brain_nexus.tests.test_auth_oidc_login import REDIRECT, Clock, FakeExchanger, _memberships
from brain_nexus.tests.test_auth_oidc_tokens import FakeIdp, TestOnlyRs256Verifier, make_config


def _client(auth, sessions) -> TestClient:
    app = FastAPI()
    app.include_router(build_auth_router(auth, sessions, env="test"))
    return TestClient(app, base_url="https://testserver")  # the session cookie is Secure


@pytest.fixture()
def wired():
    idp = FakeIdp.shared()
    clock = Clock()
    ex = FakeExchanger(idp, clock)
    auth = OidcAuthenticator(make_config(idp), memberships=_memberships(), verifier=TestOnlyRs256Verifier(),
                             exchanger=ex, env="test", clock=clock)
    sessions = SessionStore(clock=clock)
    return _client(auth, sessions), ex, sessions


def test_pending_idp_everywhere():
    c = _client(None, SessionStore())
    s = c.get("/auth/v1/status").json()
    assert s == {"oidc": "PENDING", "reason": "IDP_DECISION_PENDING", "login_available": False,
                 "rp_logout_available": False, "session_cookie": SESSION_COOKIE, "dev_tokens_allowed": True}
    r = c.post("/auth/v1/login", json={"redirect_uri": REDIRECT, "tenant_id": "tenant-a"})
    assert r.status_code == 503 and r.json()["reason"] == "IDP_DECISION_PENDING"
    r = c.post("/auth/v1/callback", json={"state": "s", "code": "c", "redirect_uri": REDIRECT})
    assert r.status_code == 503
    assert c.get("/auth/v1/session").status_code == 401


def test_login_callback_session_logout(wired):
    c, ex, sessions = wired
    r = c.post("/auth/v1/login", json={"redirect_uri": REDIRECT, "tenant_id": "tenant-a", "brand_id": "brand-a1"})
    assert r.status_code == 200
    body = r.json()
    ex.authorize(body["authorization_url"])
    assert parse_qs(urlsplit(body["authorization_url"]).query)["state"] == [body["state"]]
    ex.claims = {"sub": "sub-alice", "groups": ["bn-publishers"]}
    r = c.post("/auth/v1/callback", json={"state": body["state"], "code": "code-1", "redirect_uri": REDIRECT})
    assert r.status_code == 200, r.text
    view = r.json()
    assert view["actor_id"] == "actor-alice" and view["roles"] == ["publisher"] and view["audience"] == "internal"
    cookie = r.headers["set-cookie"]
    assert cookie.startswith(f"{SESSION_COOKIE}=") and "HttpOnly" in cookie and "Secure" in cookie
    assert "samesite=lax" in cookie.lower() and "Domain" not in cookie
    assert c.get("/auth/v1/session").json()["actor_id"] == "actor-alice"
    r = c.post("/auth/v1/logout")
    assert r.json()["revoked"] is True and r.json()["logout_url"].startswith("https://idp.example.test/logout?")
    assert sessions.active_count() == 0
    assert c.get("/auth/v1/session").status_code == 401


def test_callback_replay_and_bad_redirect(wired):
    c, ex, _ = wired
    body = c.post("/auth/v1/login", json={"redirect_uri": REDIRECT, "tenant_id": "tenant-a",
                                          "brand_id": "brand-a1"}).json()
    ex.authorize(body["authorization_url"])
    ex.claims = {"sub": "sub-alice", "groups": ["bn-publishers"]}
    cb = {"state": body["state"], "code": "code-1", "redirect_uri": REDIRECT}
    assert c.post("/auth/v1/callback", json=cb).status_code == 200
    r = c.post("/auth/v1/callback", json=cb)
    assert r.status_code == 401 and r.json()["reason"] == "BAD_STATE"
    r = c.post("/auth/v1/login", json={"redirect_uri": "https://evil.example/cb", "tenant_id": "tenant-a"})
    assert r.status_code == 422 and r.json()["reason"] == "REDIRECT_NOT_ALLOWED"


def test_callback_without_membership_is_forbidden_and_sets_no_cookie(wired):
    c, ex, sessions = wired
    body = c.post("/auth/v1/login", json={"redirect_uri": REDIRECT, "tenant_id": "tenant-b"}).json()
    ex.authorize(body["authorization_url"])
    ex.claims = {"sub": "sub-alice", "groups": ["bn-publishers"]}
    r = c.post("/auth/v1/callback", json={"state": body["state"], "code": "code-1", "redirect_uri": REDIRECT})
    assert r.status_code == 403 and r.json()["reason"] == "NO_MEMBERSHIP"
    assert "set-cookie" not in r.headers and sessions.active_count() == 0


def test_login_rejects_unknown_fields(wired):
    c, _, _ = wired
    r = c.post("/auth/v1/login", json={"redirect_uri": REDIRECT, "tenant_id": "tenant-a", "roles": ["founder"]})
    assert r.status_code == 422
