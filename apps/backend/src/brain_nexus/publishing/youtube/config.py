"""YouTube integration configuration (Mission 39 lane YT; sandbox, pre-T00).

Typed, read from the environment layer (``config.environment``: runtime env > gitignored ``.env`` in development).
Secrets are read only at the moment they are needed (``secret()``) and are never stored on this object, logged,
returned or put into an exception message. Readiness reports **presence only**.

Non-secret settings:

* ``GOOGLE_PROJECT_ID`` (owner reported ``brain-nexus-production``), ``GOOGLE_REDIRECT_URI`` (the registered OAuth
  redirect URI), ``BN_YOUTUBE_REDIRECT_URIS`` (optional comma-separated extra allowlisted redirect URIs, e.g. a
  loopback URI for local development). A redirect URI that is not in the allowlist is refused.
* ``BN_YOUTUBE_REAL_TRANSPORT`` (default ``0``): the real Google HTTP transport is refused unless this is ``1`` AND
  ``BN_PROVIDER_REAL_ENABLED=1`` AND the process is not under test. Even then live publishing stays OFF at the gate.
* ``BN_YOUTUBE_CONNECT_ENABLED`` (default ``0``; Mission 45, PROPOSED): on a staging or production server a person may connect
  a real channel, and nothing else reaches Google (``transport.ConnectOnlyTransport``). Publishing stays OFF.
* ``BN_YOUTUBE_PUBLISH_ENABLED`` (default ``0``; Mission 47, PROPOSED): on a staging or production server the publisher worker may upload
  what people released (``publishing.live_upload``). The switch alone opens nothing.
* ``BN_YOUTUBE_UPLOAD_CHUNK_BYTES`` (default 8 MiB; must be a multiple of 256 KiB, per the resumable-upload guide).
* ``BN_YOUTUBE_DAILY_UNITS`` / ``BN_YOUTUBE_DAILY_UPLOADS``: the project's quota if the owner has a value other than
  the documented defaults (10,000 units / 100 uploads); the source is then ``OWNER_CONFIGURED``.
* ``BN_YOUTUBE_TOKEN_KEY_ID``: label of the token-encryption key (rotation bookkeeping).

Secrets (names only here): ``GOOGLE_CLIENT_ID`` (not secret by Google's definition but treated as configuration that
is never echoed), ``GOOGLE_CLIENT_SECRET``, ``YOUTUBE_API_KEY`` (not used for any authorized call: OAuth is required
for uploads and owner analytics), ``BN_YOUTUBE_TOKEN_KEY`` (64 hex chars = 32 bytes AES-256 key for the token vault).
"""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass, field

from brain_nexus.publishing.platforms import oauth as prepared_oauth

SECRET_NAMES = ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "YOUTUBE_API_KEY", "BN_YOUTUBE_TOKEN_KEY")
NONSECRET_NAMES = ("GOOGLE_PROJECT_ID", "GOOGLE_REDIRECT_URI", "BN_YOUTUBE_REDIRECT_URIS", "BN_YOUTUBE_REAL_TRANSPORT",
                   "BN_YOUTUBE_CONNECT_ENABLED", "BN_YOUTUBE_PUBLISH_ENABLED", "BN_YOUTUBE_UPLOAD_CHUNK_BYTES", "BN_YOUTUBE_DAILY_UNITS",
                   "BN_YOUTUBE_DAILY_UPLOADS", "BN_YOUTUBE_TOKEN_KEY_ID")
CHUNK_QUANTUM = 256 * 1024  # https://developers.google.com/youtube/v3/guides/using_resumable_upload_protocol
DEFAULT_CHUNK = 32 * CHUNK_QUANTUM  # 8 MiB


class YouTubeConfigError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


def _default_get() -> Callable[[str], str | None]:
    from brain_nexus.connectors import app_secrets  # what a Super Admin entered on the page counts first (Mission 47, PROPOSED ADR-0085)

    try:
        from brain_nexus.config.environment import bootstrap_environment

        src = bootstrap_environment()
        return lambda k: app_secrets.value(k, lambda: src.get(k) or os.environ.get(k))
    except Exception:  # noqa: BLE001 - configuration errors surface through load_settings, not here
        return lambda k: app_secrets.value(k, lambda: os.environ.get(k))


