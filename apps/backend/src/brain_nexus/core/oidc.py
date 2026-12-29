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

Signature verification (batch 7 lane B): ``CryptographySignatureVerifier`` (pinned ``cryptography``; RS*/PS*/ES*)
is the default verifier. ``UnavailableSignatureVerifier`` (refuses everything, ``CRYPTO_DEPENDENCY_PENDING``) is used
only if that import fails: fail closed. A verifier flagged ``test_only`` is refused outside development/test.

Network I/O (batch 7 lane B) is limited to the configured issuer's origin: discovery, JWKS (``jwks_uri``; cached,
refreshed on an unknown ``kid`` at most once per interval) and the token endpoint, all through ``httpx`` with
bounded timeouts, no redirects and size caps. Tests inject an ``httpx`` transport (MockTransport / loopback IdP).
Privileged roles (``MfaPolicy``) are stripped unless the ID token proves MFA via configured ``acr``/``amr`` values.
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
JWKS_UNAVAILABLE = "JWKS_UNAVAILABLE"  # batch 7 lane B
TOKEN_EXCHANGE_FAILED = "TOKEN_EXCHANGE_FAILED"
CLIENT_SECRET_UNAVAILABLE = "CLIENT_SECRET_UNAVAILABLE"
DISCOVERY_FAILED = "DISCOVERY_FAILED"
ORIGIN_NOT_ALLOWED = "ORIGIN_NOT_ALLOWED"
ACCOUNT_SUSPENDED = "ACCOUNT_SUSPENDED"  # batch 8 lane D: per-tenant account status
ACCOUNT_DISABLED = "ACCOUNT_DISABLED"
MAX_HTTP_BYTES = 64 * 1024
DEFAULT_PRIVILEGED_ROLES = frozenset({"sandbox_approver", "approver", "billing_approver", "account_owner",
                                      "tenant_admin",  # batch 8 lane D: tenant_admin needs MFA too
                                      "platform_admin",  # Mission 37: platform administration needs MFA
                                      "financial_reviewer",  # Mission 39 lane H: financial sign-off needs MFA
                                      "release_reviewer", "release_human"})  # Mission 44 (PROPOSED ADR-0075)
# A deployment may let these roles, and no other, sign in with the password alone
# (BN_OIDC_MFA_EXEMPT_ROLES; empty unless it is set). It weakens the account with the most rights: off by default.
MFA_EXEMPTABLE_ROLES = frozenset({"platform_admin"})
DEFAULT_MFA_AMR = frozenset({"mfa"})  # RFC 8176 "multiple-factor authentication"; configurable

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
                            "viewer", "agent",
                            "tenant_admin",  # batch 8 lane D: tenant identity administration (privileged)
                            "financial_reviewer",  # Mission 39 lane H: financial/regulated sign-off (privileged)
                            # Mission 41 lane I: platform administration through an OIDC session. MFA on every
                            # request (DEFAULT_PRIVILEGED_ROLES); a membership is bootstrapped server-side only
                            # (identity_admin.NEVER_ASSIGNABLE); core.clients.is_platform_admin still requires a
                            # human, tenant-wide membership in the operator tenant.
                            "platform_admin",
                            # Mission 44 (PROPOSED ADR-0075): the independent reviewer and the named person of a manual
                            # release. In no default list: assignable only where the deployment names them.
                            "release_reviewer", "release_human",
                            # Mission 47 (PROPOSED ADR-0086): settles orders of its own organization whose cost is unclear
                            # (privileged; given by a platform administrator alone, core.team.money_role)
                            "billing_approver"})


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
    # batch 7 lane B
    jwks_uri: str | None = None  # same origin as the issuer; used when no static JWKS is configured
    mfa: "MfaPolicy" = field(default_factory=lambda: MfaPolicy())
    http_timeout_s: float = 5.0
    jwks_cache_s: int = 300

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
        if self.jwks_uri and not keys:
            if not same_origin(self.jwks_uri, self.issuer):
                raise ConfigError("BN_OIDC_JWKS_URI must be on the issuer's origin")
        elif not isinstance(keys, list) or not keys:
            raise ConfigError("BN_OIDC_JWKS (or BN_OIDC_JWKS_URI) must be a JWKS object with at least one key")
        if not 0.5 <= self.http_timeout_s <= 30:
            raise ConfigError("BN_OIDC_HTTP_TIMEOUT_S must be between 0.5 and 30")
        if not 30 <= self.jwks_cache_s <= 86400:
            raise ConfigError("BN_OIDC_JWKS_CACHE_S must be between 30 and 86400")
        if not same_origin(self.token_endpoint, self.issuer):
            raise ConfigError("BN_OIDC_TOKEN_ENDPOINT must be on the issuer's origin")


