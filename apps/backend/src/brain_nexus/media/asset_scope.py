"""For which page or channel a stored file was made, and for whom (Mission 45, TR01-01; migration 0099; sandbox).

``media_asset_scopes`` keeps one line per naming, the newest one counts. The system names a file only where a record is certain about it:
the run that made it, the only property of the brand, or the files it was made from when they all belong to one property. Everything else stays
open and is shown as not named until a person says it. Only a person says that a file is for the whole brand.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from sqlalchemy import text

from brain_nexus.core.authz import Principal, why_not_property

SYSTEM = "system:media-registry"
_RUN = re.compile(r"production-run:([0-9a-f-]{36})")
_TAG = re.compile(r"^prod-([0-9a-f]{8})\b")  # the correlation id of everything a production run asks for
_LINE = ("INSERT INTO media_asset_scopes (asset_id, tenant_id, brand_id, property_id, audience, basis, named_by) SELECT CAST(:a AS uuid), :t, :b,"
         " CAST(:p AS text), (SELECT nullif(left(btrim(identity->>'audience'), 2000), '') FROM properties WHERE property_id = :p AND tenant_id = :t),"
         " :basis, :by")

# one column for every query over ``media_assets a``; a file for the whole brand speaks to the people of all its pages and channels
COLUMN = """(SELECT jsonb_build_object('property_id', s.property_id, 'property_name', coalesce(p.name, p.slug), 'property_kind', p.kind, 'basis', s.basis, 'named_by', s.named_by,
  'named_at', to_char(s.named_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24\\:MI\\:SS.MS"Z"'), 'audience', CASE WHEN s.property_id IS NOT NULL
  THEN coalesce(s.audience, nullif(btrim(p.identity->>'audience'), '')) ELSE (SELECT string_agg(DISTINCT btrim(q.identity->>'audience'), '; ')
    FROM properties q WHERE q.tenant_id = a.tenant_id AND q.brand_id = a.brand_id AND q.status <> 'archived' AND btrim(q.identity->>'audience') <> '') END)
  FROM media_asset_scopes s LEFT JOIN properties p ON p.property_id = s.property_id WHERE s.asset_id = a.asset_id ORDER BY s.seq DESC LIMIT 1)"""


def _lock(conn: Any, aid: Any) -> None:
    conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('media-asset-scope:' || :a))"), {"a": str(aid)})


def _of_run(conn: Any, t: str, b: str, runs: list[str], tag: str | None) -> list[str]:
    return list(conn.execute(text(
        "SELECT DISTINCT p.property_id FROM brain_executions e JOIN properties p ON p.property_id = e.property_id AND p.tenant_id = e.tenant_id"
        " AND p.brand_id = e.brand_id WHERE e.tenant_id = :t AND e.brand_id = :b AND (e.execution_id::text = ANY(:r) OR"
        " (e.objective->>'kind' = 'production_run_b9c' AND left(e.execution_id::text, 8) = :tag)) LIMIT 2"),
        {"t": t, "b": b, "r": runs, "tag": tag}).scalars())


def settle(conn: Any, t: str, b: str, aid: Any, provenance: Any, *, run: str | None = None) -> None:
    """Name a file that nobody has named, if a record is certain. ``run``: the run that asked for it, or its correlation id."""
    refs = [x for x in ((provenance or {}).get("derived_from") or []) if isinstance(x, str)]
    tag = _TAG.match(run or "")
    runs = [m.group(1) for x in refs if (m := _RUN.search(x))] + ([run] if run and not tag else [])
    _lock(conn, aid)
    if conn.execute(text("SELECT 1 FROM media_asset_scopes WHERE asset_id = CAST(:a AS uuid) LIMIT 1"), {"a": str(aid)}).first():
        return
    found, basis = _of_run(conn, t, b, runs, tag.group(1) if tag else None) if runs or tag else [], "work"
    if not found:
        found, basis = list(conn.execute(text("SELECT property_id FROM properties WHERE tenant_id = :t AND brand_id = :b AND status <> 'archived' LIMIT 2"),
                                         {"t": t, "b": b}).scalars()), "only_property"
    if len(found) != 1 and (shas := sorted({x for x in refs if re.fullmatch(r"[0-9a-f]{64}", x)})):
        of = list(conn.execute(text(
            "SELECT (SELECT s.property_id FROM media_asset_scopes s WHERE s.asset_id = a.asset_id ORDER BY s.seq DESC LIMIT 1) FROM media_assets a"
            " WHERE a.tenant_id = :t AND a.brand_id = :b AND a.sha256 = ANY(:s)"), {"t": t, "b": b, "s": shas}).scalars())
        # a file made from an unnamed one, or from one of the whole brand, stays open
        found, basis = (list(set(of)) if len(of) == len(shas) and None not in of else []), "made_from"
    if len(found) == 1:
        conn.execute(text(_LINE), {"a": str(aid), "t": t, "b": b, "p": found[0], "basis": basis, "by": SYSTEM})


def name(conn: Any, t: str, b: str, aid: Any, property_id: str | None, *, by: str) -> None:
    """A person says for which property the file is; ``None``: for the whole brand. The same answer again writes nothing."""
    _lock(conn, aid)
    now = conn.execute(text("SELECT property_id, basis FROM media_asset_scopes WHERE asset_id = CAST(:a AS uuid) ORDER BY seq DESC LIMIT 1"),
                       {"a": str(aid)}).first()
    if now is None or now[0] != property_id or now[1] != "person":
        conn.execute(text(_LINE), {"a": str(aid), "t": t, "b": b, "p": property_id, "basis": "person", "by": by[:200]})


def is_open(conn: Any, t: str, b: str, property_id: str) -> bool:
    return conn.execute(text("SELECT 1 FROM properties WHERE property_id = :p AND tenant_id = :t AND brand_id = :b AND status <> 'archived'"),
                        {"p": property_id, "t": t, "b": b}).first() is not None


def not_theirs(db: Any, p: Principal, brand: str, sha: str) -> str | None:
    """Mission 46: why somebody limited to one property may not change this file. An unknown file is the caller's "not found"."""
    if p.scope.property_id is None:
        return None
    with db.scoped(p.scope.tenant_id, brand) as conn:
        r = conn.execute(text("SELECT (SELECT s.property_id FROM media_asset_scopes s WHERE s.asset_id = a.asset_id ORDER BY s.seq DESC LIMIT 1)"
                              " FROM media_assets a WHERE a.tenant_id = :t AND a.brand_id = :b AND a.sha256 = :s"),
                         {"t": p.scope.tenant_id, "b": brand, "s": sha}).first()
    return None if r is None else why_not_property(p, r[0])


def job_not_theirs(db: Any, p: Principal, brand: str, job: Mapping[str, Any]) -> str | None:
    """Mission 46: the same for a job that makes a file. It belongs to the property of its production run; what somebody limited to one
    property ordered alone is for their own."""
    if p.scope.property_id is None or job.get("created_by") == p.actor_id:
        return None
    tag = next((m.group(1) for k in ("run_id", "correlation_id") if (m := _TAG.match(str(job.get(k) or "")))), None)
    with db.scoped(p.scope.tenant_id, brand) as conn:
        found = _of_run(conn, p.scope.tenant_id, brand, [], tag) if tag else []
    return why_not_property(p, found[0] if len(found) == 1 else None)


__all__ = ["COLUMN", "is_open", "job_not_theirs", "name", "not_theirs", "settle"]
