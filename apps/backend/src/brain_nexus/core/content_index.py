"""Search index of the Content Command Center (Mission 43; migration 0048; sandbox, beyond RC4).

``content_index`` holds one row per content item with only what a list filters, counts and sorts by, so paging and
filtering run in PostgreSQL instead of over a capped set of records in memory. It is DERIVED and never a second
lifecycle: every value comes from ``ContentCenter`` (``derive`` over the authoritative records) and the rows of a page
are computed again from those records when they are read.

Triggers append every changed production run, automation run, approval, schedule intent, publication and revision to
``content_index_dirty`` in the transaction that changes it. A read first brings the index up to date (``refresh``): one
refresher per client at a time (transaction-scoped advisory lock), newest changes first, a bounded amount per read. A
client whose first build needs more than one read is reported as ``truncated`` until it is complete.
"""

from __future__ import annotations

import threading
from collections.abc import Iterable
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import Connection, text

if TYPE_CHECKING:
    from brain_nexus.core.content_items import ContentCenter

BATCH = 400       # changed records brought up to date per transaction
MAX_BATCHES = 10  # transactions per read; what is left is reported and continued by the next read
_LOOKED: set[str] = set()  # clients whose rows this process has compared with their stopped automation runs
_REFRESHING = threading.Lock()  # a refresh reads on a second pooled connection: one per process at a time

_RUN = "tenant_id = :t AND objective->>'kind' = 'production_run_b9c' AND NOT (objective ? 'test')"
_ROOT = "split_part(split_part(idempotency_key, ':retry:', 1), ':auto:', 1)"


def _strings(conn: Connection, sql: str, **args: Any) -> set[str]:
    return {str(v) for v in conn.execute(text(sql), args).scalars() if v}


def _affected(center: ContentCenter, conn: Connection, tid: str, refs: dict[str, set[str]]) -> set[str]:
    """Every content item the changed records can belong to. Too many is harmless: an id that turns out not to be an
    item of its own (a run an automation started, or a regeneration) is removed from the index, not added to it.
    A recorded result that names no real run id is ignored: one odd record must never hide a client's list."""
    from brain_nexus.core.content_items import AUTOMATION_PREFIX, _uuid

    runs = set(refs.get("run", ()))
    approvals, shas = set(refs.get("approval", ())), set()
    if refs.get("publication"):
        for a, s in conn.execute(text("SELECT approval_id::text, asset_sha256 FROM publication_jobs WHERE tenant_id = :t"
                                      " AND job_id::text = ANY(:r)"), {"t": tid, "r": list(refs["publication"])}):
            approvals |= {a} if a else set()
            shas |= {s} if s else set()
    for found, expr in ((approvals, "result->'state'->>'approval_id'"), (shas, "result->'state'->>'payload_sha256'"),
                        (set(refs.get("intent", ())), "result->'state'->'schedule'->>'intent_id'")):
        if found:
            runs |= _strings(conn, f"SELECT execution_id FROM brain_executions WHERE {_RUN} AND ({expr}) = ANY(:v)",
                             t=tid, v=list(found))
    out: set[str] = set()
    autos = set(refs.get("automation_run", ()))
    brands: set[str] = set()
    if autos:  # a production run that was listed on its own until its automation run recorded it
        runs |= _strings(conn, "SELECT detail->'result'->>'run_id' FROM automation_runs WHERE tenant_id = :t"
                               " AND run_id = ANY(CAST(:r AS uuid[]))", t=tid, r=list(autos))
    if runs:
        keys = set()
        for brand, key in conn.execute(text(f"SELECT brand_id, idempotency_key FROM brain_executions WHERE {_RUN}"
                                            " AND execution_id::text = ANY(:r)"), {"t": tid, "r": list(runs)}):
            brands |= {brand} if brand else set()
            if (key or "").startswith(AUTOMATION_PREFIX):
                keys.add(key[len(AUTOMATION_PREFIX):])
        autos |= _strings(conn, "SELECT run_id FROM automation_runs WHERE tenant_id = :t AND"
                                " (run_id::text = ANY(:k) OR (detail->'result'->>'run_id') = ANY(:r))",
                          t=tid, k=list(keys), r=list(runs))
        out |= {f"pr-{r}" for r in runs if _uuid(r)}
    if autos:
        out |= {f"ar-{r}" for r in autos}
        out |= {f"ar-{r}" for r in _strings(
            conn, f"SELECT o.run_id FROM automation_runs o WHERE o.tenant_id = :t AND o.idempotency_key IN"
                  f" (SELECT {_ROOT} FROM automation_runs WHERE tenant_id = :t AND run_id = ANY(CAST(:r AS uuid[])))",
            t=tid, r=list(autos))}
    out |= set(refs.get("archive", ()))  # its reference is the piece itself
    if refs.get("revision"):  # content_revisions is read per brand
        brands |= _strings(conn, "SELECT brand_id FROM brands WHERE tenant_id = :t", t=tid)
    for b in sorted(brands):
        with center.db.scoped(tid, b) as c2:
            out |= _strings(c2, "SELECT content_id FROM content_revisions WHERE tenant_id = :t AND brand_id = :b"
                                " AND (revision_id::text = ANY(:v) OR new_run_id::text = ANY(:r))",
                            t=tid, b=b, v=list(refs.get("revision", ())), r=list(runs))
    return out


