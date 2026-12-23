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


class TestEnvAndKeys:
    def test_enabled_by_default_and_switchable(self):
        from brain_nexus.core.rate_limit import enabled_from_env

        assert enabled_from_env({}) is True
        for off in ("0", "false", "OFF", "no"):
            assert enabled_from_env({"BN_RATE_LIMIT_ENABLED": off}) is False

    def test_scale_multiplies_and_rejects_non_positive(self):
        from brain_nexus.core.rate_limit import DEFAULT_CONFIGS, configs_from_env

        half = configs_from_env({"BN_RATE_LIMIT_SCALE": "0.5"})
        assert half["sandbox_api"].burst == round(DEFAULT_CONFIGS["sandbox_api"].burst * 0.5)
        assert configs_from_env({"BN_RATE_LIMIT_SCALE": "0.0001"})["auth"].burst == 1
        with pytest.raises(ValueError):
            configs_from_env({"BN_RATE_LIMIT_SCALE": "0"})

    def test_credential_key_is_a_digest_never_the_credential(self):
        from brain_nexus.core.rate_limit import credential_key

        k = credential_key("Bearer secret-value", None)
        assert k is not None and "secret-value" not in k
        assert k == credential_key("Bearer secret-value", "ignored-cookie")
        assert k != credential_key("Bearer other", None)
        assert credential_key(None, "cookie-value") not in (None, k)
        assert credential_key("  ", None) is None


def _app(monkeypatch, settings, db, **env):
    from fastapi.testclient import TestClient

    from brain_nexus.app import create_app

    for k, v in env.items():
        monkeypatch.setenv(k, v)
    return TestClient(create_app(settings=settings, db=db))


class TestMiddlewareIntegration:
    def test_unauthenticated_burst_returns_429_with_headers(self, monkeypatch, settings, db):
        c = _app(monkeypatch, settings, db, BN_RATE_LIMIT_SCALE="0.02")  # unauthenticated burst 2
        codes = [c.get("/sandbox/v1/brands").status_code for _ in range(3)]
        assert codes[:2] == [401, 401]
        assert codes[2] == 429
        r = c.get("/sandbox/v1/brands")
        assert r.json()["error_code"] == "RATE_LIMITED"
        assert int(r.headers["Retry-After"]) >= 1
        assert "RateLimit-Limit" in r.headers

    def test_only_a_verified_credential_gets_its_own_bucket(self, monkeypatch, settings, db):
        # Mission 40 recovery: the M40 version of this test asserted that an *invalid* credential got a fresh bucket
        # of its own, which let rotating forged tokens bypass the limiter. Now an unverified credential shares the
        # peer's bucket; a credential earns its own bucket only after authentication verified it.
        from brain_nexus.tests.conftest import TOKENS

        good = {"Authorization": f"Bearer {TOKENS['publisher']}"}
        c = _app(monkeypatch, settings, db, BN_RATE_LIMIT_SCALE="0.02")  # peer burst 2, sandbox_api burst 6
        assert c.get("/sandbox/v1/brands", headers=good).status_code == 200  # 1st use: peer bucket, then verified
        assert c.get("/sandbox/v1/brands").status_code == 401  # anonymous: last peer token
        assert c.get("/sandbox/v1/brands").status_code == 429  # peer bucket empty
        assert c.get("/sandbox/v1/brands", headers={"Authorization": "Bearer not-a-token"}).status_code == 429
        assert all(c.get("/sandbox/v1/brands", headers=good).status_code == 200 for _ in range(5))  # own bucket

    def test_health_bypasses_and_buckets_are_per_app(self, monkeypatch, settings, db):
        c = _app(monkeypatch, settings, db, BN_RATE_LIMIT_SCALE="0.02")
        for _ in range(5):
            c.get("/sandbox/v1/brands")
        assert all(c.get("/healthz").status_code != 429 for _ in range(5))
        fresh = _app(monkeypatch, settings, db, BN_RATE_LIMIT_SCALE="0.02")
        assert fresh.get("/sandbox/v1/brands").status_code == 401

    def test_disabled_never_limits(self, monkeypatch, settings, db):
        c = _app(monkeypatch, settings, db, BN_RATE_LIMIT_SCALE="0.02", BN_RATE_LIMIT_ENABLED="0")
        assert all(c.get("/sandbox/v1/brands").status_code == 401 for _ in range(10))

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
