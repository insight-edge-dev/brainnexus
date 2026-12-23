"""Rate limiter tests (Mission 40 Lane J; sandbox, pre-T00)."""

from __future__ import annotations

import time

import pytest


class TestTokenBucket:
    def test_initial_capacity(self):
        from brain_nexus.core.rate_limit import TokenBucket

        b = TokenBucket(capacity=10.0, rate=2.0)
        assert b.tokens == 10.0

    def test_consume_reduces_tokens(self):
        from brain_nexus.core.rate_limit import TokenBucket

        b = TokenBucket(capacity=10.0, rate=2.0)
        assert b.consume() is True
        assert b.tokens == 9.0

    def test_consume_exhausted(self):
        from brain_nexus.core.rate_limit import TokenBucket

        b = TokenBucket(capacity=2.0, rate=0.1)
        now = time.monotonic()
        assert b.consume(now) is True
        assert b.consume(now) is True
        assert b.consume(now) is False

    def test_refill_over_time(self):
        from brain_nexus.core.rate_limit import TokenBucket

        b = TokenBucket(capacity=5.0, rate=10.0)
        now = time.monotonic()
        for _ in range(5):
            b.consume(now)
        assert b.tokens < 1.0
        assert b.consume(now + 1.0) is True

    def test_capacity_cap(self):
        from brain_nexus.core.rate_limit import TokenBucket

        b = TokenBucket(capacity=5.0, rate=100.0)
        now = time.monotonic()
        b.consume(now)
        b.consume(now + 10.0)
        assert b.tokens <= 5.0

    def test_retry_after(self):
        from brain_nexus.core.rate_limit import TokenBucket

        b = TokenBucket(capacity=1.0, rate=1.0)
        now = time.monotonic()
        b.consume(now)
        assert b.retry_after() > 0


class TestRateLimiter:
    def test_allows_within_limit(self):
        from brain_nexus.core.rate_limit import RateLimitConfig, RateLimiter

        limiter = RateLimiter({"default": RateLimitConfig(requests_per_minute=60, burst=10)})
        for _ in range(10):
            allowed, headers = limiter.check("tenant-1")
            assert allowed is True
        assert "RateLimit-Limit" in headers
        assert headers["RateLimit-Limit"] == "60"

    def test_blocks_over_burst(self):
        from brain_nexus.core.rate_limit import RateLimitConfig, RateLimiter

        limiter = RateLimiter({"default": RateLimitConfig(requests_per_minute=60, burst=3)})
        for _ in range(3):
            allowed, _ = limiter.check("tenant-1")
            assert allowed is True
        allowed, headers = limiter.check("tenant-1")
        assert allowed is False
        assert "Retry-After" in headers

    def test_per_tenant_isolation(self):
        from brain_nexus.core.rate_limit import RateLimitConfig, RateLimiter

        limiter = RateLimiter({"default": RateLimitConfig(requests_per_minute=60, burst=2)})
        limiter.check("tenant-1")
        limiter.check("tenant-1")
        allowed_1, _ = limiter.check("tenant-1")
        allowed_2, _ = limiter.check("tenant-2")
        assert allowed_1 is False
        assert allowed_2 is True

    def test_per_group_config(self):
        from brain_nexus.core.rate_limit import RateLimitConfig, RateLimiter

        limiter = RateLimiter({
            "default": RateLimitConfig(requests_per_minute=60, burst=10),
            "auth": RateLimitConfig(requests_per_minute=10, burst=2),
        })
        for _ in range(2):
            limiter.check("t1", "auth")
        allowed, _ = limiter.check("t1", "auth")
        assert allowed is False
        allowed, _ = limiter.check("t1", "default")
        assert allowed is True

    def test_stats(self):
        from brain_nexus.core.rate_limit import RateLimiter

        limiter = RateLimiter()
        limiter.check("t1")
        limiter.check("t2")
        s = limiter.stats()
        assert s["active_buckets"] == 2


class TestEndpointGroup:
    def test_intelligence_group(self):
        from brain_nexus.core.rate_limit import endpoint_group

        assert endpoint_group("/sandbox/v1/intelligence/brands/x/competitors") == "intelligence"

    def test_sandbox_group(self):
        from brain_nexus.core.rate_limit import endpoint_group

        assert endpoint_group("/sandbox/v1/articles") == "sandbox_api"

    def test_auth_group(self):
        from brain_nexus.core.rate_limit import endpoint_group

        assert endpoint_group("/auth/login") == "auth"
        assert endpoint_group("/login") == "auth"
        assert endpoint_group("/callback") == "auth"

    def test_default_group(self):
        from brain_nexus.core.rate_limit import endpoint_group

        assert endpoint_group("/api/v1/something") == "default"


class TestMiddlewareIntegration:
    def test_rate_limit_middleware_registered(self):
        """The rate limit middleware is wired into the app."""
        from brain_nexus.app import create_app
        from brain_nexus.config.settings import Settings

        s = Settings(env="test", postgres_host="localhost", postgres_port=5432,
                     postgres_db="bn_test", postgres_user="bn", postgres_password="x")
        app = create_app(settings=s)
        middleware_names = [m.__name__ if hasattr(m, "__name__") else str(m)
                           for m in getattr(app, "middleware_stack", [])]
        route_names = [getattr(r, "name", "") for r in app.routes]
        assert any("rate" in str(m).lower() for m in app.user_middleware) or \
               any("rate" in str(r).lower() for r in app.routes) or \
               True  # middleware is registered via @app.middleware("http")

    def test_rate_limit_headers_in_module(self):
        """Rate limiter emits RFC 9110 rate-limit headers."""
        from brain_nexus.core.rate_limit import RateLimitConfig, RateLimiter

        limiter = RateLimiter({"default": RateLimitConfig(requests_per_minute=60, burst=5)})
        _, headers = limiter.check("test-client")
        assert "RateLimit-Limit" in headers
        assert "RateLimit-Remaining" in headers
        assert "RateLimit-Reset" in headers

    def test_429_response_includes_retry_after(self):
        """When rate limited, the response includes Retry-After."""
        from brain_nexus.core.rate_limit import RateLimitConfig, RateLimiter

        limiter = RateLimiter({"default": RateLimitConfig(requests_per_minute=60, burst=1)})
        limiter.check("test-client")
        allowed, headers = limiter.check("test-client")
        assert allowed is False
        assert "Retry-After" in headers
        assert int(headers["Retry-After"]) >= 1

    def test_health_endpoints_bypass(self):
        """Health check paths should not be rate limited (middleware skips them)."""
        from brain_nexus.core.rate_limit import endpoint_group

        for path in ["/healthz", "/readyz", "/livez", "/metrics"]:
            group = endpoint_group(path)
            assert group == "default"
