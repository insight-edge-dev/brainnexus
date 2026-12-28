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
* ``PublishingTransport`` (here, Mission 47, PROPOSED): a server with ``BN_YOUTUBE_PUBLISH_ENABLED=1``. It reads the state of uploads and the
  figures of a channel. Only the publisher worker (``this_is_the_worker``) also starts an upload, sends its bytes and adds the cover and the
  captions. Whether a job may be sent is decided by ``publishing.live_upload`` through the gate, never here.
"""

from __future__ import annotations

import http.client
import json
import os
import re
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


_uploads_here = False  # set by the publisher worker's own start only


def this_is_the_worker() -> None:
    """Called by ``workflows.worker_main`` for the role ``publisher``. No other program ever starts an upload on a server."""
    global _uploads_here
    _uploads_here = True


def uploads_here() -> bool:
    return _uploads_here


def publish_allowed(flag: bool, environ: Mapping[str, str] | None = None) -> tuple[bool, str]:
    from brain_nexus.config.environment import DEPLOYED, ConfigError, canonical_env

    env = os.environ if environ is None else environ
    if not flag:
        return False, "BN_YOUTUBE_PUBLISH_ENABLED is not 1"
    try:
        deployed = canonical_env(env.get("BN_ENV")) in DEPLOYED
    except ConfigError:
        deployed = False
    return (True, "allowed") if deployed else (False, "uploads are possible only on a staging or production server")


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


_API, _UPLOAD = "https://www.googleapis.com/youtube/v3", "https://www.googleapis.com/upload/youtube/v3"
_REPORTS, _REPORTING = "https://youtubeanalytics.googleapis.com/v2/reports", "https://youtubereporting.googleapis.com/v1"
_REPORT_FILE = re.compile(re.escape(_REPORTING) + r"/(?:jobs/[A-Za-z0-9_.-]{1,200}/reports|media/[A-Za-z0-9_./?=&%-]{1,1000})")
_STATUS = re.compile(r"bytes \*/\d+")


def _asks(method: str, url: str, params: Mapping[str, Any], headers: Mapping[str, str], body: bytes | None, json_body: Any) -> bool:
    """Whether this request only reads: a video by its number, how far an upload came, the figures of the channel. The Reporting API wants an
    order once before it makes its files; that order changes nothing on the channel."""
    if method == "GET":
        return not body and json_body is None and (url in (f"{_API}/videos", _REPORTS, f"{_REPORTING}/jobs", f"{_REPORTING}/reportTypes")
                                                   or _REPORT_FILE.fullmatch(url) is not None)
    if method == "PUT":
        return _session(url) and not body and _STATUS.fullmatch(headers.get("Content-Range", "")) is not None
    return (method, url) == ("POST", f"{_REPORTING}/jobs") and json_body is not None


def _session(url: str) -> bool:
    """The address Google gave for one upload; the token goes to this place and no other."""
    u = urlsplit(url)
    if (u.scheme, u.netloc) != ("https", "www.googleapis.com"):
        return False
    return u.path == "/upload/youtube/v3/videos" and "upload_id=" in u.query or u.path.startswith("/upload/youtube/v3/videos/")


def _uploads(method: str, url: str, headers: Mapping[str, str], body: bytes | None, json_body: Any) -> bool:
    """The three requests that make a video, and the two that belong to it. No change of another video, no deletion."""
    if method == "PUT":
        return _session(url) and bool(body)
    return method == "POST" and (url == f"{_UPLOAD}/videos" and json_body is not None or
                                 url in (f"{_UPLOAD}/thumbnails/set", f"{_UPLOAD}/captions") and bool(body))


class PublishingTransport:
    """The real Google endpoints for uploads that people released, and for reading what became of them. ``uploads``: this process may send.
    ``send`` as in ``ConnectOnlyTransport``; the real one is never used under test."""

    name = "publishing"
    synthetic = False

    def __init__(self, flag: bool, *, uploads: bool | None = None, connects: bool = False, environ: Mapping[str, str] | None = None,
                 send: Any = exchange, record: Record | None = None):
        self._flag, self._uploads, self._connect_flag, self._environ, self._send, self._record = flag, uploads, connects, environ, send, record

    @property
    def uploads(self) -> bool:
        return uploads_here() if self._uploads is None else self._uploads

    def request(self, method: str, url: str, *, headers: Mapping[str, str] | None = None,
                params: Mapping[str, Any] | None = None, form: Mapping[str, str] | None = None,
                json_body: Any = None, body: bytes | None = None, timeout_s: float = 60.0) -> TransportResponse:
        ok, why = publish_allowed(self._flag, self._environ)
        if ok and self._send is exchange and "PYTEST_CURRENT_TEST" in os.environ:
            ok, why = False, "the real Google transport is never used under test"
        if not ok:
            raise TransportDisabled(f"uploads to YouTube are off: {why}; nothing was sent")
        h, p, f = headers or {}, params or {}, form or {}
        if _connects(method, url, p, f, json_body is not None or body is not None):
            if f.get("grant_type") == "authorization_code" and not connect_allowed(self._connect_flag, self._environ)[0]:
                raise TransportDisabled("connecting a new channel is off on this server; nothing was sent")
        elif f or not (_asks(method, url, p, h, body, json_body) or (self.uploads and _uploads(method, url, h, body, json_body))):
            raise TransportDisabled("this program may not send this to YouTube: only the publisher worker uploads; nothing was sent")
        if (no := _record_says(self._record, method, url)) is not None:
            raise TransportDisabled(f"YouTube is refused: {no}; nothing was sent")
        return self._send(method, url, headers=headers, params=params, form=form, json_body=json_body, body=body, timeout_s=timeout_s)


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
           "ConnectOnlyTransport", "PublishingTransport", "connect_allowed", "publish_allowed", "this_is_the_worker", "uploads_here", "real_transport_allowed", "exchange", "ALLOWED_HOSTS"]
