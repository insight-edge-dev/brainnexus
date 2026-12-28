"""YouTube Analytics API + Reporting API ingestion for authorized channels (Mission 39 lane YT; sandbox, pre-T00).

Sources (accessed 2026-12-22):

* Analytics API ``reports.query`` (``GET https://youtubeanalytics.googleapis.com/v2/reports``,
  ``ids=channel==MINE``) and metric names ``views``, ``estimatedMinutesWatched``, ``averageViewDuration``,
  ``subscribersGained``, ``subscribersLost``, ``likes``, ``comments``, ``shares``:
  https://developers.google.com/youtube/analytics/metrics . That page lists **no** thumbnail-impressions or
  impressions click-through-rate metric (``adImpressions`` is ad inventory, not reach).
* Reporting API reach report ``channel_reach_basic_a1`` (dimensions date, channel_id, video_id; metrics
  ``video_thumbnail_impressions``, ``video_thumbnail_impressions_ctr``) and ``channel_basic_a3``:
  https://developers.google.com/youtube/reporting/v1/reports/channel_reports . Impressions and CTR are therefore
  ingested **only** from the Reporting API (bulk, daily, delayed) and marked ``REPORTING_API_ONLY`` elsewhere.

Rules: a metric the API did not return is ``None`` with availability ``NOT_REPORTED`` (never 0); an empty CSV cell
is ``None``. Snapshots are append-only. All answers for one channel or video, period and source are one series: a changed
answer is its next revision, replaces the one before and is never added (Mission 45). Every reader says how old a figure is. Insights are **PROPOSALS only**
(``status: PROPOSED``, ``applied: false``): nothing here changes a prompt, strategy, schedule or memory. They can be
exported as W16 ``MetricObservationIn`` observations for the existing human-approved analytics path.

Figures of a video belong to the piece whose publication job of the same account carries that video ID (Mission 45). Figures of
the stand-in for Google belong only to a delivery to the stand-in, real ones only to a real upload; the two are never compared.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import text

from brain_nexus.core import property_gate
from brain_nexus.core.authz import Principal
from brain_nexus.core.contracts import format_utc
from brain_nexus.publishing.youtube.connections import ANALYTICS_SCOPE, YouTubeConnectionStore, YouTubeError
from brain_nexus.publishing.youtube.google_api import ANALYTICS, REPORTING, GoogleApiError

ANALYTICS_METRICS = ("views", "estimatedMinutesWatched", "averageViewDuration", "subscribersGained",
                     "subscribersLost", "likes", "comments", "shares")
REPORTING_ONLY = ("video_thumbnail_impressions", "video_thumbnail_impressions_ctr")
REACH_REPORT = "channel_reach_basic_a1"
UNITS = {"views": "count", "estimatedMinutesWatched": "minutes", "averageViewDuration": "seconds",
         "subscribersGained": "count", "subscribersLost": "count", "likes": "count", "comments": "count",
         "shares": "count", "video_thumbnail_impressions": "count", "video_thumbnail_impressions_ctr": "ratio"}
SNAKE = {"views": "views", "estimatedMinutesWatched": "estimated_minutes_watched",
         "averageViewDuration": "average_view_duration_seconds", "subscribersGained": "subscribers_gained",
         "subscribersLost": "subscribers_lost", "likes": "likes", "comments": "comments", "shares": "shares",
         "video_thumbnail_impressions": "thumbnail_impressions", "video_thumbnail_impressions_ctr":
             "thumbnail_impressions_ctr"}


CONFIRM_AFTER = timedelta(hours=20)
FRESH_FOR = timedelta(hours=72)
# does the account still have a grant for the channel of these figures, at the time :at?
LIVE = ("EXISTS (SELECT 1 FROM youtube_connections k WHERE k.tenant_id = s.tenant_id AND k.account_id = c.account_id AND"
        " k.youtube_channel_id = s.youtube_channel_id AND k.connected_at <= :at AND (k.revoked_at IS NULL OR k.revoked_at > :at)"
        " AND (:past OR k.status = 'connected'))")


def state_of(fetched_at: datetime, live: bool, at: datetime) -> str:
    """``current``; ``old``: nobody asked the platform for three days; ``ended``: the channel is no longer connected, so these are
    the last known figures. Figures that were never reported are ``None`` and never have a state."""
    return "ended" if not live else "old" if fetched_at < at - FRESH_FOR else "current"


def _stand(s: dict[str, Any] | None) -> dict[str, Any] | None:
    return {k: s[k] for k in ("state", "fetched_at", "revision")} if s else None


def _num(v: Any) -> float | None:
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    try:
        n = float(v)
    except (TypeError, ValueError):
        return None
    return n if math.isfinite(n) else None  # "nan" and "inf" are no figures


def _sha(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def parse_result_table(body: dict[str, Any], requested: tuple[str, ...]) -> tuple[dict[str, float | None],
                                                                                  dict[str, str]]:
    headers = [h.get("name") for h in body.get("columnHeaders") or [] if isinstance(h, dict)]
    rows = body.get("rows") or []
    metrics: dict[str, float | None] = {SNAKE[m]: None for m in requested}
    avail: dict[str, str] = {SNAKE[m]: "NOT_REPORTED" for m in requested}
    if rows and isinstance(rows[0], list):
        for m in requested:
            if m in headers and headers.index(m) < len(rows[0]):
                v = _num(rows[0][headers.index(m)])
                metrics[SNAKE[m]] = v
                avail[SNAKE[m]] = "REPORTED" if v is not None else "NOT_REPORTED"
    for m in REPORTING_ONLY:
        metrics[SNAKE[m]] = None
        avail[SNAKE[m]] = "REPORTING_API_ONLY"
    return metrics, avail


@dataclass
class YouTubeAnalytics:
    connections: YouTubeConnectionStore

    def _token(self, p: Principal, account_id: str) -> tuple[str, dict[str, Any]]:
        h = self.connections.health(p, account_id)  # scope + platform checks
        c = h["connection"]
        if c is None or c["status"] != "connected":
            raise YouTubeError(409, "ACCOUNT_NOT_CONNECTED", "connect the channel first")
        if ANALYTICS_SCOPE not in c["granted_scopes"]:
            raise YouTubeError(409, "ANALYTICS_SCOPE_NOT_GRANTED", "yt-analytics.readonly was not granted")
        tok, row = self.connections.access_token(p.scope.tenant_id, account_id)
        return tok, row

    def _store(self, p: Principal, row: dict[str, Any], *, level: str, video_id: str | None, source: str,
               start: date, end: date, metrics: dict, avail: dict) -> tuple[bool, dict[str, Any]]:
        tenant = p.scope.tenant_id
        sha = _sha({"m": metrics, "a": avail})
        sid, now = uuid.uuid4(), datetime.now(timezone.utc)
        syn = self.connections.transport.synthetic
        a = {"t": tenant, "ch": row["youtube_channel_id"], "l": level, "v": video_id, "s": source, "ps": start, "pe": end, "syn": syn}
        with self.connections.db.scoped(tenant, row["brand_id"]) as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('figures:' || :k))"), {"k": json.dumps(a, default=str)})
            last = conn.execute(text(
                "SELECT snapshot_id, revision, content_sha256, created_at FROM youtube_analytics_snapshots WHERE tenant_id=:t AND"
                " youtube_channel_id=:ch AND level=:l AND coalesce(video_id,'')=coalesce(:v,'') AND source=:s AND period_start=:ps"
                " AND period_end=:pe AND synthetic=:syn ORDER BY revision DESC LIMIT 1"), a).mappings().first()
            # the same answer within a day is a repetition; later it is stored again, so that its age stays true
            created = last is None or last["content_sha256"] != sha or last["created_at"] < now - CONFIRM_AFTER
            if created:
                revision = 1 + (last["revision"] if last else 0)
                conn.execute(text(
                    "INSERT INTO youtube_analytics_snapshots (snapshot_id, tenant_id, brand_id, connection_id,"
                    " youtube_channel_id, level, video_id, source, period_start, period_end, metrics, availability,"
                    " content_sha256, synthetic, created_by, revision, created_at) VALUES (:i, :t, :b, :c, :ch, :l, :v, :s, :ps, :pe,"
                    " CAST(:m AS jsonb), CAST(:a AS jsonb), :h, :syn, :u, :r, :now)"),
                    {**a, "i": sid, "b": row["brand_id"], "c": row["connection_id"], "m": json.dumps(metrics),
                     "a": json.dumps(avail), "h": sha, "u": p.actor_id, "r": revision, "now": now})
                self.connections._audit(conn, tenant, row["brand_id"], p.actor_id, "youtube.analytics.ingested",
                                        row["account_id"], {"source": source, "level": level, "synthetic": syn, "revision": revision,
                                                            "reported": sorted(k for k, v in avail.items()
                                                                               if v == "REPORTED")})
                fetched = now
            else:
                sid, revision, fetched = last["snapshot_id"], last["revision"], last["created_at"]
        return created, {"snapshot_id": str(sid), "account_id": row["account_id"], "level": level,
                         "video_id": video_id, "source": source, "period_start": start.isoformat(),
                         "period_end": end.isoformat(), "metrics": metrics, "availability": avail,
                         "synthetic": syn, "content_sha256": sha, "revision": revision, "fetched_at": format_utc(fetched),
                         "state": state_of(fetched, True, now), "superseded": False}

    def _switched_on(self, p: Principal, account_id: str) -> None:
        """Mission 45: figures are fetched only while "analytics" is on for the property of this account. An account that is
        not in the caller's client is left to ``_token``, which gives the same answer for all of those."""
        with self.connections.db.scoped(p.scope.tenant_id) as conn:
            a = conn.execute(text("SELECT brand_id, property_id FROM social_accounts WHERE tenant_id=:t AND account_id=:a"),
                             {"t": p.scope.tenant_id, "a": account_id}).first()
            may = property_gate.check(conn, p.scope.tenant_id, a[0], "analytics", a[1]) if a else None
        if may is not None and not may.allowed:
            raise YouTubeError(409, str(may.code), str(may.message))

    def ingest(self, p: Principal, account_id: str, *, start: date, end: date,
               video_id: str | None = None) -> tuple[bool, dict[str, Any]]:
        if end < start:
            raise YouTubeError(422, "VALIDATION_FAILED", "end before start")
        self._switched_on(p, account_id)
        if video_id is not None:
            self.connections.health(p, account_id)  # scope first: another client's video is not even looked up
            with self.connections.db.scoped(p.scope.tenant_id) as conn:
                if conn.execute(text("SELECT 1 FROM publication_jobs WHERE tenant_id=:t AND account_id=:a AND platform='youtube'"
                                     " AND state='PUBLISHED' AND platform_ref=:v"),
                                {"t": p.scope.tenant_id, "a": account_id, "v": video_id}).first() is None:
                    raise YouTubeError(404, "VIDEO_NOT_FOUND", "no publication of this account has this video ID")
        tok, row = self._token(p, account_id)
        params = {"ids": "channel==MINE", "startDate": start.isoformat(), "endDate": end.isoformat(),
                  "metrics": ",".join(ANALYTICS_METRICS)}
        if video_id:
            params["filters"] = f"video=={video_id}"
        try:
            r = self.connections.api()._call("GET", ANALYTICS, headers={"Authorization": f"Bearer {tok}"},
                                             params=params)
        except GoogleApiError as e:
            raise YouTubeError(502, f"ANALYTICS_{e.code}", "analytics query failed") from None
        if r.status != 200:
            raise YouTubeError(502, "ANALYTICS_REFUSED", f"analytics query refused (HTTP {r.status})")
        metrics, avail = parse_result_table(r.json(), ANALYTICS_METRICS)
        return self._store(p, row, level="video" if video_id else "channel", video_id=video_id,
                           source="analytics_api", start=start, end=end, metrics=metrics, avail=avail)

    def ingest_reach(self, p: Principal, account_id: str) -> dict[str, Any]:
        """Reporting API: ensure a ``channel_reach_basic_a1`` job, download the latest report, store per-video rows."""
        self._switched_on(p, account_id)
        tok, row = self._token(p, account_id)
        api = self.connections.api()
        auth = {"Authorization": f"Bearer {tok}"}
        try:
            jobs = api._call("GET", f"{REPORTING}/jobs", headers=auth).json().get("jobs") or []
            job = next((j for j in jobs if j.get("reportTypeId") == REACH_REPORT), None)
            if job is None:
                job = api._call("POST", f"{REPORTING}/jobs", headers=auth,
                                json_body={"reportTypeId": REACH_REPORT, "name": "brain-nexus-reach"}).json()
                return {"job_created": True, "reports": 0, "snapshots": [],
                        "note": "a new reporting job produces its first report later (bulk, daily)"}
            reports = api._call("GET", f"{REPORTING}/jobs/{job['id']}/reports", headers=auth).json().get("reports") or []
            if not reports:
                return {"job_created": False, "reports": 0, "snapshots": []}
            latest = sorted(reports, key=lambda x: str(x.get("startTime")))[-1]
            url = str(latest.get("downloadUrl") or "")
            u = urlsplit(url)
            if u.scheme != "https" or u.hostname != "youtubereporting.googleapis.com":
                raise YouTubeError(502, "REPORT_URL_REFUSED", "report download URL is not a Reporting API URL")
            raw = api._call("GET", url, headers=auth).body.decode("utf-8", "replace")
        except GoogleApiError as e:
            raise YouTubeError(502, f"REPORTING_{e.code}", "reporting API call failed") from None
        out = []
        for rec in csv.DictReader(io.StringIO(raw)):
            vid, d = rec.get("video_id") or None, rec.get("date") or ""
            if not vid or len(d) != 8 or rec.get("channel_id") not in (None, "", row["youtube_channel_id"]):
                continue
            day = date(int(d[:4]), int(d[4:6]), int(d[6:]))
            metrics = {SNAKE[m]: _num(rec.get(m)) for m in REPORTING_ONLY}
            avail = {k: ("REPORTED" if v is not None else "NOT_REPORTED") for k, v in metrics.items()}
            out.append(self._store(p, row, level="video", video_id=vid, source="reporting_api", start=day, end=day,
                                   metrics=metrics, avail=avail)[1])
        return {"job_created": False, "reports": len(reports), "snapshots": out}

    def snapshots(self, p: Principal, account_id: str, limit: int = 200, as_of: datetime | None = None) -> list[dict[str, Any]]:
        """The stored answers of the platform, newest first, as they were known at ``as_of`` (now). Of one series only the
        highest revision counts; the older ones are marked ``superseded``."""
        self.connections.health(p, account_id)
        now = datetime.now(timezone.utc)
        if as_of is not None and (as_of.tzinfo is None or as_of > now):
            raise YouTubeError(422, "VALIDATION_FAILED", "as_of is a time with its zone, not in the future")
        at = as_of or now
        with self.connections.db.scoped(p.scope.tenant_id) as conn:
            rows = conn.execute(text(
                "SELECT s.snapshot_id, c.account_id, s.level, s.video_id, s.source, s.period_start, s.period_end, s.revision,"
                " s.metrics, s.availability, s.synthetic, s.content_sha256, s.created_at, j.job_id, j.approval_id, j.content->>'title'"
                f" AS title, {LIVE} AS live, s.revision < max(s.revision) OVER (PARTITION BY s.youtube_channel_id, s.level, s.video_id,"
                "  s.source, s.period_start, s.period_end, s.synthetic) AS superseded"
                " FROM youtube_analytics_snapshots s JOIN youtube_connections c ON c.connection_id = s.connection_id"
                " LEFT JOIN LATERAL (SELECT job_id, approval_id, content FROM publication_jobs p WHERE p.tenant_id = s.tenant_id"
                "  AND p.account_id = c.account_id AND p.platform = 'youtube' AND p.state = 'PUBLISHED'"
                "  AND p.platform_ref = s.video_id AND p.synthetic = s.synthetic ORDER BY p.updated_at DESC LIMIT 1) j ON true"
                " WHERE s.tenant_id=:t AND c.account_id=:a AND s.created_at <= :at ORDER BY s.created_at DESC, s.revision DESC LIMIT :l"),
                {"t": p.scope.tenant_id, "a": account_id, "at": at, "past": as_of is not None,
                 "l": max(1, min(limit, 500))}).mappings().all()
        return [{**{k: v for k, v in r.items() if k not in ("created_at", "live")}, "snapshot_id": str(r["snapshot_id"]),
                 "job_id": r["job_id"] and str(r["job_id"]), "approval_id": r["approval_id"] and str(r["approval_id"]),
                 "period_start": r["period_start"].isoformat(), "period_end": r["period_end"].isoformat(),
                 "fetched_at": format_utc(r["created_at"]), "state": state_of(r["created_at"], r["live"], at)} for r in rows]

    # ---- comparison, proposals, W16 export ------------------------------------------------------------
    def compare(self, p: Principal, account_id: str, current: tuple[date, date],
                previous: tuple[date, date]) -> dict[str, Any]:
        snaps = [s for s in self.snapshots(p, account_id, 500) if s["level"] == "channel" and not s["superseded"]]

        def pick(a: date, b: date) -> dict[str, Any] | None:
            return next((s for s in snaps if (s["period_start"], s["period_end"]) == (a.isoformat(), b.isoformat())),
                        None)

        if any(not s["synthetic"] for s in snaps):  # once the channel is really connected, its practice figures do not count
            snaps = [s for s in snaps if not s["synthetic"]]
        cur, prev = pick(*current), pick(*previous)
        rows = []
        for k in [SNAKE[m] for m in ANALYTICS_METRICS]:
            a = (cur or {}).get("metrics", {}).get(k)
            b = (prev or {}).get("metrics", {}).get(k)
            delta = None if a is None or b is None else a - b
            pct = None if delta is None or not b else round(100.0 * delta / b, 2)
            rows.append({"metric": k, "current": a, "previous": b, "delta": delta, "delta_pct": pct})
        return {"account_id": account_id, "current": cur is not None, "previous": prev is not None,
                "current_figures": _stand(cur), "previous_figures": _stand(prev),
                "metrics": rows, "synthetic": bool((cur or {}).get("synthetic") or (prev or {}).get("synthetic"))}

    def proposals(self, p: Principal, account_id: str, current: tuple[date, date],
                  previous: tuple[date, date]) -> dict[str, Any]:
        cmp_ = self.compare(p, account_id, current, previous)
        out = []
        by = {r["metric"]: r for r in cmp_["metrics"]}
        old = [x for x in (cmp_["current_figures"], cmp_["previous_figures"]) if x and x["state"] != "current"]
        if old:  # nothing is concluded from figures that may have changed since
            by = {k: {**r, "delta_pct": None, "current": None} for k, r in by.items()}
        if (v := by["views"]["delta_pct"]) is not None and v <= -20:
            out.append({"kind": "content_review", "metric": "views", "evidence": by["views"],
                        "proposal": "views fell by at least 20% versus the previous period: review topics and "
                                    "posting times with the channel owner"})
        if (v := by["average_view_duration_seconds"]["delta_pct"]) is not None and v <= -15:
            out.append({"kind": "retention_review", "metric": "average_view_duration_seconds",
                        "evidence": by["average_view_duration_seconds"],
                        "proposal": "average view duration fell by at least 15% over the whole channel. This figure does not say in which"
                                    " video or part: look under “Each video beside comparable ones”, where a weak figure names its part"})
        if (g := by["subscribers_gained"]["current"]) is not None and (lo := by["subscribers_lost"]["current"]) \
                is not None and lo > g:
            out.append({"kind": "audience_review", "metric": "subscribers_net", "evidence": {"gained": g, "lost": lo},
                        "proposal": "more subscribers were lost than gained: review recent content fit"})
        missing = [r["metric"] for r in cmp_["metrics"] if r["current"] is None]
        return {"account_id": account_id, "status": "PROPOSED", "applied": False, "requires_human_approval": True,
                "proposals": [{**x, "status": "PROPOSED", "applied": False} for x in out],
                "not_reported": missing, "synthetic": cmp_["synthetic"],
                "note": ("these figures are not up to date, so nothing is proposed: fetch both periods again. " if old else "") +
                        "proposals only: prompts, strategy and schedules are never changed automatically"}

    def w16_observations(self, p: Principal, account_id: str) -> list[dict[str, Any]]:
        """Stored channel snapshots as W16 ``MetricObservationIn`` (validated by that model)."""
        from brain_nexus.agents.central_brain.contracts import MetricObservationIn

        out = []
        found = self.snapshots(p, account_id, 100)
        real = any(not s["synthetic"] for s in found)  # once the channel is really read, its practice figures do not count
        for s in found:
            # W16's sources are recorded_export / manual_evidence / synthetic. A stored answer of YouTube is a recorded export (Mission 47):
            # it is kept unchanged with its time and its hash, and ``evidence_ref`` names it.
            if s["level"] != "channel" or s["superseded"] or (real and s["synthetic"]):
                continue
            for m in ANALYTICS_METRICS:
                k = SNAKE[m]
                v = s["metrics"].get(k)
                o = {"observation_id": f"yt-{s['snapshot_id'][:18]}-{k}"[:80], "platform": "youtube",
                     "channel_id": account_id, "metric": k, "value": v, "unit": UNITS[m],
                     "window_start_at": f"{s['period_start']}T00:00:00.000Z",
                     "window_end_at": f"{s['period_end']}T23:59:59.000Z", "observed_at": s["fetched_at"],
                     "source": "synthetic" if s["synthetic"] else "recorded_export",
                     "evidence_ref": f"youtube_analytics_snapshots:{s['snapshot_id']}", "synthetic": s["synthetic"],
                     "missing_reason": None if v is not None else "not reported by the YouTube Analytics API"}
                out.append(MetricObservationIn.model_validate(o).model_dump(mode="json"))
        return out


