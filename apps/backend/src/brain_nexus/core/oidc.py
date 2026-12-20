"""OIDC / OAuth 2.0 authentication foundation (batch 6, lane E; sandbox, pre-T00). Provider-agnostic.

No identity provider has been chosen (owner decision pending). Issuer, client id (audience), endpoints, JWKS and
role mapping all come from configuration; with no issuer configured, staging/production refuse to build an
authenticator (``IDP_DECISION_PENDING``) and development/test keep the static dev tokens (``core.authz``).

What this module decides, deterministically (never an LLM, never the browser):

* Login (authorization code + PKCE S256): server-side, single-use, time-bounded login transactions holding
  ``state``, ``nonce`` and the PKCE verifier; the redirect URI must exactly equal an allowlisted value.
* Token validation: compact JWS only; ``alg`` from a configured allowlist of asymmetric algorithms (``none`` and
  every ``HS*`` are rejected unconditionally, so a public key can never be used as an HMAC secret); key chosen by
  ``kid`` from the configured JWKS with key type / curve / ``use`` / ``alg`` consistency; embedded keys (``jwk``,
  ``jku``, ``x5u``, ``x5c``) and ``crit`` are refused; ``iss`` exact; ``aud`` must contain the configured audience
  (``azp`` required to equal it when several audiences are present); ``exp`` and ``iat`` required, ``nbf``
  honoured; leeway bounded (<= 120 s); token age bounded; ID-token ``nonce`` compared in constant time.
* Identity -> principal: claims are mapped to internal roles through configuration only, then intersected with a
  **server-side tenant membership**. Claims alone never grant a tenant, a brand or a role. Client memberships can
  only ever hold client roles; a principal holding any client role loses every internal role (most restrictive
  wins, matching ``skills_cockpit.audience_for``). Email / email domain is never used for authorization.

Signature verification needs an asymmetric-crypto primitive. The backend environment has none installed
(no ``cryptography``/``PyJWT``/``authlib``) and this lane may not add dependencies, so the shipped verifier
(``UnavailableSignatureVerifier``) refuses every token with ``CRYPTO_DEPENDENCY_PENDING``: fail closed. Tests inject
a test-only verifier backed by an in-test key pair; a verifier flagged ``test_only`` is refused outside
development/test. The wanted dependency is recorded in ``docs/sandbox/B6_E_auth.md``.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import threading
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol
from urllib.parse import urlencode, urlsplit

from brain_nexus.config.environment import DEPLOYED, ConfigError, ConfigSources, canonical_env
from brain_nexus.core.authz import CLIENT_ROLES, AuthError, Principal
from brain_nexus.core.contracts import ErrorCode, Scope

# ---- reasons (stable strings; returned to callers, never with token contents) --------------------------
IDP_DECISION_PENDING = "IDP_DECISION_PENDING"
CRYPTO_DEPENDENCY_PENDING = "CRYPTO_DEPENDENCY_PENDING"
TOKEN_EXCHANGE_PENDING = "TOKEN_EXCHANGE_PENDING"
MALFORMED_TOKEN = "MALFORMED_TOKEN"
ALG_NOT_ALLOWED = "ALG_NOT_ALLOWED"
UNKNOWN_KEY = "UNKNOWN_KEY"
KEY_MISMATCH = "KEY_MISMATCH"
BAD_SIGNATURE = "BAD_SIGNATURE"
BAD_ISSUER = "BAD_ISSUER"
BAD_AUDIENCE = "BAD_AUDIENCE"
EXPIRED = "EXPIRED"
NOT_YET_VALID = "NOT_YET_VALID"
TOKEN_TOO_OLD = "TOKEN_TOO_OLD"
BAD_NONCE = "BAD_NONCE"
MISSING_CLAIM = "MISSING_CLAIM"
BAD_STATE = "BAD_STATE"
REDIRECT_NOT_ALLOWED = "REDIRECT_NOT_ALLOWED"
NO_MEMBERSHIP = "NO_MEMBERSHIP"
NO_ROLES = "NO_ROLES"
TEST_VERIFIER_FORBIDDEN = "TEST_VERIFIER_FORBIDDEN"

# Asymmetric JWS algorithms this module understands. The deployment allowlist is a subset (config).
ASYMMETRIC_ALGS = frozenset({"RS256", "RS384", "RS512", "PS256", "PS384", "PS512", "ES256", "ES384", "ES512"})
ALWAYS_REJECTED_ALGS = frozenset({"none", "HS256", "HS384", "HS512"})
EC_CURVE_FOR_ALG = {"ES256": "P-256", "ES384": "P-384", "ES512": "P-521"}
FORBIDDEN_HEADER_PARAMS = frozenset({"jwk", "jku", "x5u", "x5c", "crit"})
MAX_LEEWAY_S = 120
MAX_TOKEN_BYTES = 16 * 1024
MIN_RSA_BITS = 2048
LOGIN_TTL_S = 600  # a login transaction lives at most 10 minutes and is single-use

# Internal vs client roles (names already used by the sandbox routers / cockpit).
INTERNAL_ROLES = frozenset({"founder", "publisher", "brand_editor", "sandbox_approver", "sandbox_reviewer",
                            "viewer", "agent"})


class OidcError(AuthError):
    """Authentication refused. ``reason`` is one of the constants above; the message never echoes a token."""

    def __init__(self, reason: str, message: str, code: ErrorCode = ErrorCode.UNAUTHENTICATED):
        super().__init__(code, message)
        self.reason = reason


# ---- base64url / JSON helpers ----------------------------------------------------------------------------
_B64URL = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_")


def b64url_decode(segment: str) -> bytes:
    """Strict base64url without padding (RFC 7515 §2)."""
    if not segment or any(c not in _B64URL for c in segment) or len(segment) % 4 == 1:
        raise OidcError(MALFORMED_TOKEN, "malformed base64url segment")
    return base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4))


def b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _json_object(raw: bytes) -> dict[str, Any]:
    def _no_dupes(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for k, v in pairs:
            if k in out:
                raise OidcError(MALFORMED_TOKEN, "duplicate JSON member")
            out[k] = v
        return out

    try:
        obj = json.loads(raw.decode("utf-8"), object_pairs_hook=_no_dupes)
    except OidcError:
        raise
    except (UnicodeDecodeError, ValueError):
        raise OidcError(MALFORMED_TOKEN, "segment is not JSON") from None
    if not isinstance(obj, dict):
        raise OidcError(MALFORMED_TOKEN, "segment is not a JSON object")
    return obj


# ---- signature verification (pluggable; fail closed by default) ----------------------------------------
class SignatureVerifier(Protocol):
    test_only: bool

    def supported_algs(self) -> frozenset[str]: ...

    def verify(self, alg: str, jwk: Mapping[str, Any], signing_input: bytes, signature: bytes) -> bool: ...


class UnavailableSignatureVerifier:
    """The shipped verifier: no crypto library is installed, so nothing can be verified. Refuses everything."""

    test_only = False

    def supported_algs(self) -> frozenset[str]:
        return frozenset()

    def verify(self, alg: str, jwk: Mapping[str, Any], signing_input: bytes, signature: bytes) -> bool:
        raise OidcError(CRYPTO_DEPENDENCY_PENDING,
                        "JWS signature verification is unavailable: the crypto dependency is not approved yet")


# ---- configuration -----------------------------------------------------------------------------------------
def _https_url(value: str, key: str, *, allow_http_loopback: bool) -> str:
    u = urlsplit(value)
    if u.scheme == "https" and u.hostname:
        pass
    elif allow_http_loopback and u.scheme == "http" and u.hostname in {"127.0.0.1", "localhost", "::1"}:
        pass
    else:
        raise ConfigError(f"{key} must be an https URL")
    if u.fragment or u.username or u.password:
        raise ConfigError(f"{key} must not carry a fragment or credentials")
    return value


@dataclass(frozen=True)
class RoleMapping:
    """IdP claim value -> internal role names. ``client`` mappings may only target client roles."""

    claim: str  # e.g. "groups" or "roles" (owner decision; no default)
    internal: Mapping[str, frozenset[str]]
    client: Mapping[str, frozenset[str]]

    def __post_init__(self) -> None:
        for value, roles in self.internal.items():
            bad = set(roles) - INTERNAL_ROLES
            if bad:
                raise ConfigError(f"internal role mapping for {value!r} names unknown/non-internal roles")
        for value, roles in self.client.items():
            if set(roles) - CLIENT_ROLES:
                raise ConfigError(f"client role mapping for {value!r} may only target client roles")
        if set(self.internal) & set(self.client):
            raise ConfigError("a claim value cannot be mapped both as internal and as client")

    def roles_for(self, claims: Mapping[str, Any]) -> frozenset[str]:
        raw = claims.get(self.claim)
        values = [raw] if isinstance(raw, str) else raw if isinstance(raw, list) else []
        internal: set[str] = set()
        client: set[str] = set()
        for v in values:
            if not isinstance(v, str):
                continue
            internal |= self.internal.get(v, frozenset())
            client |= self.client.get(v, frozenset())
        return restrict_client_roles(frozenset(internal | client))


def restrict_client_roles(roles: frozenset[str]) -> frozenset[str]:
    """A client never gets internal powers: any client role strips every internal role."""
    if roles & CLIENT_ROLES:
        return roles & CLIENT_ROLES
    return roles


@dataclass(frozen=True)
class OidcConfig:
    issuer: str
    client_id: str  # ID-token audience
    authorization_endpoint: str
    token_endpoint: str
    redirect_allowlist: frozenset[str]
    role_mapping: RoleMapping
    jwks: Mapping[str, Any] = field(repr=False)
    allowed_algs: frozenset[str] = frozenset({"RS256"})
    api_audience: str | None = None  # access-token audience (resource server); None => access tokens refused
    end_session_endpoint: str | None = None
    post_logout_redirect_allowlist: frozenset[str] = frozenset()
    scopes: tuple[str, ...] = ("openid",)
    leeway_s: int = 60
    max_token_age_s: int = 3600
    client_secret_ref: str | None = None  # vault reference name only; never a value

    def __post_init__(self) -> None:
        if not self.issuer or not self.client_id:
            raise ConfigError(f"{IDP_DECISION_PENDING}: OIDC issuer and client id must be configured")
        bad = set(self.allowed_algs) - ASYMMETRIC_ALGS
        if bad or not self.allowed_algs:
            raise ConfigError("BN_OIDC_ALLOWED_ALGS may only list asymmetric JWS algorithms")
        if not 0 <= self.leeway_s <= MAX_LEEWAY_S:
            raise ConfigError(f"BN_OIDC_LEEWAY_S must be between 0 and {MAX_LEEWAY_S}")
        if not 60 <= self.max_token_age_s <= 86400:
            raise ConfigError("BN_OIDC_MAX_TOKEN_AGE_S must be between 60 and 86400")
        if "openid" not in self.scopes:
            raise ConfigError("BN_OIDC_SCOPES must include openid")
        if not self.redirect_allowlist:
            raise ConfigError("BN_OIDC_REDIRECT_ALLOWLIST must list at least one exact redirect URI")
        keys = self.jwks.get("keys") if isinstance(self.jwks, Mapping) else None
        if not isinstance(keys, list) or not keys:
            raise ConfigError("BN_OIDC_JWKS must be a JWKS object with at least one key")


ENV_KEYS = ("BN_OIDC_ISSUER", "BN_OIDC_CLIENT_ID", "BN_OIDC_AUTHORIZATION_ENDPOINT", "BN_OIDC_TOKEN_ENDPOINT",
            "BN_OIDC_REDIRECT_ALLOWLIST", "BN_OIDC_ROLE_CLAIM", "BN_OIDC_ROLE_MAP", "BN_OIDC_CLIENT_ROLE_MAP",
            "BN_OIDC_JWKS", "BN_OIDC_ALLOWED_ALGS", "BN_OIDC_API_AUDIENCE", "BN_OIDC_END_SESSION_ENDPOINT",
            "BN_OIDC_POST_LOGOUT_REDIRECT_ALLOWLIST", "BN_OIDC_SCOPES", "BN_OIDC_LEEWAY_S",
            "BN_OIDC_MAX_TOKEN_AGE_S", "BN_OIDC_CLIENT_SECRET_REF")


def _json_setting(src: ConfigSources, key: str, default: Any) -> Any:
    raw = src.get(key)
    if raw is None or raw == "":
        return default
    try:
        return json.loads(raw)
    except ValueError:
        raise ConfigError(f"{key} must be JSON") from None


def _role_table(obj: Any, key: str) -> dict[str, frozenset[str]]:
    if not isinstance(obj, dict) or not all(isinstance(k, str) and isinstance(v, list) and
                                            all(isinstance(r, str) for r in v) for k, v in obj.items()):
        raise ConfigError(f"{key} must be a JSON object of claim value -> list of role names")
    return {k: frozenset(v) for k, v in obj.items()}


def load_oidc_config(src: ConfigSources) -> OidcConfig | None:
    """Build the OIDC config from the resolved sources. ``None`` when no issuer is configured (IdP pending)."""
    if not src.get("BN_OIDC_ISSUER"):
        return None
    loopback_ok = not src.deployed
    missing = [k for k in ("BN_OIDC_CLIENT_ID", "BN_OIDC_AUTHORIZATION_ENDPOINT", "BN_OIDC_TOKEN_ENDPOINT",
                           "BN_OIDC_REDIRECT_ALLOWLIST", "BN_OIDC_ROLE_CLAIM", "BN_OIDC_JWKS")
               if not src.get(k)]
    if missing:
        raise ConfigError(f"OIDC is partially configured; missing: {', '.join(missing)}")
    redirects = _json_setting(src, "BN_OIDC_REDIRECT_ALLOWLIST", [])
    post_logout = _json_setting(src, "BN_OIDC_POST_LOGOUT_REDIRECT_ALLOWLIST", [])
    algs = _json_setting(src, "BN_OIDC_ALLOWED_ALGS", ["RS256"])
    scopes = _json_setting(src, "BN_OIDC_SCOPES", ["openid"])
    for key, val in (("BN_OIDC_REDIRECT_ALLOWLIST", redirects), ("BN_OIDC_POST_LOGOUT_REDIRECT_ALLOWLIST",
                     post_logout), ("BN_OIDC_ALLOWED_ALGS", algs), ("BN_OIDC_SCOPES", scopes)):
        if not isinstance(val, list) or not all(isinstance(x, str) for x in val):
            raise ConfigError(f"{key} must be a JSON list of strings")
    for u in [*redirects, *post_logout]:
        _https_url(u, "redirect allowlist entry", allow_http_loopback=loopback_ok)
    end_session = src.get("BN_OIDC_END_SESSION_ENDPOINT") or None
    jwks = _json_setting(src, "BN_OIDC_JWKS", None)
    try:
        leeway = int(src.get("BN_OIDC_LEEWAY_S", "60"))
        max_age = int(src.get("BN_OIDC_MAX_TOKEN_AGE_S", "3600"))
    except ValueError:
        raise ConfigError("BN_OIDC_LEEWAY_S / BN_OIDC_MAX_TOKEN_AGE_S must be integers") from None
    return OidcConfig(
        issuer=_https_url(src.get("BN_OIDC_ISSUER"), "BN_OIDC_ISSUER", allow_http_loopback=loopback_ok),
        client_id=src.get("BN_OIDC_CLIENT_ID"),
        authorization_endpoint=_https_url(src.get("BN_OIDC_AUTHORIZATION_ENDPOINT"),
                                          "BN_OIDC_AUTHORIZATION_ENDPOINT", allow_http_loopback=loopback_ok),
        token_endpoint=_https_url(src.get("BN_OIDC_TOKEN_ENDPOINT"), "BN_OIDC_TOKEN_ENDPOINT",
                                  allow_http_loopback=loopback_ok),
        redirect_allowlist=frozenset(redirects),
        role_mapping=RoleMapping(
            claim=src.get("BN_OIDC_ROLE_CLAIM"),
            internal=_role_table(_json_setting(src, "BN_OIDC_ROLE_MAP", {}), "BN_OIDC_ROLE_MAP"),
            client=_role_table(_json_setting(src, "BN_OIDC_CLIENT_ROLE_MAP", {}), "BN_OIDC_CLIENT_ROLE_MAP"),
        ),
        jwks=jwks if isinstance(jwks, dict) else {},
        allowed_algs=frozenset(algs),
        api_audience=src.get("BN_OIDC_API_AUDIENCE") or None,
        end_session_endpoint=(_https_url(end_session, "BN_OIDC_END_SESSION_ENDPOINT",
                                         allow_http_loopback=loopback_ok) if end_session else None),
        post_logout_redirect_allowlist=frozenset(post_logout),
        scopes=tuple(scopes),
        leeway_s=leeway,
        max_token_age_s=max_age,
        client_secret_ref=src.get("BN_OIDC_CLIENT_SECRET_REF") or None,
    )


# ---- token validation ------------------------------------------------------------------------------------
def _rsa_bits(jwk: Mapping[str, Any]) -> int:
    n = b64url_decode(str(jwk.get("n", "")))
    return int.from_bytes(n, "big").bit_length()


class TokenValidator:
    def __init__(self, config: OidcConfig, verifier: SignatureVerifier, *, clock: Callable[[], float] = time.time):
        self.config = config
        self.verifier = verifier
        self.clock = clock

    def _select_key(self, header: Mapping[str, Any]) -> Mapping[str, Any]:
        alg = header.get("alg")
        kid = header.get("kid")
        if not isinstance(kid, str) or not kid:
            raise OidcError(UNKNOWN_KEY, "token header must name a key id")
        matches = [k for k in self.config.jwks.get("keys", []) if isinstance(k, dict) and k.get("kid") == kid]
        if len(matches) != 1:
            raise OidcError(UNKNOWN_KEY, "no unique configured key for the token's key id")
        jwk = matches[0]
        if "d" in jwk or "p" in jwk or "k" in jwk:
            raise OidcError(KEY_MISMATCH, "configured key material must be public asymmetric keys only")
        if jwk.get("use") not in (None, "sig"):
            raise OidcError(KEY_MISMATCH, "key is not a signing key")
        if jwk.get("alg") not in (None, alg):
            raise OidcError(KEY_MISMATCH, "key is bound to a different algorithm")
        ops = jwk.get("key_ops")
        if ops is not None and "verify" not in ops:
            raise OidcError(KEY_MISMATCH, "key may not be used to verify")
        family = alg[:2]
        if family in ("RS", "PS"):
            if jwk.get("kty") != "RSA" or _rsa_bits(jwk) < MIN_RSA_BITS:
                raise OidcError(KEY_MISMATCH, "algorithm requires an RSA key of at least 2048 bits")
        elif family == "ES":
            if jwk.get("kty") != "EC" or jwk.get("crv") != EC_CURVE_FOR_ALG[alg]:
                raise OidcError(KEY_MISMATCH, "algorithm requires an EC key on the matching curve")
        else:  # pragma: no cover - alg already allowlisted
            raise OidcError(ALG_NOT_ALLOWED, "algorithm not allowed")
        return jwk

    def _verify_jws(self, token: str) -> dict[str, Any]:
        if not isinstance(token, str) or len(token) > MAX_TOKEN_BYTES:
            raise OidcError(MALFORMED_TOKEN, "token missing or too large")
        parts = token.split(".")
        if len(parts) != 3:  # 5 parts = JWE: not accepted
            raise OidcError(MALFORMED_TOKEN, "token must be a compact JWS")
        header = _json_object(b64url_decode(parts[0]))
        alg = header.get("alg")
        if not isinstance(alg, str) or alg in ALWAYS_REJECTED_ALGS or alg not in self.config.allowed_algs \
                or alg not in ASYMMETRIC_ALGS:
            raise OidcError(ALG_NOT_ALLOWED, "token algorithm is not allowed")
        if FORBIDDEN_HEADER_PARAMS & set(header):
            raise OidcError(MALFORMED_TOKEN, "embedded keys, key URLs and critical extensions are refused")
        if header.get("typ") not in (None, "JWT", "at+jwt", "application/at+jwt"):
            raise OidcError(MALFORMED_TOKEN, "unexpected token type")
        jwk = self._select_key(header)
        supported = self.verifier.supported_algs()
        if alg not in supported:  # refuse before any claim is read
            if not supported:
                raise OidcError(CRYPTO_DEPENDENCY_PENDING, "JWS signature verification is unavailable: the "
                                "crypto dependency is not approved yet")
            raise OidcError(ALG_NOT_ALLOWED, "the installed verifier does not support this algorithm")
        signature = b64url_decode(parts[2])
        if not self.verifier.verify(alg, jwk, f"{parts[0]}.{parts[1]}".encode("ascii"), signature):
            raise OidcError(BAD_SIGNATURE, "token signature is invalid")
        return _json_object(b64url_decode(parts[1]))

    def _check_time(self, claims: Mapping[str, Any]) -> None:
        now = self.clock()
        leeway = self.config.leeway_s
        for c in ("exp", "iat"):
            if not isinstance(claims.get(c), (int, float)) or isinstance(claims.get(c), bool):
                raise OidcError(MISSING_CLAIM, f"token must carry a numeric {c}")
        if now >= claims["exp"] + leeway:
            raise OidcError(EXPIRED, "token has expired")
        nbf = claims.get("nbf")
        if nbf is not None:
            if not isinstance(nbf, (int, float)) or isinstance(nbf, bool):
                raise OidcError(MALFORMED_TOKEN, "nbf must be numeric")
            if now + leeway < nbf:
                raise OidcError(NOT_YET_VALID, "token is not valid yet")
        if claims["iat"] > now + leeway:
            raise OidcError(NOT_YET_VALID, "token issued in the future")
        if now - claims["iat"] > self.config.max_token_age_s + leeway:
            raise OidcError(TOKEN_TOO_OLD, "token is older than the configured maximum age")

    def _check_common(self, claims: Mapping[str, Any], audience: str, *, id_token: bool) -> None:
        if claims.get("iss") != self.config.issuer:
            raise OidcError(BAD_ISSUER, "token issuer is not the configured issuer")
        aud = claims.get("aud")
        auds = [aud] if isinstance(aud, str) else aud if isinstance(aud, list) else None
        if not auds or not all(isinstance(a, str) for a in auds) or audience not in auds:
            raise OidcError(BAD_AUDIENCE, "token audience does not include this service")
        if len(auds) > 1 and claims.get("azp") != audience:
            raise OidcError(BAD_AUDIENCE, "multi-audience token must name this service as authorized party")
        if id_token and "azp" in claims and claims["azp"] != audience:
            raise OidcError(BAD_AUDIENCE, "token authorized party is not this service")
        sub = claims.get("sub")
        if not isinstance(sub, str) or not sub or len(sub) > 255:
            raise OidcError(MISSING_CLAIM, "token must carry a subject")
        self._check_time(claims)

    def validate_id_token(self, token: str, *, nonce: str) -> dict[str, Any]:
        claims = self._verify_jws(token)
        self._check_common(claims, self.config.client_id, id_token=True)
        got = claims.get("nonce")
        if not isinstance(got, str) or not nonce or not hmac.compare_digest(got.encode(), nonce.encode()):
            raise OidcError(BAD_NONCE, "ID token nonce does not match the login transaction")
        return claims

    def validate_access_token(self, token: str) -> dict[str, Any]:
        if not self.config.api_audience:
            raise OidcError(IDP_DECISION_PENDING, "no API audience configured: access tokens are refused")
        claims = self._verify_jws(token)
        self._check_common(claims, self.config.api_audience, id_token=False)
        return claims


# ---- tenant membership (server-side authority) ------------------------------------------------------------
@dataclass(frozen=True)
class Membership:
    """A server-side grant: this IdP subject may act as ``actor_id`` in exactly this scope with at most these roles.

    ``kind`` "client" memberships may only carry client roles. Created by an internal administrator (out of
    scope here); never derived from token claims.
    """

    issuer: str
    subject: str
    actor_id: str
    tenant_id: str
    brand_id: str | None
    property_id: str | None
    roles: frozenset[str]
    kind: str = "internal"  # "internal" | "client"
    human: bool = True
    active: bool = True

    def __post_init__(self) -> None:
        if self.kind not in ("internal", "client"):
            raise ValueError("membership kind must be internal or client")
        if self.kind == "client" and set(self.roles) - CLIENT_ROLES:
            raise ValueError("a client membership can only hold client roles")
        if self.kind == "internal" and set(self.roles) - INTERNAL_ROLES:
            raise ValueError("an internal membership can only hold internal roles")
        if not (self.issuer and self.subject and self.actor_id and self.tenant_id):
            raise ValueError("membership needs issuer, subject, actor_id and tenant_id")


class MembershipStore(Protocol):
    def memberships_for(self, issuer: str, subject: str) -> list[Membership]: ...


class InMemoryMembershipStore:
    """Process-local membership table (tests / sandbox). The DB-backed store is a reported schema need."""

    def __init__(self, memberships: Iterable[Membership] = ()):
        self._rows = list(memberships)
        self._lock = threading.Lock()

    def add(self, m: Membership) -> None:
        with self._lock:
            self._rows.append(m)

    def memberships_for(self, issuer: str, subject: str) -> list[Membership]:
        with self._lock:
            return [m for m in self._rows if m.active and m.issuer == issuer and m.subject == subject]


def principal_from_claims(claims: Mapping[str, Any], *, issuer: str, mapping: RoleMapping,
                          memberships: MembershipStore, requested: Scope) -> Principal:
    """Claims -> principal. Requires exactly one active server-side membership for the requested scope."""
    sub = claims.get("sub")
    if not isinstance(sub, str) or not sub:
        raise OidcError(MISSING_CLAIM, "token must carry a subject")
    rows = [m for m in memberships.memberships_for(issuer, sub)
            if (m.tenant_id, m.brand_id, m.property_id) == (requested.tenant_id, requested.brand_id,
                                                              requested.property_id)]
    if len(rows) != 1:
        raise OidcError(NO_MEMBERSHIP, "no server-side membership for the requested scope", ErrorCode.FORBIDDEN)
    m = rows[0]
    roles = mapping.roles_for(claims) & m.roles  # the IdP asserts, the server permits: both are required
    if m.kind == "client":
        roles &= CLIENT_ROLES
    roles = restrict_client_roles(roles)
    if not roles:
        raise OidcError(NO_ROLES, "no permitted role for this membership", ErrorCode.FORBIDDEN)
    return Principal(actor_id=m.actor_id, roles=roles,
                     scope=Scope(tenant_id=m.tenant_id, brand_id=m.brand_id, property_id=m.property_id),
                     human=m.human)


# ---- authorization code + PKCE login ---------------------------------------------------------------------
@dataclass(frozen=True)
class LoginTransaction:
    state: str
    nonce: str = field(repr=False)
    code_verifier: str = field(repr=False)
    redirect_uri: str
    requested: Scope
    created_at: float


@dataclass(frozen=True)
class LoginStart:
    authorization_url: str
    state: str
    expires_at: float


@dataclass(frozen=True)
class TokenSet:
    id_token: str = field(repr=False)
    access_token: str | None = field(default=None, repr=False)


class TokenExchanger(Protocol):
    def exchange(self, *, token_endpoint: str, code: str, redirect_uri: str, code_verifier: str,
                 client_id: str) -> TokenSet: ...


class PendingTokenExchanger:
    """The shipped exchanger: no IdP is approved, so no HTTP call is ever made. Refuses."""

    def exchange(self, **_: Any) -> TokenSet:
        raise OidcError(TOKEN_EXCHANGE_PENDING, "token exchange is disabled until an identity provider is approved")


def pkce_challenge(verifier: str) -> str:
    return b64url_encode(hashlib.sha256(verifier.encode("ascii")).digest())


def validate_redirect(uri: str, allowlist: frozenset[str]) -> str:
    """Exact string match only (no prefix, no wildcard, no host-only match)."""
    if not isinstance(uri, str) or uri not in allowlist:
        raise OidcError(REDIRECT_NOT_ALLOWED, "redirect URI is not allowlisted", ErrorCode.VALIDATION_FAILED)
    return uri


class OidcAuthenticator:
    """Login orchestration + bearer-token authentication. All network I/O is injected (none by default)."""

    def __init__(self, config: OidcConfig, *, memberships: MembershipStore,
                 verifier: SignatureVerifier | None = None, exchanger: TokenExchanger | None = None,
                 env: str | None = None, clock: Callable[[], float] = time.time):
        import os

        self.env = canonical_env(env if env is not None else os.environ.get("BN_ENV"))
        self.verifier = verifier or UnavailableSignatureVerifier()
        if getattr(self.verifier, "test_only", True) and self.env in DEPLOYED:
            raise ConfigError(f"{TEST_VERIFIER_FORBIDDEN}: a test-only signature verifier is refused in {self.env}")
        self.config = config
        self.memberships = memberships
        self.exchanger = exchanger or PendingTokenExchanger()
        self.clock = clock
        self.tokens = TokenValidator(config, self.verifier, clock=clock)
        self._pending: dict[str, LoginTransaction] = {}
        self._lock = threading.Lock()

    # -- login ------------------------------------------------------------------------------------------
    def begin_login(self, redirect_uri: str, requested: Scope) -> LoginStart:
        validate_redirect(redirect_uri, self.config.redirect_allowlist)
        now = self.clock()
        tx = LoginTransaction(state=secrets.token_urlsafe(32), nonce=secrets.token_urlsafe(32),
                              code_verifier=secrets.token_urlsafe(64), redirect_uri=redirect_uri,
                              requested=requested, created_at=now)
        with self._lock:
            self._pending = {k: v for k, v in self._pending.items() if now - v.created_at < LOGIN_TTL_S}
            self._pending[tx.state] = tx
        query = urlencode({"response_type": "code", "client_id": self.config.client_id,
                           "redirect_uri": redirect_uri, "scope": " ".join(self.config.scopes),
                           "state": tx.state, "nonce": tx.nonce,
                           "code_challenge": pkce_challenge(tx.code_verifier), "code_challenge_method": "S256"})
        sep = "&" if urlsplit(self.config.authorization_endpoint).query else "?"
        return LoginStart(authorization_url=f"{self.config.authorization_endpoint}{sep}{query}", state=tx.state,
                          expires_at=now + LOGIN_TTL_S)

    def _take_transaction(self, state: str) -> LoginTransaction:
        with self._lock:
            match = None
            for k in list(self._pending):
                if isinstance(state, str) and hmac.compare_digest(k.encode(), state.encode()):
                    match = self._pending.pop(k)  # single use, even if what follows fails
        if match is None or self.clock() - match.created_at >= LOGIN_TTL_S:
            raise OidcError(BAD_STATE, "unknown, reused or expired login state")
        return match

    def complete_login(self, *, state: str, code: str, redirect_uri: str) -> tuple[Principal, dict[str, Any]]:
        tx = self._take_transaction(state)
        if redirect_uri != tx.redirect_uri:
            raise OidcError(REDIRECT_NOT_ALLOWED, "redirect URI differs from the login transaction",
                            ErrorCode.VALIDATION_FAILED)
        if not isinstance(code, str) or not code or len(code) > 2048:
            raise OidcError(MALFORMED_TOKEN, "authorization code missing")
        tokens = self.exchanger.exchange(token_endpoint=self.config.token_endpoint, code=code,
                                         redirect_uri=tx.redirect_uri, code_verifier=tx.code_verifier,
                                         client_id=self.config.client_id)
        claims = self.tokens.validate_id_token(tokens.id_token, nonce=tx.nonce)
        principal = principal_from_claims(claims, issuer=self.config.issuer, mapping=self.config.role_mapping,
                                          memberships=self.memberships, requested=tx.requested)
        return principal, claims

    # -- bearer access tokens (API clients) -------------------------------------------------------------
    def authenticate_access_token(self, authorization: str | None, requested: Scope) -> Principal:
        if not authorization:
            raise OidcError(MALFORMED_TOKEN, "missing bearer token")
        parts = authorization.split(" ")
        if len(parts) != 2 or parts[0] != "Bearer" or not parts[1]:
            raise OidcError(MALFORMED_TOKEN, "malformed authorization header")
        claims = self.tokens.validate_access_token(parts[1])
        return principal_from_claims(claims, issuer=self.config.issuer, mapping=self.config.role_mapping,
                                     memberships=self.memberships, requested=requested)

    # -- logout -----------------------------------------------------------------------------------------
    def logout_url(self, post_logout_redirect_uri: str | None = None) -> str | None:
        """RP-initiated logout URL, only when the IdP exposes one. No id_token_hint is stored or sent."""
        if not self.config.end_session_endpoint:
            return None
        params = {"client_id": self.config.client_id}
        if post_logout_redirect_uri is not None:
            validate_redirect(post_logout_redirect_uri, self.config.post_logout_redirect_allowlist)
            params["post_logout_redirect_uri"] = post_logout_redirect_uri
        sep = "&" if urlsplit(self.config.end_session_endpoint).query else "?"
        return f"{self.config.end_session_endpoint}{sep}{urlencode(params)}"


def build_authenticator(src: ConfigSources, *, memberships: MembershipStore,
                        verifier: SignatureVerifier | None = None,
                        exchanger: TokenExchanger | None = None) -> OidcAuthenticator | None:
    """Startup hook. Deployed environments without an IdP refuse to start authentication; dev/test get ``None``
    (they keep the dev-token authenticator, which itself refuses to exist outside development/test)."""
    cfg = load_oidc_config(src)
    if cfg is None:
        if src.deployed:
            raise ConfigError(f"{IDP_DECISION_PENDING}: {src.env} cannot start authentication: no identity "
                              "provider is configured (owner decision pending; dev tokens are forbidden here)")
        return None
    return OidcAuthenticator(cfg, memberships=memberships, verifier=verifier, exchanger=exchanger, env=src.env)


__all__ = [n for n in dir() if n.isupper() and not n.startswith("_")] + [
    "OidcError", "SignatureVerifier", "UnavailableSignatureVerifier", "RoleMapping", "restrict_client_roles",
    "OidcConfig", "load_oidc_config", "TokenValidator", "Membership", "MembershipStore", "InMemoryMembershipStore",
    "principal_from_claims", "LoginTransaction", "LoginStart", "TokenSet", "TokenExchanger",
    "PendingTokenExchanger", "pkce_challenge", "validate_redirect", "OidcAuthenticator", "build_authenticator",
    "b64url_decode", "b64url_encode"]
