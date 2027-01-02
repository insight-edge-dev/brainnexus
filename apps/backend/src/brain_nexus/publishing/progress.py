"""Where a publication job stands, in words a client understands (Mission 45).

A planned time is never called a publication, a test run never either, and a private upload on YouTube says that nobody else
can see it. A job for another version than the approved one says so. Pure: the caller brings the job with the version and the
decision of its approval, the kind of that approval, its newest release and what a correction says; ``of_jobs`` reads them.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, ConfigDict
from sqlalchemy import Connection, text

from brain_nexus.publishing import made_public

HUMAN = "HUMAN_PUBLICATION"
WORDS: dict[str, tuple[str, str]] = {
    "PLANNED": ("Planned", "A time is planned. Nothing is published, and people have to release it first."),
    "WAITING_FOR_RELEASE": ("Waiting for release", "The piece is approved. People still have to release it. Nothing is published."),
    "RELEASED": ("Released", "Released for one post by hand. It is not recorded as published."),
    "PUBLISHED_BY_HAND": ("Published by hand", "A person posted it and recorded the link."),
    "UPLOADED_PRIVATE": ("Uploaded by hand, private", "A person uploaded it as a private video. The public cannot see it."),
    "UPLOADED_BY_APP": ("Uploaded, private", "The application uploaded it as a private video, and YouTube confirmed it. The public cannot see it."),
    "KEPT_PRIVATE": ("Uploaded, kept private by YouTube", "Another visibility was asked for, and YouTube keeps the video private. The public cannot see it."),
    "WILL_BE_SENT": ("Released for upload", "People released it. The application uploads it at its time. Nothing is published yet."),
    "MADE_PUBLIC": ("Made public by hand", "A person made it public on the platform and recorded the link. Another person confirmed it."),
    "PUBLISHED": ("Published", "The platform confirmed the publication."),
    "CORRECTING": ("Published, correction open", "It has to be changed or removed on the platform. It may still be visible."),
    "CORRECTED": ("Published, corrected", "A person changed it on the platform and wrote when they saw it."),
    "WITHDRAWN": ("Withdrawn", "It was out. A person removed it from the platform and wrote when they saw that it is gone."),
    "APPROVE_AGAIN": ("Needs a new approval", "The approval of this piece ended. A person has to look at it and approve it again. Nothing is published."),
    "PLAN_AGAIN": ("Has to be planned again", "The piece was approved again after this was planned. A person plans it again. Nothing is published."),
    "SENDING": ("Being sent", "The result is not known yet."),
    "UNKNOWN": ("Result not known", "It is not known whether this arrived. A person has to look at the channel."),
    "NOT_POSTED": ("Not posted", "A person stopped before posting. Nothing was published."),
    "FAILED": ("Failed", "This was not published."),
    "CANCELLED": ("Cancelled", "This will not be published."),
    "TEST_ONLY": ("Test run, not published", "This job goes to a stand-in. Nothing reaches a platform."),
}

# Mission 48: the same key for a post on another platform, where the words above speak of a video or of YouTube
ON: dict[str, dict[str, tuple[str, str]]] = {
    "telegram": {"WILL_BE_SENT": ("Released for posting", "People released it. The application posts it in the channel at its time. Nothing is published yet.")},
    "facebook": {
        "WILL_BE_SENT": ("Released for posting", "People released it. The application posts it on the Page at its time. Nothing is published yet."),
        "UPLOADED_BY_APP": ("Posted, not public", "The application put it on the Page as a post that is not public, and Facebook confirmed it. The public cannot see it."),
        "KEPT_PRIVATE": ("Posted, kept from the public by Facebook", "A public post was asked for, and Facebook does not show it to the public."),
    },
}


class JobProgress(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str
    label: str
    text: str


UNSENT = ("PENDING", "FAILED_RETRYABLE", "HELD")
OPEN = ("REQUESTED", "REVIEWED", "GO", "PLACED")


def private(receipt: Any) -> bool:
    return isinstance(receipt, dict) and receipt.get("privacy_status") == "private"


def called_back(conn: Connection, tenant: str, jobs: Iterable[tuple[str, Any]]) -> dict[str, str]:
    """``{job_id: CORRECTING | CORRECTED | WITHDRAWN}`` for (brand, job) pairs that are in the list of a correction. What was seen
    gone stays withdrawn; otherwise an open point goes before a settled one. Each brand is read under its own claim."""
    from brain_nexus.core.content_passport import brand_claim

    by: dict[str, list[str]] = {}
    for brand, j in jobs:
        by.setdefault(brand, []).append(str(j))
    out: dict[str, str] = {}
    for brand, ids in by.items():
        with brand_claim(conn, brand):
            for ref, gone, still in conn.execute(text(
                    "SELECT ref, bool_or(todo = 'take_down' AND state = 'done'), bool_or(state = 'open') FROM content_correction_items"
                    " WHERE tenant_id = :t AND brand_id = :b AND kind = 'published' AND ref = ANY(:j) AND state IN ('open', 'done')"
                    " GROUP BY ref"), {"t": tenant, "b": brand, "j": ids}).all():
                out[ref] = "WITHDRAWN" if gone else "CORRECTING" if still else "CORRECTED"
    return out


def _key(job: dict[str, Any], kind: str | None, release: dict[str, Any] | None, now: datetime, back: str | None = None,
         public: bool = False) -> str:
    state, stand_in, r = job["state"], bool(job["synthetic"]), release or {}
    if r.get("state") in ("REQUESTED", "REVIEWED", "GO") and r["expires_at"] <= now:
        r = {}  # ran out: it has to be asked for again
    if state == "PUBLISHED":
        if stand_in or not job.get("platform_ref") or not job.get("receipt"):
            return "TEST_ONLY" if stand_in else "UNKNOWN"
        if back:
            return back
        if private(job["receipt"]):
            by_app = job["receipt"].get("source") == "PROVIDER"
            return "MADE_PUBLIC" if public else "UPLOADED_PRIVATE" if not by_app else \
                "UPLOADED_BY_APP" if job["receipt"].get("requested_privacy", "private") == "private" else "KEPT_PRIVATE"
        return "PUBLISHED_BY_HAND" if r.get("outcome") == "PUBLISHED" and r.get("way") != "application" else "PUBLISHED"
    if state == "CANCELLED":
        return "CANCELLED"
    if r.get("outcome") == "NOT_PLACED":
        return "NOT_POSTED"
    if state in ("FAILED_TERMINAL", "DENIED"):
        return "FAILED"
    other = job.get("approved_version") not in (None, job.get("content_version"))  # planned for another version than the approved one
    if state in UNSENT and (kind == HUMAN or other and kind is None) and job.get("decision") not in (None, "GO"):
        return "APPROVE_AGAIN"
    if state in UNSENT and kind == HUMAN and other:
        return "PLAN_AGAIN"
    if r.get("way") == "application" and r.get("state") in ("GO", "PLACED"):
        return "SENDING" if state == "DELIVERING" else "UNKNOWN" if state == "RECONCILE_REQUIRED" else "WILL_BE_SENT"
    if r.get("state") in ("GO", "PLACED"):
        return "RELEASED"
    if kind != HUMAN:  # a rehearsal: whatever it says on the way, it ends at the stand-in
        return "TEST_ONLY" if stand_in else "UNKNOWN" if state == "RECONCILE_REQUIRED" else "SENDING"
    if state == "RECONCILE_REQUIRED":
        return "UNKNOWN"
    if state == "DELIVERING":
        return "SENDING"
    if r.get("state") not in OPEN and job.get("not_before") and job["not_before"] > now:
        return "PLANNED"
    return "WAITING_FOR_RELEASE"


def of(job: dict[str, Any], kind: str | None, release: dict[str, Any] | None = None, now: datetime | None = None,
       back: str | None = None, public: bool = False) -> dict[str, str]:
    key = _key(job, kind, release, now or datetime.now(timezone.utc), back, public)
    label, words = ON.get(job.get("platform") or "", {}).get(key) or WORDS[key]
    return {"key": key, "label": label, "text": words}


def of_jobs(conn: Connection, tenant: str, job_ids: Iterable[Any], now: datetime | None = None) -> dict[str, dict[str, str]]:
    """``{job_id: {key, label, text}}``. An id of another client is left out."""
    ids = sorted({str(j) for j in job_ids})
    rows = conn.execute(text(
        "SELECT j.job_id, j.brand_id, j.platform, j.state, j.synthetic, j.platform_ref, j.receipt, j.not_before, j.content_version,"
        " a.approver_kind, a.decision, a.content_version AS approved_version,"
        " r.state AS r_state, r.outcome, r.expires_at, r.way FROM publication_jobs j"
        " LEFT JOIN approvals a ON a.tenant_id = j.tenant_id AND a.approval_id = j.approval_id"
        " LEFT JOIN LATERAL (SELECT state, outcome, expires_at, way FROM manual_releases m WHERE m.tenant_id = j.tenant_id"
        "  AND m.job_id = j.job_id ORDER BY m.created_at DESC LIMIT 1) r ON true"
        " WHERE j.tenant_id = :t AND j.job_id = ANY(CAST(:j AS uuid[]))"), {"t": tenant, "j": ids}).mappings().all() if ids else []
    back = called_back(conn, tenant, [(r["brand_id"], r["job_id"]) for r in rows if r["state"] == "PUBLISHED" and not r["synthetic"]])
    public = made_public.confirmed(conn, tenant, [(r["brand_id"], r["job_id"]) for r in rows if not r["synthetic"] and private(r["receipt"])])
    return {str(r["job_id"]): of(dict(r), r["approver_kind"], {"state": r["r_state"], "outcome": r["outcome"], "expires_at": r["expires_at"], "way": r["way"]}
                                 if r["r_state"] else None, now, back.get(str(r["job_id"])), str(r["job_id"]) in public) for r in rows}


# what the client should see first when a piece has several jobs: what went out, then what is nearest to it
FIRST = ("CORRECTING", "PUBLISHED", "PUBLISHED_BY_HAND", "MADE_PUBLIC", "CORRECTED", "UPLOADED_PRIVATE", "UPLOADED_BY_APP", "KEPT_PRIVATE", "UNKNOWN", "SENDING", "RELEASED",
         "WILL_BE_SENT",
         "WAITING_FOR_RELEASE", "APPROVE_AGAIN", "PLAN_AGAIN", "PLANNED", "WITHDRAWN", "FAILED",
         "NOT_POSTED", "CANCELLED", "TEST_ONLY")


def leading(found: Iterable[dict[str, str]]) -> dict[str, str] | None:
    return min(found, key=lambda x: FIRST.index(x["key"]), default=None)


def of_approvals(conn: Connection, tenant: str, approval_ids: Iterable[Any]) -> dict[str, dict[str, str]]:
    """``{approval_id: the leading one of its jobs}``."""
    ids = sorted({str(a) for a in approval_ids if a})
    jobs = conn.execute(text("SELECT job_id, approval_id FROM publication_jobs WHERE tenant_id = :t AND approval_id ="
                             " ANY(CAST(:a AS uuid[]))"), {"t": tenant, "a": ids}).all() if ids else []
    found = of_jobs(conn, tenant, [j for j, _ in jobs])
    by: dict[str, list[dict[str, str]]] = {}
    for j, a in jobs:
        if str(j) in found:
            by.setdefault(str(a), []).append(found[str(j)])
    return {a: x for a, xs in by.items() if (x := leading(xs)) is not None}


def jobs_of_entries(conn: Connection, tenant: str, brand: str, entry_ids: Iterable[Any]) -> list[dict[str, Any]]:
    """Every publication job of every piece made for these calendar entries: ``entry``, job_id, state, synthetic, not_before."""
    ids = sorted({str(e) for e in entry_ids if e})
    return [dict(r) for r in conn.execute(text(
        "SELECT DISTINCT x.entry, j.job_id, j.state, j.synthetic, j.not_before, j.created_at FROM"
        " (SELECT result->'state'->'entry'->>'entry_id' AS entry, result->'state'->>'approval_id' AS approval FROM brain_executions"
        "   WHERE tenant_id = :t AND brand_id = :b AND objective->>'kind' = 'production_run_b9c'"
        "   AND result->'state'->'entry'->>'entry_id' = ANY(:e)"
        "  UNION SELECT entry_id::text, approval_id::text FROM content_calendar_entries WHERE tenant_id = :t AND brand_id = :b"
        "   AND entry_id::text = ANY(:e)) x"
        " JOIN publication_jobs j ON j.tenant_id = :t AND j.brand_id = :b AND j.approval_id::text = x.approval"
        " ORDER BY j.created_at, j.job_id"), {"t": tenant, "b": brand, "e": ids}).mappings()] if ids else []


def entry_of_job(conn: Connection, tenant: str, brand: str, job_id: str) -> str | None:
    """The active calendar entry a job's piece was made for."""
    return conn.execute(text(
        "SELECT e.entry_id::text FROM publication_jobs j JOIN content_calendar_entries e ON e.tenant_id = j.tenant_id AND"
        " e.brand_id = j.brand_id AND e.status NOT IN ('CANCELLED','DISCARDED') WHERE j.tenant_id = :t AND j.brand_id = :b AND"
        " j.job_id = CAST(:j AS uuid) AND (e.approval_id = j.approval_id OR EXISTS (SELECT 1 FROM brain_executions x WHERE"
        " x.tenant_id = :t AND x.brand_id = :b AND x.objective->>'kind' = 'production_run_b9c'"
        " AND x.result->'state'->>'approval_id' = j.approval_id::text AND x.result->'state'->'entry'->>'entry_id' = e.entry_id::text))"
        " LIMIT 1"), {"t": tenant, "b": brand, "j": str(job_id)}).scalar()


def of_entries(conn: Connection, tenant: str, brand: str, entry_ids: Iterable[Any]) -> dict[str, dict[str, str]]:
    """``{entry_id: the leading job of the newest piece made for this calendar entry}``."""
    ids = sorted({str(e) for e in entry_ids if e})
    rows = conn.execute(text(
        "SELECT DISTINCT ON (1) result->'state'->'entry'->>'entry_id' AS entry, result->'state'->>'approval_id' AS approval"
        " FROM brain_executions WHERE tenant_id = :t AND brand_id = :b AND objective->>'kind' = 'production_run_b9c'"
        " AND result->'state'->'entry'->>'entry_id' = ANY(:e) ORDER BY 1, created_at DESC"),
        {"t": tenant, "b": brand, "e": ids}).all() if ids else []
    found = of_approvals(conn, tenant, [a for _, a in rows])
    return {e: found[a] for e, a in rows if a in found}
