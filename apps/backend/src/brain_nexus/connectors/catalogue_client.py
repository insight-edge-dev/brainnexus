"""Free reading of the provider catalogues from the backend (Avatar & Voice Studio, operator-approved, beyond RC4).

One narrow client, separate from the generation adapters: it knows five documented addresses, sends only ``GET`` without a
body, and has no way to name another method, path or host. A generation, an upload or a change of the account cannot be
expressed with it. It is built only while a named human Super Admin has the switch on (``media.studio_catalogue``), and only
in development mode. ``fetch_preview`` reads one preview file from the provider's own file host: fixed hosts, no provider
key, no redirect, a size limit, and the bytes must be what they are said to be.

Documented addresses (read 2026-12-25): HeyGen ``GET /v3/avatars/looks`` and ``/v3/avatars/looks/{id}``; ElevenLabs
``GET /v2/voices``, ``GET /v1/voices/{id}``, ``GET /v1/user/subscription`` (plan and credits only), ``GET /v1/models`` and
``GET /v1/shared-voices`` (the public Voice Library; adding one of its voices is another module, ``library_voice_add``).

A request that got no answer, or a 5xx one, is sent again up to three times with growing pauses: these are free reads
without any effect. After that the reading stops with its reason and can go on from the page it had reached.
"""

from __future__ import annotations

import json
import re
import threading
import time
from collections.abc import Callable, Mapping
from typing import Any
from urllib.parse import quote, urlencode, urlsplit

from brain_nexus.connectors.adapters.elevenlabs_adapter import ModelInfo, Plan, models_of, plan_of
from brain_nexus.connectors.adapters.heygen_adapter import HttpResponse, StdlibTransport, Transport, TransportError
from brain_nexus.connectors.provider_types import ProviderError

BASE = {"heygen": "https://api.heygen.com", "elevenlabs": "https://api.elevenlabs.io"}
KEY_NAME = {"heygen": "HEYGEN_API_KEY", "elevenlabs": "ELEVENLABS_API_KEY"}
KEY_HEADER = {"heygen": "X-Api-Key", "elevenlabs": "xi-api-key"}
_ONE = r"[A-Za-z0-9_-]{1,128}"
PATHS = {"heygen": re.compile(rf"/v3/avatars/looks(/{_ONE})?"),
         "elevenlabs": re.compile(rf"/v2/voices|/v1/voices/{_ONE}|/v1/user/subscription|/v1/models|/v1/shared-voices")}
QUERY = frozenset({"limit", "token", "page_size", "include_total_count", "next_page_token"})
SHARED = frozenset({"page_size", "page", "search", "category", "gender", "age", "accent", "language", "use_cases",
                    "min_notice_period_days", "sort"})
PAGE = {"heygen": 50, "elevenlabs": 100}
MAX_PAGES = 400
RETRIES = 3
PAUSE_S = (2.0, 6.0, 15.0)  # before the 2nd, 3rd and 4th try
MIN_GAP_S = 0.35            # between two requests to one provider, for the whole process
MAX_ANSWER = 8 * 1024 * 1024

# where the previews are: (host, path prefix); a leading dot also covers the hosts below it
PREVIEW_HOSTS = {"heygen": ((".heygen.ai", "/"), (".heygen.com", "/")),
                 "elevenlabs": (("storage.googleapis.com", "/eleven-public-prod/"), (".elevenlabs.io", "/"))}
MAX_PREVIEW = {"image": 10 * 1024 * 1024, "audio": 15 * 1024 * 1024, "video": 60 * 1024 * 1024}


class CatalogueError(Exception):
    def __init__(self, code: str, message: str, *, http_status: int | None = None, retry_after_s: float | None = None):
        super().__init__(f"{code}: {message}")
        self.code, self.message, self.http_status, self.retry_after_s = code, message, http_status, retry_after_s


class _Pace:
    """At most one request per ``MIN_GAP_S`` and provider in this process."""

    def __init__(self) -> None:
        self._lock, self._next = threading.Lock(), {}

    def wait(self, provider: str, sleep: Callable[[float], None], clock: Callable[[], float]) -> None:
        with self._lock:
            at = max(clock(), self._next.get(provider, 0.0))
            self._next[provider] = at + MIN_GAP_S
        if (d := at - clock()) > 0:
            sleep(d)


_PACE = _Pace()