_UPSERT = text(
    "INSERT INTO content_index (tenant_id, content_id, brand_id, property_id, status, platform, format, destination_id,"
    " automation_id, title, topic, origin, release, language, providers, phase, archived,"
    " created_at, updated_at, scheduled_at, indexed_at) VALUES (:tenant_id, :content_id,"
    " :brand_id, :property_id, :status, :platform, :format, :destination_id, :automation_id, :title, :topic, :origin, :release,"
    " :language, CAST(:providers AS text[]), :phase, :archived,"
    " :created_at, :updated_at, :scheduled_at, clock_timestamp()) ON CONFLICT (tenant_id, content_id) DO UPDATE SET"
    " brand_id = excluded.brand_id, property_id = excluded.property_id, status = excluded.status,"
    " platform = excluded.platform, format = excluded.format, destination_id = excluded.destination_id,"
    " automation_id = excluded.automation_id, title = excluded.title, topic = excluded.topic,"
    " origin = excluded.origin, release = excluded.release, language = excluded.language, providers = excluded.providers,"
    " phase = excluded.phase, archived = excluded.archived,"
    " created_at = excluded.created_at, updated_at = excluded.updated_at, scheduled_at = excluded.scheduled_at,"
    " indexed_at = excluded.indexed_at")


def _row(it: dict[str, Any]) -> dict[str, Any]:
    from brain_nexus.core.content_items import _dt

    return {**{k: it[k] for k in ("tenant_id", "content_id", "brand_id", "property_id", "status", "platform", "format",
                                  "title", "topic", "language", "providers", "phase", "archived")},
            "destination_id": (it["destination"] or {}).get("id"),
            "automation_id": (it["automation"] or {}).get("automation_id"),
            **{k: (it["media_status"] or {}).get(k) for k in ("origin", "release")},
            **{k: _dt(it[k]) for k in ("created_at", "updated_at", "scheduled_at")}}


def pieces_of(center: ContentCenter, tid: str, brand: str, runs: set[str]) -> set[str]:
    """The items these production runs can belong to; an id that is no item of its own can be among them."""
    with _REFRESHING, center.db.scoped(tid, brand) as conn:  # like a refresh it reads on a second connection
        return _affected(center, conn, tid, {"run": runs})


#: Mission 46: a row that still says "in the making" although the automation run of the piece was held or failed was written before that
#: counted as stopped, and its records do not change any more. Each process looks once per client and computes such rows again.
_STOPPED = ("FROM automation_runs a JOIN content_index c ON c.tenant_id = a.tenant_id AND c.content_id = 'ar-' || a.run_id::text"
            " WHERE a.tenant_id = :t AND a.status IN ('held', 'failed') AND c.status = ANY(:m)")


def _making() -> list[str]:
    from brain_nexus.core.content_items import STAGE_PHASE

    return sorted(set(STAGE_PHASE.values()))


def pending(conn: Connection, tid: str) -> bool:
    changed = "SELECT EXISTS (SELECT 1 FROM content_index_dirty WHERE tenant_id = :t)"
    if tid in _LOOKED:
        return bool(conn.execute(text(changed), {"t": tid}).scalar())
    return bool(conn.execute(text(f"{changed} OR EXISTS (SELECT 1 {_STOPPED})"), {"t": tid, "m": _making()}).scalar())


