"""Identity-provider configuration readiness (batch 8 lane D; sandbox, pre-T00).

A static, network-free validation of the OIDC configuration, reported as named checks. Never returns a configured
value (no URL, client id, key or secret): only check ids, PASS/FAIL/PENDING and a fixed reason. Used by
``GET /auth/v1/readiness`` and ``scripts/idp_readiness.py``.

Rules: issuer https (http only on loopback in development/test); exact client audience (no wildcard/whitespace);
asymmetric algorithms only; redirect and post-logout allowlists exact https URIs (loopback http in development
only) without wildcards, fragments or credentials; a client secret only by reference (``BN_OIDC_CLIENT_SECRET_REF``
names an env var: presence checked, value never read out), an inline ``BN_OIDC_CLIENT_SECRET`` fails; role claim
and maps valid; MFA policy covers the privileged roles; dev tokens absent in staging/production.
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlsplit

LOOPBACK = frozenset({"127.0.0.1", "localhost", "::1"})
REQUIRED_PRIVILEGED = frozenset({"tenant_admin", "sandbox_approver"})


def _url_ok(u: Any, *, loopback_ok: bool) -> bool:
    if not isinstance(u, str) or "*" in u:
        return False
    p = urlsplit(u)
    if p.fragment or p.username or p.password or not p.hostname:
        return False
    return p.scheme == "https" or (loopback_ok and p.scheme == "http" and p.hostname in LOOPBACK)


def _json(src: Any, key: str) -> Any:
    raw = src.get(key)
    if raw in (None, ""):
        return None
    try:
        return json.loads(raw)
    except ValueError:
        return ValueError


def idp_readiness(src: Any, *, environ: Mapping[str, str] | None = None) -> dict[str, Any]:
    """``src``: a ``ConfigSources``-like object (``get``, ``env``, ``deployed``). Returns
    ``{status: READY|NOT_READY|PENDING, env, checks: [{check_id, status, reason}], missing: [check_id]}``."""
    from brain_nexus.config.environment import ConfigError, canonical_env
    from brain_nexus.core.oidc import ALWAYS_REJECTED_ALGS, ASYMMETRIC_ALGS, load_oidc_config

    env_map = os.environ if environ is None else environ
    env = canonical_env(src.env)
    deployed = bool(src.deployed)
    loopback_ok = not deployed
    checks: list[dict[str, str]] = []

    def add(cid: str, ok: bool | None, reason: str) -> None:
        checks.append({"check_id": cid, "status": "PENDING" if ok is None else "PASS" if ok else "FAIL",
                       "reason": reason})

    dev_tokens = bool(env_map.get("BN_PROTO_DEV_TOKENS")) and env_map.get("BN_PROTO_DEV_TOKENS") not in ("{}",)
    add("dev_auth_disabled_when_deployed", not (deployed and dev_tokens),
        "dev bearer tokens are configured in a deployed environment" if deployed and dev_tokens
        else "dev tokens are refused in staging/production" if deployed
        else "development/test: dev tokens allowed; never in staging/production")
    issuer = src.get("BN_OIDC_ISSUER")
    if not issuer:
        add("oidc_configured", None, "IDP_DECISION_PENDING: no identity provider configured (owner decision)")
        return _summary(env, checks)
    add("oidc_configured", True, "issuer configured")
    add("issuer_https", _url_ok(issuer, loopback_ok=loopback_ok),
        "https issuer (http only on loopback in development/test)")
    cid = src.get("BN_OIDC_CLIENT_ID") or ""
    add("audience_exact", bool(cid) and not any(c in cid for c in "* \t,") and len(cid) <= 255,
        "client id (ID-token audience) set exactly, no wildcard or list")
    api_aud = src.get("BN_OIDC_API_AUDIENCE")
    if api_aud:
        add("api_audience_exact", not any(c in api_aud for c in "* \t,"), "API audience exact")
    algs = _json(src, "BN_OIDC_ALLOWED_ALGS")
    algs = ["RS256"] if algs is None else algs
    add("allowed_algorithms", isinstance(algs, list) and bool(algs) and all(isinstance(a, str) for a in algs)
        and set(algs) <= ASYMMETRIC_ALGS and not set(algs) & ALWAYS_REJECTED_ALGS,
        "asymmetric JWS algorithms only (none/HS* refused)")
    redirects = _json(src, "BN_OIDC_REDIRECT_ALLOWLIST")
    add("redirect_allowlist", isinstance(redirects, list) and bool(redirects)
        and all(_url_ok(u, loopback_ok=loopback_ok) and not urlsplit(u).query for u in redirects),
        "non-empty list of exact redirect URIs (https; loopback http in development only; no wildcard/query)")
    post = _json(src, "BN_OIDC_POST_LOGOUT_REDIRECT_ALLOWLIST")
    if post is not None:
        add("post_logout_allowlist", isinstance(post, list) and all(_url_ok(u, loopback_ok=loopback_ok)
                                                                    for u in post),
            "exact post-logout redirect URIs")
    inline = bool(env_map.get("BN_OIDC_CLIENT_SECRET") or src.get("BN_OIDC_CLIENT_SECRET"))
    ref = src.get("BN_OIDC_CLIENT_SECRET_REF")
    if inline:
        add("client_secret_referenced", False, "an inline BN_OIDC_CLIENT_SECRET is configured: use a reference")
    elif ref:
        add("client_secret_referenced", bool(env_map.get(ref)),
            "confidential client: the referenced secret is present (value not shown)" if env_map.get(ref)
            else "confidential client: the referenced secret is not present")
    else:
        add("client_secret_referenced", True, "public client (authorization code + PKCE S256), no secret")
    add("jwks_source", bool(src.get("BN_OIDC_JWKS") or src.get("BN_OIDC_JWKS_URI")
                            or (src.get("BN_OIDC_DISCOVERY") or "").lower() in ("1", "true", "yes")),
        "static JWKS, issuer-origin JWKS URI or discovery")
    mfa_roles = _json(src, "BN_OIDC_MFA_PRIVILEGED_ROLES")
    from brain_nexus.core.oidc import DEFAULT_PRIVILEGED_ROLES

    mfa_set = DEFAULT_PRIVILEGED_ROLES if mfa_roles is None else (
        frozenset(mfa_roles) if isinstance(mfa_roles, list) else frozenset())
    add("mfa_privileged_roles", REQUIRED_PRIVILEGED <= mfa_set,
        "tenant_admin and sandbox_approver require MFA (acr/amr)")
    discovery = (src.get("BN_OIDC_DISCOVERY") or "").lower() in ("1", "true", "yes")
    try:
        disc = None
        if discovery:  # static check only: stand-in endpoints on the issuer origin (no network)
            o = urlsplit(issuer)
            base = f"{o.scheme}://{o.netloc}"
            disc = {"authorization_endpoint": f"{base}/authorize", "token_endpoint": f"{base}/token",
                    "jwks_uri": f"{base}/jwks"}
        load_oidc_config(src, discovered=disc)
        add("config_loads", True, "configuration validates" + (" (endpoints from discovery at startup)"
                                                               if discovery else ""))
    except (ConfigError, ValueError, TypeError) as e:
        add("config_loads", False, _safe_reason(e))
    origins = _json(src, "BN_AUTH_ALLOWED_ORIGINS")
    if origins is not None:
        add("allowed_origins", isinstance(origins, list) and all(_url_ok(o, loopback_ok=loopback_ok)
                                                                 and urlsplit(o).path in ("", "/")
                                                                 for o in origins),
            "cookie CSRF origin allowlist: exact origins")
    return _summary(env, checks)


def _safe_reason(e: Exception) -> str:
    """Config errors name keys, never values; keep only the first line and cap the length."""
    msg = str(e).splitlines()[0] if str(e) else type(e).__name__
    return msg[:200]


def _summary(env: str, checks: list[dict[str, str]]) -> dict[str, Any]:
    fails = [c["check_id"] for c in checks if c["status"] == "FAIL"]
    pend = [c["check_id"] for c in checks if c["status"] == "PENDING"]
    status = "NOT_READY" if fails else "PENDING" if pend else "READY"
    return {"status": status, "env": env, "checks": checks, "missing": fails + pend}


__all__ = ["idp_readiness"]
