"""Application-level API rate limiting (Mission 40 Lane J, hardened in the Mission 40 recovery; sandbox, pre-T00).

Token buckets, in-process and per app instance (no Redis dependency). PROPOSED, beyond RC4.

Keying (authentication runs in route dependencies, after this middleware):

* A presented credential (Bearer token or session cookie) is reduced to a SHA-256 digest; the credential itself is
  never stored, logged or echoed.
* A digest earns its **own bucket only once an authentication path has verified it** (``note_authenticated``,
  called by ``SandboxService.principal`` and the ``/auth/v1`` session routes) or once the server issued it
  (``note_issued_credential``: login callback, session rotation). Verification is remembered in a bounded LRU.
* Everything else (no credential, a forged or expired credential, a credential not yet verified) is
  **unverified** traffic: it is charged to the network peer's bucket (IPv4 address, IPv6 /64) *and* to one
  process-wide unverified ceiling. Rotating random tokens therefore earns nothing: every forged token shares its
  sender's bucket and the global ceiling, and creates no state.
* A ``401`` response drops the digest from the verified set (revoked, expired or rotated-away credentials fall
  back to unverified at once).

State is bounded: at most ``max_buckets`` buckets and ``max_verified`` verified digests (least recently used are
evicted), idle buckets are swept, and unverified traffic never allocates per-credential state.

In-process calls are not network traffic and are never charged: the production pipeline chains endpoints through
``AsgiClient``, which marks its ASGI scope with ``INTERNAL_SCOPE_KEY``. An HTTP server builds the scope itself, so no
network client can set that key (a header or Host value of the same name changes nothing). The network request that
started the work was already charged; charging its fan-out again would make one request cost N tokens and let a
busy scheduler worker throttle its own scheduled runs.

``X-Forwarded-For`` is ignored unless the direct peer is listed in ``BN_RATE_LIMIT_TRUSTED_PROXIES`` (comma-separated
IPs/CIDRs); then the right-most untrusted address is the peer. A spoofed header from an untrusted peer changes nothing.

Distributed deployment limitation (documented, not solved here): every replica holds its own buckets, so N replicas
allow up to N x the configured rate, and a restart forgets all buckets. A multi-replica deployment needs a shared
store or an edge/reverse-proxy limiter in front; this layer is defence in depth for one process.

Rate limit headers follow draft-ietf-httpapi-ratelimit, plus ``Retry-After`` on 429.

Environment: ``BN_RATE_LIMIT_ENABLED`` (default on; ``0``/``false``/``off``/``no`` disables),
``BN_RATE_LIMIT_SCALE`` (positive float multiplying every rate and burst; default 1) and
``BN_RATE_LIMIT_TRUSTED_PROXIES`` (default none).
"""

from __future__ import annotations

import contextvars
import hashlib
import ipaddress
import os
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any, Callable


@dataclass(frozen=True)
class RateLimitConfig:
    requests_per_minute: int = 120
    burst: int = 30
    window_seconds: float = 60.0


# Sized so one dashboard page (10-20 parallel BFF calls) and scripted operator use never trip it, while a
# runaway client is still cut off within seconds. Sandbox defaults, PENDING owner review.
DEFAULT_CONFIGS: dict[str, RateLimitConfig] = {
    "default": RateLimitConfig(requests_per_minute=1200, burst=300),
    "sandbox_api": RateLimitConfig(requests_per_minute=1200, burst=300),
    "intelligence": RateLimitConfig(requests_per_minute=600, burst=150),
    "auth": RateLimitConfig(requests_per_minute=120, burst=30),
    # per network peer: anonymous requests and any credential that is not (yet) verified
    "unauthenticated": RateLimitConfig(requests_per_minute=300, burst=100),
    # one process-wide ceiling over all unverified traffic (a distributed flood of forged credentials)
    "unverified_global": RateLimitConfig(requests_per_minute=3000, burst=600),
}

EXEMPT_PATHS = frozenset({"/healthz", "/readyz", "/livez", "/metrics"})
INTERNAL_SCOPE_KEY = "bn.internal_call"  # set only by in-process callers (AsgiClient); never derivable from HTTP
GLOBAL_KEY = "global:unverified"
DEFAULT_MAX_BUCKETS = 20_000
DEFAULT_MAX_VERIFIED = 10_000
VERIFIED_TTL_S = 3600.0
IDLE_BUCKET_S = 600.0
CLEANUP_EVERY_S = 60.0

_OFF = ("0", "false", "off", "no")


