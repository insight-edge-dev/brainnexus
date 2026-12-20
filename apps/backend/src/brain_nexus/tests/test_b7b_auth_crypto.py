"""Batch 7 lane B: real JWS verification (cryptography), issuer-origin JWKS / discovery / token exchange (httpx
MockTransport only, no sockets), MFA policy for privileged roles. DB-free."""

from __future__ import annotations

import base64
import json
import time
from typing import Any

import httpx
import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa, utils

from brain_nexus.config.environment import ConfigError, ConfigSources, Layer
from brain_nexus.core import oidc
from brain_nexus.core.contracts import Scope
from brain_nexus.core.oidc import (CryptographySignatureVerifier, HttpxTokenExchanger, InMemoryMembershipStore,
                                   Membership, MfaPolicy, OidcError, RemoteJwks, RoleMapping, TokenValidator,
                                   b64url_encode, resolve_claims)

ISSUER = "https://idp.example.test"
CLIENT_ID = "bn-web"


def _b64i(i: int, size: int | None = None) -> str:
    size = size or (i.bit_length() + 7) // 8
    return b64url_encode(i.to_bytes(size, "big"))


class RealKey:
    """A real key pair from ``cryptography`` (RSA or EC) that signs compact JWS."""

    def __init__(self, kind: str = "RSA", kid: str = "rk1", curve: Any = None, bits: int = 2048):
        self.kind, self.kid = kind, kid
        if kind == "RSA":
            self.priv = rsa.generate_private_key(public_exponent=65537, key_size=bits)
        else:
            self.priv = ec.generate_private_key(curve or ec.SECP256R1())

    def jwk(self, **extra: Any) -> dict[str, Any]:
        pub = self.priv.public_key().public_numbers()
        if self.kind == "RSA":
            d = {"kty": "RSA", "kid": self.kid, "use": "sig", "n": _b64i(pub.n), "e": _b64i(pub.e)}
        else:
            size = (self.priv.curve.key_size + 7) // 8
            crv = {"secp256r1": "P-256", "secp384r1": "P-384", "secp521r1": "P-521"}[self.priv.curve.name]
            d = {"kty": "EC", "kid": self.kid, "use": "sig", "crv": crv, "x": _b64i(pub.x, size),
                 "y": _b64i(pub.y, size)}
        d.update(extra)
        return d

    def sign(self, alg: str, msg: bytes) -> bytes:
        h = {"256": hashes.SHA256, "384": hashes.SHA384, "512": hashes.SHA512}[alg[2:]]()
        if alg.startswith("RS"):
            return self.priv.sign(msg, padding.PKCS1v15(), h)
        if alg.startswith("PS"):
            return self.priv.sign(msg, padding.PSS(mgf=padding.MGF1(h), salt_length=h.digest_size), h)
        der = self.priv.sign(msg, ec.ECDSA(h))
        r, s = utils.decode_dss_signature(der)
        size = (self.priv.curve.key_size + 7) // 8
        return r.to_bytes(size, "big") + s.to_bytes(size, "big")

    def mint(self, claims: dict[str, Any], *, alg: str = "RS256", header: dict[str, Any] | None = None,
             issuer: str = ISSUER, aud: str = CLIENT_ID, now: float | None = None) -> str:
        now = time.time() if now is None else now
        body = {"iss": issuer, "aud": aud, "sub": "sub-alice", "iat": int(now), "exp": int(now) + 300,
                "nonce": "n-1"}
        body.update(claims)
        hdr = {"alg": alg, "kid": self.kid, "typ": "JWT", **(header or {})}
        h = b64url_encode(json.dumps(hdr).encode())
        p = b64url_encode(json.dumps(body).encode())
        return f"{h}.{p}.{b64url_encode(self.sign(alg, f'{h}.{p}'.encode()))}"


