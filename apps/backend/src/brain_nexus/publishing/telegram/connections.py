"""Connecting a Telegram channel (Mission 48, T07; PROPOSED). Migration 0137; the shared rules stand in ``platforms.channel_store``.

A person makes a bot in Telegram, adds it to the channel as an administrator who may post, and gives its key and the channel here. Then Telegram itself is
asked: who the bot is, that the chat is a channel (never a group or a private chat), and that exactly this bot may post there. Only then the key goes into
the vault, and the account is bound to the id of the channel, which never changes, not to its name. Taking the access back destroys the stored key; a bot
key has no end and only the person who made the bot can end it at Telegram.
"""

from __future__ import annotations

import re
from typing import Any, ClassVar

from brain_nexus.core.authz import Principal
from brain_nexus.publishing.platforms.channel_store import (
    OTHER_CHANNEL,
    RIGHT_MISSING,
    ChannelError,
    ChannelStore,
    Found,
)
from brain_nexus.publishing.platforms.channel_transport import ChannelApiError
from brain_nexus.publishing.telegram.api import CHAT, TOKEN, TelegramApi, chat_of

NAME = re.compile(r"@?([A-Za-z][A-Za-z0-9_]{3,31})")
LINK = re.compile(r"https?://t\.me/(?:c/([1-9][0-9]{0,11})|([A-Za-z][A-Za-z0-9_]{3,31}))(?:/[0-9]+)?/?")
RIGHT = "can_post_messages"


def target(channel: str) -> str:
    """What a person typed, as the Bot API wants it: the id of the channel, or @ and its public name."""
    said = channel.strip()
    if CHAT.fullmatch(said):
        return said
    if (m := LINK.fullmatch(said)):
        return chat_of(m[1]) if m[1] else f"@{m[2]}"
    if (m := NAME.fullmatch(said)):
        return f"@{m[1]}"
    raise ChannelError(422, "CHANNEL_INVALID", "give the public name of the channel (@name), its link, or its id that begins with -100")


class TelegramStore(ChannelStore):
    platform, label = "telegram", "Telegram"
    SAYS: ClassVar[dict[str, str]] = {**ChannelStore.SAYS, "KEY_REFUSED": "Telegram does not accept the key of the bot any more: make a new key in Telegram and connect again",
            "RIGHT_MISSING": "the bot may not post in this channel any more: give it the right to post in Telegram, then check again",
            "CHANNEL_MISMATCH": "the bound chat is not a channel this bot can see any more: look at the channel in Telegram, then check again"}
    AT_THE_PLATFORM = "Remove the bot from the channel in Telegram, or end its key there, so that a copy of the key is worth nothing."

    def api(self, token: str) -> TelegramApi:
        return TelegramApi(self.transport, token)

    def _found(self, api: TelegramApi, chat_id: str) -> Found:
        me = api.me()
        if me.get("is_bot") is not True or not isinstance(me.get("id"), int):
            raise ChannelApiError("UNREADABLE")
        try:
            chat = api.chat(chat_id)
            if chat.get("type") != "channel" or not CHAT.fullmatch(str(chat.get("id"))):
                raise ChannelError(422, OTHER_CHANNEL, "this is not a Telegram channel. The application posts to channels only, never to a group or a person")
            mine = api.member(str(chat["id"]), str(me["id"]))
        except ChannelApiError as e:
            if e.code not in ("REJECTED", "FORBIDDEN"):
                raise
            raise ChannelError(422, OTHER_CHANNEL, "Telegram does not show this channel to the bot: check the name, and add the bot to the channel as an administrator") from None
        if mine.get("status") != "administrator" or mine.get(RIGHT) is not True:
            raise ChannelError(422, RIGHT_MISSING, "the bot may not post in this channel: make it an administrator with the right to post messages")
        return Found(str(chat["id"]), chat.get("title"), chat.get("username"), str(me["id"]), me.get("username"),
                     tuple(sorted(k for k, v in mine.items() if k.startswith("can_") and v is True)))

    def look(self, token: str, c: dict[str, Any]) -> Found:
        found = self._found(self.api(token), c["external_id"])
        if found.operator_id != c["operator_id"]:
            raise ChannelError(409, OTHER_CHANNEL, "the key belongs to another bot than the one that was connected")
        return found

    def expected(self, acct: dict[str, Any], cur: dict[str, Any] | None) -> str | None:
        return cur["external_id"] if cur else acct["handle"] if CHAT.fullmatch(str(acct["handle"])) else None

    def connect(self, p: Principal, account_id: str, *, bot_token: str, channel: str) -> dict[str, Any]:
        acct, _ = self.to_connect(p, account_id)
        token, chat = bot_token.strip(), target(channel)
        if not TOKEN.fullmatch(token):
            raise ChannelError(422, "BOT_TOKEN_INVALID", "this is not the key of a Telegram bot; BotFather shows it as digits, a colon and letters")
        try:
            found = self._found(self.api(token), chat)
        except ChannelApiError as e:
            if e.code == "UNAUTHENTICATED":
                raise ChannelError(422, "BOT_TOKEN_REFUSED", "Telegram does not know this key. Copy it again from BotFather") from None
            raise ChannelError(409 if e.code == "OFF" else 502, f"CHANNEL_CHECK_{e.code}", str(e.said) if e.code == "OFF" else
                               "Telegram gave no usable answer. Nothing was stored; try again later", again=True, retry_after_s=e.retry_after_s) from None
        except ChannelError as e:
            raise ChannelError(e.status, e.code.removeprefix("ACCOUNT_"), e.message) from None  # nothing is connected yet: no state of the account
        handle = str(acct["handle"] or "")
        if handle.startswith("@") and handle[1:].lower() != str(found.username or "").lower():
            raise ChannelError(409, "CHANNEL_MISMATCH", "the account has another channel name in its record than this channel has")
        return self.bind(p, account_id, token, found)


__all__ = ["RIGHT", "TelegramStore", "target"]
