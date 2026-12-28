"""Rate-limit budgeting and failure-recovery policy for platform connectors (Final mission fm-5-connectors).

Deterministic and offline. The YouTube Data API quota numbers are the documented *defaults* of a project
(https://developers.google.com/youtube/v3/determine_quota_cost and /getting-started, accessed 2026-12-21): 10,000
units/day for most endpoints, a separate bucket of 100 ``videos.insert`` calls/day, ``videos.update`` = 50 units;
reset at midnight Pacific Time. The real project quota is unknown until an OAuth project exists, so a plan is only
ever checked against these defaults and reports ``quota_source = "DOCUMENTED_DEFAULT"``.
WhatsApp Channels has no API path: its "rate" is the manual admin capacity, which is an owner decision (PENDING).
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

PT = ZoneInfo("America/Los_Angeles")
YT_DAILY_UNITS = 10_000
YT_DAILY_UPLOADS = 100
YT_COST = {"videos.insert": 1, "videos.update": 50, "videos.list": 1, "thumbnails.set": 50,
           "captions.insert": 400, "channels.list": 1, "playlistItems.list": 1}
QUOTA_URL = "https://developers.google.com/youtube/v3/determine_quota_cost"


def quota_day(at: datetime) -> str:
    """The Pacific-Time calendar day a call counts against."""
    return (at if at.tzinfo else at.replace(tzinfo=timezone.utc)).astimezone(PT).date().isoformat()


def youtube_quota_check(planned: list[tuple[str, datetime]]) -> dict:
    """planned = [(method, at)]. Returns per-day usage and whether every day fits the documented defaults."""
    days: dict[str, dict[str, int]] = {}
    for method, at in planned:
        if method not in YT_COST:
            return {"ok": False, "code": "UNKNOWN_METHOD", "days": [], "quota_source": "DOCUMENTED_DEFAULT"}
        d = days.setdefault(quota_day(at), {"units": 0, "uploads": 0})
        if method == "videos.insert":
            d["uploads"] += 1
        else:
            d["units"] += YT_COST[method]
    rows = [{"day": k, "units": v["units"], "uploads": v["uploads"],
             "fits": v["units"] <= YT_DAILY_UNITS and v["uploads"] <= YT_DAILY_UPLOADS} for k, v in sorted(days.items())]
    return {"ok": all(r["fits"] for r in rows), "code": "OK" if all(r["fits"] for r in rows) else "QUOTA_EXCEEDED",
            "days": rows, "quota_source": "DOCUMENTED_DEFAULT"}


# ---- failure classification and retry policy -------------------------------------------------------------------
RETRYABLE = frozenset({"RATE_LIMITED", "TEMPORARY_UNAVAILABLE", "TIMEOUT", "QUOTA_EXCEEDED"})
TERMINAL = frozenset({"PERMISSION_DENIED", "CREDENTIAL_MISSING", "FORMAT_REJECTED", "PLATFORM_DISABLED",
                      "LIVE_PUBLISHING_OFF", "CHANNEL_NOT_FOUND", "POLICY_REJECTED"})
UNKNOWN_SIDE_EFFECT = "UNKNOWN_OUTCOME"  # sent-or-not unknown: reconcile, never blind retry (W24)


def classify_http(status: int) -> str:
    if status == 429:
        return "RATE_LIMITED"
    if status in (500, 502, 503, 504):
        return "TEMPORARY_UNAVAILABLE"
    if status in (401, 403):
        return "PERMISSION_DENIED"
    if status == 404:
        return "CHANNEL_NOT_FOUND"
    if status in (400, 413, 415, 422):
        return "FORMAT_REJECTED"
    return UNKNOWN_SIDE_EFFECT


@dataclass(frozen=True)
class RetryPolicy:
    max_attempts: int = 3
    base_seconds: float = 30.0
    cap_seconds: float = 3600.0

    def decide(self, failure_code: str, attempts: int, *, seed: str = "") -> dict:
        """attempts = attempts already made. Returns action RETRY (with delay) | RECONCILE | STOP."""
        if failure_code == UNKNOWN_SIDE_EFFECT:
            return {"action": "RECONCILE", "delay_seconds": None,
                    "reason": "outcome unknown: verify the receipt before any new attempt (no blind retry)"}
        if failure_code in TERMINAL or failure_code not in RETRYABLE:
            return {"action": "STOP", "delay_seconds": None, "reason": f"{failure_code} is not retryable"}
        if attempts >= self.max_attempts:
            return {"action": "STOP", "delay_seconds": None, "reason": f"max attempts ({self.max_attempts}) reached"}
        exp = min(self.cap_seconds, self.base_seconds * (2 ** max(0, attempts - 1)))
        jitter = random.Random(f"{seed}:{attempts}").uniform(0, exp * 0.2)  # deterministic per (seed, attempt)
        return {"action": "RETRY", "delay_seconds": round(exp + jitter, 3), "reason": f"{failure_code}: backoff"}


__all__ = ["youtube_quota_check", "quota_day", "RetryPolicy", "classify_http", "RETRYABLE", "TERMINAL",
           "UNKNOWN_SIDE_EFFECT", "YT_DAILY_UNITS", "YT_DAILY_UPLOADS", "YT_COST", "QUOTA_URL"]