def internal_call(scope: dict[str, Any]) -> bool:
    """True only for an in-process ASGI call (``AsgiClient``); a network request can never carry this scope key."""
    return scope.get(INTERNAL_SCOPE_KEY) is True


def enabled_from_env(env: dict[str, str] | None = None) -> bool:
    return (env if env is not None else os.environ).get("BN_RATE_LIMIT_ENABLED", "1").strip().lower() not in _OFF


def configs_from_env(env: dict[str, str] | None = None) -> dict[str, RateLimitConfig]:
    raw = (env if env is not None else os.environ).get("BN_RATE_LIMIT_SCALE", "").strip()
    scale = float(raw) if raw else 1.0
    if not scale > 0:
        raise ValueError("BN_RATE_LIMIT_SCALE must be a positive number")
    return {k: RateLimitConfig(requests_per_minute=max(1, round(v.requests_per_minute * scale)),
                               burst=max(1, round(v.burst * scale)), window_seconds=v.window_seconds)
            for k, v in DEFAULT_CONFIGS.items()}


Network = ipaddress.IPv4Network | ipaddress.IPv6Network


def trusted_proxies_from_env(env: dict[str, str] | None = None) -> tuple[Network, ...]:
    raw = (env if env is not None else os.environ).get("BN_RATE_LIMIT_TRUSTED_PROXIES", "")
    out: list[Network] = []
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            out.append(ipaddress.ip_network(part, strict=False))
        except ValueError:
            raise ValueError("BN_RATE_LIMIT_TRUSTED_PROXIES must list IP addresses or CIDR networks") from None
    return tuple(out)


def credential_key(authorization: str | None, session_cookie: str | None) -> str | None:
    """A digest of the presented credential (Bearer header wins over the cookie), never the credential."""
    cred = (authorization or "").strip() or (session_cookie or "").strip()
    if not cred:
        return None
    return "cred:" + hashlib.sha256(cred.encode("utf-8")).hexdigest()[:32]


def issued_credential_keys(token: str) -> tuple[str, str]:
    """The digests a server-issued session token is presented under: as a cookie value and as ``Bearer <token>``."""
    return credential_key(None, token) or "", credential_key(f"Bearer {token}", None) or ""


def _parse_ip(host: str | None) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    if not host:
        return None
    try:
        return ipaddress.ip_address(host.strip().strip("[]"))
    except ValueError:
        return None


def peer_key(host: str | None) -> str:
    """IPv4 address, or the IPv6 /64 (one subscriber routinely holds a whole /64; per-address keys would let one
    attacker mint 2^64 buckets). Non-IP hosts (test clients, unix sockets) are kept verbatim, truncated."""
    ip = _parse_ip(host)
    if ip is None:
        return "peer:" + ((host or "unknown").strip()[:64] or "unknown")
    if ip.version == 6:
        mapped = ip.ipv4_mapped  # type: ignore[union-attr]
        if mapped is not None:
            return f"peer:{mapped}"
        return "peer:" + str(ipaddress.ip_network(f"{ip}/64", strict=False))
    return f"peer:{ip}"


def client_host(direct: str | None, forwarded_for: str | None, trusted: tuple[Network, ...]) -> str | None:
    """The address to key on. ``X-Forwarded-For`` counts only when the direct peer is a trusted proxy; then the
    right-most hop that is not itself a trusted proxy wins (left-most entries are client-controlled)."""
    if not trusted or not forwarded_for:
        return direct
    d = _parse_ip(direct)
    if d is None or not any(d in n for n in trusted):
        return direct
    for hop in reversed([h.strip() for h in forwarded_for.split(",") if h.strip()]):
        ip = _parse_ip(hop)
        if ip is None:
            return direct  # malformed chain: do not trust any of it
        if not any(ip in n for n in trusted):
            return str(ip)
    return direct


@dataclass
class TokenBucket:
    capacity: float
    rate: float
    tokens: float = 0.0
    last_refill: float = field(default_factory=time.monotonic)

    def __post_init__(self):
        self.tokens = self.capacity

    def refill(self, now: float) -> None:
        elapsed = max(0.0, now - self.last_refill)
        self.tokens = min(self.capacity, self.tokens + elapsed * self.rate)
        self.last_refill = now

    def consume(self, now: float | None = None) -> bool:
        self.refill(time.monotonic() if now is None else now)
        if self.tokens >= 1.0:
            self.tokens -= 1.0
            return True
        return False

    def retry_after(self) -> float:
        if self.tokens >= 1.0:
            return 0.0
        return max(0.0, (1.0 - self.tokens) / self.rate)


