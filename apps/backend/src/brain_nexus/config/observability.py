"""Metrics exposure settings (Mission 39 lane I; sandbox, pre-T00). Pure: ``get(name) -> str | None``; names only.

  BN_METRICS_ENABLED        1|0. Default 1 in development/test (loopback dev stack), 0 in staging/production.
  BN_METRICS_TOKEN          bearer token for the backend ``/metrics`` (secret: app secrets env file, never Git).
                            REQUIRED (>= 32 chars) whenever metrics are enabled in staging/production: the backend
                            sits on the proxy-facing ``edge`` network, so the route is protected even there.
  BN_METRICS_QUEUE_DEPTH    1|0 (default 1): Temporal DescribeTaskQueue for backlog and pollers (cached).
  BN_METRICS_MEDIA_JOBS     1|0 (default 1): media job counts by state (aggregated over clients, cached; no ids).
  BN_METRICS_CACHE_S        seconds the expensive collectors are cached (default 30, 5..600).

Worker health ports serve ``/metrics`` without a token: they listen only on internal networks
(``temporal-rpc``; tools/ci/topology_check.py P3/P4) and expose role, queue, state and slot numbers only.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass, field

from brain_nexus.config.environment import DEPLOYED, ConfigError, canonical_env

MIN_TOKEN = 32
TRUTHY, FALSY = frozenset({"1", "true", "on", "yes"}), frozenset({"0", "false", "off", "no"})


@dataclass(frozen=True)
class MetricsConfig:
    enabled: bool
    token: str | None = field(default=None, repr=False)
    queue_depth: bool = True
    media_jobs: bool = True
    cache_s: float = 30.0

    @property
    def protected(self) -> bool:
        return bool(self.token)


def _flag(get: Callable[[str], str | None], key: str, default: bool) -> bool:
    raw = (get(key) or "").strip().lower()
    if not raw:
        return default
    if raw in TRUTHY:
        return True
    if raw in FALSY:
        return False
    raise ConfigError(f"{key} must be 1 or 0")


def load_metrics_config(get: Callable[[str], str | None] | None = None, env_name: str | None = None) -> MetricsConfig:
    get = get or os.environ.get
    env = canonical_env(env_name if env_name is not None else get("BN_ENV"))
    enabled = _flag(get, "BN_METRICS_ENABLED", env not in DEPLOYED)
    token = (get("BN_METRICS_TOKEN") or "").strip() or None
    if token is not None and (len(token) < MIN_TOKEN or any(c.isspace() for c in token)):
        raise ConfigError(f"BN_METRICS_TOKEN must be at least {MIN_TOKEN} characters without whitespace")
    if enabled and env in DEPLOYED and token is None:
        raise ConfigError(f"{env} exposes /metrics only with BN_METRICS_TOKEN set (or BN_METRICS_ENABLED=0)")
    raw = (get("BN_METRICS_CACHE_S") or "").strip()
    try:
        cache_s = float(raw) if raw else 30.0
    except ValueError:
        raise ConfigError("BN_METRICS_CACHE_S must be a number") from None
    if not 5 <= cache_s <= 600:
        raise ConfigError("BN_METRICS_CACHE_S must be between 5 and 600")
    return MetricsConfig(enabled=enabled, token=token, queue_depth=_flag(get, "BN_METRICS_QUEUE_DEPTH", True),
                         media_jobs=_flag(get, "BN_METRICS_MEDIA_JOBS", True), cache_s=cache_s)


__all__ = ["MIN_TOKEN", "MetricsConfig", "load_metrics_config"]