def of_jobs(conn: Any, tenant: str, job_ids: Iterable[Any]) -> list[dict[str, Any]]:
    """The newest figures of the videos of these publication jobs, one per video and source, each with the job it belongs to."""
    ids, now = sorted({str(j) for j in job_ids}), datetime.now(timezone.utc)
    rows = conn.execute(text(
        "SELECT DISTINCT ON (j.job_id, s.source) j.job_id, s.video_id, s.source, s.period_start, s.period_end, s.metrics,"
        f" s.synthetic, s.created_at, s.revision, {LIVE} AS live FROM publication_jobs j JOIN youtube_connections c ON c.tenant_id = j.tenant_id"
        "  AND c.account_id = j.account_id JOIN youtube_analytics_snapshots s ON s.connection_id = c.connection_id"
        "  AND s.video_id = j.platform_ref AND s.synthetic = j.synthetic"
        " WHERE j.tenant_id = :t AND j.platform = 'youtube' AND j.state = 'PUBLISHED' AND j.job_id = ANY(CAST(:j AS uuid[]))"
        " ORDER BY j.job_id, s.source, s.period_end DESC, s.period_start, s.revision DESC"),
        {"t": tenant, "j": ids, "at": now, "past": False}).mappings().all() if ids else []
    return [{"job_id": str(r["job_id"]), "platform": "youtube", "video_id": r["video_id"], "source": r["source"],
             "period_start": r["period_start"].isoformat(), "period_end": r["period_end"].isoformat(), "synthetic": r["synthetic"],
             "fetched_at": format_utc(r["created_at"]), "state": state_of(r["created_at"], r["live"], now),
             "metrics": [{"metric": k, "value": v} for k in SOURCE_METRICS[r["source"]] for v in [(r["metrics"] or {}).get(k)]]}
            for r in rows]


SOURCE_METRICS = {"analytics_api": tuple(SNAKE[m] for m in ANALYTICS_METRICS), "reporting_api": tuple(SNAKE[m] for m in REPORTING_ONLY)}

__all__ = ["YouTubeAnalytics", "of_jobs", "parse_result_table", "ANALYTICS_METRICS", "REPORTING_ONLY", "REACH_REPORT"]
