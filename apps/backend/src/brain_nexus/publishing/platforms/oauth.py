"""YouTube OAuth 2.0 preparation (Final mission fm-5-connectors; sandbox, pre-T00).

Prepared, never executed: configuration validation, scope-list validation (least privilege), state + PKCE (S256)
generation and single-use state checks. The token exchange is DISABLED: ``DisabledTokenExchange.exchange`` always
raises ``OAUTH_EXCHANGE_DISABLED`` and no HTTP client exists in this module. The authorization code is never stored.

Sources (accessed 2026-12-21): endpoints and PKCE https://developers.google.com/identity/protocols/oauth2/native-app ;
scopes https://developers.google.com/identity/protocols/oauth2/scopes ; videos.insert scopes
https://developers.google.com/youtube/v3/docs/videos/insert .
"""

from __future__ import annotations

import base64
import hashlib
import secrets
from dataclasses import dataclass
from urllib.parse import urlencode, urlsplit

AUTH_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
YT = "https://www.googleapis.com/auth/"
# Documented YouTube scopes this product could ever need, with purpose. Anything else is refused.
SCOPE_PURPOSE = {
    YT + "youtube.upload": "upload videos (videos.insert)",
    YT + "youtube.readonly": "read channel/playlist/video metadata",
    YT + "youtube.force-ssl": "add caption tracks (captions.insert) and update metadata; never requested by default",
    YT + "yt-analytics.readonly": "read YouTube Analytics reports",
}
# Documented but refused (broader than any planned use, or monetary/partner data).
REFUSED_SCOPES = {YT + "youtube", YT + "youtubepartner", YT + "yt-analytics-monetary.readonly",
                  YT + "youtubepartner-channel-audit", YT + "youtube.channel-memberships.creator"}
PUBLISH_SCOPES = {YT + "youtube.upload"}
STATE_TTL_SECONDS = 600


class OAuthError(ValueError):
    def __init__(self, code: str, message: str, status: int = 422):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


def validate_scopes(scopes: list[str]) -> list[str]:
    if not scopes:
        raise OAuthError("SCOPES_REQUIRED", "at least one scope is required")
    out = sorted(set(scopes))
    if len(out) != len(scopes):
        raise OAuthError("SCOPES_DUPLICATE", "duplicate scope")
    refused = [s for s in out if s in REFUSED_SCOPES]
    if refused:
        raise OAuthError("SCOPE_NOT_LEAST_PRIVILEGE", f"scope(s) broader than any planned use refused: {refused}")
    unknown = [s for s in out if s not in SCOPE_PURPOSE]
    if unknown:
        raise OAuthError("SCOPE_UNKNOWN", f"undocumented or unsupported scope(s): {unknown}")
    if not set(out) & PUBLISH_SCOPES and not set(out) & {YT + "youtube.readonly", YT + "yt-analytics.readonly"}:
        raise OAuthError("SCOPE_PURPOSELESS", "scope list has no purpose")
    return out


def validate_redirect_uri(uri: str) -> str:
    u = urlsplit(uri)
    if u.username or u.password or u.fragment:
        raise OAuthError("REDIRECT_URI_INVALID", "redirect URI carries credentials or a fragment")
    if u.scheme == "https" and u.hostname:
        return uri
    if u.scheme == "http" and u.hostname in ("127.0.0.1", "::1") and u.port:
        return uri  # loopback redirect (Google native-app guidance)
    raise OAuthError("REDIRECT_URI_INVALID", "redirect URI is https, or http loopback 127.0.0.1/[::1] with a port")


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode("ascii")


@dataclass(frozen=True)
class PkcePair:
    verifier: str
    challenge: str
    method: str = "S256"


def pkce_pair() -> PkcePair:
    verifier = _b64(secrets.token_bytes(48))  # 64 chars, within RFC 7636 43..128
    return PkcePair(verifier=verifier, challenge=challenge_for(verifier))


def challenge_for(verifier: str) -> str:
    if not 43 <= len(verifier) <= 128:
        raise OAuthError("PKCE_VERIFIER_INVALID", "PKCE verifier length must be 43..128")
    return _b64(hashlib.sha256(verifier.encode("ascii")).digest())


def new_state() -> str:
    return secrets.token_urlsafe(32)


def state_hash(state: str) -> str:
    return hashlib.sha256(state.encode("utf-8")).hexdigest()


def authorization_url_template(*, redirect_uri: str, scopes: list[str], state: str, challenge: str) -> str:
    """The client id is a vault reference that is not resolved here: the URL carries a ``{client_id}`` placeholder."""
    q = urlencode({"response_type": "code", "redirect_uri": redirect_uri, "scope": " ".join(scopes),
                   "state": state, "code_challenge": challenge, "code_challenge_method": "S256",
                   "access_type": "offline", "include_granted_scopes": "false", "prompt": "consent"})
    return f"{AUTH_ENDPOINT}?client_id={{client_id}}&{q}"


class DisabledTokenExchange:
    """No token exchange is authorized (no OAuth client, no channel owner consent, live OFF). Fails closed."""

    enabled = False

    def exchange(self, *, code: str, verifier: str, redirect_uri: str) -> dict:
        raise OAuthError("OAUTH_EXCHANGE_DISABLED",
                         "token exchange is disabled: no authorized OAuth client or channel consent; nothing was sent",
                         status=409)


__all__ = ["validate_scopes", "validate_redirect_uri", "pkce_pair", "challenge_for", "new_state", "state_hash",
           "authorization_url_template", "DisabledTokenExchange", "OAuthError", "SCOPE_PURPOSE", "REFUSED_SCOPES",
           "AUTH_ENDPOINT", "TOKEN_ENDPOINT", "STATE_TTL_SECONDS"]