ENV_KEYS = ("BN_OIDC_ISSUER", "BN_OIDC_CLIENT_ID", "BN_OIDC_AUTHORIZATION_ENDPOINT", "BN_OIDC_TOKEN_ENDPOINT",
            "BN_OIDC_REDIRECT_ALLOWLIST", "BN_OIDC_ROLE_CLAIM", "BN_OIDC_ROLE_MAP", "BN_OIDC_CLIENT_ROLE_MAP",
            "BN_OIDC_JWKS", "BN_OIDC_ALLOWED_ALGS", "BN_OIDC_API_AUDIENCE", "BN_OIDC_END_SESSION_ENDPOINT",
            "BN_OIDC_POST_LOGOUT_REDIRECT_ALLOWLIST", "BN_OIDC_SCOPES", "BN_OIDC_LEEWAY_S",
            "BN_OIDC_MAX_TOKEN_AGE_S", "BN_OIDC_CLIENT_SECRET_REF",
            # batch 7 lane B
            "BN_OIDC_JWKS_URI", "BN_OIDC_DISCOVERY", "BN_OIDC_HTTP_TIMEOUT_S", "BN_OIDC_JWKS_CACHE_S",
            "BN_OIDC_MFA_PRIVILEGED_ROLES", "BN_OIDC_MFA_ACR_VALUES", "BN_OIDC_MFA_AMR_VALUES", "BN_OIDC_MFA_EXEMPT_ROLES",
            "BN_AUTH_SESSION_IDLE_S", "BN_AUTH_SESSION_ABSOLUTE_S", "BN_AUTH_ALLOWED_ORIGINS")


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


