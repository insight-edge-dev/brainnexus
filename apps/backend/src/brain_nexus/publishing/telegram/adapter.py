"""Posting to one Telegram channel (Mission 48, T51; PROPOSED). The order of a delivery and the record stand in ``platforms.channel_adapter``; the facts about
the Bot API in ``telegram.api``.

The answer of Telegram to the one request is the message itself: its number, its chat and its words. That is the receipt. The Bot API cannot look a post up
afterwards, so after a lost answer nobody but a person can say whether the post is there: the job waits, nothing is sent again, and the person who looks at
the channel names the post, or a second person confirms that there is none.
"""

from __future__ import annotations

import re
from typing import Any

from brain_nexus.publishing.engine.contracts import DeliveryContext
from brain_nexus.publishing.platforms import formats
from brain_nexus.publishing.platforms.channel_adapter import (
    BY_PERSON,
    ChannelAdapter,
    same_words,
)
from brain_nexus.publishing.platforms.channel_transport import ChannelApiError
from brain_nexus.publishing.telegram.api import TelegramApi, chat_of, number
from brain_nexus.publishing.telegram.connections import TelegramStore

REF = re.compile(r"(-1[0-9]{12}):([1-9][0-9]{0,9})")
POST = re.compile(r"https?://t\.me/(?:c/([1-9][0-9]{0,11})|([A-Za-z][A-Za-z0-9_]{3,31}))/([1-9][0-9]{0,9})/?(?:\?single)?")


class TelegramAdapter(ChannelAdapter):
    store: TelegramStore
    platform, name = "telegram", "telegram_bot_api"
    formats_ = ("text_post", "static_post", "carousel", "short_video", "long_video")
    sources = ("https://core.telegram.org/bots/api", "https://core.telegram.org/bots/faq", "https://core.telegram.org/api/links")

    def _send(self, token: str, c: dict[str, Any], m: formats.ChannelPost, data: list[bytes], prepared: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        api, chat = TelegramApi(self.store.transport, token), c["external_id"]
        if m.media_type == "none":
            got = api.send_text(chat, m.text)
        elif m.media_type == "image":
            got = api.send_photo(chat, m.text, m.measured[0].mime_type, data[0])
        elif m.media_type == "video":
            f = m.measured[0]
            got = api.send_video(chat, m.text, data[0], width=f.width, height=f.height, seconds=f.duration_seconds)
        else:
            got = api.send_album(chat, m.text, [(f.mime_type, b) for f, b in zip(m.measured, data, strict=True)])
        made = got if isinstance(got, list) else [got]
        ids = [x.get("message_id") for x in made if isinstance(x, dict)]
        # a number of 0 means that Telegram has not posted it yet (documented for long videos): then it is not known which post it becomes
        if len(ids) != max(1, len(m.files)) or not all(isinstance(i, int) and not isinstance(i, bool) and i > 0 for i in ids):
            raise ChannelApiError("UNREADABLE")
        where = str((made[0].get("chat") or {}).get("id"))
        return f"{where if REF.fullmatch(f'{where}:1') else chat}:{ids[0]}", {
            "chat_id": where, "message_ids": ids, "date": made[0].get("date"), "words": made[0].get("text") or made[0].get("caption") or ""}

    def _verify(self, ctx: DeliveryContext, c: dict[str, Any], row: dict[str, Any]) -> tuple[bool, str]:
        said = row["answer"] or {}
        if said.get(BY_PERSON):  # Telegram cannot be asked: a person saw the post, and the record says who
            return True, "NAMED_BY_A_PERSON"
        if said.get("chat_id") != c["external_id"]:
            return False, "POST_IN_ANOTHER_CHAT"
        if not same_words(said.get("words"), ctx.content.get("text")):
            return False, "WORDS_NOT_AS_APPROVED"
        return True, "CONFIRMED_BY_THE_ANSWER"

    def url(self, ref: str) -> str:
        chat, _, n = ref.partition(":")
        return f"https://t.me/c/{number(chat)}/{n}"

    def reference(self, c: dict[str, Any], said: str) -> str | None:
        if (m := REF.fullmatch(said.strip())):
            ref = said.strip()
            return ref if m[1] == c["external_id"] else None
        if (m := POST.fullmatch(said.strip())) is None:
            return None
        ours = chat_of(m[1]) == c["external_id"] if m[1] else bool(c.get("username")) and m[2].lower() == str(c["username"]).lower()
        return f"{c['external_id']}:{m[3]}" if ours else None

    def figures(self, tenant: str, account_id: str) -> tuple[dict[str, Any], dict[str, str], dict[str, Any]]:
        """(figures, why some are missing, connection) of the channel. Telegram tells a bot how many people are in the channel, and nothing about a post."""
        token, c, _ = self.store.verified(tenant, account_id)
        try:
            n = TelegramApi(self.store.transport, token).members(c["external_id"])
        except ChannelApiError as e:
            return {"members": None}, {"members": f"Telegram gave no number ({e.code})"}, c
        return {"members": n}, {} if n is not None else {"members": "Telegram gave no number"}, c


__all__ = ["TelegramAdapter"]
