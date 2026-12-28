"""What each engine really delivered for one brand (Mission 45, build task T46; read only, PROPOSED threshold).

One line per engine, model and kind of work, from the stored orders of the gateway: how many were delivered, how long the
delivery took, what was charged, and what people decided about the pieces the engine worked on. Real orders and practice
orders never share a line. Nothing is ranked and nothing is switched: a person chooses the engine on the page of the
engine selection, where every change is versioned and can be taken back.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import text

from brain_nexus.core.clients import row

ENOUGH = 10  # reviewed pieces per engine below which two engines cannot be compared (PROPOSED)

# a production run hands its tag, the first eight characters of its id, to every order it causes
LINES = text(
    "WITH runs AS (SELECT left(e.execution_id::text, 8) AS tag, e.execution_id, CASE WHEN a.approver_human THEN a.decision END AS decision,"
    "   EXISTS (SELECT 1 FROM content_revisions v WHERE v.tenant_id = e.tenant_id AND v.brand_id = e.brand_id AND v.source_run_id = e.execution_id"
    "   AND v.kind = 'revision_requested') AS sent_back FROM brain_executions e LEFT JOIN approvals a ON a.tenant_id = e.tenant_id AND a.brand_id = e.brand_id"
    "   AND a.approval_id::text = e.result -> 'state' ->> 'approval_id' WHERE e.tenant_id = :t AND e.brand_id = :b AND e.objective ->> 'kind' = 'production_run_b9c'),"
    " orders AS (SELECT r.*, substring(r.correlation_id from '^prod-([0-9a-f]{8})') AS tag FROM provider_requests r WHERE r.tenant_id = :t AND r.brand_id = :b)"
    " SELECT o.provider_id, coalesce(o.model_id, '') AS model_id, o.operation, o.synthetic AS practice, count(*) AS orders,"
    " count(*) FILTER (WHERE o.state = 'SUCCEEDED') AS delivered, count(*) FILTER (WHERE o.state = 'FAILED_NOT_CHARGED') AS failed,"
    " count(*) FILTER (WHERE o.state IN ('UNCERTAIN', 'RECONCILED')) AS unclear,"
    " round(extract(epoch FROM percentile_cont(0.5) WITHIN GROUP (ORDER BY o.updated_at - o.created_at) FILTER (WHERE o.state = 'SUCCEEDED')) * 1000)::bigint"
    "   AS usual_ms,"
    " (sum(o.cost_microcredits) FILTER (WHERE o.charge_status = 'CONFIRMED'))::bigint AS charged_microcredits,"
    " count(*) FILTER (WHERE o.charge_status = 'CONFIRMED' AND o.cost_microcredits IS NOT NULL) AS charged_orders,"
    " count(DISTINCT u.execution_id) AS pieces, count(DISTINCT u.execution_id) FILTER (WHERE u.decision = 'GO') AS approved,"
    " count(DISTINCT u.execution_id) FILTER (WHERE u.decision = 'REJECTED' AND NOT u.sent_back) AS rejected,"
    " count(DISTINCT u.execution_id) FILTER (WHERE u.sent_back AND u.decision IS DISTINCT FROM 'GO') AS sent_back,"
    " min(o.created_at) AS first_at, max(o.created_at) AS last_at"
    " FROM orders o LEFT JOIN runs u ON u.tag = o.tag GROUP BY 1, 2, 3, 4 ORDER BY o.operation, o.synthetic, count(*) DESC, o.provider_id")


def lines(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for r in rows:
        reviewed = r["approved"] + r["rejected"] + r["sent_back"]
        per = round(r["charged_microcredits"] / r["charged_orders"]) if r["charged_orders"] and not r["practice"] else None
        out.append({**r, "model_id": r["model_id"] or None, "reviewed": reviewed, "charged_per_order_microcredits": per,
                    "charged_microcredits": None if r["practice"] else r["charged_microcredits"]})
    for r in out:
        others = [x for x in out if x is not r and x["operation"] == r["operation"] and not x["practice"]]
        if r["practice"]:
            r["comparable"], r["note"] = False, "Practice orders say nothing about the quality or the price of an engine."
        elif not others:
            r["comparable"], r["note"] = False, "No other engine did this work for the brand, so there is nothing to compare it with."
        elif r["reviewed"] < ENOUGH or not any(x["reviewed"] >= ENOUGH for x in others):
            r["comparable"], r["note"] = False, f"Too few reviewed pieces to compare: {ENOUGH} per engine are needed, this one has {r['reviewed']}."
        else:
            r["comparable"] = True
            r["note"] = "Can be compared. The engines may have worked on different topics, so a difference is a hint and no proof."
    return out


def view(db: Any, tenant: str, brand: str) -> dict[str, Any]:
    with db.scoped(tenant, brand) as conn:
        return {"brand_id": brand, "enough": ENOUGH, "lines": lines([row(r) for r in conn.execute(LINES, {"t": tenant, "b": brand}).mappings()])}
