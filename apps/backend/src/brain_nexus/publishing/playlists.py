"""Playlists of a brand's YouTube videos (Mission 45, PROPOSED where it goes beyond C059): kept, proposed and approved here.

A playlist is an entry of the registry ``playlist``: one person writes it down, another one approves it, taking it back holds at once. It names
published videos of one channel in their order.

* Only active videos can be in it: published on that channel, open to everybody, not taken down and not being corrected, with an approval that
  still stands. This is asked when it is written, again when it is approved, and every time it is read: a video that stopped being active is
  left out of the list and named with the reason. With fewer than two active videos left it is no list any more.
* Practice videos and real ones never share a list.
* A proposal of the system is only a hint: videos about the same subject, by the same rule that finds related pieces. Nothing is stored
  until a person writes it down.

Nothing is created or changed at YouTube. A person does that there, from the approved list.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.infra.db import Database
from brain_nexus.publishing import progress
from brain_nexus.publishing.day_limit import WENT_OUT
from brain_nexus.publishing.registries.growth import PRESSING, account_refusal, words
from brain_nexus.publishing.registries.store import RegistryStore

REGISTRY = "playlist"
SMALLEST, LARGEST, SHOWN = 2, 50, 200
OUT = frozenset({"PUBLISHED", "PUBLISHED_BY_HAND", "MADE_PUBLIC", "CORRECTED"})  # everybody can see it now
APPROVAL_GONE = "There is no approval that stands for it."


def value(subject: str, v: Mapping[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {"title": words(v, "title", 3, 150, "the title of the playlist"), "about": words(v, "about", 10, 500, "what the playlist is about"),
                           "account_id": words(v, "account_id", 1, 120, "the YouTube channel")}
    if any(c in out["title"] for c in "<>"):
        raise ValueError("the title has no < or >")
    if PRESSING.search(out["title"]) or PRESSING.search(out["about"]):
        raise ValueError("these words press the viewer or promise a result; say plainly what the videos are about")
    got = v.get("videos")
    try:
        if not isinstance(got, list) or not all(isinstance(x, str) and str(uuid.UUID(x)) == x for x in got):
            raise ValueError
    except ValueError:
        raise ValueError("name the videos by the ids of their publications") from None
    if len(set(got)) != len(got):
        raise ValueError("a video is in the list once")
    if not SMALLEST <= len(got) <= LARGEST:
        raise ValueError(f"a playlist has {SMALLEST} to {LARGEST} videos")
    return {**out, "videos": got}


def videos(conn: Connection, tenant: str, brand: str, only: list[str] | None = None) -> list[dict[str, Any]]:
    """The published YouTube videos of the brand, the newest first, each with what it is about and why it is not active, if so."""
    from brain_nexus.core.content_passport import content_id_of
    from brain_nexus.core.related_content import _tokens, url_of
    from brain_nexus.publishing.conversions import _approved

    rows = [dict(r) for r in conn.execute(text(
        f"SELECT j.job_id::text AS job_id, j.account_id, j.synthetic, j.approval_id, j.platform_ref, {WENT_OUT} AS at,"
        " coalesce(nullif(j.content->>'title', ''), nullif(j.content->>'text', ''), 'No title') AS title, r.execution_id, r.idempotency_key,"
        " r.topic, r.language, r.sources FROM publication_jobs j LEFT JOIN LATERAL (SELECT b.execution_id, b.idempotency_key,"
        " coalesce(b.result->'state'->>'selected_topic', b.objective->>'topic', '') AS topic, b.objective->>'language' AS language,"
        " b.result->'state'->'script'->'sources' AS sources FROM brain_executions b WHERE b.tenant_id=:t AND b.brand_id=:b AND"
        " b.objective->>'kind'='production_run_b9c' AND b.result->'state'->>'approval_id'=j.approval_id::text ORDER BY b.created_at DESC LIMIT 1) r"
        " ON true WHERE j.tenant_id=:t AND j.brand_id=:b AND j.platform='youtube' AND j.state='PUBLISHED' AND (CAST(:o AS text[]) IS NULL OR"
        " j.job_id::text = ANY(:o)) ORDER BY 6 DESC NULLS LAST, 1 LIMIT :n"), {"t": tenant, "b": brand, "o": only, "n": SHOWN}).mappings()]
    where = progress.of_jobs(conn, tenant, [r["job_id"] for r in rows])
    out = []
    for r in rows:
        now, title = where[r["job_id"]], r["title"].strip().split("\n")[0][:120] or "No title"
        why = None if now["key"] in OUT or r["synthetic"] and now["key"] == "TEST_ONLY" else f"{now['label']}. {now['text']}"
        if why is None and not (r["approval_id"] and _approved(conn, tenant, brand, r["approval_id"])):
            why = APPROVAL_GONE
        out.append({"job_id": r["job_id"], "account_id": r["account_id"], "title": title, "practice": bool(r["synthetic"]), "active": why is None, "why_not": why,
                    "content_id": content_id_of(conn, tenant, r) if r["execution_id"] else None,
                    "link": None if r["synthetic"] or why else url_of("youtube", r["platform_ref"]), "topic": r["topic"] or "",
                    "language": r["language"] or "en", "tokens": _tokens(f"{title} {r['topic'] or ''}"), "sources": {str(x) for x in r["sources"] or []}})
    return out


def refusal(conn: Connection, tenant: str, brand: str, v: Mapping[str, Any]) -> tuple[str, str] | None:
    """Asked when it is recorded and again when it is approved."""
    if (bad := account_refusal(conn, tenant, brand, v["account_id"])):
        return bad
    found = {x["job_id"]: x for x in videos(conn, tenant, brand, list(v["videos"]))}
    for job in v["videos"]:
        x = found.get(job)
        if x is None or x["account_id"] != v["account_id"]:
            return "VIDEO_NOT_ON_CHANNEL", "a playlist has only videos that were published on this YouTube channel of the brand"
        if not x["active"]:
            return "VIDEO_NOT_ACTIVE", f"\"{x['title']}\" is not active: {x['why_not']}"
    if len({x["practice"] for x in found.values()}) > 1:
        return "PRACTICE_AND_REAL", "practice videos and real ones never share a playlist"
    return None


def suggest(found: list[dict[str, Any]], listed: set[str]) -> list[dict[str, Any]]:
    """Active videos about the same subject that are in no list yet. Pure: the same videos give the same answer."""
    from brain_nexus.core.related_content import _why

    free = [x for x in found if x["active"] and x["job_id"] not in listed]
    out, used = [], set()
    for seed in free:
        if seed["job_id"] in used:
            continue
        near = [(x, w[1]) for x in free if x["job_id"] not in used and x["job_id"] != seed["job_id"] and (x["account_id"], x["practice"]) == (seed["account_id"], seed["practice"])
                and (w := _why(seed, x)) is not None][:LARGEST - 1]
        if not near:
            continue
        group = [*(x for x, _ in reversed(near)), seed]  # the oldest first: that is the order in which they came out
        used |= {x["job_id"] for x in group}
        out.append({"account_id": seed["account_id"], "practice": seed["practice"], "title": (seed["topic"] or seed["title"])[:150], "why": near[0][1],
                    "videos": [x["job_id"] for x in group]})
    return out


def view(db: Database, tenant: str, brand: str) -> dict[str, Any]:
    entries = [e for e in RegistryStore(db).history(tenant, brand, REGISTRY, limit=500) if e["current"] and not e["synthetic"]]
    with db.scoped(tenant, brand) as conn:
        found = videos(conn, tenant, brand)
        known = {x["job_id"]: x for x in found}
        older = sorted({j for e in entries if e["action"] == "RECORD" for j in e["value"]["videos"]} - set(known))
        known |= {x["job_id"]: x for x in (videos(conn, tenant, brand, older) if older else [])}
        accounts = [dict(r) for r in conn.execute(text(
            "SELECT account_id, display_name AS name FROM social_accounts WHERE tenant_id=:t AND brand_id=:b AND platform='youtube' AND status <> 'archived'"
            " ORDER BY display_name, account_id"), {"t": tenant, "b": brand}).mappings()]
    shown = ("job_id", "account_id", "title", "practice", "active", "why_not", "content_id", "link")
    lists, listed = [], set()
    for e in entries:
        if e["action"] != "RECORD":
            continue
        rows = [{k: known[j][k] for k in shown} for j in e["value"]["videos"] if j in known]
        active = sum(1 for x in rows if x["active"])
        if e["status"] in ("ACTIVE", "PENDING_REVIEW"):
            listed |= {x["job_id"] for x in rows}
        lists.append({"key": e["subject_key"], "entry_id": e["entry_id"], "status": e["status"], "author_id": e["author_id"], "created_at": e["created_at"],
                      "decided_by": (e["review"] or {}).get("reviewer_id"), **{k: e["value"][k] for k in ("title", "about", "account_id")}, "videos": rows,
                      "practice": any(x["practice"] for x in rows), "active_videos": active, "in_force": e["status"] == "ACTIVE" and active >= SMALLEST})
    return {"brand_id": brand, "accounts": accounts, "videos": [{k: x[k] for k in shown} for x in found], "playlists": lists,
            "suggestions": suggest(found, listed), "smallest": SMALLEST, "largest": LARGEST}


__all__ = ["REGISTRY", "refusal", "suggest", "value", "videos", "view"]
