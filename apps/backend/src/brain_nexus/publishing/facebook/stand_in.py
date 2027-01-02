"""A stand-in for Facebook in memory (Mission 48): the documented answers of the Graph API for the requests of ``facebook.api``, and nothing else.

Used wherever the switches are off, and by the tests. Everything it makes is marked as made up. ``authorize`` is what a person does at Facebook; each
account signs in as a person with one Page of its own. ``ended``, ``tasks``, ``withheld``, ``trouble`` and ``reel_ends`` let a test say something else.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from brain_nexus.publishing.facebook.api import GRAPH, UPLOAD, act
from brain_nexus.publishing.youtube.transport import TransportError, TransportResponse

_PART = re.compile(rb'Content-Disposition: form-data; name="([^"]+)"(?:; filename="[^"]*")?(?:\r\nContent-Type: [^\r]*)?\r\n\r\n(.*?)\r\n--', re.DOTALL)
ERRORS = {"rate": (400, 80001), "expired": (401, 190), "forbidden": (403, 200), "refused": (400, 100), "blocked": (400, 368), "duplicate": (400, 506), "busy": (500, 2)}


def _id(seed: str, digits: int = 15) -> str:
    return str(int(hashlib.sha256(seed.encode()).hexdigest(), 16) % (9 * 10 ** (digits - 1)) + 10 ** (digits - 1))


@dataclass
class FacebookStandIn:
    name: str = "mock"
    synthetic: bool = True
    app_id: str = "1000000000000001"
    pages: dict[str, dict[str, Any]] = field(default_factory=dict)  # page id -> name, tasks, posts, reels
    people: dict[str, list[str]] = field(default_factory=dict)  # person -> page ids
    grants: dict[str, tuple[str, list[str]]] = field(default_factory=dict)  # code or token -> (person, scopes)
    page_tokens: dict[str, tuple[str, str, list[str]]] = field(default_factory=dict)  # token -> (page, person, scopes)
    ended: set[str] = field(default_factory=set)
    withheld: set[str] = field(default_factory=set)  # permissions the person does not give
    trouble: list[tuple[str, str]] = field(default_factory=list)  # (request, what happens next): lost, lost-after, or one of ERRORS
    reel_ends: str = "published"  # published | error | working: what becomes of the next films
    hide: bool = False
    seen: list[str] = field(default_factory=list)
    _n: int = 0

    def page(self, name: str, tasks: tuple[str, ...] = ("CREATE_CONTENT", "MANAGE")) -> str:
        pid = _id(f"page:{name}")
        self.pages.setdefault(pid, {"name": name, "tasks": list(tasks), "posts": {}, "reels": {}, "photos": {}})
        return pid

    def person(self, name: str, *pages: str) -> str:
        self.people[name] = list(pages)
        return name

    def authorize(self, scopes: list[str], seed: str) -> str:
        """The person agrees at Facebook. Without a prepared person: one with exactly one Page of its own."""
        if seed not in self.people:
            self.people[seed] = [self.page(f"Page of {seed}")]
        self._n += 1
        code = f"code-{self._n}-{_id(seed, 8)}"
        self.grants[code] = (seed, [s for s in scopes if s not in self.withheld])
        return code

    # ---- the wire ---------------------------------------------------------------------------------------------------
    @staticmethod
    def _yes(body: Any) -> TransportResponse:
        return TransportResponse(200, {}, json.dumps(body).encode())

    @staticmethod
    def _no(kind: str) -> TransportResponse:
        status, code = ERRORS[kind]
        headers = {"X-Business-Use-Case-Usage": json.dumps({"1": [{"type": "pages", "call_count": 100, "estimated_time_to_regain_access": 3}]})} if kind == "rate" else {}
        return TransportResponse(status, headers, json.dumps({"error": {"message": "made up", "type": "OAuthException", "code": code}}).encode())

    def request(self, method: str, url: str, *, headers: Mapping[str, str] | None = None, params: Mapping[str, Any] | None = None,
                form: Mapping[str, str] | None = None, json_body: Any = None, body: bytes | None = None, timeout_s: float = 60.0) -> TransportResponse:
        if act(method, url) is None:
            return self._no("refused")
        f: dict[str, Any] = {**(params or {}), **(form or {})}
        data = body
        if (headers or {}).get("Content-Type", "").startswith("multipart/form-data"):
            data = None
            for k, v in _PART.findall(body or b""):
                if k == b"source":
                    data = v
                else:
                    f[k.decode()] = v.decode("utf-8")
        path = "upload" if UPLOAD.fullmatch(url) else url.removeprefix(GRAPH + "/")
        name = path.split("/")[-1] if "/" in path else "node" if path[0].isdigit() else path
        if name == "video_reels":
            name = f"reel-{f.get('upload_phase')}"
        self.seen.append(name)
        what = next((t[1] for t in self.trouble if t[0] == name), None)
        if what is not None:
            self.trouble.remove((name, what))
        if what == "lost":
            raise TransportError("no answer")
        if what in ERRORS:
            return self._no(what)
        out = self._answer(name, path, url, f, data, headers or {})
        if what == "lost-after":
            raise TransportError("the answer was lost")
        return out

    def _user(self, token: str) -> tuple[str, list[str]] | None:
        return None if token in self.ended else self.grants.get(token)

    def _answer(self, name: str, path: str, url: str, f: dict[str, Any], data: bytes | None, headers: Mapping[str, str]) -> TransportResponse:
        token = str(f.get("access_token") or headers.get("Authorization", "").removeprefix("OAuth "))
        if name == "access_token":
            if f.get("grant_type") == "client_credentials":
                return self._yes({"access_token": f"{self.app_id}|made-up", "token_type": "bearer"})
            got = self.grants.pop(str(f.get("code") or ""), None) if f.get("code") else self._user(str(f.get("fb_exchange_token")))
            if got is None or f.get("client_id") != self.app_id:
                return self._no("refused")
            self._n += 1
            new = f"standin-user-{self._n}-{_id(got[0], 8)}"
            self.grants[new] = got
            return self._yes({"access_token": new, "token_type": "bearer", "expires_in": 5_184_000})
        if name == "debug_token":
            said = str(f.get("input_token"))
            base = {"app_id": self.app_id, "is_valid": said not in self.ended, "expires_at": 0, "data_access_expires_at": 1_900_000_000}
            if said in self.page_tokens:
                pid, who, scopes = self.page_tokens[said]
                return self._yes({"data": {**base, "type": "PAGE", "profile_id": pid, "user_id": _id(who), "scopes": scopes}})
            if said in self.grants:
                return self._yes({"data": {**base, "type": "USER", "user_id": _id(self.grants[said][0]), "scopes": self.grants[said][1]}})
            return self._yes({"data": {**base, "is_valid": False, "scopes": []}})
        if name == "accounts":
            if (u := self._user(token)) is None:
                return self._no("expired")
            out = []
            for pid in self.people[u[0]]:
                t = f"standin-page-{pid}-{_id(u[0], 8)}"
                self.page_tokens[t] = (pid, u[0], u[1])
                out.append({"id": pid, "name": self.pages[pid]["name"], "access_token": t, "tasks": self.pages[pid]["tasks"]})
            return self._yes({"data": out})
        if token in self.ended or token not in self.page_tokens:
            return self._no("expired")
        pid, _, scopes = self.page_tokens[token]
        page = self.pages[pid]
        if name == "me":
            return self._yes({"id": pid, "name": page["name"]})
        if name in ("feed", "photos", "reel-start", "reel-finish") and (
                path.split("/")[0] != pid or "CREATE_CONTENT" not in page["tasks"] or "pages_manage_posts" not in scopes):
            return self._no("forbidden")
        self._n += 1
        now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S+0000")
        if name == "photos":
            x = _id(f"photo:{pid}:{self._n}")
            page["photos"][x] = hashlib.sha256(data or b"").hexdigest()
            return self._yes({"id": x})
        if name == "feed":
            photos = [json.loads(v)["media_fbid"] for k, v in sorted(f.items()) if k.startswith("attached_media[")]
            if any(x not in page["photos"] for x in photos):
                return self._no("refused")
            ref = f"{pid}_{_id(f'post:{pid}:{self._n}')}"
            page["posts"][ref] = {"id": ref, "message": f.get("message"), "from": {"id": pid, "name": page["name"]}, "is_published": f.get("published") == "true",
                                  "is_hidden": self.hide, "created_time": now, "application": {"id": self.app_id}, "photos": [page["photos"][x] for x in photos]}
            return self._yes({"id": ref})
        if name == "reel-start":
            vid = _id(f"reel:{pid}:{self._n}")
            page["reels"][vid] = {"state": "waiting", "asked": 0, "description": None, "created_time": now, "sha256": None}
            return self._yes({"video_id": vid, "upload_url": f"https://rupload.facebook.com/video-upload/{vid}"})
        if name == "upload":
            vid = UPLOAD.fullmatch(url)[1]  # type: ignore[index]
            if vid not in page["reels"] or int(headers.get("file_size", "-1")) != len(data or b""):
                return self._no("refused")
            page["reels"][vid]["sha256"] = hashlib.sha256(data or b"").hexdigest()
            return self._yes({"success": True})
        if name == "reel-finish":
            r = page["reels"].get(str(f.get("video_id")))
            if r is None or r["sha256"] is None:
                return self._no("refused")
            r.update(state="working", description=f.get("description"), wanted="published" if f.get("video_state") == "PUBLISHED" else "draft",
                     ends=self.reel_ends, ai=f.get("is_ai_generated") == "true")
            return self._yes({"success": True})
        if name == "published_posts":
            return self._yes({"data": [{k: p[k] for k in ("id", "message", "created_time", "application")} for p in page["posts"].values() if p["is_published"]]})
        if name == "insights":
            ref = path.split("/")[0]
            return self._yes({"data": [{"name": m, "period": "lifetime", "values": [{"value": {"like": 2} if "reactions" in m else 7}]} for m in str(f["metric"]).split(",")]}) \
                if ref in page["posts"] and "read_insights" in scopes else self._no("forbidden")
        return self._node(page, pid, path)

    def _node(self, page: dict[str, Any], pid: str, ref: str) -> TransportResponse:
        if ref in page["posts"]:
            return self._yes({k: v for k, v in page["posts"][ref].items() if k != "photos"})
        if (r := page["reels"].get(ref)) is None:
            return self._no("refused")
        if r["state"] == "working":
            r["asked"] += 1
            if r["asked"] > 1 and r["ends"] != "working":  # the first look finds it at work
                r["state"] = r["wanted"] if r["ends"] == "published" else "error"
        st = {"waiting": ("upload_complete" if r["sha256"] else "uploading", "not_started", "not_started", None), "working": ("processing", "in_progress", "not_started", None),
              "error": ("error", "error", "not_started", None)}.get(r["state"], ("ready", "complete", "complete", r["state"]))
        return self._yes({"id": ref, "description": r["description"], "from": {"id": pid, "name": page["name"]}, "created_time": r["created_time"], "status": {
            "video_status": st[0], "uploading_phase": {"status": "complete" if r["sha256"] else "in_progress"}, "processing_phase": {"status": st[1]},
            "publishing_phase": {"status": st[2], **({"publish_status": st[3]} if st[3] else {})}}})


__all__ = ["FacebookStandIn"]