@dataclass(frozen=True)
class Decision:
    allowed: bool
    headers: dict[str, str]
    bucket: str  # "verified" | "peer" | "global" (which bucket decided; for tests and metrics, never a key)


class AuthMark:
    """Mutable per-request marker. The middleware binds it before the route runs; the route's context is a copy
    that holds the same object, so an authentication path can flag success back to the middleware."""

    __slots__ = ("authenticated", "issued")

    def __init__(self) -> None:
        self.authenticated = False
        self.issued: list[str] = []


_AUTH_MARK: contextvars.ContextVar[AuthMark | None] = contextvars.ContextVar("bn_rate_limit_auth_mark", default=None)


def bind_auth_mark() -> tuple[contextvars.Token, AuthMark]:
    m = AuthMark()
    return _AUTH_MARK.set(m), m


def reset_auth_mark(tok: contextvars.Token) -> None:
    _AUTH_MARK.reset(tok)


def note_authenticated() -> None:
    """An authentication path verified the credential presented with this request (no-op outside a request)."""
    m = _AUTH_MARK.get()
    if m is not None:
        m.authenticated = True


def note_issued_credential(token: str) -> None:
    """The server issued ``token`` in this response (login, rotation): it is verified from its first use, so a
    signed-in user never depends on the shared per-peer unverified bucket. Only digests are kept."""
    m = _AUTH_MARK.get()
    if m is not None and token:
        m.issued.extend(issued_credential_keys(token))