def load_oidc_config(src: ConfigSources, *, discovered: Mapping[str, Any] | None = None) -> OidcConfig | None:
    """Build the OIDC config from the resolved sources. ``None`` when no issuer is configured (IdP pending).

    ``discovered`` (validated discovery metadata, see ``fetch_discovery``) only fills endpoints that are not
    configured explicitly; explicit configuration always wins."""
    if not src.get("BN_OIDC_ISSUER"):
        return None
    disc = dict(discovered or {})
    def _get(key: str, meta: str | None = None) -> str | None:
        return src.get(key) or (disc.get(meta) if meta else None)
    loopback_ok = not src.deployed
    missing = [k for k, meta in (("BN_OIDC_CLIENT_ID", None),
                                 ("BN_OIDC_AUTHORIZATION_ENDPOINT", "authorization_endpoint"),
                                 ("BN_OIDC_TOKEN_ENDPOINT", "token_endpoint"),
                                 ("BN_OIDC_REDIRECT_ALLOWLIST", None), ("BN_OIDC_ROLE_CLAIM", None))
               if not _get(k, meta)]
    if not src.get("BN_OIDC_JWKS") and not _get("BN_OIDC_JWKS_URI", "jwks_uri"):
        missing.append("BN_OIDC_JWKS")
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
    end_session = _get("BN_OIDC_END_SESSION_ENDPOINT", "end_session_endpoint") or None
    jwks = _json_setting(src, "BN_OIDC_JWKS", None)
    jwks_uri = None if jwks else _get("BN_OIDC_JWKS_URI", "jwks_uri")
    try:
        leeway = int(src.get("BN_OIDC_LEEWAY_S", "60"))
        max_age = int(src.get("BN_OIDC_MAX_TOKEN_AGE_S", "3600"))
        timeout = float(src.get("BN_OIDC_HTTP_TIMEOUT_S", "5"))
        cache_s = int(src.get("BN_OIDC_JWKS_CACHE_S", "300"))
    except ValueError:
        raise ConfigError("BN_OIDC_LEEWAY_S / BN_OIDC_MAX_TOKEN_AGE_S / BN_OIDC_HTTP_TIMEOUT_S / "
                          "BN_OIDC_JWKS_CACHE_S must be numbers") from None
    mfa_lists = {}
    for key, default in (("BN_OIDC_MFA_PRIVILEGED_ROLES", sorted(DEFAULT_PRIVILEGED_ROLES)),
                         ("BN_OIDC_MFA_ACR_VALUES", []), ("BN_OIDC_MFA_AMR_VALUES", sorted(DEFAULT_MFA_AMR)),
                         ("BN_OIDC_MFA_EXEMPT_ROLES", [])):
        val = _json_setting(src, key, default)
        if not isinstance(val, list) or not all(isinstance(x, str) and x for x in val):
            raise ConfigError(f"{key} must be a JSON list of non-empty strings")
        mfa_lists[key] = frozenset(val)
    # FM-7: in staging/production configuration may ADD privileged roles but never exempt a default one from MFA
    # (fail closed at startup; development/test keep the configurable list for fixtures).
    if src.deployed and not DEFAULT_PRIVILEGED_ROLES <= mfa_lists["BN_OIDC_MFA_PRIVILEGED_ROLES"]:
        missing_roles = sorted(DEFAULT_PRIVILEGED_ROLES - mfa_lists["BN_OIDC_MFA_PRIVILEGED_ROLES"])
        raise ConfigError("BN_OIDC_MFA_PRIVILEGED_ROLES must keep MFA for every default privileged role; missing: "
                          + ", ".join(missing_roles))
    exempt = mfa_lists["BN_OIDC_MFA_EXEMPT_ROLES"]
    if exempt - MFA_EXEMPTABLE_ROLES:
        raise ConfigError("BN_OIDC_MFA_EXEMPT_ROLES may only name: " + ", ".join(sorted(MFA_EXEMPTABLE_ROLES)))
    return OidcConfig(
        issuer=_https_url(src.get("BN_OIDC_ISSUER"), "BN_OIDC_ISSUER", allow_http_loopback=loopback_ok),
        client_id=src.get("BN_OIDC_CLIENT_ID"),
        authorization_endpoint=_https_url(_get("BN_OIDC_AUTHORIZATION_ENDPOINT", "authorization_endpoint"),
                                          "BN_OIDC_AUTHORIZATION_ENDPOINT", allow_http_loopback=loopback_ok),
        token_endpoint=_https_url(_get("BN_OIDC_TOKEN_ENDPOINT", "token_endpoint"), "BN_OIDC_TOKEN_ENDPOINT",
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
        jwks_uri=(_https_url(jwks_uri, "BN_OIDC_JWKS_URI", allow_http_loopback=loopback_ok) if jwks_uri else None),
        mfa=MfaPolicy(privileged_roles=mfa_lists["BN_OIDC_MFA_PRIVILEGED_ROLES"] - exempt,
                      acr_values=mfa_lists["BN_OIDC_MFA_ACR_VALUES"],
                      amr_values=mfa_lists["BN_OIDC_MFA_AMR_VALUES"]),
        http_timeout_s=timeout,
        jwks_cache_s=cache_s,
    )


# ---- token validation ------------------------------------------------------------------------------------
def _rsa_bits(jwk: Mapping[str, Any]) -> int:
    n = b64url_decode(str(jwk.get("n", "")))
    return int.from_bytes(n, "big").bit_length()


class TokenValidator:
    def __init__(self, config: OidcConfig, verifier: SignatureVerifier, *, clock: Callable[[], float] = time.time,
                 jwks_source: "RemoteJwks | None" = None):
        self.config = config
        self.verifier = verifier
        self.clock = clock
        self.jwks_source = jwks_source  # batch 7 lane B: remote JWKS (only when no static JWKS is configured)

    def _keys(self, kid: str) -> list[Any]:
        static = self.config.jwks.get("keys") if isinstance(self.config.jwks, Mapping) else None
        if static:
            return list(static)
        if self.jwks_source is None:
            raise OidcError(JWKS_UNAVAILABLE, "no signing keys are configured")
        return self.jwks_source.keys(kid)

    def _select_key(self, header: Mapping[str, Any]) -> Mapping[str, Any]:
        alg = header.get("alg")
        kid = header.get("kid")
        if not isinstance(kid, str) or not kid:
            raise OidcError(UNKNOWN_KEY, "token header must name a key id")
        matches = [k for k in self._keys(kid) if isinstance(k, dict) and k.get("kid") == kid]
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
    membership_id: str | None = None  # batch 7 lane B: DB row ids (None for in-memory rows)
    user_id: str | None = None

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
    def memberships_for(self, issuer: str, subject: str, *, tenant_id: str | None = None) -> list[Membership]: ...


class InMemoryMembershipStore:
    """Process-local membership table (tests / sandbox). The DB-backed store is a reported schema need."""

    def __init__(self, memberships: Iterable[Membership] = ()):
        self._rows = list(memberships)
        self._lock = threading.Lock()

    def add(self, m: Membership) -> None:
        with self._lock:
            self._rows.append(m)

    def memberships_for(self, issuer: str, subject: str, *, tenant_id: str | None = None) -> list[Membership]:
        with self._lock:
            return [m for m in self._rows if m.active and m.issuer == issuer and m.subject == subject
                    and (tenant_id is None or m.tenant_id == tenant_id)]


@dataclass(frozen=True)
class MfaPolicy:
    """Batch 7 lane B. Privileged roles survive only when the ID token proves MFA: its ``acr`` is one of
    ``acr_values`` or its ``amr`` list contains one of ``amr_values``. Otherwise they are stripped (not refused:
    the user keeps their other roles)."""

    privileged_roles: frozenset[str] = DEFAULT_PRIVILEGED_ROLES
    acr_values: frozenset[str] = frozenset()
    amr_values: frozenset[str] = DEFAULT_MFA_AMR

    def satisfied(self, claims: Mapping[str, Any]) -> bool:
        acr = claims.get("acr")
        if isinstance(acr, str) and acr in self.acr_values:
            return True
        amr = claims.get("amr")
        return isinstance(amr, list) and any(isinstance(a, str) and a in self.amr_values for a in amr)


@dataclass(frozen=True)
class Resolution:
    principal: Principal
    membership: Membership
    mfa: bool
    stripped_roles: frozenset[str]
    acr: str | None
    amr: tuple[str, ...]


def resolve_claims(claims: Mapping[str, Any], *, issuer: str, mapping: RoleMapping, memberships: MembershipStore,
                   requested: Scope, mfa: MfaPolicy | None = None) -> Resolution:
    """Claims -> principal + the membership used. Requires exactly one active server-side membership for the
    requested scope; roles = mapped claims AND membership roles, minus privileged roles without MFA."""
    sub = claims.get("sub")
    if not isinstance(sub, str) or not sub:
        raise OidcError(MISSING_CLAIM, "token must carry a subject")
    own = [m for m in memberships.memberships_for(issuer, sub, tenant_id=requested.tenant_id)
           if m.issuer == issuer and m.subject == sub and m.active and m.tenant_id == requested.tenant_id]
    rows = [m for m in own if (m.brand_id, m.property_id) == (requested.brand_id, requested.property_id)]
    if len(rows) != 1:
        err = OidcError(NO_MEMBERSHIP, "no server-side membership for the requested scope", ErrorCode.FORBIDDEN)
        if not rows and requested.brand_id is None and requested.property_id is None:
            # Mission 45: refused all the same; the sign-in page can offer this proven person their own brands
            err.own_brands = sorted({m.brand_id for m in own if m.brand_id and m.property_id is None})  # type: ignore[attr-defined]
        raise err
    m = rows[0]
    roles = mapping.roles_for(claims) & m.roles  # the IdP asserts, the server permits: both are required
    if m.kind == "client":
        roles &= CLIENT_ROLES
    roles = restrict_client_roles(roles)
    mfa_ok = bool(mfa and mfa.satisfied(claims))
    stripped: frozenset[str] = frozenset()
    if mfa is not None and not mfa_ok:
        stripped = roles & mfa.privileged_roles
        roles = roles - stripped
    if not roles:
        err = OidcError(NO_ROLES, "no permitted role for this membership", ErrorCode.FORBIDDEN)
        err.mfa_withheld = bool(stripped)  # type: ignore[attr-defined]  # batch 8 lane D: denied-login audit
        raise err
    acr = claims.get("acr") if isinstance(claims.get("acr"), str) else None
    amr_raw = claims.get("amr")
    amr = tuple(a for a in amr_raw if isinstance(a, str))[:16] if isinstance(amr_raw, list) else ()
    p = Principal(actor_id=m.actor_id, roles=roles,
                  scope=Scope(tenant_id=m.tenant_id, brand_id=m.brand_id, property_id=m.property_id), human=m.human)
    return Resolution(principal=p, membership=m, mfa=mfa_ok, stripped_roles=stripped, acr=acr, amr=amr)


def principal_from_claims(claims: Mapping[str, Any], *, issuer: str, mapping: RoleMapping,
                          memberships: MembershipStore, requested: Scope, mfa: MfaPolicy | None = None) -> Principal:
    """Claims -> principal. Requires exactly one active server-side membership for the requested scope."""
    return resolve_claims(claims, issuer=issuer, mapping=mapping, memberships=memberships, requested=requested,
                          mfa=mfa).principal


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
                 env: str | None = None, clock: Callable[[], float] = time.time,
                 jwks_source: "RemoteJwks | None" = None):
        import os

        self.env = canonical_env(env if env is not None else os.environ.get("BN_ENV"))
        self.verifier = verifier or default_verifier()
        if getattr(self.verifier, "test_only", True) and self.env in DEPLOYED:
            raise ConfigError(f"{TEST_VERIFIER_FORBIDDEN}: a test-only signature verifier is refused in {self.env}")
        self.config = config
        self.memberships = memberships
        self.exchanger = exchanger or PendingTokenExchanger()
        self.clock = clock
        if jwks_source is None and config.jwks_uri and not config.jwks.get("keys"):
            jwks_source = RemoteJwks(config.jwks_uri, config.issuer, timeout_s=config.http_timeout_s,
                                     cache_s=config.jwks_cache_s, clock=clock)
        self.tokens = TokenValidator(config, self.verifier, clock=clock, jwks_source=jwks_source)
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
        res, claims = self.complete_login_detail(state=state, code=code, redirect_uri=redirect_uri)
        return res.principal, claims

    def complete_login_detail(self, *, state: str, code: str, redirect_uri: str) -> tuple[Resolution, dict[str, Any]]:
        tx = self._take_transaction(state)
        claims: dict[str, Any] | None = None
        try:
            if redirect_uri != tx.redirect_uri:
                raise OidcError(REDIRECT_NOT_ALLOWED, "redirect URI differs from the login transaction",
                                ErrorCode.VALIDATION_FAILED)
            if not isinstance(code, str) or not code or len(code) > 2048:
                raise OidcError(MALFORMED_TOKEN, "authorization code missing")
            tokens = self.exchanger.exchange(token_endpoint=self.config.token_endpoint, code=code,
                                             redirect_uri=tx.redirect_uri, code_verifier=tx.code_verifier,
                                             client_id=self.config.client_id)
            claims = self.tokens.validate_id_token(tokens.id_token, nonce=tx.nonce)
            res = resolve_claims(claims, issuer=self.config.issuer, mapping=self.config.role_mapping,
                                 memberships=self.memberships, requested=tx.requested, mfa=self.config.mfa)
        except AuthError as e:
            # batch 8 lane D: denied-login audit context (requested scope; the subject only from a validated token,
            # and only for hashing by the caller). Never token contents.
            e.login_scope = tx.requested  # type: ignore[attr-defined]
            sub = claims.get("sub") if claims else None
            e.login_subject = sub if isinstance(sub, str) else None  # type: ignore[attr-defined]
            raise
        return res, claims

    def complete_identity(self, *, state: str, code: str, redirect_uri: str) -> tuple[dict[str, Any], Scope]:
        """Mission 39 lane H (invitation acceptance): the same single-use state, PKCE code exchange and ID-token
        validation as ``complete_login_detail``, WITHOUT the membership resolution (the invitee has no membership
        yet). Returns the validated claims and the scope the login transaction was started for."""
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
        sub = claims.get("sub")
        if not isinstance(sub, str) or not sub:
            raise OidcError(MISSING_CLAIM, "token must carry a subject")
        return claims, tx.requested

    # -- bearer access tokens (API clients) -------------------------------------------------------------
    def authenticate_access_token(self, authorization: str | None, requested: Scope) -> Principal:
        if not authorization:
            raise OidcError(MALFORMED_TOKEN, "missing bearer token")
        parts = authorization.split(" ")
        if len(parts) != 2 or parts[0] != "Bearer" or not parts[1]:
            raise OidcError(MALFORMED_TOKEN, "malformed authorization header")
        claims = self.tokens.validate_access_token(parts[1])
        return principal_from_claims(claims, issuer=self.config.issuer, mapping=self.config.role_mapping,
                                     memberships=self.memberships, requested=requested, mfa=self.config.mfa)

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
                        exchanger: TokenExchanger | None = None,
                        transport: Any = None, environ: Mapping[str, str] | None = None,
                        clock: Callable[[], float] = time.time, signs_in: bool = True) -> OidcAuthenticator | None:
    """Startup hook. Deployed environments without an IdP refuse to start authentication; dev/test get ``None``
    (they keep the dev-token authenticator, which itself refuses to exist outside development/test).

    Batch 7 lane B: ``BN_OIDC_DISCOVERY=true`` fetches the issuer's discovery document (same origin only) to fill
    endpoints that are not configured explicitly; the default exchanger is ``HttpxTokenExchanger`` and the JWKS is
    fetched from ``jwks_uri`` when no static ``BN_OIDC_JWKS`` is configured. ``transport`` is an ``httpx``
    transport used for every one of those requests (tests: MockTransport or a loopback test IdP).

    ``signs_in=False`` (the core worker, which has no route to the provider and serves no HTTP): discovery is not
    fetched. Endpoints only discovery would supply point at a path on the issuer's origin that serves nothing, so a
    sign-in there could only fail; every configured rule (issuer, algorithms, MFA policy) is still loaded and checked."""
    discovered = None
    discovery = (src.get("BN_OIDC_DISCOVERY") or "").lower() in ("1", "true", "yes")
    if src.get("BN_OIDC_ISSUER") and discovery and not signs_in:
        dead = src.get("BN_OIDC_ISSUER").rstrip("/") + "/.brain-nexus-no-sign-in"
        discovered = {k: dead for k in ("authorization_endpoint", "token_endpoint", "jwks_uri")}
    elif src.get("BN_OIDC_ISSUER") and discovery:
        try:
            timeout = float(src.get("BN_OIDC_HTTP_TIMEOUT_S", "5"))
        except ValueError:
            raise ConfigError("BN_OIDC_HTTP_TIMEOUT_S must be a number") from None
        discovered = fetch_discovery(src.get("BN_OIDC_ISSUER"), transport=transport, timeout_s=timeout)
    cfg = load_oidc_config(src, discovered=discovered)
    if cfg is None:
        if src.deployed:
            raise ConfigError(f"{IDP_DECISION_PENDING}: {src.env} cannot start authentication: no identity "
                              "provider is configured (owner decision pending; dev tokens are forbidden here)")
        return None
    jwks_source = None
    if cfg.jwks_uri and not cfg.jwks.get("keys"):
        jwks_source = RemoteJwks(cfg.jwks_uri, cfg.issuer, transport=transport, timeout_s=cfg.http_timeout_s,
                                 cache_s=cfg.jwks_cache_s, clock=clock)
    if exchanger is None:
        exchanger = HttpxTokenExchanger(cfg, transport=transport, environ=environ)
    return OidcAuthenticator(cfg, memberships=memberships, verifier=verifier, exchanger=exchanger, env=src.env,
                             clock=clock, jwks_source=jwks_source)