def refresh(center: ContentCenter, tid: str) -> bool:
    """Bring one client's index up to date. True: complete; False: a backlog is left for the next read."""
    if tid not in _LOOKED:
        with center.db.scoped(tid) as conn:
            conn.execute(text(f"INSERT INTO content_index_dirty (tenant_id, kind, ref) SELECT a.tenant_id, 'automation_run', a.run_id::text {_STOPPED}"),
                         {"t": tid, "m": _making()})
        _LOOKED.add(tid)
    with center.db.scoped(tid) as conn:
        if not pending(conn, tid):
            return True
    for _ in range(MAX_BATCHES):
        with _REFRESHING, center.db.scoped(tid) as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended('content_index:' || :t, 0))"), {"t": tid})
            changed = conn.execute(text(
                "SELECT kind, ref, array_agg(seq) AS seqs FROM (SELECT seq, kind, ref FROM content_index_dirty"
                " WHERE tenant_id = :t ORDER BY seq DESC LIMIT 20000) d GROUP BY kind, ref ORDER BY max(seq) DESC"
                " LIMIT :n"), {"t": tid, "n": BATCH}).all()
            if not changed:
                return True
            refs: dict[str, set[str]] = {}
            for kind, ref, _seqs in changed:
                refs.setdefault(kind, set()).add(ref)
            wanted = sorted(_affected(center, conn, tid, refs))
            items = center.summaries(None, tid, wanted) if wanted else {}
            if items:
                conn.execute(_UPSERT, [_row(it) for it in items.values()])
            gone = [c for c in wanted if c not in items]
            if gone:
                conn.execute(text("DELETE FROM content_index WHERE tenant_id = :t AND content_id = ANY(:c)"),
                             {"t": tid, "c": gone})
            # only the entries read above: a change committed meanwhile keeps its own entry for the next pass
            conn.execute(text("DELETE FROM content_index_dirty WHERE tenant_id = :t AND seq = ANY(:s)"),
                         {"t": tid, "s": [s for c in changed for s in c.seqs]})
    with center.db.scoped(tid) as conn:
        return not pending(conn, tid)


def ensure(center: ContentCenter, tid: str, content_id: str, brand: str | None = None) -> None:
    """One piece that was made since the last list was read (Mission 45): its own row, from its own records of this brand, so that a link to
    it finds it. Nothing else is read, and what changed stays noted for the next ``refresh``. An id that is no piece gets no row."""
    from brain_nexus.core.content_items import CONTENT_ID

    if not CONTENT_ID.match(content_id):
        return
    here = text("SELECT 1 FROM content_index WHERE tenant_id = :t AND content_id = :c"), {"t": tid, "c": content_id}
    with center.db.scoped(tid) as conn:
        if conn.execute(*here).first():
            return
    with _REFRESHING, center.db.scoped(tid) as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended('content_index:' || :t, 0))"), {"t": tid})
        it = center.summaries(None, tid, [content_id], brand=brand).get(content_id)
        if it and not conn.execute(*here).first():
            conn.execute(_UPSERT, _row(it))


_SCOPE = ("tenant_id = :t AND (CAST(:b AS text) IS NULL OR brand_id = :b)"
          " AND (CAST(:prop AS text) IS NULL OR property_id IS NULL OR property_id = :prop)")
_FILTER = (
    " AND (CAST(:platform AS text) IS NULL OR platform = :platform)"
    " AND (CAST(:destination AS text) IS NULL OR destination_id = :destination)"
    " AND (CAST(:fmt AS text) IS NULL OR format = :fmt)"
    " AND (CAST(:automation AS text) IS NULL OR automation_id = :automation)"
    " AND (CAST(:origin AS text) IS NULL OR origin = :origin)"
    " AND (CAST(:release AS text) IS NULL OR coalesce(release, 'NOT_APPROVED') = :release)"
    " AND (CAST(:language AS text) IS NULL OR language = :language)"
    " AND (CAST(:provider AS text) IS NULL OR :provider = ANY(providers))"
    " AND (CAST(:since AS timestamptz) IS NULL OR created_at >= :since)"
    " AND (CAST(:until AS timestamptz) IS NULL OR created_at < :until)"
    " AND (CAST(:q AS text) IS NULL OR strpos(lower(title), lower(:q)) > 0"
    "      OR strpos(lower(coalesce(topic, '')), lower(:q)) > 0)")
_ARCHIVED = " AND archived = :archived"
_PHASE = " AND (CAST(:phase AS text) IS NULL OR phase = :phase)"


def counts(conn: Connection, tid: str, *, brand: str | None, prop: str | None) -> dict[str, int]:
    """Pieces per status; archived ones are left out, as in the lists."""
    return dict(conn.execute(text(f"SELECT status, count(*) FROM content_index WHERE {_SCOPE} AND NOT archived GROUP BY status"),
                             {"t": tid, "b": brand, "prop": prop}).all())


