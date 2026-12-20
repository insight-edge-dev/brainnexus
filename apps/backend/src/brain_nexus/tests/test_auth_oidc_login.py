"""Batch 6 lane E: authorization-code + PKCE login, membership, roles, sessions, separation, env gating.

Local mocked IdP only (in-test key pair, in-test token exchanger); no network, no sockets.
"""

from __future__ import annotations

import os
from urllib.parse import parse_qs, urlsplit

import pytest

from brain_nexus.config.environment import ConfigError, ConfigSources, Layer
from brain_nexus.core import oidc
from brain_nexus.core.authz import (AuthError, DevTokenAuthenticator, Principal, authorize_approval, is_client,
                                    require_internal)
from brain_nexus.core.contracts import ErrorCode, Scope
from brain_nexus.core.oidc import (InMemoryMembershipStore, Membership, OidcAuthenticator, OidcError, TokenSet,
                                   pkce_challenge)
from brain_nexus.core.sessions import SessionAuthenticator, SessionError, SessionStore
from brain_nexus.tests.test_auth_oidc_tokens import (CLIENT_ID, ISSUER, FakeIdp, TestOnlyRs256Verifier,
                                                     _full_env, make_config)

REDIRECT = "https://app.example.test/auth/callback"
T = Scope(tenant_id="tenant-a", brand_id="brand-a1", property_id=None)


class Clock:
    def __init__(self, t: float = 1_900_000_000.0):
        self.t = t

    def __call__(self) -> float:
        return self.t


class FakeExchanger:
    """Plays the IdP token endpoint: checks the PKCE verifier against the challenge seen at /authorize."""

    def __init__(self, idp: FakeIdp, clock: Clock):
        self.idp, self.clock = idp, clock
        self.challenge: str | None = None
        self.nonce: str | None = None
        self.claims: dict = {}
        self.calls = 0

    def authorize(self, url: str) -> None:
        q = parse_qs(urlsplit(url).query)
        assert q["code_challenge_method"] == ["S256"] and q["response_type"] == ["code"]
        self.challenge, self.nonce = q["code_challenge"][0], q["nonce"][0]

    def exchange(self, *, token_endpoint, code, redirect_uri, code_verifier, client_id) -> TokenSet:
        self.calls += 1
        assert token_endpoint == f"{ISSUER}/token" and client_id == CLIENT_ID and code == "code-1"
        assert pkce_challenge(code_verifier) == self.challenge, "PKCE verifier mismatch"
        return TokenSet(id_token=self.idp.mint({"nonce": self.nonce, **self.claims}, now=self.clock()))


def _memberships() -> InMemoryMembershipStore:
    return InMemoryMembershipStore([
        Membership(ISSUER, "sub-alice", "actor-alice", "tenant-a", "brand-a1", None,
                   frozenset({"publisher", "sandbox_approver"})),
        Membership(ISSUER, "sub-bob", "actor-bob", "tenant-a", "brand-a1", None, frozenset({"sandbox_approver"})),
        Membership(ISSUER, "sub-carol", "actor-carol", "tenant-a", "brand-a1", None,
                   frozenset({"client_viewer"}), kind="client"),
    ])


@pytest.fixture()
def env():
    idp = FakeIdp.shared()
    clock = Clock()
    ex = FakeExchanger(idp, clock)
    auth = OidcAuthenticator(make_config(idp), memberships=_memberships(), verifier=TestOnlyRs256Verifier(),
                             exchanger=ex, env="test", clock=clock)
    return auth, ex, clock


def _login(auth, ex, *, sub="sub-alice", groups=("bn-publishers",), requested=T, amr=None):
    start = auth.begin_login(REDIRECT, requested)
    ex.authorize(start.authorization_url)
    ex.claims = {"sub": sub, "groups": list(groups)}
    if amr is not None:  # batch 7 lane B: privileged roles need MFA evidence (MfaPolicy)
        ex.claims["amr"] = list(amr)
    return auth.complete_login(state=start.state, code="code-1", redirect_uri=REDIRECT)


