"""A later word about where a result of unknown origin came from (Mission 45, PROPOSED; C129).

The result itself stays as it arrived: stored apart, in none of the counted figures. Later a person may find out which published piece it
came from and says how that is known; another person approves it. The word is an entry of the registry ``origin`` with the result as its
subject, so it can be replaced or taken back and nothing is lost. A result that was found this way is shown beside its piece under its own
name ("found later") and is never added to the counted results: it was not measured, a person said it.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Mapping
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core.contracts import format_utc
from brain_nexus.infra.db import Database
from brain_nexus.publishing.day_limit import WENT_OUT
from brain_nexus.publishing.registries.store import RegistryStore

REGISTRY = "origin"
SHOWN = 200
PERSON = re.compile(r"\S+@\S+\.\S+|\+?\d(?:[\s-]?\d){8,}")  # an address or a long number: the word is about a record, never about a person


def value(subject: str, v: Mapping[str, Any]) -> dict[str, str]:
    try:
        if str(uuid.UUID(subject)) != subject or str(uuid.UUID(str(v.get("job_id")))) != v.get("job_id"):
            raise ValueError
    except ValueError:
        raise ValueError("name the result and the publication by their ids") from None
    how = v.get("basis")
    if not isinstance(how, str) or not 10 <= len(how.strip()) <= 300:
        raise ValueError("say in 10 to 300 characters how it is known")
    if PERSON.search(how):
        raise ValueError("name the record, never a person: no e-mail address and no long number")
    return {"job_id": v["job_id"], "basis": how.strip()}


def _real(conn: Connection, tenant: str, brand: str, job: str | None = None) -> list[dict[str, Any]]:
    """The pieces that really went out, newest first, with the time."""
    return [dict(r) for r in conn.execute(text(
        f"SELECT j.job_id::text AS job_id, j.platform, coalesce(nullif(j.content->>'title', ''), nullif(j.content->>'text', ''), 'No title') AS title, {WENT_OUT} AS at"
        " FROM publication_jobs j WHERE j.tenant_id=:t AND j.brand_id=:b AND j.state='PUBLISHED' AND NOT j.synthetic AND"
        " coalesce(j.receipt->>'synthetic', 'false') <> 'true' AND (CAST(:j AS text) IS NULL OR j.job_id::text=:j) ORDER BY 4 DESC NULLS LAST, 1 LIMIT :n"),
        {"t": tenant, "b": brand, "j": job, "n": SHOWN}).mappings()]


def _result(conn: Connection, tenant: str, brand: str, rid: str) -> dict[str, Any] | None:
    r = conn.execute(text(
        "SELECT u.occurred_at, EXISTS (SELECT 1 FROM unknown_results x WHERE x.takes_back=u.result_id) AS gone FROM unknown_results u WHERE u.tenant_id=:t"
        " AND u.brand_id=:b AND u.result_id=CAST(:r AS uuid) AND u.kind='conversion'"), {"t": tenant, "b": brand, "r": rid}).mappings().first()
    return dict(r) if r else None


def refusal(conn: Connection, tenant: str, brand: str, subject: str, v: Mapping[str, str]) -> tuple[str, str] | None:
    """Asked when it is recorded and again when it is approved."""
    got = _result(conn, tenant, brand, subject)
    if got is None:
        return "RESULT_NOT_FOUND", "this brand has no result of unknown origin with this id"
    if got["gone"]:
        return "RESULT_TAKEN_BACK", "this result was taken back"
    piece = next(iter(_real(conn, tenant, brand, v["job_id"])), None)
    if piece is None:
        return "PIECE_NOT_PUBLISHED", "only a piece of this brand that really went out can have led to a result"
    if piece["at"] is None or piece["at"] > got["occurred_at"]:
        return "RESULT_BEFORE_PIECE", "this result came before the piece went out"
    return None


def view(db: Database, tenant: str, brand: str) -> dict[str, Any]:
    said = [e for e in RegistryStore(db).history(tenant, brand, REGISTRY, limit=500) if e["current"] and not e["synthetic"] and e["action"] == "RECORD"]
    with db.scoped(tenant, brand) as conn:
        pieces = [{"job_id": p["job_id"], "platform": p["platform"], "title": p["title"].strip().split("\n")[0][:120] or "No title",
                   "went_out_at": format_utc(p["at"]) if p["at"] else None} for p in _real(conn, tenant, brand)]
        kept = [e for e in said if (r := _result(conn, tenant, brand, e["subject_key"])) and not r["gone"]]
    title = {p["job_id"]: p for p in pieces}
    found: dict[str, int] = {}
    for e in kept:
        if e["status"] == "ACTIVE":
            found[e["value"]["job_id"]] = found.get(e["value"]["job_id"], 0) + 1
    return {"brand_id": brand, "pieces": pieces,
            "words": [{"result_id": e["subject_key"], "entry_id": e["entry_id"], "status": e["status"], "job_id": e["value"]["job_id"],
                       "piece": title.get(e["value"]["job_id"], {}).get("title"), "basis": e["value"]["basis"], "author_id": e["author_id"],
                       "created_at": e["created_at"]} for e in kept],
            "found_later": [{"job_id": j, "piece": title.get(j, {}).get("title"), "results": n} for j, n in sorted(found.items(), key=lambda x: (-x[1], x[0]))]}


__all__ = ["REGISTRY", "refusal", "value", "view"]