class RateLimiter:
    """In-process token-bucket rate limiter with bounded state (see the module docstring)."""

    def __init__(self, configs: dict[str, RateLimitConfig] | None = None, *, max_buckets: int = DEFAULT_MAX_BUCKETS,
                 max_verified: int = DEFAULT_MAX_VERIFIED, trusted_proxies: tuple[Network, ...] = (),
                 clock: Callable[[], float] = time.monotonic):
        if max_buckets < 2 or max_verified < 1:
            raise ValueError("max_buckets must be >= 2 and max_verified >= 1")
        base = dict(DEFAULT_CONFIGS)
        base.update(configs or {})
        self._configs = base
        self.max_buckets, self.max_verified = max_buckets, max_verified
        self.trusted_proxies = trusted_proxies
        self.clock = clock
        self._buckets: OrderedDict[str, TokenBucket] = OrderedDict()
        self._verified: OrderedDict[str, float] = OrderedDict()
        self._lock = threading.Lock()
        self._last_cleanup = clock()
        self._counters = {"allowed": 0, "limited": 0, "bucket_evictions": 0, "verified_evictions": 0}

    # ---- buckets --------------------------------------------------------------------------------------------
    def _config(self, group: str) -> RateLimitConfig:
        return self._configs.get(group, self._configs["default"])

    def _bucket(self, client_key: str, group: str, now: float) -> TokenBucket:
        key = f"{client_key}|{group}"
        b = self._buckets.get(key)
        if b is None:
            cfg = self._config(group)
            b = TokenBucket(capacity=float(cfg.burst), rate=cfg.requests_per_minute / 60.0, last_refill=now)
            self._buckets[key] = b
            while len(self._buckets) > self.max_buckets:
                self._buckets.popitem(last=False)
                self._counters["bucket_evictions"] += 1
        else:
            self._buckets.move_to_end(key)
        b.refill(now)
        return b

    def _headers(self, group: str, b: TokenBucket, allowed: bool) -> dict[str, str]:
        h = {"RateLimit-Limit": str(self._config(group).requests_per_minute),
             "RateLimit-Remaining": str(max(0, int(b.tokens))),
             "RateLimit-Reset": str(int(b.retry_after()))}
        if not allowed:
            h["Retry-After"] = str(int(b.retry_after()) + 1)
        return h

    def check(self, client_key: str, group: str = "default") -> tuple[bool, dict[str, str]]:
        """One bucket, one token: the primitive (kept for callers that key requests themselves)."""
        with self._lock:
            now = self.clock()
            self._maybe_cleanup(now)
            b = self._bucket(client_key, group, now)
            allowed = b.tokens >= 1.0
            if allowed:
                b.tokens -= 1.0
            self._counters["allowed" if allowed else "limited"] += 1
            return allowed, self._headers(group, b, allowed)

    # ---- request admission ------------------------------------------------------------------------------------
    def is_verified(self, cred: str | None) -> bool:
        with self._lock:
            return self._is_verified(cred, self.clock())

    def _is_verified(self, cred: str | None, now: float) -> bool:
        if cred is None:
            return False
        seen = self._verified.get(cred)
        if seen is None:
            return False
        if now - seen > VERIFIED_TTL_S:
            del self._verified[cred]
            return False
        return True

    def admit(self, cred: str | None, peer: str, group: str) -> Decision:
        """Admit one request. ``cred``: ``credential_key(...)`` or None; ``peer``: ``peer_key(...)``."""
        with self._lock:
            now = self.clock()
            self._maybe_cleanup(now)
            if self._is_verified(cred, now):
                b = self._bucket(cred, group, now)  # type: ignore[arg-type]
                allowed = b.tokens >= 1.0
                if allowed:
                    b.tokens -= 1.0
                self._counters["allowed" if allowed else "limited"] += 1
                return Decision(allowed, self._headers(group, b, allowed), "verified")
            # unverified: the peer's bucket AND the process-wide ceiling must both have a token; take both or none
            pb = self._bucket(peer, "unauthenticated", now)
            gb = self._bucket(GLOBAL_KEY, "unverified_global", now)
            if pb.tokens < 1.0:
                self._counters["limited"] += 1
                return Decision(False, self._headers("unauthenticated", pb, False), "peer")
            if gb.tokens < 1.0:
                self._counters["limited"] += 1
                return Decision(False, self._headers("unverified_global", gb, False), "global")
            pb.tokens -= 1.0
            gb.tokens -= 1.0
            self._counters["allowed"] += 1
            return Decision(True, self._headers("unauthenticated", pb, True), "peer")

    def record_outcome(self, cred: str | None, *, authenticated: bool, status: int,
                       issued: list[str] | tuple[str, ...] = ()) -> None:
        """After the response: remember a verified credential, forget one that failed authentication."""
        with self._lock:
            now = self.clock()
            for k in issued:
                if k:
                    self._remember(k, now)
            if cred is None:
                return
            if status == 401:
                self._verified.pop(cred, None)
            elif authenticated:
                self._remember(cred, now)

    def _remember(self, cred: str, now: float) -> None:
        self._verified[cred] = now
        self._verified.move_to_end(cred)
        while len(self._verified) > self.max_verified:
            self._verified.popitem(last=False)
            self._counters["verified_evictions"] += 1

    def forget(self, cred: str) -> None:
        with self._lock:
            self._verified.pop(cred, None)

    # ---- housekeeping -----------------------------------------------------------------------------------------
    def _maybe_cleanup(self, now: float) -> None:
        if now - self._last_cleanup < CLEANUP_EVERY_S:
            return
        self._last_cleanup = now
        for k in [k for k, b in self._buckets.items() if now - b.last_refill > IDLE_BUCKET_S]:
            del self._buckets[k]
        for k in [k for k, t in self._verified.items() if now - t > VERIFIED_TTL_S]:
            del self._verified[k]

    def stats(self) -> dict[str, Any]:
        with self._lock:
            return {
                "scope": "process-local",
                "active_buckets": len(self._buckets),
                "verified_credentials": len(self._verified),
                "max_buckets": self.max_buckets,
                "max_verified": self.max_verified,
                "trusted_proxies": len(self.trusted_proxies),
                **self._counters,
                "configs": {k: {"rpm": v.requests_per_minute, "burst": v.burst} for k, v in self._configs.items()},
            }


def endpoint_group(path: str) -> str:
    if path.startswith("/sandbox/v1/intelligence"):
        return "intelligence"
    if path.startswith("/sandbox/"):
        return "sandbox_api"
    if path.startswith("/auth") or path.startswith("/login") or path.startswith("/callback"):
        return "auth"
    return "default"


def limiter_from_env(env: dict[str, str] | None = None) -> RateLimiter | None:
    if not enabled_from_env(env):
        return None
    return RateLimiter(configs_from_env(env), trusted_proxies=trusted_proxies_from_env(env))


__all__ = [
    "AuthMark",
    "DEFAULT_CONFIGS",
    "Decision",
    "EXEMPT_PATHS",
    "RateLimitConfig",
    "RateLimiter",
    "TokenBucket",
    "bind_auth_mark",
    "client_host",
    "configs_from_env",
    "credential_key",
    "enabled_from_env",
    "endpoint_group",
    "issued_credential_keys",
    "limiter_from_env",
    "note_authenticated",
    "note_issued_credential",
    "peer_key",
    "reset_auth_mark",
    "trusted_proxies_from_env",
]
