"""Adapter registry + destination deny point for the publishing engine (Mission 39 lane YT).

``resolve(platform)`` first calls ``descriptors.require_enabled`` (the single platform deny point): instagram,
facebook, x, telegram, google_seo and website are refused with their own codes before any adapter is even looked
up, so a disabled platform provably cannot reach a delivery even if an adapter were registered for it. An enabled
platform without a registered adapter is refused with ``NO_ADAPTER`` (WhatsApp until its adapter lands).

Adding a platform: implement ``contracts.PlatformAdapter`` in ``publishing/<platform>/adapter.py`` and call
``register("<platform>", factory)`` from the composition root (``engine.service.build_engine``). No engine or
Central Brain change is needed.
"""

from __future__ import annotations

from collections.abc import Callable

from brain_nexus.publishing.engine.contracts import PlatformAdapter
from brain_nexus.publishing.platforms.descriptors import PlatformDenied, require_enabled


class AdapterRegistry:
    def __init__(self) -> None:
        self._factories: dict[str, Callable[[], PlatformAdapter]] = {}
        self._cache: dict[str, PlatformAdapter] = {}

    def register(self, platform: str, factory: Callable[[], PlatformAdapter]) -> None:
        require_enabled(platform)  # a disabled platform can never be registered
        self._factories[platform] = factory
        self._cache.pop(platform, None)

    def platforms(self) -> list[str]:
        return sorted(self._factories)

    def resolve(self, platform: str) -> PlatformAdapter:
        require_enabled(platform)
        if platform not in self._factories:
            raise PlatformDenied(platform, "NO_ADAPTER", f"no publishing adapter is registered for {platform!r}")
        if platform not in self._cache:
            self._cache[platform] = self._factories[platform]()
        return self._cache[platform]


__all__ = ["AdapterRegistry"]