def _config(jwks: dict | None = None, **over: Any) -> oidc.OidcConfig:
    kw: dict[str, Any] = dict(
        issuer=ISSUER, client_id=CLIENT_ID, authorization_endpoint=f"{ISSUER}/authorize",
        token_endpoint=f"{ISSUER}/token", redirect_allowlist=frozenset({"https://app.example.test/auth/callback"}),
        role_mapping=RoleMapping(claim="groups", internal={"bn-publishers": frozenset({"publisher"}),
                                                           "bn-approvers": frozenset({"sandbox_approver"})},
                                 client={}),
        jwks=jwks if jwks is not None else {}, allowed_algs=frozenset({"RS256", "PS256", "ES256"}))
    kw.update(over)
    return oidc.OidcConfig(**kw)


@pytest.fixture(scope="module")
def keys() -> dict[str, RealKey]:
    return {"rsa": RealKey("RSA", "rk1"), "rsa2": RealKey("RSA", "rk2"), "ec": RealKey("EC", "ek1"),
            "ec384": RealKey("EC", "ek384", ec.SECP384R1())}


def _reason(fn, *a, **k) -> str:
    with pytest.raises(OidcError) as ei:
        fn(*a, **k)
    return ei.value.reason


# ---- real verifier ------------------------------------------------------------------------------------------
@pytest.mark.parametrize("alg,which", [("RS256", "rsa"), ("PS256", "rsa"), ("ES256", "ec")])
def test_real_signatures_verify(keys, alg, which):
    k = keys[which]
    v = TokenValidator(_config({"keys": [k.jwk()]}), CryptographySignatureVerifier())
    assert v.validate_id_token(k.mint({}, alg=alg), nonce="n-1")["sub"] == "sub-alice"


@pytest.mark.parametrize("alg,which", [("RS256", "rsa"), ("PS256", "rsa"), ("ES256", "ec")])
def test_tampered_or_foreign_signatures_rejected(keys, alg, which):
    k = keys[which]
    v = TokenValidator(_config({"keys": [k.jwk()]}), CryptographySignatureVerifier())
    tok = k.mint({}, alg=alg)
    h, p, s = tok.split(".")
    forged_p = b64url_encode(json.dumps({**json.loads(base64.urlsafe_b64decode(p + "==")), "sub": "mallory"})
                             .encode())
    assert _reason(v.validate_id_token, f"{h}.{forged_p}.{s}", nonce="n-1") == oidc.BAD_SIGNATURE
    other = RealKey("RSA" if which == "rsa" else "EC", k.kid)  # same kid, different key
    assert _reason(v.validate_id_token, other.mint({}, alg=alg), nonce="n-1") == oidc.BAD_SIGNATURE


def test_rs256_and_ps256_are_not_interchangeable(keys):
    k = keys["rsa"]
    v = TokenValidator(_config({"keys": [k.jwk()]}), CryptographySignatureVerifier())
    tok = k.mint({}, alg="PS256")
    h, p, s = tok.split(".")
    relabeled = b64url_encode(json.dumps({"alg": "RS256", "kid": k.kid, "typ": "JWT"}).encode())
    assert _reason(v.validate_id_token, f"{relabeled}.{p}.{s}", nonce="n-1") == oidc.BAD_SIGNATURE


def test_existing_refusals_still_hold_with_real_verifier(keys):
    k = keys["rsa"]
    v = TokenValidator(_config({"keys": [k.jwk()]}), CryptographySignatureVerifier())
    for alg in ("none", "HS256"):
        hdr = b64url_encode(json.dumps({"alg": alg, "kid": k.kid}).encode())
        body = b64url_encode(json.dumps({"iss": ISSUER}).encode())
        assert _reason(v.validate_id_token, f"{hdr}.{body}.c2ln", nonce="n-1") == oidc.ALG_NOT_ALLOWED
    # an EC key cannot verify an RS token (and vice versa): key-type consistency is checked before crypto
    ve = TokenValidator(_config({"keys": [keys["ec"].jwk(kid="rk1")]}), CryptographySignatureVerifier())
    assert _reason(ve.validate_id_token, k.mint({}), nonce="n-1") == oidc.KEY_MISMATCH
    # P-384 key under ES256 -> refused (curve mismatch)
    vc = TokenValidator(_config({"keys": [keys["ec384"].jwk(kid="ek1")]}), CryptographySignatureVerifier())
    assert _reason(vc.validate_id_token, keys["ec"].mint({}, alg="ES256"), nonce="n-1") == oidc.KEY_MISMATCH
    assert _reason(v.validate_id_token, k.mint({}, header={"jwk": k.jwk()}), nonce="n-1") == oidc.MALFORMED_TOKEN
    assert _reason(v.validate_id_token, k.mint({}, issuer="https://evil.example"), nonce="n-1") == oidc.BAD_ISSUER


