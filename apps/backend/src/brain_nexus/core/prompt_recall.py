"""What was written with a prompt version that a person took back (Mission 45, T072).

Taking a version back stops it for the next call. The pieces that were written with it and are not published yet are held in the
same transaction: their approval ends, their publication waits, and the person who approves again is told why. A published piece
stays public (a mistake in it is a correction, ``corrections``). Only ever removes authority: nothing is approved here.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

from sqlalchemy import Connection, text

from brain_nexus.core import approval_decision as AD

CODE = "PROMPT_TAKEN_BACK"
UNSENT = ("PENDING", "FAILED_RETRYABLE", "HELD")
# only an answer that a model really gave with this version counts, not a call that fell back to the fixed rules
_SENT = "'$.**.prompt_version ? (@.version_id == $v && @.sent == true)'"
_SAYS = "The instructions this piece was written with were taken back: \u201c{}\u201d. Read whether the piece has that fault too."


def written_with(conn: Connection, tenant: str, brand: str, version_id: str) -> list[str]:
    """The production runs whose own steps, or the plan they started from, were answered with this version."""
    return [str(x) for x in conn.execute(text(
        "WITH used AS (SELECT execution_id FROM brain_executions WHERE tenant_id = :t AND brand_id = :b AND spec_workflow_id IS DISTINCT FROM 'W21' AND"
        " (position(:v in coalesce(result::text, '')) > 0 OR position(:v in coalesce(steps::text, '')) > 0) AND"
        f" (jsonb_path_exists(coalesce(result, '{{}}'), {_SENT}, CAST(:vars AS jsonb)) OR jsonb_path_exists(coalesce(steps, '[]'), {_SENT}, CAST(:vars AS jsonb))))"
        " SELECT e.execution_id FROM brain_executions e WHERE e.tenant_id = :t AND e.brand_id = :b AND e.objective ->> 'kind' = 'production_run_b9c' AND"
        " EXISTS (SELECT 1 FROM used u WHERE u.execution_id = e.execution_id OR e.result -> 'stages' @>"
        "  jsonb_build_array(jsonb_build_object('evidence', jsonb_build_object('execution_id', u.execution_id::text))))"),
        {"t": tenant, "b": brand, "v": version_id, "vars": json.dumps({"v": version_id})}).scalars()]


def hold(conn: Connection, db: Any, settings: Any, tenant: str, brand: str, version_id: str, reason: str, actor: str) -> int:
    """End the approval of every piece written with this version that is not published, and hold its publication. Native versions
    are written from the piece and are held with it. The number of pieces and native versions that were held."""
    from brain_nexus.publishing.engine.registry import AdapterRegistry
    from brain_nexus.publishing.engine.service import PublishingEngine

    runs = written_with(conn, tenant, brand, version_id)
    if not runs:
        return 0
    ids = [str(x) for x in conn.execute(text(
        "SELECT a.approval_id FROM approvals a WHERE a.tenant_id = :t AND a.brand_id = :b AND a.decision IN ('GO', 'PENDING') AND"
        " (a.approval_id::text IN (SELECT e.result -> 'state' ->> 'approval_id' FROM brain_executions e WHERE e.tenant_id = :t AND"
        "   e.execution_id = ANY(CAST(:r AS uuid[]))) OR EXISTS (SELECT 1 FROM native_versions n WHERE n.tenant_id = :t AND n.brand_id = :b AND"
        "   n.source_run_id = ANY(CAST(:r AS uuid[])) AND a.subject_ref LIKE 'native:' || n.native_id::text || ':%')) AND"
        " (NOT EXISTS (SELECT 1 FROM publication_jobs j WHERE j.tenant_id = a.tenant_id AND j.approval_id = a.approval_id AND j.state = 'PUBLISHED' AND"
        "   NOT j.synthetic) OR EXISTS (SELECT 1 FROM publication_jobs j WHERE j.tenant_id = a.tenant_id AND j.approval_id = a.approval_id AND"
        "   j.state = ANY(:u))) ORDER BY a.approval_id FOR UPDATE OF a"), {"t": tenant, "b": brand, "r": runs, "u": list(UNSENT)}).scalars()]
    eng, held = PublishingEngine(db, settings, AdapterRegistry()), 0
    for a in ids:
        have = AD.load(conn, a, lock=True)
        if have is None or not AD.void(conn, have, f"{CODE}: {reason}"):
            continue  # nobody had signed it: it waits for its first approval, and ``note`` tells that person
        for j in conn.execute(text("SELECT job_id::text FROM publication_jobs WHERE tenant_id = :t AND approval_id = CAST(:a AS uuid) AND state = ANY(:u)"
                                   " FOR UPDATE"), {"t": tenant, "a": a, "u": list(UNSENT)}).scalars().all():
            eng._set(conn, eng._job(conn, tenant, j), actor, "HELD", CODE, "held", detail={"reason": reason[:500]})
        held += 1
    return held


def note(conn: Connection, tenant: str, approval_id: Any) -> str | None:
    """What a person who approves a piece has to know: it was held for this, or its own steps used a version that is taken back."""
    a = conn.execute(text("SELECT invalidated_reason, brand_id FROM approvals WHERE tenant_id = :t AND approval_id = :a AND decision = 'PENDING'"),
                     {"t": tenant, "a": uuid.UUID(str(approval_id))}).mappings().first() if approval_id else None
    if a is None:
        return None
    if str(a["invalidated_reason"] or "").startswith(CODE + ": "):
        return _SAYS.format(a["invalidated_reason"][len(CODE) + 2:][:300])
    used = conn.execute(text(
        "SELECT jsonb_path_query_array(result, '$.**.prompt_version ? (@.sent == true).version_id') FROM brain_executions WHERE tenant_id = :t AND brand_id = :b"
        " AND result -> 'state' ->> 'approval_id' = :a ORDER BY created_at DESC LIMIT 1"), {"t": tenant, "b": a["brand_id"], "a": str(approval_id)}).scalar()
    if not used:
        return None
    from brain_nexus.agents.central_brain.prompt_pipeline import ROLLBACK_ACTION

    why = conn.execute(text(
        "SELECT x.payload ->> 'reason' FROM brain_executions e JOIN brain_execution_events x ON x.execution_id = e.execution_id AND x.kind = 'policy' AND"
        " x.payload ->> 'action' = :act WHERE e.tenant_id = :t AND e.brand_id = :b AND e.spec_workflow_id = 'W21' AND"
        " x.payload ->> 'quarantined_version_id' = ANY(:v) ORDER BY x.created_at DESC LIMIT 1"),
        {"act": ROLLBACK_ACTION, "t": tenant, "b": a["brand_id"], "v": list(used)}).scalar()
    return _SAYS.format(why[:300]) if why else None


__all__ = ["CODE", "hold", "note", "written_with"]
