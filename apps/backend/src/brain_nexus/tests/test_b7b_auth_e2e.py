"""Batch 7 lane B demonstration: OIDC login end to end against a local in-process test IdP.

The IdP is a loopback HTTP server on an ephemeral 127.0.0.1 port started by this test only (real RSA key from
``cryptography``; discovery, JWKS, authorize and token endpoints; PKCE S256 checked; single-use codes). The app is
the real ``create_app`` on the throwaway database (migration 0013). Nothing leaves the machine.

login -> IdP redirect -> callback -> ``__Host-bn_session`` -> authorized API call -> forbidden cross-tenant calls ->
approver action denied without MFA, allowed with ``amr=[mfa]`` -> logout -> session rejected.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
import pytest
from fastapi.testclient import TestClient

from brain_nexus.app import create_app
from brain_nexus.core.authz import AuthError, DevTokenAuthenticator
from brain_nexus.core.identity_store import DbMembershipStore
from brain_nexus.core.oidc import b64url_encode
from brain_nexus.core.sessions import SESSION_COOKIE
from brain_nexus.sandbox.auth_router import RefuseBearerAuthenticator, session_principal
from brain_nexus.sandbox.service import SandboxError
from brain_nexus.tests.conftest import B1, B3, P_STD, T1, T2, TOKEN_TABLE, TOKENS, insert_approval
from brain_nexus.tests.test_b7b_auth_crypto import RealKey

CLIENT_ID = "bn-web-e2e"
APP_ORIGIN = "https://app.example.test"
REDIRECT = f"{APP_ORIGIN}/auth/callback"


class LoopbackIdp:
    """Minimal OIDC provider for the test (authorization code + PKCE S256, public client)."""

    def __init__(self) -> None:
        self.key = RealKey("RSA", f"idp-{secrets.token_hex(4)}")
        self.codes: dict[str, dict] = {}
        self.next_claims: dict = {}
        self.requests: list[str] = []
        idp = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):  # keep test output clean
                pass

            def _json(self, status: int, obj: dict) -> None:
                body = json.dumps(obj).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):  # noqa: N802
                u = urlsplit(self.path)
                idp.requests.append(f"GET {u.path}")
                if u.path == "/.well-known/openid-configuration":
                    return self._json(200, idp.discovery())
                if u.path == "/jwks":
                    return self._json(200, {"keys": [idp.key.jwk(alg="RS256")]})
                if u.path == "/authorize":
                    q = {k: v[0] for k, v in parse_qs(u.query).items()}
                    if q.get("response_type") != "code" or q.get("code_challenge_method") != "S256" \
                            or q.get("client_id") != CLIENT_ID:
                        return self._json(400, {"error": "invalid_request"})
                    code = secrets.token_urlsafe(16)
                    idp.codes[code] = {"challenge": q["code_challenge"], "nonce": q["nonce"],
                                       "redirect_uri": q["redirect_uri"], "claims": dict(idp.next_claims)}
                    self.send_response(302)
                    self.send_header("Location", f"{q['redirect_uri']}?{urlencode({'code': code, 'state': q['state']})}")
                    self.end_headers()
                    return None
                return self._json(404, {"error": "not_found"})

            def do_POST(self):  # noqa: N802
                u = urlsplit(self.path)
                idp.requests.append(f"POST {u.path}")
                if u.path != "/token":
                    return self._json(404, {"error": "not_found"})
                form = {k: v[0] for k, v in parse_qs(self.rfile.read(int(self.headers["Content-Length"]))
                                                     .decode()).items()}
                grant = idp.codes.pop(form.get("code", ""), None)  # single use
                if grant is None or form.get("grant_type") != "authorization_code" \
                        or form.get("redirect_uri") != grant["redirect_uri"] or form.get("client_id") != CLIENT_ID:
                    return self._json(400, {"error": "invalid_grant"})
                challenge = b64url_encode(hashlib.sha256(form.get("code_verifier", "").encode()).digest())
                if challenge != grant["challenge"]:
                    return self._json(400, {"error": "invalid_grant"})
                tok = idp.key.mint({"nonce": grant["nonce"], **grant["claims"]}, issuer=idp.issuer, aud=CLIENT_ID)
                return self._json(200, {"token_type": "Bearer", "id_token": tok, "expires_in": 300})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.issuer = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def discovery(self) -> dict:
        return {"issuer": self.issuer, "authorization_endpoint": f"{self.issuer}/authorize",
                "token_endpoint": f"{self.issuer}/token", "jwks_uri": f"{self.issuer}/jwks",
                "end_session_endpoint": f"{self.issuer}/logout", "response_types_supported": ["code"],
                "code_challenge_methods_supported": ["S256"], "id_token_signing_alg_values_supported": ["RS256"]}

    def __enter__(self) -> "LoopbackIdp":
        self.thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture()
def idp():
    with LoopbackIdp() as i:
        yield i


@pytest.fixture()
def app_client(idp, monkeypatch, db, settings):
    env = {"BN_OIDC_ISSUER": idp.issuer, "BN_OIDC_CLIENT_ID": CLIENT_ID, "BN_OIDC_DISCOVERY": "true",
           "BN_OIDC_REDIRECT_ALLOWLIST": json.dumps([REDIRECT]),
           "BN_OIDC_POST_LOGOUT_REDIRECT_ALLOWLIST": json.dumps([f"{APP_ORIGIN}/"]),
           "BN_OIDC_ROLE_CLAIM": "groups",
           "BN_OIDC_ROLE_MAP": json.dumps({"bn-publishers": ["publisher"], "bn-approvers": ["sandbox_approver"]}),
           "BN_OIDC_CLIENT_ROLE_MAP": json.dumps({"bn-clients": ["client_viewer"]})}
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    app = create_app(settings=settings, db=db, authn=DevTokenAuthenticator(TOKEN_TABLE))
    return TestClient(app, base_url="https://testserver")  # the __Host- cookie is Secure


def _login(c: TestClient, idp: LoopbackIdp, claims: dict, *, tenant=T1, brand=B1, prop=P_STD) -> httpx.Response:
    r = c.post("/auth/v1/login", json={"redirect_uri": REDIRECT, "tenant_id": tenant, "brand_id": brand,
                                       "property_id": prop})
    assert r.status_code == 200, r.text
    start = r.json()
    assert start["authorization_url"].startswith(f"{idp.issuer}/authorize?")
    idp.next_claims = claims
    hop = httpx.get(start["authorization_url"], follow_redirects=False, timeout=5, trust_env=False)  # browser hop
    assert hop.status_code == 302
    loc = urlsplit(hop.headers["location"])
    assert f"{loc.scheme}://{loc.netloc}{loc.path}" == REDIRECT
    q = {k: v[0] for k, v in parse_qs(loc.query).items()}
    assert q["state"] == start["state"]
    return c.post("/auth/v1/callback", json={"state": q["state"], "code": q["code"], "redirect_uri": REDIRECT})


def test_oidc_login_to_logout_end_to_end(app_client, idp, db, admin_engine):
    c = app_client
    sub = f"e2e-{uuid.uuid4().hex[:8]}"
    actor = f"actor-e2e-{uuid.uuid4().hex[:6]}"
    DbMembershipStore(db).grant(issuer=idp.issuer, subject=sub, actor_id=actor, tenant_id=T1, brand_id=B1,
                                property_id=P_STD, roles=("publisher", "sandbox_approver"), created_by="test-admin")
    status = c.get("/auth/v1/status").json()
    assert status["oidc"] == "CONFIGURED" and status["login_available"] and status["rp_logout_available"]

    # 1) login without MFA: the approver role is withheld
    r = _login(c, idp, {"sub": sub, "groups": ["bn-publishers", "bn-approvers"], "amr": ["pwd"]})
    assert r.status_code == 200, r.text
    view = r.json()
    assert view["actor_id"] == actor and view["roles"] == ["publisher"] and view["auth_method"] == "oidc"
    assert view["mfa"] is False and view["amr"] == ["pwd"] and view["mfa_required_roles"] == ["sandbox_approver"]
    assert view["user"]["issuer"] == idp.issuer and view["scope"] == {"tenant_id": T1, "brand_id": B1,
                                                                       "property_id": P_STD}
    assert [m["current"] for m in view["memberships"]] == [True]
    set_cookie = r.headers["set-cookie"]
    assert set_cookie.startswith(f"{SESSION_COOKIE}=") and "HttpOnly" in set_cookie and "Secure" in set_cookie
    assert "Domain" not in set_cookie and "path=/" in set_cookie.lower() and "samesite=lax" in set_cookie.lower()
    assert c.cookies.get(SESSION_COOKIE) and not any(sub in x for x in idp.requests)
    assert {"GET /.well-known/openid-configuration", "GET /jwks", "POST /token"} <= set(idp.requests)

    # 2) authorized API call with the cookie only (no Authorization header)
    r = c.get("/sandbox/v1/context")
    assert r.status_code == 200 and r.json()["actor_id"] == actor and r.json()["roles"] == ["publisher"]
    assert c.get("/auth/v1/session").json()["session_id"] == view["session_id"]

    # 3) forbidden cross-tenant calls
    r = _login(c, idp, {"sub": sub, "groups": ["bn-publishers"]}, tenant=T2, brand=B3, prop=None)
    assert r.status_code == 403 and r.json()["reason"] == "NO_MEMBERSHIP"
    assert c.get("/sandbox/v1/context").json()["actor_id"] == actor  # the failed login kept the session
    r = c.post("/sandbox/v1/content-requests", headers={"Origin": APP_ORIGIN, "Idempotency-Key": f"i-{uuid.uuid4()}"},
               json={"brand_id": B3, "property_id": None, "platform": "whatsapp", "channel_id": f"{B3}-whatsapp-1",
                     "brief": "Cross-tenant attempt", "format": "text"})
    assert r.status_code == 403 and r.json()["error_code"] == "SCOPE_DENIED"
    other = insert_approval(admin_engine, tenant_id=T2, brand_id=B3, property_id=None, decision="PENDING",
                            subject_ref="sandbox:content:t2", asset_sha256="7" * 64, risk_class="standard")
    r = c.post(f"/sandbox/v1/approvals/{other}/decision", headers={"Origin": APP_ORIGIN,
                                                                   "Idempotency-Key": f"i-{uuid.uuid4()}"},
               json={"decision": "approve", "asset_hash": "7" * 64})
    assert r.status_code == 403  # no approver role in this session: refused before any lookup

    # 4) approver action: denied without MFA, refused cross-origin, allowed with amr=[mfa]
    appr = insert_approval(admin_engine, brand_id=B1, property_id=P_STD, decision="PENDING",
                           subject_ref="sandbox:content:e2e", asset_sha256="8" * 64, risk_class="standard",
                           author_id="author-e2e")
    decide = {"decision": "approve", "asset_hash": "8" * 64}
    r = c.post(f"/sandbox/v1/approvals/{appr}/decision", headers={"Origin": APP_ORIGIN,
                                                                  "Idempotency-Key": f"i-{uuid.uuid4()}"}, json=decide)
    assert r.status_code == 403 and r.json()["error_code"] == "FORBIDDEN"
    old_cookie = c.cookies.get(SESSION_COOKIE)
    r = _login(c, idp, {"sub": sub, "groups": ["bn-publishers", "bn-approvers"], "amr": ["pwd", "mfa"]})
    assert r.status_code == 200 and r.json()["roles"] == ["publisher", "sandbox_approver"] and r.json()["mfa"]
    assert r.json()["mfa_required_roles"] == [] and c.cookies.get(SESSION_COOKIE) != old_cookie
    stale = TestClient(c.app, base_url="https://testserver", cookies={SESSION_COOKIE: old_cookie})
    assert stale.get("/sandbox/v1/context").status_code == 401  # re-login revoked the previous session
    r = c.post(f"/sandbox/v1/approvals/{appr}/decision", headers={"Origin": "https://evil.example",
                                                                  "Idempotency-Key": f"i-{uuid.uuid4()}"}, json=decide)
    assert r.status_code == 403 and r.json()["error_code"] == "CSRF_ORIGIN_DENIED"
    r = c.post(f"/sandbox/v1/approvals/{appr}/decision", headers={"Idempotency-Key": f"i-{uuid.uuid4()}"},
               json=decide)
    assert r.status_code == 403 and r.json()["error_code"] == "CSRF_ORIGIN_DENIED"  # no Origin at all
    r = c.post(f"/sandbox/v1/approvals/{appr}/decision", headers={"Origin": APP_ORIGIN,
                                                                  "Idempotency-Key": f"i-{uuid.uuid4()}"}, json=decide)
    assert r.status_code == 200, r.text
    assert r.json()["decision"] == "GO" and r.json()["approver_id"] == actor
    r = c.post(f"/sandbox/v1/approvals/{other}/decision", headers={"Origin": APP_ORIGIN,
                                                                   "Idempotency-Key": f"i-{uuid.uuid4()}"},
               json={"decision": "approve", "asset_hash": "7" * 64})
    assert r.status_code == 404  # even as an approver, another tenant's approval does not exist (RLS)

    # 5) rotation, then logout: the session is rejected everywhere
    before = c.cookies.get(SESSION_COOKIE)
    r = c.post("/auth/v1/session/rotate", headers={"Origin": APP_ORIGIN})
    assert r.status_code == 200 and r.json()["session_id"] and c.cookies.get(SESSION_COOKIE) != before
    r = c.post("/auth/v1/logout")
    assert r.status_code == 200 and r.json()["revoked"] is True
    assert r.json()["logout_url"].startswith(f"{idp.issuer}/logout?")
    last = TestClient(c.app, base_url="https://testserver", cookies={SESSION_COOKIE: before})
    assert last.get("/sandbox/v1/context").status_code == 401  # rotated-away token
    assert c.get("/auth/v1/session").status_code == 401
    assert c.get("/sandbox/v1/context").status_code == 401


def test_logout_everywhere_revokes_all_sessions_of_the_actor(app_client, idp, db):
    sub = f"e2e-{uuid.uuid4().hex[:8]}"
    actor = f"actor-e2e-{uuid.uuid4().hex[:6]}"
    DbMembershipStore(db).grant(issuer=idp.issuer, subject=sub, actor_id=actor, tenant_id=T1, brand_id=B1,
                                property_id=P_STD, roles=("publisher",), created_by="test-admin")
    other = TestClient(app_client.app, base_url="https://testserver")
    assert _login(app_client, idp, {"sub": sub, "groups": ["bn-publishers"]}).status_code == 200
    assert _login(other, idp, {"sub": sub, "groups": ["bn-publishers"]}).status_code == 200
    r = app_client.post("/auth/v1/logout?everywhere=true")
    assert r.json()["revoked_sessions"] == 2
    assert other.get("/sandbox/v1/context").status_code == 401


def test_idp_claims_never_grant_tenant_or_roles(app_client, idp, db):
    sub = f"e2e-{uuid.uuid4().hex[:8]}"
    # no membership at all: claims naming a tenant / roles are ignored
    r = _login(app_client, idp, {"sub": sub, "groups": ["bn-publishers", "bn-approvers"], "amr": ["mfa"],
                                 "tenant_id": T1, "roles": ["founder"]})
    assert r.status_code == 403 and r.json()["reason"] == "NO_MEMBERSHIP"
    DbMembershipStore(db).grant(issuer=idp.issuer, subject=sub, actor_id=f"actor-{sub}", tenant_id=T1,
                                brand_id=B1, property_id=P_STD, roles=("client_viewer",), kind="client",
                                created_by="test-admin")
    r = _login(app_client, idp, {"sub": sub, "groups": ["bn-clients", "bn-publishers"], "amr": ["mfa"]})
    assert r.status_code == 200 and r.json()["roles"] == ["client_viewer"] and r.json()["audience"] == "client"
    assert app_client.get("/sandbox/v1/approvals").status_code == 403  # client principals: internal data refused
    assert app_client.get("/sandbox/v1/context").status_code == 200  # the opted-in client view


def test_dev_tokens_still_work_in_test_and_cookie_is_ignored_when_bearer_given(app_client):
    r = app_client.get("/sandbox/v1/context", headers={"Authorization": f"Bearer {TOKENS['publisher']}"})
    assert r.status_code == 200 and r.json()["actor_id"] == "actor-a1"
    assert app_client.get("/sandbox/v1/context").status_code == 401  # neither cookie nor token


@pytest.mark.parametrize("env", ["staging", "production"])
def test_deployed_environments_accept_sessions_only(env):
    svc = SimpleNamespace(settings=SimpleNamespace(env=env), auth_runtime=None)
    with pytest.raises(SandboxError) as ei:
        session_principal(svc, f"Bearer {TOKENS['publisher']}")
    assert ei.value.status == 401
    with pytest.raises(SandboxError) as ei:
        session_principal(svc, None)
    assert ei.value.status == 401
    with pytest.raises(AuthError):
        RefuseBearerAuthenticator().authenticate(f"Bearer {TOKENS['publisher']}")
    dev = SimpleNamespace(settings=SimpleNamespace(env="development"), auth_runtime=None)
    assert session_principal(dev, f"Bearer {TOKENS['publisher']}") is None  # dev keeps the dev-token path