@dataclass(frozen=True)
class YouTubeConfig:
    project_id: str | None
    redirect_uris: tuple[str, ...]
    real_transport_flag: bool
    chunk_bytes: int
    daily_units: int
    daily_uploads: int
    quota_source: str
    token_key_id: str
    connect_flag: bool = False
    publish_flag: bool = False
    _get: Callable[[str], str | None] = field(repr=False, compare=False, default=lambda k: None)

    # ---- secrets: read on demand, never stored -------------------------------------------------------------
    def secret(self, name: str) -> str | None:
        if name not in SECRET_NAMES:
            raise KeyError(name)
        v = self._get(name)
        return v if v else None

    def present(self, name: str) -> bool:
        return bool(self._get(name))

    def token_key(self) -> bytes:
        raw = self.secret("BN_YOUTUBE_TOKEN_KEY")
        if not raw:
            raise YouTubeConfigError("TOKEN_KEY_MISSING", "BN_YOUTUBE_TOKEN_KEY is not set: tokens cannot be stored")
        try:
            key = bytes.fromhex(raw)
        except ValueError:
            raise YouTubeConfigError("TOKEN_KEY_INVALID", "BN_YOUTUBE_TOKEN_KEY must be 64 hex characters") from None
        if len(key) != 32:
            raise YouTubeConfigError("TOKEN_KEY_INVALID", "BN_YOUTUBE_TOKEN_KEY must be 32 bytes (64 hex characters)")
        return key

    def check_redirect(self, uri: str) -> str:
        """Exact-match allowlist + the prepared module's shape rules (https, or http loopback with a port)."""
        try:
            prepared_oauth.validate_redirect_uri(uri)
        except prepared_oauth.OAuthError as e:
            raise YouTubeConfigError(e.code, e.message) from None
        if uri not in self.redirect_uris:
            raise YouTubeConfigError("REDIRECT_URI_NOT_ALLOWLISTED",
                                     "redirect URI is not in the configured allowlist (GOOGLE_REDIRECT_URI / "
                                     "BN_YOUTUBE_REDIRECT_URIS)")
        return uri

    def readiness(self) -> dict:
        """Presence-only readiness. NOT_READY reasons are names, never values."""
        reasons = []
        for name in ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET"):
            if not self.present(name):
                reasons.append({"code": f"{name}_ABSENT", "detail": f"{name} is not configured"})
        if not self.redirect_uris:
            reasons.append({"code": "GOOGLE_REDIRECT_URI_ABSENT", "detail": "no allowlisted OAuth redirect URI"})
        if not self.present("BN_YOUTUBE_TOKEN_KEY"):
            reasons.append({"code": "BN_YOUTUBE_TOKEN_KEY_ABSENT",
                            "detail": "token-encryption key not configured: refresh tokens cannot be stored"})
        project = self._get("GOOGLE_PROJECT_ID") or self.project_id
        if not project:
            reasons.append({"code": "GOOGLE_PROJECT_ID_ABSENT", "detail": "Google Cloud project id not configured"})
        return {
            "status": "READY_FOR_SANDBOX" if not reasons else "NOT_READY",
            "project_id_configured": bool(project),
            "project_id": project,  # non-secret identifier
            "credentials": {n: ("present" if self.present(n) else "absent") for n in SECRET_NAMES},
            "redirect_uris": list(self.redirect_uris),
            "real_transport_flag": self.real_transport_flag,
            "connect_enabled": self.connect_flag,  # only the connection of a channel; never publishing
            "publish_enabled": self.publish_flag,  # the switch only; what is missing: publishing.live_upload
            "real_transport_usable": False,  # decided by transport.real_transport_allowed at call time; live OFF
            "quota": {"daily_units": self.daily_units, "daily_uploads": self.daily_uploads,
                      "source": self.quota_source},
            "chunk_bytes": self.chunk_bytes,
            "reasons": reasons,
            "owner_actions_pending": ["OAuth consent screen + test users", "OAuth client (Web) with the redirect URI",
                                      "enable YouTube Data API v3 / Analytics API / Reporting API (reported enabled; "
                                      "unverified here)", "app verification for sensitive scopes",
                                      "named human GO before any live upload (T47/T50/T51)"],
        }


def _int(get: Callable[[str], str | None], name: str, default: int, lo: int, hi: int) -> int:
    raw = (get(name) or "").strip()
    if not raw:
        return default
    if not raw.isdigit() or not lo <= int(raw) <= hi:
        raise YouTubeConfigError("CONFIG_INVALID", f"{name} must be an integer between {lo} and {hi}")
    return int(raw)


def load_youtube_config(get: Callable[[str], str | None] | None = None) -> YouTubeConfig:
    get = get or _default_get()
    uris: list[str] = []
    for u in [get("GOOGLE_REDIRECT_URI") or ""] + (get("BN_YOUTUBE_REDIRECT_URIS") or "").split(","):
        u = u.strip()
        if u and u not in uris:
            uris.append(u)
    chunk = _int(get, "BN_YOUTUBE_UPLOAD_CHUNK_BYTES", DEFAULT_CHUNK, CHUNK_QUANTUM, 1024 * CHUNK_QUANTUM)
    if chunk % CHUNK_QUANTUM:
        raise YouTubeConfigError("CONFIG_INVALID", "BN_YOUTUBE_UPLOAD_CHUNK_BYTES must be a multiple of 262144")
    units = _int(get, "BN_YOUTUBE_DAILY_UNITS", 10_000, 1, 10_000_000)
    uploads = _int(get, "BN_YOUTUBE_DAILY_UPLOADS", 100, 1, 100_000)
    owner = bool(get("BN_YOUTUBE_DAILY_UNITS") or get("BN_YOUTUBE_DAILY_UPLOADS"))
    return YouTubeConfig(
        project_id=(get("GOOGLE_PROJECT_ID") or "").strip() or None, redirect_uris=tuple(uris),
        real_transport_flag=(get("BN_YOUTUBE_REAL_TRANSPORT") or "0").strip() == "1", chunk_bytes=chunk,
        daily_units=units, daily_uploads=uploads, quota_source="OWNER_CONFIGURED" if owner else "DOCUMENTED_DEFAULT",
        connect_flag=(get("BN_YOUTUBE_CONNECT_ENABLED") or "0").strip() == "1",
        publish_flag=(get("BN_YOUTUBE_PUBLISH_ENABLED") or "0").strip() == "1",
        token_key_id=(get("BN_YOUTUBE_TOKEN_KEY_ID") or "yt-token-k1").strip()[:64], _get=get)


__all__ = ["YouTubeConfig", "YouTubeConfigError", "load_youtube_config", "SECRET_NAMES", "NONSECRET_NAMES",
           "CHUNK_QUANTUM"]
