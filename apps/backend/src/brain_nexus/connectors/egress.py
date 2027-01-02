"""Egress-validating fetcher for source connectors (M38 lane I; QA501-Q08-03, T07; sandbox, pre-T00).

The ONLY sanctioned way for a connector to fetch external content. Nothing here is enabled: real egress needs
``BN_CONNECTOR_EGRESS_ENABLED=1`` (default OFF) *and* a non-empty allowlist entry for the connector (config, not code:
``apps/backend/config/connector_egress.json`` ships with none), *and* no kill switch. Under pytest the real socket
transport is refused outright unless the explicit loopback test mode is used; tests inject a transport and a
resolver instead. Design, limits and remaining gaps: ``docs/sandbox/M38_EGRESS_AND_REVOCATION.md``.

Order of checks for every hop (first failure wins, every outcome recorded with the correlation id):
  1. enabled flag + kill switch (global ``*`` / provider ``connector:<id>``) + the approved record of the connector (``record``,
     ``core.connector_records``: what it may do, under which terms, until when; without one the real transport is refused) + connector policy exists
  2. URL: https only (http only in loopback test mode), no userinfo, default port or 443, no fragments, length cap
  3. host: must be on the connector's (brand's) allowlist; IP literals and non-canonical numeric hosts (decimal,
     octal, hex, short forms) are refused before any resolution
  4. DNS: resolved once per hop by the injected resolver; EVERY returned address must be public (no private,
     loopback, link-local, multicast, reserved, unspecified, CGNAT, documentation, cloud metadata, IPv4-mapped /
     NAT64 / 6to4 / Teredo embeddings of those); the connection is made to that exact validated address (the
     transport never resolves again: no DNS-rebinding window)
  5. per-host rate limit (sliding window, injected clock)
  6. request: GET, or POST with a JSON body where the connector's policy names it (never redirected; an ``Authorization`` or key header
     is the caller's, is never logged and never follows a redirect), ``Accept-Encoding: identity`` (no decompression bombs), no cookies, no credentials in the URL;
     connect / read / total deadlines enforced by the transport
  7. response: redirects off by default; when a connector allows N > 0, each Location is re-validated from step 2
     (same allowlist, fresh resolution) up to N hops; content-type allowlist; ``Content-Length`` and streamed byte cap;
     ``Content-Encoding`` other than identity refused
Output is raw bytes + metadata for ``safe_parse`` (never parsed here, never trusted).
"""

from __future__ import annotations

import http.client
import ipaddress
import json
import logging
import os
import re
import socket
import ssl
import threading
import time
import uuid
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urljoin, urlsplit

log = logging.getLogger("brain_nexus.connectors.egress")

ENABLE_ENV = "BN_CONNECTOR_EGRESS_ENABLED"
CONFIG_ENV = "BN_CONNECTOR_EGRESS_CONFIG"
DEFAULT_CONFIG = Path(__file__).resolve().parents[3] / "config" / "connector_egress.json"
MAX_URL_LEN = 2048
HARD_MAX_BYTES = 20 * 1024 * 1024  # no connector policy may exceed this
HARD_MAX_REDIRECTS = 5
METADATA_ADDRESSES = frozenset({ipaddress.ip_address("169.254.169.254"), ipaddress.ip_address("fd00:ec2::254"),
                                ipaddress.ip_address("100.100.100.200"), ipaddress.ip_address("169.254.170.2")})
_EXTRA_BLOCKED = tuple(ipaddress.ip_network(n) for n in (
    "0.0.0.0/8", "100.64.0.0/10", "192.0.0.0/24", "192.0.2.0/24", "192.88.99.0/24", "198.18.0.0/15", "198.51.100.0/24",
    "203.0.113.0/24", "224.0.0.0/4", "240.0.0.0/4", "255.255.255.255/32",
    "64:ff9b::/96", "64:ff9b:1::/48", "2001:db8::/32", "2001::/32", "2002::/16", "fc00::/7", "fe80::/10",
    "fec0::/10", "ff00::/8", "::/128", "::1/128", "::ffff:0:0/96", "100::/64"))
_HOST_RE = re.compile(r"^(?=.{1,253}$)(?!-)[a-z0-9-]{1,63}(?<!-)(\.(?!-)[a-z0-9-]{1,63}(?<!-))*$")