# ---- Batch 7 lane B: real signature verification + issuer-origin HTTP (JWKS, discovery, token exchange) -------
def same_origin(url: str, issuer: str) -> bool:
    a, b = urlsplit(url), urlsplit(issuer)
    try:
        return (a.scheme, (a.hostname or "").lower(), a.port) == (b.scheme, (b.hostname or "").lower(), b.port) \
            and bool(a.hostname)
    except ValueError:
        return False


class CryptographySignatureVerifier:
    """JWS verification with the pinned ``cryptography`` package. Key *selection* and every refusal (alg allowlist,
    kid, kty/crv/use/alg/key_ops, RSA >= 2048, no private members) happen in ``TokenValidator`` before this runs;
    this only builds the public key from the JWK and verifies. Anything malformed verifies as False."""

    test_only = False
    _HASH_BITS = ("256", "384", "512")

    def supported_algs(self) -> frozenset[str]:
        return ASYMMETRIC_ALGS

    def verify(self, alg: str, jwk: Mapping[str, Any], signing_input: bytes, signature: bytes) -> bool:
        from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa, utils

        if alg not in ASYMMETRIC_ALGS or alg[2:] not in self._HASH_BITS:
            return False
        h = {"256": hashes.SHA256, "384": hashes.SHA384, "512": hashes.SHA512}[alg[2:]]()
        try:
            if alg[:2] in ("RS", "PS"):
                if jwk.get("kty") != "RSA":
                    return False
                n = int.from_bytes(b64url_decode(str(jwk.get("n", ""))), "big")
                e = int.from_bytes(b64url_decode(str(jwk.get("e", ""))), "big")
                if e < 3 or e % 2 == 0 or n.bit_length() < MIN_RSA_BITS:
                    return False
                key = rsa.RSAPublicNumbers(e, n).public_key()
                if len(signature) != (key.key_size + 7) // 8:
                    return False
                pad = padding.PKCS1v15() if alg[:2] == "RS" else \
                    padding.PSS(mgf=padding.MGF1(h), salt_length=h.digest_size)  # RFC 7518 3.5
                key.verify(signature, signing_input, pad, h)
                return True
            if alg[:2] == "ES":
                curve = {"P-256": ec.SECP256R1, "P-384": ec.SECP384R1, "P-521": ec.SECP521R1}.get(str(jwk.get("crv")))
                if jwk.get("kty") != "EC" or curve is None or jwk.get("crv") != EC_CURVE_FOR_ALG[alg]:
                    return False
                c = curve()
                size = (c.key_size + 7) // 8
                xb, yb = b64url_decode(str(jwk.get("x", ""))), b64url_decode(str(jwk.get("y", "")))
                if len(xb) != size or len(yb) != size or len(signature) != 2 * size:
                    return False
                key = ec.EllipticCurvePublicNumbers(int.from_bytes(xb, "big"), int.from_bytes(yb, "big"),
                                                    c).public_key()  # raises ValueError if not on the curve
                r, s = int.from_bytes(signature[:size], "big"), int.from_bytes(signature[size:], "big")
                key.verify(utils.encode_dss_signature(r, s), signing_input, ec.ECDSA(h))
                return True
        except (InvalidSignature, UnsupportedAlgorithm, ValueError, TypeError, OidcError):
            return False
        return False


