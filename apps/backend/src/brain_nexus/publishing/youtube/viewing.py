"""Where the viewers of one video came from, and how far they watched (Mission 45, PROPOSED; C062).

Two more answers of the YouTube Analytics API (read 2026-12-27, https://developers.google.com/youtube/analytics/channel_reports and
/dimensions), each for one video over the same days as its other figures (``performance``):

* ``traffic``: views, engaged views and minutes per ``insightTrafficSourceType``.
* ``retention``: ``audienceWatchRatio`` and ``relativeRetentionPerformance`` along ``elapsedVideoTimeRatio``.

What the platform did not answer is "not reported", never 0. Views are not engaged views; both stand under their own name. The share of a
source is its part of the reported views of this video and is compared only with videos of the same format, from ``ENOUGH`` of them on. A
video that is outside all of them gives reason for one question; it names no cause and changes nothing.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from datetime import date, datetime
from statistics import median
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.authz import Principal
from brain_nexus.core.contracts import format_utc
from brain_nexus.publishing.youtube.analytics import YouTubeAnalytics, _num
from brain_nexus.publishing.youtube.connections import YouTubeError
from brain_nexus.publishing.youtube.google_api import ANALYTICS, GoogleApiError
from brain_nexus.publishing.youtube.performance import ENOUGH, PiecePerformance

ASKS = {"traffic": ("insightTrafficSourceType", ("views", "engagedViews", "estimatedMinutesWatched")),
        "retention": ("elapsedVideoTimeRatio", ("audienceWatchRatio", "relativeRetentionPerformance"))}
KEYS = {"views": "views", "engagedViews": "engaged_views", "estimatedMinutesWatched": "minutes", "audienceWatchRatio": "watching",
        "relativeRetentionPerformance": "beside_others"}
SOURCES = {"YT_SEARCH": "YouTube search", "RELATED_VIDEO": "Suggested beside another video", "SUBSCRIBER": "Home page and subscriptions",
           "SHORTS": "Swiping in Shorts", "EXT_URL": "Links on other websites", "YT_CHANNEL": "The channel page", "PLAYLIST": "Playlists",
           "NOTIFICATION": "Notifications", "END_SCREEN": "End screens of other videos", "HASHTAGS": "Hashtag pages", "ADVERTISING": "Advertisements",
           "NO_LINK_EMBEDDED": "Embedded on other websites", "NO_LINK_OTHER": "Unknown to YouTube", "YT_OTHER_PAGE": "Other pages of YouTube",
           "SHORTS_CONTENT_LINKS": "Links in Shorts", "SOUND_PAGE": "Sound pages of Shorts"}
OVER = frozenset({"measured", "not_fetched"})  # the days of the video are over and may be counted


def rows_of(body: dict[str, Any], kind: str) -> list[dict[str, Any]]:
    """The answer as it is stored: one row per source or per part of the video. A column the platform left out is ``None``."""
    dim, metrics = ASKS[kind]
    heads = [h.get("name") for h in body.get("columnHeaders") or [] if isinstance(h, dict)]
    if dim not in heads:
        return []
    out = []
    for r in body.get("rows") or []:
        if not isinstance(r, list) or len(r) != len(heads):
            continue
        at = r[heads.index(dim)] if kind == "traffic" else _num(r[heads.index(dim)])
        if at is None or (kind == "traffic" and not isinstance(at, str)) or (kind == "retention" and not 0 < at <= 1):  # type: ignore[operator]
            continue
        out.append({"at": at, **{KEYS[m]: _num(r[heads.index(m)]) if m in heads else None for m in metrics}})
    return out


def shares(rows: list[dict[str, Any]]) -> dict[str, float]:
    """The part of each source in the reported views; empty when no views were reported."""
    known = {x["at"]: x["views"] for x in rows if x["views"] is not None}
    total = sum(known.values())
    return {k: v / total for k, v in known.items()} if total > 0 else {}


def beside(mine: dict[str, float], others: list[dict[str, float]]) -> tuple[dict[str, float], dict[str, Any] | None]:
    """The middle share of each source in comparable videos, and one question when this video lies outside all of them."""
    if len(others) < ENOUGH or not mine:
        return {}, None
    middle = {k: median(o.get(k, 0.0) for o in others) for k in sorted({*mine, *(k for o in others for k in o)})}
    out = [(abs(mine.get(k, 0.0) - m), k) for k, m in middle.items()
           if mine.get(k, 0.0) > max(o.get(k, 0.0) for o in others) or mine.get(k, 0.0) < min(o.get(k, 0.0) for o in others)]
    if not out:
        return middle, None
    k = max(out)[1]
    more = mine.get(k, 0.0) > middle[k]
    return middle, {"source": k, "more": more, "text": f"This video got a {'larger' if more else 'smaller'} part of its views from “{SOURCES.get(k, k)}” than every one of the"
                    f" {len(others)} comparable videos. Did its subject, title or cover differ, or its day? A planned comparison of one of them can show it."}


class Viewing:
    def __init__(self, analytics: YouTubeAnalytics, clock: Callable[[], datetime] | None = None):
        self.analytics, self.connections, self.pieces = analytics, analytics.connections, PiecePerformance(analytics, clock)

    def _found(self, conn: Connection, p: Principal, account_id: str, job_id: str, days: int) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        every, _ = self.pieces._pieces(conn, p.scope.tenant_id, account_id, days)
        x = next((y for y in every if y["job_id"] == job_id), None)
        if x is None:
            raise YouTubeError(404, "VIDEO_NOT_FOUND", "no published video of this channel belongs to this publication")
        return x, every

    @staticmethod
    def _stored(conn: Connection, tenant: str, account_id: str) -> dict[tuple[str, str, str, str, bool], dict[str, Any]]:
        """The newest answer of each video, kind and time."""
        out: dict[tuple[str, str, str, str, bool], dict[str, Any]] = {}
        for r in conn.execute(text("SELECT DISTINCT ON (video_id, kind, period_start, period_end, synthetic) video_id, kind, period_start, period_end, synthetic, rows,"
                                   " created_at FROM youtube_video_viewing WHERE tenant_id=:t AND account_id=:a ORDER BY video_id, kind, period_start, period_end,"
                                   " synthetic, created_at DESC, viewing_id"), {"t": tenant, "a": account_id}).mappings():
            out[(r["video_id"], r["kind"], r["period_start"].isoformat(), r["period_end"].isoformat(), r["synthetic"])] = dict(r)
        return out

    def view(self, p: Principal, account_id: str, job_id: str, days: int) -> dict[str, Any]:
        PiecePerformance._window(days)
        brand = self.connections.health(p, account_id)["brand_id"]  # scope first: another client's channel is not found
        with self.connections.db.scoped(p.scope.tenant_id, brand) as conn:
            x, every = self._found(conn, p, account_id, job_id, days)
            have = self._stored(conn, p.scope.tenant_id, account_id)

        def got(y: dict[str, Any], kind: str) -> dict[str, Any] | None:
            return have.get((y["video_id"], kind, y["period_start"], y["period_end"], y["synthetic"])) if y["state"] in OVER else None

        def state(r: dict[str, Any] | None) -> dict[str, Any]:
            return {"state": "not_fetched" if r is None else "reported" if r["rows"] else "not_reported", "fetched_at": format_utc(r["created_at"]) if r else None}

        traffic, retention = got(x, "traffic"), got(x, "retention")
        mine = shares(traffic["rows"]) if traffic else {}
        others = [s for y in every if y["job_id"] != job_id and y["format"] == x["format"] and (r := got(y, "traffic")) and (s := shares(r["rows"]))]
        middle, ask = beside(mine, others)
        points = sorted(({"at": r["at"], "watching": r["watching"], "beside_others": r["beside_others"]} for r in retention["rows"]), key=lambda r: r["at"]) if retention else []
        return {"account_id": account_id, "job_id": job_id, "title": x["title"], "format": x["format"], "synthetic": x["synthetic"], "days": days,
                "period_start": x["period_start"], "period_end": x["period_end"], "over": x["state"] in OVER, "state_text": None if x["state"] in OVER else x["state_text"],
                "traffic": {**state(traffic), "sources": sorted(({"source": r["at"], "label": SOURCES.get(r["at"], r["at"]), "views": r["views"], "engaged_views": r["engaged_views"],
                                                                  "minutes": r["minutes"], "share": mine.get(r["at"]), "middle_share": middle.get(r["at"])}
                                                                 for r in (traffic["rows"] if traffic else [])), key=lambda r: (-(r["views"] or 0), r["source"])),
                            "compared_with": len(others) if len(others) >= ENOUGH else 0, "missing": max(0, ENOUGH - len(others)), "question": ask},
                "retention": {**state(retention), "points": points}}

    def fetch(self, p: Principal, account_id: str, job_id: str, days: int) -> dict[str, Any]:
        """Ask the platform twice and store both answers, or neither."""
        PiecePerformance._window(days)
        self.analytics._switched_on(p, account_id)
        brand = self.connections.health(p, account_id)["brand_id"]
        with self.connections.db.scoped(p.scope.tenant_id, brand) as conn:
            x, _ = self._found(conn, p, account_id, job_id, days)
        if x["state"] not in OVER:
            raise YouTubeError(409, "DAYS_NOT_OVER" if x["state"] == "running" else "VIDEO_NOT_COMPARED", x["state_text"])
        tok, row = self.analytics._token(p, account_id)
        syn = self.connections.transport.synthetic
        if syn != x["synthetic"]:
            raise YouTubeError(409, "PRACTICE_AND_REAL", "figures of the stand-in belong only to a practice video, and real ones only to a real video")
        found = {}
        for kind, (dim, metrics) in ASKS.items():
            try:
                r = self.connections.api()._call("GET", ANALYTICS, headers={"Authorization": f"Bearer {tok}"}, params={
                    "ids": "channel==MINE", "startDate": x["period_start"], "endDate": x["period_end"], "metrics": ",".join(metrics), "dimensions": dim,
                    "filters": f"video=={x['video_id']}"})
            except GoogleApiError as e:
                raise YouTubeError(502, f"ANALYTICS_{e.code}", "analytics query failed") from None
            if r.status != 200:
                raise YouTubeError(502, "ANALYTICS_REFUSED", f"analytics query refused (HTTP {r.status})")
            found[kind] = rows_of(r.json(), kind)
        with self.connections.db.scoped(p.scope.tenant_id, brand) as conn:
            for kind, rows in found.items():
                conn.execute(text("INSERT INTO youtube_video_viewing (viewing_id, tenant_id, brand_id, account_id, video_id, kind, period_start, period_end, rows,"
                                  " synthetic, created_by) VALUES (:i, :t, :b, :a, :v, :k, :s, :e, CAST(:r AS jsonb), :syn, :u)"),
                             {"i": uuid.uuid4(), "t": p.scope.tenant_id, "b": brand, "a": account_id, "v": x["video_id"], "k": kind, "s": date.fromisoformat(x["period_start"]),
                              "e": date.fromisoformat(x["period_end"]), "r": json.dumps(rows), "syn": syn, "u": p.actor_id})
            self.connections._audit(conn, p.scope.tenant_id, brand, p.actor_id, "youtube.analytics.viewing", account_id,
                                    {"video_id": x["video_id"], "synthetic": syn, "rows": {k: len(v) for k, v in found.items()}})
        return self.view(p, account_id, job_id, days)


__all__ = ["ASKS", "SOURCES", "Viewing", "beside", "rows_of", "shares"]