class EgressRefused(Exception):
    """A fetch was refused before or during the request. ``code`` is stable; ``message`` never contains secrets."""

    def __init__(self, code: str, message: str, status: int | None = None):
        super().__init__(f"{code}: {message}")
        self.code, self.message, self.status = code, message, status


# ---- policy (config, not code) ----------------------------------------------------------------------------------------
@dataclass(frozen=True)
class ConnectorEgressPolicy:
    connector_id: str
    hosts: frozenset[str]  # connector-wide allowlist (exact hostnames, lowercase)
    brand_hosts: Mapping[str, frozenset[str]] = field(default_factory=dict)  # extra hosts per brand
    content_types: frozenset[str] = frozenset({"text/html", "text/plain", "application/json", "application/xml",
                                               "text/xml"})
    max_bytes: int = 2 * 1024 * 1024
    connect_timeout_s: float = 5.0
    read_timeout_s: float = 10.0
    total_timeout_s: float = 20.0
    max_redirects: int = 0
    rate_limit: int = 30  # requests per host per window
    rate_window_s: float = 60.0
    methods: frozenset[str] = frozenset({"GET"})

    def allowed(self, host: str, brand_id: str | None) -> bool:
        return host in self.hosts or (brand_id is not None and host in self.brand_hosts.get(brand_id, frozenset()))

    @classmethod
    def from_dict(cls, connector_id: str, d: Mapping[str, Any]) -> ConnectorEgressPolicy:
        def hostset(xs: Sequence[str]) -> frozenset[str]:
            out = set()
            for h in xs:
                h = str(h).strip().lower().rstrip(".")
                if not _HOST_RE.match(h) or _is_ip_literal(h) or numeric_host(h):
                    raise ValueError(f"connector {connector_id}: allowlist entry {h!r} is not a hostname")
                out.add(h)
            return frozenset(out)

        p = cls(connector_id=connector_id, hosts=hostset(d.get("hosts", ())),
                brand_hosts={str(b): hostset(hs) for b, hs in (d.get("brand_hosts") or {}).items()},
                content_types=frozenset(str(c).lower() for c in d.get("content_types", cls.content_types)),
                max_bytes=int(d.get("max_bytes", cls.max_bytes)),
                connect_timeout_s=float(d.get("connect_timeout_s", cls.connect_timeout_s)),
                read_timeout_s=float(d.get("read_timeout_s", cls.read_timeout_s)),
                total_timeout_s=float(d.get("total_timeout_s", cls.total_timeout_s)),
                max_redirects=int(d.get("max_redirects", cls.max_redirects)),
                rate_limit=int(d.get("rate_limit", cls.rate_limit)),
                rate_window_s=float(d.get("rate_window_s", cls.rate_window_s)),
                methods=frozenset(str(m).upper() for m in d.get("methods", cls.methods)))
        if not p.methods or p.methods - {"GET", "POST"}:
            raise ValueError(f"connector {connector_id}: only GET and POST are possible")
        if not 1 <= p.max_bytes <= HARD_MAX_BYTES or not 0 <= p.max_redirects <= HARD_MAX_REDIRECTS:
            raise ValueError(f"connector {connector_id}: max_bytes/max_redirects out of bounds")
        if min(p.connect_timeout_s, p.read_timeout_s, p.total_timeout_s) <= 0 or p.total_timeout_s > 120:
            raise ValueError(f"connector {connector_id}: timeouts must be positive and total <= 120 s")
        if p.rate_limit < 1 or p.rate_window_s <= 0:
            raise ValueError(f"connector {connector_id}: rate limit must be positive")
        return p


def load_policies(path: Path | str | None = None) -> dict[str, ConnectorEgressPolicy]:
    """Connector policies from JSON (``BN_CONNECTOR_EGRESS_CONFIG`` or the shipped default, which allows nothing)."""
    p = Path(path or os.environ.get(CONFIG_ENV) or DEFAULT_CONFIG)
    if not p.is_file():
        return {}
    raw = json.loads(p.read_text(encoding="utf-8"))
    return {cid: ConnectorEgressPolicy.from_dict(cid, d) for cid, d in (raw.get("connectors") or {}).items()}


