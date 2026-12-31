"""The Bot API of Telegram as this application uses it (Mission 48, T07, T51; PROPOSED).

Read on 31 December 2026, Bot API 10.5 of 22 November 2026:

* https://core.telegram.org/bots/api#making-requests : ``https://api.telegram.org/bot<token>/METHOD``, an answer has ``ok`` and ``result``, a refusal
  ``error_code`` and ``description`` ("its contents are subject to change in the future", so nothing here depends on the text).
* https://core.telegram.org/bots/api#responseparameters : ``retry_after`` is the number of seconds to wait after too many requests.
* https://core.telegram.org/bots/api#getme , #getchat , #getchatmember : who the bot is, what the chat is (``type`` channel, group, supergroup, private),
  and what the bot may do there. #chatmemberadministrator : ``can_post_messages`` is the right to post in a channel.
* https://core.telegram.org/bots/api#sendmessage (1 to 4096 characters), #sendphoto (at most 10 MB, width and height together at most 10000, sides at
  most 1 to 20, caption at most 1024), #sendvideo (MPEG4, at most 50 MB), #sendmediagroup (2 to 10, the caption stands on the first).
* https://core.telegram.org/bots/api#getchatmembercount : how many people are in the chat.
* https://core.telegram.org/bots/faq : not more than about one message in a second in one chat; more leads to error 429.
* https://core.telegram.org/api/bots/ids : a channel has the id -(1000000000000 + its number). https://core.telegram.org/api/links : ``t.me/c/<number>/<post>``.

What the Bot API does not have: reading posts of a channel, looking a post up by its number, views of a post. So an unclear result is settled only by a
person who looks at the channel (``telegram.adapter``), and there are no figures of a single post. Paid sending (``allow_paid_broadcast``) is never used.
"""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass
from typing import Any

from brain_nexus.publishing.platforms.channel_transport import (
    Act,
    ChannelApiError,
    ChannelTransport,
    ask,
    multipart,
)

HOST = "https://api.telegram.org"
TOKEN = re.compile(r"[0-9]{3,20}:[A-Za-z0-9_-]{20,100}")
CHAT = re.compile(r"-1[0-9]{12}")
_URL = re.compile(re.escape(HOST) + r"/bot[0-9]{3,20}:[A-Za-z0-9_-]{20,100}/([A-Za-z]+)")
ACTS: dict[str, Act] = {"getMe": "read", "getChat": "read", "getChatMember": "read", "getChatMemberCount": "read",
                        "sendMessage": "send", "sendPhoto": "send", "sendVideo": "send", "sendMediaGroup": "send"}
SUFFIX = {"image/jpeg": "jpg", "image/png": "png", "video/mp4": "mp4"}


def act(method: str, url: str) -> Act | None:
    m = _URL.fullmatch(url)
    return ACTS.get(m[1]) if m and method == "POST" else None


def number(chat_id: int | str) -> str:
    """The number of a channel in its links, from its id in the Bot API."""
    return str(-int(chat_id) - 1_000_000_000_000)


def chat_of(channel: str) -> str:
    return str(-(int(channel) + 1_000_000_000_000))


@dataclass(frozen=True)
class TelegramApi:
    transport: ChannelTransport
    token: str

    def _call(self, name: str, fields: dict[str, Any], files: dict[str, tuple[str, str, bytes]] | None = None, timeout_s: float = 30.0) -> Any:
        url = f"{HOST}/bot{self.token}/{name}"
        said = {k: v if isinstance(v, str) else json.dumps(v, ensure_ascii=False) for k, v in fields.items() if v is not None}
        if files:
            body, kind = multipart(said, files, uuid.uuid4().hex)
            r = ask(self.transport, "POST", url, body=body, headers={"Content-Type": kind}, timeout_s=timeout_s)
        else:
            r = ask(self.transport, "POST", url, form=said, timeout_s=timeout_s)
        got = r.json()
        if not isinstance(got, dict) or not isinstance(got.get("ok"), bool):
            raise ChannelApiError("TEMPORARY" if r.status >= 500 else "RATE_LIMITED" if r.status == 429 else "UNREADABLE", said=r.status)
        if got["ok"]:
            return got.get("result")
        n = got["error_code"] if isinstance(got.get("error_code"), int) else r.status
        wait = (got.get("parameters") or {}).get("retry_after")
        raise ChannelApiError({401: "UNAUTHENTICATED", 403: "FORBIDDEN", 429: "RATE_LIMITED", 400: "REJECTED", 404: "UNAUTHENTICATED", 413: "REJECTED"}.get(
            n, "TEMPORARY" if n >= 500 else "UNREADABLE"), retry_after_s=min(float(wait), 86400.0) if isinstance(wait, (int, float)) and wait >= 0 else None, said=n)

    # ---- reading --------------------------------------------------------------------------------------------------
    def me(self) -> dict[str, Any]:
        return self._object("getMe", {})

    def chat(self, chat_id: str) -> dict[str, Any]:
        return self._object("getChat", {"chat_id": chat_id})

    def member(self, chat_id: str, user_id: str) -> dict[str, Any]:
        return self._object("getChatMember", {"chat_id": chat_id, "user_id": user_id})

    def members(self, chat_id: str) -> int | None:
        n = self._call("getChatMemberCount", {"chat_id": chat_id})
        return n if isinstance(n, int) and not isinstance(n, bool) else None

    def _object(self, name: str, fields: dict[str, Any]) -> dict[str, Any]:
        got = self._call(name, fields)
        if not isinstance(got, dict):
            raise ChannelApiError("UNREADABLE")
        return got

    # ---- posting --------------------------------------------------------------------------------------------------
    def send_text(self, chat_id: str, text: str) -> Any:
        return self._call("sendMessage", {"chat_id": chat_id, "text": text}, timeout_s=60.0)

    def send_photo(self, chat_id: str, caption: str, mime: str, data: bytes) -> Any:
        return self._call("sendPhoto", {"chat_id": chat_id, "caption": caption or None}, {"photo": (f"photo.{SUFFIX[mime]}", mime, data)}, 180.0)

    def send_video(self, chat_id: str, caption: str, data: bytes, *, width: int | None, height: int | None, seconds: float | None) -> Any:
        return self._call("sendVideo", {"chat_id": chat_id, "caption": caption or None, "width": width, "height": height,
                                        "duration": round(seconds) if seconds else None, "supports_streaming": True},
                          {"video": ("video.mp4", "video/mp4", data)}, 600.0)

    def send_album(self, chat_id: str, caption: str, pictures: list[tuple[str, bytes]]) -> Any:
        media = [{"type": "photo", "media": f"attach://p{i}", **({"caption": caption} if caption and i == 0 else {})} for i in range(len(pictures))]
        return self._call("sendMediaGroup", {"chat_id": chat_id, "media": media},
                          {f"p{i}": (f"photo{i}.{SUFFIX[m]}", m, data) for i, (m, data) in enumerate(pictures)}, 300.0)


__all__ = ["ACTS", "CHAT", "HOST", "TOKEN", "TelegramApi", "act", "chat_of", "number"]
