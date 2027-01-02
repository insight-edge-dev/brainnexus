"""Typed platform connector descriptors (Final mission fm-5-connectors; sandbox, pre-T00).

One descriptor per known platform (``config.settings.PlatformPolicy.known``). Deterministic code, never an agent,
decides whether a platform may be touched at all:

* ``whatsapp`` / ``youtube``: ENABLED_PLANNING (client planning scope: 7 WhatsApp Channels + 3 YouTube channels,
  ``reference/current_handoff/CLIENT_SCOPE_CONFIRMATION.json``). Live publishing stays OFF; every adapter that could
  reach a platform ships disabled and fails closed.
* ``telegram`` / ``facebook``: ENABLED_PLANNING since Mission 48 (the owner put both into the launch scope; PROPOSED). The connection and the way to
  post are built and tried with a stand-in. As shipped both are closed three times: no Super Admin opened them (``switches.CLOSED_AS_SHIPPED``),
  their own switches are 0, and nobody released a post.
* ``instagram`` / ``x`` / ``google_seo``: DISABLED_BY_SCOPE ("other_platforms_off").
* ``website``: PENDING_SCOPE. It belongs to the scope (G46-09): its contract is built and tried with a stand-in (``publishing.website``).
  What is missing is the real site, the program that builds it and its key; until then nothing reaches it.

``require_enabled`` is the single deny point every platform entry point calls first. Mission 47: with the transaction of the caller it also reads
whether a Super Admin closed the platform (``switches``); what is not built here stays closed whatever a switch says.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

PlatformState = Literal["ENABLED_PLANNING", "DISABLED_BY_SCOPE", "EXCLUDED", "PENDING_SCOPE", "CLOSED"]
CLOSED: Literal["CLOSED"] = "CLOSED"
CLOSED_CODE = "PLATFORM_CLOSED"  # a Super Admin closed it; work that waited goes on when it is open again
PublishingMethod = Literal["MANUAL_ADMIN", "API_PREPARED_DISABLED", "NONE"]
ACCESSED = "2026-12-21"


class SourceRef(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    url: str
    accessed: str = ACCESSED
    note: str


class ConnectorDescriptor(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    platform: str
    label: str
    state: PlatformState
    planning_channel_count: int
    publishing_method: PublishingMethod
    fallback_method: PublishingMethod
    oauth_supported: bool
    analytics_source: Literal["DISABLED", "NONE"]
    feedback_source: Literal["DISABLED", "NONE"]
    live_enabled: Literal[False] = False
    reason: str
    sources: tuple[SourceRef, ...] = ()


WA_NO_API = SourceRef(
    url="https://developers.facebook.com/docs/whatsapp/cloud-api/",
    note="Cloud API overview lists Messaging, Calling and Groups; no Channels/Newsletter publishing API is documented. "
         "RC4 C102: never assume the Business Messaging API is a Channels API; manual admin workflow is the path.")
YT_INSERT = SourceRef(url="https://developers.google.com/youtube/v3/docs/videos/insert",
                      note="videos.insert: OAuth scope youtube.upload (or youtube / youtube.force-ssl / youtubepartner)")

_READ = "2026-12-31"
TG_BOT = SourceRef(url="https://core.telegram.org/bots/api", accessed=_READ,
                   note="Bot API: sendMessage, sendPhoto, sendVideo, sendMediaGroup; a bot posts in a channel as an administrator with can_post_messages")
FB_POSTS = SourceRef(url="https://developers.facebook.com/docs/pages-api/posts", accessed=_READ,
                     note="Pages API: posts of a Page with a Page token; pages_manage_posts, pages_read_engagement, pages_show_list")

DESCRIPTORS: dict[str, ConnectorDescriptor] = {d.platform: d for d in (
    ConnectorDescriptor(
        platform="whatsapp", label="WhatsApp Channels", state="ENABLED_PLANNING", planning_channel_count=7,
        publishing_method="MANUAL_ADMIN", fallback_method="MANUAL_ADMIN", oauth_supported=False,
        analytics_source="DISABLED", feedback_source="DISABLED",
        reason="planning scope; no documented official Channels publishing API: manual admin work order + receipt; "
               "live publishing OFF", sources=(WA_NO_API,)),
    ConnectorDescriptor(
        platform="youtube", label="YouTube", state="ENABLED_PLANNING", planning_channel_count=3,
        publishing_method="API_PREPARED_DISABLED", fallback_method="MANUAL_ADMIN", oauth_supported=True,
        analytics_source="DISABLED", feedback_source="DISABLED",
        reason="planning scope; Data API request prepared but never sent (adapter disabled, live publishing OFF); "
               "OAuth client and channel authorization pending", sources=(YT_INSERT,)),
    *(ConnectorDescriptor(platform=p, label=label, state="DISABLED_BY_SCOPE", planning_channel_count=0,
                          publishing_method="NONE", fallback_method="NONE", oauth_supported=False,
                          analytics_source="NONE", feedback_source="NONE",
                          reason="disabled by client scope (other_platforms_off); no connector, no activation")
      for p, label in (("instagram", "Instagram"), ("x", "X"), ("google_seo", "Google SEO"))),
    ConnectorDescriptor(platform="telegram", label="Telegram", state="ENABLED_PLANNING", planning_channel_count=0,
                        publishing_method="API_PREPARED_DISABLED", fallback_method="NONE", oauth_supported=False,
                        analytics_source="DISABLED", feedback_source="DISABLED",
                        reason="built and tried with a stand-in; posts by a bot that a person adds to the channel; switched off as shipped", sources=(TG_BOT,)),
    ConnectorDescriptor(platform="facebook", label="Facebook", state="ENABLED_PLANNING", planning_channel_count=0,
                        publishing_method="API_PREPARED_DISABLED", fallback_method="NONE", oauth_supported=True,
                        analytics_source="DISABLED", feedback_source="DISABLED",
                        reason="built and tried with a stand-in; needs an app at Meta and Meta's approval of it; switched off as shipped", sources=(FB_POSTS,)),
    ConnectorDescriptor(platform="website", label="Website", state="PENDING_SCOPE", planning_channel_count=0,
                        publishing_method="NONE", fallback_method="NONE", oauth_supported=False,
                        analytics_source="NONE", feedback_source="NONE",
                        reason="the contract for the website is built and tried with a stand-in; it is switched off until the real site, the "
                               "program that builds it and its key are there"),
)}
ENABLED = frozenset(p for p, d in DESCRIPTORS.items() if d.state == "ENABLED_PLANNING")


class PlatformDenied(Exception):
    def __init__(self, platform: str, code: str, message: str):
        super().__init__(message)
        self.platform, self.code, self.message, self.status = platform, code, message, 403


def descriptor(platform: str) -> ConnectorDescriptor | None:
    return DESCRIPTORS.get(platform)


def require_enabled(platform: str, conn: Any = None, tenant: str | None = None) -> ConnectorDescriptor:
    """The deny point. Unknown -> UNKNOWN_PLATFORM; anything not ENABLED_PLANNING -> its own refusal code. With ``conn`` (which carries the claim of
    ``tenant``) also PLATFORM_CLOSED while a Super Admin keeps it closed. Without one only the built scope is asked: such a caller sends nothing."""
    d = DESCRIPTORS.get(platform)
    if d is None:
        raise PlatformDenied(platform, "UNKNOWN_PLATFORM", f"unknown platform {platform!r}")
    if d.state == "PENDING_SCOPE":
        raise PlatformDenied(platform, "WEBSITE_SCOPE_PENDING", d.reason)
    if d.state != "ENABLED_PLANNING":
        raise PlatformDenied(platform, "PLATFORM_DISABLED", d.reason)
    if conn is not None and tenant is not None:
        from brain_nexus.publishing.platforms import switches

        if (why := switches.closed(conn, tenant, platform)):
            raise PlatformDenied(platform, CLOSED_CODE, why)
    return d


__all__ = ["CLOSED", "CLOSED_CODE", "ConnectorDescriptor", "DESCRIPTORS", "ENABLED", "PlatformDenied", "SourceRef", "descriptor",
           "require_enabled", "ACCESSED"]