def default_verifier() -> SignatureVerifier:
    """``CryptographySignatureVerifier`` when the pinned dependency imports; otherwise fail closed."""
    try:
        import cryptography.hazmat.primitives.asymmetric.rsa  # noqa: F401
    except ImportError:  # pragma: no cover - the dependency is pinned
        return UnavailableSignatureVerifier()
    return CryptographySignatureVerifier()


def _http_client(transport: Any, timeout_s: float):
    import httpx

    return httpx.Client(transport=transport, timeout=httpx.Timeout(timeout_s), follow_redirects=False,
                        trust_env=False, headers={"Accept": "application/json", "User-Agent": "brain-nexus-oidc"})


def _json_body(resp: Any, reason: str, what: str) -> dict[str, Any]:
    raw = resp.content
    if len(raw) > MAX_HTTP_BYTES:
        raise OidcError(reason, f"{what} response is too large")
    try:
        obj = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise OidcError(reason, f"{what} response is not JSON") from None
    if not isinstance(obj, dict):
        raise OidcError(reason, f"{what} response is not a JSON object")
    return obj


def _get_json(url: str, issuer: str, *, transport: Any, timeout_s: float, reason: str, what: str) -> dict[str, Any]:
    import httpx

    if not same_origin(url, issuer):
        raise OidcError(ORIGIN_NOT_ALLOWED, f"{what} URL is not on the issuer's origin")
    try:
        with _http_client(transport, timeout_s) as c:
            resp = c.get(url)
    except httpx.HTTPError:
        raise OidcError(reason, f"{what} request failed") from None
    if resp.status_code != 200:
        raise OidcError(reason, f"{what} answered HTTP {resp.status_code}")
    return _json_body(resp, reason, what)


