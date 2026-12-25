"""Which content a stored file belongs to (Mission 43, beyond RC4; sandbox). Read-only.

A library row says "Slide of Steam for a crisp crust", not the technical name of the file. The link is the recorded one:
the production run that lists the file as its media or package, or that the file names as its script source
(``ref:script:production-run:<id>`` in its provenance). A file no run names has no content: ``None``, never a guess.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import text

_HITS = r"""
WITH runs AS (
  SELECT e.execution_id, e.created_at, e.idempotency_key, e.result,
         left(coalesce(nullif(e.result->'state'->>'title', ''), nullif(e.result->'state'->>'selected_topic', ''),
                       nullif(e.objective->>'topic', '')), 200) AS title
    FROM brain_executions e
   WHERE e.tenant_id = :t AND e.brand_id = :b AND e.objective->>'kind' = 'production_run_b9c'
), hit AS (
  SELECT x.sha #>> '{}' AS sha, r.execution_id FROM runs r CROSS JOIN LATERAL (
    SELECT jsonb_path_query(r.result, '$.stages[*].media[*].asset_sha256') AS sha
    UNION SELECT jsonb_path_query(r.result, '$.state.package.files[*].sha256')) x
  UNION
  SELECT a.sha256, r.execution_id FROM media_assets a
    CROSS JOIN LATERAL jsonb_array_elements_text(CASE WHEN jsonb_typeof(a.provenance->'derived_from') = 'array'
                                                      THEN a.provenance->'derived_from' ELSE '[]'::jsonb END) d(ref)
    JOIN runs r ON d.ref LIKE '%production-run:' || r.execution_id::text || '%'
   WHERE a.tenant_id = :t AND a.brand_id = :b /*FILES*/
)
"""
_SQL = _HITS.replace("/*FILES*/", "AND a.sha256 = ANY(:shas)") + r"""
SELECT DISTINCT ON (h.sha) h.sha, r.execution_id, r.title,
       coalesce(rev.content_id, 'ar-' || root.run_id::text,
                CASE WHEN r.idempotency_key LIKE :prefix || '%' THEN NULL ELSE 'pr-' || r.execution_id::text END)
         AS content_id
  FROM hit h JOIN runs r ON r.execution_id = h.execution_id
  LEFT JOIN LATERAL (SELECT c.content_id FROM content_revisions c WHERE c.tenant_id = :t AND c.kind = 'regeneration'
                      AND c.new_run_id = r.execution_id LIMIT 1) rev ON true
  LEFT JOIN automation_runs own ON own.tenant_id = :t AND r.idempotency_key = :prefix || own.run_id::text
  LEFT JOIN automation_runs root ON root.tenant_id = :t
       AND root.idempotency_key = split_part(split_part(own.idempotency_key, :again, 1), :auto, 1)
 WHERE h.sha = ANY(:shas)
 ORDER BY h.sha, r.created_at DESC, r.execution_id
"""


def content_of(conn: Any, tenant_id: str, brand_id: str, shas: list[str]) -> dict[str, dict[str, Any]]:
    """``{sha256: {content_id, title, production_run_id}}``; the newest run counts when several use the same file."""
    from brain_nexus.core.content_items import AUTOMATION_PREFIX

    if not shas:
        return {}
    return {r["sha"]: {"content_id": r["content_id"], "title": r["title"], "production_run_id": str(r["execution_id"])}
            for r in conn.execute(text(_SQL), {"t": tenant_id, "b": brand_id, "shas": list(shas),
                                               "prefix": AUTOMATION_PREFIX,
                                               "again": ":retry:", "auto": ":auto:"}).mappings()}


def files_of_title(conn: Any, tenant_id: str, brand_id: str, q: str) -> list[str]:
    """The files of content whose title contains ``q``: a person searches for the name the library shows."""
    sql = _HITS + "SELECT DISTINCT h.sha FROM hit h JOIN runs r ON r.execution_id = h.execution_id" \
                  " WHERE position(lower(:q) IN lower(r.title)) > 0 AND h.sha IS NOT NULL"
    return list(conn.execute(text(sql), {"t": tenant_id, "b": brand_id, "q": q}).scalars())


__all__ = ["content_of", "files_of_title"]