def origins(conn: Connection, tid: str, *, brand: str | None, prop: str | None) -> dict[str | None, int]:
    """Pieces per origin of their media; ``None``: a piece without any media yet. Archived ones are left out."""
    return {r[0]: r[1] for r in conn.execute(text(f"SELECT origin, count(*) FROM content_index WHERE {_SCOPE} AND NOT archived"
                                                  " GROUP BY origin"),
                                             {"t": tid, "b": brand, "prop": prop})}


def scheduled_between(conn: Connection, tid: str, start: datetime, end: datetime, *, brand: str | None,
                      prop: str | None) -> int:
    return conn.execute(text(f"SELECT count(*) FROM content_index WHERE {_SCOPE} AND scheduled_at >= :s"
                             " AND scheduled_at < :e"),
                        {"t": tid, "b": brand, "prop": prop, "s": start, "e": end}).scalar_one()


def search(conn: Connection, tid: str, *, brand: str | None, prop: str | None, filters: dict[str, Any],
           status: Iterable[str], top: int) -> tuple[list[tuple[datetime, str]], dict[str, int], int, list[Any]]:
    """The newest ``top`` matches as (updated_at, content_id), the matches per status before the status filter, how many
    matches are archived (whether or not archived ones are listed), and the distinct (brand, platform, format, destination,
    automation, language, providers) combinations of the scope before any filter."""
    args = {"t": tid, "b": brand, "prop": prop, **filters}
    narrow = _FILTER + _ARCHIVED + _PHASE
    per_status: dict[str, int] = {}
    put_away = 0
    for away, state, n in conn.execute(text(f"SELECT archived, status, count(*) FROM content_index WHERE {_SCOPE}{_FILTER}{_PHASE}"
                                            " GROUP BY archived, status"), args):
        put_away += n if away else 0
        if away == filters["archived"]:
            per_status[state] = n
    st = list(status)
    page = [] if not any(not st or state in st for state in per_status) else conn.execute(text(
        f"SELECT updated_at, content_id FROM content_index WHERE {_SCOPE}{narrow}"
        + (" AND status = ANY(:st)" if st else "") + " ORDER BY updated_at DESC, content_id DESC LIMIT :top"),
        {**args, "top": top, **({"st": st} if st else {})}).all()
    return [(u, c) for u, c in page], per_status, put_away, choices(conn, tid, brand=brand, prop=prop)


def choices(conn: Connection, tid: str, *, brand: str | None, prop: str | None) -> list[Any]:
    return list(conn.execute(text("SELECT DISTINCT brand_id, platform, format, destination_id, automation_id, language, providers"
                                  f" FROM content_index WHERE {_SCOPE}"), {"t": tid, "b": brand, "prop": prop}).all())


def archived_count(conn: Connection, tid: str, *, brand: str | None, prop: str | None, filters: dict[str, Any]) -> int:
    return conn.execute(text(f"SELECT count(*) FROM content_index WHERE {_SCOPE}{_FILTER}{_PHASE} AND archived"),
                        {"t": tid, "b": brand, "prop": prop, **filters}).scalar_one()


def by_phase(conn: Connection, tid: str, *, brand: str | None, prop: str | None, filters: dict[str, Any], top: int
             ) -> tuple[dict[str, int], list[tuple[str, datetime, str]]]:
    """How many pieces stand at each step of the lifecycle, and the newest ``top`` of each as (phase, updated_at, content_id)."""
    args = {"t": tid, "b": brand, "prop": prop, **filters, "top": top}
    where = f"{_SCOPE}{_FILTER}{_ARCHIVED} AND phase IS NOT NULL"
    n = dict(conn.execute(text(f"SELECT phase, count(*) FROM content_index WHERE {where} GROUP BY phase"), args).all())
    rows = conn.execute(text(
        "SELECT phase, updated_at, content_id FROM (SELECT phase, updated_at, content_id, row_number() OVER (PARTITION BY phase"
        f" ORDER BY updated_at DESC, content_id DESC) AS n FROM content_index WHERE {where}) x WHERE n <= :top"), args).all()
    return n, [(r[0], r[1], r[2]) for r in rows]


__all__ = ["BATCH", "MAX_BATCHES", "archived_count", "by_phase", "choices", "counts", "origins", "pending", "pieces_of", "refresh", "scheduled_between", "search"]