def fetch_discovery(issuer: str, *, transport: Any = None, timeout_s: float = 5.0) -> dict[str, Any]:
    """OpenID Provider metadata from ``{issuer}/.well-known/openid-configuration``. The document's ``issuer`` must
    equal the configured issuer exactly and every endpoint used must be on the issuer's origin."""
    url = issuer.rstrip("/") + "/.well-known/openid-configuration"
    try:
        meta = _get_json(url, issuer, transport=transport, timeout_s=timeout_s, reason=DISCOVERY_FAILED,
                         what="discovery")
    except OidcError as e:
        raise ConfigError(f"{DISCOVERY_FAILED}: {e.message}") from None
    if meta.get("issuer") != issuer:
        raise ConfigError(f"{DISCOVERY_FAILED}: discovery issuer differs from the configured issuer")
    out: dict[str, Any] = {}
    for k in ("authorization_endpoint", "token_endpoint", "jwks_uri", "end_session_endpoint"):
        v = meta.get(k)
        if v is None:
            continue
        if not isinstance(v, str) or not same_origin(v, issuer):
            raise ConfigError(f"{DISCOVERY_FAILED}: {k} is not on the issuer's origin")
        out[k] = v
    if "S256" not in (meta.get("code_challenge_methods_supported") or ["S256"]):
        raise ConfigError(f"{DISCOVERY_FAILED}: the provider does not support PKCE S256")
    return out


