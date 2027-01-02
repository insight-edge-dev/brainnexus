"""Google OAuth 2.0 + YouTube Data API v3 calls over a ``GoogleTransport`` (Mission 39 lane YT; sandbox, pre-T00).

Endpoints, parameters and fields are taken from the official documentation (accessed 2026-12-22):

* token exchange / refresh / revoke: https://developers.google.com/identity/protocols/oauth2/web-server
  (``https://oauth2.googleapis.com/token``; response ``access_token``, ``expires_in``, ``refresh_token``, ``scope``
  (space-delimited, users may grant fewer scopes than requested), ``token_type``; revoked/expired refresh token ->
  ``invalid_grant``; revoke ``https://oauth2.googleapis.com/revoke`` with ``token``); PKCE ``code_verifier``:
  https://developers.google.com/identity/protocols/oauth2/native-app
* channels.list ``mine=true``: https://developers.google.com/youtube/v3/docs/channels/list
* resumable upload: https://developers.google.com/youtube/v3/guides/using_resumable_upload_protocol
* videos.list / video resource: https://developers.google.com/youtube/v3/docs/videos
* thumbnails.set: https://developers.google.com/youtube/v3/docs/thumbnails/set
* captions.insert (needs ``youtube.force-ssl``): https://developers.google.com/youtube/v3/docs/captions/insert

Errors never carry a token, a code, a client secret or a response body (only a status and Google's error code).
"""

from __future__ import annotations

import json
import secrets
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any

from brain_nexus.publishing.youtube.transport import GoogleTransport, TransportDisabled, TransportError

TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
API = "https://www.googleapis.com/youtube/v3"
UPLOAD = "https://www.googleapis.com/upload/youtube/v3"
ANALYTICS = "https://youtubeanalytics.googleapis.com/v2/reports"
REPORTING = "https://youtubereporting.googleapis.com/v1"


class GoogleApiError(RuntimeError):
    """``code``: INVALID_GRANT | INVALID_CLIENT | PERMISSION_DENIED | NOT_FOUND | RATE_LIMITED |
    TEMPORARY_UNAVAILABLE | BAD_REQUEST | UNKNOWN_OUTCOME | TRANSPORT_DISABLED."""

    def __init__(self, code: str, status: int | None, message: str, retry_after_s: float | None = None):
        super().__init__(message)
        self.code, self.status, self.message, self.retry_after_s = code, status, message, retry_after_s


def asked_pause(value: str | None, now: datetime | None = None) -> float | None:
    """The seconds a platform asks to wait (``Retry-After``: a number or a date, RFC 9110 section 10.2.3), at most one day. Anything else is no answer (Mission 48, R2.2)."""
    v = (value or "").strip()
    if v.isascii() and v.isdigit() and len(v) <= 9:
        s = float(v)
    else:
        try:
            at = parsedate_to_datetime(v)
        except (TypeError, ValueError, IndexError, OverflowError):
            return None
        s = (at.replace(tzinfo=at.tzinfo or timezone.utc) - (now or datetime.now(timezone.utc))).total_seconds()
    return min(s, 86400.0) if s > 0 else None


def classify(status: int, body: Any) -> str:
    err = body.get("error") if isinstance(body, dict) else None
    if isinstance(err, str):  # OAuth endpoint error shape
        return {"invalid_grant": "INVALID_GRANT", "invalid_client": "INVALID_CLIENT"}.get(err, "BAD_REQUEST")
    if status == 401:
        return "UNAUTHENTICATED"
    reasons = [e.get("reason") for e in err.get("errors") or [] if isinstance(e, dict)] if isinstance(err, dict) else []
    if status == 400 and "uploadLimitExceeded" in reasons:  # the channel's own daily limit; documented as 400
        return "QUOTA_EXCEEDED"
    if status == 403:
        return "QUOTA_EXCEEDED" if any(r in ("quotaExceeded", "uploadLimitExceeded", "rateLimitExceeded")
                                       for r in reasons) else "PERMISSION_DENIED"
    if status == 404:
        return "NOT_FOUND"
    if status == 429:
        return "RATE_LIMITED"
    if status in (500, 502, 503, 504):
        return "TEMPORARY_UNAVAILABLE"
    if 400 <= status < 500:
        return "BAD_REQUEST"
    return "UNKNOWN_OUTCOME"


def _reason(body: Any) -> str:
    err = body.get("error") if isinstance(body, dict) else None
    if isinstance(err, str):
        return err
    if isinstance(err, dict):
        rs = [e.get("reason") for e in err.get("errors", []) if isinstance(e, dict)]
        return ",".join(r for r in rs if r)[:80] or "error"
    return "error"


@dataclass
class TokenSet:
    access_token: str
    expires_in: int
    scopes: list[str]
    refresh_token: str | None

    def __repr__(self) -> str:  # never print tokens
        return f"TokenSet(scopes={self.scopes}, expires_in={self.expires_in}, refresh_token={'set' if self.refresh_token else None})"


