"""HTTP transport interface for every Google call (Mission 39 lane YT; sandbox, pre-T00).

All OAuth, Data API, Analytics API and Reporting API traffic goes through ``GoogleTransport.request``. Two
implementations exist:

* ``MockGoogleTransport`` (``mock_transport.py``): an in-memory simulation of the documented protocol. Default
  everywhere; every result it produces is ``synthetic``.
* ``RealGoogleTransport`` (here): stdlib ``urllib`` HTTPS client, **disabled by default**. ``request`` refuses
  (``TRANSPORT_DISABLED``) unless ``real_transport_allowed`` holds at call time: ``BN_YOUTUBE_REAL_TRANSPORT=1`` AND
  ``BN_PROVIDER_REAL_ENABLED=1`` AND ``BN_ENV`` is not ``test`` AND the process is not running under pytest. Hosts
  are restricted to the documented Google endpoints. Live *publishing* is still refused by the publish gate even if
  this transport were ever enabled (it can at most perform OAuth / read calls once the owner authorizes that).
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol
from urllib.parse import urlencode, urlsplit

ALLOWED_HOSTS = frozenset({"oauth2.googleapis.com", "www.googleapis.com", "youtube.googleapis.com",
                           "youtubeanalytics.googleapis.com", "youtubereporting.googleapis.com"})


class TransportDisabled(RuntimeError):
    code = "TRANSPORT_DISABLED"


class TransportError(RuntimeError):
    """Network-level failure: the request may or may not have reached Google (side effect UNKNOWN)."""

    code = "TRANSPORT_ERROR"


@dataclass
class TransportResponse:
    status: int
    headers: dict[str, str] = field(default_factory=dict)
    body: bytes = b""

    def json(self) -> Any:
        try:
            return json.loads(self.body.decode("utf-8")) if self.body else {}
        except (UnicodeDecodeError, json.JSONDecodeError):
            return {}

    def header(self, name: str) -> str | None:
        n = name.lower()
        return next((v for k, v in self.headers.items() if k.lower() == n), None)


class GoogleTransport(Protocol):
    name: str
    synthetic: bool

    def request(self, method: str, url: str, *, headers: Mapping[str, str] | None = None,
                params: Mapping[str, Any] | None = None, form: Mapping[str, str] | None = None,
                json_body: Any = None, body: bytes | None = None, timeout_s: float = 60.0) -> TransportResponse: ...


def real_transport_allowed(flag: bool, environ: Mapping[str, str] | None = None) -> tuple[bool, str]:
    env = os.environ if environ is None else environ
    if not flag:
        return False, "BN_YOUTUBE_REAL_TRANSPORT is not 1"
    if env.get("BN_PROVIDER_REAL_ENABLED") != "1":
        return False, "BN_PROVIDER_REAL_ENABLED is not 1"
    if env.get("BN_ENV", "development") == "test" or "PYTEST_CURRENT_TEST" in env:
        return False, "the real Google transport is never used under test"
    return True, "allowed"


class RealGoogleTransport:
    """Real HTTPS transport. Refuses unless explicitly enabled (see module doc). Never logs bodies or headers."""

    name = "real"
    synthetic = False

    def __init__(self, flag: bool, environ: Mapping[str, str] | None = None):
        self._flag = flag
        self._environ = environ

    def request(self, method: str, url: str, *, headers: Mapping[str, str] | None = None,
                params: Mapping[str, Any] | None = None, form: Mapping[str, str] | None = None,
                json_body: Any = None, body: bytes | None = None, timeout_s: float = 60.0) -> TransportResponse:
        ok, why = real_transport_allowed(self._flag, self._environ)
        if not ok:
            raise TransportDisabled(f"real Google transport disabled: {why}; nothing was sent")
        u = urlsplit(url)
        if u.scheme != "https" or u.hostname not in ALLOWED_HOSTS or u.username or u.password:
            raise TransportDisabled("host is not an allowlisted Google API endpoint; nothing was sent")
        if params:
            url = f"{url}{'&' if u.query else '?'}{urlencode(params, doseq=True)}"
        hdrs = dict(headers or {})
        data = body
        if form is not None:
            data = urlencode(form).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/x-www-form-urlencoded")
        elif json_body is not None:
            data = json.dumps(json_body).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json; charset=UTF-8")
        req = urllib.request.Request(url, data=data, method=method, headers=hdrs)
        try:  # pragma: no cover - never executed in this sandbox (disabled; no network under test)
            with urllib.request.urlopen(req, timeout=timeout_s) as resp:  # noqa: S310 - https + host allowlist
                return TransportResponse(resp.status, dict(resp.headers.items()), resp.read())
        except urllib.error.HTTPError as e:  # pragma: no cover
            return TransportResponse(e.code, dict(e.headers.items()) if e.headers else {}, e.read() or b"")
        except (urllib.error.URLError, TimeoutError, OSError) as e:  # pragma: no cover
            raise TransportError(f"network failure ({type(e).__name__})") from None


__all__ = ["GoogleTransport", "TransportResponse", "TransportDisabled", "TransportError", "RealGoogleTransport",
           "real_transport_allowed", "ALLOWED_HOSTS"]