class RemoteJwks:
    """JWKS fetched from ``jwks_uri`` (issuer origin only). Cached for ``cache_s``; an unknown ``kid`` triggers one
    refresh at most every ``min_refresh_s`` (key rotation without letting tokens drive unbounded fetches). A failed
    refresh keeps the previous keys. Private/symmetric key members are dropped."""

    def __init__(self, jwks_uri: str, issuer: str, *, transport: Any = None, timeout_s: float = 5.0,
                 cache_s: int = 300, min_refresh_s: int = 30, clock: Callable[[], float] = time.time):
        if not same_origin(jwks_uri, issuer):
            raise ConfigError("BN_OIDC_JWKS_URI must be on the issuer's origin")
        self.jwks_uri, self.issuer = jwks_uri, issuer
        self.transport, self.timeout_s = transport, timeout_s
        self.cache_s, self.min_refresh_s, self.clock = cache_s, min_refresh_s, clock
        self._keys: list[dict[str, Any]] | None = None
        self._fetched_at = 0.0
        self._attempted_at = -1e18
        self.fetches = 0
        self._lock = threading.Lock()

    def _refresh(self) -> None:
        now = self.clock()
        self._attempted_at = now
        self.fetches += 1
        doc = _get_json(self.jwks_uri, self.issuer, transport=self.transport, timeout_s=self.timeout_s,
                        reason=JWKS_UNAVAILABLE, what="JWKS")
        keys = doc.get("keys")
        if not isinstance(keys, list) or len(keys) > 50:
            raise OidcError(JWKS_UNAVAILABLE, "JWKS document has no key list")
        self._keys = [k for k in keys if isinstance(k, dict) and not ({"d", "p", "q", "k"} & set(k))]
        self._fetched_at = now

    def keys(self, kid: str) -> list[dict[str, Any]]:
        with self._lock:
            now = self.clock()
            stale = self._keys is None or now - self._fetched_at >= self.cache_s
            unknown = self._keys is not None and not any(k.get("kid") == kid for k in self._keys)
            if stale or (unknown and now - self._attempted_at >= self.min_refresh_s):
                try:
                    self._refresh()
                except OidcError:
                    if self._keys is None:
                        raise
            return list(self._keys or [])