@dataclass
class GoogleApi:
    transport: GoogleTransport
    client_id: str | None
    client_secret: str | None

    def _call(self, method: str, url: str, **kw: Any):
        try:
            return self.transport.request(method, url, **kw)
        except TransportDisabled as e:
            raise GoogleApiError("TRANSPORT_DISABLED", None, str(e)) from None
        except TransportError:
            raise GoogleApiError("UNKNOWN_OUTCOME", None, "network failure: the outcome is unknown") from None

    def _client(self) -> dict[str, str]:
        if not self.client_id:
            raise GoogleApiError("CLIENT_NOT_CONFIGURED", None, "GOOGLE_CLIENT_ID is not configured")
        f = {"client_id": self.client_id}
        if self.client_secret:
            f["client_secret"] = self.client_secret
        return f

    def _tokens(self, form: dict[str, str]) -> TokenSet:
        r = self._call("POST", TOKEN_URL, form={**self._client(), **form})
        body = r.json()
        if r.status != 200:
            raise GoogleApiError(classify(r.status, body), r.status, f"token endpoint refused ({_reason(body)})")
        if not isinstance(body.get("access_token"), str) or not body.get("access_token"):
            raise GoogleApiError("BAD_RESPONSE", r.status, "token response without access_token")
        return TokenSet(access_token=body["access_token"], expires_in=int(body.get("expires_in") or 0),
                        scopes=sorted(set(str(body.get("scope") or "").split())),
                        refresh_token=body.get("refresh_token") or None)

    def exchange_code(self, *, code: str, verifier: str, redirect_uri: str) -> TokenSet:
        return self._tokens({"grant_type": "authorization_code", "code": code, "code_verifier": verifier,
                             "redirect_uri": redirect_uri})

    def refresh(self, refresh_token: str) -> TokenSet:
        return self._tokens({"grant_type": "refresh_token", "refresh_token": refresh_token})

    def revoke(self, token: str) -> bool:
        r = self._call("POST", REVOKE_URL, form={"token": token})
        return r.status == 200

    # ---- Data API ----------------------------------------------------------------------------------------
    @staticmethod
    def _bearer(access_token: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {access_token}"}

    def _json(self, method: str, url: str, access_token: str, **kw: Any) -> dict[str, Any]:
        r = self._call(method, url, headers={**self._bearer(access_token), **kw.pop("headers", {})}, **kw)
        body = r.json()
        if not 200 <= r.status < 300:
            raise GoogleApiError(classify(r.status, body), r.status, f"{method} {url.rsplit('/', 1)[-1]} refused "
                                 f"({_reason(body)})", asked_pause(r.header("Retry-After")))
        return body if isinstance(body, dict) else {}

    def my_channels(self, access_token: str) -> list[dict[str, Any]]:
        b = self._json("GET", f"{API}/channels", access_token, params={"part": "snippet", "mine": "true"})
        return [{"id": i.get("id"), "title": (i.get("snippet") or {}).get("title")} for i in b.get("items") or []
                if isinstance(i, dict)]

    def videos(self, access_token: str, video_ids: list[str]) -> list[dict[str, Any]]:
        b = self._json("GET", f"{API}/videos", access_token,
                       params={"part": "snippet,status,processingDetails", "id": ",".join(video_ids)})
        return [i for i in b.get("items") or [] if isinstance(i, dict)]

    def set_thumbnail(self, access_token: str, video_id: str, image: bytes, mime: str) -> dict[str, Any]:
        return self._json("POST", f"{UPLOAD}/thumbnails/set", access_token, params={"videoId": video_id},
                          headers={"Content-Type": mime}, body=image)

    def insert_caption(self, access_token: str, video_id: str, language: str, name: str, track: bytes) -> dict[str, Any]:
        """One caption track, as the documented multipart upload (JSON snippet + the subtitle file)."""
        meta = json.dumps({"snippet": {"videoId": video_id, "language": language, "name": name, "isDraft": False}})
        while (mark := secrets.token_hex(16).encode()) in track:  # pragma: no cover - 128 random bits
            pass
        body = (b"--" + mark + b"\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n" + meta.encode("utf-8")
                + b"\r\n--" + mark + b"\r\nContent-Type: application/octet-stream\r\n\r\n" + track
                + b"\r\n--" + mark + b"--\r\n")
        return self._json("POST", f"{UPLOAD}/captions", access_token,
                          params={"uploadType": "multipart", "part": "snippet"},
                          headers={"Content-Type": f"multipart/related; boundary={mark.decode()}"}, body=body)


__all__ = ["GoogleApi", "GoogleApiError", "TokenSet", "classify", "TOKEN_URL", "REVOKE_URL", "API", "UPLOAD",
           "ANALYTICS", "REPORTING"]
