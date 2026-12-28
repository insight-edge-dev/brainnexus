"""Composition root for the publishing engine (Mission 39 lane YT; sandbox, pre-T00).

Builds the adapter registry and the platform services. New platforms register here (one line each); the engine
and Central Brain are unchanged. Transport selection: the real Google transport only when
``transport.real_transport_allowed`` holds (it never does under test, and ``BN_PROVIDER_REAL_ENABLED`` defaults to
0); the publishing transport on a server where ``BN_YOUTUBE_PUBLISH_ENABLED=1`` (Mission 47; only the publisher worker sends over it); the
connect-only transport where ``BN_YOUTUBE_CONNECT_ENABLED=1``; otherwise the process-wide ``MockGoogleTransport`` (synthetic). A real send is
refused by the gate without the permission of ``live_upload``, whichever it is.

Mission 39 lane WA: platform ``whatsapp`` is served by ``WhatsAppAdapter`` (manual admin work order by default and
as the fallback; the experimental loopback gateway only for accounts an administrator switched to experimental mode,
never in staging/production). Its transport is the in-memory ``MockGatewayTransport`` unless
``whatsapp.config.real_transport_allowed`` holds (never under test).
"""

from __future__ import annotations

import threading
from dataclasses import dataclass

from brain_nexus.config.environment import canonical_env
from brain_nexus.config.settings import Settings
from brain_nexus.core.connector_records import asker
from brain_nexus.infra.db import Database
from brain_nexus.publishing import financial
from brain_nexus.publishing.engine.registry import AdapterRegistry
from brain_nexus.publishing.engine.service import PublishingEngine, analytics_ingestion_hook
from brain_nexus.publishing.youtube.adapter import AssetSource, StoreAssetSource, YouTubeAdapter
from brain_nexus.publishing.youtube.analytics import YouTubeAnalytics
from brain_nexus.publishing.youtube.config import YouTubeConfig, load_youtube_config
from brain_nexus.publishing.youtube.connections import YouTubeConnectionStore
from brain_nexus.publishing.youtube.mock_transport import MockGoogleTransport
from brain_nexus.publishing.youtube.transport import (ConnectOnlyTransport, GoogleTransport, PublishingTransport, RealGoogleTransport,
                                                      connect_allowed, publish_allowed, real_transport_allowed)
from brain_nexus.publishing.live_upload import LiveUploads
from brain_nexus.publishing.manual_release import ManualRelease
from brain_nexus.publishing.whatsapp import config as wa_config
from brain_nexus.publishing.whatsapp.adapter import WhatsAppAdapter
from brain_nexus.publishing.whatsapp.mock_transport import MockGatewayTransport
from brain_nexus.publishing.whatsapp.store import WhatsAppGatewayStore
from brain_nexus.publishing.whatsapp.transport import GatewayTransport, RealGatewayTransport
from brain_nexus.publishing.website.adapter import WebsiteAdapter
from brain_nexus.publishing.website.contract import WebsiteBuilder

_MOCK: MockGoogleTransport | None = None
_WA_MOCK: MockGatewayTransport | None = None
_LOCK = threading.Lock()


def default_transport(cfg: YouTubeConfig, db: Database | None = None) -> GoogleTransport:
    """``db``: where the approved record of the connector stands (Mission 46, T07); without it no real way sends anything."""
    global _MOCK
    if real_transport_allowed(cfg.real_transport_flag)[0]:  # pragma: no cover - never true in the sandbox
        return RealGoogleTransport(cfg.real_transport_flag, record=asker(db) if db else None)
    if publish_allowed(cfg.publish_flag)[0]:  # Mission 47 (PROPOSED)
        return PublishingTransport(cfg.publish_flag, connects=cfg.connect_flag, record=asker(db) if db else None)
    if connect_allowed(cfg.connect_flag)[0]:  # Mission 45 (PROPOSED): a server that may connect channels, and only that
        return ConnectOnlyTransport(cfg.connect_flag, record=asker(db) if db else None)
    with _LOCK:
        if _MOCK is None:
            _MOCK = MockGoogleTransport()
        return _MOCK


def default_whatsapp_transport(cfg: wa_config.WhatsAppGatewayConfig) -> GatewayTransport:
    global _WA_MOCK
    if wa_config.real_transport_allowed(cfg)[0]:  # pragma: no cover - never true in the sandbox tests
        return RealGatewayTransport(cfg)
    with _LOCK:
        if _WA_MOCK is None:
            _WA_MOCK = MockGatewayTransport()
        return _WA_MOCK


@dataclass
class PublishingServices:
    engine: PublishingEngine
    youtube: YouTubeConnectionStore
    youtube_analytics: YouTubeAnalytics
    youtube_adapter: YouTubeAdapter
    config: YouTubeConfig
    whatsapp: WhatsAppGatewayStore | None = None
    whatsapp_adapter: WhatsAppAdapter | None = None
    release: ManualRelease | None = None
    live: LiveUploads | None = None


def build_services(db: Database, settings: Settings, *, config: YouTubeConfig | None = None,
                   transport: GoogleTransport | None = None, assets: AssetSource | None = None,
                   whatsapp_config: wa_config.WhatsAppGatewayConfig | None = None,
                   whatsapp_transport: GatewayTransport | None = None, website: WebsiteBuilder | None = None) -> PublishingServices:
    """``website``: a stand-in of the website builder (G46-09). Nobody passes one in the running application: the website stays off."""
    cfg = config or load_youtube_config()
    tr = transport or default_transport(cfg, db)
    conns = YouTubeConnectionStore(db, settings, cfg, tr)
    src = assets or StoreAssetSource(db)  # Mission 41 lane B: Cloudinary reads check the activation records
    yt = YouTubeAdapter(db, conns, src)
    wcfg = whatsapp_config or wa_config.load_whatsapp_config()
    wa_config.check_deployment(wcfg)  # fail closed: the experimental gateway can never be enabled when deployed
    wa_store = WhatsAppGatewayStore(db, settings, wcfg, whatsapp_transport or default_whatsapp_transport(wcfg))
    wa = WhatsAppAdapter(db, wa_store, src)
    reg = AdapterRegistry()
    reg.register("youtube", lambda: yt)
    reg.register("whatsapp", lambda: wa)  # Mission 39 lane WA: manual work order default + experimental gateway
    if website is not None:
        if canonical_env(settings.env) in ("staging", "production"):
            raise ValueError("the stand-in of the website is never used on a server")
        reg.register_stand_in("website", WebsiteAdapter(db, website))
    engine = PublishingEngine(db, settings, reg, hooks=[analytics_ingestion_hook, financial.published])
    live = LiveUploads(engine, cfg, tr)
    release = ManualRelease(engine, wa, live=live)
    live.release = release
    engine.live = engine.gate.live = live  # type: ignore[union-attr]
    return PublishingServices(engine, conns, YouTubeAnalytics(conns), yt, cfg, wa_store, wa, release, live)


def services_of(app: Any, db: Database, settings: Settings) -> PublishingServices:
    """The one set of services of a running application (its tests put their own there)."""
    s = getattr(app.state, "publishing_services", None)
    if s is None:
        s = app.state.publishing_services = build_services(db, settings)
    return s


__all__ = ["build_services", "services_of", "PublishingServices", "default_transport", "default_whatsapp_transport"]
