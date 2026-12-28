"""Which stored assets current content needs (Mission 43, beyond RC4; sandbox). Read-only.

An asset is IN USE while a production run that made or packaged it has an approval that is GO or still PENDING, or a
non-synthetic publication. Such an asset is not deleted, expired or purged (``media.lifecycle``): approved, scheduled and
published content keeps its files. A rejected or revoked version, and one that never asked for approval, protects nothing.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import text

_SQL = """
WITH runs AS (
  SELECT e.execution_id, e.brand_id, e.result, ap.approval_id, ap.decision,
         (SELECT s.state FROM schedule_intents s WHERE s.tenant_id = e.tenant_id
            AND s.intent_id::text = e.result->'state'->'schedule'->>'intent_id') AS intent_state,
         EXISTS (SELECT 1 FROM publication_jobs j WHERE j.tenant_id = e.tenant_id AND j.approval_id = ap.approval_id
                 AND NOT j.synthetic AND j.state = 'PUBLISHED') AS published
    FROM brain_executions e
    JOIN approvals ap ON ap.tenant_id = e.tenant_id AND ap.approval_id::text = e.result->'state'->>'approval_id'
   WHERE e.tenant_id = :t AND e.objective->>'kind' = 'production_run_b9c' AND ap.decision IN ('GO', 'PENDING')
), used AS (
  SELECT r.*, x.sha #>> '{}' AS sha FROM runs r CROSS JOIN LATERAL (
    SELECT jsonb_path_query(r.result, '$.stages[*].media[*].asset_sha256') AS sha
    UNION
    SELECT jsonb_path_query(r.result, '$.state.package.files[*].sha256')) x
)
SELECT DISTINCT sha, execution_id, brand_id, approval_id, decision, intent_state, published FROM used
 WHERE sha = ANY(:shas) ORDER BY sha, execution_id
"""


def in_use(conn: Any, tenant_id: str, shas: list[str]) -> dict[str, list[dict[str, Any]]]:
    """``{sha256: [{production_run_id, brand_id, approval_id, reason}]}`` for the assets in use; others are absent."""
    out: dict[str, list[dict[str, Any]]] = {}
    if not shas:
        return out
    for r in conn.execute(text(_SQL), {"t": tenant_id, "shas": list(shas)}).mappings():
        reason = ("published content uses it" if r["published"] else
                  "scheduled content uses it" if r["intent_state"] == "PREPARED" else
                  "approved content uses it" if r["decision"] == "GO" else "content waiting for approval uses it")
        out.setdefault(r["sha"], []).append({"production_run_id": str(r["execution_id"]), "brand_id": r["brand_id"],
                                             "approval_id": str(r["approval_id"]), "reason": reason})
    return out


__all__ = ["in_use"]
