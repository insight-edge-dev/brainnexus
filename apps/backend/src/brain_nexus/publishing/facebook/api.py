"""The Graph API of Facebook as this application uses it for one Page (Mission 48, T07, T51; PROPOSED).

Read on 31 December 2026 at developers.facebook.com, Graph API v27.0 of 4 November 2026 (``/docs/graph-api/changelog``):

* Sign-in, ``/docs/facebook-login/guides/advanced/manual-flow`` : the dialog ``www.facebook.com/v27.0/dialog/oauth`` and the exchange of its code at
  ``/oauth/access_token``. ``/docs/facebook-login/guides/access-tokens/get-long-lived`` : ``fb_exchange_token`` gives a token of a person for about 60 days, and
  the Page tokens read with it have no end. ``/docs/facebook-login/guides/access-tokens`` : ``{app id}|{app secret}`` is a token of the app; ``client_credentials``.
  ``debug_token`` (manual flow) says to which app and Page a token belongs, whether it counts, and what was granted.
* ``/docs/graph-api/guides/secure-requests`` : ``appsecret_proof`` is the HMAC-SHA256 of the token with the app secret.
* ``/docs/permissions`` : ``pages_show_list``, ``pages_manage_posts``, ``pages_read_engagement`` for posting and reading back; ``read_insights`` for figures.
  ``/docs/graph-api/overview/access-levels`` : without App Review and Business Verification they work only for people with a role in the app.
  ``/docs/pages-api/posts`` also names ``publish_video`` for videos; ``/docs/permissions`` says it is for live video and the guide of the reels does not ask for
  it, so it is not asked for here.
* Posts, ``/docs/pages-api/posts`` and ``/docs/graph-api/reference/page/feed`` : ``POST /{page}/feed`` with ``message``, ``published`` and ``attached_media``; the
  person needs the task CREATE_CONTENT. ``/docs/graph-api/reference/page/photos`` : ``source`` as multipart, ``published=false``, at most 10 MB, kept about 24 h.
  ``/docs/graph-api/reference/page-post`` : ``from``, ``message``, ``is_published``, ``is_hidden``, ``created_time``, ``permalink_url``.
* Reels, ``/docs/video-api/guides/reels-publishing`` : start, upload to ``rupload.facebook.com``, finish with ``video_state`` DRAFT or PUBLISHED and
  ``is_ai_generated``; the state is read with ``fields=status``. Finish answers only ``success``: the reel is there when its status says so.
* ``/docs/graph-api/reference/insights`` : figures of a post, with ``read_insights``, for Pages of at least 100 people.
* Errors, ``/docs/graph-api/guides/error-handling`` , and limits, ``/docs/graph-api/overview/rate-limiting`` (``estimated_time_to_regain_access`` in minutes).

Not done, because the official pages do not describe it or because it would touch other clients: taking the grant of one Page back
(``DELETE /{user}/permissions`` ends the whole app for that person), publishing a draft reel later, the label of paid partnerships, videos longer than a reel.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import uuid
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

from brain_nexus.publishing.platforms.channel_transport import (
    Act,
    ChannelApiError,
    ChannelTransport,
    ask,
    multipart,
)
from brain_nexus.publishing.youtube.google_api import asked_pause
from brain_nexus.publishing.youtube.transport import TransportResponse

VERSION = "v27.0"
GRAPH = f"https://graph.facebook.com/{VERSION}"
DIALOG = f"https://www.facebook.com/{VERSION}/dialog/oauth"
UPLOAD = re.compile(r"https://rupload\.facebook\.com/video-upload/(?:v[0-9]{1,3}\.[0-9]/)?([0-9]{5,25})")
_SEND = re.compile(re.escape(GRAPH) + r"/[0-9]{5,20}/(feed|photos|video_reels)")
_READ = re.compile(re.escape(GRAPH) + r"/(?:me|debug_token|[0-9]{5,25}(?:_[0-9]{5,20})?(?:/(?:published_posts|insights))?)")
_CONNECT = re.compile(re.escape(GRAPH) + r"/(?:oauth/access_token|me/permissions|me/accounts)")
SUFFIX = {"image/jpeg": "jpg", "image/png": "png"}
POST_FIELDS = "id,message,from,is_published,is_hidden,created_time,permalink_url,application"
_BUSY = frozenset({4, 17, 32, 341})


def act(method: str, url: str) -> Act | None:
    if method == "GET":
        return "connect" if _CONNECT.fullmatch(url) else "read" if _READ.fullmatch(url) else None
    return "send" if method == "POST" and (_SEND.fullmatch(url) or UPLOAD.fullmatch(url)) else None


def _wait(r: TransportResponse) -> float | None:
    """The minutes Facebook names until requests count again, as seconds."""
    try:
        said = json.loads(r.header("X-Business-Use-Case-Usage") or "{}")
        minutes = [x.get("estimated_time_to_regain_access") for v in said.values() for x in v]
    except (ValueError, AttributeError, TypeError):
        minutes = []
    good = [m for m in minutes if isinstance(m, (int, float)) and not isinstance(m, bool) and m > 0]
    return min(max(good) * 60.0, 86400.0) if good else asked_pause(r.header("Retry-After"))


def problem(r: TransportResponse) -> ChannelApiError | None:
    got = r.json()
    e = got.get("error") if isinstance(got, dict) else None
    if not isinstance(e, dict):
        if 200 <= r.status < 300 and isinstance(got, dict) and got:
            return None
        return ChannelApiError("TEMPORARY" if r.status >= 500 else "RATE_LIMITED" if r.status == 429 else "UNREADABLE", said=r.status)
    n = e.get("code")
    if not isinstance(n, int):
        return ChannelApiError("UNREADABLE" if r.status < 500 else "TEMPORARY", said=r.status)
    code = ("UNAUTHENTICATED" if n in (102, 190) else "RATE_LIMITED" if n in _BUSY or 80000 <= n <= 80014 else "TEMPORARY" if n in (1, 2) else
            "FORBIDDEN" if n in (3, 10) or 200 <= n <= 299 else "BLOCKED" if n == 368 else "DUPLICATE" if n == 506 else "TEMPORARY" if r.status >= 500 else "REJECTED")
    return ChannelApiError(code, retry_after_s=_wait(r) if code == "RATE_LIMITED" else None, said=n)


@dataclass(frozen=True)
class FacebookApi:
    transport: ChannelTransport
    app_id: str
    app_secret: str

    def _do(self, method: str, url: str, token: str | None, fields: dict[str, Any] | None = None, *, files: dict[str, tuple[str, str, bytes]] | None = None,
            timeout_s: float = 60.0) -> dict[str, Any]:
        said = {k: v if isinstance(v, str) else json.dumps(v, ensure_ascii=False) for k, v in (fields or {}).items() if v is not None}
        if token is not None:
            said |= {"access_token": token}
            if token != self.app_token:
                said |= {"appsecret_proof": hmac.new(self.app_secret.encode(), token.encode(), hashlib.sha256).hexdigest()}
        if method == "GET":
            r = ask(self.transport, "GET", url, params=said, timeout_s=timeout_s)
        elif files:
            body, kind = multipart(said, files, uuid.uuid4().hex)
            r = ask(self.transport, "POST", url, body=body, headers={"Content-Type": kind}, timeout_s=timeout_s)
        else:
            r = ask(self.transport, "POST", url, form=said, timeout_s=timeout_s)
        if (bad := problem(r)) is not None:
            raise bad
        return r.json()

    @property
    def app_token(self) -> str:
        return f"{self.app_id}|{self.app_secret}"

    # ---- signing in -----------------------------------------------------------------------------------------------
    def dialog(self, *, redirect_uri: str, state: str, scopes: list[str], again: bool) -> str:
        return f"{DIALOG}?" + urlencode({"client_id": self.app_id, "redirect_uri": redirect_uri, "state": state, "response_type": "code", "scope": ",".join(scopes),
                                         **({"auth_type": "rerequest"} if again else {})})

    def _token(self, **said: str) -> str:
        got = self._do("GET", f"{GRAPH}/oauth/access_token", None, {"client_id": self.app_id, "client_secret": self.app_secret, **said})
        if not isinstance(got.get("access_token"), str) or not got["access_token"]:
            raise ChannelApiError("UNREADABLE")
        return got["access_token"]

    def exchange(self, code: str, redirect_uri: str) -> str:
        """The code of the dialog becomes a token of the person that counts for about 60 days."""
        return self._token(grant_type="fb_exchange_token", fb_exchange_token=self._token(redirect_uri=redirect_uri, code=code))

    def check_app(self) -> None:
        """Does Meta know this app and its secret? Changes nothing."""
        self._token(grant_type="client_credentials")

    def debug(self, token: str) -> dict[str, Any]:
        got = self._do("GET", f"{GRAPH}/debug_token", self.app_token, {"input_token": token}).get("data")
        if not isinstance(got, dict):
            raise ChannelApiError("UNREADABLE")
        return got

    def pages(self, user_token: str) -> list[dict[str, Any]]:
        got = self._do("GET", f"{GRAPH}/me/accounts", user_token, {"fields": "id,name,access_token,tasks", "limit": "100"}).get("data")
        if not isinstance(got, list):
            raise ChannelApiError("UNREADABLE")
        return [x for x in got if isinstance(x, dict) and re.fullmatch(r"[0-9]{5,20}", str(x.get("id")))]

    def me(self, token: str) -> dict[str, Any]:
        return self._do("GET", f"{GRAPH}/me", token, {"fields": "id,name"})

    # ---- reading --------------------------------------------------------------------------------------------------
    def post(self, token: str, ref: str) -> dict[str, Any]:
        return self._do("GET", f"{GRAPH}/{ref}", token, {"fields": POST_FIELDS})

    def reel(self, token: str, video_id: str) -> dict[str, Any]:
        return self._do("GET", f"{GRAPH}/{video_id}", token, {"fields": "status,description,from,created_time"})

    def published(self, token: str, page_id: str) -> list[dict[str, Any]]:
        got = self._do("GET", f"{GRAPH}/{page_id}/published_posts", token, {"fields": "id,message,created_time,application", "limit": "100"}).get("data")
        if not isinstance(got, list):
            raise ChannelApiError("UNREADABLE")
        return [x for x in got if isinstance(x, dict)]

    def insights(self, token: str, ref: str, metrics: tuple[str, ...]) -> dict[str, Any]:
        got = self._do("GET", f"{GRAPH}/{ref}/insights", token, {"metric": ",".join(metrics)}).get("data")
        if not isinstance(got, list):
            raise ChannelApiError("UNREADABLE")
        return {str(x.get("name")): ((x.get("values") or [{}])[-1] or {}).get("value") for x in got if isinstance(x, dict)}

    # ---- posting --------------------------------------------------------------------------------------------------
    def _id(self, got: dict[str, Any], key: str = "id") -> str:
        if not re.fullmatch(r"[0-9]{5,25}(_[0-9]{5,20})?", str(got.get(key) or "")):
            raise ChannelApiError("UNREADABLE")
        return str(got[key])

    def photo(self, token: str, page_id: str, mime: str, data: bytes) -> str:
        """Hands over a picture without a post of its own."""
        return self._id(self._do("POST", f"{GRAPH}/{page_id}/photos", token, {"published": "false"}, files={"source": (f"photo.{SUFFIX[mime]}", mime, data)}, timeout_s=180.0))

    def feed(self, token: str, page_id: str, message: str, photos: list[str], *, published: bool) -> str:
        said = {f"attached_media[{i}]": {"media_fbid": x} for i, x in enumerate(photos)}
        return self._id(self._do("POST", f"{GRAPH}/{page_id}/feed", token, {"message": message or None, "published": "true" if published else "false", **said}))

    def reel_start(self, token: str, page_id: str) -> tuple[str, str]:
        got = self._do("POST", f"{GRAPH}/{page_id}/video_reels", token, {"upload_phase": "start"})
        vid, url = self._id(got, "video_id"), str(got.get("upload_url") or "")
        if (m := UPLOAD.fullmatch(url)) is None or m[1] != vid:
            raise ChannelApiError("UNREADABLE")  # the file goes only to the documented place
        return vid, url

    def reel_bytes(self, token: str, url: str, data: bytes) -> None:
        r = ask(self.transport, "POST", url, body=data, headers={"Authorization": f"OAuth {token}", "offset": "0", "file_size": str(len(data))}, timeout_s=1800.0)
        if (bad := problem(r)) is not None:
            raise bad
        if r.json().get("success") is not True:
            raise ChannelApiError("UNREADABLE")

    def reel_finish(self, token: str, page_id: str, video_id: str, words: str, *, published: bool, made_with_ai: bool) -> None:
        got = self._do("POST", f"{GRAPH}/{page_id}/video_reels", token, {
            "video_id": video_id, "upload_phase": "finish", "video_state": "PUBLISHED" if published else "DRAFT", "description": words or None,
            "is_ai_generated": "true" if made_with_ai else "false"}, timeout_s=180.0)
        if got.get("success") is not True:
            raise ChannelApiError("UNREADABLE")


__all__ = ["DIALOG", "GRAPH", "UPLOAD", "FacebookApi", "act", "problem"]
