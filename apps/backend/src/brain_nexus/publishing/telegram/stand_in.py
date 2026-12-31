"""A stand-in for Telegram in memory (Mission 48): the documented answers of the Bot API for the requests of ``telegram.api``, and nothing else.

Used wherever the switches are off, and by the tests. Everything it makes is marked as made up. Any well-formed key is a bot, and any channel name is a
channel in which this bot may post, so that a rehearsal needs no preparation; ``chats``, ``ended`` and ``trouble`` let a test say something else.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from brain_nexus.publishing.telegram.api import _URL, act
from brain_nexus.publishing.youtube.transport import TransportError, TransportResponse

_PART = re.compile(rb'Content-Disposition: form-data; name="([^"]+)"(?:; filename="[^"]*")?(?:\r\nContent-Type: [^\r]*)?\r\n\r\n(.*?)\r\n--', re.DOTALL)


def _id(seed: str, digits: int) -> int:
    return int(hashlib.sha256(seed.encode()).hexdigest(), 16) % (9 * 10 ** (digits - 1)) + 10 ** (digits - 1)


@dataclass
class Chat:
    id: int
    title: str
    username: str | None = None
    type: str = "channel"
    members: int = 120
    may_post: dict[int, bool] = field(default_factory=dict)  # bot -> its right; a bot that is missing is no administrator
    posts: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class TelegramStandIn:
    name: str = "mock"
    synthetic: bool = True
    chats: dict[int, Chat] = field(default_factory=dict)
    ended: set[str] = field(default_factory=set)  # keys that do not count any more
    trouble: list[tuple[str, str]] = field(default_factory=list)  # (method, what happens next): lost, lost-after, 500, 400, 429, no-id
    seen: list[str] = field(default_factory=list)  # the methods that were asked, never an address
    retry_after: int = 7

    def channel(self, username: str, *, bot: str | None = None, may_post: bool = True, type: str = "channel") -> Chat:
        c = Chat(-(1_000_000_000_000 + _id(username, 10)), f"Channel {username}", username, type)
        if bot is not None:
            c.may_post[int(bot.partition(":")[0])] = may_post
        self.chats[c.id] = c
        return c

    def _chat(self, said: str, bot: int) -> Chat | None:
        for c in self.chats.values():
            if str(c.id) == said or (c.username and f"@{c.username}".lower() == said.lower()):
                return c
        if said.startswith("@") and "absent" not in said.lower():
            c = self.channel(said[1:])
            c.may_post[bot] = True
            return c
        if said.startswith("-1") and said[1:].isdigit():  # a rehearsal after a restart: the channel of the connection is still there
            c = self.chats[int(said)] = Chat(int(said), "Channel of the stand-in", None, may_post={bot: True})
            return c
        return None

    def request(self, method: str, url: str, *, headers: Mapping[str, str] | None = None, params: Mapping[str, Any] | None = None,
                form: Mapping[str, str] | None = None, json_body: Any = None, body: bytes | None = None, timeout_s: float = 60.0) -> TransportResponse:
        if act(method, url) is None:
            return self._no(404, "Not Found")
        name = _URL.fullmatch(url)[1]  # type: ignore[index]
        token = url.split("/bot", 1)[1].rsplit("/", 1)[0]
        self.seen.append(name)
        what = next((t[1] for t in self.trouble if t[0] == name), None)
        if what is not None:
            self.trouble.remove((name, what))
        if what == "lost":
            raise TransportError("no answer")
        if what == "500":
            return TransportResponse(502, {}, b"<html>Bad Gateway</html>")
        if what == "400":
            return self._no(400, "Bad Request: made up")
        if what == "429":
            return self._no(429, "Too Many Requests", {"retry_after": self.retry_after})
        fields: dict[str, Any] = dict(form or {})
        files: dict[str, bytes] = {}
        if body is not None:
            for k, v in _PART.findall(body):
                key = k.decode()
                if key in ("photo", "video") or re.fullmatch(r"p\d+", key):
                    files[key] = v
                else:
                    fields[key] = v.decode("utf-8")
        out = self._answer(name, token, fields, files)
        if what == "lost-after":
            raise TransportError("the answer was lost")
        if what == "no-id" and out.status == 200:
            got = json.loads(out.body)
            got["result"]["message_id"] = 0
            return TransportResponse(200, {}, json.dumps(got).encode())
        return out

    @staticmethod
    def _no(code: int, why: str, parameters: dict[str, Any] | None = None) -> TransportResponse:
        return TransportResponse(code, {}, json.dumps({"ok": False, "error_code": code, "description": why, **({"parameters": parameters} if parameters else {})}).encode())

    @staticmethod
    def _yes(result: Any) -> TransportResponse:
        return TransportResponse(200, {}, json.dumps({"ok": True, "result": result}).encode())

    def _answer(self, name: str, token: str, f: dict[str, Any], files: dict[str, bytes]) -> TransportResponse:
        if token in self.ended:
            return self._no(401, "Unauthorized")
        bot = int(token.partition(":")[0])
        if name == "getMe":
            return self._yes({"id": bot, "is_bot": True, "first_name": "Rehearsal bot", "username": f"rehearsal_{bot}_bot"})
        c = self._chat(str(f.get("chat_id") or ""), bot)
        if c is None:
            return self._no(400, "Bad Request: chat not found")
        if name == "getChat":
            return self._yes({"id": c.id, "type": c.type, "title": c.title, **({"username": c.username} if c.username else {})})
        if name == "getChatMemberCount":
            return self._yes(c.members)
        if name == "getChatMember":
            right = c.may_post.get(bot)
            who = {"user": {"id": bot, "is_bot": True, "first_name": "Rehearsal bot"}}
            return self._yes({"status": "left", **who} if right is None else
                             {"status": "administrator", **who, "can_be_edited": False, "can_post_messages": right, "can_edit_messages": False})
        if not c.may_post.get(bot):
            return self._no(403, "Forbidden: bot is not a member of the channel chat" if bot not in c.may_post else "Forbidden: not enough rights")
        words = f.get("text") if name == "sendMessage" else f.get("caption")
        if name == "sendMediaGroup":
            media = json.loads(f["media"])
            made = [self._post(c, {"photo": [{"file_id": f"f{i}"}], **({"caption": m["caption"]} if m.get("caption") else {}), "media_group_id": "g1"}, files.get(f"p{i}"))
                    for i, m in enumerate(media)]
            return self._yes(made)
        kind = {"sendMessage": {"text": words}, "sendPhoto": {"photo": [{"file_id": "f"}]}, "sendVideo": {"video": {"file_id": "f"}}}[name]
        return self._yes(self._post(c, {**kind, **({"caption": words} if name != "sendMessage" and words else {})}, files.get("photo") or files.get("video")))

    @staticmethod
    def _post(c: Chat, content: dict[str, Any], data: bytes | None) -> dict[str, Any]:
        said = {"message_id": len(c.posts) + 101, "date": 1_798_000_000 + len(c.posts), "chat": {"id": c.id, "type": c.type, "title": c.title,
                **({"username": c.username} if c.username else {})}, **content}
        c.posts.append({**said, "sha256": hashlib.sha256(data).hexdigest() if data is not None else None})
        return said


__all__ = ["Chat", "TelegramStandIn"]
