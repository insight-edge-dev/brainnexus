"""A video that was uploaded as private and made public by a person (Mission 45, PROPOSED).

The application neither uploads the video nor changes who can see it. A person made it public in YouTube Studio and records the link
and the time; another person opens the link and confirms it. Until then the video counts as private everywhere. The record is an entry
of the registry ``made_public`` with the publication job as its subject; the receipt of the upload stays as it was. Withdrawing the
entry ("it is private again") applies at once.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.contracts import format_utc

REGISTRY = "made_public"
SKEW = timedelta(minutes=2)


def video_of(url: Any) -> str | None:
    """The video a public link opens. A page of YouTube Studio is not one: only people of the channel can open it."""
    from brain_nexus.publishing.release_platforms import YouTubePath

    m = YouTubePath.VIDEO.fullmatch(url) if isinstance(url, str) and len(url) <= 300 else None
    return (m[1] or m[2]) if m else None


def value(subject: str, v: Mapping[str, Any]) -> dict[str, str]:
    """The stored form of what a person recorded, or ``ValueError`` with the sentence for them."""
    try:
        if str(uuid.UUID(subject)) != subject:
            raise ValueError
    except ValueError:
        raise ValueError("name the publication by its id") from None
    if (vid := video_of(v.get("url"))) is None:
        raise ValueError("give the link everybody can open, for example https://youtu.be/…; not the page in YouTube Studio")
    try:
        at = datetime.fromisoformat(str(v.get("public_at")).replace("Z", "+00:00"))
    except ValueError:
        at = None
    if at is None or at.tzinfo is None:
        raise ValueError("give the time at which the video became public, with its zone")
    return {"url": f"https://www.youtube.com/watch?v={vid}", "public_at": format_utc(at)}


def _time(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def refusal(conn: Connection, tenant: str, brand: str, subject: str, v: Mapping[str, str], now: datetime) -> tuple[str, str] | None:
    """Why this cannot be so: (code, sentence) or None. Asked when it is recorded and again when it is confirmed."""
    from brain_nexus.publishing import progress

    job = conn.execute(text(
        "SELECT j.platform, j.state, j.synthetic, j.platform_ref, j.receipt, (SELECT min(e.created_at) FROM publication_job_events e WHERE"
        " e.tenant_id=j.tenant_id AND e.job_id=j.job_id AND e.state='PUBLISHED') AS out_at FROM publication_jobs j WHERE j.tenant_id=:t AND"
        " j.brand_id=:b AND j.job_id=CAST(:j AS uuid)"), {"t": tenant, "b": brand, "j": subject}).mappings().first()
    if job is None:
        return "PIECE_NOT_FOUND", "this publication does not exist for this brand"
    receipt = job["receipt"] or {}
    if job["platform"] != "youtube" or job["state"] != "PUBLISHED" or job["synthetic"] or receipt.get("synthetic") is True or not job["platform_ref"]:
        return "NOT_UPLOADED", "only a video that a person really uploaded and recorded can have been made public"
    if not progress.private(receipt):
        return "NOT_PRIVATE", "this video was not recorded as private"
    if progress.called_back(conn, tenant, [(brand, subject)]).get(subject) == "WITHDRAWN":
        return "PIECE_WITHDRAWN", "this video was removed from the platform"
    if video_of(v["url"]) != job["platform_ref"]:
        return "OTHER_VIDEO", "this is the link of another video"
    seen = receipt.get("observed_at")
    start, at = _time(seen) if isinstance(seen, str) else job["out_at"], _time(v["public_at"])
    if start is not None and at < start.replace(second=0, microsecond=0):
        return "PUBLIC_TIME", "this time is before the upload"
    if at > now + SKEW:
        return "PUBLIC_TIME", "this time is in the future; record it when everybody can see the video"
    return None


def confirmed(conn: Connection, tenant: str, jobs: Iterable[tuple[str, Any]]) -> dict[str, dict[str, Any]]:
    """``{job_id: {"url", "public_at"}}`` of the (brand, job) pairs for which one person recorded and another one confirmed that the
    public can see it, and nobody took that back. Each brand is read under its own claim."""
    from brain_nexus.core.content_passport import brand_claim
    from brain_nexus.publishing.conversions import current

    by: dict[str, set[str]] = {}
    for brand, j in jobs:
        by.setdefault(brand, set()).add(str(j))
    out: dict[str, dict[str, Any]] = {}
    for brand, ids in by.items():
        with brand_claim(conn, brand):
            out.update({k: {"url": e["value"]["url"], "public_at": _time(e["value"]["public_at"])}
                        for k, e in current(conn, tenant, brand, REGISTRY).items() if k in ids})
    return out


__all__ = ["REGISTRY", "confirmed", "refusal", "value", "video_of"]