_SECRET_REF_RE = __import__("re").compile(r"^[A-Z][A-Z0-9_]{2,63}$")


class HttpxTokenExchanger:
    """Authorization-code + PKCE exchange at the configured token endpoint (issuer origin only).

    Public client (no secret) by default. A confidential client names an environment variable in
    ``BN_OIDC_CLIENT_SECRET_REF`` (indirection; the value is read at call time, sent only as HTTP Basic
    ``client_secret_basic`` and never logged, stored or echoed). Errors never include the response body."""

    def __init__(self, config: OidcConfig, *, transport: Any = None, environ: Mapping[str, str] | None = None):
        import os

        if not same_origin(config.token_endpoint, config.issuer):
            raise ConfigError("BN_OIDC_TOKEN_ENDPOINT must be on the issuer's origin")
        ref = config.client_secret_ref
        if ref is not None and (not _SECRET_REF_RE.match(ref) or ref.startswith("BN_OIDC_")):
            raise ConfigError("BN_OIDC_CLIENT_SECRET_REF must name an environment variable (not a BN_OIDC_* key)")
        self.config = config
        self.transport = transport
        self._environ = environ if environ is not None else os.environ
        self.calls = 0

    def __repr__(self) -> str:
        return f"HttpxTokenExchanger(token_endpoint={self.config.token_endpoint!r}, confidential={self.confidential})"

    @property
    def confidential(self) -> bool:
        return self.config.client_secret_ref is not None

    def exchange(self, *, token_endpoint: str, code: str, redirect_uri: str, code_verifier: str,
                 client_id: str) -> TokenSet:
        import httpx
        from urllib.parse import quote

        if token_endpoint != self.config.token_endpoint or not same_origin(token_endpoint, self.config.issuer):
            raise OidcError(ORIGIN_NOT_ALLOWED, "token endpoint is not the configured one")
        data = {"grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri,
                "code_verifier": code_verifier, "client_id": client_id}
        auth = None
        if self.confidential:
            secret = self._environ.get(self.config.client_secret_ref or "")
            if not secret:
                raise OidcError(CLIENT_SECRET_UNAVAILABLE, "the configured client secret reference is not set")
            auth = httpx.BasicAuth(quote(client_id, safe=""), quote(secret, safe=""))  # RFC 6749 2.3.1
        self.calls += 1
        try:
            with _http_client(self.transport, self.config.http_timeout_s) as c:
                resp = c.post(token_endpoint, data=data, auth=auth)
        except httpx.HTTPError:
            raise OidcError(TOKEN_EXCHANGE_FAILED, "token endpoint request failed") from None
        if resp.status_code != 200:
            raise OidcError(TOKEN_EXCHANGE_FAILED, f"token endpoint answered HTTP {resp.status_code}")
        body = _json_body(resp, TOKEN_EXCHANGE_FAILED, "token endpoint")
        if str(body.get("token_type", "")).lower() != "bearer":
            raise OidcError(TOKEN_EXCHANGE_FAILED, "token endpoint returned an unexpected token type")
        id_token = body.get("id_token")
        if not isinstance(id_token, str) or not id_token:
            raise OidcError(TOKEN_EXCHANGE_FAILED, "token endpoint returned no ID token")
        access = body.get("access_token")
        return TokenSet(id_token=id_token, access_token=access if isinstance(access, str) else None)


__all__ = [n for n in dir() if n.isupper() and not n.startswith("_")] + [
    "OidcError", "SignatureVerifier", "UnavailableSignatureVerifier", "RoleMapping", "restrict_client_roles",
    "OidcConfig", "load_oidc_config", "TokenValidator", "Membership", "MembershipStore", "InMemoryMembershipStore",
    "principal_from_claims", "LoginTransaction", "LoginStart", "TokenSet", "TokenExchanger",
    "PendingTokenExchanger", "pkce_challenge", "validate_redirect", "OidcAuthenticator", "build_authenticator",
    "b64url_decode", "b64url_encode",
    # batch 7 lane B
    "MfaPolicy", "Resolution", "resolve_claims", "CryptographySignatureVerifier", "default_verifier",
    "same_origin", "fetch_discovery", "RemoteJwks", "HttpxTokenExchanger"]