def test_verifier_rejects_malformed_key_material(keys):
    v = CryptographySignatureVerifier()
    msg = b"a.b"
    sig = keys["ec"].sign("ES256", msg)
    bad = {**keys["ec"].jwk(), "x": keys["ec"].jwk()["y"]}  # point not on the curve
    assert v.verify("ES256", bad, msg, sig) is False
    assert v.verify("ES256", keys["ec"].jwk(), msg, sig[:-1]) is False  # wrong length
    assert v.verify("RS256", {"kty": "RSA", "n": "AQAB", "e": "AQAB"}, msg, b"x") is False
    assert v.test_only is False and oidc.default_verifier().__class__ is CryptographySignatureVerifier


# ---- remote JWKS (MockTransport) ----------------------------------------------------------------------------
class Clock:
    def __init__(self, t: float = 1_900_000_000.0):
        self.t = t

    def __call__(self) -> float:
        return self.t


def _jwks_transport(state: dict) -> httpx.MockTransport:
    def handler(req: httpx.Request) -> httpx.Response:
        state.setdefault("hosts", []).append(req.url.host)
        if state.get("fail"):
            return httpx.Response(503)
        return httpx.Response(200, json={"keys": state["keys"]})
    return httpx.MockTransport(handler)


def test_remote_jwks_cache_and_rotation_on_unknown_kid(keys):
    clock = Clock()
    state = {"keys": [keys["rsa"].jwk()]}
    src = RemoteJwks(f"{ISSUER}/jwks", ISSUER, transport=_jwks_transport(state), cache_s=300, min_refresh_s=30,
                     clock=clock)
    cfg = _config(jwks_uri=f"{ISSUER}/jwks")
    v = TokenValidator(cfg, CryptographySignatureVerifier(), clock=clock, jwks_source=src)
    assert v.validate_id_token(keys["rsa"].mint({}, now=clock()), nonce="n-1")
    assert v.validate_id_token(keys["rsa"].mint({}, now=clock()), nonce="n-1") and src.fetches == 1  # cached
    state["keys"] = [keys["rsa"].jwk(), keys["rsa2"].jwk()]  # IdP rotates in a new key
    clock.t += 31
    assert v.validate_id_token(keys["rsa2"].mint({}, now=clock()), nonce="n-1") and src.fetches == 2
    # unknown kid storms do not cause unbounded fetches
    stranger = RealKey("RSA", "zz")
    for _ in range(5):
        assert _reason(v.validate_id_token, stranger.mint({}, now=clock()), nonce="n-1") == oidc.UNKNOWN_KEY
    assert src.fetches == 2
    # a failed refresh keeps the cached keys
    state["fail"] = True
    clock.t += 301
    assert v.validate_id_token(keys["rsa"].mint({}, now=clock()), nonce="n-1")
    assert set(state["hosts"]) == {"idp.example.test"}


def test_remote_jwks_refuses_other_origins_and_private_members(keys):
    with pytest.raises(ConfigError):
        RemoteJwks("https://evil.example/jwks", ISSUER)
    with pytest.raises(ConfigError):
        _config(jwks_uri="https://evil.example/jwks")
    priv = {**keys["rsa"].jwk(), "d": "AAAA"}
    src = RemoteJwks(f"{ISSUER}/jwks", ISSUER, transport=_jwks_transport({"keys": [priv]}), clock=Clock())
    assert src.keys("rk1") == []
    down = RemoteJwks(f"{ISSUER}/jwks", ISSUER, transport=_jwks_transport({"keys": [], "fail": True}), clock=Clock())
    assert _reason(down.keys, "rk1") == oidc.JWKS_UNAVAILABLE


def test_remote_jwks_does_not_follow_redirects(keys):
    t = httpx.MockTransport(lambda r: httpx.Response(302, headers={"Location": "https://evil.example/jwks"}))
    src = RemoteJwks(f"{ISSUER}/jwks", ISSUER, transport=t, clock=Clock())
    assert _reason(src.keys, "rk1") == oidc.JWKS_UNAVAILABLE