# ---- login flow -----------------------------------------------------------------------------------------
def test_authorization_url_has_pkce_state_nonce(env):
    auth, _, _ = env
    start = auth.begin_login(REDIRECT, T)
    q = parse_qs(urlsplit(start.authorization_url).query)
    assert start.authorization_url.startswith(f"{ISSUER}/authorize?")
    assert q["client_id"] == [CLIENT_ID] and q["redirect_uri"] == [REDIRECT] and q["state"] == [start.state]
    assert q["code_challenge_method"] == ["S256"] and len(q["nonce"][0]) >= 32 and "openid" in q["scope"][0]
    assert "code_verifier" not in q


def test_full_login_produces_membership_scoped_principal(env):
    auth, ex, _ = env
    p, claims = _login(auth, ex)
    assert p == Principal("actor-alice", frozenset({"publisher"}), T, human=True)
    assert claims["sub"] == "sub-alice"


@pytest.mark.parametrize("uri", ["https://app.example.test/auth/callback/", "https://evil.example/auth/callback",
                                 "https://app.example.test/auth/callback?x=1", "https://app.example.test", ""])
def test_redirect_must_be_exact_allowlisted(env, uri):
    auth, _, _ = env
    with pytest.raises(OidcError) as ei:
        auth.begin_login(uri, T)
    assert ei.value.reason == oidc.REDIRECT_NOT_ALLOWED


def test_callback_redirect_must_match_transaction(env):
    auth, ex, _ = env
    start = auth.begin_login(REDIRECT, T)
    ex.authorize(start.authorization_url)
    with pytest.raises(OidcError) as ei:
        auth.complete_login(state=start.state, code="code-1", redirect_uri="https://evil.example/cb")
    assert ei.value.reason == oidc.REDIRECT_NOT_ALLOWED and ex.calls == 0


def test_state_is_single_use_and_unknown_state_refused(env):
    auth, ex, _ = env
    start = auth.begin_login(REDIRECT, T)
    ex.authorize(start.authorization_url)
    ex.claims = {"sub": "sub-alice", "groups": ["bn-publishers"]}
    auth.complete_login(state=start.state, code="code-1", redirect_uri=REDIRECT)
    for state in (start.state, "forged-state", ""):
        with pytest.raises(OidcError) as ei:
            auth.complete_login(state=state, code="code-1", redirect_uri=REDIRECT)
        assert ei.value.reason == oidc.BAD_STATE


def test_login_transaction_expires(env):
    auth, ex, clock = env
    start = auth.begin_login(REDIRECT, T)
    ex.authorize(start.authorization_url)
    clock.t += oidc.LOGIN_TTL_S
    with pytest.raises(OidcError) as ei:
        auth.complete_login(state=start.state, code="code-1", redirect_uri=REDIRECT)
    assert ei.value.reason == oidc.BAD_STATE and ex.calls == 0


def test_nonce_from_another_transaction_rejected(env):
    auth, ex, _ = env
    a = auth.begin_login(REDIRECT, T)
    b = auth.begin_login(REDIRECT, T)
    ex.authorize(b.authorization_url)
    ex.challenge = None
    ex.authorize(a.authorization_url)
    nonce_a = ex.nonce
    ex.authorize(b.authorization_url)
    ex.nonce = nonce_a  # IdP returns a token bound to login A for login B's callback
    ex.claims = {"sub": "sub-alice", "groups": ["bn-publishers"]}
    with pytest.raises(OidcError) as ei:
        auth.complete_login(state=b.state, code="code-1", redirect_uri=REDIRECT)
    assert ei.value.reason == oidc.BAD_NONCE


