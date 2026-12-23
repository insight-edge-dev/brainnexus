"""Application-level API rate limiting (Mission 40 Lane J; sandbox, pre-T00).

Token-bucket rate limiter per (credential, endpoint_group) with configurable
burst and sustained rates. In-process and per app instance (no Redis dependency);
a multi-replica production deployment would need a shared store. PROPOSED, beyond RC4.

Authentication runs in route dependencies, after middleware, so the middleware
keys buckets on a SHA-256 digest of the presented credential (Bearer token or
session cookie), never the credential itself, and falls back to the client IP
(``unauthenticated`` group) when none is presented. A forged credential only
earns its own bucket; it is still rejected by authentication.
Rate limit headers follow draft-ietf-httpapi-ratelimit, plus ``Retry-After`` on 429.

Environment: ``BN_RATE_LIMIT_ENABLED`` (default on; ``0``/``false``/``off`` disables)
and ``BN_RATE_LIMIT_SCALE`` (positive float multiplying every rate and burst; default 1).
"""

from __future__ import annotations

import hashlib
import os
import time
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any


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
    "unauthenticated": RateLimitConfig(requests_per_minute=300, burst=100),
}

_OFF = ("0", "false", "off", "no")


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


def credential_key(authorization: str | None, session_cookie: str | None) -> str | None:
    cred = (authorization or "").strip() or (session_cookie or "").strip()
    if not cred:
        return None
    return "cred:" + hashlib.sha256(cred.encode("utf-8")).hexdigest()[:24]


@dataclass
class TokenBucket:
    capacity: float
    rate: float
    tokens: float = 0.0
    last_refill: float = field(default_factory=time.monotonic)

    def __post_init__(self):
        self.tokens = self.capacity

    def consume(self, now: float | None = None) -> bool:
        now = now or time.monotonic()
        elapsed = now - self.last_refill
        self.tokens = min(self.capacity, self.tokens + elapsed * self.rate)
        self.last_refill = now
        if self.tokens >= 1.0:
            self.tokens -= 1.0
            return True
        return False

    def retry_after(self) -> float:
        if self.tokens >= 1.0:
            return 0.0
        return max(0.0, (1.0 - self.tokens) / self.rate)


class RateLimiter:
    """In-process token-bucket rate limiter keyed by (client_key, group)."""

    def __init__(self, configs: dict[str, RateLimitConfig] | None = None):
        self._configs = configs or dict(DEFAULT_CONFIGS)
        self._buckets: dict[str, TokenBucket] = {}
        self._last_cleanup = time.monotonic()

    def _config(self, group: str) -> RateLimitConfig:
        return self._configs.get(group, self._configs["default"])

    def _bucket_key(self, client_key: str, group: str) -> str:
        return f"{client_key}:{group}"

    def _get_bucket(self, client_key: str, group: str) -> TokenBucket:
        key = self._bucket_key(client_key, group)
        bucket = self._buckets.get(key)
        if bucket is None:
            cfg = self._config(group)
            bucket = TokenBucket(
                capacity=float(cfg.burst),
                rate=cfg.requests_per_minute / 60.0,
            )
            self._buckets[key] = bucket
        return bucket

    def check(self, client_key: str, group: str = "default") -> tuple[bool, dict[str, str]]:
        self._maybe_cleanup()
        bucket = self._get_bucket(client_key, group)
        cfg = self._config(group)
        allowed = bucket.consume()
        headers = {
            "RateLimit-Limit": str(cfg.requests_per_minute),
            "RateLimit-Remaining": str(max(0, int(bucket.tokens))),
            "RateLimit-Reset": str(int(bucket.retry_after())),
        }
        if not allowed:
            headers["Retry-After"] = str(int(bucket.retry_after()) + 1)
        return allowed, headers

    def _maybe_cleanup(self):
        now = time.monotonic()
        if now - self._last_cleanup < 300:
            return
        self._last_cleanup = now
        stale_threshold = now - 600
        stale = [k for k, b in self._buckets.items() if b.last_refill < stale_threshold]
        for k in stale:
            del self._buckets[k]

    def stats(self) -> dict[str, Any]:
        return {
            "active_buckets": len(self._buckets),
            "configs": {k: {"rpm": v.requests_per_minute, "burst": v.burst}
                        for k, v in self._configs.items()},
        }


def endpoint_group(path: str) -> str:
    if path.startswith("/sandbox/v1/intelligence"):
        return "intelligence"
    if path.startswith("/sandbox/"):
        return "sandbox_api"
    if path.startswith("/auth") or path.startswith("/login") or path.startswith("/callback"):
        return "auth"
    return "default"


__all__ = [
    "DEFAULT_CONFIGS",
    "RateLimitConfig",
    "RateLimiter",
    "TokenBucket",
    "configs_from_env",
    "credential_key",
    "enabled_from_env",
    "endpoint_group",
]