# ---- token exchange (MockTransport) -------------------------------------------------------------------------
def _token_transport(seen: list, response: httpx.Response) -> httpx.MockTransport:
    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return response
    return httpx.MockTransport(handler)


def _exchange(ex: HttpxTokenExchanger):
    return ex.exchange(token_endpoint=f"{ISSUER}/token", code="c-1", redirect_uri="https://app.example.test/auth/"
                       "callback", code_verifier="v" * 64, client_id=CLIENT_ID)


def test_public_client_exchange_sends_pkce_and_no_secret(keys):
    seen: list = []
    t = _token_transport(seen, httpx.Response(200, json={"token_type": "Bearer", "id_token": "a.b.c",
                                                         "access_token": "at"}))
    ts = _exchange(HttpxTokenExchanger(_config({"keys": [keys["rsa"].jwk()]}), transport=t))
    assert ts.id_token == "a.b.c" and ts.access_token == "at"
    form = dict(x.split("=", 1) for x in seen[0].content.decode().split("&"))
    assert form["grant_type"] == "authorization_code" and form["code_verifier"] == "v" * 64
    assert form["client_id"] == CLIENT_ID and "client_secret" not in form
    assert "authorization" not in seen[0].headers and seen[0].method == "POST"


def test_confidential_client_reads_secret_through_env_reference(keys):
    seen: list = []
    t = _token_transport(seen, httpx.Response(200, json={"token_type": "bearer", "id_token": "a.b.c"}))
    cfg = _config({"keys": [keys["rsa"].jwk()]}, client_secret_ref="BN_TEST_IDP_SECRET")
    secret = "s3cr3t-value-for-test-only"
    ex = HttpxTokenExchanger(cfg, transport=t, environ={"BN_TEST_IDP_SECRET": secret})
    _exchange(ex)
    assert seen[0].headers["authorization"] == "Basic " + base64.b64encode(f"{CLIENT_ID}:{secret}".encode()).decode()
    assert secret not in repr(ex) and secret not in seen[0].content.decode()
    missing = HttpxTokenExchanger(cfg, transport=t, environ={})
    assert _reason(_exchange, missing) == oidc.CLIENT_SECRET_UNAVAILABLE
    with pytest.raises(ConfigError):
        HttpxTokenExchanger(_config({"keys": [keys["rsa"].jwk()]}, client_secret_ref="BN_OIDC_CLIENT_ID"))


@pytest.mark.parametrize("resp", [
    httpx.Response(400, json={"error": "invalid_grant", "error_description": "secret-ish detail"}),
    httpx.Response(200, json={"token_type": "mac", "id_token": "a.b.c"}),
    httpx.Response(200, json={"token_type": "Bearer"}),
    httpx.Response(200, content=b"not json"),
    httpx.Response(200, content=b"{" + b" " * (oidc.MAX_HTTP_BYTES + 1) + b"}"),
])
def test_token_exchange_failures_fail_closed_without_echo(keys, resp):
    ex = HttpxTokenExchanger(_config({"keys": [keys["rsa"].jwk()]}), transport=_token_transport([], resp))
    with pytest.raises(OidcError) as ei:
        _exchange(ex)
    assert ei.value.reason == oidc.TOKEN_EXCHANGE_FAILED and "secret-ish" not in ei.value.message


def test_token_exchange_timeout_and_endpoint_pinning(keys):
    def boom(req):
        raise httpx.ReadTimeout("slow", request=req)
    ex = HttpxTokenExchanger(_config({"keys": [keys["rsa"].jwk()]}), transport=httpx.MockTransport(boom))
    assert _reason(_exchange, ex) == oidc.TOKEN_EXCHANGE_FAILED
    with pytest.raises(OidcError) as ei:
        ex.exchange(token_endpoint="https://evil.example/token", code="c", redirect_uri="r", code_verifier="v",
                    client_id=CLIENT_ID)
    assert ei.value.reason == oidc.ORIGIN_NOT_ALLOWED
    with pytest.raises(ConfigError):
        _config({"keys": [keys["rsa"].jwk()]}, token_endpoint="https://evil.example/token")


