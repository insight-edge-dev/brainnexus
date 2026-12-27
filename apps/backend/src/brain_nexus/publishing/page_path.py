"""The way through the registered pages within one visit (Mission 45, C127; limits PROPOSED). Shown as sums, never as the way of one visit.

A website reports it for a visit that started with a counted click, and only while a consent that names this purpose is approved
(``pages`` in the consent registry). Kept are the registered page without its query, its place in the visit and the hour. A
visit ends twelve hours after its click: a code that lives longer would join two visits. Whether somebody comes back is not
known here and not guessed: that needs a mark on the device of the visitor, and nobody has decided about one.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import Connection, text

from brain_nexus.publishing import destinations
from brain_nexus.publishing.result_rules import SKEW_S, Refusal

KIND = "page"
MOST = 20  # pages of one visit
LASTS = timedelta(hours=12)
SHOWN_FROM = 5  # visits: what fewer visits did is not listed


def hour(at: datetime) -> datetime:
    return at.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0)


def sha(journey: str, visit: str, page: str, step: int, at: datetime) -> str:
    return hashlib.sha256(json.dumps([KIND, journey, visit, destinations.norm(page), step, hour(at).isoformat()]).encode()).hexdigest()


def address(page: str) -> Refusal | None:
    """A page is named by its plain address. A query or a mark can carry anything, also a person."""
    try:
        u = urlsplit(page)
        plain = u.scheme == "https" and bool(u.hostname) and not u.username and "?" not in page and "#" not in page
    except ValueError:
        plain = False
    return None if plain and len(page) <= 500 and not any(c.isspace() for c in page) else Refusal(
        422, "PAGE_ADDRESS", "a page is named by its https address, without anything behind a question mark or a #")


def refusal(page: str, step: int, at: datetime, *, landing: str, job_id: str, click: Mapping[str, Any] | None, consent: Mapping[str, Any] | None,
            known: Mapping[str, Any], used: set[int]) -> Refusal | None:
    """Why this page is not kept. ``known``: the approved pages of the brand; ``used``: the places this visit already has."""
    if ((consent or {}).get("value") or {}).get("pages") is not True:
        return Refusal(409, "PATH_NOT_ALLOWED", "the consent of this journey does not cover which pages a visit opens")
    if click is None or click["recorded_via"] != "callback" or str(click["job_id"]) != str(job_id) or at + timedelta(seconds=SKEW_S) < click["occurred_at"]:
        return Refusal(409, "ORDER", "a page belongs to a visit that started with a reported click from the piece of this journey")
    if at - click["occurred_at"] > LASTS:
        return Refusal(409, "VISIT_OVER", f"a visit ends {int(LASTS.total_seconds() // 3600)} hours after its click; a new visit has a new code")
    if (bad := address(page)) is not None:
        return bad
    if urlsplit(destinations.norm(page)).netloc != urlsplit(destinations.norm(landing)).netloc:
        return Refusal(409, "PAGE_OF_ANOTHER_SITE", "a website reports only its own pages")
    if destinations.norm(page) not in known:
        return Refusal(409, destinations.NOT_REGISTERED, "this page is not registered and approved, so it is not kept")
    if not 1 <= step <= MOST:
        return Refusal(409, "PATH_FULL", f"a visit keeps its first {MOST} pages")
    if step in used:
        return Refusal(409, "ALREADY_COUNTED", "this place of the visit already has its page")
    return None


def used(conn: Connection, tenant: str, brand: str, journey: str, visit: str) -> set[int]:
    return set(conn.execute(text("SELECT step FROM visit_pages WHERE tenant_id=:t AND brand_id=:b AND journey=:j AND visit=:v"),
                            {"t": tenant, "b": brand, "j": journey, "v": visit}).scalars())


def store(conn: Connection, row: Mapping[str, Any]) -> None:
    conn.execute(text(
        "INSERT INTO visit_pages (page_event_id, tenant_id, brand_id, journey, journey_entry_id, visit, step, landing, page, opened_hour, consent_entry,"
        " synthetic, provider, account_name, report_key, recorded_by, body_sha256) VALUES (:id, :t, :b, :j, :entry, :v, :step, :landing, :page, :hour,"
        " :consent, :synthetic, :p, :a, :k, :by, :sha)"),
        {**row, "landing": destinations.norm(row["landing"]), "page": destinations.norm(row["page"]), "hour": hour(row["at"])})


def sums(conn: Connection, tenant: str, brand: str, start: datetime, end: datetime) -> dict[str, list[dict[str, Any]]]:
    """Per journey, reported and practice apart: how many visits went on to another page, to which pages, and from where to where. The same page
    twice in a row (loaded again) is one. A page or a step that fewer than ``SHOWN_FROM`` visits took is only counted in ``rare``."""
    steps = conn.execute(text(
        "WITH w AS (SELECT journey, visit, synthetic, page, opened_hour, lag(page, 1, landing) OVER (PARTITION BY journey, visit ORDER BY step) AS came"
        " FROM counted_pages WHERE tenant_id=:t AND brand_id=:b AND opened_hour >= :before AND opened_hour < :e)"
        " SELECT journey, CASE WHEN synthetic THEN 'practice' ELSE 'reported' END AS how, GROUPING(came) AS total, GROUPING(page) AS whole, page, came,"
        " count(DISTINCT visit) AS visits FROM w WHERE page <> came AND opened_hour >= :s"
        " GROUP BY GROUPING SETS ((journey, synthetic), (journey, synthetic, page), (journey, synthetic, page, came))"
        " ORDER BY visits DESC, page, came"), {"t": tenant, "b": brand, "s": start, "before": start - LASTS, "e": end}).mappings().all()
    out: dict[str, dict[str, dict[str, Any]]] = {}
    for r in steps:
        x = out.setdefault(r["journey"], {}).setdefault(r["how"], {"how": r["how"], "visits": 0, "pages": [], "moves": [], "rare": 0})
        if r["whole"]:
            x["visits"] = int(r["visits"])
        elif r["visits"] < SHOWN_FROM:
            x["rare"] += int(bool(r["total"]))  # pages; their steps are not counted a second time
        elif r["total"]:
            x["pages"].append({"page": r["page"], "visits": int(r["visits"])})
        else:
            x["moves"].append({"came_from": r["came"], "page": r["page"], "visits": int(r["visits"])})
    return {j: [hows[h] for h in ("reported", "practice") if h in hows] for j, hows in out.items()}


__all__ = ["KIND", "LASTS", "MOST", "SHOWN_FROM", "address", "hour", "refusal", "sha", "store", "sums", "used"]
