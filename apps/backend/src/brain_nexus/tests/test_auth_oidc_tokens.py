"""Batch 6 lane E: OIDC token validation against a local mocked IdP (in-test RSA key pair + JWKS dict).

No network, no sockets. The RSA key pair and the RS256 signer/verifier below are TEST-ONLY (pure Python, RFC 8017
RSASSA-PKCS1-v1_5 with SHA-256): the backend has no crypto library, and the shipped verifier refuses everything.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import time
from typing import Any

import pytest

from brain_nexus.config.environment import ConfigError, ConfigSources, Layer
from brain_nexus.core import oidc
from brain_nexus.core.oidc import (OidcConfig, OidcError, RoleMapping, TokenValidator, UnavailableSignatureVerifier,
                                   b64url_encode)

ISSUER = "https://idp.example.test"
CLIENT_ID = "bn-web-client"
API_AUD = "bn-api"
_SHA256_DIGEST_INFO = bytes.fromhex("3031300d060960864801650304020105000420")


# ---- test-only RSA ---------------------------------------------------------------------------------------
def _probable_prime(bits: int) -> int:
    small = (3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37, 41, 43, 47)
    while True:
        n = secrets.randbits(bits) | (1 << (bits - 1)) | (1 << (bits - 2)) | 1
        if any(n % p == 0 for p in small):
            continue
        d, r = n - 1, 0
        while d % 2 == 0:
            d //= 2
            r += 1
        for _ in range(24):
            a = secrets.randbelow(n - 3) + 2
            x = pow(a, d, n)
            if x in (1, n - 1):
                continue
            for _ in range(r - 1):
                x = pow(x, 2, n)
                if x == n - 1:
                    break
            else:
                break
        else:
            return n


class RsaKey:
    def __init__(self, bits: int = 2048):
        e = 65537
        while True:
            p, q = _probable_prime(bits // 2), _probable_prime(bits // 2)
            phi = (p - 1) * (q - 1)
            if p != q and phi % e and (p * q).bit_length() == bits:
                break
        self.n, self.e, self.d = p * q, e, pow(e, -1, phi)
        self.k = (self.n.bit_length() + 7) // 8

    def _em(self, msg: bytes) -> bytes:
        t = _SHA256_DIGEST_INFO + hashlib.sha256(msg).digest()
        return b"\x00\x01" + b"\xff" * (self.k - len(t) - 3) + b"\x00" + t

    def sign(self, msg: bytes) -> bytes:
        return pow(int.from_bytes(self._em(msg), "big"), self.d, self.n).to_bytes(self.k, "big")

    def jwk(self, kid: str, **extra: Any) -> dict[str, Any]:
        def enc(i: int) -> str:
            return b64url_encode(i.to_bytes((i.bit_length() + 7) // 8, "big"))

        return {"kty": "RSA", "kid": kid, "use": "sig", "alg": "RS256", "n": enc(self.n), "e": enc(self.e), **extra}


class TestOnlyRs256Verifier:
    """RSASSA-PKCS1-v1_5 verify for RS256. Test-only: refused by OidcAuthenticator in staging/production."""

    test_only = True

    def supported_algs(self) -> frozenset[str]:
        return frozenset({"RS256"})

    def verify(self, alg: str, jwk: dict, signing_input: bytes, signature: bytes) -> bool:
        assert alg == "RS256" and jwk["kty"] == "RSA"
        n = int.from_bytes(oidc.b64url_decode(jwk["n"]), "big")
        e = int.from_bytes(oidc.b64url_decode(jwk["e"]), "big")
        k = (n.bit_length() + 7) // 8
        if len(signature) != k:
            return False
        s = int.from_bytes(signature, "big")
        if s >= n:
            return False
        em = pow(s, e, n).to_bytes(k, "big")
        t = _SHA256_DIGEST_INFO + hashlib.sha256(signing_input).digest()
        expected = b"\x00\x01" + b"\xff" * (k - len(t) - 3) + b"\x00" + t
        return hmac.compare_digest(em, expected)


class FakeIdp:
    """Mocked IdP: a key pair, its JWKS, and a token minting helper. No HTTP."""

    _shared: "FakeIdp | None" = None

    def __init__(self) -> None:
        self.key = RsaKey()
        self.other = RsaKey()  # a key that is NOT in the JWKS
        self.kid = "k1"
        self.jwks = {"keys": [self.key.jwk(self.kid)]}

    @classmethod
    def shared(cls) -> "FakeIdp":
        if cls._shared is None:
            cls._shared = cls()
        return cls._shared

    def mint(self, claims: dict[str, Any] | None = None, *, header: dict[str, Any] | None = None,
             key: RsaKey | None = None, now: float | None = None, drop: tuple[str, ...] = ()) -> str:
        now = time.time() if now is None else now
        body = {"iss": ISSUER, "aud": CLIENT_ID, "sub": "sub-alice", "iat": int(now), "exp": int(now) + 300,
                "nonce": "n-1", "groups": ["bn-publishers"]}
        body.update(claims or {})
        for d in drop:
            body.pop(d, None)
        hdr = {"alg": "RS256", "kid": self.kid, "typ": "JWT"}
        hdr.update(header or {})
        h = b64url_encode(json.dumps(hdr).encode())
        p = b64url_encode(json.dumps(body).encode())
        sig = (key or self.key).sign(f"{h}.{p}".encode())
        return f"{h}.{p}.{b64url_encode(sig)}"


def make_config(idp: FakeIdp, **over: Any) -> OidcConfig:
    kw: dict[str, Any] = dict(
        issuer=ISSUER, client_id=CLIENT_ID, authorization_endpoint=f"{ISSUER}/authorize",
        token_endpoint=f"{ISSUER}/token", redirect_allowlist=frozenset({"https://app.example.test/auth/callback"}),
        role_mapping=RoleMapping(claim="groups",
                                 internal={"bn-publishers": frozenset({"publisher"}),
                                           "bn-approvers": frozenset({"sandbox_approver"})},
                                 client={"bn-clients": frozenset({"client_viewer"})}),
        jwks=idp.jwks, api_audience=API_AUD, end_session_endpoint=f"{ISSUER}/logout",
        post_logout_redirect_allowlist=frozenset({"https://app.example.test/"}))
    kw.update(over)
    return OidcConfig(**kw)


@pytest.fixture(scope="module")
def idp() -> FakeIdp:
    return FakeIdp.shared()


@pytest.fixture()
def validator(idp: FakeIdp) -> TokenValidator:
    return TokenValidator(make_config(idp), TestOnlyRs256Verifier())


def _reason(fn, *a, **k) -> str:
    with pytest.raises(OidcError) as ei:
        fn(*a, **k)
    return ei.value.reason


# ---- happy path ------------------------------------------------------------------------------------------
def test_valid_id_token_accepted(idp, validator):
    claims = validator.validate_id_token(idp.mint(), nonce="n-1")
    assert claims["sub"] == "sub-alice" and claims["iss"] == ISSUER


def test_valid_access_token_accepted(idp, validator):
    claims = validator.validate_access_token(idp.mint({"aud": API_AUD}, drop=("nonce",)))
    assert claims["aud"] == API_AUD


# ---- algorithm / key confusion -----------------------------------------------------------------------------
def _forge(alg: str, idp: FakeIdp) -> str:
    h = b64url_encode(json.dumps({"alg": alg, "kid": idp.kid}).encode())
    now = int(time.time())
    p = b64url_encode(json.dumps({"iss": ISSUER, "aud": CLIENT_ID, "sub": "x", "iat": now, "exp": now + 60,
                                  "nonce": "n-1"}).encode())
    if alg.startswith("HS"):  # HMAC keyed with the public JWK: the classic key-confusion attack
        sig = hmac.new(json.dumps(idp.jwks["keys"][0]).encode(), f"{h}.{p}".encode(), hashlib.sha256).digest()
        return f"{h}.{p}.{b64url_encode(sig)}"
    return f"{h}.{p}."


@pytest.mark.parametrize("alg", ["none", "HS256", "HS384", "HS512", "None", "NONE"])
def test_none_and_hmac_algs_rejected(idp, validator, alg):
    assert _reason(validator.validate_id_token, _forge(alg, idp), nonce="n-1") in (oidc.ALG_NOT_ALLOWED,
                                                                                  oidc.MALFORMED_TOKEN)


def test_hs_algs_cannot_be_configured(idp):
    with pytest.raises(ConfigError):
        make_config(idp, allowed_algs=frozenset({"RS256", "HS256"}))
    with pytest.raises(ConfigError):
        make_config(idp, allowed_algs=frozenset({"none"}))


def test_alg_outside_allowlist_rejected(idp, validator):
    assert _reason(validator.validate_id_token, idp.mint(header={"alg": "RS512"}), nonce="n-1") == \
        oidc.ALG_NOT_ALLOWED


def test_signature_by_unknown_key_rejected(idp, validator):
    assert _reason(validator.validate_id_token, idp.mint(key=idp.other), nonce="n-1") == oidc.BAD_SIGNATURE


def test_tampered_payload_rejected(idp, validator):
    h, p, s = idp.mint().split(".")
    evil = b64url_encode(json.dumps({**json.loads(oidc.b64url_decode(p)), "sub": "sub-mallory"}).encode())
    assert _reason(validator.validate_id_token, f"{h}.{evil}.{s}", nonce="n-1") == oidc.BAD_SIGNATURE


@pytest.mark.parametrize("hdr", [{"kid": "nope"}, {"kid": None}, {"kid": ""}])
def test_unknown_or_missing_kid_rejected(idp, validator, hdr):
    assert _reason(validator.validate_id_token, idp.mint(header=hdr), nonce="n-1") == oidc.UNKNOWN_KEY


@pytest.mark.parametrize("param", ["jwk", "jku", "x5u", "x5c", "crit"])
def test_embedded_key_headers_rejected(idp, validator, param):
    tok = idp.mint(header={param: {"kty": "RSA"} if param == "jwk" else "https://evil.example/k"})
    assert _reason(validator.validate_id_token, tok, nonce="n-1") == oidc.MALFORMED_TOKEN


def test_key_bound_to_other_alg_or_use_rejected(idp):
    for extra in ({"alg": "RS512"}, {"use": "enc"}, {"key_ops": ["encrypt"]}):
        jwks = {"keys": [idp.key.jwk(idp.kid, **extra)]}
        v = TokenValidator(make_config(idp, jwks=jwks), TestOnlyRs256Verifier())
        assert _reason(v.validate_id_token, idp.mint(), nonce="n-1") == oidc.KEY_MISMATCH


def test_private_or_symmetric_key_material_in_jwks_rejected(idp):
    jwks = {"keys": [{**idp.key.jwk(idp.kid), "d": "AQAB"}]}
    v = TokenValidator(make_config(idp, jwks=jwks), TestOnlyRs256Verifier())
    assert _reason(v.validate_id_token, idp.mint(), nonce="n-1") == oidc.KEY_MISMATCH


def test_short_rsa_key_rejected(idp):
    small = RsaKey(1024)
    jwks = {"keys": [small.jwk("small")]}
    v = TokenValidator(make_config(idp, jwks=jwks), TestOnlyRs256Verifier())
    assert _reason(v.validate_id_token, idp.mint(header={"kid": "small"}, key=small), nonce="n-1") == \
        oidc.KEY_MISMATCH


@pytest.mark.parametrize("tok", ["", "a.b", "a.b.c.d.e", "!!.e30.x", "e30.e30.", "W10.e30.AA"])
def test_malformed_tokens_rejected(validator, tok):
    assert _reason(validator.validate_id_token, tok, nonce="n-1") in (oidc.MALFORMED_TOKEN, oidc.ALG_NOT_ALLOWED)


def test_oversized_token_rejected(validator):
    assert _reason(validator.validate_id_token, "a" * (oidc.MAX_TOKEN_BYTES + 1), nonce="n") == oidc.MALFORMED_TOKEN


def test_duplicate_json_members_rejected(idp, validator):
    h = b64url_encode(b'{"alg":"RS256","alg":"none","kid":"k1"}')
    assert _reason(validator.validate_id_token, f"{h}.e30.AA", nonce="n") == oidc.MALFORMED_TOKEN


# ---- claims ---------------------------------------------------------------------------------------------
def test_wrong_issuer_rejected(idp, validator):
    assert _reason(validator.validate_id_token, idp.mint({"iss": ISSUER + "/"}), nonce="n-1") == oidc.BAD_ISSUER


@pytest.mark.parametrize("aud", ["someone-else", [], ["someone-else"], None, 5])
def test_wrong_or_missing_audience_rejected(idp, validator, aud):
    assert _reason(validator.validate_id_token, idp.mint({"aud": aud}), nonce="n-1") == oidc.BAD_AUDIENCE


def test_multi_audience_requires_azp(idp, validator):
    tok = idp.mint({"aud": [CLIENT_ID, "other"]})
    assert _reason(validator.validate_id_token, tok, nonce="n-1") == oidc.BAD_AUDIENCE
    ok = idp.mint({"aud": [CLIENT_ID, "other"], "azp": CLIENT_ID})
    assert validator.validate_id_token(ok, nonce="n-1")["azp"] == CLIENT_ID


def test_id_token_is_not_an_access_token(idp, validator):
    assert _reason(validator.validate_access_token, idp.mint()) == oidc.BAD_AUDIENCE


def test_access_tokens_refused_without_api_audience(idp):
    v = TokenValidator(make_config(idp, api_audience=None), TestOnlyRs256Verifier())
    assert _reason(v.validate_access_token, idp.mint({"aud": API_AUD})) == oidc.IDP_DECISION_PENDING


def test_expiry_with_bounded_leeway(idp, validator):
    now = time.time()
    assert _reason(validator.validate_id_token, idp.mint({"exp": int(now) - 61}), nonce="n-1") == oidc.EXPIRED
    assert validator.validate_id_token(idp.mint({"exp": int(now) - 30}), nonce="n-1")


def test_nbf_and_future_iat_rejected(idp, validator):
    now = int(time.time())
    assert _reason(validator.validate_id_token, idp.mint({"nbf": now + 600}), nonce="n-1") == oidc.NOT_YET_VALID
    assert _reason(validator.validate_id_token, idp.mint({"iat": now + 600, "exp": now + 900}), nonce="n-1") == \
        oidc.NOT_YET_VALID


def test_too_old_token_rejected(idp, validator):
    now = int(time.time())
    tok = idp.mint({"iat": now - 7200, "exp": now + 60})
    assert _reason(validator.validate_id_token, tok, nonce="n-1") == oidc.TOKEN_TOO_OLD


@pytest.mark.parametrize("claim", ["exp", "iat", "sub"])
def test_required_claims(idp, validator, claim):
    assert _reason(validator.validate_id_token, idp.mint(drop=(claim,)), nonce="n-1") == oidc.MISSING_CLAIM


def test_bool_exp_rejected(idp, validator):
    assert _reason(validator.validate_id_token, idp.mint({"exp": True}), nonce="n-1") == oidc.MISSING_CLAIM


@pytest.mark.parametrize("nonce", ["n-2", "", None])
def test_nonce_mismatch_or_missing_rejected(idp, validator, nonce):
    tok = idp.mint({"nonce": nonce}) if nonce is not None else idp.mint(drop=("nonce",))
    assert _reason(validator.validate_id_token, tok, nonce="n-1") == oidc.BAD_NONCE


def test_leeway_is_bounded(idp):
    with pytest.raises(ConfigError):
        make_config(idp, leeway_s=oidc.MAX_LEEWAY_S + 1)


# ---- fail closed without crypto --------------------------------------------------------------------------
def test_shipped_verifier_refuses_every_token(idp):
    v = TokenValidator(make_config(idp), UnavailableSignatureVerifier())
    assert _reason(v.validate_id_token, idp.mint(), nonce="n-1") == oidc.CRYPTO_DEPENDENCY_PENDING


# ---- configuration ---------------------------------------------------------------------------------------
def _src(env: str, values: dict[str, str]) -> ConfigSources:
    return ConfigSources(env=env, layers=(Layer("test", values),))


def _full_env(idp: FakeIdp) -> dict[str, str]:
    return {"BN_OIDC_ISSUER": ISSUER, "BN_OIDC_CLIENT_ID": CLIENT_ID,
            "BN_OIDC_AUTHORIZATION_ENDPOINT": f"{ISSUER}/authorize", "BN_OIDC_TOKEN_ENDPOINT": f"{ISSUER}/token",
            "BN_OIDC_REDIRECT_ALLOWLIST": json.dumps(["https://app.example.test/auth/callback"]),
            "BN_OIDC_ROLE_CLAIM": "groups", "BN_OIDC_ROLE_MAP": json.dumps({"bn-publishers": ["publisher"]}),
            "BN_OIDC_CLIENT_ROLE_MAP": json.dumps({"bn-clients": ["client_viewer"]}),
            "BN_OIDC_JWKS": json.dumps(idp.jwks)}


def test_config_unset_is_none_in_dev_and_test():
    assert oidc.load_oidc_config(_src("development", {})) is None
    assert oidc.load_oidc_config(_src("test", {})) is None


def test_config_loads_from_sources(idp):
    cfg = oidc.load_oidc_config(_src("staging", _full_env(idp)))
    assert cfg.issuer == ISSUER and cfg.allowed_algs == frozenset({"RS256"}) and cfg.api_audience is None


def test_partial_config_refused(idp):
    env = _full_env(idp)
    del env["BN_OIDC_JWKS"]
    with pytest.raises(ConfigError, match="BN_OIDC_JWKS"):
        oidc.load_oidc_config(_src("staging", env))


def test_deployed_config_requires_https(idp):
    env = {**_full_env(idp), "BN_OIDC_ISSUER": "http://127.0.0.1:9999"}
    with pytest.raises(ConfigError, match="https"):
        oidc.load_oidc_config(_src("production", env))
    env = {**_full_env(idp), "BN_OIDC_REDIRECT_ALLOWLIST": json.dumps(["http://app.example.test/cb"])}
    with pytest.raises(ConfigError):
        oidc.load_oidc_config(_src("staging", env))


def test_role_map_cannot_give_clients_internal_roles(idp):
    env = {**_full_env(idp), "BN_OIDC_CLIENT_ROLE_MAP": json.dumps({"bn-clients": ["publisher"]})}
    with pytest.raises(ConfigError, match="client"):
        oidc.load_oidc_config(_src("staging", env))
    env = {**_full_env(idp), "BN_OIDC_ROLE_MAP": json.dumps({"x": ["superuser"]})}
    with pytest.raises(ConfigError):
        oidc.load_oidc_config(_src("staging", env))
