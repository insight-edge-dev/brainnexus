"""The platforms on which the application itself may publish, each described once (Mission 47, PROPOSED ADR-0083).

``live_upload``, ``routine``, ``manual_release`` and the worker loops know no platform by name: they ask the ``Route``. A further adapter behind the same
gateway adds one entry here with ``add`` and the same facts to the database function ``publishing_route`` (a migration of its own); the rules for the
first upload, the GO, the standing permission, the daily number and the receipt then count for it without a change. An entry opens nothing: its own
switch (``on``), a connected channel and the recorded decisions of people are asked every time, and without a row in ``publishing_route`` the
database refuses every upload.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import Connection, text

MAYBE_SENT = ("UNCERTAIN", "COMPLETE")  # upload sessions of YouTube after which a video may exist


@dataclass(frozen=True)
class Route:
    platform: str
    formats: tuple[str, ...]
    visibilities: tuple[str, ...]  # the first one counts where a job names none
    first: str  # the visibility of the single first upload of a place
    statement: str  # what the giver of a standing permission confirms
    on: Callable[[Any], bool]  # (live_upload.LiveUploads): the switch of this installation, and a real connection
    sends: Callable[[Any], bool]  # and this program is the one that sends
    channel: Callable[[Connection, str, str], str | None]  # (conn, tenant, account): the really connected channel
    link: Callable[[str], str]  # channel -> its address, as a release names it
    post_link: Callable[[str], str]  # what the platform calls the post -> its address
    plain: Callable[[Mapping[str, Any]], bool]  # the declarations in the content of an ordinary piece
    maybe_sent: Callable[[Connection, str, uuid.UUID], bool]  # (conn, tenant, job): something may exist on the platform
    plan: Callable[..., Any]  # (engine, principal, approval_id=, g=, key=, at=): plan an ordinary piece on the permission ``g``
    path: Any = None  # ``release_platforms``-like rules of a release; ``None``: ``ManualRelease`` has its own


ROUTES: dict[str, Route] = {}


def add(route: Route) -> None:
    if route.platform in ROUTES or route.first not in route.visibilities or not route.formats:
        raise ValueError(f"the route {route.platform} is there already or is not complete")
    ROUTES[route.platform] = route


# ---- YouTube ---------------------------------------------------------------------------------------------------------------
# what the giver of a permission states for every video under it; the AI review looks at the same
DECLARED = {"self_declared_made_for_kids": False, "contains_synthetic_media": True, "paid_promotion": False}


def _yt_on(live: Any) -> bool:
    from brain_nexus.publishing.youtube.transport import publish_allowed

    return publish_allowed(live.config.publish_flag, live.env())[0] and live.transport.synthetic is False


def _yt_channel(conn: Connection, tenant: str, account: str) -> str | None:
    return conn.execute(text("SELECT youtube_channel_id FROM youtube_connections WHERE tenant_id=:t AND account_id=:a AND NOT synthetic AND"
                             " status='connected'"), {"t": tenant, "a": account}).scalar()


def _yt_maybe_sent(conn: Connection, tenant: str, job: uuid.UUID) -> bool:
    return conn.execute(text("SELECT 1 FROM youtube_upload_sessions WHERE tenant_id=:t AND job_id=:j AND state = ANY(:s)"),
                        {"t": tenant, "j": job, "s": list(MAYBE_SENT)}).first() is not None


def _yt_plan(engine: Any, p: Any, *, approval_id: str, g: Mapping[str, Any], key: str, at: datetime) -> Any:
    from brain_nexus.publishing.youtube import from_approved

    return from_approved.plan(engine, p, approval_id=approval_id, account_id=g["account_id"], idempotency_key=key, not_before=at, by_routine=True,
                              decisions={**DECLARED, "privacy_status": g["visibility"]}, only_format=g["format"])


add(Route(
    platform="youtube", formats=("short_video", "long_video"), visibilities=("private", "unlisted", "public"), first="private",
    statement=("I allow the application to publish ordinary pieces on this channel by itself, within these numbers, until I end it. None of them is made for"
               " children or contains paid promotion, and each one is declared as made with AI. Regulated and unclear pieces still wait for a person."),
    on=_yt_on, sends=lambda live: getattr(live.transport, "uploads", False) is True, channel=_yt_channel,
    link=lambda c: f"https://www.youtube.com/channel/{c}", post_link=lambda v: f"https://www.youtube.com/watch?v={v}",
    plain=lambda c: c.get("paid_promotion") is False and c.get("self_declared_made_for_kids") is False and isinstance(c.get("contains_synthetic_media"), bool),
    maybe_sent=_yt_maybe_sent, plan=_yt_plan))

# ---- Telegram and Facebook (Mission 48, PROPOSED): every fact stands in ``platforms.channel_release`` -------------------------------
def _channel_route(platform: str, statement: str, link: Callable[[str], str], post_link: Callable[[str], str], **kw: Any) -> None:
    from brain_nexus.publishing.platforms import channel_release as C

    add(Route(platform=platform, statement=statement, on=C.on(platform), sends=C.sends(platform), channel=C.channel(platform), link=link, post_link=post_link,
              plain=lambda c: c.get("paid_promotion") is False and (platform != "facebook" or c.get("media_type") != "video" or c.get("contains_synthetic_media") is True), maybe_sent=C.maybe_sent, plan=C.plan(platform), path=C.ChannelPath(platform, link), **kw))


_channel_route(
    "telegram", ("I allow the application to publish ordinary pieces in this Telegram channel by itself, within these numbers, until I end it. Every post is public"
                 " at once, and none of them contains paid promotion. Regulated and unclear pieces still wait for a person."),
    lambda c: f"https://t.me/c/{c}", lambda ref: f"https://t.me/c/{-int(ref.partition(':')[0]) - 1_000_000_000_000}/{ref.partition(':')[2]}",
    formats=("text_post", "static_post", "carousel", "short_video", "long_video"), visibilities=("public",), first="public")
_channel_route(
    "facebook", ("I allow the application to publish ordinary pieces on this Facebook Page by itself, within these numbers, until I end it. None of them contains"
                 " paid promotion, and each reel is declared as made with AI. Regulated and unclear pieces still wait for a person."),
    lambda c: f"https://www.facebook.com/{c}", lambda ref: f"https://www.facebook.com/{ref}",
    formats=("text_post", "static_post", "carousel", "short_video"), visibilities=("private", "public"), first="private")


__all__ = ["DECLARED", "ROUTES", "Route", "add"]
