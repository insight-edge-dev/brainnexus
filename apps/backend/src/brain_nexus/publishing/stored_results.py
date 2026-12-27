"""The stored visits and results of a brand as the events of an attribution report (Mission 45, W17).

Everything is read from ``counted_visits``: each event was stored once, a visit that asked not to be measured is not in it, and a
result that was taken back is left out here. An event keeps where it comes from: a signed report of a registered source, a record of
a person with its evidence, or practice. The code of the visit is not passed on: the report knows the journey, never the visitor.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import text

from brain_nexus.core.clients import ClientError

MOST = 1000  # events of one report; more need a shorter period
KIND = {"click": "click", "qualified": "qualified_visit", "conversion": "verified_outcome"}
PLATFORMS = ("whatsapp", "youtube", "website")
SOURCE = "signed_report"
TAG = re.compile(r"[a-z0-9][a-z0-9_.-]{0,59}$")  # the name of a journey is the tag of its link
READ = text(
    "SELECT c.event_id, c.journey, c.kind, c.occurred_at, c.recorded_via, c.provider, c.synthetic, c.evidence_ref, c.consent_entry, c.job_id,"
    " j.platform FROM counted_visits c LEFT JOIN publication_jobs j ON j.job_id = c.job_id AND j.tenant_id = c.tenant_id WHERE"
    " c.tenant_id = :t AND c.brand_id = :b AND c.kind <> 'reversal' AND NOT EXISTS (SELECT 1 FROM counted_visits r WHERE"
    " r.takes_back = c.event_id) AND ((c.occurred_at >= CAST(:s AS timestamptz) AND c.occurred_at < CAST(:e AS timestamptz)) OR"
    " (c.occurred_at >= CAST(:s2 AS timestamptz) AND c.occurred_at < CAST(:e2 AS timestamptz))) ORDER BY c.occurred_at, c.event_id LIMIT :n")


def events(db: Any, tenant: str, brand: str, window: tuple[str, str], comparison: tuple[str, str] | None = None) -> list[dict[str, Any]]:
    try:
        for x in (*window, *(comparison or ())):
            datetime.fromisoformat(x)
    except ValueError:
        raise ClientError(422, "VALIDATION_FAILED", "a period starts and ends on a real date") from None
    a = {"t": tenant, "b": brand, "s": window[0], "e": window[1], "s2": comparison[0] if comparison else None,
         "e2": comparison[1] if comparison else None, "n": MOST + 1}
    with db.scoped(tenant, brand) as conn:
        rows = conn.execute(READ, a).mappings().all()
    if len(rows) > MOST:
        raise ClientError(422, "PERIOD_TOO_LARGE", f"this period has more than {MOST} stored visits and results; choose a shorter one")
    return [_event(r) for r in rows]


def _event(r: Any) -> dict[str, Any]:
    by_hand, at = r["recorded_via"] == "person", r["occurred_at"].astimezone(timezone.utc)
    return {"event_id": str(r["event_id"]), "kind": KIND[r["kind"]],
            "occurred_at": at.strftime("%Y-%m-%dT%H:%M:%S.") + f"{at.microsecond // 1000:03d}Z",
            "source": "synthetic" if r["synthetic"] else "manual_evidence" if by_hand else SOURCE,
            "evidence_ref": (r["evidence_ref"] if by_hand else f"signed report of {r['provider']}")[:200], "synthetic": r["synthetic"],
            "consent": "granted" if r["consent_entry"] else "not_recorded", "link_tag": r["journey"] if TAG.match(r["journey"]) else None,
            "origin_platform": r["platform"] if r["platform"] in PLATFORMS else None,
            "content_ref": "job_" + str(r["job_id"]).replace("-", "_")}  # joined, so that no part of it looks like a telephone number


__all__ = ["MOST", "SOURCE", "events"]
