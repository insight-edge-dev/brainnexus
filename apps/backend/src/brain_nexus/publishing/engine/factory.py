"""Composition root for the publishing engine (Mission 39 lane YT; sandbox, pre-T00).

Builds the adapter registry and the platform services. New platforms register here (one line each); the engine
and Central Brain are unchanged. Transport selection: the real Google transport only when
``transport.real_transport_allowed`` holds (it never does under test, and ``BN_PROVIDER_REAL_ENABLED`` defaults to
0); otherwise the process-wide ``MockGoogleTransport`` (synthetic). Live publishing stays refused by the gate either
way.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass

from brain_nexus.config.settings import Settings
from brain_nexus.infra.db import Database
from brain_nexus.publishing.engine.registry import AdapterRegistry
from brain_nexus.publishing.engine.service import PublishingEngine, analytics_ingestion_hook
from brain_nexus.publishing.youtube.adapter import AssetSource, StoreAssetSource, YouTubeAdapter
from brain_nexus.publishing.youtube.analytics import YouTubeAnalytics
from brain_nexus.publishing.youtube.config import YouTubeConfig, load_youtube_config
from brain_nexus.publishing.youtube.connections import YouTubeConnectionStore
from brain_nexus.publishing.youtube.mock_transport import MockGoogleTransport
from brain_nexus.publishing.youtube.transport import GoogleTransport, RealGoogleTransport, real_transport_allowed

_MOCK: MockGoogleTransport | None = None
_LOCK = threading.Lock()


def default_transport(cfg: YouTubeConfig) -> GoogleTransport:
    global _MOCK
    if real_transport_allowed(cfg.real_transport_flag)[0]:  # pragma: no cover - never true in the sandbox
        return RealGoogleTransport(cfg.real_transport_flag)
    with _LOCK:
        if _MOCK is None:
            _MOCK = MockGoogleTransport()
        return _MOCK


@dataclass
class PublishingServices:
    engine: PublishingEngine
    youtube: YouTubeConnectionStore
    youtube_analytics: YouTubeAnalytics
    youtube_adapter: YouTubeAdapter
    config: YouTubeConfig


def build_services(db: Database, settings: Settings, *, config: YouTubeConfig | None = None,
                   transport: GoogleTransport | None = None, assets: AssetSource | None = None) -> PublishingServices:
    cfg = config or load_youtube_config()
    tr = transport or default_transport(cfg)
    conns = YouTubeConnectionStore(db, settings, cfg, tr)
    yt = YouTubeAdapter(db, conns, assets or StoreAssetSource())
    reg = AdapterRegistry()
    reg.register("youtube", lambda: yt)
    # WhatsApp plugs in here next: reg.register("whatsapp", lambda: WhatsAppAdapter(...)) (manual work order path)
    engine = PublishingEngine(db, settings, reg, hooks=[analytics_ingestion_hook])
    return PublishingServices(engine, conns, YouTubeAnalytics(conns), yt, cfg)


__all__ = ["build_services", "PublishingServices", "default_transport"]