class CatalogueClient:
    """Reads one provider's list or one entry of it."""

    def __init__(self, provider: str, environ: Mapping[str, str], *, transport: Transport | None = None,
                 sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic):
        if provider not in BASE:
            raise ValueError("unknown provider")
        key = environ.get(KEY_NAME[provider]) or ""
        self.provider, self.configured = provider, bool(key)
        self._transport, self._sleep, self._clock = transport or StdlibTransport(), sleep, clock
        self._headers = lambda: {KEY_HEADER[provider]: key, "Accept": "application/json"}

    def __repr__(self) -> str:
        return f"CatalogueClient({self.provider!r}, configured={self.configured})"

    def _get(self, path: str, **query: Any) -> dict[str, Any]:
        obj = self._ask(path, query)
        if not isinstance(obj, dict):
            raise CatalogueError("ANSWER_NOT_READABLE", "the provider's answer is not the documented one")
        return obj

    def _ask(self, path: str, query: Mapping[str, Any]) -> Any:
        """The only way out: a documented catalogue address, by ``GET``."""
        if not PATHS[self.provider].fullmatch(path) or set(query) - (SHARED if path == "/v1/shared-voices" else QUERY):
            raise CatalogueError("ADDRESS_NOT_ALLOWED", "this client only reads the provider's catalogue")
        if not self.configured:
            raise CatalogueError("KEY_NOT_CONFIGURED", f"{KEY_NAME[self.provider]} is not set")
        q = urlencode({k: v for k, v in query.items() if v is not None})
        for turn in range(RETRIES + 1):
            _PACE.wait(self.provider, self._sleep, self._clock)
            try:
                r = self._transport.request("GET", BASE[self.provider] + path + (f"?{q}" if q else ""),
                                            headers=self._headers(), body=None, connect_timeout_s=5.0,
                                            read_timeout_s=30.0, max_bytes=MAX_ANSWER)
            except TransportError as e:
                if turn < RETRIES and "size bound" not in str(e):
                    self._sleep(PAUSE_S[turn])
                    continue
                raise CatalogueError("PROVIDER_NOT_REACHED", f"the provider did not answer ({e.phase}), tried "
                                     f"{turn + 1} time(s)") from None
            if turn < RETRIES and (r.status == 429 or r.status >= 500):
                self._sleep(min(_retry_after(r), 60.0) if r.status == 429 else PAUSE_S[turn])
                continue
            break
        if r.status != 200:
            code = {401: "KEY_REJECTED", 403: "NOT_PERMITTED", 404: "NOT_FOUND", 429: "RATE_LIMITED"}.get(
                r.status, "NOT_FOUND" if b"voice_not_found" in r.body[:4000] else "PROVIDER_ERROR")
            raise CatalogueError(code, f"the provider answered with HTTP {r.status}", http_status=r.status)
        try:
            return json.loads(r.body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise CatalogueError("ANSWER_NOT_READABLE", "the provider's answer is not the documented one") from None

    def one(self, person_id: str) -> dict[str, Any]:
        """One look or voice as the provider sends it now (with a fresh preview address)."""
        if not re.fullmatch(_ONE, person_id):
            raise CatalogueError("ADDRESS_NOT_ALLOWED", "not a provider id")
        root = "/v3/avatars/looks/" if self.provider == "heygen" else "/v1/voices/"
        obj = self._get(root + quote(person_id, safe=""))
        data = obj.get("data") if self.provider == "heygen" else obj
        if not isinstance(data, dict) or data.get("id" if self.provider == "heygen" else "voice_id") != person_id:
            raise CatalogueError("ANSWER_NOT_READABLE", "the answer is not about this entry")
        return data

    def pages(self, stop: Callable[[], bool] = lambda: False, *, token: str | None = None):
        """``(rows, is this the last page, where the next page starts)``, at most ``MAX_PAGES``. ``token``: go on from there."""
        for _ in range(MAX_PAGES):
            if stop():
                return
            if self.provider == "heygen":
                obj = self._get("/v3/avatars/looks", limit=PAGE["heygen"], token=token)
                rows, token = obj.get("data"), obj.get("next_token")
            else:
                obj = self._get("/v2/voices", page_size=PAGE["elevenlabs"], include_total_count="false",
                                next_page_token=token)
                rows, token = obj.get("voices"), obj.get("next_page_token")
            if not isinstance(rows, list):
                raise CatalogueError("ANSWER_NOT_READABLE", "the list has an unexpected shape")
            token = token if isinstance(token, str) and 0 < len(token) <= 4000 else None
            more = obj.get("has_more") is True or token is not None and obj.get("has_more") is not False
            if more and token is None:  # the list goes on, but the provider does not say where
                raise CatalogueError("ANSWER_NOT_READABLE", "the list goes on, but its next page is not named")
            yield [r for r in rows if isinstance(r, dict)], not more, token if more else None
            if not more:
                return

    def plan(self) -> Plan:
        """Plan, status and credits of the ElevenLabs account; nothing else of the answer is kept."""
        return plan_of(self._get("/v1/user/subscription"))

    def models(self) -> list[ModelInfo]:
        try:
            return models_of(self._ask("/v1/models", {}))
        except ProviderError:
            raise CatalogueError("ANSWER_NOT_READABLE", "the model list has an unexpected shape") from None

    def shared_voices(self, *, page: int = 0, page_size: int = 30, **wish: Any) -> tuple[list[dict[str, Any]], bool, int | None]:
        """(rows, does the list go on, how many there are) of one page of the public Voice Library."""
        obj = self._get("/v1/shared-voices", page=page, page_size=page_size, **wish)
        rows = obj.get("voices")
        if not isinstance(rows, list):
            raise CatalogueError("ANSWER_NOT_READABLE", "the list has an unexpected shape")
        n = obj.get("total_count")
        return [r for r in rows if isinstance(r, dict)], obj.get("has_more") is True, n if isinstance(n, int) and n >= 0 else None


def _retry_after(r: HttpResponse) -> float:
    try:
        return max(1.0, float(r.headers.get("retry-after", "5")))
    except ValueError:
        return 5.0


# ---- previews --------------------------------------------------------------------------------------------------------
def preview_allowed(provider: str, url: Any) -> bool:
    """https, the standard port, no user name in the address, and one of the provider's own file hosts."""
    if not isinstance(url, str) or len(url) > 2000 or not url.isascii() or any(c in url for c in " \\\"'<>\r\n\t"):
        return False
    try:
        u = urlsplit(url)
        port = u.port
    except ValueError:
        return False
    host = (u.hostname or "").lower()
    if u.scheme != "https" or port not in (None, 443) or u.username or u.password or ".." in u.path or \
            host.startswith("api."):  # files only, never the provider's own API
        return False
    return any((host.endswith(h) or host == h[1:] if h.startswith(".") else host == h) and u.path.startswith(p)
               for h, p in PREVIEW_HOSTS.get(provider, ()))


def sniff(data: bytes) -> str | None:
    """What the bytes are, whatever the server calls them. Only types a preview can have; never a page or a script."""
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if data[4:8] == b"ftyp":
        return "image/avif" if data[8:12] in (b"avif", b"avis") else "audio/mp4" if data[8:11] == b"M4A" else "video/mp4"
    if data[:4] == b"\x1aE\xdf\xa3":
        return "video/webm"
    if data[:3] == b"ID3" or (len(data) > 1 and data[0] == 0xFF and data[1] & 0xE0 == 0xE0):
        return "audio/mpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        return "audio/wav"
    return "audio/ogg" if data[:4] == b"OggS" else None


def fetch_preview(provider: str, part: str, url: str, *, transport: Transport | None = None) -> tuple[bytes, str]:
    """(bytes, media type) of one preview. No provider key is sent."""
    if not preview_allowed(provider, url):
        raise CatalogueError("PREVIEW_HOST_REFUSED", "the preview is not on the provider's own file host")
    try:
        r = (transport or StdlibTransport()).request("GET", url, headers={"Accept": f"{part}/*"}, body=None,
                                                     connect_timeout_s=5.0, read_timeout_s=30.0,
                                                     max_bytes=MAX_PREVIEW[part])
    except TransportError as e:
        if "size bound" in str(e):
            raise CatalogueError("PREVIEW_TOO_LARGE", "the preview file is larger than allowed") from None
        raise CatalogueError("PREVIEW_NOT_REACHED", "the preview could not be loaded") from None
    if r.status in (401, 403, 404, 410):  # a signed address that ran out
        raise CatalogueError("PREVIEW_EXPIRED", "the preview address is no longer valid", http_status=r.status)
    if r.status != 200:  # a redirect is an answer like any other here: it is not followed
        raise CatalogueError("PREVIEW_NOT_REACHED", f"the file host answered with HTTP {r.status}", http_status=r.status)
    if len(r.body) > MAX_PREVIEW[part]:
        raise CatalogueError("PREVIEW_TOO_LARGE", "the preview file is larger than allowed")
    mime = sniff(r.body)
    if mime is None or mime.split("/")[0] != part:
        raise CatalogueError("PREVIEW_WRONG_TYPE", f"the file is not {'an' if part != 'video' else 'a'} {part}")
    return r.body, mime


__all__ = ["CatalogueClient", "CatalogueError", "KEY_NAME", "MAX_PREVIEW", "fetch_preview", "preview_allowed", "sniff"]