# ---- address validation ----------------------------------------------------------------------------------------------
_NUM_LABEL = re.compile(r"0x[0-9a-f]*|[0-9]+")


def numeric_host(host: str) -> bool:
    """True for any host a URL parser or ``inet_aton`` could read as an IPv4 number: decimal (``2130706433``), octal
    (``0177.0.0.1``), hex (``0x7f.1``), short forms (``127.1``) or any name whose last label is numeric."""
    labels = host.lower().rstrip(".").split(".")
    return bool(labels) and bool(_NUM_LABEL.fullmatch(labels[-1]))


def _is_ip_literal(host: str) -> bool:
    try:
        ipaddress.ip_address(host.strip("[]"))
        return True
    except ValueError:
        return False


def _embedded_v4(ip: ipaddress.IPv6Address) -> list[ipaddress.IPv4Address]:
    out = []
    if ip.ipv4_mapped:
        out.append(ip.ipv4_mapped)
    if ip.sixtofour:
        out.append(ip.sixtofour)
    if ip.teredo:
        out.extend(ip.teredo)
    if ip in ipaddress.ip_network("64:ff9b::/96"):
        out.append(ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF))
    # IPv4-compatible (deprecated ::a.b.c.d)
    if int(ip) >> 32 == 0 and int(ip) > 1:
        out.append(ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF))
    return out


def address_problem(addr: str) -> str | None:
    """None when ``addr`` is a public unicast address that may be connected to; otherwise the reason."""
    try:
        ip = ipaddress.ip_address(addr.split("%", 1)[0])
    except ValueError:
        return "ADDRESS_INVALID"
    if "%" in addr:
        return "ADDRESS_SCOPED"  # zone ids only exist for link-local
    if ip in METADATA_ADDRESSES:
        return "ADDRESS_METADATA"
    if isinstance(ip, ipaddress.IPv6Address):
        for v4 in _embedded_v4(ip):
            if (why := address_problem(str(v4))) is not None:
                return f"{why}_EMBEDDED"
    for check, code in ((ip.is_loopback, "ADDRESS_LOOPBACK"), (ip.is_link_local, "ADDRESS_LINK_LOCAL"),
                        (ip.is_multicast, "ADDRESS_MULTICAST"), (ip.is_unspecified, "ADDRESS_UNSPECIFIED"),
                        (ip.is_private, "ADDRESS_PRIVATE"), (ip.is_reserved, "ADDRESS_RESERVED")):
        if check:
            return code
    if any(ip in n for n in _EXTRA_BLOCKED if n.version == ip.version):
        return "ADDRESS_NOT_PUBLIC"
    if not ip.is_global:
        return "ADDRESS_NOT_PUBLIC"
    return None


Resolver = Callable[[str, int], Sequence[str]]


def system_resolver(host: str, port: int) -> list[str]:
    """Real DNS (getaddrinfo). Only reachable when real egress is enabled; never used by tests."""
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP)
    return list(dict.fromkeys(i[4][0] for i in infos))


# ---- transport ---------------------------------------------------------------------------------------------------------
@dataclass
class RawResponse:
    status: int
    headers: dict[str, str]  # lowercase names
    body: bytes
    truncated: bool = False


class Transport(Protocol):
    """Connects to exactly ``ip`` (already validated); ``host`` is only used for TLS SNI/verification and Host."""

    def request(self, *, scheme: str, ip: str, port: int, host: str, path: str, headers: Mapping[str, str],
                max_bytes: int, connect_timeout_s: float, read_timeout_s: float, deadline: float) -> RawResponse: ...