# ---- discovery ----------------------------------------------------------------------------------------------
def _disc(meta: dict) -> httpx.MockTransport:
    return httpx.MockTransport(lambda r: httpx.Response(200, json=meta)
                               if r.url.path == "/.well-known/openid-configuration" else httpx.Response(404))


def test_discovery_validates_issuer_and_origins():
    good = {"issuer": ISSUER, "authorization_endpoint": f"{ISSUER}/authorize", "token_endpoint": f"{ISSUER}/token",
            "jwks_uri": f"{ISSUER}/jwks", "code_challenge_methods_supported": ["S256"]}
    assert oidc.fetch_discovery(ISSUER, transport=_disc(good))["jwks_uri"] == f"{ISSUER}/jwks"
    for bad in ({**good, "issuer": "https://other.example"}, {**good, "token_endpoint": "https://evil.example/t"},
                {**good, "code_challenge_methods_supported": ["plain"]}):
        with pytest.raises(ConfigError, match=oidc.DISCOVERY_FAILED):
            oidc.fetch_discovery(ISSUER, transport=_disc(bad))


def test_build_authenticator_with_discovery_and_jwks_uri(keys):
    meta = {"issuer": ISSUER, "authorization_endpoint": f"{ISSUER}/authorize", "token_endpoint": f"{ISSUER}/token",
            "jwks_uri": f"{ISSUER}/jwks"}

    def handler(r: httpx.Request) -> httpx.Response:
        if r.url.path == "/.well-known/openid-configuration":
            return httpx.Response(200, json=meta)
        if r.url.path == "/jwks":
            return httpx.Response(200, json={"keys": [keys["rsa"].jwk()]})
        return httpx.Response(404)
    env = {"BN_OIDC_ISSUER": ISSUER, "BN_OIDC_CLIENT_ID": CLIENT_ID, "BN_OIDC_DISCOVERY": "true",
           "BN_OIDC_REDIRECT_ALLOWLIST": json.dumps(["https://app.example.test/auth/callback"]),
           "BN_OIDC_ROLE_CLAIM": "groups", "BN_OIDC_ROLE_MAP": json.dumps({"bn-publishers": ["publisher"]})}
    auth = oidc.build_authenticator(ConfigSources(env="test", layers=(Layer("t", env),)),
                                    memberships=InMemoryMembershipStore(), transport=httpx.MockTransport(handler))
    assert auth.config.token_endpoint == f"{ISSUER}/token" and auth.config.jwks_uri == f"{ISSUER}/jwks"
    assert isinstance(auth.exchanger, HttpxTokenExchanger) and isinstance(auth.verifier,
                                                                          CryptographySignatureVerifier)
    assert auth.tokens.validate_id_token(keys["rsa"].mint({}), nonce="n-1")["sub"] == "sub-alice"


def test_deployed_config_refuses_plain_http_issuer():
    env = {"BN_OIDC_ISSUER": "http://127.0.0.1:9", "BN_OIDC_CLIENT_ID": CLIENT_ID,
           "BN_OIDC_AUTHORIZATION_ENDPOINT": "http://127.0.0.1:9/a", "BN_OIDC_TOKEN_ENDPOINT": "http://127.0.0.1:9/t",
           "BN_OIDC_REDIRECT_ALLOWLIST": json.dumps(["https://app.example.test/auth/callback"]),
           "BN_OIDC_ROLE_CLAIM": "groups", "BN_OIDC_JWKS_URI": "http://127.0.0.1:9/jwks"}
    with pytest.raises(ConfigError, match="https"):
        oidc.load_oidc_config(ConfigSources(env="staging", layers=(Layer("t", env),)))
    assert oidc.load_oidc_config(ConfigSources(env="test", layers=(Layer("t", env),))).jwks_uri.endswith("/jwks")


_MAPPING = RoleMapping(claim="groups", internal={"bn-publishers": frozenset({"publisher"}),
                                                 "bn-approvers": frozenset({"sandbox_approver"})}, client={})


