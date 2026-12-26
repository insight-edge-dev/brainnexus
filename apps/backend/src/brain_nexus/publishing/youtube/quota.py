"""YouTube Data API quota accounting (migration 0032 ``youtube_quota_ledger``; Mission 39 lane YT).

Unit costs and default limits verified on https://developers.google.com/youtube/v3/determine_quota_cost and
https://developers.google.com/youtube/v3/docs/videos/insert (accessed 2026-12-22): ``videos.insert`` is charged to
its own bucket (1 per call, default 100 per day; the revision history entry of 2026-06-01 introduced the separate
buckets), ``videos.list`` 1, ``channels.list`` 1, ``videos.update`` 50, ``thumbnails.set`` 50,
``captions.insert`` 400 (re-read 2026-12-25); every other method
shares a default 10,000 units per day. Quotas reset at midnight Pacific Time (``limits.quota_day``).

All tenants share one Google Cloud project, so the check is **project-wide**: the total comes from
``youtube_quota_project_usage(day)`` (SECURITY DEFINER, numbers only) under a transaction advisory lock, then the
tenant's reservation is appended. A reservation is made *before* the call; quota is never refunded (Google charges
failed calls too). Analytics / Reporting API quotas are separate products and are not counted here (PENDING).
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Connection, text

from brain_nexus.publishing.platforms.limits import quota_day

COST = {"videos.insert": 1, "videos.list": 1, "channels.list": 1, "videos.update": 50, "thumbnails.set": 50,
        "captions.insert": 400}
BUCKET = {"videos.insert": "videos.insert"}
SOURCE_URL = "https://developers.google.com/youtube/v3/determine_quota_cost"
ACCESSED = "2026-12-22"


class QuotaExceeded(RuntimeError):
    def __init__(self, bucket: str, used: int, limit: int):
        super().__init__(f"YouTube quota bucket {bucket} would exceed {limit} (used {used})")
        self.bucket, self.used, self.limit = bucket, used, limit


def usage(conn: Connection, day: str) -> dict[str, int]:
    rows = conn.execute(text("SELECT bucket, units FROM youtube_quota_project_usage(CAST(:d AS date))"),
                        {"d": day}).all()
    out = {"default": 0, "videos.insert": 0}
    out.update({r[0]: int(r[1]) for r in rows})
    return out


def reserve(conn: Connection, *, tenant_id: str, brand_id: str, method: str, at: datetime, daily_units: int,
            daily_uploads: int, source: str, synthetic: bool, job_id: str | None = None) -> dict[str, int | str]:
    if method not in COST:
        raise ValueError(f"unknown YouTube method {method!r}")
    day = quota_day(at)
    bucket = BUCKET.get(method, "default")
    conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('youtube-quota:' || :d))"), {"d": day})
    used = usage(conn, day)[bucket]
    limit = daily_uploads if bucket == "videos.insert" else daily_units
    if used + COST[method] > limit:
        raise QuotaExceeded(bucket, used, limit)
    conn.execute(text(
        "INSERT INTO youtube_quota_ledger (tenant_id, brand_id, quota_day, bucket, method, units, job_id, source,"
        " synthetic) VALUES (:t, :b, CAST(:d AS date), :bk, :m, :u, :j, :s, :syn)"),
        {"t": tenant_id, "b": brand_id, "d": day, "bk": bucket, "m": method, "u": COST[method], "j": job_id,
         "s": source, "syn": synthetic})
    return {"day": day, "bucket": bucket, "units": COST[method], "used_after": used + COST[method], "limit": limit}


__all__ = ["reserve", "usage", "QuotaExceeded", "COST", "SOURCE_URL", "ACCESSED"]