class SocketTransport:
    """Real stdlib transport pinned to the validated address. TLS verifies the certificate against ``host``."""

    def __init__(self, ssl_context: ssl.SSLContext | None = None):
        self.ssl_context = ssl_context or ssl.create_default_context()

    def request(self, *, scheme: str, ip: str, port: int, host: str, path: str, headers: Mapping[str, str],
                max_bytes: int, connect_timeout_s: float, read_timeout_s: float, deadline: float, method: str = "GET",
                body: bytes | None = None) -> RawResponse:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise EgressRefused("TIMEOUT", "total deadline exceeded")
        try:
            sock = socket.create_connection((ip, port), timeout=min(connect_timeout_s, remaining))
        except (TimeoutError, socket.timeout) as e:
            raise EgressRefused("TIMEOUT", "connect timeout") from e
        except OSError as e:
            raise EgressRefused("TRANSPORT_ERROR", type(e).__name__) from e
        killed = threading.Event()

        def _kill() -> None:  # total deadline: also bounds a server that dribbles headers or body (slowloris)
            killed.set()
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

        timer = threading.Timer(max(0.0, deadline - time.monotonic()), _kill)
        timer.daemon = True
        timer.start()
        try:
            if scheme == "https":
                sock = self.ssl_context.wrap_socket(sock, server_hostname=host)
            sock.settimeout(read_timeout_s)
            conn = http.client.HTTPConnection(host, port)  # never connects itself: the pinned socket is injected
            conn.sock = sock
            conn.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
            for k, v in headers.items():
                conn.putheader(k, v)
            if body is not None:
                conn.putheader("Content-Length", str(len(body)))
            conn.endheaders(body)
            if time.monotonic() > deadline:
                raise EgressRefused("TIMEOUT", "total deadline exceeded")
            resp = conn.getresponse()
            if killed.is_set():
                raise EgressRefused("TIMEOUT", "total deadline exceeded")
            hdrs = {k.lower(): v for k, v in resp.getheaders()}
            chunks, size, truncated = [], 0, False
            while True:
                if time.monotonic() > deadline:
                    raise EgressRefused("TIMEOUT", "total deadline exceeded while reading")
                part = resp.read1(min(65536, max_bytes + 1 - size)) if size <= max_bytes else b""
                if not part:
                    if killed.is_set():
                        raise EgressRefused("TIMEOUT", "total deadline exceeded while reading")
                    break
                size += len(part)
                if size > max_bytes:
                    truncated = True
                    break
                chunks.append(part)
            return RawResponse(resp.status, hdrs, b"".join(chunks), truncated)
        except EgressRefused:
            raise
        except (TimeoutError, socket.timeout) as e:
            raise EgressRefused("TIMEOUT", "read timeout") from e
        except (OSError, http.client.HTTPException, ValueError) as e:
            if killed.is_set():
                raise EgressRefused("TIMEOUT", "total deadline exceeded") from e
            raise EgressRefused("TRANSPORT_ERROR", type(e).__name__) from e
        finally:
            timer.cancel()
            try:
                sock.close()
            except OSError:
                pass


# ---- rate limit + records ----------------------------------------------------------------------------------------------
class HostRateLimiter:
    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self.clock, self._hits, self._lock = clock, {}, threading.Lock()

    def acquire(self, key: str, limit: int, window_s: float) -> bool:
        now = self.clock()
        with self._lock:
            q = self._hits.setdefault(key, deque())
            while q and q[0] <= now - window_s:
                q.popleft()
            if len(q) >= limit:
                return False
            q.append(now)
            return True


@dataclass
class FetchRecord:
    """One per fetch attempt (allowed or refused). Contains no credentials, query strings or bodies."""

    correlation_id: str
    connector_id: str
    brand_id: str | None
    host: str | None
    path: str | None  # path only, query string dropped
    pinned_ip: str | None
    hops: int
    outcome: str  # FETCHED | REFUSED
    code: str | None
    status: int | None
    bytes: int
    content_type: str | None
    duration_ms: int
    synthetic_transport: bool

    def as_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


@dataclass
class FetchResult:
    url_host: str
    status: int
    content_type: str
    charset: str | None
    body: bytes
    record: FetchRecord
    robots_tag: str | None = None  # what the answer itself says to search engines
    etag: str | None = None        # Mission 48: what the next conditional request sends back
    last_modified: str | None = None


def _redact_path(path: str) -> str:
    return (path.split("?", 1)[0] or "/")[:300]