def test_shipped_exchanger_never_calls_out(env):
    idp = FakeIdp.shared()
    auth = OidcAuthenticator(make_config(idp), memberships=_memberships(), verifier=TestOnlyRs256Verifier(),
                             env="test")
    start = auth.begin_login(REDIRECT, T)
    with pytest.raises(OidcError) as ei:
        auth.complete_login(state=start.state, code="code-1", redirect_uri=REDIRECT)
    assert ei.value.reason == oidc.TOKEN_EXCHANGE_PENDING


# ---- membership + roles ---------------------------------------------------------------------------------
def test_claims_alone_never_grant_tenant_access(env):
    auth, ex, _ = env
    with pytest.raises(OidcError) as ei:  # valid token, mapped role, but no membership for this subject
        _login(auth, ex, sub="sub-mallory")
    assert ei.value.reason == oidc.NO_MEMBERSHIP and ei.value.code == ErrorCode.FORBIDDEN


def test_membership_is_exact_scope(env):
    auth, ex, _ = env
    for other in (Scope(tenant_id="tenant-b", brand_id="brand-a1", property_id=None), Scope(tenant_id="tenant-a", brand_id="brand-a2", property_id=None),
                  Scope(tenant_id="tenant-a", brand_id=None, property_id=None)):
        with pytest.raises(OidcError) as ei:
            _login(auth, ex, requested=other)
        assert ei.value.reason == oidc.NO_MEMBERSHIP


def test_tenant_or_role_claims_are_ignored(env):
    auth, ex, _ = env
    start = auth.begin_login(REDIRECT, T)
    ex.authorize(start.authorization_url)
    ex.claims = {"sub": "sub-alice", "groups": ["bn-publishers"], "tenant_id": "tenant-b",
                 "roles": ["founder"], "email": "admin@brainnexus.example", "email_verified": True}
    p, _ = auth.complete_login(state=start.state, code="code-1", redirect_uri=REDIRECT)
    assert p.scope.tenant_id == "tenant-a" and p.roles == frozenset({"publisher"})


def test_roles_are_claim_map_intersected_with_membership(env):
    auth, ex, _ = env
    p, _ = _login(auth, ex, sub="sub-bob", groups=("bn-publishers", "bn-approvers"), amr=("mfa",))
    assert p.roles == frozenset({"sandbox_approver"})  # membership does not allow publisher
    with pytest.raises(OidcError) as ei:
        _login(auth, ex, sub="sub-bob", groups=("unmapped-group",))
    assert ei.value.reason == oidc.NO_ROLES


def test_client_never_gets_internal_powers(env):
    auth, ex, _ = env
    p, _ = _login(auth, ex, sub="sub-carol", groups=("bn-clients", "bn-publishers", "bn-approvers"))
    assert p.roles == frozenset({"client_viewer"}) and is_client(p)
    with pytest.raises(AuthError):
        require_internal(p)
    with pytest.raises(AuthError):
        authorize_approval(p, operator_id="actor-alice")


def test_client_membership_cannot_hold_internal_roles():
    with pytest.raises(ValueError):
        Membership(ISSUER, "s", "a", "tenant-a", None, None, frozenset({"client_viewer", "publisher"}), kind="client")
    with pytest.raises(ValueError):
        Membership(ISSUER, "s", "a", "tenant-a", None, None, frozenset({"client_viewer"}), kind="internal")


def test_mixed_claim_roles_resolve_to_client_only():
    assert oidc.restrict_client_roles(frozenset({"client_viewer", "founder"})) == frozenset({"client_viewer"})


def test_access_token_authentication_requires_membership(env):
    auth, _, clock = env
    idp = FakeIdp.shared()
    tok = idp.mint({"aud": "bn-api", "sub": "sub-alice"}, drop=("nonce",), now=clock())
    p = auth.authenticate_access_token(f"Bearer {tok}", T)
    assert p.actor_id == "actor-alice"
    tok2 = idp.mint({"aud": "bn-api", "sub": "sub-unknown"}, drop=("nonce",), now=clock())
    with pytest.raises(OidcError):
        auth.authenticate_access_token(f"Bearer {tok2}", T)
    with pytest.raises(OidcError):
        auth.authenticate_access_token(f"bearer {tok}", T)