# ---- MFA policy ---------------------------------------------------------------------------------------------
def _members() -> InMemoryMembershipStore:
    return InMemoryMembershipStore([Membership(ISSUER, "sub-alice", "actor-alice", "tenant-a", "brand-a1", None,
                                               frozenset({"publisher", "sandbox_approver"}))])


def _resolve(claims: dict, mfa: MfaPolicy):
    return resolve_claims({"sub": "sub-alice", "groups": ["bn-publishers", "bn-approvers"], **claims},
                          issuer=ISSUER, mapping=_MAPPING, memberships=_members(),
                          requested=Scope(tenant_id="tenant-a", brand_id="brand-a1", property_id=None), mfa=mfa)


def test_privileged_roles_stripped_without_mfa_evidence():
    pol = MfaPolicy()
    r = _resolve({}, pol)
    assert r.principal.roles == frozenset({"publisher"}) and r.stripped_roles == frozenset({"sandbox_approver"})
    assert r.mfa is False
    r = _resolve({"amr": ["pwd"]}, pol)
    assert "sandbox_approver" not in r.principal.roles
    r = _resolve({"amr": ["pwd", "mfa"]}, pol)
    assert r.principal.roles == frozenset({"publisher", "sandbox_approver"}) and r.mfa and r.amr == ("pwd", "mfa")
    acr_pol = MfaPolicy(acr_values=frozenset({"urn:example:mfa"}), amr_values=frozenset())
    assert _resolve({"amr": ["mfa"]}, acr_pol).mfa is False
    assert _resolve({"acr": "urn:example:mfa"}, acr_pol).principal.roles >= {"sandbox_approver"}
    # MFA never adds a role: the membership and the role map still decide
    assert _resolve({"amr": ["mfa"], "groups": ["bn-approvers"]}, pol).principal.roles == {"sandbox_approver"}


def test_privileged_only_user_without_mfa_gets_no_roles():
    store = InMemoryMembershipStore([Membership(ISSUER, "sub-bob", "actor-bob", "tenant-a", "brand-a1", None,
                                                frozenset({"sandbox_approver"}))])
    with pytest.raises(OidcError) as ei:
        resolve_claims({"sub": "sub-bob", "groups": ["bn-approvers"]}, issuer=ISSUER,
                       mapping=_MAPPING, memberships=store,
                       requested=Scope(tenant_id="tenant-a", brand_id="brand-a1", property_id=None),
                       mfa=MfaPolicy())
    assert ei.value.reason == oidc.NO_ROLES


def test_mfa_policy_from_config():
    base = {"BN_OIDC_ISSUER": ISSUER, "BN_OIDC_CLIENT_ID": CLIENT_ID,
            "BN_OIDC_AUTHORIZATION_ENDPOINT": f"{ISSUER}/a", "BN_OIDC_TOKEN_ENDPOINT": f"{ISSUER}/t",
            "BN_OIDC_REDIRECT_ALLOWLIST": json.dumps(["https://app.example.test/auth/callback"]),
            "BN_OIDC_ROLE_CLAIM": "groups", "BN_OIDC_JWKS": json.dumps({"keys": [{"kid": "x", "kty": "RSA"}]})}
    cfg = oidc.load_oidc_config(ConfigSources(env="test", layers=(Layer("t", base),)))
    assert cfg.mfa.privileged_roles >= {"sandbox_approver", "billing_approver", "account_owner"}
    assert cfg.mfa.amr_values == frozenset({"mfa"}) and cfg.mfa.acr_values == frozenset()
    cfg = oidc.load_oidc_config(ConfigSources(env="test", layers=(Layer("t", {
        **base, "BN_OIDC_MFA_ACR_VALUES": '["gold"]', "BN_OIDC_MFA_AMR_VALUES": '["hwk","otp"]',
        "BN_OIDC_MFA_PRIVILEGED_ROLES": '["sandbox_approver"]'}),)))
    assert cfg.mfa == MfaPolicy(frozenset({"sandbox_approver"}), frozenset({"gold"}), frozenset({"hwk", "otp"}))
    with pytest.raises(ConfigError):
        oidc.load_oidc_config(ConfigSources(env="test", layers=(Layer("t", {**base,
                                                                            "BN_OIDC_MFA_AMR_VALUES": '"mfa"'}),)))
