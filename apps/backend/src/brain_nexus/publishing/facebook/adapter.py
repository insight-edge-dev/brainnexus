"""Posting on one Facebook Page (Mission 48, T51; PROPOSED). The order of a delivery and the record stand in ``platforms.channel_adapter``; the facts about
the Graph API in ``facebook.api``.

``private`` is a post that is not published on the Page: only people who run the Page see it. The first post of a place is always one of those. Every post is
read back: that it stands on exactly this Page, with these words, and is not more visible than people approved.

A reel is not there when Facebook takes the last request: it answers only ``success`` and works on the film. Until its status says that it is published
(or kept as a draft), the job waits (``VIDEO_PROCESSING``). When Facebook says that it failed or was refused, no reel exists.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import text

from brain_nexus.publishing.engine.contracts import DeliveryContext
from brain_nexus.publishing.facebook.connections import INSIGHTS, FacebookStore
from brain_nexus.publishing.platforms import formats
from brain_nexus.publishing.platforms.channel_adapter import (
    PROCESSING,
    ChannelAdapter,
    Looked,
    same_words,
)
from brain_nexus.publishing.platforms.channel_transport import ChannelApiError

LINK = re.compile(r"https://(?:www\.|m\.|web\.)?facebook\.com/(?:reel/)?([0-9]{5,20}(?:_[0-9]{5,20})?)/?")
REF = re.compile(r"[0-9]{5,20}(?:_[0-9]{5,20})?")
MOMENT = timedelta(seconds=60)  # two clocks never agree exactly
METRICS = ("post_media_view", "post_total_media_view_unique", "post_clicks", "post_reactions_by_type_total")
DONE = frozenset({"completed", "complete"})
BROKEN = frozenset({"error", "expired", "upload_failed"})


def _time(v: Any) -> datetime | None:
    try:
        return datetime.strptime(str(v), "%Y-%m-%dT%H:%M:%S%z")
    except ValueError:
        return None


def reel_state(v: dict[str, Any]) -> str:
    """``failed`` | ``published`` | ``draft`` | ``working`` | ``waiting`` (Facebook has the film and says nothing about a post)."""
    s = v.get("status") if isinstance(v.get("status"), dict) else {}
    phases = [s.get(f"{k}_phase") if isinstance(s.get(f"{k}_phase"), dict) else {} for k in ("uploading", "processing", "publishing")]
    if s.get("video_status") in BROKEN or any(p.get("status") == "error" for p in phases) or phases[2].get("publish_status") == "error":
        return "failed"
    if phases[2].get("status") in DONE and phases[2].get("publish_status") in ("published", "draft"):
        return phases[2]["publish_status"]
    return "working" if s.get("video_status") == "processing" or phases[1].get("status") == "in_progress" or phases[2].get("status") == "in_progress" else "waiting"


class FacebookAdapter(ChannelAdapter):
    store: FacebookStore
    platform, name = "facebook", "facebook_graph_api"
    formats_ = ("text_post", "static_post", "carousel", "short_video")
    lookup = oauth = True
    sources = ("https://developers.facebook.com/docs/pages-api/posts", "https://developers.facebook.com/docs/graph-api/reference/page/photos",
               "https://developers.facebook.com/docs/video-api/guides/reels-publishing", "https://developers.facebook.com/docs/graph-api/guides/error-handling")

    def budget_check(self, ctx: DeliveryContext, *, now: datetime) -> str | None:
        """Facebook takes 30 reels of an interface in 24 hours on a Page."""
        if ctx.format != "short_video" or (c := self.store.connection(ctx.tenant_id, ctx.account_id)) is None:
            return None
        with self.db.scoped(ctx.tenant_id, ctx.brand_id) as conn:
            n = conn.execute(text("SELECT count(*) FROM channel_sends WHERE tenant_id=:t AND platform='facebook' AND external_id=:x AND kind='video' AND"
                                  " state IN ('UNCERTAIN', 'SENT') AND sent_at > :since"), {"t": ctx.tenant_id, "x": c["external_id"], "since": now - timedelta(hours=24)}).scalar_one()
        return "QUOTA_EXHAUSTED" if n >= formats.LIMIT[("facebook", "reels_in_24_hours")].value else None  # type: ignore[operator]

    # ---- sending ------------------------------------------------------------------------------------------------
    def _prepare(self, ctx: DeliveryContext, token: str, c: dict[str, Any], m: formats.ChannelPost, data: list[bytes], keep: Callable[[dict[str, Any]], None]) -> dict[str, Any]:
        api = self.store.api()
        if m.media_type == "video":
            ctx.check()
            vid, url = api.reel_start(token, c["external_id"])
            keep({"video_id": vid})
            ctx.check()
            api.reel_bytes(token, url, data[0])
        elif data:
            ids: list[str] = []
            for f, b in zip(m.measured, data, strict=True):
                ctx.check()
                ids.append(api.photo(token, c["external_id"], f.mime_type, b))
                keep({"photos": list(ids)})
        return {}

    def _send(self, token: str, c: dict[str, Any], m: formats.ChannelPost, data: list[bytes], prepared: dict[str, Any]) -> tuple[str | None, dict[str, Any]]:
        api, seen = self.store.api(), m.privacy_status == "public"
        if m.media_type == "video":
            api.reel_finish(token, c["external_id"], prepared["video_id"], m.text, published=seen, made_with_ai=m.contains_synthetic_media is True)
            return None, {}
        return api.feed(token, c["external_id"], m.text, prepared.get("photos") or [], published=seen), {}

    # ---- looking ------------------------------------------------------------------------------------------------
    def _token(self, ctx: DeliveryContext) -> str:
        return self.store.token(ctx.tenant_id, ctx.account_id)[0]

    def _find(self, ctx: DeliveryContext, row: dict[str, Any]) -> Looked:
        api, token = self.store.api(), self._token(ctx)
        if row["kind"] == "video":
            if not (vid := row["prepared"].get("video_id")):
                return Looked("unknown")
            st = reel_state(api.reel(token, vid))
            if st == "failed":
                return Looked("absent", code="PROCESSING_FAILED")
            if st in ("published", "draft"):
                return Looked("found", vid, {"status": st})
            # Facebook took the last request, or works on the film: it goes on. Without an answer and without work nobody knows whether that request arrived
            return Looked("working", vid) if st == "working" or row["code"] == PROCESSING else Looked("unknown")
        if (ctx.content.get("privacy_status") or "private") != "public":
            return Looked("unknown")  # only published posts can be listed
        app = api.app_id
        same = [x for x in api.published(token, row["external_id"]) if same_words(x.get("message"), ctx.content.get("text")) and (at := _time(x.get("created_time"))) is not None
                and at >= row["sent_at"] - MOMENT and str((x.get("application") or {}).get("id") or app) == app and REF.fullmatch(str(x.get("id")))]
        return Looked("found", str(same[0]["id"]), {}) if len(same) == 1 else Looked("unknown")

    def _confirm(self, ctx: DeliveryContext, row: dict[str, Any], ref: str) -> Looked:
        """A person names the post: Facebook has to show it on exactly this Page, with these words, made since the send."""
        if row["kind"] == "video":
            return self._find(ctx, row) if ref == row["prepared"].get("video_id") else Looked("absent", code="NOT_THE_REEL_OF_THIS_JOB")
        try:
            v = self.store.api().post(self._token(ctx), ref)
        except ChannelApiError as e:
            if e.code in ("REJECTED", "NOT_FOUND"):
                return Looked("absent", code="NOT_FOUND_BY_ID")
            raise
        at = _time(v.get("created_time"))
        ok = self._ours(v, row) and same_words(v.get("message"), ctx.content.get("text")) and at is not None and at >= row["sent_at"] - MOMENT
        return Looked("found", ref, {}) if ok else Looked("absent", code="NOT_THE_POST_OF_THIS_JOB")

    @staticmethod
    def _ours(v: dict[str, Any], row: dict[str, Any]) -> bool:
        return str((v.get("from") or {}).get("id")) == row["external_id"]

    def _verify(self, ctx: DeliveryContext, c: dict[str, Any], row: dict[str, Any]) -> tuple[bool, str]:
        api, token, want = self.store.api(), self._token(ctx), ctx.content.get("privacy_status") or "private"
        if row["kind"] == "video":
            v = api.reel(token, row["post_ref"])
            st, words = reel_state(v), v.get("description")
            if st == "failed":
                return False, "PROCESSING_FAILED"
            if st in ("working", "waiting"):
                return False, PROCESSING
            seen, hidden = "public" if st == "published" else "private", False
        else:
            v = api.post(token, row["post_ref"])
            seen, words, hidden = "public" if v.get("is_published") is True else "private", v.get("message"), v.get("is_hidden") is True
        if not self._ours(v, row):
            return False, "POST_ON_ANOTHER_PAGE"
        if not same_words(words, ctx.content.get("text")):
            return False, "WORDS_NOT_AS_APPROVED"
        if seen == "public" and want == "private":
            return False, "VISIBILITY_MORE_OPEN_THAN_APPROVED"
        if want == "public" and seen == "private":
            return False, "POST_IS_NOT_PUBLISHED"
        return (False, "POST_HIDDEN_BY_FACEBOOK") if hidden and want == "public" else (True, "READ_BACK")

    def url(self, ref: str) -> str:
        return f"https://www.facebook.com/{ref}"

    def reference(self, c: dict[str, Any], said: str) -> str | None:
        """The form only: whether the post stands on this Page, Facebook says itself (``_confirm``)."""
        m = LINK.fullmatch(said.strip())
        ref = m[1] if m else said.strip()
        return ref if REF.fullmatch(ref) and ("_" not in ref or ref.split("_")[0] == c["external_id"]) else None

    # ---- figures ------------------------------------------------------------------------------------------------
    def post_figures(self, tenant: str, account_id: str, ref: str, kind: str) -> tuple[dict[str, Any], dict[str, str]]:
        """(figures, why some are missing) of one post, as Facebook gives them. Nothing is estimated, and what it does not name is no zero."""
        def none(why: str) -> tuple[dict[str, Any], dict[str, str]]:
            return dict.fromkeys(METRICS), dict.fromkeys(METRICS, why)

        token, c = self.store.token(tenant, account_id)
        if kind == "video":
            return none("the figures of reels are not read yet")
        if INSIGHTS not in c["granted"]:
            return none("the permission to read figures was not given when the Page was connected")
        try:
            got = self.store.api().insights(token, ref, METRICS)
        except ChannelApiError as e:
            return none(f"Facebook gave no figures ({e.code}). It gives them for Pages that at least 100 people like")
        return {k: got.get(k) for k in METRICS}, {k: "Facebook did not name this figure" for k in METRICS if got.get(k) is None}


__all__ = ["METRICS", "FacebookAdapter", "reel_state"]