# ---- the fetcher -------------------------------------------------------------------------------------------------------
@dataclass
class EgressFetcher:
    policies: Mapping[str, ConnectorEgressPolicy]
    transport: Transport | None = None
    resolver: Resolver | None = None
    enabled: bool | None = None  # None -> BN_CONNECTOR_EGRESS_ENABLED (default OFF)
    kill_switch: Callable[[str], bool] = lambda connector_id: False  # True = stopped
    record: Callable[[str, str], tuple[str, str] | None] | None = None  # (connector, "read" | "send") -> why not; None: only a stand-in may answer
    recorder: Callable[[FetchRecord], None] | None = None
    rate_limiter: HostRateLimiter = field(default_factory=HostRateLimiter)
    loopback_test_mode: bool = False  # allows http + 127.0.0.1 only, for the local slow-server tests
    clock: Callable[[], float] = time.monotonic
    env: Mapping[str, str] | None = None

    def _env(self) -> Mapping[str, str]:
        return self.env if self.env is not None else os.environ

    def _enabled(self) -> bool:
        if self.enabled is not None:
            return self.enabled
        return (self._env().get(ENABLE_ENV) or "0").strip().lower() in {"1", "true", "yes", "on"}

    def _transport(self) -> tuple[Transport, Resolver, bool]:
        """(transport, resolver, synthetic). The real socket transport is refused under pytest unless the explicit
        loopback test mode is on, and it always requires the real-egress flag."""
        synthetic = self.transport is not None and not isinstance(self.transport, SocketTransport)
        transport = self.transport or SocketTransport()
        resolver = self.resolver or system_resolver
        if not synthetic:
            under_test = "PYTEST_CURRENT_TEST" in os.environ or self._env().get("BN_ENV") == "test"
            if under_test and not self.loopback_test_mode:
                raise EgressRefused("REAL_TRANSPORT_IN_TEST", "tests must inject a transport and resolver")
            if self.record is None and not self.loopback_test_mode:
                raise EgressRefused("CONNECTOR_NOT_APPROVED", "nobody said which approved record allows this connector")
            if self.resolver is None and self.loopback_test_mode:
                raise EgressRefused("REAL_RESOLVER_IN_TEST", "loopback test mode needs an injected resolver")
        return transport, resolver, synthetic

    def _record(self, rec: FetchRecord) -> None:
        log.info("egress %s connector=%s host=%s code=%s status=%s bytes=%s corr=%s", rec.outcome, rec.connector_id,
                 rec.host, rec.code, rec.status, rec.bytes, rec.correlation_id)
        if self.recorder is not None:
            self.recorder(rec)

    def _validate_url(self, url: str, policy: ConnectorEgressPolicy, brand_id: str | None) -> tuple[str, str, int, str]:
        if len(url) > MAX_URL_LEN or any(c in url for c in "\r\n\t\x00 "):
            raise EgressRefused("URL_INVALID", "URL too long or contains whitespace/control characters")
        try:
            parts = urlsplit(url)
            port = parts.port
        except ValueError as e:
            raise EgressRefused("URL_INVALID", "unparseable URL") from e
        scheme = parts.scheme.lower()
        allowed_schemes = {"https", "http"} if self.loopback_test_mode else {"https"}
        if scheme not in allowed_schemes:
            raise EgressRefused("SCHEME_REFUSED", f"scheme {scheme or '(none)'} is not allowed")
        if parts.username is not None or parts.password is not None or "@" in parts.netloc:
            raise EgressRefused("CREDENTIALS_IN_URL", "userinfo in URLs is refused (never log or send credentials)")
        host = (parts.hostname or "").lower().rstrip(".")
        if not host:
            raise EgressRefused("URL_INVALID", "missing host")
        if self.loopback_test_mode:
            if host != "127.0.0.1" or not policy.allowed(host, brand_id):
                raise EgressRefused("LOOPBACK_MODE_HOST", "loopback test mode allows only an allowlisted 127.0.0.1")
            return scheme, host, port or (443 if scheme == "https" else 80), parts.path or "/"
        if _is_ip_literal(host) or numeric_host(host):
            raise EgressRefused("IP_LITERAL_REFUSED", "IP literals and numeric host forms are refused")
        if not _HOST_RE.match(host):  # ASCII LDH labels only (IDNs must arrive as punycode)
            raise EgressRefused("HOST_INVALID", "host is not a valid DNS name")
        if not policy.allowed(host, brand_id):
            raise EgressRefused("HOST_NOT_ALLOWLISTED", f"{host} is not on the {policy.connector_id} allowlist")
        if port not in (None, 443):
            raise EgressRefused("PORT_REFUSED", "only the default https port is allowed")
        path = parts.path or "/"
        if parts.query:
            path += "?" + parts.query
        return scheme, host, 443, path

    def _resolve(self, resolver: Resolver, host: str, port: int) -> str:
        try:
            addrs = list(resolver(host, port))
        except (OSError, UnicodeError) as e:
            raise EgressRefused("DNS_FAILED", type(e).__name__) from e
        if not addrs:
            raise EgressRefused("DNS_EMPTY", "no address")
        if self.loopback_test_mode:
            if any(a != "127.0.0.1" for a in addrs):
                raise EgressRefused("LOOPBACK_MODE_ADDRESS", "loopback test mode only connects to 127.0.0.1")
            return "127.0.0.1"
        for a in addrs:  # every answer must be public: a mixed answer is a rebinding/poisoning signal
            if (why := address_problem(a)) is not None:
                raise EgressRefused(why, "resolved address is not a public unicast address")
        return addrs[0]

    def fetch(self, connector_id: str, url: str, *, brand_id: str | None = None, correlation_id: str | None = None,
              method: str = "GET", json_body: Any = None, secret_headers: Mapping[str, str] | None = None, act: str = "read",
              etag: str | None = None, last_modified: str | None = None) -> FetchResult:
        """``secret_headers``: the access of the caller (never recorded). With it, or for a POST, a redirect is refused.
        ``etag`` / ``last_modified``: what the last answer said; an unchanged page then answers 304 without a body (Mission 48)."""
        corr = correlation_id or f"egress-{uuid.uuid4()}"
        started = self.clock()
        host = path = ip = None
        hops, synthetic = 0, self.transport is not None and not isinstance(self.transport, SocketTransport)

        def refuse(code: str, message: str, status: int | None = None, n: int = 0) -> EgressRefused:
            self._record(FetchRecord(corr, connector_id, brand_id, host, _redact_path(path) if path else None, ip,
                                     hops, "REFUSED", code, status, n, None,
                                     int((self.clock() - started) * 1000), synthetic))
            return EgressRefused(code, message, status)

        if not self._enabled():
            raise refuse("EGRESS_DISABLED", f"{ENABLE_ENV} is off (default)")
        if self.kill_switch(connector_id):
            raise refuse("KILL_SWITCH", "connector egress is stopped by a kill switch")
        if self.record is not None and (no := self.record(connector_id, act)) is not None:
            raise refuse(*no)
        policy = self.policies.get(connector_id)
        if policy is None or not (policy.hosts or policy.brand_hosts):
            raise refuse("NO_POLICY", "connector has no egress allowlist (deny by default)")
        if method not in policy.methods:
            raise refuse("METHOD_REFUSED", f"{method} is not allowed for this connector")
        extra = dict(secret_headers or {})
        if any(c in v for v in extra.values() for c in "\r\n"):
            raise refuse("HEADER_INVALID", "a header contains a line break")
        since = {k: v for k, v in (("If-None-Match", etag), ("If-Modified-Since", last_modified))
                 if v and method == "GET" and re.fullmatch(r"[\x20-\x7e]{1,300}", v)}
        send: dict[str, Any] = {}
        if method != "GET":
            send = {"method": method, "body": json.dumps(json_body or {}, ensure_ascii=False).encode()}
            extra["Content-Type"] = "application/json"
        final = bool(send or secret_headers)
        try:
            transport, resolver, synthetic = self._transport()
        except EgressRefused as e:
            raise refuse(e.code, e.message) from None
        deadline = time.monotonic() + policy.total_timeout_s
        current = url
        while True:
            try:
                scheme, host, port, path = self._validate_url(current, policy, brand_id)
                if not self.rate_limiter.acquire(f"{connector_id}|{host}", policy.rate_limit, policy.rate_window_s):
                    raise EgressRefused("RATE_LIMITED", "per-host rate limit reached")
                ip = self._resolve(resolver, host, port)
                resp = transport.request(
                    scheme=scheme, ip=ip, port=port, host=host, path=path,
                    headers={"Host": host if port in (80, 443) else f"{host}:{port}", "Accept-Encoding": "identity",
                             "User-Agent": "brain-nexus-connector/0 (sandbox)", "Accept": ", ".join(
                                 sorted(policy.content_types)), "Connection": "close", **since, **extra},
                    max_bytes=policy.max_bytes, connect_timeout_s=policy.connect_timeout_s,
                    read_timeout_s=policy.read_timeout_s, deadline=deadline, **send)
            except EgressRefused as e:
                raise refuse(e.code, e.message) from None
            if 300 <= resp.status < 400 and resp.status != 304:
                loc = resp.headers.get("location")
                if final or hops >= policy.max_redirects:
                    raise refuse("REDIRECT_REFUSED", "redirects are not allowed for this connector"
                                 if final or policy.max_redirects == 0 else "too many redirects", resp.status)
                if not loc:
                    raise refuse("REDIRECT_INVALID", "redirect without Location", resp.status)
                hops += 1
                current = urljoin(f"{scheme}://{host}{path}", loc)
                continue  # every hop is re-validated from the URL check on (allowlist, scheme, DNS, address)
            n = len(resp.body)
            if resp.status == 304 and since:
                rec = FetchRecord(corr, connector_id, brand_id, host, _redact_path(path), ip, hops, "FETCHED", None, 304, 0, None,
                                  int((self.clock() - started) * 1000), synthetic)
                self._record(rec)
                return FetchResult(host, 304, "", None, b"", rec, None, resp.headers.get("etag") or etag, resp.headers.get("last-modified") or last_modified)
            if resp.truncated:
                raise refuse("RESPONSE_TOO_LARGE", f"body exceeds {policy.max_bytes} bytes", resp.status, n)
            cl = resp.headers.get("content-length")
            if cl is not None and (not cl.strip().isdigit() or int(cl) > policy.max_bytes):
                raise refuse("RESPONSE_TOO_LARGE", "declared Content-Length exceeds the cap", resp.status, n)
            enc = (resp.headers.get("content-encoding") or "identity").strip().lower()
            if enc not in ("identity", ""):
                raise refuse("ENCODING_REFUSED", "compressed responses are refused (decompression bombs)",
                             resp.status, n)
            ctype_raw = resp.headers.get("content-type") or ""
            ctype = ctype_raw.split(";", 1)[0].strip().lower()
            if ctype not in policy.content_types:
                raise refuse("CONTENT_TYPE_REFUSED", f"content type {ctype or '(none)'} is not allowed",
                             resp.status, n)
            if resp.status != 200:
                wait = (resp.headers.get("retry-after") or "").strip()
                raise refuse("HTTP_STATUS", f"status {resp.status}" + (f", asked to wait {int(wait)} s" if wait.isdigit() and len(wait) < 7 else ""), resp.status, n)
            m = re.search(r"charset=([A-Za-z0-9_.:-]{1,40})", ctype_raw)
            rec = FetchRecord(corr, connector_id, brand_id, host, _redact_path(path), ip, hops, "FETCHED", None,
                              resp.status, n, ctype, int((self.clock() - started) * 1000), synthetic)
            self._record(rec)
            return FetchResult(host, resp.status, ctype, m.group(1).lower() if m else None, resp.body, rec,
                               (resp.headers.get("x-robots-tag") or "")[:500] or None,
                               (resp.headers.get("etag") or "")[:300] or None, (resp.headers.get("last-modified") or "")[:100] or None)


def db_kill_switch(db: Any) -> Callable[[str], bool]:
    """Kill switch backed by ``kill_switches`` (operator-wide table): global ``*`` or provider ``connector:<id>``
    disabled = stopped. Fails closed (stopped) if the table cannot be read."""
    from sqlalchemy import text

    def stopped(connector_id: str) -> bool:
        try:
            with db.engine.connect() as c:
                return c.execute(text(
                    "SELECT 1 FROM kill_switches WHERE enabled = false AND ((level = 'global' AND key = '*')"
                    " OR (level = 'provider' AND key = :k))"), {"k": f"connector:{connector_id}"}).first() is not None
        except Exception:  # noqa: BLE001 - fail closed
            return True

    return stopped


__all__ = ["CONFIG_ENV", "ENABLE_ENV", "ConnectorEgressPolicy", "EgressFetcher", "EgressRefused", "FetchRecord",
           "FetchResult", "HostRateLimiter", "RawResponse", "SocketTransport", "Transport", "address_problem",
           "db_kill_switch", "load_policies", "system_resolver"]
