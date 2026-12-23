"""Application-level API rate limiting (Mission 40 Lane J; sandbox, pre-T00).

Token-bucket rate limiter per (tenant_id, endpoint_group) with configurable
burst and sustained rates. Operates in-process (no Redis dependency); a future
production deployment would use a shared store.

The middleware extracts the tenant ID from the request's principal (set by
the auth middleware). Unauthenticated requests use the client IP as the key
(capped at a lower rate). Rate limit headers follow RFC 9110 / draft-ietf-httpapi-ratelimit.

Configuration via ``BN_RATE_LIMIT_*`` environment variables or defaults.
"""

from __future__ import annotations

import time
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class RateLimitConfig:
    requests_per_minute: int = 120
    burst: int = 30
    window_seconds: float = 60.0


DEFAULT_CONFIGS: dict[str, RateLimitConfig] = {
    "default": RateLimitConfig(requests_per_minute=120, burst=30),
    "sandbox_api": RateLimitConfig(requests_per_minute=60, burst=15),
    "intelligence": RateLimitConfig(requests_per_minute=60, burst=15),
    "auth": RateLimitConfig(requests_per_minute=20, burst=5),
    "unauthenticated": RateLimitConfig(requests_per_minute=30, burst=10),
}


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


_limiter: RateLimiter | None = None


def get_limiter() -> RateLimiter:
    global _limiter
    if _limiter is None:
        _limiter = RateLimiter()
    return _limiter


__all__ = [
    "DEFAULT_CONFIGS",
    "RateLimitConfig",
    "RateLimiter",
    "TokenBucket",
    "endpoint_group",
    "get_limiter",
]
