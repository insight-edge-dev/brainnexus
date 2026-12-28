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
* ``ConnectOnlyTransport`` (here, Mission 45, PROPOSED): connecting a channel on a server while publishing stays off. It
  knows four requests and refuses everything else: exchange or renew a grant, end it, and ask which channel it belongs to.
  Off unless ``BN_YOUTUBE_CONNECT_ENABLED=1`` in staging or production. It does not need, and does not open,
  ``BN_PROVIDER_REAL_ENABLED``: no paid provider is involved.
"""

from __future__ import annotations

import http.client
import json
import os
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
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


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect is an answer, never followed: urllib would send the access token on to whatever host it names."""

    def redirect_request(self, *_a: Any, **_k: Any) -> None:
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def exchange(method: str, url: str, *, headers: Mapping[str, str] | None = None, params: Mapping[str, Any] | None = None,
             form: Mapping[str, str] | None = None, json_body: Any = None, body: bytes | None = None,
             timeout_s: float = 60.0) -> TransportResponse:
    """One HTTP request. Any answer is returned as it is; no (complete) answer is ``TransportError``: outcome unknown.
    The caller has checked the address. Also used by the tests against a local server, so the same bytes are tested."""
    if params:
        url = f"{url}{'&' if urlsplit(url).query else '?'}{urlencode(params, doseq=True)}"
    hdrs, data = dict(headers or {}), body
    if form is not None:
        data = urlencode(form).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/x-www-form-urlencoded")
    elif json_body is not None:
        data = json.dumps(json_body).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json; charset=UTF-8")
    req = urllib.request.Request(url, data=data, method=method, headers=hdrs)
    try:
        with _OPENER.open(req, timeout=timeout_s) as resp:  # noqa: S310 - the caller has checked scheme and host
            return TransportResponse(resp.status, dict(resp.headers.items()), resp.read())
    except urllib.error.HTTPError as e:
        try:
            answer = e.read() or b""
        except (OSError, http.client.HTTPException):
            answer = b""
        return TransportResponse(e.code, dict(e.headers.items()) if e.headers else {}, answer)
    except (OSError, http.client.HTTPException) as e:  # URLError and TimeoutError are OSError; a cut answer is not
        raise TransportError(f"network failure ({type(e).__name__})") from None


def real_transport_allowed(flag: bool, environ: Mapping[str, str] | None = None) -> tuple[bool, str]:
    env = os.environ if environ is None else environ
    if not flag:
        return False, "BN_YOUTUBE_REAL_TRANSPORT is not 1"
    if env.get("BN_PROVIDER_REAL_ENABLED") != "1":
        return False, "BN_PROVIDER_REAL_ENABLED is not 1"
    if env.get("BN_ENV", "development") == "test" or "PYTEST_CURRENT_TEST" in env:
        return False, "the real Google transport is never used under test"
    return True, "allowed"


def connect_allowed(flag: bool, environ: Mapping[str, str] | None = None) -> tuple[bool, str]:
    from brain_nexus.config.environment import DEPLOYED, canonical_env

    env = os.environ if environ is None else environ
    if not flag:
        return False, "BN_YOUTUBE_CONNECT_ENABLED is not 1"
    if canonical_env(env.get("BN_ENV")) not in DEPLOYED:
        return False, "channels are connected only on a staging or production server"
    return True, "allowed"


Record = Callable[[str, str], tuple[str, str] | None]  # ``core.connector_records.asker``: None = the approved record allows it


def _record_says(record: Record | None, method: str, url: str) -> str | None:
    """Why the approved record of the connector does not allow this request (Mission 46, T07). Giving access back is always possible."""
    if url == "https://oauth2.googleapis.com/revoke":
        return None
    if record is None:
        return "nobody said which approved record allows this connector"
    no = record("youtube", "read" if method == "GET" or url == "https://oauth2.googleapis.com/token" else "send")
    return no and no[1]


CONNECT_GRANTS = frozenset({"authorization_code", "refresh_token"})


def _connects(method: str, url: str, params: Mapping[str, Any], form: Mapping[str, str], extra: bool) -> bool:
    """Whether this request only connects a channel. Exact addresses: no upload, no change, no list of videos."""
    if extra or (method == "POST" and params):
        return False
    if (method, url) == ("POST", "https://oauth2.googleapis.com/token"):
        return form.get("grant_type") in CONNECT_GRANTS
    if (method, url) == ("POST", "https://oauth2.googleapis.com/revoke"):
        return set(form) == {"token"}
    return (method, url) == ("GET", "https://www.googleapis.com/youtube/v3/channels") and not form and params.get("mine") == "true"


class ConnectOnlyTransport:
    """The real Google endpoints for connecting a channel, and for nothing else. ``send`` is the way out: a test gives its own;
    the real one is never used under test."""

    name = "connect-only"
    synthetic = False

    def __init__(self, flag: bool, environ: Mapping[str, str] | None = None, send: Any = exchange, record: Record | None = None):
        self._flag, self._environ, self._send, self._record = flag, environ, send, record

    def request(self, method: str, url: str, *, headers: Mapping[str, str] | None = None,
                params: Mapping[str, Any] | None = None, form: Mapping[str, str] | None = None,
                json_body: Any = None, body: bytes | None = None, timeout_s: float = 60.0) -> TransportResponse:
        ok, why = connect_allowed(self._flag, self._environ)
        if ok and self._send is exchange and "PYTEST_CURRENT_TEST" in os.environ:
            ok, why = False, "the real Google transport is never used under test"
        if not ok:
            raise TransportDisabled(f"connecting a channel is disabled: {why}; nothing was sent")
        if not _connects(method, url, params or {}, form or {}, json_body is not None or body is not None):
            raise TransportDisabled("this server may only connect a channel; publishing and reading results are off; nothing was sent")
        if (no := _record_says(self._record, method, url)) is not None:
            raise TransportDisabled(f"connecting a channel is refused: {no}; nothing was sent")
        return self._send(method, url, headers=headers, params=params, form=form, timeout_s=timeout_s)


class RealGoogleTransport:
    """Real HTTPS transport. Refuses unless explicitly enabled (see module doc). Never logs bodies or headers."""

    name = "real"
    synthetic = False

    def __init__(self, flag: bool, environ: Mapping[str, str] | None = None, record: Record | None = None):
        self._flag = flag
        self._environ = environ
        self._record = record

    def request(self, method: str, url: str, *, headers: Mapping[str, str] | None = None,
                params: Mapping[str, Any] | None = None, form: Mapping[str, str] | None = None,
                json_body: Any = None, body: bytes | None = None, timeout_s: float = 60.0) -> TransportResponse:
        ok, why = real_transport_allowed(self._flag, self._environ)
        if not ok:
            raise TransportDisabled(f"real Google transport disabled: {why}; nothing was sent")
        u = urlsplit(url)
        if u.scheme != "https" or u.hostname not in ALLOWED_HOSTS or u.username or u.password:
            raise TransportDisabled("host is not an allowlisted Google API endpoint; nothing was sent")
        if (no := _record_says(self._record, method, url)) is not None:
            raise TransportDisabled(f"YouTube is refused: {no}; nothing was sent")
        return exchange(method, url, headers=headers, params=params, form=form, json_body=json_body, body=body,
                        timeout_s=timeout_s)  # pragma: no cover - never real under test


__all__ = ["GoogleTransport", "TransportResponse", "TransportDisabled", "TransportError", "RealGoogleTransport",
           "ConnectOnlyTransport", "connect_allowed", "real_transport_allowed", "exchange", "ALLOWED_HOSTS"]
