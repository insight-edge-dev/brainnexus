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

Mission 48 (PROPOSED): ``telegram`` and ``facebook`` (``platforms.channel_adapter``). Each has its own two switches, both 0 as shipped; with one of them
on, on a server, the guarded way to exactly this platform is used, otherwise its stand-in.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Any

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
from brain_nexus.publishing.facebook import api as facebook_api
from brain_nexus.publishing.facebook.adapter import FacebookAdapter
from brain_nexus.publishing.facebook.connections import FacebookStore
from brain_nexus.publishing.facebook.stand_in import FacebookStandIn
from brain_nexus.publishing.platforms.channel_transport import ChannelConfig, ChannelTransport, GuardedTransport, load_channel_config
from brain_nexus.publishing.telegram import api as telegram_api
from brain_nexus.publishing.telegram.adapter import TelegramAdapter
from brain_nexus.publishing.telegram.connections import TelegramStore
from brain_nexus.publishing.telegram.stand_in import TelegramStandIn
from brain_nexus.publishing.whatsapp import config as wa_config
from brain_nexus.publishing.whatsapp.adapter import WhatsAppAdapter
from brain_nexus.publishing.whatsapp.mock_transport import MockGatewayTransport
from brain_nexus.publishing.whatsapp.store import WhatsAppGatewayStore
from brain_nexus.publishing.whatsapp.transport import GatewayTransport, RealGatewayTransport
from brain_nexus.publishing.website.adapter import WebsiteAdapter
from brain_nexus.publishing.website.contract import WebsiteBuilder

_MOCK: MockGoogleTransport | None = None
_WA_MOCK: MockGatewayTransport | None = None
_CHANNELS: dict[str, tuple[str, Any, Any]] = {"telegram": ("Telegram", telegram_api.act, TelegramStandIn), "facebook": ("Facebook", facebook_api.act, FacebookStandIn)}
_CHANNEL_MOCKS: dict[str, Any] = {}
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


def default_channel_transport(cfg: ChannelConfig, db: Database | None = None) -> ChannelTransport:
    """The guarded way when one of the two switches is on and this is a server; else the stand-in of this process."""
    label, act, stand_in = _CHANNELS[cfg.platform]
    if cfg.allowed("read")[0]:
        return GuardedTransport(cfg, label, act, record=asker(db) if db else None)
    with _LOCK:
        return _CHANNEL_MOCKS.setdefault(cfg.platform, stand_in())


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
    telegram: TelegramStore | None = None
    telegram_adapter: TelegramAdapter | None = None
    facebook: FacebookStore | None = None
    facebook_adapter: FacebookAdapter | None = None


def build_services(db: Database, settings: Settings, *, config: YouTubeConfig | None = None,
                   transport: GoogleTransport | None = None, assets: AssetSource | None = None,
                   whatsapp_config: wa_config.WhatsAppGatewayConfig | None = None,
                   whatsapp_transport: GatewayTransport | None = None, website: WebsiteBuilder | None = None,
                   channels: dict[str, tuple[ChannelConfig, ChannelTransport]] | None = None) -> PublishingServices:
    """``channels``: the settings and the way out of ``telegram`` and ``facebook``, as a test gives them. ``website``: a stand-in of the website builder (G46-09). Nobody passes one in the running application: the website stays off."""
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
    def channel(name: str) -> tuple[ChannelConfig, ChannelTransport]:
        if channels and name in channels:
            return channels[name]
        c = load_channel_config(name)
        return c, default_channel_transport(c, db)

    tg = TelegramAdapter(db, TelegramStore(db, settings, *channel("telegram"), cfg), src)
    fb = FacebookAdapter(db, FacebookStore(db, settings, *channel("facebook"), cfg), src)
    reg.register("telegram", lambda: tg)  # Mission 48
    reg.register("facebook", lambda: fb)
    if website is not None:
        if canonical_env(settings.env) in ("staging", "production"):
            raise ValueError("the stand-in of the website is never used on a server")
        reg.register_stand_in("website", WebsiteAdapter(db, website))
    engine = PublishingEngine(db, settings, reg, hooks=[analytics_ingestion_hook, financial.published])
    live = LiveUploads(engine, cfg, tr)
    release = ManualRelease(engine, wa, live=live)
    live.release = release
    engine.live = engine.gate.live = live  # type: ignore[union-attr]
    return PublishingServices(engine, conns, YouTubeAnalytics(conns), yt, cfg, wa_store, wa, release, live, tg.store, tg, fb.store, fb)  # type: ignore[arg-type]


def services_of(app: Any, db: Database, settings: Settings) -> PublishingServices:
    """The one set of services of a running application (its tests put their own there)."""
    s = getattr(app.state, "publishing_services", None)
    if s is None:
        s = app.state.publishing_services = build_services(db, settings)
    return s


__all__ = ["build_services", "services_of", "PublishingServices", "default_transport", "default_channel_transport", "default_whatsapp_transport"]
