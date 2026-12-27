"""What was recorded and approved earlier counts in the next calculation (Mission 45, abilities C001 to C006).

A person enters figures and observed signals, a second person approves them. Until now that was the end of them: the next
calculation began with nothing. Now the approved entries of the same brand join it. Rules:

* only entries a run found usable, and only of runs a person approved (GO); never those that are for reporting only;
* a newer entry about the same source, figure and period replaces the older one, both are never counted and never averaged;
* practice entries stay marked as practice, as before;
* figures of different regions, or of a day, a week and a month, are never put into one average;
* an observed signal counts again only while it has not run out;
* a call to buy or sell never counts, also one that was approved before this was checked.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import text

from brain_nexus.agents.central_brain.skills_analytics import parse_ts
from brain_nexus.agents.central_brain.trade_calls import is_trade_call

MAX_RUNS = 100
MAX_KEPT = 1000
_APPROVED = text(
    "SELECT e.execution_id, e.approval_id, e.spec_workflow_id AS workflow, e.result, e.created_at FROM brain_executions e JOIN approvals a ON a.tenant_id = e.tenant_id AND"
    " a.brand_id = e.brand_id AND a.approval_id = e.approval_id AND a.decision = 'GO' WHERE e.tenant_id = :t AND e.brand_id = :b AND e.spec_workflow_id = :w"
    " AND e.objective -> 'research' ->> 'workflow' = :w AND (CAST(:r AS uuid) IS NULL OR e.execution_id = CAST(:r AS uuid)) ORDER BY e.created_at DESC, e.execution_id LIMIT :n")


def approved_runs(db: Any, tenant: str, brand: str, workflow: str, run_id: str | None = None) -> list[dict[str, Any]]:
    with db.scoped(tenant, brand) as conn:
        return approved_in(conn, tenant, brand, workflow, run_id)


def approved_in(conn: Any, tenant: str, brand: str, workflow: str, run_id: str | None = None) -> list[dict[str, Any]]:
    return [dict(r) for r in conn.execute(_APPROVED, {"t": tenant, "b": brand, "w": workflow, "n": MAX_RUNS, "r": run_id}).mappings()]


def period_key(x: Any) -> tuple[str, ...]:
    g = x.get if isinstance(x, dict) else lambda k: getattr(x, k)
    return (*(str(g(k)) for k in ("source_id", "kind", "metric", "unit", "period_start_at", "period_end_at", "synthetic")), region_key(g("region")))


def region_key(region: str | None) -> str:
    return " ".join((region or "").split()).casefold()


def covers(start_at: str, end_at: str) -> str:
    """How much time a figure covers: a day, a week, a month, or so many days."""
    days = (parse_ts(end_at) - parse_ts(start_at)).total_seconds() / 86400
    return "day" if days <= 1.5 else "week" if 6.5 <= days <= 7.5 else "month" if 27 <= days <= 32 else f"{round(days)} days"


def records_of(runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The usable figures of approved runs (newest run first), one per source, figure and period."""
    out: dict[tuple[str, ...], dict[str, Any]] = {}
    for r in runs:
        res = r["result"] or {}
        reg = res.get("evidence_registry") or {}
        may = {*(reg.get("searchable_after_approval") or []), *(reg.get("synthetic_labelled") or [])}
        for x in res.get("records") or []:
            if x.get("usable") and x.get("value") is not None and x["record_id"] in may and len(out) < MAX_KEPT:
                out.setdefault(period_key(x), {**x, "run_id": str(r["execution_id"])})
    return sorted(out.values(), key=lambda x: (x["source_id"], x["metric"], x["period_start_at"]))


def signals_of(runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The signals approved runs accepted: who observed which subject, and until when that holds."""
    out: dict[tuple[str, str], dict[str, Any]] = {}
    for r in runs:
        for c in (r["result"] or {}).get("candidates") or []:
            if c.get("status") == "CANDIDATE" and len(out) < MAX_KEPT and not is_trade_call(c["topic"], c.get("claim")):
                out.setdefault((c["topic"].strip().lower(), c["source_id"]), {
                    **{k: c[k] for k in ("topic", "source_id", "observed_at", "expires_at", "synthetic")}, "run_id": str(r["execution_id"])})
    return list(out.values())


def wanted_now(runs: list[dict[str, Any]], now: str) -> list[dict[str, Any]]:
    """Subjects people found in demand: checked by two sources, approved by a person, not run out. Practice is left out, as
    practice figures never decide a subject."""
    out: dict[str, dict[str, Any]] = {}
    for r in runs:
        res = r["result"] or {}
        calls = {c.get("signal_id") for c in res.get("candidates") or [] if is_trade_call(c.get("topic"), c.get("claim"))}
        for o in res.get("opportunities") or []:
            if o.get("signal_id") in calls - {None} or is_trade_call(o["topic"]):
                continue
            if not o.get("synthetic") and o["expires_at"] > now and o["topic"].strip().lower() not in out:
                out[o["topic"].strip().lower()] = {"topic": o["topic"], "score": round(min(1.0, max(0.0, float(o["score"]))), 4),
                                                   "expires_at": o["expires_at"], "run_id": str(r["execution_id"])}
    return list(out.values())


def with_history(records: tuple[Any, ...], history: tuple[Any, ...], start_at: str, end_at: str) -> tuple[Any, ...]:
    """The figures of this run and the earlier ones of its time window that it does not replace."""
    own = {period_key(x) for x in records if x.usable}
    return (*records, *(x for x in history if x.period_start_at >= start_at and x.period_end_at <= end_at and period_key(x) not in own))


def series(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: dict[tuple[str, ...], dict[str, Any]] = {}
    for x in records:
        span, region = covers(x["period_start_at"], x["period_end_at"]), x.get("region")
        k = (x["source_id"], x["metric"], x["unit"], x["kind"], str(x["synthetic"]), span, region_key(region))
        s = out.setdefault(k, {"source_id": x["source_id"], "metric": x["metric"], "unit": x["unit"], "kind": x["kind"], "practice": bool(x["synthetic"]),
                               "covers": span, "region": region, "points": []})
        s["points"].append({"start_at": x["period_start_at"], "end_at": x["period_end_at"], "value": x["value"], "run_id": x["run_id"]})
    return list(out.values())


def view(db: Any, tenant: str, brand: str, now: str) -> dict[str, Any]:
    from brain_nexus.agents.central_brain import signal_piece

    w02, w03 = approved_runs(db, tenant, brand, "W02"), approved_runs(db, tenant, brand, "W03")
    return {"brand_id": brand, "approved_runs": len(w02) + len(w03), "series": series(records_of(w02)),
            "signals": [{**{k: s[k] for k in ("topic", "source_id", "observed_at", "expires_at", "run_id")}, "practice": bool(s["synthetic"]),
                         "in_force": s["expires_at"] > now} for s in signals_of(w03)],
            "pieces": signal_piece.offers(db, tenant, w03, now)}
