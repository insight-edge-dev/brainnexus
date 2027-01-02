"""Telegram and Facebook as routes of ``publishing.routes`` (Mission 48, T51; PROPOSED): the facts the common rules ask for, and the path of a release.

The application posts itself, after a named GO or on a standing permission, or nothing is posted: neither platform has a work order by hand here. What is
heavy is imported when it is used, because the registry of routes is read by nearly everything.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import Connection, text

APPLICATION = "application"
LABEL = {"telegram": "Telegram", "facebook": "Facebook"}


def adapter(live: Any, platform: str) -> Any:
    return live.engine.registry.resolve(platform)


def on(platform: str) -> Callable[[Any], bool]:
    """The switch for posting on this platform is 1 here, and the way out is the real one."""
    def ask(live: Any) -> bool:
        store = adapter(live, platform).store
        return store.config.allowed("send", live.env())[0] and store.transport.synthetic is False
    return ask


def sends(platform: str) -> Callable[[Any], bool]:
    return lambda live: getattr(adapter(live, platform).store.transport, "uploads", False) is True


def channel(platform: str) -> Callable[[Connection, str, str], str | None]:
    """The really connected channel, as a release names it: the number of a Telegram channel in its links, or the id of the Page."""
    def ask(conn: Connection, tenant: str, account: str) -> str | None:
        got = conn.execute(text("SELECT external_id FROM channel_connections WHERE tenant_id=:t AND account_id=:a AND platform=:p AND NOT synthetic AND"
                                " status='connected'"), {"t": tenant, "a": account, "p": platform}).scalar()
        return got if got is None or platform != "telegram" else str(-int(got) - 1_000_000_000_000)
    return ask


def maybe_sent(conn: Connection, tenant: str, job: uuid.UUID) -> bool:
    return conn.execute(text("SELECT 1 FROM channel_sends WHERE tenant_id=:t AND job_id=:j AND state IN ('UNCERTAIN', 'SENT')"),
                        {"t": tenant, "j": job}).first() is not None


def plan(platform: str) -> Callable[..., Any]:
    def ask(engine: Any, p: Any, *, approval_id: str, g: Mapping[str, Any], key: str, at: datetime) -> Any:
        from brain_nexus.publishing.platforms import channel_posts

        said: dict[str, Any] = {"paid_promotion": False}
        if platform == "facebook":
            said["privacy_status"] = g["visibility"]
            if g["format"] == "short_video":
                said["contains_synthetic_media"] = True
        return channel_posts.plan(engine, p, platform, approval_id=approval_id, account_id=g["account_id"], idempotency_key=key, not_before=at, by_routine=True,
                                  decisions=said, only_format=g["format"])
    return ask


@dataclass(frozen=True)
class ChannelPath:
    """The rules of a release for one of the two platforms (``release_platforms.ReleasePath``)."""

    platform: str
    link: Callable[[str], str]

    def _no(self, status: int, code: str, message: str) -> Exception:
        from brain_nexus.publishing.release_platforms import ReleaseError

        return ReleaseError(status, code, message)

    def _by_the_application(self) -> Exception:
        return self._no(409, "NO_RELEASE_BY_HAND", f"{LABEL[self.platform]} has no work order by hand: the application posts, or a person posts outside of it")

    def channel(self, conn: Connection, job: dict[str, Any], url: str) -> str:
        now = channel(self.platform)(conn, job["tenant_id"], job["account_id"])
        if now is None or self.link(now) != url:
            raise self._no(409, "OTHER_CHANNEL", "this is not the channel that is really connected to the account of this post")
        return url

    def check(self, conn: Connection, job: dict[str, Any], way: str = "by_hand") -> None:
        from brain_nexus.publishing.platforms import channel_posts

        if way != APPLICATION:
            raise self._by_the_application()
        if (bad := channel_posts.refusal(conn, job)):
            raise self._no(409, *bad)
        c = job["content"]
        if not isinstance(c.get("paid_promotion"), bool):
            raise self._no(409, "DECISION_MISSING", "nobody has decided whether the post contains paid promotion; plan it again")
        if self.platform == "facebook" and c["paid_promotion"]:
            raise self._no(409, "PAID_PARTNERSHIP_BY_HAND", channel_posts.PAID_ON_FACEBOOK)

    def placement(self, conn: Connection, r: dict[str, Any], url: str, visibility: str | None) -> tuple[str, str, dict[str, Any]]:
        raise self._by_the_application()

    def ledger(self, conn: Connection, ctx: Any, state: str, code: str, detail: dict[str, Any], ref: str | None = None) -> None:
        return None  # ``channel_sends`` is written by the adapter

    def package(self, engine: Any, p: Any, job_id: str, release: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
        from brain_nexus.publishing.platforms import channel_posts

        return channel_posts.package(engine, p, job_id, release)


__all__ = ["ChannelPath", "adapter", "channel", "maybe_sent", "on", "plan", "sends"]