# ---- separation of operator and approver ----------------------------------------------------------------
def test_operator_cannot_approve_own_item(env):
    auth, ex, _ = env
    alice, _ = _login(auth, ex, groups=("bn-publishers", "bn-approvers"), amr=("mfa",))
    assert alice.roles == frozenset({"publisher", "sandbox_approver"})
    with pytest.raises(AuthError) as ei:
        authorize_approval(alice, operator_id="actor-alice")
    assert "SELF_APPROVAL" in ei.value.message and ei.value.code == ErrorCode.FORBIDDEN
    with pytest.raises(AuthError):
        authorize_approval(alice, operator_id="actor-bob", author_id="actor-alice")
    bob, _ = _login(auth, ex, sub="sub-bob", groups=("bn-approvers",), amr=("mfa",))
    authorize_approval(bob, operator_id="actor-alice", author_id="actor-alice")  # distinct identity: allowed


def test_approval_requires_human_approver():
    s = Scope(tenant_id="tenant-a", brand_id="brand-a1", property_id=None)
    with pytest.raises(AuthError):
        authorize_approval(Principal("agent-1", frozenset({"sandbox_approver"}), s, human=False), operator_id="x")
    with pytest.raises(AuthError):
        authorize_approval(Principal("p-1", frozenset({"publisher"}), s, human=True), operator_id="x")


# ---- sessions -------------------------------------------------------------------------------------------
def _principal() -> Principal:
    return Principal("actor-alice", frozenset({"publisher"}), T, human=True)


def test_session_roundtrip_and_token_not_stored():
    clock = Clock()
    store = SessionStore(clock=clock)
    token, rec = store.create(_principal(), auth_method="oidc", issuer=ISSUER, subject="sub-alice")
    assert SessionAuthenticator(store).authenticate(f"Bearer {token}") == _principal()
    assert token not in repr(store.__dict__) and token not in repr(rec)
    view = rec.public_view(clock())
    assert view["audience"] == "internal" and "subject" not in view and view["idle_expires_in_s"] == 900


def test_session_idle_timeout():
    clock = Clock()
    store = SessionStore(idle_timeout_s=600, absolute_timeout_s=3600, clock=clock)
    token, _ = store.create(_principal(), auth_method="oidc")
    clock.t += 599
    store.validate(token)  # activity extends the idle window
    clock.t += 599
    store.validate(token)
    clock.t += 600
    with pytest.raises(SessionError) as ei:
        store.validate(token)
    assert ei.value.reason == "SESSION_IDLE"


def test_session_absolute_timeout_survives_activity_and_rotation():
    clock = Clock()
    store = SessionStore(idle_timeout_s=600, absolute_timeout_s=1800, clock=clock)
    token, _ = store.create(_principal(), auth_method="oidc")
    for _ in range(5):
        clock.t += 500
        if clock.t - 1_900_000_000.0 >= 1800:
            break
        token, _ = store.rotate(token)
    clock.t = 1_900_000_000.0 + 1800
    with pytest.raises(SessionError) as ei:
        store.validate(token)
    assert ei.value.reason == "SESSION_EXPIRED"


def test_rotation_revokes_old_token():
    store = SessionStore(clock=Clock())
    old, _ = store.create(_principal(), auth_method="oidc")
    new, rec = store.rotate(old, principal=Principal("actor-alice", frozenset({"viewer"}), T, human=True))
    with pytest.raises(SessionError):
        store.validate(old)
    assert store.validate(new).principal.roles == frozenset({"viewer"}) and new != old


def test_logout_and_actor_revocation():
    store = SessionStore(clock=Clock())
    a, _ = store.create(_principal(), auth_method="oidc")
    b, _ = store.create(_principal(), auth_method="oidc")
    assert store.revoke(a) is True and store.revoke(a) is False
    with pytest.raises(SessionError):
        store.validate(a)
    assert store.revoke_actor("actor-alice") == 1
    with pytest.raises(SessionError):
        store.validate(b)


@pytest.mark.parametrize("bad", [None, "", "Bearer", "Basic abc", "Bearer  x", "Bearer unknown"])
def test_session_authenticator_denies_by_default(bad):
    with pytest.raises(AuthError) as ei:
        SessionAuthenticator(SessionStore(clock=Clock())).authenticate(bad)
    assert ei.value.code == ErrorCode.UNAUTHENTICATED


def test_session_timeouts_are_capped():
    with pytest.raises(ValueError):
        SessionStore(idle_timeout_s=7200)
    with pytest.raises(ValueError):
        SessionStore(absolute_timeout_s=48 * 3600)


def test_rp_initiated_logout_url(env):
    auth, _, _ = env
    url = auth.logout_url("https://app.example.test/")
    q = parse_qs(urlsplit(url).query)
    assert url.startswith(f"{ISSUER}/logout?") and q["client_id"] == [CLIENT_ID] and "id_token_hint" not in q
    with pytest.raises(OidcError):
        auth.logout_url("https://evil.example/")
    plain = OidcAuthenticator(make_config(FakeIdp.shared(), end_session_endpoint=None),
                              memberships=_memberships(), verifier=TestOnlyRs256Verifier(), env="test")
    assert plain.logout_url() is None


# ---- environment gating ---------------------------------------------------------------------------------
def _src(env: str, values: dict[str, str]) -> ConfigSources:
    return ConfigSources(env=env, layers=(Layer("test", values),))


@pytest.mark.parametrize("env_name", ["staging", "production"])
def test_deployed_without_idp_refuses_to_start_auth(env_name):
    with pytest.raises(ConfigError, match=oidc.IDP_DECISION_PENDING):
        oidc.build_authenticator(_src(env_name, {}), memberships=InMemoryMembershipStore())


def test_dev_and_test_without_idp_keep_dev_tokens():
    assert oidc.build_authenticator(_src("development", {}), memberships=InMemoryMembershipStore()) is None
    assert oidc.build_authenticator(_src("test", {}), memberships=InMemoryMembershipStore()) is None


@pytest.mark.parametrize("env_name", ["staging", "production"])
def test_test_only_verifier_refused_when_deployed(env_name):
    idp = FakeIdp.shared()
    with pytest.raises(ConfigError, match=oidc.TEST_VERIFIER_FORBIDDEN):
        oidc.build_authenticator(_src(env_name, _full_env(idp)), memberships=InMemoryMembershipStore(),
                                 verifier=TestOnlyRs256Verifier())


def test_deployed_with_idp_uses_real_verifier():
    # batch 7 lane B: cryptography is pinned, so the default verifier is the real one (was: fail-closed stub).
    idp = FakeIdp.shared()
    auth = oidc.build_authenticator(_src("staging", _full_env(idp)), memberships=_memberships())
    assert isinstance(auth.verifier, oidc.CryptographySignatureVerifier) and auth.verifier.test_only is False
    assert auth.tokens.validate_id_token(idp.mint(), nonce="n-1")["sub"] == "sub-alice"
    with pytest.raises(OidcError) as ei:
        auth.tokens.validate_id_token(idp.mint(key=idp.other), nonce="n-1")
    assert ei.value.reason == oidc.BAD_SIGNATURE


@pytest.mark.parametrize("env_name", ["staging", "production", "STAGING"])
def test_dev_tokens_impossible_when_deployed(monkeypatch, env_name):
    monkeypatch.setenv("BN_ENV", env_name)
    with pytest.raises(RuntimeError, match="forbidden outside development/test"):
        DevTokenAuthenticator({"x" * 32: {"actor_id": "a", "tenant_id": "t"}})
    with pytest.raises(RuntimeError):
        DevTokenAuthenticator.from_env()
    assert os.environ["BN_ENV"] == env_name
